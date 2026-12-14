import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "../../lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider",
  {
    variants: {
      variant: {
        neutral: "border-line bg-slate-900/[0.05] text-slate-600",
        good: "border-moss/40 bg-moss/10 text-moss",
        warn: "border-amberx/40 bg-amberx/10 text-amberx",
        bad: "border-danger/40 bg-danger/10 text-danger",
        cyan: "border-brand-sky/40 bg-brand-sky/10 text-brand-sky",
        brand: "border-brand-purple/50 bg-brand-purple/15 text-violet-300",
      },
    },
    defaultVariants: { variant: "neutral" },
  },
);

export interface BadgeProps extends React.HTMLAttributes<HTMLSpanElement>, VariantProps<typeof badgeVariants> {}

function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant }), className)} {...props} />;
}

export { Badge, badgeVariants };
