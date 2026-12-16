# Copyright (C) 2026 FreeCAD Cloth contributors
"""Contract tests for the diagnostic avatar complexity ladder."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = (ROOT / "tests" / "freecad_pbd_avatar_ladder.py").read_text(encoding="utf-8")
HELPERS = (ROOT / "tests" / "support" / "pbd_contact_helpers.py").read_text(encoding="utf-8")
WORKFLOW = (ROOT / ".github" / "workflows" / "canonical-execution.yml").read_text(encoding="utf-8")


def test_avatar_ladder_contract_is_diagnostic_only_and_frozen() -> None:
    """Keep diagnostic ladder rungs, evidence fields, and workflow wiring frozen."""
    case_ids = (
        "rung-6-avatar-free-drape",
        "rung-7-avatar-two-piece-no-seam",
        "rung-8-avatar-two-piece-small-seam",
        "rung-9-avatar-two-piece-large-seam",
    )
    for case_id in case_ids:
        assert case_id in SOURCE, f"Avatar ladder source is missing case identifier {case_id!r}."

    assert '"pin_mode": "Automatic"' not in SOURCE
    assert "rung-6-avatar-pinned" not in SOURCE
    assert 'scene.PinMode = "None"' in HELPERS
    assert "native solver contains forbidden fixed particles" in HELPERS
    assert '"pin_count": 0' in HELPERS

    expected_source_fragments = (
        'target="avatar"',
        '"AvatarType", ""',
        '"ClothAvatar"',
        '"DrapeTarget"',
        '"ArrangementPoints"',
        '"shoulder_left"',
        '"hip"',
        "runtime.collision_surface",
        '"placement_offsets_mm"',
        "dispatch_ladder_entrypoint(",
        "_ladder.schedule_freecad_main",
        "_ladder.capture_ladder_checkpoints(",
        "_ladder.build_ladder_case_record(",
        "_ladder.write_ladder_manifest(",
    )
    for fragment in expected_source_fragments:
        assert fragment in SOURCE, (
            f"Avatar ladder source is missing required fragment {fragment!r}."
        )

    expected_shared_fragments = (
        "LADDER_CHECKPOINTS = (0, 1, 5, 15, 45, 90)",
        '"release_gate_effect": "gate"',
        '"source_triangles"',
        '"solver_triangles"',
        '"seam_world_spans_mm"',
        "first_failing_rung",
        "def build_proximity_mesh(",
        "def surface_signed_clearance(",
    )
    assert 'purpose="simulation-avatar-ladder"' in SOURCE, (
        "Avatar ladder source must identify its manifest purpose."
    )
    for fragment in expected_shared_fragments:
        assert fragment in HELPERS, (
            f"Shared ladder helper is missing required fragment {fragment!r}."
        )

    assert "test-script: tests/freecad_pbd_avatar_ladder.py" in WORKFLOW, (
        "Canonical workflow must execute the avatar ladder script."
    )
    assert "artifact" in WORKFLOW, (
        "Canonical workflow must retain artifact handling for ladder evidence."
    )
    assert "avatar-ladder-2482" in WORKFLOW, (
        "Canonical workflow is missing the avatar ladder artifact identity."
    )


def test_avatar_ladder_seam_controls_encode_near_zero_and_production_scale_pairs() -> None:
    """Keep the avatar ladder's near-zero and production-scale seam controls explicit."""
    expected_source_fragments = (
        "reversed_b=True",
        '"right_offset": 0.5',
        '"right_offset": 80.0',
        "max_span_mm",
        "min_span_mm",
    )
    for fragment in expected_source_fragments:
        assert fragment in SOURCE, f"Avatar seam-control fixture is missing {fragment!r}."


def test_avatar_ladder_screenshot_path_is_fail_closed() -> None:
    """Keep shared screenshot validation fail-closed for avatar ladder checkpoints."""
    assert "_ladder.screenshot" in SOURCE, (
        "Avatar ladder checkpoints must use the shared screenshot validator."
    )
    expected_helper_fragments = (
        "if __package__:",
        "from .visual_capture_validation import png_has_visible_content",
        "from support.visual_capture_validation import png_has_visible_content",
        "png_has_visible_content(",
        "minimum_pixels=128",
        "view.redraw()",
        "time.sleep(0.05)",
        "png-capture=retry",
        "PNG capture contains no visible rendered content",
    )
    for fragment in expected_helper_fragments:
        assert fragment in HELPERS, f"Shared avatar screenshot contract is missing {fragment!r}."
