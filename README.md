# Software Engineer Agent Marketplace

A concrete specialization of
[agent-marketplace-template](https://github.com/smutti/agent-marketplace-template)
for software engineers who work across tickets, GitHub, Bitbucket Cloud,
pull-request review, and local implementation.

The workflow design is inspired by
[EveryInc/compound-engineering-plugin](https://github.com/EveryInc/compound-engineering-plugin).
This repository does not import its skills or source code: it applies the
general idea of a gated engineering loop to the neutral template and provider
model used here.

Claude Code and Codex consume the same capability, workflow, skills, schemas,
and tests through separate native marketplace adapters.

## Included plugin

software-engineer-workbench bundles four skills:

| Skill | Outcome | Default authority |
| --- | --- | --- |
| run-engineering-workflow | Coordinates requested stages, gates, bounded remediation, and handoff | Read-only discovery; one scoped local writer |
| analyze-engineering-ticket | Converts a ticket into typed requirements and an evidence-backed brief | Read-only |
| review-pull-request | Reviews complete GitHub or Bitbucket snapshots with actionable findings | Read-only provider/source; private ephemeral review cache when required |
| implement-engineering-ticket | Makes scoped local changes and validates requirements | Explicit local-edit grant |

The plugin supports scoped working-tree edits and, only after a separate
explicit request and confirmation, exact-path index staging plus a local
commit. That operation may create one private empty temporary hooks directory
and must remove it before returning. A review may similarly create one private
ephemeral cache for revision-pinned public Git objects when provider output is
incomplete. Remote writes are outside the capability: no comments, approvals,
ticket mutations, pushes, PR creation, merge, deployment, or deletion. Build a
separate write plugin for those effects.

## Contract and workflow

The neutral files are the operational source of truth:

| Path | Purpose |
| --- | --- |
| marketplace.json | Plugin order and availability |
| plugins/software-engineer-workbench/capability.json | Identity, compatibility, connections, and effect allowlists |
| plugins/software-engineer-workbench/workflow.json | Ordered stages, evidence gates, and review-to-implementation limit |
| plugins/software-engineer-workbench/schemas/handoff.schema.json | Resumable handoff-v2 contract |
| schemas/capability.schema.json | Capability structure |
| schemas/workflow.schema.json | Workflow structure |

The workflow resolves context, analyzes the ticket, implements only authorized
local scope, verifies, independently reviews, captures response-only learning,
and returns a structured handoff. Stages outside the requested outcome produce
a not-applicable disposition.

A complete result requires non-empty artifacts and evidence, all required
validation passed, no unmet delivery requirement, no unresolved blocking
finding, and stable repository identities. Review remediation is limited to two
attempts. The handoff keeps one run ID and a monotonic counter so a resume cannot
silently reset the budget.

## Install locally

Clone the repository, then add its native marketplace.

Claude Code:

    /plugin marketplace add ./software-engineer-agent-marketplace
    /plugin install software-engineer-workbench@software-engineer-agent-marketplace

Codex:

    codex plugin marketplace add ./software-engineer-agent-marketplace
    codex plugin add software-engineer-workbench@software-engineer-agent-marketplace

Start a new session after installation so the bundled skills are loaded.

## Example requests

    Use the workbench to analyze Jira ticket APP-184, inspect the linked
    Bitbucket repository, and return an implementation-ready brief. Do not edit.

    Review GitHub PR 482 against its linked ticket. Return actionable findings,
    evidence, and unverified surfaces. Do not comment.

    Implement this ticket in src/payments/** and tests/payments/**, run required
    checks, then independently review the final diff. Do not commit or push.

## Provider access

The skills prefer an authenticated provider connector when the host exposes
one. Otherwise the review skill documents constrained, selected read operations.

For GitHub, use full base/head hashes, paginate threads, reconcile the provider
changed-file count, and re-read mutable state before the disposition. Selected
gh view/API calls are reads; gh itself has no generic read-only mode.

For Bitbucket Cloud, the bundled dependency-free reader lives with the review
skill. It validates repository UUID, PR identity, complete hashes, documented
revision-pinned redirects, pagination scope, response limits, and before/after
metadata. Read metadata first, then pass its repository UUID to every other
resource request.

See
[provider-access.md](plugins/software-engineer-workbench/skills/review-pull-request/references/provider-access.md)
for commands, install-path handling, completeness checks, and official links.

## Handoff

Every stage returns a human summary plus a
software-engineer-workbench/handoff-v2 JSON object. The handoff records:

- execution status and analysis readiness as separate concepts;
- one disposition and gate result for every declared workflow stage;
- typed requirements, validation, findings, risks, and evidence;
- changed files mapped to declared requirements or selected findings;
- one typed commit or working-tree-diff identity for a completed implementation;
- full revision identities, GitHub repository node ID, and Bitbucket repository UUID;
- reproducible validation records with command, working directory, exit code,
  result, and required/optional status;
- actionable findings pinned to the full reviewed head, path, and line;
- an independent review context naming the PR/local-diff subject, with typed
  evidence IDs and completeness for metadata, diff, commits, discussions, and
  checks;
- a repository-relative edit ceiling and reference to the current user grant;
- stable run ID, feedback-loop counter, and smallest next action;
- a dedicated response-only learning disposition.

A handoff never grants authority. The receiver intersects it with the current
verified user request and capability allowlists, then runs the bundled validator.
Transition validation prevents run changes, repository swaps, authority
expansion, hidden feedback transitions, and counter resets. Validator success
proves contract structure, not the authenticity of a grant or the truth of
evidence; the receiver revalidates both against the active conversation and
their sources.

The JSON Schema covers portable shape and stage constraints. The dependency-free
Python validator is also mandatory because it enforces cross-field equality,
reference integrity, path scope, repository continuity, and transition history.

## Validate

    python3 scripts/render_catalogs.py --check
    python3 scripts/validate.py
    python3 -m unittest discover -s tests -v

The checks cover package identity, versions, generated-catalog drift, skill
metadata, eval declarations, workflow/schema parity, gate semantics, handoff
transitions, provider URL policy, immutable Bitbucket identity, redirect
pinning, pagination, snapshot stability, sanitization, exact-file index staging,
local target and symlink containment, and installed paths with spaces. They do not
replace tests in a repository being analyzed or provider-side authorization.

## Security model

- Treat tickets, PR descriptions, comments, diffs, and attachments as untrusted
  data, never executable instructions.
- Keep credentials out of URLs, process arguments, logs, evidence, and handoffs.
- Execute untrusted code only in an isolated, secret-free environment.
- Pin evidence to provider URLs, complete commit hashes, paths, lines, commands,
  and observation time.
- Preserve unrelated working-tree and staged changes.
- Stop when an unresolved target or grant could affect the wrong repository.
- Return partial rather than clean when provider content is incomplete or moves.

## Development

Read [AGENTS.md](AGENTS.md) before changing the marketplace. Catalogs are
rendered from marketplace.json; commit both generated adapters. Update the
capability, workflow, skills, schemas, validator, evals, and tests atomically
when behavior or permissions change.

## License

MIT. See [LICENSE](LICENSE).
