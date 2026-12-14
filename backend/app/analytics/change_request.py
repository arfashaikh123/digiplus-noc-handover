"""Configurable, validated change-request engine for the in-memory store.

Baseline answers A1-A5 are never overwritten. An applied request is evaluated on
a deep copy of the processed network, so the handover that was submitted stays
reproducible while A6/A7 report the post-change state.

Supported operations:
  apply_late_rows           ingest a late CSV against the final grids (no feed re-read)
  set_incident_threshold    change the consecutive-down-interval rule
  scale_traffic             multiply a scope's traffic
  set_traffic_window        zero/scale one cell window
  add_maintenance_window    add an approved window (IST) and reclassify
  exclude_cells             remove cells from totals and incidents
"""
from __future__ import annotations

import copy
import csv
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config import PROJECT_ROOT, Settings
from app.core.timeutils import format_utc, interval_index, parse_ist, parse_utc
from app.processing.traffic import bytes_to_gb
from app.store import NetworkStore, utc_now

LATE_COLUMNS = {
    "ingest_seq",
    "ts",
    "cell_id",
    "dl_bytes_total",
    "prb_util",
    "rrc_conn",
    "drop_calls",
    "call_attempts",
    "avail_sec",
}


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    vendor: str | None = None
    cluster: str | None = None
    cell_ids: list[str] = Field(default_factory=list)
    site_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def at_least_one(self) -> "Scope":
        if not (self.vendor or self.cluster or self.cell_ids or self.site_ids):
            raise ValueError("scope must contain vendor, cluster, cell_ids or site_ids")
        return self

    def matches(self, cell: dict[str, Any]) -> bool:
        if self.vendor and cell["vendor"] != self.vendor:
            return False
        if self.cluster and cell["cluster"] != self.cluster:
            return False
        if self.cell_ids and cell["cell_id"] not in self.cell_ids:
            return False
        if self.site_ids and cell["site_id"] not in self.site_ids:
            return False
        return True


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: Literal[
        "scale_traffic",
        "set_traffic_window",
        "add_maintenance_window",
        "exclude_cells",
        "apply_late_rows",
        "set_incident_threshold",
    ]
    scope: Scope | None = None
    factor: float | None = None
    cell_id: str | None = None
    start_utc: str | None = None
    end_utc: str | None = None
    mode: Literal["zero", "factor"] | None = None
    ticket: str | None = None
    site_id: str | None = None
    activity: str | None = None
    start_ist: str | None = None
    end_ist: str | None = None
    cell_ids: list[str] = Field(default_factory=list)
    path: str | None = None
    min_consecutive_intervals: int | None = Field(default=None, ge=1, le=100)

    @model_validator(mode="after")
    def validate_type(self) -> "Operation":
        if self.type == "scale_traffic":
            if self.scope is None or self.factor is None or self.factor < 0:
                raise ValueError("scale_traffic requires scope and non-negative factor")
        elif self.type == "set_traffic_window":
            if not self.cell_id or not self.start_utc or not self.end_utc:
                raise ValueError("set_traffic_window requires cell_id, start_utc, end_utc")
            start, end = parse_utc(self.start_utc), parse_utc(self.end_utc)
            if start is None or end is None or end <= start:
                raise ValueError("set_traffic_window start_utc must be before end_utc")
            if self.mode is None:
                raise ValueError("set_traffic_window requires mode")
            if self.mode == "factor" and (self.factor is None or self.factor < 0):
                raise ValueError("mode=factor requires non-negative factor")
        elif self.type == "add_maintenance_window":
            if not (self.ticket and self.site_id and self.start_ist and self.end_ist):
                raise ValueError("add_maintenance_window requires ticket, site_id, start_ist, end_ist")
            start, end = parse_ist(self.start_ist), parse_ist(self.end_ist)
            if start is None or end is None or end <= start:
                raise ValueError("maintenance start_ist must be before end_ist")
        elif self.type == "exclude_cells":
            if not self.cell_ids:
                raise ValueError("exclude_cells requires cell_ids")
        elif self.type == "apply_late_rows":
            if not self.path:
                raise ValueError("apply_late_rows requires a CSV path")
        elif self.type == "set_incident_threshold":
            if self.min_consecutive_intervals is None:
                raise ValueError("set_incident_threshold requires min_consecutive_intervals")
        return self


class ChangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["pending", "applied"] = "pending"
    request_id: str | None = None
    description: str | None = None
    received_at: str | None = None
    operations: list[Operation] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_status(self) -> "ChangeRequest":
        if self.status == "pending" and self.operations:
            raise ValueError("pending change request cannot contain operations")
        if self.status == "applied" and not self.request_id:
            raise ValueError("applied change request requires request_id")
        return self


