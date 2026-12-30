import * as React from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  AlertTriangle,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Download,
  FolderKanban,
  Redo2,
  Replace,
  Save,
  Undo2,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { SegmentedControl } from "@/components/ui/segmented-control";
import type { ProjectSummary } from "@/lib/types";
import { basename, pickBurnVideoPath } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";
import { ExportSubtitleDialog } from "./monitor/ExportSubtitleDialog";
import { ExternalToolsBar } from "./monitor/ExternalToolsBar";
import { ProjectSidebar } from "./monitor/ProjectSidebar";
import { SubtitleCueTable } from "./monitor/SubtitleCueTable";

const ArtifactStudio = React.lazy(() =>
  import("./monitor/ArtifactStudio").then((m) => ({ default: m.ArtifactStudio }))
);

export function MonitorPage() {
  const api = useWorkbenchStore((s) => s.api);
  const projects = useWorkbenchStore((s) => s.projects);
  const refreshJobs = useWorkbenchStore((s) => s.refreshJobs);
  const setTab = useWorkbenchStore((s) => s.setTab);
  const requestUnsavedGuard = useWorkbenchStore((s) => s.requestUnsavedGuard);

  const project = useMonitorStore((s) => s.selectedProject);
  const openProject = useMonitorStore((s) => s.openProject);
  const syncProjectSummary = useMonitorStore((s) => s.syncProjectSummary);
  const doc = useMonitorStore((s) => s.doc);
  const docSaving = useMonitorStore((s) => s.docSaving);
  const activeView = useMonitorStore((s) => s.activeView);
  const setActiveView = useMonitorStore((s) => s.setActiveView);
  const cues = useMonitorStore((s) => s.cues);
  const dirtyCount = useMonitorStore((s) => s.dirtyCount());
  const undoStack = useMonitorStore((s) => s.undoStack);
  const redoStack = useMonitorStore((s) => s.redoStack);
  const undo = useMonitorStore((s) => s.undo);
  const redo = useMonitorStore((s) => s.redo);
  const saveSubtitles = useMonitorStore((s) => s.saveSubtitles);

  const [projectDrawerOpen, setProjectDrawerOpen] = React.useState(false);
  const [showReplace, setShowReplace] = React.useState(false);
  const [exportOpen, setExportOpen] = React.useState(false);
  const [assGuardOpen, setAssGuardOpen] = React.useState(false);

  // Keep project metadata synced & auto-open first project on initial Monitor entry
  React.useEffect(() => {
    syncProjectSummary(projects);
  }, [projects, syncProjectSummary]);

  React.useEffect(() => {
    if (!project && projects.length > 0) {
      void openProject(projects[0]);
    }
  }, [project, projects, openProject]);

  // Esc closes floating project drawer; Ctrl+H toggles Find/Replace when Monitor tab is active
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && projectDrawerOpen) {
        setProjectDrawerOpen(false);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "h") {
        if (useWorkbenchStore.getState().activeTab !== "monitor") return;
        e.preventDefault();
        setActiveView("subtitles");
        setShowReplace((s) => !s);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setActiveView, projectDrawerOpen]);

  const coarseCount = React.useMemo(() => cues.filter((c) => c.coarse).length, [cues]);

  const switchProjectGuarded = React.useCallback(
    (target: ProjectSummary) => {
      if (project?.path === target.path) return;
      const mon = useMonitorStore.getState();
      const dirtyCues = mon.dirtyCount();
      const artDirty = mon.isArtifactDirty();
      if (dirtyCues > 0 || artDirty) {
        const parts: string[] = [];
        if (dirtyCues > 0) parts.push(`${dirtyCues} 条字幕修改`);
        if (artDirty) parts.push(`附属文件「${mon.artifactDoc?.name || ""}」的修改`);
        requestUnsavedGuard({
          title: "切换项目前是否保存更改？",
          description: `当前项目「${project?.name || ""}」仍有 ${parts.join(" 和 ")} 尚未保存。`,
          saveLabel: "保存并切换",
          discardLabel: "放弃并切换",
          onSave: async () => {
            let ok = true;
            if (dirtyCues > 0) ok = (await mon.saveSubtitles(true)) && ok;
            if (ok && artDirty) ok = (await mon.saveArtifact()) && ok;
            return ok;
          },
          onDiscard: () => void openProject(target),
        });
        return;
      }
      void openProject(target);
    },
    [project, openProject, requestUnsavedGuard]
  );

  const curProjectIdx = project ? projects.findIndex((p) => p.path === project.path) : -1;
  const stepProject = (delta: -1 | 1) => {
    if (projects.length <= 1) return;
    const base = curProjectIdx >= 0 ? curProjectIdx : 0;
    const nextIdx = (base + delta + projects.length) % projects.length;
    switchProjectGuarded(projects[nextIdx]);
  };

  const handleSaveClick = React.useCallback(() => {
    if (!doc?.editable || docSaving || dirtyCount === 0) return;
    if (doc.ass_modified_externally) {
      setAssGuardOpen(true);
      return;
    }
    void saveSubtitles(true);
  }, [doc, docSaving, dirtyCount, saveSubtitles]);

  React.useEffect(() => {
    const onSaveEvent = () => handleSaveClick();
    window.addEventListener("subflow:monitor-save", onSaveEvent);
    return () => window.removeEventListener("subflow:monitor-save", onSaveEvent);
  }, [handleSaveClick]);

  const submitFollowup = async (cmd: "proofread" | "burn") => {
    if (!api || !project) return;
    try {
      if (cmd === "proofread") {
        const jPath = project.primary_beautified || doc?.path;
        if (!jPath) return;
        await api.submitJob("proofread", { json: jPath }, {});
        toast.success("已提交独立校对任务");
      } else {
        const video = pickBurnVideoPath(
          project.artifacts?.videos || doc?.videos,
          project.primary_video || doc?.videos?.[0]?.path
        );
        const ass = doc?.ass_path || project.artifacts?.ass_files?.[0];
        if (!video || !ass) {
          toast.warning("缺少视频或双语 ASS 文件，无法硬压");
          return;
        }
        await api.submitJob("burn", { video, subtitle: ass }, {});
        toast.success("已提交视频硬压任务");
      }
      await refreshJobs();
      setTab("deck");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="@container relative flex h-full min-h-0 flex-col overflow-hidden">
      {/* Tier 1: 100% Full-Width Studio Header + Liquid Glass Project Gallery Switcher */}
      <div className="shrink-0 border-b border-line bg-surface/45 px-5 py-2.5">
        <div className="mx-auto flex max-w-[1260px] flex-wrap items-center justify-between gap-3">
          {/* Left: Floating Project Switcher Trigger + Prev/Next + Compact Stats */}
          <div className="flex items-center gap-2 min-w-0 flex-1">
            <button
              type="button"
              data-project-drawer-trigger="true"
              onClick={() => setProjectDrawerOpen(true)}
              title="打开项目画廊切换或右键管理项目"
              className="sf-glass-btn-glass inline-flex h-9 min-w-0 max-w-[360px] items-center gap-2 rounded-xl px-3 text-left transition-all hover:border-accent/40 cursor-pointer select-none"
            >
              <FolderKanban className="size-4 shrink-0 text-accent" />
              <span className="truncate text-[13.5px] font-semibold tracking-[-0.015em] text-ink">
                {project?.name || "选择烤肉项目"}
              </span>
              <span className="rounded-full bg-subtle px-1.5 py-0.5 font-mono text-[10.5px] font-medium text-ink-muted leading-none shrink-0 tabular-nums">
                {projects.length}
              </span>
              <ChevronDown className="size-3.5 shrink-0 text-ink-subtle" />
            </button>

            {projects.length > 1 ? (
              <div className="hidden sm:inline-flex items-center rounded-lg border border-line bg-surface/65 p-0.5 shrink-0">
                <button
                  type="button"
                  onClick={() => stepProject(-1)}
                  title="上一个项目"
                  aria-label="上一个项目"
                  className="inline-flex size-6.5 items-center justify-center rounded-md text-ink-muted hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
                >
                  <ChevronLeft className="size-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => stepProject(1)}
                  title="下一个项目"
                  aria-label="下一个项目"
                  className="inline-flex size-6.5 items-center justify-center rounded-md text-ink-muted hover:bg-subtle hover:text-ink transition-colors cursor-pointer"
                >
                  <ChevronRight className="size-3.5" />
                </button>
              </div>
            ) : null}

            <div className="hidden xl:flex items-center gap-1.5 text-[11.5px] text-ink-muted whitespace-nowrap overflow-hidden pl-1">
              <span>
                {doc
                  ? `${doc.editable ? "可编辑" : "只读"} · ${doc.source_lang} → ${doc.target_lang}`
                  : "等待加载"}
              </span>
              <span className="text-line-strong">·</span>
              <span className="font-mono tabular-nums">
                {cues.length} 条 · 已改 {dirtyCount}
                {coarseCount > 0 ? ` · 粗轴 ${coarseCount}` : ""}
              </span>
            </div>
          </div>

          {/* Right: View Switcher + Edit/Save Controls */}
          <div className="flex flex-wrap items-center gap-1.5 shrink-0">
            <SegmentedControl
              id="monitor-view"
              size="sm"
              value={activeView}
              onChange={(k) => setActiveView(k as "subtitles" | "artifacts")}
              items={[
                { key: "subtitles", label: "双语字幕质检" },
                { key: "artifacts", label: "词表与附属文件" },
              ]}
            />

            {activeView === "subtitles" ? (
              <>
                <span className="mx-0.5 hidden @[520px]:inline-block h-4 w-px bg-line-strong/70" />

                <Button
                  variant="outline"
                  size="xs"
                  disabled={!doc?.path}
                  title="按分发平台与排版需求导出 VTT / SRT / TXT / Markdown（带格式说明与预览）"
                  onClick={() => setExportOpen(true)}
                >
                  <Download className="size-3.5" />
                  <span className="hidden @[960px]:inline">多格式导出</span>
                </Button>

                <Button
                  variant={showReplace ? "tonal" : "outline"}
                  size="xs"
                  title="查找替换 (Ctrl+H)"
                  onClick={() => setShowReplace((s) => !s)}
                >
                  <Replace className="size-3.5" />
                  <span className="hidden @[900px]:inline">查找替换</span>
                </Button>
                <Button
                  variant="ghost"
                  size="iconSm"
                  aria-label="撤销"
                  disabled={undoStack.length === 0}
                  title="撤销 (Ctrl+Z)"
                  onClick={undo}
                >
                  <Undo2 className="size-3.5" />
                </Button>
                <Button
                  variant="ghost"
                  size="iconSm"
                  aria-label="重做"
                  disabled={redoStack.length === 0}
                  title="重做 (Ctrl+Y)"
                  onClick={redo}
                >
                  <Redo2 className="size-3.5" />
                </Button>
                <Button
                  variant="primary"
                  size="xs"
                  disabled={!doc?.editable || docSaving || dirtyCount === 0}
                  onClick={handleSaveClick}
                >
                  <Save className="size-3.5" />
                  {dirtyCount > 0 ? `保存重导 (${dirtyCount})` : "保存并重导"}
                </Button>
              </>
            ) : null}
          </div>
        </div>
      </div>

      {/* Tier 2: Integrated Full-Width Borderless Studio Handoff Strip */}
      <ExternalToolsBar
        project={project}
        doc={doc}
        onSubmitFollowup={(cmd) => void submitFollowup(cmd)}
      />

      {/* Tier 3: 100% Full-Width Editorial Subtitle QC / Artifact Workspace */}
      <div className="min-h-0 flex-1 overflow-hidden">
        {activeView === "subtitles" ? (
          <div key="monitor-subtitles" className="sf-tab-enter h-full w-full overflow-hidden">
            <SubtitleCueTable showReplace={showReplace} onCloseReplace={() => setShowReplace(false)} />
          </div>
        ) : (
          <div key="monitor-artifacts" className="sf-tab-enter mx-auto h-full max-w-[1260px] px-5 py-4">
            <React.Suspense
              fallback={
                <div className="sf-glass-card flex h-full items-center justify-center rounded-2xl text-xs text-ink-subtle">
                  正在加载文档预览...
                </div>
              }
            >
              <ArtifactStudio />
            </React.Suspense>
          </div>
        )}
      </div>

      {/* Floating Liquid Glass Project Gallery Drawer (spring slide-in from left, matching Deck console!) */}
      <AnimatePresence>
        {projectDrawerOpen ? (
          <div className="absolute inset-0 z-40 flex overflow-hidden">
            <motion.div
              key="project-drawer-scrim"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.16 }}
              aria-hidden="true"
              onClick={() => setProjectDrawerOpen(false)}
              className="absolute inset-0 bg-slate-950/20 dark:bg-black/52"
            />
            <motion.aside
              key="project-drawer-sheet"
              data-project-drawer="true"
              initial={{ x: "-100%", opacity: 0.8 }}
              animate={{
                x: 0,
                opacity: 1,
                transition: { type: "spring", stiffness: 460, damping: 40, mass: 0.75 },
              }}
              exit={{
                x: "-100%",
                opacity: 0.45,
                transition: { duration: 0.16, ease: [0.32, 0.72, 0, 1] },
              }}
              className="sf-glass-overlay will-change-transform relative z-10 m-3 flex w-[348px] max-w-[calc(100%-1.5rem)] flex-col overflow-hidden rounded-2xl border border-line-strong shadow-[var(--shadow-modal)]"
            >
              <ProjectSidebar onClose={() => setProjectDrawerOpen(false)} />
            </motion.aside>
          </div>
        ) : null}
      </AnimatePresence>

      {/* Guided Multi-Format Export Dialog */}
      <ExportSubtitleDialog
        open={exportOpen}
        onOpenChange={setExportOpen}
        doc={doc}
        dirtyCount={dirtyCount}
        cueCount={cues.length}
      />

      {/* External ASS Overwrite Protection Dialog */}
      <Dialog open={assGuardOpen} onOpenChange={setAssGuardOpen}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <AlertTriangle className="size-4 text-warn" />
              外部 ASS 字幕存在更新
            </DialogTitle>
            <DialogDescription className="pt-1 leading-relaxed">
              检测到 <span className="font-mono text-ink">{basename(doc?.ass_path || "")}</span> 在上次保存 JSON 之后被
              Aegisub 或其它工具修改过。重新导出 ASS 将覆盖外部精修的时间轴或特效。
            </DialogDescription>
          </DialogHeader>
          <div className="mt-4 flex flex-wrap justify-end gap-2">
            <Button variant="ghost" size="sm" onClick={() => setAssGuardOpen(false)}>
              取消
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                setAssGuardOpen(false);
                void saveSubtitles(false);
              }}
            >
              仅存 JSON（保留外部 ASS）
            </Button>
            <Button
              variant="danger"
              size="sm"
              onClick={() => {
                setAssGuardOpen(false);
                void saveSubtitles(true);
              }}
            >
              覆盖并重导 ASS
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
