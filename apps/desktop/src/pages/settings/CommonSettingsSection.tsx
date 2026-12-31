import * as React from "react";
import { RefreshCw } from "lucide-react";
import { toast } from "sonner";
import { FloatingSaveBar } from "@/components/settings/FloatingSaveBar";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { registerSettingsSaver } from "@/lib/settingsSaveBus";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const COMMON_KEYS = [
  "ASR_ENGINE",
  "PARAKEET_BACKEND",
  "PARAKEET_MODEL",
  "MFA_ENABLED",
  "PARAKEET_MAX_CHUNK_SECONDS",
  "SEMANTIC_BACKEND",
  "HARNESS_PROVIDER",
  "HARNESS_SENTENCE_PART_SIZE",
  "PIPELINE_SKIP_BURN",
  "PROOFREAD",
  "ZH_PUNCTUATION_NORMALIZE",
];

function isOn(v?: string): boolean {
  return ["1", "true", "yes", "on"].includes((v || "0").toLowerCase());
}

function normalizeMfaMode(v?: string): "auto" | "1" | "0" {
  const clean = (v ?? "").trim().toLowerCase();
  if (clean === "auto") return "auto";
  if (["1", "true", "yes", "on"].includes(clean)) return "1";
  return "0";
}

export function CommonSettingsSection() {
  const api = useWorkbenchStore((s) => s.api);
  const refreshHealth = useWorkbenchStore((s) => s.refreshHealth);
  const setSettingsDirty = useWorkbenchStore((s) => s.setSettingsDirty);
  const [vals, setVals] = React.useState<Record<string, string>>({});
  const [savedVals, setSavedVals] = React.useState<Record<string, string>>({});
  const [saving, setSaving] = React.useState(false);

  const load = React.useCallback(async () => {
    if (!api) return;
    const res = await api.getEnvConfig();
    const v = res.values || {};
    setVals(v);
    setSavedVals(v);
  }, [api]);

  React.useEffect(() => {
    void load();
  }, [load]);

  const isDirty = React.useMemo(
    () => COMMON_KEYS.some((k) => (vals[k] ?? "") !== (savedVals[k] ?? "")),
    [vals, savedVals]
  );

  React.useEffect(() => {
    setSettingsDirty(isDirty);
    return () => setSettingsDirty(false);
  }, [isDirty, setSettingsDirty]);

  const setKey = (k: string, v: string) => setVals((prev) => ({ ...prev, [k]: v }));

  const save = React.useCallback(async (): Promise<boolean> => {
    if (!api) return false;
    setSaving(true);
    try {
      const updates: Record<string, string> = {};
      for (const k of COMMON_KEYS) {
        if (vals[k] !== undefined) updates[k] = String(vals[k]);
      }
      const res = await api.saveEnvConfig({ updates });
      const next = res.values || vals;
      setVals(next);
      setSavedVals(next);
      setSettingsDirty(false);
      toast.success("常用设置已保存至 .env");
      void refreshHealth();
      return true;
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
      return false;
    } finally {
      setSaving(false);
    }
  }, [api, vals, refreshHealth, setSettingsDirty]);

  React.useEffect(() => registerSettingsSaver(save), [save]);

  return (
    <div className="flex flex-col gap-6 pb-10">
      <section className="flex flex-col gap-2">
        <div className="flex items-center justify-between px-1">
          <h3 className="text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">语音识别与声学对轴</h3>
          <Button variant="ghost" size="xs" onClick={() => void load()}>
            <RefreshCw className="size-3" />
            重新读取
          </Button>
        </div>
        <Card className="divide-y divide-line">
          <div className="flex flex-col @[480px]:flex-row @[480px]:items-center justify-between gap-2.5 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">默认语音识别引擎</span>
            <Select value={vals.ASR_ENGINE || "parakeet"} onValueChange={(v) => setKey("ASR_ENGINE", v)}>
              <SelectTrigger className="w-full @[480px]:w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="parakeet">Parakeet TDT（推荐）</SelectItem>
                  <SelectItem value="auto">Auto 智能回退</SelectItem>
                  <SelectItem value="qwen_asr">Qwen3-ASR（日/中/韩）</SelectItem>
                  <SelectItem value="whisperx">WhisperX</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col @[480px]:flex-row @[480px]:items-center justify-between gap-2.5 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">Parakeet 运行后端</span>
            <Select value={vals.PARAKEET_BACKEND || "onnx"} onValueChange={(v) => setKey("PARAKEET_BACKEND", v)}>
              <SelectTrigger className="w-full @[480px]:w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="onnx">ONNX 原生 GPU（推荐）</SelectItem>
                  <SelectItem value="wsl">WSL NeMo 后端</SelectItem>
                  <SelectItem value="auto">自动选择</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col @[480px]:flex-row @[480px]:items-center justify-between gap-2.5 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">Parakeet 模型路由</span>
            <Select value={vals.PARAKEET_MODEL || "auto"} onValueChange={(v) => setKey("PARAKEET_MODEL", v)}>
              <SelectTrigger className="w-full @[480px]:w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="auto">自动路由（英 v2 / 欧 v3）</SelectItem>
                  <SelectItem value="v2">Parakeet v2（英语专精）</SelectItem>
                  <SelectItem value="v3">Parakeet v3（25 语种）</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col @[480px]:flex-row @[480px]:items-center justify-between gap-2.5 px-4 py-3">
            <div>
              <div className="text-[13.5px] font-medium text-ink">MFA 声学对轴模式</div>
              <div className="text-xs text-ink-muted">auto 自动探测英文与运行时，不可用时回退原生词级轴</div>
            </div>
            <Select value={normalizeMfaMode(vals.MFA_ENABLED)} onValueChange={(v) => setKey("MFA_ENABLED", v)}>
              <SelectTrigger className="w-full @[480px]:w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="auto">智能自动（auto）</SelectItem>
                  <SelectItem value="1">强制开启（仅英文）</SelectItem>
                  <SelectItem value="0">关闭（原生词级轴）</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
          <div className="flex items-center justify-between gap-4 px-4 py-3">
            <div>
              <div className="text-[13.5px] font-medium text-ink">最大切窗时长（秒）</div>
              <div className="text-xs text-ink-muted">推荐 42，上限 55</div>
            </div>
            <Input
              value={vals.PARAKEET_MAX_CHUNK_SECONDS || "42"}
              onChange={(e) => setKey("PARAKEET_MAX_CHUNK_SECONDS", e.target.value)}
              mono
              className="w-28"
            />
          </div>
        </Card>
      </section>

      <section className="flex flex-col gap-2">
        <h3 className="px-1 text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">AI 翻译与成片输出</h3>
        <Card className="divide-y divide-line">
          <div className="flex flex-col @[480px]:flex-row @[480px]:items-center justify-between gap-2.5 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">语义翻译模式</span>
            <Select value={vals.SEMANTIC_BACKEND || "api"} onValueChange={(v) => setKey("SEMANTIC_BACKEND", v)}>
              <SelectTrigger className="w-full @[480px]:w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="api">LLM API 直连（新手推荐）</SelectItem>
                  <SelectItem value="harness">AI Harness 代理（高阶考据）</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
          <div className="flex flex-col @[480px]:flex-row @[480px]:items-center justify-between gap-2.5 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">Harness CLI 厂商</span>
            <Select value={vals.HARNESS_PROVIDER || "antigravity"} onValueChange={(v) => setKey("HARNESS_PROVIDER", v)}>
              <SelectTrigger className="w-full @[480px]:w-56"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  <SelectItem value="antigravity">Antigravity (agy)</SelectItem>
                  <SelectItem value="codex">OpenAI Codex</SelectItem>
                  <SelectItem value="deepseek">DeepSeek (dsh)</SelectItem>
                </SelectGroup>
              </SelectContent>
            </Select>
          </div>
          <div className="flex items-center justify-between gap-4 px-4 py-3">
            <div>
              <div className="text-[13.5px] font-medium text-ink">跳过视频硬压</div>
              <div className="text-xs text-ink-muted">仅导出 ASS / SRT，不压制视频</div>
            </div>
            <Switch
              checked={isOn(vals.PIPELINE_SKIP_BURN)}
              onCheckedChange={(c) => setKey("PIPELINE_SKIP_BURN", c ? "1" : "0")}
            />
          </div>
          <div className="flex items-center justify-between gap-4 px-4 py-3">
            <span className="text-[13.5px] font-medium text-ink">自动执行独立校对</span>
            <Switch checked={isOn(vals.PROOFREAD)} onCheckedChange={(c) => setKey("PROOFREAD", c ? "1" : "0")} />
          </div>
          <div className="flex items-center justify-between gap-4 px-4 py-3">
            <div>
              <div className="text-[13.5px] font-medium text-ink">中文字幕标点清洗</div>
              <div className="text-xs text-ink-muted">去句末句号、停顿逗号转空格</div>
            </div>
            <Switch
              checked={isOn(vals.ZH_PUNCTUATION_NORMALIZE)}
              onCheckedChange={(c) => setKey("ZH_PUNCTUATION_NORMALIZE", c ? "1" : "0")}
            />
          </div>
        </Card>
      </section>

      <FloatingSaveBar
        visible={isDirty}
        saving={saving}
        message="常用设置有未保存修改"
        onDiscard={() => setVals(savedVals)}
        onSave={() => void save()}
      />
    </div>
  );
}
