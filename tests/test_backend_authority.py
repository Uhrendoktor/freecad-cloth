# Copyright (C) 2026 FreeCAD Cloth contributors
"""Regression contracts for the solver-neutral cloth backend boundary."""

from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from freecad_cloth.shared.Collision import surface_from_triangles
from freecad_cloth.simulation.cloth_backend import (
    ClothSimulationBackend,
    validate_pinned_stitch_pairs,
)
from freecad_cloth.simulation.PositionBasedDynamicsBackend import (
    PositionBasedDynamicsBackend,
    _NativePBDAPI,
    _NativePBDModel,
    _NativePBDParticles,
    _NativePBDSimulation,
    _pbd_collision_sdf_cache_key,
    _validated_rest_positions,
)

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_BACKEND_METHODS = {
    "step",
    "reset",
    "pin",
    "set_stitches",
    "positions",
    "finite",
}
PINNED_STITCH_GAP_MM = 327.943695
NUMERIC_ZERO_GAP_MM = 1.0e-12
SURFACE_THICKNESS_MM = 0.5
CHANGED_SURFACE_THICKNESS_MM = 1.0
GRID_RESOLUTION = (16, 16, 16)
CHANGED_GRID_RESOLUTION = (16, 16, 17)


class _StepHarness:
    """Record the body/inter-cloth stages requested by the PBD step method."""

    def __init__(
        self,
        inter_cloth_groups: dict[str, tuple[tuple[int, int, int], ...]],
    ) -> None:
        """Initialize a minimal native-step harness.

        Args:
            inter_cloth_groups: Independent garment groups visible to the step.
        """
        self._pbd = SimpleNamespace(
            TimeManager=SimpleNamespace(
                getCurrent=lambda: SimpleNamespace(setTimeStepSize=lambda _value: None)
            ),
            TimeStepController=SimpleNamespace(MAX_ITERATIONS=1, MAX_ITERATIONS_V=2),
        )
        self._sim = SimpleNamespace(
            getTimeStep=lambda: SimpleNamespace(
                setValueUInt=lambda _parameter, _value: None,
                step=lambda _model: None,
            )
        )
        self._model = object()
        self._collision_surface = None
        self._inter_cloth_groups = inter_cloth_groups
        self._inter_cloth_metrics = None
        self._inter_cloth_metrics_before_body_projection = None
        self._time = 0.0
        self.collision_projection_stages: list[str] = []
        self.inter_cloth_projection_calls = 0
        self.residual_reconciliation_calls = 0

    def _project_collision_positions(
        self,
        *,
        stage: str = "unspecified",
        timestep_s: float = 1.0 / 60.0,
    ) -> None:
        """Record one mannequin collision projection stage."""
        assert timestep_s > 0.0
        self.collision_projection_stages.append(stage)

    def _project_inter_cloth_positions(self) -> None:
        """Record the inter-cloth stage without changing the fake particle state."""
        self.inter_cloth_projection_calls += 1

    def _resolve_inter_cloth_body_contacts(self, *, timestep_s: float = 1.0 / 60.0) -> None:
        """Record the bounded final cloth/body reconciliation stage."""
        assert timestep_s > 0.0
        self.residual_reconciliation_calls += 1


def test_single_garment_step_uses_only_one_body_projection() -> None:
    """Avoid repeating mannequin projection when no independent cloth groups exist."""
    backend = _StepHarness({})
    PositionBasedDynamicsBackend.step(cast("PositionBasedDynamicsBackend", backend))

    assert backend.collision_projection_stages == ["pre-inter-cloth"], (
        "A single-garment scene must not repeat its unchanged mannequin projection."
    )
    assert backend.inter_cloth_projection_calls == 1, (
        "The inter-cloth stage must still clear its per-step metrics."
    )
    assert backend.residual_reconciliation_calls == 0, (
        "Single-garment scenes must not run inter-cloth residual reconciliation."
    )


def test_layered_step_keeps_final_body_projection_and_reconciliation() -> None:
    """Preserve the final mannequin pass for independently simulated garments."""
    backend = _StepHarness({"shirt": (), "skirt": ()})
    PositionBasedDynamicsBackend.step(cast("PositionBasedDynamicsBackend", backend))

    assert backend.collision_projection_stages == [
        "pre-inter-cloth",
        "post-inter-cloth",
    ], "Layered garments must retain the final mannequin-clearance projection."
    assert backend.inter_cloth_projection_calls == 1
    assert backend.residual_reconciliation_calls == 1, (
        "Layered garments must retain the post-body residual reconciliation."
    )


def test_backend_boundary_is_small_and_solver_neutral() -> None:
    """Expose the core simulation operations without runtime-specific backend selection."""
    backend_methods = {
        name for name in EXPECTED_BACKEND_METHODS if hasattr(ClothSimulationBackend, name)
    }
    assert backend_methods == EXPECTED_BACKEND_METHODS, (
        "The simulation boundary must expose the six solver-neutral operations."
    )


