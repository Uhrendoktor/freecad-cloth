# Copyright (C) 2026 FreeCAD Cloth contributors
"""Regression contracts for simulation-quality presets and preview-runtime state."""

from collections.abc import Callable
from math import isclose
from types import SimpleNamespace
from typing import TYPE_CHECKING, ClassVar, cast

from freecad_cloth.shared.Collision import CollisionSurface
from freecad_cloth.simulation.SimulationQuality import FabricMaterial, preset
from freecad_cloth.simulation.SimulationQualityRuntime import (
    QUALITY_NAMES,
    QualitySimulationProxy,
    apply_quality_preset,
    ensure_quality_properties,
    quality_discretization,
)
from tests.support.simulation_quality import inter_cloth_quality_defaults

if TYPE_CHECKING:
    from freecad_cloth.simulation.PositionBasedDynamicsBackend import PositionBasedDynamicsBackend
    from freecad_cloth.simulation.SimulationObjects import SimulationProxy

_EXPECTED_QUALITY_NAMES = ("Fast", "Balanced", "Final")
_DISCRETIZATION_RESOLUTION = 4
_DISCRETIZATION_WIDTH_MM = 400.0
_FINAL_PRESET = "Final"
_FINAL_PARTICLE_DISTANCE_MM = 2.0
_FINAL_SOLVER_ITERATIONS = 16
_FINAL_SOLVER_SUBSTEPS = 2
_DEFAULT_DENSITY_G_M2 = 150.0
_DEFAULT_THICKNESS_MM = 0.5
_DEFAULT_FRICTION = 0.5
_EXPECTED_PREVIEW_STEPS = 1
_COLLISION_SENTINEL = "collision"
_SEAM_PROVENANCE = {"seam-2": ((2, 3), (4, 5))}


def _private_callable[CallableTarget, CallableResult](
    target: CallableTarget,
    name: str,
) -> Callable[..., CallableResult]:
    """Return one named callable used by the focused runtime contract tests.

    Args:
        target: Runtime object exposing the operation to inspect.
        name: Name of the private method required by this test.

    Returns:
        The named callable, typed as an opaque callable at the test boundary.

    Raises:
        TypeError: If the named attribute does not resolve to a callable.
    """
    attribute = getattr(target, name)
    if not callable(attribute):
        msg = f"Expected {name!r} to reference a callable."
        raise TypeError(msg)
    return cast("Callable[..., CallableResult]", attribute)


def test_quality_names_and_discretization_are_materially_distinct() -> None:
    """Keep named quality levels distinct and ordered by mesh discretization."""
    assert QUALITY_NAMES == _EXPECTED_QUALITY_NAMES, (
        "Quality names must remain Fast, Balanced, and Final in order."
    )
    counts = [
        quality_discretization(
            _DISCRETIZATION_RESOLUTION,
            _DISCRETIZATION_WIDTH_MM,
            preset(name).particle_distance,
        )
        for name in QUALITY_NAMES
    ]
    assert counts[0] < counts[1] < counts[2], (
        "Higher quality presets must increase mesh discretization."
    )


def test_quality_preset_updates_solver_controls() -> None:
    """Verify the Final preset updates particle distance and solver budgets."""
    scene = SimpleNamespace(
        QualityPreset="Balanced",
        ParticleDistance=4.0,
        BoundaryParticleDistance=0.0,
        PinMode="Automatic",
        SolverIterations=8,
        SolverSubsteps=1,
        **inter_cloth_quality_defaults(),
        FabricDensity=150.0,
        FabricThickness=0.5,
        FabricStretch=0.02,
        FabricShear=0.02,
        FabricBend=0.01,
        FabricFriction=0.5,
        FabricColor=(0.72, 0.34, 0.46),
        FabricSpecular=0.25,
        FabricRoughness=0.65,
        FabricTransparency=0,
        AvatarSkinOffset=0.0,
    )

    quality = apply_quality_preset(scene, _FINAL_PRESET)

    assert quality == preset(_FINAL_PRESET), (
        "The returned quality object must match the selected preset."
    )
    assert scene.QualityPreset == _FINAL_PRESET, (
        "The scene must retain the selected quality preset."
    )
    assert isclose(
        float(scene.ParticleDistance),
        _FINAL_PARTICLE_DISTANCE_MM,
        rel_tol=0.0,
        abs_tol=0.0,
    ), "The Final preset must set the canonical particle distance."
    assert scene.SolverIterations == _FINAL_SOLVER_ITERATIONS, (
        "The Final preset must set the canonical solver iteration count."
    )
    assert scene.SolverSubsteps == _FINAL_SOLVER_SUBSTEPS, (
        "The Final preset must set the canonical solver substep count."
    )


