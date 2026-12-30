import * as React from "react";
import { Activity, ChevronDown, Clock, Cpu, RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import type { JobMetricsResponse, TelemetrySummaryResponse } from "@/lib/types";
import { cn } from "@/lib/utils";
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

function formatUsd(val: number | null | undefined): string {
  if (val === null || val === undefined || Number.isNaN(val)) return "";
  if (val === 0) return "$0.00";
  if (val < 0.01) return `$${val.toFixed(4)}`;
  return `$${val.toFixed(2)}`;
}

export function TelemetryPanel({ embedded = false }: { embedded?: boolean }) {
  const api = useWorkbenchStore((s) => s.api);
  const jobsCount = useWorkbenchStore((s) => s.jobs.length);
  const selectedJobId = useWorkbenchStore((s) => s.selectedJobId);
  const selectedJobStatus = useWorkbenchStore((s) => {
    const target = s.jobs.find((j) => j.id === s.selectedJobId);
    return `${target?.status || ""}:${target?.stage || ""}`;
  });

  const [expanded, setExpanded] = React.useState(embedded);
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
    if (embedded || expanded) void loadTelemetry();
  }, [embedded, expanded, jobsCount, selectedJobId, selectedJobStatus, loadTelemetry]);

  const stageEntries = Object.entries(summary?.avg_stage_durations_sec || {});
  const maxStageSec = stageEntries.reduce((mx, [, s]) => Math.max(mx, s), 1);

  const content = (
    <div className={cn("px-4 py-3.5 flex flex-col gap-3.5", embedded ? "" : "border-t border-line")}>
      {embedded ? (
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            {summary ? (
              <Badge tone="neutral">
                近 {summary.total_jobs ?? 0} 次任务 · 成功率 {summary.success_rate ?? 100}%
              </Badge>
            ) : null}
          </div>
          <Button variant="ghost" size="xs" disabled={loading} onClick={() => void loadTelemetry()}>
            <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </Button>
        </div>
      ) : null}

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
        <div className="rounded-xl border border-line bg-canvas/70 px-3.5 py-2.5 shadow-[inset_0_1px_0_var(--glass-rim-soft)]">
          <div className="text-[11px] text-ink-subtle">历史任务 / 成功率</div>
          <div className="mt-0.5 font-mono text-[15px] font-semibold text-ink tabular-nums">
            {summary?.total_jobs ?? 0}{" "}
            <span className="text-xs font-medium text-ok">({summary?.success_rate ?? 100}%)</span>
          </div>
        </div>
        <div className="rounded-xl border border-line bg-canvas/70 px-3.5 py-2.5 shadow-[inset_0_1px_0_var(--glass-rim-soft)]">
          <div className="text-[11px] text-ink-subtle flex items-center gap-1">
            <Cpu className="size-3" /> LLM 累计 Token
          </div>
          <div className="mt-0.5 flex flex-wrap items-baseline gap-x-2 gap-y-0.5 font-mono text-[15px] font-semibold text-ink tabular-nums">
            <span className="whitespace-nowrap">{formatTokens(summary?.total_tokens)}</span>
            {summary?.estimated_cost_usd !== null && summary?.estimated_cost_usd !== undefined ? (
              <span
                title="按公开 API 标价估算的名义费用（订阅制/免费额度仅供参考）"
                className="whitespace-nowrap text-[11px] font-medium text-accent-ink"
              >
                ≈ {formatUsd(summary.estimated_cost_usd)}
              </span>
            ) : null}
          </div>
          {(summary?.cache_read_tokens ?? 0) > 0 ? (
            <div className="mt-0.5 text-[10.5px] font-mono text-ink-subtle tabular-nums whitespace-nowrap truncate">
              缓存命中 {formatTokens(summary?.cache_read_tokens)}
              {summary?.cache_savings_usd ? ` · 省 ${formatUsd(summary.cache_savings_usd)}` : ""}
            </div>
          ) : null}
        </div>
        <div className="rounded-xl border border-line bg-canvas/70 px-3.5 py-2.5 shadow-[inset_0_1px_0_var(--glass-rim-soft)]">
          <div className="text-[11px] text-ink-subtle flex items-center gap-1">
            <Clock className="size-3" /> 平均 LLM 延迟
          </div>
          <div className="mt-0.5 font-mono text-[15px] font-semibold text-ink tabular-nums">
            {formatLatency(summary?.avg_latency_ms)}
          </div>
        </div>
        <div className="rounded-xl border border-line bg-canvas/70 px-3.5 py-2.5 shadow-[inset_0_1px_0_var(--glass-rim-soft)]">
          <div className="text-[11px] text-ink-subtle flex items-center justify-between gap-1">
            <span className="truncate">当前选中任务 Token</span>
            {jobMetrics && (jobMetrics.llm_calls ?? 0) > 0 ? (
              <span className="shrink-0 font-mono text-[10px] text-ink-subtle tabular-nums">
                {jobMetrics.llm_calls} 次
              </span>
            ) : null}
          </div>
          <div className="mt-0.5 flex flex-wrap items-baseline gap-x-2 gap-y-0.5 font-mono text-[15px] font-semibold text-ink tabular-nums">
            <span className="whitespace-nowrap">
              {jobMetrics ? formatTokens(jobMetrics.total_tokens) : "—"}
            </span>
            {jobMetrics?.estimated_cost_usd !== null && jobMetrics?.estimated_cost_usd !== undefined ? (
              <span
                title="按公开 API 标价估算的当前任务名义费用"
                className="whitespace-nowrap text-[11px] font-medium text-accent-ink"
              >
                ≈ {formatUsd(jobMetrics.estimated_cost_usd)}
              </span>
            ) : null}
          </div>
          {(jobMetrics?.cache_read_tokens ?? 0) > 0 ? (
            <div className="mt-0.5 text-[10.5px] font-mono text-ink-subtle tabular-nums whitespace-nowrap truncate">
              缓存命中 {formatTokens(jobMetrics?.cache_read_tokens)}
              {jobMetrics?.cache_savings_usd ? ` · 省 ${formatUsd(jobMetrics.cache_savings_usd)}` : ""}
            </div>
          ) : null}
        </div>
      </div>

      {stageEntries.length > 0 ? (
        <div className="flex flex-col gap-2">
          <div className="text-[11.5px] font-medium text-ink-muted">各阶段平均耗时分布</div>
          <div className="flex flex-col gap-2">
            {stageEntries.map(([stageKey, avgSec]) => (
              <div key={stageKey} className="flex items-center gap-2.5 text-xs">
                <span className="w-28 truncate font-mono text-[11px] text-ink-muted">{stageKey}</span>
                <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-subtle">
                  <div
                    className="h-full rounded-full bg-accent/85 shadow-[0_0_8px_var(--accent-glow)]"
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
        <div className="rounded-xl border border-line/70 bg-canvas/50 px-3.5 py-6 text-center text-xs text-ink-subtle">
          执行一次任务后，此处会自动汇总各阶段耗时、LLM Token 用量与请求延迟。
        </div>
      )}
    </div>
  );

  if (embedded) return content;

  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between px-4 py-3">
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="flex flex-1 items-center gap-2.5 text-left text-[13.5px] font-medium text-ink hover:text-accent transition-colors cursor-pointer"
        >
          <div className="flex size-8 items-center justify-center rounded-xl bg-subtle text-accent">
            <Activity className="size-4" />
          </div>
          <span>遥测统计与 Token 消耗（SQLite）</span>
          {summary ? (
            <Badge tone="neutral">
              {summary.total_jobs ?? 0} 次任务 · 成功率 {summary.success_rate ?? 100}%
            </Badge>
          ) : null}
        </button>

        <div className="flex items-center gap-2">
          {expanded ? (
            <Button variant="ghost" size="xs" disabled={loading} onClick={() => void loadTelemetry()}>
              <RefreshCw className={`size-3.5 ${loading ? "animate-spin" : ""}`} />
              刷新
            </Button>
          ) : null}
          <ChevronDown
            onClick={() => setExpanded((v) => !v)}
            className={cn(
              "size-4 text-ink-subtle transition-transform duration-200 cursor-pointer",
              expanded ? "rotate-180 text-accent" : ""
            )}
          />
        </div>
      </div>

      <div className="sf-accordion" data-open={expanded ? "true" : "false"}>
        <div>{content}</div>
      </div>
    </Card>
  );
}
