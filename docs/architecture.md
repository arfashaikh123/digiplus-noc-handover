# Architecture, decisions and data findings

Handover reference: **NOC-5900**. Everything below was derived from the supplied
`kpi_5min.csv`, `cells.csv`, `maintenance.csv` and the assessment PDF.

## 1. Design

### 1.1 Streaming ingest

`app/pipeline/workers.py` reads the KPI CSV with `csv.DictReader` in batches of 4,000
rows and submits each batch to a `ProcessPoolExecutor`. Workers parse timestamps,
coerce counters, map vendor, normalise PRB and return typed `ParsedReading` records.
The parent process is the only writer of analytics state, so no locks are needed.

The raw file is never materialised as a DataFrame or a list of dicts. Only one batch
per in-flight slot is resident, plus the current event-time buffer (max observed
15,408 readings).

### 1.2 Event-time watermark (R2)

`EventTimeBuffer` tracks the maximum event timestamp seen. A bucket is finalised only
when `ts < max_event_ts − 120 min`. Rows arriving for a finalised bucket are counted
as late exceptions and still applied through the same highest-`ingest_seq` rule, then
all analytics are replayed from the final grids. The supplied feed had **0** rows
beyond the watermark, but the path is implemented and unit-tested.

### 1.3 Compact in-memory store

The processed network is 480 cells × 576 five-minute intervals = 276,480 slots.
Instead of one row per slot in a database, each cell holds parallel typed arrays:

| Grid | Type | Purpose |
|------|------|---------|
| `seq_grid` | int64 | winning `ingest_seq` |
| `count_grid` | uint32 | observed rows for duplicate accounting |
| `counter_grid` | int64 | `dl_bytes_total` |
| `avail_grid` | float64 | `avail_sec` |
| `prb_grid` / `prb_status_grid` | float64 / byte | normalised PRB, validity code |
| `traffic_grid` | float64 | per-interval R3 delta |
| `status_grid` | byte | missing / available / down / decommissioned |

The whole store is pickled through gzip to `output/state.pkl.gz` (≈4.3 MB) using an
atomic temp-file replace. The API loads it at startup; if absent and
`api.auto_run_if_missing` is true, it processes the configured feed once.

This replaced an earlier SQLite implementation. The pipeline went from **85 s**
(1 worker, 1.0M+ row inserts) to **≈20 s** for the same output, and the database
files, migrations and repository layer disappeared.

### 1.4 Analytics

* `compute_network_analytics` walks each cell once in event-time order, applies
  `TrafficAccumulator` (R3), assigns interval status (R4), and aggregates PRB,
  traffic and lifecycle counters.
* `detect_incidents` builds per-cell down runs, qualifies runs of ≥2 intervals,
  merges overlapping runs at site level into half-open site incidents (R5), then
  classifies each against maintenance windows converted IST→UTC (R6).
* `detect_sleeping_cells` compares Day-1 and Day-2 matched intervals; a run qualifies
  only when both intervals exist, the cell is available, the baseline is busy, and
  traffic collapses below the configured ratio/cap for ≥30 minutes.
* `compute_quality` recomputes duplicate, missing, reset and PRB evidence from the
  final grids, so reported quality always matches the answers.
* `build_answers` derives A1–A5 from grids/incidents/sleeping, never from cached
  scalars, which keeps recompute, upload and change-request paths consistent.

### 1.5 API and envelope

FastAPI routes return `{handover_ref, status, data}`. A middleware also rewrites any
JSON response that lacks the top-level key, so 404s, 422 validation errors and
`/openapi.json` satisfy the contract. The dashboard consumes only backend-normalised
values: PRB is never re-scaled in the browser.

### 1.6 Frontend design system

The dashboard follows the DigiPlus corporate identity (2024 rebrand): deep-violet and
electric-blue brand colours, the official `digiplus` wordmark (`frontend/public/`), and a
rotating conic "wheel of vivid colours" motif. Components are shadcn-style primitives built
on Radix (`button`, `badge`, `progress`, `tooltip`, `separator`, `skeleton` in
`frontend/src/components/ui/`) with Framer Motion page transitions, animated counters and a
spring nav pill. Type is Space Grotesk/Inter/JetBrains Mono. The shell groups navigation as
Operate / Assure / Run and shows live Manila (Asia/Manila) and UTC clocks; the Overview hero
names the DigiPlus platforms (BingoPlus, ArenaPlus, PeryaGame, GameZone) this feed carries.
No metric is fabricated for platforms — all numbers come from the API.

### 1.7 Upload and change request
`POST /api/pipeline/upload` accepts any subset of the three CSVs, validates headers,
stores the files under `data/uploads/<timestamp>/`, and starts the same pipeline in a
background thread with a progress snapshot. The processed state is published
atomically, so requests never see a half-built network.

`POST /api/change-request` validates operations with Pydantic (`apply_late_rows`,
`set_incident_threshold`, `scale_traffic`, `set_traffic_window`,
`add_maintenance_window`, `exclude_cells`), evaluates them on a deep copy of the
baseline store and writes A6/A7 while preserving A1–A5. The supplied request is encoded
in `config/change_request.yaml` as `status: applied`. `apply_late_rows` merges a late CSV
into the final grids (highest `ingest_seq` per key, R1) and replays analytics from the
grids instead of re-reading the full feed; `set_incident_threshold` raises the R5
consecutive-interval bar to 3 for the post-change incident set.

