import * as React from "react";
import { MotionConfig } from "framer-motion";
import { AlertCircle, Loader2 } from "lucide-react";
import { Toaster } from "sonner";
import { CommandPalette } from "@/components/shell/CommandPalette";
import { GlobalDropVeil } from "@/components/shell/GlobalDropVeil";
import { NavRail } from "@/components/shell/NavRail";
import { QuitConfirmDialog } from "@/components/shell/QuitConfirmDialog";
import { ShortcutsDialog } from "@/components/shell/ShortcutsDialog";
import { TelemetryBar } from "@/components/shell/TelemetryBar";
import { Titlebar } from "@/components/shell/Titlebar";
import { UnsavedConfirmDialog } from "@/components/shell/UnsavedConfirmDialog";
import { Button } from "@/components/ui/button";
import { TooltipProvider } from "@/components/ui/tooltip";
import { getPlatform } from "@/lib/platform";
import { invokeSettingsSaver } from "@/lib/settingsSaveBus";
import type { NavTab } from "@/lib/types";
import { DeckPage } from "@/pages/DeckPage";
import { ModulesPage } from "@/pages/ModulesPage";
import { MonitorPage } from "@/pages/MonitorPage";
import { SettingsPage } from "@/pages/SettingsPage";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function App() {
  const ready = useWorkbenchStore((s) => s.ready);
  const bootError = useWorkbenchStore((s) => s.bootError);
  const bootstrap = useWorkbenchStore((s) => s.bootstrap);
  const activeTab = useWorkbenchStore((s) => s.activeTab);
  const effectiveTheme = useWorkbenchStore((s) => s.effectiveTheme);
  const setTab = useWorkbenchStore((s) => s.setTab);
  const setCommandOpen = useWorkbenchStore((s) => s.setCommandOpen);
  const setShortcutsOpen = useWorkbenchStore((s) => s.setShortcutsOpen);
  const zoomIn = useWorkbenchStore((s) => s.zoomIn);
  const zoomOut = useWorkbenchStore((s) => s.zoomOut);
  const resetZoom = useWorkbenchStore((s) => s.resetZoom);

  // Lazy-mount primary tabs once visited and keep alive so drafts/forms/scroll never reset on tab switch
  const [visitedTabs, setVisitedTabs] = React.useState<Set<NavTab>>(() => new Set(["deck"]));
  React.useEffect(() => {
    // Close any open Radix popover/select portal cleanly before hiding previous tab
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    setVisitedTabs((prev) => {
      if (prev.has(activeTab)) return prev;
      const next = new Set(prev);
      next.add(activeTab);
      return next;
    });
  }, [activeTab]);

  React.useEffect(() => {
    void bootstrap();
  }, [bootstrap]);

  // Unified window close guard (covers BOTH Titlebar X button AND Alt+F4 / taskbar close)
  React.useEffect(() => {
    const plat = getPlatform();
    return plat.onCloseRequested(() => {
      const wb = useWorkbenchStore.getState();
      const mon = useMonitorStore.getState();
      const hasWork =
        wb.hasRunningJobs() || mon.dirtyCount() > 0 || mon.isArtifactDirty() || wb.settingsDirty;
      if (hasWork) {
        wb.setQuitConfirmOpen(true);
      } else {
        void plat.windowControl("force-quit");
      }
    });
  }, []);

  // Global Desktop Keyboard Shortcuts
  React.useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const ctrl = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();

      if (e.key === "F1") {
        e.preventDefault();
        setShortcutsOpen(!useWorkbenchStore.getState().shortcutsOpen);
        return;
      }
      if (!ctrl) return;

      if (key === "k") {
        e.preventDefault();
        setCommandOpen(!useWorkbenchStore.getState().commandOpen);
      } else if (key === "/") {
        e.preventDefault();
        setShortcutsOpen(!useWorkbenchStore.getState().shortcutsOpen);
      } else if (key === "1") {
        e.preventDefault();
        setTab("deck");
      } else if (key === "2") {
        e.preventDefault();
        setTab("monitor");
      } else if (key === "3") {
        e.preventDefault();
        setTab("modules");
      } else if (key === "4") {
        e.preventDefault();
        setTab("settings");
      } else if (key === "=" || key === "+") {
        e.preventDefault();
        void zoomIn();
      } else if (key === "-") {
        e.preventDefault();
        void zoomOut();
      } else if (key === "0") {
        e.preventDefault();
        void resetZoom();
      } else if (key === "s") {
        const curTab = useWorkbenchStore.getState().activeTab;
        if (curTab === "monitor") {
          e.preventDefault();
          const mon = useMonitorStore.getState();
          if (mon.activeView === "artifacts") void mon.saveArtifact();
          else void mon.saveSubtitles(true);
        } else if (curTab === "settings") {
          e.preventDefault();
          void invokeSettingsSaver();
        }
      } else if (key === "z" && !e.shiftKey) {
        const el = document.activeElement as HTMLElement | null;
        if (el?.closest(".cm-editor")) return;
        const isEditableField =
          el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable);
        // Never hijack Ctrl+Z inside search/replace/other inputs — only cue editor inputs or canvas/body
        if (isEditableField && el.dataset.cueInput !== "true") return;
        if (
          useWorkbenchStore.getState().activeTab === "monitor" &&
          useMonitorStore.getState().activeView === "subtitles"
        ) {
          e.preventDefault();
          useMonitorStore.getState().undo();
        }
      } else if (key === "y" || (key === "z" && e.shiftKey)) {
        const el = document.activeElement as HTMLElement | null;
        if (el?.closest(".cm-editor")) return;
        const isEditableField =
          el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable);
        if (isEditableField && el.dataset.cueInput !== "true") return;
        if (
          useWorkbenchStore.getState().activeTab === "monitor" &&
          useMonitorStore.getState().activeView === "subtitles"
        ) {
          e.preventDefault();
          useMonitorStore.getState().redo();
        }
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [setTab, setCommandOpen, setShortcutsOpen, zoomIn, zoomOut, resetZoom]);

  return (
    <MotionConfig reducedMotion="user">
      <TooltipProvider delayDuration={300}>
        <div className="flex h-screen w-screen flex-col overflow-hidden bg-canvas text-ink">
          <Titlebar />

          {bootError ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 p-8 text-center">
              <div className="flex size-12 items-center justify-center rounded-2xl bg-danger-soft text-danger">
                <AlertCircle className="size-6" />
              </div>
              <div className="text-[15px] font-semibold text-ink">无法连接本地 Python 工作台服务</div>
              <div className="max-w-md font-mono text-xs text-ink-muted break-all">{bootError}</div>
              <Button variant="primary" size="sm" onClick={() => window.location.reload()}>
                重新连接
              </Button>
            </div>
          ) : !ready ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 text-ink-muted">
              <Loader2 className="size-6 animate-spin text-accent" />
              <span className="text-xs">正在初始化 SubFlow Parakeet v4 工作台...</span>
            </div>
          ) : (
            <div className="flex min-h-0 flex-1 overflow-hidden">
              <NavRail />

              <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
                <main className="relative min-h-0 flex-1 overflow-hidden bg-canvas">
                  {visitedTabs.has("deck") ? (
                    <div
                      className={activeTab === "deck" ? "sf-tab-enter h-full w-full overflow-hidden" : "hidden"}
                      aria-hidden={activeTab !== "deck"}
                    >
                      <DeckPage />
                    </div>
                  ) : null}
                  {visitedTabs.has("monitor") ? (
                    <div
                      className={activeTab === "monitor" ? "sf-tab-enter h-full w-full overflow-hidden" : "hidden"}
                      aria-hidden={activeTab !== "monitor"}
                    >
                      <MonitorPage />
                    </div>
                  ) : null}
                  {visitedTabs.has("modules") ? (
                    <div
                      className={activeTab === "modules" ? "sf-tab-enter h-full w-full overflow-hidden" : "hidden"}
                      aria-hidden={activeTab !== "modules"}
                    >
                      <ModulesPage />
                    </div>
                  ) : null}
                  {visitedTabs.has("settings") ? (
                    <div
                      className={activeTab === "settings" ? "sf-tab-enter h-full w-full overflow-hidden" : "hidden"}
                      aria-hidden={activeTab !== "settings"}
                    >
                      <SettingsPage />
                    </div>
                  ) : null}
                </main>

                <TelemetryBar />
              </div>
            </div>
          )}

          <CommandPalette />
          <ShortcutsDialog />
          <QuitConfirmDialog />
          <UnsavedConfirmDialog />
          <GlobalDropVeil />

          <Toaster
            position="bottom-right"
            offset={{ bottom: 38, right: 14 }}
            theme={effectiveTheme}
            richColors
            closeButton
            toastOptions={{
              style: {
                fontFamily: "var(--font-sans-stack)",
                fontSize: "13px",
              },
            }}
          />
        </div>
      </TooltipProvider>
    </MotionConfig>
  );
}
