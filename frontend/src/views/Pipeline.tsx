import { useEffect, useRef, useState } from "react";
import { Cpu, DatabaseZap, FileUp, Gauge, Play, RefreshCw, Timer, UploadCloud } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Benchmark, RunMetrics } from "../api";
import { api } from "../api";
import { useAsync } from "../hooks";
import { Badge, Card, Empty, ErrorBox, Field, Loading, Meter, SectionHeader, chartAxis, clock, num, tooltipStyle } from "../ui";

function MetricGrid({ metrics }: { metrics: RunMetrics }) {
  return (
    <div className="grid grid-cols-2 gap-2 text-[11.5px] lg:grid-cols-4">
      {[
        ["Raw rows", num(metrics.raw_rows)],
        ["Clean readings", num(metrics.clean_readings)],
        ["Duplicates removed", num(metrics.duplicates_removed)],
        ["Wall clock", `${num(metrics.duration_seconds, 2)}s`],
        ["Parse / ingest", `${num(metrics.parse_seconds, 2)}s`],
        ["Analytics", `${num(metrics.analytics_seconds, 2)}s`],
        ["Throughput", `${num(metrics.rows_per_second, 0)}/s`],
        ["Peak memory", `${num(metrics.peak_memory_mb, 1)} MB`],
      ].map(([label, value]) => (
        <div key={label} className="rounded-md border border-line/60 bg-white/40 px-2 py-1.5">
          <p className="text-[9.5px] uppercase tracking-wider text-slate-500">{label}</p>
          <p className="mt-0.5 font-mono text-sm text-slate-800">{value}</p>
        </div>
      ))}
    </div>
  );
}

