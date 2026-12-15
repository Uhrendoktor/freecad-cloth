# Copyright (C) 2026 FreeCAD Cloth contributors
"""Regression tests for torso-depth and layered garment geometry helpers."""

import pytest

from tests.support.layered_outfit_support import (
    boundary_bounds_mm,
    circumscribed_section_vertices,
    envelope_panel_depth_origin_y,
    outer_shell_front_back_targets,
    panel_depth_profile_placement_y,
    sample_local_torso_depth,
    sample_surface_cross_section,
)


def test_panel_depth_envelope_preserves_clearance_across_intermediate_heights() -> None:
    """A panel profile must clear a curved torso at more than its two reference planes."""
    samples = (
        (0.0, -10.0, 10.0),
        (5.0, -20.0, 20.0),
        (10.0, -10.0, 10.0),
    )

    front_origin, front_shift = envelope_panel_depth_origin_y(
        -15.0,
        0.0,
        0.0,
        samples,
        clearance_mm=5.0,
        side="front",
    )
    back_origin, back_shift = envelope_panel_depth_origin_y(
        15.0,
        0.0,
        0.0,
        samples,
        clearance_mm=5.0,
        side="back",
    )

    assert front_origin == pytest.approx(-25.0)
    assert front_shift == pytest.approx(-10.0)
    assert back_origin == pytest.approx(25.0)
    assert back_shift == pytest.approx(10.0)
    assert all(
        front_y - front_origin >= 5.0 and back_origin - back_y >= 5.0
        for _z, front_y, back_y in samples
    )


def test_panel_depth_envelope_rejects_invalid_samples() -> None:
    """Malformed depth samples must not silently bypass a placement clearance."""
    with pytest.raises(ValueError, match="requires body samples"):
        envelope_panel_depth_origin_y(0.0, 0.0, 0.0, (), clearance_mm=5.0, side="front")
    with pytest.raises(ValueError, match="side must be front or back"):
        envelope_panel_depth_origin_y(
            0.0, 0.0, 0.0, ((0.0, -10.0, 10.0),), clearance_mm=5.0, side="middle"
        )


def test_surface_cross_section_interpolates_triangles_and_clips_to_torso_window() -> None:
    """Measure an exact mesh slice without mixing vertices from adjacent heights."""
    vertices = (
        (-2.0, -3.0, 0.0),
        (2.0, -3.0, 0.0),
        (2.0, 3.0, 0.0),
        (-2.0, 3.0, 0.0),
        (-2.0, -3.0, 1.0),
        (2.0, -3.0, 1.0),
        (2.0, 3.0, 1.0),
        (-2.0, 3.0, 1.0),
    )
    triangles = (
        (0, 5, 1),
        (0, 4, 5),
        (3, 2, 6),
        (3, 6, 7),
        (0, 3, 7),
        (0, 7, 4),
        (1, 5, 6),
        (1, 6, 2),
    )

    section = sample_surface_cross_section(
        vertices,
        triangles,
        center_x_mm=0.0,
        center_z_mm=0.5,
        half_width_mm=1.5,
    )

    assert section
    assert {point[2] for point in section} == {0.5}
    assert all(-1.5 <= point[0] <= 1.5 for point in section)
    assert max(abs(point[0]) for point in section) == pytest.approx(1.5)
    assert min(point[1] for point in section) == pytest.approx(-3.0)
    assert max(point[1] for point in section) == pytest.approx(3.0)


def test_surface_cross_section_rejects_invalid_triangles() -> None:
    """Malformed mesh indices must not produce silently incomplete anatomy."""
    with pytest.raises(ValueError, match="invalid vertex index"):
        sample_surface_cross_section(
            ((0.0, 0.0, 0.0), (1.0, 0.0, 1.0)),
            ((0, 1, 2),),
            center_x_mm=0.0,
            center_z_mm=0.5,
            half_width_mm=2.0,
        )


def test_local_torso_depth_uses_only_the_requested_height_band() -> None:
    """Do not let a lower-body maximum define the upper-back shirt plane."""
    vertices = [
        (x, y, z)
        for z, front_y, back_y in (
            (900.0, -150.0, 180.0),
            (1277.5, -92.0, 128.0),
        )
        for x in (-40.0, -20.0, 0.0, 20.0, 40.0)
        for y in (front_y, back_y)
    ]

    front_y, back_y, count = sample_local_torso_depth(
        vertices,
        center_x_mm=0.0,
        center_z_mm=1277.5,
        half_width_mm=60.0,
        half_height_mm=35.0,
        minimum_samples=10,
    )

    assert (front_y, back_y, count) == (-92.0, 128.0, 10)


def test_local_torso_depth_rejects_insufficient_and_degenerate_bands() -> None:
    """A local section must be measured, not silently replaced by a global bound."""
    with pytest.raises(ValueError, match="has 2 samples"):
        sample_local_torso_depth(
            ((0.0, -10.0, 100.0), (0.0, 10.0, 100.0)),
            center_x_mm=0.0,
            center_z_mm=100.0,
            half_width_mm=20.0,
            half_height_mm=10.0,
            minimum_samples=3,
        )
    with pytest.raises(ValueError, match="positive front/back extent"):
        sample_local_torso_depth(
            ((0.0, 4.0, 100.0), (1.0, 4.0, 101.0)),
            center_x_mm=0.5,
            center_z_mm=100.5,
            half_width_mm=20.0,
            half_height_mm=10.0,
            minimum_samples=2,
        )


