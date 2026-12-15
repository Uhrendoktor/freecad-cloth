# Copyright (C) 2026 FreeCAD Cloth contributors
"""Independent regression tests for layered outfit artifact validation."""

import json
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from tools.ci.validate_layered_outfit import (
    EXPECTED_PIECES,
    EXPECTED_SEAMS,
    MAXIMUM_FINAL_SKIRT_PANEL_MEAN_DISPLACEMENT_MM,
    RING_SEGMENT_COUNT,
    validate_manifest,
)

IMAGE_WIDTH = 960
IMAGE_HEIGHT = 720


def test_standalone_manifest_validator_bootstraps_repository_support_imports() -> None:
    """Keep direct CI execution able to import the shared screenshot validator."""
    validator = (
        Path(__file__).resolve().parents[1] / "tools" / "ci" / "validate_layered_outfit.py"
    ).read_text(encoding="utf-8")
    assert "from tools.ci.repository_paths import add_repository_root" in validator
    assert "from repository_paths import add_repository_root" in validator
    assert "add_repository_root(__file__)" in validator
    assert validator.index("add_repository_root(__file__)") < validator.index(
        "from freecad_cloth.common.JsonTypes import JsonObject, JsonValue"
    )
    assert "from tests.support.visual_capture_validation import validate_png_capture" in validator


def _write_png(path: Path, *, blank: bool = False) -> None:
    """Create a valid deterministic image for validator infrastructure tests."""
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (IMAGE_WIDTH, IMAGE_HEIGHT), "white")
    if not blank:
        draw = ImageDraw.Draw(image)
        draw.rectangle((120, 100, 840, 620), outline=(30, 60, 90), width=10)
        draw.line((120, 360, 840, 360), fill=(160, 30, 80), width=12)
        draw.line((480, 100, 480, 620), fill=(20, 130, 70), width=12)
    image.save(path, format="PNG")


