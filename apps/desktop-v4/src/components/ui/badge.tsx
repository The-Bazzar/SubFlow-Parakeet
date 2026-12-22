import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center gap-1.5 rounded-md px-2 py-0.5 text-[11.5px] font-medium whitespace-nowrap select-none",
  {
    variants: {
      tone: {
        neutral: "bg-subtle text-ink-muted border border-line",
        accent: "bg-accent-soft text-accent-ink border border-accent/20",
        ok: "bg-ok-soft text-ok border border-ok/20",
        warn: "bg-warn-soft text-warn border border-warn/25",
        danger: "bg-danger-soft text-danger border border-danger/25",
      },
    },
    defaultVariants: {
      tone: "neutral",
    },
  }
);

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement>,
    VariantProps<typeof badgeVariants> {
  dot?: boolean;
  pulse?: boolean;
  mono?: boolean;
}

export function Badge({ className, tone, dot, pulse, mono, children, ...props }: BadgeProps) {
  const dotColor =
    tone === "ok"
      ? "bg-ok"
      : tone === "warn"
        ? "bg-warn"
        : tone === "danger"
          ? "bg-danger"
          : tone === "accent"
            ? "bg-accent"
            : "bg-ink-subtle";
  return (
    <span className={cn(badgeVariants({ tone }), mono ? "font-mono tabular-nums" : "", className)} {...props}>
      {dot ? (
        <span className={cn("size-1.5 rounded-full shrink-0", dotColor, pulse ? "animate-pulse" : "")} />
      ) : null}
      {children}
    </span>
  );
}
