"""Streaming pipeline orchestration: CSV -> processes -> event-time buffer ->
compact in-memory network -> analytics -> outputs/state. No SQLite.
"""
from __future__ import annotations

import copy
import csv
import hashlib
import json
import os
import threading
import time
import uuid
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psutil

from app.analytics.change_request import apply_change_request
from app.config import Settings, load_settings
from app.core.timeutils import format_utc, parse_ist
from app.engine import (
    apply_finalized_records,
    build_answers,
    compute_network_analytics,
    compute_quality,
    detect_incidents,
    detect_sleeping_cells,
    initialize_store,
    recompute_analytics,
    register_duplicate_counts,
    write_outputs,
)
from app.pipeline.event_time import EventTimeBuffer
from app.pipeline.workers import init_worker, iter_batches, parse_batch
from app.store import (
    NetworkStore,
    load_store,
    publish_store,
    save_store,
    utc_now,
)


class MemorySampler:
    def __init__(self, interval: float = 0.05) -> None:
        self.interval = interval
        self.peak_mb = 0.0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=2.0)

    def _run(self) -> None:
        process = psutil.Process()
        while not self._stop.is_set():
            total = 0
            try:
                total += process.memory_info().rss
                for child in process.children(recursive=True):
                    try:
                        total += child.memory_info().rss
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
            except psutil.NoSuchProcess:
                break
            self.peak_mb = max(self.peak_mb, total / (1024 * 1024))
            self._stop.wait(self.interval)


