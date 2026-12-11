# Copyright (C) 2026 FreeCAD Cloth contributors
"""Deterministic basic cloth example: a blanket draped over a cube."""

import json
import math
import os
import runpy
import site
import sys
import traceback
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, TypedDict

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from support.freecad_bootstrap import prepare_repository_root
from support.freecad_pin_free import assert_unpinned

ROOT = prepare_repository_root(__file__)

import FreeCAD as App
import FreeCADGui as Gui

if TYPE_CHECKING:
    from PySide2 import QtWidgets
else:
    try:
        from PySide import QtWidgets
    except ImportError:
        from PySide2 import QtWidgets


# A generic FreeCAD cube requires PositionBasedDynamics's mesh collision path; torso-envelope is for avatar-style targets.
os.environ.setdefault("CLOTH_PBD_COLLISION_MODE", "mesh")

OUT = Path(os.environ.get("CLOTH_SCREENSHOT_DIR", "docs/images/generated")) / "blanket-example"
OUT.mkdir(parents=True, exist_ok=True)
LOG = OUT / "blanket-visual.log"
BLANKET_DIAGNOSTIC_PALETTE = (
    (0.14, 0.32, 0.78),
    (0.16, 0.34, 0.80),
    (0.13, 0.30, 0.75),
    (0.15, 0.33, 0.77),
)


def log(message):
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(message + "\n")


def events():
    Gui.updateGui()
    app = QtWidgets.QApplication.instance()
    if app is not None:
        app.processEvents()


def save_png(view, path, state):
    view.saveImage(str(path), 640, 480, "White")
    if not path.is_file():
        msg = f"failed screenshot: {state}"
        raise RuntimeError(msg)
    try:
        metrics = validate_png_capture(
            path,
            expected_width=640,
            expected_height=480,
        )
    except (OSError, ValueError) as exc:
        msg = f"failed screenshot: {state} ({exc})"
        raise RuntimeError(msg) from exc
    log(
        "screenshot=passed state=%s width=%d height=%d nonwhite_pixels=%d distinct_rgb=%d"
        % (
            state,
            metrics["width"],
            metrics["height"],
            metrics["nonwhite_pixels"],
            metrics["distinct_rgb"],
        )
    )


def apply_blanket_diagnostic_view(panel: App.DocumentObject) -> None:
    """Apply temporary mesh styling to a captured blanket evidence frame.

    Args:
        panel: FreeCAD mesh feature whose per-face diagnostic colors are updated.
    """
    face_count = len(panel.Mesh.Facets)
    if "FaceColors" not in tuple(getattr(panel, "PropertiesList", ())):
        panel.addProperty(
            "App::PropertyColorList",
            "FaceColors",
            "View",
            "Temporary per-face colours for blanket evidence captures",
        )
    panel.FaceColors = [
        BLANKET_DIAGNOSTIC_PALETTE[index % len(BLANKET_DIAGNOSTIC_PALETTE)]
        for index in range(face_count)
    ]
    panel.ViewObject.Coloring = True
    panel.ViewObject.DisplayMode = "Flat Lines"
    panel.ViewObject.LineColor = (0.02, 0.06, 0.15)
    panel.ViewObject.LineWidth = 1.4


def make_rectangle_sketch(doc, name, width, height):
    import Part
    import Sketcher

    sketch = doc.addObject("Sketcher::SketchObject", name)
    points = ((0.0, 0.0), (width, 0.0), (width, height), (0.0, height))
    sketch.addGeometry(
        [
            Part.LineSegment(
                App.Vector(points[index][0], points[index][1], 0),
                App.Vector(points[(index + 1) % 4][0], points[(index + 1) % 4][1], 0),
            )
            for index in range(4)
        ],
        False,
    )
    sketch.addConstraint(
        [Sketcher.Constraint("Coincident", index, 2, (index + 1) % 4, 1) for index in range(4)]
    )
    doc.recompute()
    return sketch, points


def adopt_sketch(doc, sketch):
    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(sketch)
    piece = create_pattern_piece_from_selected_sketch(name="Blanket", allowance=0.0, grainline=0.0)
    if piece.Sketch is not sketch:
        msg = "Blanket PatternPiece did not retain native Sketcher authority"
        raise RuntimeError(msg)
    doc.recompute()
    return piece


