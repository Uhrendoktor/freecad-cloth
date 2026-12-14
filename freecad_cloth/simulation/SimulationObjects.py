# Copyright (C) 2026 FreeCAD Cloth contributors
"""FreeCAD-facing deterministic cloth simulation scene objects."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import lru_cache
from itertools import starmap
from math import hypot, isfinite
from typing import TYPE_CHECKING, Protocol, Self, TypedDict, cast

from freecad_cloth.common.garment_document import FreeCADDocumentObjectProtocol
from freecad_cloth.simulation.MeshBoundary import semantic_boundary_chains
from freecad_cloth.simulation.simulation_protocols import SimulationDocument, SimulationScene

if TYPE_CHECKING:
    from freecad_cloth.simulation.DrapeTarget import _DrapeTargetFeature
    from freecad_cloth.simulation.PatternSimulationAdapter import _NativePlacement
    from freecad_cloth.simulation.PositionBasedDynamicsBackend import PositionBasedDynamicsBackend


class _SimulationDocument(SimulationDocument, Protocol):
    """Document API used by the simulation scene and its mesh outputs."""

    def addObject(self, object_type: str, name: str) -> _SimulationFeature:
        """Create a simulation feature in the owning document.

        Args:
            object_type: Native FreeCAD object type identifier.
            name: Stable internal object name.

        Returns:
            The created FreeCAD feature.
        """
        ...

    def getObject(self, object_name: str) -> _SimulationFeature | None:
        """Look up a simulation feature by internal name.

        Args:
            object_name: Stable internal object name.

        Returns:
            The matching feature or None when it is absent.
        """
        ...

    def recompute(self) -> None:
        """Recompute the document after changing persistent simulation state."""
        ...


class _MeshObjectKey(FreeCADDocumentObjectProtocol, Protocol):
    """Shared native document identity and property operations for scene features."""

    @property
    def Document(self) -> _SimulationDocument | None:
        """Return the document that owns this persistent feature."""
        ...

    def addProperty(self, type_name: str, name: str, group: str) -> Self:
        """Register one persisted FreeCAD property and return this feature.

        Args:
            type_name: Native FreeCAD property type identifier.
            name: Persisted property name to register.
            group: Property-editor group for the new property.

        Returns:
            The same feature after registering the requested property.
        """
        ...


class _PatternPieceDocumentObject(FreeCADDocumentObjectProtocol, Protocol):
    """Persistent pattern-piece identity consumed by simulation scene construction."""

    PatternType: str
    PieceId: str
    GeometryAuthority: str
    Sketch: FreeCADDocumentObjectProtocol | None
    SeamAllowance: float
    GrainlineAngle: float
    Placement: _NativePlacement | None


class _PanelSimulationData(TypedDict):
    """Global mesh topology retained for one authored PatternPiece."""

    offset: int
    vertex_count: int
    boundary_edges: tuple[tuple[int, ...], ...]
    positions: tuple[tuple[float, float, float], ...]
    triangles: tuple[tuple[int, int, int], ...]
    piece: _PatternPieceDocumentObject


class _NativeMeshVector(Protocol):
    """Read-only coordinate properties exposed by native FreeCAD vectors."""

    @property
    def x(self) -> float:
        """Return the X coordinate in millimetres."""
        ...

    @property
    def y(self) -> float:
        """Return the Y coordinate in millimetres."""
        ...

    @property
    def z(self) -> float:
        """Return the Z coordinate in millimetres."""
        ...


class _MeshBuffer(Protocol):
    """Mutable FreeCAD mesh buffer retained while panel topology stays fixed."""

    @property
    def CountPoints(self) -> int:
        """Return the number of vertices in the mutable native mesh."""
        ...

    @property
    def CountFacets(self) -> int:
        """Return the number of facets in the mutable native mesh."""
        ...

    def setPoint(self, index: int, point: _NativeMeshVector) -> None:
        """Replace one indexed vertex in the cached mesh buffer."""
        ...

    def addFacets(
        self,
        facets: tuple[Sequence[_NativeMeshVector], Sequence[Sequence[int]]],
        _check_manifold: bool = False,
    ) -> None:
        """Populate the mutable buffer with its shared vertices and face indices."""
        ...


class _SimulationMeshFeature(_MeshObjectKey, Protocol):
    """FreeCAD mesh feature written by the simulation visualization adapter."""

    Mesh: _MeshBuffer
    ClothMeshType: str


class _SimulationFeature(_MeshObjectKey, Protocol):
    """Feature properties created and persisted by the simulation factory."""

    Label: str
    ClothMeshType: str
    Iterations: int
    TimeStep: float
    Steps: int
    StartHeight: float
    StitchSamples: int
    GravityX: float
    GravityY: float
    GravityZ: float
    ClothPieces: Sequence[_PatternPieceDocumentObject]
    DrapePanels: Sequence[_SimulationMeshFeature]
    DrapeTarget: _DrapeTargetFeature | None
    PinMode: str | list[str]
    PinSelection: list[str]
    SeamSelection: list[str]
    GarmentGroups: list[str]
    GarmentBodyClearanceByGroup: list[str]
    GarmentRestShapeEaseByPiece: list[str]
    InterClothClearance: float
    InterClothContactCount: int
    InterClothRemainingContactCount: int
    InterClothCorrectedParticleCount: int
    InterClothMaxPenetration: float
    InterClothResidualPenetration: float
    SimulatedTime: float
    ParticleCount: int
    FiniteState: bool
    CollisionX: float
    CollisionY: float
    CollisionZ: float
    CollisionRadius: float
    Proxy: SimulationProxy


PIN_MODE_NAMES = ("Automatic", "None", "Explicit")


def _mesh_object(
    doc: _SimulationDocument,
    name: str,
    label: str,
) -> _SimulationMeshFeature:
    """Create one persistent FreeCAD mesh feature for simulation visualization.

    Args:
        doc: FreeCAD document that will own the mesh feature.
        name: Stable document object name.
        label: User-visible feature label.

    Returns:
        New Mesh::Feature with its ClothMeshType property initialized.
    """
    obj = cast("_SimulationMeshFeature", doc.addObject("Mesh::Feature", name))
    obj.Label = label
    obj.addProperty(
        "App::PropertyString", "ClothMeshType", "Simulation"
    ).ClothMeshType = "DrapedCloth"
    return obj


@lru_cache(maxsize=64)
def _indexed_mesh_topology(
    triangles: tuple[tuple[int, int, int], ...],
) -> tuple[tuple[int, ...], tuple[tuple[int, ...], ...]]:
    """Cache the compact local topology for one panel's particle-index triangles."""
    vertex_indices = tuple(sorted({index for triangle in triangles for index in triangle}))
    remap = {index: local for local, index in enumerate(vertex_indices)}
    faces = tuple(tuple(remap[index] for index in triangle) for triangle in triangles)
    return vertex_indices, faces


