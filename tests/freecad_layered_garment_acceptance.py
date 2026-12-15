# Copyright (C) 2026 FreeCAD Cloth contributors
"""FreeCAD/Xvfb acceptance for a multi-piece, two-layer garment ensemble.

The fixture constructs a shaped two-panel sleeveless shirt shell and a twelve-facet
A-line skirt with a matching faceted waistband. Native Sketcher
profiles, semantic seams, independent garment groups, free drape and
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
from support.freecad_pin_free import assert_unpinned
from support.layered_outfit_support import (
    boundary_bounds_mm,
    circumscribed_section_vertices,
    outer_shell_front_back_targets,
    panel_depth_profile_placement_y,
    sample_local_torso_depth,
    sample_surface_cross_section,
)
from support.pbd_contact_helpers import native_body_contact_snapshot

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
DIAGNOSTIC_STEPS = tuple(range(5, 61, 5))
SEAM_EDGE_A = 1
SEAM_EDGE_B = 3
SEAM_BOTTOM_EDGE = 0
SEAM_TOP_EDGE = 2
RING_SEGMENT_COUNT = 12
MINIMUM_PIECES = 2 + 2 * RING_SEGMENT_COUNT
MINIMUM_SEAMS = 4 + 3 * RING_SEGMENT_COUNT
MAXIMUM_RESIDUAL_PENETRATION_MM = 0.5
MINIMUM_BODY_CLEARANCE_MM = 5.0
MAXIMUM_EARLY_SEAM_GAP_MM = 100.0
MAXIMUM_FINAL_SEAM_GAP_MM = 12.0
SHIRT_TORSO_REFERENCE_HALF_HEIGHT_MM = 35.0
MAXIMUM_SHIRT_TOP_DROP_MM = 25.0
MAXIMUM_SHIRT_HEM_DRIFT_MM = 25.0
SHIRT_TORSO_REFERENCE_BELOW_SHOULDER_MM = 30.0
SHIRT_SHOULDER_HEADROOM_MM = 100.0
SHIRT_NECKLINE_SCOOP_RATIO = 0.10
SHIRT_HEM_START_ABOVE_WAISTBAND_MM = 20.0
SHIRT_SHOULDER_EDGE_RATIO = 0.88
LAYERED_OUTFIT_FABRIC_FRICTION = 0.85
MINIMUM_SKIRT_WAISTBAND_STITCH_PAIRS = 6
MAXIMUM_FINAL_SKIRT_PANEL_MEAN_DISPLACEMENT_MM = 200.0
SKIRT_WAISTBAND_STITCH_SAMPLES = 32
INTER_GARMENT_CLEARANCE_MM = 8.0
SHIRT_WAISTBAND_INITIAL_Y_GAP_MM = 5.0
SHIRT_BODY_CLEARANCE_MM = 14.0
SKIRT_BODY_CLEARANCE_MM = 6.0
SKIRT_HEM_BODY_STANDOFF_X_MM = 16.0
WAISTBAND_BODY_CLEARANCE_X_EXTRA_MM = 1.2
WAISTBAND_BODY_CLEARANCE_Y_EXTRA_MM = 3.1
WAISTBAND_HEIGHT_MM = 100.0
SKIRT_REST_SHAPE_EASE_MM = 8.0
WAISTBAND_REST_SHAPE_EASE_MM = 20.0
# Exact triangle/plane sections yield fewer points than a Z-bucket of raw mesh vertices.
MINIMUM_WAISTBAND_SECTION_SAMPLES = 20
SHIRT_NECKLINE_RATIO = 0.60
SHIRT_NECKLINE_DROP = 0.03
SHIRT_ARMHOLE_EDGE_RATIO = 0.76
SHIRT_ARMHOLE_DROP_BELOW_SHOULDER_MM = 20.0
SHIRT_ARMHOLE_ARC_MIDPOINT_RATIO = 0.82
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
    shoulder_z = 0.94 * garment_height
    armhole_z = shoulder_z - SHIRT_SHOULDER_HEADROOM_MM
    armhole_z -= SHIRT_ARMHOLE_DROP_BELOW_SHOULDER_MM
    if not 0.0 < armhole_z < shoulder_z:
        raise ValueError("shirt armhole endpoint must remain below its pattern shoulder line")
    scoop_depth = SHIRT_NECKLINE_SCOOP_RATIO * garment_height
    scoop_z = neck_z - scoop_depth
    armhole_mid_z = armhole_z + 0.5 * (shoulder_z - armhole_z)
    points = (
        (0.0, 0.0),
        (hem_width, 0.0),
        (x_offset + SHIRT_ARMHOLE_EDGE_RATIO * panel_width, armhole_z),
        (x_offset + 0.94 * panel_width, shoulder_z),
        (x_offset + neck_ratio * panel_width, neck_z),
        (x_offset + (1.0 - neck_ratio) * panel_width, neck_z),
        (x_offset + 0.06 * panel_width, shoulder_z),
        (x_offset + (1.0 - SHIRT_ARMHOLE_EDGE_RATIO) * panel_width, armhole_z),
    )
    sketch = doc.addObject("Sketcher::SketchObject", name + "Source")
    geometry = []
    for index, (start, end) in enumerate(zip(points, points[1:] + points[:1], strict=True)):
        start_vector = App.Vector(start[0], start[1], 0.0)
        end_vector = App.Vector(end[0], end[1], 0.0)
        midpoint = None
        if index == 2:
            midpoint = App.Vector(
                x_offset + SHIRT_ARMHOLE_ARC_MIDPOINT_RATIO * panel_width, armhole_mid_z, 0.0
            )
        elif index == 4:
            midpoint = App.Vector(0.5 * (start[0] + end[0]), scoop_z, 0.0)
        elif index == 6:
            midpoint = App.Vector(
                x_offset + (1.0 - SHIRT_ARMHOLE_ARC_MIDPOINT_RATIO) * panel_width,
                armhole_mid_z,
                0.0,
            )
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
    center_x: float,
    center_y: float,
    *,
    hem_flare_mm: float = 0.0,
    top_radius_x_mm: float | None = None,
    top_radius_y_mm: float | None = None,
) -> dict[str, App.DocumentObject]:
    """Create a twelve-facet ring from measured bottom and top ellipses.

    Each narrow panel is a planar Sketcher trapezoid. Its world-space corners
    follow the same angular samples on both section ellipses, so the sewn ring
    tracks the mannequin more closely than four broad tangent planes.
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

    def section_point(radius_x: float, radius_y: float, angle: float, z: float) -> App.Vector:
        return App.Vector(
            center_x + radius_x * math.cos(angle),
            center_y + radius_y * math.sin(angle),
            z,
        )

    pieces: dict[str, App.DocumentObject] = {}
    angle_step = 2.0 * math.pi / RING_SEGMENT_COUNT
    for index in range(RING_SEGMENT_COUNT):
        angle_start = -0.5 * math.pi + index * angle_step
        angle_end = angle_start + angle_step
        bottom_start = section_point(bottom_radius_x, bottom_radius_y, angle_start, bottom_z_mm)
        bottom_end = section_point(bottom_radius_x, bottom_radius_y, angle_end, bottom_z_mm)
        top_start = section_point(top_radius_x, top_radius_y, angle_start, bottom_z_mm + height)
        top_end = section_point(top_radius_x, top_radius_y, angle_end, bottom_z_mm + height)

        bottom_edge = bottom_end - bottom_start
        bottom_width = float(bottom_edge.Length)
        if not math.isfinite(bottom_width) or bottom_width <= 0.0:
            raise RuntimeError("ring facet has an invalid bottom boundary")
        x_axis = bottom_edge / bottom_width
        top_left_delta = top_start - bottom_start
        top_right_delta = top_end - bottom_start
        top_left_x = float(top_left_delta.dot(x_axis))
        top_right_x = float(top_right_delta.dot(x_axis))
        top_left_vertical = top_left_delta - x_axis * top_left_x
        top_right_vertical = top_right_delta - x_axis * top_right_x
        vertical_axis = top_left_vertical + top_right_vertical
        vertical_length = float(vertical_axis.Length)
        if not math.isfinite(vertical_length) or vertical_length <= 0.0:
            raise RuntimeError("ring facet has an invalid top boundary")
        y_axis = vertical_axis / vertical_length
        normal_axis = x_axis.cross(y_axis)
        top_left_y = float(top_left_delta.dot(y_axis))
        top_right_y = float(top_right_delta.dot(y_axis))
        residual = max(
            abs(float(top_left_delta.dot(normal_axis))),
            abs(float(top_right_delta.dot(normal_axis))),
        )
        if residual > 5.0:
            raise RuntimeError("ring facet is not sufficiently planar: %.3f mm" % residual)
        if min(top_left_y, top_right_y) <= 0.0:
            raise RuntimeError("ring facet projection is not a positive Sketcher profile")
        placement = App.Placement(
            bottom_start,
            App.Rotation(x_axis, y_axis, normal_axis, "ZXY"),
        )
        profile = (
            (0.0, 0.0),
            (bottom_width, 0.0),
            (top_right_x, top_right_y),
            (top_left_x, top_left_y),
        )
        key = "segment_%02d" % index
        pieces[key] = _make_piece(
            doc,
            garment_id + "-%02d" % index,
            bottom_width,
            max(top_left_y, top_right_y),
            placement,
            0.0,
            outline_points=profile,
        )

    return pieces


