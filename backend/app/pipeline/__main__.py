"""CLI: run the complete pipeline.

    cd backend
    python -m app.pipeline --workers 1
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.config import load_settings
from app.services.pipeline_service import run_pipeline


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the DigiPlus NOC pipeline")
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--state", type=Path, default=None)
    parser.add_argument("--kpi", type=Path, default=None)
    parser.add_argument("--cells", type=Path, default=None)
    parser.add_argument("--maintenance", type=Path, default=None)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--no-outputs", action="store_true")
    parser.add_argument(
        "--apply-change-request",
        action="store_true",
        help="Apply config/change_request.yaml to the stored state (no feed re-read).",
    )
    args = parser.parse_args()

    settings = load_settings()
    if args.apply_change_request:
        from app.analytics.change_request import apply_change_request
        from app.engine import write_outputs
        from app.store import load_store, save_store

        store = load_store(settings.state_path)
        if store is None:
            raise SystemExit(
                f"No processed state at {settings.state_path}; run the pipeline first."
            )
        state = apply_change_request(store, settings)
        save_store(store, settings.state_path)
        outputs = write_outputs(store, settings)
        print(json.dumps(
            {
                "change_request": {
                    "request_id": state.get("request_id"),
                    "status": state.get("status"),
                    "post_a2": state.get("post_a2"),
                    "post_a3": state.get("post_a3"),
                },
                "answers": store.answers["answers"],
                "outputs": outputs,
            },
            indent=2,
        ))
        return 0

    result = run_pipeline(
        workers=args.workers,
        settings=settings,
        state_path=args.state,
        kpi_path=args.kpi,
        cells_path=args.cells,
        maintenance_path=args.maintenance,
        write_outputs_flag=not args.no_outputs,
        batch_size=args.batch_size,
    )
    print(json.dumps(
        {
            "run_id": result["run_id"],
            "status": result["status"],
            "workers": result["workers"],
            "metrics": result["metrics"],
            "answers": result["answers"]["answers"],
            "outputs": result["outputs"],
        },
        indent=2,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
