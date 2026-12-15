# Copyright (C) 2026 FreeCAD Cloth contributors
"""Body-depth sampling and garment-panel placement helpers for free-drape fixtures."""

from __future__ import annotations

from collections.abc import Sequence
from math import cos, isfinite, pi, sin


def envelope_panel_depth_origin_y(
    origin_y_mm: float,
    depth_slope: float,
    reference_z_mm: float,
    depth_samples: Sequence[tuple[float, float, float]],
    *,
    clearance_mm: float,
    side: str,
) -> tuple[float, float]:
    """Shift a linear panel depth profile outwards to clear every sampled body band.

    Args:
        origin_y_mm: Current panel-origin Y coordinate at the reference height.
        depth_slope: Change in panel Y per millimetre of world Z.
        reference_z_mm: World Z coordinate corresponding to origin_y_mm.
        depth_samples: (world Z, front-most Y, back-most Y) body samples.
        clearance_mm: Required non-negative body-to-cloth separation.
        side: "front" for the negative-Y shell or "back" for the positive-Y shell.

    Returns:
        Adjusted origin Y and its signed outward shift (negative front, positive back).

    Raises:
        ValueError: If coordinates, side, or samples are invalid.
    """
    values = (origin_y_mm, depth_slope, reference_z_mm, clearance_mm)
    if not all(isfinite(float(value)) for value in values):
        raise ValueError("panel depth envelope coordinates must be finite")
    if clearance_mm < 0.0:
        raise ValueError("panel depth envelope clearance must be non-negative")
    if side not in ("front", "back"):
        raise ValueError("panel depth envelope side must be front or back")
    if not depth_samples:
        raise ValueError("panel depth envelope requires body samples")

    margins: list[float] = []
    for sample in depth_samples:
        if len(sample) != 3:
            raise ValueError("panel depth samples must contain Z, front Y and back Y")
        sample_z, front_y, back_y = (float(value) for value in sample)
        if not all(isfinite(value) for value in (sample_z, front_y, back_y)):
            raise ValueError("panel depth samples must be finite")
        panel_y = float(origin_y_mm) + float(depth_slope) * (sample_z - float(reference_z_mm))
        if side == "front":
            margins.append(front_y - float(clearance_mm) - panel_y)
        else:
            margins.append(panel_y - (back_y + float(clearance_mm)))

    minimum_margin = min(margins)
    if minimum_margin >= 0.0:
        return float(origin_y_mm), 0.0
    shift_y = minimum_margin if side == "front" else -minimum_margin
    return float(origin_y_mm) + shift_y, shift_y


