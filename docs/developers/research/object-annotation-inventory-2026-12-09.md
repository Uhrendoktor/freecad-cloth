# Frozen-main explicit `object` annotation inventory

**Audit date:** 2026-12-09  
**Source:** `main` SHA `6927205dd1119c6a80ee39227e9e439a7d83355a`  
**Detector:** `tools.check_documentation_contract.object_annotation_violations()`  
**Execution:** full-validation Actions run [#48379812162](https://github.com/Uhrendoktor/freecad-cloth/actions/runs/48379812162); report emitted by the Core Python group after verifying the pristine `tests/test_core.py` Git blob `4615c793d743390c318b84c895eb8790a7daedaf`.

## Result

| Measure | Result |
| --- | ---: |
| Tracked `.py` / `.pyi` files in clean archive | **348** |
| Explicit built-in `object` annotation findings | **198** |
| Files containing findings | **49** |
| AST parse errors | **0** |
| Runtime-only examples excluded from annotation findings | **83** |
| — runtime `object()` constructor calls | 61 |
| — runtime `object.__setattr__` calls/references | 22 |

The inventory is syntax-derived, not a grep count. Each finding includes the path, source line, syntactic subject, AST context, owning declaration, detector diagnostic, and nearby source lines. The one reporter-overlay path (`tests/test_core.py`) was loaded from the frozen source URL and checked against its expected Git blob SHA before being parsed. The other 347 paths came from the clean archive of the frozen commit.

## AST context

| Context | Findings |
| --- | ---: |
| Parameter annotations | 124 |
| Function return annotations | 45 |
| Annotated assignments / fields | 24 |
| Typing constructors / type-comment annotations | 4 |
| Type-alias value | 1 |

## Concentration by directory

| Directory | Findings |
| --- | ---: |
| `tests` | 69 |
| `freecad_cloth/sewing` | 39 |
| `freecad_cloth/common` | 24 |
| `freecad_cloth/simulation` | 23 |
| `freecad_cloth/pattern` | 20 |
| `freecad_cloth/avatar` | 11 |
| `tools/ci` | 11 |
| `tests/support` | 1 |

The largest individual files are `freecad_cloth/sewing/SeamOverlay.py` (25), `tests/freecad_screenshot_source.py` (22), `freecad_cloth/common/UiDesign.py` (16), `tests/freecad_realtime_benchmark.py` (14), `freecad_cloth/simulation/PositionBasedDynamicsBackend.py` (12), and `freecad_cloth/avatar/AnnyAvatarBackend.py` (9). The JSON report below is the canonical complete occurrence list.

## Classification and recommended replacements

### 1. Qt widgets, layouts, Coin nodes, and viewport interactions

Main concentrations: `freecad_cloth/common/UiDesign.py`, `freecad_cloth/sewing/SeamOverlay.py`, `freecad_cloth/pattern/SurfacePen.py`, `freecad_cloth/sewing/SewingNetworkCommands.py`, and the FreeCAD screenshot / realtime benchmark helpers under `tests/`.

`UiDesign.py` already defines useful structural protocols (`_Style`, `_StyledWidget`, `_StatusLabel`, `_Layout`, `_Panel`, `_VisibilityWidget`, `_FormLayout`, `_ScrollArea`), but those protocols themselves return `object` and accept `object` for widgets and layout classes. Tighten the methods to their actual Qt contract: mutating methods to `None` (and `setProperty` to its actual boolean result), concrete widget/layout class types under `TYPE_CHECKING`, and `make_disclosure` to its actual wrapper/toggle widget tuple. Replace `type[object]` with `type[QLayout]` or the narrowest accepted Qt layout type.

For Coin/viewport code, define small protocols for the consumed `addChild`, `point`, `translation`, `setValues`, and view hit-query operations; use the actual Coin node class for `_depth_buffer`, a seam-document protocol for document objects, and a typed hit-info `TypedDict`/mapping for `getObjectsInfo` results. Use a vector-like protocol (`x`, `y`, `z`) plus a tuple/sequence alternative for point inputs. Seam IDs are normalized to strings and should be typed accordingly.

### 2. FreeCAD documents, features, sketches, meshes, and geometric values

Main concentrations: `freecad_cloth/common/FreeCADCollision.py`, `freecad_cloth/pattern/PatternCommands.py`, `PatternIR.py`, `PatternMeshFreeCAD.py`, `PatternSketch.py`, `SketchAuthority.py`, `SurfacePen.py`, `freecad_cloth/sewing/SeamGraph.py`, and the native CAD portions of `tests/freecad_screenshot_source.py` / `tests/freecad_realtime_benchmark.py`.

Prefer native FreeCAD/Sketcher/Mesh types when safely importable by the installed stubs. Where runtime imports must stay optional/headless-safe, define path-local protocols for the exact consumed attributes and methods: document (`Objects`, `recompute`), FeaturePython proxy object (`PropertiesList`, `addProperty`, linked properties), sketch (`Geometry`, semantic edge IDs, shape), mesh topology (`Topology` or `Points`/`Facets`), and view/document access. `PatternIR.from_sketches` should accept a `Mapping[str, SketchGeometrySource]`, not an unstructured mapping of arbitrary values. `surface_from_freecad` can use overloads or a union of the supported mesh/shape protocols. Edge-vertex and point sequences should use the existing `Point2D`, `Point3D`, `FiniteNumber`, and explicit vertex/edge records.

### 3. pyPBD native model and collision objects

Main concentration: `freecad_cloth/simulation/PositionBasedDynamicsBackend.py` (12 findings), with related `ClothSolver.py`, `RealtimePreview.py`, `SimulationMeshQuality.py`, and `WorkflowReadinessGui.py`.

The backend already has `_NativePBDAPI`, `_NativePBDModel`, and related protocols. Complete those contracts for triangle-model handles, constraints, rigid-body mesh input, signed-distance-field values, and collision-projector state. In particular, type the `addTriangleModel` result, `getConstraints` sequence elements, `addBendingConstraints` triangle-model handle, `addRigidBody` vertex/mesh/SDF parameters, cached SDF and projector fields. Keep these protocols local to the optional pyPBD boundary; do not make the entire solver depend on the pyPBD package. In `ClothSolver`, the input contract is already `Iterable[Particle]` / `Iterable[DistanceConstraint]`; the intermediate `raw_particles` and `raw_constraints` lists can carry those concrete types instead of re-widening to `list[object]`.

### 4. Anny / upstream callable wrapper

`freecad_cloth/avatar/AnnyAvatarBackend.py` contains a small, coherent cluster around `_ForwardModel`, `_AnnyCallableModel`, and `_normalize_clad_body_pose_parameterization`. Preserve the dynamic upstream wrapper but express its callable relationship with a generic `ParamSpec`/return `TypeVar` or the most specific known Anny forward signature; avoid `Callable[..., object]` and `object` on variadic arguments/results. The shape-trace payload is diagnostic JSON and should use `JsonObject` / `JsonValue` or a trace-specific `TypedDict`.

This is a genuine external-library compatibility seam, but the inspected code does not establish a need for a broad built-in `object` exception. A narrow callable protocol/adapter is the appropriate first choice.

### 5. JSON, manifests, and metadata records

The repository already has recursive aliases in `freecad_cloth/common/JsonTypes.py`: `JsonValue` and `JsonObject`. Use these for truly JSON-compatible recursive data such as pattern metadata, SVG validation output, drape-classifier summaries, seam hit records when they are JSON-shaped, Anny shape traces, and test fixtures that mirror JSON output. For stable repository-owned schemas, prefer named `TypedDict` records (for example observation manifest/evidence records and SVG validation reports).

`tools/ci/check_artifact_budget.py` consumes GitHub artifact API records and repeatedly reads named fields such as `name`, `created_at`, `id`, and `size_in_bytes`; use an API response `TypedDict` for those fields (or `Mapping[str, JsonValue]` at the untrusted decode boundary, followed by a validated record). `tools/ci/create_agent_observation_bundle.py` emits a schema-controlled manifest and should have explicit manifest/evidence TypedDicts rather than generic dict values.

### 6. Numeric validation and geometry input boundaries

`freecad_cloth/common/ValidationModels.py` already imports `numbers.Real`, defines `FiniteNumber`, `Point2D`, `Point3D`, and validates numeric values before normalization. `_finite_real` and `validate_finite_number` should accept `Real` (with the existing boolean rejection), and point validators should describe candidate coordinate sequences using `Sequence[Real]` / `Iterable[Sequence[Real]]` or a dedicated input alias. `SimulationQuality.normalize_color_rgb` likewise consumes numeric channels and should use `Iterable[Real]`. Skeleton JSON decoding in `HumanoidMesh._valid_skeleton_payload` should accept `JsonValue`/`JsonObject` rather than `object`.

### 7. Command callbacks and injected collaborators

Main concentrations: `common/CommandAdapter.py`, `pattern/PatternCommands.py`, `pattern/PatternMarks.py`, `sewing/SewingCommands.py`, `sewing/SewingNetworkCommands.py`, and both workbench modules. Give each callback its actual argument/return contract. Use `Callable[[], None]` for side-effect-only focus/registration sinks where confirmed by their implementations; use `ParamSpec` and a return `TypeVar` for true pass-through adapters; and use narrow Protocols for panel-state holders. `CommandCallable = Callable[[], object]` / `Activated() -> object` should become a generic command adapter preserving its callback result type, or a `None`-returning handler if the command protocol intentionally discards results.

### 8. Test fixtures and mocks

Test-only occurrences should not be exempted by location. Replace fake geometry with small local fake classes/protocols, event payloads with `TypedDict`s, JSON fixtures with `JsonValue`/`JsonObject`, and invalid numeric test parameters with a union of the concrete tested input kinds. For mocks intentionally accepting any call signature, use an appropriately typed `Callable[..., NoReturn]` or a declared protocol instead of annotating every argument as `object`.

## Unavoidable-boundary assessment

No occurrence in this inventory has been demonstrated to require a blanket `object` annotation. The real dynamic boundaries are FreeCAD/Sketcher/Mesh, PySide/Qt, Pivy/Coin, pyPBD, and the Anny/clad-body model wrapper. Their APIs may require narrow structural protocols or local stubs because they are optional native bindings, but the available call sites consume identifiable methods/attributes. Keep any future exception exact to a path and symbol and justify it against the native-binding API; do not add a blanket module or package allowlist.

## Prioritized implementation batches

1. **High-yield data contracts:** replace JSON-shaped dictionaries in `PatternModel`, `PatternSvgValidation`, `DrapeFailureClassifier`, `check_artifact_budget`, `create_agent_observation_bundle`, and trace/report helpers with existing recursive aliases or schema-specific TypedDicts.
2. **Scalar and geometry boundaries:** reuse `Real`, `FiniteNumber`, `Point2D`, `Point3D`, and coordinate/vertex aliases in `ValidationModels`, `SimulationQuality`, `SeamGraph`, and geometry adapters.
3. **Qt/FreeCAD UI and document protocols:** tighten `UiDesign`, `SeamOverlay`, `SketchAuthority`, `PatternMeshFreeCAD`, `PatternSketch`, `SurfacePen`, and the screenshot/benchmark support modules.
4. **Native simulation protocols:** complete pyPBD triangle-model, constraint, rigid-body, SDF, and projector protocols; remove object-typed intermediate containers in `ClothSolver`.
5. **Command/callback contracts:** type command, focus, factory, registrar, menu, toolbar, and overlay collaborators using exact call signatures, `ParamSpec`, and `TypeVar` where pass-through semantics are needed.
6. **Test fixtures:** replace remaining untyped test doubles and parameterized arbitrary values with typed fake classes, protocols, TypedDicts, and explicit input unions.

## CI recommendation

Reuse `object_annotation_violations()` on every changed `.py`/`.pyi` file, but compare stable AST finding identities against the base version rather than only comparing per-file counts. A useful identity includes repository path, owning symbol/qualified owner path, syntactic role (parameter/return/assignment/type alias/typing constructor), target name, and normalized annotation AST. This prevents a same-count replacement from hiding a newly introduced occurrence. Preserve the existing legacy-debt ratchet while prohibiting new occurrences. Add regression cases for aliases/import aliases, forward references, nested/PEP 695 aliases, `cast` targets, TypeVar/NewType/typing constructors, and type comments. Runtime `object()` calls, `object.__setattr__`, and class-base expressions must remain legal and should have explicit negative tests.

## Reproducible verification

Run the full detector directly over tracked files from the target commit:

```sh
python - <<'PY'
import subprocess
from pathlib import Path
from tools.check_documentation_contract import object_annotation_violations

for name in subprocess.check_output(["git", "ls-files", "*.py", "*.pyi"], text=True).splitlines():
    path = Path(name)
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        print(f"{name}: cannot read source: {exc}")
        continue
    for finding in object_annotation_violations(source, name):
        print(finding)
PY
```

For changed-file enforcement, run `python tools/ci/check_changed_python_types.py --base main`; its current count ratchet passed on the audit harness head. The full frozen-source result is stored in the adjacent JSON file.

## Complete path/line/symbol index

The adjacent JSON is authoritative and contains every finding plus its full source context and all excluded runtime examples. This compact index makes the 49 affected files searchable:

- `freecad_cloth/avatar/AnnyAvatarBackend.py` (9): `94 — forward (annotated assignment or field)`, `126 — original_forward (annotated assignment or field)`, `128 — normalized_forward return value (function return annotation)`, `113 — model (parameter annotation)`, `100 — args (parameter annotation)`, `100 — kwargs (parameter annotation)`, `128 — args (parameter annotation)`, `128 — kwargs (parameter annotation)`, `749 — payload (parameter annotation)`
- `freecad_cloth/avatar/FittingCommands.py` (1): `1479 — cast target type (typing constructor or type-comment annotation)`
- `freecad_cloth/avatar/HumanoidMesh.py` (1): `228 — payload (parameter annotation)`
- `freecad_cloth/common/CommandAdapter.py` (2): `8 — CommandCallable type alias (type alias value)`, `77 — Activated return value (function return annotation)`
- `freecad_cloth/common/FreeCADCollision.py` (1): `10 — obj (parameter annotation)`
- `freecad_cloth/common/UiDesign.py` (16): `486 — make_disclosure return value (function return annotation)`, `19 — unpolish return value (function return annotation)`, `30 — polish return value (function return annotation)`, `53 — setProperty return value (function return annotation)`, `65 — update return value (function return annotation)`, `77 — setText return value (function return annotation)`, `88 — setWordWrap return value (function return annotation)`, `103 — setContentsMargins return value (function return annotation)`, `117 — setSpacing return value (function return annotation)`, `132 — setStyleSheet return value (function return annotation)`, `166 — setVisible return value (function return annotation)`, `402 — layout_type (parameter annotation)`, `19 — widget (parameter annotation)`, `30 — widget (parameter annotation)`, `151 — _widget_type (parameter annotation)`, `424 — cast target type (typing constructor or type-comment annotation)`
- `freecad_cloth/common/ValidationModels.py` (5): `30 — value (parameter annotation)`, `621 — value (parameter annotation)`, `633 — value (parameter annotation)`, `645 — values (parameter annotation)`, `657 — values (parameter annotation)`
- `freecad_cloth/pattern/PatternCommands.py` (4): `69 — create_sketch_fn (parameter annotation)`, `100 — create_piece_fn (parameter annotation)`, `101 — create_sketch_fn (parameter annotation)`, `241 — create_sketch_fn (parameter annotation)`
- `freecad_cloth/pattern/PatternIR.py` (1): `291 — sketches (parameter annotation)`
- `freecad_cloth/pattern/PatternMarks.py` (1): `191 — function (parameter annotation)`
- `freecad_cloth/pattern/PatternMeshFreeCAD.py` (2): `81 — mesh_shape_from_outline return value (function return annotation)`, `129 — native (parameter annotation)`
- `freecad_cloth/pattern/PatternModel.py` (2): `24 — _empty_metadata return value (function return annotation)`, `38 — metadata (annotated assignment or field)`
- `freecad_cloth/pattern/PatternSketch.py` (1): `93 — sketch (parameter annotation)`
- `freecad_cloth/pattern/PatternSvgValidation.py` (1): `59 — render_svg_for_validation return value (function return annotation)`
- `freecad_cloth/pattern/SketchAuthority.py` (6): `115 — attach return value (function return annotation)`, `14 — obj (parameter annotation)`, `40 — obj (parameter annotation)`, `115 — obj (parameter annotation)`, `115 — sketch (parameter annotation)`, `69 — obj (parameter annotation)`
- `freecad_cloth/pattern/SurfacePen.py` (2): `1218 — _finish_reference_points return value (function return annotation)`, `1218 — document (parameter annotation)`
- `freecad_cloth/sewing/SeamGraph.py` (1): `384 — edge_vertices (parameter annotation)`
- `freecad_cloth/sewing/SeamOverlay.py` (25): `398 — _depth_buffer return value (function return annotation)`, `460 — _canonical_seams return value (function return annotation)`, `576 — hits (annotated assignment or field)`, `79 — seam_ids (parameter annotation)`, `132 — seam_id (parameter annotation)`, `132 — hovered_seam_id (parameter annotation)`, `160 — point (parameter annotation)`, `182 — points (parameter annotation)`, `302 — points (parameter annotation)`, `359 — parent (parameter annotation)`, `421 — parent (parameter annotation)`, `423 — point (parameter annotation)`, `460 — document (parameter annotation)`, `487 — document (parameter annotation)`, `560 — document (parameter annotation)`, `560 — view (parameter annotation)`, `850 — gui (parameter annotation)`, `850 — document (parameter annotation)`, `942 — document (parameter annotation)`, `1004 — document (parameter annotation)`, `1053 — document (parameter annotation)`, `629 — view (parameter annotation)`, `629 — document (parameter annotation)`, `669 — event_info (parameter annotation)`, `701 — document (parameter annotation)`
- `freecad_cloth/sewing/SewingCommands.py` (6): `376 — correspondence_report_fn (parameter annotation)`, `540 — focus_fn (parameter annotation)`, `601 — focus_fn (parameter annotation)`, `623 — focus_fn (parameter annotation)`, `644 — apply_colors_fn (parameter annotation)`, `645 — refresh_overlay_fn (parameter annotation)`
- `freecad_cloth/sewing/SewingNetworkCommands.py` (5): `42 — get_active_network_task_panel return value (function return annotation)`, `29 — get return value (function return annotation)`, `33 — set return value (function return annotation)`, `27 — self._panel (annotated assignment or field)`, `33 — panel (parameter annotation)`
- `freecad_cloth/sewing/workbench.py` (2): `81 — toolbar_sink (parameter annotation)`, `82 — menu_sink (parameter annotation)`
- `freecad_cloth/simulation/ClothSolver.py` (2): `116 — raw_particles (annotated assignment or field)`, `128 — raw_constraints (annotated assignment or field)`
- `freecad_cloth/simulation/DrapeFailureClassifier.py` (1): `103 — summarize_classification return value (function return annotation)`
- `freecad_cloth/simulation/PositionBasedDynamicsBackend.py` (12): `570 — _PBD_COLLISION_SDF_CACHE (annotated assignment or field)`, `116 — getVertices return value (function return annotation)`, `199 — addTriangleModel return value (function return annotation)`, `223 — getConstraints return value (function return annotation)`, `382 — generateSDF return value (function return annotation)`, `692 — self._collision_sdf (annotated assignment or field)`, `697 — self._collision_projector (annotated assignment or field)`, `211 — _triangle_model (parameter annotation)`, `221 — _triangle_model (parameter annotation)`, `247 — vertex_data (parameter annotation)`, `248 — mesh (parameter annotation)`, `251 — sdf (parameter annotation)`
- `freecad_cloth/simulation/RealtimePreview.py` (1): `335 — Proxy (annotated assignment or field)`
- `freecad_cloth/simulation/SimulationMeshQuality.py` (1): `20 — piece (parameter annotation)`
- `freecad_cloth/simulation/SimulationQuality.py` (1): `40 — value (parameter annotation)`
- `freecad_cloth/simulation/workbench.py` (3): `24 — toolbar_sink (parameter annotation)`, `25 — menu_sink (parameter annotation)`, `49 — register_fn (parameter annotation)`
- `freecad_cloth/simulation/WorkflowReadinessGui.py` (2): `27 — scene (parameter annotation)`, `29 — target_status_fn (parameter annotation)`
- `tests/freecad_avatar_screenshot.py` (2): `175 — _body_shape_gallery_profiles return value (function return annotation)`, `189 — profile (parameter annotation)`
- `tests/freecad_drape_debug.py` (2): `38 — _arc_through_midpoint (annotated assignment or field)`, `38 — cast target type (typing constructor or type-comment annotation)`
- `tests/freecad_realtime_benchmark.py` (14): `84 — make_piece return value (function return annotation)`, `179 — __getattr__ return value (function return annotation)`, `199 — __getattr__ return value (function return annotation)`, `259 — patches (annotated assignment or field)`, `47 — doc (parameter annotation)`, `47 — scene (parameter annotation)`, `338 — obj (parameter annotation)`, `345 — obj (parameter annotation)`, `345 — state (parameter annotation)`, `356 — surface (parameter annotation)`, `410 — obj (parameter annotation)`, `410 — positions (parameter annotation)`, `410 — triangles (parameter annotation)`, `429 — document (parameter annotation)`
- `tests/freecad_screenshot_source.py` (22): `798 — _seam_coherence return value (function return annotation)`, `1955 — _call_host_method return value (function return annotation)`, `308 — Shape (annotated assignment or field)`, `340 — source_signature (annotated assignment or field)`, `348 — source_signature (annotated assignment or field)`, `2861 — target_relative_piece_placement return value (function return annotation)`, `102 — dialog (parameter annotation)`, `409 — panel (parameter annotation)`, `445 — panel (parameter annotation)`, `619 — mesh (parameter annotation)`, `651 — mesh (parameter annotation)`, `663 — view (parameter annotation)`, `876 — target (parameter annotation)`, `877 — collision_surface (parameter annotation)`, `878 — solver_collision_surface (parameter annotation)`, `959 — collision_surface (parameter annotation)`, `1290 — doc (parameter annotation)`, `1468 — grainline (parameter annotation)`, `1955 — target (parameter annotation)`, `1955 — args (parameter annotation)`, `1974 — view (parameter annotation)`, `720 — point (parameter annotation)`
- `tests/freecad_surface_pen_smoke.py` (1): `103 — _mouse return value (function return annotation)`
- `tests/support/freecad_input.py` (1): `271 — candidates (annotated assignment or field)`
- `tests/test_agent_observation_bundle.py` (1): `45 — _create return value (function return annotation)`
- `tests/test_avatar_fitting.py` (1): `324 — _args (parameter annotation)`
- `tests/test_canonical_python_validation_contract.py` (1): `411 — _valid_workbench_benchmark_metrics return value (function return annotation)`
- `tests/test_drape_visual_sanity.py` (2): `67 — _mesh (parameter annotation)`, `67 — _points (parameter annotation)`
- `tests/test_humanoid_mesh.py` (1): `61 — payload (parameter annotation)`
- `tests/test_pattern_simulation_adapter.py` (4): `303 — native_edge_records return value (function return annotation)`, `331 — native_edge_records return value (function return annotation)`, `303 — _piece (parameter annotation)`, `331 — _piece (parameter annotation)`
- `tests/test_sewing_network.py` (1): `167 — _seams (parameter annotation)`
- `tests/test_sewing_show2d.py` (1): `100 — added (annotated assignment or field)`
- `tests/test_sewing_workbench.py` (3): `124 — placement (parameter annotation)`, `78 — _args (parameter annotation)`, `89 — _args (parameter annotation)`
- `tests/test_simulation_quality.py` (7): `334 — _readiness_target_status return value (function return annotation)`, `305 — pieces (parameter annotation)`, `306 — extra_objects (parameter annotation)`, `308 — fitting (parameter annotation)`, `332 — _target (parameter annotation)`, `353 — scene (parameter annotation)`, `461 — _target (parameter annotation)`
- `tests/test_sketch_authority.py` (3): `67 — Geometry (annotated assignment or field)`, `135 — cast target type (typing constructor or type-comment annotation)`, `69 — geometry (parameter annotation)`
- `tests/test_validation_models.py` (3): `61 — value (parameter annotation)`, `72 — face (parameter annotation)`, `111 — count (parameter annotation)`
- `tools/ci/check_artifact_budget.py` (8): `54 — latest_artifacts_by_name return value (function return annotation)`, `232 — fetch_artifact_page return value (function return annotation)`, `283 — fetch_run_artifacts return value (function return annotation)`, `66 — latest (annotated assignment or field)`, `274 — normalized (annotated assignment or field)`, `294 — artifacts (annotated assignment or field)`, `53 — artifacts (parameter annotation)`, `96 — artifacts (parameter annotation)`
- `tools/ci/create_agent_observation_bundle.py` (3): `224 — create_observation_bundle return value (function return annotation)`, `270 — evidence (annotated assignment or field)`, `287 — manifest (annotated assignment or field)`

## Excluded runtime examples

The detector inventory separately retained 61 runtime `object()` constructor calls and 22 `object.__setattr__` calls/references. These are expressions/operations, not annotations. No class fallback base use was present in the excluded runtime set.