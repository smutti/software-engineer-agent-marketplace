#!/usr/bin/env python3
"""Validate software-engineering handoffs without third-party dependencies."""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
import urllib.parse
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any


REQUIRED = {
    "schema",
    "runId",
    "stage",
    "status",
    "capturedAt",
    "outcome",
    "artifacts",
    "stageResults",
    "learning",
    "authorization",
    "requirements",
    "evidence",
    "decisions",
    "validation",
    "risks",
    "openQuestions",
    "loopState",
    "nextAction",
}
REFERENCE_ARRAYS = {
    "artifacts",
    "evidence",
    "decisions",
}
OPTIONAL_ARRAYS: set[str] = set()
OPTIONAL = {
    "workItem",
    "repository",
    "readiness",
    "findings",
    "changes",
    "reviewContext",
    "reviewEvidence",
    "next",
}
AUTHORIZATION_FIELDS = {
    "localEdits",
    "localEditScope",
    "localCommit",
    "externalWrites",
    "grantReference",
}
REPOSITORY_FIELDS = {
    "provider",
    "canonicalId",
    "immutableId",
    "uuid",
    "url",
    "baseSha",
    "headSha",
    "observedAt",
}
RFC3339 = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)
UUID_VALUE = r"[0-9A-Fa-f]{8}-(?:[0-9A-Fa-f]{4}-){3}[0-9A-Fa-f]{12}"
UUID = re.compile(rf"^(?:{UUID_VALUE}|\{{{UUID_VALUE}\}})$")
COMMIT_HASH = re.compile(r"^(?:[0-9A-Fa-f]{40}|[0-9A-Fa-f]{64})$")
SHA256_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
HOSTED_CANONICAL_ID = re.compile(
    r"^[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?/"
    r"[A-Za-z0-9](?:[A-Za-z0-9_.-]*[A-Za-z0-9])?$"
)
REVIEW_EVIDENCE_KINDS = {
    "pull-request",
    "commits",
    "diff",
    "discussions",
    "checks",
}
WORKFLOW_PATH = Path(__file__).resolve().parents[3] / "workflow.json"
WORKFLOW_STAGE_ORDER = (
    "resolve-context",
    "analyze-ticket",
    "implement",
    "verify",
    "review",
    "capture-learning",
    "handoff",
)
WORKFLOW_STAGE_IDS = set(WORKFLOW_STAGE_ORDER)
HANDOFF_STAGE_TO_WORKFLOW = {
    "analysis": "analyze-ticket",
    "implementation": "implement",
    "review": "review",
}


def workflow_loop_limit() -> int:
    workflow = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    for loop in workflow.get("feedbackLoops", []):
        if loop.get("from") == "review" and loop.get("to") == "implement":
            limit = loop.get("limit")
            if isinstance(limit, int) and not isinstance(limit, bool):
                return limit
    raise RuntimeError("workflow omits the review-to-implement loop limit")


def strict_json_loads(text: str) -> Any:
    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON property: {key}")
            result[key] = value
        return result

    return json.loads(text, object_pairs_hook=reject_duplicates)


def is_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not RFC3339.fullmatch(value):
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None


def is_reference(value: Any) -> bool:
    if isinstance(value, str):
        return len(value.strip()) > 0
    return isinstance(value, dict) and len(value) > 0


