# Copyright (C) 2026 FreeCAD Cloth contributors
"""Verify material, tessellation, solver, and readiness contracts."""

from itertools import pairwise
from math import dist
from types import SimpleNamespace
from typing import Never

import pytest

from freecad_cloth.pattern.PatternIR import BoundaryIR, PieceIR
from freecad_cloth.pattern.PatternModel import PatternPiece
from freecad_cloth.simulation.cloth_backend import validate_pinned_stitch_pairs
from freecad_cloth.simulation.SimulationMeshQuality import quality_piece_mesh
from freecad_cloth.simulation.SimulationQuality import (
    QUALITY_PRESETS,
    FabricMaterial,
    normalize_color_rgb,
    preset,
    solver_parameters,
)
from freecad_cloth.simulation.SimulationQualityRuntime import (
    QualitySimulationProxy,
    quality_discretization,
)
from freecad_cloth.simulation.WorkflowReadinessGui import (
    WorkflowStep,
    build_workflow_checklist,
)

_EXPECTED_QUALITY_NAMES = ("Fast", "Balanced", "Final")
_EXPECTED_FINAL_PARTICLE_DISTANCE_MM = 2.0
_EXPECTED_FINAL_ITERATIONS = 16
_EXPECTED_FINAL_SUBSTEPS = 2
_EXPECTED_DENSITY_G_M2 = 150.0
_EXPECTED_THICKNESS_MM = 0.5
_EXPECTED_SPECULAR = 0.25
_EXPECTED_ROUGHNESS = 0.65
_EXPECTED_TRANSPARENCY = 0.0
_EXPECTED_BYTE_COLOR = (184 / 255.0, 87 / 255.0, 117 / 255.0)
_MINIMUM_EDGE_PARTICLES = 3
_EXPECTED_BOUNDARY_EDGE_COUNT = 4
_MINIMUM_REFINED_TRIANGLES = 100
_MINIMUM_BOUNDARY_CHAIN_POINTS = 2
_MAXIMUM_EDGE_SPAN_MM = 20.000001
_PROXY_SCHEMA_VERSION = 1
_COLOR_NORMALIZATION_MESSAGE = "Normalize supported color formats and reject invalid channels."
_BOUNDARY_CONTRACT_MESSAGE = "Preserve authored boundaries and require material tessellation."
_PINNED_STITCH_ERROR_PATTERN = (
    r"impossible pinned-pinned sewing constraint: seam=TunicRightShoulder "
    r"particle_a=0 particle_b=1 initial_separation=327\.943695000 mm"
)


def _quality_piece_object(piece: PatternPiece) -> SimpleNamespace:
    """Adapt a piece to the minimal placement contract consumed by the mesh builder.

    Args:
        piece: Authored pattern piece whose identity is preserved.

    Returns:
        A FreeCAD-like namespace exposing the identifier and native placement.
    """
    return SimpleNamespace(
        SewingOutline=repr(piece.outline),
        DraftingBoundary=repr(piece.outline),
        PieceId=piece.id,
        Placement=None,
    )


def _quality_piece_ir(piece: PatternPiece) -> PieceIR:
    """Build explicit solver-neutral boundaries for quality mesh tests.

    Args:
        piece: Authored rectangular pattern used to construct the semantic boundaries.

    Returns:
        Validated PatternIR input independent of legacy cached outline properties.
    """
    outline = tuple((float(point[0]), float(point[1])) for point in piece.outline)
    boundaries = tuple(
        BoundaryIR(
            id=f"{piece.id}:edge-{index}",
            kind="line",
            samples=((start[0], start[1], 0.0), (end[0], end[1], 0.0)),
        )
        for index, (start, end) in enumerate(zip(outline, (*outline[1:], outline[0]), strict=True))
    )
    result = PieceIR(id=piece.id, name="Test", boundaries=boundaries)
    result.validate()
    return result


def test_quality_presets_are_monotonic_and_distinct() -> None:
    """Keep presets ordered from fast/coarse to final/fine."""
    assert set(QUALITY_PRESETS) == set(_EXPECTED_QUALITY_NAMES), (
        "Quality presets must remain distinct and ordered from coarse to fine."
    )
    assert preset("Fast").particle_distance > preset("Balanced").particle_distance, (
        "Quality presets must remain distinct and ordered from coarse to fine."
    )
    assert preset("Balanced").particle_distance > preset("Final").particle_distance, (
        "Quality presets must remain distinct and ordered from coarse to fine."
    )
    assert preset("Fast").solver_iterations < preset("Final").solver_iterations, (
        "Quality presets must remain distinct and ordered from coarse to fine."
    )


