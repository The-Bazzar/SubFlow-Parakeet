import { ChevronDown, FolderOpen, RotateCcw, SlidersHorizontal } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { getPlatform } from "@/lib/platform";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export interface DeckOverridesState {
  jsonPath: string;
  assPath: string;
  srcLang: string;
  tgtLang: string;
  asrEngine: string;
  parakeetBackend: string;
  semanticBackend: string;
  harnessProvider: string;
  mfaEnabled: string;
  skipBurn: string;
  proofread: string;
  forceRebuild: boolean;
  dryRun: boolean;
}

export const EMPTY_OVERRIDES: DeckOverridesState = {
  jsonPath: "",
  assPath: "",
  srcLang: "",
  tgtLang: "",
  asrEngine: "__default__",
  parakeetBackend: "__default__",
  semanticBackend: "__default__",
  harnessProvider: "__default__",
  mfaEnabled: "__default__",
  skipBurn: "__default__",
  proofread: "__default__",
  forceRebuild: false,
  dryRun: false,
};

export function countActiveOverrides(o: DeckOverridesState): number {
  let n = 0;
  if (o.jsonPath.trim()) n++;
  if (o.assPath.trim()) n++;
  if (o.srcLang.trim()) n++;
  if (o.tgtLang.trim()) n++;
  if (o.asrEngine !== "__default__") n++;
  if (o.parakeetBackend !== "__default__") n++;
  if (o.semanticBackend !== "__default__") n++;
  if (o.harnessProvider !== "__default__") n++;
  if (o.mfaEnabled !== "__default__") n++;
  if (o.skipBurn !== "__default__") n++;
  if (o.proofread !== "__default__") n++;
  if (o.forceRebuild) n++;
  if (o.dryRun) n++;
  return n;
}

export function buildOverridesEnv(o: DeckOverridesState): Record<string, string> {
  const out: Record<string, string> = {};
  if (o.asrEngine !== "__default__") out.ASR_ENGINE = o.asrEngine;
  if (o.parakeetBackend !== "__default__") out.PARAKEET_BACKEND = o.parakeetBackend;
  if (o.semanticBackend !== "__default__") out.SEMANTIC_BACKEND = o.semanticBackend;
  if (o.harnessProvider !== "__default__") out.HARNESS_PROVIDER = o.harnessProvider;
  if (o.mfaEnabled !== "__default__") out.MFA_ENABLED = o.mfaEnabled;
  if (o.skipBurn !== "__default__") out.PIPELINE_SKIP_BURN = o.skipBurn;
  if (o.proofread !== "__default__") out.PROOFREAD = o.proofread;
  if (o.forceRebuild) out.FORCE_REBUILD = "1";
  if (o.dryRun) out.DRY_RUN = "1";
  return out;
}

interface Props {
  expanded: boolean;
  onToggle: () => void;
  value: DeckOverridesState;
  onChange: (next: DeckOverridesState) => void;
  embedded?: boolean;
}

