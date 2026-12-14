# Copyright (C) 2026 FreeCAD Cloth contributors
"""Measure sustained cadence of the production FreeCAD realtime-preview callback."""

from __future__ import annotations

import contextlib
import json
import math
import os
import platform
import runpy
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

import FreeCAD as App
import FreeCADGui as Gui

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    import numpy as np
    import numpy.typing as npt

    from freecad_cloth.simulation.MeshCollisionProjector import MeshCollisionProjector

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT = Path(os.environ.get("CLOTH_REALTIME_DIR", "artifacts/freecad-realtime"))
OUT.mkdir(parents=True, exist_ok=True)

TARGET_FPS = 60.0
FRAME_BUDGET_MS = 1000.0 / TARGET_FPS
FRAMES = int(os.environ.get("CLOTH_REALTIME_FRAMES", "120"))
WARMUP_FRAMES = int(os.environ.get("CLOTH_REALTIME_WARMUP_FRAMES", "30"))
TIMEOUT_MS = int(os.environ.get("CLOTH_REALTIME_TIMEOUT_MS", "20000"))


type _ProjectionResult = tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]
type _MeshProjectCallable = Callable[..., _ProjectionResult]
type _StitchedPairsCallable = Callable[..., _ProjectionResult]


def _add_tunic_preview_fixture(doc: object, scene: object) -> None:
    """Build two authored, sewn tunic panels so preview timing covers garment-scale meshes."""
    import Part
    import Sketcher

    from freecad_cloth.pattern.PatternCommands import create_pattern_piece_from_selected_sketch
    from freecad_cloth.pattern.PatternModel import Seam
    from freecad_cloth.pattern.PatternObjects import add_seam

    avatar = getattr(getattr(scene, "DrapeTarget", None), "SourceObject", None)
    if avatar is None or not hasattr(avatar, "Mesh"):
        msg = "Realtime preview fixture requires the production avatar mesh"
        raise RuntimeError(msg)
    bounds = avatar.Mesh.BoundBox
    body_width = float(bounds.XMax - bounds.XMin)
    body_depth = float(bounds.YMax - bounds.YMin)
    body_height = float(bounds.ZMax - bounds.ZMin)
    panel_width = max(420.0, body_width + 100.0)
    hem_width = panel_width + 80.0
    garment_height = max(600.0, body_height * 0.40)
    hem_z = float(bounds.ZMin) + body_height * 0.28
    center_x = 0.5 * (float(bounds.XMin) + float(bounds.XMax))
    center_y = 0.5 * (float(bounds.YMin) + float(bounds.YMax))
    clearance = max(60.0, 0.75 * body_depth)
    rotation = App.Rotation(App.Vector(1, 0, 0), 90.0)
    neckline_z = 0.90 * garment_height
    points = (
        (0.0, 0.0),
        (hem_width, 0.0),
        (panel_width, 0.82 * garment_height),
        (0.86 * panel_width, 0.97 * garment_height),
        (0.64 * panel_width, neckline_z),
        (0.36 * panel_width, neckline_z),
        (0.14 * panel_width, 0.97 * garment_height),
        (0.0, 0.82 * garment_height),
    )

    def make_piece(name: str, y: float) -> object:
        sketch = doc.addObject("Sketcher::SketchObject", f"{name}SourceSketch")
        sketch.addGeometry(
            [
                Part.LineSegment(
                    App.Vector(points[index][0], points[index][1], 0.0),
                    App.Vector(
                        points[(index + 1) % len(points)][0],
                        points[(index + 1) % len(points)][1],
                        0.0,
                    ),
                )
                for index in range(len(points))
            ],
            False,
        )
        sketch.addConstraint(
            [
                Sketcher.Constraint("Coincident", index, 2, (index + 1) % len(points), 1)
                for index in range(len(points))
            ]
        )
        doc.recompute()
        Gui.Selection.clearSelection()
        Gui.Selection.addSelection(sketch)
        piece = create_pattern_piece_from_selected_sketch(
            name=name,
            allowance=10.0,
            grainline=0.0,
        )
        piece.Label = name
        piece.Placement = App.Placement(
            App.Vector(center_x - hem_width / 2.0, y, hem_z),
            rotation,
        )
        piece.Sketch.Placement = piece.Placement
        piece.Sketch.ViewObject.Visibility = False
        return piece

    front = make_piece("RealtimeTunicFront", center_y - clearance)
    back = make_piece("RealtimeTunicBack", center_y + clearance)
    for edge_a, edge_b, seam_id in (
        (1, 1, "RealtimeRightSide"),
        (3, 3, "RealtimeRightShoulder"),
        (5, 5, "RealtimeLeftShoulder"),
        (7, 7, "RealtimeLeftSide"),
    ):
        add_seam(
            doc,
            Seam(
                str(front.PieceId),
                edge_a,
                str(back.PieceId),
                edge_b,
                id=seam_id,
                alignment="uniform",
                stitch_group="RealtimePreviewBenchmark",
            ),
        )
    Gui.Selection.clearSelection()
    scene.PinMode = "None"
    scene.PinSelection = []
    scene.ClothPieces = [front, back]
    scene.StartHeight = 0.0
    scene.TimeStep = 1.0 / 60.0


