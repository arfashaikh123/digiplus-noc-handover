import { useEffect, useState, type ComponentType } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  Activity,
  BellRing,
  ClipboardCheck,
  Gauge,
  MoonStar,
  ShieldQuestion,
  Sparkles,
  Wifi,
  Workflow,
  type LucideIcon,
} from "lucide-react";
import { api } from "./api";
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "./components/ui/tooltip";
import { BrandWheel, DigiLogo, Meter } from "./ui";
import Handover from "./views/Handover";
import Explanation from "./views/Explanation";
import Incidents from "./views/Incidents";
import Network from "./views/Network";
import Overview from "./views/Overview";
import Pipeline from "./views/Pipeline";
import Quality from "./views/Quality";
import Sleeping from "./views/Sleeping";

type NavItem = {
  key: "overview" | "network" | "incidents" | "sleeping" | "quality" | "handover" | "pipeline" | "guide";
  label: string;
  icon: LucideIcon;
  element: ComponentType;
  hint: string;
};

const GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: "Operate",
    items: [
      { key: "overview", label: "Overview", icon: Activity, element: Overview, hint: "What happened last night" },
      { key: "incidents", label: "Incidents", icon: BellRing, element: Incidents, hint: "Problems to look at" },
      { key: "sleeping", label: "Sleeping Cells", icon: MoonStar, element: Sleeping, hint: "Quiet cells to check" },
      { key: "network", label: "Network", icon: Wifi, element: Network, hint: "Every cell, on a map" },
    ],
  },
  {
    label: "Assure",
    items: [
      { key: "quality", label: "Data Quality", icon: ShieldQuestion, element: Quality, hint: "Can we trust the numbers?" },
      { key: "handover", label: "Handover", icon: ClipboardCheck, element: Handover, hint: "Answers A1–A7 to copy" },
      { key: "guide", label: "How It Works", icon: Workflow, element: Explanation, hint: "Explain it like I'm new" },
    ],
  },
  {
    label: "Run",
    items: [
      { key: "pipeline", label: "Pipeline", icon: Gauge, element: Pipeline, hint: "Ingest & benchmarks" },
    ],
  },
] ;

const ALL: NavItem[] = GROUPS.flatMap((group) => group.items);
type Key = NavItem["key"];

function currentKey(): Key {
  const hash = window.location.hash.replace(/^#\/?/, "");
  return (ALL.find((item) => item.key === hash)?.key ?? "overview") as Key;
}

function useNow() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const id = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(id);
  }, []);
  return now;
}

const manilaClock = new Intl.DateTimeFormat("en-GB", {
  timeZone: "Asia/Manila",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});
