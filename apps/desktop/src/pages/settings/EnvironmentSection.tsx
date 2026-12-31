import * as React from "react";
import {
  AlertCircle,
  CheckCircle2,
  Cpu,
  Download,
  Eye,
  EyeOff,
  FolderOpen,
  KeyRound,
  Loader2,
  Mic,
  PlugZap,
  RefreshCw,
  Save,
  Sliders,
  Sparkles,
  Wand2,
  Wrench,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { isPlaceholderSecret } from "@/lib/onboarding";
import { getPlatform } from "@/lib/platform";
import type { EnvConfigResponse, ModelOption, ProviderTestResponse, ToolInfo } from "@/lib/types";
import { cn } from "@/lib/utils";
import { ExternalToolsCard } from "@/pages/settings/ExternalToolsCard";
import { HarnessAccountCard } from "@/pages/settings/HarnessAccountCard";
import { HarnessInstallWizard } from "@/pages/settings/HarnessInstallWizard";
import { NativeCapabilitiesCard } from "@/pages/settings/NativeCapabilitiesCard";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const KEYCHAIN_REF_RE = /^keychain:[A-Z][A-Z0-9_]{1,63}$/;

const PROVIDER_LABELS: Record<string, string> = {
  gemini: "Google Gemini",
  deepseek: "DeepSeek",
  openai: "OpenAI",
  openrouter: "OpenRouter",
  llama: "Ollama (本地)",
};

export function EnvironmentSection() {
  const api = useWorkbenchStore((s) => s.api);
  const settings = useWorkbenchStore((s) => s.settings);
  const health = useWorkbenchStore((s) => s.health);
  const healthLoading = useWorkbenchStore((s) => s.healthLoading);
  const toolUpdateProgress = useWorkbenchStore((s) => s.toolUpdateProgress);
  const toolsVersionTick = useWorkbenchStore((s) => s.toolsVersionTick);
  const refreshHealth = useWorkbenchStore((s) => s.refreshHealth);
  const pickWorkspaceDir = useWorkbenchStore((s) => s.pickWorkspaceDir);
  const pickProjectDir = useWorkbenchStore((s) => s.pickProjectDir);
  const openSettingsSection = useWorkbenchStore((s) => s.openSettingsSection);
  const openHarnessWizard = useWorkbenchStore((s) => s.openHarnessWizard);
  const refreshJobs = useWorkbenchStore((s) => s.refreshJobs);
  const setTab = useWorkbenchStore((s) => s.setTab);

  const platform = React.useMemo(() => getPlatform(), []);
  const [envVals, setEnvVals] = React.useState<Record<string, string>>({});
  const [secretSources, setSecretSources] = React.useState<Record<string, "keychain" | "plaintext" | "empty">>({});
  const [keychainAvailable, setKeychainAvailable] = React.useState(false);
  const [secretsVersion, setSecretsVersion] = React.useState(0);
  const [providers, setProviders] = React.useState<Record<string, Record<string, unknown>>>({});
  const [models, setModels] = React.useState<ModelOption[]>([]);
  const [modelSource, setModelSource] = React.useState("");
  const [defaultModelHint, setDefaultModelHint] = React.useState("");
  const [modelsLoading, setModelsLoading] = React.useState(false);
  const [customModel, setCustomModel] = React.useState("");
  const [apiKeyInput, setApiKeyInput] = React.useState("");
  const [showApiKey, setShowApiKey] = React.useState(false);
  const [savingApiKey, setSavingApiKey] = React.useState(false);
  const [testingApiKey, setTestingApiKey] = React.useState(false);
  const [apiTestResult, setApiTestResult] = React.useState<ProviderTestResponse | null>(null);
  const [tools, setTools] = React.useState<ToolInfo[]>([]);
  const [toolsLoaded, setToolsLoaded] = React.useState(false);
  const [checkingTools, setCheckingTools] = React.useState(false);

  const isKeychainStored = React.useCallback(
    (envKey: string, rawVal: string, sources: Record<string, "keychain" | "plaintext" | "empty">) =>
      Boolean(envKey && (sources[envKey] === "keychain" || KEYCHAIN_REF_RE.test(rawVal.trim()))),
    []
  );

  const applyEnvState = React.useCallback(
    (
      res: EnvConfigResponse,
      mergedProviders: Record<string, Record<string, unknown>>,
      targetProvider?: string
    ) => {
      const vals = res.values || {};
      const sources = res.secret_sources || {};
      setEnvVals(vals);
      setSecretSources(sources);
      setKeychainAvailable(Boolean(res.keychain_available));
      const provKey = (targetProvider || vals.TRANSLATE_PROVIDER || "deepseek").toLowerCase();
      const provEnvKey = String(mergedProviders[provKey]?.env_key || "");
      const rawKey = (provEnvKey ? vals[provEnvKey] || "" : "").trim();
      const hideInput =
        isKeychainStored(provEnvKey, rawKey, sources) ||
        (provKey !== "llama" && isPlaceholderSecret(rawKey));
      setApiKeyInput(hideInput ? "" : rawKey);
    },
    [isKeychainStored]
  );

  const loadConfigAndTools = React.useCallback(async () => {
    if (!api) return;
    const [envRes, provRes, toolRes] = await Promise.all([
      api.getEnvConfig().catch(() => null),
      api.getProviders().catch(() => ({ providers: {}, example: {} })),
      api.listTools().catch(() => ({ tools: [] as ToolInfo[] })),
    ]);
    const vals = envRes?.values || {};
    const mergedProviders: Record<string, Record<string, unknown>> =
      provRes && Object.keys(provRes.providers || {}).length > 0
        ? provRes.providers
        : provRes?.example || {};
    const provKey = (vals.TRANSLATE_PROVIDER || "deepseek").toLowerCase();
    const provDefault = String(mergedProviders[provKey]?.default_model || "");
    setProviders(mergedProviders);
    setTools(toolRes.tools || []);
    setToolsLoaded(true);
    setDefaultModelHint(provDefault);
    setCustomModel(vals.TRANSLATE_MODEL || provDefault);
    if (envRes) {
      applyEnvState(envRes, mergedProviders, provKey);
    }
  }, [api, applyEnvState]);

  React.useEffect(() => {
    void loadConfigAndTools();
  }, [loadConfigAndTools]);

  // Automatically re-read local tool versions when any background tool update finishes
  React.useEffect(() => {
    if (!api || toolsVersionTick === 0) return;
    void api
      .listTools()
      .then((res) => {
        setTools(res.tools || []);
        setToolsLoaded(true);
      })
      .catch(() => {});
  }, [api, toolsVersionTick]);

  const semanticBackend = (envVals.SEMANTIC_BACKEND || health?.harness?.backend || "api").toLowerCase();
  const harnessProvider = (envVals.HARNESS_PROVIDER || health?.harness?.provider || "antigravity").toLowerCase();
  const engineKey = semanticBackend === "api" ? "api" : `harness:${harnessProvider}`;
  const activeApiProvider = (envVals.TRANSLATE_PROVIDER || "deepseek").toLowerCase();
  const activeApiEnvKey = String(providers[activeApiProvider]?.env_key || "");
  const isLocalApiProvider =
    activeApiProvider === "llama" ||
    /localhost|127\.0\.0\.1|\[::1\]/i.test(String(providers[activeApiProvider]?.url || ""));
  const savedApiKeyRaw = activeApiEnvKey ? envVals[activeApiEnvKey] || "" : "";
  const isKeychainManaged = isKeychainStored(activeApiEnvKey, savedApiKeyRaw, secretSources);
  const hasSavedApiKey = isLocalApiProvider
    ? Boolean(savedApiKeyRaw.trim())
    : isKeychainManaged || !isPlaceholderSecret(savedApiKeyRaw);

  const fetchModels = React.useCallback(
    async (providerName: string, force = false) => {
      if (!api || !providerName) return;
      setModelsLoading(true);
      try {
        const res = await api.discoverModels(providerName, force);
        const list = res.models || [];
        setModels(list);
        setModelSource(res.source_label || res.source || "");
        const fallbackDef = res.current_model || res.default_model || list[0]?.id || "";
        if (fallbackDef) {
          setDefaultModelHint(res.default_model || fallbackDef);
          setCustomModel((cur) => cur.trim() || fallbackDef);
        }
        if (force) toast.success(`已拉取 ${providerName} 共 ${list.length} 个可用模型`);
      } catch {
        // ignore
      } finally {
        setModelsLoading(false);
      }
    },
    [api]
  );

  React.useEffect(() => {
    if (semanticBackend === "api") {
      void fetchModels(activeApiProvider, false);
    }
  }, [semanticBackend, activeApiProvider, fetchModels]);

  const handleEngineSwitch = async (nextKey: string) => {
    if (!api) return;
    const updates: Record<string, string> =
      nextKey === "api"
        ? { SEMANTIC_BACKEND: "api" }
        : { SEMANTIC_BACKEND: "harness", HARNESS_PROVIDER: nextKey.replace("harness:", "") };
    await api.saveEnvConfig({ updates });
    setEnvVals((p) => ({ ...p, ...updates }));
    void refreshHealth();
    toast.success("翻译引擎配置已更新");
  };

  const handleProviderChange = async (providerName: string) => {
    if (!api) return;
    const defModel = String(providers[providerName]?.default_model || "");
    const updates: Record<string, string> = { TRANSLATE_PROVIDER: providerName, TRANSLATE_MODEL: defModel };
    const savedEnv = await api.saveEnvConfig({ updates });
    setCustomModel(defModel);
    applyEnvState(savedEnv, providers, providerName);
    setApiTestResult(null);
    void fetchModels(providerName, false);
    void refreshHealth();
  };

  const handleSaveApiKey = async () => {
    if (!api || !activeApiEnvKey) return;
    const clean = apiKeyInput.trim();
    if (!clean && isKeychainManaged) {
      toast.info("当前密钥已由系统密钥库托管，如需替换请输入新密钥");
      return;
    }
    if (!isLocalApiProvider && isPlaceholderSecret(clean)) {
      toast.warning(`请填写有效的 ${activeApiEnvKey}`);
      return;
    }
    setSavingApiKey(true);
    try {
      const useKeychain = platform.runtime === "tauri" && keychainAvailable;
      const savedEnv = await api.saveEnvConfig({
        updates: { [activeApiEnvKey]: clean },
        store_secrets_in_keychain: useKeychain,
      });
      applyEnvState(savedEnv, providers, activeApiProvider);
      setSecretsVersion((n) => n + 1);
      setApiTestResult(null);
      void refreshHealth();
      const storedInKeychain = savedEnv.secret_sources?.[activeApiEnvKey] === "keychain";
      toast.success(
        storedInKeychain
          ? `${activeApiEnvKey} 已安全存入系统密钥库`
          : `${activeApiEnvKey} 已保存至 .env`
      );
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setSavingApiKey(false);
    }
  };

  const handleTestApiConnection = async () => {
    if (!api) return;
    setTestingApiKey(true);
    setApiTestResult(null);
    try {
      const clean = apiKeyInput.trim();
      const effectiveTestKey = clean || (isKeychainManaged ? savedApiKeyRaw.trim() : "");
      const res = await api.testProviderConnection(activeApiProvider, effectiveTestKey);
      setApiTestResult(res);
      if (res.ok) {
        if (activeApiEnvKey && clean && clean !== savedApiKeyRaw.trim()) {
          const useKeychain = platform.runtime === "tauri" && keychainAvailable;
          const savedEnv = await api.saveEnvConfig({
            updates: { [activeApiEnvKey]: clean },
            store_secrets_in_keychain: useKeychain,
          });
          applyEnvState(savedEnv, providers, activeApiProvider);
          setSecretsVersion((n) => n + 1);
          void refreshHealth();
        }
        toast.success(res.message);
        void fetchModels(activeApiProvider, true);
      } else if (res.unsupported_models_endpoint) {
        toast.info(res.message);
      } else {
        toast.error(res.message);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setTestingApiKey(false);
    }
  };

  const handleModelApply = async (modelId: string) => {
    if (!api || !modelId.trim()) return;
    const clean = modelId.trim();
    await api.saveEnvConfig({ updates: { TRANSLATE_MODEL: clean } });
    setEnvVals((p) => ({ ...p, TRANSLATE_MODEL: clean }));
    setCustomModel(clean);
    toast.success(`当前翻译模型已切换为 ${clean}`);
  };

  const submitSetup = async (cmd: string, params: Record<string, unknown> = {}) => {
    if (!api) return;
    await api.submitJob(cmd, params, {});
    await refreshJobs();
    setTab("deck");
    toast.info(`已启动后台安装任务：${cmd}`);
  };

  const handleCheckUpdates = async () => {
    if (!api) return;
    setCheckingTools(true);
    try {
      const res = await api.checkToolUpdates();
      setTools(res.tools || []);
      toast.success("工具版本检查完成");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setCheckingTools(false);
    }
  };

  const pkOk = Boolean(health?.parakeet?.ok);
  const mfaOk = Boolean(health?.mfa?.ready);
  const gpuOk = Boolean(health?.gpu?.hevc_nvenc || health?.gpu?.ok);
  const providerKeys = Object.keys(providers).length > 0 ? Object.keys(providers) : Object.keys(PROVIDER_LABELS);

  return (
    <div className="flex flex-col gap-6 pb-10">
      {/* Workspace & Project Dirs */}
      <section className="flex flex-col gap-2">
        <div className="flex items-center justify-between px-1">
          <h3 className="text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">工作目录</h3>
          <Button variant="outline" size="xs" disabled={healthLoading} onClick={() => void refreshHealth()}>
            <RefreshCw className={cn("size-3.5", healthLoading ? "animate-spin" : "")} />
            {healthLoading ? "探测中..." : "重新探测环境"}
          </Button>
        </div>
        <Card className="divide-y divide-line">
          <div className="flex items-center justify-between gap-3 px-4 py-3">
            <div className="min-w-0">
              <div className="text-[13.5px] font-medium text-ink">输出工作区目录</div>
              <div className="truncate font-mono text-xs text-ink-muted">{settings?.workspace_dir || "-"}</div>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              <Button
                variant="ghost"
                size="iconSm"
                aria-label="在资源管理器中打开工作区目录"
                title="在资源管理器中打开工作区目录"
                onClick={() => settings?.workspace_dir && void getPlatform().openInExplorer(settings.workspace_dir)}
              >
                <FolderOpen className="size-3.5" />
              </Button>
              <Button variant="outline" size="xs" onClick={() => void pickWorkspaceDir()}>
                更改工作区
              </Button>
            </div>
          </div>

          <div className="flex items-center justify-between gap-3 px-4 py-3">
            <div className="min-w-0">
              <div className="text-[13.5px] font-medium text-ink">配置根目录</div>
              <div className="truncate font-mono text-xs text-ink-muted">{settings?.project_dir || "-"}</div>
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              <Button
                variant="ghost"
                size="iconSm"
                aria-label="在资源管理器中打开配置目录"
                title="在资源管理器中打开配置目录"
                onClick={() => settings?.project_dir && void getPlatform().openInExplorer(settings.project_dir)}
              >
                <FolderOpen className="size-3.5" />
              </Button>
              <Button variant="outline" size="xs" onClick={() => void pickProjectDir()}>
                更改配置目录
              </Button>
            </div>
          </div>
        </Card>
      </section>

      {/* ASR & MFA & GPU */}
      <section className="flex flex-col gap-2">
        <h3 className="px-1 text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">语音识别与硬件</h3>
        <Card className="divide-y divide-line">
          <div className="flex flex-col @[680px]:flex-row @[680px]:items-center justify-between gap-3 px-4 py-3">
            <div className="flex min-w-0 flex-1 items-center gap-3">
              <div className="flex size-8 items-center justify-center rounded-lg bg-accent-soft text-accent shrink-0">
                <Mic className="size-4" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-[13.5px] font-medium text-ink">ASR 语音识别 (Parakeet / Qwen3)</div>
                <div
                  className="truncate text-xs text-ink-muted"
                  title={String(health?.parakeet?.detail || "")}
                >
                  {String(health?.parakeet?.detail || (pkOk ? `${health?.parakeet?.engine || "parakeet"} (${health?.parakeet?.backend || "onnx"})` : "点击右上角重新探测"))}
                </div>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2 shrink-0 pl-11 @[680px]:pl-0">
              <Badge tone={pkOk ? "ok" : "warn"} dot>
                {pkOk ? "就绪" : "待安装"}
              </Badge>
              <Button
                variant="outline"
                size="xs"
                onClick={() => void submitSetup("setup-asr", { provider: "parakeet", device: "auto" })}
              >
                安装 / 修复 Parakeet
              </Button>
              <Button
                variant="ghost"
                size="xs"
                onClick={() => void submitSetup("setup-asr", { provider: "qwen_asr", device: "auto" })}
              >
                安装 Qwen3-ASR
              </Button>
            </div>
          </div>

          <div className="flex flex-col @[560px]:flex-row @[560px]:items-center justify-between gap-3 px-4 py-3">
            <div className="flex min-w-0 flex-1 items-center gap-3">
              <div className="flex size-8 items-center justify-center rounded-lg bg-subtle text-ink-muted shrink-0">
                <Sliders className="size-4" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-[13.5px] font-medium text-ink">MFA 声学对轴</div>
                <div className="truncate text-xs text-ink-muted" title={String(health?.mfa?.detail || "")}>
                  {String(health?.mfa?.detail || "可选：英文词级强制对齐")}
                </div>
              </div>
            </div>
            <div className="flex items-center gap-2 shrink-0 pl-11 @[560px]:pl-0">
              <Badge tone={mfaOk ? "ok" : health?.mfa?.mode === "auto" ? "neutral" : "warn"} dot>
                {mfaOk ? "就绪" : health?.mfa?.mode === "auto" ? "自动回退 ASR" : "未就绪"}
              </Badge>
              <Button variant="outline" size="xs" onClick={() => void submitSetup("setup-mfa")}>
                安装 / 修复 MFA
              </Button>
            </div>
          </div>

          <div className="flex items-center justify-between gap-4 px-4 py-3">
            <div className="flex min-w-0 flex-1 items-center gap-3">
              <div className="flex size-8 items-center justify-center rounded-lg bg-subtle text-ink-muted shrink-0">
                <Cpu className="size-4" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-[13.5px] font-medium text-ink">GPU 与视频硬编</div>
                <div
                  className="truncate text-xs text-ink-muted"
                  title={String(health?.gpu?.version || health?.gpu?.detail || "")}
                >
                  {String(health?.gpu?.version || health?.gpu?.detail || "正在探测 GPU...")}
                </div>
              </div>
            </div>
            <Badge tone={gpuOk ? "ok" : "neutral"} dot className="shrink-0">
              {health?.gpu?.hevc_nvenc ? "HEVC NVENC" : gpuOk ? "GPU 就绪" : "CPU"}
            </Badge>
          </div>
        </Card>
      </section>

      {/* AI Translation Engine & Live Model Discovery */}
      <section className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-2 px-1">
          <h3 className="text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">AI 翻译引擎</h3>
          <Button
            variant="outline"
            size="xs"
            onClick={() => openHarnessWizard(harnessProvider)}
          >
            <Wand2 className="size-3.5" />
            CLI 安装向导
          </Button>
        </div>
        <Card className="p-4 flex flex-col gap-3.5">
          <div className="flex flex-col @[560px]:flex-row @[560px]:items-center justify-between gap-3">
            <div className="flex min-w-0 flex-1 items-center gap-3">
              <div className="flex size-8 items-center justify-center rounded-lg bg-accent-soft text-accent shrink-0">
                <Sparkles className="size-4" />
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-[13.5px] font-medium text-ink">翻译执行方式</div>
                <div className="truncate text-xs text-ink-muted">选择本机 AI Harness CLI 或直连 LLM API</div>
              </div>
            </div>

            <Select value={engineKey} onValueChange={(v) => void handleEngineSwitch(v)}>
              <SelectTrigger className="w-full @[560px]:w-64 shrink-0"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="api">LLM API 直连（推荐）</SelectItem>
                  <SelectItem value="harness:antigravity">AI Harness · Antigravity (agy)</SelectItem>
                  <SelectItem value="harness:codex">AI Harness · OpenAI Codex</SelectItem>
                  <SelectItem value="harness:deepseek">AI Harness · DeepSeek (dsh)</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>

          {semanticBackend === "api" ? (
            <div key="engine-api" className="sf-tab-enter rounded-xl border border-line bg-canvas/60 p-3.5 flex flex-col gap-3">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div className="flex flex-col gap-1">
                  <label className="text-xs text-ink-muted">API 提供商</label>
                  <Select value={activeApiProvider} onValueChange={(v) => void handleProviderChange(v)}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectGroup>
                        {providerKeys.map((k) => (
                          <SelectItem key={k} value={k}>
                            {PROVIDER_LABELS[k] || k}
                          </SelectItem>
                        ))}
                      </SelectGroup>
                    </SelectContent>
                  </Select>
                </div>

                <div className="flex flex-col gap-1">
                  <div className="flex items-center justify-between gap-2">
                    <label className="min-w-0 truncate text-xs text-ink-muted">
                      当前翻译模型 {modelSource ? `(${modelSource})` : ""}
                    </label>
                    <button
                      type="button"
                      onClick={() => void fetchModels(activeApiProvider, true)}
                      className="inline-flex shrink-0 whitespace-nowrap items-center gap-1 text-[11px] text-accent-ink hover:underline cursor-pointer"
                    >
                      <RefreshCw className={cn("size-3", modelsLoading ? "animate-spin" : "")} />
                      在线刷新模型
                    </button>
                  </div>
                  <div className="flex gap-1.5">
                    {models.length > 0 ? (
                      <Select
                        value={
                          models.some((m) => m.id === (customModel || defaultModelHint))
                            ? customModel || defaultModelHint
                            : "__custom__"
                        }
                        onValueChange={(v) => {
                          if (v !== "__custom__") void handleModelApply(v);
                        }}
                      >
                        <SelectTrigger className="flex-1"><SelectValue placeholder="选择在线模型" /></SelectTrigger>
                        <SelectContent>
                          <SelectGroup>
                            {models.slice(0, 60).map((m) => (
                              <SelectItem key={m.id} value={m.id}>
                                {m.label || m.id}
                              </SelectItem>
                            ))}
                            <SelectItem value="__custom__">自定义模型 ID（在下方输入）</SelectItem>
                          </SelectGroup>
                        </SelectContent>
                      </Select>
                    ) : null}
                  </div>
                </div>
              </div>

              {activeApiEnvKey ? (
                <div className="flex flex-col gap-2 rounded-lg border border-line/80 bg-surface/80 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <label className="inline-flex items-center gap-1.5 text-xs font-medium text-ink">
                      <KeyRound className="size-3.5 text-accent" />
                      <span>API Key</span>
                      <code className="font-mono text-[11px] text-ink-muted">{activeApiEnvKey}</code>
                    </label>
                    <div className="flex items-center gap-1.5">
                      {isKeychainManaged ? (
                        <Badge tone="ok" className="text-[10px] px-1.5 py-0">
                          密钥库托管中
                        </Badge>
                      ) : secretSources[activeApiEnvKey] === "plaintext" ? (
                        <Badge tone="warn" className="text-[10px] px-1.5 py-0">
                          明文
                        </Badge>
                      ) : null}
                      <Badge tone={hasSavedApiKey ? "ok" : "warn"} dot>
                        {hasSavedApiKey ? "已配置" : isLocalApiProvider ? "本机免 Key" : "待填写"}
                      </Badge>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <div className="flex flex-1 min-w-[180px] items-center gap-1.5">
                      <Input
                        type={showApiKey ? "text" : "password"}
                        value={apiKeyInput}
                        onChange={(e) => setApiKeyInput(e.target.value)}
                        placeholder={
                          isKeychainManaged
                            ? "已由系统密钥库托管（留空可直接测试连接，输入新值可替换）"
                            : isLocalApiProvider
                              ? "本机 Ollama 填 ollama 或留空"
                              : `粘贴你的 ${activeApiEnvKey}`
                        }
                        mono
                        className="flex-1 min-w-0"
                      />
                      <Button
                        variant="outline"
                        size="icon"
                        type="button"
                        title={showApiKey ? "隐藏 API Key" : "显示 API Key"}
                        onClick={() => setShowApiKey((v) => !v)}
                      >
                        {showApiKey ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                      </Button>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={savingApiKey}
                        onClick={() => void handleSaveApiKey()}
                      >
                        <Save className="size-3.5" />
                        {savingApiKey ? "保存中..." : "保存 Key"}
                      </Button>
                      <Button
                        variant="tonal"
                        size="sm"
                        disabled={testingApiKey}
                        onClick={() => void handleTestApiConnection()}
                      >
                        {testingApiKey ? (
                          <Loader2 className="size-3.5 animate-spin" />
                        ) : (
                          <PlugZap className="size-3.5" />
                        )}
                        {testingApiKey ? "测试中..." : "测试连接"}
                      </Button>
                    </div>
                  </div>
                  {apiTestResult ? (
                    <div
                      className={cn(
                        "flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs",
                        apiTestResult.ok
                          ? "border-ok/35 bg-ok-soft/60 text-ok"
                          : apiTestResult.unsupported_models_endpoint
                            ? "border-warn/35 bg-warn-soft/60 text-ink"
                            : "border-danger/35 bg-danger-soft/60 text-danger"
                      )}
                    >
                      {apiTestResult.ok ? (
                        <CheckCircle2 className="size-3.5 shrink-0" />
                      ) : (
                        <AlertCircle className="size-3.5 shrink-0" />
                      )}
                      <span className="break-words">{apiTestResult.message}</span>
                    </div>
                  ) : null}
                </div>
              ) : null}

              <div className="flex flex-wrap items-center gap-2">
                <Input
                  value={customModel}
                  onChange={(e) => setCustomModel(e.target.value)}
                  placeholder="可直接输入任意最新模型 ID，如 gemini-3.8-flash / deepseek-v4.1-flash"
                  mono
                  className="flex-1"
                />
                <Button variant="primary" size="sm" onClick={() => void handleModelApply(customModel)}>
                  应用模型
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => openSettingsSection("advanced", { cfgKey: "providers" })}
                >
                  自定义端点 (providers.json)
                </Button>
              </div>
            </div>
          ) : (
            <div key={`engine-harness-${harnessProvider}`} className="sf-tab-enter">
              <HarnessAccountCard
                provider={harnessProvider}
                envVals={envVals}
                onEnvUpdated={(updates) => setEnvVals((prev) => ({ ...prev, ...updates }))}
              />
            </div>
          )}
        </Card>
      </section>

      {/* External Professional Editors & Media Players */}
      <ExternalToolsCard />

      {/* Native OS Capabilities (Keychain, Notifications, App Update Check) */}
      <NativeCapabilitiesCard
        refreshTrigger={secretsVersion}
        onSecretsMigrated={(env) => applyEnvState(env, providers, activeApiProvider)}
      />

      {/* Media Tools Updater */}
      <section className="flex flex-col gap-2">
        <div className="flex items-center justify-between px-1">
          <h3 className="text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">媒体工具</h3>
          <Button variant="outline" size="xs" disabled={checkingTools} onClick={() => void handleCheckUpdates()}>
            <RefreshCw className={cn("size-3.5", checkingTools ? "animate-spin" : "")} />
            {checkingTools ? "检查更新中..." : "检查最新版本"}
          </Button>
        </div>
        <Card className="divide-y divide-line">
          {!toolsLoaded ? (
            <div className="px-4 py-6 text-center text-xs text-ink-subtle">正在读取本地工具信息...</div>
          ) : tools.length === 0 ? (
            <div className="px-4 py-6 text-center text-xs text-ink-subtle">暂未获取到本地媒体工具信息，可点击右上角「检查最新版本」重试</div>
          ) : (
            tools.map((t) => {
              const prog = toolUpdateProgress[t.id];
              return (
                <div key={t.id} className="flex flex-col gap-2 px-4 py-3">
                  <div className="flex items-center justify-between gap-4">
                    <div className="flex min-w-0 flex-1 items-center gap-3">
                      <div className="flex size-8 items-center justify-center rounded-lg bg-subtle text-ink-muted shrink-0">
                        <Wrench className="size-3.5" />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-[13.5px] font-medium text-ink">{t.name || t.id}</span>
                          <span className="font-mono text-xs text-ink-muted">{t.currentVersion || (t.installed ? "已安装" : "未安装")}</span>
                          {t.originLabel && t.installed ? (
                            <Badge tone="neutral">{t.originLabel}</Badge>
                          ) : null}
                          {t.updateAvailable && t.latestVersion ? (
                            <Badge tone="accent">可更新 → {t.latestVersion}</Badge>
                          ) : null}
                        </div>
                        <div
                          className="mt-0.5 truncate font-mono text-[11px] text-ink-subtle"
                          title={t.path || t.description || "未检测到路径"}
                        >
                          {t.path || t.description || "未检测到路径"}
                        </div>
                      </div>
                    </div>
                    <Button
                      variant={t.updateAvailable || !t.installed ? "tonal" : "outline"}
                      size="xs"
                      className="shrink-0"
                      disabled={Boolean(prog?.running)}
                      onClick={async () => {
                        if (!api) return;
                        await api.updateTool(t.id, false);
                        toast.info(`已开始后台安装/更新 ${t.name || t.id}`);
                      }}
                    >
                      <Download className="size-3" />
                      {prog?.running ? `更新中 ${prog.percent}%` : t.installed ? "更新" : "一键安装"}
                    </Button>
                  </div>
                  {prog?.running ? (
                    <div className="flex flex-col gap-1 pl-11">
                      <div className="flex items-center justify-between text-[11px] text-ink-muted">
                        <span className="truncate">{prog.message}</span>
                        <span className="font-mono tabular-nums">{prog.percent}%</span>
                      </div>
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-subtle">
                        <div
                          className="h-full rounded-full bg-accent transition-[width] duration-200"
                          style={{ width: `${Math.max(4, prog.percent)}%` }}
                        />
                      </div>
                    </div>
                  ) : null}
                </div>
              );
            })
          )}
        </Card>
      </section>

      <HarnessInstallWizard
        onEnvUpdated={(updates) => {
          setEnvVals((prev) => ({ ...prev, ...updates }));
          setSecretsVersion((n) => n + 1);
        }}
      />
    </div>
  );
}
