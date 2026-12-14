# 07 · Data model, persistence and architecture


Use this page when you need to decide whether a value should be edited, saved, rebuilt, or invalidated. For the user-facing sequence, begin with the [user guide](../users/USER_GUIDE.md); for recovery steps, use [troubleshooting](../users/TROUBLESHOOTING.md).

## The authority rule

FreeCAD Cloth uses one saved FreeCAD document as the persistence authority.

The system can have in-memory value objects, derived meshes and runtime solver state, but they must not become competing databases.

<pre>
Native Sketcher geometry
        │
        ▼
  PatternPiece + marks
        │
        ▼
 PatternIR / seam graph
        │
        ├──────────────► fitting scene
        │                     │
        │                     ▼
        │                DrapeTarget
        │                     │
        ▼                     ▼
 semantic sewing ───────► simulation inputs
                                │
                                ▼
                         PBD derived state
                                │
                                ▼
                           diagnostics</pre>

## What is authoritative

| Domain | Persistent authority | Derived |
| --- | --- | --- |
| Pattern | Native Sketcher + PatternPiece semantics | Preview/offset/mesh geometry |
| Sewing | Persisted semantic seam objects | Stitch samples / solver constraints |
| Fitting | Persisted placements and arrangement points | Viewport drag preview |
| Pose | Persisted skeleton joint rotations | Deformed mannequin mesh |
| Collision | Persisted DrapeTarget reference | Collision surface representation |
| Simulation | Persistent material/quality/pin/solver inputs | Particles, triangles, numerical state |
| Diagnostics | Interpretation of valid simulation state | Rendered maps/inspection views |

## Dependency direction

Package-level dependency direction and layer ownership are defined in
[Architecture](ARCHITECTURE.md). The data-model rules are narrower: the solver does not define
garment semantics, the GUI does not define persistence, and generated images do not define
product truth.

## Why this matters

This split provides explicit answers to common audit questions.

### What changed?

Look at the saved Sketcher geometry, PatternPiece metadata, seam objects, fitting state, pose state or simulation inputs.

### What must be rebuilt?

Look at the dependency boundary. Derived simulation state becomes stale when authoritative inputs change.

### Can the state survive reopening the FCStd?

Persistent data should round-trip through the FreeCAD document. GUI-only previews do not count.

### Can another solver be substituted later?

The solver sits behind <code>ClothSimulationBackend</code>. A future backend must consume the same semantic inputs and preserve reference behavior.

## Avatar architecture

The mannequin is a provider behind the target-neutral fitting/collision boundary, not a separate simulation architecture.

The provider exposes authored pose and collision data. Visual geometry and collision geometry may differ.

The fitting layer therefore does not need to know whether a target is the native mannequin, generic FreeCAD geometry or a future high-fidelity avatar provider.

## Simulation boundary

PositionBasedDynamics is the production physics runtime.

<code>freecad_cloth.simulation.ClothSolver</code> is an input/model assembly layer, not a second user-selectable solver. It must not become a competing integration or time-integration engine.

## Code ownership

For the canonical package map and module ownership, see [Architecture](ARCHITECTURE.md). Concrete canonical filenames and FreeCAD loader layouts are documented in [Project structure](PROJECT_STRUCTURE.md).