def test_material_defaults_and_solver_parameters() -> None:
    """Preserve default material measurements and the Final solver controls."""
    material = FabricMaterial()
    params = solver_parameters(preset("Final"), material)
    assert params["particle_distance"] == _EXPECTED_FINAL_PARTICLE_DISTANCE_MM, (
        "The Final preset and default fabric must retain canonical solver parameters."
    )
    assert params["iterations"] == _EXPECTED_FINAL_ITERATIONS, (
        "The Final preset and default fabric must retain canonical solver parameters."
    )
    assert params["substeps"] == _EXPECTED_FINAL_SUBSTEPS, (
        "The Final preset and default fabric must retain canonical solver parameters."
    )
    assert params["density_g_m2"] == _EXPECTED_DENSITY_G_M2, (
        "The Final preset and default fabric must retain canonical solver parameters."
    )
    assert params["thickness_mm"] == _EXPECTED_THICKNESS_MM, (
        "The Final preset and default fabric must retain canonical solver parameters."
    )


def test_material_validation_rejects_invalid_values() -> None:
    """Reject material parameters outside supported physical ranges."""
    invalid = (
        (lambda: FabricMaterial(density_g_m2=0).validate(), "density must be positive"),
        (lambda: FabricMaterial(thickness_mm=0).validate(), "thickness must be positive"),
        (lambda: FabricMaterial(stretch=1.1).validate(), "stretch must be between"),
        (lambda: FabricMaterial(shear=-0.1).validate(), "shear must be between"),
        (lambda: FabricMaterial(bend=2).validate(), "bend must be between"),
        (lambda: FabricMaterial(friction=-1).validate(), "friction must be between"),
    )
    for construct, expected_message in invalid:
        with pytest.raises(ValueError, match=expected_message):
            construct()


def test_material_validation_rejects_nonfinite_density_and_thickness() -> None:
    """Reject non-finite density and thickness measurements."""
    for value in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError, match="density must be positive and finite"):
            FabricMaterial(density_g_m2=value).validate()
        with pytest.raises(ValueError, match="thickness must be positive and finite"):
            FabricMaterial(thickness_mm=value).validate()


def test_material_presentation_defaults_and_validation() -> None:
    """Preserve presentation defaults and reject malformed display values."""
    material = FabricMaterial()
    assert material.color_rgb == (0.72, 0.34, 0.46), (
        "Material presentation defaults must stay stable and malformed values must fail."
    )
    assert material.specular == _EXPECTED_SPECULAR, (
        "Material presentation defaults must stay stable and malformed values must fail."
    )
    assert material.roughness == _EXPECTED_ROUGHNESS, (
        "Material presentation defaults must stay stable and malformed values must fail."
    )
    assert material.transparency == _EXPECTED_TRANSPARENCY, (
        "Material presentation defaults must stay stable and malformed values must fail."
    )
    assert material.validate() is material, (
        "Material presentation defaults must stay stable and malformed values must fail."
    )
    with pytest.raises(ValueError, match="at least three channels"):
        FabricMaterial(color_rgb=(1.0, 0.0)).validate()
    with pytest.raises(ValueError, match="roughness must be between"):
        FabricMaterial(roughness=1.1).validate()
    with pytest.raises(ValueError, match="transparency must be between"):
        FabricMaterial(transparency=101).validate()


def test_material_color_normalizes_freecad_property_color_shapes() -> None:
    """Normalize FreeCAD RGBA and byte-channel colors into RGB floats."""
    assert normalize_color_rgb((0.72, 0.34, 0.46, 0.0)) == (0.72, 0.34, 0.46), (
        _COLOR_NORMALIZATION_MESSAGE
    )
    assert normalize_color_rgb((184, 87, 117, 255)) == _EXPECTED_BYTE_COLOR, (
        _COLOR_NORMALIZATION_MESSAGE
    )
    with pytest.raises(ValueError, match="color_rgb channels must be between"):
        normalize_color_rgb((300, 0, 0))


def test_unknown_quality_rejected() -> None:
    """Reject a quality name outside the supported preset set."""
    with pytest.raises(ValueError, match="unknown simulation quality preset"):
        preset("Ultra")


def test_quality_discretization_increases_with_smaller_particle_distance() -> None:
    """Refine the mesh when target particle distance decreases."""
    coarse = quality_discretization(4, 320.0, preset("Fast").particle_distance)
    fine = quality_discretization(4, 320.0, preset("Final").particle_distance)
    assert fine > coarse, "Smaller particle distance must increase mesh discretization."


