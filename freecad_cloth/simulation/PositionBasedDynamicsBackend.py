# Copyright (C) 2026 FreeCAD Cloth contributors
"""Production PositionBasedDynamics XPBD backend.

This adapter translates the headless FreeCAD cloth model and persistent
DrapeTarget collision surface into the native pyPBD runtime.
"""

from __future__ import annotations

import hashlib
import os
import time
from copy import deepcopy
from typing import TYPE_CHECKING, Protocol, cast

import numpy as np
import numpy.typing as npt

from freecad_cloth.common.Diagnostics import emit_diagnostic
from freecad_cloth.common.ValidationModels import (
    CollisionSurfaceInput,
    MeshArrays,
    ParticleIndexInput,
    ParticlePairInput,
    PBDCollisionConfig,
    PBDStepInput,
    validate_finite_number,
)
from freecad_cloth.simulation.cloth_backend import ClothSimulationBackend

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from freecad_cloth.shared.Collision import CollisionSurface
    from freecad_cloth.simulation.ClothSolver import ClothSystem
    from freecad_cloth.simulation.InterClothContact import InterClothContactMetrics

_MM = 1000.0
_PBD_SUBSTEPS_DEFAULT = 1
_PBD_ITERATIONS_DEFAULT = 8
_MAX_INTER_CLOTH_BODY_RECONCILIATION_PASSES = 2
_PBD_COLLISION_TOLERANCE_DEFAULT_MM = 1.0
_PBD_STITCH_STIFFNESS_MAX = 100000.0
_PBD_CLOTH_STIFFNESS_DEFAULT = 100000.0
_PBD_BENDING_STIFFNESS_DEFAULT = 50.0


def _emit_diagnostic(message: str) -> None:
    """Write one diagnostic line using the shared diagnostic stream."""
    emit_diagnostic(message)


def _collision_projector_candidate_count(
    substeps: int,
    has_per_particle_body_clearance: bool,
) -> int:
    """Choose positional-contact search breadth for preview versus production drapes.

    A garment-specific mannequin clearance map identifies a production drape. These
    scenes use the full four-triangle local search even when their physical timestep is
    already fine enough to run one solver substep.
    """
    return 4 if has_per_particle_body_clearance or int(substeps) > 1 else 2


def _validated_rest_positions(
    values: Mapping[int, Sequence[float]] | None,
    particle_count: int,
) -> dict[int, tuple[float, float, float]]:
    """Validate sparse native rest-position overrides expressed in FreeCAD millimetres.

    Args:
        values: Optional global particle index to XYZ rest-position mapping.
        particle_count: Number of particles in the immutable scene topology.

    Returns:
        Validated rest positions keyed by global cloth particle index.

    Raises:
        ValueError: If an index, coordinate, or vector shape is invalid.
    """
    result: dict[int, tuple[float, float, float]] = {}
    for raw_index, raw_position in (values or {}).items():
        if isinstance(raw_index, bool) or not isinstance(raw_index, int):
            raise ValueError("rest-position particle indices must be integers")
        if not 0 <= raw_index < int(particle_count):
            raise ValueError("rest-position particle index is outside the cloth system")
        if raw_index in result:
            raise ValueError("rest-position particle indices must be unique")
        try:
            coordinates = tuple(validate_finite_number(value) for value in raw_position)
        except (TypeError, ValueError) as exc:
            raise ValueError("rest positions must contain three finite coordinates") from exc
        if len(coordinates) != 3:
            raise ValueError("rest positions must contain three finite coordinates")
        result[raw_index] = (coordinates[0], coordinates[1], coordinates[2])
    return result


