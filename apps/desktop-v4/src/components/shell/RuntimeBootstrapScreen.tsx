import * as React from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Circle,
  Globe,
  Loader2,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { BootstrapProgress } from "@/lib/platform";

interface StepDef {
  id: string;
  label: string;
  sublabel: string;
}

const STEPS: StepDef[] = [
  { id: "copying_runtime", label: "部署核心工作台组件", sublabel: "解压至本地用户数据目录（免管理员权限）" },
  { id: "syncing_deps", label: "自动配置 Python 3.13 与桌面服务", sublabel: "使用内置 uv 创建独立隔离环境，不污染系统" },
  { id: "initializing_config", label: "初始化默认配置与模板", sublabel: "生成 .env、providers.json 与双语字幕样式" },
  { id: "starting_server", label: "启动本地工作台服务", sublabel: "完成后自动进入三步新手向导" },
];

const PHASE_INDEX: Record<string, number> = {
  idle: -1,
  copying_runtime: 0,
  syncing_deps: 1,
  initializing_config: 2,
  starting_server: 3,
  ready: 4,
};

export interface RuntimeBootstrapScreenProps {
  progress: BootstrapProgress;
  onRetry: (proxyUrl?: string) => Promise<void>;
}

export function RuntimeBootstrapScreen({ progress, onRetry }: RuntimeBootstrapScreenProps) {
  const [logsExpanded, setLogsExpanded] = React.useState(false);
  const [proxyUrl, setProxyUrl] = React.useState("");
  const [retrying, setRetrying] = React.useState(false);
  const logBoxRef = React.useRef<HTMLDivElement | null>(null);

  const isFailed = progress.phase === "failed";
  const activeStepIdx = React.useMemo(() => {
    if (isFailed) {
      if (progress.percent >= 90) return 3;
      if (progress.percent >= 80) return 2;
      if (progress.percent >= 20) return 1;
      return 0;
    }
    return PHASE_INDEX[progress.phase] ?? 0;
  }, [isFailed, progress.phase, progress.percent]);

  React.useEffect(() => {
    if (isFailed) setLogsExpanded(true);
  }, [isFailed]);

  React.useEffect(() => {
    if (logsExpanded && logBoxRef.current) {
      logBoxRef.current.scrollTop = logBoxRef.current.scrollHeight;
    }
  }, [logsExpanded, progress.logs.length]);

  const handleRetry = async () => {
    setRetrying(true);
    try {
      await onRetry(proxyUrl.trim() || undefined);
    } finally {
      setRetrying(false);
    }
  };

  const pct = Math.max(0, Math.min(100, Math.round(progress.percent || 0)));

  return (
    <div className="flex flex-1 items-center justify-center overflow-auto bg-canvas/50 p-6">
      <div className="sf-glass-overlay w-full max-w-[580px] rounded-3xl p-6 shadow-[var(--shadow-modal)]">
        <div className="flex items-start gap-3.5">
          <div
            className={
              isFailed
                ? "flex size-11 shrink-0 items-center justify-center rounded-xl bg-danger-soft text-danger"
                : "flex size-11 shrink-0 items-center justify-center rounded-xl bg-accent-soft text-accent"
            }
          >
            {isFailed ? (
              <AlertCircle className="size-5" />
            ) : (
              <Sparkles className="size-5" />
            )}
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-[16px] font-semibold text-ink">
              {progress.title || "首次启动 · 正在初始化运行环境"}
            </div>
            <div className="mt-1 text-[12.5px] text-ink-muted">
              {isFailed
                ? "初始化过程中遇到网络或环境异常，无需打开黑框，可直接在此调整代理并重试。"
                : "开箱即用：全自动在独立目录配置运行环境，仅首次启动需要（约 1~2 分钟）。"}
            </div>
          </div>
        </div>

        {/* Progress Bar */}
        <div className="mt-5">
          <div className="mb-1.5 flex items-center justify-between text-[12px]">
            <span className="truncate font-mono text-ink-muted max-w-[440px]">
              {progress.detail || "正在准备..."}
            </span>
            <span className="shrink-0 font-mono font-medium tabular-nums text-ink">{pct}%</span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-subtle">
            <div
              className={`h-full rounded-full transition-all duration-300 ${
                isFailed ? "bg-danger" : "bg-accent"
              }`}
              style={{ width: `${Math.max(4, pct)}%` }}
            />
          </div>
        </div>

        {/* 4 Steps */}
        <div className="mt-5 flex flex-col gap-2.5 rounded-xl border border-line bg-canvas/60 p-3.5">
          {STEPS.map((step, idx) => {
            const done = idx < activeStepIdx;
            const current = idx === activeStepIdx;
            const failedHere = isFailed && current;
            return (
              <div key={step.id} className="flex items-start gap-2.5">
                <div className="mt-0.5 shrink-0">
                  {failedHere ? (
                    <AlertCircle className="size-4 text-danger" />
                  ) : done ? (
                    <CheckCircle2 className="size-4 text-emerald-500" />
                  ) : current ? (
                    <Loader2 className="size-4 animate-spin text-accent" />
                  ) : (
                    <Circle className="size-4 text-ink-subtle/50" />
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <div
                    className={`text-[13px] font-medium ${
                      failedHere
                        ? "text-danger"
                        : current || done
                          ? "text-ink"
                          : "text-ink-subtle"
                    }`}
                  >
                    {step.label}
                  </div>
                  <div className="text-[11.5px] text-ink-muted">{step.sublabel}</div>
                </div>
              </div>
            );
          })}
        </div>

        {/* Failure & Inline Proxy Retry */}
        {isFailed ? (
          <div className="mt-4 rounded-xl border border-danger/30 bg-danger-soft/50 p-3.5">
            <div className="text-[12.5px] font-medium text-danger">
              {progress.error || "环境初始化失败"}
            </div>
            <div className="mt-3 flex flex-col gap-2">
              <label className="text-[12px] font-medium text-ink">
                可选：指定 HTTP/HTTPS 本地代理（如 Clash / v2rayN）
              </label>
              <div className="flex items-center gap-2">
                <Input
                  mono
                  value={proxyUrl}
                  onChange={(e) => setProxyUrl(e.target.value)}
                  leadingIcon={<Globe className="size-3.5" />}
                  placeholder="http://127.0.0.1:7890（留空则自动读取系统代理）"
                  disabled={retrying}
                />
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => void handleRetry()}
                  disabled={retrying}
                  className="shrink-0"
                >
                  {retrying ? (
                    <Loader2 className="mr-1.5 size-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="mr-1.5 size-3.5" />
                  )}
                  重试初始化
                </Button>
              </div>
            </div>
          </div>
        ) : null}

        {/* Collapsible Live Log */}
        <div className="mt-4">
          <button
            type="button"
            onClick={() => setLogsExpanded((v) => !v)}
            className="flex items-center gap-1.5 text-[12px] text-ink-muted hover:text-ink cursor-pointer"
          >
            {logsExpanded ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
            <span>
              {logsExpanded ? "收起初始化日志" : `查看初始化日志（${progress.logs.length} 行）`}
            </span>
          </button>
          {logsExpanded ? (
            <div
              ref={logBoxRef}
              className="mt-2 max-h-40 overflow-y-auto rounded-lg border border-line bg-canvas p-2.5 font-mono text-[11px] leading-relaxed text-ink-muted"
            >
              {progress.logs.length === 0 ? (
                <div className="text-ink-subtle">等待输出...</div>
              ) : (
                progress.logs.map((line, i) => (
                  <div key={`${i}-${line.slice(0, 16)}`} className="break-all">
                    {line}
                  </div>
                ))
              )}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