def test_boundary_particle_distance_is_persistent_and_clamped_to_global_spacing() -> None:
    """Create the local boundary control and preserve it within the global limit."""

    class Feature:
        def addProperty(self, _type_name: str, _name: str, _group: str) -> Feature:
            return self

    scene = Feature()
    ensure_quality_properties(scene)
    assert scene.BoundaryParticleDistance == 0.0

    scene.ParticleDistance = 20.0
    scene.BoundaryParticleDistance = 13.0
    ensure_quality_properties(scene)
    assert scene.BoundaryParticleDistance == 13.0

    scene.ParticleDistance = 10.0
    ensure_quality_properties(scene)
    assert scene.BoundaryParticleDistance == 10.0


def test_quality_signature_tracks_boundary_particle_distance() -> None:
    """A local boundary-spacing edit must rebuild the derived solver mesh."""
    scene = SimpleNamespace(
        ClothPieces=(),
        Document=SimpleNamespace(Objects=[]),
        DrapeTarget=None,
        QualityPreset="Fast",
        ParticleDistance=20.0,
        BoundaryParticleDistance=0.0,
        SolverIterations=12,
        SolverSubsteps=1,
        StitchSamples=8,
        PinMode="None",
        PinSelection=[],
        GarmentGroups=[],
        GarmentBodyClearanceByGroup=[],
        InterClothClearance=8.0,
        FabricDensity=150.0,
        FabricThickness=0.5,
        FabricStretch=0.02,
        FabricShear=0.02,
        FabricBend=0.01,
        FabricFriction=0.5,
        AvatarSkinOffset=0.0,
    )
    initial = QualitySimulationProxy._signature(scene)
    scene.BoundaryParticleDistance = 13.0
    changed = QualitySimulationProxy._signature(scene)
    assert initial != changed


def test_material_defaults_are_document_metadata() -> None:
    """Preserve the material defaults presented as document metadata."""
    material = FabricMaterial()
    assert material.validate() is material, (
        "Valid material metadata must preserve the validated instance."
    )
    assert isclose(
        material.density_g_m2,
        _DEFAULT_DENSITY_G_M2,
        rel_tol=0.0,
        abs_tol=0.0,
    ), "Material density must retain its documented default."
    assert isclose(
        material.thickness_mm,
        _DEFAULT_THICKNESS_MM,
        rel_tol=0.0,
        abs_tol=0.0,
    ), "Material thickness must retain its documented default."
    assert isclose(
        material.friction,
        _DEFAULT_FRICTION,
        rel_tol=0.0,
        abs_tol=0.0,
    ), "Material friction must retain its documented default."


