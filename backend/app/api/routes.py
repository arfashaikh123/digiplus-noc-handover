"""REST API for the Network Operations Centre dashboard."""
from __future__ import annotations

import csv
import json
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Body, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field

from app.analytics.change_request import ChangeRequest, apply_change_request, change_request_view
from app.config import settings
from app.core.responses import envelope
from app.core.timeutils import format_utc, interval_index, parse_utc
from app.pipeline.workers import REQUIRED_COLUMNS
from app.services.pipeline_service import manager, recompute_current, run_pipeline
from app.store import NetworkStore, get_store, require_store, save_store, utc_now

router = APIRouter(prefix="/api")
STATUS_LABELS = {
    0: "unknown",
    1: "available",
    2: "down",
    3: "decommissioned",
}
STATUS_EXPLANATIONS = {
    0: "No reading for this cell/interval (unknown, not an outage).",
    1: "Cell reported avail_sec > 0.",
    2: "Cell reported avail_sec == 0.",
    3: "Expected silence after decommissioned_at.",
}
_change_lock = threading.Lock()
APP_STARTED_AT = datetime.now(timezone.utc)


class PipelineRunRequest(BaseModel):
    workers: int | None = Field(default=None, ge=1, le=32)
    batch_size: int | None = Field(default=None, ge=500, le=50000)


def _store() -> NetworkStore:
    store = get_store()
    if store is None:
        raise HTTPException(
            status_code=503,
            detail="No processed network data loaded. Run the pipeline or upload a CSV feed.",
        )
    return store


def _range(
    store: NetworkStore,
    start_index: int | None,
    end_index: int | None,
    day: int | None,
    start: str | None = None,
    end: str | None = None,
) -> tuple[int, int]:
    lo, hi = 0, store.interval_count
    if day == 1:
        lo, hi = 0, store.day2_start
    elif day == 2:
        lo, hi = store.day2_start, store.interval_count
    if start_index is not None:
        lo = max(lo, start_index)
    if end_index is not None:
        hi = min(hi, end_index)
    if start:
        lo = max(lo, interval_index(format_utc(start), store.feed_start, store.interval_minutes))
    if end:
        hi = min(hi, interval_index(format_utc(end), store.feed_start, store.interval_minutes))
    if lo < 0 or hi > store.interval_count or lo >= hi:
        raise HTTPException(status_code=400, detail="Invalid interval/date range")
    return lo, hi


def _cell_item(store: NetworkStore, cell_id: str) -> dict[str, Any]:
    info = store.cell_totals[cell_id]
    cell = store.cells[cell_id]
    included = next(
        (candidate for candidate in store.sleeping if candidate["cell_id"] == cell_id and candidate["included_in_a5"]),
        None,
    )
    return {
        **info,
        "traffic_gb": round(info["traffic_bytes"] / 1e9, 6),
        "day1_gb": round(info["day1_traffic_bytes"] / 1e9, 6),
        "day2_gb": round(info["day2_traffic_bytes"] / 1e9, 6),
        "sleeping_suspect": bool(included),
        "sleeping_confidence": included["confidence_score"] if included else None,
        "decommissioned": bool(cell.get("decommissioned_at")),
    }


def _filtered_cells(store: NetworkStore, **filters: Any) -> list[dict[str, Any]]:
    items = [_cell_item(store, cell_id) for cell_id in store.cells]
    cluster = filters.get("cluster")
    vendor = filters.get("vendor")
    site_id = filters.get("site_id")
    cell_status = filters.get("status")
    band = filters.get("band_mhz")
    search = (filters.get("search") or "").strip().lower()
    if cluster:
        items = [i for i in items if i["cluster"] == cluster]
    if vendor:
        items = [i for i in items if i["vendor"] == vendor]
    if site_id:
        items = [i for i in items if i["site_id"] == site_id]
    if cell_status:
        items = [i for i in items if i["status"] == cell_status]
    if band is not None:
        items = [i for i in items if int(i["band_mhz"]) == int(band)]
    if search:
        items = [
            i for i in items
            if search in i["cell_id"].lower() or search in i["site_id"].lower()
        ]
    return items


