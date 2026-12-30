import * as React from "react";
import { ExternalLink, Loader2, RefreshCw, Wand2 } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { getPlatform } from "@/lib/platform";
import type { HarnessInstallGuide } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";
import { WizardAuthStep } from "./harness/WizardAuthStep";
import { WizardInstallStep } from "./harness/WizardInstallStep";
import { WizardPrereqStep } from "./harness/WizardPrereqStep";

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

  const liveAccount = harnessAccounts[selected];
  const liveAuthSession = harnessAuthSessions[selected] ?? liveAccount?.auth_session ?? null;
  const liveInstallSession = harnessInstallSessions[selected] ?? guides[selected]?.install_session ?? null;

  React.useEffect(() => {
    if (!open) return;
    if (liveAuthSession?.status === "succeeded") void fetchGuide(selected);
  }, [open, selected, liveAuthSession?.status, fetchGuide]);

  const guide = guides[selected];
  const installed = guide ? Boolean(guide.installed) : Boolean(liveAccount?.installed);
  const authenticated = guide ? Boolean(guide.authenticated || liveAccount?.authenticated) : Boolean(liveAccount?.authenticated);
  const versionText = guide?.version || liveAccount?.version || "";
  const executablePath = guide?.executable || liveAccount?.executable || "";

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
              检测前置依赖、安装 CLI 并完成账号认证。
            </DialogDescription>
          </DialogHeader>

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
                    <div className="font-mono text-[11px] text-ink-subtle">{item.cli}</div>
                  </div>
                  <span
                    className={cn(
                      "size-2 rounded-full shrink-0",
                      isOk && isAuthed ? "bg-ok" : isOk ? "bg-warn" : "bg-ink-subtle/40"
                    )}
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
              <div className="flex items-center justify-between gap-3 rounded-xl border border-line bg-canvas/70 px-3.5 py-2.5">
                <div className="min-w-0 flex-1">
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
                  <Button variant="ghost" size="xs" disabled={loading} onClick={() => void fetchGuide(selected, true)}>
                    <RefreshCw className={cn("size-3.5", loading ? "animate-spin" : "")} />
                    重新检测
                  </Button>
                  <Button variant="ghost" size="xs" onClick={() => void getPlatform().openExternal(guide.docs_url)}>
                    <ExternalLink className="size-3.5" />
                    官方文档
                  </Button>
                </div>
              </div>

              <WizardPrereqStep guide={guide} copiedCmd={copiedCmd} onCopy={(k, t, tip) => void copyText(k, t, tip)} />
              <WizardInstallStep
                selected={selected}
                guide={guide}
                installed={installed}
                executablePath={executablePath}
                liveInstallSession={liveInstallSession}
                copiedCmd={copiedCmd}
                onStartInstall={() => void handleStartInstall()}
                onCancelInstall={() => void handleCancelInstall()}
                onPickExecutable={() => void handlePickExecutable()}
                onClearCustomPath={() => void handleClearCustomPath()}
                onCopy={(k, t, tip) => void copyText(k, t, tip)}
              />
              <WizardAuthStep
                selected={selected}
                guide={guide}
                installed={installed}
                authenticated={authenticated}
                accountEmail={liveAccount?.account}
                liveAuthSession={liveAuthSession}
                authCode={authCode}
                submittingCode={submittingCode}
                apiKeyInput={apiKeyInput}
                savingKey={savingKey}
                onAuthCodeChange={setAuthCode}
                onApiKeyChange={setApiKeyInput}
                onTriggerLogin={(noB) => void handleTriggerLogin(noB)}
                onSubmitAuthCode={() => void handleSubmitAuthCode()}
                onCancelAuth={() => api && void api.cancelHarnessAuth(selected)}
                onSaveApiKey={() => void handleSaveApiKey()}
                onCopy={(k, t, tip) => void copyText(k, t, tip)}
              />
            </>
          ) : null}
        </div>

        <div className="flex items-center justify-between gap-2 border-t border-line bg-surface/70 px-5 py-3">
          <div className="text-[11.5px] text-ink-subtle">
            {installed && authenticated
              ? `${guide?.display_name || selected} 已就绪`
              : "配置完成后可设为默认引擎"}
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
