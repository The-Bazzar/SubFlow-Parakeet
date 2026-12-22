import {
  Clapperboard,
  FolderOpen,
  PanelLeftClose,
  PanelLeftOpen,
  PlayCircle,
  Settings,
  Wrench,
} from "lucide-react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { NavTab } from "@/lib/types";
import { basename, cn } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const PRIMARY_ITEMS: { key: NavTab; label: string; shortcut: string; icon: typeof PlayCircle }[] = [
  { key: "deck", label: "开始制作", shortcut: "Ctrl+1", icon: PlayCircle },
  { key: "monitor", label: "字幕审校", shortcut: "Ctrl+2", icon: Clapperboard },
  { key: "modules", label: "工具箱", shortcut: "Ctrl+3", icon: Wrench },
];

export function NavRail() {
  const activeTab = useWorkbenchStore((s) => s.activeTab);
  const setTab = useWorkbenchStore((s) => s.setTab);
  const expanded = useWorkbenchStore((s) => s.navExpanded);
  const toggleNav = useWorkbenchStore((s) => s.toggleNavExpanded);
  const jobs = useWorkbenchStore((s) => s.jobs);
  const settings = useWorkbenchStore((s) => s.settings);
  const settingsDirty = useWorkbenchStore((s) => s.settingsDirty);
  const pickWorkspaceDir = useWorkbenchStore((s) => s.pickWorkspaceDir);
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
        onClick={() => setTab(key)}
        className={cn(
          "relative flex h-9.5 w-full items-center gap-2.5 rounded-lg px-2.5 text-[13.5px] transition-[background-color,color,box-shadow] duration-150 cursor-pointer select-none outline-none focus-visible:ring-2 focus-visible:ring-accent/35",
          selected
            ? "bg-surface font-semibold text-ink shadow-[0_1px_3px_rgba(15,23,42,0.08),0_0_0_1px_var(--line)]"
            : "font-normal text-ink-muted hover:bg-subtle/80 hover:text-ink"
        )}
      >
        {selected ? (
          <span
            aria-hidden="true"
            className="absolute left-0.5 top-2 bottom-2 w-[3px] rounded-full bg-accent"
          />
        ) : null}

        <Icon className={cn("relative z-10 size-4 shrink-0", selected ? "text-accent" : "text-ink-subtle")} />

        {expanded ? (
          <span className="relative z-10 flex-1 truncate text-left">{label}</span>
        ) : null}

        {badge && badge > 0 ? (
          expanded ? (
            <span
              className={cn(
                "relative z-10 rounded-full px-1.5 py-0.5 font-mono text-[10.5px] font-bold leading-none",
                badgeTone === "warn" ? "bg-warn text-white" : "bg-accent text-accent-fg"
              )}
            >
              {badge > 99 ? "99+" : badge}
            </span>
          ) : (
            <span
              className={cn(
                "absolute right-1.5 top-1.5 z-10 size-2 rounded-full",
                badgeTone === "warn" ? "bg-warn" : "bg-accent"
              )}
            />
          )
        ) : null}
      </button>
    );

    if (expanded) return btn;
    return (
      <Tooltip key={key} delayDuration={250}>
        <TooltipTrigger asChild>{btn}</TooltipTrigger>
        <TooltipContent side="right">
          {label} ({shortcut})
        </TooltipContent>
      </Tooltip>
    );
  };

  return (
    <aside
      style={{ width: expanded ? 196 : 58 }}
      className="flex h-full shrink-0 flex-col justify-between border-r border-line bg-canvas/70 px-2 py-2.5 overflow-hidden select-none transition-[width] duration-200 ease-[cubic-bezier(0.2,0,0,1)]"
    >
      <div className="flex flex-col gap-1">
        <div className="mb-1 flex items-center justify-between px-1">
          <button
            type="button"
            onClick={toggleNav}
            title={expanded ? "收起侧边栏" : "展开侧边栏"}
            className="inline-flex size-8 items-center justify-center rounded-lg text-ink-muted hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
          >
            {expanded ? <PanelLeftClose className="size-4" /> : <PanelLeftOpen className="size-4" />}
          </button>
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

      <div className="flex flex-col gap-1 border-t border-line pt-2">
        <Tooltip delayDuration={300}>
          <TooltipTrigger asChild>
            <button
              type="button"
              onClick={() => void pickWorkspaceDir()}
              className="flex h-8.5 w-full items-center gap-2.5 rounded-lg px-2.5 text-xs text-ink-muted hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
            >
              <FolderOpen className="size-4 shrink-0 text-ink-subtle" />
              {expanded ? (
                <span className="truncate text-left">{basename(settings?.workspace_dir || "工作区")}</span>
              ) : null}
            </button>
          </TooltipTrigger>
          <TooltipContent side="right">
            工作区：{settings?.workspace_dir || "未设置"}
          </TooltipContent>
        </Tooltip>

        {renderNavBtn("settings", "设置", "Ctrl+4", Settings, settingsDirty ? 1 : 0, "warn")}
      </div>
    </aside>
  );
}
