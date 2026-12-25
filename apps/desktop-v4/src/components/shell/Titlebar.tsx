import * as React from "react";
import {
  Command,
  FolderOpen,
  Minus,
  Moon,
  Square,
  Copy,
  Sun,
  X,
  Monitor as MonitorIcon,
} from "lucide-react";
import { getPlatform } from "@/lib/platform";
import { basename, cn } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function Titlebar() {
  const settings = useWorkbenchStore((s) => s.settings);
  const appVersion = useWorkbenchStore((s) => s.appVersion);
  const cycleTheme = useWorkbenchStore((s) => s.cycleTheme);
  const setCommandOpen = useWorkbenchStore((s) => s.setCommandOpen);
  const pickWorkspaceDir = useWorkbenchStore((s) => s.pickWorkspaceDir);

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

  const themeMode = settings?.theme || "auto";
  const ThemeIcon = themeMode === "dark" ? Moon : themeMode === "light" ? Sun : MonitorIcon;

  return (
    <header
      data-tauri-drag-region
      className="app-drag flex h-10 shrink-0 items-center justify-between border-b border-line bg-chrome px-3 select-none"
    >
      {/* Left: Brand & Workspace Pill */}
      <div data-tauri-drag-region className="flex items-center gap-2.5 min-w-0">
        <div data-tauri-drag-region className="flex items-center gap-2">
          <div
            data-tauri-drag-region
            className="flex size-5.5 items-center justify-center rounded-[7px] bg-accent text-accent-fg shadow-xs"
          >
            <svg viewBox="0 0 16 16" fill="none" className="size-3.5" aria-hidden="true">
              <rect x="2.2" y="4" width="11.6" height="2.4" rx="1.2" fill="currentColor" />
              <rect x="2.2" y="8.2" width="8.4" height="2.1" rx="1.05" fill="currentColor" fillOpacity="0.82" />
              <circle cx="12.6" cy="9.25" r="1.2" fill="currentColor" fillOpacity="0.9" />
            </svg>
          </div>
          <span data-tauri-drag-region className="text-[13px] font-semibold tracking-tight text-ink">
            SubFlow Parakeet
          </span>
          <span
            data-tauri-drag-region
            title={`SubFlow Parakeet Workbench (v${appVersion})`}
            className="rounded-md border border-accent/20 bg-accent-soft px-1.5 py-0.5 font-mono text-[10.5px] font-medium text-accent-ink leading-none"
          >
            v{String(appVersion || "4.2.0").split("-")[0]}
          </span>
        </div>

        <span className="h-3.5 w-px bg-line-strong" />

        <button
          type="button"
          onClick={() => void pickWorkspaceDir()}
          title={`当前工作区：${settings?.workspace_dir || ""}\n点击切换工作区`}
          className="app-no-drag inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-ink-muted hover:bg-subtle hover:text-ink transition-colors max-w-[220px] cursor-pointer"
        >
          <FolderOpen className="size-3.5 shrink-0 text-ink-subtle" />
          <span className="truncate">{basename(settings?.workspace_dir || "选择工作区")}</span>
        </button>
      </div>

      {/* Center: Quick Command Palette Trigger (Cursor / Linear Style) */}
      <button
        type="button"
        onClick={() => setCommandOpen(true)}
        className="app-no-drag hidden md:inline-flex h-7 w-72 items-center justify-between rounded-lg border border-line bg-surface/90 px-2.5 text-[12px] text-ink-subtle shadow-[0_1px_1px_rgba(15,23,42,0.03)] hover:border-line-strong hover:text-ink-muted transition-colors cursor-pointer"
      >
        <span className="inline-flex items-center gap-1.5">
          <Command className="size-3" />
          <span>快速跳转项目、设置或命令...</span>
        </span>
        <kbd className="rounded bg-subtle px-1.5 py-0.5 font-mono text-[10.5px] text-ink-muted border border-line leading-none">
          Ctrl+K
        </kbd>
      </button>

      {/* Right: Theme Cycle + Window Controls */}
      <div className="app-no-drag flex items-center gap-0.5">
        <button
          type="button"
          onClick={() => void cycleTheme()}
          title="切换外观：跟随系统 / 浅色 / 深色"
          className="inline-flex size-7 items-center justify-center rounded-md text-ink-muted hover:bg-subtle hover:text-ink transition-colors cursor-pointer mr-1"
        >
          <ThemeIcon className="size-3.5" />
        </button>

        <button
          type="button"
          onClick={() => void getPlatform().windowControl("minimize")}
          aria-label="最小化"
          className="inline-flex h-7 w-9 items-center justify-center rounded-md text-ink-muted hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
        >
          <Minus className="size-3.5" />
        </button>
        <button
          type="button"
          onClick={() => void getPlatform().windowControl("maximize")}
          aria-label={maximized ? "还原" : "最大化"}
          className="inline-flex h-7 w-9 items-center justify-center rounded-md text-ink-muted hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
        >
          {maximized ? <Copy className="size-3 rotate-90" /> : <Square className="size-3" />}
        </button>
        <button
          type="button"
          onClick={handleClose}
          aria-label="关闭"
          className={cn(
            "inline-flex h-7 w-9 items-center justify-center rounded-md text-ink-muted hover:bg-danger hover:text-white transition-colors cursor-pointer"
          )}
        >
          <X className="size-3.5" />
        </button>
      </div>
    </header>
  );
}
