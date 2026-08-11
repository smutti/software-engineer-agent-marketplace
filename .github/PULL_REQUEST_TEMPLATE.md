## What changed

Describe the capability, host adapter, or policy change.

## Permission change

- Data newly read:
- State newly written:
- Actions newly requiring confirmation:

## Workflow change

- Stages or named outputs changed:
- Gate semantics changed:
- Feedback-loop condition or limit changed:
- Handoff fields or transition rules changed:

## Verification

- [ ] `python3 scripts/render_catalogs.py --check`
- [ ] `python3 scripts/validate.py`
- [ ] `python3 -m unittest discover -s tests -v`
- [ ] Claude Code package tested
- [ ] Codex package tested