def _valid_artifact(root: Path) -> Path:
    """Write a shaped shirt and faceted skirt/waistband artifact."""
    (root / "layered-outfit.FCStd").write_bytes(b"native-freecad-document-fixture")
    image_records = []
    image_inventory = (
        ("step-000-axonometric.png", "initial shaped layered outfit"),
        ("step-005-axonometric.png", "layered outfit motion at step 5"),
        ("step-015-axonometric.png", "layered outfit motion at step 15"),
        *(
            ("final-six-view/step-060-%s.png" % side, side)
            for side in ("front", "rear", "right", "left", "top", "bottom")
        ),
        *(
            ("final-group-view/step-015-shirt-only-%s.png" % side, "shirt-only-" + side)
            for side in ("front", "rear", "right")
        ),
        *(
            ("final-group-view/step-015-skirt-only-%s.png" % side, "skirt-only-" + side)
            for side in ("front", "rear", "right")
        ),
    )
    for relative_path, label in image_inventory:
        image_path = root / relative_path
        _write_png(image_path)
        image_records.append(
            {
                "file": relative_path,
                "label": label,
                "width": IMAGE_WIDTH,
                "height": IMAGE_HEIGHT,
                "nonwhite_pixels": 20000,
                "distinct_rgb": 4,
            }
        )

    piece_ids = ["piece-%02d" % index for index in range(EXPECTED_PIECES)]
    panel_names = (
        "Shirt Front",
        "Shirt Back",
        *("Skirt Segment %02d" % index for index in range(RING_SEGMENT_COUNT)),
        *("Waistband Segment %02d" % index for index in range(RING_SEGMENT_COUNT)),
    )
    assignments = [
        ("shirt" if index < 2 else "skirt") + "|" + piece_id
        for index, piece_id in enumerate(piece_ids)
    ]
    skirt_start = 2
    waistband_start = skirt_start + RING_SEGMENT_COUNT
    seam_edge_links = (
        (0, 1, 1, 1),
        (0, 3, 1, 3),
        (0, 5, 1, 5),
        (0, 7, 1, 7),
        *(
            (skirt_start + index, 1, skirt_start + (index + 1) % RING_SEGMENT_COUNT, 3)
            for index in range(RING_SEGMENT_COUNT)
        ),
        *(
            (
                waistband_start + index,
                1,
                waistband_start + (index + 1) % RING_SEGMENT_COUNT,
                3,
            )
            for index in range(RING_SEGMENT_COUNT)
        ),
        *(
            (skirt_start + index, 2, waistband_start + index, 0)
            for index in range(RING_SEGMENT_COUNT)
        ),
    )
    seams = []
    for index, (piece_a_index, edge_a, piece_b_index, edge_b) in enumerate(seam_edge_links):
        piece_a_id = piece_ids[piece_a_index]
        piece_b_id = piece_ids[piece_b_index]
        seams.append(
            {
                "seam_id": "seam-%02d" % index,
                "piece_a_id": piece_a_id,
                "piece_b_id": piece_b_id,
                "edge_a_id": piece_a_id + ":e%d" % edge_a,
                "edge_b_id": piece_b_id + ":e%d" % edge_b,
                "start_a": 0.0,
                "end_a": 1.0,
                "start_b": 0.0,
                "end_b": 1.0,
                "reversed_b": index >= 4,
                "alignment": "uniform",
                "stitch_group": "garment-assembly",
                "kind": "plain",
                "status": "Valid",
                "stitch_pair_count": 8,
                "maximum_gap_mm": 0.2,
                "mean_gap_mm": 0.1,
            }
        )
    panel_motion = [
        {
            "panel_name": "DrapePanel%d" % index,
            "piece_id": piece_ids[index],
            "piece_name": panel_names[index],
            "garment_group": "shirt" if index < 2 else "skirt",
            "role": (
                "shirt"
                if index < 2
                else "skirt_body"
                if index < 2 + RING_SEGMENT_COUNT
                else "waistband"
            ),
            "particle_count": 50,
            "maximum_displacement_mm": 2.0,
            "mean_displacement_mm": 1.5,
            "rms_displacement_mm": 1.6,
            "moved_particle_count_1mm": 20,
            "moved_particle_count_5mm": 0,
        }
        for index in range(EXPECTED_PIECES)
    ]
    checkpoints = [
        {
            "step": step,
            "elapsed_ms": 100.0,
            "finite": True,
            "contact_count": 0 if step == 60 else 24,
            "corrected_particle_count": 0 if step == 60 else 32,
            "contact_observed_so_far": True,
            "pin_count": 0,
            "remaining_contact_count": 0,
            "max_penetration_before_mm": 1.0,
            "residual_penetration_mm": 0.0,
            "max_seam_gap_mm": 0.2,
            "shirt_fit": {
                "top_drop_mm": 0.0,
                "hem_drift_mm": 0.0,
                "bounds_min_mm": [-100.0, -100.0, 980.0],
                "bounds_max_mm": [100.0, 100.0, 1340.0],
                "vertical_span_mm": 360.0,
                "vertical_span_ratio": 0.9,
                "top_above_shoulder_mm": -7.5,
                "bottom_above_hip_mm": 60.0,
                "particle_count": 1426,
            },
            "panel_motion": panel_motion,
            "body": {
                "inside_particle_count": 0,
                "minimum_unsigned_clearance_mm": 18.0,
            },
            "seams": seams,
            "images": [],
        }
        for step in (5, 15, 60)
    ]
    pieces_scene = []
    for index, piece_id in enumerate(piece_ids):
        group_id = "shirt" if index < 2 else "skirt"
        world_min_z, world_max_z = (
            (110.0, 250.0)
            if index < 2
            else (0.0, 10.0)
            if index < 2 + RING_SEGMENT_COUNT
            else (10.0, 110.0)
        )
        edge_count = 8 if group_id == "shirt" else 4
        semantic_ids = [piece_id + ":e%d" % edge for edge in range(edge_count)]
        boundaries = [
            {
                "id": semantic_ids[edge],
                "kind": "arc" if group_id == "shirt" and edge in (2, 4, 6) else "line",
                "length_mm": 100.0,
                "samples_local_mm": [[0.0, 0.0, 0.0], [100.0, 0.0, 0.0]],
            }
            for edge in range(edge_count)
        ]
        pieces_scene.append(
            {
                "piece_id": piece_id,
                "name": panel_names[index],
                "garment_group": group_id,
                "solver_panel_id": "DrapePanel%d" % index,
                "local_to_world": {
                    "translation_mm": [float(index), 0.0, world_min_z],
                    "rotation_quaternion_xyzw": [0.0, 0.0, 0.0, 1.0],
                },
                "grainline_angle_deg": 0.0,
                "seam_allowance_mm": 10.0,
                "semantic_edge_ids": semantic_ids,
                "boundaries": boundaries,
                "local_bounds_mm": {
                    "min": [0.0, 0.0, 0.0],
                    "max": [100.0, 100.0, world_max_z - world_min_z],
                },
                "world_bounds_mm": {
                    "min": [float(index), 0.0, world_min_z],
                    "max": [float(index) + 100.0, 100.0, world_max_z],
                },
                "solver_mesh": {"particle_count": 50, "triangle_count": 80},
            }
        )
    underarm_endpoints = [
        {
            "panel": panel,
            "arm_side": side,
            "world_mm": [x, y, 130.0],
            "nearest_mannequin_point_mm": [x, y - 14.0, 130.0],
            "nearest_surface_distance_mm": 14.0,
            "drop_below_shoulder_mm": 20.0,
        }
        for panel, y in (("front", -90.0), ("back", 90.0))
        for side, x in (("left", -170.0), ("right", 170.0))
    ]
    rest_shape_ease_by_piece = ["%s|8.0" % piece_ids[index] for index in range(2, EXPECTED_PIECES)]
    shared_outfit_scene_fields = {
        "body_clearance_by_group_mm": {"shirt": 14.0, "skirt": 6.0},
        "rest_shape_ease_by_piece_mm": rest_shape_ease_by_piece,
        "mannequin_contact_friction_coefficient": 0.85,
        "shirt_armhole_endpoints": underarm_endpoints,
        "garment_group_colors": {
            "shirt": [0.10, 0.34, 0.78],
            "skirt": [0.88, 0.34, 0.08],
        },
        "vertical_layer_interfaces": {
            "skirt_top_z_mm": 10.0,
            "waistband_bottom_z_mm": 10.0,
            "waistband_top_z_mm": 110.0,
            "shirt_hem_z_mm": 110.0,
            "shirt_hem_front_gap_mm": 8.0,
            "shirt_hem_back_gap_mm": 8.0,
            "shirt_hem_front_initial_y_gap_mm": 5.0,
            "shirt_hem_back_initial_y_gap_mm": 5.0,
            "requested_inter_garment_clearance_mm": 8.0,
        },
    }
    scene_map = {
        "coordinate_system": {
            "units": "mm",
            "origin": "FreeCAD document world origin",
            "x_axis": "mannequin left-right",
            "y_axis": "front-back",
            "z_axis": "world up",
            "front_direction": "negative Y",
            "placement_quaternion_order": "x,y,z,w",
        },
        "avatar": {
            "id": "ClothAvatar",
            "label": "Mannequin",
            "landmarks": [
                {
                    "id": "shoulder_left",
                    "local_mm": [-100.0, 0.0, 150.0],
                    "world_mm": [-100.0, 0.0, 150.0],
                },
                {
                    "id": "shoulder_right",
                    "local_mm": [100.0, 0.0, 150.0],
                    "world_mm": [100.0, 0.0, 150.0],
                },
                {"id": "hip", "local_mm": [0.0, 0.0, 0.0], "world_mm": [0.0, 0.0, 0.0]},
            ],
            "collision_surface": {
                "source_object": "ClothAvatar",
                "source_revision": 1,
                "vertex_count": 1000,
                "triangle_count": 2000,
                "collision_thickness_mm": 5.0,
                "collision_deflection_mm": 1.0,
            },
        },
        "garment_groups": [
            {"id": "shirt", "piece_ids": piece_ids[:2], "independent_of": ["skirt"]},
            {"id": "skirt", "piece_ids": piece_ids[2:], "independent_of": ["shirt"]},
        ],
        "particle_distance_mm": 24.0,
        "boundary_particle_distance_mm": 18.0,
        **shared_outfit_scene_fields,
        "pieces": pieces_scene,
        "seams": seams,
        "camera_views": [
            {"id": side, "projection": "orthographic", "world_axis_view": side}
            for side in ("front", "rear", "right", "left", "top", "bottom")
        ],
        "inter_garment_relation": {
            "garment_group_a": "shirt",
            "garment_group_b": "skirt",
            "minimum_requested_clearance_mm": 8.0,
            "measurement_method": "two-sided edge-to-triangle position projection",
            "metric_semantics": (
                "positive residual value is the requested clearance deficit "
                "(requested gap minus closest sampled edge/triangle distance), "
                "not signed volumetric intersection depth"
            ),
        },
    }
    manifest = {
        "schema": "freecad-cloth.layered-outfit",
        "schema_version": 8,
        "provenance": {
            "commit_sha": "a" * 40,
            "document": "layered-outfit.FCStd",
            "backend": "position-based-dynamics",
            "units": "mm",
            "world_frame": {
                "origin": "FreeCAD document world origin",
                "axes": {"x": "left-right", "y": "front-back", "z": "world up"},
                "camera_front": "negative Y",
            },
        },
        "outfit": {
            "piece_count": EXPECTED_PIECES,
            "seam_count": EXPECTED_SEAMS,
            "garment_group_count": 2,
            "piece_ids": piece_ids,
            "garment_groups": assignments,
            "inter_cloth_clearance_mm": 8.0,
            **shared_outfit_scene_fields,
            "particle_distance_mm": 24.0,
            "boundary_particle_distance_mm": 18.0,
            "pin_constraints": {"mode": "None", "count": 0},
        },
        "scene_map": scene_map,
        "checkpoints": checkpoints,
        "images": image_records,
        "persistence": {
            "fcstd": "layered-outfit.FCStd",
            "piece_links_preserved": True,
            "garment_groups_preserved": True,
            "body_clearance_by_group_preserved": True,
            "rest_shape_ease_by_piece_preserved": True,
            "mannequin_contact_friction_preserved": True,
            "boundary_particle_distance_preserved": True,
            "contact_rebuilt_after_reload": True,
            "pin_free_configuration_preserved": True,
            "saved_step_count": 60,
            "restored_step_count": 60,
            "post_reload_step_count": 1,
            "native_backend_rebuilt": True,
            "transient_solver_state_reinitialized": True,
        },
    }
    path = root / "layered-outfit-manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_validator_rejects_invalid_armhole_world_geometry(tmp_path: Path) -> None:
    """All four underarm endpoints must have finite world-space evidence."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["outfit"]["shirt_armhole_endpoints"][0]["world_mm"][2] = float("nan")
    manifest["scene_map"]["shirt_armhole_endpoints"][0]["world_mm"][2] = float("nan")
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="shirt armhole endpoint world position"):
        validate_manifest(manifest_path)


def test_validator_rejects_underarm_surface_distance_mismatch(tmp_path: Path) -> None:
    """The reported nearest-body distance must match the saved world-space points."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for record in (manifest["outfit"], manifest["scene_map"]):
        record["shirt_armhole_endpoints"][0]["nearest_surface_distance_mm"] = 20.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="nearest-surface distance disagrees"):
        validate_manifest(manifest_path)


