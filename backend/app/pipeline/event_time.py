"""R2 event-time buffering with a two-hour allowed-lateness watermark.

Rows are not trusted to be in timestamp order. Buckets are finalised only when
their timestamp is strictly older than ``max_event_timestamp - allowed_lateness``.
A row exactly on the boundary remains buffered, preserving late rows that arrive
at the two-hour limit.

If a row arrives after its bucket was finalised, it is recorded as a late-data
exception and applied deterministically through the highest-``ingest_seq``
per-key winner. All downstream analytics are replayed from the final grids, so
the result is independent of flush timing.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Iterable

from app.core.timeutils import format_utc, parse_utc
from app.processing.models import LateException, ParsedReading


class EventTimeBuffer:
    def __init__(self, allowed_lateness_minutes: int = 120) -> None:
        self.allowed_lateness = dt.timedelta(minutes=allowed_lateness_minutes)
        self._buffer: dict[tuple[str, str], ParsedReading] = {}
        self.max_event_ts: str | None = None
        self.watermark: str | None = None
        self.max_buffer_size = 0
        self.late_exceptions: list[LateException] = []
        self.rows_seen = 0
        self.duplicate_versions = 0

    def add(self, record: ParsedReading) -> bool:
        """Add one parsed row. Returns True when it is beyond the watermark."""
        self.rows_seen += 1
        if self.max_event_ts is None or record.ts > self.max_event_ts:
            self.max_event_ts = record.ts
        max_dt = parse_utc(self.max_event_ts)
        assert max_dt is not None
        self.watermark = format_utc(max_dt - self.allowed_lateness)
        is_late = record.ts < self.watermark

        key = (record.cell_id, record.ts)
        existing = self._buffer.get(key)
        if existing is None:
            self._buffer[key] = record
        elif record.ingest_seq > existing.ingest_seq:
            self._buffer[key] = record
            self.duplicate_versions += 1
        else:
            self.duplicate_versions += 1

        if is_late:
            self.late_exceptions.append(
                LateException(
                    cell_id=record.cell_id,
                    ts=record.ts,
                    ingest_seq=record.ingest_seq,
                    watermark=self.watermark,
                    reason="event timestamp is older than the allowed-lateness watermark",
                    action="correction_upsert_and_analytics_replay",
                )
            )
        self.max_buffer_size = max(self.max_buffer_size, len(self._buffer))
        return is_late

    def add_many(self, records: Iterable[ParsedReading]) -> int:
        late = 0
        for record in records:
            late += int(self.add(record))
        return late

    def drain_ready(self) -> list[ParsedReading]:
        """Remove and return buckets strictly older than the watermark."""
        if self.watermark is None:
            return []
        ready_keys = [key for key in self._buffer if key[1] < self.watermark]
        return self._pop_sorted(ready_keys)

    def flush_all(self) -> list[ParsedReading]:
        return self._pop_sorted(list(self._buffer.keys()))

    def _pop_sorted(self, keys: list[tuple[str, str]]) -> list[ParsedReading]:
        # Deterministic event-time order. Cell ID breaks ties at the same ts so
        # repeated runs produce byte-identical database writes.
        keys.sort(key=lambda item: (item[1], item[0]))
        records = [self._buffer.pop(key) for key in keys]
        return records

    def take_late_exceptions(self) -> list[LateException]:
        exceptions = self.late_exceptions
        self.late_exceptions = []
        return exceptions

    @property
    def buffered_keys(self) -> int:
        return len(self._buffer)
