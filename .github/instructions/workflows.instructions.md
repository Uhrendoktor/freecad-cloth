---
applyTo: ".github/workflows/**/*.yml,.github/workflows/**/*.yaml"
---

- Keep one canonical workflow and fail-closed acceptance checks.
- Preserve least-privilege permissions and exact PR-head checkout.
- Keep untrusted pull-request code off privileged self-hosted runners.
- Do not introduce parallel workflows or pull_request_target-based brokers.

- Keep `.github/workflows/canonical-execution.yml` as the single reusable execution engine. Its two thin entrypoints are `commit-validation.yml` (`pull_request` and `merge_group` full validation, plus scheduled/manual validation) and `main-publication.yml` (main-branch publication); do not add another engine. The required check is `Required merge validation`. Keep the temporary `Explicit full validation / Accumulated artifact budget` compatibility check until the repository ruleset is changed to the new context.
- Workflow YAML is orchestration only: FreeCAD Docker lifecycle belongs in `.github/actions/freecad-container`; FreeCAD launches and Xvfb belong in `tools/ci/run_freecad.py`.
- Every FreeCAD acceptance, screenshot, and simulation invocation goes through `.github/actions/freecad-test`. The application budget is defined once in `[tool.freecad_cloth.ci]` in `pyproject.toml`; do not hardcode or duplicate it in workflows or actions.
- Do not put `docker run`, `docker create`, or `docker cp` in the canonical workflow.
- Prefer matrices for equivalent acceptance cases and independent jobs for expensive visual/simulation cases so hosted jobs retain wall-clock parallelism.
- Main-branch, schedule, and trusted manual runs must not be superseded after starting; only pull-request runs may use cancellation.
- All external Actions referenced by the workflow or local CI composites must be pinned to full commit SHAs.