def sample_surface_cross_section(
    vertices: Sequence[Sequence[float]],
    triangles: Sequence[Sequence[int]],
    *,
    center_x_mm: float,
    center_z_mm: float,
    half_width_mm: float,
) -> tuple[tuple[float, float, float], ...]:
    """Intersect a triangulated body surface with one exact horizontal plane.

    Args:
        vertices: Closed mannequin surface vertices in world millimetres.
        triangles: Triangle indices into the vertex sequence.
        center_x_mm: Left/right centre of the torso section.
        center_z_mm: Exact world Z coordinate of the requested section.
        half_width_mm: Lateral torso window around center_x_mm.

    Returns:
        Unique XYZ points where the plane intersects the surface inside the torso window.

    Raises:
        ValueError: If geometry, coordinates, or sampling extents are invalid.
    """
    numeric = (center_x_mm, center_z_mm, half_width_mm)
    if not all(isfinite(float(value)) for value in numeric):
        raise ValueError("cross-section coordinates and extents must be finite")
    if half_width_mm <= 0.0:
        raise ValueError("cross-section half-width must be positive")

    checked_vertices: list[tuple[float, float, float]] = []
    for vertex in vertices:
        if len(vertex) != 3:
            raise ValueError("mannequin surface vertices must contain XYZ coordinates")
        x, y, z = (float(value) for value in vertex)
        point = (x, y, z)
        if not all(isfinite(value) for value in point):
            raise ValueError("mannequin surface vertices must be finite")
        checked_vertices.append(point)

    plane_tolerance_mm = 1e-8
    left_x = float(center_x_mm) - float(half_width_mm)
    right_x = float(center_x_mm) + float(half_width_mm)
    samples: dict[tuple[float, float, float], tuple[float, float, float]] = {}

    def add_sample(point: tuple[float, float, float]) -> None:
        if left_x - plane_tolerance_mm <= point[0] <= right_x + plane_tolerance_mm:
            normalized = (float(point[0]), float(point[1]), float(center_z_mm))
            key = (round(normalized[0], 6), round(normalized[1], 6), round(normalized[2], 6))
            samples[key] = normalized

    for triangle in triangles:
        if len(triangle) != 3:
            raise ValueError("mannequin surface triangles must contain three indices")
        indices = tuple(triangle)
        if any(
            isinstance(index, bool)
            or not isinstance(index, int)
            or not 0 <= index < len(checked_vertices)
            for index in indices
        ):
            raise ValueError("mannequin surface triangle contains an invalid vertex index")
        points = tuple(checked_vertices[index] for index in indices)
        intersections: dict[tuple[float, float, float], tuple[float, float, float]] = {}
        for first_index, second_index in ((0, 1), (1, 2), (2, 0)):
            first = points[first_index]
            second = points[second_index]
            first_delta = first[2] - float(center_z_mm)
            second_delta = second[2] - float(center_z_mm)

            if abs(first_delta) <= plane_tolerance_mm:
                intersections[(round(first[0], 6), round(first[1], 6), round(first[2], 6))] = first
            if abs(second_delta) <= plane_tolerance_mm:
                second_key = (
                    round(second[0], 6),
                    round(second[1], 6),
                    round(second[2], 6),
                )
                intersections[second_key] = second
            if (first_delta < 0.0 < second_delta) or (second_delta < 0.0 < first_delta):
                fraction = first_delta / (first_delta - second_delta)
                crossing = (
                    first[0] + fraction * (second[0] - first[0]),
                    first[1] + fraction * (second[1] - first[1]),
                    float(center_z_mm),
                )
                crossing_key = (
                    round(crossing[0], 6),
                    round(crossing[1], 6),
                    round(crossing[2], 6),
                )
                intersections[crossing_key] = crossing

        local_points = tuple(intersections.values())
        for point in local_points:
            add_sample(point)

        # Clip each section segment to the torso window at its exact lateral edge.
        for first_index, first in enumerate(local_points):
            for second in local_points[first_index + 1 :]:
                delta_x = second[0] - first[0]
                if abs(delta_x) <= plane_tolerance_mm:
                    continue
                for boundary_x in (left_x, right_x):
                    fraction = (boundary_x - first[0]) / delta_x
                    if 0.0 < fraction < 1.0:
                        crossing = (
                            boundary_x,
                            first[1] + fraction * (second[1] - first[1]),
                            float(center_z_mm),
                        )
                        add_sample(crossing)

    if not samples:
        raise ValueError("no mannequin surface intersects the requested torso cross-section")
    return tuple(samples[key] for key in sorted(samples))


