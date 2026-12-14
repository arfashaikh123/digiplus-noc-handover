"""In-memory analytics store with compact compressed-state persistence.

No SQLite. The processed network is held as compact per-cell arrays:
one value per cell per 5-minute interval. This keeps the whole 480 x 576
network dashboard in a few megabytes of memory and makes uploads/re-runs fast.

The store is built by the pipeline, published atomically to the API, and
optionally persisted to a gzip-compressed state file so a restart does not
need to re-read the CSV.
"""
from __future__ import annotations

import gzip
import os
import pickle
import tempfile
import threading
from array import array
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STATE_VERSION = 2


def new_int_array(value: int, length: int) -> array:
    return array("q", [value]) * length


def new_float_array(value: float, length: int) -> array:
    return array("d", [value]) * length


def new_uint_array(value: int, length: int) -> array:
    return array("I", [value]) * length


@dataclass
class NetworkStore:
    version: int = STATE_VERSION
    handover_ref: str = "NOC-5900"
    generated_at: str = ""
    feed_start: str = ""
    interval_count: int = 576
    interval_minutes: int = 5
    day2_start: int = 288
    interval_timestamps: list[str] = field(default_factory=list)

    cells: dict[str, dict[str, Any]] = field(default_factory=dict)
    maintenance: list[dict[str, Any]] = field(default_factory=list)

    # Per-cell grids, indexed by interval 0..interval_count-1.
    seq_grid: dict[str, array] = field(default_factory=dict)
    count_grid: dict[str, array] = field(default_factory=dict)
    counter_grid: dict[str, array] = field(default_factory=dict)
    avail_grid: dict[str, array] = field(default_factory=dict)
    prb_grid: dict[str, array] = field(default_factory=dict)
    prb_status_grid: dict[str, bytearray] = field(default_factory=dict)
    traffic_grid: dict[str, array] = field(default_factory=dict)
    status_grid: dict[str, bytearray] = field(default_factory=dict)

    cell_totals: dict[str, dict[str, Any]] = field(default_factory=dict)
    timeline: list[dict[str, Any]] = field(default_factory=list)
    outages: list[dict[str, Any]] = field(default_factory=list)
    incidents: list[dict[str, Any]] = field(default_factory=list)
    sleeping: list[dict[str, Any]] = field(default_factory=list)
    quality: dict[str, Any] = field(default_factory=dict)
    prb: dict[str, Any] = field(default_factory=dict)
    answers: dict[str, Any] = field(default_factory=dict)
    change_request: dict[str, Any] = field(default_factory=lambda: {"status": "pending"})
    run: dict[str, Any] = field(default_factory=dict)
    run_history: list[dict[str, Any]] = field(default_factory=list)
    source_hashes: dict[str, str] = field(default_factory=dict)
    source_files: dict[str, str] = field(default_factory=dict)

    def cell_series(self, cell_id: str) -> dict[str, list[Any]]:
        n = self.interval_count
        return {
            "ts": self.interval_timestamps,
            "traffic_bytes": list(self.traffic_grid.get(cell_id, new_float_array(0.0, n))),
            "avail_sec": list(self.avail_grid.get(cell_id, new_float_array(0.0, n))),
            "prb_norm": [None if value != value else float(value) for value in self.prb_grid.get(cell_id, new_float_array(float("nan"), n))],
            "status": list(self.status_grid.get(cell_id, bytearray(n))),
            "present": [int(v) > 0 for v in (self.count_grid.get(cell_id, new_uint_array(0, n)))],
        }

    def summary(self) -> dict[str, Any]:
        cells = self.cells
        active = sum(1 for c in cells.values() if c.get("status") == "active")
        decom = len(cells) - active
        traffic = self.answers.get("diagnostics", {})
        incidents = {i["classification"] for i in self.incidents}
        planned = sum(1 for i in self.incidents if i["classification"] == "planned")
        unplanned = sum(1 for i in self.incidents if i["classification"] == "unplanned")
        sleeping_high = [s for s in self.sleeping if s.get("included_in_a5")]
        sleeping_inv = [s for s in self.sleeping if not s.get("included_in_a5")]
        return {
            "cards": {
                "total_traffic_gb": self.answers.get("answers", {}).get("A2"),
                "clean_readings": self.answers.get("answers", {}).get("A1"),
                "unplanned_incidents": unplanned,
                "planned_incidents": planned,
                "mean_prb": self.answers.get("answers", {}).get("A4"),
                "sleeping_suspects": len(sleeping_high),
                "active_cells": active,
                "decommissioned_cells": decom,
                "total_cells": len(cells),
                "sites": len({c["site_id"] for c in cells.values()}),
                "missing_readings": self.quality.get("readiness", {}).get("missing_readings"),
                "raw_rows": self.quality.get("readiness", {}).get("raw_rows"),
                "duplicates_removed": self.quality.get("readiness", {}).get("duplicate_rows_removed"),
            },
            "traffic": {
                "total_gb": self.answers.get("answers", {}).get("A2"),
                "day1_gb": traffic.get("day1_traffic_gb"),
                "day2_gb": traffic.get("day2_traffic_gb"),
                "counter_resets": self.quality.get("readiness", {}).get("counter_resets"),
            },
            "readings": self.quality.get("readiness", {}),
            "incidents": {
                "total": len(self.incidents),
                "planned": planned,
                "unplanned": unplanned,
            },
            "sleeping": {
                "high_confidence": len(sleeping_high),
                "investigation": len(sleeping_inv),
                "a5": self.answers.get("answers", {}).get("A5"),
                "cells": [s["cell_id"] for s in sleeping_high],
            },
            "prb": {
                "mean": self.answers.get("answers", {}).get("A4"),
                "valid_readings": self.prb.get("valid_readings"),
                "missing_readings": self.prb.get("missing_readings"),
                "invalid_readings": self.prb.get("invalid_readings"),
            },
            "pipeline": self.run,
            "answers": self.answers.get("answers"),
            "change_request": self.change_request,
            "generated_at": self.generated_at,
            "categories": sorted(incidents),
        }


_store: NetworkStore | None = None
_store_lock = threading.RLock()
_store_listeners: list[Any] = []


def get_store() -> NetworkStore | None:
    return _store


def require_store() -> NetworkStore:
    if _store is None:
        raise RuntimeError("No processed network data is loaded. Run the pipeline or upload a CSV feed.")
    return _store


def publish_store(store: NetworkStore) -> None:
    global _store
    with _store_lock:
        _store = store


def clear_store() -> None:
    global _store
    with _store_lock:
        _store = None


def state_path() -> Path:
    from app.config import settings

    return settings.state_path


def save_store(store: NetworkStore, path: str | Path | None = None) -> str:
    target = Path(path) if path is not None else state_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=target.name, dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=4) as handle:
                pickle.dump(store, handle, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return str(target)


def load_store(path: str | Path | None = None) -> NetworkStore | None:
    target = Path(path) if path is not None else state_path()
    if not target.exists():
        return None
    with gzip.open(target, "rb") as handle:
        store = pickle.load(handle)
    if not isinstance(store, NetworkStore) or store.version != STATE_VERSION:
        return None
    return store


def load_store_into_memory(path: str | Path | None = None) -> NetworkStore | None:
    store = load_store(path)
    if store is not None:
        publish_store(store)
    return store


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
