import { Check, X } from "lucide-react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { JobProgress } from "@/lib/types";
import { cn } from "@/lib/utils";

export function StageProgressPanel({
  progress,
  jobStatus,
  jobError,
}: {
  progress?: JobProgress;
  jobStatus?: string;
  jobError?: string | null;
}) {
  if (!progress || (!progress.stages?.length && progress.overall_percent === undefined)) return null;

  const isRunning = jobStatus === "running" || jobStatus === "stopping";
  const isDone = jobStatus === "succeeded";
  const isFail = jobStatus === "failed";
  const pct = Math.max(0, Math.min(100, Number(progress.overall_percent || 0)));

  return (
    <div
      className={cn(
        "rounded-xl border bg-canvas/80 p-3.5 flex flex-col gap-2.5 transition-colors",
        isRunning ? "border-accent/35" : "border-line"
      )}
    >
      <div className="flex items-center gap-2 text-[13px]">
        <span
          className={cn(
            "size-2 rounded-full shrink-0",
            isDone ? "bg-ok" : isFail ? "bg-danger" : isRunning ? "bg-accent animate-pulse" : "bg-ink-subtle"
          )}
        />
        <span className={cn("font-semibold", isFail ? "text-danger" : "text-ink")}>
          {isDone
            ? `已完成 · ${progress.total_stages || 0} 个环节`
            : isFail
              ? `执行失败 · ${progress.current_label || ""}`
              : `${progress.current_label || "准备中"}${progress.current_percent ? ` ${progress.current_percent}%` : ""}`}
        </span>
        {(progress.current_detail || (isFail && jobError)) && !isDone ? (
          <span className={cn("flex-1 truncate font-mono text-xs", isFail ? "text-danger/90" : "text-ink-muted")}>
            {progress.current_detail || jobError}
          </span>
        ) : (
          <span className="flex-1" />
        )}
        <span className="font-mono text-xs text-ink-muted tabular-nums">
          {progress.completed_stages || 0}/{progress.total_stages || 0} 环节
        </span>
        <span
          className={cn(
            "font-mono text-[13px] font-bold tabular-nums",
            isDone ? "text-ok" : isFail ? "text-danger" : "text-accent"
          )}
        >
          {pct}%
        </span>
      </div>

      <div className="h-1.5 w-full overflow-hidden rounded-full bg-subtle">
        <div
          className={cn(
            "h-full rounded-full transition-[width] duration-300 ease-out",
            isDone ? "bg-ok" : isFail ? "bg-danger" : "bg-accent"
          )}
          style={{ width: `${Math.max(isRunning ? 4 : 0, pct)}%` }}
        />
      </div>

      {progress.stages && progress.stages.length > 0 ? (
        <div className="flex flex-wrap gap-1.5">
          {progress.stages.map((st) => {
            const done = st.status === "done";
            const running = st.status === "running";
            const failed = st.status === "failed";
            const skipped = st.status === "skipped";
            const meta = running
              ? st.percent > 0
                ? `${st.percent}%`
                : st.elapsed_label || ""
              : done
                ? st.elapsed_label || ""
                : skipped
                  ? "跳过"
                  : failed
                    ? "失败"
                    : "";

            return (
              <Tooltip key={st.key} delayDuration={200}>
                <TooltipTrigger asChild>
                  <div
                    className={cn(
                      "relative inline-flex h-7.5 items-center gap-1.5 rounded-lg border px-2.5 text-xs font-medium transition-colors",
                      running
                        ? "border-accent/45 bg-accent-soft text-accent-ink font-semibold"
                        : done
                          ? "border-ok/30 bg-ok-soft text-ok"
                          : failed
                            ? "border-danger/40 bg-danger-soft text-danger"
                            : "border-line bg-surface text-ink-muted",
                      skipped ? "opacity-60" : ""
                    )}
                  >
                    {done ? (
                      <Check className="size-3" />
                    ) : failed ? (
                      <X className="size-3" />
                    ) : (
                      <span
                        className={cn(
                          "size-1.5 rounded-full",
                          running ? "bg-accent animate-pulse" : "bg-ink-subtle/50"
                        )}
                      />
                    )}
                    <span>{st.label}</span>
                    {meta ? <span className="font-mono text-[11px] opacity-85 tabular-nums">{meta}</span> : null}
                  </div>
                </TooltipTrigger>
                {st.detail ? <TooltipContent>{st.detail}</TooltipContent> : null}
              </Tooltip>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
