# Project structure

Package ownership, dependency direction and domain boundaries are defined in
[Architecture](ARCHITECTURE.md). This page records canonical implementation files, naming
conventions and the FreeCAD loader layouts.

## Canonical implementation modules

- `sewing/SeamGraph.py` is the only seam graph.
- `pattern/SeamReference.py` is the only semantic edge-reference implementation.
- `shared/Collision.py` is the only collision-surface value contract.
- `simulation/SimulationQualityRuntime.py` is the only quality-aware runtime integration.

## Naming and compatibility

Production domain modules use the established PascalCase filenames (for example,
`AvatarModel.py` and `PatternGeometry.py`). Package entry points and infrastructure modules
use conventional lowercase names (`__init__.py`, `bootstrap.py`, `gui.py`, and
`workbench.py); tests and standalone tools use `test_*.py` and snake_case names.

Do not add alternate-name shims or `*_compat.py` files to preserve unpromised pre-release
internal paths: rename callers atomically. Keep a compatibility layer only for an explicitly
promised external API with a documented removal policy.

## Loader layouts

The classic root `Init.py`/`InitGui.py` loader and modern `freecad/freecad_cloth` loader are
thin adapters into `freecad_cloth/bootstrap.py`. The shared bootstrap owns icon-path setup,
command-contract validation and idempotent registration of all three workbenches. The
adapters contain no registration or domain implementation.

The repository root is reserved for FreeCAD bootstrap files, `sitecustomize.py`, metadata,
documentation and tooling.