def test_pattern_mesh_density_changes_with_particle_distance() -> None:
    """Show that finer particle spacing generates more mesh points."""
    piece = PatternPiece("Test", [(0, 0), (100, 0), (100, 60), (0, 60)], id="test")
    piece_obj = _quality_piece_object(piece)
    coarse = quality_piece_mesh(piece_obj, 100.0, 20.0, piece_ir=_quality_piece_ir(piece))
    fine = quality_piece_mesh(piece_obj, 100.0, 5.0, piece_ir=_quality_piece_ir(piece))
    assert len(fine[0]) > len(coarse[0]), "Finer particle spacing must produce more mesh vertices."


def test_boundary_spacing_refines_seams_without_refining_interior_area() -> None:
    """Refine semantic edges while retaining the coarser interior triangulation."""
    piece = PatternPiece("Test", [(0, 0), (120, 0), (120, 60), (0, 60)], id="boundary-density")
    piece_obj = _quality_piece_object(piece)
    piece_ir = _quality_piece_ir(piece)
    coarse = quality_piece_mesh(piece_obj, 100.0, 20.0, piece_ir=piece_ir)
    local = quality_piece_mesh(
        piece_obj,
        100.0,
        20.0,
        piece_ir=piece_ir,
        boundary_particle_distance=13.0,
    )
    globally_fine = quality_piece_mesh(piece_obj, 100.0, 13.0, piece_ir=piece_ir)

    local_edge_counts = [len(edge) for edge in local[2]]
    fine_edge_counts = [len(edge) for edge in globally_fine[2]]
    assert local_edge_counts == fine_edge_counts, (
        "Local boundary resolution must match the requested fine seam sampling."
    )
    assert len(local[0]) > len(coarse[0]), (
        "Local boundary resolution must add real semantic edge vertices."
    )
    assert len(local[0]) < len(globally_fine[0]), (
        "Local boundary resolution must not refine the interior to the fine edge spacing."
    )
    for edge in local[2]:
        maximum_edge_span = max(
            dist(local[0][first], local[0][second]) for first, second in pairwise(edge)
        )
        assert maximum_edge_span <= 13.000001, (
            "Every semantic edge span must satisfy the boundary-specific spacing."
        )


def test_boundary_spacing_cannot_be_coarser_than_interior_spacing() -> None:
    """Reject a boundary override that would exceed the global maximum mesh spacing."""
    piece = PatternPiece("Test", [(0, 0), (100, 0), (100, 60), (0, 60)], id="boundary-spacing")
    with pytest.raises(ValueError, match="cannot exceed particle_distance"):
        quality_piece_mesh(
            _quality_piece_object(piece),
            100.0,
            20.0,
            piece_ir=_quality_piece_ir(piece),
            boundary_particle_distance=24.0,
        )


def test_quality_seam_edges_have_interior_particles() -> None:
    """Populate refined seam boundaries with interior edge particles."""
    piece = PatternPiece("Test", [(0, 0), (120, 0), (120, 60), (0, 60)], id="test")
    piece_obj = _quality_piece_object(piece)
    positions, _triangles, boundary = quality_piece_mesh(
        piece_obj, 100.0, 20.0, piece_ir=_quality_piece_ir(piece)
    )
    assert len(boundary) == _EXPECTED_BOUNDARY_EDGE_COUNT, (
        "Refined seam edges must contain interior particles within the spacing budget."
    )
    assert all(len(edge) >= _MINIMUM_EDGE_PARTICLES for edge in boundary), (
        "Refined seam edges must contain interior particles within the spacing budget."
    )
    for edge in boundary:
        maximum_edge_span = max(
            dist(positions[first], positions[second]) for first, second in pairwise(edge)
        )
        assert maximum_edge_span <= _MAXIMUM_EDGE_SPAN_MM, (
            "Refined seam edges must contain interior particles within the spacing budget."
        )


