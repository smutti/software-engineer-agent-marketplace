# Repository guidance

This repository is a cross-agent marketplace template.

## Required checks

Run these commands after changing manifests, skills, evals, or catalog metadata:

```bash
python3 scripts/render_catalogs.py
python3 scripts/validate.py
python3 -m unittest discover -s tests -v
```

## Conventions

- Keep the root `marketplace.json` as the catalog source of truth.
- Commit both generated host catalogs.
- Keep plugin directory names, native manifest names, and capability IDs equal.
- Use strict semantic versions.
- Declare data reads, writes, and confirmation-required effects accurately.
- Keep `SKILL.md` concise; put detailed contracts in its `references/` folder.
- Do not add credentials, private URLs, or organization-specific data.
- Do not add executable hooks or local binaries without an explicit threat model.
