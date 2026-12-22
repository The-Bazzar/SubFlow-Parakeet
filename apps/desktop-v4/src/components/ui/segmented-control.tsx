import * as React from "react";
import { cn } from "@/lib/utils";

export interface SegmentedItem {
  key: string;
  label: string;
  badge?: number | string;
}

interface SegmentedControlProps {
  id: string;
  items: SegmentedItem[];
  value: string;
  onChange: (key: string) => void;
  size?: "sm" | "md";
  className?: string;
}

/**
 * Rock-solid SegmentedControl using strictly local offsetLeft/offsetWidth geometry inside a
 * `relative overflow-hidden` track. Completely immune to Chromium zoom, PanelResizeHandle drags,
 * CSS `display: none` tab keep-alive, and viewport scrolling (unlike framer-motion `layoutId`).
 */
export function SegmentedControl({ items, value, onChange, size = "md", className }: SegmentedControlProps) {
  const trackRef = React.useRef<HTMLDivElement | null>(null);
  const btnRefs = React.useRef<Record<string, HTMLButtonElement | null>>({});
  const [indicator, setIndicator] = React.useState<{
    left: number;
    width: number;
    ready: boolean;
    animate: boolean;
  }>({
    left: 0,
    width: 0,
    ready: false,
    animate: false,
  });

  const measure = React.useCallback(() => {
    const btn = btnRefs.current[value];
    if (!btn) return;
    const left = btn.offsetLeft;
    const width = btn.offsetWidth;
    if (width <= 0) return;
    setIndicator((prev) => {
      if (prev.ready && prev.left === left && prev.width === width) return prev;
      return { left, width, ready: true, animate: prev.ready };
    });
  }, [value]);

  React.useLayoutEffect(() => {
    measure();
    const raf = requestAnimationFrame(measure);
    return () => cancelAnimationFrame(raf);
  }, [measure, items]);

  React.useEffect(() => {
    const track = trackRef.current;
    if (!track) return;
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(measure);
      ro.observe(track);
      const activeBtn = btnRefs.current[value];
      if (activeBtn) ro.observe(activeBtn);
    }
    let cancelled = false;
    const fontsReady = typeof document !== "undefined" ? (document as Document & { fonts?: { ready: Promise<unknown> } }).fonts?.ready : undefined;
    if (fontsReady) {
      void fontsReady.then(() => {
        if (!cancelled) measure();
      });
    }
    return () => {
      cancelled = true;
      ro?.disconnect();
    };
  }, [measure, value]);

  return (
    <div
      ref={trackRef}
      role="tablist"
      className={cn(
        "relative inline-flex items-center overflow-hidden rounded-lg bg-subtle p-0.5 border border-line select-none",
        className
      )}
    >
      {indicator.ready ? (
        <span
          aria-hidden="true"
          data-segmented-indicator="true"
          style={{
            transform: `translate3d(${indicator.left}px, 0, 0)`,
            width: `${indicator.width}px`,
            transition: indicator.animate
              ? "transform 190ms cubic-bezier(0.2, 0, 0, 1), width 190ms cubic-bezier(0.2, 0, 0, 1)"
              : "none",
          }}
          className="pointer-events-none absolute top-0.5 bottom-0.5 left-0 rounded-md bg-surface shadow-[0_1px_2px_rgba(15,23,42,0.08),0_0_0_1px_var(--line)]"
        />
      ) : null}

      {items.map((item) => {
        const active = item.key === value;
        return (
          <button
            key={item.key}
            ref={(el) => {
              btnRefs.current[item.key] = el;
            }}
            type="button"
            role="tab"
            aria-selected={active}
            onClick={() => onChange(item.key)}
            className={cn(
              "relative z-10 inline-flex items-center gap-1.5 rounded-md font-medium transition-colors duration-120 cursor-pointer whitespace-nowrap",
              size === "sm" ? "h-7 px-2.5 text-xs" : "h-8 px-3 text-[13px]",
              active ? "text-ink" : "text-ink-muted hover:text-ink",
              !indicator.ready && active ? "bg-surface shadow-[0_1px_2px_rgba(15,23,42,0.08),0_0_0_1px_var(--line)]" : ""
            )}
          >
            <span>{item.label}</span>
            {item.badge !== undefined && item.badge !== 0 ? (
              <span className="rounded-full bg-accent-soft px-1.5 py-0 text-[10.5px] font-mono font-semibold text-accent-ink">
                {item.badge}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
