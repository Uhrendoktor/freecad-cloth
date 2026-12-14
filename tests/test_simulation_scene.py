# Copyright (C) 2026 FreeCAD Cloth contributors
"""Contracts for simulation pin semantics, rebuild signatures and seam provenance."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING, TypedDict, cast

import pytest

from freecad_cloth.pattern.PatternIR import BoundaryIR, PatternIR, PieceIR, SeamIR
from freecad_cloth.shared.Collision import CollisionSurface
from freecad_cloth.shared.SourceSignature import _SignatureValue
from freecad_cloth.simulation import SimulationObjects
from freecad_cloth.simulation.SimulationObjects import (
    _resolve_rest_shape_positions_by_piece,
    resolve_pin_indices,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from freecad_cloth.simulation.PositionBasedDynamicsBackend import (
        PositionBasedDynamicsBackend,
    )
    from freecad_cloth.simulation.SimulationObjects import (
        _PanelSimulationData,
        _PatternPieceDocumentObject,
        _SimulationDocument,
    )

_EXPECTED_SEAM_SAMPLE_COUNT = 3
_SIMULATION_SIGNATURE_NAME = "_simulation_source_signature"
_SEAM_PAIR_RECORDS_NAME = "_seam_pair_records"

type _StitchPair = tuple[int, int]
type _SeamRecord = tuple[str, str, str, tuple[_StitchPair, ...]]
type _SeamPairRecords = tuple[tuple[_StitchPair, ...], tuple[_SeamRecord, ...]]


class _PanelData(TypedDict):
    """Per-piece mesh data required to assemble seam stitch provenance."""

    boundary_edges: tuple[tuple[int, ...], ...]
    positions: tuple[tuple[float, float, float], ...]


def _simulation_signature() -> Callable[..., tuple[_SignatureValue, ...]]:
    """Return the private source-signature function for contract testing.

    Returns:
        A callable that computes the scene's rebuild signature.
    """
    return cast(
        "Callable[..., tuple[_SignatureValue, ...]]",
        getattr(SimulationObjects, _SIMULATION_SIGNATURE_NAME),
    )


def _signature_target() -> SimpleNamespace:
    """Build a stable target fixture for rebuild-signature contract tests.

    Returns:
        A target with a fixed source identity, placement and collision settings.
    """
    source = SimpleNamespace(
        Name="Body",
        Shape=SimpleNamespace(isNull=lambda: False, hashCode=lambda: 123),
        Placement=SimpleNamespace(
            Base=SimpleNamespace(x=0.0, y=0.0, z=0.0),
            Rotation=SimpleNamespace(
                Angle=0.0,
                Axis=SimpleNamespace(x=0.0, y=0.0, z=1.0),
            ),
        ),
    )
    return SimpleNamespace(
        SourceObject=source,
        CollisionDeflection=1.0,
        CollisionThickness=0.0,
    )


def test_new_simulation_scenes_default_to_pin_mode_none(monkeypatch: pytest.MonkeyPatch) -> None:
    """A public scene factory must not create transient automatic boundary pins."""

    class FakeFeature:
        def __init__(self, name: str) -> None:
            self.Name = name
            self.Label = name

        def addProperty(self, _type_name: str, _name: str, _group: str) -> FakeFeature:
            return self

    class FakeDocument:
        def __init__(self) -> None:
            self.objects: list[FakeFeature] = []

        def addObject(self, _object_type: str, name: str) -> FakeFeature:
            feature = FakeFeature(name)
            self.objects.append(feature)
            return feature

        def getObject(self, name: str) -> FakeFeature | None:
            return next((obj for obj in self.objects if obj.Name == name), None)

    from freecad_cloth.common import GarmentDocument

    monkeypatch.setattr(
        SimulationObjects,
        "_mesh_object",
        lambda _doc, name, _label: FakeFeature(name),
    )
    monkeypatch.setattr(GarmentDocument, "link_garment_object", lambda *_args: None)

    fake_document = cast("_SimulationDocument", FakeDocument())
    scene = SimulationObjects.create_simulation_scene(fake_document, build=False)

    assert scene.PinMode == "None"
    assert scene.PinSelection == []


def test_pin_mode_semantics_preserve_automatic_defaults_and_support_no_pins() -> None:
    """Verify automatic, explicit and disabled pin modes resolve distinctly."""
    legacy = SimpleNamespace(PinSelection=[])
    automatic = SimpleNamespace(PinSelection=[], PinMode="Automatic")
    explicit = SimpleNamespace(PinSelection=["2", "5"], PinMode="Explicit")
    explicit_empty = SimpleNamespace(PinSelection=[], PinMode="Explicit")
    none = SimpleNamespace(PinSelection=["2", "5"], PinMode="None")

    assert resolve_pin_indices(legacy, 8, (0, 7)) == (0, 7), (
        "Legacy scenes must retain their automatic pin defaults."
    )
    assert resolve_pin_indices(automatic, 8, (0, 7)) == (0, 7), (
        "Automatic pin mode must preserve the supplied defaults."
    )
    assert resolve_pin_indices(explicit, 8, (0, 7)) == (2, 5), (
        "Explicit pin mode must resolve the selected indices."
    )
    assert resolve_pin_indices(explicit_empty, 8, (0, 7)) == (), (
        "An empty explicit selection must produce no pinned indices."
    )
    assert resolve_pin_indices(none, 8, (0, 7)) == (), (
        "Disabled pin mode must ignore a stored pin selection."
    )


def test_pin_mode_is_part_of_rebuild_signature_and_none_ignores_pin_selection() -> None:
    """Verify rebuild signatures track pin modes but ignore disabled selections."""
    target = _signature_target()
    base = {"DrapeTarget": target, "StitchSamples": 8, "Document": SimpleNamespace(Objects=[])}
    automatic = SimpleNamespace(**base, PinMode="Automatic", PinSelection=[])
    explicit = SimpleNamespace(**base, PinMode="Explicit", PinSelection=["1", "2"])
    none_a = SimpleNamespace(**base, PinMode="None", PinSelection=["1", "2"])
    none_b = SimpleNamespace(**base, PinMode="None", PinSelection=["6", "7"])
    source_signature = _simulation_signature()

    assert source_signature(automatic, []) != source_signature(explicit, []), (
        "Changing automatic to explicit pins must change the rebuild signature."
    )
    assert source_signature(explicit, []) != source_signature(none_a, []), (
        "Changing the pin mode to None must change the rebuild signature."
    )
    assert source_signature(none_a, []) == source_signature(none_b, []), (
        "Pin selections must not affect rebuild signatures when pin mode is None."
    )


def test_pin_selection_is_part_of_rebuild_signature() -> None:
    """Verify a changed explicit pin selection invalidates the rebuild signature."""
    target = _signature_target()
    scene_a = SimpleNamespace(
        DrapeTarget=target,
        PinSelection=["1", "2"],
        StitchSamples=8,
        Document=SimpleNamespace(Objects=[]),
    )
    scene_b = SimpleNamespace(
        DrapeTarget=target,
        PinSelection=["3", "4"],
        StitchSamples=8,
        Document=SimpleNamespace(Objects=[]),
    )
    source_signature = _simulation_signature()

    assert source_signature(scene_a, []) != source_signature(scene_b, []), (
        "Changing an explicit pin selection must change the rebuild signature."
    )


def test_garment_body_clearance_is_part_of_simulation_rebuild_signature() -> None:
    """Changing a garment layer's mannequin standoff must rebuild the derived scene."""
    target = _signature_target()
    base = {
        "DrapeTarget": target,
        "StitchSamples": 8,
        "Document": SimpleNamespace(Objects=[]),
    }
    inner_outer = SimpleNamespace(
        **base,
        GarmentBodyClearanceByGroup=["shirt|14.0", "skirt|6.0"],
        GarmentRestShapeEaseByPiece=["waist-front|8.0", "waist-back|8.0"],
    )
    changed_outer = SimpleNamespace(
        **base,
        GarmentBodyClearanceByGroup=["shirt|16.0", "skirt|6.0"],
    )

    assert _simulation_signature()(inner_outer, []) != _simulation_signature()(changed_outer, [])


