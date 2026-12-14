"""API contract and pipeline/API consistency tests."""
from __future__ import annotations

import json
from pathlib import Path

ENDPOINTS = [
    "/api/health",
    "/api/summary",
    "/api/answers",
    "/api/quality",
    "/api/cells?limit=5",
    "/api/timeline?day=2",
    "/api/network-map?interval_index=300",
    "/api/incidents",
    "/api/sleeping-cells",
    "/api/traffic?group_by=vendor",
    "/api/prb?group_by=cluster",
    "/api/clusters",
    "/api/vendors",
    "/api/maintenance",
    "/api/pipeline/status",
    "/api/pipeline/runs",
    "/api/change-request",
    "/openapi.json",
]


def test_every_response_has_top_level_handover_ref(client):
    for path in ENDPOINTS:
        response = client.get(path)
        assert response.status_code == 200, path
        body = response.json()
        assert body["handover_ref"] == "NOC-5900", path


def test_error_responses_keep_handover_ref(client):
    missing = client.get("/api/unknown-route")
    assert missing.status_code == 404
    assert missing.json()["handover_ref"] == "NOC-5900"

    invalid = client.get("/api/cells?limit=0")
    assert invalid.status_code == 422
    assert invalid.json()["handover_ref"] == "NOC-5900"


def test_api_answers_match_pipeline_outputs(client, pipeline, store):
    body = client.get("/api/answers").json()["data"]
    assert body["answers"] == pipeline["answers"]["answers"]
    assert body["answers"] == store.answers["answers"]
    state = store.change_request
    expected = {
        "A1": 272_808,
        "A2": 67_285.35,
        "A3": 21,
        "A4": 42.13,
        "A5": "MH6132-3,MH6431-1,MH7120-3,MH7124-2,MH8441-1",
        "A6": state["post_a2"],
        "A7": state["post_a3"],
    }
    assert body["answers"] == expected
    assert state["status"] == "applied"
    on_disk = json.loads(Path(pipeline["outputs"]["answers"]).read_text(encoding="utf-8"))
    assert on_disk["answers"] == body["answers"]


def test_summary_cards_are_consistent(client):
    data = client.get("/api/summary").json()["data"]
    assert data["cards"]["total_cells"] == 480
    assert data["cards"]["active_cells"] == 473
    assert data["cards"]["decommissioned_cells"] == 7
    assert data["cards"]["unplanned_incidents"] == 21
    assert data["cards"]["sleeping_suspects"] == 5
    assert data["cards"]["total_traffic_gb"] == 67_285.35


def test_cell_detail_and_timeseries(client):
    detail = client.get("/api/cells/MH6132-3").json()["data"]
    assert detail["totals"]["sleeping_suspect"] is True
    series = client.get("/api/cells/MH6132-3/timeseries?day=2").json()["data"]
    assert series["range"]["points"] == 288
    assert len(series["points"]) == 288
    assert all("status_explanation" in point for point in series["points"])


def test_network_map_marks_missing_and_decommissioned(client, store):
    data = client.get("/api/network-map?interval_index=300").json()["data"]
    counts = data["counts"]
    ts = data["ts"]
    expected_decom = sum(
        1 for cell in store.cells.values()
        if cell.get("decommissioned_at") and cell["decommissioned_at"] <= ts
    )
    assert sum(counts.values()) == 480
    assert counts["decommissioned"] == expected_decom == 3


def test_incident_lists_and_filters(client):
    planned = client.get("/api/incidents?classification=planned").json()["data"]
    unplanned = client.get("/api/incidents?classification=unplanned").json()["data"]
    assert planned["summary"]["planned"] == 6
    assert unplanned["summary"]["unplanned"] == 21
    detail = client.get(f"/api/incidents/{unplanned['items'][0]['incident_id']}").json()["data"]
    assert detail["incident"]["classification"] == "unplanned"


def test_sleeping_cells_exposes_a5_and_investigation(client):
    data = client.get("/api/sleeping-cells").json()["data"]
    assert data["a5"] == "MH6132-3,MH6431-1,MH7120-3,MH7124-2,MH8441-1"
    assert data["high_confidence_count"] == 5
    assert data["investigation_count"] >= 1


def test_change_request_pending_and_validation(client):
    pending = client.post("/api/change-request", json={"status": "pending"})
    assert pending.status_code == 200
    assert pending.json()["data"]["status"] == "pending"
    assert client.get("/api/answers").json()["data"]["answers"]["A6"] is None

    invalid = client.post(
        "/api/change-request",
        json={"status": "applied", "operations": []},
    )
    assert invalid.status_code == 422
    assert invalid.json()["handover_ref"] == "NOC-5900"

    # Restore the configured (applied) request so later tests see the final state.
    configured = client.get("/api/change-request").json()["data"]["configured"]
    restored = client.post("/api/change-request", json=configured)
    assert restored.status_code == 200
    assert restored.json()["data"]["status"] == "applied"