def is_safe_scope(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    if value.startswith("/") or value in {"*", "**"} or "\\" in value or ":" in value:
        return False
    return not any(part in {"", ".", ".."} for part in value.split("/"))


def is_safe_path(value: Any) -> bool:
    return is_safe_scope(value) and not any(char in value for char in "*?[]")


def is_https_url(value: Any, allowed_hosts: set[str] | None = None) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    parsed = urllib.parse.urlsplit(value)
    return (
        parsed.scheme == "https"
        and bool(parsed.hostname)
        and parsed.username is None
        and parsed.password is None
        and not parsed.fragment
        and (allowed_hosts is None or parsed.hostname in allowed_hosts)
    )


def hosted_repository_url_matches(provider: str, canonical_id: str, url: str) -> bool:
    if not is_https_url(url):
        return False
    parsed = urllib.parse.urlsplit(url)
    path = urllib.parse.unquote(parsed.path).rstrip("/")
    if provider == "github":
        return (
            parsed.hostname == "github.com" and path == f"/{canonical_id}"
        ) or (
            parsed.hostname == "api.github.com"
            and path == f"/repos/{canonical_id}"
        )
    if provider == "bitbucket":
        return (
            parsed.hostname == "bitbucket.org" and path == f"/{canonical_id}"
        ) or (
            parsed.hostname == "api.bitbucket.org"
            and path == f"/2.0/repositories/{canonical_id}"
        )
    return True


def pull_request_url_matches(
    provider: str, canonical_id: str, pull_request_id: str, url: str
) -> bool:
    if not is_https_url(url) or not pull_request_id.isdigit() or int(pull_request_id) <= 0:
        return False
    parsed = urllib.parse.urlsplit(url)
    path = urllib.parse.unquote(parsed.path).rstrip("/")
    if provider == "github":
        return (
            parsed.hostname == "github.com"
            and path == f"/{canonical_id}/pull/{pull_request_id}"
        ) or (
            parsed.hostname == "api.github.com"
            and path == f"/repos/{canonical_id}/pulls/{pull_request_id}"
        )
    if provider == "bitbucket":
        return (
            parsed.hostname == "bitbucket.org"
            and path == f"/{canonical_id}/pull-requests/{pull_request_id}"
        ) or (
            parsed.hostname == "api.bitbucket.org"
            and path
            == f"/2.0/repositories/{canonical_id}/pullrequests/{pull_request_id}"
        )
    return False


def path_matches_scope(path: str, pattern: str) -> bool:
    """Match repository paths with POSIX segment-aware glob semantics.

    A single ``*`` never crosses a slash. A ``**`` path segment matches zero or
    more complete segments. Other glob syntax is evaluated within one segment.
    """
    if not is_safe_path(path) or not is_safe_scope(pattern):
        return False
    path_parts = tuple(path.split("/"))
    pattern_parts = tuple(pattern.split("/"))

    @lru_cache(maxsize=None)
    def matches(path_index: int, pattern_index: int) -> bool:
        if pattern_index == len(pattern_parts):
            return path_index == len(path_parts)
        pattern_part = pattern_parts[pattern_index]
        if pattern_part == "**":
            return matches(path_index, pattern_index + 1) or (
                path_index < len(path_parts)
                and matches(path_index + 1, pattern_index)
            )
        return (
            path_index < len(path_parts)
            and fnmatch.fnmatchcase(path_parts[path_index], pattern_part)
            and matches(path_index + 1, pattern_index + 1)
        )

    return matches(0, 0)


def validate_reference_array(
    field: str, value: Any, errors: list[str], required: bool = True
) -> None:
    if value is None and not required:
        return
    if not isinstance(value, list):
        errors.append(f"{field} must be an array")
    elif not all(is_reference(item) for item in value):
        errors.append(f"{field} items must be non-empty strings or objects")


def validate_blocking_records(field: str, value: Any, errors: list[str]) -> None:
    if not isinstance(value, list):
        errors.append(f"{field} must be an array")
        return
    ids: list[str] = []
    for item in value:
        if not isinstance(item, dict):
            errors.append(f"{field} items must be objects")
            continue
        if not isinstance(item.get("summary"), str) or not item["summary"].strip():
            errors.append(f"{field} items need a non-empty summary")
        if not isinstance(item.get("blocking"), bool):
            errors.append(f"{field} items need a boolean blocking field")
        record_id = item.get("id")
        if record_id is not None:
            if not isinstance(record_id, str) or not record_id.strip():
                errors.append(f"{field} item IDs must be non-empty when present")
            else:
                ids.append(record_id)
    if len(ids) != len(set(ids)):
        errors.append(f"{field} IDs must be unique")


def validate_requirements(value: Any, errors: list[str]) -> None:
    if not isinstance(value, list):
        errors.append("requirements must be an array")
        return
    allowed = {"met", "unmet", "not-verified", "open", "not-applicable"}
    ids: list[str] = []
    for item in value:
        if not isinstance(item, dict):
            errors.append("requirements items must be objects")
            continue
        if not isinstance(item.get("id"), str) or not item["id"].strip():
            errors.append("requirements items need a non-empty id")
        else:
            ids.append(item["id"])
        if item.get("status") not in allowed:
            errors.append("requirements items have an invalid status")
        origin = item.get("origin")
        if origin is not None and origin not in {"explicit", "inferred", "open"}:
            errors.append("requirements items have an invalid origin")
        summary = item.get("summary")
        if summary is not None and (
            not isinstance(summary, str) or not summary.strip()
        ):
            errors.append("requirements items need a non-empty summary when present")
    if len(ids) != len(set(ids)):
        errors.append("requirements IDs must be unique")


def validate_validation_records(value: Any, errors: list[str]) -> None:
    if not isinstance(value, list):
        errors.append("validation must be an array")
        return
    allowed = {"passed", "failed", "skipped", "unavailable", "not-applicable"}
    ids: list[str] = []
    for item in value:
        if not isinstance(item, dict):
            errors.append("validation items must be objects")
            continue
        required_fields = {
            "id",
            "required",
            "status",
            "summary",
            "command",
            "workingDirectory",
            "exitCode",
            "result",
        }
        missing = sorted(required_fields - item.keys())
        if missing:
            errors.append(f"missing validation fields: {', '.join(missing)}")
        if not isinstance(item.get("id"), str) or not item["id"].strip():
            errors.append("validation items need a non-empty id")
        else:
            ids.append(item["id"])
        if not isinstance(item.get("required"), bool):
            errors.append("validation items need a boolean required field")
        if item.get("status") not in allowed:
            errors.append("validation items have an invalid status")
        if not isinstance(item.get("summary"), str) or not item["summary"].strip():
            errors.append("validation items need a non-empty summary")
        command = item.get("command")
        working_directory = item.get("workingDirectory")
        exit_code = item.get("exitCode")
        result = item.get("result")
        if command is not None and (
            not isinstance(command, str) or not command.strip()
        ):
            errors.append("validation.command must be a non-empty string or null")
        if working_directory is not None and (
            not isinstance(working_directory, str) or not working_directory.strip()
        ):
            errors.append(
                "validation.workingDirectory must be a non-empty string or null"
            )
        if exit_code is not None and (
            isinstance(exit_code, bool) or not isinstance(exit_code, int)
        ):
            errors.append("validation.exitCode must be an integer or null")
        if not isinstance(result, str) or not result.strip():
            errors.append("validation.result must be a non-empty string")
        status = item.get("status")
        if status in {"passed", "failed"} and (
            not isinstance(command, str)
            or not command.strip()
            or not isinstance(working_directory, str)
            or not working_directory.strip()
            or isinstance(exit_code, bool)
            or not isinstance(exit_code, int)
        ):
            errors.append(
                "executed validation requires command, workingDirectory, and exitCode"
            )
        if status == "passed" and exit_code != 0:
            errors.append("passed validation requires exitCode 0")
        if status == "failed" and exit_code == 0:
            errors.append("failed validation requires a non-zero exitCode")
    if len(ids) != len(set(ids)):
        errors.append("validation IDs must be unique")


def validate_findings(value: Any, errors: list[str]) -> None:
    if value is None:
        return
    if not isinstance(value, list):
        errors.append("findings must be an array")
        return
    ids: list[str] = []
    for item in value:
        if not isinstance(item, dict):
            errors.append("findings items must be objects")
            continue
        if not isinstance(item.get("id"), str) or not item["id"].strip():
            errors.append("findings items need a non-empty id")
        else:
            ids.append(item["id"])
        if item.get("severity") not in {"P0", "P1", "P2", "P3"}:
            errors.append("findings items have an invalid severity")
        if not isinstance(item.get("blocking"), bool):
            errors.append("findings items need a boolean blocking field")
        if not isinstance(item.get("resolved"), bool):
            errors.append("findings items need a boolean resolved field")
        if not isinstance(item.get("summary"), str) or not item["summary"].strip():
            errors.append("findings items need a non-empty summary")
        if item.get("confidence") not in {"high", "medium", "low"}:
            errors.append("findings items have an invalid confidence")
        for field in ("impact", "trigger", "remediation"):
            if not isinstance(item.get(field), str) or not item[field].strip():
                errors.append(f"findings items need a non-empty {field}")
        head_sha = item.get("headSha")
        if not isinstance(head_sha, str) or not COMMIT_HASH.fullmatch(head_sha):
            errors.append("findings items need a complete headSha")
        if not is_safe_path(item.get("path")):
            errors.append("findings items need a safe repository-relative path")
        line = item.get("line")
        if isinstance(line, bool) or not isinstance(line, int) or line < 1:
            errors.append("findings items need a positive line")
    if len(ids) != len(set(ids)):
        errors.append("findings IDs must be unique")


def validate_stage_results(
    value: Any, stage: Any, status: Any, errors: list[str]
) -> None:
    if not isinstance(value, list) or not value:
        errors.append("stageResults must be a non-empty array")
        return
    ids: list[str] = []
    expected_fields = {"id", "disposition", "gateStatus", "artifacts", "summary"}
    for item in value:
        if not isinstance(item, dict):
            errors.append("stageResults items must be objects")
            continue
        unknown = sorted(item.keys() - expected_fields)
        missing = sorted(expected_fields - item.keys())
        if unknown:
            errors.append(f"unknown stageResults fields: {', '.join(unknown)}")
        if missing:
            errors.append(f"missing stageResults fields: {', '.join(missing)}")
        stage_id = item.get("id")
        if stage_id not in WORKFLOW_STAGE_IDS:
            errors.append("stageResults item has an invalid id")
        else:
            ids.append(stage_id)
        disposition = item.get("disposition")
        if disposition not in {
            "complete",
            "partial",
            "blocked",
            "not-applicable",
        }:
            errors.append("stageResults item has an invalid disposition")
        gate_status = item.get("gateStatus")
        if gate_status not in {
            "passed",
            "failed",
            "unavailable",
            "not-applicable",
        }:
            errors.append("stageResults item has an invalid gateStatus")
        allowed_pairs = {
            ("complete", "passed"),
            ("partial", "failed"),
            ("partial", "unavailable"),
            ("blocked", "failed"),
            ("blocked", "unavailable"),
            ("not-applicable", "not-applicable"),
        }
        if disposition in {
            "complete",
            "partial",
            "blocked",
            "not-applicable",
        } and gate_status in {
            "passed",
            "failed",
            "unavailable",
            "not-applicable",
        } and (disposition, gate_status) not in allowed_pairs:
            errors.append("stageResults disposition and gateStatus are inconsistent")
        validate_reference_array(
            "stageResults.artifacts", item.get("artifacts"), errors
        )
        if not isinstance(item.get("summary"), str) or not item["summary"].strip():
            errors.append("stageResults item needs a non-empty summary")
    if len(ids) != len(set(ids)):
        errors.append("stageResults IDs must be unique")
    ordered_ids = [stage_id for stage_id in WORKFLOW_STAGE_ORDER if stage_id in ids]
    if ids != ordered_ids:
        errors.append("stageResults must follow workflow stage order")
    if stage == "workflow" and set(ids) != WORKFLOW_STAGE_IDS:
        errors.append("workflow handoffs require one result for every stage")
    expected_stage = HANDOFF_STAGE_TO_WORKFLOW.get(stage)
    if expected_stage and expected_stage not in ids:
        errors.append(f"{stage} handoffs require a {expected_stage} stage result")
    if status == "complete" and any(
        isinstance(item, dict)
        and (
            item.get("disposition") in {"partial", "blocked"}
            or item.get("gateStatus") in {"failed", "unavailable"}
        )
        for item in value
    ):
        errors.append("complete handoffs require every applicable stage gate to pass")


def validate_learning(value: Any, stage: Any, status: Any, errors: list[str]) -> None:
    if not isinstance(value, dict):
        errors.append("learning must be an object")
        return
    if set(value) != {"status", "records"}:
        errors.append("learning must contain only status and records")
    learning_status = value.get("status")
    if learning_status not in {"not-evaluated", "none", "captured"}:
        errors.append("learning.status is invalid")
    records = value.get("records")
    validate_reference_array("learning.records", records, errors)
    if isinstance(records, list):
        if learning_status == "captured" and not records:
            errors.append("captured learning requires records")
        if learning_status in {"not-evaluated", "none"} and records:
            errors.append("uncaptured learning cannot contain records")
    if stage == "workflow" and status == "complete" and learning_status == "not-evaluated":
        errors.append("complete workflow handoffs must evaluate learning")


def validate_changes(
    value: Any,
    authorization: Any,
    requirements: Any,
    findings: Any,
    errors: list[str],
) -> None:
    if value is None:
        return
    if not isinstance(value, list):
        errors.append("changes must be an array")
        return
    scope = (
        authorization.get("localEditScope", [])
        if isinstance(authorization, dict)
        else []
    )
    declared_requirement_ids = (
        {
            item["id"]
            for item in requirements
            if isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and item["id"].strip()
        }
        if isinstance(requirements, list)
        else set()
    )
    declared_finding_ids = (
        {
            item["id"]
            for item in findings
            if isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and item["id"].strip()
        }
        if isinstance(findings, list)
        else set()
    )
    for item in value:
        if not isinstance(item, dict):
            errors.append("changes items must be objects")
            continue
        path = item.get("path")
        if not is_safe_path(path):
            errors.append("changes items need a safe repository-relative path")
        requirement_ids = item.get("requirementIds")
        finding_ids = item.get("findingIds")
        valid_requirement_ids = requirement_ids is None or (
            isinstance(requirement_ids, list)
            and bool(requirement_ids)
            and all(
                isinstance(requirement, str) and requirement.strip()
                for requirement in requirement_ids
            )
            and len(requirement_ids) == len(set(requirement_ids))
        )
        valid_finding_ids = finding_ids is None or (
            isinstance(finding_ids, list)
            and bool(finding_ids)
            and all(
                isinstance(finding, str) and finding.strip()
                for finding in finding_ids
            )
            and len(finding_ids) == len(set(finding_ids))
        )
        if not valid_requirement_ids:
            errors.append("changes requirementIds must be unique and non-empty")
        if not valid_finding_ids:
            errors.append("changes findingIds must be unique and non-empty")
        if requirement_ids is None and finding_ids is None:
            errors.append("changes must map to requirementIds or findingIds")
        if valid_requirement_ids and isinstance(requirement_ids, list) and (
            unknown_requirement_ids := sorted(
                set(requirement_ids) - declared_requirement_ids
            )
        ):
            errors.append(
                "changes reference unknown requirement IDs: "
                + ", ".join(unknown_requirement_ids)
            )
        if valid_finding_ids and isinstance(finding_ids, list) and (
            unknown_finding_ids := sorted(set(finding_ids) - declared_finding_ids)
        ):
            errors.append(
                "changes reference unknown finding IDs: "
                + ", ".join(unknown_finding_ids)
            )
        if not isinstance(item.get("summary"), str) or not item["summary"].strip():
            errors.append("changes items need a non-empty summary")
        if is_safe_path(path) and (
            not isinstance(scope, list)
            or not any(
                isinstance(pattern, str) and path_matches_scope(path, pattern)
                for pattern in scope
            )
        ):
            errors.append(f"change path is outside localEditScope: {path}")


def validate_implementation_artifact(
    artifacts: Any,
    repository: Any,
    changes: Any,
    authorization: Any,
    errors: list[str],
) -> None:
    candidates = [
        item
        for item in artifacts
        if isinstance(item, dict) and item.get("kind") == "implementation-result"
    ] if isinstance(artifacts, list) else []
    if len(candidates) != 1:
        errors.append(
            "completed implementation stage requires one implementation-result artifact"
        )
        return
    artifact = candidates[0]
    required_fields = {
        "id",
        "kind",
        "representation",
        "baseSha",
        "headSha",
        "identity",
        "paths",
    }
    if not required_fields.issubset(artifact):
        errors.append("implementation-result artifact lacks required identity fields")
        return
    representation = artifact.get("representation")
    if representation not in {"commit", "working-tree-diff"}:
        errors.append("implementation-result representation is invalid")
    if isinstance(repository, dict):
        for field in ("baseSha", "headSha"):
            if artifact.get(field) != repository.get(field):
                errors.append(
                    f"implementation-result {field} must match repository.{field}"
                )
    paths = artifact.get("paths")
    if (
        not isinstance(paths, list)
        or not paths
        or any(not is_safe_path(path) for path in paths)
        or len(paths) != len(set(paths))
    ):
        errors.append("implementation-result paths must be unique safe paths")
    change_paths = {
        item.get("path")
        for item in changes
        if isinstance(item, dict) and is_safe_path(item.get("path"))
    } if isinstance(changes, list) else set()
    if isinstance(paths, list) and set(paths) != change_paths:
        errors.append("implementation-result paths must match declared changes")
    identity = artifact.get("identity")
    base_sha = artifact.get("baseSha")
    head_sha = artifact.get("headSha")
    if representation == "working-tree-diff":
        if not isinstance(identity, str) or not SHA256_DIGEST.fullmatch(identity):
            errors.append("working-tree-diff identity must be a sha256 digest")
        if base_sha != head_sha:
            errors.append("working-tree-diff requires equal baseSha and headSha")
    if representation == "commit":
        if identity != head_sha:
            errors.append("commit implementation-result identity must equal headSha")
        if not isinstance(authorization, dict) or authorization.get(
            "localCommit"
        ) is not True:
            errors.append("commit implementation-result requires localCommit authority")


def validate_review_context(
    value: Any, review_evidence: Any, repository: Any, errors: list[str]
) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        errors.append("reviewContext must be an object")
        return
    expected = {
        "reviewer",
        "independentFromImplementation",
        "baseSha",
        "headSha",
        "surfaces",
        "evidenceIds",
        "subject",
    }
    unknown = sorted(value.keys() - expected)
    missing = sorted(expected - value.keys())
    if unknown:
        errors.append(f"unknown reviewContext fields: {', '.join(unknown)}")
    if missing:
        errors.append(f"missing reviewContext fields: {', '.join(missing)}")
    if not isinstance(value.get("reviewer"), str) or not value["reviewer"].strip():
        errors.append("reviewContext.reviewer must be a non-empty string")
    if value.get("independentFromImplementation") is not True:
        errors.append("reviewContext must confirm independent implementation context")
    for field in ("baseSha", "headSha"):
        field_value = value.get(field)
        if not isinstance(field_value, str) or not COMMIT_HASH.fullmatch(field_value):
            errors.append(f"reviewContext.{field} must be a complete commit hash")
    surfaces = value.get("surfaces")
    expected_surfaces = {"diff", "commits", "discussions", "checks"}
    if not isinstance(surfaces, dict) or set(surfaces) != expected_surfaces:
        errors.append(
            "reviewContext.surfaces must contain diff, commits, discussions, and checks"
        )
    elif surfaces.get("diff") not in {"complete", "unavailable"} or any(
        surfaces.get(field) not in {"complete", "unavailable", "not-applicable"}
        for field in ("commits", "discussions", "checks")
    ):
        errors.append("reviewContext.surfaces has an invalid completeness status")
    evidence_ids = value.get("evidenceIds")
    if (
        not isinstance(evidence_ids, list)
        or not evidence_ids
        or any(
            not isinstance(evidence_id, str) or not evidence_id.strip()
            for evidence_id in evidence_ids
        )
        or len(evidence_ids) != len(set(evidence_ids))
    ):
        errors.append("reviewContext.evidenceIds must be unique and non-empty")
    else:
        declared_evidence_items = [
            item
            for item in review_evidence
            if isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and item["id"].strip()
        ] if isinstance(review_evidence, list) else []
        if not isinstance(review_evidence, list) or not review_evidence:
            errors.append("reviewEvidence must be a non-empty array")
        elif len(declared_evidence_items) != len(review_evidence):
            errors.append("reviewEvidence items need a non-empty id")
        declared_evidence = {item["id"]: item for item in declared_evidence_items}
        if len(declared_evidence) != len(declared_evidence_items):
            errors.append("review evidence IDs must be unique")
        unknown_evidence = sorted(set(evidence_ids) - declared_evidence.keys())
        if unknown_evidence:
            errors.append(
                "reviewContext references unknown evidence IDs: "
                + ", ".join(unknown_evidence)
            )
        for evidence_id, record in declared_evidence.items():
            required_fields = {
                "id",
                "kind",
                "source",
                "observedAt",
                "baseSha",
                "headSha",
            }
            if not required_fields.issubset(record):
                errors.append(
                    f"review evidence {evidence_id} lacks typed snapshot fields"
                )
                continue
            if record.get("kind") not in REVIEW_EVIDENCE_KINDS:
                errors.append(f"review evidence {evidence_id} has an invalid kind")
            if not isinstance(record.get("source"), str) or not record[
                "source"
            ].strip():
                errors.append(f"review evidence {evidence_id} needs a source")
            if not is_timestamp(record.get("observedAt")):
                errors.append(
                    f"review evidence {evidence_id} needs an observation timestamp"
                )
            for field in ("baseSha", "headSha"):
                if not isinstance(record.get(field), str) or not COMMIT_HASH.fullmatch(
                    record[field]
                ):
                    errors.append(
                        f"review evidence {evidence_id}.{field} must be a complete commit hash"
                    )
                if record.get(field) != value.get(field):
                    errors.append(
                        f"review evidence {evidence_id}.{field} must match reviewContext.{field}"
                    )

    subject = value.get("subject")
    subject_fields = {"kind", "id", "url", "updatedAt"}
    if not isinstance(subject, dict) or set(subject) != subject_fields:
        errors.append(
            "reviewContext.subject must contain kind, id, url, and updatedAt"
        )
    else:
        kind = subject.get("kind")
        if kind not in {"pull-request", "local-diff"}:
            errors.append("reviewContext.subject.kind is invalid")
        if not isinstance(subject.get("id"), str) or not subject["id"].strip():
            errors.append("reviewContext.subject.id must be a non-empty string")
        subject_url = subject.get("url")
        if kind == "pull-request" and not is_https_url(subject_url):
            errors.append("pull-request reviewContext.subject.url must be HTTPS")
        if kind == "local-diff" and subject_url is not None:
            errors.append("local-diff reviewContext.subject.url must be null")
        if not is_timestamp(subject.get("updatedAt")):
            errors.append(
                "reviewContext.subject.updatedAt must be an RFC 3339 timestamp"
            )

    if isinstance(repository, dict) and isinstance(subject, dict):
        provider = repository.get("provider")
        if provider in {"github", "bitbucket"} and subject.get(
            "kind"
        ) != "pull-request":
            errors.append("hosted reviews require a pull-request subject")
        if provider == "local" and subject.get("kind") != "local-diff":
            errors.append("local reviews require a local-diff subject")


def validate_authorization(value: Any, errors: list[str]) -> None:
    if not isinstance(value, dict):
        errors.append("authorization must be an object")
        return
    missing = sorted(AUTHORIZATION_FIELDS - value.keys())
    if missing:
        errors.append(f"missing authorization fields: {', '.join(missing)}")
    unknown = sorted(value.keys() - AUTHORIZATION_FIELDS)
    if unknown:
        errors.append(f"unknown authorization fields: {', '.join(unknown)}")

    local_edits = value.get("localEdits")
    if not isinstance(local_edits, bool):
        errors.append("authorization.localEdits must be boolean")
    scope = value.get("localEditScope")
    if not isinstance(scope, list):
        errors.append("authorization.localEditScope must be an array")
    elif any(not is_safe_scope(item) for item in scope) or len(scope) != len(
        set(scope)
    ):
        errors.append(
            "authorization.localEditScope must contain unique safe repository-relative paths"
        )
    local_commit = value.get("localCommit")
    if not isinstance(local_commit, bool):
        errors.append("authorization.localCommit must be boolean")
    if isinstance(scope, list) and (local_edits is True or local_commit is True) and not scope:
        errors.append(
            "authorization.localEditScope must be non-empty for local edits or commits"
        )
    elif isinstance(scope, list) and local_edits is False and local_commit is False and scope:
        errors.append(
            "authorization.localEditScope must be empty without local edit or commit authority"
        )

    external_writes = value.get("externalWrites")
    if not isinstance(external_writes, list):
        errors.append("authorization.externalWrites must be an array")
    elif not all(isinstance(item, str) for item in external_writes):
        errors.append("authorization.externalWrites items must be strings")
    elif external_writes:
        errors.append("authorization.externalWrites must be empty")

    grant_reference = value.get("grantReference")
    if grant_reference is not None and (
        not isinstance(grant_reference, str) or not grant_reference.strip()
    ):
        errors.append("authorization.grantReference must be a non-empty string or null")
    if (local_edits is True or local_commit is True) and not (
        isinstance(grant_reference, str) and grant_reference.strip()
    ):
        errors.append(
            "authorization.grantReference is required for local edits or commits"
        )


def validate_repository(value: Any, errors: list[str]) -> None:
    if value is None:
        return
    if not isinstance(value, dict):
        errors.append("repository must be an object or null")
        return
    missing = sorted({"provider", "canonicalId", "observedAt"} - value.keys())
    if missing:
        errors.append(f"missing repository fields: {', '.join(missing)}")
    unknown = sorted(value.keys() - REPOSITORY_FIELDS)
    if unknown:
        errors.append(f"unknown repository fields: {', '.join(unknown)}")
    provider = value.get("provider")
    if provider not in {"github", "bitbucket", "local", "other"}:
        errors.append("repository.provider is invalid")
    if not isinstance(value.get("canonicalId"), str) or not value["canonicalId"].strip():
        errors.append("repository.canonicalId must be a non-empty string")
    elif provider in {"github", "bitbucket"} and not HOSTED_CANONICAL_ID.fullmatch(
        value["canonicalId"]
    ):
        errors.append("hosted repository.canonicalId must be owner/name")
    if not is_timestamp(value.get("observedAt")):
        errors.append("repository.observedAt must be an RFC 3339 timestamp")
    for field in ("url", "immutableId"):
        field_value = value.get(field)
        if field_value is not None and (
            not isinstance(field_value, str) or not field_value.strip()
        ):
            errors.append(f"repository.{field} must be a non-empty string or null")
    repository_url = value.get("url")
    if repository_url is not None and not is_https_url(repository_url):
        errors.append("repository.url must be a safe HTTPS URL or null")
    elif (
        provider in {"github", "bitbucket"}
        and isinstance(value.get("canonicalId"), str)
        and HOSTED_CANONICAL_ID.fullmatch(value["canonicalId"])
        and isinstance(repository_url, str)
        and not hosted_repository_url_matches(
            provider, value["canonicalId"], repository_url
        )
    ):
        errors.append("repository.url does not match its hosted repository identity")
    for field in ("baseSha", "headSha"):
        field_value = value.get(field)
        if field_value is not None and (
            not isinstance(field_value, str) or not COMMIT_HASH.fullmatch(field_value)
        ):
            errors.append(f"repository.{field} must be a commit hash or null")
    uuid = value.get("uuid")
    if uuid is not None and (not isinstance(uuid, str) or not UUID.fullmatch(uuid)):
        errors.append("repository.uuid must be a UUID string or null")
    if provider == "bitbucket" and (
        not isinstance(uuid, str) or not UUID.fullmatch(uuid)
    ):
        errors.append("repository.uuid is required for Bitbucket")


def validate_loop_state(value: Any, errors: list[str]) -> None:
    if not isinstance(value, dict):
        errors.append("loopState must be an object")
        return
    if set(value) != {"reviewToImplementAttempts"}:
        errors.append("loopState must contain only reviewToImplementAttempts")
    attempts = value.get("reviewToImplementAttempts")
    limit = workflow_loop_limit()
    if (
        isinstance(attempts, bool)
        or not isinstance(attempts, int)
        or not 0 <= attempts <= limit
    ):
        errors.append(
            f"loopState.reviewToImplementAttempts must be 0..{limit}"
        )


def validate_handoff(value: Any) -> list[str]:
    if not isinstance(value, dict):
        return ["handoff must be a JSON object"]
    errors: list[str] = []
    missing = sorted(REQUIRED - value.keys())
    if missing:
        errors.append(f"missing fields: {', '.join(missing)}")
    unknown = sorted(value.keys() - REQUIRED - OPTIONAL)
    if unknown:
        errors.append(f"unknown fields: {', '.join(unknown)}")

    if value.get("schema") != "software-engineer-workbench/handoff-v2":
        errors.append("unsupported schema")
    if not isinstance(value.get("runId"), str) or not UUID.fullmatch(value["runId"]):
        errors.append("runId must be a UUID")
    stage = value.get("stage")
    if stage not in {"analysis", "implementation", "review", "workflow"}:
        errors.append("invalid stage")
    status = value.get("status")
    if status not in {"complete", "partial", "blocked"}:
        errors.append("invalid status")
    if not is_timestamp(value.get("capturedAt")):
        errors.append("capturedAt must be an RFC 3339 timestamp with a timezone")
    outcome = value.get("outcome")
    if not isinstance(outcome, str) or not outcome.strip():
        errors.append("outcome must be a non-empty string")

    next_action = value.get("nextAction")
    if next_action is not None and (
        not isinstance(next_action, str) or not next_action.strip()
    ):
        errors.append("nextAction must be a non-empty string or null")
    if status in {"partial", "blocked"} and (
        not isinstance(next_action, str) or not next_action.strip()
    ):
        errors.append("partial or blocked handoffs require nextAction")

    authorization = value.get("authorization")
    validate_authorization(authorization, errors)
    validate_loop_state(value.get("loopState"), errors)
    validate_repository(value.get("repository"), errors)
    if isinstance(authorization, dict) and (
        authorization.get("localEdits") is True
        or authorization.get("localCommit") is True
    ) and not isinstance(value.get("repository"), dict):
        errors.append("local edit or commit authority requires repository identity")

    work_item = value.get("workItem")
    if work_item is not None and not isinstance(work_item, dict):
        errors.append("workItem must be an object or null")
    next_value = value.get("next")
    if next_value is not None and not isinstance(next_value, dict):
        errors.append("next must be an object or null")

    readiness = value.get("readiness")
    if readiness is not None and readiness not in {
        "ready",
        "needs-input",
        "not-applicable",
    }:
        errors.append("readiness is invalid")
    if stage == "analysis" and readiness is None:
        errors.append("analysis handoffs require readiness")

    for field in REFERENCE_ARRAYS:
        validate_reference_array(field, value.get(field), errors)
    for field in OPTIONAL_ARRAYS:
        validate_reference_array(field, value.get(field), errors, required=False)
    validate_requirements(value.get("requirements"), errors)
    validate_validation_records(value.get("validation"), errors)
    validate_findings(value.get("findings"), errors)
    validate_stage_results(value.get("stageResults"), stage, status, errors)
    validate_learning(value.get("learning"), stage, status, errors)
    validate_changes(
        value.get("changes"),
        authorization,
        value.get("requirements"),
        value.get("findings"),
        errors,
    )
    validate_review_context(
        value.get("reviewContext"),
        value.get("reviewEvidence"),
        value.get("repository"),
        errors,
    )
    validate_blocking_records("risks", value.get("risks"), errors)
    validate_blocking_records("openQuestions", value.get("openQuestions"), errors)

    stage_results = value.get("stageResults")
    results_by_id = {
        item.get("id"): item
        for item in stage_results
        if isinstance(item, dict) and item.get("id") in WORKFLOW_STAGE_IDS
    } if isinstance(stage_results, list) else {}
    expected_stage = HANDOFF_STAGE_TO_WORKFLOW.get(stage)
    if status == "complete" and expected_stage:
        result = results_by_id.get(expected_stage)
        if not isinstance(result, dict) or (
            result.get("disposition") != "complete"
            or result.get("gateStatus") != "passed"
        ):
            errors.append(
                f"complete {stage} handoffs require a passed {expected_stage} stage result"
            )

    implementation_result = results_by_id.get("implement")
    implementation_completed = isinstance(implementation_result, dict) and (
        implementation_result.get("disposition") == "complete"
        and implementation_result.get("gateStatus") == "passed"
    )
    if implementation_completed:
        if not isinstance(value.get("changes"), list) or not value["changes"]:
            errors.append("completed implementation stage requires changes")
        repository = value.get("repository")
        if not isinstance(repository, dict) or not all(
            isinstance(repository.get(field), str)
            and COMMIT_HASH.fullmatch(repository[field])
            for field in ("baseSha", "headSha")
        ):
            errors.append(
                "completed implementation stage requires pinned baseSha and headSha"
            )
        validate_implementation_artifact(
            value.get("artifacts"),
            repository,
            value.get("changes"),
            authorization,
            errors,
        )
        if not isinstance(authorization, dict) or authorization.get(
            "localEdits"
        ) is not True:
            errors.append(
                "completed implementation stage requires scoped local edit authority"
            )

    review_result = results_by_id.get("review")
    review_completed = isinstance(review_result, dict) and (
        review_result.get("disposition") == "complete"
        and review_result.get("gateStatus") == "passed"
    )
    if review_completed:
        repository = value.get("repository")
        if not isinstance(repository, dict) or not all(
            isinstance(repository.get(field), str)
            and COMMIT_HASH.fullmatch(repository[field])
            for field in ("baseSha", "headSha")
        ):
            errors.append("completed review stage requires pinned baseSha and headSha")
        if not isinstance(value.get("findings"), list):
            errors.append("completed review stage requires findings")
        elif any(
            isinstance(item, dict)
            and item.get("blocking") is True
            and item.get("resolved") is False
            for item in value["findings"]
        ):
            errors.append(
                "completed review stage cannot contain unresolved blocking findings"
            )
        review_context = value.get("reviewContext")
        if not isinstance(review_context, dict) or review_context.get(
            "independentFromImplementation"
        ) is not True:
            errors.append("completed review stage requires independent reviewContext")
        elif isinstance(repository, dict):
            for field in ("baseSha", "headSha"):
                if review_context.get(field) != repository.get(field):
                    errors.append(
                        f"completed review stage requires reviewContext.{field} "
                        f"to match repository.{field}"
                    )
            surfaces = review_context.get("surfaces")
            provider = repository.get("provider")
            hosted_review = provider in {"github", "bitbucket"}
            if isinstance(surfaces, dict) and (
                surfaces.get("diff") != "complete"
                or (
                    hosted_review
                    and any(
                        surfaces.get(field) != "complete"
                        for field in ("commits", "discussions", "checks")
                    )
                )
                or (
                    not hosted_review
                    and any(
                        surfaces.get(field) == "unavailable"
                        for field in ("commits", "discussions", "checks")
                    )
                )
            ):
                errors.append(
                    "completed review stage requires every applicable review surface complete"
                )
            findings = value.get("findings")
            if isinstance(findings, list) and any(
                isinstance(item, dict)
                and item.get("headSha") != repository.get("headSha")
                for item in findings
            ):
                errors.append(
                    "completed review stage requires every finding headSha to match repository.headSha"
                )
            subject = review_context.get("subject")
            if hosted_review:
                immutable_identity = (
                    repository.get("immutableId")
                    if provider == "github"
                    else repository.get("uuid")
                )
                if not isinstance(immutable_identity, str) or not immutable_identity.strip():
                    errors.append(
                        "completed hosted review requires immutable repository identity"
                    )
                if not isinstance(subject, dict) or not pull_request_url_matches(
                    provider,
                    repository.get("canonicalId", ""),
                    subject.get("id", ""),
                    subject.get("url", ""),
                ):
                    errors.append(
                        "completed hosted review requires a canonical pull-request subject"
                    )
                evidence_by_id = {
                    item["id"]: item
                    for item in value.get("reviewEvidence", [])
                    if isinstance(item, dict)
                    and isinstance(item.get("id"), str)
                } if isinstance(value.get("reviewEvidence"), list) else {}
                referenced_kinds = {
                    evidence_by_id[evidence_id].get("kind")
                    for evidence_id in review_context.get("evidenceIds", [])
                    if evidence_id in evidence_by_id
                } if isinstance(review_context.get("evidenceIds"), list) else set()
                if referenced_kinds != REVIEW_EVIDENCE_KINDS:
                    errors.append(
                        "completed hosted review requires typed evidence for every review surface"
                    )
                allowed_hosts = (
                    {"github.com", "api.github.com"}
                    if provider == "github"
                    else {"bitbucket.org", "api.bitbucket.org"}
                )
                if any(
                    not is_https_url(
                        evidence_by_id[evidence_id].get("source"), allowed_hosts
                    )
                    for evidence_id in review_context.get("evidenceIds", [])
                    if evidence_id in evidence_by_id
                ):
                    errors.append(
                        "completed hosted review evidence sources must match the provider"
                    )

    verify_result = results_by_id.get("verify")
    verify_completed = isinstance(verify_result, dict) and (
        verify_result.get("disposition") == "complete"
        and verify_result.get("gateStatus") == "passed"
    )
    if verify_completed:
        validation = value.get("validation")
        if not isinstance(validation, list) or not validation:
            errors.append("completed verify stage requires validation")
        elif any(
            isinstance(item, dict)
            and item.get("required") is True
            and item.get("status") != "passed"
            for item in validation
        ):
            errors.append(
                "completed verify stage requires all required validation to pass"
            )

    learning_result = results_by_id.get("capture-learning")
    if isinstance(learning_result, dict) and (
        learning_result.get("disposition") == "complete"
        and learning_result.get("gateStatus") == "passed"
    ) and isinstance(value.get("learning"), dict) and value["learning"].get(
        "status"
    ) == "not-evaluated":
        errors.append("completed learning stage requires a learning disposition")

    if status == "complete":
        for field in ("artifacts", "evidence", "validation"):
            if isinstance(value.get(field), list) and not value[field]:
                errors.append(f"complete handoffs require non-empty {field}")
        for field in ("risks", "openQuestions"):
            records = value.get(field)
            if isinstance(records, list) and any(
                isinstance(item, dict) and item.get("blocking") is True
                for item in records
            ):
                errors.append(f"complete handoffs cannot contain blocking {field}")
        validation = value.get("validation")
        if isinstance(validation, list) and any(
            isinstance(item, dict)
            and item.get("required") is True
            and item.get("status") != "passed"
            for item in validation
        ):
            errors.append("complete handoffs require all required validation to pass")
        findings = value.get("findings")
        if isinstance(findings, list) and any(
            isinstance(item, dict)
            and item.get("blocking") is True
            and item.get("resolved") is False
            for item in findings
        ):
            errors.append("complete handoffs cannot contain unresolved blocking findings")
        if stage == "analysis" and isinstance(value.get("requirements"), list):
            if not value["requirements"]:
                errors.append("complete analysis handoffs require requirements")
        if stage == "implementation" and (
            not isinstance(value.get("changes"), list) or not value["changes"]
        ):
            errors.append("complete implementation handoffs require changes")
        if stage in {"implementation", "review", "workflow"}:
            requirements = value.get("requirements")
            if isinstance(requirements, list) and any(
                isinstance(item, dict)
                and item.get("status") in {"unmet", "not-verified", "open"}
                for item in requirements
            ):
                errors.append(
                    "complete delivery handoffs cannot contain unmet or unverified requirements"
                )
        if stage == "review":
            repository = value.get("repository")
            if not isinstance(repository, dict) or not all(
                isinstance(repository.get(field), str)
                and COMMIT_HASH.fullmatch(repository[field])
                for field in ("baseSha", "headSha")
            ):
                errors.append(
                    "complete review handoffs require pinned baseSha and headSha"
                )
            if not isinstance(value.get("findings"), list):
                errors.append("complete review handoffs require findings")
            if not isinstance(value.get("reviewContext"), dict) or value[
                "reviewContext"
            ].get("independentFromImplementation") is not True:
                errors.append(
                    "complete review handoffs require independent reviewContext"
                )
    return errors


def validate_transition(previous: Any, current: Any) -> list[str]:
    if not isinstance(previous, dict) or not isinstance(current, dict):
        return ["handoff transition requires two JSON objects"]
    errors: list[str] = []
    if previous.get("runId") != current.get("runId"):
        errors.append("handoff transition cannot change runId")
    previous_authorization = previous.get("authorization")
    current_authorization = current.get("authorization")
    if isinstance(previous_authorization, dict) and isinstance(
        current_authorization, dict
    ):
        for field in ("localEdits", "localCommit"):
            if (
                previous_authorization.get(field) is not True
                and current_authorization.get(field) is True
            ):
                errors.append(f"handoff transition cannot broaden {field}")
        previous_scope = previous_authorization.get("localEditScope")
        current_scope = current_authorization.get("localEditScope")
        if isinstance(previous_scope, list) and isinstance(current_scope, list):
            if not set(current_scope).issubset(set(previous_scope)):
                errors.append("handoff transition cannot broaden localEditScope")
        if previous_authorization.get("grantReference") != current_authorization.get(
            "grantReference"
        ):
            errors.append("handoff transition cannot change grantReference")
    previous_repository = previous.get("repository")
    current_repository = current.get("repository")
    if isinstance(previous_repository, dict):
        if not isinstance(current_repository, dict):
            errors.append("handoff transition cannot drop repository identity")
        else:
            for field in (
                "provider",
                "canonicalId",
                "immutableId",
                "uuid",
                "url",
                "baseSha",
            ):
                if current_repository.get(field) != previous_repository.get(field):
                    errors.append(
                        f"handoff transition cannot change repository.{field}"
                    )
            previous_head = previous_repository.get("headSha")
            current_head = current_repository.get("headSha")
            if previous_head != current_head:
                current_authorization = current.get("authorization")
                current_changes = current.get("changes")
                current_stage_results = current.get("stageResults")
                implement_result = next(
                    (
                        item
                        for item in current_stage_results
                        if isinstance(item, dict) and item.get("id") == "implement"
                    ),
                    None,
                ) if isinstance(current_stage_results, list) else None
                if not (
                    current.get("stage") == "implementation"
                    and isinstance(current_authorization, dict)
                    and current_authorization.get("localCommit") is True
                    and isinstance(current_changes, list)
                    and bool(current_changes)
                    and isinstance(implement_result, dict)
                    and implement_result.get("disposition") == "complete"
                    and implement_result.get("gateStatus") == "passed"
                ):
                    errors.append(
                        "handoff transition can change repository.headSha only after an authorized implementation commit"
                    )
    previous_state = previous.get("loopState")
    current_state = current.get("loopState")
    previous_results = previous.get("stageResults")
    current_results = current.get("stageResults")
    previous_by_id = {
        item.get("id"): item
        for item in previous_results
        if isinstance(item, dict) and item.get("id") in WORKFLOW_STAGE_IDS
    } if isinstance(previous_results, list) else {}
    current_by_id = {
        item.get("id"): item
        for item in current_results
        if isinstance(item, dict) and item.get("id") in WORKFLOW_STAGE_IDS
    } if isinstance(current_results, list) else {}
    previous_review = previous_by_id.get("review")
    current_review = current_by_id.get("review")
    previous_implement = previous_by_id.get("implement")
    current_implement = current_by_id.get("implement")
    previous_blockers = {
        item.get("id")
        for item in previous.get("findings", [])
        if isinstance(item, dict)
        and item.get("blocking") is True
        and item.get("resolved") is False
    } if isinstance(previous.get("findings"), list) else set()
    current_findings_by_id = {
        item.get("id"): item
        for item in current.get("findings", [])
        if isinstance(item, dict) and isinstance(item.get("id"), str)
    } if isinstance(current.get("findings"), list) else {}
    resolved_blockers = {
        finding_id
        for finding_id in previous_blockers
        if finding_id not in current_findings_by_id
        or current_findings_by_id[finding_id].get("resolved") is True
    }
    if resolved_blockers:
        remediation_changes = previous.get("changes")
        remediated_ids = {
            finding_id
            for item in remediation_changes
            if isinstance(item, dict)
            and isinstance(item.get("findingIds"), list)
            for finding_id in item["findingIds"]
            if isinstance(finding_id, str)
        } if isinstance(remediation_changes, list) else set()
        if not (
            previous.get("stage") == "implementation"
            and current.get("stage") == "review"
            and resolved_blockers.issubset(remediated_ids)
        ):
            errors.append(
                "blocking findings can resolve only in review after a mapped implementation remediation"
            )
    hidden_workflow_feedback = (
        previous.get("stage") == "workflow"
        and current.get("stage") == "workflow"
        and isinstance(previous_review, dict)
        and previous_review.get("disposition") in {"partial", "blocked"}
        and previous_review.get("gateStatus") in {"failed", "unavailable"}
        and bool(previous_blockers)
        and isinstance(current_implement, dict)
        and current_implement.get("disposition") != "not-applicable"
        and (
            previous_implement != current_implement
            or previous.get("changes") != current.get("changes")
            or previous_review != current_review
        )
    )
    if hidden_workflow_feedback:
        errors.append(
            "workflow handoffs cannot hide the required review-to-implementation transition"
        )
    if isinstance(previous_state, dict) and isinstance(current_state, dict):
        before = previous_state.get("reviewToImplementAttempts")
        after = current_state.get("reviewToImplementAttempts")
        if isinstance(before, int) and isinstance(after, int):
            if after < before:
                errors.append("handoff transition cannot reset loop attempts")
            if after > before + 1:
                errors.append("handoff transition can increment loop attempts only once")
            is_feedback_return = (
                previous.get("stage") == "review"
                and current.get("stage") == "implementation"
            )
            if is_feedback_return and after != before + 1:
                errors.append(
                    "review-to-implementation transition must increment loop attempts"
                )
            if not is_feedback_return and after != before:
                errors.append(
                    "loop attempts can increment only from review to implementation"
                )
            if is_feedback_return:
                findings = previous.get("findings")
                if not isinstance(findings, list) or not any(
                    isinstance(item, dict)
                    and item.get("blocking") is True
                    and item.get("resolved") is False
                    for item in findings
                ):
                    errors.append(
                        "review-to-implementation transition requires an unresolved blocking finding"
                    )
                authorization = current.get("authorization")
                if not isinstance(authorization, dict) or authorization.get(
                    "localEdits"
                ) is not True:
                    errors.append(
                        "review-to-implementation transition requires local edit authority"
                    )
    if is_timestamp(previous.get("capturedAt")) and is_timestamp(current.get("capturedAt")):
        before_time = datetime.fromisoformat(previous["capturedAt"].replace("Z", "+00:00"))
        after_time = datetime.fromisoformat(current["capturedAt"].replace("Z", "+00:00"))
        if after_time < before_time:
            errors.append("handoff transition capturedAt cannot move backwards")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("path", nargs="?", type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument(
        "--transition",
        action="store_true",
        help="validate a JSON object with previous and current handoffs",
    )
    args = parser.parse_args()
    raw = args.path.read_text(encoding="utf-8") if args.path else sys.stdin.read()
    try:
        value = strict_json_loads(raw)
    except (json.JSONDecodeError, ValueError) as exc:
        print(f"invalid JSON: {exc}", file=sys.stderr)
        return 1
    if args.transition:
        if args.previous:
            parser.error("--transition and --previous are mutually exclusive")
        if not isinstance(value, dict):
            errors = ["transition envelope must be a JSON object"]
        else:
            previous = value.get("previous")
            current = value.get("current")
            errors = [
                f"previous: {error}" for error in validate_handoff(previous)
            ]
            errors.extend(
                f"current: {error}" for error in validate_handoff(current)
            )
            if not errors:
                errors.extend(validate_transition(previous, current))
    else:
        errors = validate_handoff(value)
    if args.previous and not args.transition:
        try:
            previous = strict_json_loads(args.previous.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, ValueError) as exc:
            print(f"invalid previous JSON: {exc}", file=sys.stderr)
            return 1
        errors = [f"current: {error}" for error in errors]
        errors.extend(
            f"previous: {error}" for error in validate_handoff(previous)
        )
        if not errors:
            errors.extend(validate_transition(previous, value))
    if errors:
        for error in errors:
            print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print("handoff validation passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
