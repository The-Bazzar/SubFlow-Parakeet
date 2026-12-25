import * as React from "react";
import {
  ArrowLeftRight,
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
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { HarnessAccountInfo } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";
import {
  EFFORT_ENV_KEY_MAP,
  HarnessModelEffortRow,
  isLegacyEffortCompatible,
  isLegacyModelCompatible,
  MODEL_ENV_KEY_MAP,
} from "./harness/HarnessModelEffortRow";
import { HarnessAuthSessionBox, HarnessQuotaPanel } from "./harness/HarnessQuotaPanel";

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

  const [loading, setLoading] = React.useState(false);
  const [busyAction, setBusyAction] = React.useState<string | null>(null);
  const [authCode, setAuthCode] = React.useState("");
  const [submittingCode, setSubmittingCode] = React.useState(false);
  const [copiedUrl, setCopiedUrl] = React.useState(false);
  const [savingModel, setSavingModel] = React.useState(false);

  const hasActiveJob = React.useMemo(
    () => jobs.some((j) => j.status === "running" || j.status === "stopping"),
    [jobs]
  );

  const loadAccount = React.useCallback(
    async (force = false) => {
      setLoading(true);
      try {
        const res = await refreshHarnessAccount(canonical, { includeModels: true, refresh: force });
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
    if (needModels) void loadAccount(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [canonical]);

  const runAuthAction = async (action: "login" | "logout" | "switch", noBrowser = false) => {
    if (!api) return;
    setBusyAction(`${action}:${noBrowser ? "manual" : "browser"}`);
    try {
      const res = await api.triggerHarnessAuth(canonical, action, noBrowser);
      if (action === "logout") {
        if (res.account) await refreshHarnessAccount(canonical, { includeModels: false, refresh: true });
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
      toast.success(clean ? `${effortEnvKey} 已设为 ${clean}（各引擎独立记忆）` : `${effortEnvKey} 已恢复默认`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const cliInstalled = account ? account.installed : Boolean(health?.harness?.active_cli?.ok);
  const cliVersion = account?.version || health?.harness?.active_cli?.version || "";
  const isAuthenticated = Boolean(account?.authenticated);
  const isAuthActive = liveSession?.status === "running" || liveSession?.status === "waiting_code";
  const usageGroups = account?.usage?.available ? account.usage.groups : [];

  return (
    <div className="rounded-xl border border-line bg-canvas/60 p-3.5 flex flex-col gap-3.5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-1 items-center gap-3">
          <div
            className={cn(
              "flex size-9 items-center justify-center rounded-xl shrink-0",
              !cliInstalled ? "bg-danger-soft text-danger" : isAuthenticated ? "bg-ok-soft text-ok" : "bg-warn-soft text-warn"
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
                  {account?.account ? <span className="font-mono text-[12px] font-medium text-ink">{account.account}</span> : null}
                  {account?.auth_method ? (
                    <span className="rounded bg-subtle/80 px-1.5 py-0 text-[11px] text-ink-subtle">{account.auth_method}</span>
                  ) : null}
                  {!account?.account && account?.status_text ? <span className="truncate">{account.status_text}</span> : null}
                </>
              ) : (
                <span>{account?.status_text || "请点击右侧登录 CLI 账号，或切换至 LLM API 直连"}</span>
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5 shrink-0">
          {!cliInstalled ? (
            <Button variant="primary" size="xs" onClick={() => openHarnessWizard(canonical)}>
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
                >
                  {busyAction === "switch:browser" ? <Loader2 className="size-3.5 animate-spin" /> : <ArrowLeftRight className="size-3.5" />}
                  一键切换账号
                </Button>
                {account.supports_no_browser_login ? (
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={hasActiveJob || isAuthActive || Boolean(busyAction)}
                    onClick={() => void runAuthAction("switch", true)}
                  >
                    {busyAction === "switch:manual" ? <Loader2 className="size-3.5 animate-spin" /> : <Link2 className="size-3.5" />}
                    手动链接切换
                  </Button>
                ) : null}
                {account.supports_logout ? (
                  <Button
                    variant="ghost"
                    size="xs"
                    disabled={hasActiveJob || isAuthActive || Boolean(busyAction)}
                    onClick={() => void runAuthAction("logout", false)}
                  >
                    {busyAction === "logout:browser" ? <Loader2 className="size-3.5 animate-spin" /> : <LogOut className="size-3.5" />}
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
                  {busyAction === "login:browser" ? <Loader2 className="size-3.5 animate-spin" /> : <LogIn className="size-3.5" />}
                  浏览器登录
                </Button>
                {account.supports_no_browser_login ? (
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={isAuthActive || Boolean(busyAction)}
                    onClick={() => void runAuthAction("login", true)}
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
            <Button variant="outline" size="xs" onClick={() => openHarnessWizard(canonical)}>
              <Wand2 className="size-3" />
              安装向导
            </Button>
          ) : null}
          <Button variant="ghost" size="xs" onClick={() => openSettingsSection("advanced", { envSearch: "HARNESS" })}>
            <ExternalLink className="size-3" />
            参数
          </Button>
        </div>
      </div>

      {hasActiveJob && cliInstalled && account?.supports_browser_login ? (
        <div className="flex items-center gap-2 rounded-lg border border-warn/30 bg-warn-soft/50 px-3 py-1.5 text-[11.5px] text-ink-muted">
          <ShieldAlert className="size-3.5 shrink-0 text-warn" />
          <span>任务运行中，完成后可切换或退出账号。</span>
        </div>
      ) : null}

      {isAuthActive && liveSession ? (
        <HarnessAuthSessionBox
          session={liveSession}
          authCode={authCode}
          submittingCode={submittingCode}
          copiedUrl={copiedUrl}
          onAuthCodeChange={setAuthCode}
          onSubmitCode={() => void handleSubmitCode()}
          onCopyUrl={(url) => void handleCopyAuthUrl(url)}
          onCancel={() => void handleCancelAuth()}
        />
      ) : null}

      <HarnessQuotaPanel groups={usageGroups} />

      <HarnessModelEffortRow
        canonical={canonical}
        account={account}
        modelEnvKey={modelEnvKey}
        effortEnvKey={effortEnvKey}
        currentModel={currentModel}
        currentEffort={currentEffort}
        savingModel={savingModel}
        onSaveModel={(m) => void saveHarnessModel(m)}
        onSaveEffort={(e) => void saveHarnessEffort(e)}
      />
    </div>
  );
}