def test_pbd_is_the_only_runtime_backend_implementation() -> None:
    """Keep the interface independent from the sole production PBD implementation."""
    backend_source = (ROOT / "freecad_cloth" / "simulation" / "cloth_backend.py").read_text(
        encoding="utf-8"
    )
    pbd_source = (
        ROOT / "freecad_cloth" / "simulation" / "PositionBasedDynamicsBackend.py"
    ).read_text(encoding="utf-8")
    assert "default_backend_registry" not in backend_source, (
        "The backend interface must not contain a runtime backend registry."
    )
    assert "preferred_backend_name" not in backend_source, (
        "The backend interface must not select a preferred implementation."
    )
    assert "class XPBDBackend" not in backend_source, (
        "The interface module must not define a second runtime solver."
    )
    assert "class PositionBasedDynamicsBackend" in pbd_source, (
        "The PBD adapter must remain the concrete runtime implementation."
    )
    assert "class PositionBasedDynamicsBackend(ClothSimulationBackend)" in pbd_source, (
        "The PBD adapter must implement the shared backend boundary."
    )


def test_pinned_stitch_rejects_nonzero_initial_separation() -> None:
    """Reject two already-pinned particles joined by a physically impossible stitch."""
    positions = ((0.0, 0.0, 0.0), (PINNED_STITCH_GAP_MM, 0.0, 0.0))
    seam_records = (("TunicRightShoulder", "Front", "Back", ((0, 1),)),)
    with pytest.raises(ValueError, match="impossible pinned-pinned sewing constraint") as exc:
        validate_pinned_stitch_pairs(positions, (0, 1), seam_records)
    assert "seam=TunicRightShoulder" in str(exc.value), (
        "The validation error must identify the seam that violates the pin contract."
    )


def test_pinned_stitch_allows_numerical_zero_separation() -> None:
    """Allow a pinned pair whose separation is below the numerical tolerance."""
    positions = ((0.0, 0.0, 0.0), (NUMERIC_ZERO_GAP_MM, 0.0, 0.0))
    seam_records = (("test-seam", "A", "B", ((0, 1),)),)
    validate_pinned_stitch_pairs(positions, (0, 1), seam_records)


def test_simulation_workbench_does_not_force_a_backend_selector() -> None:
    """Keep runtime solver choice out of the workbench registration boundary."""
    source = (ROOT / "freecad_cloth" / "simulation" / "workbench.py").read_text(encoding="utf-8")
    assert "CLOTH_SIMULATION_BACKEND" not in source, (
        "The simulation workbench must not inject a backend environment selector."
    )
    assert "preferred_backend_name" not in source, (
        "The simulation workbench must not choose a preferred backend name."
    )