def test_validator_rejects_underarm_shoulder_drop_mismatch(tmp_path: Path) -> None:
    """The reported underarm drop must be derived from saved shoulder and edge positions."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for record in (manifest["outfit"], manifest["scene_map"]):
        record["shirt_armhole_endpoints"][0]["drop_below_shoulder_mm"] = 50.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="shoulder-relative drop disagrees"):
        validate_manifest(manifest_path)


def test_validator_rejects_armhole_below_the_underarm_height_band(tmp_path: Path) -> None:
    """An armhole opening must not sit excessively below the mannequin shoulder line."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for record in (manifest["outfit"], manifest["scene_map"]):
        endpoint = record["shirt_armhole_endpoints"][0]
        endpoint["world_mm"][2] = 50.0
        endpoint["nearest_mannequin_point_mm"][2] = 50.0
        endpoint["drop_below_shoulder_mm"] = 100.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="expected shoulder/underarm height band"):
        validate_manifest(manifest_path)


def test_validator_rejects_stationary_skirt_panel(tmp_path: Path) -> None:
    """Every skirt body panel must have measurable particle motion at the final checkpoint."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    panel = next(
        record
        for record in manifest["checkpoints"][-1]["panel_motion"]
        if record["role"] == "skirt_body"
    )
    panel["maximum_displacement_mm"] = 0.0
    panel["moved_particle_count_1mm"] = 0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="skirt panel did not move"):
        validate_manifest(manifest_path)


@pytest.mark.parametrize("role", ("skirt_body", "waistband"))
def test_validator_rejects_skirt_panel_that_falls_away_from_the_mannequin(
    tmp_path: Path,
    role: str,
) -> None:
    """Reject skirt/waistband panels whose mean displacement exceeds the retention envelope."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    panel = next(
        record for record in manifest["checkpoints"][-1]["panel_motion"] if record["role"] == role
    )
    panel["mean_displacement_mm"] = MAXIMUM_FINAL_SKIRT_PANEL_MEAN_DISPLACEMENT_MM + 1.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="mannequin-retention envelope"):
        validate_manifest(manifest_path)


