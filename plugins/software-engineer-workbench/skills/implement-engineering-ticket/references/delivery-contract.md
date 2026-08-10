# Delivery contract

Return:

1. **Outcome** — what behavior changed and why.
2. **Scope** — files changed and explicit non-goals.
3. **Acceptance criteria** — each `AC-*` marked `met`, `unmet`, or `not-verified`.
4. **Validation** — exact command, working directory, exit state, and result.
5. **Diff review** — security, compatibility, lifecycle, concurrency, and secrets check.
6. **Residual risk** — skipped checks, environmental gaps, and follow-up work.
7. **Handoff** — baseline SHA, resulting revision or diff identity, and next review step.

An implementation request authorizes only scoped local edits and proportionate
verification. It does not authorize commits, pushes, pull requests, ticket
updates, merges, deployments, or any other external side effect.