def test_advance_preview_frame_advances_backend_once_without_document_recompute() -> None:
    """Advance exactly one preview step and publish the resulting proxy state once."""

    class Backend:
        """Record preview backend calls without advancing a native simulation."""

        name: ClassVar[str] = "position-based-dynamics"
        time: ClassVar[float] = 0.25
        inter_cloth_metrics: ClassVar[SimpleNamespace] = SimpleNamespace(
            contact_count=3,
            remaining_contact_count=0,
            corrected_particle_count=4,
            max_penetration_before_mm=0.75,
            max_penetration_after_mm=0.0,
        )

        def __init__(self) -> None:
            """Initialize the call log and publication-read count."""
            self.calls: list[
                tuple[float, int, tuple[float, float, float], CollisionSurface | str | None]
            ] = []
            self.position_reads = 0

        def step(
            self,
            dt: float,
            iterations: int,
            gravity: tuple[float, float, float],
            surface: CollisionSurface | str | None,
        ) -> None:
            """Record a step request without running solver work.

            Args:
                dt: Requested simulation time increment.
                iterations: Requested solver iteration count.
                gravity: Requested acceleration vector.
                surface: Collision surface passed from the scene.
            """
            self.calls.append((dt, iterations, gravity, surface))

        def positions(self) -> tuple[tuple[float, float, float], ...]:
            """Return one triangular panel while recording the publication read.

            Returns:
                Three finite XYZ coordinates for the preview publisher.
            """
            self.position_reads += 1
            return ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0))

        @staticmethod
        def finite() -> bool:
            """Report finite state because this test double has no solver state.

            Returns:
                True because the fake backend contains no non-finite particle values.
            """
            return True

    scene = SimpleNamespace(
        QualityPreset="Fast",
        PinMode="Automatic",
        ParticleDistance=40.0,
        BoundaryParticleDistance=0.0,
        SolverIterations=1,
        SolverSubsteps=1,
        **inter_cloth_quality_defaults(),
        FabricDensity=150.0,
        FabricThickness=0.5,
        FabricStretch=0.02,
        FabricShear=0.02,
        FabricBend=0.01,
        FabricFriction=0.5,
        FabricColor=(0.72, 0.34, 0.46),
        FabricSpecular=0.25,
        FabricRoughness=0.65,
        FabricTransparency=0,
        AvatarSkinOffset=0.0,
        TimeStep=1.0 / 60.0,
        GravityX=0.0,
        GravityY=0.0,
        GravityZ=-9810.0,
        DrapePanels=(SimpleNamespace(Name="DrapePanelA"),),
    )
    proxy = QualitySimulationProxy()
    base = cast("SimulationProxy", _private_callable(proxy, "_base_or_restore")())
    backend = Backend()
    base.backend = cast("PositionBasedDynamicsBackend", backend)
    base.collision_surface = _COLLISION_SENTINEL
    base.panel_triangles = {"DrapePanelA": ((0, 1, 2),)}
    base.last_steps = 0
    type _PreviewPublication = tuple[
        str,
        tuple[tuple[float, float, float], ...],
        tuple[tuple[int, int, int], ...],
    ]
    preview_publications: list[_PreviewPublication] = []
    presentation_calls = 0

    def record_presentation(_target: SimpleNamespace) -> None:
        nonlocal presentation_calls
        presentation_calls += 1

    proxy._apply_presentation = record_presentation
    proxy.set_preview_mesh_publisher(
        lambda panel, positions, triangles: preview_publications.append(
            (panel.Name, positions, triangles)
        )
    )
    proxy.advance_preview_frame(scene)
    proxy.set_preview_mesh_publisher(None)

    assert backend.calls == [
        (
            scene.TimeStep,
            scene.SolverIterations,
            (scene.GravityX, scene.GravityY, scene.GravityZ),
            _COLLISION_SENTINEL,
        )
    ], "A preview frame must advance the backend once with the authoritative surface."
    assert backend.position_reads == 1, (
        "A preview frame must publish the solved state exactly once."
    )
    assert scene.InterClothContactCount == 3
    assert scene.InterClothRemainingContactCount == 0
    assert scene.InterClothCorrectedParticleCount == 4
    assert isclose(scene.InterClothMaxPenetration, 0.75)
    assert scene.InterClothResidualPenetration == 0.0
    assert preview_publications == [
        (
            "DrapePanelA",
            ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
            ((0, 1, 2),),
        )
    ], "Transient preview must update the panel publisher instead of its document mesh."
    assert base.last_steps == _EXPECTED_PREVIEW_STEPS, (
        "A preview frame must advance the recorded step count by one."
    )
    assert presentation_calls == 0, (
        "Transient Coin3D material styling must not rewrite hidden document-panel properties."
    )


def test_quality_proxy_marks_restored_document_dirty() -> None:
    """Reconnect the document proxy and schedule solver reconstruction after restore."""
    touched: list[bool] = []
    proxy = QualitySimulationProxy()
    scene = SimpleNamespace(Proxy=None, touch=lambda: touched.append(True))

    proxy.onDocumentRestored(scene)

    assert touched == [True]
    assert proxy.Object is scene
    assert scene.Proxy is proxy
    assert proxy.mustExecute(scene) == 1
    assert proxy.last_steps == 0


def test_quality_proxy_keeps_solver_stitch_provenance() -> None:
    """Preserve seam stitch provenance when the quality proxy delegates to its base."""
    proxy = QualitySimulationProxy()
    base = SimpleNamespace(seam_stitch_pairs=_SEAM_PROVENANCE.copy())
    _private_callable(proxy, "_sync_seam_stitch_provenance")(base)

    assert proxy.seam_stitch_pairs == _SEAM_PROVENANCE, (
        "The quality proxy must retain the base proxy's seam stitch provenance."
    )