def test_validator_rejects_missing_group_only_views(tmp_path: Path) -> None:
    """Shirt and skirt renders must be independently visible, not behind the avatar."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["images"] = [
        record for record in manifest["images"] if record["label"] != "skirt-only-front"
    ]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="expected fifteen"):
        validate_manifest(manifest_path)


def test_validator_rejects_mismatched_mannequin_contact_friction(tmp_path: Path) -> None:
    """The outfit solver and CAD scene map must report the same contact-friction input."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["scene_map"]["mannequin_contact_friction_coefficient"] = 0.55
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="contact friction disagrees"):
        validate_manifest(manifest_path)


def test_validator_rejects_shirt_outside_the_shoulder_and_hem_fit_bands(
    tmp_path: Path,
) -> None:
    """The saved shirt must not sit substantially below its shoulder or waist references."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["checkpoints"][-1]["shirt_fit"]["top_drop_mm"] = 26.0
    manifest["checkpoints"][-1]["shirt_fit"]["hem_drift_mm"] = 26.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="shirt top falls below"):
        validate_manifest(manifest_path)


def test_validator_accepts_complete_layered_outfit_artifacts(tmp_path: Path) -> None:
    """A full pack must retain early contact activation and zero residual at all checkpoints."""
    manifest = _valid_artifact(tmp_path)

    result = validate_manifest(manifest, expected_commit="a" * 40)

    assert result == {
        "commit_sha": "a" * 40,
        "pieces": EXPECTED_PIECES,
        "seams": EXPECTED_SEAMS,
        "garment_groups": 2,
        "scene_map": {
            "landmarks": 3,
            "pieces": EXPECTED_PIECES,
            "seams": EXPECTED_SEAMS,
            "camera_views": 6,
            "body_clearance_groups": 2,
        },
        "checkpoints": 3,
        "images": 15,
        "document": "layered-outfit.FCStd",
    }


def test_validator_rejects_shirt_hem_in_the_flared_skirt_body(tmp_path: Path) -> None:
    """The shirt hem must not start below the waistband top."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for record in (manifest["outfit"], manifest["scene_map"]):
        record["vertical_layer_interfaces"]["shirt_hem_z_mm"] = 109.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="shirt hem must start at or above the waistband top"):
        validate_manifest(manifest_path)


def test_validator_accepts_bounded_free_drape_hem_compensation(tmp_path: Path) -> None:
    """Accept an authored hem above the waistband when scene geometry records it exactly."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for record in (manifest["outfit"], manifest["scene_map"]):
        record["vertical_layer_interfaces"]["shirt_hem_z_mm"] = 145.0
    for panel in manifest["scene_map"]["pieces"][:2]:
        panel["local_to_world"]["translation_mm"][2] = 145.0
        panel["world_bounds_mm"]["min"][2] = 145.0
        panel["world_bounds_mm"]["max"][2] = 285.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_manifest(manifest_path)
    assert result["pieces"] == EXPECTED_PIECES


def test_validator_rejects_excessive_free_drape_hem_compensation(tmp_path: Path) -> None:
    """Reject an initial hem rise larger than the measured 35 mm compensation."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for record in (manifest["outfit"], manifest["scene_map"]):
        record["vertical_layer_interfaces"]["shirt_hem_z_mm"] = 145.001
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="35 mm drape compensation"):
        validate_manifest(manifest_path)