# FreeCAD mesh features are identified by document/object name. Cache the
# indexed topology alongside a separately owned mutable buffer: obj.Mesh exposes
# an immutable property view, so calling setPoint on that view raises ReferenceError.
_MESH_OBJECT_TOPOLOGY: dict[tuple[str, str], tuple[tuple[int, int, int], ...]] = {}
_MESH_OBJECT_BUFFERS: dict[tuple[str, str], _MeshBuffer] = {}


def _mesh_object_key(obj: _MeshObjectKey) -> tuple[str, str]:
    """Return the stable document/object key used by mutable mesh-buffer caches.

    Args:
        obj: FreeCAD document object whose Mesh buffer is cached separately.

    Returns:
        Document name and object name, or a process-local fallback for detached objects.
    """
    document = getattr(obj, "Document", None)
    document_name = getattr(document, "Name", None)
    object_name = getattr(obj, "Name", None)
    if document_name and object_name:
        return str(document_name), str(object_name)
    return "object", str(id(obj))


def _write_mesh(obj, positions, triangles):
    """Update a FreeCAD mesh feature while reusing its separately owned mutable buffer.

    Args:
        obj: Mesh::Feature receiving the newly generated mesh.
        positions: Ordered XYZ vertex coordinates in document space.
        triangles: Indexed triangle faces referencing the supplied positions.

    The indexed topology is cached by document/object identity. Empty face sets
    clear both the document mesh and its auxiliary cache entries.
    """
    import FreeCAD as App
    import Mesh

    topology = tuple(
        (int(triangle[0]), int(triangle[1]), int(triangle[2])) for triangle in triangles
    )
    object_key = _mesh_object_key(obj)
    if not topology:
        obj.Mesh = Mesh.Mesh()
        _MESH_OBJECT_TOPOLOGY.pop(object_key, None)
        _MESH_OBJECT_BUFFERS.pop(object_key, None)
        return

    # FreeCAD's indexed constructor builds shared vertices and triangle indices
    # directly. Cache the mapping because panel topology is fixed across preview
    # frames, then update only the separately owned mutable mesh buffer.
    vertex_indices, faces = _indexed_mesh_topology(topology)
    vertices = [App.Vector(*positions[index]) for index in vertex_indices]
    buffer = _MESH_OBJECT_BUFFERS.get(object_key)
    if (
        _MESH_OBJECT_TOPOLOGY.get(object_key) == topology
        and buffer is not None
        and getattr(buffer, "CountPoints", -1) == len(vertex_indices)
        and getattr(buffer, "CountFacets", -1) == len(faces)
    ):
        set_point = getattr(buffer, "setPoint", None)
        if callable(set_point):
            try:
                for index, point in enumerate(vertices):
                    set_point(index, point)
                # The property setter copies the mutable buffer into the
                # document-owned mesh; do not mutate the obj.Mesh const view.
                obj.Mesh = buffer
                return
            except (
                AttributeError,
                IndexError,
                ReferenceError,
                RuntimeError,
                TypeError,
                ValueError,
            ):
                _MESH_OBJECT_BUFFERS.pop(object_key, None)
                _MESH_OBJECT_TOPOLOGY.pop(object_key, None)

    # The face indices originate from validated panel topology. Avoid repeating
    # the constructor's manifold check on every transient preview mesh rebuild.
    buffer = cast("_MeshBuffer", Mesh.Mesh())
    buffer.addFacets((vertices, list(faces)), False)
    obj.Mesh = buffer
    _MESH_OBJECT_BUFFERS[object_key] = buffer
    _MESH_OBJECT_TOPOLOGY[object_key] = topology
    if len(_MESH_OBJECT_TOPOLOGY) > 256:
        _MESH_OBJECT_TOPOLOGY.clear()
        _MESH_OBJECT_BUFFERS.clear()
        _MESH_OBJECT_BUFFERS[object_key] = buffer
        _MESH_OBJECT_TOPOLOGY[object_key] = topology


def _write_grid_mesh(obj, positions, indices, nx, ny):
    """Triangulate a structured grid and write its faces to a FreeCAD mesh object.

    Args:
        obj: Mesh::Feature receiving the generated grid surface.
        positions: XYZ coordinates stored in the grid's vertex order.
        indices: Flat grid-index array mapping cell coordinates to mesh vertices.
        nx: Number of grid vertices along the horizontal axis.
        ny: Number of grid vertices along the vertical axis.
    """
    triangles = []
    for j in range(ny - 1):
        for i in range(nx - 1):
            a = indices[j * nx + i]
            b = a + 1
            c = (j + 1) * nx + i + 1
            d = (j + 1) * nx + i
            triangles.extend(((a, b, c), (a, c, d)))
    _write_mesh(obj, positions, triangles)


def _parse_pair_list(values, particle_count=None):
    """Parse serialized particle-index pairs and discard malformed/out-of-range values.

    Args:
        values: Iterable of strings containing two integer indices per entry.
        particle_count: Optional upper bound used to reject invalid particle indices.

    Returns:
        Deduplicated immutable pairs in their first-seen order.
    """
    pairs = []
    for value in values or ():
        parts = [p.strip() for p in str(value).replace(",", "-").split("-") if p.strip()]
        if len(parts) == 2:
            try:
                pair = (int(parts[0]), int(parts[1]))
            except ValueError:
                continue
            if particle_count is None or all(0 <= i < particle_count for i in pair):
                pairs.append(pair)
    return tuple(dict.fromkeys(pairs))


def _parse_int_list(values, particle_count=None):
    """Parse serialized integer selections and keep valid particle indices.

    Args:
        values: Iterable of strings containing delimited integer values.
        particle_count: Optional exclusive upper bound for accepted indices.

    Returns:
        Deduplicated immutable indices in their first-seen order.
    """
    result = []
    for value in values or ():
        for part in str(value).replace(";", ",").split(","):
            try:
                i = int(part.strip())
            except ValueError:
                continue
            if particle_count is None or 0 <= i < particle_count:
                result.append(i)
    return tuple(dict.fromkeys(result))