After evaluation the engine writes `output/change_request.json` (comparison, late-row
report, post-change incidents) and a self-checksummed `output/receipt.json` listing the
SHA-256 of every artefact. The assessment platform receipt is still not invented; the
placeholder on README line 1 stays until it is supplied.

## 2. Data findings

### 2.1 Volume and duplicates (R1)

| Metric | Value |
|--------|-------|
| Raw rows | 278,243 |
| Unique `(cell_id, ts)` | 272,808 |
| Duplicate groups | 5,435 |
| Extra duplicate rows | 5,435 |
| Expected readings (480 × 576, adjusted for decommissioning) | 274,745 |
| Missing readings | 1,937 |

Every duplicate group has exactly one extra row in this feed. The winner is the row
with the highest `ingest_seq`.

### 2.2 Traffic (R3)

* First-reading policy: **zero**, per the PDF (“a cell’s first reading counts as
  zero”). The accumulator also supports `include` for comparison.
* Counter resets detected: **81**; each reset contributes the current counter, never
  a negative delta.
* Totals: **67,285.35 GB**, split Day 1 33,792.65 GB / Day 2 33,492.70 GB.
* The alternative “first reading counts itself” reading yields ≈79,412 GB; it is not
  used because it contradicts the PDF.

### 2.3 Availability (R4/R5/R6)

* Down cell-intervals (`avail_sec == 0`): **519** across **61** cell runs.
* Runs with ≥2 intervals: **52**; single-interval runs excluded: **9**.
* Site-level merged incidents: **27**.
* Planned (fully contained): **6** — sites MH6999, MH8273, MH3071, MH3329, MH4862,
  MH7401. Unplanned: **21** (A3).
* Maintenance windows were converted from IST to UTC before containment checks.
* 7 cells are decommissioned (MH6803-2, MH7172-3, MH6936-3, MH1999-3, MH6477-3,
  MH8524-1, MH3149-3). All stop reporting exactly 5 minutes before
  `decommissioned_at`; no post-decommission rows exist. Their silence is excluded
  from outages.

### 2.4 PRB (R7)

| Vendor | Raw range | Normalisation |
|--------|-----------|---------------|
| ALPHA | 0–99.5 | percent, unchanged |
| BRAVO | 0–99.5 | percent, unchanged |
| CHARLIE | 0–0.995 | ratio ×100 |

Valid readings 271,486; missing 1,322; invalid (outside 0–100 after normalisation) 0.
Unrounded mean 42.127396 → **42.13 %**. Missing values are excluded, readings are
retained, and no clamping occurs — the vendor multipliers make clamping unnecessary.

### 2.5 Sleeping cells (A5)
The five high-confidence cells share a clear planted signature: a busy Day-1 matched
window, then a long Day-2 availability-positive window with essentially zero traffic.

| Cell | Sustained window | Reduction |
|------|------------------|-----------|
| MH6132-3 | ≥30 min | ≈100 % |
| MH6431-1 | 145 min | 100 % |
| MH7120-3 | ≥30 min | ≈100 % |
| MH7124-2 | ≥30 min | ≈100 % |
| MH8441-1 | ≥30 min | ≈100 % |

A further set of weaker/partial candidates is reported as an investigation queue and
is **not** in A5. Confidence is a weighted score over duration, reduction, baseline
volume and availability; thresholds live in `config/detection.yaml`.

### 2.6 Applied change request (A6/A7)

The supplied request (`change request/request.txt`) has two instructions.

| Instruction | Result |
|-------------|--------|
| Ingest `kpi_late.csv` (99 rows, >2 h late) | 99 parsed, 78 gap fills, 21 replacements, 0 ignored, 0 outside feed; no feed re-read |
| Raise incident threshold from 2 to 3 consecutive down intervals | Site incidents 27 → 24; unplanned 21 → 18 |

The late rows increase clean readings 272,808 → 272,886, reduce missing 1,937 → 1,859,
and change total traffic by **+0.87 GB** (A6 = **67,286.22 GB**). The threshold change
drops three site incidents whose cells only had two consecutive down intervals, so
A7 = **18**. Planned incidents stay at 6, and A5 is unchanged.

All 99 late rows are older than the 2-hour watermark (`2026-12-08T21:55:00Z`), which is
why they must be merged against final grids rather than replayed through the stream.

## 3. Verification

* `pytest` runs 28 tests: R1 counts/winner, R2 watermark and late corrections, R3
  totals/resets/non-negativity, R4 missing vs down and decommissioning, R5 threshold
  and merging (baseline 2 and change-request 3), R6 containment, R7 normalisation and
  mean, sleeping precision, change-request late-row/threshold behaviour, plus API
  contract and pipeline/API/disk consistency.
* `output/answers.json` is asserted equal to `/api/answers` and to the in-memory state.
* Benchmarks are measured on this machine; both worker counts produce identical
  answers. With the database gone, 1 vs 4 workers is ≈20.2 s vs ≈20.3 s, with higher
  memory for 4 workers. The JSON reports the real numbers and an honest note.

## 4. Known limitations

* The platform submission receipt was not supplied; README line 1 is still a placeholder.
  The computed, self-checksummed receipt at `output/receipt.json` is not a substitute.
* The dashboard shows the last processed state; refresh after an upload completes.
* Multi-worker speedup is limited by a single CSV reader and IPC overhead on this
  dataset size; increasing batch size or parsing in the reader would change the
  balance but was not necessary at ≈14k rows/s.