const utcClock = new Intl.DateTimeFormat("en-GB", {
  timeZone: "UTC",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

export default function App() {
  const [page, setPage] = useState<Key>(currentKey);
  const [status, setStatus] = useState<{ state: string; progress: number; message: string } | null>(null);
  const [loaded, setLoaded] = useState<boolean | null>(null);
  const now = useNow();

  useEffect(() => {
    const onHash = () => setPage(currentKey());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    let active = true;
    api
      .pipelineStatus()
      .then((data) => {
        if (!active) return;
        setStatus(data.pipeline);
        setLoaded(data.data_loaded);
      })
      .catch(() => active && setLoaded(false));
    if (status?.state === "running") {
      const id = window.setInterval(() => {
        api.pipelineStatus().then((data) => active && (setStatus(data.pipeline), setLoaded(data.data_loaded))).catch(() => undefined);
      }, 2500);
      return () => {
        active = false;
        window.clearInterval(id);
      };
    }
    return () => {
      active = false;
    };
  }, [page, status?.state]);

  const go = (key: Key) => {
    window.location.hash = `/${key}`;
    setPage(key);
  };

  const current = ALL.find((item) => item.key === page);
  const View = current?.element ?? Overview;
  const running = status?.state === "running";

  return (
    <TooltipProvider delayDuration={150}>
      <div className="flex min-h-screen">
        <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-slate-900/[0.06] bg-panel/70 px-3 py-4 backdrop-blur lg:flex">
          <div className="mb-1 flex items-center gap-3 px-1.5">
            <span className="inline-flex rounded-xl bg-brand-gradient px-2.5 py-1.5 shadow-glow">
              <DigiLogo className="h-7" />
            </span>
          </div>
          <p className="mb-5 px-1.5 text-[10px] font-medium uppercase tracking-[0.22em] text-slate-500">
            NOC · Night Shift Handover
          </p>

          <nav className="space-y-4 overflow-y-auto pr-1">
            {GROUPS.map((group) => (
              <div key={group.label}>
                <p className="mb-1.5 px-2.5 text-[9.5px] font-semibold uppercase tracking-[0.24em] text-slate-600">{group.label}</p>
                <div className="space-y-1">
                  {group.items.map((item) => {
                    const Icon = item.icon;
                    const selected = item.key === page;
                    return (
                      <button
                        key={item.key}
                        onClick={() => go(item.key)}
                        className={`group relative flex w-full items-center gap-2.5 rounded-xl px-2.5 py-2 text-left text-[12.5px] transition ${
                          selected ? "text-white" : "text-slate-500 hover:bg-slate-900/[0.04] hover:text-slate-800"
                        }`}
                      >
                        {selected && (
                          <motion.span
                            layoutId="nav-pill"
                            className="absolute inset-0 rounded-xl bg-brand-gradient opacity-95 shadow-glow"
                            transition={{ type: "spring", stiffness: 500, damping: 42 }}
                          />
                        )}
                        <span className="relative z-10 flex items-center gap-2.5">
                          <Icon size={15} className={selected ? "text-white" : "text-slate-500 group-hover:text-brand-sky"} />
                          <span>
                            <span className="block font-medium leading-tight">{item.label}</span>
                            <span className={`block text-[10px] leading-tight ${selected ? "text-white/75" : "text-slate-600"}`}>{item.hint}</span>
                          </span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </nav>

          <div className="mt-auto space-y-2.5 rounded-2xl border border-slate-900/[0.07] bg-white/60 p-3 text-[10.5px]">
            <div className="flex items-center justify-between">
              <span className="text-slate-500">Handover ref</span>
              <span className="font-mono font-semibold text-brand-sky">NOC-5900</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-500">Feed window</span>
              <span className="font-mono text-slate-600">07–08 Dec · UTC</span>
            </div>
            <div>
              <div className="mb-1 flex items-center justify-between">
                <span className="text-slate-500">Pipeline</span>
                <span className={status?.state === "failed" ? "text-danger" : running ? "text-amberx" : "text-moss"}>
                  {status?.state ?? "unknown"}
                </span>
              </div>
              {running && <Meter value={status?.progress ?? 0} label="Pipeline progress" />}
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-500">Processed state</span>
              <span className={loaded === false ? "text-danger" : "text-slate-600"}>
                {loaded === null ? "checking" : loaded ? "loaded" : "empty"}
              </span>
            </div>
            <div className="flex items-center gap-2 border-t border-slate-900/[0.06] pt-2 text-slate-500">
              <Sparkles size={11} className="text-brand-magenta" />
              <span className="italic">Multiply the fun, minus the downtime.</span>
            </div>
          </div>
        </aside>

        <div className="min-w-0 flex-1">
          <header className="sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-slate-900/[0.06] bg-white/80 px-4 py-2.5 backdrop-blur-md">
            <div className="flex items-center gap-3 lg:hidden">
              <span className="inline-flex rounded-lg bg-brand-gradient px-2 py-1 shadow-glow">
                <DigiLogo className="h-5" />
              </span>
            </div>
            <div className="hidden items-center gap-2 text-[11px] text-slate-500 lg:flex">
              <BrandWheel className="h-4 w-4" inner="bg-ink" />
              <span className="font-medium text-slate-500">DigiPlus Operations</span>
              <span className="text-slate-700">/</span>
              <span className="text-slate-600">{current?.label}</span>
            </div>
            <div className="flex items-center gap-2">
              <Tooltip>
                <TooltipTrigger asChild>
                  <span className="hidden rounded-full border border-line bg-slate-900/[0.04] px-2.5 py-1 font-mono text-[10px] tabular-nums text-slate-600 md:inline-flex">
                    MNL {manilaClock.format(now)}
                  </span>
                </TooltipTrigger>
                <TooltipContent>Bonifacio Global City (Asia/Manila) — DigiPlus HQ timezone</TooltipContent>
              </Tooltip>
              <span className="hidden rounded-full border border-line bg-slate-900/[0.04] px-2.5 py-1 font-mono text-[10px] tabular-nums text-slate-500 sm:inline">
                UTC {utcClock.format(now)}
              </span>
              <span className="hidden rounded-full border border-line px-2 py-1 font-mono text-[10px] text-slate-500 sm:inline">NOC-5900</span>
              <Tooltip>
                <TooltipTrigger asChild>
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider ${
                      loaded ? "border-moss/40 bg-moss/10 text-moss" : "border-amberx/40 bg-amberx/10 text-amberx"
                    }`}
                  >
                    <span className="h-1.5 w-1.5 animate-pulse-dot rounded-full bg-current" />
                    {loaded ? "live" : "no data"}
                  </span>
                </TooltipTrigger>
                <TooltipContent>{loaded ? "Serving the last processed network state" : "No processed state loaded — run the pipeline"}</TooltipContent>
              </Tooltip>
            </div>
          </header>

          <nav className="flex gap-1 overflow-x-auto border-b border-slate-900/[0.06] px-3 py-2 lg:hidden">
            {ALL.map((item) => (
              <button
                key={item.key}
                onClick={() => go(item.key)}
                className={`whitespace-nowrap rounded-full px-2.5 py-1 text-[11px] font-medium transition ${
                  item.key === page ? "bg-brand-gradient text-white shadow-glow" : "text-slate-500 hover:text-slate-900"
                }`}
              >
                {item.label}
              </button>
            ))}
          </nav>

          <main className="p-4">
            <AnimatePresence mode="wait">
              <motion.div
                key={page}
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -6 }}
                transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }}
              >
                <View />
              </motion.div>
            </AnimatePresence>
          </main>

          <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-900/[0.06] px-4 py-3 text-[10px] text-slate-600">
            <span>DigiPlus Interactive Corp. · IT Night Shift Handover · rules R1–R7 applied exactly as specified</span>
            <span>PRB normalised server-side · missing readings are unknown, never outages</span>
          </footer>
        </div>
      </div>
    </TooltipProvider>
  );
}
