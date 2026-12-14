"""Export a read-only API snapshot for the Cloudflare deployment.

Run the local backend first (see run.bat), then:

    .venv\\Scripts\\python.exe cloudflare/export_snapshot.py

This copies the built dashboard (frontend/dist) into cloudflare/public and
writes the API datasets the Worker serves (cloudflare/public/api-data/).
Per-cell timeseries are compacted to [traffic_bytes, prb, status_code,
avail_sec] tuples; the interval network map is compacted to one status-code
string per interval, reconstructed from the in-memory store grids.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

BASE = os.environ.get("DIGIPLUS_API_BASE", "http://127.0.0.1:8010").rstrip("/")
PUBLIC = ROOT / "cloudflare" / "public"
DATA = PUBLIC / "api-data"
DIST = ROOT / "frontend" / "dist"


def write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")


def main() -> None:
    started = time.time()
    if not (DIST / "index.html").exists():
        raise SystemExit(f"frontend build missing at {DIST} - run `npm.cmd run build` in frontend/ first")

    if PUBLIC.exists():
        shutil.rmtree(PUBLIC)
    shutil.copytree(DIST, PUBLIC)
    # The local build uses Vite base "/dashboard/" (FastAPI mounts it there).
    # On Cloudflare the bundle is served from the root, so rewrite the baked
    # asset/logo URLs in the copied text files only (source dist untouched).
    for path in PUBLIC.rglob("*"):
        if path.is_file() and path.suffix in {".html", ".js", ".css"}:
            raw = path.read_bytes()
            if b"/dashboard/" in raw:
                path.write_bytes(raw.replace(b"/dashboard/", b"/"))
    print("rewrote /dashboard/ asset base -> / in copied bundle")
    (DATA / "series").mkdir(parents=True, exist_ok=True)
    print(f"copied dashboard bundle -> {PUBLIC}")

    client = httpx.Client(base_url=BASE, timeout=60)

    def get_data(path: str):
        response = client.get(path)
        response.raise_for_status()
        body = response.json()
        if body.get("status") != "success":
            raise RuntimeError(f"{path} returned status={body.get('status')}: {body.get('message')}")
        return body["data"]

    datasets = {
        "health.json": "/api/health",
        "summary.json": "/api/summary",
        "answers.json": "/api/answers",
        "quality.json": "/api/quality",
        "sleeping-cells.json": "/api/sleeping-cells",
        "vendors.json": "/api/vendors",
        "clusters.json": "/api/clusters",
        "maintenance.json": "/api/maintenance",
        "traffic-vendor.json": "/api/traffic?group_by=vendor",
        "pipeline-status.json": "/api/pipeline/status",
        "pipeline-runs.json": "/api/pipeline/runs",
        "pipeline-benchmark.json": "/api/pipeline/benchmark",
        "change-request.json": "/api/change-request",
        "prb-interval-day1.json": "/api/prb?group_by=interval&day=1",
        "prb-interval-day2.json": "/api/prb?group_by=interval&day=2",
        "prb-interval-day2-limit3.json": "/api/prb?group_by=interval&day=2&limit=3",
        "prb-interval-all.json": "/api/prb?group_by=interval",
    }
    for name, path in datasets.items():
        write_json(DATA / name, get_data(path))
        print(f"exported {name}")

    timeline = get_data("/api/timeline?start_index=0&end_index=576")
    if len(timeline["items"]) != 576:
        raise RuntimeError(f"expected 576 timeline points, got {len(timeline['items'])}")
    write_json(DATA / "timeline.json", timeline["items"])
    print("exported timeline.json (576 points)")

    cells = get_data("/api/cells?limit=500&sort=cell_id")
    write_json(DATA / "cells.json", cells)
    print(f"exported cells.json ({cells['total']} cells)")

    incidents = get_data("/api/incidents?limit=500")
    write_json(DATA / "incidents.json", incidents)
    print(f"exported incidents.json ({len(incidents['items'])} incidents)")

    # ---- compact per-cell timeseries + status meta -----------------------
    statuses: dict[int, dict] = {}
    names = {0: "unknown", 1: "available", 2: "down", 3: "decommissioned"}
    for cell in cells["items"]:
        cid = cell["cell_id"]
        points = []
        total = 0.0
        for day in (1, 2):
            series = get_data(f"/api/cells/{cid}/timeseries?day={day}")
            total = series["total_traffic_gb"]
            for point in series["points"]:
                code = point["status_code"]
                statuses[code] = {"status": point["status"], "explanation": point["status_explanation"]}
                avail = point["avail_sec"]
                points.append([
                    None if point["traffic_bytes"] is None else int(point["traffic_bytes"]),
                    point["prb_norm"],
                    code,
                    None if avail is None else int(avail),
                ])
        points.sort(key=lambda _p: 0)  # already time-ordered (day1 then day2)
        write_json(DATA / "series" / f"{cid}.json", {"c": cid, "t": total, "p": points})
    missing_codes = sorted(set(names) - set(statuses))
    if missing_codes:
        raise RuntimeError(f"status codes never observed in series: {missing_codes} (meta={statuses})")
    write_json(DATA / "series-meta.json", {"statuses": {str(k): v for k, v in sorted(statuses.items())}})
    print(f"exported {cells['total']} compact series + meta { {k: v['status'] for k, v in sorted(statuses.items())} }")

    # ---- compact network map from the store grids ------------------------
    from app.config import load_settings
    from app.store import load_store

    settings = load_settings()
    store = load_store(settings.state_path)
    if store is None:
        raise SystemExit(f"no processed state at {settings.state_path} - run the pipeline first")

    sample_map = get_data("/api/network-map?interval_index=288")
    skeleton = [
        {
            "cluster": cluster["cluster"],
            "cells": cluster["cells"],
            "sites": [
                {"site_id": site["site_id"], "cells": [c["cell_id"] for c in site["cells"]]}
                for site in cluster["sites"]
            ],
        }
        for cluster in sample_map["clusters"]
    ]
    flat_order = [cid for cluster in skeleton for site in cluster["sites"] for cid in site["cells"]]
    expected_codes = "".join(str(c["status_code"]) for cluster in sample_map["clusters"] for site in cluster["sites"] for c in site["cells"])
    intervals = []
    for idx in range(store.interval_count):
        codes = "".join(str(store.status_grid[cid][idx]) for cid in flat_order)
        counts = {
            "available": codes.count("1"),
            "down": codes.count("2"),
            "unknown": codes.count("0"),
            "decommissioned": codes.count("3"),
        }
        intervals.append({"counts": counts, "codes": codes})
    if intervals[288]["codes"] != expected_codes:
        raise RuntimeError("network-map codes mismatch at interval 288 vs live API")
    write_json(DATA / "network-map.json", {"legend": sample_map["legend"], "skeleton": skeleton, "intervals": intervals})
    print(f"exported network-map.json (576 intervals, verified against live API at 288)")

    total_bytes = sum(p.stat().st_size for p in PUBLIC.rglob("*") if p.is_file())
    print(f"snapshot ready: {PUBLIC} ({total_bytes / 1e6:.1f} MB, {time.time() - started:.1f}s) - deploy with: cd cloudflare && npx wrangler deploy")


if __name__ == "__main__":
    main()