def test_semantic_hem_bounds_ignore_lower_non_hem_panel_vertices() -> None:
    """A side/seam vertex must not be misreported as the authored hem's drift."""
    positions = (
        (-100.0, -90.0, 980.0),
        (0.0, -90.0, 982.0),
        (100.0, -90.0, 980.0),
        (150.0, -85.0, 869.0),
    )

    minimum, maximum = boundary_bounds_mm(positions, (0, 1, 2))

    assert minimum == (-100.0, -90.0, 980.0)
    assert maximum == (100.0, -90.0, 982.0)
    assert min(point[2] for point in positions) == 869.0


def test_boundary_bounds_reject_invalid_indices_and_duplicate_samples() -> None:
    """Semantic boundary telemetry requires an exact, non-empty particle chain."""
    positions = ((0.0, 0.0, 980.0), (1.0, 0.0, 980.0))
    with pytest.raises(ValueError, match="must not be empty"):
        boundary_bounds_mm(positions, ())
    with pytest.raises(ValueError, match="duplicate indices"):
        boundary_bounds_mm(positions, (0, 0))
    with pytest.raises(ValueError, match="invalid particle index"):
        boundary_bounds_mm(positions, (2,))


def test_outer_shirt_hem_stays_outside_the_waistband_envelope() -> None:
    """The outer shirt hem must preserve the requested front/back shell gap."""
    front_y, back_y = outer_shell_front_back_targets(
        inner_front_y_mm=-82.9,
        inner_back_y_mm=177.3,
        clearance_mm=8.0,
    )

    assert front_y == pytest.approx(-90.9)
    assert back_y == pytest.approx(185.3)
    assert -82.9 - front_y == pytest.approx(8.0)
    assert back_y - 177.3 == pytest.approx(8.0)


def test_outer_shell_front_back_targets_reject_invalid_envelopes() -> None:
    """Do not build a nested garment shell from malformed or negative dimensions."""
    with pytest.raises(ValueError, match="positive depth"):
        outer_shell_front_back_targets(10.0, 10.0, 8.0)
    with pytest.raises(ValueError, match="clearance must be positive"):
        outer_shell_front_back_targets(-10.0, 10.0, 0.0)


def test_panel_depth_profile_interpolates_hip_and_upper_torso_sections() -> None:
    """The tilted panel origin must interpolate the two measured body sections."""
    origin_y, slope = panel_depth_profile_placement_y(
        reference_y_mm=-90.0,
        reference_z_mm=920.0,
        support_y_mm=-113.0,
        support_z_mm=1277.5,
        panel_origin_z_mm=835.0,
    )

    assert slope == pytest.approx(-23.0 / 357.5)
    assert origin_y == pytest.approx(-90.0 + slope * (835.0 - 920.0))
    assert origin_y + slope * (920.0 - 835.0) == pytest.approx(-90.0)
    assert origin_y + slope * (1277.5 - 835.0) == pytest.approx(-113.0)



def test_circumscribed_section_polygon_tracks_asymmetric_anatomy_with_clearance() -> None:
    """Every facet must enclose the measured section with the requested offset."""
    import math

    section = tuple(
        (
            18.0 + 80.0 * math.cos(2.0 * math.pi * index / 360.0),
            -12.0 + 55.0 * math.sin(2.0 * math.pi * index / 360.0),
            920.0,
        )
        for index in range(360)
    ) + ((116.0, 7.0, 920.0),)
    vertices = circumscribed_section_vertices(
        section,
        segment_count=12,
        clearance_mm=6.0,
    )

    assert len(vertices) == 12
    angle_step = 2.0 * math.pi / 12.0
    for facet_index in range(12):
        normal_angle = -0.5 * math.pi + (facet_index + 0.5) * angle_step
        normal_x = math.cos(normal_angle)
        normal_y = math.sin(normal_angle)
        section_support = max(
            point[0] * normal_x + point[1] * normal_y for point in section
        )
        polygon_support = max(
            point[0] * normal_x + point[1] * normal_y for point in vertices
        )
        assert polygon_support - section_support == pytest.approx(6.0, abs=1e-8)


def test_circumscribed_section_polygon_rejects_invalid_inputs() -> None:
    """The measured-section envelope must not silently accept degenerate input."""
    with pytest.raises(ValueError, match="at least three facets"):
        circumscribed_section_vertices(
            ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)),
            segment_count=2,
            clearance_mm=6.0,
        )
    with pytest.raises(ValueError, match="three distinct points"):
        circumscribed_section_vertices(
            ((0.0, 0.0), (0.0, 0.0), (0.0, 0.0)),
            segment_count=12,
            clearance_mm=6.0,
        )
    with pytest.raises(ValueError, match="clearance and angle"):
        circumscribed_section_vertices(
            ((0.0, 0.0), (1.0, 0.0), (0.0, 1.0)),
            segment_count=12,
            clearance_mm=-1.0,
        )
