import { useEffect, useState } from "react";
import { Check, ClipboardCheck, ClipboardCopy, FileJson, GitCompareArrows, Info, Lock, Send } from "lucide-react";
import { api, type ChangeRequestState } from "../api";
import { useAsync } from "../hooks";
import { Badge, Card, Empty, ErrorBox, Field, Loading, SectionHeader, clock, num } from "../ui";

const RULES = [
  ["A1", "Clean readings after R1 deduplication", "Highest ingest_seq per (cell_id, ts)"],
  ["A2", "Total traffic in GB after R3 counter diff", "First reading counts as zero; GB = bytes / 1e9"],
  ["A3", "Unplanned site incidents after R5/R6", "2+ consecutive down intervals, full maintenance containment"],
  ["A4", "Mean PRB utilisation (%) to 2 dp", "CHARLIE ×100, missing/invalid excluded"],
  ["A5", "Sleeping cells (comma-separated)", "Day-1 baseline vs Day 2, sustained ≥ 30 min"],
  ["A6", "Post-change total traffic (GB)", "Late rows merged (R1) + 3-interval incident rule"],
  ["A7", "Post-change unplanned incidents", "3 consecutive down intervals, full maintenance containment"],
] as const;

const TEMPLATE = `{
  "status": "applied",
  "request_id": "CR-000",
  "description": "Describe the approved change",
  "operations": [
    {
      "type": "add_maintenance_window",
      "ticket": "CHG-000",
      "site_id": "MH0000",
      "start_ist": "2026-12-08 10:30",
      "end_ist": "2026-12-08 11:00",
      "activity": "Planned works"
    }
  ]
}`;

