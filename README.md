DGP1.eyJ2IjoxLCJyIjoiMjQyMjcxIiwibiI6Ik1vaGQgQXJmYSBTaGFpa2giLCJzIjoxNzk3MjI2NzgzNTA0LCJhIjp7ImExIjoiMjcyODA4IiwiYTIiOiI2NzI4NS4zNSIsImEzIjoiMjEiLCJhNCI6IjQyLjEzIiwiYTUiOiJNSDYxMzItMyxNSDY0MzEtMSxNSDcxMjAtMyxNSDcxMjQtMixNSDg0NDEtMSIsImE2IjoiNjcyODYuMjIiLCJhNyI6IjE4In0sInQiOnsiYTEiOls2OTMwMjU3LDY5MzM3NjFdLCJhMiI6WzY5NjAxNzAsNjk2MDE3MF0sImEzIjpbNjk3NjE2OCw2OTc2MjkzXSwiYTQiOls2OTg4NTc3LDY5ODg1NzddLCJhNSI6WzY5OTczMTIsNjk5NzMxMl0sImE2IjpbNzAxNjkxNyw3MDE2OTE3XSwiYTciOls3MDI0NTg3LDcwMjQ1ODddfSwiY3IiOjQ1NjExMzAsImciOjcwMjk2Njh9.rj85le
# DigiPlus — IT Night Shift Handover

Production-quality handover analytics for the DigiPlus 48-hour RAN feed: a streaming
Python pipeline, a FastAPI service, and a dark NOC dashboard. Every answer is computed
from the supplied CSVs; no figure in this repository is hard-coded.

**Handover reference:** `NOC-5900`

---

## Answers (derived from the real feed)

| Ref | Question | Answer | Evidence |
|-----|----------|--------|----------|
| A1 | Clean readings after R1 dedup | **272,808** | 278,243 raw − 5,435 duplicate rows (5,435 groups) |
| A2 | Total traffic after R3 counter diff | **67,285.35 GB** | First reading counts as zero, per PDF; 81 resets |
| A3 | Unplanned site incidents (R5/R6) | **21** | 27 site incidents − 6 fully inside maintenance |
| A4 | Mean PRB utilisation | **42.13 %** | 271,486 valid readings; CHARLIE ×100; missing excluded |
| A5 | Sleeping cells | **MH6132-3,MH6431-1,MH7120-3,MH7124-2,MH8441-1** | Day-1 baseline vs Day 2, ≥30 min sustained |
| A6 | Post-change total traffic | **67,286.22 GB** | Late collector rows + 3-interval incident rule; +0.87 GB vs baseline |
| A7 | Post-change unplanned incidents | **18** | 21 baseline − 3 incidents that no longer reach 3 consecutive down intervals |

The change request (`change request/request.txt`) arrived after the baseline: a late
collector backlog (`kpi_late.csv`, 99 rows, all >2 h late) and a new incident rule
(3 consecutive down intervals instead of 2). Both are applied by the same engine; A1–A5
remain the submitted baseline, and A6/A7 are computed on a post-change clone.

A self-checksummed `output/receipt.json` is regenerated after the change. Line 1 of this
file stays reserved for the assessment platform receipt; it is not invented here.

---

## Quick start

Windows PowerShell, from the repository root:

```powershell
# 1. Python environment (3.11)
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 2. Process the feed (streaming, 4 worker processes)
cd backend
..\.venv\Scripts\python.exe -m app.pipeline --workers 4

# 3. Apply the supplied change request without re-reading the feed
..\.venv\Scripts\python.exe -m app.pipeline --apply-change-request

# 4. API + dashboard (serves frontend/dist at /dashboard/ if built)
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010

# 5. Tests
..\.venv\Scripts\python.exe -m pytest -q

# 6. Benchmark
..\.venv\Scripts\python.exe -m app.benchmark --workers 1
..\.venv\Scripts\python.exe -m app.benchmark --workers 4
```

Frontend (optional, hot reload):

```powershell
cd frontend
npm.cmd install
npm.cmd run dev      # http://127.0.0.1:5173, proxies /api to :8010
npm.cmd run build    # production bundle served by FastAPI at /dashboard/
```

Dashboard: <http://127.0.0.1:8010/dashboard/> · OpenAPI: <http://127.0.0.1:8010/docs>

---

## Architecture

```
CSV (streamed) → ProcessPool parse/normalise → 2h event-time watermark
      → compact per-cell grids (480 × 576, typed arrays)
      → traffic / incidents / sleeping / PRB / quality analytics
      → gzip state (output/state.pkl.gz) + artefacts → FastAPI → React
```

* **No database server.** The full processed network lives in `array`/`bytearray`
  grids inside a single `NetworkStore`; it is pickled through gzip (≈4.3 MB) and
  published atomically. This removed the previous SQLite write bottleneck.
* **Streaming only.** `csv.DictReader` over batches; the raw 278k-row file is never
  loaded into RAM. Peak measured memory is ≈124 MB (1 worker) / ≈179 MB (4 workers).
* **Deterministic.** Every analytics pass is replayed from the final grids; the same
  feed produces the same answers regardless of worker count or flush timing.
* **Upload-driven.** Any new CSV set can be processed from the dashboard or
  `POST /api/pipeline/upload`; headers are validated, then the pipeline re-runs.

Details: [`docs/architecture.md`](docs/architecture.md)

---

## Rules implemented