def normalize_pin_mode(value):
    """Return a supported pinning mode, defaulting invalid values to Automatic.

    Args:
        value: Authored pin-mode value read from the persistent simulation feature.

    Returns:
        A supported pinning mode name, or Automatic when the value is invalid.
    """
    mode = str(value or "Automatic").strip()
    return mode if mode in PIN_MODE_NAMES else "Automatic"


def resolve_pin_indices(obj, particle_count, automatic_default=()):
    """Resolve the solver pin indices from the persistent pinning mode.

    Args:
        obj: Persistent simulation feature containing the selected pin mode and indices.
        particle_count: Number of solver particles available for pin selection.
        automatic_default: Fallback particle indices used by Automatic mode.

    Returns:
        Unique in-range solver particle indices selected by the active pin mode.
    """
    mode = normalize_pin_mode(getattr(obj, "PinMode", "Automatic"))
    explicit = _parse_int_list(getattr(obj, "PinSelection", ()), particle_count)
    if mode == "None":
        return ()
    if mode == "Explicit":
        return explicit
    if explicit:
        return explicit
    return tuple(int(index) for index in automatic_default if 0 <= int(index) < int(particle_count))


def _simulation_source_signature(obj, pieces):
    """Return deterministic inputs that require rebuilding the cloth scene."""
    if pieces:
        from freecad_cloth.simulation.PatternSimulationAdapter import resolve_simulation_pattern

        resolved = resolve_simulation_pattern(
            getattr(obj, "Document", None),
            tuple(pieces),
        )
        pattern_signature = resolved.signature
    else:
        pattern_signature = ((), ())
    target = getattr(obj, "DrapeTarget", None)
    target_signature = ()
    if target is not None:
        try:
            from freecad_cloth.simulation.DrapeTarget import source_signature

            source = getattr(target, "SourceObject", None)
            target_signature = (
                source_signature(
                    source,
                    float(getattr(target, "CollisionDeflection", 1.0)),
                    float(getattr(target, "CollisionThickness", 0.0)),
                )
                if source is not None
                else ("unassigned",)
            )
        except (ImportError, AttributeError, TypeError, ValueError):
            target_signature = ("invalid-target",)
    else:
        target_signature = ("unassigned",)
    pin_mode = normalize_pin_mode(getattr(obj, "PinMode", "Automatic"))
    pin_signature = (
        pin_mode,
        _parse_int_list(getattr(obj, "PinSelection", ())) if pin_mode != "None" else (),
    )
    inter_cloth_signature = (
        tuple(sorted(str(value) for value in getattr(obj, "GarmentGroups", ()) or ())),
        float(getattr(obj, "InterClothClearance", 1.0)),
        tuple(
            sorted(str(value) for value in getattr(obj, "GarmentBodyClearanceByGroup", ()) or ())
        ),
        tuple(
            sorted(str(value) for value in getattr(obj, "GarmentRestShapeEaseByPiece", ()) or ())
        ),
    )
    friction_signature = float(getattr(obj, "FabricFriction", 0.5))
    return (
        pattern_signature,
        target_signature,
        int(getattr(obj, "StitchSamples", 8)),
        pin_signature,
        inter_cloth_signature,
        friction_signature,
    )


def _resolve_inter_cloth_groups(
    obj: _SimulationFeature,
    panel_data: Mapping[str, _PanelSimulationData],
) -> dict[str, tuple[tuple[int, int, int], ...]]:
    """Resolve persistent garment-group assignments to exact global triangle indices.

    Args:
        obj: Simulation feature containing the saved piece-to-garment assignments.
        panel_data: Per-piece global particle and triangle data from the current build.

    Returns:
        Mapping of independent garment IDs to their combined global triangle lists.
        An empty mapping means inter-cloth contact is not enabled for this scene.

    Raises:
        ValueError: If assignments are malformed, duplicated, incomplete, or reference
            a pattern piece outside the current simulation scene.
    """
    entries = tuple(str(value) for value in getattr(obj, "GarmentGroups", ()) or ())
    if not entries:
        return {}

    triangles_by_group: dict[str, list[tuple[int, int, int]]] = {}
    assigned_piece_ids: set[str] = set()
    for entry in entries:
        group_id, separator, piece_id = entry.partition("|")
        group_id = group_id.strip()
        piece_id = piece_id.strip()
        if not separator or not group_id or not piece_id:
            msg = "GarmentGroups entries must use 'group-id|piece-id'"
            raise ValueError(msg)
        if piece_id in assigned_piece_ids:
            msg = f"pattern piece {piece_id!r} is assigned to more than one garment group"
            raise ValueError(msg)
        data = panel_data.get(piece_id)
        if data is None:
            msg = f"garment group {group_id!r} references a missing simulation piece {piece_id!r}"
            raise ValueError(msg)
        assigned_piece_ids.add(piece_id)
        triangles_by_group.setdefault(group_id, []).extend(
            (int(triangle[0]), int(triangle[1]), int(triangle[2])) for triangle in data["triangles"]
        )

    expected_piece_ids = set(panel_data)
    if assigned_piece_ids != expected_piece_ids:
        missing = sorted(expected_piece_ids - assigned_piece_ids)
        extra = sorted(assigned_piece_ids - expected_piece_ids)
        msg = f"GarmentGroups must classify every simulated piece exactly once; missing={missing!r} extra={extra!r}"
        raise ValueError(msg)
    if len(triangles_by_group) < 2:
        msg = "GarmentGroups must identify at least two independent garments"
        raise ValueError(msg)
    return {
        group_id: tuple(triangles) for group_id, triangles in sorted(triangles_by_group.items())
    }


