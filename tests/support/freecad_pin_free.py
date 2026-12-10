# Copyright (C) 2026 FreeCAD Cloth contributors
"""Shared assertions that keep cloth examples free of fixed particles."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Protocol


class _NativeSystem(Protocol):
    pins: Mapping[int, Sequence[float]]


class _NativeBackend(Protocol):
    _pin_indices: Sequence[int]
    system: _NativeSystem


class _SimulationBase(Protocol):
    backend: _NativeBackend


class _SimulationProxy(Protocol):
    def _base_or_restore(self) -> _SimulationBase: ...


class _SimulationScene(Protocol):
    PinMode: str
    PinSelection: Sequence[str | int]
    Proxy: _SimulationProxy


def native_pin_indices(backend: _NativeBackend) -> tuple[int, ...]:
    """Return every fixed-particle index exposed by a native backend."""
    raw_indices = getattr(backend, "_pin_indices", ())
    indices = tuple(sorted(int(index) for index in (raw_indices or ())))
    if not indices:
        system = getattr(backend, "system", None)
        indices = tuple(sorted(int(index) for index in getattr(system, "pins", {})))
    return indices


def assert_unpinned(
    scene: _SimulationScene,
    context: str,
    *,
    log: Callable[[str], None],
    backend: _NativeBackend | None = None,
    example: str = "cloth example",
) -> None:
    """Require PinMode=None, an empty GUI selection and zero native pins."""
    mode = str(getattr(scene, "PinMode", ""))
    selection = tuple(getattr(scene, "PinSelection", ()) or ())
    if backend is None:
        proxy = getattr(scene, "Proxy", None)
        restore = getattr(proxy, "_base_or_restore", None)
        if not callable(restore):
            raise RuntimeError("%s has no native simulation backend at %s" % (example, context))
        base = restore()
        backend = getattr(base, "backend", None)
    if backend is None:
        raise RuntimeError("%s has no native simulation backend at %s" % (example, context))
    indices = native_pin_indices(backend)
    if mode != "None" or selection or indices:
        raise RuntimeError(
            "%s must remain unpinned at %s: mode=%s selection=%s native=%s"
            % (example, context, mode, selection, indices)
        )
    log(
        "pin-free=passed example=%s context=%s mode=None selections=0 native=0" % (example, context)
    )