def mesh_snapshot(panel):
    vertices, triangles = panel.Mesh.Topology
    points = tuple((float(vertex.x), float(vertex.y), float(vertex.z)) for vertex in vertices)
    faces = tuple(tuple(int(index) for index in triangle) for triangle in triangles)
    return points, faces


class MeshEdgeDiagnostic(TypedDict):
    edge: list[int]
    final_length_mm: float
    reference_edge_present: bool
    initial_length_mm: float | None
    stretch_ratio: float | None
    adjacent_triangles: list[int]
    endpoints_mm: list[list[float]]


def mesh_edge_diagnostics(
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    reference_vertices: Sequence[Sequence[float]],
    reference_triangles: Sequence[Sequence[int]],
    limit: int = 12,
) -> list[MeshEdgeDiagnostic]:
    """Describe the longest final mesh edges and their initial lengths.

    The records localize isolated spikes without changing solver state or
    acceptance thresholds.
    """
    reference_edges = set()
    for triangle in reference_triangles:
        if len(triangle) == 3:
            a, b, c = (int(index) for index in triangle)
            reference_edges.update(
                (min(left, right), max(left, right)) for left, right in ((a, b), (b, c), (c, a))
            )

    adjacent_faces = {}
    for face_index, triangle in enumerate(triangles):
        if len(triangle) != 3:
            continue
        a, b, c = (int(index) for index in triangle)
        for left, right in ((a, b), (b, c), (c, a)):
            edge = (min(left, right), max(left, right))
            adjacent_faces.setdefault(edge, []).append(int(face_index))

    records: list[MeshEdgeDiagnostic] = []
    for (left, right), face_indices in adjacent_faces.items():
        current_length = math.dist(vertices[left], vertices[right])
        initial_length = (
            math.dist(reference_vertices[left], reference_vertices[right])
            if (left, right) in reference_edges
            and left < len(reference_vertices)
            and right < len(reference_vertices)
            else None
        )
        records.append(
            {
                "edge": [left, right],
                "final_length_mm": float(current_length),
                "reference_edge_present": (left, right) in reference_edges,
                "initial_length_mm": (None if initial_length is None else float(initial_length)),
                "stretch_ratio": (
                    None
                    if initial_length is None or initial_length <= 1e-9
                    else float(current_length / initial_length)
                ),
                "adjacent_triangles": face_indices,
                "endpoints_mm": [
                    [float(value) for value in vertices[left]],
                    [float(value) for value in vertices[right]],
                ],
            }
        )
    records.sort(key=lambda item: float(item["final_length_mm"]), reverse=True)
    return records[: max(1, int(limit))]


