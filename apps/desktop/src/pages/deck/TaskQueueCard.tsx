import * as React from "react";
import { AnimatePresence, LayoutGroup, motion } from "framer-motion";
import {
  Activity,
  Clapperboard,
  FolderOpen,
  Maximize2,
  Minimize2,
  RotateCw,
  Search,
  Square,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { getPlatform } from "@/lib/platform";
import type { JobProgress, JobRecord } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";
import { LiveLogDrawer } from "./LiveLogDrawer";
import { StageProgressPanel } from "./StageProgressPanel";
import { TelemetryPanel } from "./TelemetryPanel";

function statusMeta(status: JobRecord["status"]): {
  label: string;
  dot: string;
  text: string;
} {
  switch (status) {
    case "running":
      return {
        label: "运行中",
        dot: "bg-accent animate-pulse shadow-[0_0_6px_var(--accent-glow)]",
        text: "text-accent-ink",
      };
    case "stopping":
      return { label: "停止中", dot: "bg-warn animate-pulse", text: "text-warn" };
    case "queued":
      return { label: "排队中", dot: "bg-ink-subtle/60", text: "text-ink-muted" };
    case "succeeded":
      return { label: "已完成", dot: "bg-ok", text: "text-ok" };
    case "failed":
      return { label: "失败", dot: "bg-danger", text: "text-danger" };
    default:
      return { label: "已停止", dot: "bg-ink-subtle/50", text: "text-ink-subtle" };
  }
}

interface TaskQueueCardProps {
  inspectorOpen: boolean;
  onInspectorOpenChange: (open: boolean) => void;
  inspectorTab: "logs" | "telemetry";
  onInspectorTabChange: (tab: "logs" | "telemetry") => void;
}

const NON_MEDIA_COMMANDS = new Set(["init", "setup-asr", "setup-mfa", "doctor"]);

/** Narrow subscriber so only failed rows read their own logs for diagnosis without waking healthy rows. */
const FailedStageProgressBridge = React.memo(function FailedStageProgressBridge({
  jobId,
  progress,
  jobError,
}: {
  jobId: string;
  progress?: JobProgress;
  jobError?: string | null;
}) {
  const logLines = useWorkbenchStore((s) => s.logsByJob[jobId]);
  return (
    <StageProgressPanel
      flat
      progress={progress}
      jobStatus="failed"
      jobError={jobError}
      logLines={logLines}
    />
  );
});

interface TaskRowProps {
  job: JobRecord;
  prog?: JobProgress;
  isSelected: boolean;
  onSelect: (jobId: string) => void;
  onOpenMonitor: (job: JobRecord) => void;
  onOpenLogs: (jobId: string) => void;
  onStop: (jobId: string) => void;
  onRetry: (jobId: string) => void;
  onDelete: (jobId: string) => void;
}

const TaskRow = React.memo(function TaskRow({
  job,
  prog,
  isSelected,
  onSelect,
  onOpenMonitor,
  onOpenLogs,
  onStop,
  onRetry,
  onDelete,
}: TaskRowProps) {
  const meta = statusMeta(job.status);
  const isRunning = job.status === "running" || job.status === "stopping";
  const isExpanded = isSelected || isRunning;
  const pct = Math.max(0, Math.min(100, Number(prog?.overall_percent || 0)));
  const timeStr = (job.created_at || "").replace("T", " ").slice(5, 16);
  const jobCanReview = !NON_MEDIA_COMMANDS.has(job.command);
  const jobCanStop = ["running", "queued", "stopping"].includes(job.status);
  const isJobStopping = job.status === "stopping";

  // Lazy-mount StageProgressPanel only while expanded (keep mounted 240ms during smooth collapse)
  const [mountStages, setMountStages] = React.useState(isExpanded);
  React.useEffect(() => {
    if (isExpanded) {
      setMountStages(true);
      return;
    }
    const timer = window.setTimeout(() => setMountStages(false), 240);
    return () => window.clearTimeout(timer);
  }, [isExpanded]);

  return (
    <div
      data-job-row={job.id}
      className={cn(
        "group relative transition-colors",
        isSelected ? "bg-accent-soft/28" : "hover:bg-subtle/40"
      )}
    >
      {isSelected ? (
        <span className="pointer-events-none absolute left-0 top-2.5 bottom-2.5 w-[3px] rounded-r bg-accent shadow-[0_0_8px_var(--accent-glow)]" />
      ) : null}

      {/* Primary Row (Click to select & expand inline stages; Double-click to open Monitor) */}
      <div
        onClick={() => onSelect(job.id)}
        onDoubleClick={() => onOpenMonitor(job)}
        className="flex items-center justify-between gap-4 px-5 py-3.5 cursor-pointer select-none"
      >
        {/* Left: Status Dot + Clean Title + Meta */}
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <span className={cn("size-2 rounded-full shrink-0", meta.dot)} title={meta.label} />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 min-w-0">
              <span
                className={cn(
                  "truncate text-[13.5px]",
                  isSelected ? "font-semibold text-ink" : "font-medium text-ink"
                )}
                title={job.summary || job.id}
              >
                {job.summary || job.id}
              </span>
              <span className="shrink-0 rounded-md bg-subtle px-1.5 py-0.5 font-mono text-[10.5px] text-ink-muted leading-none">
                {job.command}
              </span>
            </div>
            <div className="mt-0.5 flex items-center gap-2 text-[11.5px] text-ink-subtle">
              <span className={cn("font-medium", meta.text)}>{meta.label}</span>
              {prog?.total_stages ? (
                <>
                  <span className="opacity-40">·</span>
                  <span className="font-mono tabular-nums">
                    {prog.completed_stages || 0}/{prog.total_stages} 环节
                  </span>
                </>
              ) : null}
              <span className="opacity-40">·</span>
              <span className="font-mono tabular-nums">{timeStr}</span>
            </div>
          </div>
        </div>

        {/* Inline Progress Bar when running */}
        {isRunning ? (
          <div className="hidden lg:flex w-44 shrink-0 items-center gap-2">
            <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-subtle">
              <div
                className="h-full rounded-full bg-accent transition-[width] duration-300"
                style={{ width: `${Math.max(4, pct)}%` }}
              />
            </div>
            <span className="font-mono text-[11px] font-semibold text-accent-ink tabular-nums">
              {pct}%
            </span>
          </div>
        ) : null}

        {/* Clean Right Action Strip (utility icons fade in to the left so 日志/审校 never jump) */}
        <div
          className="flex items-center gap-1.5 shrink-0"
          onClick={(e) => e.stopPropagation()}
        >
          <div
            className={cn(
              "flex items-center gap-0.5 transition-opacity",
              isSelected ? "opacity-100" : "opacity-0 group-hover:opacity-100 focus-within:opacity-100"
            )}
          >
            <Button
              variant="ghost"
              size="iconSm"
              disabled={!job.output_dir && !job.workspace_dir}
              title="打开任务目录"
              onClick={() => {
                const dir = job.output_dir || job.workspace_dir;
                if (dir) void getPlatform().openInExplorer(dir);
              }}
            >
              <FolderOpen className="size-3.5" />
            </Button>
            <Button
              variant="ghost"
              size="iconSm"
              title="继续 / 重试任务"
              onClick={() => onRetry(job.id)}
            >
              <RotateCw className="size-3.5" />
            </Button>
            <Button
              variant="ghost"
              size="iconSm"
              title="移除记录"
              onClick={() => onDelete(job.id)}
            >
              <Trash2 className="size-3.5" />
            </Button>
          </div>

          {jobCanStop ? (
            <Button
              variant={isJobStopping ? "danger" : "outline"}
              size="xs"
              onClick={() => onStop(job.id)}
            >
              <Square className="size-3" />
              {isJobStopping ? "强杀" : "停止"}
            </Button>
          ) : null}

          <Button
            variant={isSelected ? "outline" : "ghost"}
            size="xs"
            data-row-logs-btn={job.id}
            onClick={() => onOpenLogs(job.id)}
            title="在右侧液态玻璃面板中查看运行日志"
          >
            <Terminal className="size-3.5 text-accent" />
            日志
          </Button>

          {jobCanReview ? (
            <Button
              variant={isSelected ? "tonal" : "ghost"}
              size="xs"
              className="min-w-[62px]"
              onClick={() => onOpenMonitor(job)}
              title="前往字幕审校工作台"
            >
              <Clapperboard className="size-3.5" />
              审校
            </Button>
          ) : (
            <span aria-hidden="true" className="inline-block min-w-[62px]" />
          )}
        </div>
      </div>

      {/* Smooth In-Place Stage Progress Accordion (mounted lazily so collapsed rows cost zero DOM) */}
      <div className="sf-accordion" data-open={isExpanded ? "true" : "false"}>
        <div>
          {mountStages ? (
            <div className="px-5 pb-3.5">
              <div className="overflow-hidden rounded-xl border border-line/80 bg-canvas/55">
                {job.status === "failed" ? (
                  <FailedStageProgressBridge jobId={job.id} progress={prog} jobError={job.error} />
                ) : (
                  <StageProgressPanel flat progress={prog} jobStatus={job.status} jobError={job.error} />
                )}
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
});

export const TaskQueueCard = React.memo(function TaskQueueCard({
  inspectorOpen,
  onInspectorOpenChange,
  inspectorTab,
  onInspectorTabChange,
}: TaskQueueCardProps) {
  const api = useWorkbenchStore((s) => s.api);
  const jobs = useWorkbenchStore((s) => s.jobs);
  const jobProgress = useWorkbenchStore((s) => s.jobProgress);
  const selectedJobId = useWorkbenchStore((s) => s.selectedJobId);
  const totalLogCount = useWorkbenchStore((s) => {
    const id = s.selectedJobId;
    if (!id) return 0;
    return Math.max(s.logsByJob[id]?.length ?? 0, s.logTotalsByJob[id] ?? 0);
  });
  const selectJob = useWorkbenchStore((s) => s.selectJob);
  const refreshJobs = useWorkbenchStore((s) => s.refreshJobs);
  const refreshProjects = useWorkbenchStore((s) => s.refreshProjects);
  const navigateTab = useWorkbenchStore((s) => s.navigateTab);
  const openProject = useMonitorStore((s) => s.openProject);

  const [taskQuery, setTaskQuery] = React.useState("");
  const deferredTaskQuery = React.useDeferredValue(taskQuery);
  const [statusFilter, setStatusFilter] = React.useState<"all" | "active" | "succeeded" | "failed">("all");
  const [inspectorWide, setInspectorWide] = React.useState(false);
  const inspectorHostRef = React.useRef<HTMLDivElement | null>(null);
  const [inspectorMaxWidth, setInspectorMaxWidth] = React.useState<number>(() => {
    if (typeof window === "undefined") return 1120;
    const mainW = document.querySelector("main")?.clientWidth ?? window.innerWidth - 20;
    return Math.max(480, mainW - 24);
  });

  // Track exact inner width of the stage host so spring width interpolation is pixel-accurate
  React.useLayoutEffect(() => {
    if (!inspectorOpen) return;
    const updateWidth = () => {
      const el = inspectorHostRef.current;
      const rawW = el ? el.clientWidth - 24 : (document.querySelector("main")?.clientWidth ?? window.innerWidth - 20) - 24;
      const next = Math.max(480, Math.round(rawW));
      setInspectorMaxWidth((prev) => (Math.abs(prev - next) > 1 ? next : prev));
    };
    updateWidth();
    const el = inspectorHostRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => updateWidth());
    ro.observe(el);
    return () => ro.disconnect();
  }, [inspectorOpen]);

  const inspectorTargetWidth = inspectorWide
    ? inspectorMaxWidth
    : Math.min(860, Math.max(440, Math.round(inspectorMaxWidth * 0.84)));

  const selectedJob = React.useMemo(
    () => jobs.find((j) => j.id === selectedJobId),
    [jobs, selectedJobId]
  );
  const runningCount = React.useMemo(
    () => jobs.filter((j) => j.status === "running" || j.status === "queued" || j.status === "stopping").length,
    [jobs]
  );

  const filteredJobs = React.useMemo(() => {
    const q = deferredTaskQuery.trim().toLowerCase();
    return jobs.filter((j) => {
      if (statusFilter === "active" && !["running", "queued", "stopping"].includes(j.status)) return false;
      if (statusFilter === "succeeded" && j.status !== "succeeded") return false;
      if (statusFilter === "failed" && j.status !== "failed") return false;
      if (!q) return true;
      return `${j.summary || ""} ${j.command} ${j.id}`.toLowerCase().includes(q);
    });
  }, [jobs, deferredTaskQuery, statusFilter]);

  // Esc closes slide-over glass console cleanly
  React.useEffect(() => {
    if (!inspectorOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onInspectorOpenChange(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [inspectorOpen, onInspectorOpenChange]);

  const openInMonitor = React.useCallback(
    async (job?: JobRecord) => {
      if (!job) return;
      navigateTab("monitor");
      if (job.output_dir) {
        const target = job.output_dir.toLowerCase();
        let matched = useWorkbenchStore.getState().projects.find((p) => p.path.toLowerCase() === target);
        if (!matched) {
          await refreshProjects();
          matched = useWorkbenchStore.getState().projects.find((p) => p.path.toLowerCase() === target);
        }
        if (matched) void openProject(matched);
      }
    },
    [navigateTab, refreshProjects, openProject]
  );

  const handleStop = React.useCallback(
    async (jobId: string) => {
      if (!api || !jobId) return;
      const target = useWorkbenchStore.getState().jobs.find((j) => j.id === jobId);
      const mode = target?.status === "stopping" ? "force" : "graceful";
      try {
        await api.stopJob(jobId, mode);
        toast.info(mode === "force" ? "已强制终止任务进程树" : "已发送停止指令（5 秒未退出将自动强杀）");
        await refreshJobs();
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      }
    },
    [api, refreshJobs]
  );

  const handleRetry = React.useCallback(
    async (jobId: string) => {
      if (!api || !jobId) return;
      try {
        const res = await api.retryJob(jobId);
        toast.success("已按相同参数重新入队");
        await refreshJobs();
        if (res.job?.id) void selectJob(res.job.id);
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      }
    },
    [api, refreshJobs, selectJob]
  );

  const handleDelete = React.useCallback(
    async (jobId: string) => {
      if (!api || !jobId) return;
      try {
        await api.deleteJob(jobId);
        toast.info("已移除任务记录");
        await refreshJobs();
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      }
    },
    [api, refreshJobs]
  );

  const openInspectorForJob = React.useCallback(
    (jobId: string, tab: "logs" | "telemetry" = "logs") => {
      if (jobId && jobId !== useWorkbenchStore.getState().selectedJobId) {
        void selectJob(jobId);
      }
      onInspectorTabChange(tab);
      onInspectorOpenChange(true);
    },
    [selectJob, onInspectorTabChange, onInspectorOpenChange]
  );

  const handleRowSelect = React.useCallback(
    (jobId: string) => {
      void selectJob(jobId);
    },
    [selectJob]
  );

  const handleRowOpenLogs = React.useCallback(
    (jobId: string) => {
      openInspectorForJob(jobId, "logs");
    },
    [openInspectorForJob]
  );

  return (
    <>
      {/* Zone 2: Serene, Always-Visible Recent Tasks Card (Inline Accordion Stages + On-Demand Slide-Over Logs) */}
      <Card
        data-deck-tasks-card="true"
        className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl"
      >
        {/* Clean Single-Row Card Header */}
        <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-line bg-surface/40 px-5 py-3 shrink-0">
          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
            <div className="flex items-center gap-2">
              <h2 className="text-[14px] font-semibold tracking-[-0.015em] text-ink">最近任务</h2>
              <span className="font-mono text-[11.5px] text-ink-subtle tabular-nums">{jobs.length}</span>
              {runningCount > 0 ? (
                <Badge tone="accent" dot pulse className="text-[10.5px]">
                  {runningCount} 运行中
                </Badge>
              ) : null}
            </div>

            <span className="hidden sm:inline-block h-3.5 w-px bg-line-strong/60" />

            <LayoutGroup id="deck-task-status-filters">
              <div className="flex items-center gap-0.5">
                {(
                  [
                    { key: "all", label: "全部" },
                    { key: "active", label: "进行中" },
                    { key: "succeeded", label: "已完成" },
                    { key: "failed", label: "失败" },
                  ] as const
                ).map((f) => {
                  const active = statusFilter === f.key;
                  return (
                    <button
                      key={f.key}
                      type="button"
                      onClick={() => setStatusFilter(f.key)}
                      className={cn(
                        "relative rounded-full px-2.5 py-0.5 text-[11.5px] transition-colors cursor-pointer select-none",
                        active ? "text-accent-ink font-semibold" : "text-ink-muted hover:text-ink"
                      )}
                    >
                      {active ? (
                        <motion.span
                          layoutId="sf-deck-status-pill"
                          transition={{ type: "spring", stiffness: 520, damping: 38 }}
                          className="pointer-events-none absolute inset-0 rounded-full bg-accent-soft"
                        />
                      ) : null}
                      <span className="relative z-10">{f.label}</span>
                    </button>
                  );
                })}
              </div>
            </LayoutGroup>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <Input
              value={taskQuery}
              onChange={(e) => setTaskQuery(e.target.value)}
              leadingIcon={<Search className="size-3.5" />}
              placeholder="筛选任务..."
              clearable
              onClear={() => setTaskQuery("")}
              className="hidden md:flex w-44"
            />

            <Button
              variant="outline"
              size="xs"
              data-open-telemetry-btn="true"
              onClick={() => {
                onInspectorTabChange("telemetry");
                onInspectorOpenChange(true);
              }}
              title="查看历史耗时与 Token 遥测统计"
            >
              <Activity className="size-3.5 text-accent" />
              遥测
            </Button>

            {selectedJob ? (
              <Button
                variant="tonal"
                size="xs"
                data-open-console-btn="true"
                onClick={() => openInspectorForJob(selectedJob.id, "logs")}
                title="滑出右侧全高实时控制台查看详细日志"
              >
                <Terminal className="size-3.5" />
                控制台
                {totalLogCount > 0 ? (
                  <span className="font-mono text-[10.5px] opacity-80 tabular-nums">{totalLogCount}</span>
                ) : null}
              </Button>
            ) : null}
          </div>
        </div>

        {/* Clean Scrollable Task Rows with Smooth Inline Stage Accordion */}
        <div className="min-h-0 flex-1 overflow-y-auto divide-y divide-line/65">
          {filteredJobs.length === 0 ? (
            <div className="flex h-full min-h-[220px] flex-col items-center justify-center gap-1.5 px-6 text-center">
              <div className="text-[13.5px] font-medium text-ink">
                {jobs.length === 0 ? "暂无制作任务" : "当前筛选条件下没有匹配任务"}
              </div>
              <div className="text-xs text-ink-subtle">
                {jobs.length === 0
                  ? "在上方粘贴 YouTube / B 站链接，或直接拖入本地音视频即可开始"
                  : "尝试切换状态筛选或清空搜索词"}
              </div>
            </div>
          ) : (
            filteredJobs.map((job) => (
              <TaskRow
                key={job.id}
                job={job}
                prog={jobProgress[job.id] || job.progress}
                isSelected={job.id === selectedJobId}
                onSelect={handleRowSelect}
                onOpenMonitor={openInMonitor}
                onOpenLogs={handleRowOpenLogs}
                onStop={handleStop}
                onRetry={handleRetry}
                onDelete={handleDelete}
              />
            ))
          )}
        </div>
      </Card>

      {/* Right-Edge Full-Height Slide-Over Liquid Glass Console & Telemetry Inspector */}
      <AnimatePresence>
        {inspectorOpen ? (
          <div
            ref={inspectorHostRef}
            className="absolute inset-0 z-40 flex justify-end overflow-hidden p-3"
          >
            {/* Clean Tinted Scrim (no full-viewport blur fighting the sliding glass panel) */}
            <motion.div
              key="inspector-scrim"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.16 }}
              aria-hidden="true"
              onClick={() => onInspectorOpenChange(false)}
              className="absolute inset-0 bg-slate-950/18 dark:bg-black/48"
            />

            {/* Full-Height Slide-Over Liquid Glass Panel with Spring Expand/Collapse */}
            <motion.aside
              key="inspector-sheet"
              data-console-inspector="true"
              data-inspector-wide={inspectorWide ? "true" : "false"}
              initial={{ x: "100%", opacity: 0.82, width: inspectorTargetWidth }}
              animate={{
                x: 0,
                opacity: 1,
                width: inspectorTargetWidth,
                transition: {
                  x: { type: "spring", stiffness: 460, damping: 40, mass: 0.75 },
                  opacity: { duration: 0.18, ease: [0.16, 1, 0.3, 1] },
                  width: { type: "spring", stiffness: 410, damping: 36, mass: 0.82 },
                },
              }}
              exit={{
                x: "100%",
                opacity: 0.45,
                transition: { duration: 0.17, ease: [0.32, 0.72, 0, 1] },
              }}
              className="sf-glass-overlay will-change-transform relative z-10 flex h-full max-w-full flex-col overflow-hidden rounded-2xl border border-line-strong shadow-[var(--shadow-modal)]"
            >
              {/* Clean Inspector Header */}
              <div className="flex flex-wrap items-center justify-between gap-2.5 border-b border-line bg-surface/45 px-4 py-2.5 shrink-0">
                <div className="flex items-center gap-2 min-w-0 flex-1">
                  <Terminal className="size-4 text-accent shrink-0" />
                  <span
                    className="truncate text-[13.5px] font-semibold text-ink"
                    title={selectedJob?.summary || selectedJob?.id || "运行控制台"}
                  >
                    {selectedJob?.summary || "运行控制台"}
                  </span>
                  {selectedJobId ? (
                    <span className="hidden sm:inline-block shrink-0 font-mono text-[11px] text-ink-subtle">
                      #{selectedJobId.slice(0, 8)}
                    </span>
                  ) : null}
                </div>

                <div className="flex items-center gap-1.5 shrink-0">
                  <SegmentedControl
                    id="deck-inspector-tab"
                    size="sm"
                    value={inspectorTab}
                    onChange={(k) => onInspectorTabChange(k as "logs" | "telemetry")}
                    items={[
                      {
                        key: "logs",
                        label: "实时日志",
                        badge: totalLogCount > 0 ? totalLogCount : undefined,
                      },
                      { key: "telemetry", label: "遥测统计" },
                    ]}
                  />

                  <span className="mx-0.5 h-3.5 w-px bg-line-strong/65" />

                  <Button
                    variant="ghost"
                    size="iconSm"
                    data-inspector-wide-btn="true"
                    title={inspectorWide ? "恢复标准宽度" : "展宽全屏阅读"}
                    onClick={() => setInspectorWide((w) => !w)}
                  >
                    <motion.span
                      key={inspectorWide ? "min" : "max"}
                      initial={{ scale: 0.8, rotate: inspectorWide ? -18 : 18, opacity: 0.5 }}
                      animate={{ scale: 1, rotate: 0, opacity: 1 }}
                      transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
                      className="inline-flex items-center justify-center"
                    >
                      {inspectorWide ? <Minimize2 className="size-3.5" /> : <Maximize2 className="size-3.5" />}
                    </motion.span>
                  </Button>

                  <Button
                    variant="ghost"
                    size="iconSm"
                    aria-label="关闭控制台"
                    title="关闭 (Esc)"
                    onClick={() => onInspectorOpenChange(false)}
                  >
                    <X className="size-4" />
                  </Button>
                </div>
              </div>

              {/* Full-Height Console / Telemetry Body */}
              {inspectorTab === "logs" ? (
                <div key="inspector-logs" className="sf-tab-enter flex min-h-0 flex-1 flex-col overflow-hidden">
                  <LiveLogDrawer embedded expanded={inspectorOpen} onToggle={() => {}} />
                </div>
              ) : (
                <div key="inspector-telemetry" className="sf-tab-enter min-h-0 flex-1 overflow-y-auto">
                  <TelemetryPanel embedded />
                </div>
              )}
            </motion.aside>
          </div>
        ) : null}
      </AnimatePresence>
    </>
  );
});
