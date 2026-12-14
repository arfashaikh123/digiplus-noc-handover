"""Throughput benchmark for the real streaming pipeline.

Usage (from backend/):
    python -m app.benchmark --workers 1
    python -m app.benchmark --workers 4

Each run uses the same source CSV and configuration. Results are merged into
output/pipeline_benchmark.json instead of overwriting the other worker count.
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT, load_settings
from app.services.pipeline_service import run_pipeline


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name, dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark the real DigiPlus pipeline")
    parser.add_argument("--workers", type=int, required=True, choices=[1, 2, 4, 8])
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--db", type=Path, default=None)
    args = parser.parse_args()

    settings = load_settings()
    bench_dir = PROJECT_ROOT / "output" / "benchmarks"
    state_path = args.db or bench_dir / f"state_w{args.workers}.pkl.gz"
    benchmark_path = PROJECT_ROOT / "output" / "pipeline_benchmark.json"

    started_wall = time.perf_counter()
    result = run_pipeline(
        workers=args.workers,
        settings=settings,
        state_path=state_path,
        output_dir=bench_dir,
        write_outputs_flag=False,
        benchmark_mode=True,
        batch_size=args.batch_size,
        publish=False,
    )
    total_wall = time.perf_counter() - started_wall
    metrics = result["metrics"]

    existing: dict[str, Any] = {}
    if benchmark_path.exists():
        try:
            existing = json.loads(benchmark_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing = {}
    runs = existing.get("runs", {})
    key = f"workers_{args.workers}"
    runs[key] = {
        "workers": args.workers,
        "run_id": result["run_id"],
        "raw_rows": metrics["raw_rows"],
        "clean_readings": metrics["clean_readings"],
        "duplicates_removed": metrics["duplicates_removed"],
        "wall_clock_seconds": round(metrics["duration_seconds"], 4),
        "benchmark_script_wall_seconds": round(total_wall, 4),
        "rows_per_second": metrics["rows_per_second"],
        "peak_memory_mb": metrics["peak_memory_mb"],
        "parse_seconds": metrics["parse_seconds"],
        "ingest_seconds": metrics["ingest_seconds"],
        "analytics_seconds": metrics["analytics_seconds"],
        "batch_size": metrics.get("batch_size", args.batch_size),
        "state_path": str(state_path),
        "measured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_hashes": result["source_hashes"],
    }
    comparison = existing.get("comparison", {})
    if "workers_1" in runs and "workers_4" in runs:
        one = runs["workers_1"]["wall_clock_seconds"]
        four = runs["workers_4"]["wall_clock_seconds"]
        comparison = {
            "one_worker_seconds": one,
            "four_worker_seconds": four,
            "speedup_1_to_4": round(one / four, 3) if four else None,
            "rows_per_second_1": runs["workers_1"]["rows_per_second"],
            "rows_per_second_4": runs["workers_4"]["rows_per_second"],
            "honest_note": (
                "Measured on this machine and dataset. Process startup and IPC "
                "overhead can outweigh parallel parsing gains for a ~278k-row CSV."
            ),
        }
    payload = {
        "handover_ref": settings.handover_ref,
        "dataset": {
            "kpi_path": str(settings.kpi_path),
            "raw_rows": metrics["raw_rows"],
            "clean_readings": metrics["clean_readings"],
        },
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "runs": runs,
        "comparison": comparison,
    }
    _atomic_write(benchmark_path, json.dumps(payload, indent=2) + "\n")
    print(json.dumps(runs[key], indent=2))
    print(f"\nWrote {benchmark_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
