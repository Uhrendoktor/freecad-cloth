# FreeCAD Cloth repository guidance

Use AGENTS.md as the primary repository instruction contract.

Architecture:
- FreeCAD document persistence and native geometry are authoritative.
- Cloth domain objects own garment meaning.
- Derived meshes, collision data and solver state are rebuildable.
- PositionBasedDynamics is the production runtime solver.
- docs/developers/ARCHITECTURE.md and docs/developers/PROJECT_STRUCTURE.md define the detailed boundaries.

Current task state:
- Verify the current branch HEAD before making state claims.
- Use the governing GitHub issue or pull request as the durable task record.
- Treat exact-head checks and artifacts as task-local evidence, not copied repository status.

Execution:
- Use .github/workflows/canonical-execution.yml as the canonical acceptance path.
- Do not add parallel workflows or parallel document/domain models.
- For simulation work, also read the nested simulation agent instructions.
