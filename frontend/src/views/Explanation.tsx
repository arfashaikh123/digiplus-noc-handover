import {
  AlarmClockCheck,
  ArrowRight,
  BookOpenText,
  Calculator,
  Database,
  FileJson2,
  FlaskConical,
  Gauge,
  GitCompareArrows,
  Layers,
  ListChecks,
  MoonStar,
  Play,
  RadioTower,
  Server,
  ShieldQuestion,
  Timer,
  Workflow,
} from "lucide-react";
import { motion } from "framer-motion";
import { api } from "../api";
import { useAsync } from "../hooks";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "../components/ui/accordion";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "../components/ui/tabs";
import { Badge, BrandWheel, Card, ErrorBox, Loading, Meter, SectionHeader, fadeUp, num } from "../ui";

const FLOW = [
  {
    icon: RadioTower,
    title: "1 · Stream the feed",
    body: "kpi_5min.csv is read with csv.DictReader in batches of 4,000 rows. The raw 278,243-row file is never loaded into memory whole.",
  },
  {
    icon: Gauge,
    title: "2 · Parse in parallel",
    body: "A ProcessPoolExecutor parses, coerces and vendor-normalises each batch in worker processes. The parent process is the only writer.",
  },
  {
    icon: Timer,
    title: "3 · Watermark buffer",
    body: "Readings wait in a 2-hour event-time buffer. A bucket finalises only when ts < watermark (R2), so out-of-order rows land correctly.",
  },
  {
    icon: Layers,
    title: "4 · Typed grids",
    body: "Winners land in per-cell array grids (480 cells × 576 intervals): counter, availability, PRB, status. No database server.",
  },
  {
    icon: Calculator,
    title: "5 · Replay analytics",
    body: "Traffic diffs, incidents, sleeping cells, PRB and quality are recomputed deterministically from the final grids — not from cached scalars.",
  },
  {
    icon: Database,
    title: "6 · Publish state",
    body: "The store is pickled through gzip (≈4.3 MB) and swapped in atomically. CSV/JSON artefacts are written beside it.",
  },
  {
    icon: Server,
    title: "7 · Serve the API",
    body: "FastAPI serves every view. Every JSON response — errors included — carries \"handover_ref\": \"NOC-5900\".",
  },
  {
    icon: Play,
    title: "8 · Operate",
    body: "This dashboard reads only backend-normalised values. Upload a new feed (Pipeline view) and the whole chain re-runs.",
  },
];

