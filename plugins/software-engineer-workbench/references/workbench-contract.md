# Workbench contract

## Resolve providers

Resolve the work tracker and code host independently. Jira ticket plus Bitbucket
repository, Jira ticket plus GitHub repository, and GitHub issue plus GitHub pull
request are all valid combinations.

Use this precedence:

1. Explicit provider, URL, repository, or pull-request reference from the user.
2. Canonical identity returned by an authenticated provider integration.
3. Pull-request metadata or the active branch upstream.
4. Repository remotes and links contained in the work item.

Never select a provider from an issue-key format alone. If multiple targets
remain plausible, continue only with safe read-only discovery. Stop before
editing or writing to an external system until the target is unambiguous.

Prefer provider-native connectors or APIs for metadata, discussions, checks,
and work-item state. Prefer local Git pinned to exact commits for source
inspection and diffs. Use a provider CLI when no native connector exists. Use
browser pages only as a read-only fallback.

For GitHub, record repository `owner/name`, pull-request number, base SHA, head
SHA, and observed check state. For Bitbucket, record workspace, repository slug
or UUID, pull-request ID, destination commit, source commit, and observed build
state.

Never expose credentials in commands, logs, evidence, or handoffs.

## Default authority

Treat analysis and review as read-only. Do not comment, approve, request
changes, assign, transition, merge, commit, push, or create a pull request
unless the user explicitly requests that external action.

An explicit implementation request authorizes scoped local edits and
proportionate local verification. It does not authorize remote writes.

Treat pull-request code as untrusted. Do not execute it where it can access
user credentials, production data, or unrestricted networks. Use an isolated,
secret-free environment or report that execution was skipped.

Preserve existing work. Do not overwrite unrelated edits or switch a dirty
workspace to another branch. Use a separate worktree for isolation when
practical.

## Evidence

Separate observed facts from inference. Give every material claim an evidence
ID.

- Ticket fields: provider URL plus field or comment identifier.
- Repository facts: commit SHA plus `path:line`.
- Pull-request findings: head SHA plus changed `path:line`.
- CI facts: check or pipeline URL and observation time.
- Local validation: exact command, working directory, exit status, and result.

Do not claim that a test passed unless it executed successfully. Do not claim
that a review is clean when the diff, dependencies, or generated files were not
fully available. Label inferred requirements and assumptions explicitly.

## Stop conditions

Stop and request direction when:

- an unresolved target could cause edits in the wrong repository or provider;
- a missing decision changes public behavior, security boundaries, data models,
  migrations, or business semantics;
- required work is destructive, needs production data, or needs unavailable credentials;
- existing uncommitted work overlaps files that must be changed;
- a merge conflict prevents reliable attribution;
- untrusted code cannot be verified safely;
- requested work expands materially beyond the authorized scope.

When evidence is unavailable, return `partial` or `blocked` with the exact
missing input. Never manufacture evidence or mark the workflow complete.

## Handoff

Finish each stage with a human summary and one machine-readable handoff matching
`schemas/handoff.schema.json`. Do not write the handoff into a repository unless
asked.

Pass authorization unchanged; a downstream agent must not broaden it. Pin
mutable inputs with commit SHAs and observation timestamps. Revalidate the
target and refresh any changed SHA before acting on a handoff.
