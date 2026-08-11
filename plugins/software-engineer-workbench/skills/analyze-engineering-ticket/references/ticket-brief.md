# Ticket brief contract

Return:

1. **Identity** — provider, canonical ID, URL, update time, repository, revision.
2. **Problem** — current behavior, expected behavior, trigger, affected users.
3. **Acceptance criteria** — stable `AC-*` IDs, explicit/inferred/open origin,
   typed status, summary, and evidence.
4. **Technical context** — affected components, data flow, constraints, dependencies.
5. **Edge cases and risks** — security, compatibility, concurrency, rollout, recovery.
6. **Test strategy** — regression mechanism, boundaries, failure paths, broader checks.
7. **Scope** — included, excluded, and follow-up work.
8. **Readiness** — `ready`, `needs-input`, or `not-applicable`, separate from
   the handoff execution status and with exact missing decisions.
9. **Handoff** — validated handoff-v2 object with run ID, scoped authority,
   loop state, repository identity, full revision hashes, and smallest next action.

Keep observed facts, inference, and open questions visibly separate.
