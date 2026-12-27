import { Clapperboard, FolderOpen, RotateCw, Square, Trash2 } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { getPlatform } from "@/lib/platform";
import type { JobRecord } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";
import { StageProgressPanel } from "./StageProgressPanel";

function statusMeta(status: JobRecord["status"]): { label: string; tone: "neutral" | "accent" | "ok" | "warn" | "danger" } {
  switch (status) {
    case "running":
      return { label: "运行中", tone: "accent" };
    case "stopping":
      return { label: "停止中", tone: "warn" };
    case "queued":
      return { label: "排队中", tone: "neutral" };
    case "succeeded":
      return { label: "已完成", tone: "ok" };
    case "failed":
      return { label: "失败", tone: "danger" };
    default:
      return { label: "已停止", tone: "neutral" };
  }
}

export function TaskQueueCard() {
  const api = useWorkbenchStore((s) => s.api);
  const jobs = useWorkbenchStore((s) => s.jobs);
  const jobProgress = useWorkbenchStore((s) => s.jobProgress);
  const logsByJob = useWorkbenchStore((s) => s.logsByJob);
  const selectedJobId = useWorkbenchStore((s) => s.selectedJobId);
  const selectJob = useWorkbenchStore((s) => s.selectJob);
  const refreshJobs = useWorkbenchStore((s) => s.refreshJobs);
  const refreshProjects = useWorkbenchStore((s) => s.refreshProjects);
  const projects = useWorkbenchStore((s) => s.projects);
  const setTab = useWorkbenchStore((s) => s.setTab);
  const openProject = useMonitorStore((s) => s.openProject);

  const selectedJob = jobs.find((j) => j.id === selectedJobId);
  const activeProgress = selectedJob ? (jobProgress[selectedJob.id] || selectedJob.progress) : undefined;
  const isStopping = selectedJob?.status === "stopping";
  const canStop = Boolean(selectedJob && ["running", "queued", "stopping"].includes(selectedJob.status));
  const NON_MEDIA_COMMANDS = new Set(["init", "setup-asr", "setup-mfa", "doctor"]);
  const canReview = Boolean(selectedJob && !NON_MEDIA_COMMANDS.has(selectedJob.command));

  const openInMonitor = async (job?: JobRecord) => {
    if (!job) return;
    setTab("monitor");
    if (job.output_dir) {
      const target = job.output_dir.toLowerCase();
      let matched = projects.find((p) => p.path.toLowerCase() === target);
      if (!matched) {
        await refreshProjects();
        matched = useWorkbenchStore.getState().projects.find((p) => p.path.toLowerCase() === target);
      }
      if (matched) void openProject(matched);
    }
  };

  const handleStop = async () => {
    if (!api || !selectedJobId) return;
    const mode = isStopping ? "force" : "graceful";
    try {
      await api.stopJob(selectedJobId, mode);
      toast.info(mode === "force" ? "已强制终止任务进程树" : "已发送停止指令（5 秒未退出将自动强杀）");
      await refreshJobs();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleRetry = async () => {
    if (!api || !selectedJobId) return;
    try {
      const res = await api.retryJob(selectedJobId);
      toast.success("已按相同参数重新入队");
      await refreshJobs();
      if (res.job?.id) void selectJob(res.job.id);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleDelete = async () => {
    if (!api || !selectedJobId) return;
    try {
      await api.deleteJob(selectedJobId);
      toast.info("已移除任务记录");
      await refreshJobs();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <Card className="p-4.5 flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-baseline gap-2.5">
          <h3 className="text-[15px] font-semibold text-ink">任务队列</h3>
          <span className="text-xs text-ink-muted">共 {jobs.length} 条记录</span>
        </div>

        <div className="flex items-center gap-1.5">
          <Button
            variant={isStopping ? "danger" : "outline"}
            size="xs"
            disabled={!canStop}
            title={
              !canStop
                ? "仅运行中或排队中的任务可停止"
                : isStopping
                  ? "立即强制终止任务进程树"
                  : "停止当前任务（再次点击可立即强制终止）"
            }
            onClick={() => void handleStop()}
          >
            <Square className="size-3" />
            {isStopping ? "强制终止" : "停止"}
          </Button>
          <Button
            variant="tonal"
            size="xs"
            disabled={!canReview}
            title={canReview ? "前往字幕审校工作台" : "当前选中的维护任务无对应字幕项目"}
            onClick={() => void openInMonitor(selectedJob)}
          >
            <Clapperboard className="size-3.5" />
            去审校
          </Button>
          <Button
            variant="ghost"
            size="iconSm"
            disabled={!selectedJob?.output_dir && !selectedJob?.workspace_dir}
            title="打开任务目录"
            onClick={() => {
              const dir = selectedJob?.output_dir || selectedJob?.workspace_dir;
              if (dir) void getPlatform().openInExplorer(dir);
            }}
          >
            <FolderOpen className="size-3.5" />
          </Button>
          <Button
            variant="ghost"
            size="iconSm"
            disabled={!selectedJobId}
            title="继续 / 重试任务（Harness 已完成阶段与中断会话将自动续传）"
            onClick={() => void handleRetry()}
          >
            <RotateCw className="size-3.5" />
          </Button>
          <Button variant="ghost" size="iconSm" disabled={!selectedJobId} title="移除记录" onClick={() => void handleDelete()}>
            <Trash2 className="size-3.5" />
          </Button>
        </div>
      </div>

      <StageProgressPanel
        progress={activeProgress}
        jobStatus={selectedJob?.status}
        jobError={selectedJob?.error}
        logLines={selectedJob ? logsByJob[selectedJob.id] : undefined}
      />

      <div className="overflow-hidden rounded-xl border border-line bg-canvas/50">
        <div className="grid grid-cols-[92px_98px_112px_1fr_132px] gap-2 border-b border-line bg-subtle/75 px-3 py-2 text-[11.5px] font-semibold text-ink-muted">
          <span>状态</span>
          <span>命令</span>
          <span>当前阶段</span>
          <span>目标 / 摘要</span>
          <span>创建时间</span>
        </div>

        <div className="max-h-68 overflow-y-auto divide-y divide-line/70">
          {jobs.length === 0 ? (
            <div className="py-10 text-center text-xs text-ink-subtle">暂无任务记录，在上方粘贴链接或拖入视频即可开始</div>
          ) : (
            jobs.map((job) => {
              const meta = statusMeta(job.status);
              const selected = job.id === selectedJobId;
              const prog = jobProgress[job.id];
              const pct = Number(prog?.overall_percent || 0);
              return (
                <div
                  key={job.id}
                  onClick={() => void selectJob(job.id)}
                  onDoubleClick={() => void openInMonitor(job)}
                  className={cn(
                    "relative grid grid-cols-[92px_98px_112px_1fr_132px] items-center gap-2 px-3 py-2.5 text-[12.5px] transition-colors cursor-pointer select-none",
                    selected ? "bg-accent-soft/85" : "hover:bg-subtle/60"
                  )}
                >
                  {selected ? <span className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r bg-accent" /> : null}
                  <div>
                    <Badge tone={meta.tone} dot pulse={job.status === "running"}>
                      {meta.label}
                    </Badge>
                  </div>
                  <div>
                    <Badge tone="neutral" mono>
                      {job.command}
                    </Badge>
                  </div>
                  <div className={cn("truncate text-xs", job.status === "running" ? "font-semibold text-accent-ink" : "text-ink-muted")}>
                    {prog?.current_label || job.stage || "-"}
                  </div>
                  <div className="truncate font-medium text-ink">{job.summary || job.id}</div>
                  <div className="truncate font-mono text-[11.5px] text-ink-muted tabular-nums">
                    {(job.created_at || "").replace("T", " ").slice(0, 16)}
                  </div>
                  {job.status === "running" && pct > 0 ? (
                    <div
                      className="absolute bottom-0 left-0 h-[2px] bg-accent transition-[width] duration-300"
                      style={{ width: `${pct}%` }}
                    />
                  ) : null}
                </div>
              );
            })
          )}
        </div>
      </div>
    </Card>
  );
}
