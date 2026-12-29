import * as React from "react";
import { motion } from "framer-motion";
import {
  Clapperboard,
  Command,
  Copy,
  FolderOpen,
  Minus,
  Monitor as MonitorIcon,
  Moon,
  PlayCircle,
  Settings,
  Square,
  Sun,
  Wrench,
  X,
} from "lucide-react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { getPlatform } from "@/lib/platform";
import type { NavTab } from "@/lib/types";
import { basename, cn } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const PRIMARY_NAV_ITEMS: { key: Exclude<NavTab, "settings">; label: string; shortcut: string; icon: typeof PlayCircle }[] = [
  { key: "deck", label: "开始制作", shortcut: "Ctrl+1", icon: PlayCircle },
  { key: "monitor", label: "字幕审校", shortcut: "Ctrl+2", icon: Clapperboard },
  { key: "modules", label: "工具箱", shortcut: "Ctrl+3", icon: Wrench },
];

export const Titlebar = React.memo(function Titlebar() {
  const workspaceDir = useWorkbenchStore((s) => s.settings?.workspace_dir);
  const themeMode = useWorkbenchStore((s) => s.settings?.theme || "auto");
  const appVersion = useWorkbenchStore((s) => s.appVersion);
  const activeTab = useWorkbenchStore((s) => s.activeTab);
  const navigateTab = useWorkbenchStore((s) => s.navigateTab);
  const activeJobsCount = useWorkbenchStore((s) =>
    s.jobs.reduce((acc, j) => acc + (j.status === "running" || j.status === "queued" ? 1 : 0), 0)
  );
  const settingsDirty = useWorkbenchStore((s) => s.settingsDirty);
  const cycleTheme = useWorkbenchStore((s) => s.cycleTheme);
  const setCommandOpen = useWorkbenchStore((s) => s.setCommandOpen);
  const pickWorkspaceDir = useWorkbenchStore((s) => s.pickWorkspaceDir);
  const dirtyCount = useMonitorStore((s) => s.dirtyCount() + (s.isArtifactDirty() ? 1 : 0));

  const [maximized, setMaximized] = React.useState(false);

  React.useEffect(() => {
    const plat = getPlatform();
    void plat.windowControl("isMaximized").then((v) => setMaximized(Boolean(v)));
    return plat.onWindowMaximizedChange(setMaximized);
  }, []);

  const handleClose = () => {
    const plat = getPlatform();
    const wb = useWorkbenchStore.getState();
    if (wb.settings?.minimize_to_tray) {
      void plat.windowControl("close");
      return;
    }
    const mon = useMonitorStore.getState();
    const hasWork =
      wb.hasRunningJobs() || mon.dirtyCount() > 0 || mon.isArtifactDirty() || wb.settingsDirty;
    if (hasWork) {
      wb.setQuitConfirmOpen(true);
    } else {
      void plat.windowControl("force-quit");
    }
  };

  const handleHeaderDoubleClick = (e: React.MouseEvent<HTMLElement>) => {
    const target = e.target as HTMLElement | null;
    if (target?.closest("button, input, a, nav, .app-no-drag")) return;
    void getPlatform().windowControl("maximize");
  };

  const ThemeIcon = themeMode === "dark" ? Moon : themeMode === "light" ? Sun : MonitorIcon;
  const themeLabel = themeMode === "dark" ? "深色模式" : themeMode === "light" ? "浅色模式" : "跟随系统";
  const cleanVer = String(appVersion || "6.0.0").split("-")[0];

  return (
    <header
      data-tauri-drag-region
      onDoubleClick={handleHeaderDoubleClick}
      className="app-drag sf-window-dim relative z-20 grid h-[58px] shrink-0 grid-cols-[1fr_auto_1fr] items-center gap-4 px-4.5 select-none"
    >
      {/* Left: Quiet Studio Mark + Borderless Workspace Selector */}
      <div data-tauri-drag-region className="flex items-center gap-2 min-w-0 overflow-hidden">
        <div
          data-tauri-drag-region
          title={`SubFlow Parakeet v${cleanVer}`}
          className="flex items-center gap-2 shrink-0"
        >
          <div
            data-tauri-drag-region
            className="relative flex size-7 items-center justify-center rounded-[9px] shrink-0 overflow-hidden shadow-[0_2px_10px_-2px_rgba(11,31,72,0.45),inset_0_1px_0.5px_rgba(255,255,255,0.5)] ring-1 ring-white/25"
            style={{
              background:
                "radial-gradient(circle at 26% 18%, rgba(125,211,252,0.62), transparent 58%), radial-gradient(circle at 82% 84%, rgba(52,211,153,0.32), transparent 50%), linear-gradient(142deg, #228BE6 0%, #1557C7 50%, #0B1F48 100%)",
            }}
          >
            <svg viewBox="0 0 24 24" fill="none" className="size-4.5" aria-hidden="true">
              {/* 5 micro acoustic pillars */}
              <rect x="3.4" y="6.8" width="2.1" height="5.4" rx="1.05" fill="#FFFFFF" fillOpacity="0.82" />
              <rect x="7.0" y="4.9" width="2.1" height="8.6" rx="1.05" fill="#FFFFFF" fillOpacity="0.95" />
              <rect x="10.7" y="3.8" width="2.5" height="10.6" rx="1.25" fill="#FFFFFF" />
              <rect x="14.9" y="5.4" width="2.1" height="7.8" rx="1.05" fill="#FFFFFF" fillOpacity="0.92" />
              <rect x="18.5" y="7.1" width="2.1" height="5.0" rx="1.05" fill="#FFFFFF" fillOpacity="0.78" />
              {/* Documentary parchment-gold primary subtitle track */}
              <rect x="3.2" y="16.1" width="17.6" height="2.2" rx="1.1" fill="#FFF2CC" />
              {/* English track + orchard-emerald alignment jewel */}
              <rect x="3.2" y="19.5" width="13.2" height="1.7" rx="0.85" fill="#E0F2FE" fillOpacity="0.9" />
              <circle cx="19.5" cy="20.35" r="1.25" fill="#34D399" />
            </svg>
          </div>
          <span
            data-tauri-drag-region
            className="text-[14px] font-semibold tracking-[-0.02em] text-ink whitespace-nowrap"
          >
            SubFlow
          </span>
        </div>

        <span className="hidden sm:inline-block h-3.5 w-px bg-line-strong/60 shrink-0 mx-0.5" />

        <button
          type="button"
          onClick={() => void pickWorkspaceDir()}
          title={`当前工作区：${workspaceDir || "未设置"}\n点击切换工作区目录`}
          className="app-no-drag hidden sm:inline-flex h-8 min-w-0 items-center gap-1.5 rounded-full px-2.5 text-[12.5px] text-ink-muted hover:bg-surface/70 hover:text-ink transition-colors max-w-[190px] cursor-pointer"
        >
          <FolderOpen className="size-3.5 shrink-0 text-accent" />
          <span className="truncate font-medium">{basename(workspaceDir || "选择工作区")}</span>
        </button>
      </div>

      {/* Center: 100% Symmetric 3-Tab Floating Liquid Glass Navigation Island */}
      <nav
        aria-label="主工作台导航"
        data-floating-nav-island="true"
        className="app-no-drag sf-glass-island inline-flex h-[40px] items-center gap-1 rounded-full p-1"
      >
        {PRIMARY_NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const selected = activeTab === item.key;
          const badge = item.key === "deck" ? activeJobsCount : item.key === "monitor" ? dirtyCount : 0;
          const badgeTone = item.key === "deck" ? "accent" : "warn";

          return (
            <button
              key={item.key}
              type="button"
              data-nav-tab={item.key}
              aria-current={selected ? "page" : undefined}
              title={`${item.label} (${item.shortcut})`}
              onClick={() => navigateTab(item.key)}
              className={cn(
                "relative inline-flex h-[32px] items-center gap-2 rounded-full px-4 xl:px-5 text-[13px] transition-colors duration-150 cursor-pointer select-none whitespace-nowrap outline-none focus-visible:ring-2 focus-visible:ring-accent/40",
                selected ? "font-semibold text-ink" : "font-medium text-ink-muted hover:text-ink"
              )}
            >
              {selected ? (
                <motion.span
                  layoutId="sf-top-island-active"
                  transition={{ type: "spring", stiffness: 520, damping: 38 }}
                  className="sf-glass-pill pointer-events-none absolute inset-0 rounded-full"
                />
              ) : null}

              <Icon
                className={cn(
                  "relative z-10 size-[15px] shrink-0 transition-colors",
                  selected ? "text-accent" : "text-ink-subtle"
                )}
              />
              <span className="relative z-10">{item.label}</span>

              {badge > 0 ? (
                <span
                  className={cn(
                    "relative z-10 rounded-full px-1.5 py-0 font-mono text-[10px] font-bold leading-[17px] tabular-nums",
                    badgeTone === "warn"
                      ? "bg-warn text-white"
                      : "bg-accent text-accent-fg shadow-[0_1px_6px_var(--accent-glow)]"
                  )}
                >
                  {badge > 99 ? "99+" : badge}
                </span>
              ) : null}
            </button>
          );
        })}
      </nav>

      {/* Right: Quiet Utility Actions + Prominent Sculpted Settings Glass Orb + Window Controls */}
      <div className="app-no-drag flex items-center justify-end gap-1.5">
        <div className="inline-flex h-8 items-center gap-0.5 rounded-full bg-surface/50 px-1 border border-line/80 shadow-[inset_0_1px_0_var(--glass-rim-soft)]">
          <button
            type="button"
            onClick={() => setCommandOpen(true)}
            title="命令面板 (Ctrl+K)"
            className="inline-flex h-6.5 items-center gap-1 rounded-full px-2 text-[11.5px] text-ink-muted hover:bg-surface hover:text-ink transition-colors cursor-pointer"
          >
            <Command className="size-3 shrink-0 text-accent" />
            <kbd className="font-mono text-[10.5px] font-medium text-ink-muted leading-none">K</kbd>
          </button>
          <span className="h-3 w-px bg-line-strong/55" />
          <button
            type="button"
            onClick={() => void cycleTheme()}
            title={`当前外观：${themeLabel}（点击切换）`}
            className="inline-flex size-6.5 items-center justify-center rounded-full text-ink-muted hover:bg-surface hover:text-ink transition-colors cursor-pointer"
          >
            <ThemeIcon className="size-3.5" />
          </button>
        </div>

        {/* Prominent Right-Side Sculpted Circular Settings Orb (icon-only, high visual presence!) */}
        <Tooltip delayDuration={200}>
          <TooltipTrigger asChild>
            <button
              type="button"
              data-nav-tab="settings"
              data-settings-orb="true"
              aria-label="设置 (Ctrl+4)"
              aria-current={activeTab === "settings" ? "page" : undefined}
              onClick={() => navigateTab("settings")}
              className={cn(
                "sf-glass-island group relative inline-flex size-9 shrink-0 items-center justify-center rounded-full transition-all duration-200 active:scale-[0.94] cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-accent/45",
                activeTab === "settings"
                  ? "ring-1.5 ring-accent/55 bg-accent-soft text-accent shadow-[0_0_18px_-3px_var(--accent-glow)]"
                  : "text-ink hover:text-accent hover:ring-1 hover:ring-accent/35"
              )}
            >
              <Settings
                className={cn(
                  "size-[16.5px] transition-transform duration-300 ease-out",
                  activeTab === "settings" ? "rotate-45 text-accent" : "group-hover:rotate-45"
                )}
              />
              {settingsDirty ? (
                <span
                  aria-label="设置有未保存更改"
                  className="absolute right-0.5 top-0.5 size-2 rounded-full bg-warn ring-2 ring-surface-solid shadow-[0_0_6px_rgba(251,191,36,0.75)]"
                />
              ) : null}
            </button>
          </TooltipTrigger>
          <TooltipContent side="bottom">设置 (Ctrl+4)</TooltipContent>
        </Tooltip>

        <span className="mx-0.5 h-3.5 w-px bg-line-strong/55" />

        <div className="flex items-center gap-0.5">
          <button
            type="button"
            onClick={() => void getPlatform().windowControl("minimize")}
            aria-label="最小化"
            className="inline-flex h-8 w-8.5 items-center justify-center rounded-lg text-ink-muted hover:bg-surface/80 hover:text-ink transition-colors cursor-pointer"
          >
            <Minus className="size-3.5" />
          </button>
          <button
            type="button"
            onClick={() => void getPlatform().windowControl("maximize")}
            aria-label={maximized ? "还原" : "最大化"}
            className="inline-flex h-8 w-8.5 items-center justify-center rounded-lg text-ink-muted hover:bg-surface/80 hover:text-ink transition-colors cursor-pointer"
          >
            {maximized ? <Copy className="size-3 rotate-90" /> : <Square className="size-3" />}
          </button>
          <button
            type="button"
            onClick={handleClose}
            aria-label="关闭"
            className="inline-flex h-8 w-8.5 items-center justify-center rounded-lg text-ink-muted hover:bg-danger hover:text-white transition-colors cursor-pointer"
          >
            <X className="size-3.5" />
          </button>
        </div>
      </div>
    </header>
  );
});
