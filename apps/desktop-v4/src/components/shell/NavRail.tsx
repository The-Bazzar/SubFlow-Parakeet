import {
  Clapperboard,
  PanelLeftClose,
  PanelLeftOpen,
  PlayCircle,
  Settings,
  Wrench,
} from "lucide-react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { NavTab } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const PRIMARY_ITEMS: { key: NavTab; label: string; shortcut: string; icon: typeof PlayCircle }[] = [
  { key: "deck", label: "开始制作", shortcut: "Ctrl+1", icon: PlayCircle },
  { key: "monitor", label: "字幕审校", shortcut: "Ctrl+2", icon: Clapperboard },
  { key: "modules", label: "工具箱", shortcut: "Ctrl+3", icon: Wrench },
];

export function NavRail() {
  const activeTab = useWorkbenchStore((s) => s.activeTab);
  const navigateTab = useWorkbenchStore((s) => s.navigateTab);
  const expanded = useWorkbenchStore((s) => s.navExpanded);
  const toggleNav = useWorkbenchStore((s) => s.toggleNavExpanded);
  const jobs = useWorkbenchStore((s) => s.jobs);
  const settingsDirty = useWorkbenchStore((s) => s.settingsDirty);
  const dirtyCount = useMonitorStore((s) => s.dirtyCount() + (s.isArtifactDirty() ? 1 : 0));

  const activeJobsCount = jobs.filter((j) => j.status === "running" || j.status === "queued").length;

  const renderNavBtn = (
    key: NavTab,
    label: string,
    shortcut: string,
    Icon: typeof PlayCircle,
    badge?: number,
    badgeTone: "accent" | "warn" = "accent"
  ) => {
    const selected = activeTab === key;
    const btn = (
      <button
        key={key}
        type="button"
        onClick={() => navigateTab(key)}
        aria-current={selected ? "page" : undefined}
        className={cn(
          "relative flex h-10 w-full items-center gap-2.5 rounded-xl px-2.5 text-[13.5px] transition-[background-color,color,box-shadow,transform] duration-160 active:scale-[0.985] cursor-pointer select-none outline-none focus-visible:ring-2 focus-visible:ring-accent/40",
          selected
            ? "sf-glass-pill font-semibold text-ink"
            : "font-medium text-ink-muted hover:bg-subtle/85 hover:text-ink"
        )}
      >
        {selected ? (
          <span
            aria-hidden="true"
            className="absolute left-1 top-2.5 bottom-2.5 w-[3px] rounded-full bg-accent shadow-[0_0_8px_var(--accent-glow)]"
          />
        ) : null}

        <Icon
          className={cn(
            "relative z-10 size-[17px] shrink-0 transition-colors",
            selected ? "text-accent" : "text-ink-subtle"
          )}
        />

        {expanded ? (
          <span className="relative z-10 flex-1 truncate text-left tracking-[-0.01em]">{label}</span>
        ) : null}

        {badge && badge > 0 ? (
          expanded ? (
            <span
              className={cn(
                "relative z-10 rounded-full px-1.5 py-0.5 font-mono text-[10.5px] font-bold leading-none tabular-nums",
                badgeTone === "warn"
                  ? "bg-warn text-white shadow-[0_1px_6px_rgba(251,191,36,0.4)]"
                  : "bg-accent text-accent-fg shadow-[0_1px_6px_var(--accent-glow)]"
              )}
            >
              {badge > 99 ? "99+" : badge}
            </span>
          ) : (
            <span
              className={cn(
                "absolute right-1.5 top-1.5 z-10 size-2 rounded-full ring-2 ring-surface-solid",
                badgeTone === "warn" ? "bg-warn" : "bg-accent"
              )}
            />
          )
        ) : null}
      </button>
    );

    if (expanded) return btn;
    return (
      <Tooltip key={key} delayDuration={220}>
        <TooltipTrigger asChild>{btn}</TooltipTrigger>
        <TooltipContent side="right">
          {label} ({shortcut})
        </TooltipContent>
      </Tooltip>
    );
  };

  return (
    <aside
      style={{ width: expanded ? 184 : 56 }}
      className="sf-window-dim flex h-full shrink-0 flex-col justify-between px-2.5 pt-1 pb-2.5 overflow-hidden select-none transition-[width] duration-220 ease-[cubic-bezier(0.22,1,0.36,1)]"
    >
      <div className="flex flex-col gap-1">
        <div className={cn("mb-1 flex items-center", expanded ? "justify-between px-2" : "justify-center")}>
          {expanded ? (
            <span className="text-[10.5px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">
              工作台
            </span>
          ) : null}
          <Tooltip delayDuration={300}>
            <TooltipTrigger asChild>
              <button
                type="button"
                onClick={toggleNav}
                aria-label={expanded ? "收起侧边栏" : "展开侧边栏"}
                className="inline-flex size-7 items-center justify-center rounded-lg text-ink-muted hover:bg-surface/75 hover:text-ink transition-colors cursor-pointer"
              >
                {expanded ? <PanelLeftClose className="size-3.5" /> : <PanelLeftOpen className="size-3.5" />}
              </button>
            </TooltipTrigger>
            <TooltipContent side="right">{expanded ? "收起侧边栏" : "展开侧边栏"}</TooltipContent>
          </Tooltip>
        </div>

        {PRIMARY_ITEMS.map((it) =>
          renderNavBtn(
            it.key,
            it.label,
            it.shortcut,
            it.icon,
            it.key === "deck" ? activeJobsCount : it.key === "monitor" ? dirtyCount : 0,
            it.key === "monitor" ? "warn" : "accent"
          )
        )}
      </div>

      <div className="flex flex-col gap-1 border-t border-line/70 pt-2">
        {renderNavBtn("settings", "设置", "Ctrl+4", Settings, settingsDirty ? 1 : 0, "warn")}
      </div>
    </aside>
  );
}
