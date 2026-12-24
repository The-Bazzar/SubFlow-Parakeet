import * as React from "react";
import {
  ArrowLeftRight,
  Check,
  Copy,
  ExternalLink,
  KeyRound,
  Link2,
  Loader2,
  LogIn,
  LogOut,
  RefreshCw,
  ShieldAlert,
  UserCheck,
  UserX,
  Wand2,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { getPlatform } from "@/lib/platform";
import type { HarnessAccountInfo, HarnessUsageBucket } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const DEFAULT_EFFORT_OPTIONS: { value: string; label: string }[] = [
  { value: "__default__", label: "默认（跟随 CLI）" },
  { value: "none", label: "none（关闭推理）" },
  { value: "low", label: "low（快速）" },
  { value: "medium", label: "medium（均衡）" },
  { value: "high", label: "high（深度）" },
  { value: "xhigh", label: "xhigh（超高）" },
  { value: "max", label: "max（极限）" },
];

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

const MODEL_ENV_KEY_MAP: Record<string, string> = {
  antigravity: "AGY_MODEL",
  codex: "CODEX_MODEL",
  deepseek: "DSH_MODEL",
};

const EFFORT_ENV_KEY_MAP: Record<string, string> = {
  antigravity: "AGY_EFFORT",
  codex: "CODEX_EFFORT",
  deepseek: "DSH_EFFORT",
};

const AGY_EMBEDDED_EFFORT_RE = /-(none|low|medium|high|xhigh|max)$/i;

function isLegacyEffortCompatible(effort: string, provider: string): boolean {
  const clean = effort.trim().toLowerCase();
  if (!clean) return true;
  if (provider === "antigravity") {
    return ["low", "medium", "high", "xhigh"].includes(clean);
  }
  if (provider === "codex") {
    return ["none", "minimal", "low", "medium", "high", "xhigh"].includes(clean);
  }
  if (provider === "deepseek") {
    return ["none", "low", "medium", "high", "xhigh", "max"].includes(clean);
  }
  return true;
}

function getAgyModelEffortLock(model: string): { locked: boolean; kind: "embedded" | "orchestrator" | null; tier: string } {
  const clean = model.trim();
  if (!clean) return { locked: false, kind: null, tier: "" };
  const match = AGY_EMBEDDED_EFFORT_RE.exec(clean);
  if (match) {
    return { locked: true, kind: "embedded", tier: match[1].toLowerCase() };
  }
  if (clean.toLowerCase().includes("orchestrator")) {
    return { locked: true, kind: "orchestrator", tier: "" };
  }
  return { locked: false, kind: null, tier: "" };
}

function isLegacyModelCompatible(model: string, provider: string): boolean {
  const clean = model.trim().toLowerCase();
  if (!clean) return true;
  if (provider === "antigravity") {
    return !["deepseek-", "gpt-", "codex-", "o1", "o3", "o4"].some((p) => clean.startsWith(p));
  }
  if (provider === "deepseek") {
    return !["gemini-", "claude-", "gpt-", "codex-", "o1", "o3", "o4"].some((p) => clean.startsWith(p));
  }
  if (provider === "codex") {
    return !["deepseek-", "gemini-", "claude-"].some((p) => clean.startsWith(p));
  }
  return true;
}

interface HarnessAccountCardProps {
  provider: string;
  envVals: Record<string, string>;
  onEnvUpdated: (updates: Record<string, string>) => void;
}

export function HarnessAccountCard({ provider, envVals, onEnvUpdated }: HarnessAccountCardProps) {
  const api = useWorkbenchStore((s) => s.api);
  const health = useWorkbenchStore((s) => s.health);
  const harnessAccounts = useWorkbenchStore((s) => s.harnessAccounts);
  const harnessAuthSessions = useWorkbenchStore((s) => s.harnessAuthSessions);
  const jobs = useWorkbenchStore((s) => s.jobs);
  const refreshHarnessAccount = useWorkbenchStore((s) => s.refreshHarnessAccount);
  const openSettingsSection = useWorkbenchStore((s) => s.openSettingsSection);
  const openHarnessWizard = useWorkbenchStore((s) => s.openHarnessWizard);

  const canonical =
    provider === "agy" ? "antigravity" : provider === "openai" ? "codex" : provider === "dsh" ? "deepseek" : provider;

  const account: HarnessAccountInfo | undefined = harnessAccounts[canonical];
  const liveSession = harnessAuthSessions[canonical] ?? account?.auth_session ?? null;
  const modelEnvKey = account?.model_env_key || MODEL_ENV_KEY_MAP[canonical] || "HARNESS_MODEL";
  const effortEnvKey = account?.effort_env_key || EFFORT_ENV_KEY_MAP[canonical] || "HARNESS_EFFORT";
  const scopedModel = (envVals[modelEnvKey] || "").trim();
  const legacyModel = (envVals.HARNESS_MODEL || "").trim();
  const currentModel =
    scopedModel || (legacyModel && isLegacyModelCompatible(legacyModel, canonical) ? legacyModel : "");
  const scopedEffort = (envVals[effortEnvKey] || "").trim().toLowerCase();
  const legacyEffort = (envVals.HARNESS_EFFORT || "").trim().toLowerCase();
  const currentEffort =
    scopedEffort || (legacyEffort && isLegacyEffortCompatible(legacyEffort, canonical) ? legacyEffort : "");
  const agyEffortLock = React.useMemo(
    () => (canonical === "antigravity" ? getAgyModelEffortLock(currentModel) : { locked: false, kind: null, tier: "" }),
    [canonical, currentModel]
  );

  const [loading, setLoading] = React.useState(false);
  const [busyAction, setBusyAction] = React.useState<string | null>(null);
  const [authCode, setAuthCode] = React.useState("");
  const [submittingCode, setSubmittingCode] = React.useState(false);
  const [copiedUrl, setCopiedUrl] = React.useState(false);

  const [customModel, setCustomModel] = React.useState(currentModel);
  const [customModelMode, setCustomModelMode] = React.useState(false);
  const [savingModel, setSavingModel] = React.useState(false);

  const hasActiveJob = React.useMemo(
    () => jobs.some((j) => j.status === "running" || j.status === "stopping"),
    [jobs]
  );

  React.useEffect(() => {
    setCustomModel(currentModel);
    setCustomModelMode(false);
  }, [currentModel, canonical]);

  const loadAccount = React.useCallback(
    async (force = false) => {
      setLoading(true);
      try {
        const res = await refreshHarnessAccount(canonical, {
          includeModels: true,
          refresh: force,
        });
        if (force && res) {
          toast.success(res.authenticated ? `已刷新 ${res.display_name} 账号与模型列表` : `已刷新 ${res.display_name} 状态`);
        }
      } finally {
        setLoading(false);
      }
    },
    [canonical, refreshHarnessAccount]
  );

  React.useEffect(() => {
    const needModels = !account || (account.models?.length ?? 0) === 0 || !account.effort_options?.length;
    if (needModels) {
      void loadAccount(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canonical]);

  const runAuthAction = async (action: "login" | "logout" | "switch", noBrowser = false) => {
    if (!api) return;
    setBusyAction(`${action}:${noBrowser ? "manual" : "browser"}`);
    try {
      const res = await api.triggerHarnessAuth(canonical, action, noBrowser);
      if (action === "logout") {
        if (res.account) {
          await refreshHarnessAccount(canonical, { includeModels: false, refresh: true });
        }
        toast.success("已退出当前 CLI 账号");
      } else if (noBrowser) {
        setAuthCode("");
        toast.info("正在生成手动授权链接，稍后可复制到指定浏览器或无痕窗口完成登录");
      } else {
        toast.info(action === "switch" ? "已退出原账号，请在弹出的浏览器中登录新账号" : "请在弹出的浏览器中完成账号授权");
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAction(null);
    }
  };

  const handleSubmitCode = async () => {
    if (!api || !authCode.trim()) return;
    setSubmittingCode(true);
    try {
      await api.submitHarnessAuthCode(canonical, authCode.trim());
      setAuthCode("");
      toast.info("已提交授权码，正在等待 CLI 完成验证...");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmittingCode(false);
    }
  };

  const handleCancelAuth = async () => {
    if (!api) return;
    try {
      await api.cancelHarnessAuth(canonical);
      toast.info("已取消当前登录流程");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleCopyAuthUrl = async (url: string) => {
    await navigator.clipboard.writeText(url);
    setCopiedUrl(true);
    toast.success("已复制授权链接，可粘贴到任意浏览器配置文件或无痕窗口打开");
    window.setTimeout(() => setCopiedUrl(false), 1800);
  };

  const saveHarnessModel = async (nextModel: string) => {
    if (!api) return;
    setSavingModel(true);
    try {
      const clean = nextModel.trim();
      const updates: Record<string, string> = { [modelEnvKey]: clean };
      if (
        modelEnvKey !== "HARNESS_MODEL" &&
        envVals.HARNESS_MODEL &&
        isLegacyModelCompatible(envVals.HARNESS_MODEL, canonical)
      ) {
        updates.HARNESS_MODEL = "";
      }
      await api.saveEnvConfig({ updates });
      onEnvUpdated(updates);
      setCustomModel(clean);
      setCustomModelMode(false);
      toast.success(
        clean ? `${modelEnvKey} 已切换为 ${clean}（各引擎独立记忆）` : `${modelEnvKey} 已恢复为 CLI 默认`
      );
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingModel(false);
    }
  };

  const saveHarnessEffort = async (nextEffort: string) => {
    if (!api) return;
    const clean = nextEffort === "__default__" ? "" : nextEffort;
    try {
      const updates: Record<string, string> = { [effortEnvKey]: clean };
      if (
        effortEnvKey !== "HARNESS_EFFORT" &&
        envVals.HARNESS_EFFORT &&
        isLegacyEffortCompatible(envVals.HARNESS_EFFORT, canonical)
      ) {
        updates.HARNESS_EFFORT = "";
      }
      await api.saveEnvConfig({ updates });
      onEnvUpdated(updates);
      toast.success(
        clean ? `${effortEnvKey} 已设为 ${clean}（各引擎独立记忆）` : `${effortEnvKey} 已恢复默认`
      );
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const cliInstalled = account ? account.installed : Boolean(health?.harness?.active_cli?.ok);
  const cliVersion = account?.version || health?.harness?.active_cli?.version || "";
  const isAuthenticated = Boolean(account?.authenticated);
  const isAuthActive = liveSession?.status === "running" || liveSession?.status === "waiting_code";
  const models = account?.models || [];
  const usageGroups = account?.usage?.available ? account.usage.groups : [];

  const effortOptions = React.useMemo(() => {
    const base =
      account?.effort_options && account.effort_options.length > 0
        ? account.effort_options.map((opt) => ({
            value: opt.value || "__default__",
            label: opt.label,
          }))
        : DEFAULT_EFFORT_OPTIONS;
    if (currentEffort && !base.some((o) => o.value === currentEffort)) {
      const suffix = canonical === "deepseek" && currentEffort === "xhigh" ? "（自动映射为 high）" : "（当前已设）";
      return [...base, { value: currentEffort, label: `${currentEffort}${suffix}` }];
    }
    return base;
  }, [account?.effort_options, currentEffort, canonical]);

  const modelSelectValue = customModelMode
    ? "__custom__"
    : !currentModel
      ? "__default__"
      : models.some((m) => m.id === currentModel)
        ? currentModel
        : "__custom__";

  return (
    <div className="rounded-xl border border-line bg-canvas/60 p-3.5 flex flex-col gap-3.5">
      {/* Row 1: Account Identity + Actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <div
            className={cn(
              "flex size-9 items-center justify-center rounded-xl shrink-0",
              !cliInstalled
                ? "bg-danger-soft text-danger"
                : isAuthenticated
                  ? "bg-ok-soft text-ok"
                  : "bg-warn-soft text-warn"
            )}
          >
            {isAuthenticated ? <UserCheck className="size-4.5" /> : <UserX className="size-4.5" />}
          </div>

          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-[13.5px] font-medium text-ink">
                {account?.display_name || `${canonical.toUpperCase()} CLI`}
              </span>
              {cliVersion ? (
                <span className="rounded bg-subtle px-1.5 py-0.5 font-mono text-[11px] text-ink-muted">
                  v{cliVersion.replace(/^v/i, "")}
                </span>
              ) : null}
              <Badge tone={!cliInstalled ? "danger" : isAuthenticated ? "ok" : "warn"} dot>
                {!cliInstalled ? "未检测到 CLI" : isAuthenticated ? "已登录" : "未登录"}
              </Badge>
            </div>

            <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-ink-muted">
              {loading && !account ? (
                <span>正在读取 CLI 账号与配额信息...</span>
              ) : !cliInstalled ? (
                <span className="truncate">{account?.status_text || "未检测到可执行文件，请先安装或配置路径"}</span>
              ) : isAuthenticated ? (
                <>
                  {account?.account ? (
                    <span className="font-mono text-[12px] font-medium text-ink">{account.account}</span>
                  ) : null}
                  {account?.auth_method ? (
                    <span className="rounded bg-subtle/80 px-1.5 py-0 text-[11px] text-ink-subtle">
                      {account.auth_method}
                    </span>
                  ) : null}
                  {!account?.account && account?.status_text ? (
                    <span className="truncate">{account.status_text}</span>
                  ) : null}
                </>
              ) : (
                <span>{account?.status_text || "请点击右侧登录 CLI 账号，或切换至 LLM API 直连"}</span>
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 shrink-0">
          {!cliInstalled ? (
            <Button
              variant="primary"
              size="xs"
              onClick={() => openHarnessWizard(canonical)}
            >
              <Wand2 className="size-3.5" />
              安装向导
            </Button>
          ) : null}

          {cliInstalled && account?.supports_browser_login ? (
            isAuthenticated ? (
              <>
                <Button
                  variant="tonal"
                  size="xs"
                  disabled={hasActiveJob || isAuthActive || Boolean(busyAction)}
                  onClick={() => void runAuthAction("switch", false)}
                  title={
                    hasActiveJob
                      ? "当前有进行中的任务，请等待任务完成后再切换账号"
                      : "退出当前账号并打开默认浏览器授权新账号"
                  }
                >
                  {busyAction === "switch:browser" ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <ArrowLeftRight className="size-3.5" />
                  )}
                  一键切换账号
                </Button>
                {account.supports_no_browser_login ? (
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={hasActiveJob || isAuthActive || Boolean(busyAction)}
                    onClick={() => void runAuthAction("switch", true)}
                    title={
                      hasActiveJob
                        ? "当前有进行中的任务，请等待任务完成后再切换账号"
                        : "生成授权链接，方便粘贴到无痕窗口或其他 Chrome 配置文件中切换 Google 账号"
                    }
                  >
                    {busyAction === "switch:manual" ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <Link2 className="size-3.5" />
                    )}
                    手动链接切换
                  </Button>
                ) : null}
                {account.supports_logout ? (
                  <Button
                    variant="ghost"
                    size="xs"
                    disabled={hasActiveJob || isAuthActive || Boolean(busyAction)}
                    onClick={() => void runAuthAction("logout", false)}
                    title={hasActiveJob ? "运行中禁止退出账号" : "退出当前 CLI 登录态"}
                  >
                    {busyAction === "logout:browser" ? (
                      <Loader2 className="size-3.5 animate-spin" />
                    ) : (
                      <LogOut className="size-3.5" />
                    )}
                    退出
                  </Button>
                ) : null}
              </>
            ) : (
              <>
                <Button
                  variant="primary"
                  size="xs"
                  disabled={isAuthActive || Boolean(busyAction)}
                  onClick={() => void runAuthAction("login", false)}
                >
                  {busyAction === "login:browser" ? (
                    <Loader2 className="size-3.5 animate-spin" />
                  ) : (
                    <LogIn className="size-3.5" />
                  )}
                  浏览器登录
                </Button>
                {account.supports_no_browser_login ? (
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={isAuthActive || Boolean(busyAction)}
                    onClick={() => void runAuthAction("login", true)}
                    title="复制链接到指定浏览器或无痕窗口完成登录"
                  >
                    <Link2 className="size-3.5" />
                    手动链接登录
                  </Button>
                ) : null}
              </>
            )
          ) : canonical === "deepseek" ? (
            <Button
              variant="outline"
              size="xs"
              onClick={() => openSettingsSection("advanced", { envSearch: "DEEPSEEK_API_KEY" })}
            >
              <KeyRound className="size-3.5" />
              配置 DEEPSEEK_API_KEY
            </Button>
          ) : null}

          <Button
            variant="ghost"
            size="iconSm"
            disabled={loading}
            onClick={() => void loadAccount(true)}
            title="刷新当前账号状态、配额与模型列表"
          >
            <RefreshCw className={cn("size-3.5", loading ? "animate-spin" : "")} />
          </Button>
          {cliInstalled ? (
            <Button
              variant="outline"
              size="xs"
              onClick={() => openHarnessWizard(canonical)}
              title="打开安装与配置向导（安装/更新 Codex、DeepSeek 或 Antigravity CLI）"
            >
              <Wand2 className="size-3" />
              安装向导
            </Button>
          ) : null}
          <Button
            variant="ghost"
            size="xs"
            onClick={() => openSettingsSection("advanced", { envSearch: "HARNESS" })}
          >
            <ExternalLink className="size-3" />
            参数
          </Button>
        </div>
      </div>

      {/* Running-job safety hint */}
      {hasActiveJob && cliInstalled && account?.supports_browser_login ? (
        <div className="flex items-center gap-2 rounded-lg border border-warn/30 bg-warn-soft/50 px-3 py-1.5 text-[11.5px] text-ink-muted">
          <ShieldAlert className="size-3.5 shrink-0 text-warn" />
          <span>当前有进行中的任务，为避免中断翻译会话，账号切换与退出将在任务完成后解锁。</span>
        </div>
      ) : null}

      {/* Active interactive login / switch progress panel */}
      {isAuthActive && liveSession ? (
        <div className="rounded-xl border border-accent/35 bg-accent-soft/40 p-3 flex flex-col gap-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0 text-xs font-medium text-accent-ink">
              <Loader2 className="size-3.5 animate-spin shrink-0" />
              <span className="truncate">{liveSession.message || "正在等待完成授权..."}</span>
            </div>
            <Button variant="ghost" size="xs" onClick={() => void handleCancelAuth()}>
              <X className="size-3.5" />
              取消
            </Button>
          </div>

          {liveSession.auth_url ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <div className="min-w-0 flex-1 truncate rounded-lg border border-line bg-surface px-2.5 py-1.5 font-mono text-[11px] text-ink-muted">
                {liveSession.auth_url}
              </div>
              <Button variant="outline" size="xs" onClick={() => void handleCopyAuthUrl(liveSession.auth_url!)}>
                {copiedUrl ? <Check className="size-3.5 text-ok" /> : <Copy className="size-3.5" />}
                {copiedUrl ? "已复制" : "复制链接"}
              </Button>
              <Button
                variant="outline"
                size="xs"
                onClick={() => void getPlatform().openExternal(liveSession.auth_url!)}
              >
                <ExternalLink className="size-3.5" />
                浏览器打开
              </Button>
            </div>
          ) : null}

          {liveSession.no_browser ? (
            <div className="flex flex-wrap items-center gap-2">
              <Input
                value={authCode}
                onChange={(e) => setAuthCode(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && authCode.trim()) void handleSubmitCode();
                }}
                placeholder="在目标浏览器登录完成后，将页面显示的授权码粘贴到此处..."
                mono
                className="flex-1 min-w-[220px]"
              />
              <Button
                variant="primary"
                size="sm"
                disabled={!authCode.trim() || submittingCode}
                onClick={() => void handleSubmitCode()}
              >
                {submittingCode ? <Loader2 className="size-3.5 animate-spin" /> : null}
                提交授权码
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}

      {/* Row 2: Live Quota Bars (Antigravity usage --json) */}
      {usageGroups.length > 0 ? (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
          {usageGroups.map((group) => (
            <div key={group.name} className="rounded-lg border border-line bg-surface/80 px-3 py-2.5 flex flex-col gap-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[12px] font-medium text-ink">{group.name}</span>
                <span className="text-[10.5px] text-ink-subtle">剩余配额</span>
              </div>
              <div className="flex flex-col gap-2">
                {group.buckets.map((bucket) => {
                  const pct = Math.max(0, Math.min(100, bucket.remaining_percent));
                  const resetHint = formatResetTime(bucket.reset_time);
                  return (
                    <div key={bucket.id || bucket.name} className="flex flex-col gap-1">
                      <div className="flex items-center justify-between gap-2 text-[11.5px]">
                        <span className="text-ink-muted">{formatBucketLabel(bucket)}</span>
                        <span className={cn("font-mono font-medium tabular-nums", quotaTextColor(pct))}>
                          {pct}%
                        </span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-subtle">
                        <div
                          className={cn("h-full rounded-full transition-[width] duration-300", quotaBarColor(pct))}
                          style={{ width: `${Math.max(2, pct)}%` }}
                        />
                      </div>
                      {resetHint ? (
                        <div className="text-[10.5px] text-ink-subtle truncate">{resetHint}</div>
                      ) : null}
                    </div>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {/* Row 3: Inline Harness Model & Effort Pickers */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 border-t border-line/80 pt-3">
        <div className="md:col-span-2 flex flex-col gap-1">
          <div className="flex items-center justify-between">
            <label className="text-xs text-ink-muted">
              Harness 模型 ({modelEnvKey} · 独立记忆)
              {models.length > 0 ? ` · 已发现 ${models.length} 个` : ""}
            </label>
          </div>
          {models.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <Select
                value={modelSelectValue}
                onValueChange={(v) => {
                  if (v === "__default__") {
                    setCustomModelMode(false);
                    void saveHarnessModel("");
                  } else if (v === "__custom__") {
                    setCustomModelMode(true);
                  } else {
                    setCustomModelMode(false);
                    void saveHarnessModel(v);
                  }
                }}
              >
                <SelectTrigger className="flex-1 min-w-[200px]">
                  <SelectValue placeholder="跟随 CLI 默认模型" />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="__default__">跟随 CLI 默认模型</SelectItem>
                    {models.map((m) => (
                      <SelectItem key={m.id} value={m.id}>
                        {m.label || m.id}
                      </SelectItem>
                    ))}
                    <SelectItem value="__custom__">自定义模型 ID（手动输入）</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
              {modelSelectValue === "__custom__" ? (
                <div className="flex items-center gap-1.5 flex-1 min-w-[180px]">
                  <Input
                    value={customModel}
                    onChange={(e) => setCustomModel(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") void saveHarnessModel(customModel);
                    }}
                    placeholder="输入自定义模型 ID"
                    mono
                    className="flex-1"
                  />
                  <Button
                    variant="primary"
                    size="xs"
                    disabled={savingModel}
                    onClick={() => void saveHarnessModel(customModel)}
                  >
                    应用
                  </Button>
                </div>
              ) : null}
            </div>
          ) : (
            <div className="flex items-center gap-1.5">
              <Input
                value={customModel}
                onChange={(e) => setCustomModel(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void saveHarnessModel(customModel);
                }}
                placeholder="留空跟随 CLI 默认，或输入指定模型 ID"
                mono
                className="flex-1"
              />
              <Button
                variant="outline"
                size="xs"
                disabled={savingModel}
                onClick={() => void saveHarnessModel(customModel)}
              >
                应用
              </Button>
            </div>
          )}
          {account?.model_hint ? (
            <div className="text-[11px] text-ink-subtle leading-snug">{account.model_hint}</div>
          ) : null}
        </div>

        <div className="flex flex-col gap-1">
          <label className="text-xs text-ink-muted">推理强度 ({effortEnvKey} · 独立记忆)</label>
          {agyEffortLock.locked ? (
            <Select value="__locked__" disabled>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="__locked__">
                    {agyEffortLock.kind === "embedded"
                      ? `已由所选模型内置 (${agyEffortLock.tier})`
                      : "该模型自动调度（不传 --effort）"}
                  </SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          ) : (
            <Select
              value={currentEffort || "__default__"}
              onValueChange={(v) => void saveHarnessEffort(v)}
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {effortOptions.map((opt) => (
                    <SelectItem key={opt.value} value={opt.value}>
                      {opt.label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          )}
          <div className="text-[11px] text-ink-subtle leading-snug">
            {agyEffortLock.locked
              ? agyEffortLock.kind === "embedded"
                ? `所选模型已固定推理档位（${agyEffortLock.tier}），运行时不会冲突传参；如需换深度请在左侧直接切对应档位模型`
                : "Orchestrator 模型由服务端自动调度推理强度，运行时会自动跳过 --effort"
              : account?.effort_hint || ""}
          </div>
        </div>
      </div>
    </div>
  );
}