export default function Pipeline() {
  const runs = useAsync(() => api.pipelineRuns(), []);
  const [workers, setWorkers] = useState(4);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [files, setFiles] = useState<{ kpi?: File; cells?: File; maintenance?: File }>({});
  const pollRef = useRef<number | null>(null);

  const state = runs.data?.pipeline.state ?? "idle";
  const running = state === "running" || busy;

  useEffect(() => {
    if (!running) return;
    pollRef.current = window.setInterval(() => runs.reload(), 2000);
    return () => {
      if (pollRef.current) window.clearInterval(pollRef.current);
    };
  }, [running]);

  async function startRun() {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      if (files.kpi || files.cells || files.maintenance) {
        const result = await api.upload(files, workers);
        setMessage(`Upload accepted → processing in the background. Snapshot: ${result.upload_directory}`);
      } else {
        await api.runPipeline(workers);
        setMessage("Re-processing the active feed in the background.");
      }
      runs.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const benchmark: Benchmark | null = runs.data?.benchmark ?? null;
  const runsList = Object.values(benchmark?.runs ?? {});
  const comparison = benchmark?.comparison;
  const benchmarkBars = runsList.map((run) => ({ name: `${run.workers} worker${run.workers === 1 ? "" : "s"}`, seconds: run.wall_clock_seconds, rate: run.rows_per_second }));

  return (
    <div className="space-y-4">
      <SectionHeader
        title="Pipeline Control"
        subtitle="Streaming CSV ingest → process-pool parsing → 2-hour watermark → in-memory analytics → compressed state"
        right={<Badge tone={state === "failed" ? "bad" : state === "running" ? "warn" : "good"}>{state}</Badge>}
      />

      {runs.error && <ErrorBox error={runs.error} />}
      {error && <ErrorBox error={error} />}
      {message && <div className="rounded-lg border border-moss/35 bg-moss/10 px-3 py-2 text-xs text-moss">{message}</div>}

      <div className="grid gap-4 xl:grid-cols-[1.35fr_1fr]">
        <Card title="Current run" icon={<Gauge size={14} />} right={runs.data?.current ? <Badge tone="cyan">{runs.data.current.run_id}</Badge> : undefined}>
          {runs.loading && <Loading />}
          {runs.data?.current ? (
            <div className="space-y-3">
              <MetricGrid metrics={runs.data.current} />
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                <span>policy: <span className="font-mono text-slate-600">{runs.data.current.first_reading_policy ?? "zero"}</span></span>
                <span>·</span>
                <span>finished: <span className="font-mono text-slate-600">{clock(runs.data.current.finished_at)}</span></span>
                <span>·</span>
                <span>workers: <span className="font-mono text-slate-600">{runs.data.current.workers}</span></span>
              </div>
            </div>
          ) : <Empty>No run recorded yet.</Empty>}
        </Card>

        <Card title="Run / upload a new feed" icon={<UploadCloud size={14} />}>
          <div className="space-y-3">
            <div className="rounded-lg border border-dashed border-line bg-white/40 p-3">
              <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">CSV replacement (optional)</p>
              <div className="space-y-1.5">
                {(["kpi", "cells", "maintenance"] as const).map((key) => (
                  <label key={key} className="flex items-center justify-between gap-2 text-[11.5px]">
                    <span className="font-mono text-slate-500">{key === "kpi" ? "kpi_5min.csv" : `${key}.csv`}</span>
                    <input
                      type="file"
                      accept=".csv,text/csv"
                      onChange={(event) => setFiles((current) => ({ ...current, [key]: event.target.files?.[0] }))}
                      className="max-w-[210px] text-[10.5px] text-slate-500 file:mr-1.5 file:rounded file:border file:border-line file:bg-panel2 file:px-1.5 file:py-0.5 file:text-[10.5px] file:text-slate-600"
                    />
                  </label>
                ))}
              </div>
              <p className="mt-2 text-[10.5px] leading-snug text-slate-500">Headers are validated before the run. If no files are chosen, the active feed is reprocessed.</p>
            </div>
            <div className="flex items-end gap-2">
              <Field label="Workers">
                <select className="input" value={workers} onChange={(event) => setWorkers(Number(event.target.value))} disabled={running}>
                  {[1, 2, 4, 8].map((value) => <option key={value} value={value}>{value}</option>)}
                </select>
              </Field>
              <button onClick={startRun} disabled={running} className="btn btn-primary">
                {running ? <RefreshCw size={13} className="animate-spin" /> : <Play size={13} />}
                {running ? "Running…" : "Process feed"}
              </button>
            </div>
            {running && (
              <div>
                <Meter value={runs.data?.pipeline.progress ?? 5} label="Pipeline progress" />
                <p className="mt-1 text-[10.5px] text-slate-500">{runs.data?.pipeline.message}</p>
              </div>
            )}
          </div>
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Worker benchmark" icon={<Cpu size={14} />} right={comparison ? <Badge tone="cyan">speedup ×{num(comparison.speedup_1_to_4, 2)}</Badge> : undefined}>
          {benchmarkBars.length ? (
            <>
              <div className="h-48">
                <ResponsiveContainer>
                  <BarChart data={benchmarkBars} margin={{ top: 6, right: 10, left: -18, bottom: 0 }}>
                    <CartesianGrid stroke="#ddd8f8" strokeDasharray="3 4" vertical={false} />
                    <XAxis dataKey="name" {...chartAxis} tickLine={false} axisLine={false} />
                    <YAxis {...chartAxis} tickLine={false} axisLine={false} width={46} unit="s" />
                    <Tooltip {...tooltipStyle} formatter={(value: number) => [`${num(value, 2)} s`, "Wall clock"]} />
                    <Bar dataKey="seconds" fill="#22d3ee" radius={[4, 4, 0, 0]} maxBarSize={46} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <table className="mt-2 w-full">
                <thead><tr><th className="th">Run</th><th className="th text-right">Wall</th><th className="th text-right">Rows/s</th><th className="th text-right">Peak RAM</th><th className="th text-right">Measured</th></tr></thead>
                <tbody>
                  {runsList.map((run) => (
                    <tr key={`${run.workers}-${run.run_id}`}>
                      <td className="td">{run.workers} workers</td>
                      <td className="td text-right font-mono">{num(run.wall_clock_seconds, 2)}s</td>
                      <td className="td text-right font-mono">{num(run.rows_per_second, 0)}</td>
                      <td className="td text-right font-mono">{num(run.peak_memory_mb, 0)} MB</td>
                      <td className="td text-right font-mono text-[10.5px] text-slate-500">{clock(run.measured_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {comparison && <p className="mt-2 text-[10.5px] leading-snug text-slate-500">{comparison.honest_note}</p>}
            </>
          ) : <Empty>Run <span className="font-mono">python -m app.benchmark --workers 1</span> and <span className="font-mono">--workers 4</span> to record real timings.</Empty>}
        </Card>

        <Card title="Run history" icon={<Timer size={14} />} pad={false}>
          {runs.data?.history.length ? (
            <div className="max-h-[330px] overflow-auto">
              <table className="w-full">
                <thead><tr><th className="th">Run</th><th className="th text-right">Workers</th><th className="th text-right">Rows</th><th className="th text-right">Seconds</th><th className="th text-right">Finished</th></tr></thead>
                <tbody>
                  {[...runs.data.history].reverse().map((run) => (
                    <tr key={run.run_id} className="hover:bg-panel2/60">
                      <td className="td font-mono text-[10.5px] text-cyan">{run.run_id}</td>
                      <td className="td text-right">{run.workers}</td>
                      <td className="td text-right font-mono">{num(run.raw_rows)}</td>
                      <td className="td text-right font-mono">{num(run.duration_seconds, 2)}</td>
                      <td className="td text-right font-mono text-[10.5px] text-slate-500">{clock(run.finished_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <div className="p-4"><Empty>No history yet.</Empty></div>}
        </Card>
      </div>

      <Card title="Artefacts" icon={<DatabaseZap size={14} />}>
        <div className="flex flex-wrap gap-2">
          {[
            ["answers.json", "answers.json"],
            ["incidents.csv", "incidents.csv"],
            ["sleeping_cells.csv", "sleeping_cells.csv"],
            ["data_quality.json", "data_quality.json"],
            ["cell_totals.csv", "cell_totals.csv"],
            ["network_timeline.csv", "network_timeline.csv"],
            ["pipeline_benchmark.json", "pipeline_benchmark.json"],
          ].map(([label, file]) => (
            <a key={file} href={`/outputs/${file}`} target="_blank" rel="noreferrer" className="btn"><FileUp size={12} /> {label}</a>
          ))}
        </div>
        <p className="mt-2 text-[10.5px] text-slate-500">Compressed state is written atomically to <span className="font-mono">output/state.pkl.gz</span>; the dashboard never re-normalises PRB or reconstructs incidents.</p>
      </Card>
    </div>
  );
}