def test_refinement_preserves_authored_boundary_and_materially_tessellates() -> None:
    """Preserve authored edge endpoints while refining faces and vertices."""
    piece = PatternPiece("Test", [(0, 0), (100, 0), (100, 60), (0, 60)], id="test")
    piece_obj = _quality_piece_object(piece)
    positions, triangles, boundary = quality_piece_mesh(
        piece_obj, 100.0, 2.0, piece_ir=_quality_piece_ir(piece)
    )
    # Constrained Delaunay preserves the authored outline as semantic
    # boundary chains; refinement adds interior vertices and triangles.
    assert len(boundary) == len(piece.outline), _BOUNDARY_CONTRACT_MESSAGE
    assert len(triangles) > _MINIMUM_REFINED_TRIANGLES, _BOUNDARY_CONTRACT_MESSAGE
    assert sum(len(chain) for chain in boundary) > len(piece.outline), _BOUNDARY_CONTRACT_MESSAGE
    assert len(positions) > len(piece.outline), _BOUNDARY_CONTRACT_MESSAGE
    for edge_index, chain in enumerate(boundary):
        expected_start = piece.outline[edge_index]
        expected_end = piece.outline[(edge_index + 1) % len(piece.outline)]
        assert len(chain) >= _MINIMUM_BOUNDARY_CHAIN_POINTS, _BOUNDARY_CONTRACT_MESSAGE
        assert positions[chain[0]][:2] == expected_start, _BOUNDARY_CONTRACT_MESSAGE
        assert positions[chain[-1]][:2] == expected_end, _BOUNDARY_CONTRACT_MESSAGE


def test_quality_proxy_keeps_solver_state_outside_serialized_object_dict() -> None:
    """Keep rebuildable solver state out of serialized proxy attributes."""
    proxy = QualitySimulationProxy()
    assert proxy.__getstate__() == {"schema": _PROXY_SCHEMA_VERSION}, (
        "Solver state must stay out of serialization and be reset after restore."
    )
    assert "_base" not in proxy.__dict__, (
        "Solver state must stay out of serialization and be reset after restore."
    )
    assert proxy.last_steps == 0, (
        "Solver state must stay out of serialization and be reset after restore."
    )
    proxy.onDocumentRestored(None)
    assert proxy.last_steps == 0, (
        "Solver state must stay out of serialization and be reset after restore."
    )


def test_pinned_pinned_stitch_rejects_nonzero_initial_separation() -> None:
    """Reject a pinned stitch whose initial endpoints are far apart."""
    positions = ((0.0, 0.0, 0.0), (327.943695, 0.0, 0.0))
    records = (("TunicRightShoulder", "Front", "Back", ((0, 1),)),)
    with pytest.raises(ValueError, match=_PINNED_STITCH_ERROR_PATTERN):
        validate_pinned_stitch_pairs(positions, (0, 1), records)


def test_pinned_pinned_stitch_allows_numerical_zero() -> None:
    """Allow pinned stitch separation within numerical-zero tolerance."""
    positions = ((0.0, 0.0, 0.0), (1.0e-12, 0.0, 0.0))
    records = (("test-seam", "A", "B", ((0, 1),)),)
    validate_pinned_stitch_pairs(positions, (0, 1), records)


def _readiness_piece(name: str) -> SimpleNamespace:
    """Create a minimal PatternPiece-like object for readiness tests.

    Args:
        name: Stable fake document-object name.

    Returns:
        A namespace exposing the PatternPiece discriminator and name.
    """
    return SimpleNamespace(Name=name, PatternType="PatternPiece")


def _readiness_scene(
    pieces: tuple[object, ...] = (),
    extra_objects: tuple[object, ...] = (),
    *,
    fitting: object | None = None,
) -> SimpleNamespace:
    """Create a minimal simulation/document pair for readiness tests.

    Args:
        pieces: Pattern pieces assigned to the fake simulation.
        extra_objects: Other document objects, such as semantic seams.
        fitting: Optional persistent fitting-scene stand-in.

    Returns:
        A namespace exposing a simulation, its target and its document.
    """
    objects = (*pieces, *extra_objects)
    if fitting is not None:
        objects = (*objects, fitting)
    document = SimpleNamespace(Objects=objects)
    return SimpleNamespace(
        Document=document,
        ClothPieces=pieces,
        DrapeTarget=object(),
    )


def _readiness_target_status(
    _target: object | None,
    state: str = "ready",
) -> dict[str, object]:
    """Return a deterministic fake target status.

    Args:
        _target: Target reference, unused by this deterministic fixture.
        state: Status string to return.

    Returns:
        The target state and its user-facing message.
    """
    return {
        "state": state,
        "message": (
            "Drape target is current" if state == "ready" else "Drape target needs refresh"
        ),
    }


def _readiness_rows(
    scene: object | None,
    state: str = "ready",
) -> dict[str, WorkflowStep]:
    """Index checklist rows by their stable key.

    Args:
        scene: Simulation scene being checked, or None.
        state: Target state returned by the fake status provider.

    Returns:
        Checklist steps indexed by their stable key.
    """
    return {
        step.key: step
        for step in build_workflow_checklist(
            scene,
            target_status_fn=lambda target: _readiness_target_status(target, state),
        )
    }


