#!/usr/bin/env python3
"""Validate the stable core of a workbench handoff using the standard library."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


REQUIRED = {
    "schema",
    "stage",
    "status",
    "capturedAt",
    "authorization",
    "requirements",
    "evidence",
    "validation",
    "risks",
    "openQuestions",
}
ARRAY_FIELDS = {"requirements", "evidence", "validation", "risks", "openQuestions"}
RFC3339 = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)


def is_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not RFC3339.fullmatch(value):
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def validate_handoff(value: Any) -> list[str]:
    if not isinstance(value, dict):
        return ["handoff must be a JSON object"]
    errors: list[str] = []
    missing = sorted(REQUIRED - value.keys())
    if missing:
        errors.append(f"missing fields: {', '.join(missing)}")
    if value.get("schema") != "software-engineer-workbench/handoff-v1":
        errors.append("unsupported schema")
    if value.get("stage") not in {"analysis", "implementation", "review"}:
        errors.append("invalid stage")
    if value.get("status") not in {"complete", "partial", "blocked"}:
        errors.append("invalid status")
    if not is_timestamp(value.get("capturedAt")):
        errors.append("capturedAt must be an RFC 3339 timestamp with a timezone")
    authorization = value.get("authorization")
    if not isinstance(authorization, dict):
        errors.append("authorization must be an object")
    else:
        if not isinstance(authorization.get("localEdits"), bool):
            errors.append("authorization.localEdits must be boolean")
        external_writes = authorization.get("externalWrites")
        if not isinstance(external_writes, list):
            errors.append("authorization.externalWrites must be an array")
        elif not all(isinstance(item, str) for item in external_writes):
            errors.append("authorization.externalWrites items must be strings")
    for field in ARRAY_FIELDS:
        if not isinstance(value.get(field), list):
            errors.append(f"{field} must be an array")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("path", nargs="?", type=Path)
    args = parser.parse_args()
    raw = args.path.read_text(encoding="utf-8") if args.path else sys.stdin.read()
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"invalid JSON: {exc}", file=sys.stderr)
        return 1
    errors = validate_handoff(value)
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("handoff validation passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
