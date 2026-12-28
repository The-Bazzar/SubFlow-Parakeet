import * as React from "react";
import { MotionConfig } from "framer-motion";
import { AlertCircle } from "lucide-react";
import { Toaster } from "sonner";
import { GlobalDropVeil } from "@/components/shell/GlobalDropVeil";
import { NavRail } from "@/components/shell/NavRail";
import { QuitConfirmDialog } from "@/components/shell/QuitConfirmDialog";
import { RuntimeBootstrapScreen } from "@/components/shell/RuntimeBootstrapScreen";
import { TelemetryBar } from "@/components/shell/TelemetryBar";
import { Titlebar } from "@/components/shell/Titlebar";
import { UnsavedConfirmDialog } from "@/components/shell/UnsavedConfirmDialog";
import { Button } from "@/components/ui/button";
import { TooltipProvider } from "@/components/ui/tooltip";
import { evaluateOnboardingTrigger } from "@/lib/onboarding";
import { getPlatform, type BootstrapProgress } from "@/lib/platform";
import { invokeSettingsSaver } from "@/lib/settingsSaveBus";
import type { NavTab } from "@/lib/types";
import { DeckPage } from "@/pages/DeckPage";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const loadMonitorPage = () => import("@/pages/MonitorPage").then((m) => ({ default: m.MonitorPage }));
const loadModulesPage = () => import("@/pages/ModulesPage").then((m) => ({ default: m.ModulesPage }));
const loadSettingsPage = () => import("@/pages/SettingsPage").then((m) => ({ default: m.SettingsPage }));
const loadCommandPalette = () =>
  import("@/components/shell/CommandPalette").then((m) => ({ default: m.CommandPalette }));
const loadShortcutsDialog = () =>
  import("@/components/shell/ShortcutsDialog").then((m) => ({ default: m.ShortcutsDialog }));
const loadOnboardingWizard = () =>
  import("@/components/shell/OnboardingWizard").then((m) => ({ default: m.OnboardingWizard }));

const MonitorPage = React.lazy(loadMonitorPage);
const ModulesPage = React.lazy(loadModulesPage);
const SettingsPage = React.lazy(loadSettingsPage);
const CommandPalette = React.lazy(loadCommandPalette);
const ShortcutsDialog = React.lazy(loadShortcutsDialog);
const OnboardingWizard = React.lazy(loadOnboardingWizard);

function TabFallback() {
  return (
    <div className="flex h-full w-full flex-col gap-4 p-6 animate-pulse">
      <div className="h-6 w-48 rounded-lg bg-subtle" />
      <div className="h-32 w-full rounded-xl bg-surface border border-line" />
      <div className="flex-1 w-full rounded-xl bg-surface border border-line" />
    </div>
  );
}

function BootSkeleton() {
  return (
    <div className="flex min-h-0 flex-1 overflow-hidden">
      <div className="w-[180px] shrink-0 border-r border-line bg-chrome p-3 flex flex-col gap-2">
        <div className="h-8 w-full rounded-lg bg-subtle/80 animate-pulse" />
        <div className="h-8 w-full rounded-lg bg-subtle/60 animate-pulse" />
        <div className="h-8 w-full rounded-lg bg-subtle/50 animate-pulse" />
        <div className="mt-auto h-8 w-full rounded-lg bg-subtle/50 animate-pulse" />
      </div>
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden bg-canvas">
        <div className="flex-1 px-6 py-5">
          <div className="mx-auto flex max-w-[1040px] flex-col gap-4">
            <div className="h-44 rounded-2xl border border-line bg-surface p-5 flex flex-col gap-4">
              <div className="h-5 w-32 rounded bg-subtle animate-pulse" />
              <div className="h-10 w-full rounded-xl bg-subtle/70 animate-pulse" />
              <div className="h-4 w-64 rounded bg-subtle/60 animate-pulse" />
            </div>
            <div className="h-52 rounded-2xl border border-line bg-surface p-5 flex flex-col gap-3">
              <div className="h-4 w-24 rounded bg-subtle animate-pulse" />
              <div className="h-10 w-full rounded-lg bg-subtle/50 animate-pulse" />
              <div className="h-10 w-full rounded-lg bg-subtle/40 animate-pulse" />
            </div>
          </div>
        </div>
        <div className="h-7 shrink-0 border-t border-line bg-chrome px-3 flex items-center gap-3">
          <div className="h-3 w-20 rounded bg-subtle/80 animate-pulse" />
          <div className="h-3 w-16 rounded bg-subtle/70 animate-pulse" />
          <div className="h-3 w-24 rounded bg-subtle/60 animate-pulse" />
        </div>
      </div>
    </div>
  );
}

