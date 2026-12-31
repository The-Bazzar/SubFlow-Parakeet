import * as React from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  FolderOpen,
  KeyRound,
  Loader2,
  Mic,
  PlugZap,
  Sparkles,
  Terminal,
  Wand2,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { isPlaceholderSecret } from "@/lib/onboarding";
import { getPlatform } from "@/lib/platform";
import type { ProviderTestResponse } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const QUICK_PROVIDERS: {
  id: string;
  label: string;
  envKey: string;
  placeholder: string;
  hint: string;
}[] = [
  {
    id: "deepseek",
    label: "DeepSeek（性价比首选）",
    envKey: "DEEPSEEK_API_KEY",
    placeholder: "sk-...",
    hint: "国内直连稳定，无需代理即可翻译",
  },
  {
    id: "gemini",
    label: "Google Gemini",
    envKey: "GEMINI_API_KEY",
    placeholder: "AIza...",
    hint: "上下文大、免费额度友好（国内需代理）",
  },
  {
    id: "openrouter",
    label: "OpenRouter（聚合多模型）",
    envKey: "OPENROUTER_API_KEY",
    placeholder: "sk-or-v1-...",
    hint: "一个 Key 调用 Claude / GPT / Gemini 等",
  },
  {
    id: "openai",
    label: "OpenAI",
    envKey: "OPENAI_API_KEY",
    placeholder: "sk-...",
    hint: "官方 OpenAI API",
  },
  {
    id: "llama",
    label: "Ollama（本机免费模型）",
    envKey: "OLLAMA_API_KEY",
    placeholder: "ollama",
    hint: "连接本机 http://localhost:11434/v1，无需云端 Key",
  },
];

const HARNESS_CHOICES: { id: "antigravity" | "codex" | "deepseek"; label: string; desc: string }[] = [
  { id: "antigravity", label: "Antigravity (agy)", desc: "Google AI 终端代理，支持联网查证与抽帧" },
  { id: "codex", label: "OpenAI Codex", desc: "OpenAI 代理 CLI，支持 OAuth 或 API Key" },
  { id: "deepseek", label: "DeepSeek (dsh)", desc: "DeepSeek Harness 代理 CLI" },
];

