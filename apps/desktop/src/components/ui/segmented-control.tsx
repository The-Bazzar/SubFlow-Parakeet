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
 * Liquid Glass SegmentedControl with strictly local geometry + IntersectionObserver visibility recovery.
 * Immune to Chromium zoom, PanelResizeHandle drags, and CSS `display: none` tab keep-alive (bug #1 fix).
 */
export function SegmentedControl({ items, value, onChange, size = "md", className }: SegmentedControlProps) {
  const trackRef = React.useRef<HTMLDivElement | null>(null);
  const btnRefs = React.useRef<Record<string, HTMLButtonElement | null>>({});
  const valueRef = React.useRef(value);
  const animatingUntilRef = React.useRef(0);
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

  const itemsSignature = items.map((i) => `${i.key}:${i.label}:${i.badge ?? ""}`).join("|");

  const measure = React.useCallback((allowAnimate = true) => {
    const btn = btnRefs.current[valueRef.current];
    if (!btn) return;
    const left = btn.offsetLeft;
    const width = btn.offsetWidth;
    if (width <= 0) return;
    const keepAnimating = allowAnimate || performance.now() < animatingUntilRef.current;
    setIndicator((prev) => {
      if (prev.ready && prev.left === left && prev.width === width) return prev;
      return { left, width, ready: true, animate: keepAnimating && prev.ready };
    });
  }, []);

  React.useLayoutEffect(() => {
    const changed = valueRef.current !== value;
    valueRef.current = value;
    if (changed) {
      animatingUntilRef.current = performance.now() + 260;
    }
    measure(changed);
    const raf = requestAnimationFrame(() => measure(changed));
    return () => cancelAnimationFrame(raf);
  }, [value, itemsSignature, measure]);

  React.useEffect(() => {
    const track = trackRef.current;
    if (!track) return;

    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(() => measure(false));
      ro.observe(track);
    }

    // Re-measure cleanly the instant a keep-alive `hidden` tab becomes visible again
    let io: IntersectionObserver | null = null;
    if (typeof IntersectionObserver !== "undefined") {
      io = new IntersectionObserver(
        (entries) => {
          if (entries.some((e) => e.isIntersecting)) {
            requestAnimationFrame(() => measure(false));
          }
        },
        { threshold: 0.01 }
      );
      io.observe(track);
    }

    let cancelled = false;
    const fontsReady =
      typeof document !== "undefined"
        ? (document as Document & { fonts?: { ready: Promise<unknown> } }).fonts?.ready
        : undefined;
    if (fontsReady) {
      void fontsReady.then(() => {
        if (!cancelled) measure(false);
      });
    }
    return () => {
      cancelled = true;
      ro?.disconnect();
      io?.disconnect();
    };
  }, [measure]);

  return (
    <div
      ref={trackRef}
      role="tablist"
      className={cn(
        "relative inline-flex items-center overflow-hidden rounded-xl bg-subtle/90 p-0.5 border border-line shadow-[inset_0_1px_2px_rgba(15,23,42,0.05)] select-none",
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
              ? "transform 240ms cubic-bezier(0.22, 1, 0.36, 1), width 240ms cubic-bezier(0.22, 1, 0.36, 1)"
              : "none",
          }}
          className="sf-glass-pill pointer-events-none absolute top-0.5 bottom-0.5 left-0 rounded-[9px]"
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
              "relative z-10 inline-flex items-center gap-1.5 rounded-[9px] font-medium transition-colors duration-140 cursor-pointer whitespace-nowrap outline-none focus-visible:ring-2 focus-visible:ring-accent/35",
              size === "sm" ? "h-7 px-2.5 text-xs" : "h-8 px-3.5 text-[13px]",
              active ? "text-ink font-semibold" : "text-ink-muted hover:text-ink",
              !indicator.ready && active ? "sf-glass-pill" : ""
            )}
          >
            <span>{item.label}</span>
            {item.badge !== undefined && item.badge !== 0 ? (
              <span
                className={cn(
                  "rounded-full px-1.5 py-0 text-[10.5px] font-mono font-semibold tabular-nums",
                  active ? "bg-accent-soft text-accent-ink" : "bg-hover/80 text-ink-muted"
                )}
              >
                {item.badge}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