def load_change_request(settings: Settings) -> ChangeRequest:
    return ChangeRequest.model_validate(settings.change_request)


def _resolve(path_value: str) -> Path:
    candidate = Path(path_value)
    return candidate if candidate.is_absolute() else PROJECT_ROOT / candidate


def apply_late_rows(post: NetworkStore, settings: Settings, path_value: str) -> dict[str, Any]:
    """Apply a late CSV to the final grids without re-reading the full feed.

    R1 still applies: the highest ``ingest_seq`` per (cell_id, ts) wins. Rows
    that lose are counted as ignored; rows that win fill a gap or replace a
    reading. Analytics are replayed from the grids afterwards, not from the CSV.
    """
    from app.pipeline.workers import init_worker, parse_batch

    path = _resolve(path_value)
    if not path.exists():
        raise ValueError(f"late CSV not found: {path}")

    vendor_map = {cell_id: cell["vendor"] for cell_id, cell in post.cells.items()}
    prb_cfg = settings.raw["prb"]
    init_worker(
        vendor_map,
        prb_cfg["vendor_multipliers"],
        prb_cfg.get("min_valid", 0.0),
        prb_cfg.get("max_valid", 100.0),
    )

    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        headers = set(reader.fieldnames or [])
        missing = LATE_COLUMNS - headers
        if missing:
            raise ValueError(f"{path.name} missing columns: {sorted(missing)}")
        rows = list(reader)

    result = parse_batch((0, rows, 2))
    fills = replaces = ignored = outside = 0
    affected_cells: set[str] = set()
    applied_rows: list[dict[str, Any]] = []

    for record in result.records:
        idx = interval_index(record.ts, post.feed_start, post.interval_minutes)
        if idx < 0 or idx >= post.interval_count:
            outside += 1
            continue
        current_seq = post.seq_grid[record.cell_id][idx]
        if record.ingest_seq <= current_seq:
            ignored += 1
            continue
        if current_seq < 0:
            fills += 1
        else:
            replaces += 1
        post.count_grid[record.cell_id][idx] += 1
        post.seq_grid[record.cell_id][idx] = record.ingest_seq
        post.counter_grid[record.cell_id][idx] = record.dl_bytes_total
        post.avail_grid[record.cell_id][idx] = record.avail_sec
        if record.prb_valid and record.prb_norm is not None:
            post.prb_grid[record.cell_id][idx] = record.prb_norm
            post.prb_status_grid[record.cell_id][idx] = 1
        elif record.prb_status == "missing":
            post.prb_grid[record.cell_id][idx] = float("nan")
            post.prb_status_grid[record.cell_id][idx] = 2
        else:
            post.prb_grid[record.cell_id][idx] = float("nan")
            post.prb_status_grid[record.cell_id][idx] = 3
        affected_cells.add(record.cell_id)
        applied_rows.append(
            {
                "cell_id": record.cell_id,
                "ts": record.ts,
                "ingest_seq": record.ingest_seq,
                "action": "filled_gap" if current_seq < 0 else "replaced",
            }
        )

    feed_end = parse_utc(post.interval_timestamps[-1])
    watermark = None
    older_than_watermark = 0
    if feed_end is not None:
        watermark = feed_end.replace(microsecond=0)
        import datetime as dt

        watermark = (watermark - dt.timedelta(minutes=120)).strftime("%Y-%m-%dT%H:%M:%SZ")
        older_than_watermark = sum(1 for record in result.records if record.ts < watermark)

    return {
        "type": "apply_late_rows",
        "path": str(path),
        "rows_in_file": len(rows),
        "parsed": len(result.records),
        "malformed": result.malformed_rows,
        "applied": fills + replaces,
        "filled_gaps": fills,
        "replaced_readings": replaces,
        "ignored_lower_ingest_seq": ignored,
        "outside_feed_range": outside,
        "affected_cells": sorted(affected_cells),
        "older_than_2h_watermark": older_than_watermark,
        "watermark": watermark,
        "rows": applied_rows,
    }


def _settings_with_threshold(settings: Settings, min_intervals: int) -> Settings:
    raw = copy.deepcopy(settings.raw)
    raw.setdefault("analytics", {})["min_consecutive_down_intervals"] = min_intervals
    return Settings(
        raw=raw,
        detection=copy.deepcopy(settings.detection),
        change_request=copy.deepcopy(settings.change_request),
    )


def _clone_store(store: NetworkStore) -> NetworkStore:
    clone = copy.deepcopy(store)
    clone.change_request = {"status": "pending"}
    clone.answers = {}
    return clone


