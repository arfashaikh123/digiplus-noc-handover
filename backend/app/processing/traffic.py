"""R3 traffic calculation from a monotonic per-cell counter."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Iterator


@dataclass(slots=True)
class TrafficPoint:
    counter: int
    traffic_bytes: float
    counter_reset: bool


class TrafficAccumulator:
    """Stateful per-cell counter differ.

    The assessment PDF (R3) says the first reading counts as zero. A
    configurable ``include`` policy exists for exploratory comparison, but
    ``zero`` is the default used for assessment answers.
    """

    def __init__(self, first_reading_policy: str = "zero") -> None:
        if first_reading_policy not in {"zero", "include"}:
            raise ValueError("first_reading_policy must be 'zero' or 'include'")
        self.first_reading_policy = first_reading_policy
        self.previous: int | None = None
        self.reset_count = 0

    def update(self, current_counter: int) -> TrafficPoint:
        counter = int(current_counter)
        reset = False
        if self.previous is None:
            traffic = float(counter) if self.first_reading_policy == "include" else 0.0
        elif counter < self.previous:
            # Counter restart: the reading itself is the traffic since restart.
            traffic = float(counter)
            reset = True
            self.reset_count += 1
        else:
            traffic = float(counter - self.previous)
        self.previous = counter
        return TrafficPoint(counter=current_counter, traffic_bytes=max(0.0, traffic), counter_reset=reset)


def calculate_cell_traffic(
    counters: Iterable[int], first_reading_policy: str = "zero"
) -> Iterator[TrafficPoint]:
    accumulator = TrafficAccumulator(first_reading_policy)
    for counter in counters:
        yield accumulator.update(counter)


def bytes_to_gb(value: float, bytes_per_gb: float = 1_000_000_000) -> float:
    return float(value) / float(bytes_per_gb)