def _make_ring_from_sections(
    doc: App.Document,
    garment_id: str,
    bottom_vertices_xy: Sequence[Sequence[float]],
    bottom_z_mm: float,
    top_vertices_xy: Sequence[Sequence[float]],
    top_z_mm: float,
) -> dict[str, App.DocumentObject]:
    """Create planar ring panels between two measured support-polygon sections."""
    if len(bottom_vertices_xy) != RING_SEGMENT_COUNT or len(top_vertices_xy) != RING_SEGMENT_COUNT:
        raise ValueError("measured ring sections must match the configured facet count")
    if not math.isfinite(float(bottom_z_mm)) or not math.isfinite(float(top_z_mm)):
        raise ValueError("measured ring elevations must be finite")
    if float(top_z_mm) <= float(bottom_z_mm):
        raise ValueError("measured ring top must be above its bottom")

    pieces: dict[str, App.DocumentObject] = {}
    for index in range(RING_SEGMENT_COUNT):
        next_index = (index + 1) % RING_SEGMENT_COUNT
        bottom_start = App.Vector(
            float(bottom_vertices_xy[index][0]),
            float(bottom_vertices_xy[index][1]),
            float(bottom_z_mm),
        )
        bottom_end = App.Vector(
            float(bottom_vertices_xy[next_index][0]),
            float(bottom_vertices_xy[next_index][1]),
            float(bottom_z_mm),
        )
        top_start = App.Vector(
            float(top_vertices_xy[index][0]),
            float(top_vertices_xy[index][1]),
            float(top_z_mm),
        )
        top_end = App.Vector(
            float(top_vertices_xy[next_index][0]),
            float(top_vertices_xy[next_index][1]),
            float(top_z_mm),
        )

        bottom_edge = bottom_end - bottom_start
        bottom_width = float(bottom_edge.Length)
        if not math.isfinite(bottom_width) or bottom_width <= 0.0:
            raise RuntimeError("measured ring facet has an invalid bottom boundary")
        x_axis = bottom_edge / bottom_width
        top_left_delta = top_start - bottom_start
        top_right_delta = top_end - bottom_start
        top_left_x = float(top_left_delta.dot(x_axis))
        top_right_x = float(top_right_delta.dot(x_axis))
        top_left_vertical = top_left_delta - x_axis * top_left_x
        top_right_vertical = top_right_delta - x_axis * top_right_x
        vertical_axis = top_left_vertical + top_right_vertical
        vertical_length = float(vertical_axis.Length)
        if not math.isfinite(vertical_length) or vertical_length <= 0.0:
            raise RuntimeError("measured ring facet has an invalid top boundary")
        y_axis = vertical_axis / vertical_length
        normal_axis = x_axis.cross(y_axis)
        top_left_y = float(top_left_delta.dot(y_axis))
        top_right_y = float(top_right_delta.dot(y_axis))
        residual = max(
            abs(float(top_left_delta.dot(normal_axis))),
            abs(float(top_right_delta.dot(normal_axis))),
        )
        if residual > 5.0:
            raise RuntimeError("measured ring facet is not sufficiently planar: %.3f mm" % residual)
        if min(top_left_y, top_right_y) <= 0.0:
            raise RuntimeError("measured ring projection is not a positive Sketcher profile")
        placement = App.Placement(
            bottom_start,
            App.Rotation(x_axis, y_axis, normal_axis, "ZXY"),
        )
        profile = (
            (0.0, 0.0),
            (bottom_width, 0.0),
            (top_right_x, top_right_y),
            (top_left_x, top_left_y),
        )
        key = "segment_%02d" % index
        pieces[key] = _make_piece(
            doc,
            garment_id + "-%02d" % index,
            bottom_width,
            max(top_left_y, top_right_y),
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
    """Close the faceted ring with one stable seam between each neighbour."""
    segment_keys = tuple(sorted(pieces))
    if len(segment_keys) != RING_SEGMENT_COUNT:
        raise ValueError("ring segment inventory does not match the authored facet count")
    return [
        _add_seam(
            doc,
            pieces[key],
            SEAM_EDGE_A,
            pieces[segment_keys[(index + 1) % len(segment_keys)]],
            SEAM_EDGE_B,
            garment_id + "-side-%02d" % index,
            reversed_b=True,
            stitch_group=garment_id,
        )
        for index, key in enumerate(segment_keys)
    ]


def _save_png(
    view: Gui.View3DInventorViewer,
    path: Path,
    camera_action: Callable[[], None],
    label: str,
) -> JsonObject:
    """Capture a fixed orthographic view and verify its pixels independently."""
    from support.visual_capture_validation import validate_png_capture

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
        raise RuntimeError("garment display mapping does not cover every solver panel")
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
    requested_clearance_mm: float,
    initial_front_y_gap_mm: float,
    initial_back_y_gap_mm: float,
) -> JsonObject:
    """Persist requested and deliberately smaller initial shirt/waistband gaps."""
    return {
        "skirt_top_z_mm": float(skirt_top_z),
        "waistband_bottom_z_mm": float(waistband_bottom_z),
        "waistband_top_z_mm": float(waistband_top_z),
        "shirt_hem_z_mm": float(shirt_hem_z),
        "shirt_hem_front_gap_mm": float(requested_clearance_mm),
        "shirt_hem_back_gap_mm": float(requested_clearance_mm),
        "shirt_hem_front_initial_y_gap_mm": float(initial_front_y_gap_mm),
        "shirt_hem_back_initial_y_gap_mm": float(initial_back_y_gap_mm),
        "requested_inter_garment_clearance_mm": float(requested_clearance_mm),
    }