def _sum_traffic(store: NetworkStore, cell_ids: list[str], lo: int, hi: int) -> float:
    total = 0.0
    for cell_id in cell_ids:
        grid = store.traffic_grid[cell_id]
        for idx in range(lo, hi):
            total += grid[idx]
    return total


def _prb_stats(store: NetworkStore, cell_ids: list[str], lo: int, hi: int) -> tuple[float, int]:
    total = 0.0
    count = 0
    for cell_id in cell_ids:
        values = store.prb_grid[cell_id]
        statuses = store.prb_status_grid[cell_id]
        for idx in range(lo, hi):
            if statuses[idx] == 1:
                total += values[idx]
                count += 1
    return total, count


# ---------------------------------------------------------------------------
# Health, summary, answers, quality
# ---------------------------------------------------------------------------

@router.get("/health")
def health() -> dict[str, Any]:
    store = get_store()
    return envelope(
        {
            "status": "ok",
            "version": "2.0.0",
            "data_loaded": store is not None,
            "state_file_exists": settings.state_path.exists(),
            "state_path": str(settings.state_path),
            "uptime_seconds": int((datetime.now(timezone.utc) - APP_STARTED_AT).total_seconds()),
            "pipeline": manager.snapshot(),
            "run": store.run if store else None,
        }
    )


@router.get("/summary")
def summary() -> dict[str, Any]:
    return envelope(_store().summary())


@router.get("/answers")
def answers() -> dict[str, Any]:
    return envelope(_store().answers)


@router.get("/quality")
def quality() -> dict[str, Any]:
    return envelope(_store().quality)


# ---------------------------------------------------------------------------
# Cells and topology
# ---------------------------------------------------------------------------