const RULES: { id: string; ref: string; title: string; says: string; data: string; built: string; evidence: string }[] = [
  {
    id: "r1",
    ref: "R1",
    title: "Deduplicate by winning ingest_seq",
    says: "One reading per (cell_id, ts); when rows collide, the highest ingest_seq wins.",
    data: "278,243 raw rows collapse to 272,808 clean readings — 5,435 duplicate groups, each with exactly one extra row.",
    built: "The seq_grid stores the winning ingest_seq per slot. A later row only overwrites when its sequence is strictly higher; losers are counted, never silently dropped.",
    evidence: "278,243 raw → 272,808 clean · 5,435 groups · 5,435 removed",
  },
  {
    id: "r2",
    ref: "R2",
    title: "Two-hour event-time watermark",
    says: "Rows may arrive late. Finalise an interval only once event time passes it by 2 hours; anything later is a recorded correction.",
    data: "The supplied feed contains zero rows beyond the watermark — but the change request later proved the path with 99 genuinely late rows.",
    built: "EventTimeBuffer tracks max event ts and finalises strictly ts < watermark. Late corrections are applied to the grids and analytics replay — the submitted baseline is never rewritten in place.",
    evidence: "0 late rows in baseline · 78 of 99 change-request rows older than watermark",
  },
  {
    id: "r3",
    ref: "R3",
    title: "Counter-diff traffic, resets included",
    says: "Traffic per interval is the counter difference in event-time order. A reset contributes the current counter. Never negative. First reading counts as zero; GB = bytes / 1e9.",
    data: "81 counter resets were detected. Counting the first reading as itself would inflate the total to ≈79,412 GB — the PDF forbids it.",
    built: "TrafficAccumulator walks each cell once in time order, applies reset logic, and sums per-interval deltas into the traffic grid. Day split: 33,792.65 / 33,492.70 GB.",
    evidence: "A2 = 67,285.35 GB · 81 resets · first-reading policy = zero",
  },
  {
    id: "r4",
    ref: "R4",
    title: "Missing is not down",
    says: "Only avail_sec == 0 marks an interval down. A missing row is unknown. Decommissioned cells going silent is expected, not an outage.",
    data: "1,937 expected readings are missing, and 7 cells stop reporting exactly 5 minutes before their decommissioned_at time.",
    built: "Each grid slot gets a status: missing / available / down / decommissioned. Missing readings break runs instead of extending them, and post-decommission slots are excluded from outage logic.",
    evidence: "1,937 missing · 7 decommissioned cells · 519 true down intervals",
  },
  {
    id: "r5",
    ref: "R5",
    title: "2+ consecutive down intervals (later 3)",
    says: "An incident needs at least two consecutive exactly-5-minute down intervals. Overlapping cell runs merge into one site incident with half-open [start, end) windows.",
    data: "61 cell down-runs exist; 52 qualify at the 2-interval bar and 9 single-interval runs are excluded. Merging gives 27 site incidents.",
    built: "build_cell_down_runs marks runs qualified at a configurable threshold. The change request raises it to 3 — the same code path, so A7 is a replay, not a rewrite.",
    evidence: "61 runs → 52 qualifying → 27 site incidents · threshold now 3 for A7",
  },
  {
    id: "r6",
    ref: "R6",
    title: "Planned only on full containment",
    says: "Maintenance windows are IST; convert to UTC. An incident is planned only when the complete incident sits inside a window — partial overlap stays unplanned.",
    data: "6 of 27 incidents are fully contained (MH6999, MH8273, MH3071, MH3329, MH4862, MH7401).",
    built: "Windows are converted IST→UTC once at ingest and compared against half-open incident windows. Classification stores the matching ticket or the reason it failed.",
    evidence: "27 site incidents → 6 planned · 21 unplanned = A3",
  },
  {
    id: "r7",
    ref: "R7",
    title: "Vendor-aware PRB normalisation",
    says: "ALPHA/BRAVO report percent; CHARLIE reports a 0–1 ratio (×100). Exclude missing readings, never clamp, arithmetic mean to 2 dp.",
    data: "271,486 valid readings; 1,322 missing; 0 invalid after normalisation. Unrounded mean 42.127396…",
    built: "Workers apply the per-vendor multiplier during parsing, so the grids only ever hold percent. The dashboard never re-scales — it displays backend values verbatim.",
    evidence: "A4 = 42.13% · valid 271,486 · missing 1,322 · invalid 0",
  },
  {
    id: "a5",
    ref: "A5",
    title: "Sleeping cells: Day-1 baseline vs Day 2",
    says: "Find cells that were busy on Day 1 at matched times but carry ~zero traffic on Day 2 while still reporting available — sustained ≥30 minutes.",
    data: "Five cells show a clean planted signature (busy baseline, then ≥30 min of available-but-empty Day-2 windows). 28 weaker candidates exist.",
    built: "Detection matches Day-2 slots to Day-1 traffic, requires availability evidence only (never missing rows), and scores duration/reduction/baseline/availability. Only high-confidence cells enter A5; the rest form a separate investigation queue.",
    evidence: "A5 = MH6132-3, MH6431-1, MH7120-3, MH7124-2, MH8441-1",
  },
];

