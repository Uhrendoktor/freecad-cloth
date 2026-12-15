# CI configuration

The repository has one authoritative default for the FreeCAD application runtime budget.

## Authoritative setting

The default value lives in `pyproject.toml`, in the `[tool.freecad_cloth.ci]` table under
`freecad_application_timeout_seconds`. The normal budget remains **120 seconds** and should not
be raised globally to make a slow test pass.

The reusable `freecad-test` action supports scoped per-invocation overrides from 1 to 600 seconds.
The current full-validation workflow keeps these overrides attached to the workloads that need them:

- **180 seconds:** the avatar collision ladder and avatar-shape editor acceptance.
- **360 seconds:** the cube collision ladder, simulation-quality acceptance, simulation turntable, and blanket visual example.
- **600 seconds:** layered-outfit acceptance and each full tunic production-audit profile (the baseline run and optional paired experiment runs).

All other FreeCAD acceptance calls retain the 120-second default. These are workload-specific budgets, not a higher global default; the solver settings and acceptance thresholds remain unchanged.

The workflow also has container-only command budgets that do not change the FreeCAD application timeout: 240 seconds for targeted UI regression modules, and up to 360 seconds for the core/pytest Python validation groups.

## Consumers

The `freecad-test` action defaults to 120 seconds. When a caller supplies a non-default
`timeout-seconds`, the action passes that value both to the outer container command and, through
`FREECAD_APPLICATION_TIMEOUT_SECONDS`, to `tools/ci/run_freecad.py`. The runner reads the default from
`pyproject.toml` when no override is present and validates explicit values against the 600-second
maximum. The separate `freecad-container` action only bounds its container command; it does not set
the FreeCAD application override.

## What the timeout applies to

The **application budget** covers a single FreeCAD acceptance, screenshot or simulation invocation.
It is distinct from infrastructure budgets such as container setup, image pulls/builds and artifact publication.

## Changing the budget

Change the single default value in `pyproject.toml`, then run the focused regression tests:

```bash
python -m pytest tests/test_ci_configuration.py -k 'freecad_timeout or application_timeout'
```

Use an explicit action input only for a documented diagnostic requiring more time. Do not introduce
per-test script timers or duplicated workflow defaults.

## Repository retention policy

The canonical workflow's retention job runs daily at 03:00 UTC. A one-shot run can
also be activated by a commit pushed to `main` whose title starts with
`RUN MAINTENANCE CLEANUP`. The cleanup step passes the workflow token to the GitHub
CLI; repository write permissions alone do not authenticate `gh`.

The cleanup script uses conservative age and reference checks:

- Delete unprotected source branches in any namespace when their latest commit activity is older than
  7 days, excluding the default branch, open pull-request heads, and `simulation-evidence/*` refs.
  A branch can also be deleted sooner if its current SHA exactly matches a closed PR head SHA from
  the same repository. Evidence refs are retained because PR comments link directly to their files.
  Missing or unverifiable activity is retained. Process the oldest eligible branches first, up to
  250 deletions per execution, and report stale branches left pending.
- Delete only completed Actions runs older than 30 days, oldest first, up to 100
  runs per execution. Active/queued runs are not selected.
- Prune at most 50 PBD validation container versions per execution, and only when
  their versions are older than 30 days and their immutable tags are not used by
  `main`, open pull-request heads, or recent/active workflow-run commits. Missing
  or unverifiable tag metadata is retained.
- The `freecad-ci` base image is not a target of package cleanup.

If a run fails, inspect the maintenance job log before retrying. A failed listing
or permission check should stop cleanup before deletions; do not replace these checks
with age-only deletion.
