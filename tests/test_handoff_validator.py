from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "plugins/software-engineer-workbench/scripts/validate_handoff.py"
SPEC = importlib.util.spec_from_file_location("validate_handoff", SCRIPT)
assert SPEC and SPEC.loader
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class HandoffValidationTests(unittest.TestCase):
    def test_valid_handoff(self) -> None:
        value = {
            "schema": "software-engineer-workbench/handoff-v1",
            "stage": "analysis",
            "status": "complete",
            "capturedAt": "2026-08-10T10:00:00Z",
            "authorization": {"localEdits": False, "externalWrites": []},
            "requirements": [],
            "evidence": [],
            "validation": [],
            "risks": [],
            "openQuestions": [],
        }
        self.assertEqual(MODULE.validate_handoff(value), [])

    def test_external_authority_shape_is_required(self) -> None:
        value = {
            "schema": "software-engineer-workbench/handoff-v1",
            "stage": "review",
            "status": "partial",
            "capturedAt": "2026-08-10T10:00:00Z",
            "authorization": {"localEdits": "no", "externalWrites": "none"},
            "requirements": [],
            "evidence": [],
            "validation": [],
            "risks": [],
            "openQuestions": [],
        }
        errors = MODULE.validate_handoff(value)
        self.assertIn("authorization.localEdits must be boolean", errors)
        self.assertIn("authorization.externalWrites must be an array", errors)

    def test_captured_at_must_be_a_timezone_aware_timestamp(self) -> None:
        value = {
            "schema": "software-engineer-workbench/handoff-v1",
            "stage": "analysis",
            "status": "complete",
            "capturedAt": 42,
            "authorization": {"localEdits": False, "externalWrites": []},
            "requirements": [],
            "evidence": [],
            "validation": [],
            "risks": [],
            "openQuestions": [],
        }
        self.assertIn(
            "capturedAt must be an RFC 3339 timestamp with a timezone",
            MODULE.validate_handoff(value),
        )
        value["capturedAt"] = "2026-08-10 10:00:00+00:00"
        self.assertIn(
            "capturedAt must be an RFC 3339 timestamp with a timezone",
            MODULE.validate_handoff(value),
        )

    def test_external_write_entries_must_be_strings(self) -> None:
        value = {
            "schema": "software-engineer-workbench/handoff-v1",
            "stage": "implementation",
            "status": "partial",
            "capturedAt": "2026-08-10T10:00:00Z",
            "authorization": {"localEdits": True, "externalWrites": [7]},
            "requirements": [],
            "evidence": [],
            "validation": [],
            "risks": [],
            "openQuestions": [],
        }
        self.assertIn(
            "authorization.externalWrites items must be strings",
            MODULE.validate_handoff(value),
        )
