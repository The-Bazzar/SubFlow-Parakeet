import * as React from "react";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  FolderSearch,
  KeyRound,
  Link2,
  Loader2,
  LogIn,
  RefreshCw,
  Terminal,
  Wand2,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { getPlatform } from "@/lib/platform";
import type { HarnessInstallGuide } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const PROVIDERS: { id: "antigravity" | "codex" | "deepseek"; short: string; cli: string }[] = [
  { id: "antigravity", short: "Antigravity", cli: "agy" },
  { id: "codex", short: "OpenAI Codex", cli: "codex" },
  { id: "deepseek", short: "DeepSeek", cli: "dsh" },
];

interface HarnessInstallWizardProps {
  onEnvUpdated?: (updates: Record<string, string>) => void;
}

export function HarnessInstallWizard({ onEnvUpdated }: HarnessInstallWizardProps) {
  const api = useWorkbenchStore((s) => s.api);
  const open = useWorkbenchStore((s) => s.harnessWizardOpen);
  const initialProvider = useWorkbenchStore((s) => s.harnessWizardProvider);
  const closeHarnessWizard = useWorkbenchStore((s) => s.closeHarnessWizard);
  const harnessAccounts = useWorkbenchStore((s) => s.harnessAccounts);
  const harnessAuthSessions = useWorkbenchStore((s) => s.harnessAuthSessions);
  const harnessInstallSessions = useWorkbenchStore((s) => s.harnessInstallSessions);
  const harnessInstallTick = useWorkbenchStore((s) => s.harnessInstallTick);
  const refreshHealth = useWorkbenchStore((s) => s.refreshHealth);
  const refreshHarnessAccount = useWorkbenchStore((s) => s.refreshHarnessAccount);

  const [selected, setSelected] = React.useState<"antigravity" | "codex" | "deepseek">("antigravity");
  const [guides, setGuides] = React.useState<Record<string, HarnessInstallGuide>>({});
  const [loading, setLoading] = React.useState(false);
  const [copiedCmd, setCopiedCmd] = React.useState<string | null>(null);
  const [apiKeyInput, setApiKeyInput] = React.useState("");
  const [savingKey, setSavingKey] = React.useState(false);
  const [authCode, setAuthCode] = React.useState("");
  const [submittingCode, setSubmittingCode] = React.useState(false);
  const [activating, setActivating] = React.useState(false);
  const logRef = React.useRef<HTMLDivElement | null>(null);

  React.useEffect(() => {
    if (!open) return;
    if (initialProvider === "codex" || initialProvider === "deepseek" || initialProvider === "antigravity") {
      setSelected(initialProvider);
    }
  }, [open, initialProvider]);

  const fetchGuide = React.useCallback(
    async (prov: string, syncAccount = false) => {
      if (!api) return;
      setLoading(true);
      try {
        const res = await api.getHarnessInstallGuide(prov);
        setGuides((prev) => ({ ...prev, [prov]: res }));
        if (syncAccount) {
          await refreshHarnessAccount(prov, { includeModels: true, refresh: true });
          void refreshHealth();
        }
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      } finally {
        setLoading(false);
      }
    },
    [api, refreshHarnessAccount, refreshHealth]
  );

  React.useEffect(() => {
    if (!open) return;
    setApiKeyInput("");
    setAuthCode("");
    void fetchGuide(selected, true);
  }, [open, selected, fetchGuide, harnessInstallTick]);

  // Refresh guide when auth finishes inside wizard
  const liveAccount = harnessAccounts[selected];
  const liveAuthSession = harnessAuthSessions[selected] ?? liveAccount?.auth_session ?? null;
  const liveInstallSession = harnessInstallSessions[selected] ?? guides[selected]?.install_session ?? null;

  React.useEffect(() => {
    if (!open) return;
    if (liveAuthSession?.status === "succeeded") {
      void fetchGuide(selected);
    }
  }, [open, selected, liveAuthSession?.status, fetchGuide]);

  React.useEffect(() => {
    if (logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight;
    }
  }, [liveInstallSession?.logs?.length]);

  const guide = guides[selected];
  const installed = guide ? Boolean(guide.installed) : Boolean(liveAccount?.installed);
  const authenticated = guide ? Boolean(guide.authenticated || liveAccount?.authenticated) : Boolean(liveAccount?.authenticated);
  const versionText = guide?.version || liveAccount?.version || "";
  const executablePath = guide?.executable || liveAccount?.executable || "";
  const isInstalling = liveInstallSession?.status === "running";
  const isAuthActive = liveAuthSession?.status === "running" || liveAuthSession?.status === "waiting_code";
  const allPrereqsOk = Boolean(guide && guide.prereqs.every((p) => p.ok));

  const copyText = async (key: string, text: string, tip = "已复制命令到剪贴板") => {
    await navigator.clipboard.writeText(text);
    setCopiedCmd(key);
    toast.success(tip);
    window.setTimeout(() => setCopiedCmd((cur) => (cur === key ? null : cur)), 1800);
  };

  const handleStartInstall = async () => {
    if (!api) return;
    try {
      await api.startHarnessInstall(selected);
      toast.info(`已开始后台安装 ${guide?.display_name || selected}`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleCancelInstall = async () => {
    if (!api) return;
    try {
      await api.cancelHarnessInstall(selected);
      toast.info("已取消安装");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handlePickExecutable = async () => {
    if (!api || !guide) return;
    const isWin = guide.platform === "windows";
    const files = await getPlatform().pickFiles({
      title: `选择 ${guide.display_name} 可执行文件`,
      multi: false,
      filters: isWin ? [{ name: "可执行文件", extensions: ["exe", "cmd", "bat", "ps1"] }] : undefined,
    });
    const picked = files[0];
    if (!picked) return;
    try {
      const updates = { [guide.path_env_key]: picked };
      await api.saveEnvConfig({ updates });
      onEnvUpdated?.(updates);
      await fetchGuide(selected, true);
      toast.success(`已将 ${guide.path_env_key} 设为指定路径并重新检测`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleClearCustomPath = async () => {
    if (!api || !guide) return;
    try {
      const updates = { [guide.path_env_key]: "" };
      await api.saveEnvConfig({ updates });
      onEnvUpdated?.(updates);
      await fetchGuide(selected, true);
      toast.success(`已清除 ${guide.path_env_key} 自定义覆盖，改为自动探测系统 CLI`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleTriggerLogin = async (noBrowser = false) => {
    if (!api) return;
    try {
      await api.triggerHarnessAuth(selected, "login", noBrowser);
      setAuthCode("");
      toast.info(noBrowser ? "正在生成手动授权链接..." : "请在弹出的浏览器窗口中完成登录授权");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleSubmitAuthCode = async () => {
    if (!api || !authCode.trim()) return;
    setSubmittingCode(true);
    try {
      await api.submitHarnessAuthCode(selected, authCode.trim());
      setAuthCode("");
      toast.info("已提交授权码，正在完成验证...");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmittingCode(false);
    }
  };

  const handleSaveApiKey = async () => {
    if (!api || !guide?.auth_step.env_key || !apiKeyInput.trim()) return;
    setSavingKey(true);
    try {
      const updates = { [guide.auth_step.env_key]: apiKeyInput.trim() };
      await api.saveEnvConfig({ updates });
      onEnvUpdated?.(updates);
      setApiKeyInput("");
      await Promise.all([
        fetchGuide(selected),
        refreshHarnessAccount(selected, { includeModels: false, refresh: true }),
      ]);
      void refreshHealth();
      toast.success(`已保存 ${guide.auth_step.env_key} 到 .env`);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingKey(false);
    }
  };

  const handleActivateProvider = async () => {
    if (!api) return;
    setActivating(true);
    try {
      const updates = { SEMANTIC_BACKEND: "harness", HARNESS_PROVIDER: selected };
      await api.saveEnvConfig({ updates });
      onEnvUpdated?.(updates);
      await refreshHarnessAccount(selected, { includeModels: selected === "antigravity", refresh: true });
      void refreshHealth();
      toast.success(`已将默认翻译引擎切换为 ${guide?.display_name || selected}`);
      closeHarnessWizard();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setActivating(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(v) => (!v ? closeHarnessWizard() : undefined)}>
      <DialogContent className="max-w-2xl p-0 overflow-hidden flex flex-col max-h-[86vh]">
        <div className="px-5 pt-5 pb-3.5 border-b border-line">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Wand2 className="size-4 text-accent" />
              <span>AI Harness CLI 安装与配置向导</span>
            </DialogTitle>
            <DialogDescription>
              检测本机前置依赖、一键安装或指定外部 CLI，并完成账号授权或 API Key 配置。
            </DialogDescription>
          </DialogHeader>

          {/* Provider selector tabs */}
          <div className="mt-3.5 grid grid-cols-3 gap-2">
            {PROVIDERS.map((item) => {
              const active = selected === item.id;
              const acc = harnessAccounts[item.id];
              const g = guides[item.id];
              const isOk = acc ? acc.installed : g?.installed;
              const isAuthed = acc ? acc.authenticated : g?.authenticated;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSelected(item.id)}
                  className={cn(
                    "flex items-center justify-between gap-2 rounded-xl border px-3 py-2 text-left transition-colors cursor-pointer",
                    active
                      ? "border-accent/60 bg-accent-soft/60 text-accent-ink"
                      : "border-line bg-surface hover:bg-subtle/60 text-ink"
                  )}
                >
                  <div className="min-w-0">
                    <div className="text-[12.5px] font-medium truncate">{item.short}</div>
                    <div className="font-mono text-[10.5px] text-ink-subtle">{item.cli}</div>
                  </div>
                  <span
                    className={cn(
                      "size-2 rounded-full shrink-0",
                      isOk && isAuthed ? "bg-ok" : isOk ? "bg-warn" : "bg-ink-subtle/40"
                    )}
                    title={isOk && isAuthed ? "已安装并就绪" : isOk ? "已安装待认证" : "未检测到或未检测"}
                  />
                </button>
              );
            })}
          </div>
        </div>

        <div className="flex-1 overflow-y-auto px-5 py-4 flex flex-col gap-4">
          {loading && !guide ? (
            <div className="py-12 flex flex-col items-center justify-center gap-2 text-xs text-ink-muted">
              <Loader2 className="size-5 animate-spin text-accent" />
              <span>正在探测前置环境与安装状态...</span>
            </div>
          ) : guide ? (
            <>
              {/* Provider tagline + overall badge */}
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-canvas/70 px-3.5 py-2.5">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-[13px] font-semibold text-ink">{guide.display_name}</span>
                    {installed ? (
                      <Badge tone={authenticated ? "ok" : "warn"} dot>
                        {versionText ? `已安装 ${versionText}` : "已安装"}
                        {authenticated ? " · 已认证" : " · 待登录"}
                      </Badge>
                    ) : (
                      <Badge tone="neutral" dot>
                        未安装
                      </Badge>
                    )}
                  </div>
                  <div className="mt-0.5 text-xs text-ink-muted">{guide.tagline}</div>
                </div>
                <div className="flex items-center gap-1.5 shrink-0">
                  <Button
                    variant="ghost"
                    size="xs"
                    disabled={loading}
                    onClick={() => void fetchGuide(selected, true)}
                  >
                    <RefreshCw className={cn("size-3.5", loading ? "animate-spin" : "")} />
                    重新检测
                  </Button>
                  <Button
                    variant="ghost"
                    size="xs"
                    onClick={() => void getPlatform().openExternal(guide.docs_url)}
                  >
                    <ExternalLink className="size-3.5" />
                    官方文档
                  </Button>
                </div>
              </div>

              {/* Step 1: Prerequisites */}
              <div className="rounded-xl border border-line bg-surface p-3.5 flex flex-col gap-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span
                      className={cn(
                        "flex size-5 items-center justify-center rounded-full text-[11px] font-semibold",
                        allPrereqsOk ? "bg-ok-soft text-ok" : "bg-warn-soft text-warn"
                      )}
                    >
                      {allPrereqsOk ? <Check className="size-3" /> : "1"}
                    </span>
                    <span className="text-[13px] font-medium text-ink">步骤 1 · 运行时环境检测</span>
                  </div>
                  {guide.proxy_active && guide.proxy_url ? (
                    <span className="rounded bg-subtle px-2 py-0.5 font-mono text-[10.5px] text-ink-muted">
                      自动继承代理 {guide.proxy_url}
                    </span>
                  ) : null}
                </div>

                <div className="flex flex-col gap-2">
                  {guide.prereqs.map((item) => (
                    <div
                      key={item.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line/80 bg-canvas/50 px-3 py-2"
                    >
                      <div className="flex items-start gap-2 min-w-0">
                        {item.ok ? (
                          <CheckCircle2 className="size-4 text-ok shrink-0 mt-0.5" />
                        ) : (
                          <AlertTriangle className={cn("size-4 shrink-0 mt-0.5", item.warn ? "text-warn" : "text-danger")} />
                        )}
                        <div className="min-w-0">
                          <div className="text-[12.5px] font-medium text-ink">{item.label}</div>
                          <div className="text-[11.5px] text-ink-muted">{item.detail}</div>
                        </div>
                      </div>

                      {!item.ok ? (
                        <div className="flex items-center gap-1.5 shrink-0">
                          {item.install_hint ? (
                            <Button
                              variant="outline"
                              size="xs"
                              onClick={() => void copyText(`prereq-${item.id}`, item.install_hint!, "已复制安装命令")}
                            >
                              {copiedCmd === `prereq-${item.id}` ? (
                                <Check className="size-3 text-ok" />
                              ) : (
                                <Copy className="size-3" />
                              )}
                              复制安装命令
                            </Button>
                          ) : null}
                          {item.download_url ? (
                            <Button
                              variant="outline"
                              size="xs"
                              onClick={() => void getPlatform().openExternal(item.download_url!)}
                            >
                              <ExternalLink className="size-3" />
                              前往下载
                            </Button>
                          ) : null}
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>

              {/* Step 2: Install or Locate CLI */}
              <div className="rounded-xl border border-line bg-surface p-3.5 flex flex-col gap-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span
                      className={cn(
                        "flex size-5 items-center justify-center rounded-full text-[11px] font-semibold",
                        installed ? "bg-ok-soft text-ok" : "bg-accent-soft text-accent-ink"
                      )}
                    >
                      {installed ? <Check className="size-3" /> : "2"}
                    </span>
                    <span className="text-[13px] font-medium text-ink">步骤 2 · 安装或指定 CLI 可执行文件</span>
                  </div>
                  {executablePath ? (
                    <span className="max-w-[260px] truncate font-mono text-[10.5px] text-ink-subtle" title={executablePath}>
                      {executablePath}
                    </span>
                  ) : null}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    variant={installed ? "outline" : "primary"}
                    size="sm"
                    disabled={!guide.can_auto_install || isInstalling}
                    onClick={() => void handleStartInstall()}
                    title={guide.auto_install_blocked_reason || guide.auto_install_command_display}
                  >
                    {isInstalling ? <Loader2 className="size-3.5 animate-spin" /> : <Download className="size-3.5" />}
                    {isInstalling ? "正在后台安装..." : guide.auto_install_label}
                  </Button>

                  {isInstalling ? (
                    <Button variant="ghost" size="sm" onClick={() => void handleCancelInstall()}>
                      <X className="size-3.5" />
                      取消安装
                    </Button>
                  ) : null}

                  <Button variant="outline" size="sm" onClick={() => void handlePickExecutable()}>
                    <FolderSearch className="size-3.5" />
                    已安装？选择可执行文件
                  </Button>

                  {guide.configured_path ? (
                    <Button variant="ghost" size="sm" onClick={() => void handleClearCustomPath()}>
                      <X className="size-3.5" />
                      清除自定义路径
                    </Button>
                  ) : null}
                </div>

                {guide.configured_path && !installed ? (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warn/40 bg-warn-soft/50 px-3 py-2 text-xs">
                    <div className="min-w-0 flex-1 text-ink">
                      <div className="font-medium">
                        检测到 .env 中配置了失效的自定义路径 <code className="font-mono">{guide.path_env_key}</code>
                      </div>
                      <div className="mt-0.5 truncate font-mono text-[11px] text-ink-muted" title={guide.configured_path}>
                        当前值：{guide.configured_path}
                      </div>
                      {guide.auto_detected_path ? (
                        <div className="mt-0.5 truncate text-[11px] text-ok">
                          本机已检测到可用 CLI：{guide.auto_detected_path}
                        </div>
                      ) : null}
                    </div>
                    <Button variant="tonal" size="xs" onClick={() => void handleClearCustomPath()}>
                      清除覆盖并自动探测
                    </Button>
                  </div>
                ) : null}

                {!guide.can_auto_install && guide.auto_install_blocked_reason ? (
                  <div className="text-xs text-warn">{guide.auto_install_blocked_reason}</div>
                ) : null}

                {/* Live installer log console */}
                {liveInstallSession && (liveInstallSession.status === "running" || liveInstallSession.logs.length > 0) ? (
                  <div className="flex flex-col gap-1.5">
                    <div className="flex items-center justify-between text-[11.5px]">
                      <span className="inline-flex items-center gap-1.5 text-ink-muted">
                        <Terminal className="size-3.5" />
                        <span>{liveInstallSession.message}</span>
                      </span>
                      <Badge
                        tone={
                          liveInstallSession.status === "succeeded"
                            ? "ok"
                            : liveInstallSession.status === "failed"
                              ? "danger"
                              : liveInstallSession.status === "running"
                                ? "accent"
                                : "neutral"
                        }
                      >
                        {liveInstallSession.status === "running"
                          ? "安装中"
                          : liveInstallSession.status === "succeeded"
                            ? "已完成"
                            : liveInstallSession.status === "failed"
                              ? "失败"
                              : "已取消"}
                      </Badge>
                    </div>
                    <div
                      ref={logRef}
                      className="max-h-36 overflow-y-auto rounded-lg border border-line bg-[#0d1016] px-3 py-2 font-mono text-[11px] leading-relaxed text-[#dbe4f0]"
                    >
                      {liveInstallSession.logs.length === 0 ? (
                        <div className="text-[#64748b]">正在等待安装输出...</div>
                      ) : (
                        liveInstallSession.logs.map((line, idx) => (
                          <div key={idx} className="whitespace-pre-wrap break-all">
                            {line}
                          </div>
                        ))
                      )}
                    </div>
                  </div>
                ) : null}

                {/* Manual copyable commands */}
                <div className="flex flex-col gap-1.5 pt-1 border-t border-line/70">
                  <div className="text-[11.5px] text-ink-subtle">手动终端安装命令（也可在 PowerShell / 终端执行后点上方「重新检测」）：</div>
                  {guide.manual_commands.map((item, idx) => {
                    const key = `cmd-${selected}-${idx}`;
                    return (
                      <div key={key} className="flex items-center gap-2 rounded-lg bg-canvas/70 border border-line/70 px-2.5 py-1.5">
                        <div className="min-w-0 flex-1">
                          <div className="text-[10.5px] text-ink-subtle">{item.label}</div>
                          <code className="block truncate font-mono text-[11.5px] text-ink">{item.command}</code>
                        </div>
                        <Button
                          variant="ghost"
                          size="xs"
                          onClick={() => void copyText(key, item.command)}
                        >
                          {copiedCmd === key ? <Check className="size-3.5 text-ok" /> : <Copy className="size-3.5" />}
                          {copiedCmd === key ? "已复制" : "复制"}
                        </Button>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Step 3: Authentication */}
              <div className="rounded-xl border border-line bg-surface p-3.5 flex flex-col gap-3">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span
                      className={cn(
                        "flex size-5 items-center justify-center rounded-full text-[11px] font-semibold",
                        authenticated ? "bg-ok-soft text-ok" : "bg-subtle text-ink-muted"
                      )}
                    >
                      {authenticated ? <Check className="size-3" /> : "3"}
                    </span>
                    <span className="text-[13px] font-medium text-ink">步骤 3 · {guide.auth_step.title}</span>
                  </div>
                  <Button
                    variant="ghost"
                    size="xs"
                    onClick={() => void getPlatform().openExternal(guide.auth_step.portal_url)}
                  >
                    <ExternalLink className="size-3" />
                    {guide.auth_step.portal_label}
                  </Button>
                </div>

                <div className="text-xs text-ink-muted">{guide.auth_step.description}</div>

                {authenticated ? (
                  <div className="flex items-center gap-2 rounded-lg border border-ok/30 bg-ok-soft/45 px-3 py-2 text-xs text-ink">
                    <CheckCircle2 className="size-4 text-ok shrink-0" />
                    <span>
                      当前已完成认证{liveAccount?.account ? `（${liveAccount.account}）` : ""}，可直接启用。
                    </span>
                  </div>
                ) : null}

                {/* OAuth Login Controls (Antigravity / Codex) */}
                {(guide.auth_step.mode === "oauth" || guide.auth_step.mode === "oauth_or_key") ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <Button
                      variant={installed && !authenticated ? "primary" : "outline"}
                      size="sm"
                      disabled={!installed || isAuthActive}
                      onClick={() => void handleTriggerLogin(false)}
                    >
                      {isAuthActive && !liveAuthSession?.no_browser ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : (
                        <LogIn className="size-3.5" />
                      )}
                      浏览器登录
                    </Button>
                    {selected === "antigravity" ? (
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={!installed || isAuthActive}
                        onClick={() => void handleTriggerLogin(true)}
                      >
                        <Link2 className="size-3.5" />
                        手动链接登录（无痕/多配置）
                      </Button>
                    ) : null}
                    {!installed ? (
                      <span className="text-[11.5px] text-ink-subtle">完成步骤 2 安装后即可直接在此登录</span>
                    ) : null}
                  </div>
                ) : null}

                {/* Active OAuth URL / Code Box inside wizard */}
                {isAuthActive && liveAuthSession ? (
                  <div className="rounded-lg border border-accent/35 bg-accent-soft/40 p-2.5 flex flex-col gap-2">
                    <div className="flex items-center justify-between gap-2 text-xs text-accent-ink">
                      <span className="inline-flex items-center gap-1.5 min-w-0 truncate">
                        <Loader2 className="size-3.5 animate-spin shrink-0" />
                        <span className="truncate">{liveAuthSession.message}</span>
                      </span>
                      <Button
                        variant="ghost"
                        size="xs"
                        onClick={() => api && void api.cancelHarnessAuth(selected)}
                      >
                        取消
                      </Button>
                    </div>
                    {liveAuthSession.auth_url ? (
                      <div className="flex items-center gap-1.5">
                        <div className="flex-1 min-w-0 truncate rounded border border-line bg-surface px-2 py-1 font-mono text-[11px] text-ink-muted">
                          {liveAuthSession.auth_url}
                        </div>
                        <Button
                          variant="outline"
                          size="xs"
                          onClick={() => void copyText("wizard-oauth-url", liveAuthSession.auth_url!, "已复制授权链接")}
                        >
                          <Copy className="size-3" />
                          复制链接
                        </Button>
                      </div>
                    ) : null}
                    {liveAuthSession.no_browser ? (
                      <div className="flex items-center gap-1.5">
                        <Input
                          value={authCode}
                          onChange={(e) => setAuthCode(e.target.value)}
                          placeholder="粘贴授权码..."
                          mono
                          className="flex-1"
                        />
                        <Button
                          variant="primary"
                          size="xs"
                          disabled={!authCode.trim() || submittingCode}
                          onClick={() => void handleSubmitAuthCode()}
                        >
                          提交
                        </Button>
                      </div>
                    ) : null}
                  </div>
                ) : null}

                {/* Inline API Key Configuration (Codex / DeepSeek) */}
                {guide.auth_step.env_key ? (
                  <div className="flex flex-col gap-1.5 pt-1 border-t border-line/70">
                    <div className="flex items-center justify-between text-xs">
                      <span className="inline-flex items-center gap-1.5 text-ink-muted">
                        <KeyRound className="size-3.5" />
                        <span>{guide.auth_step.env_key}</span>
                      </span>
                      {guide.auth_step.env_key_configured ? (
                        <Badge tone="ok">已在 .env 中配置</Badge>
                      ) : (
                        <Badge tone="neutral">未配置</Badge>
                      )}
                    </div>
                    <div className="flex items-center gap-2">
                      <Input
                        type="password"
                        value={apiKeyInput}
                        onChange={(e) => setApiKeyInput(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && apiKeyInput.trim()) void handleSaveApiKey();
                        }}
                        placeholder={
                          guide.auth_step.env_key_configured
                            ? "已配置；如需更换请粘贴新 Key 并保存"
                            : `粘贴你的 ${guide.auth_step.env_key}...`
                        }
                        mono
                        className="flex-1"
                      />
                      <Button
                        variant="tonal"
                        size="sm"
                        disabled={!apiKeyInput.trim() || savingKey}
                        onClick={() => void handleSaveApiKey()}
                      >
                        {savingKey ? <Loader2 className="size-3.5 animate-spin" /> : null}
                        保存到 .env
                      </Button>
                    </div>
                  </div>
                ) : null}
              </div>
            </>
          ) : null}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between gap-2 border-t border-line bg-surface/70 px-5 py-3">
          <div className="text-[11.5px] text-ink-subtle">
            {installed && authenticated
              ? `${guide?.display_name || selected} 已就绪，可立即设为默认引擎`
              : "可随时关闭窗口，安装或配置完成后再切换引擎"}
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <Button variant="ghost" size="sm" onClick={closeHarnessWizard}>
              关闭
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={activating || !installed}
              onClick={() => void handleActivateProvider()}
              title={!installed ? "请先完成 CLI 安装或指定可执行文件路径" : undefined}
            >
              {activating ? <Loader2 className="size-3.5 animate-spin" /> : null}
              设为当前默认引擎
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