const TRAPS = [
  ["Duplicates with different values", "Naive counting inflates A1 and corrupts counters", "R1: highest ingest_seq wins"],
  ["Counter resets (81)", "Negative traffic intervals; totals drift", "R3: reset ⇒ current counter, never negative"],
  ["CHARLIE PRB is a ratio", "Mean PRB collapses to ~28% instead of 42.13%", "R7: CHARLIE ×100 before averaging"],
  ["Missing rows (1,937)", "Phantom outages; A3 balloons", "R4: missing = unknown, breaks runs"],
  ["Decommissioned silence (7 cells)", "False incidents after cells retire", "R4: expected silence excluded"],
  ["Partial maintenance overlap", "Unplanned incidents wrongly excused as planned", "R6: full containment only"],
  ["Single-interval blips (9 runs)", "Noise promoted to incidents", "R5: ≥2 (now ≥3) consecutive intervals"],
  ["Late collector backlog (99 rows)", "Gaps stay gaps; A6 wrong", "R1+R2: merge into grids, replay analytics"],
];

const DECISIONS = [
  {
    title: "No database server",
    body: "The processed network is 480 × 576 slots in typed array grids inside one NetworkStore, gzip-pickled to ≈4.3 MB and published atomically. Removing SQLite took a full run from ~85 s to ~20 s and deleted the repository/migration layer.",
  },
  {
    title: "Deterministic replay from grids",
    body: "Answers are derived from the final grids, incidents and sleeping objects — never from cached run scalars. That single choice is why uploads, recomputes and change requests can never disagree with the artefacts on disk.",
  },
  {
    title: "Change requests evaluate on a clone",
    body: "An applied request deep-copies the baseline store, mutates the copy (late rows, threshold), and writes A6/A7 beside A1–A5. The submitted handover stays reproducible byte-for-byte.",
  },
  {
    title: "Streaming with bounded memory",
    body: "csv.DictReader batches flow through a process pool with a bounded in-flight window, and only the watermark buffer (≤15k readings) sits between reader and grids. Peak memory stays ≈124–238 MB on a 278k-row feed.",
  },
  {
    title: "Honest benchmarking",
    body: "1 vs 4 workers measure ≈20.2 s vs ≈20.3 s — parsing is reader/IPC-bound at this size, so the benchmark JSON reports the real numbers instead of a marketing speedup.",
  },
  {
    title: "One envelope everywhere",
    body: "Middleware stamps \"handover_ref\": \"NOC-5900\" onto every JSON response — 404s, 422 validation errors and /openapi.json included — and tests assert it on all of them.",
  },
];

