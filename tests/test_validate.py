from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from validate import (  # noqa: E402
    NAME,
    SEMVER,
    parse_frontmatter,
    parse_openai_agent_metadata,
    resolve_inside,
    strict_json_loads,
    validate_repository,
    validate_workflow,
)


class ValidationTests(unittest.TestCase):
    def test_repository_is_valid(self) -> None:
        self.assertEqual(validate_repository(ROOT), [])

    def test_identity_patterns(self) -> None:
        self.assertIsNotNone(NAME.fullmatch("software-engineer-workbench"))
        self.assertIsNone(NAME.fullmatch("Example Capability"))
        self.assertIsNotNone(SEMVER.fullmatch("1.2.3"))
        self.assertIsNone(SEMVER.fullmatch("1.2"))

    def test_paths_cannot_escape_repository(self) -> None:
        self.assertIsNone(resolve_inside(ROOT, "../outside"))
        self.assertEqual(resolve_inside(ROOT, "plugins").name, "plugins")

    def test_skill_frontmatter(self) -> None:
        skill = next(ROOT.glob("plugins/*/skills/*/SKILL.md"))
        metadata = parse_frontmatter(skill)
        self.assertEqual(metadata["name"], skill.parent.name)
        self.assertTrue(metadata["description"])

    def test_codex_skill_metadata_is_self_validating(self) -> None:
        skill_root = next(ROOT.glob("plugins/*/skills/*"))
        errors: list[str] = []
        metadata = parse_openai_agent_metadata(
            skill_root / "agents/openai.yaml", errors
        )
        self.assertEqual(errors, [])
        self.assertIn(f"${skill_root.name}", metadata["default_prompt"])

    def test_duplicate_json_properties_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "duplicate JSON property: id"):
            strict_json_loads('{"id": "one", "id": "two"}')

    def test_github_fallback_uses_pull_request_three_dot_diff(self) -> None:
        guide = (
            ROOT
            / "plugins/software-engineer-workbench/skills/review-pull-request"
            / "references/provider-access.md"
        ).read_text(encoding="utf-8")
        self.assertIn('"$BASE_SHA...$HEAD_SHA"', guide)
        self.assertNotIn('"$BASE_SHA" "$HEAD_SHA"', guide)
        self.assertIn("git --no-pager diff --no-ext-diff --no-textconv", guide)
        self.assertIn("commits(first: 100, after: $endCursor)", guide)
        self.assertIn("Reconcile the number of unique returned commit OIDs", guide)
        self.assertIn("private ephemeral review cache", guide)
        self.assertIn("Never\nwrite objects or FETCH_HEAD into the target repository", guide)

    def test_local_commit_contract_disables_untrusted_git_programs(self) -> None:
        skill = (
            ROOT
            / "plugins/software-engineer-workbench/skills"
            / "implement-engineering-ticket/SKILL.md"
        ).read_text(encoding="utf-8")
        for setting in (
            "core.hooksPath",
            "core.fsmonitor",
            "commit.gpgSign",
            "check-attr filter",
            "add --",
            "--staging-targets",
            "deleted tracked directory",
            "finally-style",
        ):
            self.assertIn(setting, skill)

    def test_handoff_docs_do_not_treat_validation_as_authentication(self) -> None:
        contract = (
            ROOT
            / "plugins/software-engineer-workbench/references/workbench-contract.md"
        ).read_text(encoding="utf-8")
        self.assertIn("proves only contract structure and transition invariants", contract)
        self.assertIn("neither\nauthenticates a grant nor proves that evidence is true", contract)
        self.assertIn("keep an existing pattern or\nremove it", contract)

    def test_workflow_contract(self) -> None:
        path = ROOT / "plugins/software-engineer-workbench/workflow.json"
        workflow = json.loads(path.read_text(encoding="utf-8"))
        errors: list[str] = []
        self.assertEqual(
            validate_workflow("software-engineer-workbench", workflow, errors),
            "run-engineering-workflow",
        )
        self.assertEqual(errors, [])

    def test_duplicate_workflow_stage_is_rejected(self) -> None:
        path = ROOT / "plugins/software-engineer-workbench/workflow.json"
        workflow = json.loads(path.read_text(encoding="utf-8"))
        workflow["stages"].append(dict(workflow["stages"][0]))
        errors: list[str] = []
        validate_workflow("software-engineer-workbench", workflow, errors)
        self.assertIn("software-engineer-workbench: workflow stage IDs must be unique", errors)

    def test_feedback_loop_must_reference_known_stages(self) -> None:
        path = ROOT / "plugins/software-engineer-workbench/workflow.json"
        workflow = json.loads(path.read_text(encoding="utf-8"))
        workflow["feedbackLoops"][0]["to"] = "missing-stage"
        errors: list[str] = []
        validate_workflow("software-engineer-workbench", workflow, errors)
        self.assertIn(
            "software-engineer-workbench: feedback loop references unknown stage "
            "'review'->'missing-stage'",
            errors,
        )

    def test_handoff_cannot_drop_evidence(self) -> None:
        path = ROOT / "plugins/software-engineer-workbench/workflow.json"
        workflow = json.loads(path.read_text(encoding="utf-8"))
        workflow["handoff"]["requiredFields"].remove("evidence")
        errors: list[str] = []
        validate_workflow("software-engineer-workbench", workflow, errors)
        self.assertIn(
            "software-engineer-workbench: handoff requiredFields must include the portable handoff contract",
            errors,
        )

    def test_workflow_validator_rejects_schema_divergence(self) -> None:
        path = ROOT / "plugins/software-engineer-workbench/workflow.json"
        valid = json.loads(path.read_text(encoding="utf-8"))

        missing_loops = copy.deepcopy(valid)
        del missing_loops["feedbackLoops"]

        numeric_stage_fields = copy.deepcopy(valid)
        numeric_stage_fields["stages"][0]["purpose"] = 1
        numeric_stage_fields["stages"][0]["gate"] = 2
        numeric_stage_fields["stages"][0]["produces"] = [3]

        duplicate_status = copy.deepcopy(valid)
        duplicate_status["handoff"]["statusValues"] = [
            "complete",
            "partial",
            "partial",
        ]

        unknown_property = copy.deepcopy(valid)
        unknown_property["unexpected"] = True

        for label, workflow in (
            ("missing feedbackLoops", missing_loops),
            ("numeric stage fields", numeric_stage_fields),
            ("duplicate handoff status", duplicate_status),
            ("unknown root property", unknown_property),
        ):
            with self.subTest(label=label):
                errors: list[str] = []
                validate_workflow("software-engineer-workbench", workflow, errors)
                self.assertTrue(errors)


    def test_workflow_and_handoff_required_fields_match(self) -> None:
        workflow_path = ROOT / "plugins/software-engineer-workbench/workflow.json"
        handoff_path = (
            ROOT
            / "plugins/software-engineer-workbench/schemas/handoff.schema.json"
        )
        workflow = json.loads(workflow_path.read_text(encoding="utf-8"))
        handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
        self.assertEqual(
            set(workflow["handoff"]["requiredFields"]),
            set(handoff["required"]),
        )
        loop = next(
            item
            for item in workflow["feedbackLoops"]
            if item["from"] == "review" and item["to"] == "implement"
        )
        schema_limit = handoff["properties"]["loopState"]["properties"][
            "reviewToImplementAttempts"
        ]["maximum"]
        self.assertEqual(loop["limit"], schema_limit)

    def test_workflow_stage_result_schema_requires_each_stage_once(self) -> None:
        handoff_path = (
            ROOT
            / "plugins/software-engineer-workbench/schemas/handoff.schema.json"
        )
        handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
        workflow_rule = next(
            rule
            for rule in handoff["allOf"]
            if rule.get("if", {}).get("properties", {}).get("stage")
            == {"const": "workflow"}
            and rule.get("if", {}).get("required") == ["stage"]
        )
        constraints = workflow_rule["then"]["properties"]["stageResults"][
            "allOf"
        ]
        prefix_items = workflow_rule["then"]["properties"]["stageResults"][
            "prefixItems"
        ]
        stage_ids = {
            constraint["contains"]["properties"]["id"]["const"]
            for constraint in constraints
            if constraint.get("minContains") == 1
            and constraint.get("maxContains") == 1
        }
        self.assertEqual(
            stage_ids,
            {
                "resolve-context",
                "analyze-ticket",
                "implement",
                "verify",
                "review",
                "capture-learning",
                "handoff",
            },
        )
        self.assertEqual(
            [item["properties"]["id"]["const"] for item in prefix_items],
            [
                "resolve-context",
                "analyze-ticket",
                "implement",
                "verify",
                "review",
                "capture-learning",
                "handoff",
            ],
        )

    def test_stage_result_schema_encodes_valid_disposition_gate_pairs(self) -> None:
        handoff_path = (
            ROOT
            / "plugins/software-engineer-workbench/schemas/handoff.schema.json"
        )
        handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
        pairs = {
            (
                rule["properties"]["disposition"]["const"],
                rule["properties"]["gateStatus"]["const"],
            )
            for rule in handoff["$defs"]["stageResult"]["oneOf"]
        }
        self.assertEqual(
            pairs,
            {
                ("complete", "passed"),
                ("partial", "failed"),
                ("partial", "unavailable"),
                ("blocked", "failed"),
                ("blocked", "unavailable"),
                ("not-applicable", "not-applicable"),
            },
        )

    def test_handoff_schema_internal_references_resolve(self) -> None:
        handoff_path = (
            ROOT
            / "plugins/software-engineer-workbench/schemas/handoff.schema.json"
        )
        handoff = json.loads(handoff_path.read_text(encoding="utf-8"))

        def walk(value):
            if isinstance(value, dict):
                reference = value.get("$ref")
                if isinstance(reference, str) and reference.startswith("#/"):
                    target = handoff
                    for raw_part in reference[2:].split("/"):
                        part = raw_part.replace("~1", "/").replace("~0", "~")
                        self.assertIn(part, target, reference)
                        target = target[part]
                for nested in value.values():
                    walk(nested)
            elif isinstance(value, list):
                for nested in value:
                    walk(nested)

        walk(handoff)

    def test_handoff_schema_represents_hosted_review_identity(self) -> None:
        handoff_path = (
            ROOT
            / "plugins/software-engineer-workbench/schemas/handoff.schema.json"
        )
        handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
        repository = handoff["properties"]["repository"]["anyOf"][1]
        review_context = handoff["properties"]["reviewContext"]
        self.assertIn("immutableId", repository["properties"])
        self.assertIn("subject", review_context["required"])
        self.assertEqual(
            handoff["properties"]["reviewEvidence"]["items"]["$ref"],
            "#/$defs/reviewEvidence",
        )
        self.assertEqual(
            handoff["$defs"]["implementationArtifact"]["properties"]["kind"][
                "const"
            ],
            "implementation-result",
        )
        self.assertEqual(
            set(handoff["$defs"]["reviewEvidence"]["properties"]["kind"]["enum"]),
            {"pull-request", "commits", "diff", "discussions", "checks"},
        )


if __name__ == "__main__":
    unittest.main()
