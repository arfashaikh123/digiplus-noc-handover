import { Activity, ArrowDownRight, ArrowRight, ArrowUpRight, BellRing, ClipboardCheck, Eye, Gamepad2, LayoutGrid, MoonStar, RadioTower, Search, Sparkles, Trophy, Wifi } from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api";
import { useAsync } from "../hooks";
import { Badge, BrandWheel, Card, Empty, ErrorBox, Loading, NextStep, SectionHeader, Stat, Term, chartAxis, clock, gb, num, pct, shortTs, tooltipStyle } from "../ui";

const JOURNEY = [
  { step: 1, icon: Eye, label: "See what happened", body: "The night in six numbers.", href: "overview" },
  { step: 2, icon: Search, label: "Find the problems", body: "Incidents that need attention.", href: "incidents" },
  { step: 3, icon: MoonStar, label: "Spot quiet cells", body: "Awake, but carrying nothing.", href: "sleeping" },
  { step: 4, icon: ClipboardCheck, label: "Hand it over", body: "Copy-ready answers A1–A7.", href: "handover" },
];

const goTo = (key: string) => { window.location.hash = `/${key}`; };

const PLATFORMS = [
  { name: "BingoPlus", icon: LayoutGrid, tone: "text-brand-sky" },
  { name: "ArenaPlus", icon: Trophy, tone: "text-amberx" },
  { name: "PeryaGame", icon: Sparkles, tone: "text-brand-magenta" },
  { name: "GameZone", icon: Gamepad2, tone: "text-violet-300" },
];