export default function Explanation() {
  const summary = useAsync(() => api.summary(), []);
  const quality = useAsync(() => api.quality(), []);
  const change = useAsync(() => api.changeRequest(), []);
  const cards = summary.data?.cards;
  const readiness = quality.data?.readiness;
  const late = change.data?.state?.comparison?.late_rows;

  return (
    <div className="space-y-4">
      <SectionHeader
        title="How It Works"
        subtitle="From the night-shift issue, through the traps hiding in the data, to the pipeline we built — with the live numbers from this feed underneath every claim."
        right={<Badge tone="brand"><BookOpenText size={11} /> system explanation</Badge>}
      />

      {summary.error && <ErrorBox error={summary.error} />}

      {/* Live evidence strip */}
      <Card title="The feed in numbers (live from the API)" icon={<FlaskConical size={14} />} right={<Badge tone="cyan">NOC-5900</Badge>}>
        {summary.loading || quality.loading ? (
          <Loading label="Loading feed evidence" />
        ) : (
          <div className="grid grid-cols-2 gap-2 text-[11.5px] lg:grid-cols-4">
            {[
              ["Raw readings streamed", readiness ? num(readiness.raw_rows) : "—"],
              ["Clean after R1 dedup", cards ? num(cards.clean_readings) : "—"],
              ["Duplicate groups removed", readiness ? num(readiness.duplicate_groups) : "—"],
              ["Missing readings (unknown ≠ down)", cards ? num(cards.missing_readings) : "—"],
              ["Counter resets handled", summary.data ? num(summary.data.traffic.counter_resets) : "—"],
              ["Down cell-intervals (avail = 0)", readiness ? num(readiness.cell_down_intervals) : "—"],
              ["Total traffic (R3)", cards ? `${num(cards.total_traffic_gb, 2)} GB` : "—"],
              ["Cells / sites covered", cards ? `${num(cards.total_cells)} / ${num(cards.sites)}` : "—"],
            ].map(([label, value]) => (
              <div key={label} className="rounded-xl border border-line/70 bg-white/60 px-3 py-2">
                <p className="text-[9.5px] font-semibold uppercase tracking-[0.14em] text-slate-500">{label}</p>
                <p className="mt-0.5 font-mono text-[13px] font-semibold text-slate-900">{value}</p>
              </div>
            ))}
          </div>
        )}
        <p className="mt-3 flex items-start gap-1.5 text-[11px] leading-relaxed text-slate-500">
          <ShieldQuestion size={12} className="mt-0.5 shrink-0 text-brand-purple" />
          These are this feed&apos;s real dimensions (480 cells × 576 five-minute intervals, 07–08 Dec 2026 UTC) — the same numbers the Quality and Handover views audit.
        </p>
      </Card>

      {/* Pipeline flow */}
      <Card title="The designed pipeline, end to end" icon={<Workflow size={14} />} pad={false}>
        <div className="grid gap-2 p-4 md:grid-cols-2 xl:grid-cols-4">
          {FLOW.map((stage, i) => {
            const Icon = stage.icon;
            return (
              <motion.div
                key={stage.title}
                variants={fadeUp}
                custom={i}
                initial="hidden"
                animate="show"
                className="relative rounded-xl border border-line/70 bg-white/60 p-3"
              >
                <span className="mb-2 grid h-8 w-8 place-items-center rounded-lg bg-brand-gradient text-white shadow-glow">
                  <Icon size={15} />
                </span>
                <p className="text-[12px] font-semibold text-slate-900">{stage.title}</p>
                <p className="mt-1 text-[11px] leading-relaxed text-slate-500">{stage.body}</p>
                {i < FLOW.length - 1 && (
                  <ArrowRight size={14} className="absolute -right-2.5 top-1/2 z-10 hidden -translate-y-1/2 text-brand-purple xl:block" />
                )}
              </motion.div>
            );
          })}
        </div>
      </Card>

      <Tabs defaultValue="issue">
        <TabsList>
          <TabsTrigger value="issue">The issue</TabsTrigger>
          <TabsTrigger value="rules">Rules R1–R7</TabsTrigger>
          <TabsTrigger value="decisions">Design decisions</TabsTrigger>
          <TabsTrigger value="change">Change request</TabsTrigger>
          <TabsTrigger value="run">Run it yourself</TabsTrigger>
        </TabsList>

        <TabsContent value="issue">
          <div className="grid gap-4 xl:grid-cols-[1.15fr_1fr]">
            <Card title="The brief" icon={<AlarmClockCheck size={14} />}>
              <div className="space-y-2.5 text-[12.5px] leading-relaxed text-slate-600">
                <p>
                  It is the DigiPlus IT night shift. The incoming operator must hand over a 48-hour RAN feed
                  (07–08 Dec 2026, UTC) with defensible answers to seven questions: how many clean readings
                  survived deduplication, how much traffic the network carried, how many unplanned incidents
                  actually happened, mean PRB utilisation, which cells fell asleep on Day 2 — and, once a change
                  request lands, what those numbers become.
                </p>
                <p>
                  The feed looks ordinary: three CSVs, 278k rows, five-minute grains. It is not. Every naive
                  shortcut — counting rows, summing counters, averaging raw PRB, treating gaps as outages —
                  produces a confident, wrong answer. The assessment PDF pins down the exact rules (R1–R7)
                  that turn this feed into truth, including the odd ones: the first counter reading counts as
                  zero, missing is not down, and planned requires <em>complete</em> containment in maintenance.
                </p>
                <p>
                  So the system had to be <strong className="text-slate-800">streaming</strong> (never load the feed whole),{" "}
                  <strong className="text-slate-800">deterministic</strong> (same feed ⇒ same answers at any worker count), and{" "}
                  <strong className="text-slate-800">replayable</strong> (a late collector backlog can arrive hours later and must merge
                  without re-reading 278k rows). Those three constraints designed everything that follows.
                </p>
              </div>
            </Card>
            <Card title="Traps the data sets — and the rule that disarms each" icon={<ListChecks size={14} />} pad={false}>
              <div className="overflow-x-auto">
                <table className="w-full min-w-[520px]">
                  <thead>
                    <tr><th className="th">Trap in the data</th><th className="th">If ignored</th><th className="th">Disarmed by</th></tr>
                  </thead>
                  <tbody>
                    {TRAPS.map(([trap, ignored, fix]) => (
                      <tr key={trap} className="hover:bg-brand-purple/[0.05]">
                        <td className="td whitespace-normal font-medium text-slate-800">{trap}</td>
                        <td className="td whitespace-normal text-slate-500">{ignored}</td>
                        <td className="td whitespace-normal"><Badge tone="brand">{fix}</Badge></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="rules">
          <Accordion type="single" collapsible defaultValue="r1" className="space-y-2">
            {RULES.map((rule) => (
              <AccordionItem key={rule.id} value={rule.id}>
                <AccordionTrigger>
                  <span className="flex items-center gap-2.5">
                    <span className="grid h-7 w-7 shrink-0 place-items-center rounded-lg bg-brand-gradient font-mono text-[10px] font-bold text-white shadow-glow">{rule.ref}</span>
                    {rule.title}
                  </span>
                </AccordionTrigger>
                <AccordionContent>
                  <div className="grid gap-3 text-[12px] leading-relaxed md:grid-cols-3">
                    <div className="rounded-lg bg-brand-purple/[0.06] p-3">
                      <p className="card-title mb-1">The rule (PDF)</p>
                      <p className="text-slate-600">{rule.says}</p>
                    </div>
                    <div className="rounded-lg bg-brand-purple/[0.06] p-3">
                      <p className="card-title mb-1">What this feed does</p>
                      <p className="text-slate-600">{rule.data}</p>
                    </div>
                    <div className="rounded-lg bg-brand-purple/[0.06] p-3">
                      <p className="card-title mb-1">How we built it</p>
                      <p className="text-slate-600">{rule.built}</p>
                    </div>
                  </div>
                  <p className="mt-3 inline-flex items-center gap-1.5 rounded-full border border-moss/40 bg-moss/10 px-2.5 py-1 font-mono text-[11px] font-semibold text-moss">
                    <AlarmClockCheck size={11} /> {rule.evidence}
                  </p>
                </AccordionContent>
              </AccordionItem>
            ))}
          </Accordion>
          <p className="mt-3 flex items-center gap-1.5 text-[11px] text-slate-500">
            <MoonStar size={12} className="text-brand-purple" />
            Sleeping-cell thresholds (30 min sustained, ≥95% reduction, confidence ≥80) live in <span className="font-mono text-slate-700">config/detection.yaml</span> — tune them and the Sleeping Cells view re-scores instantly.
          </p>
        </TabsContent>

        <TabsContent value="decisions">
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {DECISIONS.map((decision, i) => (
              <motion.div key={decision.title} variants={fadeUp} custom={i} initial="hidden" animate="show">
                <Card title={decision.title} className="h-full">
                  <p className="text-[12px] leading-relaxed text-slate-600">{decision.body}</p>
                </Card>
              </motion.div>
            ))}
          </div>
          <Card title="Measured performance (real runs, this machine)" icon={<Gauge size={14} />}>
            <div className="grid gap-3 md:grid-cols-[1fr_1.4fr] md:items-center">
              <div className="space-y-2 text-[12px] text-slate-600">
                <p>Both worker counts process the same feed and produce <strong className="text-slate-800">identical answers</strong>.</p>
                <Meter value={68} label="One worker throughput share" />
                <p className="font-mono text-[11px] text-slate-500">1 worker ≈20.2 s · 13,782 rows/s · ≈124 MB peak</p>
                <Meter value={67} label="Four worker throughput share" />
                <p className="font-mono text-[11px] text-slate-500">4 workers ≈20.3 s · 13,717 rows/s · ≈238 MB peak</p>
              </div>
              <p className="text-[12px] leading-relaxed text-slate-600">
                With the database gone, the bottleneck is the single CSV reader plus IPC marshalling — parallel
                parsing gains evaporate at 278k rows. The honest conclusion (recorded in{" "}
                <span className="font-mono text-slate-800">output/pipeline_benchmark.json</span>) is that worker count buys
                headroom for bigger feeds, not speed on this one. The 85 s → ~20 s win came from deleting SQLite
                writes, not from adding cores.
              </p>
            </div>
          </Card>
        </TabsContent>

        <TabsContent value="change">
          <div className="grid gap-4 xl:grid-cols-[1fr_1.15fr]">
            <Card title="What arrived after handover" icon={<GitCompareArrows size={14} />}>
              <ol className="space-y-3 text-[12.5px] leading-relaxed text-slate-600">
                <li><strong className="text-slate-800">1 · Baseline submitted.</strong> A1–A5 computed from the feed as received and frozen as the handover of record.</li>
                <li><strong className="text-slate-800">2 · Collector recovers.</strong> A collector that was offline delivers its backlog: <span className="font-mono">kpi_late.csv</span> — 99 rows, every one more than 2 hours late. Some fill gaps, some replace readings.</li>
                <li><strong className="text-slate-800">3 · New incident rule.</strong> An incident now needs <strong className="text-slate-800">3</strong> consecutive down intervals, not 2.</li>
                <li><strong className="text-slate-800">4 · Apply both, by replay.</strong> Late rows merge into the final grids by R1 order (highest ingest_seq wins) — the 278k-row feed is <em>not</em> re-read — then analytics replay with the new threshold.</li>
                <li><strong className="text-slate-800">5 · New receipt.</strong> A6/A7 are written beside the untouched baseline, and a self-checksummed receipt is regenerated with SHA-256 of every artefact.</li>
              </ol>
            </Card>
            <Card title="Post-change impact (live)" icon={<FileJson2 size={14} />} right={<Badge tone="good">{change.data?.state?.status ?? "pending"}</Badge>}>
              {change.loading ? (
                <Loading label="Loading change-request state" />
              ) : change.data?.state?.status === "applied" ? (
                <div className="space-y-3 text-[12.5px] text-slate-600">
                  <div className="grid grid-cols-2 gap-2">
                    <div className="rounded-xl border border-line/70 bg-white/60 px-3 py-2">
                      <p className="text-[9.5px] font-semibold uppercase tracking-[0.14em] text-slate-500">A2 → A6 traffic</p>
                      <p className="mt-0.5 font-mono text-[13px] font-semibold text-slate-900">{num(change.data.state.baseline_a2 ?? null, 2)} → {num(change.data.state.post_a2 ?? null, 2)} GB</p>
                    </div>
                    <div className="rounded-xl border border-line/70 bg-white/60 px-3 py-2">
                      <p className="text-[9.5px] font-semibold uppercase tracking-[0.14em] text-slate-500">A3 → A7 unplanned</p>
                      <p className="mt-0.5 font-mono text-[13px] font-semibold text-slate-900">{num(change.data.state.baseline_a3 ?? null)} → {num(change.data.state.post_a3 ?? null)}</p>
                    </div>
                  </div>
                  {late && (
                    <p className="leading-relaxed">
                      Late rows: <strong className="text-slate-800">{late.applied}/{late.rows_in_file} applied</strong> — {late.filled_gaps} filled gaps,{" "}
                      {late.replaced_readings} replaced readings, {late.ignored_lower_ingest_seq} lost on ingest_seq.{" "}
                      {late.older_than_2h_watermark} rows predate the 2-hour watermark.
                    </p>
                  )}
                  <p className="leading-relaxed">
                    The three-interval bar drops three site incidents whose cells only managed two consecutive down
                    intervals, so A3 21 → A7 <strong className="text-slate-800">18</strong>. Traffic moves just +0.87 GB because most late
                    rows land inside already-monitored intervals. A1–A5, the baseline incident list and the
                    sleeping-cell evidence stay exactly as submitted — the evaluation ran on a clone.
                  </p>
                </div>
              ) : (
                <p className="text-[12.5px] leading-relaxed text-slate-600">
                  No change request applied yet. POST a validated request to <span className="font-mono text-slate-800">/api/change-request</span> or drop one into{" "}
                  <span className="font-mono text-slate-800">config/change_request.yaml</span> and run <span className="font-mono text-slate-800">python -m app.pipeline --apply-change-request</span>.
                </p>
              )}
            </Card>
          </div>
        </TabsContent>

        <TabsContent value="run">
          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Reproduce everything (Windows PowerShell)" icon={<Play size={14} />}>
              <pre className="overflow-x-auto rounded-xl bg-[#171238] p-4 font-mono text-[11.5px] leading-relaxed text-violet-100">
{`# 1 · Environment (Python 3.11)
py -3.11 -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install -r backend\\requirements.txt

# 2 · Process the feed (streaming, 4 workers)
cd backend
..\\.venv\\Scripts\\python.exe -m app.pipeline --workers 4

# 3 · Apply the change request (no feed re-read)
..\\.venv\\Scripts\\python.exe -m app.pipeline --apply-change-request

# 4 · API + this dashboard
..\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010

# 5 · Verify
..\\.venv\\Scripts\\python.exe -m pytest -q
..\\.venv\\Scripts\\python.exe -m app.benchmark --workers 1
..\\.venv\\Scripts\\python.exe -m app.benchmark --workers 4`}
              </pre>
              <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
                Or skip straight to the UI: <strong className="text-slate-700">Pipeline</strong> view → upload fresh CSVs → the same chain re-runs in the background.
              </p>
            </Card>
            <Card title="Where everything lives" icon={<Layers size={14} />} pad={false}>
              <table className="w-full">
                <tbody>
                  {[
                    ["backend/app/engine.py", "Traffic, incidents, sleeping, quality, answers, artefact writers"],
                    ["backend/app/store.py", "NetworkStore typed grids + atomic gzip state"],
                    ["backend/app/pipeline/", "Streaming reader, process pool, watermark, CLI"],
                    ["backend/app/analytics/change_request.py", "Validated change-request engine (late rows, thresholds…)"],
                    ["backend/app/api/", "FastAPI routes + handover_ref middleware"],
                    ["backend/tests/", "28 tests: R1–R7, sleeping, change request, API contract"],
                    ["config/", "pipeline.yaml · detection.yaml · change_request.yaml"],
                    ["frontend/src/", "React + Radix + Framer Motion dashboard (this page included)"],
                    ["output/", "answers.json · incidents.csv · sleeping_cells.csv · receipt.json · benchmark"],
                  ].map(([path, what]) => (
                    <tr key={path} className="hover:bg-brand-purple/[0.05]">
                      <td className="td whitespace-normal font-mono text-[11px] font-medium text-slate-800">{path}</td>
                      <td className="td whitespace-normal text-slate-500">{what}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          </div>
        </TabsContent>
      </Tabs>

      <Card pad={false}>
        <div className="relative flex items-center gap-4 overflow-hidden px-5 py-4">
          <BrandWheel className="h-14 w-14 shrink-0" inner="bg-panel" />
          <div>
            <p className="font-display text-[15px] font-semibold text-slate-900">
              The one-sentence version
            </p>
            <p className="mt-0.5 max-w-3xl text-[12.5px] leading-relaxed text-slate-600">
              Stream the feed once into typed grids under a 2-hour watermark, derive every answer by replaying
              rules R1–R7 from those grids, and evaluate any later change on a clone — so the handover you
              submitted is always the handover you can reproduce.
            </p>
          </div>
        </div>
      </Card>
    </div>
  );
}
