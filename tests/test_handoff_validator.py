from __future__ import annotations

import copy
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import ModuleType


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (
    ROOT
    / "plugins/software-engineer-workbench/skills/run-engineering-workflow"
    / "scripts/validate_handoff.py"
)
PLUGIN_ROOT = ROOT / "plugins/software-engineer-workbench"
MODULE = ModuleType("validate_handoff")
MODULE.__file__ = str(SCRIPT)
exec(compile(SCRIPT.read_text(encoding="utf-8"), str(SCRIPT), "exec"), MODULE.__dict__)


def valid_handoff() -> dict:
    return {
        "schema": "software-engineer-workbench/handoff-v2",
        "runId": "12345678-1234-1234-1234-123456789abc",
        "stage": "workflow",
        "status": "complete",
        "capturedAt": "2026-08-11T10:00:00Z",
        "outcome": "Requested workflow stages completed.",
        "artifacts": [{"id": "artifact-1", "kind": "summary"}],
        "stageResults": [
            {
                "id": stage_id,
                "disposition": (
                    "not-applicable"
                    if stage_id in {"analyze-ticket", "implement", "review"}
                    else "complete"
                ),
                "gateStatus": (
                    "not-applicable"
                    if stage_id in {"analyze-ticket", "implement", "review"}
                    else "passed"
                ),
                "artifacts": [],
                "summary": f"{stage_id} disposition recorded",
            }
            for stage_id in (
                "resolve-context",
                "analyze-ticket",
                "implement",
                "verify",
                "review",
                "capture-learning",
                "handoff",
            )
        ],
        "learning": {"status": "none", "records": []},
        "authorization": {
            "localEdits": False,
            "localEditScope": [],
            "localCommit": False,
            "externalWrites": [],
            "grantReference": "current user request",
        },
        "requirements": [],
        "evidence": [
            {
                "id": "E-1",
                "kind": "diff",
                "source": "local git diff",
                "observedAt": "2026-08-11T10:00:00Z",
                "baseSha": "a" * 40,
                "headSha": "b" * 40,
                "claim": "Observed result",
            }
        ],
        "decisions": [],
        "validation": [
            {
                "id": "V-1",
                "required": True,
                "status": "passed",
                "summary": "Unit tests passed",
                "command": "python3 -m unittest",
                "workingDirectory": "/workspace/example",
                "exitCode": 0,
                "result": "All selected tests passed.",
            }
        ],
        "risks": [],
        "openQuestions": [],
        "loopState": {"reviewToImplementAttempts": 0},
        "nextAction": None,
    }


def local_repository() -> dict:
    return {
        "provider": "local",
        "canonicalId": "/workspace/example",
        "observedAt": "2026-08-11T10:00:00Z",
        "baseSha": "a" * 40,
        "headSha": "b" * 40,
    }


def finding_record(
    finding_id: str = "F-1",
    *,
    severity: str = "P1",
    blocking: bool = True,
    resolved: bool = False,
    summary: str = "Confirmed correctness defect",
) -> dict:
    return {
        "id": finding_id,
        "severity": severity,
        "confidence": "high",
        "blocking": blocking,
        "resolved": resolved,
        "summary": summary,
        "impact": "The observed behavior can produce an incorrect result.",
        "trigger": "Exercise the affected path under the recorded condition.",
        "headSha": "b" * 40,
        "path": "src/example.py",
        "line": 1,
        "remediation": "Apply the smallest scoped correction and regression test.",
    }


def review_context(base_sha: str = "a" * 40, head_sha: str = "b" * 40) -> dict:
    return {
        "reviewer": "fresh-review-context",
        "independentFromImplementation": True,
        "baseSha": base_sha,
        "headSha": head_sha,
        "surfaces": {
            "diff": "complete",
            "commits": "complete",
            "discussions": "complete",
            "checks": "complete",
        },
        "evidenceIds": ["E-1"],
        "subject": {
            "kind": "local-diff",
            "id": f"{base_sha}...{head_sha}",
            "url": None,
            "updatedAt": "2026-08-11T10:00:00Z",
        },
    }


