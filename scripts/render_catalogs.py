#!/usr/bin/env python3
"""Render Claude Code and Codex catalogs from marketplace.json."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def dumps(value: object) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False) + "\n"


def render(root: Path) -> dict[Path, str]:
    source = read_json(root / "marketplace.json")
    codex_plugins: list[dict[str, Any]] = []
    claude_plugins: list[dict[str, Any]] = []

    for entry in source["plugins"]:
        name = entry["name"]
        plugin_root = root / "plugins" / name
        codex_manifest = read_json(plugin_root / ".codex-plugin" / "plugin.json")
        claude_manifest = read_json(plugin_root / ".claude-plugin" / "plugin.json")
        relative_source = f"./plugins/{name}"

        codex_plugins.append(
            {
                "name": name,
                "source": {"source": "local", "path": relative_source},
                "policy": {
                    "installation": entry["installation"],
                    "authentication": entry["authentication"],
                },
                "category": entry["category"],
            }
        )
        claude_plugins.append(
            {
                "name": name,
                "source": relative_source,
                "description": claude_manifest["description"],
                "version": claude_manifest["version"],
                "author": claude_manifest["author"],
                "category": entry["category"],
                "keywords": codex_manifest.get("keywords", []),
            }
        )

    codex = {
        "name": source["name"],
        "interface": {"displayName": source["displayName"]},
        "plugins": codex_plugins,
    }
    claude = {
        "name": source["name"],
        "owner": source["owner"],
        "metadata": {"description": source["displayName"]},
        "plugins": claude_plugins,
    }
    return {
        root / ".agents" / "plugins" / "marketplace.json": dumps(codex),
        root / ".claude-plugin" / "marketplace.json": dumps(claude),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    root = args.root.resolve()
    outputs = render(root)
    stale: list[Path] = []

    for path, content in outputs.items():
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != content:
                stale.append(path)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        print(f"rendered {path.relative_to(root)}")

    if stale:
        for path in stale:
            print(f"stale generated catalog: {path}", file=sys.stderr)
        print("run: python3 scripts/render_catalogs.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
