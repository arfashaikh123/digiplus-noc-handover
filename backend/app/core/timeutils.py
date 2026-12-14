"""UTC/IST time helpers.

The KPI feed is UTC; maintenance files are India Standard Time. All persisted
timestamps use the canonical ``YYYY-MM-DDTHH:MM:SSZ`` representation so SQLite
lexicographic comparisons are also chronological comparisons.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
try:
    IST = ZoneInfo("Asia/Kolkata")
except Exception:  # pragma: no cover - tzdata fallback
    IST = dt.timezone(dt.timedelta(hours=5, minutes=30), name="IST")

TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def parse_utc(value: str | dt.datetime | None) -> dt.datetime | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        parsed = value
    else:
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        parsed = dt.datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def parse_ist(value: str | dt.datetime | None) -> dt.datetime | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        parsed = value
    else:
        text = value.strip()
        if not text:
            return None
        parsed = dt.datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=IST)
    return parsed.astimezone(UTC)


def format_utc(value: str | dt.datetime) -> str:
    parsed = parse_utc(value)
    if parsed is None:
        raise ValueError("timestamp is required")
    return parsed.strftime(TIMESTAMP_FORMAT)


def iso_utc(value: dt.datetime) -> str:
    return value.astimezone(UTC).strftime(TIMESTAMP_FORMAT)


def interval_index(value: str | dt.datetime, feed_start: str | dt.datetime, interval_minutes: int = 5) -> int:
    start = parse_utc(feed_start)
    current = parse_utc(value)
    assert start is not None and current is not None
    delta = current - start
    return int(delta.total_seconds() // (interval_minutes * 60))


def add_minutes(value: str | dt.datetime, minutes: int) -> str:
    parsed = parse_utc(value)
    assert parsed is not None
    return iso_utc(parsed + dt.timedelta(minutes=minutes))


def is_exactly_consecutive(previous: str | dt.datetime, current: str | dt.datetime, minutes: int = 5) -> bool:
    prev = parse_utc(previous)
    cur = parse_utc(current)
    assert prev is not None and cur is not None
    return (cur - prev) == dt.timedelta(minutes=minutes)