def _resolve_garment_body_clearance_by_particle(
    obj: _SimulationFeature,
    inter_cloth_groups: Mapping[str, Sequence[tuple[int, int, int]]],
    particle_count: int,
) -> tuple[float, ...] | None:
    """Resolve optional garment standoffs to the combined solver-particle order.

    Args:
        obj: Simulation feature containing persistent garment-clearance entries.
        inter_cloth_groups: Validated garment groups mapped to global triangle indices.
        particle_count: Total number of particles in the combined simulation mesh.

    Returns:
        One mannequin standoff per particle, or None when no per-garment values were set.

    Raises:
        ValueError: If group entries are malformed, incomplete, non-finite, or invalid.
    """
    entries = tuple(str(value) for value in getattr(obj, "GarmentBodyClearanceByGroup", ()) or ())
    if not entries:
        return None
    if not inter_cloth_groups:
        msg = "GarmentBodyClearanceByGroup requires independent GarmentGroups"
        raise ValueError(msg)

    clearance_by_group: dict[str, float] = {}
    for entry in entries:
        group_id, separator, value_text = entry.partition("|")
        group_id = group_id.strip()
        value_text = value_text.strip()
        if not separator or not group_id or not value_text:
            msg = "GarmentBodyClearanceByGroup entries must use 'group-id|millimetres'"
            raise ValueError(msg)
        if group_id in clearance_by_group:
            msg = f"duplicate mannequin body clearance for garment group {group_id!r}"
            raise ValueError(msg)
        try:
            clearance = float(value_text)
        except ValueError as exc:
            msg = f"invalid mannequin body clearance for garment group {group_id!r}"
            raise ValueError(msg) from exc
        if not isfinite(clearance) or clearance <= 0.0:
            msg = f"mannequin body clearance for garment group {group_id!r} must be positive and finite"
            raise ValueError(msg)
        clearance_by_group[group_id] = clearance

    expected_groups = set(inter_cloth_groups)
    configured_groups = set(clearance_by_group)
    if configured_groups != expected_groups:
        missing = sorted(expected_groups - configured_groups)
        extra = sorted(configured_groups - expected_groups)
        msg = (
            "GarmentBodyClearanceByGroup must classify every garment group exactly once; "
            f"missing={missing!r} extra={extra!r}"
        )
        raise ValueError(msg)

    particle_clearances: list[float | None] = [None] * int(particle_count)
    for group_id, group_triangles in inter_cloth_groups.items():
        particle_indices = sorted(
            {int(index) for triangle in group_triangles for index in triangle}
        )
        for particle_index in particle_indices:
            if not 0 <= particle_index < particle_count:
                msg = f"garment group {group_id!r} contains an invalid particle index"
                raise ValueError(msg)
            if particle_clearances[particle_index] is not None:
                msg = f"particle {particle_index} is assigned to multiple garment groups"
                raise ValueError(msg)
            particle_clearances[particle_index] = clearance_by_group[group_id]

    if any(value is None for value in particle_clearances):
        missing_indices = [
            index for index, value in enumerate(particle_clearances) if value is None
        ]
        msg = f"GarmentBodyClearanceByGroup leaves particles unassigned: {missing_indices[:8]!r}"
        raise ValueError(msg)
    return tuple(float(value) for value in particle_clearances if value is not None)




def _resolve_rest_shape_positions_by_piece(
    obj: _SimulationFeature,
    panel_data: Mapping[str, _PanelSimulationData],
    positions: Sequence[Sequence[float]],
) -> dict[int, tuple[float, float, float]]:
    """Build radial rest-position overrides for selected sewn garment pieces.

    The native model keeps current particle positions and strain-constraint rest
    positions separately. This helper contracts selected piece reference positions
    around the shared garment centre while preserving the collision-safe current
    positions assembled from the authored PatternPieces.

    Args:
        obj: Simulation feature with persisted piece-id/ease entries.
        panel_data: Resolved per-piece offsets and vertex counts in global solver order.
        positions: Current authored mesh vertices in FreeCAD world millimetres.

    Returns:
        Sparse global particle-index to contracted XYZ rest-position mapping.

    Raises:
        ValueError: If an entry is malformed, a piece is missing, or its geometry
            cannot support the requested radial contraction.
    """
    entries = tuple(
        str(value) for value in getattr(obj, "GarmentRestShapeEaseByPiece", ()) or ()
    )
    if not entries:
        return {}

    ease_by_piece: dict[str, float] = {}
    selected_indices_by_piece: dict[str, tuple[int, ...]] = {}
    all_selected_indices: list[int] = []
    for entry in entries:
        piece_id, separator, ease_text = entry.partition("|")
        piece_id = piece_id.strip()
        ease_text = ease_text.strip()
        if not separator or not piece_id or not ease_text:
            raise ValueError(
                "GarmentRestShapeEaseByPiece entries must use 'piece-id|millimetres'"
            )
        if piece_id in ease_by_piece:
            raise ValueError(f"duplicate rest-shape ease for pattern piece {piece_id!r}")
        try:
            ease_mm = float(ease_text)
        except ValueError as exc:
            raise ValueError(f"invalid rest-shape ease for pattern piece {piece_id!r}") from exc
        if not isfinite(ease_mm) or ease_mm <= 0.0:
            raise ValueError(
                f"rest-shape ease for pattern piece {piece_id!r} must be positive and finite"
            )
        data = panel_data.get(piece_id)
        if data is None:
            raise ValueError(f"rest-shape ease references missing pattern piece {piece_id!r}")
        start = int(data["offset"])
        count = int(data["vertex_count"])
        indices = tuple(range(start, start + count))
        if not indices or indices[0] < 0 or indices[-1] >= len(positions):
            raise ValueError(f"rest-shape piece {piece_id!r} has an invalid particle range")
        ease_by_piece[piece_id] = ease_mm
        selected_indices_by_piece[piece_id] = indices
        all_selected_indices.extend(indices)

    if len(all_selected_indices) != len(set(all_selected_indices)):
        raise ValueError("rest-shape pieces overlap in the global particle ordering")

    selected_points: dict[int, tuple[float, float, float]] = {}
    for index in all_selected_indices:
        point = tuple(float(value) for value in positions[index])
        if len(point) != 3 or not all(isfinite(value) for value in point):
            raise ValueError("rest-shape source positions must be finite XYZ coordinates")
        selected_points[index] = (point[0], point[1], point[2])

    center_x = 0.5 * (
        min(point[0] for point in selected_points.values())
        + max(point[0] for point in selected_points.values())
    )
    center_y = 0.5 * (
        min(point[1] for point in selected_points.values())
        + max(point[1] for point in selected_points.values())
    )
    rest_positions: dict[int, tuple[float, float, float]] = {}
    for piece_id, indices in selected_indices_by_piece.items():
        ease_mm = ease_by_piece[piece_id]
        for index in indices:
            x, y, z = selected_points[index]
            delta_x = x - center_x
            delta_y = y - center_y
            radius = hypot(delta_x, delta_y)
            if radius <= ease_mm + 1e-9:
                raise ValueError(
                    f"rest-shape ease collapses pattern piece {piece_id!r} at particle {index}"
                )
            scale = (radius - ease_mm) / radius
            rest_positions[index] = (
                center_x + delta_x * scale,
                center_y + delta_y * scale,
                z,
            )
    return rest_positions