def _log_initial_ring_surface_clearance(
    backend: PositionBasedDynamicsBackend,
    panel_indices: Mapping[str, Sequence[int]],
    panel_piece_names: Mapping[str, str],
) -> None:
    """Compare every skirt/waistband facet with the exact body shell before stepping.

    The native collision contact snapshots show which facets receive support after
    simulation starts, but do not distinguish bad authored standoff from later
    solver migration. This read-only audit measures the initial surface distance,
    signed interior state, and the body's existing per-particle clearance projection.
    The hypothetical projection receives copied positions and never changes solver
    state, geometry, material settings, or acceptance thresholds.
    """
    import numpy as np

    positions = np.asarray(backend.positions(), dtype=np.float64)
    projector = getattr(backend, "_collision_projector", None)
    if projector is None:
        raise RuntimeError("initial ring surface audit requires the active body projector")
    clearance_values = getattr(backend, "_body_clearance_by_particle_mm", None)
    if clearance_values is None:
        raise RuntimeError("initial ring surface audit requires per-particle body clearances")
    clearances = np.asarray(clearance_values, dtype=np.float64)
    if positions.ndim != 2 or positions.shape[1] != 3 or clearances.shape != (len(positions),):
        raise RuntimeError("initial ring surface audit received inconsistent particle arrays")

    expected_piece_names = {
        *(f"Skirt_{index:02d}" for index in range(RING_SEGMENT_COUNT)),
        *(f"Waistband_{index:02d}" for index in range(RING_SEGMENT_COUNT)),
    }
    panel_slices = []
    panel_index_arrays = []
    actual_piece_names = set()
    cursor = 0
    for panel_name, raw_indices in sorted(panel_indices.items()):
        piece_name = str(panel_piece_names.get(panel_name, panel_name))
        if not piece_name.startswith(("Skirt_", "Waistband_")):
            continue
        indices = np.asarray(tuple(int(value) for value in raw_indices), dtype=np.int64)
        if (
            indices.ndim != 1
            or len(indices) == 0
            or bool(np.any(indices < 0))
            or bool(np.any(indices >= len(positions)))
        ):
            raise RuntimeError(
                "initial ring surface audit found invalid particle indices: " + piece_name
            )
        panel_slices.append((piece_name, cursor, cursor + len(indices)))
        panel_index_arrays.append(indices)
        actual_piece_names.add(piece_name)
        cursor += len(indices)

    if actual_piece_names != expected_piece_names or len(panel_slices) != len(expected_piece_names):
        raise RuntimeError(
            "initial ring surface audit has an incomplete PatternPiece inventory: "
            + json.dumps(sorted(actual_piece_names))
        )
    all_indices = np.concatenate(panel_index_arrays)
    if len(np.unique(all_indices)) != len(all_indices):
        raise RuntimeError("initial ring surface audit found overlapping panel particle ranges")

    ring_positions = positions[all_indices].copy()
    ring_clearances = clearances[all_indices].copy()
    inside = projector._inside_mask(ring_positions.copy())
    projected_positions, projection_normals = projector.project(
        ring_positions.copy(),
        clearance_mm=ring_clearances.copy(),
    )
    if (
        projected_positions.shape != ring_positions.shape
        or projection_normals.shape != ring_positions.shape
    ):
        raise RuntimeError("initial ring surface audit received malformed projector output")
    projection_distance = np.linalg.norm(projected_positions - ring_positions, axis=1)
    nearest_distance = np.empty(len(ring_positions), dtype=np.float64)
    nearest_started = time.perf_counter()
    for index, point in enumerate(ring_positions):
        nearest_point, _normal = projector._nearest_surface_point(point)
        nearest_distance[index] = float(np.linalg.norm(point - nearest_point))
    _log(
        "initial-ring-surface-nearest-finish particles=%d elapsed_ms=%.1f"
        % (len(ring_positions), 1000.0 * (time.perf_counter() - nearest_started))
    )
    signed_distance = np.where(inside, -nearest_distance, nearest_distance)
    clearance_deficit = ring_clearances - signed_distance

    def _range_summary(values: np.ndarray) -> dict[str, float]:
        array = np.asarray(values, dtype=np.float64)
        return {
            "min_mm": round(float(np.min(array)), 4),
            "mean_mm": round(float(np.mean(array)), 4),
            "max_mm": round(float(np.max(array)), 4),
        }

    for piece_name, start, stop in panel_slices:
        section = slice(start, stop)
        piece_positions = ring_positions[section]
        piece_inside = inside[section]
        piece_deficit = clearance_deficit[section]
        piece_projection = projection_distance[section]
        sector_index = int(piece_name.rsplit("_", 1)[1])
        sector_start_deg = -90.0 + sector_index * 360.0 / RING_SEGMENT_COUNT
        record = {
            "piece_name": piece_name,
            "angular_interval_deg": [
                round(sector_start_deg, 3),
                round(sector_start_deg + 360.0 / RING_SEGMENT_COUNT, 3),
            ],
            "particle_count": int(stop - start),
            "inside_particle_count": int(np.count_nonzero(piece_inside)),
            "below_required_clearance_count": int(np.count_nonzero(piece_deficit > 1e-3)),
            "projected_particle_count": int(np.count_nonzero(piece_projection > 1e-6)),
            "unresolved_deficit_count": int(
                np.count_nonzero((piece_deficit > 0.5) & (piece_projection <= 1e-6))
            ),
            "surface_distance_mm": _range_summary(nearest_distance[section]),
            "signed_surface_distance_mm": _range_summary(signed_distance[section]),
            "required_clearance_mm": _range_summary(ring_clearances[section]),
            "clearance_deficit_mm": _range_summary(piece_deficit),
            "projection_displacement_mm": _range_summary(piece_projection),
            "bounds_mm": [
                [
                    round(float(np.min(piece_positions[:, axis])), 3),
                    round(float(np.max(piece_positions[:, axis])), 3),
                ]
                for axis in range(3)
            ],
        }
        _log("initial-ring-surface-clearance-piece=" + json.dumps(record, sort_keys=True))
    _log(
        "initial-ring-surface-clearance-finish pieces=%d particles=%d projected=%d"
        % (
            len(panel_slices),
            len(ring_positions),
            int(np.count_nonzero(projection_distance > 1e-6)),
        )
    )


