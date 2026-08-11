# Review rubric

Judge severity from impact and likelihood, not fix effort.

- **P0 Critical** — credible exploit, data loss, outage, or irreversible
  corruption. Stop release or merge.
- **P1 High** — likely correctness, security, privacy, or reliability defect on
  an important path. Block merge.
- **P2 Medium** — demonstrated bounded defect, important edge case, or material
  regression risk. Normally fix before merge.
- **P3 Low** — minor concrete risk or maintainability problem with a plausible
  future consequence. Non-blocking.

Attach `high`, `medium`, or `low` confidence separately. Put low-confidence
possibilities under open questions instead of publishing them as findings. Do
not report style preferences unless they create a concrete defect or violate an
explicit repository rule.

Each finding must include:

1. severity and confidence;
2. observable impact;
3. the condition that triggers it;
4. complete head commit hash plus the narrowest relevant `path:line` evidence;
5. remediation direction, without requiring an unrelated refactor.
