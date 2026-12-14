# External Library Evaluation

External libraries are adapters and developer tools, never replacements for the authoritative FreeCAD/Cloth document model.

## Python baseline

The project-wide supported Python baseline is **3.12 or newer**. This is reflected in packaging and the canonical FreeCAD CI runtime so optional PositionBasedDynamics integration can execute inside the same FreeCAD Python environment. Current upstream PositionBasedDynamics documentation requires Python >=3.12.

## Candidate matrix (research reference)

| Candidate | Capability | Proposed use | License / risk | Decision |
|---|---|---|---|---|
| pyPBD (PositionBasedDynamics Python bindings) | XPBD cloth, stitches, mesh/kinematic collision, self-collision, Python API | Production runtime through the canonical backend adapter | Apache-2.0; native dependency kept in the simulation extra | **Adopted** |
| PositionBasedDynamics upstream C++ source | Lower-level PBD/XPBD experiments, SDF collision, substeps and alternate parallel builds | Research comparator only; not a second production runtime | C++ dependency + ABI/build burden | **Research only** |
| ezdxf | DXF read/write, broad version support | Production DXF adapter | MIT; relatively low integration risk | **Candidate / P2** |
| trimesh | Mesh processing, topology/proximity/closest-point queries | Runtime nearest-surface clearance and accelerated diagnostics | Python dependency with Rtree spatial index | **Adopted / required** |
| Pillow | PNG decoding and image inspection | CI screenshot validation, evidence generation and artifact optimization | Development extra and pinned CI image; not required by the workbench runtime | **Adopted / development-only** |
| libigl | Geometry processing, remeshing, parametrization, distances; NumPy Python bindings | Derived-mesh/analysis utilities where OCCT is insufficient | Mixed optional modules/licensing; C++ dependency | **Evaluate selectively** |
| SciPy | Exact KD-tree nearest-neighbour queries | Garment-to-target vertex clearance | NumPy-based dependency, installed with the main package | **Adopted / required** |
| Shapely / GEOS | Robust 2D polygon predicates and line-distance operations | Pattern boundary validation and geometric queries | GEOS-backed dependency, installed with the main package | **Adopted / required** |
| svgpathtools | SVG paths, Bézier geometry, arc length, intersections | SVG interoperability and correspondence utilities | MIT; Python dependency | **Evaluate selectively** |
| meshio | Broad mesh import/export | Developer fixtures, benchmark interoperability | MIT; useful but not core | **Developer tooling** |
| pygalmesh / CGAL | Constrained/high-quality meshing | Derived simulation meshing experiments | GPL/CGAL dependency and packaging complexity | **Sandbox only** |
| vedo / VTK | Scientific visualization, scalar/vector fields, mesh analysis | Offline analysis and result inspection | Large dependency footprint | **Later / offline** |
| Seamly2D | Measurement-driven parametric patterns | Design/reference/interoperability research | GPL; do not embed core | **Reference only** |
| FreeSewing | Parametric pattern design and plugins | Pattern-model/workflow reference; possible import bridge | JS ecosystem; do not embed core | **Reference only** |

## PositionBasedDynamics status

The PositionBasedDynamics adapter is the production runtime boundary. PatternIR/SewingGraph/DrapeTarget remain authoritative; `ClothSimulationBackend` isolates FreeCAD document code from PositionBasedDynamics APIs.

The deterministic `ClothSystem` is input construction and validation logic, not a second physics backend. There is no XPBD fallback or runtime solver registry.

PositionBasedDynamics remains an optional **installation extra** so pattern/sewing-only installations can stay lightweight. When simulation is enabled, the workbench uses PositionBasedDynamics as the sole runtime physics implementation.

## Historical research tasks

The library investigation was tracked through issues #479–#481. Those issues are closed; the entries are retained only as historical traceability. They are not current implementation work items.

## Architecture and validation authority

FreeCAD/OCCT owns editable geometry and document persistence; Cloth semantic IDs own garment meaning; derived meshes and external-library results remain disposable. The canonical package/dependency boundaries are documented in [Architecture](ARCHITECTURE.md).

The Pydantic policy, numerical invariants, adopted geometry algorithms, executable evidence and benchmark commands are maintained in [Math validation](MATH_VALIDATION.md). Keep this page focused on library capability, licensing, adoption and packaging decisions rather than repeating those implementation contracts.

## Evidence reviewed

- PositionBasedDynamics documents distance, bending, pin and stitch constraints, mesh/kinematic and SDF collision, self-collision, spatial-hash broad phase, substeps, parallel solving and Python bindings; its current upstream README requires Python >=3.12 and Apache-2.0 licensing.
- libigl provides NumPy-native geometry processing and optional Triangle/CGAL-related modules.
- pygalmesh provides a Python frontend to CGAL mesh generation.
- ezdxf provides DXF creation/read/modify/write and current documentation lists MIT licensing.
- Shapely provides robust GEOS-backed polygon buffer and geometry operations.
- trimesh provides mesh processing and closest-point/proximity utilities.
- svgpathtools provides Bézier/SVG path operations including arc length and intersections.
- meshio provides broad mesh-format conversion and point/cell data handling.
- vedo provides VTK/NumPy mesh analysis and scalar-field visualization.
- Seamly2D and FreeSewing are useful references for measurement-driven and parametric pattern workflows but should not become core runtime dependencies.
