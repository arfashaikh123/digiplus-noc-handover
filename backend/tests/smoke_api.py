"""Smoke-test every API route and the handover_ref contract."""
from __future__ import annotations

import json
import sys
import time

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8010"
PATHS = [
    "/api/health",
    "/api/summary",
    "/api/answers",
    "/api/quality",
    "/api/cells?limit=3",
    "/api/cells/MH6132-3",
    "/api/cells/MH6132-3/timeseries?day=2",
    "/api/timeline?day=2",
    "/api/network-map?interval_index=300",
    "/api/incidents?classification=unplanned",
    "/api/incidents/INC-0001",
    "/api/sleeping-cells",
    "/api/traffic?group_by=vendor",
    "/api/prb?group_by=interval&day=2",
    "/api/clusters",
    "/api/vendors",
    "/api/maintenance",
    "/api/pipeline/status",
    "/api/pipeline/runs",
    "/api/pipeline/benchmark",
    "/api/change-request",
    "/openapi.json",
    "/api/does-not-exist",
    "/api/cells?limit=0",
]

with httpx.Client(timeout=60.0) as client:
    for attempt in range(60):
        try:
            client.get(f"{BASE}/api/health")
            break
        except httpx.HTTPError:
            time.sleep(0.5)
    failures = 0
    for path in PATHS:
        response = client.get(f"{BASE}{path}")
        try:
            body = response.json()
        except json.JSONDecodeError:
            print(f"FAIL {path}: non-JSON response")
            failures += 1
            continue
        has_ref = isinstance(body, dict) and body.get("handover_ref") == "NOC-5900"
        status = "ok  " if has_ref else "FAIL"
        if not has_ref:
            failures += 1
        detail = ""
        data = body.get("data") if isinstance(body, dict) else None
        if isinstance(data, dict):
            for key in ("total", "count", "high_confidence_count", "overall_mean_prb"):
                if key in data:
                    detail += f" {key}={data[key]}"
        print(f"{status} {response.status_code:3d} {path}{detail}")
        if path == "/api/answers" and has_ref:
            print("      answers:", json.dumps(body["data"]["answers"]))
    print(f"\nfailures={failures}")
    sys.exit(1 if failures else 0)
