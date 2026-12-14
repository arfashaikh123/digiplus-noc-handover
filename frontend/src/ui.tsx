import { useEffect, useRef, useState, type ReactNode } from "react";
import { animate, motion } from "framer-motion";
import { AlertTriangle, ArrowRight, Info } from "lucide-react";
import { Badge as UiBadge } from "./components/ui/badge";
import { Progress } from "./components/ui/progress";
import { Skeleton } from "./components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "./components/ui/tooltip";
import { cn } from "./lib/utils";

export const num = (value: number | null | undefined, digits = 0) =>
  value === null || value === undefined || Number.isNaN(value)
    ? "—"
    : value.toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export const gb = (value: number | null | undefined) => (value === null || value === undefined ? "—" : `${num(value, 2)} GB`);

export const pct = (value: number | null | undefined) => (value === null || value === undefined ? "—" : `${num(value, 1)}%`);

export const clock = (iso: string | null | undefined) => {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toISOString().slice(0, 16).replace("T", " ") + "Z";
};

export const shortTs = (iso: string) => iso.slice(11, 16);

export const fadeUp = {
  hidden: { opacity: 0, y: 10 },
  show: (i: number = 0) => ({
    opacity: 1,
    y: 0,
    transition: { duration: 0.35, delay: i * 0.05, ease: [0.22, 1, 0.36, 1] as const },
  }),
};

/** Animated counter that tweens whenever its value changes. */
export function AnimatedNumber({ value, digits = 0, suffix = "", prefix = "" }: {
  value: number | null | undefined;
  digits?: number;
  suffix?: string;
  prefix?: string;
}) {
  const [display, setDisplay] = useState(value ?? 0);
  const previous = useRef(value ?? 0);

  useEffect(() => {
    if (value === null || value === undefined || Number.isNaN(value)) return;
    const from = previous.current;
    previous.current = value;
    if (from === value) {
      setDisplay(value);
      return;
    }
    const controls = animate(from, value, {
      duration: 0.9,
      ease: [0.22, 1, 0.36, 1],
      onUpdate: (latest) => setDisplay(latest),
    });
    return () => controls.stop();
  }, [value]);

  if (value === null || value === undefined || Number.isNaN(value)) return <>—</>;
  return <>{prefix}{num(display, digits)}{suffix}</>;
}

export function DigiLogo({ className = "h-7" }: { className?: string }) {
  return (
    <img
      src={`${import.meta.env.BASE_URL}digiplus-logo.webp`}
      alt="DigiPlus"
      className={cn("w-auto object-contain", className)}
      draggable={false}
    />
  );
}

/** The DigiPlus "wheel of vivid colours" — a slowly rotating conic donut. */
export function BrandWheel({ className = "h-24 w-24", inner = "bg-panel" }: { className?: string; inner?: string }) {
  return (
    <div className={cn("brand-wheel animate-spin-slow relative shrink-0 rounded-full", className)} aria-hidden>
      <div className={cn("absolute inset-[27%] rounded-full", inner)} />
    </div>
  );
}

export function Card({ title, icon, right, children, className = "", pad = true }: {
  title?: string;
  icon?: ReactNode;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
  pad?: boolean;
}) {
  return (
    <motion.section
      variants={fadeUp}
      initial="hidden"
      animate="show"
      className={`card ${className}`}
    >
      {(title || right) && (
        <header className="flex items-center justify-between gap-3 border-b border-slate-900/[0.06] px-4 py-2.5">
          <div className="flex items-center gap-2">
            {icon && <span className="text-brand-sky/90">{icon}</span>}
            {title && <h2 className="card-title">{title}</h2>}
          </div>
          {right}
        </header>
      )}
      <div className={pad ? "p-4" : ""}>{children}</div>
    </motion.section>
  );
}

