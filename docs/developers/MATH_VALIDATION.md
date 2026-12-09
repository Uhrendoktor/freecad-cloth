# Numeric validation and mathematical contracts

## Boundary-validation policy

Pydantic v2 is the runtime validation boundary for external and cross-module geometry, correspondence, measurement and diagnostic records. `freecad_cloth.common.ValidationModels` owns the shared schemas. Models are frozen and reject unknown fields; they reject NaN/infinity, booleans masquerading as numbers, fractional/string mesh indices, invalid sample counts and out-of-range connectivity before geometry algorithms run. Integer coordinates normalize to floats; mesh indices and sample counts remain exact integers.

The CI policy in `tools/ci/check_pydantic_models.py` rejects stdlib `dataclasses.dataclass` decorators anywhere under the production `freecad_cloth/` package. Production data-carrier dataclasses must use `pydantic.dataclasses.dataclass` or `pydantic.BaseModel`; do not introduce ordinary stdlib dataclasses for internal records as a workaround. A narrow exception is permitted only when a concrete FreeCAD native serialization incompatibility is documented and an existing named regression test proves it. The current `FREECAD_SERIALIZATION_EXCEPTIONS` mapping is empty.

Pydantic validation occurs at record construction, not around every arithmetic operation. Internal math then operates on normalized values. Hypothesis explores generated inputs and stateful mutation sequences; CrossHair symbolically checks selected pure-Python contracts. These tools find counterexamples but do not prove the entire FreeCAD/OCCT/native application correct.

## Invariants and executable evidence

| Area | Contract | Tests |
| --- | --- | --- |
| Pattern geometry | Finite 2D control points; finite non-negative seam allowance; positive finite rectangle dimensions; integral sample counts | `tests/test_validation_models.py`, `tests/test_pattern_geometry.py` |
| Mesh arrays | Every vertex is a finite 3D point; each face has exactly three integral, in-range indices | `tests/test_validation_models.py`, `tests/test_mesh_validation.py` |
| PNG capture | Pillow verifies and decodes PNG data; NumPy derives pixel statistics; Pydantic validates policy and metric consistency | `tests/test_visual_capture_validation.py`, `tests/test_validation_models.py` |
| Triangulation | Validate Triangle output before indexing; preserve authored-boundary mapping; reject non-finite area limits; compare measured mesh area with polygon area | `tests/test_mesh.py`, `tests/test_pattern_geometry.py` |
| Seam correspondence | Positive finite lengths; tolerance in [0, 1); non-empty normalized ranges; mappings preserve or reverse endpoint order within the destination range | `tests/test_sewing_correspondence.py`, `tests/test_property_contracts.py` |
| Point-to-segment distance | GEOS computes distance to sampled line geometry; generated tests check non-negativity, endpoint bounds and orientation invariance | `tests/test_mesh.py` |
| Arc-length sampling | Finite points of consistent dimension; finite positive total length; selected indices remain distinct and ordered | `tests/test_property_contracts.py` |
| Solver input | Distance symmetry and non-negativity for representable inputs; finite solver state; pins preserve zero inverse mass | `tests/test_property_contracts.py` |

## Geometry-library decisions

- **Triangle** owns constrained Delaunay triangulation and mesh refinement. Its output is validated before index-based access. Boundary-vertex reconciliation builds one quantized-coordinate index instead of rescanning every output vertex for each authored boundary point.
- **SciPy** provides one exact `scipy.spatial.cKDTree` nearest-target-vertex query for every non-empty vertex set. There is no scalar production fallback; non-finite or unrepresentable results fail closed.
- **Trimesh/Rtree** provide nearest-surface clearance and accelerated mesh diagnostics/point-containment queries. Nearest-surface queries require the spatial index. Guarded ray-parity or NumPy/SciPy paths remain only for the documented mesh-health/point-containment compatibility cases when the optional spatial-index backend is unavailable.
- **Python `math.dist`** handles Euclidean point distances. It avoids hand-written square/sum/square-root loops and does not silently truncate mismatched dimensions.
- **Shapely/GEOS** provides point-to-segment distance, authored-segment provenance queries and the `PatternMesh` polygon-simplicity predicate. Curves are sampled once per mapping operation. `SurfacePen.polygon_self_intersects` retains its tolerance-aware predicate because near-coincident touch handling is part of that authoring contract.
- **FreeCAD Part/OCCT** remains authoritative for native editable geometry and offsets. Shapely `buffer` is not a drop-in seam-allowance implementation: join styles, collapsed concavities, self-intersections and ring ordering can alter authored topology.
- **Pillow/NumPy/Pydantic** validate rendered evidence and its computed image/mesh metrics; they do not replace the source FreeCAD document or the semantic geometry model.
- Optional geometry/visualization libraries such as svgpathtools, libigl, meshio and vedo remain candidates or offline tools until a concrete production path and FreeCAD packaging/runtime compatibility are demonstrated. Do not duplicate a geometry kernel merely to remove loops that preserve semantic identities a library does not know about.

## Benchmarking and executable contracts

Run the geometry-library comparison after `python -m pip install -e .`:

```bash
python tools/benchmarks/benchmark_geometry_libraries.py --sizes 128 512 1024
```

The benchmark compares result equivalence and local timings. Timings are informative only; no hardware-sensitive threshold is used as a CI assertion.

The canonical static gate runs CrossHair against `tools/crosshair_contracts.py`. Those contracts call production implementations for particle distance, seam-parameter mapping, interpolation and line intersection; the file is not a duplicate implementation of those formulas. CrossHair explores supported paths and reports counterexamples to the assertions. It is not a complete proof of arbitrary Python, IEEE-754 behaviour, FreeCAD/OCCT or native PositionBasedDynamics code. Hypothesis tests and native integration/visual acceptance remain separate validation layers.

## References

- [Pydantic strict mode](https://pydantic.dev/docs/validation/2.12/concepts/strict_mode/)
- [Hypothesis quickstart](https://hypothesis.readthedocs.io/en/latest/quickstart.html)
- [Trimesh proximity queries](https://trimesh.org/trimesh.proximity.html)