def test_rest_shape_ease_is_part_of_simulation_rebuild_signature() -> None:
    """Changing waistband rest-shape ease invalidates the native constraint build."""
    target = _signature_target()
    base = {
        "DrapeTarget": target,
        "PinSelection": [],
        "PinMode": "None",
        "StitchSamples": 8,
        "Document": SimpleNamespace(Objects=[]),
    }
    default_ease = SimpleNamespace(**base, GarmentRestShapeEaseByPiece=["waist-front|8.0"])
    changed_ease = SimpleNamespace(**base, GarmentRestShapeEaseByPiece=["waist-front|10.0"])

    assert _simulation_signature()(default_ease, []) != _simulation_signature()(changed_ease, [])


def test_rest_shape_ease_contracts_reference_positions_without_moving_current_mesh() -> None:
    """Radial ease changes only rest coordinates and leaves the collision-safe mesh intact."""
    feature = SimpleNamespace(
        GarmentRestShapeEaseByPiece=["waist-front|8.0", "waist-back|8.0"]
    )
    panel_data = cast(
        "dict[str, _PanelSimulationData]",
        {
            "waist-front": {
                "offset": 0,
                "vertex_count": 2,
                "boundary_edges": (),
                "positions": (),
                "triangles": (),
                "piece": cast("_PatternPieceDocumentObject", object()),
            },
            "waist-back": {
                "offset": 2,
                "vertex_count": 2,
                "boundary_edges": (),
                "positions": (),
                "triangles": (),
                "piece": cast("_PatternPieceDocumentObject", object()),
            },
        },
    )
    positions = (
        (100.0, 0.0, 900.0),
        (0.0, 100.0, 900.0),
        (-100.0, 0.0, 900.0),
        (0.0, -100.0, 900.0),
    )

    rest_positions = _resolve_rest_shape_positions_by_piece(feature, panel_data, positions)

    assert rest_positions == {
        0: (92.0, 0.0, 900.0),
        1: (0.0, 92.0, 900.0),
        2: (-92.0, 0.0, 900.0),
        3: (0.0, -92.0, 900.0),
    }
    assert positions == (
        (100.0, 0.0, 900.0),
        (0.0, 100.0, 900.0),
        (-100.0, 0.0, 900.0),
        (0.0, -100.0, 900.0),
    )