class PipelineManager:
    """Track background pipeline runs for the API."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.status: dict[str, Any] = {"state": "idle", "progress": 0, "message": "Idle"}

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.status)

    def set(self, **values: Any) -> None:
        with self._lock:
            self.status.update(values)

    def start(self, target, *args, **kwargs) -> threading.Thread:
        def wrapper() -> None:
            try:
                self.set(state="running", progress=5, message="Reading CSV feed", started_at=utc_now(), error=None)
                result = target(*args, **kwargs)
                self.set(
                    state="completed",
                    progress=100,
                    message="Pipeline completed",
                    finished_at=utc_now(),
                    run_id=result.get("run_id"),
                    metrics=result.get("metrics"),
                )
            except Exception as exc:  # pragma: no cover - surfaced through API
                self.set(
                    state="failed",
                    progress=100,
                    message=str(exc),
                    finished_at=utc_now(),
                    error=f"{type(exc).__name__}: {exc}",
                )

        thread = threading.Thread(target=wrapper, daemon=True, name="digiplus-pipeline")
        thread.start()
        return thread


manager = PipelineManager()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def _load_master(settings: Settings) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    cell_rows = _read_csv(settings.cells_path)
    required = {"cell_id", "site_id", "cluster", "vendor", "band_mhz", "status", "decommissioned_at"}
    if not required.issubset(cell_rows[0].keys() if cell_rows else set()):
        raise ValueError(f"cells.csv missing required columns: {sorted(required)}")
    cells: dict[str, dict[str, Any]] = {}
    for row in cell_rows:
        cell_id = row["cell_id"].strip()
        cells[cell_id] = {
            **row,
            "cell_id": cell_id,
            "site_id": row["site_id"].strip(),
            "cluster": row["cluster"].strip(),
            "vendor": row["vendor"].strip(),
            "band_mhz": int(float(row["band_mhz"])),
            "status": row["status"].strip(),
            "decommissioned_at": format_utc(row["decommissioned_at"])
            if row.get("decommissioned_at") else None,
        }

    maintenance_rows = _read_csv(settings.maintenance_path)
    maintenance: list[dict[str, Any]] = []
    for row in maintenance_rows:
        start = parse_ist(row["start_ist"])
        end = parse_ist(row["end_ist"])
        if start is None or end is None or end <= start:
            raise ValueError(f"invalid maintenance window {row}")
        maintenance.append(
            {
                "ticket": row["ticket"].strip(),
                "site_id": row["site_id"].strip(),
                "activity": row["activity"].strip(),
                "start_ist": row["start_ist"].strip(),
                "end_ist": row["end_ist"].strip(),
                "start_utc": format_utc(start),
                "end_utc": format_utc(end),
            }
        )
    return cells, maintenance


def _clone_settings(
    settings: Settings,
    *,
    state_path: Path | None = None,
    output_dir: Path | None = None,
    kpi_path: Path | None = None,
    cells_path: Path | None = None,
    maintenance_path: Path | None = None,
) -> Settings:
    raw = copy.deepcopy(settings.raw)
    if state_path is not None:
        raw.setdefault("storage", {})["state_path"] = str(state_path)
    if output_dir is not None:
        raw["output"]["directory"] = str(output_dir)
    if kpi_path is not None:
        raw["data"]["kpi_path"] = str(kpi_path)
    if cells_path is not None:
        raw["data"]["cells_path"] = str(cells_path)
    if maintenance_path is not None:
        raw["data"]["maintenance_path"] = str(maintenance_path)
    return Settings(
        raw=raw,
        detection=copy.deepcopy(settings.detection),
        change_request=copy.deepcopy(settings.change_request),
    )


def run_pipeline(
    *,
    workers: int | None = None,
    settings: Settings | None = None,
    state_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    kpi_path: str | Path | None = None,
    cells_path: str | Path | None = None,
    maintenance_path: str | Path | None = None,
    write_outputs_flag: bool = True,
    benchmark_mode: bool = False,
    batch_size: int | None = None,
    publish: bool = True,
) -> dict[str, Any]:
    settings = settings or load_settings()
    if any(value is not None for value in (state_path, output_dir, kpi_path, cells_path, maintenance_path)):
        settings = _clone_settings(
            settings,
            state_path=Path(state_path) if state_path is not None else None,
            output_dir=Path(output_dir) if output_dir is not None else None,
            kpi_path=Path(kpi_path) if kpi_path is not None else None,
            cells_path=Path(cells_path) if cells_path is not None else None,
            maintenance_path=Path(maintenance_path) if maintenance_path is not None else None,
        )
    for path, label in [
        (settings.kpi_path, "KPI"),
        (settings.cells_path, "cells"),
        (settings.maintenance_path, "maintenance"),
    ]:
        if not path.exists():
            raise FileNotFoundError(f"{label} CSV not found: {path}")

    configured_workers = int(settings.raw["pipeline"].get("workers", 4)) or min(8, os.cpu_count() or 1)
    workers = int(workers or configured_workers)
    if workers < 1:
        raise ValueError("workers must be >= 1")
    batch_size = int(batch_size or settings.raw["pipeline"].get("batch_size", 4000))
    max_inflight = max(workers, int(settings.raw["pipeline"].get("max_inflight_batches", 8)))

    started = time.perf_counter()
    sampler = MemorySampler()
    sampler.start()
    run_id = f"RUN-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:6]}"
    metrics: dict[str, Any] = {
        "run_id": run_id,
        "status": "running",
        "workers": workers,
        "batch_size": batch_size,
        "raw_rows": 0,
        "clean_readings": 0,
        "duplicates_removed": 0,
        "duplicate_groups": 0,
        "late_rows": 0,
        "malformed_rows": 0,
        "out_of_range_rows": 0,
        "parse_seconds": 0.0,
        "ingest_seconds": 0.0,
        "analytics_seconds": 0.0,
        "duration_seconds": 0.0,
        "rows_per_second": 0.0,
        "max_buffer_size": 0,
        "peak_memory_mb": 0.0,
        "errors": None,
    }

    previous_history: list[dict[str, Any]] = []
    previous = load_store(settings.state_path)
    if previous is not None:
        previous_history = previous.run_history[-19:]

    try:
        manager.set(state="running", progress=8, message="Loading master data", started_at=utc_now())
        cells, maintenance = _load_master(settings)
        source_hashes = {
            "kpi_5min.csv": _sha256(settings.kpi_path),
            "cells.csv": _sha256(settings.cells_path),
            "maintenance.csv": _sha256(settings.maintenance_path),
        }
        store = initialize_store(
            settings,
            cells,
            maintenance,
            source_hashes,
            {
                "kpi_5min.csv": str(settings.kpi_path),
                "cells.csv": str(settings.cells_path),
                "maintenance.csv": str(settings.maintenance_path),
            },
        )
        store.run = metrics
        store.run["first_reading_policy"] = settings.raw["traffic"]["first_reading_policy"]
        store.run_history = previous_history

        vendor_map = {cell_id: cell["vendor"] for cell_id, cell in cells.items()}
        prb_cfg = settings.raw["prb"]
        buffer = EventTimeBuffer(int(settings.raw["event_time"]["allowed_lateness_minutes"]))
        late_exceptions: list[dict[str, Any]] = []
        raw_rows = 0
        malformed_rows = 0
        out_of_range = 0
        late_rows = 0
        parse_start = time.perf_counter()
        ingest_start = time.perf_counter()

        executor = ProcessPoolExecutor(
            max_workers=workers,
            initializer=init_worker,
            initargs=(
                vendor_map,
                prb_cfg["vendor_multipliers"],
                prb_cfg.get("min_valid", 0.0),
                prb_cfg.get("max_valid", 100.0),
            ),
        )
        pending: deque[Any] = deque()

        def consume(result) -> None:
            nonlocal malformed_rows, out_of_range, late_rows
            malformed_rows += result.malformed_rows
            out_of_range += register_duplicate_counts(store, result.records)
            buffer.add_many(result.records)
            ready = buffer.drain_ready()
            apply_finalized_records(store, ready)
            exceptions = buffer.take_late_exceptions()
            if exceptions:
                late_rows += len(exceptions)
                for item in exceptions:
                    late_exceptions.append(
                        {
                            "cell_id": item.cell_id,
                            "ts": item.ts,
                            "ingest_seq": item.ingest_seq,
                            "watermark": item.watermark,
                            "reason": item.reason,
                            "action": item.action,
                        }
                    )

        manager.set(progress=15, message="Streaming and parsing KPI CSV")
        try:
            for payload in iter_batches(settings.kpi_path, batch_size):
                raw_rows += len(payload[1])
                pending.append(executor.submit(parse_batch, payload))
                if len(pending) >= max_inflight:
                    consume(pending.popleft().result())
            while pending:
                consume(pending.popleft().result())
        finally:
            executor.shutdown(wait=True)

        apply_finalized_records(store, buffer.flush_all())
        exceptions = buffer.take_late_exceptions()
        if exceptions:
            late_rows += len(exceptions)
            for item in exceptions:
                late_exceptions.append(
                    {
                        "cell_id": item.cell_id,
                        "ts": item.ts,
                        "ingest_seq": item.ingest_seq,
                        "watermark": item.watermark,
                        "reason": item.reason,
                        "action": item.action,
                    }
                )

        parse_seconds = time.perf_counter() - parse_start
        ingest_seconds = time.perf_counter() - ingest_start
        clean_count = sum(
            1 for cell_id in store.cells for count in store.count_grid[cell_id] if count > 0
        )
        duplicate_groups = sum(
            1 for cell_id in store.cells for count in store.count_grid[cell_id] if count > 1
        )
        duplicates_removed = sum(
            count - 1 for cell_id in store.cells for count in store.count_grid[cell_id] if count > 1
        )
        metrics.update(
            {
                "raw_rows": raw_rows,
                "clean_readings": clean_count,
                "duplicates_removed": duplicates_removed,
                "duplicate_groups": duplicate_groups,
                "late_rows": late_rows,
                "malformed_rows": malformed_rows,
                "out_of_range_rows": out_of_range,
                "parse_seconds": round(parse_seconds, 4),
                "ingest_seconds": round(ingest_seconds, 4),
                "max_buffer_size": buffer.max_buffer_size,
                "late_exceptions": late_exceptions[:100],
            }
        )
        store.run = {**store.run, **metrics, "first_reading_policy": settings.raw["traffic"]["first_reading_policy"]}
        store.generated_at = utc_now()

        manager.set(progress=65, message="Calculating traffic and incidents")
        analytics_start = time.perf_counter()
        compute_network_analytics(store, settings)
        manager.set(progress=75, message="Detecting incidents")
        detect_incidents(store, settings)
        manager.set(progress=82, message="Detecting sleeping cells")
        detect_sleeping_cells(store, settings)
        manager.set(progress=88, message="Aggregating PRB and quality metrics")
        compute_quality(store, settings, metrics)
        manager.set(progress=92, message="Evaluating change request")
        apply_change_request(store, settings)
        build_answers(store)
        analytics_seconds = time.perf_counter() - analytics_start

        duration = time.perf_counter() - started
        sampler.stop()
        metrics.update(
            {
                "status": "completed",
                "finished_at": utc_now(),
                "analytics_seconds": round(analytics_seconds, 4),
                "duration_seconds": round(duration, 4),
                "rows_per_second": round(raw_rows / duration, 2) if duration > 0 else 0.0,
                "peak_memory_mb": round(sampler.peak_mb, 2),
            }
        )
        store.run = {**store.run, **metrics, "first_reading_policy": settings.raw["traffic"]["first_reading_policy"]}
        store.generated_at = utc_now()
        store.run_history = (previous_history + [store.run])[-20:]

        outputs: dict[str, str] = {}
        if write_outputs_flag:
            outputs = write_outputs(store, settings)
        save_store(store, settings.state_path)
        if publish:
            publish_store(store)
        manager.set(
            state="completed",
            progress=100,
            message="Pipeline completed",
            finished_at=utc_now(),
            run_id=run_id,
            metrics=metrics,
        )
        return {
            "run_id": run_id,
            "status": "completed",
            "workers": workers,
            "benchmark_mode": benchmark_mode,
            "metrics": metrics,
            "source_hashes": source_hashes,
            "source_files": store.source_files,
            "outputs": outputs,
            "answers": store.answers,
            "summary": store.summary(),
            "state_path": str(settings.state_path),
        }
    except Exception as exc:
        sampler.stop()
        metrics.update(
            {
                "status": "failed",
                "finished_at": utc_now(),
                "duration_seconds": round(time.perf_counter() - started, 4),
                "errors": f"{type(exc).__name__}: {exc}",
                "peak_memory_mb": round(sampler.peak_mb, 2),
            }
        )
        manager.set(state="failed", progress=100, message=str(exc), error=f"{type(exc).__name__}: {exc}")
        raise


def recompute_current(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or load_settings()
    from app.store import require_store

    store = require_store()
    started = time.perf_counter()
    recompute_analytics(store, settings)
    store.generated_at = utc_now()
    store.run["duration_seconds"] = round(time.perf_counter() - started, 4)
    save_store(store, settings.state_path)
    return {"answers": store.answers, "summary": store.summary()}
