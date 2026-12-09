> Planning matrix only: this document describes sequencing and desired capability boundaries. It is not a live implementation-status record. Verify current behavior against the current branch, focused tests, and the governing GitHub issue or pull request.

# Feature capability matrix

This document is the supervisor-level planning reference for turning the three
workbenches into a CLO-like garment workflow without copying CLO's internals.

## What a mature garment workflow normally needs

| Area | Prototype | MVP | Production |
|---|---|---|---|
| Pattern geometry | Native Sketcher PatternPiece | Stable semantic references, seam allowance, notches, grainlines | Grading, production annotations, robust topology repair |
| Sewing | Pairwise seams | M:N/free sewing, direction, correspondence, validation | Easing, seam groups, automatic sewing assistance |
| 2D/3D relationship | Explicit arrangement | Persistent arrangement + fitting scene | 3D editing/tape/flatten/extraction workflows |
| Avatar/target | Deterministic mannequin | Human mannequin + arbitrary FreeCAD target | Higher-fidelity provider, poses, measurements, fitting suit |
| Fabric | Basic material | Density, thickness, stretch, shear, bend, friction, presets | Measurement/calibration workflow and material libraries |
| Simulation | Deterministic CPU reference | Quality presets, collisions, reset/step/debug | Optional accelerated backend after parity evidence |
| Diagnostics | Status + invalidation reason | Fit/strain/stress inspection primitives | Fit, stress, strain and pressure maps; numerical inspection |
| Production 2D | Export basics | DXF/SVG/TechDraw path | Grading, marker/nesting, manufacturing validation |
| Trims/construction | Out of scope | Core semantic placeholders | Buttons, buttonholes, zippers, bindings, piping, pleats |
| Presentation | FreeCAD viewport | Stable garment scene | Materials/textures, render-oriented presentation |

CLO's current workflow confirms that fitting is not just simulation: it combines
sewing/drape with fit maps and garment/Avatar measurements. Its simulation UI
also separates faster normal simulation from more accurate fitting-oriented
modes. These concepts map well to Cloth's existing quality/material and
DrapeTarget boundaries.

## UI/UX reference

The shared task-panel hierarchy, progressive-disclosure, selection, recovery,
accessibility and viewport conventions are defined in the [UI style guide](UI_STYLE_GUIDE.md).
The per-window design decisions and remaining implementation gaps are in the
[UI/UX review](UI_UX_REVIEW.md). This matrix records desired capabilities, not
another set of panel-layout rules.

## Avatar direction

Avatar providers remain behind the target-neutral `DrapeTarget` boundary; visual
and collision geometry may differ, and provider/pose/geometry changes invalidate
target-dependent derived state. The persistence and provider contract is defined
in [Architecture](ARCHITECTURE.md) and [Data model](DATA_MODEL.md). This matrix
does not define a second avatar architecture.

## Release sequencing

This page is a capability taxonomy, not a live implementation checklist. The
canonical Prototype/P0 → MVP/P1 → Production priorities, dependencies and
explicitly deferred scope live in the [Roadmap](ROADMAP.md). Do not infer
implementation status from the columns in the matrix.

## Research basis

The feature categories above were cross-checked against CLO's public support
material in August 2026, including simulation modes, auto fitting, free sewing,
fit maps, avatar properties, and 3D garment/Avatar measurement workflows.