def hosted_review_evidence(
    base_sha: str = "a" * 40, head_sha: str = "b" * 40
) -> list[dict]:
    return [
        {
            "id": f"E-{kind}",
            "kind": kind,
            "source": f"https://github.com/acme/mobile-app/pull/37?surface={kind}",
            "observedAt": "2026-08-11T10:00:00Z",
            "baseSha": base_sha,
            "headSha": head_sha,
        }
        for kind in ("pull-request", "commits", "diff", "discussions", "checks")
    ]


def local_review_evidence(
    base_sha: str = "a" * 40, head_sha: str = "b" * 40
) -> list[dict]:
    return [
        {
            "id": "E-1",
            "kind": "diff",
            "source": "local git diff",
            "observedAt": "2026-08-11T10:00:00Z",
            "baseSha": base_sha,
            "headSha": head_sha,
        }
    ]


def implementation_artifact(
    paths: list[str] | None = None,
    base_sha: str = "a" * 40,
    head_sha: str = "a" * 40,
) -> dict:
    return {
        "id": "implementation-result-1",
        "kind": "implementation-result",
        "representation": "working-tree-diff",
        "baseSha": base_sha,
        "headSha": head_sha,
        "identity": "sha256:" + "1" * 64,
        "paths": paths or ["src/example.py"],
    }


def github_review_context(
    base_sha: str = "a" * 40, head_sha: str = "b" * 40
) -> dict:
    value = review_context(base_sha, head_sha)
    value["evidenceIds"] = [item["id"] for item in hosted_review_evidence()]
    value["subject"] = {
        "kind": "pull-request",
        "id": "37",
        "url": "https://github.com/acme/mobile-app/pull/37",
        "updatedAt": "2026-08-11T10:00:00Z",
    }
    return value


def set_stage_result(
    value: dict, stage_id: str, disposition: str, gate_status: str
) -> None:
    result = next(item for item in value["stageResults"] if item["id"] == stage_id)
    result["disposition"] = disposition
    result["gateStatus"] = gate_status