| Rule | Implementation |
|------|----------------|
| R1 | One reading per `(cell_id, ts)`, highest `ingest_seq` wins; human-readable duplicate accounting |
| R2 | 2-hour watermark; finalise strictly `ts < watermark`; late rows recorded as corrections and replayed |
| R3 | Counter diff per cell in event-time order; reset ⇒ current counter; never negative; GB = bytes/1e9 |
| R4 | Only `avail_sec == 0` is down; a missing row is unknown; decommissioned silence is expected |
| R5 | Baseline: 2+ consecutive exactly-5-minute down intervals; the change request raises the bar to 3; overlapping cell runs merged per site; half-open windows |
| R6 | Maintenance IST → UTC; planned only when the **complete** incident is inside a window |
| R7 | PRB normalised per vendor (CHARLIE ratio ×100); missing/invalid excluded; no clamping; mean to 2 dp |

Sleeping cells use Day-1 matched baselines, sustained ≥30 minutes, availability-only
evidence, and a configurable weighted confidence score. High-confidence cells form A5;
everything weaker is reported separately as an investigation list.

---

## Change request

`config/change_request.yaml` encodes both instructions from the supplied request:

1. **`apply_late_rows`** — parses `change request/kpi_late.csv` and merges it into the
   final per-cell grids. R1 still applies (highest `ingest_seq` per `(cell_id, ts)`):
   78 rows fill gaps, 21 replace existing readings, 0 are ignored. The 278k-row feed is
   **not** re-read; only the 99-row file is parsed and analytics replay from the grids.
2. **`set_incident_threshold`** — `min_consecutive_intervals: 3`, replacing the R5
   baseline of 2 for the post-change evaluation.

Results are recorded in `output/change_request.json`: baseline A2/A3, post-change
A6/A7, the late-row report, and the full post-change incident list. The baseline
handover objects (`answers.json` A1–A5, `incidents.csv`, `sleeping_cells.csv`) are
preserved; A6/A7 live beside them in `answers.json`.

The same request can be posted to `POST /api/change-request`; the dashboard Handover
view exposes the validated JSON and shows the comparison after applying it.

---

## API contract

Every JSON response — including validation errors, 404s and `/openapi.json` — carries a
top-level `"handover_ref": "NOC-5900"`, enforced by middleware and verified in tests.

| Endpoint | Purpose |
|----------|---------|
| `GET /api/health` | Load state, pipeline status |
| `GET /api/summary` | Dashboard cards |
| `GET /api/answers` | A1–A7, diagnostics, change status |
| `GET /api/quality` | R1/R2/R4/R7 quality evidence |
| `GET /api/cells` · `/api/cells/{id}` · `/timeseries` | Cell explorer |
| `GET /api/timeline` · `/api/network-map` | Network timeline and interval map |
| `GET /api/incidents` · `/api/incidents/{id}` | R5/R6 incidents and evidence |
| `GET /api/sleeping-cells` | High-confidence A5 + investigation queue |
| `GET /api/traffic` · `/api/prb` · `/api/clusters` · `/api/vendors` | Aggregations |
| `GET /api/maintenance` | Windows and observed overlap |
| `GET /api/pipeline/status` · `/runs` · `/benchmark` | Operations |
| `POST /api/pipeline/run` · `/pipeline/upload` | Reprocess / ingest new CSVs |
| `POST /api/pipeline/recompute` | Replay analytics from stored grids |
| `GET/POST /api/change-request` | Pending or validated applied change |

---

## Outputs

| File | Contents |
|------|----------|
| `output/answers.json` | A1–A7, baseline, diagnostics, change status |
| `output/incidents.csv` | Site incidents with classification and explanation |
| `output/sleeping_cells.csv` | All candidates, high/investigation labels |
| `output/cell_totals.csv` | Per-cell traffic, PRB, resets, missing |
| `output/network_timeline.csv` | 576-interval network state |
| `output/data_quality.json` | Quality evidence and rule explanations |
| `output/pipeline_benchmark.json` | Real 1-worker vs 4-worker measurements |
| `output/change_request.json` | Applied request, comparison, late-row report, post-change incidents |
| `output/receipt.json` | Self-checksummed handover receipt with artefact SHA-256 values |
| `output/state.pkl.gz` | Compressed processed state for the API |

Location: `output/test-artifacts/` holds throwaway copies written by the test suite.

---

## Measured performance

Both worker counts process the same feed and produce identical answers. With the
database removed, the workload is dominated by single-reader CSV parsing and IPC, so
1 and 4 workers are close: **≈20.2 s** vs **≈20.3 s** wall clock for 278,243 rows
(≈13.7k rows/s). The four-worker run uses more memory (≈238 MB vs ≈124 MB peak).
The benchmark file records the exact measured values rather than claiming a speedup.

---

## Limitations

* The feed is synthetic assessment data; sleeping-cell thresholds are configurable and
  precision-oriented (high-confidence only in A5).
* The dashboard reflects the last processed state; re-run or upload to refresh.
* The platform submission receipt was not provided, so README line 1 remains a
  placeholder even though `output/receipt.json` is generated and self-checksummed.

---

## Repository layout

```
backend/app/          pipeline, analytics, API, store
backend/tests/        R1–R7, change request, sleeping, API contract tests
change request/       supplied request.txt and kpi_late.csv
config/               pipeline, detection thresholds, change request
data/raw/             working copies of the untouched source CSVs
docs/architecture.md  design, decisions and data findings
frontend/             React + TypeScript + Tailwind + Recharts dashboard
output/               generated artefacts and state
```
