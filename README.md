# Agent Marketplace Template

A dependency-free GitHub template for publishing the same agent capability to
Claude Code and Codex without pretending their plugin formats are identical.

The repository keeps one neutral marketplace definition, one capability
contract per plugin, and native adapters for each host:

```text
marketplace.json                         neutral catalog source
plugins/<plugin>/capability.json         behavior and permission contract
plugins/<plugin>/.claude-plugin/         Claude Code adapter
plugins/<plugin>/.codex-plugin/          Codex adapter
.claude-plugin/marketplace.json          generated Claude Code catalog
.agents/plugins/marketplace.json         generated Codex catalog
```

## Use this template

1. Select **Use this template** on GitHub.
2. Rename `plugins/example-capability` and update both native plugin manifests.
3. Replace the example skill with one focused workflow.
4. Update `capability.json` with the real data access and side effects.
5. Update the root `marketplace.json` entry.
6. Generate and validate the host catalogs:

```bash
python3 scripts/render_catalogs.py
python3 scripts/validate.py
python3 -m unittest discover -s tests -v
```

Commit the generated catalogs. CI checks that they still match the source
metadata.

## Design rules

- Treat MCP as the portable tool boundary, not as a universal plugin package.
- Keep host-specific files explicit and test each host independently.
- Publish immutable releases and pin external sources where possible.
- Describe reads, writes, and confirmation-required actions before install.
- Keep skills narrow, evidence-driven, and safe when expected tools are absent.
- Never put credentials, access tokens, or private endpoint secrets in a plugin.

## Try the local catalogs

Claude Code can add the repository marketplace after cloning:

```text
/plugin marketplace add ./agent-marketplace-template
/plugin install example-capability@agent-marketplace-template
```

Codex can register the same repository as a marketplace source:

```bash
codex plugin marketplace add ./agent-marketplace-template
```

Use the native plugin browser to inspect and install the entry. Start a new
session after installation so the bundled skills are loaded.

## Specialization example

[`software-engineer-agent-marketplace`](https://github.com/smutti/software-engineer-agent-marketplace)
specializes this template for ticket analysis, GitHub and Bitbucket pull-request
review, and implementation with tests.

## What CI guarantees

The local validator checks:

- matching plugin identities and versions across both hosts;
- safe catalog paths that stay inside the repository;
- valid skill frontmatter with no template placeholders;
- declared permission groups in each capability contract;
- positive and negative eval cases for every bundled skill;
- generated catalogs are synchronized with their neutral source.

It does not prove that a plugin is secure. Remote authorization, prompt
injection resistance, business logic, and destructive actions still need
threat modeling and human review.

## License

MIT. See [LICENSE](LICENSE).