@pytest.mark.parametrize(
    ("entries", "message"),
    (
        (["missing-piece|8.0"], "references missing pattern piece"),
        (["waist-front|-1.0"], "must be positive and finite"),
        (["waist-front|nan"], "must be positive and finite"),
        (["waist-front|8.0", "waist-front|9.0"], "duplicate rest-shape ease"),
        (["waist-front|8.0|extra"], "invalid rest-shape ease"),
    ),
)
def test_rest_shape_ease_rejects_invalid_piece_settings(entries: list[str], message: str) -> None:
    """Malformed or ambiguous rest-shape settings fail before native solver construction."""
    feature = SimpleNamespace(GarmentRestShapeEaseByPiece=entries)
    panel_data = cast(
        "dict[str, _PanelSimulationData]",
        {
            "waist-front": {
                "offset": 0,
                "vertex_count": 2,
                "boundary_edges": (),
                "positions": (),
                "triangles": (),
                "piece": cast("_PatternPieceDocumentObject", object()),
            },
            "waist-back": {
                "offset": 2,
                "vertex_count": 2,
                "boundary_edges": (),
                "positions": (),
                "triangles": (),
                "piece": cast("_PatternPieceDocumentObject", object()),
            },
        },
    )
    positions = (
        (100.0, 0.0, 900.0),
        (0.0, 100.0, 900.0),
        (-100.0, 0.0, 900.0),
        (0.0, -100.0, 900.0),
    )
    with pytest.raises(ValueError, match=message):
        _resolve_rest_shape_positions_by_piece(feature, panel_data, positions)


def test_fabric_friction_is_part_of_simulation_rebuild_signature() -> None:
    """Changing mannequin contact friction must rebuild the native collision material."""
    target = _signature_target()
    base = {
        "DrapeTarget": target,
        "PinSelection": [],
        "PinMode": "None",
        "StitchSamples": 8,
        "Document": SimpleNamespace(Objects=[]),
    }
    default_friction = SimpleNamespace(**base, FabricFriction=0.55)
    stronger_friction = SimpleNamespace(**base, FabricFriction=0.85)

    assert _simulation_signature()(default_friction, []) != _simulation_signature()(
        stronger_friction, []
    ), "Changing the persisted body-contact friction must invalidate the backend build."