def test_multi_garment_shirt_uses_stable_side_lines_and_a_simple_armhole_profile() -> None:
    """Keep shallow sides linear and the shortened shirt's armscyes outside its contour."""
    source_path = (
        Path(__file__).resolve().parents[1] / "tests" / "freecad_layered_garment_acceptance.py"
    )
    source = source_path.read_text(encoding="utf-8")
    assert '"shirt-shoulder-world-diagnostics="' in source
    assert '"shirt-shoulder-reference-depth "' in source
    assert '"shirt-hem-panel-checkpoint=%d' in source
    assert "SHIRT_SHOULDER_HEADROOM_MM = 100.0" in source
    assert "SHIRT_NECKLINE_SCOOP_RATIO = 0.10" in source
    assert "SKIRT_HEM_BODY_STANDOFF_X_MM = 16.0" in source
    assert "SKIRT_REST_SHAPE_EASE_MM = 8.0" in source
    assert "WAISTBAND_REST_SHAPE_EASE_MM = 20.0" in source
    assert "MAXIMUM_FINAL_SKIRT_PANEL_MEAN_DISPLACEMENT_MM = 200.0" in source
    assert "scene.GarmentRestShapeEaseByPiece = [" in source
    assert "particle_piece_by_index: dict[int, str] = {}" in source
    assert "one native cloth particle is mapped to multiple PatternPieces" in source
    assert (
        "native contact telemetry does not map every cloth particle to one PatternPiece" in source
    )
    assert "native_body_contact_snapshot(backend, particle_piece_by_index)" in source
    assert '"native-body-contact-piece-step=%d %s"' in source
    assert '"contact_count": 0' in source
    assert '"unique_particle_count": int(summary["unique_particle_count"])' in source
    assert '"mean_absolute_tangent_speed_mm_s": float(' in source
    assert "skirt_assembly_pieces =" in source
    assert "SHIRT_HEM_START_ABOVE_WAISTBAND_MM = 20.0" in source
    assert "rest-shape ease did not survive save/reload" in source
    assert "WAISTBAND_BODY_CLEARANCE_X_EXTRA_MM = 1.2" in source
    assert "WAISTBAND_BODY_CLEARANCE_Y_EXTRA_MM = 3.1" in source
    assert 'waist = _landmark_world(avatar, "waist")' in source
    assert "waistband_top_z = waist_z" in source
    assert "WAISTBAND_BOTTOM_ABOVE_HIP_MM = 0.0" in source
    assert "waistband_bottom_z = hip_z + WAISTBAND_BOTTOM_ABOVE_HIP_MM" in source
    assert "waistband_height = waistband_top_z - waistband_bottom_z" in source
    assert "skirt_top_z = waistband_bottom_z" in source
    assert "SHIRT_WAISTBAND_INITIAL_Y_GAP_MM = 5.0" in source
    assert "save-reload-inter-cloth-config=passed groups=%d clearance_mm=%.3f " in source
    assert "reloaded solver did not retain inter-garment contact activation" not in source
    assert "shirt_bottom_z = waistband_top_z + SHIRT_HEM_START_ABOVE_WAISTBAND_MM" in source
    assert "outer_shell_front_back_targets(" in source
    assert "SHIRT_WAISTBAND_INITIAL_Y_GAP_MM," in source
    assert '"shirt_hem_front_initial_y_gap_mm"' in source
    assert '"shirt_hem_back_initial_y_gap_mm"' in source
    assert "shoulder_z - shirt_bottom_z + SHIRT_SHOULDER_HEADROOM_MM" in source
    assert "waistband_top_z - hem_bounds_min[2]" in source
    assert "waistband_top_z - panel_min[2]" in source
    panel = source.split("def _make_tunic_piece(", 1)[1].split(
        "\ndef _make_ring_from_vertices(", 1
    )[0]
    assert "scoop_depth = SHIRT_NECKLINE_SCOOP_RATIO * garment_height" in panel
    assert "if index == 2:" in panel
    assert "if index == 4:" in panel
    assert "if index == 6:" in panel
    assert "SHIRT_ARMHOLE_EDGE_RATIO = 0.76" in source
    assert "SHIRT_ARMHOLE_DROP_BELOW_SHOULDER_MM = 20.0" in source
    assert "SHIRT_ARMHOLE_ARC_MIDPOINT_RATIO = 0.82" in source
    assert "SHIRT_ARMHOLE_ARC_MIDPOINT_RATIO * panel_width" in panel
    assert "(1.0 - SHIRT_ARMHOLE_ARC_MIDPOINT_RATIO) * panel_width" in panel
    assert "for index in (1, 7)" in panel
    assert 'type(geometry[index]).__name__.lower() != "linesegment"' in panel
    assert "shirt side seams must remain stable native Sketcher lines" in panel
    assert "panel.ViewObject.PointColor" not in source
    assert "0.741 * panel_width" not in panel
    assert "0.259 * panel_width" not in panel
    assert "armhole_z = shoulder_z - SHIRT_SHOULDER_HEADROOM_MM" in panel
    assert "armhole_z -= SHIRT_ARMHOLE_DROP_BELOW_SHOULDER_MM" in panel
    assert "armhole_z = 0.62 * garment_height" not in panel
    assert "SHIRT_NECKLINE_RATIO = 0.60" in source
    assert "SHIRT_TORSO_REFERENCE_BELOW_SHOULDER_MM = 30.0" in source
    assert "SHIRT_SHOULDER_EDGE_RATIO = 0.88" in source
    assert (
        "shirt_torso_reference_z = shoulder_z - SHIRT_TORSO_REFERENCE_BELOW_SHOULDER_MM" in source
    )
    assert 'scene.PinMode = "None"' in source
    assert "scene.PinSelection = []" in source
    assert "assert_unpinned(" in source
    assert (
        'scene, "initial solver build", log=_log, backend=backend, example="layered outfit"'
        in source
    )
    assert '"pin_constraints": {"mode": str(scene.PinMode), "count": 0}' in source
    assert "shirt_panel_width = max(" in source
    assert "(shoulder_width + 40.0) / SHIRT_SHOULDER_EDGE_RATIO" in source
    assert "shirt_hem_width = max(480.0, shirt_panel_width + 10.0)" in source
    assert "CHECKPOINTS = (0, 5, 15, 60)" in source
    assert "DIAGNOSTIC_STEPS = tuple(range(5, 61, 5))" in source
    assert "for step in DIAGNOSTIC_STEPS:" in source
    assert '"garment-panel-motion-increment-step=%d %s"' in source
    assert '"seam-gap-delta-step=%d %s"' in source
    assert "if is_acceptance_checkpoint:" in source
    assert "if is_acceptance_checkpoint and max_seam_gap > seam_gap_limit:" in source
    assert "support_pin" not in source
    assert "backend.pin(" not in source
    assert 'evaluator = getattr(curve, "valueAt", None)' in source
    assert 'evaluator = getattr(curve, "value", None)' in source


def test_validator_rejects_initial_gap_that_skips_pbd_correction(tmp_path: Path) -> None:
    """Require a positive sub-clearance starting gap so the PBD correction path runs."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for record in (manifest["outfit"], manifest["scene_map"]):
        record["vertical_layer_interfaces"]["shirt_hem_front_initial_y_gap_mm"] = 8.0
        record["vertical_layer_interfaces"]["shirt_hem_back_initial_y_gap_mm"] = 8.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="initial lateral gap must be positive but below"):
        validate_manifest(manifest_path)


def test_validator_rejects_vertical_layer_scene_map_mismatch(tmp_path: Path) -> None:
    """Persisted outfit profile and the independent scene map must agree."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["scene_map"]["vertical_layer_interfaces"]["shirt_hem_z_mm"] += 1.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="vertical layer interfaces disagree"):
        validate_manifest(manifest_path)


