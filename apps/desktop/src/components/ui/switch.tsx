import * as React from "react";
import * as SwitchPrimitive from "@radix-ui/react-switch";
import { cn } from "@/lib/utils";

export const Switch = React.forwardRef<
  React.ComponentRef<typeof SwitchPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof SwitchPrimitive.Root>
>(({ className, ...props }, ref) => (
  <SwitchPrimitive.Root
    ref={ref}
    className={cn(
      "peer inline-flex h-5.5 w-9.5 shrink-0 cursor-pointer items-center rounded-full border border-line bg-hover p-0.5 shadow-[inset_0_1px_2px_rgba(12,19,34,0.12)] transition-[background-color,border-color,box-shadow] duration-180 outline-none focus-visible:ring-2 focus-visible:ring-accent/40 data-[state=checked]:border-accent/40 data-[state=checked]:bg-accent data-[state=checked]:shadow-[inset_0_1px_0_rgba(255,255,255,0.28),0_0_10px_-2px_var(--accent-glow)] disabled:cursor-not-allowed disabled:opacity-45",
      className
    )}
    {...props}
  >
    <SwitchPrimitive.Thumb className="pointer-events-none block size-4 rounded-full bg-white shadow-[0_1px_3px_rgba(0,0,0,0.28),inset_0_1px_0_rgba(255,255,255,0.9)] transition-transform duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] data-[state=checked]:translate-x-4 data-[state=unchecked]:translate-x-0" />
  </SwitchPrimitive.Root>
));
Switch.displayName = "Switch";
