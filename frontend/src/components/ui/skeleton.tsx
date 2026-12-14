import { cn } from "../../lib/utils";

function Skeleton({ className, ...props }: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "animate-pulse rounded-lg bg-gradient-to-r from-slate-900/[0.04] via-slate-900/[0.09] to-slate-900/[0.04]",
        className,
      )}
      {...props}
    />
  );
}

export { Skeleton };