def _piece_mesh(piece, start_height, piece_ir=None):
    """Triangulate one PatternPiece and place its mesh vertices in world coordinates.

    Args:
        piece: Native PatternPiece document object supplying placement and geometry.
        start_height: Initial Z elevation used for the panel before placement.
        piece_ir: Optional resolved PatternIR piece reused by the caller.

    Returns:
        World-space vertices, indexed triangles, and semantic boundary vertex chains.
    """
    import FreeCAD as App

    from freecad_cloth.pattern.PatternMesh import triangulate
    from freecad_cloth.simulation.PatternSimulationAdapter import (
        geometry_from_piece_ir,
        resolve_piece_ir,
    )

    if piece_ir is None:
        piece_ir = resolve_piece_ir(piece)
    mesh = triangulate(geometry_from_piece_ir(piece_ir))
    placement = getattr(piece, "Placement", None)
    vertices = []
    for x, y in mesh.vertices:
        point = App.Vector(x, y, float(start_height))
        if placement is not None:
            point = placement.multVec(point)
        vertices.append((float(point.x), float(point.y), float(point.z)))

    chains = semantic_boundary_chains(mesh, piece_ir, source_name="pattern mesh")
    return (
        vertices,
        mesh.triangles,
        chains,
    )


def _mesh_constraints(positions, triangles):
    """Build one distance constraint for every unique undirected triangle edge.

    Args:
        positions: Ordered particle XYZ coordinates for the combined cloth mesh.
        triangles: Indexed triangle faces defining the surface topology.

    Returns:
        Distance constraints with rest lengths measured from the initial positions.
    """
    from freecad_cloth.simulation.ClothSolver import DistanceConstraint, Particle, distance

    particles = list(starmap(Particle, positions))
    edges = set()
    constraints = []
    for a, b, c in triangles:
        for u, v in ((a, b), (b, c), (c, a)):
            edge = (min(u, v), max(u, v))
            if edge in edges:
                continue
            edges.add(edge)
            constraints.append(DistanceConstraint(u, v, distance(particles[u], particles[v])))
    return constraints


def _sample_boundary(values, start, end, count, points=None):
    if len(values) < 2:
        msg = "seam edge requires at least two boundary vertices"
        raise ValueError(msg)
    if points is not None:
        from freecad_cloth.sewing.SewingCorrespondence import arc_length_vertex_indices

        return list(arc_length_vertex_indices(values, points, count, start, end))
    count = max(2, min(int(count), len(values)))
    result = []
    last = len(values) - 1
    for i in range(count):
        t = float(start) + (float(end) - float(start)) * i / float(count - 1)
        index = max(0, min(last, int(round(t * last))))
        if result and index == result[-1] and index < last:
            index += 1
        result.append(values[index])
    return result


def _seam_pair_records(pattern, panel_data, seam_samples=8):
    """Return exact solver stitch pairs plus their semantic seam provenance."""
    pairs = []
    records = []
    for seam in pattern.seams:
        data_a = panel_data.get(str(seam.piece_a))
        data_b = panel_data.get(str(seam.piece_b))
        if data_a is None or data_b is None:
            continue
        piece_ir_a = pattern.piece(seam.piece_a)
        piece_ir_b = pattern.piece(seam.piece_b)
        edge_a = _boundary_vertices(piece_ir_a, seam.edge_a, data_a)
        edge_b = _boundary_vertices(piece_ir_b, seam.edge_b, data_b)
        points_a = tuple(data_a["positions"][index] for index in edge_a)
        points_b = tuple(data_b["positions"][index] for index in edge_b)
        va = _sample_boundary(
            edge_a,
            seam.start_a,
            seam.end_a,
            seam_samples,
            points_a,
        )
        vb = _sample_boundary(
            edge_b,
            seam.start_b,
            seam.end_b,
            seam_samples,
            points_b,
        )
        if seam.reversed_b:
            vb.reverse()
        seam_pairs = tuple(zip(va, vb, strict=False))
        pairs.extend(seam_pairs)
        records.append(
            (
                str(seam.id),
                str(piece_ir_a.name),
                str(piece_ir_b.name),
                seam_pairs,
            )
        )
    return tuple(dict.fromkeys(pairs)), tuple(records)


def _boundary_vertices(piece_ir, edge_id, panel_data):
    for boundary, values in zip(piece_ir.boundaries, panel_data["boundary_edges"], strict=False):
        if str(boundary.id) == str(edge_id):
            return tuple(values)
    msg = f"PatternIR semantic seam edge {edge_id} is missing from piece {piece_ir.id}"
    raise ValueError(msg)


def _collision_for_scene(obj: _SimulationFeature):
    """Resolve collision strictly from the persistent DrapeTarget."""
    target = obj.DrapeTarget
    if target is None:
        return None

    from freecad_cloth.simulation.DrapeTarget import collision_surface, target_status

    source = target.SourceObject
    if source is None:
        raise RuntimeError(target_status(target)["message"])

    managed = str(getattr(source, "AvatarMeshProvider", "")) == "makehuman-hm08" or source.Name in {
        "ClothAvatar",
        "HumanoidAvatar",
    }
    if not managed:
        status = target_status(target)
        if status["state"] in ("stale", "unbuilt", "unassigned", "invalid", "missing"):
            raise RuntimeError(status["message"])
    return collision_surface(
        source,
        float(target.CollisionDeflection),
        float(target.CollisionThickness),
    )


def _ensure_state_properties(obj):
    """Ensure the persistent simulation lifecycle fields exist on old/new documents."""
    if not hasattr(obj, "SimulationState"):
        add_property = getattr(obj, "addProperty", None)
        if callable(add_property):
            add_property(
                "App::PropertyString", "SimulationState", "State", "Simulation lifecycle state"
            )
        if not hasattr(obj, "SimulationState"):
            obj.SimulationState = "READY_FOR_SIMULATION"
    if not hasattr(obj, "InvalidationReason"):
        add_property = getattr(obj, "addProperty", None)
        if callable(add_property):
            add_property(
                "App::PropertyString",
                "InvalidationReason",
                "State",
                "Why simulation derived state is stale or invalid",
            )
        if not hasattr(obj, "InvalidationReason"):
            obj.InvalidationReason = ""


