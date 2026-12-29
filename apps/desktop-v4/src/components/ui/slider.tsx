import * as React from "react";
import * as SliderPrimitive from "@radix-ui/react-slider";
import { cn } from "@/lib/utils";

export interface SliderProps {
  value: number;
  min: number;
  max: number;
  step?: number;
  disabled?: boolean;
  onValueChange: (value: number) => void;
  ariaLabel?: string;
  className?: string;
}

/**
 * Precision Radix UI Slider with luminous Liquid Glass thumb & crisp 5px track.
 */
export function Slider({
  value,
  min,
  max,
  step = 1,
  disabled,
  onValueChange,
  ariaLabel,
  className,
}: SliderProps) {
  return (
    <SliderPrimitive.Root
      value={[value]}
      min={min}
      max={max}
      step={step}
      disabled={disabled}
      aria-label={ariaLabel}
      onValueChange={(vals) => {
        if (vals.length > 0 && Number.isFinite(vals[0])) {
          onValueChange(vals[0]);
        }
      }}
      className={cn(
        "relative flex h-5 w-full touch-none select-none items-center cursor-pointer data-[disabled]:opacity-50 data-[disabled]:cursor-not-allowed",
        className
      )}
    >
      <SliderPrimitive.Track className="relative h-[5px] w-full grow overflow-hidden rounded-full bg-subtle ring-1 ring-inset ring-line">
        <SliderPrimitive.Range className="absolute h-full rounded-full bg-accent shadow-[0_0_8px_var(--accent-glow)] transition-[background-color]" />
      </SliderPrimitive.Track>
      <SliderPrimitive.Thumb
        className={cn(
          "block size-4 rounded-full border-[2px] border-accent bg-surface-solid shadow-[0_2px_6px_rgba(12,19,34,0.28),inset_0_1px_0_rgba(255,255,255,0.9)]",
          "transition-transform duration-120 hover:scale-112 active:scale-95",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/45 focus-visible:ring-offset-1 focus-visible:ring-offset-surface"
        )}
      />
    </SliderPrimitive.Root>
  );
}
