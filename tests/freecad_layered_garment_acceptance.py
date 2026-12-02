# Copyright (C) 2026 FreeCAD Cloth contributors
"""FreeCAD/Xvfb acceptance for a multi-piece, two-layer garment ensemble.

The fixture constructs a shaped two-panel sleeveless shirt shell and a four-panel
A-line skirt. A four-panel waistband is sewn into the skirt. Native Sketcher
profiles, semantic seams, independent garment groups, hem/waist supports and
solver particle contacts are checked in one saved FreeCAD document.
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from freecad_cloth.common.JsonTypes import JsonObject

if TYPE_CHECKING:
    from freecad_cloth.simulation.PositionBasedDynamicsBackend import PositionBasedDynamicsBackend
    from freecad_cloth.simulation.SimulationObjects import SimulationProxy

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from support.freecad_bootstrap import prepare_repository_root
from support.layered_outfit_support import (
    boundary_bounds_mm,
    outer_shell_front_back_targets,
    panel_depth_profile_placement_y,
    sample_local_torso_depth,
    select_landmark_supports,
    select_top_boundary_supports,
)

ROOT = prepare_repository_root(__file__)

# FreeCAD must be initialized by the bootstrap before these runtime imports.
import FreeCAD as App  # noqa: I001
import FreeCADGui as Gui
import Part
import Sketcher


OUTPUT = Path(os.environ.get("CLOTH_LAYERED_OUTFIT_DIR", "artifacts/layered-outfit"))
os.environ["CLOTH_INTER_CLOTH_DIAGNOSTICS"] = "1"
LOG = OUTPUT / "layered-outfit-progress.log"
IMAGE_WIDTH = 960
IMAGE_HEIGHT = 720
CHECKPOINTS = (0, 5, 15, 60)
SEAM_EDGE_A = 1
SEAM_EDGE_B = 3
SEAM_BOTTOM_EDGE = 0
SEAM_TOP_EDGE = 2
MINIMUM_PIECES = 10
MINIMUM_SEAMS = 16
MINIMUM_CONTACTS = 1
MAXIMUM_RESIDUAL_PENETRATION_MM = 0.5
MINIMUM_BODY_CLEARANCE_MM = 5.0
MAXIMUM_WAISTBAND_SUPPORT_STANDOFF_MM = 45.0
MAXIMUM_SHIRT_SUPPORT_STANDOFF_MM = 45.0
MAXIMUM_EARLY_SEAM_GAP_MM = 100.0
MAXIMUM_FINAL_SEAM_GAP_MM = 12.0
MAXIMUM_SHIRT_SUPPORT_TARGET_DEVIATION_MM = 5.0
MAXIMUM_SHIRT_SUPPORT_CENTERLINE_OFFSET_MM = 80.0
MAXIMUM_SHIRT_SUPPORT_HEIGHT_OFFSET_MM = 35.0
MAXIMUM_SHIRT_TOP_DROP_MM = 25.0
MAXIMUM_SHIRT_HEM_DRIFT_MM = 25.0
SHIRT_SUPPORT_TARGET_BELOW_SHOULDER_MM = 30.0
SHIRT_SHOULDER_SUPPORT_ABOVE_SHOULDER_MM = 20.0
# The front shoulder edge wraps from the neckline-side root (X ~= 0.24
# shoulder widths) to an armhole point outside the front torso surface.
# The back shoulder support remains at the measured outer shoulder (0.42).
FRONT_SHOULDER_ROOT_SUPPORT_X_RATIO = 0.24
BACK_SHOULDER_SUPPORT_X_RATIO = 0.42
MAXIMUM_SHIRT_SHOULDER_SUPPORT_TARGET_DEVIATION_MM = 30.0
MINIMUM_SKIRT_WAISTBAND_STITCH_PAIRS = 12
SKIRT_WAISTBAND_STITCH_SAMPLES = 32
SHIRT_SUPPORT_ANCHOR_ROLE = "torso-centerline-stabilizer"
SHIRT_SHOULDER_SUPPORT_ANCHOR_ROLE = "shoulder-side-stabilizer"
SHIRT_HEM_SUPPORT_ANCHOR_ROLE = "tucked-hem-stabilizer"
SHIRT_HEM_SUPPORTS_PER_PANEL = 5
INTER_GARMENT_CLEARANCE_MM = 8.0
SHIRT_BODY_CLEARANCE_MM = 14.0
SKIRT_BODY_CLEARANCE_MM = 6.0
MINIMUM_WAISTBAND_BODY_STANDOFF_MM = 6.0
WAISTBAND_HEIGHT_MM = 100.0
SHIRT_NECKLINE_RATIO = 0.72
SHIRT_NECKLINE_DROP = 0.03
SKIRT_HEM_FLARE_MM = 65.0


def _log(message: str) -> None:
    """Write one flushed acceptance milestone to the artifact directory."""
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as stream:
        stream.write(str(message) + "\n")
        stream.flush()
    print(str(message), flush=True)


def _events() -> None:
    """Refresh FreeCAD's viewport and process queued Qt events."""
    Gui.updateGui()
    try:
        from PySide import QtWidgets
    except ImportError:
        from PySide2 import QtWidgets

    application = QtWidgets.QApplication.instance()
    if application is not None:
        application.processEvents()


def _landmark_world(avatar: App.DocumentObject, name: str) -> App.Vector:
    """Resolve one named arrangement landmark into the shared world frame."""
    from freecad_cloth.avatar.avatar_arrangement import arrangement_point_map

    coordinates = arrangement_point_map(getattr(avatar, "ArrangementPoints", ())).get(name)
    if coordinates is None:
        raise RuntimeError("production mannequin is missing arrangement landmark " + name)
    values = tuple(float(value) for value in coordinates.split(","))
    if len(values) != 3 or not all(math.isfinite(value) for value in values):
        raise RuntimeError("invalid mannequin landmark coordinates for " + name)
    return avatar.Placement.multVec(App.Vector(*values))


def _make_piece(
    doc: App.Document,
    name: str,
    width_mm: float,
    height_mm: float,
    placement: App.Placement,
    grainline_angle: float,
    outline_points: tuple[tuple[float, float], ...] | None = None,
) -> App.DocumentObject:
    """Create one native Sketcher pattern profile and adopt it as the pattern authority."""
    sketch = doc.addObject("Sketcher::SketchObject", name + "Source")
    points = outline_points or (
        (0.0, 0.0),
        (float(width_mm), 0.0),
        (float(width_mm), float(height_mm)),
        (0.0, float(height_mm)),
    )
    if len(points) != 4:
        raise ValueError("layered outfit profile must contain four connected boundary edges")
    segments = [
        Part.LineSegment(
            App.Vector(points[index][0], points[index][1], 0.0),
            App.Vector(points[(index + 1) % 4][0], points[(index + 1) % 4][1], 0.0),
        )
        for index in range(4)
    ]
    sketch.addGeometry(segments, False)
    sketch.addConstraint([Sketcher.Constraint("Block", index) for index in range(4)])
    doc.recompute()

    from freecad_cloth.pattern.PatternCommands import create_pattern_piece_from_selected_sketch

    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(sketch)
    piece = create_pattern_piece_from_selected_sketch(
        name=name,
        allowance=10.0,
        grainline=grainline_angle,
    )
    if piece.Sketch is not sketch:
        raise RuntimeError("PatternPiece lost its authoritative Sketcher source: " + name)
    if len(tuple(getattr(sketch, "SemanticEdgeIds", ()) or ())) != 4:
        raise RuntimeError("PatternPiece did not retain four semantic edge IDs: " + name)

    piece.Placement = placement
    sketch.Placement = placement
    piece.Label = name.replace("-", " ").title()
    piece.ViewObject.Visibility = False
    sketch.ViewObject.Visibility = False
    doc.recompute()
    return piece


def _make_tunic_piece(
    doc: App.Document,
    name: str,
    placement: App.Placement,
    panel_width_mm: float,
    garment_height_mm: float,
    hem_width_mm: float,
    *,
    neckline_ratio: float = SHIRT_NECKLINE_RATIO,
    neckline_drop: float = SHIRT_NECKLINE_DROP,
) -> App.DocumentObject:
    """Create one shaped front/back tunic panel with open neckline and armholes.

    The eight-edge native Sketcher outline uses stable straight side seams,
    curved armholes and a scooped neckline as editable semantic boundaries
    rather than a rectangular ring approximation.
    """
    from support.freecad_arc_geometry import arc_through_midpoint

    panel_width = float(panel_width_mm)
    garment_height = float(garment_height_mm)
    hem_width = float(hem_width_mm)
    neck_ratio = float(neckline_ratio)
    neck_drop = float(neckline_drop)
    dimensions = (panel_width, garment_height, hem_width)
    if not all(math.isfinite(value) and value > 0.0 for value in dimensions):
        raise ValueError("tunic panel dimensions must be finite and positive")
    if hem_width < panel_width or not 0.5 < neck_ratio < 1.0 or not 0.0 < neck_drop < 0.2:
        raise ValueError("tunic panel proportions are invalid")

    neck_z = (1.0 - neck_drop) * garment_height
    x_offset = 0.5 * (hem_width - panel_width)
    armhole_z = 0.80 * garment_height
    shoulder_z = 0.94 * garment_height
    scoop_depth = 0.12 * garment_height
    scoop_z = neck_z - scoop_depth
    armhole_mid_z = armhole_z + 0.5 * (shoulder_z - armhole_z)
    points = (
        (0.0, 0.0),
        (hem_width, 0.0),
        (x_offset + 0.82 * panel_width, armhole_z),
        (x_offset + 0.94 * panel_width, shoulder_z),
        (x_offset + neck_ratio * panel_width, neck_z),
        (x_offset + (1.0 - neck_ratio) * panel_width, neck_z),
        (x_offset + 0.06 * panel_width, shoulder_z),
        (x_offset + 0.18 * panel_width, armhole_z),
    )
    sketch = doc.addObject("Sketcher::SketchObject", name + "Source")
    geometry = []
    for index, (start, end) in enumerate(zip(points, points[1:] + points[:1], strict=True)):
        start_vector = App.Vector(start[0], start[1], 0.0)
        end_vector = App.Vector(end[0], end[1], 0.0)
        midpoint = None
        if index == 2:
            midpoint = App.Vector(x_offset + 0.84 * panel_width, armhole_mid_z, 0.0)
        elif index == 4:
            midpoint = App.Vector(0.5 * (start[0] + end[0]), scoop_z, 0.0)
        elif index == 6:
            midpoint = App.Vector(x_offset + 0.16 * panel_width, armhole_mid_z, 0.0)
        if midpoint is None:
            geometry.append(Part.LineSegment(start_vector, end_vector))
        else:
            geometry.append(arc_through_midpoint(Part, App, start_vector, end_vector, midpoint))

    if any(type(geometry[index]).__name__.lower() != "linesegment" for index in (1, 7)):
        raise RuntimeError("shirt side seams must remain stable native Sketcher lines")
    sketch.addGeometry(geometry, False)
    sketch.addConstraint([Sketcher.Constraint("Block", index) for index in range(8)])
    doc.recompute()

    from freecad_cloth.pattern.PatternCommands import create_pattern_piece_from_selected_sketch

    Gui.Selection.clearSelection()
    Gui.Selection.addSelection(sketch)
    piece = create_pattern_piece_from_selected_sketch(
        name=name,
        allowance=10.0,
        grainline=0.0,
    )
    if piece.Sketch is not sketch:
        raise RuntimeError("shaped tunic panel lost its authoritative Sketcher source: " + name)
    identifiers = tuple(str(value) for value in (getattr(sketch, "SemanticEdgeIds", ()) or ()))
    if len(identifiers) != 8 or any(not value for value in identifiers):
        raise RuntimeError("shaped tunic panel did not retain eight semantic edge IDs: " + name)
    piece.Placement = placement
    sketch.Placement = placement
    piece.Label = name.replace("-", " ").title()
    piece.ViewObject.Visibility = False
    sketch.ViewObject.Visibility = False
    doc.recompute()
    return piece


def _make_ring(
    doc: App.Document,
    garment_id: str,
    radius_x_mm: float,
    radius_y_mm: float,
    bottom_z_mm: float,
    height_mm: float,
    rotation_front: App.Rotation,
    rotation_right: App.Rotation,
    rotation_back: App.Rotation,
    rotation_left: App.Rotation,
    center_x: float,
    center_y: float,
    *,
    hem_flare_mm: float = 0.0,
    top_radius_x_mm: float | None = None,
    top_radius_y_mm: float | None = None,
) -> dict[str, App.DocumentObject]:
    """Create four sewn panels between measured bottom and top radii.

    A positive hem flare widens the lower edge. Optional top radii allow a
    torso-shaped shirt shell to taper independently in X and Y while retaining
    coincident 3D corner seams. Each panel remains a planar Sketcher trapezoid.
    """
    flare = float(hem_flare_mm)
    height = float(height_mm)
    bottom_radius_x = float(radius_x_mm) + flare
    bottom_radius_y = float(radius_y_mm) + flare
    top_radius_x = float(radius_x_mm) if top_radius_x_mm is None else float(top_radius_x_mm)
    top_radius_y = float(radius_y_mm) if top_radius_y_mm is None else float(top_radius_y_mm)
    if not math.isfinite(flare) or flare < 0.0:
        raise ValueError("hem flare must be finite and non-negative")
    if not math.isfinite(height) or height <= 0.0:
        raise ValueError("panel height must be positive and finite")
    radii = (bottom_radius_x, bottom_radius_y, top_radius_x, top_radius_y)
    if not all(math.isfinite(value) and value > 0.0 for value in radii):
        raise ValueError("ring radii must be positive and finite")

    offset_x = bottom_radius_x - top_radius_x
    offset_y = bottom_radius_y - top_radius_y
    front_angle = math.atan2(offset_y, height)
    side_angle = math.atan2(offset_x, height)
    front_local_height = math.hypot(height, offset_y)
    side_local_height = math.hypot(height, offset_x)
    front_tilt = App.Rotation(App.Vector(1.0, 0.0, 0.0), -math.degrees(front_angle))
    side_tilt = App.Rotation(App.Vector(1.0, 0.0, 0.0), -math.degrees(side_angle))

    specifications = (
        (
            "front",
            2.0 * bottom_radius_x,
            offset_x,
            front_local_height,
            App.Placement(
                App.Vector(
                    center_x - bottom_radius_x,
                    center_y - bottom_radius_y,
                    bottom_z_mm,
                ),
                rotation_front.multiply(front_tilt),
            ),
        ),
        (
            "right",
            2.0 * bottom_radius_y,
            offset_y,
            side_local_height,
            App.Placement(
                App.Vector(
                    center_x + bottom_radius_x,
                    center_y - bottom_radius_y,
                    bottom_z_mm,
                ),
                rotation_right.multiply(side_tilt),
            ),
        ),
        (
            "back",
            2.0 * bottom_radius_x,
            offset_x,
            front_local_height,
            App.Placement(
                App.Vector(
                    center_x + bottom_radius_x,
                    center_y + bottom_radius_y,
                    bottom_z_mm,
                ),
                rotation_back.multiply(front_tilt),
            ),
        ),
        (
            "left",
            2.0 * bottom_radius_y,
            offset_y,
            side_local_height,
            App.Placement(
                App.Vector(
                    center_x - bottom_radius_x,
                    center_y + bottom_radius_y,
                    bottom_z_mm,
                ),
                rotation_left.multiply(side_tilt),
            ),
        ),
    )
    pieces = {}
    for side, bottom_width, top_offset, local_height, placement in specifications:
        name = garment_id + "-" + side
        profile = (
            (0.0, 0.0),
            (bottom_width, 0.0),
            (bottom_width - top_offset, local_height),
            (top_offset, local_height),
        )
        pieces[side] = _make_piece(
            doc,
            name,
            bottom_width,
            local_height,
            placement,
            0.0,
            outline_points=profile,
        )
    return pieces