def run_acceptance() -> None:
    """Build, sew, simulate, save/reload and capture the faceted layered outfit."""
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
        waist = _landmark_world(avatar, "waist")
        _log("mannequin-landmarks-resolved")
        center_x = 0.5 * (float(shoulder_left.x) + float(shoulder_right.x))
        shoulder_width = abs(float(shoulder_right.x) - float(shoulder_left.x))
        if shoulder_width <= 100.0:
            raise RuntimeError("mannequin shoulder landmarks do not define a usable torso width")

        from freecad_cloth.simulation.DrapeTarget import collision_surface

        body_surface = collision_surface(avatar, 1.0, 5.0)
        _log("mannequin-collision-surface-built")
        hip_z = float(hip.z)
        waist_z = float(waist.z)
        shoulder_z = 0.5 * (float(shoulder_left.z) + float(shoulder_right.z))
        if waist_z <= hip_z:
            raise RuntimeError("authoritative mannequin waist landmark must be above its hip landmark")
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
        # Keep the authored skirt outside the measured hip section but within the
        # pinned PBD image's 6 mm native contact skin. The unchanged 6 mm body shell
        # preserves the initial/final clearance gate while allowing native contacts
        # to support the free skirt; rest-shape prestrain remains a separate input.
        radius_x = max(
            150.0,
            max(abs(float(vertex[0]) - center_x) for vertex in hip_slice)
            + SKIRT_HEM_BODY_STANDOFF_X_MM,
        )
        hip_min_y = min(float(vertex[1]) for vertex in hip_slice)
        hip_max_y = max(float(vertex[1]) for vertex in hip_slice)
        waist_half_depth = 0.5 * (hip_max_y - hip_min_y)
        radius_y = max(100.0, waist_half_depth + SKIRT_BODY_CLEARANCE_MM)
        # Place the waistband between the measured high hip and natural waist.
        # The hip remains below the band as the retaining anatomical flare; the
        # original 6 mm shell floor still governs each support facet.
        waistband_top_z = waist_z
        waistband_bottom_z = waistband_top_z - WAISTBAND_HEIGHT_MM
        skirt_top_z = waistband_bottom_z

        # Sample both the hip retaining section and six heights throughout the
        # waist-positioned band. Every section uses triangle/plane intersections
        # from the exact active collision mesh, not a global ellipse approximation.
        section_measurements = {}
        section_samples = {}
        section_reference_offsets = (-40.0, -20.0, 0.0, 20.0, 40.0, 60.0, 80.0, 100.0, 120.0)
        band_profile_offsets = (0.0, 20.0, 40.0, 60.0, 80.0, 100.0)
        section_keys = {
            int(round(hip_z + offset)) for offset in section_reference_offsets
        }
        section_keys.update(
            int(round(waistband_bottom_z + offset)) for offset in band_profile_offsets
        )
        section_keys.add(int(round(hip_z)))
        section_offsets = tuple(round(key - hip_z, 3) for key in sorted(section_keys))
        for section_key in sorted(section_keys):
            section_z_mm = float(section_key)
            section_vertices = sample_surface_cross_section(
                body_surface.vertices,
                body_surface.triangles,
                center_x_mm=center_x,
                center_z_mm=section_z_mm,
                half_width_mm=torso_x_limit,
            )
            if section_vertices:
                section_xs = [float(vertex[0]) - center_x for vertex in section_vertices]
                section_ys = [float(vertex[1]) for vertex in section_vertices]
                section_zs = [float(vertex[2]) for vertex in section_vertices]
                section_metrics = {
                    "sample_count": len(section_vertices),
                    "sampling_method": "triangle-plane-intersection",
                    "x_radius_mm": round(max(abs(value) for value in section_xs), 3),
                    "y_front_mm": round(min(section_ys), 3),
                    "y_back_mm": round(max(section_ys), 3),
                    "y_center_mm": round(0.5 * (min(section_ys) + max(section_ys)), 3),
                    "z_bounds_mm": [round(min(section_zs), 3), round(max(section_zs), 3)],
                }
            else:
                section_metrics = {"sample_count": 0}
            section_key = int(round(section_z_mm))
            section_measurements[section_key] = section_metrics
            section_samples[section_key] = tuple(section_vertices)
            _log(
                "layered-avatar-cross-section "
                + json.dumps(
                    {"center_z_mm": section_z_mm, **section_metrics},
                    sort_keys=True,
                )
            )

        band_profile_sections = tuple(
            (
                float(int(round(waistband_bottom_z + offset))),
                section_measurements[int(round(waistband_bottom_z + offset))],
                section_samples[int(round(waistband_bottom_z + offset))],
            )
            for offset in band_profile_offsets
        )
        insufficient_sections = [
            int(round(section_z_mm))
            for section_z_mm, metrics, _points in band_profile_sections
            if int(metrics.get("sample_count", 0)) < MINIMUM_WAISTBAND_SECTION_SAMPLES
        ]
        if insufficient_sections:
            raise RuntimeError(
                "waistband anatomical profile sections have too few body samples: "
                + repr(insufficient_sections)
            )
        bottom_section = section_measurements[int(round(waistband_bottom_z))]
        top_section = section_measurements[int(round(waistband_top_z))]
        band_center_values = [
            float(metrics["y_center_mm"]) for _, metrics, _points in band_profile_sections
        ]
        center_y = 0.5 * (min(band_center_values) + max(band_center_values))
        band_center_half_range_mm = 0.5 * (max(band_center_values) - min(band_center_values))

        # Build each 12-facet section from the measured mesh support lines. The
        # placement margin stays above the unchanged six-millimetre body-clearance
        # floor and follows the actual front/back and side profile.
        waistband_section_clearance_mm = (
            SKIRT_BODY_CLEARANCE_MM + WAISTBAND_BODY_CLEARANCE_X_EXTRA_MM
        )
        bottom_section_points = section_samples[int(round(waistband_bottom_z))]
        top_section_points = section_samples[int(round(waistband_top_z))]
        waistband_bottom_vertices_xy = circumscribed_section_vertices(
            bottom_section_points,
            segment_count=RING_SEGMENT_COUNT,
            clearance_mm=waistband_section_clearance_mm,
        )
        waistband_top_vertices_xy = circumscribed_section_vertices(
            top_section_points,
            segment_count=RING_SEGMENT_COUNT,
            clearance_mm=waistband_section_clearance_mm,
        )

        def _profile_clearance_records(
            bottom_vertices: Sequence[Sequence[float]],
            top_vertices: Sequence[Sequence[float]],
        ) -> tuple[float, list[JsonObject]]:
            """Measure every support facet through the measured waistband heights."""
            angle_step = 2.0 * math.pi / RING_SEGMENT_COUNT
            records: list[JsonObject] = []
            minimum_clearance = math.inf
            for section_z_mm, _metrics, section_points in band_profile_sections:
                fraction = (section_z_mm - waistband_bottom_z) / WAISTBAND_HEIGHT_MM
                facet_clearances = []
                for facet_index in range(RING_SEGMENT_COUNT):
                    normal_angle = -0.5 * math.pi + (facet_index + 0.5) * angle_step
                    normal_x = math.cos(normal_angle)
                    normal_y = math.sin(normal_angle)
                    bottom_support = max(
                        float(point[0]) * normal_x + float(point[1]) * normal_y
                        for point in bottom_vertices
                    )
                    top_support = max(
                        float(point[0]) * normal_x + float(point[1]) * normal_y
                        for point in top_vertices
                    )
                    body_support = max(
                        float(point[0]) * normal_x + float(point[1]) * normal_y
                        for point in section_points
                    )
                    interpolated_support = bottom_support + fraction * (
                        top_support - bottom_support
                    )
                    facet_clearances.append(interpolated_support - body_support)
                section_minimum = min(facet_clearances)
                minimum_clearance = min(minimum_clearance, section_minimum)
                records.append(
                    {
                        "z_mm": float(section_z_mm),
                        "minimum_facet_clearance_mm": round(section_minimum, 4),
                        "facet_clearances_mm": [round(value, 4) for value in facet_clearances],
                    }
                )
            return minimum_clearance, records

        minimum_profile_clearance_mm, waistband_profile_clearances = _profile_clearance_records(
            waistband_bottom_vertices_xy,
            waistband_top_vertices_xy,
        )
        profile_correction_mm = max(
            0.0,
            SKIRT_BODY_CLEARANCE_MM - minimum_profile_clearance_mm,
        )
        if profile_correction_mm > 0.0:
            waistband_section_clearance_mm += profile_correction_mm
            waistband_bottom_vertices_xy = circumscribed_section_vertices(
                bottom_section_points,
                segment_count=RING_SEGMENT_COUNT,
                clearance_mm=waistband_section_clearance_mm,
            )
            waistband_top_vertices_xy = circumscribed_section_vertices(
                top_section_points,
                segment_count=RING_SEGMENT_COUNT,
                clearance_mm=waistband_section_clearance_mm,
            )
            minimum_profile_clearance_mm, waistband_profile_clearances = _profile_clearance_records(
                waistband_bottom_vertices_xy,
                waistband_top_vertices_xy,
            )
        if minimum_profile_clearance_mm < SKIRT_BODY_CLEARANCE_MM - 1e-6:
            raise RuntimeError(
                "measured waistband support polygon falls below the mannequin clearance: "
                + json.dumps(waistband_profile_clearances, sort_keys=True)
            )

        waistband_bottom_radius_x_mm = max(
            abs(float(point[0]) - center_x) for point in waistband_bottom_vertices_xy
        )
        waistband_bottom_radius_y_mm = max(
            abs(float(point[1]) - center_y) for point in waistband_bottom_vertices_xy
        )
        waistband_top_radius_x_mm = max(
            abs(float(point[0]) - center_x) for point in waistband_top_vertices_xy
        )
        waistband_top_radius_y_mm = max(
            abs(float(point[1]) - center_y) for point in waistband_top_vertices_xy
        )
        waistband_x_clearance_mm = waistband_section_clearance_mm
        waistband_y_clearance_mm = waistband_section_clearance_mm
        _log(
            "waistband-support-polygon "
            + json.dumps(
                {
                    "facet_count": RING_SEGMENT_COUNT,
                    "measured_section_offsets_mm": list(band_profile_offsets),
                    "section_clearance_mm": waistband_section_clearance_mm,
                    "profile_correction_mm": profile_correction_mm,
                    "minimum_profile_clearance_mm": minimum_profile_clearance_mm,
                },
                sort_keys=True,
            )
        )
        _log(
            "waistband-support-profile-clearances "
            + json.dumps(waistband_profile_clearances, sort_keys=True)
        )

        # The unpinned shirt hem starts 25 mm above the waistband so gravity
        # can settle it toward the band without letting it slide into the skirt.
        # The garment-height formula preserves the upper shoulder plane while
        # shortening the free panel by the same measured compensation.
        shirt_bottom_z = waistband_top_z + SHIRT_HEM_START_ABOVE_WAISTBAND_MM
        shirt_torso_reference_z = shoulder_z - SHIRT_TORSO_REFERENCE_BELOW_SHOULDER_MM
        shirt_torso_front_y, shirt_torso_back_y, shirt_torso_sample_count = (
            sample_local_torso_depth(
                body_surface.vertices,
                center_x_mm=center_x,
                center_z_mm=shirt_torso_reference_z,
                half_width_mm=max(80.0, 0.30 * shoulder_width),
                half_height_mm=SHIRT_TORSO_REFERENCE_HALF_HEIGHT_MM,
                minimum_samples=50,
            )
        )
        shoulder_reference_front_y, shoulder_reference_back_y, shoulder_reference_sample_count = (
            sample_local_torso_depth(
                body_surface.vertices,
                center_x_mm=center_x,
                center_z_mm=shoulder_z + 10.0,
                half_width_mm=max(80.0, 0.30 * shoulder_width),
                half_height_mm=22.0,
                minimum_samples=50,
            )
        )
        _log(
            "shirt-shoulder-reference-depth "
            + json.dumps(
                {
                    "current_reference_z_mm": shirt_torso_reference_z,
                    "current_front_y_mm": shirt_torso_front_y,
                    "current_back_y_mm": shirt_torso_back_y,
                    "current_sample_count": shirt_torso_sample_count,
                    "shoulder_reference_z_mm": shoulder_z + 10.0,
                    "shoulder_front_y_mm": shoulder_reference_front_y,
                    "shoulder_back_y_mm": shoulder_reference_back_y,
                    "shoulder_sample_count": shoulder_reference_sample_count,
                },
                sort_keys=True,
            )
        )
        shirt_clearance = SHIRT_BODY_CLEARANCE_MM
        shirt_front_y = shirt_torso_front_y - shirt_clearance
        shirt_back_y = shirt_torso_back_y + shirt_clearance
        shirt_midplane_y = 0.5 * (shirt_front_y + shirt_back_y)

        waistband_surface_front_y = min(float(point[1]) for point in waistband_top_vertices_xy)
        waistband_surface_back_y = max(float(point[1]) for point in waistband_top_vertices_xy)
        shirt_hem_front_y, shirt_hem_back_y = outer_shell_front_back_targets(
            waistband_surface_front_y,
            waistband_surface_back_y,
            SHIRT_WAISTBAND_INITIAL_Y_GAP_MM,
        )
        shirt_waistband_front_initial_y_gap_mm = waistband_surface_front_y - shirt_hem_front_y
        shirt_waistband_back_initial_y_gap_mm = shirt_hem_back_y - waistband_surface_back_y
        if not (
            math.isclose(
                shirt_waistband_front_initial_y_gap_mm,
                SHIRT_WAISTBAND_INITIAL_Y_GAP_MM,
                abs_tol=1e-6,
            )
            and math.isclose(
                shirt_waistband_back_initial_y_gap_mm,
                SHIRT_WAISTBAND_INITIAL_Y_GAP_MM,
                abs_tol=1e-6,
            )
            and 0.0 < SHIRT_WAISTBAND_INITIAL_Y_GAP_MM < INTER_GARMENT_CLEARANCE_MM
        ):
            raise RuntimeError(
                "shirt hem must start with a positive lateral gap below the requested "
                "inter-garment clearance so PBD projects the independent groups: "
                "front=%.3f mm back=%.3f mm"
                % (shirt_waistband_front_initial_y_gap_mm, shirt_waistband_back_initial_y_gap_mm)
            )

        shirt_front_panel_base_y, shirt_front_depth_slope = panel_depth_profile_placement_y(
            shirt_hem_front_y,
            shirt_bottom_z,
            shirt_front_y,
            shirt_torso_reference_z,
            shirt_bottom_z,
        )
        shirt_back_panel_base_y, shirt_back_depth_slope = panel_depth_profile_placement_y(
            shirt_hem_back_y,
            shirt_bottom_z,
            shirt_back_y,
            shirt_torso_reference_z,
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
                    "support_z_mm": shirt_torso_reference_z,
                    "hip_slice_front_y_mm": hip_min_y,
                    "hip_slice_back_y_mm": hip_max_y,
                    "torso_reference_slice_front_y_mm": shirt_torso_front_y,
                    "torso_reference_slice_back_y_mm": shirt_torso_back_y,
                    "torso_reference_sample_count": shirt_torso_sample_count,
                    "waistband_surface_front_y_mm": waistband_surface_front_y,
                    "waistband_surface_back_y_mm": waistband_surface_back_y,
                    "shirt_hem_front_y_mm": shirt_hem_front_y,
                    "shirt_hem_back_y_mm": shirt_hem_back_y,
                    "front_panel_base_y_mm": shirt_front_panel_base_y,
                    "back_panel_base_y_mm": shirt_back_panel_base_y,
                    "front_depth_slope_mm_per_mm": shirt_front_depth_slope,
                    "back_depth_slope_mm_per_mm": shirt_back_depth_slope,
                    "front_torso_reference_y_mm": shirt_front_y,
                    "back_torso_reference_y_mm": shirt_back_y,
                    "waistband_center_y_mm": center_y,
                    "waistband_radius_y_mm": waistband_bottom_radius_y_mm,
                    "waistband_bottom_radius_x_mm": waistband_bottom_radius_x_mm,
                    "waistband_bottom_radius_y_mm": waistband_bottom_radius_y_mm,
                    "waistband_top_radius_x_mm": waistband_top_radius_x_mm,
                    "waistband_top_radius_y_mm": waistband_top_radius_y_mm,
                    "waistband_bottom_section_mm": bottom_section,
                    "waistband_top_section_mm": top_section,
                    "front_initial_y_gap_mm": shirt_waistband_front_initial_y_gap_mm,
                    "back_initial_y_gap_mm": shirt_waistband_back_initial_y_gap_mm,
                },
                sort_keys=True,
            )
        )
        _log(
            "shirt-waistband-layer-alignment "
            + json.dumps(
                {
                    "hip_slice_center_y_mm": hip_center_y,
                    "shirt_torso_midplane_y_mm": shirt_midplane_y,
                    "shirt_hem_midplane_y_mm": 0.5 * (shirt_hem_front_y + shirt_hem_back_y),
                    "waistband_center_y_mm": center_y,
                    "waistband_bottom_section_mm": bottom_section,
                    "waistband_top_section_mm": top_section,
                    "front_initial_y_gap_mm": shirt_waistband_front_initial_y_gap_mm,
                    "back_initial_y_gap_mm": shirt_waistband_back_initial_y_gap_mm,
                    "waistband_body_clearance_x_mm": waistband_x_clearance_mm,
                    "waistband_body_clearance_y_mm": waistband_y_clearance_mm,
                    "waistband_center_half_range_mm": band_center_half_range_mm,
                    "requested_inter_garment_clearance_mm": INTER_GARMENT_CLEARANCE_MM,
                    "initial_front_y_gap_mm": shirt_waistband_front_initial_y_gap_mm,
                    "initial_back_y_gap_mm": shirt_waistband_back_initial_y_gap_mm,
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
                        "waist": [float(waist.x), float(waist.y), float(waist.z)],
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
                    "shirt_torso_reference_z_mm": shirt_torso_reference_z,
                    "shirt_torso_depth_y_mm": [
                        shirt_torso_front_y,
                        shirt_torso_back_y,
                    ],
                    "shirt_torso_sample_count": shirt_torso_sample_count,
                    "hip_slice_reference_radii_mm": [radius_x, radius_y],
                    "hip_slice_center_y_mm": hip_center_y,
                    "skirt_center_y_mm": center_y,
                    "shoulder_width_mm": shoulder_width,
                    "hip_z_mm": hip_z,
                    "shoulder_z_mm": shoulder_z,
                },
                sort_keys=True,
            )
        )

        skirt_bottom_z = hip_z - 520.0
        hip_section_points = section_samples[int(round(hip_z))]
        skirt_bottom_vertices_xy = circumscribed_section_vertices(
            hip_section_points,
            segment_count=RING_SEGMENT_COUNT,
            clearance_mm=waistband_section_clearance_mm + SKIRT_HEM_FLARE_MM,
        )
        skirt = _make_ring_from_sections(
            doc,
            "Skirt",
            skirt_bottom_vertices_xy,
            skirt_bottom_z,
            waistband_bottom_vertices_xy,
            skirt_top_z,
        )
        skirt_seams = _sew_ring(doc, "Skirt", skirt)

        waistband_bottom_z = skirt_top_z
        waistband_height = WAISTBAND_HEIGHT_MM
        waistband = _make_ring_from_sections(
            doc,
            "Waistband",
            waistband_bottom_vertices_xy,
            waistband_bottom_z,
            waistband_top_vertices_xy,
            waistband_bottom_z + waistband_height,
        )
        waistband_seams = _sew_ring(doc, "Waistband", waistband)
        skirt_pieces = list(skirt.values())
        waistband_pieces = list(waistband.values())
        waistband_join_seams = [
            _add_seam(
                doc,
                skirt[segment_key],
                SEAM_TOP_EDGE,
                waistband[segment_key],
                SEAM_BOTTOM_EDGE,
                "Skirt-Waistband-%02d" % index,
                reversed_b=True,
                stitch_group="SkirtAssembly",
                kind="plain",
            )
            for index, segment_key in enumerate(sorted(skirt))
        ]

        # Use the same shaped front/back torso patterns as the canonical tunic
        # audit instead of a four-sided rectangular tube. The open neckline and
        # armholes are retained as authored Sketcher arcs and semantic edges.
        shirt_panel_width = max(
            420.0,
            (shoulder_width + 40.0) / SHIRT_SHOULDER_EDGE_RATIO,
        )
        shirt_hem_width = max(480.0, shirt_panel_width + 10.0)
        shirt_garment_height = (shoulder_z - shirt_bottom_z + SHIRT_SHOULDER_HEADROOM_MM) / 0.94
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

        def measure_surface_sample(
            placement: App.Placement,
            evaluator: Callable[[float], App.Vector],
            parameter: float,
        ) -> tuple[tuple[float, float, float], tuple[float, float, float], float]:
            """Map one Sketcher curve sample to world space and its nearest mannequin surface.

            Args:
                placement: Native placement of the shirt pattern panel.
                evaluator: Native curve evaluator for the selected Sketcher edge.
                parameter: Curve parameter to evaluate.

            Returns:
                World point, nearest mannequin point, and their distance in millimetres.

            Raises:
                AttributeError: If the evaluator cannot map a point into world coordinates.
                ValueError: If the resulting coordinates are invalid for distance measurement.
            """
            local_point = evaluator(parameter)
            world_point = placement.multVec(local_point)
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
            return world, nearest_point, math.dist(world, nearest_point)

        underarm_records = []
        shoulder_records = []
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
                    world, nearest_point, surface_distance = measure_surface_sample(
                        piece.Placement,
                        evaluator,
                        parameter,
                    )
                    underarm_records.append(
                        {
                            "panel": panel_side,
                            "arm_side": arm_side,
                            "world_mm": world,
                            "nearest_mannequin_point_mm": nearest_point,
                            "nearest_surface_distance_mm": surface_distance,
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
            for edge_index, shoulder_side in ((3, "right"), (5, "left")):
                try:
                    curve = piece.Sketch.Geometry[edge_index]
                    first_parameter = float(
                        curve.FirstParameter()
                        if callable(curve.FirstParameter)
                        else curve.FirstParameter
                    )
                    last_parameter = float(
                        curve.LastParameter()
                        if callable(curve.LastParameter)
                        else curve.LastParameter
                    )
                    evaluator = getattr(curve, "valueAt", None)
                    if not callable(evaluator):
                        evaluator = getattr(curve, "value", None)
                    if not callable(evaluator):
                        raise AttributeError("native shoulder curve has no valueAt/value evaluator")
                    for sample_name, parameter in (
                        ("first", first_parameter),
                        ("midpoint", 0.5 * (first_parameter + last_parameter)),
                        ("last", last_parameter),
                    ):
                        world, nearest_point, surface_distance = measure_surface_sample(
                            piece.Placement,
                            evaluator,
                            parameter,
                        )
                        shoulder_records.append(
                            {
                                "panel": panel_side,
                                "shoulder_side": shoulder_side,
                                "edge_index": edge_index,
                                "sample": sample_name,
                                "world_mm": world,
                                "nearest_mannequin_point_mm": nearest_point,
                                "nearest_surface_distance_mm": surface_distance,
                            }
                        )
                except (AttributeError, IndexError, TypeError, ValueError, RuntimeError) as exc:
                    shoulder_records.append(
                        {
                            "panel": panel_side,
                            "shoulder_side": shoulder_side,
                            "edge_index": edge_index,
                            "diagnostic_error": str(exc),
                        }
                    )
        _log("shirt-armhole-world-diagnostics=" + json.dumps(underarm_records, sort_keys=True))
        _log("shirt-shoulder-world-diagnostics=" + json.dumps(shoulder_records, sort_keys=True))
        if len(underarm_records) != 4 or any(
            "diagnostic_error" in record for record in underarm_records
        ):
            raise RuntimeError(
                "all four native shirt armhole endpoints must resolve in world space"
            )
        armhole_target_x_by_panel_and_side = {
            (str(record["panel"]), str(record["arm_side"])): float(record["world_mm"][0])
            for record in underarm_records
            if len(record.get("world_mm", ())) == 3
        }
        expected_armhole_target_keys = {
            (panel_side, arm_side)
            for panel_side in ("front", "back")
            for arm_side in ("left", "right")
        }
        if set(armhole_target_x_by_panel_and_side) != expected_armhole_target_keys:
            raise RuntimeError("native armhole endpoint X targets are incomplete")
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
            "garment_height_mm=%.3f shoulder_headroom_mm=%.3f "
            "front_y_mm=%.3f back_y_mm=%.3f clearance_mm=%.3f "
            "torso_depth_samples=%d open_armholes=2"
            % (
                shirt_panel_width,
                shirt_hem_width,
                shirt_garment_height,
                0.94 * shirt_garment_height - (shoulder_z - shirt_bottom_z),
                shirt_front_y,
                shirt_back_y,
                shirt_clearance,
                shirt_torso_sample_count,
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

        pieces = [shirt["front"], shirt["back"]] + skirt_pieces + waistband_pieces
        expected_ids = {str(piece.PieceId) for piece in pieces}
        if len(pieces) != MINIMUM_PIECES or len(expected_ids) != MINIMUM_PIECES:
            raise RuntimeError(
                "outfit fixture has an incomplete or duplicate native PatternPiece inventory"
            )
        scene.ClothPieces = pieces
        scene.GarmentGroups = [
            "shirt|" + str(piece.PieceId) for piece in (shirt["front"], shirt["back"])
        ] + ["skirt|" + str(piece.PieceId) for piece in skirt_pieces + waistband_pieces]
        garment_group_by_piece = {
            entry.split("|", 1)[1]: entry.split("|", 1)[0] for entry in scene.GarmentGroups
        }
        scene.InterClothClearance = INTER_GARMENT_CLEARANCE_MM
        scene.GarmentBodyClearanceByGroup = [
            "shirt|%.1f" % SHIRT_BODY_CLEARANCE_MM,
            "skirt|%.1f" % SKIRT_BODY_CLEARANCE_MM,
        ]
        # Keep all authored vertices at the measured collision-safe placement. A
        # stronger waistband negative ease tests whether firmer hip engagement
        # arrests the observed downward slip without changing solver or friction inputs.
        skirt_assembly_pieces = skirt_pieces + waistband_pieces
        waistband_piece_ids = {str(piece.PieceId) for piece in waistband_pieces}
        scene.GarmentRestShapeEaseByPiece = [
            "%s|%.1f"
            % (
                piece.PieceId,
                WAISTBAND_REST_SHAPE_EASE_MM
                if str(piece.PieceId) in waistband_piece_ids
                else SKIRT_REST_SHAPE_EASE_MM,
            )
            for piece in skirt_assembly_pieces
        ]
        _log(
            "skirt-assembly-rest-shape-ease-mm="
            + json.dumps(scene.GarmentRestShapeEaseByPiece, sort_keys=True)
        )
        scene.QualityPreset = "Fast"
        # The faceted solver keeps 20 mm interior triangles. Twelve narrower
        # skirt/waistband joins retain the same aggregate stitch density.
        scene.ParticleDistance = 20.0
        # The narrowest measured support-polygon joins need at least six distinct
        # particles. Refine only semantic boundaries; interior triangle spacing
        # stays at 20 mm, and the unchanged six-pair acceptance gate remains active.
        scene.BoundaryParticleDistance = 10.0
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
        scene.FabricFriction = LAYERED_OUTFIT_FABRIC_FRICTION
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
            raise RuntimeError("initial faceted outfit build did not produce finite particles")

        base = scene.Proxy._base_or_restore()
        backend = base.backend
        if set(getattr(base, "panel_piece_names", {}).values()) != {
            str(piece.Name) for piece in pieces
        }:
            raise RuntimeError(
                "the solver output lost one or more persistent PatternPiece identities"
            )
        _log_initial_ring_surface_clearance(
            backend,
            base.panel_indices,
            base.panel_piece_names,
        )
        if len(base.seam_stitch_pairs) != MINIMUM_SEAMS:
            raise RuntimeError(
                "expected %d exact solver seam groups, got %d"
                % (MINIMUM_SEAMS, len(base.seam_stitch_pairs))
            )
        if set(base.seam_stitch_pairs) != {
            str(seam.SeamId)
            for seam in (shirt_seams + skirt_seams + waistband_seams + waistband_join_seams)
        }:
            raise RuntimeError(
                "solver stitch provenance does not match the authored seam inventory"
            )
        expected_skirt_waistband_seams = {str(seam.SeamId) for seam in waistband_join_seams}
        skirt_waistband_stitch_pair_counts = {
            seam_id: len(base.seam_stitch_pairs[seam_id])
            for seam_id in sorted(expected_skirt_waistband_seams)
        }
        if len(skirt_waistband_stitch_pair_counts) != RING_SEGMENT_COUNT:
            raise RuntimeError("the skirt/waistband interface must retain every semantic join")
        _log(
            "layered-outfit-mesh-resolution particle-distance-mm=%.1f particles=%d"
            % (float(scene.ParticleDistance), int(scene.ParticleCount))
        )
        _log(
            "waistband-initial-body-clearance-profile="
            + json.dumps(waistband_profile_clearances, sort_keys=True)
        )
        _log(
            "skirt-waistband-stitch-pair-counts="
            + json.dumps(skirt_waistband_stitch_pair_counts, sort_keys=True)
        )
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
        # Every garment panel remains free. Authored seams, gravity and mannequin
        # collision are the only drape constraints.
        import numpy as np

        shirt_piece_names = {str(piece.Name) for piece in shirt.values()}
        skirt_piece_names = {str(piece.Name) for piece in skirt.values()}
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
            raise RuntimeError("shirt panels have no solver particles for free-drape diagnostics")
        shirt_hem_boundary_indices = tuple(
            sorted(
                {
                    int(index)
                    for panel_name, piece_name in base.panel_piece_names.items()
                    if piece_name in shirt_piece_names
                    and len(base.panel_boundary_edges.get(panel_name, ())) > SEAM_BOTTOM_EDGE
                    for index in base.panel_boundary_edges[panel_name][SEAM_BOTTOM_EDGE]
                }
            )
        )
        if len(shirt_hem_boundary_indices) < 6:
            raise RuntimeError("authored shirt hem boundaries have too few unique particles")
        assert_unpinned(
            scene, "initial solver build", log=_log, backend=backend, example="layered outfit"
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
            raise RuntimeError("per-panel motion audit must resolve every garment panel")
        particle_group_by_index: dict[int, str] = {}
        particle_piece_by_index: dict[int, str] = {}
        for spec in panel_motion_specs:
            for particle_index in spec["particle_indices"]:
                particle_index = int(particle_index)
                previous_group = particle_group_by_index.get(particle_index)
                if previous_group is not None and previous_group != str(spec["garment_group"]):
                    raise RuntimeError(
                        "one native cloth particle is mapped to multiple garment groups"
                    )
                particle_group_by_index[particle_index] = str(spec["garment_group"])
                previous_piece = particle_piece_by_index.get(particle_index)
                if previous_piece is not None and previous_piece != str(spec["piece_name"]):
                    raise RuntimeError(
                        "one native cloth particle is mapped to multiple PatternPieces"
                    )
                particle_piece_by_index[particle_index] = str(spec["piece_name"])
        if len(particle_group_by_index) != int(scene.ParticleCount):
            raise RuntimeError(
                "native contact telemetry does not map every cloth particle to one garment group"
            )
        if len(particle_piece_by_index) != int(scene.ParticleCount):
            raise RuntimeError(
                "native contact telemetry does not map every cloth particle to one PatternPiece"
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
        previous_panel_positions = initial_panel_positions.copy()
        previous_seam_max_gaps: dict[str, float] = {}
        for step in DIAGNOSTIC_STEPS:
            is_acceptance_checkpoint = step in CHECKPOINTS[1:]
            scene.Steps = int(step)
            _log("layered-outfit-step-start=%d" % step)
            started = time.perf_counter()
            doc.recompute()
            elapsed_ms = 1000.0 * (time.perf_counter() - started)
            _log("layered-outfit-step-finish=%d elapsed_ms=%.1f" % (step, elapsed_ms))
            _events()
            base = scene.Proxy._base_or_restore()
            backend = base.backend
            native_contacts = native_body_contact_snapshot(
                backend,
                particle_group_by_index,
            )
            if native_contacts.get("available") is not True:
                raise RuntimeError(
                    "native mannequin-contact telemetry is unavailable: "
                    + str(native_contacts.get("reason", "unknown native contact API failure"))
                )
            _log(
                "native-body-contact-step=%d %s"
                % (step, json.dumps(native_contacts, sort_keys=True))
            )
            piece_contacts = native_body_contact_snapshot(backend, particle_piece_by_index)
            if piece_contacts.get("available") is not True:
                raise RuntimeError(
                    "native per-piece mannequin-contact telemetry is unavailable: "
                    + str(piece_contacts.get("reason", "unknown native contact API failure"))
                )
            raw_piece_summaries = piece_contacts.get("group_summaries", {})
            if not isinstance(raw_piece_summaries, Mapping):
                raise RuntimeError("native per-piece contact telemetry has an invalid summary map")
            expected_piece_names = {str(piece.Name) for piece in pieces}
            unknown_piece_names = (
                set(str(name) for name in raw_piece_summaries) - expected_piece_names
            )
            if unknown_piece_names:
                raise RuntimeError(
                    "native per-piece contact telemetry references unknown PatternPieces: "
                    + json.dumps(sorted(unknown_piece_names))
                )
            piece_contact_records = {}
            for piece in pieces:
                piece_name = str(piece.Name)
                summary = raw_piece_summaries.get(piece_name)
                if summary is None:
                    piece_contact_records[piece_name] = {
                        "contact_count": 0,
                        "unique_particle_count": 0,
                        "normal_impulse_sum": 0.0,
                        "maximum_normal_impulse": 0.0,
                        "mean_absolute_tangent_speed_mm_s": 0.0,
                        "maximum_absolute_tangent_speed_mm_s": 0.0,
                    }
                    continue
                if not isinstance(summary, Mapping):
                    raise RuntimeError(
                        "native per-piece contact summary is malformed: " + piece_name
                    )
                piece_contact_records[piece_name] = {
                    "contact_count": int(summary["contact_count"]),
                    "unique_particle_count": int(summary["unique_particle_count"]),
                    "normal_impulse_sum": float(summary["normal_impulse_sum"]),
                    "maximum_normal_impulse": float(summary["maximum_normal_impulse"]),
                    "mean_absolute_tangent_speed_mm_s": float(
                        summary["mean_absolute_tangent_speed_mm_s"]
                    ),
                    "maximum_absolute_tangent_speed_mm_s": float(
                        summary["maximum_absolute_tangent_speed_mm_s"]
                    ),
                }
            _log(
                "native-body-contact-piece-step=%d %s"
                % (step, json.dumps(piece_contact_records, sort_keys=True))
            )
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
            panel_hem_records = []
            for panel_name, panel_piece_name in sorted(base.panel_piece_names.items()):
                if panel_piece_name not in shirt_piece_names:
                    continue
                panel_boundaries = base.panel_boundary_edges.get(panel_name, ())
                if len(panel_boundaries) <= SEAM_BOTTOM_EDGE:
                    continue
                panel_indices = tuple(
                    sorted({int(index) for index in panel_boundaries[SEAM_BOTTOM_EDGE]})
                )
                if not panel_indices:
                    continue
                panel_min, panel_max = boundary_bounds_mm(current_positions, panel_indices)
                panel_hem_records.append(
                    {
                        "panel_name": str(panel_name),
                        "piece_name": str(panel_piece_name),
                        "particle_count": len(panel_indices),
                        "min_mm": list(panel_min),
                        "max_mm": list(panel_max),
                        "drift_mm": max(0.0, waistband_top_z - panel_min[2]),
                    }
                )
            _log(
                "shirt-hem-panel-checkpoint=%d %s"
                % (step, json.dumps(panel_hem_records, sort_keys=True))
            )
            hem_boundary_drift_mm = max(0.0, waistband_top_z - hem_bounds_min[2])
            global_bounds_hem_drop_mm = max(0.0, waistband_top_z - shirt_bounds_min[2])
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
            panel_motion_increment_records = []
            for spec in panel_motion_specs:
                particle_indices = np.asarray(spec["particle_indices"], dtype=np.int64)
                panel_current_positions = current_position_array[particle_indices]
                panel_initial_positions = initial_panel_positions[particle_indices]
                panel_previous_positions = previous_panel_positions[particle_indices]
                displacement_vectors = panel_current_positions - panel_initial_positions
                incremental_vectors = panel_current_positions - panel_previous_positions
                displacements = np.linalg.norm(displacement_vectors, axis=1)
                step_displacements = np.linalg.norm(incremental_vectors, axis=1)
                initial_centroid = np.mean(panel_initial_positions, axis=0)
                previous_centroid = np.mean(panel_previous_positions, axis=0)
                current_centroid = np.mean(panel_current_positions, axis=0)
                panel_bounds_min = np.min(panel_current_positions, axis=0)
                panel_bounds_max = np.max(panel_current_positions, axis=0)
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
                        "mean_absolute_axis_displacement_mm": [
                            round(float(value), 4)
                            for value in np.mean(np.abs(displacement_vectors), axis=0)
                        ],
                        "centroid_delta_world_mm": [
                            round(float(value), 4) for value in current_centroid - initial_centroid
                        ],
                        "bounds_min_world_mm": [
                            round(float(value), 4) for value in panel_bounds_min
                        ],
                        "bounds_max_world_mm": [
                            round(float(value), 4) for value in panel_bounds_max
                        ],
                        "moved_particle_count_1mm": int(np.count_nonzero(displacements >= 1.0)),
                        "moved_particle_count_5mm": int(np.count_nonzero(displacements >= 5.0)),
                    }
                )
                panel_motion_increment_records.append(
                    {
                        "piece_name": spec["piece_name"],
                        "particle_count": int(len(particle_indices)),
                        "mean_incremental_displacement_mm": float(np.mean(step_displacements)),
                        "maximum_incremental_displacement_mm": float(np.max(step_displacements)),
                        "rms_incremental_displacement_mm": float(
                            np.sqrt(np.mean(np.square(step_displacements)))
                        ),
                        "mean_absolute_axis_increment_mm": [
                            round(float(value), 4)
                            for value in np.mean(np.abs(incremental_vectors), axis=0)
                        ],
                        "centroid_increment_world_mm": [
                            round(float(value), 4) for value in current_centroid - previous_centroid
                        ],
                    }
                )
            _log(
                "garment-panel-motion-step=%d %s"
                % (step, json.dumps(panel_motion_records, sort_keys=True))
            )
            _log(
                "garment-panel-motion-increment-step=%d %s"
                % (step, json.dumps(panel_motion_increment_records, sort_keys=True))
            )
            previous_panel_positions = current_position_array.copy()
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
                displaced_panels = [
                    "%s=%.3fmm" % (record["piece_name"], float(record["mean_displacement_mm"]))
                    for record in panel_motion_records
                    if record["role"] in {"skirt_body", "waistband"}
                    and float(record["mean_displacement_mm"])
                    > MAXIMUM_FINAL_SKIRT_PANEL_MEAN_DISPLACEMENT_MM
                ]
                if displaced_panels:
                    raise RuntimeError(
                        "skirt body/waistband panels moved outside the mannequin-retention "
                        "envelope: " + repr(displaced_panels)
                    )
            assert_unpinned(
                scene, "step %d" % step, log=_log, backend=backend, example="layered outfit"
            )
            contact_count = int(scene.InterClothContactCount)
            corrected_particle_count = int(scene.InterClothCorrectedParticleCount)
            contact_observed_so_far = contact_observed_so_far or (
                contact_count > 0 and corrected_particle_count > 0
            )
            if is_acceptance_checkpoint:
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
            current_seam_max_gaps = {
                str(item["seam_id"]): float(item["maximum_gap_mm"]) for item in seam_metrics
            }
            seam_gap_delta_records = [
                {
                    "seam_id": seam_id,
                    "previous_maximum_gap_mm": previous_seam_max_gaps[seam_id],
                    "current_maximum_gap_mm": current_gap,
                    "maximum_gap_delta_mm": current_gap - previous_seam_max_gaps[seam_id],
                }
                for seam_id, current_gap in sorted(current_seam_max_gaps.items())
                if seam_id in previous_seam_max_gaps
            ]
            _log(
                "seam-gap-delta-step=%d %s"
                % (step, json.dumps(seam_gap_delta_records, sort_keys=True))
            )
            previous_seam_max_gaps = current_seam_max_gaps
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
            if is_acceptance_checkpoint and max_seam_gap > seam_gap_limit:
                raise RuntimeError(
                    "authored multi-panel seams diverged to %.3f mm "
                    "(limit %.3f mm) at step %d" % (max_seam_gap, seam_gap_limit, step)
                )
            body_metrics: JsonObject | None = None
            if is_acceptance_checkpoint:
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
            elif is_acceptance_checkpoint:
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
            if is_acceptance_checkpoint:
                assert body_metrics is not None
                checkpoint = {
                    "step": int(step),
                    "elapsed_ms": round(elapsed_ms, 3),
                    "finite": bool(scene.FiniteState),
                    "contact_count": contact_count,
                    "corrected_particle_count": corrected_particle_count,
                    "contact_observed_so_far": contact_observed_so_far,
                    "pin_count": 0,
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
            else:
                _log(
                    "diagnostic-sample=%d particles=%d contact_count=%d "
                    "seam_gap_mm=%.4f elapsed_ms=%.1f"
                    % (
                        step,
                        int(scene.ParticleCount),
                        int(len(piece_contacts.get("group_summaries", {}))),
                        max_seam_gap,
                        elapsed_ms,
                    )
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
        saved_rest_shape_ease_by_piece = tuple(
            str(value) for value in scene.GarmentRestShapeEaseByPiece
        )
        saved_fabric_friction = float(scene.FabricFriction)
        saved_boundary_particle_distance = float(scene.BoundaryParticleDistance)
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
                "piece_ids": [str(shirt["front"].PieceId), str(shirt["back"].PieceId)],
                "independent_of": ["skirt"],
            },
            {
                "id": "skirt",
                "piece_ids": [str(piece.PieceId) for piece in skirt_pieces + waistband_pieces],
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
        if (
            tuple(str(value) for value in scene.GarmentRestShapeEaseByPiece)
            != saved_rest_shape_ease_by_piece
        ):
            raise RuntimeError("garment rest-shape ease did not survive save/reload")
        if abs(float(scene.InterClothClearance) - INTER_GARMENT_CLEARANCE_MM) > 1e-9:
            raise RuntimeError("inter-cloth clearance did not survive save/reload")

        if abs(float(scene.FabricFriction) - saved_fabric_friction) > 1e-9:
            raise RuntimeError("mannequin contact friction did not survive save/reload")
        if abs(float(scene.BoundaryParticleDistance) - saved_boundary_particle_distance) > 1e-9:
            raise RuntimeError("boundary particle spacing did not survive save/reload")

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
        # ContactCount is per-step telemetry, not an activation flag. A clear
        # post-restore frame can legitimately have zero candidate pairs; the saved
        # garment groups and clearance above are the persistent inter-cloth config.
        _log(
            "save-reload-inter-cloth-config=passed groups=%d clearance_mm=%.3f "
            "post_restore_contacts=%d"
            % (
                len(scene.GarmentGroups),
                float(scene.InterClothClearance),
                int(scene.InterClothContactCount),
            )
        )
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
        assert_unpinned(
            scene, "save/reload", log=_log, backend=reloaded_backend, example="layered outfit"
        )
        if abs(float(reloaded_backend.friction_coefficient) - saved_fabric_friction) > 1e-9:
            raise RuntimeError(
                "reloaded PBD backend did not use the saved mannequin contact friction"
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
            "schema_version": 8,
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
                    "Shaped front/back tunic panels layered over a flared twelve-facet skirt "
                    "and waistband; twenty-six panels in two independent groups"
                ),
                "piece_count": len(scene.ClothPieces),
                "seam_count": len(reloaded_base.seam_stitch_pairs),
                "garment_group_count": len({entry.split("|", 1)[0] for entry in saved_groups}),
                "piece_ids": list(saved_piece_ids),
                "garment_groups": list(saved_groups),
                "inter_cloth_clearance_mm": float(scene.InterClothClearance),
                "body_clearance_by_group_mm": saved_body_clearance_by_group,
                "rest_shape_ease_by_piece_mm": list(saved_rest_shape_ease_by_piece),
                "garment_group_colors": {
                    "shirt": [0.10, 0.34, 0.78],
                    "skirt": [0.88, 0.34, 0.08],
                },
                "vertical_layer_interfaces": _vertical_layer_interface_record(
                    skirt_top_z,
                    waistband_bottom_z,
                    waistband_top_z,
                    shirt_bottom_z,
                    INTER_GARMENT_CLEARANCE_MM,
                    shirt_waistband_front_initial_y_gap_mm,
                    shirt_waistband_back_initial_y_gap_mm,
                ),
                "particle_distance_mm": float(scene.ParticleDistance),
                "boundary_particle_distance_mm": float(scene.BoundaryParticleDistance),
                "mannequin_contact_friction_coefficient": float(scene.FabricFriction),
                "pin_constraints": {"mode": str(scene.PinMode), "count": 0},
                "shirt_armhole_endpoints": underarm_records,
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
                "rest_shape_ease_by_piece_mm": list(saved_rest_shape_ease_by_piece),
                "mannequin_contact_friction_coefficient": float(scene.FabricFriction),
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
                    INTER_GARMENT_CLEARANCE_MM,
                    shirt_waistband_front_initial_y_gap_mm,
                    shirt_waistband_back_initial_y_gap_mm,
                ),
                "particle_distance_mm": float(scene.ParticleDistance),
                "boundary_particle_distance_mm": float(scene.BoundaryParticleDistance),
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
                "rest_shape_ease_by_piece_preserved": True,
                "mannequin_contact_friction_preserved": True,
                "boundary_particle_distance_preserved": True,
                "contact_rebuilt_after_reload": True,
                "pin_free_configuration_preserved": True,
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
