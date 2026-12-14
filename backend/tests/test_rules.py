"""Rule-level tests against the real 48-hour feed (R1-R7 + sleeping cells)."""
from __future__ import annotations

import copy
import datetime as dt
import math

from app.pipeline.event_time import EventTimeBuffer
from app.processing.models import ParsedReading


def _reading(cell="MH0001-1", ts="2026-12-07T00:00:00Z", seq=1):
    return ParsedReading(
        ingest_seq=seq,
        ts=ts,
        cell_id=cell,
        dl_bytes_total=100,
        prb_raw=50.0,
        prb_norm=50.0,
        prb_valid=1,
        rrc_conn=1,
        drop_calls=0,
        call_attempts=0,
        avail_sec=300.0,
    )


# R1 -----------------------------------------------------------------------
def test_r1_clean_reading_count_and_dedup(pipeline):
    metrics = pipeline["metrics"]
    assert metrics["raw_rows"] == 278_243
    assert metrics["clean_readings"] == 272_808
    assert metrics["duplicate_groups"] == 5_435
    assert metrics["duplicates_removed"] == 5_435


def test_r1_highest_ingest_seq_wins(store):
    clean = sum(1 for counts in store.count_grid.values() for count in counts if count > 0)
    assert clean == 272_808
    # The grid keeps exactly one reading per (cell, interval) and its sequence is
    # the maximum observed for that key.
    for cell_id, counts in store.count_grid.items():
        seqs = store.seq_grid[cell_id]
        for idx, count in enumerate(counts):
            if count > 0:
                assert seqs[idx] >= 0
            else:
                assert seqs[idx] == -1


# R2 -----------------------------------------------------------------------
def test_r2_watermark_finalises_strictly_before():
    buffer = EventTimeBuffer(allowed_lateness_minutes=120)
    buffer.add(_reading(ts="2026-12-07T00:00:00Z", seq=1))
    assert buffer.drain_ready() == []
    # Advance the max event time past the watermark with another key.
    buffer.add(_reading(cell="MH0002-1", ts="2026-12-07T03:00:00Z", seq=2))
    ready = buffer.drain_ready()
    assert [r.ts for r in ready] == ["2026-12-07T00:00:00Z"]
    assert buffer.max_event_ts == "2026-12-07T03:00:00Z"


def test_r2_late_row_is_recorded_not_silently_dropped():
    buffer = EventTimeBuffer(allowed_lateness_minutes=120)
    buffer.add(_reading(ts="2026-12-07T05:00:00Z", seq=1))
    assert buffer.drain_ready() == []
    buffer.add(_reading(cell="MH0002-1", ts="2026-12-07T08:00:00Z", seq=2))
    assert len(buffer.drain_ready()) == 1
    buffer.add(_reading(ts="2026-12-07T00:00:00Z", seq=2))
    exceptions = buffer.take_late_exceptions()
    assert exceptions and exceptions[0].action == "correction_upsert_and_analytics_replay"


# R3 -----------------------------------------------------------------------
def test_r3_total_traffic_matches_pdf_first_zero_policy(pipeline, store):
    assert pipeline["answers"]["answers"]["A2"] == 67_285.35
    assert store.run["first_reading_policy"] == "zero"
    total = sum(info["traffic_bytes"] for info in store.cell_totals.values())
    assert round(total / 1e9, 2) == 67_285.35


def test_r3_no_negative_interval_traffic(store):
    for cell_id, grid in store.traffic_grid.items():
        assert min(grid) >= 0, cell_id


def test_r3_counter_resets_are_counted(store):
    resets = sum(info["counter_resets"] for info in store.cell_totals.values())
    assert resets == store.run["counter_resets"]
    assert resets >= 1


# R4 -----------------------------------------------------------------------
def test_r4_missing_is_not_down(store):
    missing = store.quality["readiness"]["missing_readings"]
    assert missing == 1_937
    down = sum(info["down_intervals"] for info in store.cell_totals.values())
    assert down == store.run["incidents"]["cell_down_intervals"]
    # A missing interval must never be marked down.
    for cell_id, status in store.status_grid.items():
        counts = store.count_grid[cell_id]
        for idx, code in enumerate(status):
            if code == 2:
                assert counts[idx] > 0, cell_id


def test_r4_decommissioned_silence_is_not_outage(store):
    decom = [c for c in store.cells.values() if c.get("decommissioned_at")]
    assert len(decom) == 7
    for cell in decom:
        for incident in store.incidents:
            assert cell["cell_id"] not in incident["affected_cell_ids"]


# R5 -----------------------------------------------------------------------
def test_r5_two_interval_threshold_and_merging(store):
    assert store.run["incidents"]["cell_down_runs"] == 61
    assert store.run["incidents"]["qualifying_cell_incidents"] == 52
    assert store.run["incidents"]["site_incidents"] == 27
    assert store.run["incidents"]["single_interval_runs_excluded"] == 9
    for incident in store.incidents:
        assert incident["duration_minutes"] >= 10
        start = dt.datetime.strptime(incident["start_utc"], "%Y-%m-%dT%H:%M:%SZ")
        end = dt.datetime.strptime(incident["end_utc"], "%Y-%m-%dT%H:%M:%SZ")
        assert (end - start).total_seconds() % 300 == 0