def _percentile(values: list[float], fraction: float) -> float | None:
    """Return a nearest-rank percentile, or None when no samples were collected."""
    if not values:
        return None
    ordered = sorted(values)
    rank = math.ceil(fraction * len(ordered)) - 1
    return ordered[max(0, min(len(ordered) - 1, rank))]


class _RedrawView(Protocol):
    """Expose the FreeCAD viewport redraw operation needed by the benchmark."""

    def redraw(self) -> None: ...


class _ActiveViewDocument(Protocol):
    """Expose the active-view operation needed by the benchmark."""

    def activeView(self) -> _RedrawView: ...


class _TimedGuiView:
    """Forward FreeCAD view calls while recording the synchronous viewport redraw cost."""

    def __init__(self, view: _RedrawView, record_stage: Callable[[str, float], None]) -> None:
        self._view = view
        self._record_stage = record_stage

    def __getattr__(self, name: str) -> object:
        return getattr(self._view, name)

    def redraw(self) -> None:
        started_at = time.perf_counter()
        try:
            self._view.redraw()
        finally:
            self._record_stage("viewport_redraw", started_at)


class _TimedGuiDocument:
    """Forward active-document calls and instrument the active view returned to preview."""

    def __init__(
        self, document: _ActiveViewDocument, record_stage: Callable[[str, float], None]
    ) -> None:
        self._document = document
        self._record_stage = record_stage

    def __getattr__(self, name: str) -> object:
        return getattr(self._document, name)

    def activeView(self) -> _TimedGuiView:
        view = self._document.activeView()
        return _TimedGuiView(view, self._record_stage)


def _timing_summary(values: list[float]) -> dict[str, float | int | None]:
    """Summarize a timing stage without treating missing samples as zero cost."""
    return {
        "samples": len(values),
        "mean_ms": sum(values) / len(values) if values else None,
        "p95_ms": _percentile(values, 0.95),
        "max_ms": max(values) if values else None,
    }