def _set_simulation_state(obj, state, reason=""):
    """Persist the authoritative simulation lifecycle state and reason."""
    _ensure_state_properties(obj)
    obj.SimulationState = str(state)
    obj.InvalidationReason = str(reason)


class SimulationProxy:
    """Public data model or service class for SimulationProxy."""

    Type = "ClothSimulation"

    def __init__(self):
        self.backend: PositionBasedDynamicsBackend | None = None
        self.panel_indices = {}
        self.panel_triangles = {}
        self.panel_boundary_edges = {}
        self.panel_piece_names = {}
        self.seam_stitch_pairs = {}
        self.source_signature = None
        self.last_steps = 0
        self.collision_surface = None

    def __getstate__(self):
        """Persist only deterministic proxy metadata; runtime solver state is rebuildable."""
        return {"schema": 1}

    def __setstate__(self, state):
        """Restore an empty runtime cache; FreeCAD document properties remain authoritative."""
        self.backend = None
        self.panel_indices = {}
        self.panel_triangles = {}
        self.panel_boundary_edges = {}
        self.panel_piece_names = {}
        self.seam_stitch_pairs = {}
        self.source_signature = None
        self.last_steps = 0
        self.collision_surface = None

    def execute(self, obj):
        """Recompute the FreeCAD object from its current source properties.

        Args:
            obj: Persistent simulation feature whose source state is recomputed.

        Raises:
            RuntimeError: If rebuilding the scene does not initialize a solver backend.
        """
        _ensure_state_properties(obj)
        target = getattr(obj, "DrapeTarget", None)
        if target is not None:
            from freecad_cloth.simulation.DrapeTarget import target_status

            status = target_status(target)
            if status["state"] in ("stale", "unbuilt", "unassigned", "invalid", "missing"):
                _set_simulation_state(obj, "STALE", status["reason"] or status["message"])
                return
        pieces = [
            p
            for p in getattr(obj, "ClothPieces", ())
            if getattr(p, "PatternType", "") == "PatternPiece"
        ]
        signature = _simulation_source_signature(obj, pieces)
        try:
            if (
                getattr(self, "backend", None) is None
                or signature != getattr(self, "source_signature", None)
                or int(obj.Steps) < int(getattr(self, "last_steps", 0))
            ):
                self._build(obj, signature)
            backend = self.backend
            if backend is None:
                msg = "simulation backend was not initialized after rebuild"
                raise RuntimeError(msg)
            steps = int(obj.Steps)
            if steps > self.last_steps:
                for _ in range(steps - self.last_steps):
                    backend.step(
                        float(obj.TimeStep),
                        int(obj.Iterations),
                        (float(obj.GravityX), float(obj.GravityY), float(obj.GravityZ)),
                        self.collision_surface,
                    )
                self.last_steps = steps
            positions = backend.positions()
            for panel in getattr(obj, "DrapePanels", ()):
                _write_mesh(panel, positions, self.panel_triangles.get(panel.Name, ()))
            obj.SimulatedTime = backend.time
            obj.ParticleCount = len(positions)
            obj.FiniteState = backend.finite()
        except ValueError as exc:
            message = str(exc)
            if message.startswith("cannot simulate invalid seam "):
                _set_simulation_state(obj, "BLOCKED", message)
                return
            raise
        _set_simulation_state(obj, "READY_FOR_SIMULATION", "")
        return

    def _build(self, obj, signature=None, piece_mesh=None):
        """Build a pattern-driven scene when pieces exist, otherwise the demo cloth.

        Args:
            obj: Persistent simulation feature containing piece and scene properties.
            signature: Optional precomputed source signature for cache invalidation.
            piece_mesh: Optional injected piece-mesh builder for tests and host adapters.
        """
        pieces = [
            p
            for p in getattr(obj, "ClothPieces", ())
            if getattr(p, "PatternType", "") == "PatternPiece"
        ]
        if pieces:
            self._build_pattern_scene(obj, pieces, signature, piece_mesh=piece_mesh)
        else:
            self._build_demo(obj)

    def _build_pattern_scene(
        self,
        obj,
        pieces: Sequence[_PatternPieceDocumentObject],
        signature=None,
        piece_mesh=None,
    ):
        """Build the particle system and visualization panels from native PatternIR.

        Args:
            obj: Persistent simulation feature receiving runtime state and panels.
            pieces: PatternPiece document objects included in the simulation scene.
            signature: Source signature used to detect changes to authoritative inputs.
            piece_mesh: Optional callback that triangulates each resolved piece.

        Raises:
            ValueError: If pattern topology or seam correspondence cannot be resolved.
        """
        from freecad_cloth.simulation.ClothSolver import ClothSystem, Particle
        from freecad_cloth.simulation.PatternSimulationAdapter import resolve_simulation_pattern
        from freecad_cloth.simulation.PositionBasedDynamicsBackend import (
            PositionBasedDynamicsBackend,
        )

        start_height = float(getattr(obj, "StartHeight", 120.0))
        resolved = resolve_simulation_pattern(obj.Document, tuple(pieces))
        mesh_builder = piece_mesh or _piece_mesh
        positions = []
        triangles_global = []
        panel_data: dict[str, _PanelSimulationData] = {}
        panels = list(obj.DrapePanels)
        for index, piece in enumerate(pieces):
            piece_ir = resolved.piece(str(piece.PieceId))
            vertices, triangles, boundary = mesh_builder(
                piece,
                start_height,
                piece_ir=piece_ir,
            )
            offset = len(positions)
            positions.extend(vertices)
            triangles: tuple[tuple[int, int, int], ...] = tuple(
                (
                    int(triangle[0]) + offset,
                    int(triangle[1]) + offset,
                    int(triangle[2]) + offset,
                )
                for triangle in triangles
            )
            triangles_global.extend(triangles)
            edges = tuple(
                tuple(int(vertex_index) + offset for vertex_index in edge) for edge in boundary
            )
            panel_data[str(piece.PieceId)] = {
                "offset": offset,
                "vertex_count": len(vertices),
                "boundary_edges": edges,
                "positions": cast(
                    "tuple[tuple[float, float, float], ...]",
                    tuple(positions),
                ),
                "triangles": triangles,
                "piece": piece,
            }
            panel = (
                panels[index] if index < len(panels) else self._ensure_panel(obj.Document, index)
            )
            panel.Label = f"Drape: {piece.Label}"
        if len(panels) < len(pieces):
            panels.extend(
                self._ensure_panel(obj.Document, i) for i in range(len(panels), len(pieces))
            )
        obj.DrapePanels = panels[: len(pieces)]
        panels = list(obj.DrapePanels)

        particles = list(starmap(Particle, positions))
        system = ClothSystem(particles, _mesh_constraints(positions, triangles_global))
        seam_pairs, seam_pair_records = _seam_pair_records(
            resolved.pattern,
            panel_data,
            int(getattr(obj, "StitchSamples", 8)),
        )
        inter_cloth_groups = _resolve_inter_cloth_groups(obj, panel_data)
        inter_cloth_clearance = float(getattr(obj, "InterClothClearance", 1.0))
        body_clearance_by_particle = _resolve_garment_body_clearance_by_particle(
            obj,
            inter_cloth_groups,
            len(positions),
        )
        rest_positions_by_particle = _resolve_rest_shape_positions_by_piece(
            obj,
            panel_data,
            positions,
        )
        system.add_stitches(seam_pairs)
        first = panel_data[str(pieces[0].PieceId)] if pieces else None
        boundary = (
            tuple(dict.fromkeys(i for edge in first["boundary_edges"] for i in edge))
            if first is not None
            else ()
        )
        pins = resolve_pin_indices(
            obj,
            len(particles),
            tuple(boundary[:2] + boundary[-2:]),
        )
        if pins:
            system.pin(pins)
        collision_surface = _collision_for_scene(obj)
        self.backend = PositionBasedDynamicsBackend(
            system,
            tuple(triangles_global),
            pins=pins,
            stitches=seam_pairs,
            collision_surface=collision_surface,
            inter_cloth_groups=inter_cloth_groups,
            inter_cloth_clearance_mm=inter_cloth_clearance,
            body_clearance_by_particle_mm=body_clearance_by_particle,
            friction_coefficient=float(getattr(obj, "FabricFriction", 0.5)),
            rest_positions_by_particle_mm=rest_positions_by_particle,
        )
        self.panel_indices = {}
        self.panel_triangles = {}
        self.panel_boundary_edges = {}
        self.panel_piece_names = {}
        self.seam_stitch_pairs = {
            seam_id: tuple(stitch_pairs)
            for seam_id, _piece_a_name, _piece_b_name, stitch_pairs in seam_pair_records
        }
        for panel, piece in zip(panels, pieces, strict=False):
            data = panel_data[str(piece.PieceId)]
            self.panel_indices[panel.Name] = tuple(
                range(data["offset"], data["offset"] + data["vertex_count"])
            )
            self.panel_triangles[panel.Name] = data["triangles"]
            self.panel_boundary_edges[panel.Name] = data["boundary_edges"]
            self.panel_piece_names[panel.Name] = str(getattr(piece, "Name", ""))
        self.source_signature = signature or _simulation_source_signature(obj, pieces)
        self.last_steps = 0
        self.collision_surface = getattr(
            self.backend, "solver_collision_surface", collision_surface
        )
        for panel in panels:
            _write_mesh(panel, self.backend.positions(), self.panel_triangles[panel.Name])

    def _build_demo(self, obj):
        """Build the two-panel demonstration cloth used without authored PatternPieces.

        Args:
            obj: Persistent simulation feature receiving the demo particle system.
        """
        from freecad_cloth.simulation.ClothSolver import ClothSystem
        from freecad_cloth.simulation.PositionBasedDynamicsBackend import (
            PositionBasedDynamicsBackend,
        )

        nx, ny = 8, 5
        left = ClothSystem.grid(100.0, 60.0, nx, ny, origin=(-100.0, -30.0, 90.0))
        right = ClothSystem.grid(100.0, 60.0, nx, ny, origin=(0.0, -30.0, 90.0))
        offset = len(left.particles)
        particles = left.particles + right.particles
        tris = []
        for j in range(ny - 1):
            for i in range(nx - 1):
                a = j * nx + i
                b = a + 1
                c = (j + 1) * nx + i + 1
                d = (j + 1) * nx + i
                tris.extend(((a, b, c), (a, c, d)))
        triangles = tuple(tris) + tuple((a + offset, b + offset, c + offset) for a, b, c in tris)
        constraints = list(left.constraints) + [
            type(c)(c.a + offset, c.b + offset, c.rest, c.compliance) for c in right.constraints
        ]
        system = ClothSystem(particles, constraints)
        system.add_stitches(
            _parse_pair_list(getattr(obj, "SeamSelection", ()), len(particles))
            or tuple((j * nx + nx - 1, offset + j * nx) for j in range(ny))
        )
        pins = resolve_pin_indices(
            obj,
            len(particles),
            (0, nx - 1, offset, offset + nx - 1),
        )
        if pins:
            system.pin(pins)
        collision_surface = _collision_for_scene(obj)
        self.backend = PositionBasedDynamicsBackend(
            system,
            tuple(triangles),
            pins=pins,
            stitches=tuple((stitch.a, stitch.b) for stitch in system.stitches),
            collision_surface=collision_surface,
            friction_coefficient=float(getattr(obj, "FabricFriction", 0.5)),
        )
        self.panel_indices = {
            "DrapePanelA": tuple(range(offset)),
            "DrapePanelB": tuple(range(offset, offset * 2)),
        }
        self.panel_triangles = {
            "DrapePanelA": tuple(tris),
            "DrapePanelB": tuple((a + offset, b + offset, c + offset) for a, b, c in tris),
        }
        self.panel_boundary_edges = {}
        self.panel_piece_names = {}
        self.seam_stitch_pairs = {}
        self.source_signature = _simulation_source_signature(obj, ())
        self.last_steps = 0
        self.collision_surface = getattr(
            self.backend, "solver_collision_surface", collision_surface
        )
        positions = self.backend.positions()
        for panel, key in zip(
            getattr(obj, "DrapePanels", ()), ("DrapePanelA", "DrapePanelB"), strict=False
        ):
            _write_grid_mesh(panel, positions, self.panel_indices[key], nx, ny)

    def _ensure_panel(
        self,
        doc: _SimulationDocument,
        index: int,
    ) -> _SimulationMeshFeature:
        """Return the existing panel feature or create its persistent replacement.

        Args:
            doc: FreeCAD document that owns the simulation output panels.
            index: Zero-based panel index used to choose the persistent object name.

        Returns:
            The existing panel feature or the newly created panel feature.
        """
        names = ["DrapePanelA", "DrapePanelB"]
        name = names[index] if index < len(names) else f"DrapePanel{index + 1}"
        obj = doc.getObject(name)
        return (
            cast("_SimulationMeshFeature", obj)
            if obj is not None
            else _mesh_object(doc, name, name)
        )

    def reset(self, obj):
        """Reset the runtime state to its initial values.

        Args:
            obj: Persistent simulation feature receiving the reset state.
        """
        if self.backend is not None:
            self.backend.reset()
        obj.Steps = 0
        obj.SimulatedTime = 0.0
        obj.ParticleCount = len(self.backend.positions()) if self.backend is not None else 0
        obj.FiniteState = self.backend.finite() if self.backend is not None else True
        self.last_steps = 0


