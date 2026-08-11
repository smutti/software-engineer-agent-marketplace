# Delivery contract

Return:

1. **Outcome** — what behavior changed and why.
2. **Scope** — files changed and explicit non-goals.
3. **Acceptance criteria** — each `AC-*` marked `met`, `unmet`,
   `not-verified`, `open`, or `not-applicable`.
4. **Validation** — stable ID, required flag, `passed|failed|skipped|unavailable|not-applicable`
   status, exact command, working directory, exit state, and result.
5. **Diff review** — security, compatibility, lifecycle, concurrency, and secrets check.
6. **Residual risk** — skipped checks, environmental gaps, and follow-up work.
7. **Handoff** — validated handoff-v2 with full baseline/result identity,
   one typed implementation-result artifact, authorization ceiling, monotonic
   loop state, and next review step.

An implementation request authorizes only scoped local edits and proportionate
verification. A local commit needs an additional explicit request,
confirmation, an index ownership check, exact-file staging, and cleanup of the
private temporary hooks directory. Every change maps to one or more declared
requirement or selected finding IDs. Pushes, pull requests, ticket updates,
merges, deployments, and every other remote write are unsupported by this
plugin.
