# Copyright (C) 2026 FreeCAD Cloth contributors
"""Regression contracts for stable source geometry signatures."""

from types import SimpleNamespace
from typing import cast

from freecad_cloth.shared.SourceSignature import _SignatureValue, source_signature

_TRIANGLES: tuple[tuple[int, int, int], ...] = ((0, 1, 2),)
_COORDINATES: tuple[tuple[float, float, float], ...] = (
    (0.0, 0.0, 0.0),
    (1.0, 0.0, 0.0),
    (0.0, 1.0, 0.0),
)


def _mesh_target(
    coordinates: tuple[tuple[float, float, float], ...],
) -> SimpleNamespace:
    """Build a document-object fixture with mesh coordinates and topology.

    Args:
        coordinates: Ordered vertex coordinates included in the target mesh.

    Returns:
        A target namespace exposing native-style mesh topology.
    """
    vertices = tuple(SimpleNamespace(x=x, y=y, z=z) for x, y, z in coordinates)
    mesh = SimpleNamespace(Topology=(vertices, _TRIANGLES))
    return SimpleNamespace(Name="SignatureBody", Mesh=mesh, Shape=None)


def test_mesh_signature_tracks_vector_coordinates_and_is_deterministic() -> None:
    """Require stable signatures until vector coordinates or topology change."""
    original = source_signature(_mesh_target(_COORDINATES))
    repeat = source_signature(_mesh_target(_COORDINATES))
    moved_coordinates = ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 2.0, 0.0))
    moved = source_signature(_mesh_target(moved_coordinates))

    assert original == repeat, (
        "Identical mesh vertices and triangles must produce a stable signature."
    )
    assert original != moved, "A changed vector coordinate must invalidate the source signature."


def test_shape_signature_falls_back_to_tessellation_after_invalid_brep() -> None:
    """Use mesh tessellation when a native BRep exporter returns an unsupported value."""
    bounds = SimpleNamespace(
        XMin=0.0,
        XMax=1.0,
        YMin=0.0,
        YMax=1.0,
        ZMin=0.0,
        ZMax=0.0,
    )
    shape = SimpleNamespace(
        isNull=lambda: False,
        BoundBox=bounds,
        Solids=(),
        Faces=(),
        Edges=(),
        Vertexes=(),
        exportBrepToString=object,
        tessellate=lambda _deflection: (_COORDINATES, _TRIANGLES),
    )
    signature = source_signature(SimpleNamespace(Name="ShapeBody", Mesh=None, Shape=shape))
    geometry = cast("tuple[_SignatureValue, ...]", signature[1])
    shape_content = cast("tuple[_SignatureValue, ...]", geometry[-1])

    assert shape_content[0] == "TessellatedShape", (
        "Invalid BRep output must fall back to the tessellated geometry signature."
    )


def test_shape_signature_prefers_collision_tessellation_over_brep_serialization() -> None:
    """Keep signatures stable across equivalent BRep save/reload serialization."""
    bounds = SimpleNamespace(
        XMin=0.0,
        XMax=1.0,
        YMin=0.0,
        YMax=1.0,
        ZMin=0.0,
        ZMax=0.0,
    )
    first_shape = SimpleNamespace(
        isNull=lambda: False,
        BoundBox=bounds,
        Solids=(),
        Faces=(),
        Edges=(),
        Vertexes=(),
        exportBrepToString=lambda: "BRep payload before save",
        tessellate=lambda _deflection: (_COORDINATES, _TRIANGLES),
    )
    reloaded_shape = SimpleNamespace(
        isNull=lambda: False,
        BoundBox=bounds,
        Solids=(),
        Faces=(),
        Edges=(),
        Vertexes=(),
        exportBrepToString=lambda: "BRep payload after save/reload",
        tessellate=lambda _deflection: (_COORDINATES, _TRIANGLES),
    )
    changed_shape = SimpleNamespace(
        isNull=lambda: False,
        BoundBox=bounds,
        Solids=(),
        Faces=(),
        Edges=(),
        Vertexes=(),
        exportBrepToString=lambda: "BRep payload after geometry edit",
        tessellate=lambda _deflection: (
            ((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 2.0, 0.0)),
            _TRIANGLES,
        ),
    )
    first = SimpleNamespace(Name="ShapeBody", Mesh=None, Shape=first_shape)
    reloaded = SimpleNamespace(Name="ShapeBody", Mesh=None, Shape=reloaded_shape)
    changed = SimpleNamespace(Name="ShapeBody", Mesh=None, Shape=changed_shape)

    assert source_signature(first) == source_signature(reloaded)
    assert source_signature(first) != source_signature(changed)
