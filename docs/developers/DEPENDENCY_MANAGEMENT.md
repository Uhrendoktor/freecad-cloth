# Dependency management

`pyproject.toml` is the source of truth for Python runtime and development dependencies. Runtime requirements belong in `[project].dependencies`; tools used only for development, tests, or static analysis belong in the appropriate optional extra. Keep version ranges and exact pins intentional, and review upstream compatibility notes before accepting a dependency change.

## Updating dependencies

Dependabot pull requests are reviewed individually. For each update:

1. Confirm the package or action is used and that its proposed version matches the intended compatibility range or pin.
2. Review upstream release notes for Python-version, API, binary, native-extension, and security changes relevant to FreeCAD's Python 3.12 runtime.
3. Keep GitHub Actions pinned to immutable commit SHAs, with the release tag retained as a comment for review.
4. Run the canonical validation path. Static checks, focused tests, and the full FreeCAD/GUI/simulation acceptance matrix remain blocking where the change affects those surfaces.
5. Update developer documentation when a tool's role, version policy, or execution contract changes.

A green dependency-update check does not authorize changes to lint scope, type-checking mode, test assertions, artifact validation, geometry/collision criteria, solver settings, performance limits, or GUI acceptance thresholds. Repair compatibility in the implementation or the dependency declaration; do not reduce the acceptance contract to accommodate an update.

## Version authority

Do not maintain a second version matrix here. The authoritative declarations are:
- Python runtime/development dependencies and extras: `pyproject.toml`.
- Pre-commit hook revisions: `.pre-commit-config.yaml`.
- GitHub Actions: immutable commit SHAs in `.github/workflows/`, with release tags retained as comments.
- CI image/runtime build inputs: `docker/freecad-ci/Dockerfile` and the files it pins.

This guide owns the dependency review procedure; those configuration files own the actual versions. Link to the source file when recording a dependency decision instead of copying version values into another document.
