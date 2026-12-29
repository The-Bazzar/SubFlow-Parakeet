import { AlertCircle, AlertTriangle, Check, Info, Loader2, X } from "lucide-react";
import { Toaster } from "sonner";

interface LiquidToasterProps {
  theme: "light" | "dark";
}

function ToastBadge({
  tone,
  children,
}: {
  tone: "ok" | "accent" | "warn" | "danger" | "neutral";
  children: React.ReactNode;
}) {
  const toneClass =
    tone === "ok"
      ? "bg-ok-soft text-ok border-ok/25 shadow-[0_0_12px_-2px_color-mix(in_srgb,var(--ok)_42%,transparent)]"
      : tone === "accent"
        ? "bg-accent-soft text-accent border-accent/25 shadow-[0_0_12px_-2px_var(--accent-glow)]"
        : tone === "warn"
          ? "bg-warn-soft text-warn border-warn/25 shadow-[0_0_12px_-2px_color-mix(in_srgb,var(--warn)_42%,transparent)]"
          : tone === "danger"
            ? "bg-danger-soft text-danger border-danger/25 shadow-[0_0_12px_-2px_color-mix(in_srgb,var(--danger)_42%,transparent)]"
            : "bg-subtle text-ink-muted border-line";

  return (
    <span
      className={`inline-flex size-6.5 shrink-0 items-center justify-center rounded-[9px] border ${toneClass}`}
    >
      {children}
    </span>
  );
}

/**
 * Liquid Glass Notification Island built on Sonner 2.
 * Preserves all 60+ `toast.*` calls while upgrading materiality, semantic glow badges,
 * elastic spring physics, inline close affordance, and hover-pausable lifetime hairline.
 */
export function LiquidToaster({ theme }: LiquidToasterProps) {
  return (
    <Toaster
      position="bottom-right"
      offset={{ bottom: 44, right: 18 }}
      gap={10}
      visibleToasts={4}
      duration={3800}
      theme={theme}
      closeButton
      icons={{
        success: (
          <ToastBadge tone="ok">
            <Check className="size-3.5 stroke-[2.5]" />
          </ToastBadge>
        ),
        info: (
          <ToastBadge tone="accent">
            <Info className="size-3.5 stroke-[2.2]" />
          </ToastBadge>
        ),
        warning: (
          <ToastBadge tone="warn">
            <AlertTriangle className="size-3.5 stroke-[2.2]" />
          </ToastBadge>
        ),
        error: (
          <ToastBadge tone="danger">
            <AlertCircle className="size-3.5 stroke-[2.2]" />
          </ToastBadge>
        ),
        loading: (
          <ToastBadge tone="neutral">
            <Loader2 className="size-3.5 animate-spin text-accent" />
          </ToastBadge>
        ),
        close: <X className="size-3.5" />,
      }}
      toastOptions={{
        classNames: {
          toast: "sf-toast",
          title: "sf-toast-title",
          description: "sf-toast-desc",
          icon: "sf-toast-icon",
          closeButton: "sf-toast-close",
          actionButton: "sf-toast-action",
          cancelButton: "sf-toast-cancel",
        },
      }}
    />
  );
}
