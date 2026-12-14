# Copyright (C) 2026 FreeCAD Cloth contributors
"""Import-safe shared FreeCAD/PBD diagnostic and ladder helpers.

The module provides callable infrastructure only. It does not launch tests,
create documents, start timers, or open output files during import.
"""

from __future__ import annotations

import json
import math
import os
import time
from dataclasses import dataclass
from numbers import Real
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, Protocol, cast

from freecad_cloth.common.garment_document import FreeCADDocumentObjectProtocol
from freecad_cloth.common.JsonTypes import JsonObject, JsonValue
from freecad_cloth.shared.Collision import CollisionSurface

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from types import ModuleType

Point3 = tuple[float, float, float]
Triangle3 = tuple[int, int, int]


class _NativeVector(Protocol):
    """Read-only XYZ coordinates exposed by FreeCAD vectors."""

    @property
    def x(self) -> float:
        """Return the horizontal model coordinate."""
        ...

    @property
    def y(self) -> float:
        """Return the vertical model coordinate."""
        ...

    @property
    def z(self) -> float:
        """Return the depth model coordinate."""
        ...


class _NativeShape(Protocol):
    """Native FreeCAD shape operations used by diagnostic clearance checks."""

    def isNull(self) -> bool:
        """Return whether the shape has no topological content."""
        ...

    def isInside(self, point: _NativeVector, tolerance: float, on_boundary: bool) -> bool:
        """Test whether a point lies inside the closed native shape."""
        ...

    def tessellate(
        self,
        deflection: float,
    ) -> tuple[Sequence[_NativeVector], Sequence[Sequence[int]]]:
        """Return a tessellated vertex and triangle view of the shape."""
        ...


class _NativeMesh(Protocol):
    """Native FreeCAD mesh topology and containment operations."""

    Topology: tuple[Sequence[_NativeVector], Sequence[Sequence[int]]]

    def isInside(self, point: _NativeVector, tolerance: float, on_boundary: bool) -> bool:
        """Test whether a point lies inside the native triangle mesh."""
        ...


class _ViewProvider(Protocol):
    """Visibility field changed when diagnostic collision geometry is created."""

    Visibility: bool


class _SourceFeature(FreeCADDocumentObjectProtocol, Protocol):
    """Avatar or collision feature inspected by the PBD diagnostic helpers."""

    Shape: _NativeShape | None
    Mesh: _NativeMesh | None


class _DrapeTargetFeature(FreeCADDocumentObjectProtocol, Protocol):
    """Persisted target identity and source signature fields recorded by the ladder."""

    SourceObject: FreeCADDocumentObjectProtocol | None
    TargetType: str
    CollisionTriangleCount: int
    CollisionVertexCount: int


class _PatternPieceFeature(FreeCADDocumentObjectProtocol, Protocol):
    """PatternPiece document link accepted by the diagnostic simulation scene."""

    PieceId: str
    PatternType: str


class _PBDBackend(Protocol):
    """Deterministic solver state consumed by the diagnostic ladder."""

    solver_collision_surface: CollisionSurface

    def positions(self) -> Sequence[Point3]:
        """Return the backend's current particle coordinates."""
        ...


class _PBDBase(Protocol):
    """Native simulation base fields required by collision and seam diagnostics."""

    backend: _PBDBackend
    collision_surface: CollisionSurface | None
    panel_triangles: Mapping[str, Sequence[Triangle3]]
    seam_stitch_pairs: Mapping[str, Sequence[tuple[int, int]]]


class _SimulationProxy(Protocol):
    """Production proxy hook used to restore the current PBD runtime."""

    def _base_or_restore(self) -> _PBDBase:
        """Return or rebuild the deterministic simulation base."""
        ...


class _SimulationScene(FreeCADDocumentObjectProtocol, Protocol):
    """Persisted simulation fields assigned or inspected by the ladder helpers."""

    Proxy: _SimulationProxy
    Steps: int
    DrapeTarget: _DrapeTargetFeature | None
    QualityPreset: str
    ParticleDistance: float
    SolverIterations: int
    SolverSubsteps: int
    TimeStep: float
    GravityX: float
    GravityY: float
    GravityZ: float
    FabricFriction: float
    PinMode: str
    PinSelection: list[str]
    FabricTransparency: int
    ClothPieces: list[_PatternPieceFeature]
    SeamSelection: list[str]
    StitchSamples: int


class _FreeCADDocument(Protocol):
    """Document recomputation operation captured for a diagnostic checkpoint."""

    def recompute(self) -> None:
        """Recompute the persisted document after a solver step."""
        ...


class _DiagnosticCube(FreeCADDocumentObjectProtocol, Protocol):
    """Part feature created as the controlled collision source for a ladder case."""

    Shape: _NativeShape
    ViewObject: _ViewProvider


class _DiagnosticCubeDocument(Protocol):
    """Document method required to create the controlled collision cube."""

    def addObject(self, object_type: str, name: str) -> _DiagnosticCube:
        """Create a native document feature with the requested internal name."""
        ...

    def recompute(self) -> None:
        """Recompute the document after changing target geometry."""
        ...


class _Viewport(Protocol):
    """View actions used to orient and capture diagnostic evidence."""

    def setCameraType(self, camera_type: str) -> None:
        """Select the perspective or orthographic camera mode."""
        ...

    def fitAll(self) -> None:
        """Fit the visible document geometry into the active viewport."""
        ...

    def saveImage(self, path: str, width: int, height: int, background: str) -> None:
        """Persist a viewport screenshot with explicit dimensions and background."""
        ...


class _ProximityQuery(Protocol):
    """Nearest-point operation exposed by the optional Trimesh acceleration mesh."""

    def on_surface(
        self,
        points: Iterable[Iterable[float]],
    ) -> tuple[Sequence[Sequence[float]], Sequence[float], Sequence[int]]:
        """Return nearest surface points, distances, and triangle indices."""
        ...


class _ProximityMesh(Protocol):
    """Optional accelerated surface mesh used only for diagnostic distance queries."""

    nearest: _ProximityQuery


type _PositionConverter = Callable[[_PBDBackend], tuple[tuple[float, ...], ...]]

LADDER_STITCH_SAMPLES = 8
LADDER_CHECKPOINTS = (0, 1, 5, 15, 45, 90)


def make_progress_logger(path: str | Path) -> Callable[[str], None]:
    """Create a progress logger that appends to one file and mirrors stdout."""
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)

    def progress(message: str) -> None:
        line = str(message)
        with output.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        print(line, flush=True)

    return progress


class _EventApplication(Protocol):
    def processEvents(self) -> None: ...


def events(*, gui: ModuleType | None = None, application: _EventApplication | None = None) -> None:
    """Process pending GUI events using the supplied host adapters when available."""
    if gui is None:
        import FreeCADGui as gui

    if application is None:
        if TYPE_CHECKING:
            from PySide2 import QtWidgets
        else:
            try:
                from PySide import QtWidgets
            except ImportError:
                from PySide2 import QtWidgets

    gui.updateGui()
    if application is None:
        application = QtWidgets.QApplication.instance()
    if application is not None:
        application.processEvents()