def _edge_id(piece: App.DocumentObject, index: int) -> str:
    """Return one persistent semantic boundary ID from its source Sketcher profile."""
    identifiers = tuple(str(value) for value in piece.Sketch.SemanticEdgeIds)
    edge_id = identifiers[index]
    if not edge_id:
        raise RuntimeError("missing semantic edge " + str(index) + " on " + piece.Name)
    return edge_id


def _add_seam(
    doc: App.Document,
    piece_a: App.DocumentObject,
    edge_a: int,
    piece_b: App.DocumentObject,
    edge_b: int,
    seam_id: str,
    *,
    reversed_b: bool,
    stitch_group: str,
    kind: str = "plain",
) -> App.DocumentObject:
    """Persist and validate one semantic edge-to-edge sewing relationship."""
    from freecad_cloth.pattern.PatternModel import Seam
    from freecad_cloth.pattern.PatternObjects import add_seam

    seam = Seam(
        str(piece_a.PieceId),
        _edge_id(piece_a, edge_a),
        str(piece_b.PieceId),
        _edge_id(piece_b, edge_b),
        id=seam_id,
        reversed_b=reversed_b,
        alignment="uniform",
        stitch_group=stitch_group,
        kind=kind,
    )
    obj = add_seam(doc, seam)
    if str(getattr(obj, "Status", "")) != "Valid":
        raise RuntimeError("semantic seam failed validation before simulation: " + seam_id)
    if str(getattr(obj, "EdgeAId", "")) != _edge_id(piece_a, edge_a):
        raise RuntimeError("seam A-side edge identity changed: " + seam_id)
    if str(getattr(obj, "EdgeBId", "")) != _edge_id(piece_b, edge_b):
        raise RuntimeError("seam B-side edge identity changed: " + seam_id)
    return obj


def _sew_ring(
    doc: App.Document,
    garment_id: str,
    pieces: Mapping[str, App.DocumentObject],
) -> list[App.DocumentObject]:
    """Close one four-panel shell using four persistent side-seam relationships."""
    order = ("front", "right", "back", "left")
    seams = []
    for index, side in enumerate(order):
        next_side = order[(index + 1) % len(order)]
        seams.append(
            _add_seam(
                doc,
                pieces[side],
                SEAM_EDGE_A,
                pieces[next_side],
                SEAM_EDGE_B,
                garment_id + "-side-" + side,
                reversed_b=True,
                stitch_group=garment_id,
            )
        )
    return seams


def _save_png(
    view: Gui.View3DInventorViewer,
    path: Path,
    camera_action: Callable[[], None],
    label: str,
) -> JsonObject:
    """Capture a fixed orthographic view and verify its pixels independently."""
    from freecad_cloth.common.VisualCaptureValidation import validate_png_capture

    path.parent.mkdir(parents=True, exist_ok=True)
    view.setCameraType("Orthographic")
    camera_action()
    view.fitAll()
    _events()
    view.redraw()
    _events()
    view.saveImage(str(path), IMAGE_WIDTH, IMAGE_HEIGHT, "White")
    metrics = validate_png_capture(
        path,
        expected_width=IMAGE_WIDTH,
        expected_height=IMAGE_HEIGHT,
        min_nonwhite_pixels=128,
        min_distinct_rgb=2,
        min_opaque_pixels=IMAGE_WIDTH * IMAGE_HEIGHT // 2,
    )
    return {
        "file": str(path.relative_to(OUTPUT)),
        "label": label,
        "width": int(metrics["width"]),
        "height": int(metrics["height"]),
        "nonwhite_pixels": int(metrics["nonwhite_pixels"]),
        "distinct_rgb": int(metrics["distinct_rgb"]),
    }


def _seam_measurements(
    backend: PositionBasedDynamicsBackend,
    provenance: Mapping[str, Sequence[tuple[int, int]]],
    seam_objects: Mapping[str, App.DocumentObject],
) -> list[JsonObject]:
    """Measure stitch-pair gaps and join each measurement to its semantic seam record."""
    positions = tuple(backend.positions())
    measurements = []
    for seam_id, pairs in sorted(provenance.items()):
        gaps = [
            float(math.dist(positions[int(left)], positions[int(right)])) for left, right in pairs
        ]
        seam = seam_objects.get(str(seam_id))
        if seam is None:
            raise RuntimeError(
                "solver seam provenance has no matching document seam: " + str(seam_id)
            )
        measurements.append(
            {
                "seam_id": str(seam_id),
                "piece_a_id": str(getattr(seam, "PieceA", "")),
                "piece_b_id": str(getattr(seam, "PieceB", "")),
                "edge_a_id": str(getattr(seam, "EdgeAId", "")),
                "edge_b_id": str(getattr(seam, "EdgeBId", "")),
                "start_a": float(getattr(seam, "StartA", 0.0)),
                "end_a": float(getattr(seam, "EndA", 1.0)),
                "start_b": float(getattr(seam, "StartB", 0.0)),
                "end_b": float(getattr(seam, "EndB", 1.0)),
                "reversed_b": bool(getattr(seam, "ReversedB", False)),
                "alignment": str(getattr(seam, "Alignment", "uniform")),
                "stitch_group": str(getattr(seam, "StitchGroup", "")),
                "kind": str(getattr(seam, "Kind", "plain")),
                "status": str(getattr(seam, "Status", "")),
                "stitch_pair_count": len(gaps),
                "maximum_gap_mm": max(gaps, default=0.0),
                "mean_gap_mm": sum(gaps) / len(gaps) if gaps else 0.0,
            }
        )
    return measurements


def _world_landmarks(avatar: App.DocumentObject) -> list[JsonObject]:
    """Export every persisted mannequin arrangement landmark in document world millimetres."""
    from freecad_cloth.avatar.avatar_arrangement import arrangement_point_map

    coordinates_by_name = arrangement_point_map(getattr(avatar, "ArrangementPoints", ()) or ())
    records = []
    for name, coordinate_text in coordinates_by_name.items():
        local = tuple(float(value) for value in coordinate_text.split(","))
        if len(local) != 3 or not all(math.isfinite(value) for value in local):
            raise RuntimeError("invalid persisted mannequin landmark: " + str(name))
        world = avatar.Placement.multVec(App.Vector(*local))
        records.append(
            {
                "id": name,
                "local_mm": [float(value) for value in local],
                "world_mm": [float(world.x), float(world.y), float(world.z)],
            }
        )
    if not records:
        raise RuntimeError("mannequin did not expose persisted arrangement landmarks")
    return records


def _piece_scene_map(
    pieces: Sequence[App.DocumentObject],
    base: SimulationProxy,
    garment_group_by_piece: Mapping[str, str],
) -> list[JsonObject]:
    """Export exact source boundary, placement and derived solver identities for every piece."""
    from freecad_cloth.simulation.PatternSimulationAdapter import resolve_piece_ir

    panel_for_piece = {
        str(piece_name): str(panel_name)
        for panel_name, piece_name in getattr(base, "panel_piece_names", {}).items()
    }
    result = []
    for piece in pieces:
        piece_id = str(piece.PieceId)
        placement = piece.Placement
        boundaries = resolve_piece_ir(piece).boundaries
        local_points = []
        boundary_records = []
        for boundary in boundaries:
            samples = [
                (float(sample[0]), float(sample[1]), float(sample[2]))
                for sample in boundary.samples
            ]
            local_points.extend(samples)
            boundary_records.append(
                {
                    "id": str(boundary.id),
                    "kind": str(boundary.kind),
                    "length_mm": float(boundary.length),
                    "samples_local_mm": [list(point) for point in samples],
                }
            )
        if not local_points:
            raise RuntimeError("PatternIR source boundary has no samples: " + piece_id)
        world_points = []
        for x, y, z in local_points:
            point = placement.multVec(App.Vector(x, y, z))
            world_points.append((float(point.x), float(point.y), float(point.z)))
        panel_name = panel_for_piece.get(str(piece.Name))
        if panel_name is None:
            raise RuntimeError("solver does not retain a rendered panel for piece " + piece_id)
        panel_indices = tuple(int(value) for value in base.panel_indices.get(panel_name, ()))
        panel_triangles = tuple(base.panel_triangles.get(panel_name, ()))
        if not panel_indices or not panel_triangles:
            raise RuntimeError(
                "solver panel identity has no particle/triangle mapping: " + piece_id
            )
        rotation = placement.Rotation
        quaternion = tuple(float(value) for value in rotation.Q)
        result.append(
            {
                "piece_id": piece_id,
                "name": str(piece.Label),
                "garment_group": str(garment_group_by_piece[piece_id]),
                "solver_panel_id": panel_name,
                "local_to_world": {
                    "translation_mm": [
                        float(placement.Base.x),
                        float(placement.Base.y),
                        float(placement.Base.z),
                    ],
                    "rotation_quaternion_xyzw": list(quaternion),
                },
                "grainline_angle_deg": float(getattr(piece, "GrainlineAngle", 0.0)),
                "seam_allowance_mm": float(getattr(piece, "SeamAllowance", 0.0)),
                "semantic_edge_ids": [
                    str(value) for value in (getattr(piece.Sketch, "SemanticEdgeIds", ()) or ())
                ],
                "boundaries": boundary_records,
                "local_bounds_mm": {
                    "min": [min(point[axis] for point in local_points) for axis in range(3)],
                    "max": [max(point[axis] for point in local_points) for axis in range(3)],
                },
                "world_bounds_mm": {
                    "min": [min(point[axis] for point in world_points) for axis in range(3)],
                    "max": [max(point[axis] for point in world_points) for axis in range(3)],
                },
                "solver_mesh": {
                    "particle_count": len(panel_indices),
                    "triangle_count": len(panel_triangles),
                },
            }
        )
    return result