def test_validator_rejects_inner_skirt_standoff_too_close_to_outer_shirt(
    tmp_path: Path,
) -> None:
    """Body-shell layers must remain separated by at least the requested 8 mm."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["outfit"]["body_clearance_by_group_mm"]["shirt"] = 13.0
    manifest["scene_map"]["body_clearance_by_group_mm"]["shirt"] = 13.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="outer shirt body clearance"):
        validate_manifest(manifest_path)


def test_validator_rejects_scene_map_body_standoff_mismatch(tmp_path: Path) -> None:
    """Scene geometry provenance must match the saved outfit standoff configuration."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["scene_map"]["body_clearance_by_group_mm"]["skirt"] = 5.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="scene map body clearances disagree"):
        validate_manifest(manifest_path)


def test_validator_rejects_missing_body_standoff_persistence(tmp_path: Path) -> None:
    """The per-garment shell settings must survive a native FCStd save/reload."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["persistence"]["body_clearance_by_group_preserved"] = False
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="body standoffs were not verified after reload"):
        validate_manifest(manifest_path)


def test_public_garment_fixtures_never_create_pin_constraints() -> None:
    """All public/example garment runs must let cloth move freely under gravity and contact."""
    root = Path(__file__).resolve().parents[1]
    fixture_paths = (
        "tests/freecad_visual_examples.py",
        "tests/freecad_simulation_turntable.py",
        "tests/freecad_layered_garment_acceptance.py",
        "tests/freecad_garment_e2e_smoke.py",
        "tests/freecad_simulation_quality_acceptance.py",
        "tests/freecad_realtime_benchmark.py",
        "tests/freecad_drape_debug.py",
        "tests/freecad_screenshot_source.py",
        "tests/freecad_smoke.py",
    )
    for relative_path in fixture_paths:
        source = (root / relative_path).read_text(encoding="utf-8")
        assert ".pin(" not in source, f"{relative_path} applies a native solver pin"
        assert 'PinMode = "None"' in source, f"{relative_path} must explicitly set PinMode=None"
        assert "PinSelection = []" in source, (
            f"{relative_path} must explicitly clear its particle selection"
        )
        assert 'PinMode = "Explicit"' not in source, f"{relative_path} enables explicit pin mode"
        for line in source.splitlines():
            if "PinSelection =" in line:
                selection = line.split("=", 1)[1].strip()
                assert selection in {"[]", "()", "list()"}, (
                    f"{relative_path} contains a non-empty fixed-particle selection: {line}"
                )


def test_backend_micro_benchmark_uses_no_fixed_particles() -> None:
    """The non-GUI two-panel cloth benchmark must also remain a free drape."""
    root = Path(__file__).resolve().parents[1]
    source = (root / "tests/drape_backend_micro.py").read_text(encoding="utf-8")
    assert "system.pin(" not in source
    assert "pins=" not in source
    assert "micro backend must contain zero native pin constraints" in source
    assert "micro backend acquired a pin during free-drape simulation" in source
    assert '"pin_count": 0' in source


def test_pbd_diagnostic_ladders_never_offer_pinned_rungs() -> None:
    """The cube/avatar simulation examples must stay pin-free like garment examples."""
    root = Path(__file__).resolve().parents[1]
    helper = (root / "tests/support/pbd_contact_helpers.py").read_text(encoding="utf-8")
    for relative_path, pinned_case in (
        ("tests/freecad_pbd_cube_ladder.py", "rung-1-cube-pinned"),
        ("tests/freecad_pbd_avatar_ladder.py", "rung-6-avatar-pinned"),
    ):
        source = (root / relative_path).read_text(encoding="utf-8")
        assert pinned_case not in source
        assert '"pin_mode": "Automatic"' not in source
        assert '"pin_mode": "None"' in source
        assert ".pin(" not in source
    assert 'scene.PinMode = "None"' in helper
    assert "native solver contains forbidden fixed particles" in helper


def test_validator_rejects_explicit_pin_mode(tmp_path: Path) -> None:
    """No layered garment fixture may opt into explicit pin constraints."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["outfit"]["pin_constraints"]["mode"] = "Explicit"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="must use PinMode=None"):
        validate_manifest(manifest_path)


def test_validator_rejects_nonzero_pin_inventory(tmp_path: Path) -> None:
    """A pin-free example must reject any non-zero native pin count."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["outfit"]["pin_constraints"]["count"] = 1
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="zero native pin constraints"):
        validate_manifest(manifest_path)


def test_validator_rejects_pin_constraints_at_any_checkpoint(tmp_path: Path) -> None:
    """Every saved checkpoint must prove that the solver remains unpinned."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["checkpoints"][1]["pin_count"] = 1
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="zero pin constraints"):
        validate_manifest(manifest_path)


def test_validator_rejects_legacy_pin_derived_support_fields(tmp_path: Path) -> None:
    """A legacy support inventory must not be reinterpreted as a pin-free case."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["outfit"]["shirt_supports"] = []
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="pin-derived garment support metadata"):
        validate_manifest(manifest_path)


def test_validator_requires_pin_free_save_reload_evidence(tmp_path: Path) -> None:
    """The native FCStd round trip must preserve its empty pin configuration."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["persistence"]["pin_free_configuration_preserved"] = False
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="PinMode=None and empty native pin state"):
        validate_manifest(manifest_path)


