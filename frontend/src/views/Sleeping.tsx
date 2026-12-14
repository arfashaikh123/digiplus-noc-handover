import { MoonStar, Radar, ScanSearch, ShieldCheck } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { useAsync } from "../hooks";
import { Badge, Card, Empty, ErrorBox, Loading, NextStep, SectionHeader, Stat, chartAxis, clock, num, pct, tooltipStyle } from "../ui";

export default function Sleeping() {
  const data = useAsync(() => api.sleeping(), []);
  const high = data.data?.high_confidence ?? [];
  const investigation = data.data?.investigation ?? [];
  const chart = high.map((candidate) => ({
    cell: candidate.cell_id.replace("MH", ""),
    baseline: candidate.baseline_avg_bytes / 1e6,
    actual: candidate.actual_avg_bytes / 1e6,
  }));

  return (
    <div className="space-y-4">
      <SectionHeader
        title="Sleeping Cell Detection"
        subtitle="Day-1 matched baseline vs Day 2 · sustained ≥ 30 min · available only · high-confidence cells form A5"
        right={<Badge tone="good"><ShieldCheck size={11} /> answer {data.data?.a5 || "—"}</Badge>}
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="High confidence" value={num(data.data?.high_confidence_count ?? 0)} hint="included in A5" tone="good" icon={<MoonStar size={14} />} />
        <Stat label="Investigation" value={num(data.data?.investigation_count ?? 0)} hint="reported separately, not A5" tone="warn" icon={<ScanSearch size={14} />} />
        <Stat label="Min sustained" value={`${num(data.data?.thresholds.min_sustained_minutes ?? 0)}m`} hint="configurable in detection.yaml" />
        <Stat label="Confidence threshold" value={num(data.data?.thresholds.high_confidence_threshold ?? 0)} hint="0–100 weighted score" tone="cyan" icon={<Radar size={14} />} />
      </div>

      {data.error && <ErrorBox error={data.error} />}
      {data.loading && <Loading />}

      {!!high.length && (
        <>
          <Card title="Baseline vs Day 2 · average MB per 5-minute interval" icon={<MoonStar size={14} />}>
            <div className="h-56">
              <ResponsiveContainer>
                <BarChart data={chart} margin={{ top: 6, right: 10, left: 4, bottom: 0 }}>
                  <CartesianGrid stroke="#ddd8f8" strokeDasharray="3 4" vertical={false} />
                  <XAxis dataKey="cell" {...chartAxis} tickLine={false} axisLine={false} />
                  <YAxis {...chartAxis} tickLine={false} axisLine={false} width={62} tickFormatter={(value: number) => `${num(value)} MB`} />
                  <Tooltip {...tooltipStyle} formatter={(value: number, name: string) => [`${num(value, 2)} MB`, name === "baseline" ? "Day-1 baseline" : "Day 2 actual"]} />
                  <Bar dataKey="baseline" fill="#334155" radius={[4, 4, 0, 0]} maxBarSize={30} />
                  <Bar dataKey="actual" fill="#34d399" radius={[4, 4, 0, 0]} maxBarSize={30} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>

          <div className="grid gap-3 xl:grid-cols-2">
            {high.map((candidate) => (
              <Card key={candidate.cell_id} title={`${candidate.cell_id} · ${candidate.site_id}`} icon={<MoonStar size={14} />} right={<Badge tone="good">score {num(candidate.confidence_score, 1)}</Badge>}>
                <div className="grid grid-cols-2 gap-x-3 gap-y-2 text-[11.5px] lg:grid-cols-3">
                  <div><p className="card-title">Reduction</p><p className="mt-0.5 font-mono text-sm text-moss">{pct(candidate.reduction_pct)}</p></div>
                  <div><p className="card-title">Availability</p><p className="mt-0.5 font-mono text-sm text-slate-700">{pct(candidate.availability_pct)}</p></div>
                  <div><p className="card-title">Duration</p><p className="mt-0.5 font-mono text-sm text-slate-700">{num(candidate.duration_minutes)}m</p></div>
                  <div className="col-span-2 lg:col-span-3">
                    <p className="card-title">Window (UTC)</p>
                    <p className="mt-0.5 font-mono text-[11px] text-slate-600">{clock(candidate.anomaly_start_utc)} → {clock(candidate.anomaly_end_utc)}</p>
                  </div>
                  <div className="col-span-2 lg:col-span-3"><p className="text-slate-500">{candidate.explanation}</p></div>
                </div>
              </Card>
            ))}
          </div>
        </>
      )}

      <Card title="Investigation queue (not in A5)" icon={<ScanSearch size={14} />} pad={false} right={<Badge tone="warn">{num(investigation.length)} candidates</Badge>}>
        {investigation.length ? (
          <div className="max-h-[420px] overflow-auto">
            <table className="w-full">
              <thead><tr><th className="th">Candidate</th><th className="th">Cell</th><th className="th">Cluster</th><th className="th">Window</th><th className="th text-right">Reduce</th><th className="th text-right">Score</th></tr></thead>
              <tbody>
                {investigation.map((candidate) => (
                  <tr key={candidate.candidate_id} className="hover:bg-panel2/60">
                    <td className="td font-mono text-[10.5px] text-slate-500">{candidate.candidate_id}</td>
                    <td className="td font-mono text-cyan">{candidate.cell_id}</td>
                    <td className="td">{candidate.cluster}</td>
                    <td className="td font-mono text-[10.5px]">{clock(candidate.anomaly_start_utc)}</td>
                    <td className="td text-right font-mono text-amberx">{pct(candidate.reduction_pct)}</td>
                    <td className="td text-right font-mono">{num(candidate.confidence_score, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <div className="p-4"><Empty>No lower-confidence candidates.</Empty></div>}
      </Card>

      {data.data?.thresholds && (
        <Card title="Detection thresholds" icon={<Radar size={14} />}>
          <div className="flex flex-wrap gap-1.5">
            {Object.entries(data.data.thresholds).map(([key, value]) => (
              <span key={key} className="chip font-mono text-[10.5px]">{key.replaceAll("_", " ")} = {String(value)}</span>
            ))}
          </div>
        </Card>
      )}

      <NextStep
        title="Quiet cells spotted — can we trust the data?"
        body="Before handing over, prove the numbers: duplicates removed, missing readings handled honestly, and PRB normalised per vendor. That audit trail lives on the next page."
        href="quality"
        cta="Verify the data"
      />
    </div>
  );
}