def sample_local_torso_depth(
    vertices: Sequence[Sequence[float]],
    *,
    center_x_mm: float,
    center_z_mm: float,
    half_width_mm: float,
    half_height_mm: float,
    minimum_samples: int = 50,
) -> tuple[float, float, int]:
    """Measure front/back torso depth within one local anatomical band.

    Args:
        vertices: Closed mannequin surface vertices in world millimetres.
        center_x_mm: Left/right centre of the mannequin cross-section.
        center_z_mm: Height of the requested anatomical band.
        half_width_mm: Maximum lateral distance from the centreline.
        half_height_mm: Half-height of the local sampling band.
        minimum_samples: Minimum number of surface vertices required.

    Returns:
        Minimum front Y, maximum back Y, and the number of sampled vertices.

    Raises:
        ValueError: If inputs are invalid or the local band has too few samples.
    """
    numeric = (center_x_mm, center_z_mm, half_width_mm, half_height_mm)
    if not all(isfinite(float(value)) for value in numeric):
        raise ValueError("torso depth sample coordinates and extents must be finite")
    if half_width_mm <= 0.0 or half_height_mm <= 0.0:
        raise ValueError("torso depth sample extents must be positive")
    if (
        isinstance(minimum_samples, bool)
        or not isinstance(minimum_samples, int)
        or minimum_samples < 1
    ):
        raise ValueError("minimum torso sample count must be a positive integer")

    depths = []
    for vertex in vertices:
        if len(vertex) != 3:
            raise ValueError("mannequin surface vertices must contain XYZ coordinates")
        x, y, z = (float(value) for value in vertex)
        if not all(isfinite(value) for value in (x, y, z)):
            raise ValueError("mannequin surface vertices must be finite")
        if abs(x - center_x_mm) <= half_width_mm and abs(z - center_z_mm) <= half_height_mm:
            depths.append(y)
    if len(depths) < minimum_samples:
        raise ValueError(
            "local torso depth band has %d samples; requires at least %d"
            % (len(depths), minimum_samples)
        )
    front_y = min(depths)
    back_y = max(depths)
    if not back_y > front_y:
        raise ValueError("local torso depth band must have positive front/back extent")
    return front_y, back_y, len(depths)


