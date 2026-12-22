import * as React from "react";
import { Panel, PanelGroup, PanelResizeHandle } from "react-resizable-panels";
import {
  AudioLines,
  FileCheck2,
  Film,
  FolderOpen,
  Redo2,
  Replace,
  Save,
  Undo2,
} from "lucide-react";
import { toast } from "sonner";
import { VideoPreviewPlayer } from "@/components/media/VideoPreviewPlayer";
import { WaveformTimeline } from "@/components/media/WaveformTimeline";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { getPlatform } from "@/lib/platform";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";
import { ArtifactStudio } from "./monitor/ArtifactStudio";
import { ProjectSidebar } from "./monitor/ProjectSidebar";
import { SubtitleCueTable } from "./monitor/SubtitleCueTable";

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
  const [showWaveform, setShowWaveform] = React.useState(true);
  const [compactHeight, setCompactHeight] = React.useState(false);

  // Detect compact viewport height (e.g. 960x620 min window or 125%+ zoom) so video never collapses
  React.useEffect(() => {
    const check = () => setCompactHeight(window.innerHeight < 710);
    check();
    window.addEventListener("resize", check);
    return () => window.removeEventListener("resize", check);
  }, []);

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

  const submitFollowup = async (cmd: "proofread" | "burn") => {
    if (!api || !project) return;
    try {
      if (cmd === "proofread") {
        const jPath = project.primary_beautified || doc?.path;
        if (!jPath) return;
        await api.submitJob("proofread", { json: jPath }, {});
        toast.success("已提交独立校对任务");
      } else {
        const video = project.primary_video || project.artifacts?.videos?.[0]?.path || doc?.videos?.[0]?.path;
        const ass = project.artifacts?.ass_files?.[0];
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
        <Panel defaultSize={21} minSize={15} maxSize={32}>
          <ProjectSidebar />
        </Panel>

        <PanelResizeHandle className="w-[3px] bg-line hover:bg-accent/60 transition-colors cursor-col-resize" />

        <Panel defaultSize={79} minSize={52}>
          <div className="flex h-full min-h-0 flex-col gap-2.5 overflow-hidden bg-canvas/50 px-4 py-3">
            {/* Compact Single-Row Studio Header */}
            <div className="flex items-center justify-between gap-2 shrink-0 min-w-0">
              <div className="min-w-0 flex-1">
                <h1 className="truncate text-[16px] font-bold tracking-tight text-ink">
                  {project?.name || "请在左侧选择烤肉项目"}
                </h1>
                <div className="flex items-center gap-1.5 text-[11.5px] text-ink-muted whitespace-nowrap overflow-hidden">
                  <span className="shrink-0">
                    {doc
                      ? `${doc.editable ? "可编辑" : "只读预览"} · ${doc.source_lang} → ${doc.target_lang}`
                      : "等待加载项目字幕"}
                  </span>
                  <span className="shrink-0">·</span>
                  <span className="font-mono tabular-nums truncate">
                    {cues.length} 条 · 已改 {dirtyCount} · 粗轴 {coarseCount}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-1 shrink-0">
                <Button
                  variant={showReplace ? "tonal" : "outline"}
                  size="xs"
                  title="查找替换 (Ctrl+H)"
                  disabled={activeView !== "subtitles"}
                  onClick={() => setShowReplace((s) => !s)}
                >
                  <Replace className="size-3.5" />
                  <span className="hidden xl:inline">查找替换</span>
                </Button>
                <Button
                  variant="outline"
                  size="xs"
                  title="提交独立校对"
                  disabled={!project?.primary_beautified}
                  onClick={() => void submitFollowup("proofread")}
                >
                  <FileCheck2 className="size-3.5" />
                  <span className="hidden xl:inline">独立校对</span>
                </Button>
                <Button
                  variant="outline"
                  size="xs"
                  title="提交视频字幕硬压"
                  disabled={!project?.primary_video || !project?.artifacts?.ass_files?.length}
                  onClick={() => void submitFollowup("burn")}
                >
                  <Film className="size-3.5" />
                  <span className="hidden xl:inline">字幕硬压</span>
                </Button>
                <Button variant="ghost" size="iconSm" disabled={undoStack.length === 0} title="撤销 (Ctrl+Z)" onClick={undo}>
                  <Undo2 className="size-3.5" />
                </Button>
                <Button variant="ghost" size="iconSm" disabled={redoStack.length === 0} title="重做 (Ctrl+Y)" onClick={redo}>
                  <Redo2 className="size-3.5" />
                </Button>
                <Button
                  variant="ghost"
                  size="iconSm"
                  disabled={!project?.path}
                  title="打开项目目录"
                  onClick={() => project?.path && void getPlatform().openInExplorer(project.path)}
                >
                  <FolderOpen className="size-3.5" />
                </Button>
                <Button
                  variant="primary"
                  size="xs"
                  disabled={!doc?.editable || docSaving || dirtyCount === 0}
                  onClick={() => void saveSubtitles(true)}
                >
                  <Save className="size-3.5" />
                  {dirtyCount > 0 ? `保存重导 (${dirtyCount})` : "保存并重导"}
                </Button>
              </div>
            </div>

            {/* View Switcher + Compact Waveform Toggle */}
            <div className="flex items-center justify-between gap-2 shrink-0">
              <SegmentedControl
                id="monitor-view"
                size="sm"
                value={activeView}
                onChange={(k) => setActiveView(k as "subtitles" | "artifacts")}
                items={[
                  { key: "subtitles", label: "双语字幕与波形审校" },
                  { key: "artifacts", label: "词表与附属文件" },
                ]}
              />

              {activeView === "subtitles" ? (
                <Button
                  variant={showWaveform ? "tonal" : "outline"}
                  size="xs"
                  onClick={() => setShowWaveform((v) => !v)}
                  title="收起或展开音频波形时间轴，为视频预览腾出更多空间"
                >
                  <AudioLines className="size-3.5" />
                  {showWaveform ? "收起波形轴" : "展开波形轴"}
                </Button>
              ) : null}
            </div>

            {/* Active Workspace Body */}
            <div className="min-h-0 flex-1 overflow-hidden">
              {activeView === "subtitles" ? (
                <PanelGroup direction="vertical" autoSaveId="subflow-v4-monitor-v2">
                  <Panel defaultSize={compactHeight ? 54 : 50} minSize={compactHeight ? 42 : 30} maxSize={72}>
                    <div className="flex h-full min-h-0 flex-col gap-1.5 pb-1 overflow-hidden">
                      <div className="min-h-[104px] flex-1 overflow-hidden">
                        <VideoPreviewPlayer />
                      </div>
                      {showWaveform ? <WaveformTimeline compact={compactHeight} /> : null}
                    </div>
                  </Panel>

                  <PanelResizeHandle className="h-[5px] flex items-center justify-center cursor-row-resize group">
                    <span className="h-1 w-12 rounded-full bg-line-strong group-hover:bg-accent transition-colors" />
                  </PanelResizeHandle>

                  <Panel defaultSize={compactHeight ? 46 : 52} minSize={24}>
                    <div className="h-full pt-0.5">
                      <SubtitleCueTable showReplace={showReplace} onCloseReplace={() => setShowReplace(false)} />
                    </div>
                  </Panel>
                </PanelGroup>
              ) : (
                <ArtifactStudio />
              )}
            </div>
          </div>
        </Panel>
      </PanelGroup>
    </div>
  );
}
