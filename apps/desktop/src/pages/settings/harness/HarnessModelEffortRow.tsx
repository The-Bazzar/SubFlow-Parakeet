import * as React from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { HarnessAccountInfo } from "@/lib/types";

const DEFAULT_EFFORT_OPTIONS: { value: string; label: string }[] = [
  { value: "__default__", label: "默认（跟随 CLI）" },
  { value: "none", label: "none（关闭推理）" },
  { value: "low", label: "low（快速）" },
  { value: "medium", label: "medium（均衡）" },
  { value: "high", label: "high（深度）" },
  { value: "xhigh", label: "xhigh（超高）" },
  { value: "max", label: "max（极限）" },
];

const AGY_EMBEDDED_EFFORT_RE = /-(none|low|medium|high|xhigh|max)$/i;

export const MODEL_ENV_KEY_MAP: Record<string, string> = {
  antigravity: "AGY_MODEL",
  codex: "CODEX_MODEL",
  deepseek: "DSH_MODEL",
};

export const EFFORT_ENV_KEY_MAP: Record<string, string> = {
  antigravity: "AGY_EFFORT",
  codex: "CODEX_EFFORT",
  deepseek: "DSH_EFFORT",
};

export function isLegacyEffortCompatible(effort: string, provider: string): boolean {
  const clean = effort.trim().toLowerCase();
  if (!clean) return true;
  if (provider === "antigravity") return ["low", "medium", "high", "xhigh"].includes(clean);
  if (provider === "codex") return ["none", "minimal", "low", "medium", "high", "xhigh"].includes(clean);
  if (provider === "deepseek") return ["none", "low", "medium", "high", "xhigh", "max"].includes(clean);
  return true;
}

export function isLegacyModelCompatible(model: string, provider: string): boolean {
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

function getAgyModelEffortLock(model: string): { locked: boolean; kind: "embedded" | "orchestrator" | null; tier: string } {
  const clean = model.trim();
  if (!clean) return { locked: false, kind: null, tier: "" };
  const match = AGY_EMBEDDED_EFFORT_RE.exec(clean);
  if (match) return { locked: true, kind: "embedded", tier: match[1].toLowerCase() };
  if (clean.toLowerCase().includes("orchestrator")) return { locked: true, kind: "orchestrator", tier: "" };
  return { locked: false, kind: null, tier: "" };
}

interface Props {
  canonical: string;
  account?: HarnessAccountInfo;
  modelEnvKey: string;
  effortEnvKey: string;
  currentModel: string;
  currentEffort: string;
  savingModel: boolean;
  onSaveModel: (model: string) => void;
  onSaveEffort: (effort: string) => void;
}

export function HarnessModelEffortRow({
  canonical,
  account,
  modelEnvKey,
  effortEnvKey,
  currentModel,
  currentEffort,
  savingModel,
  onSaveModel,
  onSaveEffort,
}: Props) {
  const [customModel, setCustomModel] = React.useState(currentModel);
  const [customModelMode, setCustomModelMode] = React.useState(false);

  React.useEffect(() => {
    setCustomModel(currentModel);
    setCustomModelMode(false);
  }, [currentModel, canonical]);

  const models = account?.models || [];
  const agyEffortLock = React.useMemo(
    () => (canonical === "antigravity" ? getAgyModelEffortLock(currentModel) : { locked: false, kind: null, tier: "" }),
    [canonical, currentModel]
  );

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
    <div className="grid grid-cols-1 @[620px]:grid-cols-3 gap-2.5 border-t border-line/80 pt-3">
      <div className="@[620px]:col-span-2 flex flex-col gap-1">
        <label className="text-xs text-ink-muted">
          Harness 模型 ({modelEnvKey})
          {models.length > 0 ? ` · ${models.length}` : ""}
        </label>
        {models.length > 0 ? (
          <div className="flex flex-wrap items-center gap-1.5">
            <Select
              value={modelSelectValue}
              onValueChange={(v) => {
                if (v === "__default__") {
                  setCustomModelMode(false);
                  onSaveModel("");
                } else if (v === "__custom__") {
                  setCustomModelMode(true);
                } else {
                  setCustomModelMode(false);
                  onSaveModel(v);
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
                    if (e.key === "Enter") onSaveModel(customModel);
                  }}
                  placeholder="输入自定义模型 ID"
                  mono
                  className="flex-1"
                />
                <Button variant="primary" size="xs" disabled={savingModel} onClick={() => onSaveModel(customModel)}>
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
                if (e.key === "Enter") onSaveModel(customModel);
              }}
              placeholder="留空跟随 CLI 默认，或输入指定模型 ID"
              mono
              className="flex-1"
            />
            <Button variant="outline" size="xs" disabled={savingModel} onClick={() => onSaveModel(customModel)}>
              应用
            </Button>
          </div>
        )}
      </div>

      <div className="flex flex-col gap-1">
        <label className="text-xs text-ink-muted">推理强度 ({effortEnvKey})</label>
        {agyEffortLock.locked ? (
          <Select value="__locked__" disabled>
            <SelectTrigger>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                <SelectItem value="__locked__">
                  {agyEffortLock.kind === "embedded"
                    ? `随模型固定 (${agyEffortLock.tier})`
                    : "由模型自动调度"}
                </SelectItem>
              </SelectGroup>
            </SelectContent>
          </Select>
        ) : (
          <Select value={currentEffort || "__default__"} onValueChange={onSaveEffort}>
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
      </div>
    </div>
  );
}
