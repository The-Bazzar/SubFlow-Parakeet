import * as React from "react";
import { Check, Copy, ExternalLink, Loader2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { getPlatform } from "@/lib/platform";
import type { HarnessAuthSession, HarnessUsageBucket, HarnessUsageGroup } from "@/lib/types";
import { cn } from "@/lib/utils";

function formatBucketLabel(bucket: HarnessUsageBucket): string {
  if (bucket.window === "5h") return "5 小时配额";
  if (bucket.window === "weekly") return "每周配额";
  return bucket.name || bucket.id || "配额";
}

function formatResetTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "";
  const diffMs = dt.getTime() - Date.now();
  const pad = (n: number) => String(n).padStart(2, "0");
  const stamp = `${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
  if (diffMs <= 0) return `已到重置时间 (${stamp})`;
  const totalMin = Math.round(diffMs / 60000);
  if (totalMin < 60) return `${totalMin} 分钟后重置`;
  const totalHr = Math.floor(totalMin / 60);
  if (totalHr < 24) {
    const remMin = totalMin % 60;
    return `${totalHr} 小时${remMin > 0 ? ` ${remMin} 分` : ""}后重置 (${stamp})`;
  }
  const days = Math.floor(totalHr / 24);
  const remHr = totalHr % 24;
  return `${days} 天${remHr > 0 ? ` ${remHr} 小时` : ""}后重置 (${stamp})`;
}

function quotaBarColor(percent: number): string {
  if (percent <= 15) return "bg-danger";
  if (percent <= 40) return "bg-warn";
  return "bg-ok";
}

function quotaTextColor(percent: number): string {
  if (percent <= 15) return "text-danger";
  if (percent <= 40) return "text-warn";
  return "text-ink";
}

export function HarnessAuthSessionBox({
  session,
  authCode,
  submittingCode,
  copiedUrl,
  onAuthCodeChange,
  onSubmitCode,
  onCopyUrl,
  onCancel,
}: {
  session: HarnessAuthSession;
  authCode: string;
  submittingCode: boolean;
  copiedUrl: boolean;
  onAuthCodeChange: (v: string) => void;
  onSubmitCode: () => void;
  onCopyUrl: (url: string) => void;
  onCancel: () => void;
}) {
  return (
    <div className="rounded-xl border border-accent/35 bg-accent-soft/40 p-3 flex flex-col gap-2.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0 text-xs font-medium text-accent-ink">
          <Loader2 className="size-3.5 animate-spin shrink-0" />
          <span className="truncate">{session.message || "正在等待完成授权..."}</span>
        </div>
        <Button variant="ghost" size="xs" onClick={onCancel}>
          <X className="size-3.5" />
          取消
        </Button>
      </div>

      {session.auth_url ? (
        <div className="flex flex-wrap items-center gap-1.5">
          <div className="min-w-0 flex-1 truncate rounded-lg border border-line bg-surface px-2.5 py-1.5 font-mono text-[11px] text-ink-muted">
            {session.auth_url}
          </div>
          <Button variant="outline" size="xs" onClick={() => onCopyUrl(session.auth_url!)}>
            {copiedUrl ? <Check className="size-3.5 text-ok" /> : <Copy className="size-3.5" />}
            {copiedUrl ? "已复制" : "复制链接"}
          </Button>
          <Button variant="outline" size="xs" onClick={() => void getPlatform().openExternal(session.auth_url!)}>
            <ExternalLink className="size-3.5" />
            浏览器打开
          </Button>
        </div>
      ) : null}

      {session.no_browser ? (
        <div className="flex flex-wrap items-center gap-2">
          <Input
            value={authCode}
            onChange={(e) => onAuthCodeChange(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && authCode.trim()) onSubmitCode();
            }}
            placeholder="在目标浏览器登录完成后，将页面显示的授权码粘贴到此处..."
            mono
            className="flex-1 min-w-[220px]"
          />
          <Button variant="primary" size="sm" disabled={!authCode.trim() || submittingCode} onClick={onSubmitCode}>
            {submittingCode ? <Loader2 className="size-3.5 animate-spin" /> : null}
            提交授权码
          </Button>
        </div>
      ) : null}
    </div>
  );
}

export function HarnessQuotaPanel({ groups }: { groups: HarnessUsageGroup[] }) {
  if (groups.length === 0) return null;

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
      {groups.map((group) => (
        <div key={group.name} className="rounded-lg border border-line bg-surface/80 px-3 py-2.5 flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[12px] font-medium text-ink">{group.name}</span>
            <span className="text-[11px] text-ink-subtle">剩余配额</span>
          </div>
          <div className="flex flex-col gap-2">
            {group.buckets.map((bucket) => {
              const pct = Math.max(0, Math.min(100, bucket.remaining_percent));
              const resetHint = formatResetTime(bucket.reset_time);
              return (
                <div key={bucket.id || bucket.name} className="flex flex-col gap-1">
                  <div className="flex items-center justify-between gap-2 text-[11.5px]">
                    <span className="text-ink-muted">{formatBucketLabel(bucket)}</span>
                    <span className={cn("font-mono font-medium tabular-nums", quotaTextColor(pct))}>{pct}%</span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-subtle">
                    <div
                      className={cn("h-full rounded-full transition-[width] duration-300", quotaBarColor(pct))}
                      style={{ width: `${Math.max(2, pct)}%` }}
                    />
                  </div>
                  {resetHint ? <div className="text-[11px] text-ink-subtle truncate">{resetHint}</div> : null}
                </div>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}
