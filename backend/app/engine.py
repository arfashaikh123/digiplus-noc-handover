"""Fast in-memory analytics engine.

The streaming reader and process-pool workers normalise CSV rows. This module
keeps the deduplicated network as compact per-cell arrays and runs traffic,
incident, sleeping-cell, PRB and data-quality analytics without a database.

R1: one reading per (cell_id, ts), highest ingest_seq wins.
R2: data is finalised only after the two-hour event-time watermark; late rows
    are recorded and corrected by replaying analytics from the final grids.
R3: per-cell counter differences in event-time order.
R4-R7: explicit detection/aggregation rules below.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import os
import tempfile
from array import array
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.config import Settings
from app.core.timeutils import format_utc, interval_index, parse_utc
from app.processing.models import ParsedReading
from app.processing.traffic import TrafficAccumulator, bytes_to_gb
from app.store import NetworkStore, new_float_array, new_int_array, new_uint_array

# Status codes used by the dashboard and incident detector.
MISSING = 0
AVAILABLE = 1
DOWN = 2
DECOMMISSIONED = 3

EXIT_MISSING = "no reading / unknown"
EXIT_AVAILABLE = "available"
EXIT_DOWN = "confirmed down (avail_sec == 0)"
EXIT_DECOMMISSIONED = "decommissioned (expected silence)"


def initialize_store(
    settings: Settings,
    cells: dict[str, dict[str, Any]],
    maintenance: list[dict[str, Any]],
    source_hashes: dict[str, str],
    source_files: dict[str, str],
) -> NetworkStore:
    n = int(settings.expected_intervals)
    start = parse_utc(settings.feed_start)
    assert start is not None
    timestamps = [
        (start + dt.timedelta(minutes=settings.interval_minutes * i)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for i in range(n)
    ]
    store = NetworkStore(
        handover_ref=settings.handover_ref,
        feed_start=settings.feed_start,
        interval_count=n,
        interval_minutes=settings.interval_minutes,
        day2_start=int(settings.raw["project"]["day2_start_interval"]),
        interval_timestamps=timestamps,
        cells=cells,
        maintenance=maintenance,
        source_hashes=source_hashes,
        source_files=source_files,
    )
    for cell_id, cell in cells.items():
        store.seq_grid[cell_id] = new_int_array(-1, n)
        store.count_grid[cell_id] = new_uint_array(0, n)
        store.counter_grid[cell_id] = new_int_array(0, n)
        store.avail_grid[cell_id] = new_float_array(0.0, n)
        store.prb_grid[cell_id] = new_float_array(float("nan"), n)
        store.prb_status_grid[cell_id] = bytearray(n)
        store.traffic_grid[cell_id] = new_float_array(0.0, n)
        store.status_grid[cell_id] = bytearray(n)
        # Expected silence after decommissioning is a distinct state.
        end = cell.get("decommissioned_at")
        if end:
            end_dt = parse_utc(end)
            assert end_dt is not None
            cut = int((end_dt - start).total_seconds() // (settings.interval_minutes * 60))
            for i in range(max(0, cut), n):
                store.status_grid[cell_id][i] = DECOMMISSIONED
    return store


def register_duplicate_counts(store: NetworkStore, records: list[ParsedReading]) -> int:
    """Count every observed row for exact R1 duplicate accounting."""
    out_of_range = 0
    for rec in records:
        idx = interval_index(rec.ts, store.feed_start, store.interval_minutes)
        if idx < 0 or idx >= store.interval_count:
            out_of_range += 1
            continue
        store.count_grid[rec.cell_id][idx] += 1
    return out_of_range


def apply_finalized_records(store: NetworkStore, records: list[ParsedReading]) -> None:
    """Write event-time-finalised rows, keeping the highest ingest_seq."""
    for rec in records:
        idx = interval_index(rec.ts, store.feed_start, store.interval_minutes)
        if idx < 0 or idx >= store.interval_count:
            continue
        if rec.ingest_seq <= store.seq_grid[rec.cell_id][idx]:
            continue
        store.seq_grid[rec.cell_id][idx] = rec.ingest_seq
        store.counter_grid[rec.cell_id][idx] = rec.dl_bytes_total
        store.avail_grid[rec.cell_id][idx] = rec.avail_sec
        if rec.prb_valid and rec.prb_norm is not None:
            store.prb_grid[rec.cell_id][idx] = rec.prb_norm
            store.prb_status_grid[rec.cell_id][idx] = 1
        elif rec.prb_status == "missing":
            store.prb_grid[rec.cell_id][idx] = float("nan")
            store.prb_status_grid[rec.cell_id][idx] = 2
        else:
            store.prb_grid[rec.cell_id][idx] = float("nan")
            store.prb_status_grid[rec.cell_id][idx] = 3


def _cell_expected_intervals(cell: dict[str, Any], settings: Settings) -> int:
    end = cell.get("decommissioned_at")
    if not end:
        return settings.expected_intervals
    start = parse_utc(settings.feed_start)
    end_dt = parse_utc(end)
    assert start is not None and end_dt is not None
    return max(0, int((end_dt - start).total_seconds() // (settings.interval_minutes * 60)))


def compute_network_analytics(store: NetworkStore, settings: Settings) -> None:
    """R3 traffic, cell totals, status timeline and PRB aggregates."""
    policy = settings.raw["traffic"]["first_reading_policy"]
    n = store.interval_count
    day2 = store.day2_start
    total_traffic = 0.0
    total_resets = 0
    post_decom = 0
    total_prb_sum = 0.0
    total_prb_count = 0
    total_missing_prb = 0
    total_invalid_prb = 0

    timeline_traffic = [0.0] * n
    timeline_prb_sum = [0.0] * n
    timeline_prb_count = [0] * n

    for cell_id, cell in store.cells.items():
        accumulator = TrafficAccumulator(policy)
        expected = _cell_expected_intervals(cell, settings)
        info = {
            "cell_id": cell_id,
            "site_id": cell["site_id"],
            "cluster": cell["cluster"],
            "vendor": cell["vendor"],
            "band_mhz": cell["band_mhz"],
            "status": cell["status"],
            "decommissioned_at": cell.get("decommissioned_at"),
            "readings": 0,
            "expected_readings": expected,
            "missing_readings": 0,
            "traffic_bytes": 0.0,
            "day1_traffic_bytes": 0.0,
            "day2_traffic_bytes": 0.0,
            "counter_resets": 0,
            "down_intervals": 0,
            "post_decommission_rows": 0,
            "prb_sum": 0.0,
            "prb_count": 0,
            "missing_prb": 0,
            "invalid_prb": 0,
            "first_ts": None,
            "last_ts": None,
            "mean_prb": None,
        }
        seq = store.seq_grid[cell_id]
        counts = store.count_grid[cell_id]
        counters = store.counter_grid[cell_id]
        avail = store.avail_grid[cell_id]
        prb = store.prb_grid[cell_id]
        prb_status = store.prb_status_grid[cell_id]
        status = store.status_grid[cell_id]
        traffic_out = store.traffic_grid[cell_id]
        before_decom = 0
        for idx in range(n):
            present = counts[idx] > 0
            is_decom = status[idx] == DECOMMISSIONED
            if present:
                point = accumulator.update(counters[idx])
                traffic_out[idx] = point.traffic_bytes
                info["readings"] += 1
                info["traffic_bytes"] += point.traffic_bytes
                if idx < day2:
                    info["day1_traffic_bytes"] += point.traffic_bytes
                else:
                    info["day2_traffic_bytes"] += point.traffic_bytes
                info["counter_resets"] += int(point.counter_reset)
                info["first_ts"] = info["first_ts"] or store.interval_timestamps[idx]
                info["last_ts"] = store.interval_timestamps[idx]
                total_traffic += point.traffic_bytes
                total_resets += int(point.counter_reset)
                timeline_traffic[idx] += point.traffic_bytes
                if is_decom:
                    info["post_decommission_rows"] += 1
                    post_decom += 1
                else:
                    before_decom += 1
                    if float(avail[idx]) == 0.0:
                        status[idx] = DOWN
                        info["down_intervals"] += 1
                    else:
                        status[idx] = AVAILABLE
                pstat = prb_status[idx]
                if pstat == 1:
                    value = float(prb[idx])
                    info["prb_sum"] += value
                    info["prb_count"] += 1
                    timeline_prb_sum[idx] += value
                    timeline_prb_count[idx] += 1
                    total_prb_sum += value
                    total_prb_count += 1
                elif pstat == 2:
                    info["missing_prb"] += 1
                    total_missing_prb += 1
                elif pstat == 3:
                    info["invalid_prb"] += 1
                    total_invalid_prb += 1
            elif not is_decom:
                status[idx] = MISSING
        info["missing_readings"] = max(0, expected - before_decom)
        if info["prb_count"]:
            info["mean_prb"] = round(info["prb_sum"] / info["prb_count"], 6)
        store.cell_totals[cell_id] = info

    # Network timeline and status counts.
    store.timeline = []
    for idx in range(n):
        available = down = decom = missing = 0
        for cell_id in store.cells:
            code = store.status_grid[cell_id][idx]
            if code == AVAILABLE:
                available += 1
            elif code == DOWN:
                down += 1
            elif code == DECOMMISSIONED:
                decom += 1
            else:
                missing += 1
        store.timeline.append(
            {
                "interval_index": idx,
                "ts": store.interval_timestamps[idx],
                "traffic_bytes": timeline_traffic[idx],
                "traffic_gb": round(bytes_to_gb(timeline_traffic[idx]), 6),
                "prb_sum": timeline_prb_sum[idx],
                "prb_count": timeline_prb_count[idx],
                "avg_prb": round(timeline_prb_sum[idx] / timeline_prb_count[idx], 6)
                if timeline_prb_count[idx] else None,
                "available_cells": available,
                "down_cells": down,
                "missing_readings": missing,
                "decommissioned_cells": decom,
                "unknown_cells": missing,
                "planned_incidents": 0,
                "unplanned_incidents": 0,
            }
        )

    store.prb = {
        "mean_prb": round(total_prb_sum / total_prb_count, 6) if total_prb_count else None,
        "mean_prb_2dp": round(total_prb_sum / total_prb_count, 2) if total_prb_count else None,
        "valid_readings": total_prb_count,
        "missing_readings": total_missing_prb,
        "invalid_readings": total_invalid_prb,
        "by_vendor": _group_prb(store, "vendor"),
        "by_cluster": _group_prb(store, "cluster"),
    }
    store.run["total_traffic_bytes"] = total_traffic
    store.run["total_traffic_gb"] = round(bytes_to_gb(total_traffic), 6)
    store.run["day1_traffic_gb"] = round(
        bytes_to_gb(sum(info["day1_traffic_bytes"] for info in store.cell_totals.values())), 6
    )
    store.run["day2_traffic_gb"] = round(
        bytes_to_gb(sum(info["day2_traffic_bytes"] for info in store.cell_totals.values())), 6
    )
    store.run["counter_resets"] = total_resets
    store.run["post_decommission_rows"] = post_decom


def _group_prb(store: NetworkStore, group_col: str) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, float]] = defaultdict(lambda: {"sum": 0.0, "count": 0, "traffic": 0.0, "cells": 0})
    for info in store.cell_totals.values():
        key = str(info[group_col])
        groups[key]["sum"] += info["prb_sum"]
        groups[key]["count"] += info["prb_count"]
        groups[key]["traffic"] += info["traffic_bytes"]
        groups[key]["cells"] += 1
    return [
        {
            "name": name,
            "mean_prb": round(data["sum"] / data["count"], 6) if data["count"] else None,
            "prb_count": data["count"],
            "traffic_gb": round(bytes_to_gb(data["traffic"]), 6),
            "cells": data["cells"],
        }
        for name, data in sorted(groups.items())
    ]


# ---------------------------------------------------------------------------
# R4/R5/R6 incidents
# ---------------------------------------------------------------------------

def build_cell_down_runs(
    down_rows: list[tuple[str, str, str]],
    interval_minutes: int = 5,
    min_intervals: int = 2,
) -> list[dict[str, Any]]:
    runs: list[dict[str, Any]] = []
    current_cell = current_site = None
    start = last = None
    count = 0

    def finish() -> None:
        nonlocal start, last, count
        if current_cell is None or start is None or last is None:
            return
        end = last + dt.timedelta(minutes=interval_minutes)
        runs.append(
            {
                "cell_id": current_cell,
                "site_id": current_site,
                "start": start,
                "end": end,
                "interval_count": count,
                "qualified": count >= min_intervals,
            }
        )
        start = last = None
        count = 0

    for cell_id, site_id, ts_text in down_rows:
        ts = parse_utc(ts_text)
        assert ts is not None
        if cell_id != current_cell:
            finish()
            current_cell, current_site = cell_id, site_id
            start = last = ts
            count = 1
            continue
        assert last is not None
        if ts - last == dt.timedelta(minutes=interval_minutes):
            last = ts
            count += 1
        else:
            finish()
            start = last = ts
            count = 1
    finish()
    return runs


def merge_site_intervals(runs: list[dict[str, Any]], *, merge_touching: bool = False) -> list[dict[str, Any]]:
    by_site: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for run in runs:
        if run["qualified"]:
            by_site[run["site_id"]].append(run)
    merged: list[dict[str, Any]] = []
    for site_id, site_runs in by_site.items():
        site_runs.sort(key=lambda r: (r["start"], r["end"], r["cell_id"]))
        current = None
        for run in site_runs:
            if current is None:
                current = {
                    "site_id": site_id,
                    "start": run["start"],
                    "end": run["end"],
                    "cell_ids": {run["cell_id"]},
                    "cell_interval_count": run["interval_count"],
                }
                continue
            if run["start"] < current["end"] or (merge_touching and run["start"] == current["end"]):
                current["end"] = max(current["end"], run["end"])
                current["cell_ids"].add(run["cell_id"])
                current["cell_interval_count"] += run["interval_count"]
            else:
                merged.append(current)
                current = {
                    "site_id": site_id,
                    "start": run["start"],
                    "end": run["end"],
                    "cell_ids": {run["cell_id"]},
                    "cell_interval_count": run["interval_count"],
                }
        if current is not None:
            merged.append(current)
    merged.sort(key=lambda item: (item["start"], item["site_id"]))
    return merged


def classify_incident(start: dt.datetime, end: dt.datetime, windows: list[dict[str, Any]]) -> tuple[str, dict[str, Any] | None, str]:
    for window in windows:
        if start >= window["start"] and end <= window["end"]:
            return (
                "planned",
                window,
                f"Complete incident [{format_utc(start)}, {format_utc(end)}) is inside approved "
                f"maintenance {window['ticket']} [{window['start_utc']}, {window['end_utc']}).",
            )
    partial = [w for w in windows if start < w["end"] and end > w["start"]]
    if partial:
        return (
            "unplanned",
            None,
            f"Incident only partially overlaps maintenance ({', '.join(w['ticket'] for w in partial)}); "
            "R6 requires complete containment for planned status.",
        )
    return "unplanned", None, "No approved maintenance window fully contains the incident."


def detect_incidents(store: NetworkStore, settings: Settings) -> dict[str, Any]:
    min_intervals = max(1, int(settings.raw.get("analytics", {}).get("min_consecutive_down_intervals", 2)))
    by_site: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for window in store.maintenance:
        by_site[window["site_id"]].append(
            {
                **window,
                "start": parse_utc(window["start_utc"]),
                "end": parse_utc(window["end_utc"]),
            }
        )
    for windows in by_site.values():
        windows.sort(key=lambda w: (w["start"], w["ticket"]))

    down_rows = []
    for cell_id, cell in store.cells.items():
        status = store.status_grid[cell_id]
        for idx in range(store.interval_count):
            if status[idx] == DOWN:
                down_rows.append((cell_id, cell["site_id"], store.interval_timestamps[idx]))
    cell_runs = build_cell_down_runs(down_rows, settings.interval_minutes, min_intervals)
    qualified = [run for run in cell_runs if run["qualified"]]
    merge_touching = bool(settings.raw.get("analytics", {}).get("site_merge_touching_intervals", False))
    site_incidents = merge_site_intervals(qualified, merge_touching=merge_touching)

    store.outages = []
    for idx, run in enumerate(cell_runs, start=1):
        store.outages.append(
            {
                "outage_id": f"CO-{idx:05d}",
                "cell_id": run["cell_id"],
                "site_id": run["site_id"],
                "start_utc": format_utc(run["start"]),
                "end_utc": format_utc(run["end"]),
                "duration_minutes": int((run["end"] - run["start"]).total_seconds() // 60),
                "interval_count": run["interval_count"],
                "qualified": run["qualified"],
                "excluded_reason": None if run["qualified"] else "below_min_consecutive_down_intervals",
                "affected_cell_ids": [run["cell_id"]],
            }
        )

    store.incidents = []
    planned = unplanned = partial = 0
    for idx, incident in enumerate(site_incidents, start=1):
        windows = by_site.get(incident["site_id"], [])
        classification, window, explanation = classify_incident(incident["start"], incident["end"], windows)
        if classification == "planned":
            planned += 1
        else:
            unplanned += 1
            if "partially overlaps" in explanation:
                partial += 1
        affected = sorted(incident["cell_ids"])
        site_cells = [store.cells[c] for c in affected if c in store.cells]
        vendors = sorted({c["vendor"] for c in site_cells})
        store.incidents.append(
            {
                "incident_id": f"INC-{idx:04d}",
                "site_id": incident["site_id"],
                "cluster": site_cells[0]["cluster"] if site_cells else "",
                "vendor": ", ".join(vendors),
                "affected_cell_ids": affected,
                "start_utc": format_utc(incident["start"]),
                "end_utc": format_utc(incident["end"]),
                "duration_minutes": int((incident["end"] - incident["start"]).total_seconds() // 60),
                "classification": classification,
                "maintenance_ticket": window["ticket"] if window else None,
                "maintenance_activity": window["activity"] if window else None,
                "explanation": explanation,
                "cell_interval_count": incident["cell_interval_count"],
            }
        )
        start_idx = interval_index(incident["start"], store.feed_start, settings.interval_minutes)
        end_idx = interval_index(incident["end"], store.feed_start, settings.interval_minutes)
        column = "planned_incidents" if classification == "planned" else "unplanned_incidents"
        for i in range(max(0, start_idx), min(store.interval_count, end_idx)):
            store.timeline[i][column] += 1

    result = {
        "cell_down_intervals": sum(run["interval_count"] for run in cell_runs),
        "cell_down_runs": len(cell_runs),
        "qualifying_cell_incidents": len(qualified),
        "single_interval_runs_excluded": len(cell_runs) - len(qualified),
        "site_incidents": len(site_incidents),
        "planned_incidents": planned,
        "unplanned_incidents": unplanned,
        "partial_overlap_incidents": partial,
        "merge_touching_intervals": merge_touching,
        "min_consecutive_down_intervals": min_intervals,
    }
    store.run["incidents"] = result
    return result


# ---------------------------------------------------------------------------
# Sleeping cells
# ---------------------------------------------------------------------------

def _confidence(duration_minutes: int, reduction_pct: float, baseline_bytes: float, availability_pct: float) -> float:
    return round(
        35.0 * min(1.0, duration_minutes / 60.0)
        + 25.0 * min(1.0, max(0.0, reduction_pct) / 100.0)
        + 20.0 * min(1.0, math.log10(max(1.0, baseline_bytes)) / 10.0)
        + 20.0 * min(1.0, max(0.0, availability_pct) / 100.0),
        2,
    )


def _run_candidate(
    cell: dict[str, Any],
    indices: list[int],
    traffic: array,
    avail: array,
    store: NetworkStore,
    settings: Settings,
    cfg: dict[str, Any],
) -> dict[str, Any]:
    day1_start = 0
    day2_start = store.day2_start
    baseline_values = [float(traffic[day1_start + i]) for i in indices]
    actual_values = [float(traffic[day2_start + i]) for i in indices]
    availability_values = [min(300.0, float(avail[day2_start + i])) for i in indices]
    baseline = sum(baseline_values)
    actual = sum(actual_values)
    reduction = 100.0 * (1.0 - actual / baseline) if baseline > 0 else 0.0
    availability = 100.0 * sum(availability_values) / (300.0 * len(indices))
    duration = len(indices) * store.interval_minutes
    start_ts = store.interval_timestamps[day2_start + indices[0]]
    end_idx = day2_start + indices[-1] + 1
    end_ts = (
        store.interval_timestamps[end_idx]
        if end_idx < store.interval_count
        else (
            parse_utc(store.interval_timestamps[-1]) + dt.timedelta(minutes=store.interval_minutes)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    score = _confidence(duration, reduction, baseline, availability)
    baseline_avg = baseline / len(indices)
    actual_avg = actual / len(indices)
    explanation = (
        f"Day-1 time-matched baseline carried {baseline / 1e9:.3f} GB across {len(indices)} "
        f"normally busy intervals ({baseline_avg / 1e6:.2f} MB/5min avg); Day 2 carried "
        f"{actual / 1e9:.3f} GB ({actual_avg / 1e6:.2f} MB/5min), a {reduction:.1f}% "
        f"reduction, while availability averaged {availability:.1f}%."
    )
    return {
        "cell_id": cell["cell_id"],
        "site_id": cell["site_id"],
        "cluster": cell["cluster"],
        "vendor": cell["vendor"],
        "baseline_bytes": baseline,
        "actual_bytes": actual,
        "baseline_avg_bytes": baseline_avg,
        "actual_avg_bytes": actual_avg,
        "reduction_pct": round(reduction, 2),
        "availability_pct": round(availability, 2),
        "anomaly_start_utc": start_ts,
        "anomaly_end_utc": end_ts,
        "duration_minutes": duration,
        "busy_intervals": sum(
            1 for v in baseline_values
            if v >= float(cfg["min_baseline_bytes_per_interval"])
        ),
        "matched_intervals": len(indices),
        "confidence_score": score,
        "explanation": explanation,
    }


def detect_sleeping_cells(store: NetworkStore, settings: Settings) -> dict[str, Any]:
    cfg = settings.sleep_config
    half = store.day2_start
    interval = store.interval_minutes
    min_baseline = float(cfg["min_baseline_bytes_per_interval"])
    ratio = float(cfg["max_actual_to_baseline_ratio"])
    abs_cap = float(cfg["max_actual_bytes_per_interval"])
    min_minutes = int(cfg["min_sustained_minutes"])
    min_avail = float(cfg["min_availability_pct"])
    min_window_baseline = float(cfg["min_window_baseline_bytes"])
    min_reduction = float(cfg["min_traffic_reduction_pct"])
    high_conf = float(cfg["high_confidence_threshold"])
    inv_min_minutes = int(cfg["investigation_min_duration_minutes"])
    inv_ratio = float(cfg["investigation_max_actual_to_baseline_ratio"])
    inv_limit = int(cfg.get("investigation_max_candidates", 100))
    guard = max(0, int(cfg.get("edge_guard_minutes", 5)) // interval)

    high: list[dict[str, Any]] = []
    investigation: list[dict[str, Any]] = []
    excluded_decom = 0

    for cell_id, cell in store.cells.items():
        if cell.get("status") != "active" or cell.get("decommissioned_at"):
            excluded_decom += 1
            continue
        counts = store.count_grid[cell_id]
        avail = store.avail_grid[cell_id]
        traffic = store.traffic_grid[cell_id]
        runs: list[list[int]] = []
        current: list[int] = []
        for i in range(half - guard):
            day1_idx = i
            day2_idx = half + i
            if counts[day1_idx] == 0 or counts[day2_idx] == 0:
                ok = False
            else:
                b = float(traffic[day1_idx])
                a = float(traffic[day2_idx])
                available = float(avail[day2_idx])
                ok = (
                    available > 0
                    and b >= min_baseline
                    and a <= abs_cap
                    and a <= b * ratio
                )
            if ok:
                current.append(i)
            else:
                if current:
                    runs.append(current)
                    current = []
        if current:
            runs.append(current)

        best_high = None
        best_inv = None
        for indices in runs:
            minutes = len(indices) * interval
            candidate = _run_candidate(cell, indices, traffic, avail, store, settings, cfg)
            strong = (
                minutes >= min_minutes
                and candidate["baseline_bytes"] >= min_window_baseline
                and candidate["reduction_pct"] >= min_reduction
                and candidate["availability_pct"] >= min_avail
                and candidate["confidence_score"] >= high_conf
            )
            relaxed = (
                minutes >= inv_min_minutes
                and candidate["reduction_pct"] >= 80.0
                and candidate["availability_pct"] >= 95.0
                and candidate["actual_bytes"] <= candidate["baseline_bytes"] * inv_ratio
            )
            if strong and (
                best_high is None
                or (candidate["duration_minutes"], candidate["confidence_score"])
                > (best_high["duration_minutes"], best_high["confidence_score"])
            ):
                best_high = candidate
            if relaxed and (
                best_inv is None
                or (candidate["duration_minutes"], candidate["reduction_pct"])
                > (best_inv["duration_minutes"], best_inv["reduction_pct"])
            ):
                best_inv = candidate

        if best_high is not None:
            best_high["confidence_label"] = "high"
            best_high["included_in_a5"] = True
            high.append(best_high)
        elif best_inv is not None and len(investigation) < inv_limit:
            best_inv["confidence_label"] = "investigation"
            best_inv["included_in_a5"] = False
            investigation.append(best_inv)

    all_candidates = high + investigation
    all_candidates.sort(key=lambda c: (c["anomaly_start_utc"], c["cell_id"]))
    for idx, candidate in enumerate(all_candidates, start=1):
        candidate["candidate_id"] = f"SLP-{idx:03d}"
        candidate["evidence"] = {
            "baseline_bytes": candidate["baseline_bytes"],
            "actual_bytes": candidate["actual_bytes"],
            "baseline_avg_bytes": candidate["baseline_avg_bytes"],
            "actual_avg_bytes": candidate["actual_avg_bytes"],
            "matched_intervals": candidate["matched_intervals"],
            "busy_intervals": candidate["busy_intervals"],
            "confidence_score": candidate["confidence_score"],
            "confidence_label": candidate["confidence_label"],
            "thresholds": {
                "min_baseline_bytes_per_interval": min_baseline,
                "max_actual_to_baseline_ratio": ratio,
                "min_sustained_minutes": min_minutes,
                "min_availability_pct": min_avail,
                "high_confidence_threshold": high_conf,
            },
        }
    store.sleeping = all_candidates
    result = {
        "high_confidence_count": len(high),
        "investigation_count": len(investigation),
        "a5": ",".join(sorted(c["cell_id"] for c in high)),
        "high_confidence_cells": sorted(c["cell_id"] for c in high),
        "investigation_cells": sorted(c["cell_id"] for c in investigation),
        "excluded_decommissioned_cells": excluded_decom,
    }
    store.run["sleeping"] = result
    return result


# ---------------------------------------------------------------------------
# Quality and answers
# ---------------------------------------------------------------------------

def compute_quality(store: NetworkStore, settings: Settings, run_metrics: dict[str, Any]) -> dict[str, Any]:
    clean = sum(
        1 for cell_id in store.cells for value in store.count_grid[cell_id] if value > 0
    )
    duplicate_groups = 0
    duplicates_removed = 0
    duplicate_by_cell = []
    for cell_id, counts in store.count_grid.items():
        groups = sum(1 for value in counts if value > 1)
        extra = sum(value - 1 for value in counts if value > 1)
        duplicate_groups += groups
        duplicates_removed += extra
        if extra:
            duplicate_by_cell.append(
                {"cell_id": cell_id, "duplicate_groups": groups, "extra_rows": extra}
            )
    duplicate_by_cell.sort(key=lambda item: (-item["extra_rows"], item["cell_id"]))

    missing_total = 0
    expected_total = 0
    readings_before_decom = 0
    post_decom = 0
    missing_by_cell = []
    for cell_id, cell in store.cells.items():
        expected = store.cell_totals[cell_id]["expected_readings"]
        expected_total += expected
        counts = store.count_grid[cell_id]
        before = 0
        after = 0
        for idx, count in enumerate(counts):
            if count == 0:
                continue
            if store.status_grid[cell_id][idx] == DECOMMISSIONED:
                after += 1
            else:
                before += 1
        readings_before_decom += before
        post_decom += after
        missing = max(0, expected - before)
        missing_total += missing
        if missing:
            missing_by_cell.append(
                {
                    "cell_id": cell_id,
                    "site_id": cell["site_id"],
                    "vendor": cell["vendor"],
                    "missing": missing,
                    "expected": expected,
                    "readings": before,
                }
            )
    missing_by_cell.sort(key=lambda item: (-item["missing"], item["cell_id"]))

    status_counts = defaultdict(int)
    interval_totals = {
        "available_cell_intervals": 0,
        "down_cell_intervals": 0,
        "missing_cell_intervals": 0,
        "decommissioned_cell_intervals": 0,
    }
    for point in store.timeline:
        interval_totals["available_cell_intervals"] += point["available_cells"]
        interval_totals["down_cell_intervals"] += point["down_cells"]
        interval_totals["missing_cell_intervals"] += point["missing_readings"]
        interval_totals["decommissioned_cell_intervals"] += point["decommissioned_cells"]
    for cell in store.cells.values():
        status_counts[cell["status"]] += 1

    incidents = store.run.get("incidents", {})
    readiness = {
        "raw_rows": run_metrics.get("raw_rows", 0),
        "clean_readings": clean,
        "expected_readings": expected_total,
        "missing_readings": missing_total,
        "duplicate_groups": duplicate_groups,
        "duplicate_rows_removed": duplicates_removed,
        "late_rows_beyond_watermark": run_metrics.get("late_rows", 0),
        "malformed_rows": run_metrics.get("malformed_rows", 0),
        "out_of_range_rows": run_metrics.get("out_of_range_rows", 0),
        "post_decommission_rows": post_decom,
        "empty_prb_values": store.prb.get("missing_readings", 0),
        "invalid_prb_values": store.prb.get("invalid_readings", 0),
        "counter_resets": store.run.get("counter_resets", 0),
        "decommissioned_cells": status_counts.get("decommissioned", 0),
        "active_cells": status_counts.get("active", 0),
        "cell_down_intervals": incidents.get("cell_down_intervals", 0),
        "single_interval_down_runs_excluded": incidents.get("single_interval_runs_excluded", 0),
        "sleeping_high_confidence": store.run.get("sleeping", {}).get("high_confidence_count", 0),
        "sleeping_investigation": store.run.get("sleeping", {}).get("investigation_count", 0),
    }
    quality = {
        "handover_ref": store.handover_ref,
        "readiness": readiness,
        "missing_readings_by_cell": missing_by_cell[:50],
        "duplicate_groups_by_cell": duplicate_by_cell[:20],
        "interval_totals": interval_totals,
        "explanations": {
            "duplicates": "One reading per (cell_id, ts). Highest ingest_seq wins.",
            "late_rows": "Rows older than max_event_ts - 2h are recorded as exceptions; analytics are replayed from final grids.",
            "missing": "A missing row is unknown, never converted to avail_sec=0.",
            "prb": "CHARLIE normalised x100; empty/invalid PRB excluded from the mean, readings retained.",
            "decommissioned": "Expected silence after decommissioned_at is excluded from outages and sleeping detection.",
            "single_down_intervals": "One isolated down interval is displayed but is not an R5 incident.",
        },
        "cells": {
            "total": len(store.cells),
            "active": status_counts.get("active", 0),
            "decommissioned": status_counts.get("decommissioned", 0),
            "sites": len({c["site_id"] for c in store.cells.values()}),
            "clusters": len({c["cluster"] for c in store.cells.values()}),
            "vendors": len({c["vendor"] for c in store.cells.values()}),
        },
    }
    store.quality = quality
    return quality


def build_answers(store: NetworkStore) -> dict[str, Any]:
    change = store.change_request or {"status": "pending"}
    baseline_bytes = sum(info["traffic_bytes"] for info in store.cell_totals.values())
    unplanned = [i for i in store.incidents if i["classification"] == "unplanned"]
    planned = [i for i in store.incidents if i["classification"] == "planned"]
    a1 = store.quality.get("readiness", {}).get("clean_readings")
    if a1 is None:
        a1 = sum(1 for cell_id in store.cells for value in store.count_grid[cell_id] if value > 0)
    a2 = round(bytes_to_gb(baseline_bytes), 2)
    a3 = len(unplanned)
    a4 = store.prb.get("mean_prb_2dp")
    a5 = ",".join(sorted(c["cell_id"] for c in store.sleeping if c.get("included_in_a5")))
    a6 = round(float(change["post_a2"]), 2) if change.get("status") == "applied" and change.get("post_a2") is not None else None
    a7 = int(change["post_a3"]) if change.get("status") == "applied" and change.get("post_a3") is not None else None
    answers = {"A1": int(a1), "A2": a2, "A3": a3, "A4": a4, "A5": a5, "A6": a6, "A7": a7}
    store.answers = {
        "handover_ref": store.handover_ref,
        "answers": answers,
        "change_request_status": "applied" if a6 is not None else "pending",
        "baseline": {key: answers[key] for key in ("A1", "A2", "A3", "A4", "A5")},
        "post_change": {
            "A6": a6,
            "A7": a7,
            "request_id": change.get("request_id") if change.get("status") == "applied" else None,
        },
        "diagnostics": {
            "total_traffic_bytes": baseline_bytes,
            "day1_traffic_gb": round(
                bytes_to_gb(sum(info["day1_traffic_bytes"] for info in store.cell_totals.values())), 6
            ),
            "day2_traffic_gb": round(
                bytes_to_gb(sum(info["day2_traffic_bytes"] for info in store.cell_totals.values())), 6
            ),
            "mean_prb_unrounded": store.prb.get("mean_prb"),
            "valid_prb_readings": store.prb.get("valid_readings"),
            "duplicate_groups": store.quality.get("readiness", {}).get("duplicate_groups"),
            "duplicates_removed": store.quality.get("readiness", {}).get("duplicate_rows_removed"),
            "missing_readings": store.quality.get("readiness", {}).get("missing_readings"),
            "late_rows": store.quality.get("readiness", {}).get("late_rows_beyond_watermark"),
            "planned_incidents": len(planned),
            "unplanned_incidents": len(unplanned),
            "sleeping_high_confidence": sorted(c["cell_id"] for c in store.sleeping if c.get("included_in_a5")),
            "sleeping_investigation": sorted(c["cell_id"] for c in store.sleeping if not c.get("included_in_a5")),
            "first_reading_policy": store.run.get("first_reading_policy", "zero"),
        },
        "generated_at": store.generated_at,
    }
    return store.answers


def recompute_analytics(store: NetworkStore, settings: Settings) -> None:
    """Replay all analytics from the final grids (used after late corrections)."""
    store.cell_totals = {}
    store.timeline = []
    store.outages = []
    store.incidents = []
    store.sleeping = []
    compute_network_analytics(store, settings)
    detect_incidents(store, settings)
    detect_sleeping_cells(store, settings)
    compute_quality(store, settings, store.run)
    if store.change_request.get("status") == "applied" and store.change_request.get("request"):
        from app.analytics.change_request import apply_change_request

        apply_change_request(store, settings, store.change_request["request"])
    build_answers(store)


# ---------------------------------------------------------------------------
# Output artefacts
# ---------------------------------------------------------------------------

def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name, dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def write_outputs(store: NetworkStore, settings: Settings) -> dict[str, str]:
    import hashlib

    out = settings.output_dir
    out.mkdir(parents=True, exist_ok=True)
    _atomic_write(out / "answers.json", json.dumps(store.answers, indent=2) + "\n")
    _atomic_write(out / "data_quality.json", json.dumps(store.quality, indent=2) + "\n")

    incident_path = out / "incidents.csv"
    with incident_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "incident_id", "site_id", "cluster", "vendor", "affected_cell_ids",
            "start_utc", "end_utc", "duration_minutes", "classification",
            "maintenance_ticket", "maintenance_activity", "cell_interval_count", "explanation",
        ])
        for row in store.incidents:
            writer.writerow([
                row["incident_id"], row["site_id"], row["cluster"], row["vendor"],
                json.dumps(row["affected_cell_ids"]), row["start_utc"], row["end_utc"],
                row["duration_minutes"], row["classification"],
                row["maintenance_ticket"] or "", row["maintenance_activity"] or "",
                row["cell_interval_count"], row["explanation"],
            ])

    sleeping_path = out / "sleeping_cells.csv"
    with sleeping_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "candidate_id", "cell_id", "site_id", "cluster", "vendor",
            "baseline_bytes", "baseline_gb", "actual_bytes", "actual_gb",
            "reduction_pct", "availability_pct", "anomaly_start_utc",
            "anomaly_end_utc", "duration_minutes", "busy_intervals",
            "confidence_score", "confidence_label", "included_in_a5", "explanation",
        ])
        for row in sorted(store.sleeping, key=lambda item: -item["confidence_score"]):
            writer.writerow([
                row["candidate_id"], row["cell_id"], row["site_id"], row["cluster"], row["vendor"],
                row["baseline_bytes"], round(row["baseline_bytes"] / 1e9, 6),
                row["actual_bytes"], round(row["actual_bytes"] / 1e9, 6),
                row["reduction_pct"], row["availability_pct"], row["anomaly_start_utc"],
                row["anomaly_end_utc"], row["duration_minutes"], row["busy_intervals"],
                row["confidence_score"], row["confidence_label"], int(row["included_in_a5"]),
                row["explanation"],
            ])

    with (out / "cell_totals.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "cell_id", "site_id", "cluster", "vendor", "status", "band_mhz", "readings",
            "traffic_bytes", "traffic_gb", "day1_gb", "day2_gb", "counter_resets",
            "down_intervals", "mean_prb",
        ])
        for row in store.cell_totals.values():
            writer.writerow([
                row["cell_id"], row["site_id"], row["cluster"], row["vendor"], row["status"],
                row["band_mhz"], row["readings"], row["traffic_bytes"],
                round(row["traffic_bytes"] / 1e9, 6),
                round(row["day1_traffic_bytes"] / 1e9, 6),
                round(row["day2_traffic_bytes"] / 1e9, 6),
                row["counter_resets"], row["down_intervals"], row["mean_prb"] or "",
            ])

    with (out / "network_timeline.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "interval_index", "ts", "traffic_gb", "avg_prb", "available_cells",
            "down_cells", "missing_readings", "decommissioned_cells",
            "planned_incidents", "unplanned_incidents",
        ])
        for row in store.timeline:
            writer.writerow([
                row["interval_index"], row["ts"], row["traffic_gb"], row["avg_prb"] or "",
                row["available_cells"], row["down_cells"], row["missing_readings"],
                row["decommissioned_cells"], row["planned_incidents"], row["unplanned_incidents"],
            ])

    outputs = {
        "answers": str(out / "answers.json"),
        "incidents": str(incident_path),
        "sleeping_cells": str(sleeping_path),
        "data_quality": str(out / "data_quality.json"),
        "cell_totals": str(out / "cell_totals.csv"),
        "network_timeline": str(out / "network_timeline.csv"),
        "state": str(settings.state_path),
    }

    if store.change_request.get("status") == "applied":
        change_payload = {
            "handover_ref": store.handover_ref,
            "generated_at": store.generated_at,
            **store.change_request,
        }
        change_path = out / "change_request.json"
        _atomic_write(change_path, json.dumps(change_payload, indent=2) + "\n")
        outputs["change_request"] = str(change_path)

        artefact_names = [
            "answers.json",
            "incidents.csv",
            "sleeping_cells.csv",
            "data_quality.json",
            "cell_totals.csv",
            "network_timeline.csv",
            "change_request.json",
        ]
        artefacts: dict[str, dict[str, Any]] = {}
        for name in artefact_names:
            path = out / name
            if not path.exists():
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            artefacts[name] = {"sha256": digest, "bytes": path.stat().st_size}
        receipt = {
            "handover_ref": store.handover_ref,
            "receipt_kind": "computed_handover_receipt",
            "receipt_note": (
                "Self-checksummed handover receipt generated from the applied change "
                "request. It is not the assessment platform receipt; paste that code "
                "into line 1 of README.md when the platform provides it."
            ),
            "request_id": store.change_request.get("request_id"),
            "generated_at": store.generated_at,
            "answers": store.answers.get("answers"),
            "artefacts": artefacts,
            "assessment_receipt": None,
        }
        canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":"))
        receipt["self_checksum"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        receipt_path = out / "receipt.json"
        _atomic_write(receipt_path, json.dumps(receipt, indent=2) + "\n")
        outputs["receipt"] = str(receipt_path)

    return outputs