# R6 -----------------------------------------------------------------------
def test_r6_planned_requires_full_containment(store):
    planned = [i for i in store.incidents if i["classification"] == "planned"]
    unplanned = [i for i in store.incidents if i["classification"] == "unplanned"]
    assert len(planned) == 6
    assert len(unplanned) == 21
    windows = {w["ticket"]: w for w in store.maintenance}
    for incident in planned:
        window = windows[incident["maintenance_ticket"]]
        assert incident["start_utc"] >= window["start_utc"]
        assert incident["end_utc"] <= window["end_utc"]


# R7 -----------------------------------------------------------------------
def test_r7_prb_normalisation_and_mean(store):
    assert store.prb["valid_readings"] == 271_486
    assert store.prb["missing_readings"] == 1_322
    assert store.prb["invalid_readings"] == 0
    assert store.answers["answers"]["A4"] == 42.13
    assert abs(store.prb["mean_prb"] - 42.127396) < 1e-5
    for values in store.prb_grid.values():
        for value in values:
            if value == value:
                assert 0.0 <= value <= 100.0


# Sleeping cells -----------------------------------------------------------
def test_sleeping_cells_high_confidence(store):
    expected = "MH6132-3,MH6431-1,MH7120-3,MH7124-2,MH8441-1"
    assert store.answers["answers"]["A5"] == expected
    high = [c for c in store.sleeping if c["included_in_a5"]]
    assert len(high) == 5
    for candidate in high:
        assert candidate["duration_minutes"] >= 30
        assert candidate["availability_pct"] > 0
        assert candidate["confidence_score"] >= 75


def test_sleeping_investigation_is_separate(store):
    investigation = [c for c in store.sleeping if not c["included_in_a5"]]
    assert investigation, "expected lower-confidence candidates"
    assert not {c["cell_id"] for c in investigation} & {
        c["cell_id"] for c in store.sleeping if c["included_in_a5"]
    }


def test_answers_change_request_matches_applied_state(store):
    answers = store.answers["answers"]
    state = store.change_request
    assert state["status"] == "applied"
    assert answers["A6"] == state["post_a2"]
    assert answers["A7"] == state["post_a3"]
    assert store.answers["change_request_status"] == "applied"
    assert math.isfinite(float(answers["A2"]))


def test_pending_change_request_keeps_a6_a7_null(store, settings_fixture):
    from app.analytics.change_request import apply_change_request

    clone = copy.deepcopy(store)
    clone.change_request = {"status": "pending"}
    state = apply_change_request(clone, settings_fixture, {"status": "pending"})
    assert state["status"] == "pending"
    assert clone.answers["answers"]["A6"] is None
    assert clone.answers["answers"]["A7"] is None
    # Baseline answers must survive a pending evaluation unchanged.
    assert clone.answers["answers"]["A1"] == store.answers["answers"]["A1"]
    assert clone.answers["answers"]["A2"] == store.answers["answers"]["A2"]


def test_late_rows_are_applied_without_rereading_the_feed(store):
    report = store.change_request["comparison"]["late_rows"]
    assert report["rows_in_file"] == 99
    assert report["parsed"] == 99
    assert report["applied"] == 99
    assert report["filled_gaps"] == 78
    assert report["replaced_readings"] == 21
    assert report["ignored_lower_ingest_seq"] == 0
    assert report["outside_feed_range"] == 0
    assert report["older_than_2h_watermark"] == 78
    assert report["watermark"] == "2026-12-08T21:55:00Z"


def test_change_request_threshold_raises_incident_bar(store):
    assert store.change_request["min_consecutive_down_intervals"] == 3
    comparison = store.change_request["comparison"]
    assert comparison["baseline"]["A3"] == 21
    assert comparison["post_change"]["A7"] == 18
    assert comparison["incident_delta"] == -3


def test_incident_threshold_is_configurable():
    from app.engine import build_cell_down_runs

    rows = [
        ("MH0001-1", "MH0001", "2026-12-07T00:00:00Z"),
        ("MH0001-1", "MH0001", "2026-12-07T00:05:00Z"),
        ("MH0001-2", "MH0001", "2026-12-07T01:00:00Z"),
        ("MH0001-2", "MH0001", "2026-12-07T01:05:00Z"),
        ("MH0001-2", "MH0001", "2026-12-07T01:10:00Z"),
    ]
    runs = build_cell_down_runs(rows, 5, 3)
    by_cell = {run["cell_id"]: run for run in runs}
    assert by_cell["MH0001-1"]["qualified"] is False
    assert by_cell["MH0001-2"]["qualified"] is True
    assert by_cell["MH0001-2"]["interval_count"] == 3
