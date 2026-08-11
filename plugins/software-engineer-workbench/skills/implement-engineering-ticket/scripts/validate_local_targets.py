#!/usr/bin/env python3
"""Validate local edit targets against a canonical worktree root."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import unicodedata
from pathlib import Path, PurePosixPath


def validate_relative_path(value: str) -> PurePosixPath:
    path = PurePosixPath(value)
    if (
        path.is_absolute()
        or not value
        or "\\" in value
        or ":" in value
        or any(char in value for char in "*?[]")
        or any(unicodedata.category(char) in {"Cc", "Cf"} for char in value)
        or any(part in {"", ".", ".."} for part in value.split("/"))
    ):
        raise ValueError(f"unsafe repository-relative path: {value}")
    return path


def is_inside(root: Path, target: Path) -> bool:
    try:
        target.relative_to(root)
    except ValueError:
        return False
    return True


def validate_target(root: Path, value: str, reject_directory: bool = False) -> Path:
    relative = validate_relative_path(value)
    canonical_root = root.resolve(strict=True)
    if not canonical_root.is_dir():
        raise ValueError("worktree root must be a directory")

    current = canonical_root
    missing_component = False
    for part in relative.parts:
        current = current / part
        is_junction = getattr(current, "is_junction", lambda: False)
        if not missing_component and (current.is_symlink() or is_junction()):
            raise ValueError(f"target traverses a symbolic link or junction: {value}")
        if not missing_component and current.exists():
            resolved = current.resolve(strict=True)
            if not is_inside(canonical_root, resolved):
                raise ValueError(f"target escapes the worktree: {value}")
            current = resolved
        else:
            missing_component = True

    resolved = current.resolve(strict=False)
    if not is_inside(canonical_root, resolved):
        raise ValueError(f"target parent escapes the worktree: {value}")
    if reject_directory and resolved.exists() and resolved.is_dir():
        raise ValueError(f"staging target must be a concrete file path: {value}")
    return resolved


def indexed_entries(root: Path, value: str) -> list[tuple[int, str]]:
    result = subprocess.run(
        [
            "git",
            "--no-pager",
            "-c",
            "core.fsmonitor=false",
            "ls-files",
            "--stage",
            "-z",
            "--",
            value,
        ],
        cwd=root,
        check=False,
        capture_output=True,
    )
    if result.returncode != 0:
        raise ValueError("cannot inspect the repository index safely")
    entries: list[tuple[int, str]] = []
    for record in result.stdout.split(b"\0"):
        if not record:
            continue
        metadata, separator, raw_path = record.partition(b"\t")
        if not separator:
            raise ValueError("git returned an invalid index record")
        fields = metadata.split()
        if len(fields) != 3 or not fields[2].isdigit():
            raise ValueError("git returned an invalid index stage")
        entries.append((int(fields[2]), os.fsdecode(raw_path)))
    return entries


def validate_staging_target(root: Path, value: str) -> Path:
    target = validate_target(root, value, reject_directory=True)
    entries = indexed_entries(root, value)
    if any(path != value for _, path in entries):
        raise ValueError(f"staging target expands to multiple index paths: {value}")
    if any(stage != 0 for stage, _ in entries) or len(entries) > 1:
        raise ValueError(f"staging target has unresolved index entries: {value}")
    if not target.exists() and entries != [(0, value)]:
        raise ValueError(f"missing staging target is not one tracked file: {value}")
    return target


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument(
        "--staging-targets",
        action="store_true",
        help="reject directory targets while allowing literal deleted-file paths",
    )
    parser.add_argument("paths", nargs="+")
    args = parser.parse_args()

    try:
        for value in args.paths:
            target = (
                validate_staging_target(args.root, value)
                if args.staging_targets
                else validate_target(args.root, value)
            )
            print(os.fspath(target))
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