def test_validator_accepts_clear_layers_without_inter_garment_corrections(
    tmp_path: Path,
) -> None:
    """Separated garments need no collision correction to satisfy their clearance contract."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for record in (manifest["outfit"], manifest["scene_map"]):
        record["vertical_layer_interfaces"]["shirt_hem_z_mm"] = 130.0
    for panel in manifest["scene_map"]["pieces"][:2]:
        panel["local_to_world"]["translation_mm"][2] = 130.0
        panel["world_bounds_mm"]["min"][2] = 130.0
        panel["world_bounds_mm"]["max"][2] = 270.0
    for checkpoint in manifest["checkpoints"]:
        checkpoint["contact_count"] = 0
        checkpoint["corrected_particle_count"] = 0
        checkpoint["contact_observed_so_far"] = False
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_manifest(manifest_path)
    assert result["pieces"] == EXPECTED_PIECES


def test_validator_rejects_inconsistent_cumulative_contact_activation(tmp_path: Path) -> None:
    """The stored cumulative contact flag must match the checkpoint measurements."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["checkpoints"][-1]["contact_observed_so_far"] = False
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="cumulative contact activation"):
        validate_manifest(manifest_path)


def test_validator_rejects_changed_saved_step_counter_after_reload(tmp_path: Path) -> None:
    """The persisted checkpoint counter must survive reopening the native document."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["persistence"]["restored_step_count"] = 59
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="saved solver step counter was not preserved"):
        validate_manifest(manifest_path)


def test_validator_rejects_missing_native_solver_rebuild_evidence(tmp_path: Path) -> None:
    """A reopened document must rebuild transient native solver state."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["persistence"]["native_backend_rebuilt"] = False
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="native solver state was not rebuilt"):
        validate_manifest(manifest_path)


def test_validator_rejects_duplicate_semantic_edge_ids(tmp_path: Path) -> None:
    """Every source panel boundary must map to a distinct persistent edge ID."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    panel = manifest["scene_map"]["pieces"][0]
    panel["semantic_edge_ids"][-1] = panel["semantic_edge_ids"][0]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="panel semantic edge IDs are duplicated"):
        validate_manifest(manifest_path)


def test_validator_allows_transient_shirt_seam_gap_during_settling(tmp_path: Path) -> None:
    """Initial side-seam convergence is diagnostic; final garment seams must close."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["checkpoints"][0]["max_seam_gap_mm"] = 84.8
    manifest["checkpoints"][1]["max_seam_gap_mm"] = 42.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    result = validate_manifest(manifest_path)

    assert result["checkpoints"] == 3


def test_validator_rejects_unclosed_final_shirt_seam(tmp_path: Path) -> None:
    """The final saved garment cannot pass with an open side or shoulder seam."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["checkpoints"][-1]["max_seam_gap_mm"] = 12.01
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="sewn panel gap exceeds 12.000 mm"):
        validate_manifest(manifest_path)


def test_validator_rejects_excessive_transient_shirt_seam_gap(tmp_path: Path) -> None:
    """Transient side-seam mismatch is bounded instead of silently ignored."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["checkpoints"][0]["max_seam_gap_mm"] = 100.01
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="sewn panel gap exceeds 100.000 mm"):
        validate_manifest(manifest_path)


def test_validator_rejects_residual_inter_cloth_penetration(tmp_path: Path) -> None:
    """A drape cannot pass while two independent fabric groups still penetrate."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["checkpoints"][1]["residual_penetration_mm"] = 1.25
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="residual cloth-to-cloth penetration"):
        validate_manifest(manifest_path)


def test_validator_rejects_duplicate_piece_assignment(tmp_path: Path) -> None:
    """A piece cannot silently be assigned to both the shirt and skirt."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["outfit"]["garment_groups"][2] = manifest["outfit"]["garment_groups"][0].replace(
        "shirt|", "skirt|"
    )
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="assigned more than once"):
        validate_manifest(manifest_path)


def test_validator_rejects_blank_rendered_view(tmp_path: Path) -> None:
    """A present but visually blank PNG must not satisfy the six-view contract."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    blank_path = tmp_path / "final-six-view" / "step-060-left.png"
    _write_png(blank_path, blank=True)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="blank"):
        validate_manifest(manifest_path)


def test_validator_rejects_a_seam_that_connects_two_independent_garments(tmp_path: Path) -> None:
    """Cross-garment sewing is not a valid substitute for inter-cloth contact."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    seam = manifest["scene_map"]["seams"][0]
    seam["piece_b_id"] = "piece-02"
    seam["edge_b_id"] = "piece-02:e3"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="joins two independent garment groups"):
        validate_manifest(manifest_path)


def test_validator_rejects_remaining_edge_triangle_contact_after_projection(tmp_path: Path) -> None:
    """The artifact cannot pass while any garment pair remains below requested clearance."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["checkpoints"][1]["remaining_contact_count"] = 2
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="residual edge/triangle contacts"):
        validate_manifest(manifest_path)


def test_validator_requires_clearance_deficit_semantics(tmp_path: Path) -> None:
    """A metric named penetration must not be silently interpreted as signed volume."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    del manifest["scene_map"]["inter_garment_relation"]["metric_semantics"]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="clearance deficit"):
        validate_manifest(manifest_path)


def test_validator_rejects_boundary_spacing_above_global_spacing(tmp_path: Path) -> None:
    """Boundary refinement must remain at least as fine as the interior mesh."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["outfit"]["boundary_particle_distance_mm"] = 30.0
    manifest["scene_map"]["boundary_particle_distance_mm"] = 30.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="boundary particle spacing"):
        validate_manifest(manifest_path)


def test_validator_rejects_boundary_spacing_not_persisted(tmp_path: Path) -> None:
    """The local seam-resolution setting must survive native document reload."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["persistence"]["boundary_particle_distance_preserved"] = False
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="boundary particle spacing was not preserved"):
        validate_manifest(manifest_path)


