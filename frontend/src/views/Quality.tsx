import { CheckCircle2, Database, Download, FileWarning, Layers, ScrollText, ShieldQuestion } from "lucide-react";
import { api } from "../api";
import { useAsync } from "../hooks";
import { Badge, Card, Empty, ErrorBox, Loading, NextStep, SectionHeader, Stat, num } from "../ui";

export default function Quality() {
  const quality = useAsync(() => api.quality(), []);
  const data = quality.data;
  const readiness = data?.readiness ?? {};

  return (
    <div className="space-y-4">
      <SectionHeader
        title="Data Quality & Lineage"
        subtitle="Deduplication, watermark lateness, missing readings, PRB validity and lifecycle accounting"
        right={
          <div className="flex flex-wrap gap-1.5">
            <a className="btn" href="/outputs/answers.json" target="_blank" rel="noreferrer"><Download size={12} /> answers.json</a>
            <a className="btn" href="/outputs/incidents.csv" target="_blank" rel="noreferrer"><Download size={12} /> incidents.csv</a>
            <a className="btn" href="/outputs/sleeping_cells.csv" target="_blank" rel="noreferrer"><Download size={12} /> sleeping_cells.csv</a>
          </div>
        }
      />

      {quality.error && <ErrorBox error={quality.error} />}
      {quality.loading && <Loading />}

      {data && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-6">
            <Stat label="Raw rows" value={num(readiness.raw_rows)} hint="streamed, never fully in RAM" icon={<Database size={14} />} />
            <Stat label="Clean readings" value={num(readiness.clean_readings)} hint={`${num(readiness.expected_readings)} expected`} tone="good" icon={<CheckCircle2 size={14} />} />
            <Stat label="Duplicates" value={num(readiness.duplicate_rows_removed)} hint={`${num(readiness.duplicate_groups)} groups · max ingest_seq wins`} tone="cyan" icon={<Layers size={14} />} />
            <Stat label="Missing" value={num(readiness.missing_readings)} hint="unknown, not down" tone="warn" icon={<FileWarning size={14} />} />
            <Stat label="Late rows" value={num(readiness.late_rows_beyond_watermark)} hint="beyond 2h watermark" tone={readiness.late_rows_beyond_watermark ? "bad" : "good"} icon={<ShieldQuestion size={14} />} />
            <Stat label="Counter resets" value={num(readiness.counter_resets)} hint="per-cell event-time diff" icon={<ScrollText size={14} />} />
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Lifecycle accounting" icon={<Database size={14} />}>
              <dl className="grid grid-cols-2 gap-2 text-[11.5px]">
                {[
                  ["Cells", readiness.active_cells + readiness.decommissioned_cells],
                  ["Active cells", readiness.active_cells],
                  ["Decommissioned", readiness.decommissioned_cells],
                  ["Post-decommission rows", readiness.post_decommission_rows],
                  ["Cell down intervals", readiness.cell_down_intervals],
                  ["Single-interval runs excluded", readiness.single_interval_down_runs_excluded],
                  ["PRB missing", readiness.empty_prb_values],
                  ["PRB invalid", readiness.invalid_prb_values],
                ].map(([label, value]) => (
                  <div key={String(label)} className="flex items-center justify-between rounded-md border border-line/60 bg-white/40 px-2 py-1.5">
                    <dt className="text-slate-500">{label}</dt>
                    <dd className="font-mono text-slate-800">{num(Number(value))}</dd>
                  </div>
                ))}
              </dl>
              <div className="mt-3 grid grid-cols-2 gap-2 text-[11px] sm:grid-cols-4">
                {Object.entries(data.interval_totals).map(([key, value]) => (
                  <div key={key} className="rounded-md border border-line/60 px-2 py-1.5">
                    <p className="text-[9.5px] uppercase tracking-wider text-slate-500">{key.replaceAll("_", " ")}</p>
                    <p className="mt-0.5 font-mono text-sm text-slate-700">{num(value)}</p>
                  </div>
                ))}
              </div>
            </Card>

            <Card title="Rule explanations" icon={<ScrollText size={14} />}>
              <ul className="space-y-2 text-[11.5px] leading-relaxed">
                {Object.entries(data.explanations).map(([rule, text]) => (
                  <li key={rule} className="rounded-md border border-line/60 bg-white/30 px-2.5 py-2">
                    <p className="mb-0.5 text-[10px] font-semibold uppercase tracking-wider text-cyan/80">{rule.replaceAll("_", " ")}</p>
                    <p className="text-slate-500">{text}</p>
                  </li>
                ))}
              </ul>
            </Card>
          </div>

          <div className="grid gap-4 xl:grid-cols-2">
            <Card title="Missing readings by cell" icon={<FileWarning size={14} />} pad={false} right={<Badge tone="warn">top {num(data.missing_readings_by_cell.length)}</Badge>}>
              {data.missing_readings_by_cell.length ? (
                <div className="max-h-[360px] overflow-auto">
                  <table className="w-full">
                    <thead><tr><th className="th">Cell</th><th className="th">Site</th><th className="th">Vendor</th><th className="th text-right">Missing</th><th className="th text-right">Expected</th></tr></thead>
                    <tbody>
                      {data.missing_readings_by_cell.map((row) => (
                        <tr key={row.cell_id} className="hover:bg-panel2/60">
                          <td className="td font-mono text-cyan">{row.cell_id}</td>
                          <td className="td">{row.site_id}</td>
                          <td className="td text-slate-500">{row.vendor}</td>
                          <td className="td text-right font-mono text-amberx">{num(row.missing)}</td>
                          <td className="td text-right font-mono">{num(row.expected)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : <div className="p-4"><Empty>No missing readings.</Empty></div>}
            </Card>

            <Card title="Duplicate groups by cell" icon={<Layers size={14} />} pad={false} right={<Badge tone="cyan">R1</Badge>}>
              {data.duplicate_groups_by_cell.length ? (
                <div className="max-h-[360px] overflow-auto">
                  <table className="w-full">
                    <thead><tr><th className="th">Cell</th><th className="th text-right">Groups</th><th className="th text-right">Extra rows</th></tr></thead>
                    <tbody>
                      {data.duplicate_groups_by_cell.map((row) => (
                        <tr key={row.cell_id} className="hover:bg-panel2/60">
                          <td className="td font-mono text-cyan">{row.cell_id}</td>
                          <td className="td text-right font-mono">{num(row.duplicate_groups)}</td>
                          <td className="td text-right font-mono text-slate-500">{num(row.extra_rows)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : <div className="p-4"><Empty>No duplicates.</Empty></div>}
            </Card>
          </div>
        </>
      )}

      <NextStep
        title="Data checked — ready to hand over?"
        body="This page proves the numbers are trustworthy. The Handover page turns them into copy-ready answers A1–A7 for the incoming shift."
        href="handover"
        cta="Go to the handover"
      />
    </div>
  );
}