def ensure_gui_ready() -> None:
    """Fail when the FreeCAD window is not visible and process one GUI event pass."""
    import FreeCADGui as Gui

    window = Gui.getMainWindow()
    if window is None or not window.isVisible():
        msg = "FreeCAD GUI did not launch"
        raise RuntimeError(msg)
    window.show()
    events()


def add_rectangle_sketch(doc, name, width, height):
    """Create a native rectangular Sketcher profile for diagnostic cloth panels."""
    import FreeCAD as App
    import Part

    sketch = doc.addObject("Sketcher::SketchObject", name)
    points = (
        (0.0, 0.0),
        (float(width), 0.0),
        (float(width), float(height)),
        (0.0, float(height)),
    )
    for index, start in enumerate(points):
        end = points[(index + 1) % 4]
        sketch.addGeometry(
            Part.LineSegment(App.Vector(start[0], start[1], 0.0), App.Vector(end[0], end[1], 0.0)),
            False,
        )
    doc.recompute()
    return sketch


def adopt_sketch(sketch, name):
    """Adopt a diagnostic Sketcher profile through the production pattern command."""
    import FreeCADGui as Gui

    from freecad_cloth.pattern.PatternCommands import create_pattern_piece_from_selected_sketch

    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(sketch)
    piece = create_pattern_piece_from_selected_sketch(name=name, allowance=0.0, grainline=0.0)
    Gui.Selection.clearSelection()
    doc = sketch.Document
    doc.recompute()
    return piece


def mesh_geometry(obj):
    """Return stable point/triangle tuples from mesh topology or tessellated shape geometry."""
    mesh = getattr(obj, "Mesh", None)
    if mesh is not None:
        topology = getattr(mesh, "Topology", None)
        if topology is not None:
            vertices, triangles = topology
            return (
                tuple((float(v.x), float(v.y), float(v.z)) for v in vertices),
                tuple(tuple(int(i) for i in tri) for tri in triangles),
            )
    shape = getattr(obj, "Shape", None)
    if shape is None or shape.isNull():
        raise RuntimeError(
            "missing mesh or shape geometry on {}".format(getattr(obj, "Name", "object"))
        )
    vertices, triangles = shape.tessellate(1.0)
    return (
        tuple((float(v.x), float(v.y), float(v.z)) for v in vertices),
        tuple(tuple(int(i) for i in tri) for tri in triangles),
    )


def mesh_points(obj):
    """Return the point array from mesh_geometry."""
    return mesh_geometry(obj)[0]


def connected_components(vertices, triangles):
    """Count connected vertex components in a diagnostic triangle mesh."""
    if not vertices:
        return 0
    parent = list(range(len(vertices)))

    def find(index):
        """Resolve the representative vertex index for one union-find entry.

        Args:
            index: Vertex index whose connected-component root is requested.

        Returns:
            Root vertex index after path compression.
        """
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left, right):
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    for triangle in triangles:
        if len(triangle) != 3:
            continue
        a, b, c = (int(i) for i in triangle)
        if all(0 <= i < len(vertices) for i in (a, b, c)):
            union(a, b)
            union(b, c)
    return len({find(i) for i in range(len(vertices))})


def nearest_surface_observation(
    garment_points: Sequence[Point3],
    surface: CollisionSurface | None,
) -> tuple[float | None, Point3 | None]:
    """Return the nearest target vertex and distance using the shared spatial index.

    Args:
        garment_points: Garment points in the target's coordinate frame.
        surface: Collision-surface-like object exposing vertex coordinates.

    Returns:
        The minimum distance and nearest target vertex, or (None, None) for absent data.
    """
    if not garment_points or surface is None:
        return None, None
    raw_vertices = tuple(getattr(surface, "vertices", ()) or ())
    if not raw_vertices:
        return None, None
    vertices = cast("tuple[Point3, ...]", raw_vertices)
    from freecad_cloth.common.MeshValidation import nearest_target_observation

    return nearest_target_observation(garment_points, vertices)


def inside_outside(points, source):
    """Classify sampled points against a native shape or its closed triangle mesh."""
    import FreeCAD as App

    shape = getattr(source, "Shape", None)
    if shape is not None and not getattr(shape, "isNull", lambda: True)():
        states = []
        for point in points[:64]:
            try:
                states.append(bool(shape.isInside(App.Vector(*point), 1e-6, True)))
            except (AttributeError, TypeError, ValueError):
                states = []
                break
        if states:
            if all(states):
                return "inside"
            if not any(states):
                return "outside"
            return "mixed"
    mesh = getattr(source, "Mesh", None)
    mesh_is_inside = getattr(mesh, "isInside", None) if mesh is not None else None
    if callable(mesh_is_inside):
        states = []
        for point in points[:64]:
            try:
                states.append(bool(mesh_is_inside(App.Vector(*point), 1e-6, True)))
            except (AttributeError, TypeError, ValueError):
                states = []
                break
        if states:
            if all(states):
                return "inside"
            if not any(states):
                return "outside"
            return "mixed"
    topology = getattr(mesh, "Topology", None) if mesh is not None else None
    if topology is None:
        return "unknown"
    raw_vertices, raw_faces = topology
    vertices = tuple((float(v.x), float(v.y), float(v.z)) for v in raw_vertices)
    if not vertices or not raw_faces:
        return "unknown"
    try:
        import numpy as np
        import trimesh

        face_array = np.asarray(raw_faces, dtype=np.int64)
        if face_array.ndim != 2 or face_array.shape[1] != 3:
            return "unknown"
        triangles: tuple[Triangle3, ...] = tuple(
            (int(face[0]), int(face[1]), int(face[2])) for face in face_array
        )
        target_mesh = trimesh.Trimesh(
            vertices=np.asarray(vertices, dtype=np.float64),
            faces=face_array,
            process=False,
        )
        if not target_mesh.is_watertight:
            msg = "target mesh is not watertight"
            raise RuntimeError(msg)
        states = [
            bool(value) for value in target_mesh.contains(np.asarray(points[:64], dtype=float))
        ]
    except (ImportError, RuntimeError, TypeError, ValueError):
        from freecad_cloth.simulation.DrapeVisualSanity import point_inside_closed_mesh

        states = [point_inside_closed_mesh(point, vertices, triangles) for point in points[:64]]
    if not states:
        return "unknown"
    if all(states):
        return "inside"
    if not any(states):
        return "outside"
    return "mixed"


def bounds(points: Sequence[Sequence[float]]) -> tuple[float, float, float, float, float, float]:
    """Return axis-aligned bounds using vectorized NumPy reductions.

    Args:
        points: Non-empty 3D coordinates.

    Returns:
        Minimum and maximum coordinates ordered as X, Y, and Z pairs.

    Raises:
        RuntimeError: If no points are supplied.
        ValueError: If the coordinates cannot be represented as an (N, 3) array.
    """
    if not points:
        msg = "cannot measure empty point set"
        raise RuntimeError(msg)
    import numpy as np

    coordinates = np.asarray(points, dtype=np.float64).reshape((-1, 3))
    minimums = np.min(coordinates, axis=0)
    maximums = np.max(coordinates, axis=0)
    return (
        float(minimums[0]),
        float(maximums[0]),
        float(minimums[1]),
        float(maximums[1]),
        float(minimums[2]),
        float(maximums[2]),
    )