def test_readiness_missing_scene_explains_first_steps_and_blocks_simulation() -> None:
    """A missing scene produces setup guidance and blocks simulation."""
    rows = {step.key: step for step in build_workflow_checklist(None)}
    assert rows["patterns"].state == "next", (
        "A missing scene must direct users to setup and block simulation."
    )
    assert rows["target"].state == "blocked", (
        "A missing scene must direct users to setup and block simulation."
    )
    assert rows["simulation"].state == "blocked", (
        "A missing scene must direct users to setup and block simulation."
    )
    assert "Cloth Pattern" in rows["patterns"].message, (
        "A missing scene must direct users to setup and block simulation."
    )


def test_readiness_distinguishes_unassigned_document_pieces() -> None:
    """Existing but unassigned pieces receive a specific actionable message."""
    piece = _readiness_piece("Front")
    scene = _readiness_scene((), (piece,))
    rows = _readiness_rows(scene, "stale")
    assert rows["patterns"].state == "next", (
        "Unassigned pieces must be distinguished and simulation must remain blocked."
    )
    assert "exist in the document" in rows["patterns"].message, (
        "Unassigned pieces must be distinguished and simulation must remain blocked."
    )
    assert rows["target"].state == "blocked", (
        "Unassigned pieces must be distinguished and simulation must remain blocked."
    )
    assert rows["simulation"].state == "blocked", (
        "Unassigned pieces must be distinguished and simulation must remain blocked."
    )


def test_readiness_unsewn_multi_piece_setup_is_reviewable() -> None:
    """Missing sewing prompts a review without hard-blocking diagnostic cases."""
    scene = _readiness_scene((_readiness_piece("Front"), _readiness_piece("Back")))
    rows = _readiness_rows(scene)
    assert rows["patterns"].state == "ready", (
        "Unsewn multi-piece setup must remain reviewable without blocking simulation."
    )
    assert rows["sewing"].state == "review", (
        "Unsewn multi-piece setup must remain reviewable without blocking simulation."
    )
    assert rows["target"].state == "ready", (
        "Unsewn multi-piece setup must remain reviewable without blocking simulation."
    )
    assert rows["simulation"].state == "ready", (
        "Unsewn multi-piece setup must remain reviewable without blocking simulation."
    )
    assert "unsewn tests remain valid" in rows["sewing"].message, (
        "Unsewn multi-piece setup must remain reviewable without blocking simulation."
    )


def test_readiness_reports_fully_placed_sewn_garment() -> None:
    """Sewing relationships and saved placements report a ready arrangement."""
    front = _readiness_piece("Front")
    back = _readiness_piece("Back")
    seam = SimpleNamespace(
        SewingType="Seam",
        SeamId="seam-front-back",
        PieceA=front,
        PieceB=back,
    )
    fitting = SimpleNamespace(
        FittingType="FittingScene",
        PatternPieces=(front, back),
        PiecePlacements=(object(), object()),
    )
    rows = _readiness_rows(_readiness_scene((front, back), (seam,), fitting=fitting))
    assert rows["sewing"].state == "ready", (
        "Sewn pieces with saved placements must report readiness."
    )
    assert rows["arrangement"].state == "ready", (
        "Sewn pieces with saved placements must report readiness."
    )
    assert "2 saved placement(s)" in rows["arrangement"].message, (
        "Sewn pieces with saved placements must report readiness."
    )


def test_readiness_target_inspection_failure_blocks_simulation() -> None:
    """Target-inspection failure never advertises simulation readiness."""

    def fail(_target: object | None) -> Never:
        """Simulate a target inspection error.

        Args:
            _target: Target reference, unused by this failing fixture.

        Raises:
            RuntimeError: Always, emulating a stale collision-cache inspection failure.
        """
        msg = "stale collision cache"
        raise RuntimeError(msg)

    rows = {
        step.key: step
        for step in build_workflow_checklist(
            _readiness_scene((_readiness_piece("Panel"),)),
            target_status_fn=fail,
        )
    }
    assert rows["target"].state == "blocked", (
        "A target inspection error must block simulation and preserve its diagnostic."
    )
    assert rows["simulation"].state == "blocked", (
        "A target inspection error must block simulation and preserve its diagnostic."
    )
    assert "stale collision cache" in rows["target"].message, (
        "A target inspection error must block simulation and preserve its diagnostic."
    )