def boundary_bounds_mm(
    positions: Sequence[Sequence[float]],
    particle_indices: Sequence[int],
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Measure the XYZ bounds of an authored boundary particle chain only.

    Args:
        positions: Current global solver-particle coordinates in millimetres.
        particle_indices: Unique global particle indices belonging to one semantic edge.

    Returns:
        Minimum and maximum XYZ coordinates for the selected boundary chain.

    Raises:
        ValueError: If the chain is empty, indices are invalid, or points are non-finite.
    """
    indices = tuple(particle_indices)
    if not indices:
        raise ValueError("semantic boundary particle chain must not be empty")
    if len(indices) != len(set(indices)):
        raise ValueError("semantic boundary particle chain contains duplicate indices")
    selected_points = []
    for index in indices:
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(positions):
            raise ValueError("semantic boundary contains an invalid particle index")
        point = tuple(float(value) for value in positions[index])
        if len(point) != 3 or not all(isfinite(value) for value in point):
            raise ValueError("semantic boundary particle coordinates must be finite XYZ")
        selected_points.append(point)
    minimum = tuple(min(point[axis] for point in selected_points) for axis in range(3))
    maximum = tuple(max(point[axis] for point in selected_points) for axis in range(3))
    return minimum, maximum


def outer_shell_front_back_targets(
    inner_front_y_mm: float,
    inner_back_y_mm: float,
    clearance_mm: float,
) -> tuple[float, float]:
    """Place an outer garment hem beyond an inner shell's front/back envelope.

    Args:
        inner_front_y_mm: Front-most Y coordinate of the inner garment shell.
        inner_back_y_mm: Back-most Y coordinate of the inner garment shell.
        clearance_mm: Required positive separation in millimetres.

    Returns:
        Front and back Y coordinates for the outside of the outer garment.

    Raises:
        ValueError: If the inner envelope is degenerate or the clearance is invalid.
    """
    values = (float(inner_front_y_mm), float(inner_back_y_mm), float(clearance_mm))
    if not all(isfinite(value) for value in values):
        raise ValueError("nested garment shell coordinates must be finite")
    front_y, back_y, clearance = values
    if back_y <= front_y:
        raise ValueError("inner garment front/back envelope must have positive depth")
    if clearance <= 0.0:
        raise ValueError("outer garment clearance must be positive")
    return front_y - clearance, back_y + clearance


def panel_depth_profile_placement_y(
    reference_y_mm: float,
    reference_z_mm: float,
    support_y_mm: float,
    support_z_mm: float,
    panel_origin_z_mm: float,
) -> tuple[float, float]:
    """Fit a linear Y-versus-height profile for a planar Sketcher panel.

    Args:
        reference_y_mm: Target panel depth at the hip reference height.
        reference_z_mm: Hip reference height in world millimetres.
        support_y_mm: Target panel depth at the upper-torso support height.
        support_z_mm: Upper-torso support height in world millimetres.
        panel_origin_z_mm: World Z coordinate of the panel's local origin.

    Returns:
        Panel-origin Y coordinate and world-depth slope in mm/mm.

    Raises:
        ValueError: If any coordinate is non-finite or the two heights coincide.
    """
    values = (
        reference_y_mm,
        reference_z_mm,
        support_y_mm,
        support_z_mm,
        panel_origin_z_mm,
    )
    if not all(isfinite(float(value)) for value in values):
        raise ValueError("panel depth profile coordinates must be finite")
    delta_z = float(support_z_mm) - float(reference_z_mm)
    if abs(delta_z) <= 1e-9:
        raise ValueError("panel depth profile reference and support heights must differ")
    slope = (float(support_y_mm) - float(reference_y_mm)) / delta_z
    origin_y = float(reference_y_mm) + slope * (float(panel_origin_z_mm) - float(reference_z_mm))
    return origin_y, slope


def circumscribed_section_vertices(
    points: Sequence[Sequence[float]],
    *,
    segment_count: int,
    clearance_mm: float,
    start_angle_rad: float = -0.5 * pi,
) -> tuple[tuple[float, float], ...]:
    """Build a circumscribed polygon around a measured horizontal body section.

    Each facet is offset from the section's convex support line by the requested
    clearance, following asymmetric anatomy without an elliptical radius estimate.
    """
    if (
        isinstance(segment_count, bool)
        or not isinstance(segment_count, int)
        or segment_count < 3
    ):
        raise ValueError("section polygon requires at least three facets")
    numeric = (float(clearance_mm), float(start_angle_rad))
    if not all(isfinite(value) for value in numeric) or clearance_mm < 0.0:
        raise ValueError(
            "section polygon clearance and angle must be finite and clearance non-negative"
        )
    checked_points: list[tuple[float, float]] = []
    for point in points:
        if len(point) < 2:
            raise ValueError("section polygon points must contain at least XY coordinates")
        x, y = float(point[0]), float(point[1])
        if not isfinite(x) or not isfinite(y):
            raise ValueError("section polygon points must be finite")
        checked_points.append((x, y))
    if len(set(checked_points)) < 3:
        raise ValueError("section polygon requires at least three distinct points")

    angle_step = 2.0 * pi / float(segment_count)
    support_offsets: list[float] = []
    for facet_index in range(segment_count):
        normal_angle = start_angle_rad + (facet_index + 0.5) * angle_step
        normal_x = cos(normal_angle)
        normal_y = sin(normal_angle)
        maximum_support = max(
            x * normal_x + y * normal_y for x, y in checked_points
        )
        support_offsets.append(maximum_support + float(clearance_mm))

    vertices: list[tuple[float, float]] = []
    for vertex_index in range(segment_count):
        previous_facet = (vertex_index - 1) % segment_count
        previous_angle = start_angle_rad + (previous_facet + 0.5) * angle_step
        current_angle = start_angle_rad + (vertex_index + 0.5) * angle_step
        previous_support = support_offsets[previous_facet]
        current_support = support_offsets[vertex_index]
        determinant = sin(current_angle - previous_angle)
        if abs(determinant) <= 1e-12:
            raise ValueError("section polygon contains parallel adjacent support lines")
        x = (
            previous_support * sin(current_angle)
            - sin(previous_angle) * current_support
        ) / determinant
        y = (
            cos(previous_angle) * current_support
            - previous_support * cos(current_angle)
        ) / determinant
        if not isfinite(x) or not isfinite(y):
            raise ValueError("section polygon construction produced a non-finite vertex")
        vertices.append((float(x), float(y)))
    return tuple(vertices)