def apply_change_request(
    store: NetworkStore,
    settings: Settings,
    request: ChangeRequest | dict[str, Any] | None = None,
) -> dict[str, Any]:
    if request is None:
        request = load_change_request(settings)
    elif isinstance(request, dict):
        request = ChangeRequest.model_validate(request)

    baseline_bytes = sum(float(info["traffic_bytes"]) for info in store.cell_totals.values())
    baseline_a2 = round(bytes_to_gb(baseline_bytes), 2)
    baseline_a3 = sum(1 for item in store.incidents if item["classification"] == "unplanned")
    baseline_answers = dict(store.answers.get("answers", {}))

    if request.status == "pending":
        store.change_request = {
            "status": "pending",
            "request_id": None,
            "baseline_a2": baseline_a2,
            "baseline_a3": baseline_a3,
            "post_a2": None,
            "post_a3": None,
            "message": "A6/A7 pending: apply an approved change request to compute them.",
        }
        from app.engine import build_answers

        build_answers(store)
        return store.change_request

    # Evaluate on a clone so the submitted handover (A1-A5, incidents, sleeping)
    # is never mutated by the change request.
    post = _clone_store(store)
    post_settings = copy.deepcopy(settings)

    operation_log: list[dict[str, Any]] = []
    late_report: dict[str, Any] | None = None
    threshold_value: int | None = None
    needs_recompute = False

    for op in request.operations:
        if op.type == "apply_late_rows":
            assert op.path is not None
            late_report = apply_late_rows(post, post_settings, op.path)
            operation_log.append(late_report)
            needs_recompute = True
        elif op.type == "set_incident_threshold":
            assert op.min_consecutive_intervals is not None
            threshold_value = op.min_consecutive_intervals
            post_settings = _settings_with_threshold(post_settings, threshold_value)
            needs_recompute = True
            operation_log.append(
                {
                    "type": op.type,
                    "min_consecutive_intervals": threshold_value,
                    "previous_min_consecutive_intervals": int(settings.raw.get("analytics", {}).get("min_consecutive_down_intervals", 2)),
                }
            )

    if needs_recompute:
        from app.engine import recompute_analytics

        recompute_analytics(post, post_settings)

    post_bytes = sum(float(info["traffic_bytes"]) for info in post.cell_totals.values())
    total_bytes = post_bytes
    incidents = [dict(item) for item in post.incidents]
    existing_windows = {window["ticket"] for window in post.maintenance}
    added_windows: list[dict[str, Any]] = []
    excluded_cells: set[str] = set()

    for op in request.operations:
        if op.type in ("apply_late_rows", "set_incident_threshold"):
            continue
        if op.type == "scale_traffic":
            assert op.scope is not None and op.factor is not None
            matched = [cell for cell in post.cells.values() if op.scope.matches(cell)]
            if not matched:
                raise ValueError("scale_traffic scope matched no cells")
            delta = sum(
                post.cell_totals[cell["cell_id"]]["traffic_bytes"] for cell in matched
            ) * (op.factor - 1.0)
            total_bytes += delta
            operation_log.append(
                {
                    "type": op.type,
                    "scope": op.scope.model_dump(),
                    "factor": op.factor,
                    "matched_cells": len(matched),
                    "traffic_delta_gb": round(bytes_to_gb(delta), 6),
                }
            )
        elif op.type == "exclude_cells":
            unknown = [cell_id for cell_id in op.cell_ids if cell_id not in post.cells]
            if unknown:
                raise ValueError(f"exclude_cells contains unknown cell_id(s): {unknown}")
            excluded_cells.update(op.cell_ids)
            removed = sum(post.cell_totals[cell_id]["traffic_bytes"] for cell_id in op.cell_ids)
            total_bytes -= removed
            operation_log.append(
                {
                    "type": op.type,
                    "cell_ids": op.cell_ids,
                    "traffic_removed_gb": round(bytes_to_gb(removed), 6),
                }
            )
        elif op.type == "set_traffic_window":
            assert op.cell_id and op.start_utc and op.end_utc and op.mode
            if op.cell_id not in post.cells:
                raise ValueError(f"set_traffic_window unknown cell_id: {op.cell_id}")
            start = format_utc(op.start_utc)
            end = format_utc(op.end_utc)
            start_idx = interval_index(start, post.feed_start, post.interval_minutes)
            end_idx = interval_index(end, post.feed_start, post.interval_minutes)
            old = sum(
                post.traffic_grid[op.cell_id][idx]
                for idx in range(max(0, start_idx), min(post.interval_count, end_idx))
            )
            new = 0.0 if op.mode == "zero" else float(old) * float(op.factor or 0.0)
            total_bytes += float(new) - float(old)
            operation_log.append(
                {
                    "type": op.type,
                    "cell_id": op.cell_id,
                    "start_utc": start,
                    "end_utc": end,
                    "mode": op.mode,
                    "factor": op.factor,
                    "traffic_delta_gb": round(bytes_to_gb(float(new) - float(old)), 6),
                }
            )
        elif op.type == "add_maintenance_window":
            assert op.ticket and op.site_id and op.start_ist and op.end_ist
            if op.site_id not in {cell["site_id"] for cell in post.cells.values()}:
                raise ValueError(f"add_maintenance_window unknown site_id: {op.site_id}")
            if op.ticket in existing_windows or any(w["ticket"] == op.ticket for w in added_windows):
                raise ValueError(f"duplicate maintenance ticket: {op.ticket}")
            start = parse_ist(op.start_ist)
            end = parse_ist(op.end_ist)
            assert start is not None and end is not None
            window = {
                "ticket": op.ticket,
                "site_id": op.site_id,
                "activity": op.activity or "",
                "start_ist": op.start_ist,
                "end_ist": op.end_ist,
                "start_utc": format_utc(start),
                "end_utc": format_utc(end),
            }
            added_windows.append(window)
            operation_log.append({"type": op.type, "window": window})

    post_a2 = round(bytes_to_gb(max(0.0, total_bytes)), 2)
    reclassified = removed_incidents = still_unplanned = 0
    post_incidents: list[dict[str, Any]] = []
    for incident in incidents:
        affected = set(incident["affected_cell_ids"])
        if excluded_cells and affected.issubset(excluded_cells):
            removed_incidents += 1
            continue
        classified = incident["classification"]
        if classified == "unplanned":
            for window in added_windows:
                if (
                    window["site_id"] == incident["site_id"]
                    and incident["start_utc"] >= window["start_utc"]
                    and incident["end_utc"] <= window["end_utc"]
                ):
                    classified = "planned"
                    reclassified += 1
                    break
        if classified == "unplanned":
            still_unplanned += 1
        post_incidents.append({**incident, "classification": classified})
    post_a3 = still_unplanned

    post_readiness = post.quality.get("readiness", {})
    comparison = {
        "baseline": {"A1": baseline_answers.get("A1"), "A2": baseline_a2, "A3": baseline_a3},
        "post_change": {"A6": post_a2, "A7": post_a3},
        "traffic_delta_gb": round(post_a2 - baseline_a2, 2),
        "incident_delta": post_a3 - baseline_a3,
        "reclassified_to_planned": reclassified,
        "incidents_removed_by_cell_exclusion": removed_incidents,
        "operations": operation_log,
        "added_maintenance_windows": added_windows,
        "excluded_cells": sorted(excluded_cells),
        "post_change_summary": {
            "clean_readings": post_readiness.get("clean_readings"),
            "missing_readings": post_readiness.get("missing_readings"),
            "duplicates_removed": post_readiness.get("duplicate_rows_removed"),
            "mean_prb": post.prb.get("mean_prb_2dp"),
            "planned_incidents": len(incidents) - post_a3 - removed_incidents,
            "unplanned_incidents": post_a3,
            "site_incidents": len(post_incidents),
            "sleeping_high_confidence": ", ".join(
                sorted(c["cell_id"] for c in post.sleeping if c.get("included_in_a5"))
            ),
        },
        "post_change_incidents": post_incidents,
    }
    if late_report is not None:
        comparison["late_rows"] = {key: late_report[key] for key in (
            "rows_in_file", "parsed", "malformed", "applied", "filled_gaps",
            "replaced_readings", "ignored_lower_ingest_seq", "outside_feed_range",
            "affected_cells", "older_than_2h_watermark", "watermark",
        )}

    store.change_request = {
        "status": "applied",
        "request_id": request.request_id,
        "description": request.description,
        "applied_at": utc_now(),
        "min_consecutive_down_intervals": threshold_value
        or int(settings.raw.get("analytics", {}).get("min_consecutive_down_intervals", 2)),
        "baseline_a2": baseline_a2,
        "baseline_a3": baseline_a3,
        "post_a2": post_a2,
        "post_a3": post_a3,
        "comparison": comparison,
        "request": request.model_dump(),
    }
    from app.engine import build_answers

    build_answers(store)
    return store.change_request


def change_request_view(store: NetworkStore, settings: Settings) -> dict[str, Any]:
    configured = load_change_request(settings)
    applied = store.change_request.get("status") == "applied"
    return {
        "configured": configured.model_dump(),
        "state": store.change_request,
        "latest_result": store.change_request if applied else None,
        "note": (
            "A6/A7 are computed on a post-change clone; A1-A5 remain the submitted baseline. "
            "Apply config/change_request.yaml with `python -m app.pipeline --apply-change-request` "
            "or POST a validated request to /api/change-request."
            if applied
            else "A6/A7 are PENDING until an approved change request is applied."
        ),
    }