export function App() {
  const ready = useWorkbenchStore((s) => s.ready);
  const bootError = useWorkbenchStore((s) => s.bootError);
  const bootstrap = useWorkbenchStore((s) => s.bootstrap);
  const activeTab = useWorkbenchStore((s) => s.activeTab);
  const effectiveTheme = useWorkbenchStore((s) => s.effectiveTheme);
  const setTab = useWorkbenchStore((s) => s.setTab);
  const setCommandOpen = useWorkbenchStore((s) => s.setCommandOpen);
  const setShortcutsOpen = useWorkbenchStore((s) => s.setShortcutsOpen);
  const setOnboardingOpen = useWorkbenchStore((s) => s.setOnboardingOpen);
  const completeOnboarding = useWorkbenchStore((s) => s.completeOnboarding);
  const commandOpen = useWorkbenchStore((s) => s.commandOpen);
  const shortcutsOpen = useWorkbenchStore((s) => s.shortcutsOpen);
  const onboardingOpen = useWorkbenchStore((s) => s.onboardingOpen);
  const settings = useWorkbenchStore((s) => s.settings);
  const health = useWorkbenchStore((s) => s.health);
  const healthLoading = useWorkbenchStore((s) => s.healthLoading);
  const harnessAccounts = useWorkbenchStore((s) => s.harnessAccounts);
  const projectsLoading = useWorkbenchStore((s) => s.projectsLoading);
  const projectsCount = useWorkbenchStore((s) => s.projects.length);
  const zoomIn = useWorkbenchStore((s) => s.zoomIn);
  const zoomOut = useWorkbenchStore((s) => s.zoomOut);
  const resetZoom = useWorkbenchStore((s) => s.resetZoom);

  // Lazy-mount primary tabs once visited and keep alive so drafts/forms/scroll never reset on tab switch
  const [visitedTabs, setVisitedTabs] = React.useState<Set<NavTab>>(() => new Set(["deck"]));
  const [mountedCommand, setMountedCommand] = React.useState(false);
  const [mountedShortcuts, setMountedShortcuts] = React.useState(false);
  const [mountedOnboarding, setMountedOnboarding] = React.useState(false);
  const [bootstrapProgress, setBootstrapProgress] = React.useState<BootstrapProgress | null>(null);
  const onboardingEvaluatedRef = React.useRef(false);
  const sawBootstrapRef = React.useRef(false);

  // Subscribe to first-run zero-Python runtime bootstrap events (only active on fresh installer machines)
  React.useEffect(() => {
    const plat = getPlatform();
    const handleProg = (prog: BootstrapProgress) => {
      if (prog.needsBootstrap) {
        sawBootstrapRef.current = true;
      }
      setBootstrapProgress(prog);
      if (prog.phase === "ready" && sawBootstrapRef.current && !useWorkbenchStore.getState().ready) {
        sawBootstrapRef.current = false;
        void useWorkbenchStore.getState().bootstrap();
      }
    };
    const unlisten = plat.onBootstrapProgress?.(handleProg);
    void plat.getBootstrapStatus?.().then(handleProg).catch(() => {});
    return () => {
      unlisten?.();
    };
  }, []);

  const handleRetryBootstrap = React.useCallback(async (proxyUrl?: string) => {
    const plat = getPlatform();
    if (!plat.retryBootstrap) {
      window.location.reload();
      return;
    }
    sawBootstrapRef.current = true;
    await plat.retryBootstrap(proxyUrl);
  }, []);

  const showBootstrapScreen = Boolean(
    !ready && bootstrapProgress && bootstrapProgress.needsBootstrap && bootstrapProgress.phase !== "ready"
  );

  React.useEffect(() => {
    if (commandOpen) setMountedCommand(true);
  }, [commandOpen]);
  React.useEffect(() => {
    if (shortcutsOpen) setMountedShortcuts(true);
  }, [shortcutsOpen]);
  React.useEffect(() => {
    if (onboardingOpen) setMountedOnboarding(true);
  }, [onboardingOpen]);

  // Smart non-intrusive first-run onboarding check: silently skip for returning configured users
  React.useEffect(() => {
    if (!ready || onboardingEvaluatedRef.current) return;
    const decision = evaluateOnboardingTrigger({
      settings,
      health,
      healthLoading,
      harnessAccounts,
      projectsLoading,
      projectsCount,
    });
    if (decision === "wait") return;
    onboardingEvaluatedRef.current = true;
    if (decision === "auto_complete") {
      void completeOnboarding();
    } else if (decision === "show") {
      setOnboardingOpen(true);
    }
  }, [
    ready,
    settings,
    health,
    healthLoading,
    harnessAccounts,
    projectsLoading,
    projectsCount,
    completeOnboarding,
    setOnboardingOpen,
  ]);

  // Idle-prefetch primary secondary views shortly after first paint so tab switching feels instant
  React.useEffect(() => {
    if (!ready) return;
    const timer = window.setTimeout(() => {
      void loadMonitorPage();
      void loadSettingsPage();
    }, 600);
    return () => window.clearTimeout(timer);
  }, [ready]);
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
          else window.dispatchEvent(new CustomEvent("subflow:monitor-save"));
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
        <div className="flex h-full w-full flex-col overflow-hidden bg-canvas text-ink">
          <Titlebar />

          {showBootstrapScreen && bootstrapProgress ? (
            <RuntimeBootstrapScreen progress={bootstrapProgress} onRetry={handleRetryBootstrap} />
          ) : bootError ? (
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
            <BootSkeleton />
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
                      <React.Suspense fallback={<TabFallback />}>
                        <MonitorPage />
                      </React.Suspense>
                    </div>
                  ) : null}
                  {visitedTabs.has("modules") ? (
                    <div
                      className={activeTab === "modules" ? "sf-tab-enter h-full w-full overflow-hidden" : "hidden"}
                      aria-hidden={activeTab !== "modules"}
                    >
                      <React.Suspense fallback={<TabFallback />}>
                        <ModulesPage />
                      </React.Suspense>
                    </div>
                  ) : null}
                  {visitedTabs.has("settings") ? (
                    <div
                      className={activeTab === "settings" ? "sf-tab-enter h-full w-full overflow-hidden" : "hidden"}
                      aria-hidden={activeTab !== "settings"}
                    >
                      <React.Suspense fallback={<TabFallback />}>
                        <SettingsPage />
                      </React.Suspense>
                    </div>
                  ) : null}
                </main>

                <TelemetryBar />
              </div>
            </div>
          )}

          {mountedCommand ? (
            <React.Suspense fallback={null}>
              <CommandPalette />
            </React.Suspense>
          ) : null}
          {mountedShortcuts ? (
            <React.Suspense fallback={null}>
              <ShortcutsDialog />
            </React.Suspense>
          ) : null}
          {mountedOnboarding ? (
            <React.Suspense fallback={null}>
              <OnboardingWizard />
            </React.Suspense>
          ) : null}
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