export default function Handover() {
  const handover = useAsync(() => api.answers(), []);
  const request = useAsync(() => api.changeRequest(), []);
  const [draft, setDraft] = useState(TEMPLATE);
  const [touched, setTouched] = useState(false);
  const [result, setResult] = useState<ChangeRequestState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);

  const appliedRequest = request.data?.state?.status === "applied" ? request.data.state.request : null;

  useEffect(() => {
    if (appliedRequest && !touched) {
      setDraft(JSON.stringify(appliedRequest, null, 2));
    }
  }, [appliedRequest, touched]);


  async function apply() {
    setBusy(true);
    setError(null);
    try {
      const payload = JSON.parse(draft);
      const applied = await api.applyChangeRequest(payload);
      setResult(applied);
      handover.reload();
      request.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  const answers = handover.data?.answers;
  const pending = answers?.A6 === null || answers?.A6 === undefined;
  const state = request.data?.state;
  const comparison = state?.comparison;
  const late = comparison?.late_rows;

  const plainSummary = answers
    ? [
        `DigiPlus night-shift handover (NOC-5900) — 07–08 Dec 2026`,
        `Clean readings: ${num(answers.A1)} · Traffic carried: ${num(answers.A2, 2)} GB · Unplanned incidents needing attention: ${num(answers.A3)} · Mean PRB: ${num(answers.A4, 2)}%`,
        `Sleeping cells (awake but carrying ~no traffic): ${answers.A5}`,
        pending
          ? `Post-change figures: pending — waiting for the approved change request.`
          : `After the change request: traffic ${num(answers.A6, 2)} GB, unplanned incidents ${num(answers.A7)} (3-interval rule + late collector rows merged, nothing re-read).`,
        `Baseline A1–A5 unchanged by the change; A6/A7 reported beside them. Full workings: Handover page, outputs/answers.json.`,
      ].join("\n")
    : "";

  async function copySummary() {
    try {
      await navigator.clipboard.writeText(plainSummary);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2500);
    } catch {
      setCopied(false);
    }
  }

  return (
    <div className="space-y-4">
      <SectionHeader
        title="Night Shift Handover"
        subtitle={
          pending
            ? "All answers are computed from the supplied CSVs; A6/A7 remain pending until an approved change request is applied"
            : "Baseline A1–A5 plus the applied change: late collector rows merged into the final grids and the incident rule raised to 3 consecutive down intervals"
        }
        right={<Badge tone={pending ? "warn" : "good"}>{pending ? "A6/A7 pending" : "change applied"}</Badge>}
      />

      {handover.error && <ErrorBox error={handover.error} />}
      {handover.loading && <Loading />}

      {answers && (
        <>
          <div className="grid gap-4 xl:grid-cols-[1.45fr_1fr]">
            <Card title="Assessment answers" icon={<ClipboardCheck size={14} />} pad={false} right={<Badge tone="cyan">generated {clock(handover.data?.generated_at)}</Badge>}>
              <table className="w-full">
                <thead><tr><th className="th">Ref</th><th className="th">Question</th><th className="th">Rule</th><th className="th text-right">Answer</th></tr></thead>
                <tbody>
                  {RULES.map(([ref, label, rule]) => {
                    const value = answers[ref as keyof typeof answers];
                    const isPending = (ref === "A6" || ref === "A7") && (value === null || value === undefined);
                    return (
                      <tr key={ref} className="hover:bg-panel2/50">
                        <td className="td font-mono font-semibold text-cyan">{ref}</td>
                        <td className="td whitespace-normal text-slate-600">{label}</td>
                        <td className="td whitespace-normal text-[10.5px] text-slate-500">{rule}</td>
                        <td className="td text-right">
                          {isPending ? <Badge tone="warn">PENDING</Badge> : <span className="font-mono text-[13px] font-semibold text-slate-900">{String(value)}</span>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <div className="border-t border-line/60 px-3 py-2 text-[10.5px] text-slate-500">
                A1–A5 are the shift baseline. A6/A7 are only populated when the approved change request is applied; they never overwrite the baseline.
              </div>
            </Card>

            <Card title="Baseline diagnostics" icon={<Info size={14} />}>
              <div className="grid grid-cols-2 gap-2 text-[11.5px]">
                {Object.entries(handover.data?.diagnostics ?? {}).map(([key, value]) => (
                  <div key={key} className="rounded-md border border-line/60 bg-white/40 px-2 py-1.5">
                    <p className="text-[9.5px] uppercase tracking-wider text-slate-500">{key.replaceAll("_", " ")}</p>
                    <p className="mt-0.5 truncate font-mono text-[11.5px] text-slate-700" title={Array.isArray(value) ? value.join(", ") : String(value)}>
                      {Array.isArray(value) ? `${value.length} cells` : typeof value === "number" ? num(value, Number.isInteger(value) ? 0 : 2) : String(value ?? "—")}
                    </p>
                  </div>
                ))}
              </div>
            </Card>
          </div>

          <Card title="Hand this to the next shift (plain English)" icon={<ClipboardCopy size={14} />} right={
            <button onClick={copySummary} disabled={!answers} className="btn btn-primary">
              {copied ? <Check size={12} /> : <ClipboardCopy size={12} />} {copied ? "Copied!" : "Copy summary"}
            </button>
          }>
            <p className="whitespace-pre-line rounded-xl border border-line/70 bg-white/60 px-4 py-3 font-mono text-[12px] leading-relaxed text-slate-700">
              {plainSummary}
            </p>
            <p className="mt-2 text-[11px] text-slate-500">
              One click copies exactly this text for chat, email or the handover log — generated live from the answers above, never typed by hand.
            </p>
          </Card>

          <div className="grid gap-4 xl:grid-cols-[1fr_1.1fr]">
            <Card title="Change-request status" icon={<Lock size={14} />}>
              {request.loading && <Loading />}
              {request.data && (
                <div className="space-y-2 text-[11.5px]">
                  <div className="flex items-center justify-between rounded-md border border-line/60 bg-white/40 px-2.5 py-2">
                    <span className="text-slate-500">Configured status</span>
                    <Badge tone={request.data.configured.status === "applied" ? "good" : "warn"}>{String(request.data.configured.status)}</Badge>
                  </div>
                  <div className="flex items-center justify-between rounded-md border border-line/60 bg-white/40 px-2.5 py-2">
                    <span className="text-slate-500">Current store state</span>
                    <Badge tone={request.data.state?.status === "applied" ? "good" : "warn"}>{String(request.data.state?.status ?? "pending")}</Badge>
                  </div>
                  {request.data.state?.status === "applied" && (
                    <div className="rounded-md border border-moss/30 bg-moss/5 px-2.5 py-2 font-mono text-[11px]">
                      A6 {num(request.data.state.post_a2 ?? null, 2)} GB · A7 {num(request.data.state.post_a3 ?? null)}
                    </div>
                  )}
                  <p className="leading-relaxed text-slate-500">{request.data.note}</p>
                </div>
              )}
            </Card>

            <Card title="Apply approved change" icon={<GitCompareArrows size={14} />}>
              <div className="space-y-2">
                <Field label="Validated change-request JSON">
                  <textarea value={draft} onChange={(event) => { setTouched(true); setDraft(event.target.value); }} rows={9} spellCheck={false} className="input font-mono text-[11px] leading-relaxed" />
                </Field>
                {error && <ErrorBox error={error} />}
                {result && (
                  <div className="rounded-lg border border-moss/35 bg-moss/10 px-3 py-2 text-[11.5px] text-moss">
                    Applied {result.status === "applied" ? "" : result.status}: A6 = {num(result.post_a2 ?? null, 2)} GB, A7 = {num(result.post_a3 ?? null)}.
                  </div>
                )}
                <div className="flex items-center justify-between">
                  <p className="flex items-center gap-1 text-[10.5px] text-slate-500"><FileJson size={11} /> Operations are validated before replay.</p>
                  <button onClick={apply} disabled={busy} className="btn btn-primary"><Send size={12} /> {busy ? "Applying…" : "Apply change"}</button>
                </div>
              </div>
            </Card>
          </div>

          {state?.status === "applied" && comparison && (
            <Card title="Change-request impact" icon={<GitCompareArrows size={14} />} right={<Badge tone="good">{state.request_id ?? "applied"}</Badge>}>
              <div className="grid gap-3 lg:grid-cols-[1.1fr_1fr]">
                <div className="grid grid-cols-2 gap-2 text-[11.5px]">
                  <div className="rounded-md border border-line/60 bg-white/40 px-2.5 py-2">
                    <p className="text-[9.5px] uppercase tracking-wider text-slate-500">Baseline A2 → A6</p>
                    <p className="mt-0.5 font-mono text-[12px] text-slate-700">{num(state.baseline_a2 ?? null, 2)} → <span className="text-moss">{num(state.post_a2 ?? null, 2)}</span> GB</p>
                    <p className="text-[10px] text-slate-500">Δ {num(comparison.traffic_delta_gb ?? 0, 2)} GB</p>
                  </div>
                  <div className="rounded-md border border-line/60 bg-white/40 px-2.5 py-2">
                    <p className="text-[9.5px] uppercase tracking-wider text-slate-500">Baseline A3 → A7</p>
                    <p className="mt-0.5 font-mono text-[12px] text-slate-700">{num(state.baseline_a3 ?? null)} → <span className="text-moss">{num(state.post_a3 ?? null)}</span></p>
                    <p className="text-[10px] text-slate-500">Δ {num(comparison.incident_delta ?? 0)} incidents · threshold {state.min_consecutive_down_intervals ?? 3}</p>
                  </div>
                  {late && (
                    <div className="col-span-2 rounded-md border border-line/60 bg-white/40 px-2.5 py-2">
                      <p className="text-[9.5px] uppercase tracking-wider text-slate-500">Late collector rows (no feed re-read)</p>
                      <p className="mt-0.5 text-slate-600">
                        <span className="font-mono text-slate-800">{late.applied}</span>/{late.rows_in_file} applied · {late.filled_gaps} gap fills · {late.replaced_readings} replacements · {late.ignored_lower_ingest_seq} lost on ingest_seq
                      </p>
                      <p className="text-[10px] text-slate-500">{late.older_than_2h_watermark} rows older than the 2 h watermark ({late.watermark ? clock(late.watermark) : "—"}).</p>
                    </div>
                  )}
                </div>
                <p className="text-[11px] leading-relaxed text-slate-500">
                  The request is evaluated on a clone of the processed network. A1–A5, the baseline incident list and the
                  sleeping-cell evidence stay exactly as submitted; A6/A7 report the post-change state. All 99 late rows are
                  merged by R1 order (highest <span className="font-mono">ingest_seq</span> wins) and analytics replay from the grids.
                </p>
              </div>
            </Card>
          )}
        </>
      )}

      {!handover.loading && !answers && <Empty>No handover data loaded.</Empty>}
    </div>
  );
}
