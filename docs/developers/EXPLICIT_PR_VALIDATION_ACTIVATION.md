# Explicit PR Rebase and Full Validation

The canonical execution workflow supports an exact-head full-validation activation for a same-repository pull request whose branch must first be rebased onto the latest `main`.

## Activation

1. Open a small, reviewable pull request targeting `main` for the maintainer change that needs the rebase/validation run.
2. Squash-merge that pull request with the exact commit title `RUN REBASE: PR #<number>`, replacing `<number>` with the target pull request number.
3. The main-push wrapper always calls the shared engine. On this activation title, the engine selects `guarded-rebase-pr` and skips runner/image preparation, artifact lookup, and documentation publication; on ordinary main pushes it selects the normal publication path.
4. The `guarded-rebase-pr` job in `.github/workflows/canonical-execution.yml` validates that the target is open, based on `main`, and hosted in this repository. It checks the branch head has not changed, rebases it onto the current `main`, and pushes with a force-with-lease.
5. The same job dispatches `commit-validation.yml` in `full` mode for the rebased head SHA and target PR number.

The rebase broker applies only allowlisted conflict resolutions after verifying the exact replay-commit SHA and expected current-main markers. Any unmatched conflict set, changed fingerprint, stale head, or failed ancestry check must abort without updating the target branch. A successful result is pushed only with `--force-with-lease`. Do not manually overwrite mainline files or bypass this broker with a direct write to protected `main`.

## Validation result

A queued run is not a validation result. Verify that the dispatched run's head SHA matches the rebased PR head, all required jobs completed successfully, and any GUI acceptance artifacts were inspected before marking the PR ready or merging it.

## Performance-PR follow-through

A successful rebase and full-validation run establish that the rebased source integrates and passes the repository's functional gates. They do **not** establish that a performance optimization is accepted.

For a performance PR, keep the PR Draft until its declared measurement protocol is rerun on the exact rebased head. Preserve the prescribed cache/profile order, identical input fixtures, output equivalence checks, all physical/visual gates, hardware/runtime provenance, and explicit performance thresholds. Report per-profile and median results; do not infer a speedup from one warm run, an older head, or a full-validation pass. If the rebased code changes the benchmarked path or fixture, update the protocol and obtain review before comparing results.