function looksLikeRiskyDir(pathStr: string): boolean {
  const norm = pathStr.replace(/\//g, "\\").toLowerCase();
  return (
    norm.includes("\\desktop") ||
    norm.includes("\\downloads") ||
    norm.includes("\\temp") ||
    norm.includes("\\桌面") ||
    norm.includes("\\下载")
  );
}

export function OnboardingWizard() {
  const api = useWorkbenchStore((s) => s.api);
  const open = useWorkbenchStore((s) => s.onboardingOpen);
  const setOnboardingOpen = useWorkbenchStore((s) => s.setOnboardingOpen);
  const completeOnboarding = useWorkbenchStore((s) => s.completeOnboarding);
  const settings = useWorkbenchStore((s) => s.settings);
  const health = useWorkbenchStore((s) => s.health);
  const pickWorkspaceDir = useWorkbenchStore((s) => s.pickWorkspaceDir);
  const openHarnessWizard = useWorkbenchStore((s) => s.openHarnessWizard);
  const refreshHealth = useWorkbenchStore((s) => s.refreshHealth);
  const refreshJobs = useWorkbenchStore((s) => s.refreshJobs);
  const setTab = useWorkbenchStore((s) => s.setTab);

  const platform = React.useMemo(() => getPlatform(), []);
  const [step, setStep] = React.useState<1 | 2 | 3>(1);
  const [mode, setMode] = React.useState<"api" | "harness">("api");
  const [provider, setProvider] = React.useState("deepseek");
  const [harnessProvider, setHarnessProvider] = React.useState<"antigravity" | "codex" | "deepseek">("antigravity");
  const [envVals, setEnvVals] = React.useState<Record<string, string>>({});
  const [keychainAvailable, setKeychainAvailable] = React.useState(false);
  const [keyInput, setKeyInput] = React.useState("");
  const [showKey, setShowKey] = React.useState(false);
  const [busyTest, setBusyTest] = React.useState(false);
  const [testResult, setTestResult] = React.useState<ProviderTestResponse | null>(null);
  const [installingAsr, setInstallingAsr] = React.useState(false);

  const activeSpec = QUICK_PROVIDERS.find((p) => p.id === provider) || QUICK_PROVIDERS[0];
  const savedKeyRaw = envVals[activeSpec.envKey] || "";
  const hasKeychainSaved = savedKeyRaw.trim().startsWith("keychain:");

  React.useEffect(() => {
    if (!open || !api) return;
    setStep(1);
    setTestResult(null);
    void api
      .getEnvConfig()
      .then((res) => {
        const vals = res.values || {};
        setEnvVals(vals);
        setKeychainAvailable(Boolean(res.keychain_available));
        const curBackend = (vals.SEMANTIC_BACKEND || "api").toLowerCase();
        setMode(curBackend === "harness" ? "harness" : "api");
        const curProv = (vals.TRANSLATE_PROVIDER || "deepseek").toLowerCase();
        const matched = QUICK_PROVIDERS.find((p) => p.id === curProv);
        const nextProv = matched ? matched.id : "deepseek";
        setProvider(nextProv);
        const envKey = (matched || QUICK_PROVIDERS[0]).envKey;
        const rawKey = (vals[envKey] || "").trim();
        const hideInitial = rawKey.startsWith("keychain:") || (isPlaceholderSecret(rawKey) && nextProv !== "llama");
        setKeyInput(hideInitial ? "" : rawKey);
      })
      .catch(() => {});
  }, [open, api]);

  const handleProviderSelect = (nextProv: string) => {
    setProvider(nextProv);
    setTestResult(null);
    const spec = QUICK_PROVIDERS.find((p) => p.id === nextProv) || QUICK_PROVIDERS[0];
    const rawKey = (envVals[spec.envKey] || "").trim();
    const hideInitial = rawKey.startsWith("keychain:") || (isPlaceholderSecret(rawKey) && nextProv !== "llama");
    setKeyInput(hideInitial ? "" : rawKey);
  };

  const handleSaveAndTestApi = async () => {
    if (!api) return;
    const trimmed = keyInput.trim();
    const effectiveKey = trimmed || (hasKeychainSaved ? savedKeyRaw.trim() : "");
    if (provider !== "llama" && isPlaceholderSecret(effectiveKey)) {
      toast.warning(`请先粘贴有效的 ${activeSpec.envKey}`);
      return;
    }
    setBusyTest(true);
    setTestResult(null);
    try {
      const updates: Record<string, string> = {
        SEMANTIC_BACKEND: "api",
        TRANSLATE_PROVIDER: provider,
        TRANSLATE_MODEL: "",
      };
      if (trimmed) {
        updates[activeSpec.envKey] = trimmed;
      }
      const useKeychain = platform.runtime === "tauri" && keychainAvailable;
      const savedEnv = await api.saveEnvConfig({
        updates,
        store_secrets_in_keychain: useKeychain,
      });
      const nextVals = savedEnv.values || { ...envVals, ...updates };
      setEnvVals(nextVals);
      setKeychainAvailable(Boolean(savedEnv.keychain_available));
      const savedActive = (nextVals[activeSpec.envKey] || "").trim();
      if (savedActive.startsWith("keychain:")) {
        setKeyInput("");
      }
      const testKey = trimmed || (savedActive.startsWith("keychain:") ? savedActive : effectiveKey);
      const res = await api.testProviderConnection(provider, testKey);
      setTestResult(res);
      void refreshHealth();
      if (res.ok) {
        toast.success(res.message);
      } else if (res.unsupported_models_endpoint) {
        toast.info(res.message);
      } else {
        toast.error(res.message);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyTest(false);
    }
  };

  const handleLaunchHarnessSetup = async () => {
    if (!api) return;
    try {
      await api.saveEnvConfig({
        updates: {
          SEMANTIC_BACKEND: "harness",
          HARNESS_PROVIDER: harnessProvider,
        },
      });
      void refreshHealth();
      await completeOnboarding();
      openHarnessWizard(harnessProvider);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleInstallAsr = async () => {
    if (!api || installingAsr) return;
    setInstallingAsr(true);
    try {
      await api.submitJob("setup-asr", { provider: "parakeet", device: "auto" }, {});
      await refreshJobs();
      await completeOnboarding();
      setTab("deck");
      toast.info("已启动 Parakeet 语音识别后台安装任务");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setInstallingAsr(false);
    }
  };

  const handleFinish = async () => {
    await completeOnboarding();
    setTab("deck");
  };

  const handleSkip = async () => {
    await completeOnboarding();
  };

  const wsDir = settings?.workspace_dir || "";
  const riskyWs = looksLikeRiskyDir(wsDir);
  const pkOk = Boolean(health?.parakeet?.ok);
  const skipBurn = health?.flags?.skip_burn ?? true;

  const stepsMeta = [
    { num: 1 as const, label: "输出目录" },
    { num: 2 as const, label: "翻译引擎" },
    { num: 3 as const, label: "就绪确认" },
  ];

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) void handleSkip();
        else setOnboardingOpen(true);
      }}
    >
      <DialogContent className="max-w-2xl p-0 overflow-hidden gap-0">
        <DialogHeader className="border-b border-line bg-surface px-6 py-4">
          <div className="flex items-center justify-between gap-3 pr-6">
            <div className="flex items-center gap-2.5">
              <div className="flex size-8 items-center justify-center rounded-xl bg-accent-soft text-accent">
                <Sparkles className="size-4" />
              </div>
              <div>
                <DialogTitle className="text-[16px]">欢迎使用烤肉工作台 · 3 步快速上手</DialogTitle>
                <DialogDescription className="mt-0.5 text-xs">
                  只需不到 2 分钟完成基础配置，之后贴入视频链接即可自动出双语字幕。
                </DialogDescription>
              </div>
            </div>
          </div>

          <div className="mt-3 flex items-center gap-2">
            {stepsMeta.map((s, idx) => {
              const active = step === s.num;
              const done = step > s.num;
              return (
                <React.Fragment key={s.num}>
                  {idx > 0 ? <div className={cn("h-px flex-1", done ? "bg-accent" : "bg-line")} /> : null}
                  <button
                    type="button"
                    onClick={() => setStep(s.num)}
                    className={cn(
                      "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer",
                      active
                        ? "bg-accent-soft text-accent-ink"
                        : done
                          ? "bg-ok-soft text-ok"
                          : "bg-subtle text-ink-muted hover:text-ink"
                    )}
                  >
                    <span
                      className={cn(
                        "flex size-4 items-center justify-center rounded-full text-[10.5px] font-bold",
                        active ? "bg-accent text-white" : done ? "bg-ok text-white" : "bg-line-strong text-ink-muted"
                      )}
                    >
                      {done ? <Check className="size-2.5" /> : s.num}
                    </span>
                    <span>{s.label}</span>
                  </button>
                </React.Fragment>
              );
            })}
          </div>
        </DialogHeader>

        <div className="px-6 py-5 bg-canvas/40 min-h-[290px] flex flex-col justify-between gap-4">
          {step === 1 ? (
            <div key="ob-step-1" className="sf-tab-enter flex flex-col gap-4">
              <div>
                <h3 className="text-[14.5px] font-semibold text-ink">第 1 步 · 选择视频与字幕存放目录</h3>
                <p className="mt-1 text-xs text-ink-muted">
                  下载的视频、听录结果、术语表和双语字幕都会按项目文件夹保存在这里。建议选择空间充裕的非系统盘目录（如{" "}
                  <code className="font-mono text-ink">D:\Videos</code>）。
                </p>
              </div>

              <div className="rounded-xl border border-line bg-surface p-4 flex items-center justify-between gap-3">
                <div className="min-w-0 flex-1">
                  <div className="text-xs text-ink-muted">当前输出工作区</div>
                  <div className="mt-1 truncate font-mono text-[13px] font-medium text-ink" title={wsDir}>
                    {wsDir || "尚未选择"}
                  </div>
                </div>
                <Button variant="outline" size="sm" onClick={() => void pickWorkspaceDir()}>
                  <FolderOpen className="size-3.5" />
                  更改目录
                </Button>
              </div>

              {riskyWs ? (
                <div className="flex items-start gap-2 rounded-xl border border-warn/35 bg-warn-soft/60 px-3.5 py-2.5 text-xs text-ink">
                  <AlertCircle className="size-4 text-warn shrink-0 mt-0.5" />
                  <span>
                    当前目录位于桌面 / 下载 / 临时路径下，容易在日常清理时被误删且可能占用 C 盘空间，建议更换到固定硬盘文件夹。
                  </span>
                </div>
              ) : (
                <div className="flex items-start gap-2 rounded-xl border border-line bg-surface/70 px-3.5 py-2.5 text-xs text-ink-muted">
                  <CheckCircle2 className="size-4 text-ok shrink-0 mt-0.5" />
                  <span>路径看起来很稳妥，随时可以在「设置 → 环境与更新」中修改。</span>
                </div>
              )}
            </div>
          ) : null}

          {step === 2 ? (
            <div key="ob-step-2" className="sf-tab-enter flex flex-col gap-3.5">
              <div>
                <h3 className="text-[14.5px] font-semibold text-ink">第 2 步 · 选择 AI 翻译方式</h3>
                <p className="mt-1 text-xs text-ink-muted">
                  新手推荐直接填一个 API Key 立刻开跑；熟悉终端代理的高阶用户可选 AI Harness。
                </p>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <button
                  type="button"
                  onClick={() => setMode("api")}
                  className={cn(
                    "flex flex-col items-start gap-1.5 rounded-xl border p-3.5 text-left transition-all cursor-pointer",
                    mode === "api"
                      ? "border-accent bg-accent-soft/45 shadow-[0_0_0_1px_var(--accent)]"
                      : "border-line bg-surface hover:border-line-strong"
                  )}
                >
                  <div className="flex w-full items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 text-[13.5px] font-semibold text-ink">
                      <KeyRound className="size-4 text-accent" />
                      极速上手 · API 直连
                    </span>
                    <Badge tone="accent">新手推荐</Badge>
                  </div>
                  <p className="text-xs text-ink-muted leading-relaxed">
                    填入 DeepSeek / Gemini / OpenRouter / OpenAI 的 API Key 即可直接翻译，零额外工具安装。
                  </p>
                </button>

                <button
                  type="button"
                  onClick={() => setMode("harness")}
                  className={cn(
                    "flex flex-col items-start gap-1.5 rounded-xl border p-3.5 text-left transition-all cursor-pointer",
                    mode === "harness"
                      ? "border-accent bg-accent-soft/45 shadow-[0_0_0_1px_var(--accent)]"
                      : "border-line bg-surface hover:border-line-strong"
                  )}
                >
                  <div className="flex w-full items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 text-[13.5px] font-semibold text-ink">
                      <Terminal className="size-4 text-ink-muted" />
                      高阶模式 · AI Harness
                    </span>
                    <Badge tone="neutral">自主考据</Badge>
                  </div>
                  <p className="text-xs text-ink-muted leading-relaxed">
                    接入 Antigravity / Codex / DeepSeek CLI，自主联网查术语、原文审阅与视觉抽帧核查。
                  </p>
                </button>
              </div>

              {mode === "api" ? (
                <div key="ob-mode-api" className="sf-tab-enter rounded-xl border border-line bg-surface p-4 flex flex-col gap-3">
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div className="flex flex-col gap-1">
                      <label className="text-xs font-medium text-ink-muted">选择服务商</label>
                      <Select value={provider} onValueChange={handleProviderSelect}>
                        <SelectTrigger>
                          <SelectValue />
                        </SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            {QUICK_PROVIDERS.map((p) => (
                              <SelectItem key={p.id} value={p.id}>
                                {p.label}
                              </SelectItem>
                            ))}
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                    </div>

                    <div className="flex flex-col gap-1">
                      <label className="flex items-center gap-1.5 text-xs font-medium text-ink-muted">
                        <span>
                          API Key（<code className="font-mono">{activeSpec.envKey}</code>）
                        </span>
                        {hasKeychainSaved ? (
                          <Badge tone="ok" className="text-[10px] px-1.5 py-0">
                            系统密钥库
                          </Badge>
                        ) : null}
                      </label>
                      <div className="flex items-center gap-1.5">
                        <Input
                          type={showKey ? "text" : "password"}
                          value={keyInput}
                          onChange={(e) => setKeyInput(e.target.value)}
                          placeholder={
                            hasKeychainSaved
                              ? "已存入系统密钥库，留空可直接测试连接"
                              : activeSpec.placeholder
                          }
                          mono
                          className="flex-1"
                        />
                        <Button
                          variant="outline"
                          size="icon"
                          type="button"
                          title={showKey ? "隐藏 Key" : "显示 Key"}
                          onClick={() => setShowKey((v) => !v)}
                        >
                          {showKey ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                        </Button>
                      </div>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11.5px] text-ink-muted">{activeSpec.hint}</span>
                    <Button
                      variant="primary"
                      size="sm"
                      disabled={busyTest}
                      onClick={() => void handleSaveAndTestApi()}
                    >
                      {busyTest ? <Loader2 className="size-3.5 animate-spin" /> : <PlugZap className="size-3.5" />}
                      {busyTest ? "测试连接中..." : "保存并测试连接"}
                    </Button>
                  </div>

                  {testResult ? (
                    <div
                      className={cn(
                        "flex items-center gap-2 rounded-lg border px-3 py-2 text-xs",
                        testResult.ok
                          ? "border-ok/35 bg-ok-soft/60 text-ok"
                          : testResult.unsupported_models_endpoint
                            ? "border-warn/35 bg-warn-soft/60 text-ink"
                            : "border-danger/35 bg-danger-soft/60 text-danger"
                      )}
                    >
                      {testResult.ok ? (
                        <CheckCircle2 className="size-3.5 shrink-0" />
                      ) : (
                        <AlertCircle className="size-3.5 shrink-0" />
                      )}
                      <span className="break-words">{testResult.message}</span>
                    </div>
                  ) : null}
                </div>
              ) : (
                <div key="ob-mode-harness" className="sf-tab-enter rounded-xl border border-line bg-surface p-4 flex flex-col gap-3">
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    {HARNESS_CHOICES.map((c) => (
                      <button
                        key={c.id}
                        type="button"
                        onClick={() => setHarnessProvider(c.id)}
                        className={cn(
                          "rounded-lg border p-2.5 text-left transition-colors cursor-pointer",
                          harnessProvider === c.id
                            ? "border-accent bg-accent-soft/50 text-ink"
                            : "border-line bg-canvas/50 text-ink-muted hover:text-ink"
                        )}
                      >
                        <div className="text-xs font-semibold text-ink">{c.label}</div>
                        <div className="mt-0.5 text-[11px] leading-snug text-ink-muted">{c.desc}</div>
                      </button>
                    ))}
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs text-ink-muted">
                      点击右侧按钮将切换到该引擎并打开专属 CLI 安装与登录向导。
                    </span>
                    <Button variant="primary" size="sm" onClick={() => void handleLaunchHarnessSetup()}>
                      <Wand2 className="size-3.5" />
                      打开 CLI 安装向导
                    </Button>
                  </div>
                </div>
              )}
            </div>
          ) : null}

          {step === 3 ? (
            <div key="ob-step-3" className="sf-tab-enter flex flex-col gap-3.5">
              <div>
                <h3 className="text-[14.5px] font-semibold text-ink">第 3 步 · 检查语音识别并开始出片</h3>
                <p className="mt-1 text-xs text-ink-muted">
                  确认本地语音识别就绪后，回到制作台粘贴任意 YouTube / B 站链接或拖入本地视频即可开始。
                </p>
              </div>

              <div className="rounded-xl border border-line bg-surface p-4 flex items-center justify-between gap-3">
                <div className="flex items-center gap-3 min-w-0">
                  <div
                    className={cn(
                      "flex size-9 items-center justify-center rounded-xl shrink-0",
                      pkOk ? "bg-ok-soft text-ok" : "bg-warn-soft text-warn"
                    )}
                  >
                    <Mic className="size-4" />
                  </div>
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-[13.5px] font-semibold text-ink">语音识别引擎（Parakeet）</span>
                      <Badge tone={pkOk ? "ok" : "warn"} dot>
                        {pkOk ? "已就绪" : "待安装"}
                      </Badge>
                    </div>
                    <div className="mt-0.5 truncate text-xs text-ink-muted">
                      {String(
                        health?.parakeet?.detail ||
                          (pkOk ? "本地语音识别已可用" : "尚未检测到本地 Parakeet 语音识别运行时")
                      )}
                    </div>
                  </div>
                </div>

                {!pkOk ? (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={installingAsr}
                    onClick={() => void handleInstallAsr()}
                  >
                    {installingAsr ? <Loader2 className="size-3.5 animate-spin" /> : null}
                    一键安装
                  </Button>
                ) : null}
              </div>

              <div className="rounded-xl border border-line bg-surface/80 p-3.5 text-xs text-ink-muted space-y-1.5">
                <div className="font-semibold text-ink">低成本试跑小贴士</div>
                <div>
                  • {skipBurn ? "当前已默认开启「仅出字幕」模式" : "可在设置中开启「仅出字幕」"}
                  ：先生成双语 <code className="font-mono text-ink">.ass</code> 与审校稿，确认译文和样式满意后再一键硬压视频，省时省算力。
                </div>
                <div>• 下载海外视频或首次拉取模型如遇超时，可在「设置 → 下载与压制」开启代理并测速。</div>
              </div>
            </div>
          ) : null}
        </div>

        <div className="flex items-center justify-between border-t border-line bg-surface px-6 py-3.5">
          <Button variant="ghost" size="sm" onClick={() => void handleSkip()}>
            暂时跳过
          </Button>
          <div className="flex items-center gap-2">
            {step > 1 ? (
              <Button variant="outline" size="sm" onClick={() => setStep((s) => (s === 3 ? 2 : 1))}>
                <ChevronLeft className="size-3.5" />
                上一步
              </Button>
            ) : null}
            {step < 3 ? (
              <Button variant="primary" size="sm" onClick={() => setStep((s) => (s === 1 ? 2 : 3))}>
                下一步
                <ChevronRight className="size-3.5" />
              </Button>
            ) : (
              <Button variant="primary" size="sm" onClick={() => void handleFinish()}>
                <Check className="size-3.5" />
                完成并进入制作台
              </Button>
            )}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