def test_validator_rejects_rest_shape_ease_not_preserved_after_reload(tmp_path: Path) -> None:
    """The saved FreeCAD document must retain rest-shape ease for every skirt facet."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["persistence"]["rest_shape_ease_by_piece_preserved"] = False
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="rest-shape ease was not verified after save/reload"):
        validate_manifest(manifest_path)


def test_validator_rejects_rest_shape_ease_mismatched_in_scene_map(tmp_path: Path) -> None:
    """The machine-readable scene map must agree with the saved garment fit controls."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    piece_id, _ = manifest["scene_map"]["rest_shape_ease_by_piece_mm"][0].split("|", 1)
    manifest["scene_map"]["rest_shape_ease_by_piece_mm"][0] = "%s|10.0" % piece_id
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="scene map rest-shape ease disagrees"):
        validate_manifest(manifest_path)


def test_validator_rejects_non_positive_rest_shape_ease(tmp_path: Path) -> None:
    """A rest-shape preload must not collapse to zero or negative radial ease."""
    manifest_path = _valid_artifact(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    piece_id, _ = manifest["outfit"]["rest_shape_ease_by_piece_mm"][0].split("|", 1)
    manifest["outfit"]["rest_shape_ease_by_piece_mm"][0] = "%s|0.0" % piece_id
    manifest["scene_map"]["rest_shape_ease_by_piece_mm"][0] = "%s|0.0" % piece_id
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="ease must be positive and finite"):
        validate_manifest(manifest_path)


def test_layered_outfit_places_waistband_on_hip_with_measured_clearance() -> None:
    """The waistband/yoke overlaps the measured hip and reaches the natural waist."""
    source = (
        Path(__file__).resolve().parents[1] / "tests" / "freecad_layered_garment_acceptance.py"
    ).read_text(encoding="utf-8")
    assert 'waist = _landmark_world(avatar, "waist")' in source
    assert "waistband_top_z = waist_z" in source
    assert "WAISTBAND_BOTTOM_ABOVE_HIP_MM = 0.0" in source
    assert "waistband_bottom_z = hip_z + WAISTBAND_BOTTOM_ABOVE_HIP_MM" in source
    assert "skirt_top_z = waistband_bottom_z" in source
    assert "hip_section_points = section_samples[int(round(hip_z))]" in source
    assert "SKIRT_HEM_BODY_STANDOFF_X_MM = 16.0" in source
    assert "WAISTBAND_BODY_CLEARANCE_X_EXTRA_MM = 1.2" in source
    assert "waist_half_depth + SKIRT_BODY_CLEARANCE_MM" in source
    assert "scene.ParticleDistance = 20.0" in source
    assert "scene.BoundaryParticleDistance = 10.0" in source
    assert "boundary particle spacing did not survive save/reload" in source
    assert "MINIMUM_SKIRT_WAISTBAND_STITCH_PAIRS = 6" in source
    assert "SKIRT_BODY_CLEARANCE_MM = 6.0" in source
    assert "circumscribed_section_vertices(" in source
    assert "waistband_bottom_vertices_xy = circumscribed_section_vertices(" in source
    assert "waistband_top_vertices_xy = circumscribed_section_vertices(" in source
    assert "skirt_bottom_vertices_xy = circumscribed_section_vertices(" in source
    assert "_make_ring_from_sections(" in source
    assert "def _make_ring(" not in source
    assert "float(waistband_height * index / 5.0) for index in range(6)" in source
    assert "(section_z_mm - waistband_bottom_z) / waistband_height" in source
    assert "section_keys.update(" in source
    assert "section_keys.add(int(round(hip_z)))" in source
    assert "minimum_profile_clearance_mm < SKIRT_BODY_CLEARANCE_MM - 1e-6" in source
    assert '"minimum_profile_clearance_mm": minimum_profile_clearance_mm' in source
    assert '"facet_clearances_mm": [round(value, 4) for value in facet_clearances]' in source
    assert '"layered-avatar-cross-section "' in source
    assert "sample_surface_cross_section(" in source
    assert "body_surface.triangles" in source
    assert "MINIMUM_WAISTBAND_SECTION_SAMPLES = 20" in source
    assert '"sampling_method": "triangle-plane-intersection"' in source
    assert "if min(x_clearance, y_clearance) < SKIRT_BODY_CLEARANCE_MM:" not in source
    assert 'float(bottom_section["x_radius_mm"]) + waistband_x_clearance_mm' not in source
    assert 'float(top_section["x_radius_mm"]) + waistband_x_clearance_mm' not in source
    assert "MINIMUM_WAISTBAND_BODY_STANDOFF_MM" not in source


def test_layered_outfit_logs_read_only_initial_ring_clearance_by_piece() -> None:
    """The native fit audit distinguishes initial body standoff from later slip."""
    source = (
        Path(__file__).resolve().parents[1] / "tests" / "freecad_layered_garment_acceptance.py"
    ).read_text(encoding="utf-8")
    assert "def _log_initial_ring_surface_clearance(" in source
    assert '"_body_clearance_by_particle_mm"' in source
    assert "projector._inside_mask(ring_positions.copy())" in source
    assert (
        "projector.project(" in source
        and "ring_positions.copy()" in source
        and "clearance_mm=ring_clearances.copy()" in source
    )
    assert '"initial-ring-surface-clearance-piece="' in source
    assert '"unresolved_deficit_count"' in source
    assert "_log_initial_ring_surface_clearance(" in source
    assert '"centroid_delta_world_mm"' in source
    assert '"centroid_increment_world_mm"' in source
    assert '"mean_absolute_axis_displacement_mm"' in source
    assert '"bounds_min_world_mm"' in source
