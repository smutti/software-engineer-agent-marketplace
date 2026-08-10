---
name: example-workflow
description: Execute a small, repeatable workflow with explicit inputs, assumptions, output, and verification. Use when testing or adapting this marketplace template, validating cross-agent skill packaging, or demonstrating a safe read-only capability.
---

# Example workflow

Follow the output contract in [references/output-contract.md](references/output-contract.md).

1. Identify the requested outcome and the user-provided inputs.
2. State only assumptions that materially affect the result.
3. Inspect available context with read-only tools.
4. Produce the smallest complete artifact that satisfies the request.
5. Verify the artifact against the stated outcome.
6. Report the result, evidence, and any remaining uncertainty.

Do not claim an external action happened unless a tool result proves it. Stop
before writes, publication, deployment, or irreversible actions unless the user
explicitly requests them and the active host grants the required authority.
