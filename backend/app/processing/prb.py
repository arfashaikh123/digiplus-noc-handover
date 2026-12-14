"""PRB normalisation and validation.

The data dictionary is wrong for at least one vendor. Observed evidence from
the supplied feed:

    ALPHA   values 0..99.5     -> already percent
    BRAVO   values 0..99.5     -> already percent
    CHARLIE values 0..0.995    -> ratio, multiply by 100

The vendor comes from cells.csv, never from a row-level heuristic. Invalid
values are reported and excluded from averages; they are never clamped.
"""
from __future__ import annotations

from typing import Mapping


def normalize_prb(
    raw_value: str | float | int | None,
    vendor: str,
    multipliers: Mapping[str, float],
    min_valid: float = 0.0,
    max_valid: float = 100.0,
) -> tuple[float | None, bool, str]:
    """Return (normalised_percent, is_valid, status)."""
    if raw_value is None or (isinstance(raw_value, str) and not raw_value.strip()):
        return None, False, "missing"
    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        return None, False, "invalid_numeric"

    multiplier = multipliers.get(vendor)
    if multiplier is None:
        return None, False, "unknown_vendor"

    normalised = value * float(multiplier)
    if normalised != normalised:  # NaN
        return None, False, "invalid_nan"
    if normalised < min_valid or normalised > max_valid:
        return None, False, "out_of_bounds"
    return normalised, True, "ok"