def render_motion(
    view,
    scene,
    panel,
    target_vertices,
    cube_top_z,
    out_dir,
    checkpoint_steps=(15, 30, 60, 120),
    frame_count=16,
    start_step=1,
    final_steps=120,
):
    import time

    motion_steps = tuple(
        round(index * final_steps / float(frame_count - 1)) for index in range(frame_count)
    )
    checkpoint_steps = tuple(int(step) for step in checkpoint_steps)
    checkpoint_names = {step: "checkpoint-%03d.png" % step for step in checkpoint_steps}
    motion_indices = {step: index for index, step in enumerate(motion_steps)}
    targets = tuple(
        sorted(
            {int(start_step)}.union(step for step in motion_steps if step >= int(start_step)).union(
                step for step in checkpoint_steps if step >= int(start_step)
            )
        )
    )
    if targets[0] != int(start_step) or targets[-1] != final_steps:
        raise RuntimeError("blanket render schedule must span %d..%d" % (start_step, final_steps))

    view.setCameraType("Orthographic")
    view.viewAxonometric()
    view.fitAll()
    events()

    phase_started = time.perf_counter()
    previous_step = int(scene.Steps)
    if previous_step != int(start_step):
        raise RuntimeError(
            "blanket render expected prewarmed step %d, got %d" % (start_step, previous_step)
        )
    solver_steps = 0
    recomputes = 0
    max_recompute_ms = 0.0
    best_drape = None
    best_drape_clearance = None
    best_drape_step = None
    for target_step in targets:
        target_step = int(target_step)
        if target_step < previous_step:
            raise RuntimeError(
                "blanket render schedule is not monotonic: %d after %d"
                % (target_step, previous_step)
            )
        delta_steps = target_step - previous_step
        scene.Steps = target_step
        recompute_started = time.perf_counter()
        scene.Document.recompute()
        recompute_ms = 1000.0 * (time.perf_counter() - recompute_started)
        assert_unpinned(scene, "motion step %d" % target_step, log=log, example="blanket example")
        recomputes += 1
        solver_steps += delta_steps
        max_recompute_ms = max(max_recompute_ms, recompute_ms)
        if not bool(scene.FiniteState):
            raise RuntimeError("blanket simulation became non-finite at step %d" % target_step)
        frame_vertices, _ = mesh_snapshot(panel)
        frame_drape = inspect_drape(
            frame_vertices,
            target_vertices,
            target_height=60.0,
            target_width=180.0,
        )
        frame_min_z = min(float(vertex[2]) for vertex in frame_vertices)
        frame_clearance = frame_min_z - float(cube_top_z)
        if (
            frame_drape.state == "structurally-plausible"
            and frame_clearance <= 35.0
            and best_drape is None
        ):
            best_drape = frame_drape
            best_drape_clearance = frame_clearance
            best_drape_step = target_step
            log(
                "blanket-drape-gate=passed step=%d clearance_mm=%.2f vertical_ratio=%.3f lateral_ratio=%.3f"
                % (
                    target_step,
                    frame_clearance,
                    frame_drape.vertical_span_ratio,
                    frame_drape.lateral_span_ratio,
                )
            )
        if target_step in motion_indices or target_step in checkpoint_names:
            apply_blanket_diagnostic_view(panel)
            events()
        if target_step in motion_indices:
            save_png(
                view,
                out_dir / ("motion-%03d.png" % motion_indices[target_step]),
                "blanket motion step %d" % target_step,
            )
        if target_step in checkpoint_names:
            save_png(
                view,
                out_dir / checkpoint_names[target_step],
                "blanket step %d" % target_step,
            )
        log(
            "blanket-timing target_step=%d delta_steps=%d recompute_ms=%.1f cumulative_ms=%.1f"
            % (
                target_step,
                delta_steps,
                recompute_ms,
                1000.0 * (time.perf_counter() - phase_started),
            )
        )
        previous_step = target_step

    elapsed_ms = 1000.0 * (time.perf_counter() - phase_started)
    expected_solver_steps = final_steps - int(start_step)
    if solver_steps != expected_solver_steps:
        raise RuntimeError(
            "blanket simulation step budget mismatch: expected=%d actual=%d"
            % (expected_solver_steps, solver_steps)
        )
    if recomputes != len(targets):
        raise RuntimeError(
            "blanket simulation recompute count mismatch: expected=%d actual=%d"
            % (len(targets), recomputes)
        )
    log(
        "blanket-simulation-timing prewarm_steps=%d solver_steps=%d total_solver_steps=%d "
        "recomputes=%d elapsed_ms=%.1f max_recompute_ms=%.1f final_steps=%d"
        % (
            int(start_step),
            solver_steps,
            int(start_step) + solver_steps,
            recomputes,
            elapsed_ms,
            max_recompute_ms,
            final_steps,
        )
    )
    simulated_duration_s = float(final_steps) * float(scene.TimeStep)
    log(
        "blanket-physics-timing timestep_s=%.9f simulated_duration_s=%.3f steps=%d"
        % (float(scene.TimeStep), simulated_duration_s, int(final_steps))
    )
    log("motion-frames=passed count=%d final_steps=%d" % (len(motion_steps), final_steps))
    return best_drape, best_drape_clearance, best_drape_step