@router.get("/cells")
def cells(
    cluster: str | None = None,
    vendor: str | None = None,
    site_id: str | None = None,
    cell_status: str | None = Query(default=None, alias="status"),
    band_mhz: int | None = None,
    search: str | None = None,
    sort: Literal["cell_id", "traffic_gb", "mean_prb", "missing_readings", "day2_gb"] = "cell_id",
    order: Literal["asc", "desc"] = "asc",
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    store = _store()
    items = _filtered_cells(
        store, cluster=cluster, vendor=vendor, site_id=site_id, status=cell_status,
        band_mhz=band_mhz, search=search,
    )
    reverse = order == "desc"
    items.sort(key=lambda item: (item.get(sort) is None, item.get(sort)), reverse=reverse)
    total = len(items)
    return envelope(
        {
            "total": total,
            "count": len(items[offset:offset + limit]),
            "limit": limit,
            "offset": offset,
            "items": items[offset:offset + limit],
        }
    )


@router.get("/cells/{cell_id}")
def cell_detail(cell_id: str) -> dict[str, Any]:
    store = _store()
    if cell_id not in store.cells:
        raise HTTPException(status_code=404, detail=f"Cell {cell_id} not found")
    incidents = [
        i for i in store.incidents if cell_id in i["affected_cell_ids"]
    ]
    primary = next(
        (c for c in store.sleeping if c["cell_id"] == cell_id),
        None,
    )
    return envelope(
        {
            "cell": store.cells[cell_id],
            "totals": _cell_item(store, cell_id),
            "incidents": incidents,
            "sleeping_candidate": primary,
            "status_counts": _status_counts_for_cell(store, cell_id),
        }
    )


def _status_counts_for_cell(store: NetworkStore, cell_id: str) -> dict[str, int]:
    counts = {"available": 0, "down": 0, "unknown": 0, "decommissioned": 0}
    for code in store.status_grid[cell_id]:
        counts[STATUS_LABELS[code]] += 1
    return counts


@router.get("/cells/{cell_id}/timeseries")
def cell_timeseries(
    cell_id: str,
    start_index: int | None = Query(default=None, ge=0),
    end_index: int | None = Query(default=None, ge=0),
    day: int | None = Query(default=None, ge=1, le=2),
    start: str | None = None,
    end: str | None = None,
) -> dict[str, Any]:
    store = _store()
    if cell_id not in store.cells:
        raise HTTPException(status_code=404, detail=f"Cell {cell_id} not found")
    lo, hi = _range(store, start_index, end_index, day, start, end)
    traffic = store.traffic_grid[cell_id]
    avail = store.avail_grid[cell_id]
    prb = store.prb_grid[cell_id]
    statuses = store.status_grid[cell_id]
    counts = store.count_grid[cell_id]
    points = []
    for idx in range(lo, hi):
        present = counts[idx] > 0
        status_code = statuses[idx]
        points.append(
            {
                "interval_index": idx,
                "ts": store.interval_timestamps[idx],
                "traffic_bytes": traffic[idx] if present else None,
                "traffic_gb": round(traffic[idx] / 1e9, 6) if present else None,
                "avail_sec": avail[idx] if present else None,
                "prb_norm": round(prb[idx], 6) if present and prb[idx] == prb[idx] else None,
                "present": present,
                "status": STATUS_LABELS[status_code],
                "status_code": status_code,
                "status_explanation": STATUS_EXPLANATIONS[status_code],
            }
        )
    total = sum(store.traffic_grid[cell_id][i] for i in range(lo, hi))
    return envelope(
        {
            "cell_id": cell_id,
            "cell": store.cells[cell_id],
            "range": {"start_index": lo, "end_index": hi, "points": hi - lo},
            "total_traffic_gb": round(total / 1e9, 6),
            "points": points,
        }
    )


@router.get("/timeline")
def timeline(
    interval_index_value: int | None = Query(default=None, alias="interval_index", ge=0),
    start_index: int | None = Query(default=None, ge=0),
    end_index: int | None = Query(default=None, ge=0),
    day: int | None = Query(default=None, ge=1, le=2),
    start: str | None = None,
    end: str | None = None,
) -> dict[str, Any]:
    store = _store()
    if interval_index_value is not None:
        return network_map(interval_index_value)
    lo, hi = _range(store, start_index, end_index, day, start, end)
    return envelope(
        {
            "range": {"start_index": lo, "end_index": hi, "points": hi - lo},
            "items": store.timeline[lo:hi],
        }
    )


@router.get("/network-map")
def network_map(
    interval_index_value: int = Query(alias="interval_index", ge=0),
) -> dict[str, Any]:
    store = _store()
    idx = interval_index_value
    if idx >= store.interval_count:
        raise HTTPException(status_code=400, detail=f"interval_index must be < {store.interval_count}")
    clusters: dict[str, dict[str, Any]] = {}
    counts = {"available": 0, "down": 0, "unknown": 0, "decommissioned": 0}
    for cell_id, cell in store.cells.items():
        code = store.status_grid[cell_id][idx]
        label = STATUS_LABELS[code]
        counts[label] += 1
        present = store.count_grid[cell_id][idx] > 0
        traffic = store.traffic_grid[cell_id][idx] if present else None
        prb = store.prb_grid[cell_id][idx] if present else None
        payload = {
            "cell_id": cell_id,
            "site_id": cell["site_id"],
            "vendor": cell["vendor"],
            "band_mhz": cell["band_mhz"],
            "cell_status": cell["status"],
            "status": label,
            "status_code": code,
            "status_explanation": STATUS_EXPLANATIONS[code],
            "present": present,
            "traffic_gb": round(traffic / 1e9, 6) if traffic is not None else None,
            "avail_sec": store.avail_grid[cell_id][idx] if present else None,
            "prb_norm": round(prb, 6) if prb is not None and prb == prb else None,
        }
        cluster_id = cell["cluster"]
        cluster = clusters.setdefault(
            cluster_id, {"cluster": cluster_id, "cells": 0, "sites": {}}
        )
        cluster["cells"] += 1
        site = cluster["sites"].setdefault(cell["site_id"], {"site_id": cell["site_id"], "cells": []})
        site["cells"].append(payload)
    cluster_list = []
    for cluster_id in sorted(clusters):
        cluster = clusters[cluster_id]
        sites = []
        for site_id in sorted(cluster["sites"]):
            site = cluster["sites"][site_id]
            site["cells"].sort(key=lambda item: item["cell_id"])
            sites.append(site)
        cluster_list.append({"cluster": cluster_id, "cells": cluster["cells"], "sites": sites})
    return envelope(
        {
            "interval_index": idx,
            "ts": store.interval_timestamps[idx],
            "counts": counts,
            "clusters": cluster_list,
            "legend": [
                {"status": "available", "colour": "green", "meaning": STATUS_EXPLANATIONS[1]},
                {"status": "down", "colour": "red", "meaning": STATUS_EXPLANATIONS[2]},
                {"status": "unknown", "colour": "grey", "meaning": STATUS_EXPLANATIONS[0]},
                {"status": "decommissioned", "colour": "amber-hatched", "meaning": STATUS_EXPLANATIONS[3]},
            ],
        }
    )


# ---------------------------------------------------------------------------
# Incidents
# ---------------------------------------------------------------------------

@router.get("/incidents")
def incidents(
    site_id: str | None = None,
    cluster: str | None = None,
    vendor: str | None = None,
    classification: Literal["planned", "unplanned"] | None = None,
    search: str | None = None,
    start: str | None = None,
    end: str | None = None,
    limit: int = Query(default=500, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    store = _store()
    items = list(store.incidents)
    if site_id:
        items = [i for i in items if i["site_id"] == site_id]
    if cluster:
        items = [i for i in items if i["cluster"] == cluster]
    if vendor:
        items = [i for i in items if vendor in i["vendor"].split(", ")]
    if classification:
        items = [i for i in items if i["classification"] == classification]
    if start:
        start_value = format_utc(start)
        items = [i for i in items if i["end_utc"] > start_value]
    if end:
        end_value = format_utc(end)
        items = [i for i in items if i["start_utc"] < end_value]
    if search:
        needle = search.lower()
        items = [
            i for i in items
            if needle in i["site_id"].lower()
            or needle in i["incident_id"].lower()
            or any(needle in c.lower() for c in i["affected_cell_ids"])
            or needle in (i.get("maintenance_ticket") or "").lower()
        ]
    items.sort(key=lambda i: (i["start_utc"], i["incident_id"]))
    planned = sum(1 for i in items if i["classification"] == "planned")
    unplanned = sum(1 for i in items if i["classification"] == "unplanned")
    return envelope(
        {
            "summary": {
                "total": len(items),
                "planned": planned,
                "unplanned": unplanned,
            },
            "total": len(items),
            "items": items[offset:offset + limit],
            "limit": limit,
            "offset": offset,
        }
    )


@router.get("/incidents/{incident_id}")
def incident_detail(incident_id: str) -> dict[str, Any]:
    store = _store()
    incident = next((i for i in store.incidents if i["incident_id"] == incident_id), None)
    if incident is None:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    windows = [
        window for window in store.maintenance
        if window["site_id"] == incident["site_id"]
        and incident["start_utc"] < window["end_utc"]
        and incident["end_utc"] > window["start_utc"]
    ]
    outages = []
    for cell_id in incident["affected_cell_ids"]:
        for outage in store.outages:
            if (
                outage["cell_id"] == cell_id
                and outage["end_utc"] > incident["start_utc"]
                and outage["start_utc"] < incident["end_utc"]
            ):
                outages.append(outage)
    return envelope({"incident": incident, "maintenance_windows": windows, "cell_outages": outages})


# ---------------------------------------------------------------------------
# Sleeping cells
# ---------------------------------------------------------------------------

@router.get("/sleeping-cells")
def sleeping_cells(
    include_investigation: bool = True,
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict[str, Any]:
    store = _store()
    high = [c for c in store.sleeping if c["included_in_a5"]]
    investigation = [c for c in store.sleeping if not c["included_in_a5"]]
    high.sort(key=lambda c: (-c["confidence_score"], c["cell_id"]))
    investigation.sort(key=lambda c: (-c["confidence_score"], c["cell_id"]))
    return envelope(
        {
            "a5": store.run.get("sleeping", {}).get("a5", ""),
            "high_confidence_count": len(high),
            "investigation_count": len(investigation),
            "high_confidence": high[:limit],
            "investigation": investigation[:limit] if include_investigation else [],
            "thresholds": settings.sleep_config,
        }
    )


# ---------------------------------------------------------------------------
# Traffic / PRB / grouping
# ---------------------------------------------------------------------------

@router.get("/traffic")
def traffic(
    group_by: Literal["interval", "vendor", "cluster", "cell"] = "interval",
    start_index: int | None = Query(default=None, ge=0),
    end_index: int | None = Query(default=None, ge=0),
    day: int | None = Query(default=None, ge=1, le=2),
    start: str | None = None,
    end: str | None = None,
    limit: int = Query(default=40, ge=1, le=500),
) -> dict[str, Any]:
    store = _store()
    lo, hi = _range(store, start_index, end_index, day, start, end)
    if group_by == "interval":
        series = [
            {
                "name": point["ts"],
                "interval_index": point["interval_index"],
                "value_gb": point["traffic_gb"],
                "value_bytes": point["traffic_bytes"],
            }
            for point in store.timeline[lo:hi]
        ]
        total = sum(point["traffic_bytes"] for point in store.timeline[lo:hi])
    else:
        groups: dict[str, dict[str, Any]] = {}
        for cell_id, cell in store.cells.items():
            key = cell["cell_id"] if group_by == "cell" else cell[group_by]
            group = groups.setdefault(key, {"name": key, "traffic_bytes": 0.0, "cells": 0})
            group["traffic_bytes"] += sum(store.traffic_grid[cell_id][lo:hi])
            group["cells"] += 1
        total = sum(group["traffic_bytes"] for group in groups.values())
        series = [
            {
                "name": group["name"],
                "value_gb": round(group["traffic_bytes"] / 1e9, 6),
                "value_bytes": group["traffic_bytes"],
                "cells": group["cells"],
            }
            for group in groups.values()
        ]
        series.sort(key=lambda item: item["value_gb"], reverse=True)
        if group_by == "cell":
            series = series[:limit]
    return envelope(
        {
            "group_by": group_by,
            "range": {"start_index": lo, "end_index": hi, "points": hi - lo},
            "total_gb": round(total / 1e9, 6),
            "total_bytes": total,
            "series": series,
        }
    )


@router.get("/prb")
def prb(
    group_by: Literal["interval", "vendor", "cluster", "cell"] = "vendor",
    start_index: int | None = Query(default=None, ge=0),
    end_index: int | None = Query(default=None, ge=0),
    day: int | None = Query(default=None, ge=1, le=2),
    start: str | None = None,
    end: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    store = _store()
    lo, hi = _range(store, start_index, end_index, day, start, end)
    if group_by == "interval":
        series = [
            {"name": point["ts"], "interval_index": point["interval_index"], "mean_prb": point["avg_prb"], "count": point["prb_count"]}
            for point in store.timeline[lo:hi]
        ]
        total_sum, count = _prb_stats(store, list(store.cells), lo, hi)
    else:
        groups: dict[str, dict[str, Any]] = {}
        for cell_id, cell in store.cells.items():
            key = cell["cell_id"] if group_by == "cell" else cell[group_by]
            group = groups.setdefault(key, {"name": key, "sum": 0.0, "count": 0, "cells": 0})
            cell_sum, cell_count = _prb_stats(store, [cell_id], lo, hi)
            group["sum"] += cell_sum
            group["count"] += cell_count
            group["cells"] += 1
        total_sum = sum(group["sum"] for group in groups.values())
        count = sum(group["count"] for group in groups.values())
        series = [
            {
                "name": group["name"],
                "mean_prb": round(group["sum"] / group["count"], 6) if group["count"] else None,
                "count": group["count"],
                "cells": group["cells"],
            }
            for group in groups.values()
        ]
        series.sort(key=lambda item: (item["mean_prb"] is None, -(item["mean_prb"] or 0)))
        series = series[:limit]
    return envelope(
        {
            "group_by": group_by,
            "range": {"start_index": lo, "end_index": hi, "points": hi - lo},
            "overall_mean_prb": round(total_sum / count, 6) if count else None,
            "total_valid_readings": count,
            "series": series,
        }
    )


@router.get("/clusters")
def clusters() -> dict[str, Any]:
    store = _store()
    groups: dict[str, dict[str, Any]] = {}
    for cell_id, cell in store.cells.items():
        info = store.cell_totals[cell_id]
        group = groups.setdefault(cell["cluster"], {
            "name": cell["cluster"], "cells": 0, "traffic_bytes": 0.0, "day1": 0.0,
            "day2": 0.0, "prb_sum": 0.0, "prb_count": 0, "down": 0, "missing": 0,
            "active": 0, "decommissioned": 0,
        })
        group["cells"] += 1
        group["traffic_bytes"] += info["traffic_bytes"]
        group["day1"] += info["day1_traffic_bytes"]
        group["day2"] += info["day2_traffic_bytes"]
        group["prb_sum"] += info["prb_sum"]
        group["prb_count"] += info["prb_count"]
        group["down"] += info["down_intervals"]
        group["missing"] += info["missing_readings"]
        group["active" if cell["status"] == "active" else "decommissioned"] += 1
    items = []
    for name, group in sorted(groups.items()):
        items.append(
            {
                "name": name,
                "cells": group["cells"],
                "active": group["active"],
                "decommissioned": group["decommissioned"],
                "traffic_gb": round(group["traffic_bytes"] / 1e9, 6),
                "day1_gb": round(group["day1"] / 1e9, 6),
                "day2_gb": round(group["day2"] / 1e9, 6),
                "mean_prb": round(group["prb_sum"] / group["prb_count"], 6) if group["prb_count"] else None,
                "down_intervals": group["down"],
                "missing_readings": group["missing"],
                "planned_incidents": sum(1 for i in store.incidents if i["cluster"] == name and i["classification"] == "planned"),
                "unplanned_incidents": sum(1 for i in store.incidents if i["cluster"] == name and i["classification"] == "unplanned"),
                "sleeping_suspects": sum(1 for c in store.sleeping if c["cluster"] == name and c["included_in_a5"]),
            }
        )
    return envelope({"items": items})


@router.get("/vendors")
def vendors() -> dict[str, Any]:
    store = _store()
    groups: dict[str, dict[str, Any]] = {}
    for cell_id, cell in store.cells.items():
        info = store.cell_totals[cell_id]
        group = groups.setdefault(cell["vendor"], {
            "name": cell["vendor"], "cells": 0, "traffic_bytes": 0.0, "day1": 0.0,
            "day2": 0.0, "prb_sum": 0.0, "prb_count": 0, "down": 0, "missing": 0,
        })
        group["cells"] += 1
        group["traffic_bytes"] += info["traffic_bytes"]
        group["day1"] += info["day1_traffic_bytes"]
        group["day2"] += info["day2_traffic_bytes"]
        group["prb_sum"] += info["prb_sum"]
        group["prb_count"] += info["prb_count"]
        group["down"] += info["down_intervals"]
        group["missing"] += info["missing_readings"]
    items = []
    for name, group in sorted(groups.items()):
        items.append(
            {
                "name": name,
                "cells": group["cells"],
                "traffic_gb": round(group["traffic_bytes"] / 1e9, 6),
                "day1_gb": round(group["day1"] / 1e9, 6),
                "day2_gb": round(group["day2"] / 1e9, 6),
                "mean_prb": round(group["prb_sum"] / group["prb_count"], 6) if group["prb_count"] else None,
                "down_intervals": group["down"],
                "missing_readings": group["missing"],
                "planned_incidents": sum(1 for i in store.incidents if name in i["vendor"].split(", ") and i["classification"] == "planned"),
                "unplanned_incidents": sum(1 for i in store.incidents if name in i["vendor"].split(", ") and i["classification"] == "unplanned"),
                "sleeping_suspects": sum(1 for c in store.sleeping if c["vendor"] == name and c["included_in_a5"]),
            }
        )
    return envelope({"items": items})


# ---------------------------------------------------------------------------
# Maintenance
# ---------------------------------------------------------------------------

@router.get("/maintenance")
def maintenance() -> dict[str, Any]:
    store = _store()
    items = []
    for window in store.maintenance:
        linked = [
            i for i in store.incidents
            if i["site_id"] == window["site_id"]
            and i["start_utc"] < window["end_utc"]
            and i["end_utc"] > window["start_utc"]
        ]
        items.append(
            {
                **window,
                "incident_count": len(linked),
                "planned_incident_count": sum(1 for i in linked if i["classification"] == "planned"),
                "unplanned_overlap_count": sum(1 for i in linked if i["classification"] == "unplanned"),
                "incidents": linked,
                "observed_incident": bool(linked),
            }
        )
    items.sort(key=lambda item: item["start_utc"])
    return envelope(
        {
            "items": items,
            "summary": {
                "windows": len(items),
                "with_observed_incident": sum(1 for i in items if i["observed_incident"]),
                "without_observed_incident": sum(1 for i in items if not i["observed_incident"]),
            },
        }
    )


# ---------------------------------------------------------------------------
# Pipeline operations
# ---------------------------------------------------------------------------

@router.get("/pipeline/status")
def pipeline_status() -> dict[str, Any]:
    store = get_store()
    return envelope(
        {
            "pipeline": manager.snapshot(),
            "data_loaded": store is not None,
            "run": store.run if store else None,
            "state_path": str(settings.state_path),
        }
    )


@router.get("/pipeline/runs")
def pipeline_runs() -> dict[str, Any]:
    store = get_store()
    benchmark = None
    benchmark_path = settings.output_dir / "pipeline_benchmark.json"
    if benchmark_path.exists():
        try:
            benchmark = json.loads(benchmark_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            benchmark = None
    return envelope(
        {
            "current": store.run if store else None,
            "history": store.run_history if store else [],
            "pipeline": manager.snapshot(),
            "benchmark": benchmark,
        }
    )


@router.get("/pipeline/benchmark")
def pipeline_benchmark() -> dict[str, Any]:
    benchmark_path = settings.output_dir / "pipeline_benchmark.json"
    if not benchmark_path.exists():
        return envelope({"runs": {}, "comparison": {}})
    return envelope(json.loads(benchmark_path.read_text(encoding="utf-8")))


def _active_source_paths(store: NetworkStore | None) -> dict[str, str]:
    if store and store.source_files:
        return store.source_files
    return {
        "kpi_5min.csv": str(settings.kpi_path),
        "cells.csv": str(settings.cells_path),
        "maintenance.csv": str(settings.maintenance_path),
    }


@router.post("/pipeline/run", status_code=status.HTTP_202_ACCEPTED)
def pipeline_run(request: PipelineRunRequest) -> dict[str, Any]:
    if manager.snapshot().get("state") == "running":
        raise HTTPException(status_code=409, detail="A pipeline run is already in progress")
    store = get_store()
    paths = _active_source_paths(store)
    manager.start(
        run_pipeline,
        workers=request.workers,
        settings=settings,
        kpi_path=paths["kpi_5min.csv"],
        cells_path=paths["cells.csv"],
        maintenance_path=paths["maintenance.csv"],
        write_outputs_flag=True,
        batch_size=request.batch_size,
    )
    return envelope({"accepted": True, "pipeline": manager.snapshot(), "source_files": paths})


@router.post("/pipeline/recompute")
def pipeline_recompute() -> dict[str, Any]:
    if manager.snapshot().get("state") == "running":
        raise HTTPException(status_code=409, detail="A pipeline run is already in progress")
    store = _store()
    result = recompute_current(settings)
    from app.engine import write_outputs

    write_outputs(store, settings)
    return envelope(result)


def _validate_csv_headers(path: Path, required: set[str]) -> None:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            headers = next(reader)
        except StopIteration as exc:
            raise HTTPException(status_code=400, detail=f"{path.name} is empty") from exc
    missing = required - set(headers)
    if missing:
        raise HTTPException(status_code=400, detail=f"{path.name} missing columns: {sorted(missing)}")


@router.post("/pipeline/upload", status_code=status.HTTP_202_ACCEPTED)
def pipeline_upload(
    kpi: UploadFile | None = File(default=None),
    cells: UploadFile | None = File(default=None),
    maintenance: UploadFile | None = File(default=None),
    workers: int = Form(default=4),
) -> dict[str, Any]:
    if manager.snapshot().get("state") == "running":
        raise HTTPException(status_code=409, detail="A pipeline run is already in progress")
    if kpi is None and cells is None and maintenance is None:
        raise HTTPException(status_code=400, detail="Upload at least one CSV file")
    store = get_store()
    existing = _active_source_paths(store)
    upload_dir = settings.project_root / "data" / "uploads" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    upload_dir.mkdir(parents=True, exist_ok=True)
    paths = dict(existing)

    def save(upload: UploadFile | None, filename: str, required: set[str]) -> None:
        if upload is None:
            return
        if not (upload.filename or "").lower().endswith(".csv"):
            raise HTTPException(status_code=400, detail=f"{filename} must be a .csv file")
        destination = upload_dir / filename
        with destination.open("wb") as handle:
            shutil.copyfileobj(upload.file, handle)
        _validate_csv_headers(destination, required)
        paths[filename] = str(destination)

    save(kpi, "kpi_5min.csv", REQUIRED_COLUMNS)
    save(cells, "cells.csv", {"cell_id", "site_id", "cluster", "vendor", "band_mhz", "status", "decommissioned_at"})
    save(maintenance, "maintenance.csv", {"ticket", "site_id", "activity", "start_ist", "end_ist"})
    if not Path(paths["kpi_5min.csv"]).exists():
        raise HTTPException(status_code=400, detail="No KPI CSV available")

    manager.start(
        run_pipeline,
        workers=workers,
        settings=settings,
        kpi_path=paths["kpi_5min.csv"],
        cells_path=paths["cells.csv"],
        maintenance_path=paths["maintenance.csv"],
        write_outputs_flag=True,
    )
    return envelope(
        {
            "accepted": True,
            "upload_directory": str(upload_dir),
            "source_files": paths,
            "pipeline": manager.snapshot(),
        }
    )


# ---------------------------------------------------------------------------
# Change request
# ---------------------------------------------------------------------------

@router.get("/change-request")
def get_change_request() -> dict[str, Any]:
    return envelope(change_request_view(_store(), settings))


@router.post("/change-request")
def post_change_request(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    if manager.snapshot().get("state") == "running":
        raise HTTPException(status_code=409, detail="A pipeline run is in progress")
    request = ChangeRequest.model_validate(payload)
    with _change_lock:
        store = _store()
        state = apply_change_request(store, settings, request)
        save_store(store, settings.state_path)
        from app.engine import write_outputs

        write_outputs(store, settings)
        return envelope(state)