def centroid(points: Sequence[Sequence[float]]) -> tuple[float, float, float]:
    """Return the component-wise arithmetic mean using NumPy.

    Args:
        points: Non-empty 3D coordinates.

    Returns:
        The arithmetic mean of the coordinates.

    Raises:
        RuntimeError: If no points are supplied.
        ValueError: If the coordinates cannot be represented as an (N, 3) array.
    """
    if not points:
        msg = "cannot measure an empty point set"
        raise RuntimeError(msg)
    import numpy as np

    mean = np.mean(np.asarray(points, dtype=np.float64).reshape((-1, 3)), axis=0)
    return (float(mean[0]), float(mean[1]), float(mean[2]))


def nearest_surface_distance(
    garment_points,
    surface,
    *,
    surface_clearance_fn: Callable[..., float] | None = None,
    target_clearance_fn: Callable[..., float] | None = None,
) -> float | None:
    """Return exact surface distance when available, otherwise a bounded vertex estimate."""
    if not garment_points or surface is None:
        return None
    vertices = tuple(getattr(surface, "vertices", ()) or ())
    triangles = tuple(getattr(surface, "triangles", ()) or ())
    if not vertices:
        return None
    if triangles:
        try:
            if surface_clearance_fn is None:
                from freecad_cloth.common.MeshValidation import nearest_surface_clearance

                surface_clearance_fn = nearest_surface_clearance
            return float(surface_clearance_fn(garment_points, vertices, triangles))
        except (ImportError, RuntimeError, ValueError):
            pass

    sample = vertices[:: max(1, len(vertices) // 4096)]
    try:
        if target_clearance_fn is None:
            from freecad_cloth.common.MeshValidation import nearest_target_clearance

            target_clearance_fn = nearest_target_clearance
        return float(target_clearance_fn(garment_points, sample))
    except ImportError:
        # SciPy is optional in some embedded FreeCAD builds. Keep the same sampled-vertex
        # estimate without the quadratic Python loop used by the emergency fallback.
        import numpy as np

        sources = np.asarray(garment_points, dtype=float).reshape((-1, 3))
        targets = np.asarray(sample, dtype=float).reshape((-1, 3))
        best_squared = float("inf")
        for offset in range(0, len(sources), 256):
            delta = sources[offset : offset + 256, None, :] - targets[None, :, :]
            distances_squared = np.einsum("ijk,ijk->ij", delta, delta)
            best_squared = min(best_squared, float(np.min(distances_squared)))
        return math.sqrt(best_squared) if math.isfinite(best_squared) else None


def target_signature(target: _DrapeTargetFeature) -> JsonObject:
    """Return stable target/source identity and topology metrics for diagnostic evidence."""
    source = getattr(target, "SourceObject", None)
    if source is None:
        msg = "diagnostic target has no source"
        raise RuntimeError(msg)
    mesh = getattr(source, "Mesh", None)
    return {
        "target_type": str(getattr(target, "TargetType", "")),
        "source_name": str(getattr(source, "Name", "")),
        "source_label": str(getattr(source, "Label", "")),
        "source_revision": int(getattr(source, "AvatarRevision", 0)),
        "source_vertices": int(
            getattr(
                source,
                "MeshVertexCount",
                getattr(mesh, "CountPoints", 0) if mesh is not None else 0,
            )
        ),
        "source_triangles": int(
            getattr(
                source,
                "MeshTriangleCount",
                getattr(mesh, "CountFacets", 0) if mesh is not None else 0,
            )
        ),
        "collision_triangles_authored": int(getattr(target, "CollisionTriangleCount", 0)),
        "collision_vertices_authored": int(getattr(target, "CollisionVertexCount", 0)),
    }


class PBDRuntimeSnapshot(NamedTuple):
    """Validated state shared by avatar and cube diagnostic ladders."""

    base: _PBDBase
    collision_surface: CollisionSurface
    solver_triangles: int
    positions: tuple[tuple[float, ...], ...]
    panel_triangles: tuple[tuple[int, ...], ...]
    target_signature: JsonObject
    source_shape: _NativeShape | None


def inspect_pbd_runtime(
    scene: _SimulationScene,
    source_object: _SourceFeature,
    positions_converter: _PositionConverter,
    case_id: str,
    require_source_shape: bool,
) -> PBDRuntimeSnapshot:
    """Validate common native PBD state before diagnostic measurement.

    Args:
        scene: Production simulation scene built by the case fixture.
        source_object: Avatar or collision cube used as the target source.
        positions_converter: Adapter that copies native backend positions.
        case_id: Stable diagnostic identifier for contextual error messages.
        require_source_shape: Whether a missing or null source shape is fatal.

    Returns:
        Validated backend, collision surface, particle positions, panel topology,
        target signature, and source shape for subsequent diagnostics.

    Raises:
        RuntimeError: If the PBD backend, collision triangles, or required
            source shape is missing or invalid.
    """
    proxy = getattr(scene, "Proxy", None)
    restore_base = getattr(proxy, "_base_or_restore", None)
    if not callable(restore_base):
        msg = f"{case_id} does not expose a production simulation proxy"
        raise RuntimeError(msg)
    base = restore_base()
    backend = getattr(base, "backend", None)
    if backend is None:
        msg = f"{case_id} did not build a PositionBasedDynamics backend"
        raise RuntimeError(msg)
    collision_surface = getattr(
        backend,
        "solver_collision_surface",
        getattr(base, "collision_surface", None),
    )
    if collision_surface is None:
        msg = f"{case_id} did not expose a collision surface"
        raise RuntimeError(msg)
    solver_triangles = len(getattr(collision_surface, "triangles", ()) or ())
    if solver_triangles <= 0:
        msg = f"{case_id} has no solver collision triangles"
        raise RuntimeError(msg)

    positions = positions_converter(backend)
    panel_triangles = tuple(
        triangle
        for triangles in getattr(base, "panel_triangles", {}).values()
        for triangle in triangles
    )
    signature = target_signature(getattr(scene, "DrapeTarget", None))
    source_shape = getattr(source_object, "Shape", None)
    if require_source_shape:
        if source_shape is None or source_shape.isNull():
            msg = f"{case_id} cube source shape is invalid"
            raise RuntimeError(msg)
    elif source_shape is not None:
        try:
            if source_shape.isNull():
                source_shape = None
        except (AttributeError, TypeError, ValueError):
            source_shape = None

    return PBDRuntimeSnapshot(
        base,
        collision_surface,
        solver_triangles,
        positions,
        panel_triangles,
        signature,
        source_shape,
    )


@dataclass(frozen=True, slots=True)
class LadderCheckpointCapture:
    """Capture a diagnostic checkpoint with injected FreeCAD view behavior."""

    scene: _SimulationScene
    document: _FreeCADDocument
    view: _Viewport
    case_id: str
    boot: Callable[[str], None]
    process_events: Callable[[], None]
    orient_view: Callable[[], None]
    reveal_objects: Callable[[], None]
    capture_image: Callable[[_Viewport, Path], None]

    def capture(self, step: int, image: Path) -> None:
        """Recompute the requested step and persist its screenshot.

        Args:
            step: Solver step count to apply before capturing evidence.
            image: Destination path for the checkpoint image.
        """
        self.boot(f"checkpoint-before-recompute case={self.case_id} step={step}")
        self.scene.Steps = int(step)
        self.document.recompute()
        self.boot(f"checkpoint-after-recompute case={self.case_id} step={step}")
        self.process_events()
        image.parent.mkdir(parents=True, exist_ok=True)
        self.orient_view()
        self.process_events()
        self.reveal_objects()
        self.boot(f"checkpoint-before-screenshot case={self.case_id} step={step}")
        self.capture_image(self.view, image)
        self.boot(f"checkpoint-after-screenshot case={self.case_id} step={step}")


def configure_diagnostic_cube_target(
    doc: _DiagnosticCubeDocument,
    scene: _SimulationScene,
    app: ModuleType,
    part: ModuleType,
) -> _DiagnosticCube:
    """Create the diagnostic cube and make it the scene's collision target.

    Args:
        doc: FreeCAD document receiving the collision-cube object.
        scene: Production simulation scene whose target is replaced by the cube.
        app: FreeCAD application module supplying native vectors.
        part: FreeCAD Part module supplying box geometry.

    Returns:
        The configured cube document object.

    Raises:
        RuntimeError: If the scene has no drape target to configure.
    """
    target = getattr(scene, "DrapeTarget", None)
    if target is None:
        msg = "diagnostic collision scene has no DrapeTarget"
        raise RuntimeError(msg)
    previous_source = getattr(target, "SourceObject", None)
    cube = doc.addObject("Part::Feature", "DiagnosticCube")
    cube.Label = "Diagnostic Collision Cube"
    cube.Shape = part.makeBox(180.0, 180.0, 60.0, app.Vector(-90.0, -90.0, 0.0))
    doc.recompute()

    from freecad_cloth.simulation.DrapeCommands import set_drape_target_source

    set_drape_target_source(scene, cube, thickness=2.0, deflection=1.0)
    if (
        previous_source is not None
        and previous_source is not cube
        and hasattr(previous_source, "ViewObject")
    ):
        previous_source.ViewObject.Visibility = False
    cube.ViewObject.Visibility = True
    doc.recompute()
    return cube


def screenshot(view, path):
    """Capture a fixed-size diagnostic PNG and reject blank or missing artifacts."""
    from freecad_cloth.common.VisualCaptureValidation import png_has_visible_content

    path.parent.mkdir(parents=True, exist_ok=True)
    view.setCameraType("Orthographic")
    view.fitAll()
    for attempt in range(3):
        view.redraw()
        events()
        view.saveImage(str(path), 640, 360, "White")
        if (
            path.is_file()
            and path.stat().st_size > 0
            and png_has_visible_content(path, minimum_pixels=128)
        ):
            return
        if attempt < 2:
            print(f"png-capture=retry attempt={attempt + 1} path={path}", flush=True)
            time.sleep(0.05)
    msg = f"PNG capture contains no visible rendered content: {path}"
    raise RuntimeError(msg)


def build_scene(doc, particle_distance=24.0):
    """Create the canonical production avatar/target scene for PBD diagnostic cases."""
    from freecad_cloth.avatar.AvatarCommands import create_avatar
    from freecad_cloth.simulation.DrapeCommands import set_drape_target_source
    from freecad_cloth.simulation.SimulationObjects import create_simulation_scene
    from freecad_cloth.simulation.SimulationQualityRuntime import (
        QualitySimulationProxy,
        ensure_quality_properties,
    )

    scene = create_simulation_scene(doc, build=False)
    legacy = doc.getObject("HumanoidAvatar")
    if legacy is not None and hasattr(legacy, "ViewObject"):
        legacy.ViewObject.Visibility = False
    avatar = create_avatar(attach_collision=False, doc=doc)
    avatar.Label = "Cloth Human Avatar (MakeHuman)"
    avatar.ViewObject.Visibility = True
    set_drape_target_source(scene, avatar, float(getattr(avatar, "SkinOffset", 3.0)), 1.0)
    scene.DrapeTarget = doc.getObject("DrapeTarget")
    ensure_quality_properties(scene)
    scene.Proxy = QualitySimulationProxy()
    scene.QualityPreset = "Fast"
    scene.ParticleDistance = particle_distance
    scene.SolverIterations = 1
    scene.SolverSubsteps = 1
    scene.TimeStep = 1.0 / 120.0
    scene.GravityX = scene.GravityY = scene.GravityZ = 0.0
    scene.FabricFriction = 0.5
    scene.PinMode = "None"
    scene.PinSelection = []
    scene.FabricTransparency = 0
    return scene


def build_piece(doc, name, placement, width=120.0, height=120.0):
    """Create a production pattern piece from a temporary rectangle sketch."""
    sketch = add_rectangle_sketch(doc, name + "Source", width, height)
    piece = adopt_sketch(sketch, name)
    piece.Placement = placement
    piece.Sketch.Placement = placement
    sketch.ViewObject.Visibility = False
    piece.ViewObject.Visibility = False
    doc.recompute()
    return piece


def positions_tuple(backend):
    """Return a stable tuple copy of backend particle positions."""
    return tuple(tuple(float(c) for c in point) for point in backend.positions())


def seam_geometry(backend, seam_stitch_pairs):
    """Return deterministic per-seam stitch gap measurements in millimetres."""
    positions = positions_tuple(backend)
    result = []
    for seam_id, pairs in sorted(seam_stitch_pairs.items()):
        measurements = []
        for left, right in pairs:
            a, b = positions[int(left)], positions[int(right)]
            measurements.append(
                {
                    "particle_a": int(left),
                    "particle_b": int(right),
                    "a_world_mm": [round(value, 6) for value in a],
                    "b_world_mm": [round(value, 6) for value in b],
                    "distance_mm": round(math.dist(a, b), 6),
                }
            )
        distances = [item["distance_mm"] for item in measurements]
        result.append(
            {
                "seam_id": str(seam_id),
                "pair_count": len(measurements),
                "min_span_mm": round(min(distances), 6) if distances else 0.0,
                "max_span_mm": round(max(distances), 6) if distances else 0.0,
                "mean_span_mm": round(sum(distances) / len(distances), 6) if distances else 0.0,
                "pairs": measurements,
            }
        )
    return result


def checkpoint_record(
    step,
    image,
    positions,
    panel_triangles,
    signed_clearance,
    unsigned_clearance,
    base,
    connected_components,
    contact_state,
):
    """Build common checkpoint evidence for either cube or avatar ladder."""
    geometry = seam_geometry(base.backend, base.seam_stitch_pairs)
    return {
        "step": int(step),
        "image": image,
        "finite": all(math.isfinite(float(c)) for point in positions for c in point),
        "components": connected_components(positions, panel_triangles),
        "max_seam_gap_mm": round(max((entry["max_span_mm"] for entry in geometry), default=0.0), 6),
        "target_clearance_mm": signed_clearance,
        "target_unsigned_clearance_mm": unsigned_clearance,
        "penetration_mm": round(max(0.0, -float(signed_clearance)), 6)
        if signed_clearance is not None
        else None,
        "contact_state": contact_state,
        "seam_world_spans_mm": geometry,
    }


def make_shutdown_gui(progress: Callable[[str], None]) -> Callable[[], None]:
    """Create a GUI shutdown callback with diagnostics routed to the given logger."""

    def shutdown_gui() -> None:
        try:
            if TYPE_CHECKING:
                from PySide2 import QtWidgets
            else:
                try:
                    from PySide import QtWidgets
                except ImportError:
                    from PySide2 import QtWidgets
            app = QtWidgets.QApplication.instance()
            if app is not None:
                app.quit()
        except Exception as exc:
            progress(f"qt-quit-failed={exc!r}")
        progress("gui-shutdown-requested")

    return shutdown_gui


def schedule_freecad_main(callback: Callable[[], None]) -> None:
    """Schedule a callback after FreeCAD finishes importing a delayed-startup script."""
    if TYPE_CHECKING:
        from PySide2 import QtCore
    else:
        try:
            from PySide import QtCore
        except ImportError:
            from PySide2 import QtCore
    QtCore.QTimer.singleShot(0, callback)


class LadderCaseMeasurements(NamedTuple):
    """Validated state and measurements collected before a ladder case steps."""

    runtime: PBDRuntimeSnapshot
    seam_pre: list[JsonObject]
    proximity_mesh: _ProximityMesh | None
    signed_before: float | None
    unsigned_before: float | None
    bounds: dict[str, float]


def capture_ladder_checkpoints(
    *,
    capture: LadderCheckpointCapture,
    output_directory: Path,
    target_name: str,
    case_id: str,
    runtime: PBDRuntimeSnapshot,
    record_checkpoint: Callable[[int, str, tuple[tuple[float, ...], ...]], JsonObject],
    progress: Callable[[str], None],
) -> tuple[dict[int, str], list[JsonObject]]:
    """Capture the shared checkpoint schedule and collect target-specific measurements.

    Args:
        capture: Configured view/document capture service.
        output_directory: Root for this run's diagnostic artifacts.
        target_name: Stable target name used in the artifact subdirectory.
        case_id: Case identifier included in image paths and progress messages.
        runtime: Validated PBD state supplying current particle positions.
        record_checkpoint: Target-specific callback adding signed clearance and diagnostics.
        progress: Progress logger for the owning ladder.

    Returns:
        Image paths keyed by solver step and the corresponding checkpoint records.
    """
    images: dict[int, str] = {}
    checkpoints: list[JsonObject] = []
    for step in LADDER_CHECKPOINTS:
        image = output_directory / f"{target_name}-ladder" / case_id / f"step-{step:03d}.png"
        capture.capture(step, image)
        positions = positions_tuple(runtime.base.backend)
        relative_image = str(image.relative_to(output_directory))
        checkpoints.append(record_checkpoint(step, relative_image, positions))
        images[step] = relative_image
        progress(f"{case_id}: checkpoint={step}")
    return images, checkpoints


def build_ladder_case_record(
    *,
    target: str,
    case_id: str,
    spec: Mapping[str, JsonValue],
    scene: _SimulationScene,
    runtime: PBDRuntimeSnapshot,
    measurements: LadderCaseMeasurements,
    images: Mapping[int, str],
    checkpoints: Sequence[Mapping[str, JsonValue]],
    started: float,
    target_bounds: Mapping[str, float],
    contact_mode: str,
    extra_control: Mapping[str, JsonValue],
    notes: str,
) -> JsonObject:
    """Assemble the canonical evidence record shared by cube and avatar ladders.

    Args:
        target: Stable target class used in manifest records.
        case_id: Unique ladder case identifier.
        spec: Case configuration, including rung, piece count, pin mode, and seam mode.
        scene: Production simulation scene whose actual settings are recorded.
        runtime: Validated target, solver topology, and simulation state.
        measurements: Pre-step measurements collected from authoritative scene geometry.
        images: Checkpoint image paths keyed by solver step.
        checkpoints: Per-step mesh, seam, and clearance evidence.
        started: Monotonic time at which the case began.
        target_bounds: Six axis-aligned bounds measured for the target.
        contact_mode: Diagnostic contact label written to the manifest.
        extra_control: Target-specific control fields beyond shared seam and bounds data.
        notes: Human-readable explanation of the diagnostic case.

    Returns:
        A schema-compatible case record preserving solver settings and measured evidence.
    """
    final = checkpoints[-1]
    penetration_values = []
    for checkpoint in checkpoints:
        penetration = checkpoint["penetration_mm"]
        if isinstance(penetration, Real) and not isinstance(penetration, bool):
            penetration_values.append(float(penetration))
    maximum_penetration = max(penetration_values, default=0.0)
    seam_pairs_by_id = runtime.base.seam_stitch_pairs
    seam_pairs = [
        [int(left), int(right)] for pairs in seam_pairs_by_id.values() for left, right in pairs
    ]
    seam_pair_count = sum(len(pairs) for pairs in seam_pairs_by_id.values())
    case_record: JsonObject = {
        "rung": int(cast(int, spec["rung"])),
        "id": case_id,
        "target": target,
        "piece_count": int(cast(int, spec["piece_count"])),
        "pin_mode": str(cast(str, spec["pin_mode"])),
        "seam_mode": str(cast(str, spec["seam_mode"])),
    }
    signature = runtime.target_signature
    record: JsonObject = {
        "case_id": case_id,
        "predecessor_case_id": None,
        "case": case_record,
        "solver": {
            "backend": "pbd",
            "pin_count": 0,
            "particle_distance_mm": float(getattr(scene, "ParticleDistance", 0.0)),
            "iterations": int(getattr(scene, "SolverIterations", 0)),
            "substeps": int(getattr(scene, "SolverSubsteps", 0)),
            "timestep_s": float(getattr(scene, "TimeStep", 0.0)),
            "gravity_z_mm_s2": float(getattr(scene, "GravityZ", 0.0)),
        },
        "collision": {
            "source_signature": signature,
            "source_triangles": int(cast(int, signature["source_triangles"])),
            "solver_triangles": int(runtime.solver_triangles),
            "target_bounds": dict(target_bounds),
            "target_topology_summary": {
                "vertices": int(cast(int, signature["source_vertices"])),
                "triangles": int(cast(int, signature["source_triangles"])),
                "solver_triangles": int(runtime.solver_triangles),
            },
        },
        "pre_step": {
            "piece_bounds": [list(measurements.bounds.values())],
            "unsigned_clearance_mm": measurements.unsigned_before,
            "signed_clearance_mm": measurements.signed_before,
            "seam_pairs": seam_pairs,
            "seam_world_spans_mm": measurements.seam_pre,
        },
        "checkpoints": list(checkpoints),
        "finite": all(bool(checkpoint["finite"]) for checkpoint in checkpoints),
        "connected_components": int(cast(int, final["components"])),
        "max_seam_gap_mm": float(cast(float, final["max_seam_gap_mm"])),
        "final_clearance_mm": final["target_clearance_mm"],
        "max_penetration_mm": round(maximum_penetration, 6),
        "runtime_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "first_contact_step": next(
            (
                int(checkpoint["step"])
                for checkpoint in checkpoints
                if isinstance(checkpoint["target_clearance_mm"], Real)
                and not isinstance(checkpoint["target_clearance_mm"], bool)
                and float(checkpoint["target_clearance_mm"]) < 0.0
                and isinstance(checkpoint["step"], int)
                and not isinstance(checkpoint["step"], bool)
            ),
            None,
        ),
        "contact_mode": contact_mode,
        "control": {
            "pre_step_seam_count": len(seam_pairs_by_id),
            "pre_step_seam_pair_count": seam_pair_count,
            "pre_step_bounds_mm": measurements.bounds,
            **extra_control,
        },
        "images": [images[step] for step in LADDER_CHECKPOINTS],
        "notes": notes,
    }
    return record


def structural_ladder_checks(
    records: Sequence[Mapping[str, JsonValue]],
    ordered_cases: Sequence[tuple[str, int]],
    single_piece_rungs: Sequence[int],
    no_seam_two_piece_rungs: Sequence[int],
) -> JsonObject:
    """Validate required rung configurations and stop interpretation at the first failure.

    Args:
        records: Manifest case records already produced by the simulation.
        ordered_cases: Expected case identifiers paired with their numeric rung.
        single_piece_rungs: Rungs that must contain exactly one unseamed piece.
        no_seam_two_piece_rungs: Rungs that require two pieces without seams.

    Returns:
        Validation results and the first failing rung, if any.
    """
    by_id = {str(cast("JsonObject", record["case"])["id"]): record for record in records}
    checks: list[JsonObject] = []
    for case_id, rung in ordered_cases:
        record = by_id[case_id]
        case_data = cast(JsonObject, record["case"])
        solver = cast("JsonObject", record["solver"])
        collision = cast("JsonObject", record["collision"])
        pre_step = cast("JsonObject", record["pre_step"])
        checkpoints = cast("Sequence[JsonObject]", record["checkpoints"])
        ok = (
            bool(record["finite"])
            and int(cast(int, case_data["rung"])) == rung
            and solver["backend"] == "pbd"
            and int(cast(int, solver["iterations"])) == 1
            and int(cast(int, solver["substeps"])) == 1
            and abs(float(cast(float, solver["timestep_s"])) - (1.0 / 120.0)) < 1e-12
            and float(cast(float, solver["gravity_z_mm_s2"])) == 0.0
            and int(cast(int, collision["solver_triangles"])) > 0
            and len(checkpoints) == len(LADDER_CHECKPOINTS)
            and [int(cast(int, item["step"])) for item in checkpoints] == list(LADDER_CHECKPOINTS)
        )
        piece_count = int(cast(int, case_data["piece_count"]))
        seams = cast("Sequence[JsonValue]", pre_step["seam_pairs"])
        seam_spans = cast("Sequence[JsonValue]", pre_step["seam_world_spans_mm"])
        if rung in single_piece_rungs:
            ok = ok and piece_count == 1 and not seams
        elif rung in no_seam_two_piece_rungs:
            ok = ok and piece_count == 2 and not seams
        else:
            ok = ok and piece_count == 2 and len(seam_spans) == 1
        checks.append({"rung": rung, "case_id": case_id, "passed": bool(ok)})
        if not ok:
            break
    first_failure = next(
        (int(cast(int, item["rung"])) for item in checks if not bool(item["passed"])),
        None,
    )
    return {
        "checks": checks,
        "first_failing_rung": first_failure,
        "stop_interpretation_at_first_failure": True,
    }


def write_ladder_manifest(
    *,
    target: str,
    purpose: str,
    manifest_name: str,
    strongest_alternative: str,
    case_ids: Sequence[str],
    ordered_cases: Sequence[tuple[str, int]],
    single_piece_rungs: Sequence[int],
    no_seam_two_piece_rungs: Sequence[int],
    run_case: Callable[[str], JsonObject],
    output_directory: Path,
    boot: Callable[[str], None],
    progress: Callable[[str], None],
) -> int:
    """Run the requested cases and persist the common schema-1 diagnostic manifest.

    Args:
        target: Target label used in the progress stream.
        purpose: Schema purpose identifying the kind of ladder.
        manifest_name: Destination filename within the diagnostic directory.
        strongest_alternative: Competing causal explanation recorded for reviewers.
        case_ids: Ordered rung case IDs to execute.
        ordered_cases: Expected case identifiers paired with numeric rung values.
        single_piece_rungs: Rungs requiring exactly one unseamed panel.
        no_seam_two_piece_rungs: Rungs requiring two panels without a seam.
        run_case: Callable that runs one case and returns its evidence record.
        output_directory: Directory for diagnostic manifest and checkpoint evidence.
        boot: Append-only bootstrap trace callback.
        progress: Human-readable progress logger.

    Returns:
        Zero after the complete manifest has been written.
    """
    boot("main-entered")
    progress(f"{target}-ladder: start")
    records = [run_case(case_id) for case_id in case_ids]
    manifest = {
        "schema": 1,
        "purpose": purpose,
        "release_gate_effect": "gate",
        "source_head_sha": os.environ.get("CLOTH_HEAD_SHA", ""),
        "solver_settings_frozen": {
            "backend_requested": "pbd",
            "particle_distance_mm": 24.0,
            "iterations": 1,
            "substeps": 1,
            "timestep_s": 1.0 / 120.0,
            "gravity_z_mm_s2": 0.0,
            "gravity_mm_s2": [0.0, 0.0, 0.0],
        },
        "checkpoint_steps": list(LADDER_CHECKPOINTS),
        "stop_rule": {
            "first_failing_rung": True,
            "human_visual_review_required": True,
            "strongest_alternative": strongest_alternative,
        },
        "cases": records,
        "structural_validation": structural_ladder_checks(
            records,
            ordered_cases,
            single_piece_rungs,
            no_seam_two_piece_rungs,
        ),
    }
    path = output_directory / manifest_name
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    boot("all-cases-complete")
    progress(f"{target}-ladder: manifest-written")
    print(json.dumps(manifest, indent=2, sort_keys=True), flush=True)
    return 0


def append_optional_ladder_piece(
    spec: Mapping[str, JsonValue],
    pieces: list[_PatternPieceFeature],
    create_right_piece: Callable[[], _PatternPieceFeature],
    add_seam: Callable[[_PatternPieceFeature, _PatternPieceFeature], None],
) -> None:
    """Append the optional right piece and seam specified by a ladder case.

    Args:
        spec: Manifest record defining piece count and seam mode.
        pieces: Mutable list already containing the left panel.
        create_right_piece: Factory for the case-specific second panel.
        add_seam: Callback that creates a seam between two panels.

    Raises:
        ValueError: If a two-piece case has no left panel.
    """
    if spec.get("piece_count") != 2:
        return
    if not pieces:
        msg = "two-piece ladder case requires an existing left panel"
        raise ValueError(msg)
    right_piece = create_right_piece()
    pieces.append(right_piece)
    if spec.get("seam_mode") in {"small", "large"}:
        add_seam(pieces[0], right_piece)


def configure_ladder_scene(
    scene: _SimulationScene,
    pieces: list[_PatternPieceFeature],
    spec: Mapping[str, JsonValue],
) -> None:
    """Apply common free-drape, seam, and step settings to a ladder scene.

    Args:
        scene: Production simulation scene document object.
        pieces: Case-specific one- or two-panel cloth pieces.
        spec: Manifest record supplying the pin mode.
    """
    if str(spec.get("pin_mode", "")) != "None":
        raise ValueError("PBD diagnostic ladders must use PinMode=None")
    scene.ClothPieces = pieces
    scene.SeamSelection = []
    scene.PinMode = "None"
    scene.PinSelection = []
    scene.StitchSamples = LADDER_STITCH_SAMPLES
    scene.Steps = 0


def build_proximity_mesh(collision_surface: CollisionSurface) -> _ProximityMesh | None:
    """Build an optional Trimesh acceleration mesh for surface-distance queries.

    Args:
        collision_surface: Validated surface exposing vertices and triangles.

    Returns:
        A Trimesh object when available and constructible; otherwise None.
    """
    try:
        import numpy as np
        import trimesh

        return trimesh.Trimesh(
            vertices=np.asarray(getattr(collision_surface, "vertices", ()), dtype=np.float64),
            faces=np.asarray(getattr(collision_surface, "triangles", ()), dtype=np.int64),
            process=False,
        )
    except (ImportError, RuntimeError, TypeError, ValueError):
        return None


def native_body_contact_snapshot(
    backend: object,
    particle_group_by_index: Mapping[int, str],
) -> JsonObject:
    """Summarize the latest native pyPBD particle/rigid-body contacts without mutation.

    The native contact vector represents the most recent solver collision pass.
    Contact tangents and velocities are in pyPBD coordinates; speed outputs are
    converted from metres/second to millimetres/second.

    Args:
        backend: Initialized production PBD backend exposing its native model.
        particle_group_by_index: Global cloth particle index to garment-group mapping.

    Returns:
        JSON-safe availability, per-group contact/impulse/speed summaries and a
        bounded sample of the highest tangential-speed contacts. An unavailable
        binding is reported explicitly rather than being mistaken for zero contacts.
    """
    import numpy as np

    model = getattr(backend, "_model", None)
    contact_reader = getattr(model, "getParticleRigidBodyContactConstraints", None)
    particle_reader = getattr(model, "getParticles", None)
    if not callable(contact_reader) or not callable(particle_reader):
        return {
            "available": False,
            "reason": "native pyPBD particle-rigid-body contact API is unavailable",
        }

    try:
        contacts = tuple(contact_reader())
        particles = particle_reader()
        velocity_reader = getattr(particles, "getVelocity", None)
        if not callable(velocity_reader):
            return {
                "available": False,
                "reason": "native pyPBD particle velocity API is unavailable",
            }

        grouped: dict[str, dict[str, object]] = {}
        records: list[dict[str, JsonValue]] = []
        for contact_index, contact in enumerate(contacts):
            bodies = tuple(int(value) for value in contact.bodies)
            if len(bodies) != 2:
                return {
                    "available": False,
                    "reason": "native contact does not expose a particle/body index pair",
                }
            particle_index, body_index = bodies
            info = np.asarray(contact.constraintInfo, dtype=np.float64)
            if info.shape != (3, 5) or not bool(np.isfinite(info).all()):
                return {
                    "available": False,
                    "reason": "native contact constraintInfo is not a finite 3-by-5 matrix",
                }
            velocity = np.asarray(
                velocity_reader(particle_index), dtype=np.float64
            ).reshape(-1)
            if velocity.shape != (3,) or not bool(np.isfinite(velocity).all()):
                return {
                    "available": False,
                    "reason": "native contact particle velocity is not a finite XYZ vector",
                }

            normal = info[:, 2]
            tangent = info[:, 3]
            normal_length = float(np.linalg.norm(normal))
            tangent_length = float(np.linalg.norm(tangent))
            if normal_length <= 1e-12 or tangent_length <= 1e-12:
                return {
                    "available": False,
                    "reason": "native contact normal or tangent is degenerate",
                }
            normal = normal / normal_length
            tangent = tangent / tangent_length
            tangent_speed_mm_s = float(np.dot(velocity, tangent)) * 1000.0
            normal_speed_mm_s = float(np.dot(velocity, normal)) * 1000.0
            friction = float(contact.frictionCoeff)
            impulse = float(contact.sum_impulses)
            if not math.isfinite(friction) or not math.isfinite(impulse):
                return {
                    "available": False,
                    "reason": "native contact friction or impulse is non-finite",
                }
            group_id = str(particle_group_by_index.get(particle_index, "unassigned"))
            aggregate = grouped.setdefault(
                group_id,
                {
                    "contact_count": 0,
                    "particle_indices": set(),
                    "body_indices": set(),
                    "friction_coefficients": set(),
                    "normal_impulse_sum": 0.0,
                    "maximum_normal_impulse": 0.0,
                    "absolute_tangent_speeds_mm_s": [],
                    "absolute_normal_speeds_mm_s": [],
                },
            )
            aggregate["contact_count"] = int(aggregate["contact_count"]) + 1
            cast("set[int]", aggregate["particle_indices"]).add(particle_index)
            cast("set[int]", aggregate["body_indices"]).add(body_index)
            cast("set[float]", aggregate["friction_coefficients"]).add(friction)
            aggregate["normal_impulse_sum"] = (
                float(aggregate["normal_impulse_sum"]) + impulse
            )
            aggregate["maximum_normal_impulse"] = max(
                float(aggregate["maximum_normal_impulse"]), impulse
            )
            cast("list[float]", aggregate["absolute_tangent_speeds_mm_s"]).append(
                abs(tangent_speed_mm_s)
            )
            cast("list[float]", aggregate["absolute_normal_speeds_mm_s"]).append(
                abs(normal_speed_mm_s)
            )
            records.append(
                {
                    "contact_index": contact_index,
                    "particle_index": particle_index,
                    "garment_group": group_id,
                    "body_index": body_index,
                    "friction_coefficient": friction,
                    "normal_impulse": impulse,
                    "tangent_speed_mm_s": tangent_speed_mm_s,
                    "normal_speed_mm_s": normal_speed_mm_s,
                }
            )
    except (AttributeError, IndexError, TypeError, ValueError, OverflowError) as exc:
        return {
            "available": False,
            "reason": "native pyPBD contact snapshot failed: " + str(exc),
        }

    group_records: dict[str, JsonValue] = {}
    for group_id, aggregate in sorted(grouped.items()):
        tangent_speeds = cast("list[float]", aggregate["absolute_tangent_speeds_mm_s"])
        normal_speeds = cast("list[float]", aggregate["absolute_normal_speeds_mm_s"])
        group_records[group_id] = {
            "contact_count": int(aggregate["contact_count"]),
            "unique_particle_count": len(cast("set[int]", aggregate["particle_indices"])),
            "particle_indices": sorted(cast("set[int]", aggregate["particle_indices"])),
            "body_indices": sorted(cast("set[int]", aggregate["body_indices"])),
            "friction_coefficients": sorted(
                cast("set[float]", aggregate["friction_coefficients"])
            ),
            "normal_impulse_sum": float(aggregate["normal_impulse_sum"]),
            "maximum_normal_impulse": float(aggregate["maximum_normal_impulse"]),
            "mean_absolute_tangent_speed_mm_s": (
                sum(tangent_speeds) / len(tangent_speeds) if tangent_speeds else 0.0
            ),
            "maximum_absolute_tangent_speed_mm_s": max(tangent_speeds, default=0.0),
            "maximum_absolute_normal_speed_mm_s": max(normal_speeds, default=0.0),
        }
    records.sort(
        key=lambda item: (
            -abs(float(item["tangent_speed_mm_s"])),
            int(item["contact_index"]),
        )
    )
    return {
        "available": True,
        "contact_count": len(records),
        "group_summaries": group_records,
        "fastest_tangential_contacts": records[:16],
    }


def position_bounds(points: Sequence[Sequence[float]]) -> dict[str, float]:
    """Compute axis-aligned coordinate bounds using vectorized NumPy reductions.

    Args:
        points: Particle or vertex coordinates in X, Y, Z order.

    Returns:
        Minimum and maximum coordinates for each axis.

    Raises:
        ValueError: If the sequence is empty or cannot form an N-by-3 coordinate array.
    """
    import numpy as np

    coordinates = np.asarray(points, dtype=np.float64).reshape((-1, 3))
    if not coordinates.size:
        msg = "cannot compute bounds for an empty PBD position set"
        raise ValueError(msg)
    minimum = np.min(coordinates, axis=0)
    maximum = np.max(coordinates, axis=0)
    return {
        "x_min": float(minimum[0]),
        "x_max": float(maximum[0]),
        "y_min": float(minimum[1]),
        "y_max": float(maximum[1]),
        "z_min": float(minimum[2]),
        "z_max": float(maximum[2]),
    }


def surface_signed_clearance(
    points: Sequence[Sequence[float]],
    source_shape: _NativeShape | None,
    collision_surface: CollisionSurface,
    proximity_mesh: _ProximityMesh | None = None,
    *,
    vector_factory: Callable[..., _NativeVector] | None = None,
    trace: Callable[[str], None] | None = None,
) -> tuple[float | None, float | None]:
    """Measure mesh distance and use the native target shape to infer its sign.

    Args:
        points: Particle coordinates to test against the target surface.
        source_shape: Optional native FreeCAD shape used for inside/outside checks.
        collision_surface: Shared collision surface used by fallback queries.
        proximity_mesh: Optional Trimesh acceleration object.
        vector_factory: Native point constructor required by shape.isInside.
        trace: Optional callback for diagnostic trace markers.

    Returns:
        Signed and unsigned target clearance in millimetres, or (None, None) when
        neither distance-query path can provide a value.
    """

    def mark(message: str) -> None:
        """Emit one diagnostic phase marker when tracing is enabled.

        Args:
            message: Trace label describing the current distance-query phase.
        """
        if trace is not None:
            trace(message)

    mark(f"start points={len(points)} source_shape={source_shape is not None}")
    unsigned: float | None = None
    if proximity_mesh is not None:
        try:
            import numpy as np
            from trimesh import Trimesh

            if not callable(Trimesh):
                msg = "trimesh.Trimesh is unavailable"
                raise ImportError(msg)
            nearest = getattr(proximity_mesh, "nearest", None)
            on_surface = getattr(nearest, "on_surface", None)
            if not callable(on_surface):
                msg = "Trimesh nearest-surface query is unavailable"
                raise ImportError(msg)
            if points:
                mark("before-trimesh-nearest")
                _, distances, _ = on_surface(np.asarray(points, dtype=np.float64))
                mark("after-trimesh-nearest")
                unsigned = float(np.min(distances)) if len(distances) else float("inf")
        except (ImportError, RuntimeError, TypeError, ValueError) as exc:
            mark(f"trimesh-nearest-fallback exception={exc!r}")
            unsigned = None
    if unsigned is None:
        mark("before-shared-nearest-surface-fallback")
        unsigned = nearest_surface_distance(points, collision_surface)
        mark(f"after-shared-nearest-surface-fallback unsigned={unsigned!r}")
    if unsigned is None:
        mark("clearance-unavailable")
        return None, None

    inside = False
    if source_shape is not None and vector_factory is not None:
        for index, point in enumerate(points):
            try:
                mark(f"before-shape-isInside index={index}")
                point_inside = bool(source_shape.isInside(vector_factory(*point), 1e-6, True))
                mark(f"after-shape-isInside index={index} result={point_inside}")
                if point_inside:
                    inside = True
                    if trace is None:
                        break
            except (AttributeError, TypeError, ValueError):
                break
    return float(-unsigned if inside else unsigned), float(unsigned)


def prepare_ladder_case(
    scene: _SimulationScene,
    source_object: _SourceFeature,
    positions_converter: _PositionConverter,
    case_id: str,
    require_source_shape: bool,
    clearance_measure: Callable[
        [Sequence[Sequence[float]], _NativeShape | None, CollisionSurface, _ProximityMesh | None],
        tuple[float | None, float | None],
    ],
) -> LadderCaseMeasurements:
    """Prepare common runtime state and measurements before a ladder case steps.

    Args:
        scene: Production simulation scene with the case-specific cloth settings.
        source_object: Avatar or collision cube serving as collision target.
        positions_converter: Adapter that copies native backend positions.
        case_id: Stable identifier used in validation error messages.
        require_source_shape: Whether the native target shape must be present.
        clearance_measure: Case wrapper around the shared signed-clearance helper.

    Returns:
        Validated runtime, seam measurements, proximity mesh, initial clearance,
        and vectorized particle bounds.

    Raises:
        RuntimeError: If the production PBD runtime or required target shape is invalid.
        ValueError: If the runtime contains no particle positions.
    """
    if str(getattr(scene, "PinMode", "")) != "None" or list(
        getattr(scene, "PinSelection", ()) or ()
    ):
        raise RuntimeError("%s must use PinMode=None and an empty selection" % case_id)
    runtime = inspect_pbd_runtime(
        scene=scene,
        source_object=source_object,
        positions_converter=positions_converter,
        case_id=case_id,
        require_source_shape=require_source_shape,
    )
    base = runtime.base
    backend = base.backend
    native_pin_indices = tuple(
        sorted(int(index) for index in (getattr(backend, "_pin_indices", ()) or ()))
    )
    if not native_pin_indices:
        native_pin_indices = tuple(
            sorted(int(index) for index in getattr(getattr(backend, "system", None), "pins", {}))
        )
    if native_pin_indices:
        raise RuntimeError(
            "%s native solver contains forbidden fixed particles: %s"
            % (case_id, native_pin_indices)
        )
    seam_pre = seam_geometry(
        base.backend,
        base.seam_stitch_pairs,
    )
    proximity_mesh = build_proximity_mesh(runtime.collision_surface)
    signed_before, unsigned_before = clearance_measure(
        runtime.positions,
        runtime.source_shape,
        runtime.collision_surface,
        proximity_mesh,
    )
    bounds = position_bounds(runtime.positions)
    return LadderCaseMeasurements(
        runtime,
        seam_pre,
        proximity_mesh,
        signed_before,
        unsigned_before,
        bounds,
    )
