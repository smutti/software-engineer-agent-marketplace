---
name: run-engineering-workflow
description: Coordinate an engineering workflow across ticket analysis, local implementation, validation, and GitHub or Bitbucket pull-request review. Use for requests that span multiple stages, such as taking a ticket through implementation and tests, reviewing and fixing a pull request, or delegating independent engineering subtasks.
---

# Run an engineering workflow

Read the shared [workbench contract](../../references/workbench-contract.md) and
use the [handoff schema](../../schemas/handoff.schema.json) between stages.

1. Resolve the requested outcome, authorized actions, work item, repository,
   ticket provider, and code host. Keep tracker and code-provider selection independent.
2. Route ticket understanding to `analyze-engineering-ticket`.
3. Route explicitly authorized local coding to `implement-engineering-ticket`.
4. Route pull-request or completed-diff inspection to `review-pull-request`.
5. Pass only the structured handoff and necessary source artifacts between stages.
   Require each receiver to revalidate identities and commit SHAs.
6. Run independent read-only discovery in parallel when useful. Allow one writer
   per working tree and give concurrent writers separate worktrees.
7. After implementation, prefer a fresh review context using the ticket brief,
   baseline SHA, resulting diff, and validation evidence.
8. Send findings back to implementation only when remediation is explicitly
   authorized. Preserve finding and acceptance-criterion IDs across iterations.
9. Finish when the requested stage is complete, or return a `partial` or
   `blocked` handoff under the shared stop conditions.

Do not treat analysis or review as authorization to edit or publish. Do not let
one stage's undocumented assumptions become another stage's facts.
