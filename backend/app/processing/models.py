"""Normalised record types shared by pipeline workers and the reducer."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class ParsedReading:
    ingest_seq: int
    ts: str  # canonical UTC YYYY-MM-DDTHH:MM:SSZ
    cell_id: str
    dl_bytes_total: int
    prb_raw: float | None
    prb_norm: float | None
    prb_valid: int
    rrc_conn: int | None
    drop_calls: int | None
    call_attempts: int | None
    avail_sec: float
    prb_status: str = "ok"


@dataclass(slots=True)
class ParseIssue:
    row_number: int
    cell_id: str | None
    ts: str | None
    reason: str
    raw_excerpt: str | None = None


@dataclass(slots=True)
class LateException:
    cell_id: str
    ts: str
    ingest_seq: int
    watermark: str | None
    reason: str
    action: str


@dataclass(slots=True)
class BatchResult:
    batch_number: int
    records: list[ParsedReading]
    issues: list[ParseIssue]
    malformed_rows: int
    prb_missing: int
    prb_invalid: int
    unknown_cells: int
