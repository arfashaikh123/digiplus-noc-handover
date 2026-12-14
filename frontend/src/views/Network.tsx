import { useMemo, useState } from "react";
import { Filter, Grid3X3, Search, Signal, Table2, X } from "lucide-react";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { CellRow, NetworkMap } from "../api";
import { api } from "../api";
import { useAsync } from "../hooks";
import { Badge, Card, Empty, ErrorBox, Field, Loading, NextStep, SectionHeader, Stat, chartAxis, clock, gb, num, shortTs, tooltipStyle } from "../ui";

const statusTone = (code: number) =>
  code === 2 ? "border-danger/50 bg-danger/15 text-danger" : code === 3 ? "border-amberx/40 bg-amberx/10 text-amberx" : code === 1 ? "border-moss/30 bg-moss/10 text-moss" : "border-line bg-panel2 text-slate-500";

function CellExplorer({ onPick, selected }: { onPick: (id: string) => void; selected: string | null }) {
  const [search, setSearch] = useState("");
  const [cluster, setCluster] = useState("");
  const [vendor, setVendor] = useState("");
  const [status, setStatus] = useState("");
  const [sort, setSort] = useState("traffic_gb");
  const [order, setOrder] = useState("desc");

  const all = useAsync(() => api.cells("limit=500&sort=cell_id"), []);
  const options = useMemo(() => {
    const items = all.data?.items ?? [];
    return {
      clusters: [...new Set(items.map((c) => c.cluster))].sort(),
      vendors: [...new Set(items.map((c) => c.vendor))].sort(),
    };
  }, [all.data]);

  const query = useMemo(() => {
    const params = new URLSearchParams({ limit: "500", sort, order });
    if (search.trim()) params.set("search", search.trim());
    if (cluster) params.set("cluster", cluster);
    if (vendor) params.set("vendor", vendor);
    if (status) params.set("status", status);
    return params.toString();
  }, [search, cluster, vendor, status, sort, order]);

  const cells = useAsync(() => api.cells(query), [query]);

  return (
    <Card
      title="Cell explorer"
      icon={<Table2 size={14} />}
      pad={false}
      right={<Badge>{num(cells.data?.total ?? 0)} cells</Badge>}
    >
      <div className="grid grid-cols-2 gap-2 border-b border-line/60 px-3 py-2.5 lg:grid-cols-4">
        <Field label="Search">
          <div className="flex items-center gap-1.5 rounded-lg border border-line bg-white/60 px-2">
            <Search size={13} className="text-slate-500" />
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="cell or site" className="w-full bg-transparent py-1.5 text-sm outline-none" />
          </div>
        </Field>
        <Field label="Cluster">
          <select className="input" value={cluster} onChange={(e) => setCluster(e.target.value)}>
            <option value="">All clusters</option>
            {options.clusters.map((value) => <option key={value} value={value}>{value}</option>)}
          </select>
        </Field>
        <Field label="Vendor">
          <select className="input" value={vendor} onChange={(e) => setVendor(e.target.value)}>
            <option value="">All vendors</option>
            {options.vendors.map((value) => <option key={value} value={value}>{value}</option>)}
          </select>
        </Field>
        <Field label="Lifecycle">
          <div className="flex gap-1.5">
            <select className="input w-full" value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All states</option>
              <option value="active">Active</option>
              <option value="decommissioned">Decommissioned</option>
            </select>
            <select className="input" value={`${sort}:${order}`} onChange={(e) => { const [s, o] = e.target.value.split(":"); setSort(s); setOrder(o); }}>
              <option value="traffic_gb:desc">Traffic ↓</option>
              <option value="traffic_gb:asc">Traffic ↑</option>
              <option value="mean_prb:desc">PRB ↓</option>
              <option value="missing_readings:desc">Missing ↓</option>
              <option value="cell_id:asc">Cell ID</option>
            </select>
          </div>
        </Field>
      </div>
      {cells.error && <div className="p-3"><ErrorBox error={cells.error} /></div>}
      <div className="max-h-[420px] overflow-auto">
        <table className="w-full">
          <thead><tr><th className="th">Cell</th><th className="th">Site</th><th className="th">Vendor</th><th className="th text-right">Traffic</th><th className="th text-right">PRB</th><th className="th text-right">Missing</th><th className="th">Flags</th></tr></thead>
          <tbody>
            {(cells.data?.items ?? []).map((cell) => (
              <tr key={cell.cell_id} onClick={() => onPick(cell.cell_id)} className={`cursor-pointer hover:bg-panel2/70 ${selected === cell.cell_id ? "bg-cyan/10" : ""}`}>
                <td className="td font-mono text-cyan">{cell.cell_id}</td>
                <td className="td">{cell.site_id}</td>
                <td className="td text-slate-500">{cell.vendor}</td>
                <td className="td text-right font-mono">{num(cell.traffic_gb, 1)}</td>
                <td className="td text-right font-mono">{cell.mean_prb === null ? "—" : num(cell.mean_prb, 1)}</td>
                <td className={`td text-right font-mono ${cell.missing_readings > 0 ? "text-amberx" : ""}`}>{num(cell.missing_readings)}</td>
                <td className="td space-x-1">
                  {cell.decommissioned && <Badge tone="warn">decom</Badge>}
                  {cell.sleeping_suspect && <Badge tone="good">sleeping</Badge>}
                  {cell.down_intervals > 0 && <Badge tone="bad">{cell.down_intervals} down</Badge>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!cells.loading && !cells.data?.items.length && <div className="p-4"><Empty>No cells match the filters.</Empty></div>}
      </div>
    </Card>
  );
}

function CellDetail({ cellId, onClose }: { cellId: string; onClose: () => void }) {
  const [day, setDay] = useState(2);
  const detail = useAsync(() => api.cell(cellId), [cellId]);
  const series = useAsync(() => api.cellSeries(cellId, `day=${day}`), [cellId, day]);
  const points = (series.data?.points ?? []).map((point) => ({ ...point, label: shortTs(point.ts) }));
  const cell: CellRow | undefined = detail.data?.totals;

  return (
    <Card
      title={`Cell ${cellId}`}
      icon={<Signal size={14} />}
      right={
        <div className="flex items-center gap-2">
          <div className="flex overflow-hidden rounded-md border border-line">
            {[1, 2].map((value) => (
              <button key={value} onClick={() => setDay(value)} className={`px-2 py-1 text-[11px] ${day === value ? "bg-cyan/20 text-cyan" : "text-slate-500 hover:text-slate-900"}`}>Day {value}</button>
            ))}
          </div>
          <button onClick={onClose} className="rounded-md border border-line p-1 text-slate-500 hover:text-slate-900"><X size={13} /></button>
        </div>
      }
      pad={false}
    >
      {detail.loading && <Loading />}
      {cell && (
        <>
          <div className="grid grid-cols-2 gap-2 px-4 py-3 lg:grid-cols-4">
            <div><p className="card-title">Site</p><p className="mt-0.5 font-mono text-sm text-slate-700">{cell.site_id}</p></div>
            <div><p className="card-title">Vendor</p><p className="mt-0.5 font-mono text-sm text-slate-700">{cell.vendor}</p></div>
            <div><p className="card-title">Day {day} traffic</p><p className="mt-0.5 font-mono text-sm text-cyan">{gb(day === 2 ? cell.day2_gb : cell.day1_gb)}</p></div>
            <div><p className="card-title">Status</p><p className="mt-0.5">{cell.decommissioned ? <Badge tone="warn">decommissioned</Badge> : <Badge tone="good">active</Badge>}</p></div>
          </div>
          <div className="h-60 px-2 pb-3">
            {series.loading ? <Loading /> : !points.length ? <Empty>No series data.</Empty> : (
              <ResponsiveContainer>
                <ComposedChart data={points} margin={{ top: 8, right: 12, left: -10, bottom: 0 }}>
                  <CartesianGrid stroke="#ddd8f8" strokeDasharray="3 4" vertical={false} />
                  <XAxis dataKey="label" {...chartAxis} interval={47} tickLine={false} axisLine={false} />
                  <YAxis yAxisId="left" {...chartAxis} tickLine={false} axisLine={false} width={50} />
                  <YAxis yAxisId="right" orientation="right" domain={[0, 100]} {...chartAxis} tickLine={false} axisLine={false} width={38} />
                  <Tooltip {...tooltipStyle} formatter={(value: number, name: string) => [name === "prb_norm" ? `${num(value, 1)}%` : `${num(value, 2)} GB`, name === "prb_norm" ? "PRB" : "Traffic"]} />
                  <Area yAxisId="left" type="monotone" dataKey="traffic_gb" stroke="#22d3ee" fill="#22d3ee" fillOpacity={0.15} strokeWidth={1.6} connectNulls={false} />
                  <Line yAxisId="right" type="monotone" dataKey="prb_norm" stroke="#fbbf24" strokeWidth={1.2} dot={false} connectNulls={false} />
                </ComposedChart>
              </ResponsiveContainer>
            )}
          </div>
          <div className="grid gap-3 border-t border-line/60 px-4 py-3 lg:grid-cols-2">
            <div>
              <p className="card-title mb-1.5">Interval legend</p>
              <p className="text-[11.5px] leading-relaxed text-slate-500">
                Missing = no row (unknown), never an outage. Down = <span className="font-mono">avail_sec == 0</span>.
                Decommissioned = expected silence after <span className="font-mono">{cell.decommissioned_at ?? "n/a"}</span>.
              </p>
            </div>
            <div>
              <p className="card-title mb-1.5">Linked incidents</p>
              {detail.data?.incidents.length ? (
                <ul className="space-y-1 text-[11.5px] text-slate-500">
                  {detail.data.incidents.slice(0, 3).map((incident) => (
                    <li key={incident.incident_id} className="flex items-center gap-2">
                      <Badge tone={incident.classification === "planned" ? "warn" : "bad"}>{incident.classification}</Badge>
                      <span className="font-mono text-[10.5px]">{clock(incident.start_utc)}</span>
                      <span className="truncate">{incident.site_id}</span>
                    </li>
                  ))}
                </ul>
              ) : <p className="text-[11.5px] text-slate-500">No R5 incident for this cell.</p>}
            </div>
          </div>
        </>
      )}
    </Card>
  );
}

function NetworkAtInterval({ index, onChange }: { index: number; onChange: (value: number) => void }) {
  const map = useAsync(() => api.networkMap(index), [index]);
  const current = map.data as NetworkMap | undefined;
  return (
    <Card
      title="Network at interval"
      icon={<Grid3X3 size={14} />}
      right={<Badge tone="cyan">{current?.ts ? clock(current.ts) : "—"}</Badge>}
      pad={false}
    >
      <div className="flex items-center gap-3 border-b border-line/60 px-4 py-3">
        <input type="range" min={0} max={575} value={index} onChange={(e) => onChange(Number(e.target.value))} className="w-full accent-cyan" />
        <span className="w-10 text-right font-mono text-[11px] text-slate-500">{index}</span>
      </div>
      {map.loading && <Loading />}
      {current && (
        <div className="space-y-3 p-3">
          <div className="flex flex-wrap gap-1.5">
            <Badge tone="good">available {current.counts.available}</Badge>
            <Badge tone="bad">down {current.counts.down}</Badge>
            <Badge tone="warn">decommissioned {current.counts.decommissioned}</Badge>
            <Badge>unknown {current.counts.unknown}</Badge>
          </div>
          <div className="max-h-[300px] space-y-2 overflow-auto pr-1">
            {current.clusters.map((cluster) => (
              <div key={cluster.cluster}>
                <p className="mb-1 text-[10.5px] font-semibold uppercase tracking-wider text-slate-500">{cluster.cluster} · {cluster.cells} cells</p>
                <div className="flex flex-wrap gap-1">
                  {cluster.sites.flatMap((site) => site.cells).map((cell) => (
                    <span key={cell.cell_id} title={`${cell.cell_id} · ${cell.status} · ${cell.status_explanation}`} className={`rounded border px-1.5 py-0.5 font-mono text-[10px] ${statusTone(cell.status_code)}`}>
                      {cell.cell_id}
                    </span>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </Card>
  );
}

export default function Network() {
  const [selected, setSelected] = useState<string | null>("MH6132-3");
  const [interval, setInterval] = useState(288);
  const timeline = useAsync(() => api.timeline("start_index=0").then((r) => r.items), []);
  const stats = useMemo(() => {
    const items = timeline.data ?? [];
    return {
      down: items.reduce((sum, point) => sum + point.down_cells, 0),
      missing: items.reduce((sum, point) => sum + point.missing_readings, 0),
    };
  }, [timeline.data]);

  return (
    <div className="space-y-4">
      <SectionHeader title="Network Topology" subtitle="Cell-level lifecycle, availability and traffic · missing is unknown, not down" right={<Badge tone="cyan"><Filter size={11} /> interactive</Badge>} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Stat label="Cells" value="480" hint="473 active · 7 decommissioned" />
        <Stat label="Down cell-intervals" value={num(stats.down)} hint="avail_sec == 0" tone="bad" />
        <Stat label="Missing cell-intervals" value={num(stats.missing)} hint="excluded from outage logic" tone="warn" />
        <Stat label="Interval span" value="2 days" hint="576 × 5-minute intervals" tone="cyan" />
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <CellExplorer onPick={setSelected} selected={selected} />
        {selected ? <CellDetail cellId={selected} onClose={() => setSelected(null)} /> : <Card title="Cell detail"><Empty>Select a cell from the explorer.</Empty></Card>}
      </div>
      <NetworkAtInterval index={interval} onChange={setInterval} />

      <NextStep
        title="Explored the network — now see what actually broke"
        body="Cell-level colors show status at one moment. The Incidents page merges those moments into the outages that mattered, and excuses the ones covered by planned maintenance."
        href="incidents"
        cta="See the incidents"
      />
    </div>
  );
}