export default function Overview() {
  const summary = useAsync(() => api.summary(), []);
  const timeline = useAsync(() => api.timeline("day=2").then((r) => r.items), []);
  const prb = useAsync(() => api.prb("group_by=interval&day=2&limit=3").then((r) => r.series), []);
  const vendors = useAsync(() => api.vendors().then((r) => r.items), []);
  const topCells = useAsync(() => api.cells("sort=traffic_gb&order=desc&limit=8"), []);
  const incidents = useAsync(() => api.incidents("limit=6"), []);

  if (summary.error) return <ErrorBox error={summary.error} />;
  if (!summary.data) return <Loading />;

  const data = summary.data;
  const cards = data.cards;
  const trafficSeries = (timeline.data ?? []).map((point) => ({ ...point, label: shortTs(point.ts) }));
  const prbSeries = (prb.data ?? []).map((point) => ({ label: shortTs(point.name), prb: point.mean_prb }));
  const pie = [
    { name: "Unplanned", value: data.incidents.unplanned, fill: "#f87171" },
    { name: "Planned", value: data.incidents.planned, fill: "#fbbf24" },
  ];
  const pipeline = data.pipeline;

  return (
    <div className="space-y-4">
      <SectionHeader
        title="Night Shift Overview"
        subtitle={`${clock("2026-12-08T06:00:00Z").slice(0, 10)} · 48-hour feed · generated ${clock(data.generated_at)}`}
        right={
          <div className="flex items-center gap-2">
            <Badge tone="good">pipeline {pipeline.status}</Badge>
            <Badge tone="cyan">{num(pipeline.workers)} workers</Badge>
            <Badge>{num(pipeline.rows_per_second, 0)} rows/s</Badge>
          </div>
        }
      />

      <nav aria-label="Start here" className="grid grid-cols-2 gap-2 xl:grid-cols-4">
        {JOURNEY.map((item, i) => {
          const Icon = item.icon;
          const active = i === 0;
          return (
            <a
              key={item.step}
              href={`#/${item.href}`}
              className={`group relative flex items-center gap-3 rounded-2xl border px-4 py-3 transition ${
                active
                  ? "border-brand-purple/40 bg-brand-gradient text-white shadow-glow"
                  : "border-line/80 bg-panel hover:border-brand-purple/50 hover:shadow-card"
              }`}
            >
              <span className={`grid h-9 w-9 shrink-0 place-items-center rounded-full ${active ? "bg-white/20 text-white" : "bg-brand-gradient text-white shadow-glow"}`}>
                <Icon size={16} />
              </span>
              <span className="min-w-0">
                <span className={`block text-[10px] font-semibold uppercase tracking-[0.18em] ${active ? "text-white/80" : "text-slate-500"}`}>
                  Start here · {item.step} of 4
                </span>
                <span className={`block truncate text-[13px] font-semibold ${active ? "text-white" : "text-slate-900"}`}>{item.label}</span>
                <span className={`block truncate text-[11px] ${active ? "text-white/85" : "text-slate-500"}`}>{item.body}</span>
              </span>
              {i < JOURNEY.length - 1 && (
                <ArrowRight size={15} className="absolute -right-2.5 top-1/2 z-10 hidden -translate-y-1/2 text-brand-purple xl:block" />
              )}
            </a>
          );
        })}
      </nav>

      <div className="relative overflow-hidden rounded-2xl border border-brand-purple/25 bg-brand-soft px-5 py-4 shadow-glow">
        <BrandWheel className="pointer-events-none absolute -bottom-20 right-6 h-44 w-44 opacity-25" inner="bg-[#e6e3ff]" />
        <div className="relative flex flex-wrap items-center justify-between gap-4">
          <div className="max-w-xl">
            <p className="text-[10px] font-semibold uppercase tracking-[0.24em] text-brand-sky">DigiPlus digital entertainment</p>
            <h2 className="mt-1 font-display text-lg font-semibold text-slate-900">
              Keeping <span className="brand-text">BingoPlus, ArenaPlus &amp; friends</span> live, all night.
            </h2>
            <p className="mt-1 text-[11.5px] leading-relaxed text-slate-500">
              This 48-hour <Term explain="Radio Access Network — the cell towers (and the sensors reporting on them) that carry DigiPlus traffic.">RAN</Term> feed is
              the network underneath DigiPlus&apos;s platforms. Every incident below is traffic or downtime players would actually feel.
            </p>
            <p className="mt-2 rounded-xl border border-white/50 bg-white/60 px-3 py-2 text-[12px] leading-relaxed text-slate-700">
              <strong className="text-slate-900">Last night in one breath:</strong> the network carried{" "}
              <strong className="text-slate-900">{gb(cards.total_traffic_gb)}</strong> across {num(cards.sites)} sites.{" "}
              <strong className="text-slate-900">{num(data.incidents.unplanned)} incidents</strong> need attention (
              {num(data.incidents.planned)} were planned maintenance), and{" "}
              <strong className="text-slate-900">{num(cards.sleeping_suspects)} cells</strong> looked awake but carried almost no
              traffic. We cleaned {num(cards.duplicates_removed)} duplicate readings; {num(cards.missing_readings)} readings were
              missing — and missing never counts as “down”.
              <a href="#/incidents" className="ml-1 inline-flex items-center gap-0.5 font-semibold text-brand-purple hover:underline">
                See the problems <ArrowRight size={12} />
              </a>
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {PLATFORMS.map((platform) => {
              const Icon = platform.icon;
              return (
                <span key={platform.name} className="inline-flex items-center gap-1.5 rounded-full border border-line bg-white/60 px-2.5 py-1 text-[11px] font-medium text-slate-700">
                  <Icon size={12} className={platform.tone} />
                  {platform.name}
                </span>
              );
            })}
          </div>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
        <Stat label="Total traffic" value={gb(cards.total_traffic_gb)} numericValue={cards.total_traffic_gb} numericDigits={2} numericSuffix=" GB" hint={`R3 counter diff · ${num(data.traffic.counter_resets)} resets`} tone="cyan" icon={<ArrowDownRight size={14} />} onClick={() => goTo("network")} />
        <Stat label="Clean readings" value={num(cards.clean_readings)} numericValue={cards.clean_readings} hint={`${num(cards.duplicates_removed)} duplicates removed`} icon={<RadioTower size={14} />} onClick={() => goTo("quality")} />
        <Stat label="Unplanned incidents" value={num(cards.unplanned_incidents)} numericValue={cards.unplanned_incidents} hint={`${num(cards.planned_incidents)} planned (R6)`} tone="bad" icon={<BellRing size={14} />} onClick={() => goTo("incidents")} />
        <Stat label="Mean PRB" value={pct(cards.mean_prb)} numericValue={cards.mean_prb} numericDigits={1} numericSuffix="%" hint={`${num(data.prb.valid_readings)} valid readings`} tone="warn" icon={<Activity size={14} />} onClick={() => goTo("quality")} />
        <Stat label="Sleeping suspects" value={num(cards.sleeping_suspects)} numericValue={cards.sleeping_suspects} hint={`${num(data.sleeping.investigation)} more under investigation`} tone="good" icon={<MoonStar size={14} />} onClick={() => goTo("sleeping")} />
        <Stat label="Active cells" value={num(cards.active_cells)} numericValue={cards.active_cells} hint={`${num(cards.decommissioned_cells)} decommissioned · ${num(cards.sites)} sites`} icon={<Wifi size={14} />} onClick={() => goTo("network")} />
      </div>
      <p className="-mt-1 text-[10.5px] text-slate-500">Tip: tap any number above to jump straight to its detail page.</p>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2" title="Day 2 traffic profile · 5-minute intervals" icon={<Activity size={14} />} right={<Badge tone="cyan">{gb(data.traffic.day2_gb)}</Badge>}>
          <div className="h-64">
            {timeline.loading ? <Loading /> : (
              <ResponsiveContainer>
                <AreaChart data={trafficSeries} margin={{ top: 6, right: 8, left: -14, bottom: 0 }}>
                  <defs>
                    <linearGradient id="trafficFill" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#7c3aed" stopOpacity={0.55} />
                      <stop offset="100%" stopColor="#2f3bff" stopOpacity={0.03} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid stroke="#ddd8f8" strokeDasharray="3 4" vertical={false} />
                  <XAxis dataKey="label" {...chartAxis} interval={23} tickLine={false} axisLine={false} />
                  <YAxis {...chartAxis} tickLine={false} axisLine={false} width={54} />
                  <Tooltip {...tooltipStyle} formatter={(value: number) => [`${num(value, 2)} GB`, "Traffic"]} />
                  <Area type="monotone" dataKey="traffic_gb" stroke="#a78bfa" strokeWidth={1.8} fill="url(#trafficFill)" />
                </AreaChart>
              </ResponsiveContainer>
            )}
          </div>
        </Card>

        <Card title="Incident mix" icon={<BellRing size={14} />} right={<Badge>{num(data.incidents.total)} total</Badge>}>
          <div className="relative h-48">
            <ResponsiveContainer>
              <PieChart>
                <Pie data={pie} dataKey="value" nameKey="name" innerRadius={55} outerRadius={78} paddingAngle={3} stroke="none">
                  {pie.map((entry) => <Cell key={entry.name} fill={entry.fill} />)}
                </Pie>
                <Tooltip {...tooltipStyle} />
              </PieChart>
            </ResponsiveContainer>
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
              <span className="font-mono text-2xl font-semibold text-slate-900">{num(data.incidents.total)}</span>
              <span className="text-[10px] uppercase tracking-widest text-slate-500">site incidents</span>
            </div>
          </div>
          <div className="mt-2 space-y-1.5 text-[11.5px]">
            <div className="flex items-center justify-between"><span className="text-slate-500">Unplanned</span><span className="font-mono text-danger">{num(data.incidents.unplanned)}</span></div>
            <div className="flex items-center justify-between"><span className="text-slate-500">Planned</span><span className="font-mono text-amberx">{num(data.incidents.planned)}</span></div>
            <div className="flex items-center justify-between"><span className="text-slate-500">Missing readings</span><span className="font-mono text-slate-600">{num(data.cards.missing_readings)}</span></div>
          </div>
        </Card>
      </div>

      <div className="grid gap-4 xl:grid-cols-3">
        <Card title="PRB utilisation · Day 2" icon={<Activity size={14} />} right={<Badge tone="warn">mean {pct(data.prb.mean)}</Badge>}>
          <div className="h-52">
            {prb.loading ? <Loading /> : (
              <ResponsiveContainer>
                <LineChart data={prbSeries} margin={{ top: 6, right: 8, left: -18, bottom: 0 }}>
                  <CartesianGrid stroke="#ddd8f8" strokeDasharray="3 4" vertical={false} />
                  <XAxis dataKey="label" {...chartAxis} interval={47} tickLine={false} axisLine={false} />
                  <YAxis domain={[0, 100]} {...chartAxis} tickLine={false} axisLine={false} width={44} />
                  <Tooltip {...tooltipStyle} formatter={(value: number) => [`${num(value, 2)}%`, "PRB"]} />
                  <Line type="monotone" dataKey="prb" stroke="#e879f9" strokeWidth={1.6} dot={false} />
                </LineChart>
              </ResponsiveContainer>
            )}
          </div>
        </Card>

        <Card title="Traffic by vendor" icon={<RadioTower size={14} />}>
          <div className="h-52">
            {vendors.loading ? <Loading /> : (
              <ResponsiveContainer>
                <BarChart data={vendors.data ?? []} margin={{ top: 6, right: 8, left: -18, bottom: 0 }}>
                  <CartesianGrid stroke="#ddd8f8" strokeDasharray="3 4" vertical={false} />
                  <XAxis dataKey="name" {...chartAxis} tickLine={false} axisLine={false} />
                  <YAxis {...chartAxis} tickLine={false} axisLine={false} width={56} />
                  <Tooltip {...tooltipStyle} formatter={(value: number) => [`${num(value, 2)} GB`, "Traffic"]} />
                  <Bar dataKey="traffic_gb" fill="#7c3aed" radius={[4, 4, 0, 0]} maxBarSize={44} />
                </BarChart>
              </ResponsiveContainer>
            )}
          </div>
        </Card>

        <Card title="Busiest cells" icon={<ArrowUpRight size={14} />} pad={false}>
          <div className="max-h-52 overflow-auto">
            <table className="w-full">
              <thead><tr><th className="th">Cell</th><th className="th">Site</th><th className="th text-right">Traffic</th><th className="th text-right">PRB</th></tr></thead>
              <tbody>
                {(topCells.data?.items ?? []).map((cell) => (
                  <tr key={cell.cell_id} className="hover:bg-panel2/60">
                    <td className="td font-mono text-cyan">{cell.cell_id}</td>
                    <td className="td">{cell.site_id}</td>
                    <td className="td text-right font-mono">{num(cell.traffic_gb, 1)}</td>
                    <td className="td text-right font-mono">{cell.mean_prb === null ? "—" : num(cell.mean_prb, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      <Card title="Latest incidents" icon={<BellRing size={14} />} pad={false} right={<span className="text-[11px] text-slate-500">half-open [start, end)</span>}>
        {incidents.data?.items.length ? (
          <div className="overflow-auto">
            <table className="w-full">
              <thead><tr><th className="th">ID</th><th className="th">Site</th><th className="th">Window (UTC)</th><th className="th text-right">Duration</th><th className="th">Class</th><th className="th">Reason</th></tr></thead>
              <tbody>
                {incidents.data.items.map((incident) => (
                  <tr key={incident.incident_id} className="hover:bg-panel2/60">
                    <td className="td font-mono text-cyan">{incident.incident_id}</td>
                    <td className="td">{incident.site_id}</td>
                    <td className="td font-mono text-[11px]">{clock(incident.start_utc)} → {clock(incident.end_utc)}</td>
                    <td className="td text-right font-mono">{num(incident.duration_minutes)}m</td>
                    <td className="td">{incident.classification === "planned" ? <Badge tone="warn">planned</Badge> : <Badge tone="bad">unplanned</Badge>}</td>
                    <td className="td max-w-[380px] truncate text-slate-500" title={incident.explanation}>{incident.maintenance_ticket ?? incident.explanation}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <div className="p-4"><Empty>No incidents loaded.</Empty></div>}
      </Card>

      <NextStep
        title="Overview done — dig into the problems"
        body="You have the night in six numbers. Next, look at the incidents that need attention — and which of them were just planned maintenance."
        href="incidents"
        cta="See the problems"
      />
    </div>
  );
}