export function Stat({ label, value, hint, tone = "default", icon, numericValue, numericDigits = 0, numericSuffix = "", onClick }: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  tone?: "default" | "good" | "warn" | "bad" | "cyan";
  icon?: ReactNode;
  numericValue?: number | null;
  numericDigits?: number;
  numericSuffix?: string;
  onClick?: () => void;
}) {
  const tones: Record<string, string> = {
    default: "text-slate-900",
    good: "text-moss",
    warn: "text-amberx",
    bad: "text-danger",
    cyan: "text-brand-sky",
  };
  const accents: Record<string, string> = {
    default: "from-slate-400/70",
    good: "from-moss/70",
    warn: "from-amberx/70",
    bad: "from-danger/70",
    cyan: "from-brand-gradient",
  };
  return (
    <motion.div
      variants={fadeUp}
      initial="hidden"
      animate="show"
      whileHover={{ y: -2 }}
      transition={{ type: "spring", stiffness: 400, damping: 28 }}
      onClick={onClick}
      role={onClick ? "button" : undefined}
      tabIndex={onClick ? 0 : undefined}
      onKeyDown={onClick ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onClick(); } } : undefined}
      title={onClick ? "Open this section" : undefined}
      className={`card relative overflow-hidden px-4 py-3 ${onClick ? "cursor-pointer hover:border-brand-purple/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-purple/40" : ""}`}
    >
      <span className={cn("absolute inset-x-0 top-0 h-[3px] bg-gradient-to-r to-transparent", tone === "cyan" ? "from-brand-blue via-brand-purple to-brand-magenta" : accents[tone])} />
      <div className="flex items-center justify-between">
        <p className="card-title">{label}</p>
        {icon && <span className="text-slate-500">{icon}</span>}
      </div>
      <p className={`stat mt-2 ${tones[tone]}`}>
        {numericValue !== undefined ? <AnimatedNumber value={numericValue} digits={numericDigits} suffix={numericSuffix} /> : value}
      </p>
      {hint && <p className="mt-1 text-[11px] leading-snug text-slate-500">{hint}</p>}
    </motion.div>
  );
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "good" | "warn" | "bad" | "cyan" | "brand" }) {
  return <UiBadge variant={tone}>{children}</UiBadge>;
}

/** Radix-backed determinate meter (pipeline progress, confidence scores). */
export function Meter({ value, label, className }: { value: number; label?: string; className?: string }) {
  const clamped = Math.max(0, Math.min(100, value));
  return (
    <div className={className}>
      <Progress value={clamped} aria-label={label ?? "Progress"} />
    </div>
  );
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="flex flex-col gap-1 text-[11px] font-medium uppercase tracking-wider text-slate-500">
      {label}
      {children}
    </label>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-lg border border-dashed border-line px-4 py-8 text-center text-xs text-slate-500">{children}</div>;
}

export function Loading({ label = "Loading telemetry" }: { label?: string }) {
  return (
    <div className="space-y-3 px-1 py-4" aria-label={`${label}…`}>
      <Skeleton className="h-4 w-40" />
      <Skeleton className="h-24 w-full" />
      <Skeleton className="h-4 w-2/3" />
      <p className="pt-1 text-xs text-slate-500">{label}…</p>
    </div>
  );
}

export function ErrorBox({ error }: { error: string }) {
  return (
    <div className="flex items-start gap-2 rounded-xl border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-rose-700">
      <AlertTriangle size={14} className="mt-0.5 shrink-0 text-danger" />
      <span className="break-words">{error}</span>
    </div>
  );
}

export const chartAxis = {
  stroke: "#c7c3f0",
  tick: { fill: "#6b6390", fontSize: 10 },
};

export const tooltipStyle = {
  contentStyle: {
    background: "#f6f5ff",
    border: "1px solid rgba(124,58,237,0.35)",
    borderRadius: 10,
    fontSize: 12,
    color: "#334155",
    boxShadow: "0 14px 36px -16px rgba(109,40,217,0.45)",
  },
  labelStyle: { color: "#6b6390", fontSize: 11 },
};

/** Plain-English glossary term: dotted underline + hover explanation. */
export function Term({ children, explain }: { children: ReactNode; explain: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span className="cursor-help border-b border-dotted border-brand-purple/60 text-inherit">{children}</span>
      </TooltipTrigger>
      <TooltipContent>{explain}</TooltipContent>
    </Tooltip>
  );
}

/** "What next?" footer strip that walks a first-time user through the story. */
export function NextStep({ title, body, href, cta }: { title: string; body: string; href: string; cta: string }) {
  return (
    <motion.div
      variants={fadeUp}
      initial="hidden"
      animate="show"
      className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-brand-purple/25 bg-brand-soft px-5 py-4"
    >
      <div className="max-w-2xl">
        <p className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-[0.2em] text-brand-purple">
          <Info size={11} /> Next step
        </p>
        <p className="mt-1 font-display text-[15px] font-semibold text-slate-900">{title}</p>
        <p className="mt-0.5 text-[12px] leading-relaxed text-slate-600">{body}</p>
      </div>
      <a href={`#/${href}`} className="btn btn-primary shrink-0 px-4 py-2 text-[12.5px]">
        {cta} <ArrowRight size={13} />
      </a>
    </motion.div>
  );
}

export function SectionHeader({ title, subtitle, right }: { title: string; subtitle: string; right?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="font-display text-[22px] font-semibold tracking-tight text-slate-900">{title}</h1>
        <p className="mt-0.5 max-w-2xl text-xs leading-relaxed text-slate-500">{subtitle}</p>
      </div>
      {right}
    </div>
  );
}