export function DeckOverridesCard({ expanded, onToggle, value, onChange, embedded = false }: Props) {
  const wsDir = useWorkbenchStore((s) => s.settings?.workspace_dir);
  const activeCount = countActiveOverrides(value);

  const patch = (p: Partial<DeckOverridesState>) => onChange({ ...value, ...p });

  const pickOne = async (title: string, ext: string, field: "jsonPath" | "assPath") => {
    const files = await getPlatform().pickFiles({
      title,
      defaultPath: wsDir,
      filters: [{ name: ext.toUpperCase(), extensions: [ext] }],
    });
    if (files[0]) patch({ [field]: files[0] });
  };

  const accordion = (
    <div className="sf-accordion" data-open={expanded ? "true" : "false"}>
      <div>
        <div className="border-t border-line bg-canvas/55 px-4 py-3.5 flex flex-col gap-3">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs text-ink-muted">已有听录 JSON（跳过识别）</label>
              <div className="flex gap-1.5">
                <Input
                  value={value.jsonPath}
                  onChange={(e) => patch({ jsonPath: e.target.value })}
                  placeholder="可选：直接从已有 JSON 进入翻译"
                  mono
                  clearable
                  onClear={() => patch({ jsonPath: "" })}
                />
                <Button
                  variant="outline"
                  size="icon"
                  onClick={() => void pickOne("选择听录 JSON", "json", "jsonPath")}
                >
                  <FolderOpen className="size-3.5" />
                </Button>
              </div>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-xs text-ink-muted">已有双语 ASS（直接压制）</label>
              <div className="flex gap-1.5">
                <Input
                  value={value.assPath}
                  onChange={(e) => patch({ assPath: e.target.value })}
                  placeholder="可选：跳过识别翻译直接硬压"
                  mono
                  clearable
                  onClear={() => patch({ assPath: "" })}
                />
                <Button
                  variant="outline"
                  size="icon"
                  onClick={() => void pickOne("选择双语 ASS", "ass", "assPath")}
                >
                  <FolderOpen className="size-3.5" />
                </Button>
              </div>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-xs text-ink-muted">源语言覆盖</label>
              <Input
                value={value.srcLang}
                onChange={(e) => patch({ srcLang: e.target.value })}
                placeholder="如 en / ja（留空沿用默认）"
              />
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-xs text-ink-muted">目标语言覆盖</label>
              <Input
                value={value.tgtLang}
                onChange={(e) => patch({ tgtLang: e.target.value })}
                placeholder="如 zh（留空沿用默认）"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
            <div className="flex flex-col gap-1">
              <label className="text-xs text-ink-muted">ASR 引擎</label>
              <Select value={value.asrEngine} onValueChange={(v) => patch({ asrEngine: v })}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="__default__">沿用默认</SelectItem>
                    <SelectItem value="parakeet">Parakeet TDT</SelectItem>
                    <SelectItem value="auto">Auto 智能路由</SelectItem>
                    <SelectItem value="qwen_asr">Qwen3-ASR</SelectItem>
                    <SelectItem value="whisperx">WhisperX</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-xs text-ink-muted">Parakeet 后端</label>
              <Select value={value.parakeetBackend} onValueChange={(v) => patch({ parakeetBackend: v })}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="__default__">沿用默认</SelectItem>
                    <SelectItem value="onnx">ONNX 原生 GPU</SelectItem>
                    <SelectItem value="wsl">WSL NeMo</SelectItem>
                    <SelectItem value="auto">Auto 自动</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-xs text-ink-muted">语义翻译模式</label>
              <Select value={value.semanticBackend} onValueChange={(v) => patch({ semanticBackend: v })}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="__default__">沿用默认</SelectItem>
                    <SelectItem value="harness">AI Harness</SelectItem>
                    <SelectItem value="api">LLM API 直连</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-xs text-ink-muted">Harness CLI 厂商</label>
              <Select value={value.harnessProvider} onValueChange={(v) => patch({ harnessProvider: v })}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="__default__">沿用默认</SelectItem>
                    <SelectItem value="antigravity">Antigravity (agy)</SelectItem>
                    <SelectItem value="codex">Codex</SelectItem>
                    <SelectItem value="deepseek">DeepSeek (dsh)</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-xs text-ink-muted">MFA 声学对轴</label>
              <Select value={value.mfaEnabled} onValueChange={(v) => patch({ mfaEnabled: v })}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="__default__">沿用默认</SelectItem>
                    <SelectItem value="auto">智能自动 (auto)</SelectItem>
                    <SelectItem value="1">强制开启</SelectItem>
                    <SelectItem value="0">本次关闭</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-xs text-ink-muted">视频硬压</label>
              <Select value={value.skipBurn} onValueChange={(v) => patch({ skipBurn: v })}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="__default__">沿用默认</SelectItem>
                    <SelectItem value="0">本次硬压成片</SelectItem>
                    <SelectItem value="1">仅出字幕不硬压</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>

            <div className="flex flex-col gap-1">
              <label className="text-xs text-ink-muted">自动校对</label>
              <Select value={value.proofread} onValueChange={(v) => patch({ proofread: v })}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectItem value="__default__">沿用默认</SelectItem>
                    <SelectItem value="1">本次开启</SelectItem>
                    <SelectItem value="0">本次关闭</SelectItem>
                  </SelectGroup>
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-0.5">
            <div className="flex flex-wrap items-center gap-5">
              <label className="inline-flex items-center gap-2 text-[13px] text-ink cursor-pointer">
                <Switch checked={value.forceRebuild} onCheckedChange={(c) => patch({ forceRebuild: c })} />
                <span>强制重建缓存</span>
              </label>
              <label className="inline-flex items-center gap-2 text-[13px] text-ink cursor-pointer">
                <Switch checked={value.dryRun} onCheckedChange={(c) => patch({ dryRun: c })} />
                <span>演练预览</span>
              </label>
            </div>
            <Button variant="ghost" size="xs" onClick={() => onChange({ ...EMPTY_OVERRIDES })}>
              <RotateCcw className="size-3.5" />
              重置覆盖
            </Button>
          </div>
        </div>
      </div>
    </div>
  );

  if (embedded) return accordion;

  return (
    <Card className="overflow-hidden">
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full items-center gap-3 px-4 py-3 text-left hover:bg-subtle/55 transition-colors cursor-pointer"
      >
        <div
          className={cn(
            "flex size-8 items-center justify-center rounded-xl transition-colors",
            expanded ? "bg-accent-soft text-accent" : "bg-subtle text-ink-muted"
          )}
        >
          <SlidersHorizontal className="size-4" />
        </div>
        <span className="flex-1 text-[13.5px] font-medium text-ink">高级参数覆盖（仅本次运行）</span>
        {activeCount > 0 ? <Badge tone="accent">已覆写 {activeCount} 项</Badge> : null}
        <ChevronDown
          className={cn(
            "size-4 text-ink-subtle transition-transform duration-200 ease-[cubic-bezier(0.2,0,0,1)]",
            expanded ? "rotate-180 text-accent" : ""
          )}
        />
      </button>
      {accordion}
    </Card>
  );
}