def _validated_friction_coefficient(value: float) -> float:
    """Validate a normalized cloth-to-target friction coefficient.

    Args:
        value: Candidate non-dimensional friction value from the simulation scene.

    Returns:
        The finite friction coefficient in the supported zero-to-one range.

    Raises:
        ValueError: If the value is non-finite or outside the supported range.
    """
    try:
        coefficient = validate_finite_number(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("fabric friction coefficient must be finite and between 0 and 1") from exc
    if not 0.0 <= coefficient <= 1.0:
        raise ValueError("fabric friction coefficient must be between 0 and 1")
    return coefficient


type FloatArray = npt.NDArray[np.float64]


class _NativePBDParticles(Protocol):
    """Describe the native solver particle container operations required by the backend."""

    def getNumberOfParticles(self) -> int:
        """Return the number of particles stored by the native solver.

        Returns:
            The total number of particles in the model.
        """
        ...

    def setMass(self, index: int, _mass: float) -> None:
        """Set the mass assigned to one native particle.

        Args:
            index: The zero-based particle index to update.
            _mass: The particle mass assigned by the solver.
        """
        ...

    def getMass(self, index: int) -> float:
        """Read the mass assigned to one native particle.

        Args:
            index: The zero-based particle index to inspect.

        Returns:
            The mass currently assigned to the particle.
        """
        ...

    def getVelocity(self, index: int) -> Sequence[float]:
        """Read a particle velocity in native solver coordinates.

        Args:
            index: The zero-based particle index to inspect.

        Returns:
            The particle velocity vector.
        """
        ...

    def setVelocity(self, index: int, velocity: FloatArray) -> None:
        """Set a particle velocity in native solver coordinates.

        Args:
            index: The zero-based particle index to update.
            velocity: The velocity vector assigned to the particle.
        """
        ...

    def setPosition(self, index: int, position: FloatArray) -> None:
        """Set a particle position in native solver coordinates.

        Args:
            index: The zero-based particle index to update.
            position: The three-dimensional position assigned to the particle.
        """
        ...

    def setPosition0(self, index: int, position: FloatArray) -> None:
        """Set a particle's strain-constraint rest position in native coordinates.

        Args:
            index: The zero-based particle index to update.
            position: The three-dimensional rest position assigned to the particle.
        """
        ...

    def getVertices(self) -> object:
        """Return the native vertex-position storage for the particle model.

        Returns:
            The binding-provided vertex array or container.
        """
        ...


class _NativePBDRigidBody(Protocol):
    """Describe the static rigid-body controls used for collision geometry."""

    def setMass(self, _mass: float) -> None:
        """Set the mass of a native rigid body.

        Args:
            _mass: The rigid-body mass assigned by the solver.
        """
        ...

    def setFrictionCoeff(self, _friction: float) -> None:
        """Set the friction coefficient for a native rigid body.

        Args:
            _friction: The non-dimensional contact friction coefficient.
        """
        ...


class _NativePBDCollisionDetection(Protocol):
    """Describe collision cleanup and tolerance configuration supported by the native solver."""

    def cleanup(self) -> None:
        """Clear collision-detection state before rebuilding the native model."""
        ...

    def setTolerance(self, _tolerance: float) -> None:
        """Set the native collision detection tolerance.

        Args:
            _tolerance: The collision tolerance in native solver length units.
        """
        ...


class _NativePBDTimeStep(Protocol):
    """Describe the native time-step controls used to advance the cloth model."""

    def getCollisionDetection(self) -> _NativePBDCollisionDetection:
        """Return the collision detector used by this time step.

        Returns:
            The active native collision detector.
        """
        ...

    def setValueUInt(self, _parameter: int, _value: int) -> None:
        """Set an unsigned-integer parameter on the native time step.

        Args:
            _parameter: The native solver parameter identifier.
            _value: The unsigned integer value to apply.
        """
        ...

    def step(self, model: _NativePBDModel) -> None:
        """Advance the supplied native model by one solver time step.

        Args:
            model: The native particle and constraint model to advance.
        """
        ...


class _NativePBDModel(Protocol):
    """Describe native model operations required to build a cloth simulation."""

    def cleanup(self) -> None:
        """Release particles and constraints from the native model."""
        ...

    def addTriangleModel(
        self, points: Sequence[Sequence[float]], indices: Sequence[int], *, testMesh: bool
    ) -> object:
        _ = testMesh
        ...

    def getParticles(self) -> _NativePBDParticles:
        """Return the particle container owned by the native model.

        Returns:
            The native particle container for this model.
        """
        ...

    def addClothConstraints(self, _triangle_model: object, *_args: float | bool) -> None:
        """Create native stretch constraints for the supplied triangle model.

        Args:
            _triangle_model: The native triangle model representing the cloth.
            _args: The native binding's additional stiffness and constraint settings.
        """
        ...

    def addBendingConstraints(
        self, _triangle_model: object, iterations: int, _stiffness: float
    ) -> None: ...
    def getConstraints(self) -> Sequence[object]:
        """Return the distance constraints currently registered on the model.

        Returns:
            The model's native constraint sequence.
        """
        ...

    def addDistanceConstraint_XPBD(self, a: int, b: int, _stiffness: float) -> bool:
        """Create an XPBD distance constraint between two particles.

        Args:
            a: The first zero-based particle index.
            b: The second zero-based particle index.
            _stiffness: The stiffness parameter supplied to the native binding.

        Returns:
            Whether the native model accepted the new constraint.
        """
        ...

    def addRigidBody(
        self,
        _mass: float,
        vertex_data: object,
        mesh: object,
        *,
        testMesh: bool,
        sdf: object,
    ) -> _NativePBDRigidBody:
        _ = testMesh, sdf
        raise NotImplementedError


class _NativePBDSimulation(Protocol):
    """Describe the native simulation lifecycle and model access methods."""

    def getModel(self) -> _NativePBDModel:
        """Return the model attached to the current simulation.

        Returns:
            The active native simulation model.
        """
        ...

    def reset(self) -> None:
        """Reset the current simulation before releasing and rebuilding its model."""
        ...

    def initDefault(self) -> None:
        """Initialize the binding's default simulation settings."""
        ...

    def getTimeStep(self) -> _NativePBDTimeStep:
        """Return the native time-step controller for this simulation.

        Returns:
            The simulation's native time-step controller.
        """
        ...


class _NativePBDClock(Protocol):
    """Describe the native solver clock and time-step size controls."""

    def setTime(self, _time: float) -> None:
        """Set the current clock time for the native simulation.

        Args:
            _time: The simulation time in seconds.
        """
        ...

    def setTimeStepSize(self, _step: float) -> None:
        """Set the duration of each native solver time step.

        Args:
            _step: The time-step duration in seconds.
        """
        ...


class _NativePBDSimulationRegistry(Protocol):
    """Expose the current native PBD simulation instance."""

    @staticmethod
    def getCurrent() -> _NativePBDSimulation:
        """Return the active simulation from the native binding registry.

        Returns:
            The currently registered native simulation.
        """
        ...


class _NativePBDClockRegistry(Protocol):
    """Expose the current native PBD clock instance."""

    @staticmethod
    def getCurrent() -> _NativePBDClock:
        """Return the active simulation clock from the native binding registry.

        Returns:
            The currently registered native clock.
        """
        ...


class _NativePBDVertexData(Protocol):
    """Describe how collision-surface vertices are passed to native PBD."""

    def addVertex(self, vertex: tuple[float, float, float]) -> None:
        """Append one vertex to native collision-surface storage.

        Args:
            vertex: The vertex coordinates in native solver axis order.
        """
        ...


class _NativePBDIndexedFaceMesh(Protocol):
    """Project-owned structural contract for the compiled pypbd indexed-face mesh.

    The upstream runtime exposes native bindings but does not provide a Python
    stub for this interface. These method descriptions are local contracts for
    the calls Cloth makes; they are not auto-generated upstream documentation.
    """

    def initMesh(self, _vertex_count: int, _edge_count: int, _face_count: int) -> None:
        """Allocate native indexed-face mesh storage.

        Args:
            _vertex_count: The number of vertices in the mesh.
            _edge_count: The expected directed-edge count.
            _face_count: The number of polygon faces in the mesh.
        """
        ...

    def addFace(self, _face: Sequence[int]) -> None:
        """Append an indexed face to the native mesh.

        Args:
            _face: The ordered vertex indices for the face.
        """
        ...

    def buildNeighbors(self) -> None:
        """Build neighboring-face relationships for the indexed mesh."""
        ...


class _NativePBDSDFFactory(Protocol):
    """Describe signed-distance-field generation for collision meshes."""

    @staticmethod
    def generateSDF(
        _vertex_data: _NativePBDVertexData,
        _mesh: _NativePBDIndexedFaceMesh,
        _resolution: Sequence[int],
    ) -> object | None:
        """Generate a signed-distance field for a native collision mesh.

        Args:
            _vertex_data: The native vertex storage for the collision surface.
            _mesh: The initialized indexed-face collision mesh.
            _resolution: The voxel dimensions requested for the distance field.

        Returns:
            The generated distance field, or None when generation is unavailable.
        """
        ...


class _NativePBDStitchConstraint(Protocol):
    """Expose the native distance constraint rest length for stitch calibration."""

    restLength: float


class _NativePBDStepConstants(Protocol):
    """Expose native solver iteration settings used by the backend."""

    NUM_SUB_STEPS: int
    MAX_ITERATIONS: int
    MAX_ITERATIONS_V: int


class _NativePBDAPI(Protocol):
    """Collect the native PBD binding interfaces consumed by this backend."""

    Simulation: _NativePBDSimulationRegistry
    TimeManager: _NativePBDClockRegistry
    VertexData: Callable[[], _NativePBDVertexData]
    IndexedFaceMesh: Callable[[], _NativePBDIndexedFaceMesh]
    CubicSDFCollisionDetection: _NativePBDSDFFactory
    DistanceConstraint_XPBD: type[_NativePBDStitchConstraint]
    TimeStepController: _NativePBDStepConstants


def _pbd_collision_config(environ: Mapping[str, str] | None = None) -> PBDCollisionConfig:
    """Parse and validate all numeric PBD environment settings together.

    Args:
        environ: The optional environment mapping to read instead of os.environ.

    Returns:
        The validated collision and solver configuration.
    """
    settings = os.environ if environ is None else environ
    return PBDCollisionConfig.model_validate(
        {
            "substeps": int(settings.get("CLOTH_PBD_SUBSTEPS", str(_PBD_SUBSTEPS_DEFAULT))),
            "collision_tolerance_mm": float(
                settings.get(
                    "CLOTH_PBD_COLLISION_TOLERANCE_MM",
                    str(_PBD_COLLISION_TOLERANCE_DEFAULT_MM),
                )
            ),
            "collision_voxel_mm": float(settings.get("CLOTH_PBD_COLLISION_VOXEL_MM", "12.0")),
        }
    )


def _pbd_substeps(environ: Mapping[str, str] | None = None) -> int:
    """Return validated solver substep count from runtime configuration.

    Args:
        environ: The optional environment mapping to read instead of os.environ.

    Returns:
        The positive solver substep count.
    """
    return _pbd_collision_config(environ).substeps


def _pbd_collision_tolerance_mm(environ: Mapping[str, str] | None = None) -> float:
    """Return finite non-negative collision tolerance in millimetres.

    Args:
        environ: The optional environment mapping to read instead of os.environ.

    Returns:
        The configured collision tolerance in millimetres.
    """
    return _pbd_collision_config(environ).collision_tolerance_mm


def _pbd_collision_voxel_mm(environ: Mapping[str, str] | None = None) -> float:
    """Return finite collision voxel dimension in millimetres.

    Args:
        environ: The optional environment mapping to read instead of os.environ.

    Returns:
        The configured SDF voxel dimension in millimetres.
    """
    return _pbd_collision_config(environ).collision_voxel_mm


def _pbd_collision_effective_tolerance_mm(
    surface: CollisionSurface,
) -> float:
    """Compute a suitable collision tolerance for the native SDF.

    The value covers configured tolerance, cloth thickness, and voxel margin.

    Args:
        surface: The collision surface whose thickness contributes to the tolerance.

    Returns:
        The effective collision tolerance in FreeCAD millimetres.
    """
    configured = _pbd_collision_tolerance_mm()
    thickness = float(getattr(surface, "thickness", 0.0))
    representation_margin = 0.5 * _pbd_collision_voxel_mm()
    return max(configured, thickness, representation_margin)


def pbd_collision_resolution(surface: CollisionSurface) -> list[int]:
    """Choose a bounded voxel resolution for the supplied collision surface.

    Args:
        surface: The collision surface whose axis-aligned spans determine the resolution.

    Returns:
        The number of SDF cells along each spatial axis.
    """
    voxel_mm = _pbd_collision_voxel_mm()
    coordinates = np.asarray(surface.vertices, dtype=np.float64).reshape((-1, 3))
    if not coordinates.size:
        return [16, 16, 16]
    spans_mm = np.ptp(coordinates, axis=0)
    cells = np.ceil((spans_mm + 200.0) / voxel_mm)
    return np.clip(cells, 16, 256).astype(np.intp).tolist()


def _pbd_stitch_stiffness(compliance: float) -> float:
    """Map zero or finite stitch compliance to the native XPBD stiffness contract.

    pyPBD uses stiffness zero to select its alpha-zero hard-constraint path. Positive
    compliance is converted to reciprocal stiffness and capped to a finite maximum.

    Args:
        compliance: The finite non-negative compliance of a stitch constraint.

    Returns:
        Zero for an inextensible stitch, otherwise the bounded reciprocal compliance.

    Raises:
        ValueError: Raised when compliance is negative.
    """
    value = validate_finite_number(compliance)
    if value < 0.0:
        msg = "stitch compliance must be finite and non-negative"
        raise ValueError(msg)
    if value == 0.0:
        return 0.0
    return max(1.0, min(_PBD_STITCH_STIFFNESS_MAX, 1.0 / value))


def _to_pbd_position(position: Sequence[float]) -> tuple[float, float, float]:
    """Convert FreeCAD millimetre coordinates to the axis order expected by native PBD.

    Args:
        position: The source position in FreeCAD x, y, z order.

    Returns:
        The position converted to native solver axis order and units.
    """
    x, y, z = position
    return (float(x) / _MM, float(z) / _MM, float(y) / _MM)


def _from_pbd_position(position: Sequence[float]) -> tuple[float, float, float]:
    """Convert a native PBD position to FreeCAD millimetre coordinates.

    Args:
        position: The position in native solver axis order and units.

    Returns:
        The position converted to FreeCAD x, y, z order.
    """
    x, y, z = position
    return (float(x) * _MM, float(z) * _MM, float(y) * _MM)


_PBD_COLLISION_SDF_CACHE_KEY: bytes | None = None
_PBD_COLLISION_SDF_CACHE: object | None = None


def _pbd_collision_sdf_cache_key(surface: CollisionSurface, resolution: list[int]) -> bytes:
    """Hash binary mesh arrays without allocating their large textual representations.

    Args:
        surface: The collision surface whose vertices, faces, and thickness define the cache key.
        resolution: The spatial resolution used to generate the signed-distance field.

    Returns:
        A stable binary digest identifying this collision SDF input.
    """
    digest = hashlib.sha256()
    digest.update(b"cloth-pbd-collision-sdf-key-v2\0")

    vertices = np.ascontiguousarray(surface.vertices, dtype=np.dtype("<f8"))
    triangles = np.ascontiguousarray(surface.triangles, dtype=np.dtype("<i8")).reshape((-1, 3))
    voxel_resolution = np.ascontiguousarray(resolution, dtype=np.dtype("<i8"))
    thickness = np.asarray((surface.thickness,), dtype=np.dtype("<f8"))

    digest.update(len(surface.vertices).to_bytes(8, "little"))
    digest.update(memoryview(vertices).cast("B"))
    digest.update(len(surface.triangles).to_bytes(8, "little"))
    digest.update(memoryview(triangles).cast("B"))
    digest.update(memoryview(thickness).cast("B"))
    digest.update(len(resolution).to_bytes(8, "little"))
    digest.update(memoryview(voxel_resolution).cast("B"))
    return digest.digest()


class PositionBasedDynamicsBackend(ClothSimulationBackend):
    """Production backend using the native PositionBasedDynamics Python bindings."""

    name = "position-based-dynamics"

    def __init__(
        self,
        system: ClothSystem,
        triangles: Sequence[tuple[int, int, int]],
        pins: Iterable[int] = (),
        stitches: Iterable[tuple[int, int]] = (),
        collision_surface: CollisionSurface | None = None,
        collision_mode: str = "mesh",
        inter_cloth_groups: Mapping[str, Sequence[tuple[int, int, int]]] | None = None,
        inter_cloth_clearance_mm: float = 1.0,
        body_clearance_by_particle_mm: Sequence[float] | None = None,
        friction_coefficient: float = 0.5,
        rest_positions_by_particle_mm: Mapping[int, Sequence[float]] | None = None,
    ) -> None:
        """Initialize the native PBD model, constraints, and optional collision surface.

        Args:
            system: The initial cloth particle and material state.
            triangles: The triangle indices defining the cloth surface.
            pins: Optional zero-based particle indices to hold fixed.
            stitches: Particle-index pairs to constrain as sewn together.
            collision_surface: Optional triangle mesh used as the immutable collision target.
            collision_mode: The collision representation, currently required to be mesh.
            inter_cloth_groups: Independent garment group IDs mapped to global triangle indices.
            inter_cloth_clearance_mm: Minimum requested separation between garment groups.
            body_clearance_by_particle_mm: Optional mannequin standoff for each cloth particle.
            friction_coefficient: Tangential fabric-to-mannequin friction in the zero-to-one range.
            rest_positions_by_particle_mm: Optional rest-shape coordinates that differ from
                the collision-safe current particle positions, in FreeCAD millimetres.

        Raises:
            RuntimeError: Raised when the native pyPBD binding is unavailable.
            ValueError: Raised when the collision mode is unsupported.
        """
        self._friction_coefficient = _validated_friction_coefficient(friction_coefficient)
        try:
            import pypbd
        except ImportError as exc:
            msg = "simulation requires the 'pyPBD' package"
            raise RuntimeError(msg) from exc

        collision_mode = (
            str(os.environ.get("CLOTH_PBD_COLLISION_MODE", collision_mode)).strip().lower()
        )
        if collision_mode != "mesh":
            msg = "PositionBasedDynamics supports only mesh collision mode"
            raise ValueError(msg)

        self._pbd = cast("_NativePBDAPI", pypbd)
        self._initial = deepcopy(system)
        validated_mesh = MeshArrays.model_validate(
            {
                "vertices": [particle.position() for particle in system.particles],
                "triangles": triangles,
            }
        )
        self._triangles = validated_mesh.triangles
        system_pins = tuple(
            i for i, particle in enumerate(system.particles) if particle.inv_mass == 0.0
        )
        self._pin_indices = (
            tuple(
                dict.fromkeys(ParticleIndexInput.model_validate({"index": i}).index for i in pins)
            )
            or system_pins
        )
        self._stitches = tuple(
            (
                pair.a,
                pair.b,
            )
            for pair in (ParticlePairInput.model_validate({"a": a, "b": b}) for a, b in stitches)
        )
        self._stitch_compliance = 0.0
        if collision_surface is not None:
            CollisionSurfaceInput.model_validate(
                {
                    "vertices": collision_surface.vertices,
                    "triangles": collision_surface.triangles,
                    "region": collision_surface.region,
                    "thickness": collision_surface.thickness,
                }
            )
        self._source_collision_surface = collision_surface
        self._collision_surface = collision_surface
        if collision_surface is not None:
            _emit_diagnostic(
                "cloth-pbd-collision-mesh "
                f"source_triangles={len(collision_surface.triangles)} "
                f"solver_triangles={len(collision_surface.triangles)}"
            )
        self._collision_mode = collision_mode
        self._collision_sdf: object | None = None
        self._collision_sdf_resolution: tuple[int, ...] | None = None
        self._collision_voxel_mm: float | None = None
        self._collision_configured_tolerance_mm: float | None = None
        self._collision_effective_tolerance_mm: float | None = None
        self._collision_projector: object | None = None
        self._inter_cloth_groups = {
            str(group_id): tuple(
                tuple(int(index) for index in triangle) for triangle in group_triangles
            )
            for group_id, group_triangles in (inter_cloth_groups or {}).items()
        }
        if self._inter_cloth_groups and len(self._inter_cloth_groups) < 2:
            msg = "inter-cloth contact needs at least two independent garment groups"
            raise ValueError(msg)
        self._inter_cloth_clearance_mm = float(inter_cloth_clearance_mm)
        if self._inter_cloth_groups and (
            not np.isfinite(self._inter_cloth_clearance_mm) or self._inter_cloth_clearance_mm <= 0.0
        ):
            msg = "inter-cloth clearance must be positive and finite"
            raise ValueError(msg)
        self._particle_count = len(self._initial.particles)
        self._rest_positions_by_particle_mm = _validated_rest_positions(
            rest_positions_by_particle_mm,
            self._particle_count,
        )
        self._body_clearance_by_particle_mm: FloatArray | None = None
        if body_clearance_by_particle_mm is not None:
            body_clearance = np.asarray(body_clearance_by_particle_mm, dtype=np.float64)
            if body_clearance.shape != (self._particle_count,):
                msg = "per-particle mannequin clearances must match the cloth particle count"
                raise ValueError(msg)
            if not bool(np.isfinite(body_clearance).all()) or bool(np.any(body_clearance <= 0.0)):
                msg = "per-particle mannequin clearances must be positive and finite"
                raise ValueError(msg)
            if collision_surface is None:
                msg = "per-garment mannequin clearances require a collision target"
                raise ValueError(msg)
            self._body_clearance_by_particle_mm = body_clearance.copy()
        self._inter_cloth_metrics: InterClothContactMetrics | None = None
        self._inter_cloth_metrics_before_body_projection: InterClothContactMetrics | None = None
        self._inter_cloth_residual_constraints = ()
        self._inter_cloth_inverse_masses = np.ones(self._particle_count, dtype=np.float64)
        self._time = 0.0
        self._substeps = _pbd_substeps()
        self._simulation_initialized = False
        self._build()

    @property
    def solver_collision_surface(self) -> CollisionSurface | None:
        """Return the exact collision surface registered with PositionBasedDynamics.

        Returns:
            The active solver collision surface, or None when collision is disabled.
        """
        return self._collision_surface

    @property
    def time(self) -> float:
        """Return elapsed simulation time in seconds.

        Returns:
            Elapsed simulation time in seconds.
        """
        return self._time

    def _new_simulation(self) -> tuple[_NativePBDSimulation, _NativePBDModel]:
        """Reset and initialize the native simulation before obtaining its model.

        Returns:
            The active native simulation and its initialized model.
        """
        sim = self._pbd.Simulation.getCurrent()
        if self._simulation_initialized:
            model = sim.getModel()
            sim.reset()
            model.cleanup()
            sim.getTimeStep().getCollisionDetection().cleanup()
        sim.initDefault()
        self._simulation_initialized = True
        return sim, sim.getModel()

    def _add_collision_body(self, sim: _NativePBDSimulation, model: _NativePBDModel) -> None:
        """Register the validated collision surface with the native model and collision detector.

        Args:
            sim: The active native PBD simulation.
            model: The initialized native cloth model.
        """
        collision_surface = self._collision_surface
        if self._source_collision_surface is None or collision_surface is None:
            return
        vertex_data = self._pbd.VertexData()
        for vertex in collision_surface.vertices:
            vertex_data.addVertex(_to_pbd_position(vertex))

        mesh = self._pbd.IndexedFaceMesh()
        faces = collision_surface.triangles
        mesh.initMesh(len(collision_surface.vertices), len(faces) * 2, len(faces))
        for triangle in faces:
            a, b, c = (int(i) for i in triangle)
            mesh.addFace([a, c, b])
        mesh.buildNeighbors()

        resolution = pbd_collision_resolution(collision_surface)
        collision_voxel_mm = _pbd_collision_voxel_mm()
        configured_tolerance_mm = _pbd_collision_tolerance_mm()
        effective_tolerance_mm = _pbd_collision_effective_tolerance_mm(collision_surface)
        self._collision_sdf_resolution = tuple(int(axis) for axis in resolution)
        self._collision_voxel_mm = collision_voxel_mm
        self._collision_configured_tolerance_mm = configured_tolerance_mm
        self._collision_effective_tolerance_mm = effective_tolerance_mm
        if self._body_clearance_by_particle_mm is not None and bool(
            np.any(self._body_clearance_by_particle_mm < effective_tolerance_mm - 1e-8)
        ):
            msg = (
                "per-particle mannequin clearances cannot be smaller than the "
                "effective collision clearance"
            )
            raise ValueError(msg)
        _emit_diagnostic(
            "cloth-pbd-collision-config "
            f"target_thickness_mm={float(collision_surface.thickness):.2f} "
            f"configured_tolerance_mm={configured_tolerance_mm:.2f} "
            f"voxel_mm={collision_voxel_mm:.2f} "
            f"effective_tolerance_mm={effective_tolerance_mm:.2f} "
            f"friction_coefficient={self._friction_coefficient:.2f} "
            f"resolution={list(self._collision_sdf_resolution)}"
        )
        # Supplement native contacts with a positional pass for every closed
        # collision surface. Coarse, unpinned fabric can cross low-poly blockers
        # between discrete native contacts; the projector keeps it on the exterior
        # clearance shell. Open/non-manifold targets are rejected by the projector
        # and continue to use native collision only.
        if self._collision_projector is None and len(collision_surface.triangles) >= 4:
            try:
                from freecad_cloth.simulation.MeshCollisionProjector import MeshCollisionProjector

                projector_candidate_count = _collision_projector_candidate_count(
                    self._substeps,
                    self._body_clearance_by_particle_mm is not None,
                )
                self._collision_projector = MeshCollisionProjector(
                    collision_surface,
                    clearance_mm=effective_tolerance_mm,
                    candidate_count=projector_candidate_count,
                )
                _emit_diagnostic(
                    "cloth-pbd-position-projection ready "
                    f"clearance_mm={effective_tolerance_mm:.2f} "
                    "candidate_triangles="
                    f"{min(projector_candidate_count, len(collision_surface.triangles))}"
                )
            except ValueError as exc:
                # An open or inconsistently oriented target still uses the native
                # collision path; signed position projection requires a closed mesh.
                _emit_diagnostic(f"cloth-pbd-position-projection disabled reason={exc}")
        if self._body_clearance_by_particle_mm is not None and self._collision_projector is None:
            msg = "per-garment mannequin clearances require a closed position-projection mesh"
            raise ValueError(msg)

        cache_key = _pbd_collision_sdf_cache_key(collision_surface, resolution)
        global _PBD_COLLISION_SDF_CACHE_KEY, _PBD_COLLISION_SDF_CACHE
        if self._collision_sdf is None and cache_key == _PBD_COLLISION_SDF_CACHE_KEY:
            self._collision_sdf = _PBD_COLLISION_SDF_CACHE
            _emit_diagnostic(
                "cloth-pbd-collision-sdf cache-hit "
                f"source_triangles={len(faces)} resolution={resolution}"
            )
        elif self._collision_sdf is None:
            _emit_diagnostic(
                "cloth-pbd-collision-sdf build "
                f"source_triangles={len(faces)} resolution={resolution}"
            )
            self._collision_sdf = self._pbd.CubicSDFCollisionDetection.generateSDF(
                vertex_data,
                mesh,
                resolution,
            )
            if self._collision_sdf is None:
                msg = "PositionBasedDynamics failed to generate collision SDF"
                raise RuntimeError(msg)
            _PBD_COLLISION_SDF_CACHE_KEY = cache_key
            _PBD_COLLISION_SDF_CACHE = self._collision_sdf
        else:
            _emit_diagnostic(
                "cloth-pbd-collision-sdf reuse "
                f"source_triangles={len(faces)} resolution={resolution}"
            )

        if self._collision_sdf is None:
            msg = "PositionBasedDynamics collision SDF is unavailable"
            raise RuntimeError(msg)
        rigid_body = model.addRigidBody(
            1.0,
            vertex_data,
            mesh,
            testMesh=True,
            sdf=self._collision_sdf,
        )
        rigid_body.setMass(0.0)
        rigid_body.setFrictionCoeff(self._friction_coefficient)

        collision_detection = sim.getTimeStep().getCollisionDetection()
        collision_detection.setTolerance(effective_tolerance_mm / _MM)

    def _apply_rest_shape_positions(self, particles: _NativePBDParticles) -> None:
        """Assign rest-shape positions before PBD initializes strain constraints.

        Current particle positions remain at the authored, collision-safe placement.
        Only the reference positions used to initialize cloth stretch/shear/bending
        constraints are changed, allowing a garment to begin under controlled tension.

        Args:
            particles: Native pyPBD particle collection receiving rest positions.
        """
        if not self._rest_positions_by_particle_mm:
            return
        set_position0 = getattr(particles, "setPosition0", None)
        if not callable(set_position0):
            raise RuntimeError("native pyPBD binding does not expose ParticleData.setPosition0")
        for index, position_mm in sorted(self._rest_positions_by_particle_mm.items()):
            set_position0(
                index,
                np.asarray(_to_pbd_position(position_mm), dtype=np.float64),
            )
        maximum_offset_mm = max(
            float(
                np.linalg.norm(
                    np.asarray(position_mm, dtype=np.float64)
                    - np.asarray(self._initial.particles[index].position(), dtype=np.float64)
                )
            )
            for index, position_mm in self._rest_positions_by_particle_mm.items()
        )
        _emit_diagnostic(
            "cloth-pbd-rest-shape-overrides "
            f"particles={len(self._rest_positions_by_particle_mm)} "
            f"maximum_offset_mm={maximum_offset_mm:.3f}"
        )

    def _build(self) -> None:
        """Rebuild the saved native particle, constraint, pin, and collision state.

        Raises:
            RuntimeError: Raised when native PBD changes the cloth particle ordering.
            ValueError: Raised when pin indices or cloth stiffness values are invalid.
        """
        self._inter_cloth_metrics = None
        self._sim, self._model = self._new_simulation()
        points = [_to_pbd_position(p.position()) for p in self._initial.particles]
        indices = [index for triangle in self._triangles for index in triangle]
        tri_model = self._model.addTriangleModel(
            points,
            indices,
            testMesh=self._collision_surface is not None,
        )
        self._tri_model = tri_model

        particles = self._model.getParticles()
        if particles.getNumberOfParticles() != self._particle_count:
            msg = "PositionBasedDynamics did not preserve cloth particle ordering"
            raise RuntimeError(msg)
        self._apply_rest_shape_positions(particles)
        pin_indices = set(self._pin_indices)
        invalid_pins = [
            index for index in pin_indices if index < 0 or index >= self._particle_count
        ]
        if invalid_pins:
            msg = f"pin index outside system: {invalid_pins!r}"
            raise ValueError(msg)
        self._inter_cloth_inverse_masses.fill(1.0)
        if pin_indices:
            self._inter_cloth_inverse_masses[np.fromiter(pin_indices, dtype=np.int64)] = 0.0
        for index in range(self._particle_count):
            particles.setMass(index, 0.0 if index in pin_indices else 1.0)

        cloth_stiffness = float(
            os.environ.get(
                "CLOTH_PBD_CLOTH_STIFFNESS",
                str(_PBD_CLOTH_STIFFNESS_DEFAULT),
            )
        )
        bending_stiffness = float(
            os.environ.get(
                "CLOTH_PBD_BENDING_STIFFNESS",
                str(_PBD_BENDING_STIFFNESS_DEFAULT),
            )
        )
        if cloth_stiffness <= 0.0 or bending_stiffness <= 0.0:
            msg = "PositionBasedDynamics cloth stiffness values must be positive"
            raise ValueError(msg)

        self._model.addClothConstraints(
            tri_model,
            4,
            cloth_stiffness,
            cloth_stiffness,
            cloth_stiffness,
            cloth_stiffness,
            0.3,
            0.3,
            False,
            False,
        )
        self._model.addBendingConstraints(tri_model, 3, bending_stiffness)

        stitch_stiffness = _pbd_stitch_stiffness(self._stitch_compliance)
        constraints = self._model.getConstraints()
        for a, b in self._stitches:
            before = len(constraints)
            if not self._model.addDistanceConstraint_XPBD(a, b, stitch_stiffness):
                msg = f"PositionBasedDynamics rejected stitch constraint {(a, b)!r}"
                raise RuntimeError(msg)
            constraints = self._model.getConstraints()
            if len(constraints) != before + 1:
                msg = "PositionBasedDynamics stitch constraint was not registered"
                raise RuntimeError(msg)
            stitch_constraint = constraints[-1]
            if not isinstance(stitch_constraint, self._pbd.DistanceConstraint_XPBD):
                msg = "PositionBasedDynamics returned an unexpected stitch constraint type"
                raise RuntimeError(msg)
            # Tissu stitches have zero rest length; PBD otherwise initializes the
            # distance constraint rest length from the endpoints' starting distance.
            stitch_constraint.restLength = 0.0

        self._add_collision_body(self._sim, self._model)

        time_manager = self._pbd.TimeManager.getCurrent()
        time_manager.setTime(0.0)
        time_manager.setTimeStepSize(1.0 / 60.0)
        timestep = self._sim.getTimeStep()
        timestep.setValueUInt(self._pbd.TimeStepController.NUM_SUB_STEPS, self._substeps)
        timestep.setValueUInt(
            self._pbd.TimeStepController.MAX_ITERATIONS,
            _PBD_ITERATIONS_DEFAULT,
        )
        timestep.setValueUInt(
            self._pbd.TimeStepController.MAX_ITERATIONS_V,
            _PBD_ITERATIONS_DEFAULT,
        )

    def _project_collision_positions(
        self,
        *,
        stage: str = "unspecified",
        timestep_s: float = 1.0 / 60.0,
    ) -> None:
        """Resolve residual position-level mesh contacts after the native PBD pass.

        When layered-outfit diagnostics are enabled, record the largest body and
        stitch-reconciliation moves with their global particle IDs and garment
        ownership. This makes coupled body/cloth regressions traceable to exact
        mesh vertices without changing the projection itself.

        Args:
            stage: Diagnostic stage identifying this body projection pass.
            timestep_s: Physical duration represented by the native step, in seconds.
        """
        projector = self._collision_projector
        if projector is None:
            return
        from freecad_cloth.simulation.MeshCollisionProjector import MeshCollisionProjector

        if not isinstance(projector, MeshCollisionProjector):
            return

        particles = self._model.getParticles()
        native_vertices = np.asarray(particles.getVertices(), dtype=np.float64)
        if native_vertices.size == 0:
            return
        positions_mm = native_vertices[:, (0, 2, 1)] * _MM
        body_corrected_mm, body_normals = projector.project(
            positions_mm,
            clearance_mm=self._body_clearance_by_particle_mm,
        )
        # Stitch reconciliation also handles close pairs whose endpoints already
        # sit safely outside the shell. Do not return just because no single point
        # needed contact correction; distant stitch groups are filtered below.
        from freecad_cloth.simulation.MeshCollisionProjector import project_stitched_pairs

        corrected_mm, outward_normals = project_stitched_pairs(
            projector,
            body_corrected_mm,
            body_normals,
            self._stitches,
            self._pin_indices,
            clearance_mm=self._body_clearance_by_particle_mm,
        )
        if os.environ.get("CLOTH_INTER_CLOTH_DIAGNOSTICS") == "1":
            import json

            group_by_particle: dict[int, str] = {}
            for group_id, group_triangles in self._inter_cloth_groups.items():
                group_indices = np.unique(np.asarray(group_triangles, dtype=np.int64).reshape(-1))
                group_by_particle.update((int(index), str(group_id)) for index in group_indices)

            def emit_movers(
                phase: str,
                before_mm: FloatArray,
                after_mm: FloatArray,
                directions: FloatArray,
            ) -> None:
                """Log the eight largest position changes for one projection phase."""
                movement = np.linalg.norm(after_mm - before_mm, axis=1)
                moved_indices = np.flatnonzero(movement > 1e-7)
                selected = sorted(
                    (int(index) for index in moved_indices),
                    key=lambda index: (-float(movement[index]), index),
                )[:8]
                records = [
                    {
                        "particle": index,
                        "garment": group_by_particle.get(index, "unassigned"),
                        "delta_mm": round(float(movement[index]), 4),
                        "from_mm": [round(float(value), 4) for value in before_mm[index]],
                        "to_mm": [round(float(value), 4) for value in after_mm[index]],
                        "direction": [round(float(value), 4) for value in directions[index]],
                    }
                    for index in selected
                ]
                _emit_diagnostic(
                    f"cloth-pbd-body-projection-movers stage={stage} phase={phase} "
                    + json.dumps(records, sort_keys=True, separators=(",", ":"))
                )

            emit_movers("mesh", positions_mm, body_corrected_mm, body_normals)
            emit_movers(
                "stitch-reconciliation",
                body_corrected_mm,
                corrected_mm,
                outward_normals,
            )
        self._apply_position_corrections(
            particles,
            positions_mm,
            corrected_mm,
            outward_normals,
            body_projection_displacement_mm=body_corrected_mm - positions_mm,
            body_projection_normals=body_normals,
            timestep_s=timestep_s,
        )

    def _apply_position_corrections(
        self,
        particles: _NativePBDParticles,
        positions_mm: FloatArray,
        corrected_mm: FloatArray,
        correction_directions: FloatArray,
        *,
        skip_zero_directions: bool = False,
        body_projection_displacement_mm: FloatArray | None = None,
        body_projection_normals: FloatArray | None = None,
        timestep_s: float | None = None,
    ) -> None:
        """Apply projected positions, normal response, and projection friction.

        Args:
            particles: Native PBD particle collection receiving corrected values.
            positions_mm: Original particle positions in FreeCAD millimetres.
            corrected_mm: Projected particle positions in FreeCAD millimetres.
            correction_directions: Per-particle outward or separation directions.
            skip_zero_directions: Preserve velocity when a contact direction is zero.
            body_projection_displacement_mm: Body-only projected displacement in millimetres.
            body_projection_normals: Outward normals associated with body projection.
            timestep_s: Duration represented by the projection pass, in seconds.
        """
        moved_indices = np.flatnonzero(np.linalg.norm(corrected_mm - positions_mm, axis=1) > 1e-7)
        pinned = set(self._pin_indices)
        for raw_index in moved_indices:
            index = int(raw_index)
            if index in pinned:
                continue
            position = corrected_mm[index]
            particles.setPosition(
                index,
                np.asarray(
                    (position[0] / _MM, position[2] / _MM, position[1] / _MM),
                    dtype=np.float64,
                ),
            )
            normal = correction_directions[index]
            if skip_zero_directions and float(np.linalg.norm(normal)) <= 1e-10:
                continue
            normal_pbd = np.asarray((normal[0], normal[2], normal[1]), dtype=np.float64)
            velocity = np.asarray(particles.getVelocity(index), dtype=np.float64).copy()
            velocity_changed = False
            inward_speed = float(np.dot(velocity, normal_pbd))
            if inward_speed < 0.0:
                velocity -= inward_speed * normal_pbd
                velocity_changed = True

            if (
                body_projection_displacement_mm is not None
                and body_projection_normals is not None
                and timestep_s is not None
                and timestep_s > 0.0
                and self._friction_coefficient > 0.0
            ):
                body_normal = np.asarray(
                    body_projection_normals[index],
                    dtype=np.float64,
                ).copy()
                body_normal_length = float(np.linalg.norm(body_normal))
                if body_normal_length > 1e-10:
                    body_normal /= body_normal_length
                    correction_mm = np.asarray(
                        body_projection_displacement_mm[index],
                        dtype=np.float64,
                    )
                    normal_correction_mm = max(0.0, float(np.dot(correction_mm, body_normal)))
                    normal_correction_speed = normal_correction_mm / (_MM * timestep_s)
                    body_normal_pbd = np.asarray(
                        (body_normal[0], body_normal[2], body_normal[1]),
                        dtype=np.float64,
                    )
                    tangent_velocity = (
                        velocity - float(np.dot(velocity, body_normal_pbd)) * body_normal_pbd
                    )
                    tangent_speed = float(np.linalg.norm(tangent_velocity))
                    friction_speed = self._friction_coefficient * normal_correction_speed
                    if tangent_speed > 1e-10 and friction_speed > 0.0:
                        friction_reduction = min(tangent_speed, friction_speed)
                        velocity -= tangent_velocity * (friction_reduction / tangent_speed)
                        velocity_changed = True

            if velocity_changed:
                particles.setVelocity(index, velocity)

    def _emit_stitch_gap_diagnostic(self, stage: str) -> None:
        """Report exact native stitch-pair gaps without changing simulation state."""
        stitches = getattr(self, "_stitches", ())
        model = getattr(self, "_model", None)
        if os.environ.get("CLOTH_INTER_CLOTH_DIAGNOSTICS") != "1" or not stitches or model is None:
            return
        native_vertices = np.asarray(
            model.getParticles().getVertices(),
            dtype=np.float64,
        )
        if native_vertices.size == 0:
            return
        positions_mm = native_vertices[:, (0, 2, 1)] * _MM
        stitch_indices = np.asarray(stitches, dtype=np.int64)
        gaps = np.linalg.norm(
            positions_mm[stitch_indices[:, 0]] - positions_mm[stitch_indices[:, 1]],
            axis=1,
        )
        worst_indices = np.argsort(gaps)[-3:][::-1]
        worst_pairs = ",".join(
            f"{int(index)}:{int(stitch_indices[index, 0])}-{int(stitch_indices[index, 1])}"
            f"={float(gaps[index]):.3f}"
            for index in worst_indices
        )
        _emit_diagnostic(
            "cloth-pbd-stitch-gaps "
            f"stage={stage} count={len(gaps)} "
            f"maximum_mm={float(gaps.max(initial=0.0)):.4f} "
            f"over_12mm={int(np.count_nonzero(gaps > 12.0))} "
            f"worst={worst_pairs}"
        )

    def _project_inter_cloth_positions(
        self,
        *,
        iterations: int = 1,
        measure_residual: bool = False,
    ) -> InterClothContactMetrics | None:
        """Separate independent garment groups after each native PBD timestep.

        Contact is projected in world millimetres after the native solver pass.
        The same correction directions are used to remove inward normal velocity,
        preventing the next frame from immediately re-entering the opposing cloth.
        """
        if len(self._inter_cloth_groups) < 2:
            self._inter_cloth_metrics = None
            return None

        from freecad_cloth.simulation.InterClothContact import project_inter_cloth_contacts

        particles = self._model.getParticles()
        native_vertices = np.asarray(particles.getVertices(), dtype=np.float64)
        if native_vertices.size == 0:
            self._inter_cloth_metrics = None
            self._inter_cloth_residual_constraints = ()
            return None
        positions_mm = native_vertices[:, (0, 2, 1)] * _MM
        # _build sets every movable particle mass to 1 and every pin to 0.
        # Cache the equivalent inverse masses instead of crossing the pyPBD
        # binding once per particle on every interactive frame.
        inverse_masses = self._inter_cloth_inverse_masses
        if os.environ.get("CLOTH_INTER_CLOTH_DIAGNOSTICS") == "1":
            _emit_diagnostic(
                "cloth-pbd-inter-cloth-start "
                f"particles={len(positions_mm)} "
                + " ".join(
                    f"group={group_id}:triangles={len(triangles)}"
                    for group_id, triangles in sorted(self._inter_cloth_groups.items())
                )
            )
        corrected_mm, contact_directions, metrics = project_inter_cloth_contacts(
            positions_mm,
            self._inter_cloth_groups,
            inverse_masses,
            clearance_mm=self._inter_cloth_clearance_mm,
            stitches=self._stitches,
            iterations=iterations,
            measure_residual=measure_residual,
        )
        self._apply_position_corrections(
            particles, positions_mm, corrected_mm, contact_directions, skip_zero_directions=True
        )
        self._inter_cloth_metrics = metrics
        return metrics

    def _measure_inter_cloth_residual(self) -> None:
        """Refresh residual garment contact after the final avatar projection."""
        if len(self._inter_cloth_groups) < 2:
            self._inter_cloth_metrics = None
            self._inter_cloth_residual_constraints = ()
            return
        from freecad_cloth.simulation.InterClothContact import (
            measure_inter_cloth_contacts_with_constraints,
        )

        particles = self._model.getParticles()
        native_vertices = np.asarray(particles.getVertices(), dtype=np.float64)
        if native_vertices.size == 0:
            self._inter_cloth_metrics = None
            return
        positions_mm = native_vertices[:, (0, 2, 1)] * _MM
        remaining_count, maximum_deficit, constraints = (
            measure_inter_cloth_contacts_with_constraints(
                positions_mm,
                self._inter_cloth_groups,
                clearance_mm=self._inter_cloth_clearance_mm,
            )
        )
        self._inter_cloth_residual_constraints = constraints
        if os.environ.get("CLOTH_INTER_CLOTH_DIAGNOSTICS") == "1":
            import json

            particle_groups = np.full(len(positions_mm), "", dtype=object)
            for group_id, group_triangles in self._inter_cloth_groups.items():
                group_indices = np.unique(np.asarray(group_triangles, dtype=np.int64).reshape(-1))
                particle_groups[group_indices] = str(group_id)
            source_edges = np.asarray(
                [item.source_edge for item in constraints], dtype=np.int64
            ).reshape((-1, 2))
            target_triangles = np.asarray(
                [item.target_triangle for item in constraints], dtype=np.int64
            ).reshape((-1, 3))
            distances = np.asarray([item.distance_mm for item in constraints], dtype=np.float64)
            if len(constraints):
                source_centres = positions_mm[source_edges].mean(axis=1)
                target_centres = positions_mm[target_triangles].mean(axis=1)
                summaries = {}
                for source_group in sorted(set(particle_groups[source_edges[:, 0]])):
                    for target_group in sorted(set(particle_groups[target_triangles[:, 0]])):
                        selected = (particle_groups[source_edges[:, 0]] == source_group) & (
                            particle_groups[target_triangles[:, 0]] == target_group
                        )
                        if not bool(np.any(selected)):
                            continue
                        summaries[str(source_group) + "->" + str(target_group)] = {
                            "count": int(np.count_nonzero(selected)),
                            "source_z_mm": [
                                round(float(source_centres[selected, 2].min()), 3),
                                round(float(source_centres[selected, 2].max()), 3),
                            ],
                            "target_z_mm": [
                                round(float(target_centres[selected, 2].min()), 3),
                                round(float(target_centres[selected, 2].max()), 3),
                            ],
                            "distance_mm": [
                                round(float(distances[selected].min()), 4),
                                round(float(distances[selected].max()), 4),
                            ],
                        }
                worst_pairs = []
                for item in sorted(
                    constraints,
                    key=lambda candidate: (
                        candidate.distance_mm,
                        candidate.source_edge,
                        candidate.target_triangle,
                    ),
                )[:12]:
                    edge_point, face_point = item.closest_geometry[:2]
                    worst_pairs.append(
                        {
                            "source_group": particle_groups[item.source_edge[0]],
                            "target_group": particle_groups[item.target_triangle[0]],
                            "source_edge": list(item.source_edge),
                            "target_triangle": list(item.target_triangle),
                            "distance_mm": round(float(item.distance_mm), 4),
                            "deficit_mm": round(
                                float(self._inter_cloth_clearance_mm - item.distance_mm),
                                4,
                            ),
                            "edge_point_mm": [round(float(value), 4) for value in edge_point],
                            "face_point_mm": [round(float(value), 4) for value in face_point],
                        }
                    )
                _emit_diagnostic(
                    "cloth-pbd-residual-contact-geometry "
                    + json.dumps(
                        {"groups": summaries, "worst_pairs": worst_pairs},
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                )
        if self._inter_cloth_metrics is None:
            from freecad_cloth.simulation.InterClothContact import InterClothContactMetrics

            self._inter_cloth_metrics = InterClothContactMetrics(
                0,
                0,
                remaining_count,
                0.0,
                maximum_deficit,
            )
        else:
            self._inter_cloth_metrics = self._inter_cloth_metrics._replace(
                remaining_contact_count=remaining_count,
                max_penetration_after_mm=maximum_deficit,
            )

    def _project_inter_cloth_residual_constraints(self) -> InterClothContactMetrics | None:
        """Correct only the exact residual contacts from the latest measurement."""
        constraints = getattr(self, "_inter_cloth_residual_constraints", ())
        if not constraints:
            return None

        from freecad_cloth.simulation.InterClothContact import (
            project_measured_inter_cloth_contacts,
        )

        particles = self._model.getParticles()
        native_vertices = np.asarray(particles.getVertices(), dtype=np.float64)
        if native_vertices.size == 0:
            return None
        positions_mm = native_vertices[:, (0, 2, 1)] * _MM
        corrected_mm, contact_directions, metrics = project_measured_inter_cloth_contacts(
            positions_mm,
            self._inter_cloth_inverse_masses,
            constraints,
            clearance_mm=self._inter_cloth_clearance_mm,
            stitches=self._stitches,
            relaxation=1.0,
        )
        self._apply_position_corrections(
            particles,
            positions_mm,
            corrected_mm,
            contact_directions,
            skip_zero_directions=True,
        )
        self._inter_cloth_metrics = metrics
        _emit_diagnostic(
            f"cloth-pbd-targeted-contact-repair constraints={len(constraints)} "
            f"contacts={metrics.contact_count} corrected={metrics.corrected_particle_count}"
        )
        return metrics

    def _resolve_inter_cloth_body_contacts(
        self,
        *,
        timestep_s: float = 1.0 / 60.0,
    ) -> None:
        """Reconcile bounded cloth/body contact corrections until both remain clear.

        The final mannequin projection can move one garment into another. Apply a
        bounded inter-cloth/body correction cycle only when the authoritative
        post-body measurement reports residual garment contact.
        """
        self._measure_inter_cloth_residual()
        aggregate = self._inter_cloth_metrics
        if aggregate is None:
            return

        for pass_index in range(_MAX_INTER_CLOTH_BODY_RECONCILIATION_PASSES):
            if aggregate.remaining_contact_count <= 0:
                break

            _emit_diagnostic(
                f"cloth-pbd-contact-reconcile-start pass={pass_index + 1} "
                f"residual={aggregate.remaining_contact_count} "
                f"maximum_mm={aggregate.max_penetration_after_mm:.4f} "
                f"constraints={len(self._inter_cloth_residual_constraints)}"
            )
            # Rebuild both garment surface indexes from the current particle state.
            # Targeted constraints can become stale when one correction moves an edge
            # onto a different neighboring face; a fresh bounded broad/narrow phase
            # discovers those new pairs instead of repeatedly repairing old ones.
            correction = self._project_inter_cloth_positions(
                iterations=8,
                measure_residual=False,
            )
            self._emit_stitch_gap_diagnostic(f"reconcile-{pass_index + 1}-after-cloth")
            if correction is None:
                break
            particles = getattr(self, "_model", None)
            before_body_positions = None
            if particles is not None:
                before_body_positions = (
                    np.asarray(
                        particles.getParticles().getVertices(),
                        dtype=np.float64,
                    )[:, (0, 2, 1)]
                    * _MM
                )
            self._project_collision_positions(
                stage=f"reconcile-{pass_index + 1}",
                timestep_s=timestep_s,
            )
            self._emit_stitch_gap_diagnostic(f"reconcile-{pass_index + 1}-after-body")
            if before_body_positions is not None and particles is not None:
                after_body_positions = (
                    np.asarray(
                        particles.getParticles().getVertices(),
                        dtype=np.float64,
                    )[:, (0, 2, 1)]
                    * _MM
                )
                body_movement = np.linalg.norm(
                    after_body_positions - before_body_positions,
                    axis=1,
                )
                _emit_diagnostic(
                    f"cloth-pbd-contact-reconcile-body pass={pass_index + 1} "
                    f"moved={int(np.count_nonzero(body_movement > 1e-7))} "
                    f"max_delta_mm={float(body_movement.max(initial=0.0)):.4f} "
                    f"mean_delta_mm={float(body_movement.mean()) if len(body_movement) else 0.0:.4f}"
                )
            self._measure_inter_cloth_residual()
            self._emit_stitch_gap_diagnostic(f"reconcile-{pass_index + 1}-after-measure")
            measured = self._inter_cloth_metrics
            if measured is None:
                break
            _emit_diagnostic(
                f"cloth-pbd-contact-reconcile-pass={pass_index + 1} "
                f"residual={measured.remaining_contact_count} "
                f"maximum_mm={measured.max_penetration_after_mm:.4f} "
                f"constraints={len(self._inter_cloth_residual_constraints)}"
            )

            self._inter_cloth_metrics = measured._replace(
                contact_count=aggregate.contact_count + correction.contact_count,
                corrected_particle_count=(
                    aggregate.corrected_particle_count + correction.corrected_particle_count
                ),
                max_penetration_before_mm=max(
                    aggregate.max_penetration_before_mm,
                    correction.max_penetration_before_mm,
                ),
            )
            aggregate = self._inter_cloth_metrics

    @property
    def inter_cloth_metrics(self) -> InterClothContactMetrics | None:
        """Return the latest measured contact projection result for the garment groups.

        Returns:
            The latest contact metrics, or None before a projection has completed.
        """
        return self._inter_cloth_metrics

    @property
    def inter_cloth_metrics_before_body_projection(self) -> InterClothContactMetrics | None:
        """Return contact metrics immediately before the final mannequin projection.

        Returns:
            Metrics after inter-cloth projection, before the final body-shell correction.
        """
        return self._inter_cloth_metrics_before_body_projection

    def step(
        self,
        dt: float = 1.0 / 60.0,
        iterations: int = 8,
        gravity: Sequence[float] = (0.0, 0.0, -9810.0),
        surface: CollisionSurface | None = None,
    ) -> None:
        """Advance PositionBasedDynamics by one time step.

        Args:
            dt: Finite positive duration of the requested time step in seconds.
            iterations: Number of solver iterations applied during the step.
            gravity: Finite XYZ acceleration vector expressed in model-space units.
            surface: Optional collision surface, which must match the construction surface.

        Raises:
            ValueError: If the time-step input or solver iteration count is invalid.
            RuntimeError: If a different collision surface is supplied after construction.
        """
        step_input = PBDStepInput.model_validate(
            {"dt": dt, "iterations": iterations, "gravity": gravity}
        )
        dt, iterations, gravity = step_input.dt, step_input.iterations, step_input.gravity
        if surface is not None and surface is not self._collision_surface:
            msg = "PositionBasedDynamics collision surface is immutable after construction"
            raise RuntimeError(msg)

        gx, gy, gz = (float(value) for value in gravity)
        gravity_pbd = np.asarray((gx / _MM, gz / _MM, gy / _MM), dtype=np.float64)
        # PositionBasedDynamics resets particle accelerations from its global
        # Simulation gravitation parameter at the start of every timestep. The
        # Python binding does not expose the vector-parameter setter, so retain
        # the library default and apply only the difference as a velocity kick.
        default_gravity = np.asarray((0.0, -9.81, 0.0), dtype=np.float64)
        timestep = self._sim.getTimeStep()
        timestep.setValueUInt(
            self._pbd.TimeStepController.MAX_ITERATIONS,
            int(iterations),
        )
        timestep.setValueUInt(
            self._pbd.TimeStepController.MAX_ITERATIONS_V,
            int(iterations),
        )
        collision_triangle_count = (
            len(self._collision_surface.triangles) if self._collision_surface is not None else 0
        )
        # A coarse closed blocker can be thinner than the distance a fast sheet
        # travels during one native batch. Run those targets one native substep at
        # a time and project between them; otherwise the sheet can tunnel entirely
        # through the target before the post-step projection gets a chance to run.
        collision_projector = getattr(self, "_collision_projector", None)
        collision_substeps = (
            self._substeps
            if collision_projector is not None
            and collision_triangle_count <= 64
            and self._substeps > 1
            else 1
        )
        if collision_substeps > 1:
            timestep.setValueUInt(self._pbd.TimeStepController.NUM_SUB_STEPS, 1)
        solver_dt = float(dt) / float(collision_substeps)
        diagnostics = os.environ.get("CLOTH_INTER_CLOTH_DIAGNOSTICS") == "1"
        stage_started = time.perf_counter()
        if diagnostics:
            _emit_diagnostic(
                "cloth-pbd-native-step-start "
                f"particles={self._particle_count} dt={float(dt):.6f} "
                f"collision_substeps={collision_substeps}"
            )
            _emit_diagnostic("cloth-pbd-first-body-projection-start")
        for substep_index in range(collision_substeps):
            gravity_delta_velocity = (gravity_pbd - default_gravity) * solver_dt
            if np.any(gravity_delta_velocity):
                particles = self._model.getParticles()
                for index in range(self._particle_count):
                    if particles.getMass(index) == 0.0:
                        continue
                    velocity = np.asarray(particles.getVelocity(index), dtype=np.float64)
                    particles.setVelocity(index, velocity + gravity_delta_velocity)

            self._pbd.TimeManager.getCurrent().setTimeStepSize(solver_dt)
            timestep.step(self._model)
            if diagnostics and self._inter_cloth_groups:
                from freecad_cloth.simulation.InterClothContact import measure_inter_cloth_contacts

                native_vertices = np.asarray(
                    self._model.getParticles().getVertices(),
                    dtype=np.float64,
                )
                native_positions_mm = native_vertices[:, (0, 2, 1)] * _MM
                pre_body_count, pre_body_penetration_mm = measure_inter_cloth_contacts(
                    native_positions_mm,
                    self._inter_cloth_groups,
                    clearance_mm=self._inter_cloth_clearance_mm,
                )
                _emit_diagnostic(
                    "cloth-pbd-inter-cloth-after-native-before-body "
                    f"contacts={pre_body_count} "
                    f"maximum_penetration_mm={pre_body_penetration_mm:.4f}"
                )
            if collision_substeps > 1:
                self._project_collision_positions(
                    stage=f"pre-inter-cloth-substep-{substep_index + 1}",
                    timestep_s=solver_dt,
                )
        if collision_substeps == 1:
            self._project_collision_positions(
                stage="pre-inter-cloth",
                timestep_s=solver_dt,
            )
        if diagnostics:
            _emit_diagnostic(
                f"cloth-pbd-native-step-finish elapsed_s={time.perf_counter() - stage_started:.2f}"
            )
            self._emit_stitch_gap_diagnostic("after-native")
            _emit_diagnostic(
                f"cloth-pbd-first-body-projection-finish elapsed_s={time.perf_counter() - stage_started:.2f}"
            )
            self._emit_stitch_gap_diagnostic("after-first-body")
        self._inter_cloth_metrics_before_body_projection = None
        stage_started = time.perf_counter()
        self._project_inter_cloth_positions()
        self._inter_cloth_metrics_before_body_projection = self._inter_cloth_metrics
        if diagnostics:
            _emit_diagnostic(
                f"cloth-pbd-inter-cloth-projection-finish elapsed_s={time.perf_counter() - stage_started:.2f}"
            )
            self._emit_stitch_gap_diagnostic("after-inter-cloth")
        if len(self._inter_cloth_groups) >= 2:
            # Cross-cloth response can push fabric back toward the avatar, so preserve
            # the authoritative body shell after the garment-group projection. A
            # single-garment scene has no cross-cloth correction and needs only the
            # initial body projection.
            stage_started = time.perf_counter()
            if diagnostics:
                _emit_diagnostic("cloth-pbd-final-body-projection-start")
            self._project_collision_positions(
                stage="post-inter-cloth",
                timestep_s=solver_dt,
            )
            if diagnostics:
                _emit_diagnostic(
                    f"cloth-pbd-final-body-projection-finish elapsed_s={time.perf_counter() - stage_started:.2f}"
                )
                self._emit_stitch_gap_diagnostic("after-final-body")
            stage_started = time.perf_counter()
            self._resolve_inter_cloth_body_contacts(timestep_s=solver_dt)
            if diagnostics:
                _emit_diagnostic(
                    f"cloth-pbd-residual-measure-finish elapsed_s={time.perf_counter() - stage_started:.2f}"
                )
                self._emit_stitch_gap_diagnostic("after-body-reconciliation")
        self._time += float(dt)

    @property
    def friction_coefficient(self) -> float:
        """Return the fabric-to-mannequin friction coefficient used by native contacts.

        Returns:
            The finite normalized coefficient applied to native cloth/body contacts.
        """
        return self._friction_coefficient

    def reset(self) -> None:
        """Rebuild PositionBasedDynamics from the original input model."""
        self._time = 0.0
        self._build()

    def pin(self, indices: Iterable[int]) -> None:
        """Replace the pinned particle indices and rebuild from the original input model.

        Args:
            indices: The zero-based particle indices that should remain fixed.
        """
        self._pin_indices = tuple(
            dict.fromkeys(ParticleIndexInput.model_validate({"index": i}).index for i in indices)
        )
        self._time = 0.0
        self._build()

    def set_stitches(
        self,
        pairs: Iterable[tuple[int, int]],
        compliance: float = 0.0,
    ) -> None:
        """Replace the sewing constraints and rebuild from the original input model.

        Args:
            pairs: The particle-index pairs joined by stitch constraints.
            compliance: The finite non-negative compliance applied to each stitch constraint.

        Raises:
            ValueError: Raised when compliance is negative or stitch parameters are invalid.
        """
        compliance = validate_finite_number(compliance)
        if compliance < 0.0:
            msg = "compliance must be finite and non-negative"
            raise ValueError(msg)
        self._stitches = tuple(
            (pair.a, pair.b)
            for pair in (ParticlePairInput.model_validate({"a": a, "b": b}) for a, b in pairs)
        )
        self._stitch_compliance = compliance
        self._time = 0.0
        self._build()

    def _positions_snapshot(self) -> tuple[tuple[tuple[float, float, float], ...], bool]:
        """Read native positions once and validate the same snapshot for publication.

        Returns:
            Display-space particle positions and whether all coordinates are finite and bounded.
        """
        vertices = np.asarray(self._model.getParticles().getVertices(), dtype=np.float64)
        if vertices.size == 0:
            return (), True
        converted = vertices[:, (0, 2, 1)] * _MM
        positions = tuple(tuple(row) for row in converted.tolist())
        finite = bool(np.isfinite(vertices).all() and np.all(np.abs(vertices) < 1e9))
        return positions, finite

    def positions_and_finite(self) -> tuple[tuple[tuple[float, float, float], ...], bool]:
        """Return display positions and the finite-state flag from one native snapshot.

        Returns:
            A tuple containing display-space particle positions and the finite-state flag.
        """
        return self._positions_snapshot()

    def positions(self) -> tuple[tuple[float, float, float], ...]:
        """Return current cloth particle positions in FreeCAD millimetres.

        Returns:
            The current particle positions in FreeCAD x, y, z millimetres.
        """
        return self._positions_snapshot()[0]

    def finite(self) -> bool:
        """Return whether all solver coordinates remain finite and bounded.

        Returns:
            True when all native particle coordinates are finite and within the configured bound.
        """
        return self._positions_snapshot()[1]
