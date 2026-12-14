import { useMemo, useState } from "react";
import { BellRing, CalendarClock, ChevronRight, ShieldAlert, Wrench, X } from "lucide-react";
import type { Incident } from "../api";
import { api } from "../api";
import { useAsync } from "../hooks";
import { Badge, Card, Empty, ErrorBox, Field, Loading, NextStep, SectionHeader, Stat, clock, num } from "../ui";

type Detail = {
  incident: Incident;
  maintenance_windows: { ticket: string; activity: string; start_ist: string; end_ist: string; start_utc: string; end_utc: string }[];
  cell_outages: { outage_id: string; cell_id: string; start_utc: string; end_utc: string; duration_minutes: number; interval_count: number; qualified: boolean }[];
};

function IncidentDetail({ incidentId, onClose }: { incidentId: string; onClose: () => void }) {
  const detail = useAsync(() => api.get<Detail>(`/api/incidents/${incidentId}`), [incidentId]);
  const incident = detail.data?.incident;

  return (
    <Card
      title={`Incident ${incidentId}`}
      icon={<ShieldAlert size={14} />}
      right={<button onClick={onClose} className="rounded-md border border-line p-1 text-slate-500 hover:text-slate-900"><X size={13} /></button>}
      pad={false}
    >
      {detail.loading && <Loading />}
      {detail.error && <div className="p-3"><ErrorBox error={detail.error} /></div>}
      {incident && (
        <div className="space-y-3 p-4">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={incident.classification === "planned" ? "warn" : "bad"}>{incident.classification}</Badge>
            <span className="font-mono text-sm font-semibold text-slate-900">{incident.site_id}</span>
            <span className="text-[11px] text-slate-500">{incident.cluster} · {incident.vendor}</span>
          </div>
          <div className="grid grid-cols-2 gap-2 text-[11.5px]">
            <div><p className="card-title">Start (UTC)</p><p className="mt-0.5 font-mono text-slate-700">{clock(incident.start_utc)}</p></div>
            <div><p className="card-title">End (UTC)</p><p className="mt-0.5 font-mono text-slate-700">{clock(incident.end_utc)}</p></div>
            <div><p className="card-title">Duration</p><p className="mt-0.5 font-mono text-slate-700">{incident.duration_minutes} min</p></div>
            <div><p className="card-title">Cell intervals</p><p className="mt-0.5 font-mono text-slate-700">{incident.cell_interval_count}</p></div>
          </div>
          <div>
            <p className="card-title mb-1">Affected cells</p>
            <div className="flex flex-wrap gap-1">
              {incident.affected_cell_ids.map((cell) => <span key={cell} className="chip font-mono">{cell}</span>)}
            </div>
          </div>
          <div className="rounded-lg border border-line bg-white/40 p-2.5">
            <p className="card-title mb-1">R6 classification evidence</p>
            <p className="text-[11.5px] leading-relaxed text-slate-600">{incident.explanation}</p>
          </div>
          <div>
            <p className="card-title mb-1">Maintenance windows at this site</p>
            {detail.data?.maintenance_windows.length ? (
              <div className="space-y-1.5">
                {detail.data.maintenance_windows.map((window) => (
                  <div key={window.ticket} className="rounded-md border border-amberx/25 bg-amberx/5 px-2 py-1.5 text-[11px]">
                    <p className="font-mono text-amberx">{window.ticket} · {window.activity}</p>
                    <p className="text-slate-500">{window.start_ist} → {window.end_ist} IST</p>
                  </div>
                ))}
              </div>
            ) : <p className="text-[11.5px] text-slate-500">No maintenance window covers this site.</p>}
          </div>
          <div>
            <p className="card-title mb-1">Cell down runs (R5)</p>
            {detail.data?.cell_outages.length ? (
              <table className="w-full">
                <thead><tr><th className="th">Outage</th><th className="th">Cell</th><th className="th">Window</th><th className="th text-right">Minutes</th></tr></thead>
                <tbody>
                  {detail.data.cell_outages.map((outage) => (
                    <tr key={outage.outage_id}>
                      <td className="td font-mono text-[10.5px]">{outage.outage_id}</td>
                      <td className="td font-mono text-cyan">{outage.cell_id}</td>
                      <td className="td font-mono text-[10.5px]">{clock(outage.start_utc)} → {clock(outage.end_utc)}</td>
                      <td className="td text-right font-mono">{outage.duration_minutes}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : <p className="text-[11.5px] text-slate-500">No qualifying cell run.</p>}
          </div>
        </div>
      )}
    </Card>
  );
}

export default function Incidents() {
  const [classification, setClassification] = useState("");
  const [search, setSearch] = useState("");
  const [site, setSite] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const query = useMemo(() => {
    const params = new URLSearchParams({ limit: "500" });
    if (classification) params.set("classification", classification);
    if (search.trim()) params.set("search", search.trim());
    if (site.trim()) params.set("site_id", site.trim());
    return params.toString();
  }, [classification, search, site]);

  const incidents = useAsync(() => api.incidents(query), [query]);

  return (
    <div className="space-y-4">
      <SectionHeader title="Incident Review" subtitle="R5 site merging of 2+ consecutive exactly-5-minute cell outages · R6 full-containment maintenance rule" right={<Badge tone="bad"><ShieldAlert size={11} /> unplanned focus</Badge>} />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Unplanned" value={num(incidents.data?.summary.unplanned ?? 0)} hint="A3 answer" tone="bad" icon={<ShieldAlert size={14} />} />
        <Stat label="Planned" value={num(incidents.data?.summary.planned ?? 0)} hint="fully inside maintenance" tone="warn" icon={<Wrench size={14} />} />
        <Stat label="Total site incidents" value={num(incidents.data?.summary.total ?? 0)} hint="merged overlapping cell runs" tone="cyan" icon={<BellRing size={14} />} />
        <Stat label="Filtered rows" value={num(incidents.data?.total ?? 0)} hint="query result" />
      </div>

      <div className="grid gap-4 xl:grid-cols-[1.6fr_1fr]">
        <Card title="Incidents" icon={<CalendarClock size={14} />} pad={false} right={<span className="text-[11px] text-slate-500">semi-open windows</span>}>
          <div className="grid grid-cols-2 gap-2 border-b border-line/60 px-3 py-2.5 lg:grid-cols-3">
            <Field label="Class">
              <select className="input" value={classification} onChange={(e) => setClassification(e.target.value)}>
                <option value="">All</option>
                <option value="unplanned">Unplanned</option>
                <option value="planned">Planned</option>
              </select>
            </Field>
            <Field label="Site">
              <input className="input" value={site} onChange={(e) => setSite(e.target.value)} placeholder="MH…" />
            </Field>
            <Field label="Search">
              <input className="input" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="site, cell, ticket" />
            </Field>
          </div>
          {incidents.error && <div className="p-3"><ErrorBox error={incidents.error} /></div>}
          <div className="max-h-[560px] overflow-auto">
            <table className="w-full">
              <thead><tr><th className="th">ID</th><th className="th">Site</th><th className="th">Window (UTC)</th><th className="th text-right">Min</th><th className="th">Class</th><th className="th" /></tr></thead>
              <tbody>
                {(incidents.data?.items ?? []).map((incident) => (
                  <tr key={incident.incident_id} onClick={() => setSelected(incident.incident_id)} className={`cursor-pointer hover:bg-panel2/70 ${selected === incident.incident_id ? "bg-cyan/10" : ""}`}>
                    <td className="td font-mono text-cyan">{incident.incident_id}</td>
                    <td className="td">{incident.site_id}</td>
                    <td className="td font-mono text-[11px]">{clock(incident.start_utc)} → {clock(incident.end_utc)}</td>
                    <td className="td text-right font-mono">{incident.duration_minutes}</td>
                    <td className="td">{incident.classification === "planned" ? <Badge tone="warn">planned</Badge> : <Badge tone="bad">unplanned</Badge>}</td>
                    <td className="td text-slate-600"><ChevronRight size={13} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!incidents.loading && !incidents.data?.items.length && <div className="p-4"><Empty>No incidents match the filters.</Empty></div>}
          </div>
        </Card>
        {selected ? <IncidentDetail incidentId={selected} onClose={() => setSelected(null)} /> : (
          <Card title="Incident detail" icon={<ShieldAlert size={14} />}><Empty>Select an incident to inspect cell runs and maintenance containment.</Empty></Card>
        )}
      </div>

      <NextStep
        title="Outages understood — now check for quiet cells"
        body="A cell can look 'available' yet carry almost no traffic — a sleeping cell. The next page compares today with yesterday, slot by slot."
        href="sleeping"
        cta="Check for sleeping cells"
      />
    </div>
  );
}
