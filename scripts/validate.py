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
IGNORED_PARTS = {".git", ".venv", "__pycache__", "dist", "graphify-out"}
REQUIRED_HANDOFF_FIELDS = {
    "status",
    "outcome",
    "artifacts",
    "evidence",
    "decisions",
    "risks",
    "nextAction",
}
WORKFLOW_KEYS = {"$schema", "schemaVersion", "id", "stages", "feedbackLoops", "handoff"}
STAGE_KEYS = {"id", "purpose", "produces", "gate"}
FEEDBACK_LOOP_KEYS = {"from", "to", "when", "limit"}
HANDOFF_KEYS = {"format", "statusValues", "requiredFields"}


def strict_json_loads(text: str) -> Any:
    def reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON property: {key}")
            result[key] = value
        return result

    return json.loads(text, object_pairs_hook=reject_duplicates)


def read_json(path: Path, errors: list[str]) -> dict[str, Any]:
    try:
        value = strict_json_loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        errors.append(f"missing file: {path}")
        return {}
    except (json.JSONDecodeError, ValueError) as exc:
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


def parse_openai_agent_metadata(path: Path, errors: list[str]) -> dict[str, str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        errors.append(f"missing file: {path}")
        return {}
    expected_fields = ("display_name", "short_description", "default_prompt")
    if len(lines) != 4 or lines[0] != "interface:":
        errors.append(f"invalid Codex skill metadata structure: {path}")
        return {}
    result: dict[str, str] = {}
    for line, field in zip(lines[1:], expected_fields):
        prefix = f"  {field}: "
        if not line.startswith(prefix):
            errors.append(f"invalid Codex skill metadata field {field}: {path}")
            continue
        try:
            value = json.loads(line[len(prefix):])
        except json.JSONDecodeError:
            errors.append(f"invalid quoted Codex skill metadata {field}: {path}")
            continue
        if not isinstance(value, str) or not value.strip():
            errors.append(f"empty Codex skill metadata {field}: {path}")
            continue
        result[field] = value
    return result


def resolve_inside(root: Path, relative: str) -> Path | None:
    candidate = (root / relative).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError:
        return None
    return candidate


def validate_workflow(plugin_name: str, workflow: dict[str, Any], errors: list[str]) -> str:
    unknown_workflow_keys = set(workflow) - WORKFLOW_KEYS
    if unknown_workflow_keys:
        errors.append(
            f"{plugin_name}: workflow has unknown properties: "
            f"{sorted(unknown_workflow_keys)}"
        )
    schema_ref = workflow.get("$schema")
    if schema_ref is not None and (
        not isinstance(schema_ref, str) or not schema_ref.strip()
    ):
        errors.append(f"{plugin_name}: workflow $schema must be a non-empty string")

    workflow_id_value = workflow.get("id")
    workflow_id = workflow_id_value if isinstance(workflow_id_value, str) else ""
    if workflow.get("schemaVersion") != "1.0":
        errors.append(f"{plugin_name}: workflow schemaVersion must be 1.0")
    if not NAME.fullmatch(workflow_id):
        errors.append(f"{plugin_name}: workflow id must be kebab-case")

    stages = workflow.get("stages", [])
    if not isinstance(stages, list) or len(stages) < 2:
        errors.append(f"{plugin_name}: workflow must declare at least two stages")
        stages = []
    stage_ids: list[str] = []
    for stage in stages:
        if not isinstance(stage, dict):
            errors.append(f"{plugin_name}: workflow stages must be objects")
            continue
        unknown_stage_keys = set(stage) - STAGE_KEYS
        if unknown_stage_keys:
            errors.append(
                f"{plugin_name}: workflow stage has unknown properties: "
                f"{sorted(unknown_stage_keys)}"
            )
        stage_id_value = stage.get("id")
        stage_id = stage_id_value if isinstance(stage_id_value, str) else ""
        stage_ids.append(stage_id)
        if not NAME.fullmatch(stage_id):
            errors.append(f"{plugin_name}: invalid workflow stage id: {stage_id!r}")
        purpose = stage.get("purpose")
        if not isinstance(purpose, str) or not purpose.strip():
            errors.append(f"{plugin_name}: workflow stage {stage_id!r} needs a purpose")
        gate = stage.get("gate")
        if not isinstance(gate, str) or not gate.strip():
            errors.append(f"{plugin_name}: workflow stage {stage_id!r} needs a gate")
        produces = stage.get("produces", [])
        if (
            not isinstance(produces, list)
            or not produces
            or any(not isinstance(item, str) or not item.strip() for item in produces)
            or len(produces) != len(set(produces))
        ):
            errors.append(
                f"{plugin_name}: workflow stage {stage_id!r} needs unique named outputs"
            )
    if len(stage_ids) != len(set(stage_ids)):
        errors.append(f"{plugin_name}: workflow stage IDs must be unique")

    if "feedbackLoops" not in workflow:
        errors.append(f"{plugin_name}: workflow feedbackLoops is required")
    loops = workflow.get("feedbackLoops")
    if not isinstance(loops, list):
        errors.append(f"{plugin_name}: feedbackLoops must be an array")
        loops = []
    known_stages = set(stage_ids)
    for loop in loops:
        if not isinstance(loop, dict):
            errors.append(f"{plugin_name}: feedback loops must be objects")
            continue
        unknown_loop_keys = set(loop) - FEEDBACK_LOOP_KEYS
        if unknown_loop_keys:
            errors.append(
                f"{plugin_name}: feedback loop has unknown properties: "
                f"{sorted(unknown_loop_keys)}"
            )
        source_value = loop.get("from")
        target_value = loop.get("to")
        source = source_value if isinstance(source_value, str) else ""
        target = target_value if isinstance(target_value, str) else ""
        if source not in known_stages or target not in known_stages:
            errors.append(
                f"{plugin_name}: feedback loop references unknown stage {source!r}->{target!r}"
            )
        condition = loop.get("when")
        if not isinstance(condition, str) or not condition.strip():
            errors.append(f"{plugin_name}: feedback loop {source!r}->{target!r} needs a condition")
        limit = loop.get("limit")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 10:
            errors.append(
                f"{plugin_name}: feedback loop {source!r}->{target!r} limit must be 1..10"
            )

    if "handoff" not in workflow:
        errors.append(f"{plugin_name}: workflow handoff is required")
    handoff = workflow.get("handoff")
    if not isinstance(handoff, dict):
        errors.append(f"{plugin_name}: handoff must be an object")
        handoff = {}
    unknown_handoff_keys = set(handoff) - HANDOFF_KEYS
    if unknown_handoff_keys:
        errors.append(
            f"{plugin_name}: handoff has unknown properties: "
            f"{sorted(unknown_handoff_keys)}"
        )
    if handoff.get("format") not in {"json", "markdown"}:
        errors.append(f"{plugin_name}: handoff format must be json or markdown")
    status_values = handoff.get("statusValues", [])
    valid_status_values = (
        isinstance(status_values, list)
        and len(status_values) == 3
        and all(isinstance(value, str) for value in status_values)
        and len(set(status_values)) == 3
        and set(status_values) == {"complete", "partial", "blocked"}
    )
    if not valid_status_values:
        errors.append(
            f"{plugin_name}: handoff statusValues must be complete, partial, and blocked"
        )
    required_fields = handoff.get("requiredFields", [])
    valid_required_fields = (
        isinstance(required_fields, list)
        and len(required_fields) >= len(REQUIRED_HANDOFF_FIELDS)
        and all(isinstance(field, str) and field.strip() for field in required_fields)
        and len(required_fields) == len(set(required_fields))
        and REQUIRED_HANDOFF_FIELDS.issubset(set(required_fields))
    )
    if not valid_required_fields:
        errors.append(
            f"{plugin_name}: handoff requiredFields must include the portable handoff contract"
        )
    return workflow_id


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

        permissions = capability.get("permissions")
        if not isinstance(permissions, dict):
            errors.append(f"{name}: permissions must be an object")
            permissions = {}
        for group in ("read", "write", "confirmationRequired"):
            if not isinstance(permissions.get(group), list):
                errors.append(f"{name}: permissions.{group} must be an array")
        provenance = capability.get("provenance")
        if not isinstance(provenance, dict):
            errors.append(f"{name}: provenance must be an object")
            provenance = {}
        for field in ("source", "release"):
            if not str(provenance.get(field, "")).strip():
                errors.append(f"{name}: provenance.{field} is required")

        artifacts = capability.get("artifacts")
        if not isinstance(artifacts, dict):
            errors.append(f"{name}: artifacts must be an object")
            artifacts = {}
        workflow_id = ""
        workflow_relative = artifacts.get("workflow")
        if not str(workflow_relative or "").strip():
            errors.append(f"{name}: artifacts.workflow is required")
        else:
            workflow_path = resolve_inside(plugin_root, str(workflow_relative))
            if workflow_path is None:
                errors.append(f"{name}: unsafe workflow path {workflow_relative}")
            else:
                workflow = read_json(workflow_path, errors)
                workflow_id = validate_workflow(name, workflow, errors)

        skills = artifacts.get("skills", [])
        if not isinstance(skills, list) or not skills:
            errors.append(f"{name}: artifacts.skills must contain at least one path")
            skills = []
        plugin_skill_names: set[str] = set()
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
            agent_metadata = parse_openai_agent_metadata(
                skill_root / "agents/openai.yaml", errors
            )
            display_name = agent_metadata.get("display_name", "")
            if display_name and len(display_name) > 64:
                errors.append(f"{name}: Codex skill display_name is too long at {relative}")
            short_description = agent_metadata.get("short_description", "")
            if short_description and not 25 <= len(short_description) <= 64:
                errors.append(
                    f"{name}: Codex skill short_description must be 25..64 characters "
                    f"at {relative}"
                )
            default_prompt = agent_metadata.get("default_prompt", "")
            if default_prompt and f"${skill_name}" not in default_prompt:
                errors.append(
                    f"{name}: Codex skill default_prompt must invoke ${skill_name} "
                    f"at {relative}"
                )
            all_skill_names.add(skill_name)
            plugin_skill_names.add(skill_name)
        if workflow_id and workflow_id not in plugin_skill_names:
            errors.append(f"{name}: workflow id must match a declared skill")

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
        relative_parts = path.relative_to(root).parts
        if (
            any(part in IGNORED_PARTS for part in relative_parts)
            or not path.is_file()
            or path.suffix not in TEXT_SUFFIXES
        ):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if path.suffix == ".json":
            try:
                strict_json_loads(text)
            except (json.JSONDecodeError, ValueError) as exc:
                errors.append(f"invalid JSON {path}: {exc}")
        if PLACEHOLDER in text:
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
