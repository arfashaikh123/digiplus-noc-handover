import * as React from "react";
import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import { cn } from "../../lib/utils";

const Provider = TooltipPrimitive.Provider;
const Root = TooltipPrimitive.Root;
const Trigger = TooltipPrimitive.Trigger;

const Content = React.forwardRef<
  React.ElementRef<typeof TooltipPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof TooltipPrimitive.Content>
>(({ className, sideOffset = 6, children, ...props }, ref) => (
  <TooltipPrimitive.Portal>
    <TooltipPrimitive.Content
      ref={ref}
      sideOffset={sideOffset}
      className={cn(
        "z-50 max-w-[260px] overflow-hidden rounded-lg border border-brand-purple/30 bg-panel px-2.5 py-1.5 text-[11px] leading-snug text-slate-700 shadow-glow",
        className,
      )}
      {...props}
    >
      {children}
      <TooltipPrimitive.Arrow className="fill-panel" />
    </TooltipPrimitive.Content>
  </TooltipPrimitive.Portal>
));
Content.displayName = TooltipPrimitive.Content.displayName;

export const Tooltip = Root;
export const TooltipTrigger = Trigger;
export const TooltipContent = Content;
export const TooltipProvider = Provider;