class HandoffValidationTests(unittest.TestCase):
    def test_valid_handoff(self) -> None:
        self.assertEqual(MODULE.validate_handoff(valid_handoff()), [])

    def test_analysis_readiness_is_separate_from_execution_status(self) -> None:
        value = valid_handoff()
        value.update(
            {
                "stage": "analysis",
                "readiness": "needs-input",
                "requirements": [{"id": "AC-1", "status": "open"}],
            }
        )
        set_stage_result(value, "analyze-ticket", "complete", "passed")
        self.assertEqual(MODULE.validate_handoff(value), [])
        del value["readiness"]
        self.assertIn(
            "analysis handoffs require readiness",
            MODULE.validate_handoff(value),
        )

    def test_local_edit_authority_requires_a_scope(self) -> None:
        value = valid_handoff()
        value["authorization"]["localEdits"] = True
        self.assertIn(
            "authorization.localEditScope must be non-empty for local edits or commits",
            MODULE.validate_handoff(value),
        )
        value["authorization"]["localEditScope"] = ["src/**", "tests/**"]
        value["repository"] = local_repository()
        self.assertEqual(MODULE.validate_handoff(value), [])

    def test_scope_must_be_empty_without_local_edit_authority(self) -> None:
        value = valid_handoff()
        value["authorization"]["localEditScope"] = ["src/**"]
        self.assertIn(
            "authorization.localEditScope must be empty without local edit or commit authority",
            MODULE.validate_handoff(value),
        )

    def test_scope_rejects_broad_or_escaping_paths(self) -> None:
        for scope in (
            "/",
            "../src",
            "src/../secrets",
            "src//private",
            "src/",
            "**",
            "C:\\repo",
        ):
            with self.subTest(scope=scope):
                value = valid_handoff()
                value["authorization"].update(
                    {"localEdits": True, "localEditScope": [scope]}
                )
                self.assertIn(
                    "authorization.localEditScope must contain unique safe "
                    "repository-relative paths",
                    MODULE.validate_handoff(value),
                )

    def test_local_commit_requires_scope_and_current_grant_reference(self) -> None:
        value = valid_handoff()
        value["authorization"].update(
            {"localCommit": True, "grantReference": None}
        )
        errors = MODULE.validate_handoff(value)
        self.assertIn(
            "authorization.localEditScope must be non-empty for local edits or commits",
            errors,
        )
        self.assertIn(
            "authorization.grantReference is required for local edits or commits",
            errors,
        )

    def test_external_writes_are_not_supported(self) -> None:
        value = valid_handoff()
        value["authorization"]["externalWrites"] = ["push"]
        self.assertIn(
            "authorization.externalWrites must be empty",
            MODULE.validate_handoff(value),
        )

    def test_authorization_shape_is_strict(self) -> None:
        value = valid_handoff()
        value["authorization"]["localEdits"] = "no"
        value["authorization"]["externalWrites"] = "none"
        value["authorization"]["unexpected"] = True
        errors = MODULE.validate_handoff(value)
        self.assertIn("authorization.localEdits must be boolean", errors)
        self.assertIn("authorization.externalWrites must be an array", errors)
        self.assertIn("unknown authorization fields: unexpected", errors)

    def test_captured_at_must_be_a_timezone_aware_timestamp(self) -> None:
        value = valid_handoff()
        value["capturedAt"] = 42
        self.assertIn(
            "capturedAt must be an RFC 3339 timestamp with a timezone",
            MODULE.validate_handoff(value),
        )
        value["capturedAt"] = "2026-08-11 10:00:00+00:00"
        self.assertIn(
            "capturedAt must be an RFC 3339 timestamp with a timezone",
            MODULE.validate_handoff(value),
        )

    def test_partial_or_blocked_handoff_requires_next_action(self) -> None:
        for status in ("partial", "blocked"):
            with self.subTest(status=status):
                value = valid_handoff()
                value["status"] = status
                value["nextAction"] = None
                self.assertIn(
                    "partial or blocked handoffs require nextAction",
                    MODULE.validate_handoff(value),
                )

    def test_complete_handoff_enforces_evidence_and_blocking_state(self) -> None:
        value = valid_handoff()
        value["evidence"] = []
        value["risks"] = [
            {"id": "R-1", "summary": "Unresolved data loss risk", "blocking": True}
        ]
        errors = MODULE.validate_handoff(value)
        self.assertIn("complete handoffs require non-empty evidence", errors)
        self.assertIn("complete handoffs cannot contain blocking risks", errors)

    def test_complete_handoff_rejects_failed_gates(self) -> None:
        value = valid_handoff()
        value["requirements"] = [{"id": "AC-1", "status": "unmet"}]
        value["validation"][0]["status"] = "failed"
        value["validation"][0]["exitCode"] = 1
        value["validation"][0]["result"] = "The required test failed."
        value["findings"] = [finding_record()]
        errors = MODULE.validate_handoff(value)
        self.assertIn(
            "complete handoffs require all required validation to pass",
            errors,
        )
        self.assertIn(
            "complete handoffs cannot contain unresolved blocking findings",
            errors,
        )
        self.assertIn(
            "complete delivery handoffs cannot contain unmet or unverified requirements",
            errors,
        )

    def test_complete_workflow_requires_stage_results_and_learning_disposition(self) -> None:
        value = valid_handoff()
        value["stageResults"][3]["gateStatus"] = "unavailable"
        value["learning"] = {"status": "not-evaluated", "records": []}
        errors = MODULE.validate_handoff(value)
        self.assertIn(
            "complete handoffs require every applicable stage gate to pass",
            errors,
        )
        self.assertIn(
            "complete workflow handoffs must evaluate learning",
            errors,
        )

    def test_stage_result_disposition_and_gate_must_be_consistent(self) -> None:
        for disposition, gate_status in (
            ("complete", "not-applicable"),
            ("not-applicable", "passed"),
            ("partial", "passed"),
        ):
            with self.subTest(disposition=disposition, gate_status=gate_status):
                value = valid_handoff()
                set_stage_result(
                    value, "analyze-ticket", disposition, gate_status
                )
                self.assertIn(
                    "stageResults disposition and gateStatus are inconsistent",
                    MODULE.validate_handoff(value),
                )

    def test_workflow_handoff_requires_every_declared_stage_once(self) -> None:
        value = valid_handoff()
        value["status"] = "blocked"
        value["nextAction"] = "Provide missing evidence."
        value["stageResults"].pop()
        self.assertIn(
            "workflow handoffs require one result for every stage",
            MODULE.validate_handoff(value),
        )

    def test_stage_results_follow_workflow_order(self) -> None:
        value = valid_handoff()
        value["stageResults"].reverse()
        self.assertIn(
            "stageResults must follow workflow stage order",
            MODULE.validate_handoff(value),
        )

    def test_loop_attempts_are_bounded_and_resumable(self) -> None:
        value = valid_handoff()
        value["loopState"]["reviewToImplementAttempts"] = 3
        self.assertIn(
            "loopState.reviewToImplementAttempts must be 0..2",
            MODULE.validate_handoff(value),
        )

    def test_complete_implementation_requires_changes(self) -> None:
        value = valid_handoff()
        value["stage"] = "implementation"
        set_stage_result(value, "implement", "complete", "passed")
        self.assertIn(
            "complete implementation handoffs require changes",
            MODULE.validate_handoff(value),
        )
        value["authorization"].update(
            {"localEdits": True, "localEditScope": ["src/**"]}
        )
        value["repository"] = local_repository()
        value["repository"]["headSha"] = value["repository"]["baseSha"]
        value["requirements"] = [{"id": "AC-1", "status": "met"}]
        value["changes"] = [
            {
                "path": "src/example.py",
                "requirementIds": ["AC-1"],
                "summary": "Implement the confirmed requirement",
            }
        ]
        value["artifacts"].append(implementation_artifact())
        self.assertEqual(MODULE.validate_handoff(value), [])

    def test_change_paths_must_remain_inside_authorized_scope(self) -> None:
        value = valid_handoff()
        value["authorization"].update(
            {"localEdits": True, "localEditScope": ["src/payments/**"]}
        )
        value["repository"] = local_repository()
        value["requirements"] = [{"id": "AC-1", "status": "met"}]
        value["changes"] = [
            {
                "path": "src/admin/secrets.py",
                "requirementIds": ["AC-1"],
                "summary": "Out-of-scope edit",
            }
        ]
        self.assertIn(
            "change path is outside localEditScope: src/admin/secrets.py",
            MODULE.validate_handoff(value),
        )

    def test_scope_globs_are_path_segment_aware(self) -> None:
        value = valid_handoff()
        value["authorization"].update(
            {"localEdits": True, "localEditScope": ["src/*"]}
        )
        value["repository"] = local_repository()
        value["requirements"] = [{"id": "AC-1", "status": "met"}]
        value["changes"] = [
            {
                "path": "src/private/key.txt",
                "requirementIds": ["AC-1"],
                "summary": "Nested change",
            }
        ]
        self.assertIn(
            "change path is outside localEditScope: src/private/key.txt",
            MODULE.validate_handoff(value),
        )
        value["authorization"]["localEditScope"] = ["src/**"]
        self.assertEqual(MODULE.validate_handoff(value), [])

    def test_changes_must_reference_unique_declared_requirements(self) -> None:
        value = valid_handoff()
        value["authorization"].update(
            {"localEdits": True, "localEditScope": ["src/**"]}
        )
        value["repository"] = local_repository()
        value["requirements"] = [
            {"id": "AC-1", "status": "met"},
            {"id": "AC-1", "status": "met"},
        ]
        value["changes"] = [
            {
                "path": "src/example.py",
                "requirementIds": ["AC-NONEXISTENT"],
                "summary": "Invalid traceability reference",
            }
        ]
        errors = MODULE.validate_handoff(value)
        self.assertIn("requirements IDs must be unique", errors)
        self.assertIn(
            "changes reference unknown requirement IDs: AC-NONEXISTENT",
            errors,
        )

    def test_change_can_map_to_a_selected_finding(self) -> None:
        value = valid_handoff()
        value["authorization"].update(
            {"localEdits": True, "localEditScope": ["src/**"]}
        )
        value["repository"] = local_repository()
        value["findings"] = [
            finding_record(
                severity="P2",
                blocking=False,
                resolved=True,
                summary="Selected review finding was remediated",
            )
        ]
        value["changes"] = [
            {
                "path": "src/example.py",
                "findingIds": ["F-1"],
                "summary": "Remediate the selected finding",
            }
        ]
        self.assertEqual(MODULE.validate_handoff(value), [])
        value["changes"][0]["findingIds"] = ["F-NONEXISTENT"]
        self.assertIn(
            "changes reference unknown finding IDs: F-NONEXISTENT",
            MODULE.validate_handoff(value),
        )

    def test_change_requires_requirement_or_finding_mapping(self) -> None:
        value = valid_handoff()
        value["authorization"].update(
            {"localEdits": True, "localEditScope": ["src/**"]}
        )
        value["repository"] = local_repository()
        value["changes"] = [
            {"path": "src/example.py", "summary": "Unmapped change"}
        ]
        self.assertIn(
            "changes must map to requirementIds or findingIds",
            MODULE.validate_handoff(value),
        )

    def test_typed_record_ids_are_unique(self) -> None:
        value = valid_handoff()
        value["validation"].append(copy.deepcopy(value["validation"][0]))
        value["findings"] = [
            finding_record(
                severity="P2", blocking=False, summary="First finding"
            ),
            finding_record(
                severity="P3", blocking=False, summary="Duplicate finding"
            ),
        ]
        value["risks"] = [
            {"id": "R-1", "summary": "First risk", "blocking": False},
            {"id": "R-1", "summary": "Duplicate risk", "blocking": False},
        ]
        errors = MODULE.validate_handoff(value)
        self.assertIn("validation IDs must be unique", errors)
        self.assertIn("findings IDs must be unique", errors)
        self.assertIn("risks IDs must be unique", errors)

    def test_bitbucket_repository_requires_uuid(self) -> None:
        value = valid_handoff()
        value["repository"] = {
            "provider": "bitbucket",
            "canonicalId": "acme/mobile-app",
            "observedAt": "2026-08-11T10:00:00Z",
        }
        self.assertIn(
            "repository.uuid is required for Bitbucket",
            MODULE.validate_handoff(value),
        )
        value["repository"]["uuid"] = "{12345678-1234-1234-1234-123456789abc}"
        self.assertEqual(MODULE.validate_handoff(value), [])

    def test_optional_fields_follow_the_schema_shape(self) -> None:
        value = valid_handoff()
        value["findings"] = "none"
        value["workItem"] = "APP-1"
        value["next"] = "review"
        value["unexpected"] = True
        errors = MODULE.validate_handoff(value)
        self.assertIn("findings must be an array", errors)
        self.assertIn("workItem must be an object or null", errors)
        self.assertIn("next must be an object or null", errors)
        self.assertIn("unknown fields: unexpected", errors)

    def test_valid_input_is_not_mutated(self) -> None:
        value = valid_handoff()
        original = copy.deepcopy(value)
        MODULE.validate_handoff(value)
        self.assertEqual(value, original)

    def test_duplicate_handoff_json_properties_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "duplicate JSON property: status"):
            MODULE.strict_json_loads(
                '{"status":"complete","status":"blocked"}'
            )

    def test_transition_cannot_reset_loop_or_change_run(self) -> None:
        previous = valid_handoff()
        previous["loopState"]["reviewToImplementAttempts"] = 1
        current = copy.deepcopy(previous)
        current["runId"] = "87654321-4321-4321-4321-cba987654321"
        current["loopState"]["reviewToImplementAttempts"] = 0
        errors = MODULE.validate_transition(previous, current)
        self.assertIn("handoff transition cannot change runId", errors)
        self.assertIn("handoff transition cannot reset loop attempts", errors)

    def test_transition_cannot_broaden_local_authority(self) -> None:
        previous = valid_handoff()
        current = copy.deepcopy(previous)
        current["authorization"].update(
            {"localEdits": True, "localEditScope": ["src/**"]}
        )
        errors = MODULE.validate_transition(previous, current)
        self.assertIn("handoff transition cannot broaden localEdits", errors)
        self.assertIn("handoff transition cannot broaden localEditScope", errors)

    def test_transition_preserves_grant_and_repository_identity(self) -> None:
        previous = valid_handoff()
        previous["repository"] = local_repository()
        current = copy.deepcopy(previous)
        current["authorization"]["grantReference"] = "different grant"
        current["repository"].update(
            {
                "canonicalId": "/workspace/other",
                "baseSha": "c" * 40,
                "headSha": "d" * 40,
            }
        )
        errors = MODULE.validate_transition(previous, current)
        self.assertIn("handoff transition cannot change grantReference", errors)
        self.assertIn(
            "handoff transition cannot change repository.canonicalId", errors
        )
        self.assertIn("handoff transition cannot change repository.baseSha", errors)
        self.assertIn(
            "handoff transition can change repository.headSha only after an authorized implementation commit",
            errors,
        )

    def test_transition_freezes_optional_identity_fields_and_head_authority(self) -> None:
        previous = valid_handoff()
        previous["repository"] = {
            "provider": "github",
            "canonicalId": "acme/mobile-app",
            "immutableId": "R_kgDOExample",
            "url": None,
            "observedAt": "2026-08-11T10:00:00Z",
            "baseSha": "a" * 40,
            "headSha": "b" * 40,
        }
        current = copy.deepcopy(previous)
        current["repository"]["url"] = "https://bitbucket.org/evil/mobile-app"
        current["repository"]["headSha"] = "c" * 40
        current["stage"] = "implementation"
        errors = MODULE.validate_transition(previous, current)
        self.assertIn("handoff transition cannot change repository.url", errors)
        self.assertIn(
            "handoff transition can change repository.headSha only after an authorized implementation commit",
            errors,
        )

    def test_transition_allows_repository_resolution_and_implementation_head(self) -> None:
        previous = valid_handoff()
        previous["authorization"].update(
            {
                "localEdits": True,
                "localEditScope": ["src/**"],
                "localCommit": True,
            }
        )
        current = copy.deepcopy(previous)
        current["repository"] = local_repository()
        self.assertEqual(MODULE.validate_transition(previous, current), [])

        previous = copy.deepcopy(current)
        current = copy.deepcopy(previous)
        current["stage"] = "implementation"
        current["repository"]["headSha"] = "c" * 40
        current["requirements"] = [{"id": "AC-1", "status": "met"}]
        current["changes"] = [
            {
                "path": "src/example.py",
                "requirementIds": ["AC-1"],
                "summary": "Commit the authorized implementation",
            }
        ]
        set_stage_result(current, "implement", "complete", "passed")
        self.assertEqual(MODULE.validate_transition(previous, current), [])

    def test_transition_cli_accepts_stdin_envelope(self) -> None:
        previous = valid_handoff()
        previous["stage"] = "review"
        previous["status"] = "partial"
        previous["nextAction"] = "Apply the confirmed blocking finding locally."
        previous["findings"] = [finding_record()]
        previous["authorization"].update(
            {"localEdits": True, "localEditScope": ["src/**"]}
        )
        previous["repository"] = local_repository()
        current = copy.deepcopy(previous)
        current["stage"] = "implementation"
        current["capturedAt"] = "2026-08-11T10:01:00Z"
        current["loopState"]["reviewToImplementAttempts"] = 1
        result = subprocess.run(
            ["python3", str(SCRIPT), "--transition"],
            input=json.dumps({"previous": previous, "current": current}),
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_review_return_must_consume_exactly_one_loop_attempt(self) -> None:
        previous = valid_handoff()
        previous["stage"] = "review"
        previous["findings"] = [finding_record(summary="Confirmed defect")]
        current = copy.deepcopy(previous)
        current["stage"] = "implementation"
        current["authorization"].update(
            {"localEdits": True, "localEditScope": ["src/**"]}
        )
        self.assertIn(
            "review-to-implementation transition must increment loop attempts",
            MODULE.validate_transition(previous, current),
        )

    def test_workflow_handoffs_cannot_hide_feedback_transition(self) -> None:
        previous = valid_handoff()
        previous["status"] = "partial"
        previous["nextAction"] = "Apply the selected finding."
        previous["authorization"].update(
            {"localEdits": True, "localEditScope": ["src/**"]}
        )
        previous["repository"] = local_repository()
        previous["findings"] = [finding_record(summary="Confirmed defect")]
        set_stage_result(previous, "review", "partial", "failed")

        current = copy.deepcopy(previous)
        current["requirements"] = [{"id": "AC-1", "status": "met"}]
        current["changes"] = [
            {
                "path": "src/fix.py",
                "findingIds": ["F-1"],
                "summary": "Apply the selected remediation",
            }
        ]
        set_stage_result(current, "implement", "complete", "passed")
        self.assertIn(
            "workflow handoffs cannot hide the required review-to-implementation transition",
            MODULE.validate_transition(previous, current),
        )

    def test_blocking_finding_resolution_requires_mapped_implementation(self) -> None:
        previous = valid_handoff()
        previous["status"] = "partial"
        previous["nextAction"] = "Apply the selected remediation."
        previous["findings"] = [finding_record()]
        current = copy.deepcopy(previous)
        current["findings"][0]["resolved"] = True
        self.assertIn(
            "blocking findings can resolve only in review after a mapped implementation remediation",
            MODULE.validate_transition(previous, current),
        )

        previous["stage"] = "implementation"
        previous["changes"] = [
            {
                "path": "src/example.py",
                "findingIds": ["F-1"],
                "summary": "Apply the selected remediation",
            }
        ]
        current = copy.deepcopy(previous)
        current["stage"] = "review"
        current["findings"][0]["resolved"] = True
        self.assertEqual(MODULE.validate_transition(previous, current), [])

    def test_validator_runs_from_an_installed_plugin_path_with_spaces(self) -> None:
        with tempfile.TemporaryDirectory(prefix="plugin install ") as tmp:
            installed = Path(tmp) / "Software Engineer Workbench"
            shutil.copytree(PLUGIN_ROOT, installed)
            script = (
                installed
                / "skills/run-engineering-workflow/scripts/validate_handoff.py"
            )
            result = subprocess.run(
                ["python3", str(script)],
                input=json.dumps(valid_handoff()),
                check=False,
                capture_output=True,
                text=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_review_complete_requires_full_revision_hashes(self) -> None:
        value = valid_handoff()
        value["stage"] = "review"
        set_stage_result(value, "review", "complete", "passed")
        value["findings"] = []
        value["repository"] = {
            "provider": "github",
            "canonicalId": "acme/mobile-app",
            "observedAt": "2026-08-11T10:00:00Z",
            "baseSha": "a" * 12,
            "headSha": "b" * 12,
        }
        value["reviewContext"] = review_context("a" * 12, "b" * 12)
        value["reviewEvidence"] = local_review_evidence("a" * 12, "b" * 12)
        errors = MODULE.validate_handoff(value)
        self.assertIn("repository.baseSha must be a commit hash or null", errors)
        self.assertIn(
            "complete review handoffs require pinned baseSha and headSha",
            errors,
        )

    def test_completed_review_stage_rejects_blockers_in_partial_workflow(self) -> None:
        value = valid_handoff()
        value["status"] = "partial"
        value["nextAction"] = "Resolve a later handoff blocker."
        set_stage_result(value, "review", "complete", "passed")
        value["repository"] = local_repository()
        value["reviewContext"] = review_context()
        value["reviewEvidence"] = local_review_evidence()
        value["findings"] = [
            finding_record(summary="Unresolved correctness defect")
        ]
        self.assertIn(
            "completed review stage cannot contain unresolved blocking findings",
            MODULE.validate_handoff(value),
        )

    def test_complete_review_requires_typed_snapshot_evidence(self) -> None:
        value = valid_handoff()
        value["stage"] = "review"
        set_stage_result(value, "review", "complete", "passed")
        value["repository"] = local_repository()
        value["reviewContext"] = review_context()
        value["reviewEvidence"] = local_review_evidence()
        value["findings"] = []
        self.assertEqual(MODULE.validate_handoff(value), [])

        value["reviewContext"]["surfaces"]["commits"] = "unavailable"
        value["reviewContext"]["evidenceIds"] = ["E-NOT-DECLARED"]
        errors = MODULE.validate_handoff(value)
        self.assertIn(
            "completed review stage requires every applicable review surface complete",
            errors,
        )
        self.assertIn(
            "reviewContext references unknown evidence IDs: E-NOT-DECLARED",
            errors,
        )

        value = valid_handoff()
        value["stage"] = "review"
        set_stage_result(value, "review", "complete", "passed")
        value["repository"] = local_repository()
        value["reviewContext"] = review_context()
        value["reviewEvidence"] = local_review_evidence() + [{"id": "BROKEN"}]
        value["findings"] = []
        self.assertIn(
            "review evidence BROKEN lacks typed snapshot fields",
            MODULE.validate_handoff(value),
        )

    def test_complete_hosted_review_requires_identity_and_all_surfaces(self) -> None:
        value = valid_handoff()
        value["stage"] = "review"
        set_stage_result(value, "review", "complete", "passed")
        value["repository"] = {
            "provider": "github",
            "canonicalId": "acme/mobile-app",
            "immutableId": "R_kgDOExample",
            "url": "https://github.com/acme/mobile-app",
            "observedAt": "2026-08-11T10:00:00Z",
            "baseSha": "a" * 40,
            "headSha": "b" * 40,
        }
        value["reviewEvidence"] = hosted_review_evidence()
        value["reviewContext"] = github_review_context()
        value["findings"] = []
        self.assertEqual(MODULE.validate_handoff(value), [])

        del value["repository"]["immutableId"]
        value["reviewContext"]["surfaces"]["commits"] = "not-applicable"
        value["reviewEvidence"] = [value["reviewEvidence"][2]]
        value["reviewContext"]["evidenceIds"] = ["E-diff"]
        errors = MODULE.validate_handoff(value)
        self.assertIn(
            "completed hosted review requires immutable repository identity",
            errors,
        )
        self.assertIn(
            "completed review stage requires every applicable review surface complete",
            errors,
        )
        self.assertIn(
            "completed hosted review requires typed evidence for every review surface",
            errors,
        )

    def test_complete_review_findings_match_reviewed_head(self) -> None:
        value = valid_handoff()
        value["stage"] = "review"
        set_stage_result(value, "review", "complete", "passed")
        value["repository"] = local_repository()
        value["reviewContext"] = review_context()
        value["reviewEvidence"] = local_review_evidence()
        value["findings"] = [
            finding_record(blocking=False, resolved=False)
        ]
        value["findings"][0]["headSha"] = "c" * 40
        self.assertIn(
            "completed review stage requires every finding headSha to match repository.headSha",
            MODULE.validate_handoff(value),
        )

    def test_complete_implementation_requires_revision_pair(self) -> None:
        value = valid_handoff()
        value["stage"] = "implementation"
        set_stage_result(value, "implement", "complete", "passed")
        value["authorization"].update(
            {"localEdits": True, "localEditScope": ["src/**"]}
        )
        value["repository"] = {
            "provider": "local",
            "canonicalId": "/workspace/example",
            "observedAt": "2026-08-11T10:00:00Z",
        }
        value["requirements"] = [{"id": "AC-1", "status": "met"}]
        value["changes"] = [
            {
                "path": "src/example.py",
                "requirementIds": ["AC-1"],
                "summary": "Implement the requirement",
            }
        ]
        self.assertIn(
            "completed implementation stage requires pinned baseSha and headSha",
            MODULE.validate_handoff(value),
        )
        value["repository"].update(
            {"baseSha": "a" * 40, "headSha": "a" * 40}
        )
        self.assertIn(
            "completed implementation stage requires one implementation-result artifact",
            MODULE.validate_handoff(value),
        )
        value["artifacts"].append(implementation_artifact())
        self.assertEqual(MODULE.validate_handoff(value), [])

    def test_completed_verify_stage_rejects_failed_required_check(self) -> None:
        value = valid_handoff()
        value["status"] = "partial"
        value["nextAction"] = "Run the required check successfully."
        value["validation"][0]["status"] = "failed"
        value["validation"][0]["exitCode"] = 1
        value["validation"][0]["result"] = "The required check failed."
        self.assertIn(
            "completed verify stage requires all required validation to pass",
            MODULE.validate_handoff(value),
        )

    def test_validation_records_require_reproducible_execution_details(self) -> None:
        value = valid_handoff()
        del value["validation"][0]["command"]
        del value["validation"][0]["workingDirectory"]
        del value["validation"][0]["exitCode"]
        del value["validation"][0]["result"]
        errors = MODULE.validate_handoff(value)
        self.assertTrue(
            any(error.startswith("missing validation fields:") for error in errors)
        )
        self.assertIn(
            "executed validation requires command, workingDirectory, and exitCode",
            errors,
        )

    def test_unbalanced_uuid_braces_are_rejected(self) -> None:
        value = valid_handoff()
        value["repository"] = {
            "provider": "bitbucket",
            "canonicalId": "acme/mobile-app",
            "uuid": "{12345678-1234-1234-1234-123456789abc",
            "observedAt": "2026-08-11T10:00:00Z",
        }
        self.assertIn(
            "repository.uuid must be a UUID string or null",
            MODULE.validate_handoff(value),
        )


if __name__ == "__main__":
    unittest.main()
