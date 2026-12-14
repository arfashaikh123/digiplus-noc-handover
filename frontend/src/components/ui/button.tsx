import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "../../lib/utils";

const buttonVariants = cva(
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg text-xs font-semibold transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-purple/50 disabled:pointer-events-none disabled:opacity-40",
  {
    variants: {
      variant: {
        default: "border border-line bg-panel2 text-slate-700 hover:border-brand-purple/60 hover:text-slate-900",
        primary: "border border-transparent bg-brand-gradient text-white shadow-glow hover:brightness-110",
        ghost: "text-slate-500 hover:bg-slate-900/[0.05] hover:text-slate-900",
        outline: "border border-line bg-transparent text-slate-600 hover:bg-slate-900/[0.04] hover:text-slate-900",
      },
      size: {
        default: "px-3 py-1.5",
        sm: "px-2 py-1 text-[11px]",
        lg: "px-4 py-2 text-[13px]",
      },
    },
    defaultVariants: { variant: "default", size: "default" },
  },
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    return <Comp ref={ref} className={cn(buttonVariants({ variant, size, className }))} {...props} />;
  },
);
Button.displayName = "Button";

export { buttonVariants };
