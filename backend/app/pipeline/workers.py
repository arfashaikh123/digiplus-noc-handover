"""Streaming CSV reader and process-pool parsing workers."""
from __future__ import annotations

import csv
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from app.core.timeutils import format_utc
from app.processing.models import BatchResult, ParseIssue, ParsedReading
from app.processing.prb import normalize_prb

REQUIRED_COLUMNS = {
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

_WORKER_VENDOR_MAP: dict[str, str] = {}
_WORKER_PRB_MULTIPLIERS: dict[str, float] = {}
_WORKER_PRB_MIN = 0.0
_WORKER_PRB_MAX = 100.0


def init_worker(
    vendor_map: dict[str, str],
    prb_multipliers: dict[str, float],
    prb_min: float,
    prb_max: float,
) -> None:
    """Initialise per-process parsing state exactly once per worker."""
    global _WORKER_VENDOR_MAP, _WORKER_PRB_MULTIPLIERS, _WORKER_PRB_MIN, _WORKER_PRB_MAX
    _WORKER_VENDOR_MAP = vendor_map
    _WORKER_PRB_MULTIPLIERS = prb_multipliers
    _WORKER_PRB_MIN = float(prb_min)
    _WORKER_PRB_MAX = float(prb_max)


def _int_or_none(value: str | None) -> int | None:
    if value is None or not str(value).strip():
        return None
    return int(float(value))


def parse_batch(payload: tuple[int, list[dict[str, str]], int]) -> BatchResult:
    """Parse and normalise one bounded batch. Must be top-level to pickle."""
    batch_number, rows, first_row_number = payload
    records: list[ParsedReading] = []
    issues: list[ParseIssue] = []
    malformed = 0
    prb_missing = 0
    prb_invalid = 0
    unknown_cells = 0

    for offset, row in enumerate(rows):
        row_number = first_row_number + offset
        cell_id = (row.get("cell_id") or "").strip()
        if not cell_id:
            malformed += 1
            issues.append(ParseIssue(row_number, None, row.get("ts"), "missing cell_id"))
            continue
        vendor = _WORKER_VENDOR_MAP.get(cell_id)
        if vendor is None:
            malformed += 1
            unknown_cells += 1
            issues.append(ParseIssue(row_number, cell_id, row.get("ts"), "cell_id not in cells.csv"))
            continue
        try:
            seq = int(str(row.get("ingest_seq", "")).strip())
            ts = format_utc((row.get("ts") or "").strip())
            dl = int(float(str(row.get("dl_bytes_total", "")).strip()))
            avail = float(str(row.get("avail_sec", "")).strip())
            rrc = _int_or_none(row.get("rrc_conn"))
            drops = _int_or_none(row.get("drop_calls"))
            attempts = _int_or_none(row.get("call_attempts"))
            if dl < 0 or avail < 0:
                raise ValueError("negative counter or availability")
        except (TypeError, ValueError) as exc:
            malformed += 1
            issues.append(
                ParseIssue(
                    row_number,
                    cell_id,
                    row.get("ts"),
                    f"invalid numeric/timestamp field: {exc}",
                )
            )
            continue

        raw_prb = row.get("prb_util")
        prb_norm, prb_ok, prb_status = normalize_prb(
            raw_prb,
            vendor,
            _WORKER_PRB_MULTIPLIERS,
            _WORKER_PRB_MIN,
            _WORKER_PRB_MAX,
        )
        if prb_status == "missing":
            prb_missing += 1
        elif not prb_ok:
            prb_invalid += 1
        try:
            prb_raw = float(raw_prb) if raw_prb is not None and str(raw_prb).strip() else None
        except (TypeError, ValueError):
            prb_raw = None

        records.append(
            ParsedReading(
                ingest_seq=seq,
                ts=ts,
                cell_id=cell_id,
                dl_bytes_total=dl,
                prb_raw=prb_raw,
                prb_norm=prb_norm,
                prb_valid=1 if prb_ok else 0,
                rrc_conn=rrc,
                drop_calls=drops,
                call_attempts=attempts,
                avail_sec=avail,
                prb_status=prb_status,
            )
        )

    return BatchResult(
        batch_number=batch_number,
        records=records,
        issues=issues,
        malformed_rows=malformed,
        prb_missing=prb_missing,
        prb_invalid=prb_invalid,
        unknown_cells=unknown_cells,
    )


def validate_headers(path: str | Path) -> None:
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        try:
            headers = next(reader)
        except StopIteration as exc:
            raise ValueError(f"{path} is empty") from exc
    missing = REQUIRED_COLUMNS - set(headers)
    if missing:
        raise ValueError(f"{path} is missing required columns: {sorted(missing)}")


def iter_batches(
    path: str | Path, batch_size: int = 4000
) -> Iterator[tuple[int, list[dict[str, str]], int]]:
    """Yield bounded lists of rows without loading the CSV into memory."""
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"{path} has no header")
        missing = REQUIRED_COLUMNS - set(reader.fieldnames)
        if missing:
            raise ValueError(f"{path} is missing required columns: {sorted(missing)}")
        batch: list[dict[str, str]] = []
        batch_number = 0
        row_number = 1  # header consumes line 1
        for row in reader:
            row_number += 1
            batch.append(row)
            if len(batch) >= batch_size:
                yield batch_number, batch, row_number - len(batch) + 1
                batch_number += 1
                batch = []
        if batch:
            yield batch_number, batch, row_number - len(batch) + 1


def count_csv_rows(path: str | Path) -> int:
    """Cheap fallback counter; the streaming run counts rows as it reads."""
    total = 0
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for _ in reader:
            total += 1
    return total
