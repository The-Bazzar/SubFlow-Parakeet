import * as React from "react";
import { Panel, PanelGroup, PanelResizeHandle } from "react-resizable-panels";
import { AlertTriangle, Download, Redo2, Replace, Save, Undo2 } from "lucide-react";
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
  const refreshJobs = useWorkbenchStore((s) => s.refreshJobs);
  const setTab = useWorkbenchStore((s) => s.setTab);

  const project = useMonitorStore((s) => s.selectedProject);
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

  const [showReplace, setShowReplace] = React.useState(false);
  const [exportOpen, setExportOpen] = React.useState(false);
  const [assGuardOpen, setAssGuardOpen] = React.useState(false);

  // Listen for Ctrl+H inside MonitorPage ONLY when Monitor tab is active
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "h") {
        if (useWorkbenchStore.getState().activeTab !== "monitor") return;
        e.preventDefault();
        setActiveView("subtitles");
        setShowReplace((s) => !s);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [setActiveView]);

  const coarseCount = React.useMemo(() => cues.filter((c) => c.coarse).length, [cues]);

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
    <div className="h-full overflow-hidden">
      <PanelGroup direction="horizontal" autoSaveId="subflow-v4-monitor-h">
        <Panel defaultSize={22} minSize={16} maxSize={32}>
          <ProjectSidebar />
        </Panel>

        <PanelResizeHandle className="w-[3px] bg-line hover:bg-accent/55 transition-colors cursor-col-resize" />

        <Panel defaultSize={78} minSize={54}>
          <div className="@container flex h-full min-h-0 flex-col gap-3 overflow-hidden bg-canvas px-5 py-3.5">
            {/* Compact Studio Header */}
            <div className="flex flex-col @[780px]:flex-row @[780px]:items-center justify-between gap-2.5 shrink-0 min-w-0">
              <div className="min-w-0 flex-1">
                <h1
                  title={project?.name || ""}
                  className="truncate text-[16.5px] font-semibold tracking-tight text-ink"
                >
                  {project?.name || "请在左侧选择烤肉项目"}
                </h1>
                <div className="mt-0.5 flex items-center gap-2 text-[12px] text-ink-muted whitespace-nowrap overflow-hidden">
                  <span className="shrink-0">
                    {doc
                      ? `${doc.editable ? "可编辑" : "只读预览"} · ${doc.source_lang} → ${doc.target_lang}`
                      : "等待加载项目字幕"}
                  </span>
                  <span className="text-line-strong">·</span>
                  <span className="font-mono tabular-nums truncate">
                    {cues.length} 条字幕 · 已改 {dirtyCount}
                    {coarseCount > 0 ? ` · 粗轴 ${coarseCount}` : ""}
                  </span>
                </div>
              </div>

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
                    <span className="mx-0.5 hidden @[520px]:inline-block h-4 w-px bg-line-strong" />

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

            {/* External Professional Tool Handoff Strip + External ASS Guard Banner */}
            <ExternalToolsBar
              project={project}
              doc={doc}
              onSubmitFollowup={(cmd) => void submitFollowup(cmd)}
            />

            {/* 100% Focused Text QC / Artifact Workspace */}
            <div className="min-h-0 flex-1 overflow-hidden">
              {activeView === "subtitles" ? (
                <SubtitleCueTable showReplace={showReplace} onCloseReplace={() => setShowReplace(false)} />
              ) : (
                <React.Suspense
                  fallback={
                    <div className="flex h-full items-center justify-center rounded-xl border border-line bg-surface text-xs text-ink-subtle">
                      正在加载文档预览...
                    </div>
                  }
                >
                  <ArtifactStudio />
                </React.Suspense>
              )}
            </div>
          </div>
        </Panel>
      </PanelGroup>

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