def test_seam_pair_records_preserve_exact_solver_stitch_provenance() -> None:
    """Verify solver stitch pairs preserve authored seam direction and identity."""
    pattern = PatternIR(
        (
            PieceIR(
                "piece-a",
                "PieceA",
                (BoundaryIR("piece-a:edge:0", "line", ((0.0, 0.0, 0.0), (20.0, 0.0, 0.0))),),
            ),
            PieceIR(
                "piece-b",
                "PieceB",
                (BoundaryIR("piece-b:edge:0", "line", ((0.0, 100.0, 0.0), (20.0, 100.0, 0.0))),),
            ),
        ),
        (
            SeamIR(
                id="seam-1",
                piece_a="piece-a",
                edge_a="piece-a:edge:0",
                piece_b="piece-b",
                edge_b="piece-b:edge:0",
                reversed_b=True,
            ),
        ),
    )
    panel_data: dict[str, _PanelData] = {
        "piece-a": {
            "boundary_edges": ((0, 1, 2),),
            "positions": (
                (0.0, 0.0, 0.0),
                (10.0, 0.0, 0.0),
                (20.0, 0.0, 0.0),
            ),
        },
        "piece-b": {
            "boundary_edges": ((3, 4, 5),),
            "positions": (
                (0.0, 0.0, 0.0),
                (10.0, 0.0, 0.0),
                (20.0, 0.0, 0.0),
                (0.0, 100.0, 0.0),
                (10.0, 100.0, 0.0),
                (20.0, 100.0, 0.0),
            ),
        },
    }
    seam_pair_records = cast(
        "Callable[[PatternIR, dict[str, _PanelData], int], _SeamPairRecords]",
        getattr(SimulationObjects, _SEAM_PAIR_RECORDS_NAME),
    )
    pairs, records = seam_pair_records(
        pattern,
        panel_data,
        _EXPECTED_SEAM_SAMPLE_COUNT,
    )

    assert pairs == ((0, 5), (1, 4), (2, 3)), (
        "Reversed seam stitching must preserve the authored pair order."
    )
    assert records == (("seam-1", "PieceA", "PieceB", ((0, 5), (1, 4), (2, 3))),), (
        "Seam records must preserve the seam ID and both piece names."
    )


def test_simulation_proxy_does_not_mix_surface_and_legacy_sphere_collision() -> None:
    """Verify the simulation proxy forwards only the authoritative surface control."""

    class FakeBackend:
        """Capture calls made by the simulation proxy without solving particles."""

        def __init__(self) -> None:
            """Initialize an empty backend-call record."""
            self.calls: list[
                tuple[float, int, tuple[float, float, float], CollisionSurface | None]
            ] = []

        def step(
            self,
            dt: float,
            iterations: int,
            gravity: tuple[float, float, float],
            surface: CollisionSurface | None,
        ) -> None:
            """Record one proxy simulation step.

            Args:
                dt: Time increment requested by the proxy.
                iterations: Solver iteration count requested by the proxy.
                gravity: Gravity vector passed to the backend.
                surface: Authoritative collision surface passed to the backend.
            """
            self.calls.append((dt, iterations, gravity, surface))

        @staticmethod
        def positions() -> tuple[tuple[float, float, float], ...]:
            """Return no positions for the recording-only backend.

            Returns:
                An empty particle-position sequence.
            """
            return ()

        @property
        def time(self) -> float:
            """Elapsed time for the fake backend.

            Returns:
                Zero because this backend does not advance a simulation.
            """
            return 0.0

        @staticmethod
        def finite() -> bool:
            """Report that the fake backend has only finite state.

            Returns:
                True because the test double stores no numerical solver state.
            """
            return True

    scene = SimpleNamespace(
        ClothPieces=[],
        Document=SimpleNamespace(Objects=[]),
        DrapeTarget=None,
        PinSelection=[],
        StitchSamples=8,
        Steps=1,
        TimeStep=1.0 / 60.0,
        Iterations=8,
        GravityX=0.0,
        GravityY=0.0,
        GravityZ=-9810.0,
        CollisionX=0.0,
        CollisionY=0.0,
        CollisionZ=0.0,
        CollisionRadius=38.0,
        DrapePanels=[],
    )
    proxy = SimulationObjects.SimulationProxy()
    fake_backend = FakeBackend()
    proxy.backend = cast("PositionBasedDynamicsBackend", fake_backend)
    proxy.collision_surface = object()
    proxy.source_signature = _simulation_signature()(scene, [])
    proxy.execute(scene)

    assert fake_backend.calls == [
        (
            scene.TimeStep,
            scene.Iterations,
            (scene.GravityX, scene.GravityY, scene.GravityZ),
            proxy.collision_surface,
        )
    ], "The proxy must pass the surface without enabling legacy sphere controls."
