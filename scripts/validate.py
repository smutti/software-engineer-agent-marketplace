#!/usr/bin/env python3
"""Validate the neutral contract and both host adapters without dependencies."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SEMVER = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?$")
NAME = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
TEXT_SUFFIXES = {".json", ".md", ".py", ".yaml", ".yml"}
PLACEHOLDER = "[" + "TODO:"


def read_json(path: Path, errors: list[str]) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(f"missing file: {path}")
        return {}
    except json.JSONDecodeError as exc:
        errors.append(f"invalid JSON {path}: {exc}")
        return {}
    if not isinstance(value, dict):
        errors.append(f"expected JSON object: {path}")
        return {}
    return value


def parse_frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    try:
        end = next(index for index, line in enumerate(lines[1:], 1) if line.strip() == "---")
    except StopIteration:
        return {}
    result: dict[str, str] = {}
    for line in lines[1:end]:
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        result[key.strip()] = value.strip().strip('"').strip("'")
    return result


def resolve_inside(root: Path, relative: str) -> Path | None:
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        return None
    return candidate


def validate_repository(root: Path = ROOT) -> list[str]:
    root = root.resolve()
    errors: list[str] = []
    source = read_json(root / "marketplace.json", errors)
    codex_catalog = read_json(root / ".agents/plugins/marketplace.json", errors)
    claude_catalog = read_json(root / ".claude-plugin/marketplace.json", errors)
    entries = source.get("plugins", [])

    if source.get("schemaVersion") != "1.0":
        errors.append("marketplace.json schemaVersion must be 1.0")
    if not NAME.fullmatch(str(source.get("name", ""))):
        errors.append("marketplace.json name must be kebab-case")
    if not isinstance(entries, list) or not entries:
        errors.append("marketplace.json must declare at least one plugin")
        entries = []

    source_names = [entry.get("name") for entry in entries if isinstance(entry, dict)]
    if len(source_names) != len(set(source_names)):
        errors.append("marketplace.json contains duplicate plugin names")

    for catalog_name, catalog in (("Codex", codex_catalog), ("Claude", claude_catalog)):
        names = [item.get("name") for item in catalog.get("plugins", []) if isinstance(item, dict)]
        if names != source_names:
            errors.append(f"{catalog_name} catalog plugin order does not match marketplace.json")

    all_skill_names: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            errors.append("marketplace plugin entries must be objects")
            continue
        name = str(entry.get("name", ""))
        if not NAME.fullmatch(name):
            errors.append(f"invalid plugin name: {name!r}")
            continue
        plugin_root = resolve_inside(root, f"plugins/{name}")
        if plugin_root is None or not plugin_root.is_dir():
            errors.append(f"missing or unsafe plugin directory: plugins/{name}")
            continue

        codex_manifest = read_json(plugin_root / ".codex-plugin/plugin.json", errors)
        claude_manifest = read_json(plugin_root / ".claude-plugin/plugin.json", errors)
        capability = read_json(plugin_root / "capability.json", errors)
        identities = {
            codex_manifest.get("name"),
            claude_manifest.get("name"),
            capability.get("id"),
            name,
        }
        if identities != {name}:
            errors.append(f"plugin identity mismatch for {name}: {sorted(map(str, identities))}")
        versions = {
            codex_manifest.get("version"),
            claude_manifest.get("version"),
            capability.get("version"),
        }
        version = str(next(iter(versions), ""))
        if len(versions) != 1 or not SEMVER.fullmatch(version):
            errors.append(f"plugin version mismatch or invalid semver for {name}: {versions}")
        if capability.get("schemaVersion") != "1.0":
            errors.append(f"{name}: capability schemaVersion must be 1.0")
        if not str(capability.get("summary", "")).strip():
            errors.append(f"{name}: capability summary is required")

        permissions = capability.get("permissions", {})
        for group in ("read", "write", "confirmationRequired"):
            if not isinstance(permissions.get(group), list):
                errors.append(f"{name}: permissions.{group} must be an array")
        provenance = capability.get("provenance", {})
        for field in ("source", "release"):
            if not str(provenance.get(field, "")).strip():
                errors.append(f"{name}: provenance.{field} is required")

        skills = capability.get("artifacts", {}).get("skills", [])
        if not isinstance(skills, list) or not skills:
            errors.append(f"{name}: artifacts.skills must contain at least one path")
            skills = []
        for relative in skills:
            skill_root = resolve_inside(plugin_root, str(relative))
            if skill_root is None:
                errors.append(f"{name}: unsafe skill path {relative}")
                continue
            skill_file = skill_root / "SKILL.md"
            if not skill_file.is_file():
                errors.append(f"{name}: missing {relative}/SKILL.md")
                continue
            metadata = parse_frontmatter(skill_file)
            skill_name = metadata.get("name", "")
            if skill_name != skill_root.name:
                errors.append(f"{name}: skill name mismatch at {relative}")
            if not metadata.get("description"):
                errors.append(f"{name}: skill description missing at {relative}")
            all_skill_names.add(skill_name)

    evals_path = root / "evals/cases.json"
    try:
        evals = json.loads(evals_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        errors.append(f"invalid evals/cases.json: {exc}")
        evals = []
    coverage: dict[str, set[str]] = {name: set() for name in all_skill_names}
    if not isinstance(evals, list):
        errors.append("evals/cases.json must be an array")
        evals = []
    for case in evals:
        if not isinstance(case, dict):
            errors.append("each eval case must be an object")
            continue
        skill = case.get("skill")
        polarity = case.get("polarity")
        if skill not in coverage:
            errors.append(f"eval references unknown skill: {skill}")
        elif polarity not in {"positive", "negative"}:
            errors.append(f"eval {case.get('id')} has invalid polarity: {polarity}")
        else:
            coverage[skill].add(polarity)
        for field in ("id", "prompt", "expected"):
            if not str(case.get(field, "")).strip():
                errors.append(f"eval case missing {field}: {case}")
    for skill, polarities in coverage.items():
        if polarities != {"positive", "negative"}:
            errors.append(f"skill {skill} needs positive and negative eval cases")

    for path in root.rglob("*"):
        if ".git" in path.parts or not path.is_file() or path.suffix not in TEXT_SUFFIXES:
            continue
        if PLACEHOLDER in path.read_text(encoding="utf-8", errors="ignore"):
            errors.append(f"template placeholder remains in {path.relative_to(root)}")
    return errors


def main() -> int:
    errors = validate_repository()
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("marketplace validation passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