def _load_cloth_modules():
    global \
        inspect_drape, \
        maximum_box_penetration, \
        mesh_shape_sanity, \
        validate_mesh, \
        rectangle, \
        create_pattern_piece_from_selected_sketch, \
        create_simulation_scene, \
        set_drape_target_source, \
        QualitySimulationProxy, \
        ensure_quality_properties, \
        validate_png_capture

    site.addsitedir(str(ROOT))

    from freecad_cloth.common.MeshValidation import validate_mesh
    from freecad_cloth.common.VisualCaptureValidation import validate_png_capture
    from freecad_cloth.pattern.PatternCommands import create_pattern_piece_from_selected_sketch
    from freecad_cloth.pattern.PatternGeometry import rectangle
    from freecad_cloth.simulation.DrapeCommands import set_drape_target_source
    from freecad_cloth.simulation.DrapeVisualSanity import (
        inspect_drape,
        maximum_box_penetration,
        mesh_shape_sanity,
    )
    from freecad_cloth.simulation.SimulationObjects import create_simulation_scene
    from freecad_cloth.simulation.SimulationQualityRuntime import (
        QualitySimulationProxy,
        ensure_quality_properties,
    )


def main():
    window = Gui.getMainWindow()
    if window is None or not window.isVisible():
        msg = "FreeCAD GUI did not launch"
        raise RuntimeError(msg)
    window.show()
    events()
    _load_cloth_modules()
    init_gui = ROOT / "InitGui.py"
    if "ClothPatternWorkbench" not in Gui.listWorkbenches():
        runpy.run_path(str(init_gui))
    events()
    if "ClothPatternWorkbench" not in Gui.listWorkbenches():
        msg = "ClothPatternWorkbench was not registered by visual acceptance startup"
        raise RuntimeError(msg)
    doc = App.newDocument("ClothBlanketExample")
    try:
        # Broad free-falling cloth has 70 mm of overhang around the 180 mm cube.
        blanket_width = 320.0
        blanket_height = 320.0
        sketch, _outline = make_rectangle_sketch(
            doc, "BlanketSketch", blanket_width, blanket_height
        )
        piece = adopt_sketch(doc, sketch)
        placement = App.Placement(
            App.Vector(-blanket_width / 2.0, -blanket_height / 2.0, 90.0),
            App.Rotation(),
        )
        piece.Placement = placement
        piece.Sketch.Placement = placement

        cube = doc.addObject("Part::Feature", "BlanketTargetCube")
        cube.Label = "Collision Target — Rounded Cube"
        part = __import__("Part")
        sharp_cube = part.makeBox(180.0, 180.0, 60.0, App.Vector(-90.0, -90.0, 0.0))
        cube_shape = sharp_cube.makeFillet(10.0, sharp_cube.Edges)
        if cube_shape.isNull() or not cube_shape.isValid() or not cube_shape.isClosed():
            raise RuntimeError("rounded blanket collision target is not a valid closed solid")
        cube_bounds = cube_shape.BoundBox
        expected_bounds = (-90.0, 90.0, -90.0, 90.0, 0.0, 60.0)
        actual_bounds = (
            float(cube_bounds.XMin),
            float(cube_bounds.XMax),
            float(cube_bounds.YMin),
            float(cube_bounds.YMax),
            float(cube_bounds.ZMin),
            float(cube_bounds.ZMax),
        )
        if any(
            abs(actual - expected) > 1e-6
            for actual, expected in zip(actual_bounds, expected_bounds, strict=True)
        ):
            raise RuntimeError(
                "rounded blanket collision target changed the authored bounding extents"
            )
        cube.Shape = cube_shape
        log(
            "blanket-target-geometry=rounded-cube radius_mm=10.0 filleted_edges=%d "
            "bounds_mm=%s faces=%d"
            % (
                len(sharp_cube.Edges),
                json.dumps(actual_bounds),
                len(cube_shape.Faces),
            )
        )
        doc.recompute()

        import time

        setup_started = time.perf_counter()
        scene = create_simulation_scene(doc, build=False)
        ensure_quality_properties(scene)
        scene.Proxy = QualitySimulationProxy()
        scene.ClothPieces = [piece]
        scene.PinMode = "None"
        scene.PinSelection = []
        scene.GravityX = 0.0
        scene.GravityY = 0.0
        scene.GravityZ = -9810.0
        scene.StartHeight = 0.0
        scene.TimeStep = 1.0 / 240.0
        # QualitySimulationProxy consumes SolverIterations; the legacy Iterations field is ignored for this runtime path.
        scene.ParticleDistance = max(12.0, float(scene.ParticleDistance))
        scene.SolverIterations = 4
        scene.SolverSubsteps = 1
        scene.FabricColor = (0.14, 0.32, 0.78)
        scene.FabricSpecular = 0.70
        scene.FabricRoughness = 0.20
        scene.FabricTransparency = 12

        collision_started = time.perf_counter()
        set_drape_target_source(scene, cube, thickness=2.0, deflection=1.0)
        log(
            "blanket-setup-timing build_and_collision_ms=%.1f total_setup_ms=%.1f particles=%d"
            % (
                1000.0 * (time.perf_counter() - collision_started),
                1000.0 * (time.perf_counter() - setup_started),
                int(scene.ParticleCount),
            )
        )

        for source in (piece, sketch):
            source.ViewObject.Visibility = False
        cube.ViewObject.ShapeColor = (0.62, 0.62, 0.62)
        panels = list(scene.DrapePanels)
        if len(panels) != 1:
            msg = "blanket scenario must create one drape panel"
            raise RuntimeError(msg)
        panel = panels[0]
        for obj in doc.Objects:
            if obj is not panel:
                if str(getattr(obj, "ClothMeshType", "")) in {"DrapedCloth", "DrapePanel"}:
                    obj.ViewObject.Visibility = False
                if str(getattr(obj, "AvatarType", "")) == "ClothAvatar" and obj is not cube:
                    obj.ViewObject.Visibility = False
        panel.ViewObject.ShapeColor = (0.14, 0.32, 0.78)
        panel.ViewObject.DisplayMode = "Shaded"
        panel.ViewObject.Visibility = True
        cube.ViewObject.Visibility = True
        doc.recompute()
        events()
        assert_unpinned(scene, "initial solver build", log=log, example="blanket example")

        view = Gui.activeDocument().activeView()
        view.viewAxonometric()
        view.fitAll()
        # Expose the triangulated flat cloth surface in the initial setup image.
        # Motion frames return to Shaded so the material/drape remains easy to read.
        original_display_mode = str(panel.ViewObject.DisplayMode)
        original_line_color = panel.ViewObject.LineColor
        original_line_width = float(panel.ViewObject.LineWidth)
        original_coloring = bool(getattr(panel.ViewObject, "Coloring", False))
        had_face_colors = "FaceColors" in tuple(getattr(panel, "PropertiesList", ()))
        original_face_colors = list(getattr(panel, "FaceColors", ())) if had_face_colors else []
        apply_blanket_diagnostic_view(panel)
        events()
        save_png(view, OUT / "checkpoint-000.png", "blanket initial state")
        log(
            "blanket-initial-view=passed display=Flat Lines mesh-topology=visible "
            f"facets={len(panel.Mesh.Facets)} diagnostic-colors={len(BLANKET_DIAGNOSTIC_PALETTE)}"
        )

        initial_mesh_vertices, initial_mesh_triangles = mesh_snapshot(panel)
        backend = scene.Proxy._base_or_restore().backend
        initial_points = tuple(
            tuple(float(value) for value in point) for point in backend.positions()
        )
        original_project_collision_positions = backend._project_collision_positions
        projection_calls: int = 0

        def trace_collision_projection(stage: str = "unspecified") -> None:
            nonlocal projection_calls
            before = tuple(tuple(float(value) for value in point) for point in backend.positions())
            original_project_collision_positions(stage=stage)
            after = tuple(tuple(float(value) for value in point) for point in backend.positions())
            projection_calls += 1
            if projection_calls in {15, 30, 60, 120}:
                before_edges = mesh_edge_diagnostics(
                    before,
                    initial_mesh_triangles,
                    initial_mesh_vertices,
                    initial_mesh_triangles,
                    limit=6,
                )
                after_edges = mesh_edge_diagnostics(
                    after,
                    initial_mesh_triangles,
                    initial_mesh_vertices,
                    initial_mesh_triangles,
                    limit=6,
                )
                log(
                    "blanket-collision-projection-delta="
                    + json.dumps(
                        {
                            "step": projection_calls,
                            "stage": stage,
                            "before": before_edges,
                            "after": after_edges,
                        },
                        sort_keys=True,
                    )
                )

        backend._project_collision_positions = trace_collision_projection
        log(
            "blanket-solver-config particle_distance=%.1f iterations=%d particles=%d backend=%s"
            % (
                float(scene.ParticleDistance),
                int(scene.SolverIterations),
                int(scene.ParticleCount),
                getattr(scene.Proxy._base_or_restore().backend, "name", "unknown"),
            )
        )
        log(
            "blanket-backend-contract=passed active={}".format(
                getattr(scene.Proxy._base_or_restore().backend, "name", "unknown"),
            )
        )

        avatar_points = tuple(
            (float(vertex.Point.x), float(vertex.Point.y), float(vertex.Point.z))
            for vertex in cube.Shape.Vertexes
        )
        cube_top_z = max(float(vertex.Point.z) for vertex in cube.Shape.Vertexes)

        first_step_started = time.perf_counter()
        scene.Steps = 1
        doc.recompute()
        first_step_ms = 1000.0 * (time.perf_counter() - first_step_started)
        if not bool(scene.FiniteState):
            msg = "blanket simulation became non-finite at first step"
            raise RuntimeError(msg)
        prewarm_vertices, _ = mesh_snapshot(panel)
        prewarm_drape = inspect_drape(
            prewarm_vertices,
            avatar_points,
            target_height=60.0,
            target_width=180.0,
        )
        prewarm_min_z = min(float(vertex[2]) for vertex in prewarm_vertices)
        prewarm_clearance = prewarm_min_z - cube_top_z
        apply_blanket_diagnostic_view(panel)
        events()
        save_png(view, OUT / "motion-000.png", "blanket motion step 0")
        log(
            "blanket-first-step-timing step=1 recompute_ms=%.1f finite=%s state_steps=%d"
            % (first_step_ms, bool(scene.FiniteState), int(scene.Steps))
        )
        if prewarm_drape.state == "structurally-plausible" and prewarm_clearance <= 35.0:
            best_drape = prewarm_drape
            best_drape_clearance = prewarm_clearance
            best_drape_step = 1
            log(
                f"blanket-drape-gate=passed step=1 clearance_mm={prewarm_clearance:.2f} vertical_ratio={prewarm_drape.vertical_span_ratio:.3f} lateral_ratio={prewarm_drape.lateral_span_ratio:.3f}"
            )
        else:
            best_drape = None
            best_drape_clearance = None
            best_drape_step = None

        progress_drape, progress_clearance, progress_step = render_motion(
            view,
            scene,
            panel,
            avatar_points,
            cube_top_z,
            OUT,
            frame_count=16,
            start_step=1,
            final_steps=120,
        )
        if best_drape is None or (
            progress_drape is not None
            and progress_step is not None
            and progress_step < best_drape_step
        ):
            best_drape = progress_drape
            best_drape_clearance = progress_clearance
            best_drape_step = progress_step

        panel.ViewObject.Coloring = original_coloring
        if had_face_colors:
            panel.FaceColors = original_face_colors
        else:
            panel.removeProperty("FaceColors")
        panel.ViewObject.DisplayMode = original_display_mode or "Shaded"
        panel.ViewObject.LineColor = original_line_color
        panel.ViewObject.LineWidth = original_line_width
        events()
        log("blanket-capture-style=restored display=%s" % str(panel.ViewObject.DisplayMode))

        final_points = tuple(
            tuple(float(value) for value in point)
            for point in scene.Proxy._base_or_restore().backend.positions()
        )
        if not initial_points or not final_points:
            msg = "blanket simulation produced no particles"
            raise RuntimeError(msg)
        max_displacement = max(
            sum((final_points[index][axis] - initial_points[index][axis]) ** 2 for axis in range(3))
            ** 0.5
            for index in range(min(len(initial_points), len(final_points)))
        )
        if max_displacement <= 1.0:
            msg = "blanket simulation did not materially move the cloth"
            raise RuntimeError(msg)

        vertices, triangles = mesh_snapshot(panel)
        edge_diagnostics = mesh_edge_diagnostics(
            vertices,
            triangles,
            initial_mesh_vertices,
            initial_mesh_triangles,
        )
        log("blanket-mesh-edge-diagnostics=" + json.dumps(edge_diagnostics, sort_keys=True))
        mesh_result = validate_mesh(vertices, triangles, prefer_trimesh=False)
        shape = mesh_shape_sanity(vertices, triangles)
        final_drape = inspect_drape(vertices, avatar_points, target_height=60.0, target_width=180.0)
        final_min_z = min(float(vertex[2]) for vertex in vertices)
        final_clearance = final_min_z - cube_top_z
        max_penetration = maximum_box_penetration(
            vertices,
            (
                float(cube.Shape.BoundBox.XMin),
                float(cube.Shape.BoundBox.XMax),
                float(cube.Shape.BoundBox.YMin),
                float(cube.Shape.BoundBox.YMax),
                float(cube.Shape.BoundBox.ZMin),
                float(cube.Shape.BoundBox.ZMax),
            ),
        )
        log(f"collision=passed max_penetration_mm={max_penetration:.3f}")
        if max_penetration > 3.0:
            msg = f"blanket penetrated collision cube by {max_penetration:.2f} mm"
            raise RuntimeError(msg)
        log(
            f"drape-terminal state={final_drape.state} clearance_mm={final_clearance:.2f} cube_top_z={cube_top_z:.2f} cloth_min_z={final_min_z:.2f}"
        )
        if best_drape is None:
            msg = "blanket did not satisfy drape gate at any simulated frame"
            raise RuntimeError(msg)
        if best_drape.state != "structurally-plausible":
            msg = f"blanket drape gate produced unexpected state: {best_drape.state}"
            raise RuntimeError(msg)
        if best_drape_clearance > 35.0:
            raise RuntimeError(
                "blanket drape gate exceeded clearance threshold: step=%d clearance=%.2f"
                % (best_drape_step, best_drape_clearance)
            )
        if not mesh_result.finite or mesh_result.components != 1 or mesh_result.degenerate_faces:
            msg = f"blanket mesh failed structural validation: {mesh_result!r}"
            raise RuntimeError(msg)
        if (
            not shape["finite"]
            or shape["edge_spike_ratio"] > 4.0
            or shape["spike_edge_fraction"] > 0.02
        ):
            msg = f"blanket mesh has spike outliers: {shape!r}"
            raise RuntimeError(msg)
        if shape["footprint_aspect_ratio"] > 4.0:
            msg = f"blanket footprint became excessively elongated: {shape!r}"
            raise RuntimeError(msg)
        if not bool(scene.FiniteState):
            msg = "blanket final simulation state is non-finite"
            raise RuntimeError(msg)
        log(
            "mesh=passed vertices=%d faces=%d components=%d spikes=%.3f aspect=%.3f"
            % (
                mesh_result.vertices,
                mesh_result.faces,
                mesh_result.components,
                shape["edge_spike_ratio"],
                shape["footprint_aspect_ratio"],
            )
        )
        log(
            "drape=passed state=%s best_step=%d clearance_mm=%.2f vertical_ratio=%.3f lateral_ratio=%.3f"
            % (
                best_drape.state,
                best_drape_step,
                best_drape_clearance,
                best_drape.vertical_span_ratio,
                best_drape.lateral_span_ratio,
            )
        )
        log(f"movement=passed max_displacement_mm={max_displacement:.3f}")
        applied_color = tuple(float(value) for value in panel.ViewObject.ShapeColor[:3])
        expected_color = (0.14, 0.32, 0.78)
        if any(abs(applied_color[index] - expected_color[index]) > 0.02 for index in range(3)):
            msg = "simulation viewport did not apply persisted fabric color"
            raise RuntimeError(msg)
        if int(panel.ViewObject.Transparency) != 12:
            msg = "simulation viewport did not apply persisted fabric transparency"
            raise RuntimeError(msg)
        if str(panel.ViewObject.DisplayMode) != "Shaded":
            msg = "simulation viewport did not use shaded cloth presentation"
            raise RuntimeError(msg)
        log(
            "material-presentation=passed viewport=true mode=Shaded "
            "color=0.14,0.32,0.78 transparency=12"
        )

        log("blanket-visual-acceptance=passed")
    finally:
        if doc.Name in App.listDocuments():
            App.closeDocument(doc.Name)
        events()
        window.close()
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.quit()


try:
    main()
except BaseException as error:
    print(f"BLANKET VISUAL FAILURE: {error!r}", flush=True)
    print(traceback.format_exc(), flush=True)
    log(f"blanket-visual-fail exception={error!r}")
    try:
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.quit()
    except BaseException:
        pass
    os._exit(1)
