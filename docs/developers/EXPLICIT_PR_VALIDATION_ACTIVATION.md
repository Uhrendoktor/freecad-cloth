# Explicit PR Full Validation

The canonical CI engine validates pull requests and merge-queue candidates through
`.github/workflows/commit-validation.yml`. The main-branch entrypoint
`.github/workflows/main-publication.yml` runs the same full validation engine on every
push to `main`, then publishes README/wiki visual evidence from that same run.

## Rebase and validation

The former title-triggered `RUN REBASE: PR #<number>` automation has been removed. It
attempted to force-push rebased PR branches using the workflow's `GITHUB_TOKEN`. That token
cannot authorize writes to `.github/workflows/*` or push workflow files; the rebase could complete locally but
the branch update was rejected when the rebased commit contained workflow-file changes.
A failed maintenance/rebase helper must not be presented as a failed source-validation run.

When a PR branch needs updating, rebase it from a maintainer-authenticated checkout (or use
the GitHub branch-update controls when they can produce the required merge result), resolve
and review conflicts, then push the branch with the maintainer's normal Git credentials.
Do not attempt to grant `GITHUB_TOKEN` workflow-file permissions through workflow YAML, and do not use that token to push workflow files.
Reintroducing automated workflow-file pushes would require a separately provisioned credential
with the appropriate repository workflow permission and an explicit security review.

For an explicit full validation of a same-repository PR head, use the `workflow_dispatch` event with `execution_mode=full`:

1. Open the **Actions** tab and select **PR and merge validation**.
2. Select **Run workflow**, choose the PR branch, and set `pr_number` to the PR number.
3. Confirm that the completed run's head SHA equals the current PR head SHA, and that
   **Full validation / Required validation gate** succeeded. A queued or in-progress run
   is not validation evidence.

A successful full-validation run establishes that the exact tested source passes the
repository's functional gates. It does not by itself establish that a performance
optimization is accepted.

## Performance-PR follow-through

A successful rebase and full-validation run establish that the rebased source integrates
and passes the repository's functional gates.
They do **not** establish that a performance optimization is accepted.

For a performance PR, keep the PR Draft until its declared measurement protocol is rerun
on the exact rebased head. Preserve the prescribed cache/profile order, identical input
fixtures, output equivalence checks, all physical/visual gates, hardware/runtime provenance,
and explicit performance thresholds. Report per-profile and median results; do not infer a
speedup from one warm run, an older head, or a full-validation pass. If the rebased code
changes the benchmarked path or fixture, update the protocol and obtain review before
comparing results.
