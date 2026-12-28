import * as React from "react";
import { Activity, ChevronDown, ChevronRight, Clock, Cpu, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { JobMetricsResponse, TelemetrySummaryResponse } from "@/lib/types";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

function formatTokens(n: number | undefined): string {
  const val = Number(n || 0);
  if (val >= 1_000_000) return `${(val / 1_000_000).toFixed(2)}M`;
  if (val >= 1_000) return `${(val / 1_000).toFixed(1)}k`;
  return String(val);
}

function formatLatency(ms: number | undefined): string {
  const val = Number(ms || 0);
  if (val <= 0) return "—";
  if (val < 1_000) return `${Math.round(val)} ms`;
  const sec = val / 1_000;
  if (sec < 60) return `${sec.toFixed(1)}s`;
  const mins = Math.floor(sec / 60);
  const rem = Math.round(sec % 60);
  return `${mins}m${String(rem).padStart(2, "0")}s`;
}

export function TelemetryPanel() {
  const api = useWorkbenchStore((s) => s.api);
  const jobsCount = useWorkbenchStore((s) => s.jobs.length);
  const selectedJobId = useWorkbenchStore((s) => s.selectedJobId);
  const selectedJobStatus = useWorkbenchStore((s) => {
    const target = s.jobs.find((j) => j.id === s.selectedJobId);
    return `${target?.status || ""}:${target?.stage || ""}`;
  });

  const [expanded, setExpanded] = React.useState(false);
  const [loading, setLoading] = React.useState(false);
  const [summary, setSummary] = React.useState<TelemetrySummaryResponse | null>(null);
  const [jobMetrics, setJobMetrics] = React.useState<JobMetricsResponse | null>(null);

  const loadTelemetry = React.useCallback(async () => {
    if (!api) return;
    setLoading(true);
    try {
      const [sum, jobM] = await Promise.all([
        api.getJobTelemetry(100),
        selectedJobId ? api.getJobMetrics(selectedJobId).catch(() => null) : Promise.resolve(null),
      ]);
      setSummary(sum);
      setJobMetrics(jobM);
    } catch {
      // ignore transient telemetry errors
    } finally {
      setLoading(false);
    }
  }, [api, selectedJobId]);

  React.useEffect(() => {
    if (expanded) void loadTelemetry();
  }, [expanded, jobsCount, selectedJobId, selectedJobStatus, loadTelemetry]);

  const stageEntries = Object.entries(summary?.avg_stage_durations_sec || {});
  const maxStageSec = stageEntries.reduce((mx, [, s]) => Math.max(mx, s), 1);

  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between px-4 py-2.5">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="flex items-center gap-2 text-left text-[13px] font-medium text-ink hover:text-accent transition-colors"
        >
          {expanded ? <ChevronDown className="size-4 text-ink-muted" /> : <ChevronRight className="size-4 text-ink-muted" />}
          <Activity className="size-4 text-accent" />
          <span>遥测统计与 Token 消耗（SQLite）</span>
          {summary ? (
            <Badge tone="neutral">
              {summary.total_jobs ?? 0} 次任务 · 成功率 {summary.success_rate ?? 100}%
            </Badge>
          ) : null}
        </button>

        {expanded ? (
          <Button variant="ghost" size="xs" disabled={loading} onClick={() => void loadTelemetry()}>
            <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </Button>
        ) : null}
      </div>

      {expanded ? (
        <div className="border-t border-line px-4 py-3.5 flex flex-col gap-3.5">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
            <div className="rounded-lg border border-line/80 bg-canvas/60 px-3 py-2">
              <div className="text-[11px] text-ink-subtle">历史任务 / 成功率</div>
              <div className="mt-0.5 font-mono text-[15px] font-semibold text-ink tabular-nums">
                {summary?.total_jobs ?? 0}{" "}
                <span className="text-xs font-normal text-ok">({summary?.success_rate ?? 100}%)</span>
              </div>
            </div>
            <div className="rounded-lg border border-line/80 bg-canvas/60 px-3 py-2">
              <div className="text-[11px] text-ink-subtle flex items-center gap-1">
                <Cpu className="size-3" /> LLM 累计 Token
              </div>
              <div className="mt-0.5 font-mono text-[15px] font-semibold text-ink tabular-nums">
                {formatTokens(summary?.total_tokens)}
              </div>
              {(summary?.cache_read_tokens ?? 0) > 0 ? (
                <div className="mt-0.5 text-[10.5px] font-mono text-ink-subtle tabular-nums">
                  缓存命中 {formatTokens(summary?.cache_read_tokens)}
                </div>
              ) : null}
            </div>
            <div className="rounded-lg border border-line/80 bg-canvas/60 px-3 py-2">
              <div className="text-[11px] text-ink-subtle flex items-center gap-1">
                <Clock className="size-3" /> 平均 LLM 延迟
              </div>
              <div className="mt-0.5 font-mono text-[15px] font-semibold text-ink tabular-nums">
                {formatLatency(summary?.avg_latency_ms)}
              </div>
            </div>
            <div className="rounded-lg border border-line/80 bg-canvas/60 px-3 py-2">
              <div className="text-[11px] text-ink-subtle">当前选中任务 Token</div>
              <div className="mt-0.5 font-mono text-[15px] font-semibold text-ink tabular-nums">
                {jobMetrics ? `${formatTokens(jobMetrics.total_tokens)} (${jobMetrics.llm_calls ?? 0} 次)` : "—"}
              </div>
              {(jobMetrics?.cache_read_tokens ?? 0) > 0 ? (
                <div className="mt-0.5 text-[10.5px] font-mono text-ink-subtle tabular-nums">
                  缓存命中 {formatTokens(jobMetrics?.cache_read_tokens)}
                </div>
              ) : null}
            </div>
          </div>

          {stageEntries.length > 0 ? (
            <div className="flex flex-col gap-1.5">
              <div className="text-[11.5px] font-medium text-ink-muted">各阶段平均耗时分布</div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-1.5">
                {stageEntries.map(([stageKey, avgSec]) => (
                  <div key={stageKey} className="flex items-center gap-2 text-xs">
                    <span className="w-28 truncate font-mono text-[11px] text-ink-muted">{stageKey}</span>
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-subtle">
                      <div
                        className="h-full rounded-full bg-accent/80"
                        style={{ width: `${Math.max(4, Math.min(100, (avgSec / maxStageSec) * 100))}%` }}
                      />
                    </div>
                    <span className="w-14 text-right font-mono text-[11px] tabular-nums text-ink">
                      {avgSec.toFixed(1)}s
                    </span>
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div className="text-xs text-ink-subtle">
              执行一次任务后，此处会自动汇总各阶段耗时、LLM Token 用量与请求延迟。
            </div>
          )}
        </div>
      ) : null}
    </Card>
  );
}