def main() -> None:
    """Exercise the real Qt preview timer and gate its sustained frame interval."""
    if FRAMES < 120:
        msg = "CLOTH_REALTIME_FRAMES must be at least 120"
        raise ValueError(msg)
    if WARMUP_FRAMES < 30:
        msg = "CLOTH_REALTIME_WARMUP_FRAMES must be at least 30"
        raise ValueError(msg)
    if TIMEOUT_MS < 1000:
        msg = "CLOTH_REALTIME_TIMEOUT_MS must be at least 1000"
        raise ValueError(msg)

    if TYPE_CHECKING:
        from PySide2 import QtWidgets
    else:
        try:
            from PySide import QtWidgets
        except ImportError:
            from PySide2 import QtWidgets

    from freecad_cloth.simulation.RealtimeMeshPreview import (
        RealtimeMeshPreview,
        _Position,
        _PreviewPanel,
        _Triangle,
    )
    from freecad_cloth.simulation.RealtimePreview import (
        _prepare,
        _Preview,
        _qt,
    )
    from freecad_cloth.simulation.SimulationCommands import create_quality_simulation_scene
    from tests.support.freecad_pin_free import assert_unpinned

    qt_core = _qt()
    app = QtWidgets.QApplication.instance()
    if app is None:
        msg = "Realtime benchmark requires the FreeCAD Qt application"
        raise RuntimeError(msg)

    doc = App.newDocument("ClothRealtimeBenchmark")
    preview = None
    deadline = None
    patches: list[tuple[object, str, object]] = []
    try:
        init_gui = ROOT / "InitGui.py"
        runpy.run_path(str(init_gui))
        Gui.updateGui()
        scene = create_quality_simulation_scene(doc)
        _add_tunic_preview_fixture(doc, scene)
        _prepare(scene)

        proxy = scene.Proxy
        backend = proxy._base_or_restore().backend
        if backend is None:
            msg = "Realtime preview did not initialize its solver backend"
            raise RuntimeError(msg)
        assert_unpinned(
            scene,
            "initial realtime preview",
            log=lambda message: print(message, flush=True),
            backend=backend,
            example="realtime preview",
        )

        stage_names = (
            "advance_preview_frame",
            "solver_step",
            "collision_projection_total",
            "mesh_collision_projector",
            "stitched_pair_reconciliation",
            "state_publish",
            "mesh_write",
            "preview_mesh_publish",
            "overlay_schedule",
            "viewport_redraw",
        )
        stage_timings: dict[str, list[float]] = {name: [] for name in stage_names}
        tick_count = 0
        in_tick = False

        def record_stage(name: str, started_at: float) -> None:
            if in_tick and tick_count > WARMUP_FRAMES:
                stage_timings[name].append(1000.0 * (time.perf_counter() - started_at))

        from freecad_cloth.sewing import SeamOverlay as seam_overlay
        from freecad_cloth.simulation import MeshCollisionProjector as mesh_collision_projector
        from freecad_cloth.simulation import RealtimeMeshPreview as realtime_mesh_preview
        from freecad_cloth.simulation import SimulationObjects as simulation_objects

        projector_class = mesh_collision_projector.MeshCollisionProjector
        if not isinstance(getattr(backend, "_collision_projector", None), projector_class):
            msg = "Realtime benchmark requires the authoritative mesh collision projector"
            raise RuntimeError(msg)
        timing_api = getattr(getattr(backend, "_pbd", None), "Timing", None)
        timing_reset = getattr(timing_api, "reset", None)
        if not callable(timing_reset) or not hasattr(timing_api, "m_averageTimes"):
            msg = "Pinned pyPBD runtime does not expose native Timing accumulators"
            raise RuntimeError(msg)

        native_timing_reset = False
        inside_stitched_reconciliation = [False]

        def native_timing_snapshot() -> dict[str, dict[str, int | float | None]]:
            average_times = timing_api.m_averageTimes
            records: dict[str, dict[str, int | float | None]] = {}
            for entry in average_times.values():
                name = str(getattr(entry, "name", "")).strip()
                samples = int(getattr(entry, "counter", 0))
                total_ms = float(getattr(entry, "totalTime", 0.0))
                if name:
                    records[name] = {
                        "samples": samples,
                        "total_ms": total_ms,
                        "mean_ms": total_ms / samples if samples else None,
                    }
            return dict(sorted(records.items()))

        original_advance = proxy.advance_preview_frame
        original_publish = proxy._publish_state
        original_solver_step = backend.step
        original_collision_projection = backend._project_collision_positions
        original_mesh_project = projector_class.project
        original_stitched_pairs = mesh_collision_projector.project_stitched_pairs
        original_mesh_write = simulation_objects._write_mesh
        original_preview_mesh_publish = realtime_mesh_preview.RealtimeMeshPreview.publish
        original_overlay_schedule = seam_overlay.schedule_seam_overlay_refresh
        original_active_document = Gui.activeDocument

        def timed_advance(obj: object) -> None:
            started_at = time.perf_counter()
            try:
                original_advance(obj)
                assert_unpinned(
                    scene,
                    "realtime preview tick",
                    log=lambda message: print(message, flush=True),
                    backend=proxy._base_or_restore().backend,
                    example="realtime preview",
                )
            finally:
                record_stage("advance_preview_frame", started_at)

        def timed_publish(obj: object, state: object) -> None:
            started_at = time.perf_counter()
            try:
                original_publish(obj, state)
            finally:
                record_stage("state_publish", started_at)

        def timed_solver_step(
            dt: float,
            iterations: int,
            gravity: tuple[float, float, float],
            surface: object | None = None,
        ) -> None:
            started_at = time.perf_counter()
            try:
                original_solver_step(dt, iterations, gravity, surface)
            finally:
                record_stage("solver_step", started_at)

        def timed_collision_projection(
            *,
            stage: str = "unspecified",
            timestep_s: float = 1.0 / 60.0,
        ) -> None:
            started_at = time.perf_counter()
            try:
                original_collision_projection(stage=stage, timestep_s=timestep_s)
            finally:
                record_stage("collision_projection_total", started_at)

        def timed_mesh_project(
            projector: MeshCollisionProjector,
            points_mm: npt.NDArray[np.float64],
            *,
            clearance_mm: float | npt.ArrayLike | None = None,
        ) -> _ProjectionResult:
            started_at = time.perf_counter()
            try:
                original = cast("_MeshProjectCallable", original_mesh_project)
                return original(projector, points_mm, clearance_mm=clearance_mm)
            finally:
                if not inside_stitched_reconciliation[0]:
                    record_stage("mesh_collision_projector", started_at)

        def timed_stitched_pairs(
            projector: MeshCollisionProjector,
            positions_mm: npt.NDArray[np.float64],
            contact_normals: npt.NDArray[np.float64],
            stitches: Sequence[tuple[int, int]],
            pinned_indices: Sequence[int] = (),
            *,
            clearance_mm: float | npt.ArrayLike | None = None,
        ) -> _ProjectionResult:
            started_at = time.perf_counter()
            inside_stitched_reconciliation[0] = True
            try:
                original = cast("_StitchedPairsCallable", original_stitched_pairs)
                return original(
                    projector,
                    positions_mm,
                    contact_normals,
                    stitches,
                    pinned_indices,
                    clearance_mm=clearance_mm,
                )
            finally:
                inside_stitched_reconciliation[0] = False
                record_stage("stitched_pair_reconciliation", started_at)

        def timed_mesh_write(obj: object, positions: object, triangles: object) -> None:
            started_at = time.perf_counter()
            try:
                original_mesh_write(obj, positions, triangles)
            finally:
                record_stage("mesh_write", started_at)

        def timed_preview_mesh_publish(
            owner: RealtimeMeshPreview,
            panel: _PreviewPanel,
            positions: tuple[_Position, ...],
            triangles: tuple[_Triangle, ...],
        ) -> None:
            started_at = time.perf_counter()
            try:
                original_preview_mesh_publish(owner, panel, positions, triangles)
            finally:
                record_stage("preview_mesh_publish", started_at)

        def timed_overlay_schedule(document: object | None = None) -> None:
            started_at = time.perf_counter()
            try:
                original_overlay_schedule(document)
            finally:
                record_stage("overlay_schedule", started_at)

        def timed_active_document() -> _TimedGuiDocument | None:
            active_document = original_active_document()
            if active_document is None:
                return None
            return _TimedGuiDocument(active_document, record_stage)

        for owner, name, replacement, original in (
            (proxy, "advance_preview_frame", timed_advance, original_advance),
            (proxy, "_publish_state", timed_publish, original_publish),
            (backend, "step", timed_solver_step, original_solver_step),
            (
                backend,
                "_project_collision_positions",
                timed_collision_projection,
                original_collision_projection,
            ),
            (projector_class, "project", timed_mesh_project, original_mesh_project),
            (
                mesh_collision_projector,
                "project_stitched_pairs",
                timed_stitched_pairs,
                original_stitched_pairs,
            ),
            (simulation_objects, "_write_mesh", timed_mesh_write, original_mesh_write),
            (
                realtime_mesh_preview.RealtimeMeshPreview,
                "publish",
                timed_preview_mesh_publish,
                original_preview_mesh_publish,
            ),
            (
                seam_overlay,
                "schedule_seam_overlay_refresh",
                timed_overlay_schedule,
                original_overlay_schedule,
            ),
            (Gui, "activeDocument", timed_active_document, original_active_document),
        ):
            setattr(owner, name, replacement)
            patches.append((owner, name, original))

        active_preview = _Preview(scene)
        preview = active_preview
        event_loop = qt_core.QEventLoop()
        last_tick_at: float | None = None
        frame_intervals_ms: list[float] = []
        callback_costs_ms: list[float] = []
        initial_steps = int(scene.Steps)
        timed_out = False

        def timed_tick(scheduled_at: float, emitted_at: float, dispatched_at: float) -> None:
            nonlocal in_tick, last_tick_at, native_timing_reset, tick_count
            started_at = time.perf_counter()
            tick_count += 1
            if last_tick_at is not None and tick_count > WARMUP_FRAMES:
                frame_intervals_ms.append(1000.0 * (started_at - last_tick_at))
            last_tick_at = started_at
            if tick_count == WARMUP_FRAMES + 1 and not native_timing_reset:
                timing_reset()
                native_timing_reset = True
            in_tick = True
            try:
                active_preview.tick(scheduled_at, emitted_at, dispatched_at)
            finally:
                in_tick = False
            callback_cost_ms = 1000.0 * (time.perf_counter() - started_at)
            if tick_count > WARMUP_FRAMES:
                callback_costs_ms.append(callback_cost_ms)
            if len(frame_intervals_ms) >= FRAMES:
                active_preview.stop_frame_clock()
                event_loop.quit()

        def on_deadline() -> None:
            nonlocal timed_out
            timed_out = True
            event_loop.quit()

        # Measure at callback entry so intervals include callback work and GUI dispatch.
        active_preview.set_tick_callback(timed_tick)
        deadline = qt_core.QTimer()
        deadline.setSingleShot(True)
        deadline.timeout.connect(on_deadline)

        started = time.perf_counter()
        started_process = time.process_time()
        deadline.start(TIMEOUT_MS)
        active_preview.start()
        execute_loop = getattr(event_loop, "exec", None) or event_loop.exec_
        execute_loop()
        active_preview.stop_frame_clock()
        elapsed = time.perf_counter() - started
        process_cpu_elapsed = time.process_time() - started_process
        deadline.stop()

        mean_interval_ms = (
            sum(frame_intervals_ms) / len(frame_intervals_ms) if frame_intervals_ms else None
        )
        p95_interval_ms = _percentile(frame_intervals_ms, 0.95)
        max_interval_ms = max(frame_intervals_ms) if frame_intervals_ms else None
        mean_callback_ms = (
            sum(callback_costs_ms) / len(callback_costs_ms) if callback_costs_ms else None
        )
        p95_callback_ms = _percentile(callback_costs_ms, 0.95)
        max_callback_ms = max(callback_costs_ms) if callback_costs_ms else None
        frames_advanced = int(scene.Steps) - initial_steps
        backend_finite = bool(backend.finite())
        published_state_finite = bool(getattr(scene, "FiniteState", False))
        expected_ticks = WARMUP_FRAMES + FRAMES
        panels = tuple(getattr(scene, "DrapePanels", ()))
        collision_surface = getattr(backend, "solver_collision_surface", None)
        particle_count = len(backend.positions())
        collision_triangles = len(getattr(collision_surface, "triangles", ()))
        profile = {
            "quality_preset": str(scene.QualityPreset),
            "particle_distance_mm": float(scene.ParticleDistance),
            "solver_iterations": int(scene.SolverIterations),
            "solver_substeps": int(scene.SolverSubsteps),
            "pbd_substeps": int(getattr(backend, "_substeps", 1)),
        }
        fixture_pass = particle_count >= 100 and len(panels) == 2 and collision_triangles > 0
        profile_pass = (
            profile["quality_preset"] == "Fast"
            and profile["particle_distance_mm"] >= 40.0
            and profile["solver_iterations"] == 1
            and profile["solver_substeps"] == 1
            and profile["pbd_substeps"] == 1
        )
        cadence_pass = (
            mean_interval_ms is not None
            and p95_interval_ms is not None
            and mean_interval_ms <= FRAME_BUDGET_MS
            and p95_interval_ms <= FRAME_BUDGET_MS
            and len(frame_intervals_ms) == FRAMES
        )
        accounting_pass = tick_count == expected_ticks and frames_advanced == tick_count
        finite_pass = backend_finite and published_state_finite
        passed = (
            not timed_out
            and fixture_pass
            and profile_pass
            and cadence_pass
            and accounting_pass
            and finite_pass
        )

        try:
            freecad_version = ".".join(str(part) for part in App.Version())
        except (AttributeError, TypeError):
            freecad_version = "unknown"

        runtime_cpu_info = Path("/proc/cpuinfo")
        runtime_cpu_model = None
        if runtime_cpu_info.is_file():
            runtime_cpu_model = next(
                (
                    line.split(":", 1)[1].strip()
                    for line in runtime_cpu_info.read_text(encoding="utf-8").splitlines()
                    if line.startswith("model name")
                ),
                None,
            )
        runtime_cpu_affinity = (
            sorted(int(cpu) for cpu in os.sched_getaffinity(0))
            if hasattr(os, "sched_getaffinity")
            else []
        )
        runtime_thread_keys = (
            "OMP_NUM_THREADS",
            "OMP_DYNAMIC",
            "OMP_PROC_BIND",
            "OMP_PLACES",
            "OPENBLAS_NUM_THREADS",
            "MKL_NUM_THREADS",
            "NUMEXPR_NUM_THREADS",
        )
        try:
            runtime_cgroup_cpu_max = (
                Path("/sys/fs/cgroup/cpu.max").read_text(encoding="utf-8").strip()
            )
        except OSError:
            runtime_cgroup_cpu_max = None
        try:
            runtime_cgroup_cpu_stat = (
                Path("/sys/fs/cgroup/cpu.stat").read_text(encoding="utf-8").strip()
            )
        except OSError:
            runtime_cgroup_cpu_stat = None
        result = {
            "schema_version": 1,
            "backend": getattr(backend, "name", "unknown"),
            "fixture": "two-panel-tunic-pattern",
            "particles": particle_count,
            "panel_count": len(panels),
            "collision_triangles": collision_triangles,
            "publication_mode": "transient-coin3d",
            "target_fps": TARGET_FPS,
            "frame_budget_ms": FRAME_BUDGET_MS,
            "frames_requested": FRAMES,
            "warmup_frames_requested": WARMUP_FRAMES,
            "measured_intervals": len(frame_intervals_ms),
            "observed_ticks": tick_count,
            "expected_ticks": expected_ticks,
            "frames_advanced": frames_advanced,
            "frame_scheduler": active_preview.frame_scheduler_metrics(),
            "worker_wakeup_lateness": active_preview.frame_worker_wakeup_metrics(),
            "frame_dispatch_lateness": _timing_summary(active_preview._frame_dispatch_lateness_ms),
            "gui_queue_dispatch_lateness": _timing_summary(
                active_preview._gui_queue_dispatch_lateness_ms
            ),
            "frame_interval_measurement": "callback-start-to-start",
            "elapsed_s": elapsed,
            "process_cpu_elapsed_s": process_cpu_elapsed,
            "mean_cpu_cores_used": (process_cpu_elapsed / elapsed if elapsed > 0.0 else None),
            "mean_frame_interval_ms": mean_interval_ms,
            "p95_frame_interval_ms": p95_interval_ms,
            "max_frame_interval_ms": max_interval_ms,
            "fps_mean": 1000.0 / mean_interval_ms if mean_interval_ms else None,
            "mean_callback_ms": mean_callback_ms,
            "p95_callback_ms": p95_callback_ms,
            "max_callback_ms": max_callback_ms,
            "stage_timings": {
                name: _timing_summary(samples) for name, samples in stage_timings.items()
            },
            "native_pypbd_stage_timings": native_timing_snapshot(),
            "seam_overlay_enabled": bool(getattr(seam_overlay, "_OVERLAY_ENABLED", False)),
            "backend_finite": backend_finite,
            "published_state_finite": published_state_finite,
            "timed_out": timed_out,
            "profile": profile,
            "runtime": {
                "platform": platform.platform(),
                "python_version": sys.version.split()[0],
                "freecad_version": freecad_version,
                "cpu_count": os.cpu_count(),
                "cpu_model": runtime_cpu_model,
                "cpu_affinity": runtime_cpu_affinity,
                "cgroup_cpu_max": runtime_cgroup_cpu_max,
                "cgroup_cpu_stat": runtime_cgroup_cpu_stat,
                "thread_environment": {
                    key: os.environ.get(key, "unset") for key in runtime_thread_keys
                },
                "pypbd_module": str(getattr(getattr(backend, "_pbd", None), "__file__", "unknown")),
                "openmp_runtime_libraries": (
                    sorted(
                        {
                            line.rsplit("/", 1)[-1].split(" ", 1)[0]
                            for line in Path("/proc/self/maps")
                            .read_text(encoding="utf-8")
                            .splitlines()
                            if any(
                                token in line.lower() for token in ("libgomp", "libomp", "libiomp")
                            )
                        }
                    )
                    if Path("/proc/self/maps").is_file()
                    else []
                ),
                "cuda_runner_probe": os.environ.get("CLOTH_CI_CUDA_AVAILABLE", "false"),
                "cuda_runner_reason": os.environ.get("CLOTH_CI_CUDA_REASON", "unspecified"),
                "cuda_runner_mode": os.environ.get("CLOTH_CI_CUDA_MODE", "cpu-fallback"),
                "cuda_device_nodes": sorted(
                    path.name for path in Path("/dev").glob("nvidia*") if path.exists()
                ),
                "simulation_backend_device": "cpu",
                "libgl_always_software": os.environ.get("LIBGL_ALWAYS_SOFTWARE", "unset"),
            },
            "pass": passed,
        }
        (OUT / "metrics.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, sort_keys=True), flush=True)
        if not passed:
            raise SystemExit(2)
    finally:
        if deadline is not None:
            with contextlib.suppress(Exception):
                deadline.stop()
        if preview is not None:
            with contextlib.suppress(Exception):
                preview.stop(restore=False)
        for owner, name, original in reversed(patches):
            with contextlib.suppress(Exception):
                setattr(owner, name, original)
        with contextlib.suppress(Exception):
            App.closeDocument(doc.Name)
        with contextlib.suppress(Exception):
            window = Gui.getMainWindow()
            if window is not None:
                window.close()
        with contextlib.suppress(Exception):
            app.quit()


main()
