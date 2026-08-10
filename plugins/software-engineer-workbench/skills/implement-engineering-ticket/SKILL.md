---
name: implement-engineering-ticket
description: Implement an explicitly authorized engineering ticket or selected review findings in a local repository, including regression tests and proportionate validation. Use when the user asks to fix, build, refactor, or implement code from a work item or review handoff; do not publish, push, or mutate ticket state by default.
---

# Implement an engineering ticket

Read the shared [workbench contract](../../references/workbench-contract.md) and
follow the [delivery contract](references/delivery-contract.md).

1. Consume and validate the latest handoff. If none exists, perform the minimum
   read-only ticket analysis needed to create stable acceptance criteria.
2. Confirm repository identity, baseline SHA, authorized scope, repository
   instructions, active branch, toolchain, and working-tree state.
3. Map every `AC-*` requirement and selected finding to intended code and tests.
   Stop when a missing decision meets the shared stop conditions; otherwise use
   the narrowest safe assumption and record it.
4. For a bug, reproduce the failure or add a regression test that fails on the
   baseline when practical. For a feature, cover observable behavior,
   boundaries, and important failure paths.
5. Implement the smallest coherent change. Avoid unrelated cleanup, dependency
   upgrades, public API changes, migrations, or generated-file churn unless required.
6. Run targeted tests first, then the proportionate broader suite, static
   checks, formatting, and build checks. Record commands, exit states, skipped
   checks, and confirmed pre-existing failures.
7. Review the final diff for secrets, unintended files, compatibility,
   security, lifecycle, concurrency, and acceptance-criterion coverage.
8. Report changed files, requirement status, tests, residual risks, and
   unverified surfaces. Produce an implementation handoff pinned to the
   baseline and resulting revision or working-tree diff.
9. Set the next skill to `review-pull-request` for an independent final review.

Do not overwrite overlapping user changes. Do not commit, push, open a pull
request, comment on a ticket, or transition status unless separately requested.
Do not mark implementation complete while blocking criteria remain unresolved.
