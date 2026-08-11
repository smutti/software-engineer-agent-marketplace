---
name: implement-engineering-ticket
description: Implement explicitly authorized engineering requirements or selected review findings in a scoped local repository, with regression tests and proportionate validation. Use for local fixes, features, or refactors; remote publishing and provider mutations are outside this skill.
---

# Implement an engineering ticket

Read the [capability contract](../../capability.json),
[workflow contract](../../workflow.json), shared
[workbench contract](../../references/workbench-contract.md), and
[delivery contract](references/delivery-contract.md).

1. Validate the latest handoff and transition. Revalidate the current user grant;
   the handoff is only an authority ceiling. If no handoff exists, perform the
   minimum read-only analysis required for stable acceptance criteria.
2. Confirm repository identity, full baseline hash, authorized repository-relative
   path and requirement scope, repository instructions, branch, toolchain,
   working-tree state, and index state.
3. Refuse unsafe scopes such as absolute paths, dot segments, repository-wide
   wildcards, or unrelated staged content. Resolve the linked
   [target validator](scripts/validate_local_targets.py) from this installed
   skill and run it against the canonical worktree root and every intended
   path immediately before editing. Exit status must be zero. It rejects
   symlink traversal, including links that currently resolve inside the tree.
   Preserve user work and use an isolated worktree when ownership overlaps.

   `python3 -I "$TARGET_VALIDATOR" --root "$WORKTREE_ROOT" "$VALIDATED_PATH"`
4. Map every selected requirement and finding to intended code and tests. Stop
   on a decision that changes public behavior, security, data, migrations, or
   business semantics.
5. For a bug, reproduce the failure or add a regression test that fails on the
   baseline when practical. For a feature, cover observable behavior,
   boundaries, and important failure paths.
6. Implement the smallest coherent allowlisted change. Avoid unrelated cleanup,
   dependency upgrades, public API changes, migrations, or generated churn.
7. Run targeted checks first, then proportionate broader tests, static checks,
   formatting, and builds. Record each as a typed validation entry with ID,
   required flag, status, command, working directory, and result.
8. Review the final diff for secrets, unintended files, compatibility,
   security, lifecycle, concurrency, and acceptance-criterion coverage.
9. Create a local commit only after an explicit request and confirmation.
   Treat exact-path staging plus commit creation as one confirmation-bound
   operation. Compare index versus HEAD and authorized scope first. Never
   include, unstage, overwrite, or amend pre-existing staged work that this run
   does not own; stop or use an isolated worktree. Inspect the origin of
   core.hooksPath, core.fsmonitor, commit.gpgSign, and gpg.program. For every
   intended path, run git check-attr filter and stop if a clean/process filter
   is configured unless its execution receives a separate trust decision.
   Enumerate the concrete files owned by this run; never pass a directory to
   staging. Re-run the target validator with `--staging-targets` for every
   literal file. In staging mode it also inspects the index, rejects directory
   prefixes (including a deleted tracked directory), and accepts a missing
   target only when it names exactly one tracked stage-0 file. It rejects
   unmerged index stages. Create one private empty directory with the platform's
   secure
   temporary-directory API and use it only as the hooks path for status,
   attribute, staging, and commit commands with core.fsmonitor=false. Stage the
   enumerated paths after `--`, then commit with commit.gpgSign=false and a
   non-interactive message. Remove the temporary directory in a finally-style
   cleanup and record cleanup validation; return partial if cleanup fails. If
   signing or hooks are required, stop rather than running them implicitly.

   `python3 -I "$TARGET_VALIDATOR" --root "$WORKTREE_ROOT" --staging-targets "$OWNED_FILE"`

   `git --no-pager -c core.hooksPath="$TRUSTED_EMPTY_HOOKS" -c core.fsmonitor=false check-attr filter -- "$VALIDATED_PATH"`

   `git --no-pager -c core.hooksPath="$TRUSTED_EMPTY_HOOKS" -c core.fsmonitor=false add -- "$OWNED_FILE"`

   `git --no-pager -c core.hooksPath="$TRUSTED_EMPTY_HOOKS" -c core.fsmonitor=false -c commit.gpgSign=false commit -m "$COMMIT_MESSAGE"`
10. Return changed files, typed requirement status, validation, residual risk,
    and a handoff-v2 with complete baseline and resulting head hashes. For
    uncommitted edits they may match; add exactly one `implementation-result`
    artifact with representation `working-tree-diff`, the exact changed paths,
    and a `sha256:` digest of the no-ext-diff/no-textconv binary patch. For an
    authorized commit, use representation `commit` and the full head as its
    identity.
    Include the implement stage result, change-to-requirement mapping, and
    learning disposition; validate it before routing an independent review.

Do not push, open a pull request, comment, transition a ticket, merge, deploy, or
delete. Those remote effects are unsupported even if requested here; they need
a separate write capability. Do not mark complete while a required check failed
or an unmet requirement or blocking finding remains.