def _body_clearance(
    scene: App.DocumentObject,
    backend: PositionBasedDynamicsBackend,
) -> dict[str, int | float]:
    """Measure authoritative mannequin clearance and a read-only foot-exit trial."""
    import numpy as np

    from freecad_cloth.simulation.DrapeVisualSanity import points_inside_closed_mesh

    base = scene.Proxy._base_or_restore()
    surface = base.collision_surface
    positions = np.asarray(backend.positions(), dtype=np.float64)
    projector = getattr(backend, "_collision_projector", None)

    containment_started = time.perf_counter()
    _log(
        "body-clearance-containment-start particles=%d target_triangles=%d method=numpy-ray-parity"
        % (len(positions), len(surface.triangles))
    )
    inside = points_inside_closed_mesh(
        tuple(tuple(float(value) for value in point) for point in positions),
        surface.vertices,
        surface.triangles,
        prefer_trimesh=False,
    )
    inside_indices = tuple(index for index, value in enumerate(inside) if value)
    _log(
        "body-clearance-containment-finish inside=%d elapsed_ms=%.1f"
        % (len(inside_indices), 1000.0 * (time.perf_counter() - containment_started))
    )

    panel_for_particle = {
        int(particle_index): str(base.panel_piece_names.get(panel_name, panel_name))
        for panel_name, particle_indices in base.panel_indices.items()
        for particle_index in particle_indices
    }
    sample_records = [
        {
            "particle": int(index),
            "piece": panel_for_particle.get(index, "unknown"),
            "position_mm": [float(value) for value in positions[index]],
        }
        for index in inside_indices
    ]
    if inside_indices:
        _log(
            "body-penetration-diagnostic count=%d particles=%s"
            % (len(inside_indices), json.dumps(sample_records, sort_keys=True))
        )

    if projector is None:
        from freecad_cloth.common.MeshValidation import nearest_surface_clearance

        clearance = nearest_surface_clearance(
            tuple(tuple(float(value) for value in point) for point in positions),
            surface.vertices,
            surface.triangles,
        )
    else:
        # Reuse the projector's exact centroid-tree nearest-face search. This avoids
        # rebuilding a second Trimesh/Rtree for the same immutable mannequin mesh.
        nearest_distances = np.empty(len(positions), dtype=np.float64)
        nearest_started = time.perf_counter()
        for index, point in enumerate(positions):
            nearest_point, _normal = projector._nearest_surface_point(point)
            nearest_distances[index] = float(np.linalg.norm(point - nearest_point))
        clearance = float(nearest_distances.min(initial=float("inf")))
        _log(
            "body-clearance-nearest-surface-finish method=cached-exact-kdtree "
            "minimum_mm=%.4f elapsed_ms=%.1f"
            % (clearance, 1000.0 * (time.perf_counter() - nearest_started))
        )

    if inside_indices and projector is not None:
        search_center = projector._vertices.mean(axis=0)
        axis_directions = (
            np.asarray((1.0, 0.0, 0.0), dtype=np.float64),
            np.asarray((-1.0, 0.0, 0.0), dtype=np.float64),
            np.asarray((0.0, 1.0, 0.0), dtype=np.float64),
            np.asarray((0.0, -1.0, 0.0), dtype=np.float64),
            np.asarray((0.0, 0.0, 1.0), dtype=np.float64),
            np.asarray((0.0, 0.0, -1.0), dtype=np.float64),
        )
        distance_samples = np.arange(1.0, 31.0, 1.0, dtype=np.float64)
        exit_records = []

        # The previous exact-head ray search established that these foot particles
        # have valid 6 mm-clearance exits within 17-19 mm. Repeat only a bounded
        # 30 mm search for the particles present in this frame; do not rebuild shell
        # components or run several redundant projector variants.
        for particle_index in inside_indices:
            origin = positions[int(particle_index)]
            nearest_point, face_normal = projector._nearest_surface_point(origin)
            raw_directions = (
                nearest_point - origin,
                face_normal,
                -face_normal,
                origin - search_center,
                *axis_directions,
            )
            directions = []
            for raw_direction in raw_directions:
                length = float(np.linalg.norm(raw_direction))
                if length <= 1e-10:
                    continue
                direction = raw_direction / length
                if any(float(np.dot(direction, existing)) > 1.0 - 1e-9 for existing in directions):
                    continue
                directions.append(direction)

            candidates = np.asarray(
                [
                    origin + distance * direction
                    for direction in directions
                    for distance in distance_samples
                ],
                dtype=np.float64,
            )
            candidate_inside = projector._inside_mask(candidates)
            best = None
            for direction_index, direction in enumerate(directions):
                start_offset = direction_index * len(distance_samples)
                stop_offset = start_offset + len(distance_samples)
                outside_offsets = np.flatnonzero(~candidate_inside[start_offset:stop_offset])
                for offset in outside_offsets:
                    candidate = candidates[start_offset + int(offset)]
                    exact_nearest, _normal = projector._nearest_surface_point(candidate)
                    candidate_clearance = float(np.linalg.norm(candidate - exact_nearest))
                    if candidate_clearance < projector.clearance_mm - 0.05:
                        continue
                    record = {
                        "direction": [float(value) for value in direction],
                        "distance_mm": float(distance_samples[int(offset)]),
                        "clearance_mm": candidate_clearance,
                        "position_mm": [float(value) for value in candidate],
                    }
                    if best is None or record["distance_mm"] < best["distance_mm"]:
                        best = record
                    break
            exit_records.append(
                {
                    "particle": int(particle_index),
                    "piece": panel_for_particle.get(int(particle_index), "unknown"),
                    "origin_mm": [float(value) for value in origin],
                    "best_exit": best,
                }
            )

        trial_positions = positions.copy()
        trial_clearances = nearest_distances.copy()
        selected_exit_count = 0
        for record in exit_records:
            best_exit = record["best_exit"]
            if best_exit is None:
                continue
            particle_index = int(record["particle"])
            candidate = np.asarray(best_exit["position_mm"], dtype=np.float64)
            trial_positions[particle_index] = candidate
            nearest_point, _normal = projector._nearest_surface_point(candidate)
            trial_clearances[particle_index] = float(np.linalg.norm(candidate - nearest_point))
            selected_exit_count += 1

        trial_inside = projector._inside_mask(trial_positions)
        trial_clearance = float(trial_clearances.min(initial=float("inf")))
        seam_records = []
        for seam_id, stitch_pairs in base.seam_stitch_pairs.items():
            indices = np.asarray(stitch_pairs, dtype=np.int64).reshape((-1, 2))
            gaps = np.linalg.norm(
                trial_positions[indices[:, 0]] - trial_positions[indices[:, 1]],
                axis=1,
            )
            seam_records.append(
                {
                    "seam_id": str(seam_id),
                    "pair_count": int(len(indices)),
                    "maximum_gap_mm": float(gaps.max(initial=0.0)),
                }
            )

        triangle_records = []
        for panel_name, panel_triangles in base.panel_triangles.items():
            # SimulationProxy.panel_triangles already contains combined global indices.
            triangles = np.asarray(panel_triangles, dtype=np.int64).reshape((-1, 3))
            if triangles.size == 0:
                continue
            before = positions[triangles]
            after = trial_positions[triangles]
            before_edges = np.stack(
                (
                    before[:, 1] - before[:, 0],
                    before[:, 2] - before[:, 1],
                    before[:, 0] - before[:, 2],
                ),
                axis=1,
            )
            after_edges = np.stack(
                (
                    after[:, 1] - after[:, 0],
                    after[:, 2] - after[:, 1],
                    after[:, 0] - after[:, 2],
                ),
                axis=1,
            )
            before_lengths = np.linalg.norm(before_edges, axis=2)
            after_lengths = np.linalg.norm(after_edges, axis=2)
            edge_ratios = np.divide(
                after_lengths,
                before_lengths,
                out=np.ones_like(after_lengths),
                where=before_lengths > 1e-9,
            )
            before_normals = np.cross(before_edges[:, 0], -before_edges[:, 2])
            after_normals = np.cross(after_edges[:, 0], -after_edges[:, 2])
            before_areas = 0.5 * np.linalg.norm(before_normals, axis=1)
            after_areas = 0.5 * np.linalg.norm(after_normals, axis=1)
            area_ratios = np.divide(
                after_areas,
                before_areas,
                out=np.ones_like(after_areas),
                where=before_areas > 1e-9,
            )
            flips = np.einsum("ij,ij->i", before_normals, after_normals) < 0.0
            triangle_records.append(
                {
                    "panel": str(panel_name),
                    "triangle_count": int(len(triangles)),
                    "minimum_edge_ratio": float(edge_ratios.min(initial=1.0)),
                    "maximum_edge_ratio": float(edge_ratios.max(initial=1.0)),
                    "minimum_area_ratio": float(area_ratios.min(initial=1.0)),
                    "maximum_area_ratio": float(area_ratios.max(initial=1.0)),
                    "flipped_triangle_count": int(np.count_nonzero(flips)),
                    "degenerate_after_count": int(np.count_nonzero(after_areas <= 1e-8)),
                }
            )
        copy_trial = {
            "selected_exit_count": selected_exit_count,
            "inside_particle_count": int(np.count_nonzero(trial_inside)),
            "minimum_clearance_mm": trial_clearance,
            "maximum_seam_gap_mm": max(
                (float(item["maximum_gap_mm"]) for item in seam_records),
                default=0.0,
            ),
            "seams": seam_records,
            "panels": triangle_records,
            "exits": exit_records,
        }
        _log("body-projection-copy-trial " + json.dumps(copy_trial, sort_keys=True))
        OUTPUT.mkdir(parents=True, exist_ok=True)
        (OUTPUT / "body-exit-copy-trial.json").write_text(
            json.dumps(copy_trial, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    return {
        "inside_particle_count": int(len(inside_indices)),
        "minimum_unsigned_clearance_mm": float(clearance),
    }


def _apply_garment_group_colors(
    scene: App.DocumentObject,
    base: SimulationProxy,
    garment_group_by_piece: Mapping[str, str],
) -> tuple[App.DocumentObject, ...]:
    """Apply distinct display colours to shirt and skirt solver panels."""
    palette = {"shirt": (0.10, 0.34, 0.78), "skirt": (0.88, 0.34, 0.08)}
    panels = tuple(getattr(scene, "DrapePanels", ()) or ())
    piece_ids_by_name = {str(piece.Name): str(piece.PieceId) for piece in scene.ClothPieces}
    panel_groups = {
        str(panel_name): garment_group_by_piece[piece_ids_by_name[str(piece_name)]]
        for panel_name, piece_name in base.panel_piece_names.items()
        if str(piece_name) in piece_ids_by_name
    }
    if len(panel_groups) != len(scene.ClothPieces):
        raise RuntimeError("garment display mapping does not cover all ten solver panels")
    if {str(panel.Name) for panel in panels} != set(panel_groups):
        raise RuntimeError("rendered DrapePanels do not match the independent garment map")
    for panel in panels:
        group_id = panel_groups[str(panel.Name)]
        panel.ViewObject.ShapeColor = palette[group_id]
        panel.ViewObject.LineColor = (0.12, 0.12, 0.12)
        panel.ViewObject.Transparency = 0
        panel.ViewObject.DisplayMode = "Shaded"
        panel.ViewObject.Visibility = True
    return panels, panel_groups


def _capture_garment_group_views(
    view: Gui.View3DInventorViewer,
    panels: Sequence[App.DocumentObject],
    panel_group_by_name: Mapping[str, str],
    directory: Path,
    checkpoint: int,
) -> list[JsonObject]:
    """Capture isolated front, rear and right views for both garment groups."""
    view.setAnimationEnabled(False)
    actions = (("front", view.viewRear), ("rear", view.viewFront), ("right", view.viewRight))
    original_visibility = {str(panel.Name): bool(panel.ViewObject.Visibility) for panel in panels}
    records = []
    try:
        for group_id in ("shirt", "skirt"):
            for panel in panels:
                panel.ViewObject.Visibility = panel_group_by_name[str(panel.Name)] == group_id
            _events()
            for view_name, action in actions:
                path = directory / ("step-%03d-%s-only-%s.png" % (checkpoint, group_id, view_name))
                records.append(_save_png(view, path, action, "%s-only-%s" % (group_id, view_name)))
    finally:
        for panel in panels:
            panel.ViewObject.Visibility = original_visibility[str(panel.Name)]
        _events()
    return records


def _capture_six_views(
    view: Gui.View3DInventorViewer,
    directory: Path,
    checkpoint: int,
) -> list[JsonObject]:
    """Capture all six principal orthographic views for one solver checkpoint."""
    # FreeCAD animates viewFront/viewRear transitions by default. Disable
    # animation before the six captures so saveImage cannot sample an
    # intermediate blank frame. The mannequin's anatomical front is negative Y;
    # the existing avatar screenshot audit maps that direction to viewRear.
    view.setAnimationEnabled(False)
    actions = (
        ("front", view.viewRear),
        ("rear", view.viewFront),
        ("right", view.viewRight),
        ("left", view.viewLeft),
        ("top", view.viewTop),
        ("bottom", view.viewBottom),
    )
    records = []
    for name, action in actions:
        path = directory / ("step-%03d-%s.png" % (checkpoint, name))
        records.append(_save_png(view, path, action, name))
    return records


def _vertical_layer_interface_record(
    skirt_top_z: float,
    waistband_bottom_z: float,
    waistband_top_z: float,
    shirt_hem_z: float,
    shirt_hem_front_gap: float,
    shirt_hem_back_gap: float,
) -> JsonObject:
    """Build the shared persisted vertical interface record for both manifest views."""
    return {
        "skirt_top_z_mm": float(skirt_top_z),
        "waistband_bottom_z_mm": float(waistband_bottom_z),
        "waistband_top_z_mm": float(waistband_top_z),
        "shirt_hem_z_mm": float(shirt_hem_z),
        "shirt_hem_front_gap_mm": float(shirt_hem_front_gap),
        "shirt_hem_back_gap_mm": float(shirt_hem_back_gap),
    }


def run_acceptance() -> None:
    """Build, sew, simulate, save/reload and capture a ten-piece layered outfit."""
    from dataclasses import replace as replace_dataclass

    from freecad_cloth.avatar.AvatarCommands import (
        _parameters,
        apply_avatar_parameters,
        create_avatar,
    )
    from freecad_cloth.simulation.SimulationQualityRuntime import (
        QualitySimulationProxy,
        ensure_quality_properties,
    )

    OUTPUT.mkdir(parents=True, exist_ok=True)
    doc = App.newDocument("LayeredOutfitAcceptance")
    _log("document-created")
    try:
        _log("before-avatar-create")
        avatar = create_avatar(attach_collision=False, doc=doc)
        _log("avatar-created")
        initial_avatar_parameters = _parameters(avatar)
        near_t_pose = replace_dataclass(
            initial_avatar_parameters.pose,
            left_arm_angle=12.0,
            right_arm_angle=12.0,
            left_elbow_angle=0.0,
            right_elbow_angle=0.0,
            joint_rotations=(),
        )
        apply_avatar_parameters(
            avatar,
            replace_dataclass(initial_avatar_parameters, pose=near_t_pose),
        )
        doc.recompute()
        _log(
            "layered-outfit-avatar-pose=near-horizontal left_arm_angle=12 "
            "right_arm_angle=12 joint_overrides=cleared"
        )
        avatar.Label = "Layered Outfit Mannequin"
        avatar.ViewObject.Visibility = True

        shoulder_left = _landmark_world(avatar, "shoulder_left")
        shoulder_right = _landmark_world(avatar, "shoulder_right")
        hip = _landmark_world(avatar, "hip")
        _log("mannequin-landmarks-resolved")
        center_x = 0.5 * (float(shoulder_left.x) + float(shoulder_right.x))
        shoulder_width = abs(float(shoulder_right.x) - float(shoulder_left.x))
        if shoulder_width <= 100.0:
            raise RuntimeError("mannequin shoulder landmarks do not define a usable torso width")

        from freecad_cloth.simulation.DrapeTarget import collision_surface

        body_surface = collision_surface(avatar, 1.0, 5.0)
        _log("mannequin-collision-surface-built")
        hip_z = float(hip.z)
        shoulder_z = 0.5 * (float(shoulder_left.z) + float(shoulder_right.z))
        torso_x_limit = 0.60 * shoulder_width
        skirt_bottom_z = hip_z - 520.0
        body_depth_samples = [
            vertex
            for vertex in body_surface.vertices
            if skirt_bottom_z - 30.0 <= float(vertex[2]) <= shoulder_z + 30.0
            and abs(float(vertex[0]) - center_x) <= 0.70 * shoulder_width
        ]
        # The torso-bounded cross-section excludes hands and other appendages that
        # can pass through hip height in the posed mannequin mesh. Derive every
        # skirt/waistband ring dimension from this same local anatomical section.
        hip_slice = [
            vertex
            for vertex in body_surface.vertices
            if hip_z - 60.0 <= float(vertex[2]) <= hip_z + 60.0
            and abs(float(vertex[0]) - center_x) <= torso_x_limit
        ]
        if len(body_depth_samples) < 100 or len(hip_slice) < 50:
            raise RuntimeError(
                "authoritative mannequin surface has insufficient garment-height or hip samples"
            )
        hip_center_y = 0.5 * (
            min(float(vertex[1]) for vertex in hip_slice)
            + max(float(vertex[1]) for vertex in hip_slice)
        )
        # Waist dimensions must come from the hip slice itself. Using half
        # the shoulder width here turns the waistband into a broad rectangular
        # cage and places its side supports far outside the actual waist.
        radius_x = max(
            150.0,
            max(abs(float(vertex[0]) - center_x) for vertex in hip_slice) + 16.0,
        )
        hip_min_y = min(float(vertex[1]) for vertex in hip_slice)
        hip_max_y = max(float(vertex[1]) for vertex in hip_slice)
        waist_half_depth = 0.5 * (hip_max_y - hip_min_y)
        radius_y = max(
            100.0,
            waist_half_depth + MINIMUM_WAISTBAND_BODY_STANDOFF_MM,
        )
        center_y = hip_center_y
        skirt_top_z = hip_z - 40.0
        waistband_bottom_z = skirt_top_z
        waistband_top_z = waistband_bottom_z + WAISTBAND_HEIGHT_MM

        # The shirt is a tucked outer layer: its hem terminates at the top of
        # the waistband, above the A-line skirt body. This prevents the lower
        # shirt panel from crossing the skirt as it flares toward its hem.
        # Its lower front/back planes are derived from the waistband envelope,
        # while the upper planes still follow measured torso depth.
        shirt_bottom_z = waistband_top_z
        shirt_support_target_z = shoulder_z - SHIRT_SUPPORT_TARGET_BELOW_SHOULDER_MM
        shirt_support_torso_front_y, shirt_support_torso_back_y, shirt_support_sample_count = (
            sample_local_torso_depth(
                body_surface.vertices,
                center_x_mm=center_x,
                center_z_mm=shirt_support_target_z,
                half_width_mm=max(80.0, 0.30 * shoulder_width),
                half_height_mm=MAXIMUM_SHIRT_SUPPORT_HEIGHT_OFFSET_MM,
                minimum_samples=50,
            )
        )
        shirt_clearance = SHIRT_BODY_CLEARANCE_MM
        shirt_front_y = shirt_support_torso_front_y - shirt_clearance
        shirt_back_y = shirt_support_torso_back_y + shirt_clearance
        shirt_midplane_y = 0.5 * (shirt_front_y + shirt_back_y)

        waistband_surface_front_y = center_y - radius_y
        waistband_surface_back_y = center_y + radius_y
        shirt_hem_front_y, shirt_hem_back_y = outer_shell_front_back_targets(
            waistband_surface_front_y,
            waistband_surface_back_y,
            INTER_GARMENT_CLEARANCE_MM,
        )
        shirt_waistband_front_gap_mm = waistband_surface_front_y - shirt_hem_front_y
        shirt_waistband_back_gap_mm = shirt_hem_back_y - waistband_surface_back_y
        if not (
            math.isclose(
                shirt_waistband_front_gap_mm,
                INTER_GARMENT_CLEARANCE_MM,
                abs_tol=1e-6,
            )
            and math.isclose(
                shirt_waistband_back_gap_mm,
                INTER_GARMENT_CLEARANCE_MM,
                abs_tol=1e-6,
            )
        ):
            raise RuntimeError(
                "nested mannequin shells do not provide the requested inter-garment "
                "clearance: front=%.3f mm back=%.3f mm"
                % (shirt_waistband_front_gap_mm, shirt_waistband_back_gap_mm)
            )

        shirt_front_panel_base_y, shirt_front_depth_slope = panel_depth_profile_placement_y(
            shirt_hem_front_y,
            shirt_bottom_z,
            shirt_front_y,
            shirt_support_target_z,
            shirt_bottom_z,
        )
        shirt_back_panel_base_y, shirt_back_depth_slope = panel_depth_profile_placement_y(
            shirt_hem_back_y,
            shirt_bottom_z,
            shirt_back_y,
            shirt_support_target_z,
            shirt_bottom_z,
        )
        shirt_front_rotation = App.Rotation(
            App.Vector(1.0, 0.0, 0.0),
            math.degrees(math.atan2(1.0, shirt_front_depth_slope)),
        )
        shirt_back_rotation = App.Rotation(
            App.Vector(1.0, 0.0, 0.0),
            math.degrees(math.atan2(1.0, shirt_back_depth_slope)),
        )
        _log(
            "shirt-depth-profile "
            + json.dumps(
                {
                    "hip_z_mm": hip_z,
                    "skirt_top_z_mm": skirt_top_z,
                    "waistband_bottom_z_mm": waistband_bottom_z,
                    "waistband_top_z_mm": waistband_top_z,
                    "shirt_hem_z_mm": shirt_bottom_z,
                    "support_z_mm": shirt_support_target_z,
                    "hip_slice_front_y_mm": hip_min_y,
                    "hip_slice_back_y_mm": hip_max_y,
                    "support_slice_front_y_mm": shirt_support_torso_front_y,
                    "support_slice_back_y_mm": shirt_support_torso_back_y,
                    "support_slice_sample_count": shirt_support_sample_count,
                    "waistband_surface_front_y_mm": waistband_surface_front_y,
                    "waistband_surface_back_y_mm": waistband_surface_back_y,
                    "shirt_hem_front_y_mm": shirt_hem_front_y,
                    "shirt_hem_back_y_mm": shirt_hem_back_y,
                    "front_panel_base_y_mm": shirt_front_panel_base_y,
                    "back_panel_base_y_mm": shirt_back_panel_base_y,
                    "front_depth_slope_mm_per_mm": shirt_front_depth_slope,
                    "back_depth_slope_mm_per_mm": shirt_back_depth_slope,
                    "front_support_target_y_mm": shirt_front_y,
                    "back_support_target_y_mm": shirt_back_y,
                    "waistband_center_y_mm": center_y,
                    "waistband_radius_y_mm": radius_y,
                    "front_layer_gap_mm": shirt_waistband_front_gap_mm,
                    "back_layer_gap_mm": shirt_waistband_back_gap_mm,
                },
                sort_keys=True,
            )
        )
        _log(
            "shirt-waistband-layer-alignment "
            + json.dumps(
                {
                    "hip_slice_center_y_mm": hip_center_y,
                    "shirt_support_midplane_y_mm": shirt_midplane_y,
                    "shirt_hem_midplane_y_mm": 0.5 * (shirt_hem_front_y + shirt_hem_back_y),
                    "waistband_center_y_mm": center_y,
                    "shirt_hem_z_mm": shirt_bottom_z,
                    "waistband_top_z_mm": waistband_top_z,
                    "waistband_radius_y_mm": radius_y,
                    "front_gap_mm": shirt_waistband_front_gap_mm,
                    "back_gap_mm": shirt_waistband_back_gap_mm,
                    "minimum_body_standoff_mm": MINIMUM_WAISTBAND_BODY_STANDOFF_MM,
                    "requested_inter_garment_clearance_mm": INTER_GARMENT_CLEARANCE_MM,
                },
                sort_keys=True,
            )
        )

        hip_x_extreme = max(
            hip_slice,
            key=lambda vertex: abs(float(vertex[0]) - center_x),
        )
        hip_y_minimum = min(hip_slice, key=lambda vertex: float(vertex[1]))
        hip_y_maximum = max(hip_slice, key=lambda vertex: float(vertex[1]))
        placement_base = avatar.Placement.Base
        placement_rotation = avatar.Placement.Rotation.Q
        _log(
            "layered-outfit-source-geometry "
            + json.dumps(
                {
                    "landmarks_world_mm": {
                        "shoulder_left": [
                            float(shoulder_left.x),
                            float(shoulder_left.y),
                            float(shoulder_left.z),
                        ],
                        "shoulder_right": [
                            float(shoulder_right.x),
                            float(shoulder_right.y),
                            float(shoulder_right.z),
                        ],
                        "hip": [float(hip.x), float(hip.y), float(hip.z)],
                    },
                    "avatar_placement_base_mm": [
                        float(placement_base.x),
                        float(placement_base.y),
                        float(placement_base.z),
                    ],
                    "avatar_placement_rotation_xyzw": [
                        float(value) for value in placement_rotation
                    ],
                    "collision_surface_bounds_mm": [
                        [
                            min(float(vertex[axis]) for vertex in body_surface.vertices),
                            max(float(vertex[axis]) for vertex in body_surface.vertices),
                        ]
                        for axis in range(3)
                    ],
                    "body_depth_sample_bounds_mm": [
                        [
                            min(float(vertex[axis]) for vertex in body_depth_samples),
                            max(float(vertex[axis]) for vertex in body_depth_samples),
                        ]
                        for axis in range(3)
                    ],
                    "hip_slice_count": len(hip_slice),
                    "hip_slice_gate_x_mm": torso_x_limit,
                    "hip_slice_bounds_mm": [
                        [
                            min(float(vertex[axis]) for vertex in hip_slice),
                            max(float(vertex[axis]) for vertex in hip_slice),
                        ]
                        for axis in range(3)
                    ],
                    "hip_slice_max_abs_x_point_mm": [float(value) for value in hip_x_extreme],
                    "hip_slice_y_min_point_mm": [float(value) for value in hip_y_minimum],
                    "hip_slice_y_max_point_mm": [float(value) for value in hip_y_maximum],
                    "shirt_support_z_mm": shirt_support_target_z,
                    "shirt_support_depth_y_mm": [
                        shirt_support_torso_front_y,
                        shirt_support_torso_back_y,
                    ],
                    "shirt_support_depth_sample_count": shirt_support_sample_count,
                    "skirt_radii_mm": [radius_x, radius_y],
                    "hip_slice_center_y_mm": hip_center_y,
                    "skirt_center_y_mm": center_y,
                    "shoulder_width_mm": shoulder_width,
                    "hip_z_mm": hip_z,
                    "shoulder_z_mm": shoulder_z,
                },
                sort_keys=True,
            )
        )

        rotation_front = App.Rotation(App.Vector(1.0, 0.0, 0.0), 90.0)
        rotation_right = App.Rotation(App.Vector(0.0, 0.0, 1.0), 90.0).multiply(rotation_front)
        rotation_back = App.Rotation(App.Vector(0.0, 0.0, 1.0), 180.0).multiply(rotation_front)
        rotation_left = App.Rotation(App.Vector(0.0, 0.0, 1.0), 270.0).multiply(rotation_front)
        rotations = (
            rotation_front,
            rotation_right,
            rotation_back,
            rotation_left,
        )

        skirt_bottom_z = hip_z - 520.0
        skirt_height = skirt_top_z - skirt_bottom_z
        skirt = _make_ring(
            doc,
            "Skirt",
            radius_x,
            radius_y,
            skirt_bottom_z,
            skirt_height,
            *rotations,
            center_x,
            center_y,
            hem_flare_mm=SKIRT_HEM_FLARE_MM,
        )
        skirt_seams = _sew_ring(doc, "Skirt", skirt)

        waistband_bottom_z = skirt_top_z
        waistband_height = WAISTBAND_HEIGHT_MM
        waistband = _make_ring(
            doc,
            "Waistband",
            radius_x,
            radius_y,
            waistband_bottom_z,
            waistband_height,
            *rotations,
            center_x,
            center_y,
        )
        waistband_seams = _sew_ring(doc, "Waistband", waistband)
        waistband_join_seams = [
            _add_seam(
                doc,
                skirt[side],
                SEAM_TOP_EDGE,
                waistband[side],
                SEAM_BOTTOM_EDGE,
                "Skirt-Waistband-" + side,
                reversed_b=True,
                stitch_group="SkirtAssembly",
                kind="plain",
            )
            for side in ("front", "right", "back", "left")
        ]

        # Use the same shaped front/back torso patterns as the canonical tunic
        # audit instead of a four-sided rectangular tube. The open neckline and
        # armholes are retained as authored Sketcher arcs and semantic edges.
        shirt_panel_width = max(420.0, shoulder_width + 40.0)
        shirt_hem_width = max(480.0, shirt_panel_width + 10.0)
        shirt_garment_height = (shoulder_z - shirt_bottom_z + 20.0) / 0.94
        if not math.isfinite(shirt_garment_height) or shirt_garment_height <= 0.0:
            raise RuntimeError("shirt hem leaves no positive height for the upper-torso pattern")
        shirt_front = _make_tunic_piece(
            doc,
            "Shirt-Front",
            App.Placement(
                App.Vector(
                    center_x - shirt_hem_width / 2.0,
                    shirt_front_panel_base_y,
                    shirt_bottom_z,
                ),
                shirt_front_rotation,
            ),
            shirt_panel_width,
            shirt_garment_height,
            shirt_hem_width,
        )
        shirt_back = _make_tunic_piece(
            doc,
            "Shirt-Back",
            App.Placement(
                App.Vector(
                    center_x - shirt_hem_width / 2.0,
                    shirt_back_panel_base_y,
                    shirt_bottom_z,
                ),
                shirt_back_rotation,
            ),
            shirt_panel_width,
            shirt_garment_height,
            shirt_hem_width,
        )
        shirt = {"front": shirt_front, "back": shirt_back}
        underarm_records = []
        for panel_side, piece in sorted(shirt.items()):
            for arm_side, geometry_index, endpoint in (
                ("right", 2, "FirstParameter"),
                ("left", 6, "LastParameter"),
            ):
                try:
                    curve = piece.Sketch.Geometry[geometry_index]
                    raw_parameter = getattr(curve, endpoint)
                    parameter = float(raw_parameter() if callable(raw_parameter) else raw_parameter)
                    evaluator = getattr(curve, "valueAt", None)
                    if not callable(evaluator):
                        evaluator = getattr(curve, "value", None)
                    if not callable(evaluator):
                        raise AttributeError("native armhole curve has no valueAt/value evaluator")
                    local_point = evaluator(parameter)
                    world_point = piece.Placement.multVec(local_point)
                    world = (
                        float(world_point.x),
                        float(world_point.y),
                        float(world_point.z),
                    )
                    nearest = min(
                        body_surface.vertices,
                        key=lambda vertex: math.dist(
                            world,
                            tuple(float(value) for value in vertex),
                        ),
                    )
                    nearest_point = tuple(float(value) for value in nearest)
                    underarm_records.append(
                        {
                            "panel": panel_side,
                            "arm_side": arm_side,
                            "world_mm": world,
                            "nearest_mannequin_point_mm": nearest_point,
                            "nearest_surface_distance_mm": math.dist(world, nearest_point),
                            "drop_below_shoulder_mm": shoulder_z - world[2],
                        }
                    )
                except (AttributeError, IndexError, TypeError, ValueError, RuntimeError) as exc:
                    underarm_records.append(
                        {
                            "panel": panel_side,
                            "arm_side": arm_side,
                            "diagnostic_error": str(exc),
                        }
                    )
        _log("shirt-armhole-world-diagnostics=" + json.dumps(underarm_records, sort_keys=True))
        if len(underarm_records) != 4 or any(
            "diagnostic_error" in record for record in underarm_records
        ):
            raise RuntimeError(
                "all four native shirt armhole endpoints must resolve in world space"
            )
        shirt_seams = [
            _add_seam(
                doc,
                shirt_front,
                1,
                shirt_back,
                1,
                "Shirt-Right-Side",
                reversed_b=False,
                stitch_group="shirt",
            ),
            _add_seam(
                doc,
                shirt_front,
                3,
                shirt_back,
                3,
                "Shirt-Right-Shoulder",
                reversed_b=False,
                stitch_group="shirt",
            ),
            _add_seam(
                doc,
                shirt_front,
                5,
                shirt_back,
                5,
                "Shirt-Left-Shoulder",
                reversed_b=False,
                stitch_group="shirt",
            ),
            _add_seam(
                doc,
                shirt_front,
                7,
                shirt_back,
                7,
                "Shirt-Left-Side",
                reversed_b=False,
                stitch_group="shirt",
            ),
        ]
        _log(
            "shaped-shirt-pattern panel_width_mm=%.3f hem_width_mm=%.3f "
            "garment_height_mm=%.3f front_y_mm=%.3f back_y_mm=%.3f "
            "clearance_mm=%.3f torso_depth_samples=%d open_armholes=2"
            % (
                shirt_panel_width,
                shirt_hem_width,
                shirt_garment_height,
                shirt_front_y,
                shirt_back_y,
                shirt_clearance,
                shirt_support_sample_count,
            )
        )
        doc.recompute()

        from freecad_cloth.simulation.DrapeTarget import create_drape_target
        from freecad_cloth.simulation.SimulationObjects import create_simulation_scene

        target = create_drape_target(doc, avatar, "Mannequin", 1.0, 5.0)
        scene = create_simulation_scene(doc, build=False)
        scene.DrapeTarget = target
        ensure_quality_properties(scene)
        scene.Proxy = QualitySimulationProxy()

        pieces = (
            [shirt[side] for side in ("front", "back")]
            + [skirt[side] for side in ("front", "right", "back", "left")]
            + [waistband[side] for side in ("front", "right", "back", "left")]
        )
        expected_ids = {str(piece.PieceId) for piece in pieces}
        if len(pieces) != MINIMUM_PIECES or len(expected_ids) != MINIMUM_PIECES:
            raise RuntimeError("outfit fixture must contain ten distinct native PatternPieces")
        scene.ClothPieces = pieces
        scene.GarmentGroups = (
            ["shirt|" + str(shirt[side].PieceId) for side in ("front", "back")]
            + ["skirt|" + str(skirt[side].PieceId) for side in ("front", "right", "back", "left")]
            + [
                "skirt|" + str(waistband[side].PieceId)
                for side in ("front", "right", "back", "left")
            ]
        )
        garment_group_by_piece = {
            entry.split("|", 1)[1]: entry.split("|", 1)[0] for entry in scene.GarmentGroups
        }
        scene.InterClothClearance = INTER_GARMENT_CLEARANCE_MM
        scene.GarmentBodyClearanceByGroup = [
            "shirt|%.1f" % SHIRT_BODY_CLEARANCE_MM,
            "skirt|%.1f" % SKIRT_BODY_CLEARANCE_MM,
        ]
        scene.QualityPreset = "Fast"
        scene.ParticleDistance = 24.0
        # The 260-439 mm skirt/waistband joins need dense correspondence. The
        # sampler selects existing boundary particles, so 32 requests the full
        # available edge resolution rather than the previous eight-pair cap.
        scene.StitchSamples = SKIRT_WAISTBAND_STITCH_SAMPLES
        # Ten interlocked pattern panels need more than the six-iteration
        # smoke setting to keep authored XPBD seam joins within the 12 mm
        # acceptance bound under gravity; keep timestep and physical limits fixed.
        scene.SolverIterations = 12
        scene.SolverSubsteps = 1
        scene.TimeStep = 1.0 / 120.0
        scene.StartHeight = 0.0
        scene.PinMode = "None"
        scene.PinSelection = []
        scene.GravityX = 0.0
        scene.GravityY = 0.0
        scene.GravityZ = -9810.0
        scene.FabricFriction = 0.55
        scene.FabricTransparency = 0

        for obj in doc.Objects:
            if getattr(obj, "PatternType", "") == "PatternPiece":
                obj.ViewObject.Visibility = False
                obj.Sketch.ViewObject.Visibility = False
        doc.recompute()
        _events()
        _log(
            "garment-body-clearance-by-group="
            + json.dumps(
                {
                    "shirt": SHIRT_BODY_CLEARANCE_MM,
                    "skirt": SKIRT_BODY_CLEARANCE_MM,
                    "requested_layer_gap_mm": INTER_GARMENT_CLEARANCE_MM,
                },
                sort_keys=True,
            )
        )
        _log(
            "pattern-pieces=%d seams=%d"
            % (len(pieces), len(shirt_seams + skirt_seams + waistband_seams + waistband_join_seams))
        )
        if not bool(scene.FiniteState) or int(scene.ParticleCount) <= 0:
            raise RuntimeError("initial ten-panel solver build did not produce finite particles")

        base = scene.Proxy._base_or_restore()
        backend = base.backend
        if set(getattr(base, "panel_piece_names", {}).values()) != {
            str(piece.Name) for piece in pieces
        }:
            raise RuntimeError(
                "the solver output lost one or more persistent PatternPiece identities"
            )
        if len(base.seam_stitch_pairs) != MINIMUM_SEAMS:
            raise RuntimeError(
                "expected sixteen exact solver seam groups, got %d" % len(base.seam_stitch_pairs)
            )
        if set(base.seam_stitch_pairs) != {
            str(seam.SeamId)
            for seam in (shirt_seams + skirt_seams + waistband_seams + waistband_join_seams)
        }:
            raise RuntimeError("solver stitch provenance does not match the authored sixteen seams")
        expected_skirt_waistband_seams = {str(seam.SeamId) for seam in waistband_join_seams}
        skirt_waistband_stitch_pair_counts = {
            seam_id: len(base.seam_stitch_pairs[seam_id])
            for seam_id in sorted(expected_skirt_waistband_seams)
        }
        if set(skirt_waistband_stitch_pair_counts) != {
            "Skirt-Waistband-front",
            "Skirt-Waistband-right",
            "Skirt-Waistband-back",
            "Skirt-Waistband-left",
        }:
            raise RuntimeError("the skirt/waistband interface must retain all four semantic joins")
        under_sampled = {
            seam_id: count
            for seam_id, count in skirt_waistband_stitch_pair_counts.items()
            if count < MINIMUM_SKIRT_WAISTBAND_STITCH_PAIRS
        }
        if under_sampled:
            raise RuntimeError(
                "skirt-to-waistband seams require at least %d stitch pairs each; got %s"
                % (
                    MINIMUM_SKIRT_WAISTBAND_STITCH_PAIRS,
                    json.dumps(under_sampled, sort_keys=True),
                )
            )
        _log(
            "skirt-waistband-stitch-pair-counts="
            + json.dumps(skirt_waistband_stitch_pair_counts, sort_keys=True)
        )
        # Two upper-torso centerline stabilizers suspend the front and back panels
        # above the waist. Keeping the anchors on actual PatternIR particles lets
        # the shoulder/side seams settle without allowing the shirt to slide down.
        import numpy as np

        initial_positions = np.asarray(backend.positions(), dtype=np.float64)
        shirt_piece_names = {str(piece.Name) for piece in shirt.values()}
        skirt_piece_names = {str(piece.Name) for piece in skirt.values()}
        waistband_piece_names = {str(piece.Name): side for side, piece in waistband.items()}
        shirt_particle_indices = tuple(
            sorted(
                {
                    int(index)
                    for panel_name, piece_name in base.panel_piece_names.items()
                    if piece_name in shirt_piece_names
                    for index in base.panel_indices.get(panel_name, ())
                }
            )
        )
        if not shirt_particle_indices:
            raise RuntimeError("shirt panels have no solver particles for drape-fit diagnostics")
        panel_name_by_piece = {
            str(piece_name): str(panel_name)
            for panel_name, piece_name in base.panel_piece_names.items()
        }
        shirt_support_chains: dict[str, tuple[int, ...]] = {}
        shirt_support_targets_by_chain: dict[str, tuple[float, float, float]] = {}
        shirt_support_ideal_targets_by_chain: dict[str, tuple[float, float, float]] = {}
        shirt_support_centerline_offsets: dict[str, float] = {}
        shirt_support_height_offsets: dict[str, float] = {}
        shirt_support_design_target_deviations: dict[str, float] = {}
        for side in ("front", "back"):
            panel_name = panel_name_by_piece.get(str(shirt[side].Name))
            if panel_name is None:
                raise RuntimeError("shirt %s solver panel identity is missing" % side)
            panel_particles = tuple(int(index) for index in base.panel_indices.get(panel_name, ()))
            chain = tuple(
                index
                for index in panel_particles
                if abs(float(initial_positions[index][0]) - float(center_x))
                <= MAXIMUM_SHIRT_SUPPORT_CENTERLINE_OFFSET_MM
                and abs(float(initial_positions[index][2]) - shirt_support_target_z)
                <= MAXIMUM_SHIRT_SUPPORT_HEIGHT_OFFSET_MM
            )
            if not chain:
                raise RuntimeError(
                    "shirt %s has no PatternIR mesh vertices in the torso-centerline support zone"
                    % side
                )
            support_name = "shirt-%s-torso-centerline" % side
            shirt_support_chains[support_name] = chain
            target_y = shirt_front_y if side == "front" else shirt_back_y
            ideal_target = (
                float(center_x),
                float(target_y),
                float(shirt_support_target_z),
            )
            shirt_support_ideal_targets_by_chain[support_name] = ideal_target
            shirt_support_targets_by_chain[support_name] = ideal_target

        from freecad_cloth.simulation.PatternSimulationAdapter import resolve_simulation_pattern

        resolved_pattern = resolve_simulation_pattern(doc, tuple(pieces)).pattern
        resolved_seams_by_id = {str(seam.id): seam for seam in resolved_pattern.seams}
        shirt_shoulder_support_chains: dict[str, tuple[int, ...]] = {}
        shirt_shoulder_support_targets_by_chain: dict[str, tuple[float, float, float]] = {}
        shirt_shoulder_support_roles_by_chain: dict[str, str] = {}
        shirt_shoulder_support_target_z = shoulder_z + SHIRT_SHOULDER_SUPPORT_ABOVE_SHOULDER_MM
        for panel_side in ("front", "back"):
            panel_name = panel_name_by_piece.get(str(shirt[panel_side].Name))
            if panel_name is None:
                raise RuntimeError(
                    "shirt %s shoulder support solver panel identity is missing" % panel_side
                )
            panel_particle_set = {int(index) for index in base.panel_indices.get(panel_name, ())}
            target_y_at_support = shirt_front_y if panel_side == "front" else shirt_back_y
            depth_slope = (
                shirt_front_depth_slope if panel_side == "front" else shirt_back_depth_slope
            )
            target_y = target_y_at_support + depth_slope * (
                shirt_shoulder_support_target_z - shirt_support_target_z
            )
            shoulder_support_x_ratio = (
                FRONT_SHOULDER_ROOT_SUPPORT_X_RATIO
                if panel_side == "front"
                else BACK_SHOULDER_SUPPORT_X_RATIO
            )
            shoulder_support_role = (
                "front-shoulder-root-stabilizer"
                if panel_side == "front"
                else SHIRT_SHOULDER_SUPPORT_ANCHOR_ROLE
            )
            shoulder_seam_by_side = {
                "left": "Shirt-Left-Shoulder",
                "right": "Shirt-Right-Shoulder",
            }
            for shoulder_side, direction in (("left", -1.0), ("right", 1.0)):
                target_x = float(center_x) + direction * shoulder_support_x_ratio * float(
                    shoulder_width
                )
                support_name = "shirt-%s-%s-shoulder" % (panel_side, shoulder_side)
                seam_id = shoulder_seam_by_side[shoulder_side]
                seam = resolved_seams_by_id.get(seam_id)
                if seam is None:
                    raise RuntimeError(
                        "semantic shoulder seam is missing from PatternIR: " + seam_id
                    )
                piece_id = str(shirt[panel_side].PieceId)
                if seam.piece_a == piece_id:
                    edge_id = str(seam.edge_a)
                elif seam.piece_b == piece_id:
                    edge_id = str(seam.edge_b)
                else:
                    raise RuntimeError(
                        "semantic shoulder seam %s does not reference shirt piece %s"
                        % (seam_id, piece_id)
                    )
                piece_ir = resolved_pattern.piece(piece_id)
                boundary_indices = tuple(
                    index
                    for index, boundary in enumerate(piece_ir.boundaries)
                    if str(boundary.id) == edge_id
                )
                if len(boundary_indices) != 1:
                    raise RuntimeError(
                        "semantic shoulder edge %s must resolve exactly once in PatternIR" % edge_id
                    )
                boundary_chains = base.panel_boundary_edges.get(panel_name, ())
                boundary_index = boundary_indices[0]
                if len(boundary_chains) <= boundary_index:
                    raise RuntimeError(
                        "solver panel %s is missing PatternIR boundary %s" % (panel_name, edge_id)
                    )
                shoulder_boundary_chain = tuple(
                    int(index) for index in boundary_chains[boundary_index]
                )
                seam_pairs = base.seam_stitch_pairs.get(seam_id, ())
                sampled_seam_particles = {
                    int(particle)
                    for pair in seam_pairs
                    for particle in pair
                    if int(particle) in panel_particle_set
                }
                if (
                    len(shoulder_boundary_chain) < 2
                    or not sampled_seam_particles
                    or not sampled_seam_particles.issubset(set(shoulder_boundary_chain))
                ):
                    raise RuntimeError(
                        "semantic shoulder seam %s does not map to its complete PatternIR boundary"
                        % seam_id
                    )
                shoulder_target_position = (
                    target_x,
                    float(target_y),
                    float(shirt_shoulder_support_target_z),
                )
                shirt_shoulder_support_chains[support_name] = shoulder_boundary_chain
                shirt_shoulder_support_targets_by_chain[support_name] = shoulder_target_position
                shirt_shoulder_support_roles_by_chain[support_name] = shoulder_support_role

        shirt_hem_support_chains: dict[str, tuple[int, ...]] = {}
        for side in ("front", "back"):
            panel_name = panel_name_by_piece.get(str(shirt[side].Name))
            if panel_name is None:
                raise RuntimeError("shirt %s hem solver panel identity is missing" % side)
            boundary_chains = base.panel_boundary_edges.get(panel_name, ())
            if len(boundary_chains) <= SEAM_BOTTOM_EDGE:
                raise RuntimeError("shirt panel has no semantic hem boundary: " + panel_name)
            chain = tuple(int(index) for index in boundary_chains[SEAM_BOTTOM_EDGE])
            if len(chain) < 3:
                raise RuntimeError("shirt hem boundary has too few solver particles: " + panel_name)
            shirt_hem_support_chains["shirt-%s-hem" % side] = chain
        shirt_hem_boundary_indices = tuple(
            sorted({index for chain in shirt_hem_support_chains.values() for index in chain})
        )
        if len(shirt_hem_boundary_indices) < 6:
            raise RuntimeError("authored shirt hem boundaries have too few unique particles")

        waistband_top_chains: dict[str, tuple[int, ...]] = {}
        waistband_targets_by_chain: dict[str, tuple[float, float, float]] = {}
        waistband_top_z = waistband_bottom_z + waistband_height
        target_by_side = {
            "front": (center_x, center_y - radius_y, waistband_top_z),
            "right": (center_x + radius_x, center_y, waistband_top_z),
            "back": (center_x, center_y + radius_y, waistband_top_z),
            "left": (center_x - radius_x, center_y, waistband_top_z),
        }
        for piece_name, side in waistband_piece_names.items():
            panel_name = panel_name_by_piece.get(piece_name)
            if panel_name is None:
                raise RuntimeError("waistband solver panel identity is missing: " + piece_name)
            boundary_chains = base.panel_boundary_edges.get(panel_name, ())
            if len(boundary_chains) <= SEAM_TOP_EDGE:
                raise RuntimeError("waistband panel has no semantic top boundary: " + panel_name)
            chain = tuple(int(index) for index in boundary_chains[SEAM_TOP_EDGE])
            if not chain:
                raise RuntimeError("waistband top boundary has no solver particles: " + panel_name)
            waistband_top_chains[panel_name] = chain
            waistband_targets_by_chain[panel_name] = target_by_side[side]
        if len(waistband_top_chains) != 4:
            raise RuntimeError("exactly four waistband top boundaries are required")

        from freecad_cloth.simulation.DrapeVisualSanity import points_inside_closed_mesh

        collision_surface = base.collision_surface
        candidate_indices = tuple(
            dict.fromkeys(
                index
                for chains in (
                    shirt_support_chains,
                    shirt_shoulder_support_chains,
                    shirt_hem_support_chains,
                    waistband_top_chains,
                )
                for chain in chains.values()
                for index in chain
            )
        )
        candidate_points = tuple(
            tuple(float(value) for value in initial_positions[index]) for index in candidate_indices
        )
        candidate_inside = points_inside_closed_mesh(
            candidate_points,
            collision_surface.vertices,
            collision_surface.triangles,
            prefer_trimesh=False,
        )
        exterior_by_particle = {
            index: not bool(is_inside)
            for index, is_inside in zip(candidate_indices, candidate_inside, strict=True)
        }
        projector = getattr(backend, "_collision_projector", None)
        if projector is None:
            raise RuntimeError(
                "garment support selection requires the active body collision projector"
            )
        clearance_by_particle: dict[int, float] = {}
        for index in candidate_indices:
            nearest_point, _normal = projector._nearest_surface_point(initial_positions[index])
            clearance_by_particle[index] = float(
                np.linalg.norm(initial_positions[index] - nearest_point)
            )
        # Hem supports are fixed solver anchors. They must satisfy the shirt
        # group's full body standoff, not merely the fixture-wide minimum.
        hem_clearance_by_particle = {
            index: (
                clearance
                if exterior_by_particle.get(index) is True
                and SHIRT_BODY_CLEARANCE_MM <= clearance <= MAXIMUM_SHIRT_SUPPORT_STANDOFF_MM
                else 0.0
            )
            for index, clearance in clearance_by_particle.items()
        }
        shoulder_candidate_diagnostics = {}
        for support_name, chain in shirt_shoulder_support_chains.items():
            support_target = shirt_shoulder_support_targets_by_chain[support_name]
            records = [
                {
                    "particle_index": int(index),
                    "position_mm": [float(value) for value in initial_positions[index]],
                    "exterior": exterior_by_particle.get(index) is True,
                    "clearance_mm": float(clearance_by_particle[index]),
                    "target_deviation_mm": math.dist(
                        tuple(float(value) for value in initial_positions[index]),
                        support_target,
                    ),
                }
                for index in chain
            ]
            records.sort(
                key=lambda record: (record["target_deviation_mm"], record["particle_index"])
            )
            shoulder_candidate_diagnostics[support_name] = {
                "anchor_role": shirt_shoulder_support_roles_by_chain[support_name],
                "target_mm": [float(value) for value in support_target],
                "boundary_particle_count": len(chain),
                "eligible_count": sum(
                    record["exterior"]
                    and SHIRT_BODY_CLEARANCE_MM
                    <= record["clearance_mm"]
                    <= MAXIMUM_SHIRT_SUPPORT_STANDOFF_MM
                    and record["target_deviation_mm"]
                    <= MAXIMUM_SHIRT_SHOULDER_SUPPORT_TARGET_DEVIATION_MM
                    for record in records
                ),
                "nearest_candidates": records[:12],
            }
        _log(
            "shirt-shoulder-full-boundary-candidate-diagnostics="
            + json.dumps(shoulder_candidate_diagnostics, sort_keys=True)
        )
        shirt_shoulder_selected_by_panel = select_landmark_supports(
            shirt_shoulder_support_chains,
            shirt_shoulder_support_targets_by_chain,
            initial_positions,
            exterior_by_particle,
            clearance_by_particle,
            minimum_clearance_mm=SHIRT_BODY_CLEARANCE_MM,
            maximum_clearance_mm=MAXIMUM_SHIRT_SUPPORT_STANDOFF_MM,
        )
        shirt_shoulder_target_deviations = {
            support_name: math.dist(
                tuple(float(value) for value in initial_positions[index]),
                shirt_shoulder_support_targets_by_chain[support_name],
            )
            for support_name, index in shirt_shoulder_selected_by_panel.items()
        }
        excessive_shoulder_deviation = {
            support_name: deviation
            for support_name, deviation in shirt_shoulder_target_deviations.items()
            if deviation > MAXIMUM_SHIRT_SHOULDER_SUPPORT_TARGET_DEVIATION_MM
        }
        if excessive_shoulder_deviation:
            raise RuntimeError(
                "semantic shoulder supports exceed %.1f mm target deviation: %s"
                % (
                    MAXIMUM_SHIRT_SHOULDER_SUPPORT_TARGET_DEVIATION_MM,
                    json.dumps(excessive_shoulder_deviation, sort_keys=True),
                )
            )
        _log(
            "shirt-shoulder-semantic-support-target-deviation-mm="
            + json.dumps(shirt_shoulder_target_deviations, sort_keys=True)
        )
        shirt_hem_selected_by_panel = select_top_boundary_supports(
            shirt_hem_support_chains,
            exterior_by_particle,
            hem_clearance_by_particle,
            minimum_clearance_mm=SHIRT_BODY_CLEARANCE_MM,
            samples_per_chain=SHIRT_HEM_SUPPORTS_PER_PANEL,
        )
        # Filter CAD-derived panel mesh vertices by the authored torso support
        # zone and actual mannequin clearance. The selected pin remains on the
        # Sketcher-backed pattern mesh, not at an invented or airborne location.
        candidate_chains_by_support: dict[str, tuple[int, ...]] = {}
        candidate_diagnostics = {}
        for support_name, chain in shirt_support_chains.items():
            ideal_target = shirt_support_ideal_targets_by_chain[support_name]
            candidate_records = []
            eligible = []
            for index in chain:
                position = initial_positions[index]
                centerline_offset = abs(float(position[0]) - float(center_x))
                height_offset = abs(float(position[2]) - shirt_support_target_z)
                clearance = float(clearance_by_particle[index])
                is_exterior = exterior_by_particle.get(index) is True
                clearance_ok = (
                    is_exterior
                    and MINIMUM_BODY_CLEARANCE_MM <= clearance <= MAXIMUM_SHIRT_SUPPORT_STANDOFF_MM
                )
                if clearance_ok:
                    eligible.append(index)
                candidate_records.append(
                    {
                        "particle": int(index),
                        "position_mm": [float(value) for value in position],
                        "exterior": bool(is_exterior),
                        "clearance_mm": clearance,
                        "centerline_offset_mm": centerline_offset,
                        "height_offset_mm": height_offset,
                        "design_target_deviation_mm": math.dist(
                            tuple(float(value) for value in position), ideal_target
                        ),
                        "clearance_ok": bool(clearance_ok),
                        "eligible": bool(clearance_ok),
                    }
                )
            candidate_chains_by_support[support_name] = tuple(eligible)
            ordered_candidates = sorted(
                candidate_records,
                key=lambda record: (
                    record["design_target_deviation_mm"],
                    record["particle"],
                ),
            )
            candidate_diagnostics[support_name] = {
                "ideal_centerline_target_mm": list(ideal_target),
                "eligible_count": len(eligible),
                "nearest_panel_mesh_candidates": ordered_candidates[:16],
                "minimum_clearance_mm": min(
                    (record["clearance_mm"] for record in candidate_records), default=None
                ),
                "maximum_clearance_mm": max(
                    (record["clearance_mm"] for record in candidate_records), default=None
                ),
            }
        _log(
            "shirt-torso-support-candidate-diagnostics="
            + json.dumps(candidate_diagnostics, sort_keys=True)
        )
        for support_name, eligible in candidate_chains_by_support.items():
            if not eligible:
                raise RuntimeError(
                    "shirt torso panel %s has no exterior mesh vertex within the "
                    "5..45 mm mannequin-clearance range in the configured centerline/height zone"
                    % support_name
                )
        shirt_selected_by_panel = select_landmark_supports(
            candidate_chains_by_support,
            shirt_support_ideal_targets_by_chain,
            initial_positions,
            exterior_by_particle,
            clearance_by_particle,
            minimum_clearance_mm=MINIMUM_BODY_CLEARANCE_MM,
            maximum_clearance_mm=MAXIMUM_SHIRT_SUPPORT_STANDOFF_MM,
        )
        for support_name, index in shirt_selected_by_panel.items():
            position = tuple(float(value) for value in initial_positions[index])
            ideal_target = shirt_support_ideal_targets_by_chain[support_name]
            shirt_support_targets_by_chain[support_name] = position
            shirt_support_centerline_offsets[support_name] = abs(position[0] - float(center_x))
            shirt_support_height_offsets[support_name] = abs(position[2] - shirt_support_target_z)
            shirt_support_design_target_deviations[support_name] = math.dist(
                position,
                ideal_target,
            )

        waistband_selected_by_panel = select_landmark_supports(
            waistband_top_chains,
            waistband_targets_by_chain,
            initial_positions,
            exterior_by_particle,
            clearance_by_particle,
            minimum_clearance_mm=MINIMUM_BODY_CLEARANCE_MM,
            maximum_clearance_mm=MAXIMUM_WAISTBAND_SUPPORT_STANDOFF_MM,
        )
        shirt_support_pin_indices = set(shirt_selected_by_panel.values())
        shirt_shoulder_support_pin_indices = set(shirt_shoulder_selected_by_panel.values())
        shirt_hem_support_pin_indices = {
            int(index) for chain in shirt_hem_selected_by_panel.values() for index in chain
        }
        waistband_support_pin_indices = set(waistband_selected_by_panel.values())
        if len(shirt_support_pin_indices) != 2:
            raise RuntimeError(
                "expected two unique shirt torso-centerline stabilizers, got %d"
                % len(shirt_support_pin_indices)
            )
        if len(shirt_shoulder_support_pin_indices) != 4:
            raise RuntimeError(
                "expected four front/back shoulder-side shirt supports, got %d"
                % len(shirt_shoulder_support_pin_indices)
            )
        if len(shirt_hem_support_pin_indices) != 2 * SHIRT_HEM_SUPPORTS_PER_PANEL:
            raise RuntimeError(
                "expected ten distributed shirt hem supports, got %d"
                % len(shirt_hem_support_pin_indices)
            )
        if len(waistband_support_pin_indices) != 4:
            raise RuntimeError(
                "expected four unique anatomical waistband support particles, got %d"
                % len(waistband_support_pin_indices)
            )
        if (
            shirt_support_pin_indices.intersection(shirt_shoulder_support_pin_indices)
            or shirt_support_pin_indices.intersection(shirt_hem_support_pin_indices)
            or shirt_shoulder_support_pin_indices.intersection(shirt_hem_support_pin_indices)
            or shirt_support_pin_indices.intersection(waistband_support_pin_indices)
            or shirt_shoulder_support_pin_indices.intersection(waistband_support_pin_indices)
            or shirt_hem_support_pin_indices.intersection(waistband_support_pin_indices)
        ):
            raise RuntimeError(
                "shirt torso, shoulder, hem and waistband supports cannot reuse native particles"
            )
        shirt_all_support_pin_indices = (
            shirt_support_pin_indices
            | shirt_shoulder_support_pin_indices
            | shirt_hem_support_pin_indices
        )
        support_pin_indices = shirt_all_support_pin_indices | waistband_support_pin_indices
        shirt_support_records = [
            {
                "panel_id": panel_name,
                "anchor_role": SHIRT_SUPPORT_ANCHOR_ROLE,
                "particle_index": int(index),
                "target_mm": [float(value) for value in shirt_support_targets_by_chain[panel_name]],
                "position_mm": [float(value) for value in initial_positions[index]],
                "centerline_x_mm": float(center_x),
                "centerline_offset_mm": shirt_support_centerline_offsets[panel_name],
                "target_height_z_mm": float(shirt_support_target_z),
                "height_offset_mm": shirt_support_height_offsets[panel_name],
                "design_target_mm": [
                    float(value) for value in shirt_support_ideal_targets_by_chain[panel_name]
                ],
                "design_target_deviation_mm": shirt_support_design_target_deviations[panel_name],
                "target_deviation_mm": math.dist(
                    tuple(float(value) for value in initial_positions[index]),
                    shirt_support_targets_by_chain[panel_name],
                ),
                "clearance_mm": float(clearance_by_particle[index]),
            }
            for panel_name, index in sorted(shirt_selected_by_panel.items())
        ]
        shirt_shoulder_support_records = [
            {
                "panel_id": panel_name,
                "anchor_role": shirt_shoulder_support_roles_by_chain[panel_name],
                "support_id": panel_name,
                "particle_index": int(index),
                "target_mm": [
                    float(value) for value in shirt_shoulder_support_targets_by_chain[panel_name]
                ],
                "position_mm": [float(value) for value in initial_positions[index]],
                "target_deviation_mm": math.dist(
                    tuple(float(value) for value in initial_positions[index]),
                    shirt_shoulder_support_targets_by_chain[panel_name],
                ),
                "clearance_mm": float(clearance_by_particle[index]),
            }
            for panel_name, index in sorted(shirt_shoulder_selected_by_panel.items())
        ]
        shirt_hem_support_records = [
            {
                "panel_id": panel_name,
                "anchor_role": SHIRT_HEM_SUPPORT_ANCHOR_ROLE,
                "support_id": "%s-%d" % (panel_name, ordinal + 1),
                "particle_index": int(index),
                "target_mm": [float(value) for value in initial_positions[index]],
                "position_mm": [float(value) for value in initial_positions[index]],
                "target_deviation_mm": 0.0,
                "clearance_mm": float(clearance_by_particle[index]),
            }
            for panel_name, indices in sorted(shirt_hem_selected_by_panel.items())
            for ordinal, index in enumerate(indices)
        ]
        waistband_support_records = [
            {
                "panel_id": panel_name,
                "particle_index": int(index),
                "target_mm": [float(value) for value in waistband_targets_by_chain[panel_name]],
                "position_mm": [float(value) for value in initial_positions[index]],
                "clearance_mm": float(clearance_by_particle[index]),
            }
            for panel_name, index in sorted(waistband_selected_by_panel.items())
        ]

        _log(
            "shirt-torso-support-selection="
            + json.dumps(
                {
                    panel_name: {
                        "target_mm": list(shirt_support_targets_by_chain[panel_name]),
                        "particle": int(index),
                        "position_mm": [float(value) for value in initial_positions[index]],
                        "nearest_surface_clearance_mm": clearance_by_particle[index],
                    }
                    for panel_name, index in sorted(shirt_selected_by_panel.items())
                },
                sort_keys=True,
            )
        )
        _log(
            "shirt-shoulder-support-selection="
            + json.dumps(
                {
                    panel_name: {
                        "target_mm": list(shirt_shoulder_support_targets_by_chain[panel_name]),
                        "particle": int(index),
                        "position_mm": [float(value) for value in initial_positions[index]],
                        "nearest_surface_clearance_mm": clearance_by_particle[index],
                    }
                    for panel_name, index in sorted(shirt_shoulder_selected_by_panel.items())
                },
                sort_keys=True,
            )
        )
        _log(
            "shirt-hem-support-selection="
            + json.dumps(
                {
                    panel_name: [
                        {
                            "particle": int(index),
                            "position_mm": [float(value) for value in initial_positions[index]],
                            "clearance_mm": float(clearance_by_particle[index]),
                        }
                        for index in indices
                    ]
                    for panel_name, indices in sorted(shirt_hem_selected_by_panel.items())
                },
                sort_keys=True,
            )
        )
        _log(
            "waistband-support-selection="
            + json.dumps(
                {
                    panel_name: {
                        "target_mm": list(waistband_targets_by_chain[panel_name]),
                        "particle": int(index),
                        "position_mm": [float(value) for value in initial_positions[index]],
                        "nearest_surface_clearance_mm": clearance_by_particle[index],
                    }
                    for panel_name, index in sorted(waistband_selected_by_panel.items())
                },
                sort_keys=True,
            )
        )
        scene.PinMode = "Explicit"
        scene.PinSelection = [str(index) for index in sorted(support_pin_indices)]
        doc.recompute()
        base = scene.Proxy._base_or_restore()
        backend = base.backend
        if backend is None:
            raise RuntimeError(
                "anatomical garment support-pin rebuild did not initialize the backend"
            )
        if set(backend._pin_indices) != support_pin_indices:
            raise RuntimeError("native PBD did not register all twenty garment supports")
        shirt_particle_indices = {
            int(index)
            for panel_name, piece_name in base.panel_piece_names.items()
            if piece_name in shirt_piece_names
            for index in base.panel_indices.get(panel_name, ())
        }
        if (
            set(backend._pin_indices).intersection(shirt_particle_indices)
            != shirt_all_support_pin_indices
        ):
            raise RuntimeError(
                "the shirt native pin set does not match its torso and hem support anchors"
            )
        initial_positions = backend.positions()
        initial_panel_positions = np.asarray(initial_positions, dtype=np.float64).copy()
        piece_by_name = {str(piece.Name): piece for piece in pieces}
        panel_motion_specs = []
        for panel_name, piece_name in sorted(base.panel_piece_names.items()):
            piece = piece_by_name.get(str(piece_name))
            if piece is None:
                raise RuntimeError(
                    "solver panel references an unknown pattern piece: " + str(piece_name)
                )
            group_id = garment_group_by_piece[str(piece.PieceId)]
            role = (
                "shirt"
                if str(piece_name) in shirt_piece_names
                else "skirt_body"
                if str(piece_name) in skirt_piece_names
                else "waistband"
            )
            particle_indices = tuple(int(value) for value in base.panel_indices.get(panel_name, ()))
            if not particle_indices:
                raise RuntimeError("garment panel has no solver particles: " + str(panel_name))
            panel_motion_specs.append(
                {
                    "panel_name": str(panel_name),
                    "piece_id": str(piece.PieceId),
                    "piece_name": str(piece_name),
                    "garment_group": group_id,
                    "role": role,
                    "particle_indices": particle_indices,
                }
            )
        if len(panel_motion_specs) != MINIMUM_PIECES:
            raise RuntimeError("per-panel motion audit must resolve all ten garment panels")
        support_pin_positions = {
            index: tuple(float(value) for value in initial_positions[index])
            for index in support_pin_indices
        }
        shirt_support_pin_positions = {
            index: support_pin_positions[index] for index in shirt_support_pin_indices
        }
        shirt_shoulder_support_pin_positions = {
            index: support_pin_positions[index] for index in shirt_shoulder_support_pin_indices
        }
        shirt_hem_support_pin_positions = {
            index: support_pin_positions[index] for index in shirt_hem_support_pin_indices
        }
        waistband_support_pin_positions = {
            index: support_pin_positions[index] for index in waistband_support_pin_indices
        }
        shirt_support_target_deviations = {
            panel_name: math.dist(
                tuple(float(value) for value in initial_positions[index]),
                shirt_support_targets_by_chain[panel_name],
            )
            for panel_name, index in shirt_selected_by_panel.items()
        }
        maximum_shirt_support_target_deviation_mm = max(
            shirt_support_target_deviations.values(),
            default=0.0,
        )
        _log(
            "shirt-torso-support-target-deviation="
            + json.dumps(
                shirt_support_target_deviations,
                sort_keys=True,
            )
        )
        if maximum_shirt_support_target_deviation_mm > MAXIMUM_SHIRT_SUPPORT_TARGET_DEVIATION_MM:
            raise RuntimeError(
                "shirt torso-centerline stabilizer deviates %.3f mm from its authored target "
                "(limit %.3f mm)"
                % (
                    maximum_shirt_support_target_deviation_mm,
                    MAXIMUM_SHIRT_SUPPORT_TARGET_DEVIATION_MM,
                )
            )
        waistband_top_z_values = [
            waistband_support_pin_positions[index][2] for index in waistband_support_pin_indices
        ]
        if max(waistband_top_z_values) - min(waistband_top_z_values) > 1e-5:
            raise RuntimeError("waistband support pins do not lie on one authored top boundary")
        if max(abs(value - waistband_top_z) for value in waistband_top_z_values) > 1e-3:
            raise RuntimeError("waistband support pins are not at the authored waist height")
        _log(
            "shirt-torso-support-pins="
            + json.dumps(
                {
                    "mode": str(scene.PinMode),
                    "count": len(shirt_support_pin_indices),
                    "particle_indices": sorted(shirt_support_pin_indices),
                    "positions_mm": {
                        str(index): list(shirt_support_pin_positions[index])
                        for index in sorted(shirt_support_pin_indices)
                    },
                },
                sort_keys=True,
            )
        )
        _log(
            "shirt-shoulder-support-pins="
            + json.dumps(
                {
                    "mode": str(scene.PinMode),
                    "count": len(shirt_shoulder_support_pin_indices),
                    "particle_indices": sorted(shirt_shoulder_support_pin_indices),
                    "positions_mm": {
                        str(index): list(shirt_shoulder_support_pin_positions[index])
                        for index in sorted(shirt_shoulder_support_pin_indices)
                    },
                },
                sort_keys=True,
            )
        )
        _log(
            "waistband-support-pins="
            + json.dumps(
                {
                    "mode": str(scene.PinMode),
                    "count": len(waistband_support_pin_indices),
                    "particle_indices": sorted(waistband_support_pin_indices),
                    "positions_mm": {
                        str(index): list(waistband_support_pin_positions[index])
                        for index in sorted(waistband_support_pin_indices)
                    },
                },
                sort_keys=True,
            )
        )
        _log(
            "seam-stitch-index-map="
            + json.dumps(
                {
                    seam_id: [[int(left), int(right)] for left, right in pairs]
                    for seam_id, pairs in sorted(base.seam_stitch_pairs.items())
                },
                sort_keys=True,
            )
        )

        seam_objects = {
            str(getattr(obj, "SeamId", "")): obj
            for obj in doc.Objects
            if str(getattr(obj, "SeamId", ""))
        }
        piece_scene_map = _piece_scene_map(pieces, base, garment_group_by_piece)
        mannequin_landmarks = _world_landmarks(avatar)
        collision_surface_record = {
            "source_object": str(avatar.Name),
            "source_revision": int(getattr(avatar, "AvatarRevision", 0)),
            "vertex_count": len(base.collision_surface.vertices),
            "triangle_count": len(base.collision_surface.triangles),
            "collision_thickness_mm": float(target.CollisionThickness),
            "collision_deflection_mm": float(target.CollisionDeflection),
        }

        scene.Steps = 0
        doc.recompute()
        base = scene.Proxy._base_or_restore()
        panel_objects, panel_group_by_name = _apply_garment_group_colors(
            scene,
            base,
            garment_group_by_piece,
        )
        view = Gui.activeDocument().activeView()
        images = []
        motion = _save_png(
            view,
            OUTPUT / "step-000-axonometric.png",
            view.viewAxonometric,
            "initial arranged layered outfit",
        )
        images.append(motion)
        checkpoints = []
        contact_observed_so_far = False
        for step in CHECKPOINTS[1:]:
            scene.Steps = int(step)
            _log("layered-outfit-step-start=%d" % step)
            started = time.perf_counter()
            doc.recompute()
            elapsed_ms = 1000.0 * (time.perf_counter() - started)
            _log("layered-outfit-step-finish=%d elapsed_ms=%.1f" % (step, elapsed_ms))
            _events()
            base = scene.Proxy._base_or_restore()
            backend = base.backend
            before_body_projection = getattr(
                backend,
                "inter_cloth_metrics_before_body_projection",
                None,
            )
            after_body_projection = getattr(backend, "inter_cloth_metrics", None)
            _log(
                "inter-cloth-step=%d before-final-body=%s after-final-body=%s"
                % (
                    step,
                    before_body_projection._asdict()
                    if before_body_projection is not None
                    else None,
                    after_body_projection._asdict() if after_body_projection is not None else None,
                )
            )
            if not bool(scene.FiniteState):
                raise RuntimeError("solver state became non-finite at step %d" % step)
            current_positions = backend.positions()
            shirt_current_positions = tuple(
                current_positions[index] for index in shirt_particle_indices
            )
            shirt_bounds_min = tuple(
                min(float(position[axis]) for position in shirt_current_positions)
                for axis in range(3)
            )
            shirt_bounds_max = tuple(
                max(float(position[axis]) for position in shirt_current_positions)
                for axis in range(3)
            )
            shirt_vertical_span_mm = shirt_bounds_max[2] - shirt_bounds_min[2]
            hem_bounds_min, hem_bounds_max = boundary_bounds_mm(
                current_positions,
                shirt_hem_boundary_indices,
            )
            hem_boundary_drift_mm = max(0.0, shirt_bottom_z - hem_bounds_min[2])
            global_bounds_hem_drop_mm = max(0.0, shirt_bottom_z - shirt_bounds_min[2])
            shirt_fit_metrics = {
                "bounds_min_mm": list(shirt_bounds_min),
                "bounds_max_mm": list(shirt_bounds_max),
                "vertical_span_mm": shirt_vertical_span_mm,
                "vertical_span_ratio": shirt_vertical_span_mm / shirt_garment_height,
                "top_above_shoulder_mm": shirt_bounds_max[2] - shoulder_z,
                "top_drop_mm": max(0.0, shoulder_z - shirt_bounds_max[2]),
                "bottom_above_hip_mm": hem_bounds_min[2] - hip_z,
                "hem_drift_mm": hem_boundary_drift_mm,
                "hem_boundary_bounds_min_mm": list(hem_bounds_min),
                "hem_boundary_bounds_max_mm": list(hem_bounds_max),
                "hem_boundary_particle_count": len(shirt_hem_boundary_indices),
                "global_bounds_hem_drop_mm": global_bounds_hem_drop_mm,
                "global_bounds_min_z_mm": shirt_bounds_min[2],
                "particle_count": len(shirt_current_positions),
            }
            _log(
                "shirt-hem-boundary-checkpoint=%d min_mm=%s max_mm=%s drift_mm=%.4f "
                "global_bounds_drop_mm=%.4f"
                % (
                    step,
                    list(hem_bounds_min),
                    list(hem_bounds_max),
                    hem_boundary_drift_mm,
                    global_bounds_hem_drop_mm,
                )
            )
            _log(
                "shirt-fit-checkpoint=%d %s" % (step, json.dumps(shirt_fit_metrics, sort_keys=True))
            )
            if step == CHECKPOINTS[-1]:
                if shirt_fit_metrics["top_drop_mm"] > MAXIMUM_SHIRT_TOP_DROP_MM:
                    raise RuntimeError(
                        "shirt top remains %.3f mm below the shoulder line at final step"
                        % shirt_fit_metrics["top_drop_mm"]
                    )
                if shirt_fit_metrics["hem_drift_mm"] > MAXIMUM_SHIRT_HEM_DRIFT_MM:
                    raise RuntimeError(
                        "shirt hem falls %.3f mm below the waistband level at final step"
                        % shirt_fit_metrics["hem_drift_mm"]
                    )
            current_position_array = np.asarray(current_positions, dtype=np.float64)
            panel_motion_records = []
            for spec in panel_motion_specs:
                particle_indices = np.asarray(spec["particle_indices"], dtype=np.int64)
                displacements = np.linalg.norm(
                    current_position_array[particle_indices]
                    - initial_panel_positions[particle_indices],
                    axis=1,
                )
                panel_motion_records.append(
                    {
                        "panel_name": spec["panel_name"],
                        "piece_id": spec["piece_id"],
                        "piece_name": spec["piece_name"],
                        "garment_group": spec["garment_group"],
                        "role": spec["role"],
                        "particle_count": int(len(particle_indices)),
                        "maximum_displacement_mm": float(np.max(displacements)),
                        "mean_displacement_mm": float(np.mean(displacements)),
                        "rms_displacement_mm": float(np.sqrt(np.mean(np.square(displacements)))),
                        "moved_particle_count_1mm": int(np.count_nonzero(displacements >= 1.0)),
                        "moved_particle_count_5mm": int(np.count_nonzero(displacements >= 5.0)),
                    }
                )
            _log(
                "garment-panel-motion-step=%d %s"
                % (step, json.dumps(panel_motion_records, sort_keys=True))
            )
            if step == CHECKPOINTS[-1]:
                stationary_skirt_panels = [
                    str(record["piece_name"])
                    for record in panel_motion_records
                    if record["role"] == "skirt_body"
                    and (
                        record["maximum_displacement_mm"] < 1.0
                        or record["moved_particle_count_1mm"] < 1
                    )
                ]
                if stationary_skirt_panels:
                    raise RuntimeError(
                        "skirt panels did not move under the PBD simulation: "
                        + repr(stationary_skirt_panels)
                    )
            maximum_support_pin_drift_mm = max(
                (
                    math.dist(support_pin_positions[index], current_positions[index])
                    for index in support_pin_indices
                ),
                default=0.0,
            )
            maximum_shirt_support_pin_drift_mm = max(
                (
                    math.dist(shirt_support_pin_positions[index], current_positions[index])
                    for index in shirt_support_pin_indices
                ),
                default=0.0,
            )
            maximum_shirt_shoulder_support_pin_drift_mm = max(
                (
                    math.dist(
                        shirt_shoulder_support_pin_positions[index],
                        current_positions[index],
                    )
                    for index in shirt_shoulder_support_pin_indices
                ),
                default=0.0,
            )
            maximum_shirt_hem_support_pin_drift_mm = max(
                (
                    math.dist(
                        shirt_hem_support_pin_positions[index],
                        current_positions[index],
                    )
                    for index in shirt_hem_support_pin_indices
                ),
                default=0.0,
            )
            maximum_waistband_support_pin_drift_mm = max(
                (
                    math.dist(waistband_support_pin_positions[index], current_positions[index])
                    for index in waistband_support_pin_indices
                ),
                default=0.0,
            )
            _log(
                "garment-support-pin-drift-step=%d total_count=%d shirt_count=%d "
                "shirt_hem_count=%d waistband_count=%d maximum_mm=%.9f "
                "shirt_maximum_mm=%.9f shirt_hem_maximum_mm=%.9f waistband_maximum_mm=%.9f"
                % (
                    step,
                    len(support_pin_indices),
                    len(shirt_support_pin_indices),
                    len(shirt_hem_support_pin_indices),
                    len(waistband_support_pin_indices),
                    maximum_support_pin_drift_mm,
                    maximum_shirt_support_pin_drift_mm,
                    maximum_shirt_hem_support_pin_drift_mm,
                    maximum_waistband_support_pin_drift_mm,
                )
            )
            if maximum_support_pin_drift_mm > 1e-6:
                raise RuntimeError(
                    "garment support pin drift %.9f mm exceeds 0.000001 mm at step %d"
                    % (maximum_support_pin_drift_mm, step)
                )
            contact_count = int(scene.InterClothContactCount)
            corrected_particle_count = int(scene.InterClothCorrectedParticleCount)
            contact_observed_so_far = contact_observed_so_far or (
                contact_count >= MINIMUM_CONTACTS and corrected_particle_count > 0
            )
            if int(scene.InterClothRemainingContactCount) > 0:
                raise RuntimeError(
                    "residual inter-garment edge/triangle pairs remain below clearance at step %d"
                    % step
                )
            if float(scene.InterClothResidualPenetration) > MAXIMUM_RESIDUAL_PENETRATION_MM:
                raise RuntimeError(
                    "inter-cloth residual penetration %.3f mm exceeds %.3f mm at step %d"
                    % (
                        float(scene.InterClothResidualPenetration),
                        MAXIMUM_RESIDUAL_PENETRATION_MM,
                        step,
                    )
                )
            seam_metrics = _seam_measurements(backend, base.seam_stitch_pairs, seam_objects)
            _log("seam-metrics-step=%d %s" % (step, json.dumps(seam_metrics, sort_keys=True)))
            max_seam_gap = max(
                (float(item["maximum_gap_mm"]) for item in seam_metrics),
                default=0.0,
            )
            seam_gap_limit = (
                MAXIMUM_FINAL_SEAM_GAP_MM if step == CHECKPOINTS[-1] else MAXIMUM_EARLY_SEAM_GAP_MM
            )
            _log(
                "seam-gap-acceptance-step=%d measured_mm=%.3f limit_mm=%.3f "
                "final_checkpoint=%s"
                % (step, max_seam_gap, seam_gap_limit, step == CHECKPOINTS[-1])
            )
            if max_seam_gap > seam_gap_limit:
                raise RuntimeError(
                    "authored multi-panel seams diverged to %.3f mm "
                    "(limit %.3f mm) at step %d" % (max_seam_gap, seam_gap_limit, step)
                )
            body_metrics = _body_clearance(scene, backend)
            if int(body_metrics["inside_particle_count"]) > 0:
                _save_png(
                    view,
                    OUTPUT / ("step-%03d-body-penetration.png" % step),
                    view.viewAxonometric,
                    "layered outfit body-penetration diagnostic at step %d" % step,
                )
                _log(
                    "body-clearance-checkpoint=%d metrics=%s"
                    % (step, json.dumps(body_metrics, sort_keys=True))
                )
                raise RuntimeError(
                    "draped garment penetrated the mannequin at step %d: %d particles"
                    % (step, int(body_metrics["inside_particle_count"]))
                )
            if float(body_metrics["minimum_unsigned_clearance_mm"]) < MINIMUM_BODY_CLEARANCE_MM:
                raise RuntimeError(
                    "mannequin clearance %.3f mm is below %.3f mm at step %d"
                    % (
                        float(body_metrics["minimum_unsigned_clearance_mm"]),
                        MINIMUM_BODY_CLEARANCE_MM,
                        step,
                    )
                )
            panel_objects, panel_group_by_name = _apply_garment_group_colors(
                scene,
                base,
                garment_group_by_piece,
            )
            checkpoint_images = []
            if step == CHECKPOINTS[-1]:
                checkpoint_images = _capture_six_views(
                    view,
                    OUTPUT / "final-six-view",
                    int(step),
                )
            else:
                if step == 15:
                    checkpoint_images.extend(
                        _capture_garment_group_views(
                            view,
                            panel_objects,
                            panel_group_by_name,
                            OUTPUT / "final-group-view",
                            int(step),
                        )
                    )
                checkpoint_images.append(
                    _save_png(
                        view,
                        OUTPUT / ("step-%03d-axonometric.png" % step),
                        view.viewAxonometric,
                        "layered outfit motion at step %d" % step,
                    )
                )
            images.extend(checkpoint_images)
            checkpoint = {
                "step": int(step),
                "elapsed_ms": round(elapsed_ms, 3),
                "finite": bool(scene.FiniteState),
                "contact_count": contact_count,
                "corrected_particle_count": corrected_particle_count,
                "contact_observed_so_far": contact_observed_so_far,
                "support_pin_count": len(support_pin_indices),
                "shirt_support_pin_count": len(shirt_support_pin_indices),
                "shirt_shoulder_support_pin_count": len(shirt_shoulder_support_pin_indices),
                "shirt_hem_support_pin_count": len(shirt_hem_support_pin_indices),
                "waistband_support_pin_count": len(waistband_support_pin_indices),
                "maximum_support_pin_drift_mm": maximum_support_pin_drift_mm,
                "maximum_shirt_support_pin_drift_mm": maximum_shirt_support_pin_drift_mm,
                "maximum_shirt_shoulder_support_pin_drift_mm": (
                    maximum_shirt_shoulder_support_pin_drift_mm
                ),
                "maximum_shirt_hem_support_pin_drift_mm": maximum_shirt_hem_support_pin_drift_mm,
                "maximum_waistband_support_pin_drift_mm": maximum_waistband_support_pin_drift_mm,
                "remaining_contact_count": int(scene.InterClothRemainingContactCount),
                "max_penetration_before_mm": float(scene.InterClothMaxPenetration),
                "residual_penetration_mm": float(scene.InterClothResidualPenetration),
                "max_seam_gap_mm": max_seam_gap,
                "body": body_metrics,
                "shirt_fit": shirt_fit_metrics,
                "panel_motion": panel_motion_records,
                "seams": seam_metrics,
                "images": checkpoint_images,
            }
            checkpoints.append(checkpoint)
            _log(
                "checkpoint=%d particles=%d contacts=%d corrected=%d residual_mm=%.4f "
                "seam_gap_mm=%.4f body_clearance_mm=%.4f elapsed_ms=%.1f"
                % (
                    step,
                    int(scene.ParticleCount),
                    int(scene.InterClothContactCount),
                    int(scene.InterClothCorrectedParticleCount),
                    float(scene.InterClothResidualPenetration),
                    max_seam_gap,
                    float(body_metrics["minimum_unsigned_clearance_mm"]),
                    elapsed_ms,
                )
            )

        if not contact_observed_so_far:
            raise RuntimeError(
                "independent shirt/skirt contact never corrected particles at any checkpoint"
            )

        expected_groups = tuple(str(value) for value in scene.GarmentGroups)
        if len(set(expected_groups)) != MINIMUM_PIECES:
            raise RuntimeError("garment group assignment inventory is incomplete or ambiguous")
        garment_group_ids = {entry.split("|", 1)[0] for entry in expected_groups}
        if garment_group_ids != {"shirt", "skirt"}:
            raise RuntimeError("outfit must retain exactly two independently simulated garments")
        save_path = OUTPUT / "layered-outfit.FCStd"
        doc.recompute()
        doc.saveAs(str(save_path))
        _log("saved-document=" + str(save_path))

        saved_piece_ids = tuple(str(piece.PieceId) for piece in scene.ClothPieces)
        saved_groups = tuple(str(value) for value in scene.GarmentGroups)
        saved_body_clearances = tuple(str(value) for value in scene.GarmentBodyClearanceByGroup)
        saved_body_clearance_by_group = {
            group_id.strip(): float(clearance_text.strip())
            for group_id, separator, clearance_text in (
                entry.partition("|") for entry in saved_body_clearances
            )
            if separator
        }
        # The original document is closed below. Snapshot every identity used by
        # the final manifest as plain Python data before its FreeCAD links die.
        saved_avatar_record = {
            "id": str(avatar.Name),
            "label": str(avatar.Label),
            "landmarks": mannequin_landmarks,
            "collision_surface": collision_surface_record,
        }
        saved_garment_group_records = [
            {
                "id": "shirt",
                "piece_ids": [str(shirt[side].PieceId) for side in ("front", "back")],
                "independent_of": ["skirt"],
            },
            {
                "id": "skirt",
                "piece_ids": [
                    str(skirt[side].PieceId) for side in ("front", "right", "back", "left")
                ]
                + [str(waistband[side].PieceId) for side in ("front", "right", "back", "left")],
                "independent_of": ["shirt"],
            },
        ]
        saved_step_count = int(scene.Steps)
        if saved_step_count != CHECKPOINTS[-1]:
            raise RuntimeError(
                "saved simulation step counter is %d; expected final checkpoint %d"
                % (saved_step_count, CHECKPOINTS[-1])
            )
        lifecycle_started = time.perf_counter()
        _log("save-reload-close-start document=%s" % doc.Name)
        App.closeDocument(doc.Name)
        _log(
            "save-reload-close-finish elapsed_ms=%.1f"
            % (1000.0 * (time.perf_counter() - lifecycle_started))
        )
        doc = None

        lifecycle_started = time.perf_counter()
        _log("save-reload-open-start path=%s" % save_path)
        reloaded = App.openDocument(str(save_path))
        _log(
            "save-reload-open-finish document=%s elapsed_ms=%.1f"
            % (reloaded.Name, 1000.0 * (time.perf_counter() - lifecycle_started))
        )

        lifecycle_started = time.perf_counter()
        _log("save-reload-events-start")
        _events()
        _log(
            "save-reload-events-finish elapsed_ms=%.1f"
            % (1000.0 * (time.perf_counter() - lifecycle_started))
        )

        lifecycle_started = time.perf_counter()
        _log("save-reload-scene-lookup-start")
        scene = reloaded.getObject("ClothSimulation")
        _log(
            "save-reload-scene-lookup-finish found=%s elapsed_ms=%.1f"
            % (scene is not None, 1000.0 * (time.perf_counter() - lifecycle_started))
        )
        if scene is None:
            raise RuntimeError("ClothSimulation was not restored from the saved FCStd")
        if tuple(str(piece.PieceId) for piece in scene.ClothPieces) != saved_piece_ids:
            raise RuntimeError("PatternPiece links or identities changed after save/reload")
        if tuple(str(value) for value in scene.GarmentGroups) != saved_groups:
            raise RuntimeError("independent garment-group assignments did not survive save/reload")
        if (
            tuple(str(value) for value in scene.GarmentBodyClearanceByGroup)
            != saved_body_clearances
        ):
            raise RuntimeError("per-garment mannequin standoffs did not survive save/reload")
        if abs(float(scene.InterClothClearance) - INTER_GARMENT_CLEARANCE_MM) > 1e-9:
            raise RuntimeError("inter-cloth clearance did not survive save/reload")

        restored_step_count = int(scene.Steps)
        _log(
            "save-reload-step-counter-restored saved=%d restored=%d"
            % (saved_step_count, restored_step_count)
        )
        if restored_step_count != saved_step_count:
            raise RuntimeError(
                "saved solver step counter changed after reload: %d != %d"
                % (restored_step_count, saved_step_count)
            )

        # Native solver state is intentionally transient and is rebuilt from the
        # persisted scene properties. Reset the saved display counter before the
        # first recompute so restore creates a fresh backend rather than replaying
        # all sixty historical simulation steps a second time.
        scene.Steps = 0
        _log("save-reload-transient-step-counter-reset=0")

        lifecycle_started = time.perf_counter()
        _log("save-reload-native-backend-build-start")
        reloaded.recompute()
        _log(
            "save-reload-native-backend-build-finish elapsed_ms=%.1f"
            % (1000.0 * (time.perf_counter() - lifecycle_started))
        )

        lifecycle_started = time.perf_counter()
        _log("save-reload-post-restore-step-start")
        scene.Steps = 1
        reloaded.recompute()
        _log(
            "save-reload-post-restore-step-finish step=%d elapsed_ms=%.1f"
            % (int(scene.Steps), 1000.0 * (time.perf_counter() - lifecycle_started))
        )
        if int(scene.Steps) != 1:
            raise RuntimeError("reloaded solver did not advance exactly one post-restore step")
        if not bool(scene.FiniteState):
            raise RuntimeError("reloaded multi-piece simulation rebuilt a non-finite solver")
        if int(scene.InterClothContactCount) < MINIMUM_CONTACTS:
            raise RuntimeError("reloaded solver did not retain inter-garment contact activation")
        if int(scene.InterClothRemainingContactCount) > 0:
            raise RuntimeError("reloaded solver retained contacts below requested clearance")
        lifecycle_started = time.perf_counter()
        _log("save-reload-backend-lookup-start")
        reloaded_base = scene.Proxy._base_or_restore()
        reloaded_backend = reloaded_base.backend
        _log(
            "save-reload-backend-lookup-finish ready=%s elapsed_ms=%.1f"
            % (reloaded_backend is not None, 1000.0 * (time.perf_counter() - lifecycle_started))
        )
        reloaded_selection = tuple(
            sorted(int(value) for value in getattr(scene, "PinSelection", ()))
        )
        if str(scene.PinMode) != "Explicit":
            raise RuntimeError("explicit waistband support-pin mode did not survive save/reload")
        if reloaded_selection != tuple(sorted(support_pin_indices)):
            raise RuntimeError("waistband support-pin selections changed after save/reload")
        if reloaded_backend is None or set(reloaded_backend._pin_indices) != support_pin_indices:
            raise RuntimeError("native waistband support pins were not rebuilt after save/reload")
        reloaded_shirt_particle_indices = {
            int(index)
            for panel_name, piece_name in reloaded_base.panel_piece_names.items()
            if piece_name in shirt_piece_names
            for index in reloaded_base.panel_indices.get(panel_name, ())
        }
        if (
            set(reloaded_backend._pin_indices).intersection(reloaded_shirt_particle_indices)
            != shirt_all_support_pin_indices
        ):
            raise RuntimeError(
                "shirt torso, shoulder and hem support anchors were not preserved after save/reload"
            )
        reloaded_positions = reloaded_backend.positions()
        reloaded_pin_drift = max(
            (
                math.dist(support_pin_positions[index], reloaded_positions[index])
                for index in support_pin_indices
            ),
            default=0.0,
        )
        reloaded_shirt_pin_drift = max(
            (
                math.dist(shirt_support_pin_positions[index], reloaded_positions[index])
                for index in shirt_support_pin_indices
            ),
            default=0.0,
        )
        reloaded_shirt_shoulder_pin_drift = max(
            (
                math.dist(
                    shirt_shoulder_support_pin_positions[index],
                    reloaded_positions[index],
                )
                for index in shirt_shoulder_support_pin_indices
            ),
            default=0.0,
        )
        reloaded_shirt_hem_pin_drift = max(
            (
                math.dist(
                    shirt_hem_support_pin_positions[index],
                    reloaded_positions[index],
                )
                for index in shirt_hem_support_pin_indices
            ),
            default=0.0,
        )
        reloaded_waistband_pin_drift = max(
            (
                math.dist(waistband_support_pin_positions[index], reloaded_positions[index])
                for index in waistband_support_pin_indices
            ),
            default=0.0,
        )
        if reloaded_pin_drift > 1e-6:
            raise RuntimeError(
                "garment support pins moved %.9f mm after save/reload" % reloaded_pin_drift
            )
        _log(
            "shirt-support-pins-save-reload=passed count=%d maximum_drift_mm=%.9f"
            % (len(shirt_support_pin_indices), reloaded_shirt_pin_drift)
        )
        if reloaded_shirt_shoulder_pin_drift > 1e-6:
            raise RuntimeError("shirt shoulder support pins moved after save/reload")
        _log(
            "shirt-shoulder-support-pins-save-reload=passed count=%d maximum_drift_mm=%.9f"
            % (len(shirt_shoulder_support_pin_indices), reloaded_shirt_shoulder_pin_drift)
        )
        _log(
            "shirt-hem-support-pins-save-reload=passed count=%d maximum_drift_mm=%.9f"
            % (len(shirt_hem_support_pin_indices), reloaded_shirt_hem_pin_drift)
        )
        _log(
            "waistband-support-pins-save-reload=passed count=%d maximum_drift_mm=%.9f"
            % (len(waistband_support_pin_indices), reloaded_waistband_pin_drift)
        )
        _log(
            "save-reload=passed pieces=%d groups=%d contacts=%d"
            % (
                len(scene.ClothPieces),
                len({entry.split("|", 1)[0] for entry in saved_groups}),
                int(scene.InterClothContactCount),
            )
        )

        _log("save-reload-validation-finish")

        manifest_started = time.perf_counter()
        _log("manifest-build-start")
        manifest = {
            "schema": "freecad-cloth.layered-outfit",
            "schema_version": 4,
            "provenance": {
                "commit_sha": os.environ.get("CLOTH_HEAD_SHA", ""),
                "document": save_path.name,
                "backend": str(getattr(reloaded_backend, "name", "")),
                "units": "mm",
                "world_frame": {
                    "origin": "FreeCAD document world origin",
                    "axes": {"x": "mannequin left-right", "y": "front-back", "z": "world up"},
                    "camera_front": "negative Y",
                },
            },
            "outfit": {
                "description": (
                    "Shaped front/back tunic panels with open neckline and armholes, layered "
                    "over a flared four-panel skirt and four-panel waistband; ten panels in "
                    "two independent groups"
                ),
                "piece_count": len(scene.ClothPieces),
                "seam_count": len(reloaded_base.seam_stitch_pairs),
                "garment_group_count": len({entry.split("|", 1)[0] for entry in saved_groups}),
                "piece_ids": list(saved_piece_ids),
                "garment_groups": list(saved_groups),
                "inter_cloth_clearance_mm": float(scene.InterClothClearance),
                "body_clearance_by_group_mm": saved_body_clearance_by_group,
                "garment_group_colors": {
                    "shirt": [0.10, 0.34, 0.78],
                    "skirt": [0.88, 0.34, 0.08],
                },
                "vertical_layer_interfaces": _vertical_layer_interface_record(
                    skirt_top_z,
                    waistband_bottom_z,
                    waistband_top_z,
                    shirt_bottom_z,
                    shirt_waistband_front_gap_mm,
                    shirt_waistband_back_gap_mm,
                ),
                "particle_distance_mm": float(scene.ParticleDistance),
                "support_pins": {
                    "mode": str(scene.PinMode),
                    "particle_indices": sorted(shirt_support_pin_indices),
                    "count": len(shirt_support_pin_indices),
                },
                "shirt_armhole_endpoints": underarm_records,
                "shirt_supports": shirt_support_records,
                "shirt_shoulder_support_pins": {
                    "mode": str(scene.PinMode),
                    "particle_indices": sorted(shirt_shoulder_support_pin_indices),
                    "count": len(shirt_shoulder_support_pin_indices),
                },
                "shirt_shoulder_supports": shirt_shoulder_support_records,
                "shirt_hem_support_pins": {
                    "mode": str(scene.PinMode),
                    "particle_indices": sorted(shirt_hem_support_pin_indices),
                    "count": len(shirt_hem_support_pin_indices),
                },
                "shirt_hem_supports": shirt_hem_support_records,
                "waistband_support_pins": {
                    "mode": str(scene.PinMode),
                    "particle_indices": sorted(waistband_support_pin_indices),
                    "count": len(waistband_support_pin_indices),
                },
                "waistband_supports": waistband_support_records,
            },
            "scene_map": {
                "coordinate_system": {
                    "units": "mm",
                    "origin": "FreeCAD document world origin",
                    "x_axis": "mannequin left-right",
                    "y_axis": "mannequin front-back",
                    "z_axis": "world up",
                    "front_direction": "negative Y",
                    "placement_quaternion_order": "x,y,z,w",
                },
                "avatar": saved_avatar_record,
                "garment_groups": saved_garment_group_records,
                "body_clearance_by_group_mm": saved_body_clearance_by_group,
                "shirt_armhole_endpoints": underarm_records,
                "garment_group_colors": {
                    "shirt": [0.10, 0.34, 0.78],
                    "skirt": [0.88, 0.34, 0.08],
                },
                "vertical_layer_interfaces": _vertical_layer_interface_record(
                    skirt_top_z,
                    waistband_bottom_z,
                    waistband_top_z,
                    shirt_bottom_z,
                    shirt_waistband_front_gap_mm,
                    shirt_waistband_back_gap_mm,
                ),
                "pieces": piece_scene_map,
                "seams": checkpoints[-1]["seams"],
                "camera_views": [
                    {"id": side, "projection": "orthographic", "world_axis_view": side}
                    for side in ("front", "rear", "right", "left", "top", "bottom")
                ],
                "inter_garment_relation": {
                    "garment_group_a": "shirt",
                    "garment_group_b": "skirt",
                    "minimum_requested_clearance_mm": float(scene.InterClothClearance),
                    "measurement_method": "two-sided edge-to-triangle position projection",
                    "metric_semantics": (
                        "positive residual value is the requested clearance deficit "
                        "(requested gap minus closest sampled edge/triangle distance), "
                        "not signed volumetric intersection depth"
                    ),
                },
            },
            "checkpoints": checkpoints,
            "images": images,
            "persistence": {
                "fcstd": save_path.name,
                "piece_links_preserved": True,
                "garment_groups_preserved": True,
                "body_clearance_by_group_preserved": True,
                "contact_rebuilt_after_reload": True,
                "support_pins_preserved": True,
                "shirt_supports_preserved_after_reload": True,
                "shirt_shoulder_supports_preserved_after_reload": True,
                "shirt_hem_supports_preserved_after_reload": True,
                "waistband_support_pins_preserved": True,
                "saved_step_count": saved_step_count,
                "restored_step_count": restored_step_count,
                "post_reload_step_count": int(scene.Steps),
                "native_backend_rebuilt": True,
                "transient_solver_state_reinitialized": True,
            },
        }
        manifest_path = OUTPUT / "layered-outfit-manifest.json"
        manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
        _log("manifest=" + str(manifest_path))
        _log(
            "manifest-build-finish elapsed_ms=%.1f"
            % (1000.0 * (time.perf_counter() - manifest_started))
        )
        _log("layered-outfit-acceptance=passed")
        App.closeDocument(reloaded.Name)
        doc = None
    finally:
        if doc is not None:
            try:
                App.closeDocument(doc.Name)
            except Exception:
                pass


OUTPUT.mkdir(parents=True, exist_ok=True)
try:
    run_acceptance()
except BaseException as error:
    detail = traceback.format_exc()
    _log("layered-outfit-acceptance=failed error=%r\n%s" % (error, detail))
    App.Console.PrintError("Layered outfit acceptance failed: %s\n%s" % (error, detail))
    os._exit(1)
os._exit(0)
