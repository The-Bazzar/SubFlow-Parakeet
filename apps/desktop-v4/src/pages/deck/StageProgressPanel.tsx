import { AlertTriangle, Check, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { diagnoseJobFailure, type DiagnosisActionKind } from "@/lib/errorDiagnosis";
import type { JobProgress, LogLine } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function StageProgressPanel({
  progress,
  jobStatus,
  jobError,
  logLines,
}: {
  progress?: JobProgress;
  jobStatus?: string;
  jobError?: string | null;
  logLines?: LogLine[];
}) {
  const openSettingsSection = useWorkbenchStore((s) => s.openSettingsSection);
  const pickWorkspaceDir = useWorkbenchStore((s) => s.pickWorkspaceDir);

  const isRunning = jobStatus === "running" || jobStatus === "stopping";
  const isDone = jobStatus === "succeeded";
  const isFail = jobStatus === "failed";

  const hasProgress = Boolean(progress && (progress.stages?.length || progress.overall_percent !== undefined));
  if (!hasProgress && !(isFail && jobError)) return null;

  const pct = Math.max(0, Math.min(100, Number(progress?.overall_percent || 0)));
  const diagnosis = isFail ? diagnoseJobFailure(jobError || progress?.current_detail, logLines) : null;
  const failureDetail = isFail ? jobError || progress?.current_detail || "" : "";

  const handleDiagnosisAction = (actionId: DiagnosisActionKind) => {
    switch (actionId) {
      case "open_download_cookies":
      case "open_download_proxy":
        openSettingsSection("download");
        break;
      case "open_env_tools":
      case "open_env_api":
        openSettingsSection("env");
        break;
      case "pick_workspace":
        void pickWorkspaceDir();
        break;
    }
  };

  return (
    <div
      className={cn(
        "rounded-xl border bg-canvas/80 p-3.5 flex flex-col gap-2.5 transition-colors",
        isRunning ? "border-accent/35" : isFail ? "border-danger/35" : "border-line"
      )}
    >
      <div className="flex items-center gap-2 text-[13px]">
        <span
          className={cn(
            "size-2 rounded-full shrink-0",
            isDone ? "bg-ok" : isFail ? "bg-danger" : isRunning ? "bg-accent animate-pulse" : "bg-ink-subtle"
          )}
        />
        <span className={cn("font-semibold shrink-0", isFail ? "text-danger" : "text-ink")}>
          {isDone
            ? `已完成 · ${progress?.total_stages || 0} 个环节`
            : isFail
              ? `执行失败${progress?.current_label ? ` · ${progress.current_label}` : ""}`
              : `${progress?.current_label || "准备中"}${progress?.current_percent ? ` ${progress.current_percent}%` : ""}`}
        </span>
        {!isFail && progress?.current_detail && !isDone ? (
          <span className="flex-1 truncate font-mono text-xs text-ink-muted">{progress.current_detail}</span>
        ) : (
          <span className="flex-1" />
        )}
        {hasProgress ? (
          <>
            {isRunning && progress?.current_elapsed_label ? (
              <span className="rounded-md bg-subtle px-1.5 py-0.5 font-mono text-[11px] text-ink-muted tabular-nums shrink-0">
                已用时 {progress.current_elapsed_label}
              </span>
            ) : null}
            <span className="font-mono text-xs text-ink-muted tabular-nums shrink-0">
              {progress?.completed_stages || 0}/{progress?.total_stages || 0} 环节
            </span>
            <span
              className={cn(
                "font-mono text-[13px] font-bold tabular-nums shrink-0",
                isDone ? "text-ok" : isFail ? "text-danger" : "text-accent"
              )}
            >
              {pct}%
            </span>
          </>
        ) : null}
      </div>

      {isFail && failureDetail ? (
        <div className="rounded-lg border border-danger/25 bg-danger-soft/40 px-3 py-2 font-mono text-xs text-danger break-words whitespace-pre-wrap leading-relaxed">
          {failureDetail}
        </div>
      ) : null}

      {diagnosis ? (
        <div
          data-failure-diagnosis={diagnosis.category}
          className="rounded-xl border border-warn/40 bg-warn-soft/55 px-3.5 py-3 flex flex-col gap-2"
        >
          <div className="flex items-start gap-2">
            <AlertTriangle className="size-4 text-warn shrink-0 mt-0.5" />
            <div className="min-w-0 flex-1 space-y-1">
              <div className="text-[12.5px] font-semibold text-ink">{diagnosis.title}</div>
              <div className="text-xs text-ink-muted leading-relaxed">{diagnosis.summary}</div>
              {diagnosis.hint ? <div className="text-[11.5px] text-ink-muted">{diagnosis.hint}</div> : null}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2 pl-6">
            {diagnosis.actions.map((act) => (
              <Button
                key={act.id}
                variant={act.primary ? "primary" : "outline"}
                size="xs"
                onClick={() => handleDiagnosisAction(act.id)}
              >
                {act.label}
              </Button>
            ))}
          </div>
        </div>
      ) : null}

      {hasProgress ? (
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-subtle">
          <div
            className={cn(
              "h-full rounded-full transition-[width] duration-300 ease-out",
              isDone ? "bg-ok" : isFail ? "bg-danger" : "bg-accent"
            )}
            style={{ width: `${Math.max(isRunning ? 4 : 0, pct)}%` }}
          />
        </div>
      ) : null}

      {progress?.stages && progress.stages.length > 0 ? (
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