def test_pbd_collision_sdf_key_is_deterministic_and_covers_all_inputs() -> None:
    """Include surface geometry, thickness, and grid resolution in the SDF cache identity."""
    surface = surface_from_triangles(
        ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        ((0, 1, 2),),
        thickness=SURFACE_THICKNESS_MM,
    )
    key = _pbd_collision_sdf_cache_key(surface, list(GRID_RESOLUTION))
    assert key == _pbd_collision_sdf_cache_key(surface, list(GRID_RESOLUTION)), (
        "Identical SDF inputs must produce a deterministic cache key."
    )
    assert key != _pbd_collision_sdf_cache_key(surface, list(CHANGED_GRID_RESOLUTION)), (
        "Grid resolution changes must invalidate the SDF cache key."
    )
    thicker_surface = surface.with_thickness(CHANGED_SURFACE_THICKNESS_MM)
    assert key != _pbd_collision_sdf_cache_key(thicker_surface, list(GRID_RESOLUTION)), (
        "Collision thickness changes must invalidate the SDF cache key."
    )
    moved_surface = surface_from_triangles(
        ((0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        ((0, 1, 2),),
        thickness=SURFACE_THICKNESS_MM,
    )
    assert key != _pbd_collision_sdf_cache_key(moved_surface, list(GRID_RESOLUTION)), (
        "Surface geometry changes must invalidate the SDF cache key."
    )


@pytest.mark.parametrize("coefficient", (0.0, 0.5, 1.0))
def test_fabric_contact_friction_accepts_the_supported_range(coefficient: float) -> None:
    """Accept the full normalized friction range exposed by simulation material controls."""
    from freecad_cloth.simulation.PositionBasedDynamicsBackend import (
        _validated_friction_coefficient,
    )

    assert _validated_friction_coefficient(coefficient) == coefficient


@pytest.mark.parametrize("coefficient", (-0.01, 1.01, float("nan"), float("inf")))
def test_fabric_contact_friction_rejects_values_outside_the_supported_range(
    coefficient: float,
) -> None:
    """Reject invalid material friction before the native PBD runtime is touched."""
    from freecad_cloth.simulation.PositionBasedDynamicsBackend import (
        _validated_friction_coefficient,
    )

    with pytest.raises(ValueError, match="fabric friction coefficient"):
        _validated_friction_coefficient(coefficient)


def test_native_rest_positions_preserve_current_particle_positions() -> None:
    """Apply the rest-shape API without changing the native current particle coordinates."""
    assignments: list[tuple[int, tuple[float, float, float]]] = []

    class _Particles:
        def setPosition0(self, index: int, position: Sequence[float]) -> None:
            assignments.append((index, tuple(float(value) for value in position)))

    backend = PositionBasedDynamicsBackend.__new__(PositionBasedDynamicsBackend)
    backend._rest_positions_by_particle_mm = {3: (120.0, -240.0, 980.0)}
    backend._initial = SimpleNamespace(
        particles=[
            SimpleNamespace(position=lambda: (0.0, 0.0, 0.0)),
            SimpleNamespace(position=lambda: (0.0, 0.0, 0.0)),
            SimpleNamespace(position=lambda: (0.0, 0.0, 0.0)),
            SimpleNamespace(position=lambda: (128.0, -248.0, 980.0)),
        ]
    )

    PositionBasedDynamicsBackend._apply_rest_shape_positions(
        cast("PositionBasedDynamicsBackend", backend),
        cast("_NativePBDParticles", _Particles()),
    )

    assert assignments == [(3, (0.12, 0.98, -0.24))]


@pytest.mark.parametrize(
    ("values", "particle_count", "message"),
    (
        ({-1: (1.0, 2.0, 3.0)}, 4, "outside the cloth system"),
        ({4: (1.0, 2.0, 3.0)}, 4, "outside the cloth system"),
        ({True: (1.0, 2.0, 3.0)}, 4, "indices must be integers"),
        ({1: (1.0, 2.0)}, 4, "three finite coordinates"),
        ({1: (1.0, float("nan"), 3.0)}, 4, "three finite coordinates"),
    ),
)
def test_native_rest_position_validation_rejects_invalid_values(
    values: dict[int, tuple[float, ...]],
    particle_count: int,
    message: str,
) -> None:
    """Reject invalid sparse rest-shape writes before constructing native constraints."""
    with pytest.raises(ValueError, match=message):
        _validated_rest_positions(values, particle_count)


def test_native_collision_body_uses_the_configured_fabric_friction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Forward the scene's friction value to the actual pyPBD rigid-body contact surface."""
    from importlib import import_module

    pbd_runtime = import_module("freecad_cloth.simulation.PositionBasedDynamicsBackend")
    surface = surface_from_triangles(
        ((0.0, 0.0, 0.0), (100.0, 0.0, 0.0), (0.0, 100.0, 0.0)),
        ((0, 1, 2),),
        thickness=SURFACE_THICKNESS_MM,
    )
    friction_values: list[float] = []
    mass_values: list[float] = []
    tolerance_values: list[float] = []
    body = SimpleNamespace(
        setMass=lambda value: mass_values.append(float(value)),
        setFrictionCoeff=lambda value: friction_values.append(float(value)),
    )
    model = SimpleNamespace(addRigidBody=lambda *_args, **_kwargs: body)
    detection = SimpleNamespace(setTolerance=lambda value: tolerance_values.append(float(value)))
    sim = SimpleNamespace(
        getTimeStep=lambda: SimpleNamespace(getCollisionDetection=lambda: detection)
    )

    class _VertexData:
        def addVertex(self, _value: Sequence[float]) -> None:
            return None

    class _IndexedFaceMesh:
        def initMesh(self, *_args: int) -> None:
            return None

        def addFace(self, _face: list[int]) -> None:
            return None

        def buildNeighbors(self) -> None:
            return None

    native = SimpleNamespace(
        VertexData=_VertexData,
        IndexedFaceMesh=_IndexedFaceMesh,
        CubicSDFCollisionDetection=SimpleNamespace(
            generateSDF=lambda *_args: object(),
        ),
    )
    monkeypatch.setattr(pbd_runtime, "pbd_collision_resolution", lambda _surface: [8, 8, 8])
    monkeypatch.setattr(pbd_runtime, "_pbd_collision_voxel_mm", lambda: 12.0)
    monkeypatch.setattr(pbd_runtime, "_pbd_collision_tolerance_mm", lambda: 1.0)
    monkeypatch.setattr(pbd_runtime, "_pbd_collision_effective_tolerance_mm", lambda _surface: 1.0)
    monkeypatch.setattr(pbd_runtime, "_PBD_COLLISION_SDF_CACHE_KEY", None)
    monkeypatch.setattr(pbd_runtime, "_PBD_COLLISION_SDF_CACHE", None)

    backend = PositionBasedDynamicsBackend.__new__(PositionBasedDynamicsBackend)
    backend._source_collision_surface = surface
    backend._collision_surface = surface
    backend._collision_sdf = None
    backend._collision_projector = None
    backend._body_clearance_by_particle_mm = None
    backend._substeps = 1
    backend._pbd = cast("_NativePBDAPI", native)
    backend._friction_coefficient = 0.85

    PositionBasedDynamicsBackend._add_collision_body(
        cast("PositionBasedDynamicsBackend", backend),
        cast("_NativePBDSimulation", sim),
        cast("_NativePBDModel", model),
    )

    assert mass_values == [0.0]
    assert friction_values == [0.85]
    assert tolerance_values == [0.001]