def create_simulation_scene(
    doc: _SimulationDocument,
    build: bool = True,
) -> _SimulationFeature:
    """Create the persistent simulation feature and its output mesh objects.

    Args:
        doc: FreeCAD document that owns the simulation and generated panels.
        build: Whether to initialize the deterministic solver state immediately.

    Returns:
        The created simulation feature with its panel links and proxy installed.
    """
    typed_doc = doc
    scene = typed_doc.addObject("App::FeaturePython", "ClothSimulation")
    scene.Label = "Cloth Simulation"
    scene.addProperty("App::PropertyInteger", "Iterations", "Solver").Iterations = 8
    scene.addProperty("App::PropertyFloat", "TimeStep", "Solver").TimeStep = 1 / 60
    scene.addProperty("App::PropertyInteger", "Steps", "Solver").Steps = 0
    scene.addProperty("App::PropertyFloat", "StartHeight", "Solver").StartHeight = 120.0
    scene.addProperty("App::PropertyInteger", "StitchSamples", "Sewing").StitchSamples = 8
    scene.addProperty("App::PropertyFloat", "GravityX", "Solver").GravityX = 0.0
    scene.addProperty("App::PropertyFloat", "GravityY", "Solver").GravityY = 0.0
    scene.addProperty("App::PropertyFloat", "GravityZ", "Solver").GravityZ = -9810.0
    scene.addProperty("App::PropertyLinkListGlobal", "ClothPieces", "Selection")
    scene.addProperty("App::PropertyLinkListGlobal", "DrapePanels", "Output")
    scene.addProperty("App::PropertyLinkGlobal", "DrapeTarget", "Selection")
    scene.addProperty("App::PropertyEnumeration", "PinMode", "Quality")
    scene.PinMode = list(PIN_MODE_NAMES)
    # New scenes start as free drapes. Automatic/Explicit remain available for
    # deliberately configured user-authored simulations and legacy saved scenes.
    scene.PinMode = "None"
    scene.addProperty("App::PropertyStringList", "PinSelection", "Selection").PinSelection = []
    scene.addProperty("App::PropertyStringList", "SeamSelection", "Selection").SeamSelection = []
    scene.addProperty("App::PropertyStringList", "GarmentGroups", "Simulation").GarmentGroups = []
    scene.addProperty(
        "App::PropertyStringList", "GarmentBodyClearanceByGroup", "Simulation"
    ).GarmentBodyClearanceByGroup = []
    scene.addProperty(
        "App::PropertyFloat", "InterClothClearance", "Simulation"
    ).InterClothClearance = 1.0
    scene.addProperty(
        "App::PropertyInteger", "InterClothContactCount", "Simulation"
    ).InterClothContactCount = 0
    scene.addProperty(
        "App::PropertyInteger", "InterClothRemainingContactCount", "Simulation"
    ).InterClothRemainingContactCount = 0
    scene.addProperty(
        "App::PropertyInteger", "InterClothCorrectedParticleCount", "Simulation"
    ).InterClothCorrectedParticleCount = 0
    scene.addProperty(
        "App::PropertyFloat", "InterClothMaxPenetration", "Simulation"
    ).InterClothMaxPenetration = 0.0
    scene.addProperty(
        "App::PropertyFloat", "InterClothResidualPenetration", "Simulation"
    ).InterClothResidualPenetration = 0.0
    scene.addProperty("App::PropertyFloat", "SimulatedTime", "State").SimulatedTime = 0.0
    scene.addProperty("App::PropertyInteger", "ParticleCount", "State").ParticleCount = 0
    scene.addProperty("App::PropertyBool", "FiniteState", "State").FiniteState = True
    scene.addProperty("App::PropertyFloat", "CollisionX", "Collision").CollisionX = 0.0
    scene.addProperty("App::PropertyFloat", "CollisionY", "Collision").CollisionY = 0.0
    scene.addProperty("App::PropertyFloat", "CollisionZ", "Collision").CollisionZ = 0.0
    scene.addProperty("App::PropertyFloat", "CollisionRadius", "Collision").CollisionRadius = 38.0
    proxy = SimulationProxy()
    scene.Proxy = proxy
    from freecad_cloth.common.GarmentDocument import link_garment_object

    link_garment_object(scene, "Simulation", typed_doc)
    panel_a = _mesh_object(typed_doc, "DrapePanelA", "Drape Panel A")
    panel_b = _mesh_object(typed_doc, "DrapePanelB", "Drape Panel B")
    link_garment_object(panel_a, "SimulationOutput", typed_doc)
    link_garment_object(panel_b, "SimulationOutput", typed_doc)
    scene.DrapePanels = [panel_a, panel_b]
    if build:
        proxy._build(scene, ())
    return scene


def step_scene(scene, steps=1):
    """Advance a persisted simulation scene and recompute its owning document.

    Args:
        scene: Persistent simulation feature whose solver state is advanced.
        steps: Number of solver steps added to the stored step counter.

    Returns:
        The same simulation feature after its document has recomputed.
    """
    scene.Steps = int(scene.Steps) + int(steps)
    scene.Document.recompute()
    return scene


def reset_scene(scene: SimulationScene) -> SimulationScene:
    """Reset the runtime state and recompute the owning document.

    Args:
        scene: Simulation scene whose runtime state is reset.

    Returns:
        The same simulation scene after its document has recomputed.
    """
    reset = getattr(scene.Proxy, "reset", None)
    if callable(reset):
        reset(scene)
    scene.Document.recompute()
    return scene


def create_drape_scene(doc: _SimulationDocument) -> _SimulationFeature:
    """Create and return the requested drape scene object.

    Args:
        doc: FreeCAD document that will own the persistent drape scene.

    Returns:
        The simulation feature after its initial preview steps have been applied.
    """
    scene = create_simulation_scene(doc)
    step_scene(scene, 30)
    return scene
