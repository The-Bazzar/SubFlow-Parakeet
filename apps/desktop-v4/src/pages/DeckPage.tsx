import * as React from "react";
import { ChevronRight, FolderOpen, Play } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { getPlatform } from "@/lib/platform";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";
import {
  buildOverridesEnv,
  DeckOverridesCard,
  EMPTY_OVERRIDES,
  type DeckOverridesState,
} from "./deck/DeckOverridesCard";
import { LiveLogDrawer } from "./deck/LiveLogDrawer";
import { TaskQueueCard } from "./deck/TaskQueueCard";
import { TelemetryPanel } from "./deck/TelemetryPanel";

const STAGE_LABELS: Record<string, string> = {
  download: "下载",
  prepare: "稳轴转码",
  extract_audio: "提取音频",
  asr: "语音识别",
  whisper: "语音识别",
  align: "词级对齐",
  glossary: "词表审阅",
  "glossary/source_review": "词表审阅",
  translate: "翻译断句",
  harness: "AI Harness",
  mfa: "MFA 对轴",
  scene_detection: "场景检测",
  proofread: "独立校对",
  export: "导出字幕",
  burn: "字幕硬压",
  existing_ass: "已有字幕",
};

const HARNESS_PROVIDER_NAMES: Record<string, string> = {
  antigravity: "Antigravity",
  codex: "Codex",
  deepseek: "DeepSeek",
};

function formatStageLabel(key: string): string {
  if (STAGE_LABELS[key]) return STAGE_LABELS[key];
  const m = /^harness\(([^)]+)\)$/i.exec(key);
  if (m) {
    const prov = m[1].toLowerCase();
    return `AI Harness (${HARNESS_PROVIDER_NAMES[prov] || m[1]})`;
  }
  return key;
}

function buildPipelineParams(
  rawInput: string,
  overrides: DeckOverridesState
): Record<string, unknown> {
  const params: Record<string, unknown> = {};
  const trimmed = rawInput.trim();
  if (trimmed) {
    if (/^https?:\/\//i.test(trimmed)) params.url = trimmed;
    else params.video = trimmed;
  }
  if (overrides.jsonPath.trim()) params.json = overrides.jsonPath.trim();
  if (overrides.assPath.trim()) params.existing_ass = overrides.assPath.trim();
  if (overrides.srcLang.trim()) params.source_lang = overrides.srcLang.trim();
  if (overrides.tgtLang.trim()) params.target_lang = overrides.tgtLang.trim();
  return params;
}

export function DeckPage() {
  const api = useWorkbenchStore((s) => s.api);
  const settings = useWorkbenchStore((s) => s.settings);
  const health = useWorkbenchStore((s) => s.health);
  const refreshJobs = useWorkbenchStore((s) => s.refreshJobs);
  const selectJob = useWorkbenchStore((s) => s.selectJob);
  const pendingDrop = useWorkbenchStore((s) => s.pendingDrop);
  const consumePendingDrop = useWorkbenchStore((s) => s.consumePendingDrop);

  const [mode, setMode] = React.useState<"single" | "batch">("single");
  const [singleInput, setSingleInput] = React.useState("");
  const [batchUrls, setBatchUrls] = React.useState("");
  const [batchReport, setBatchReport] = React.useState("");
  const [overrides, setOverrides] = React.useState<DeckOverridesState>({ ...EMPTY_OVERRIDES });
  const [advExpanded, setAdvExpanded] = React.useState(false);
  const [logExpanded, setLogExpanded] = React.useState(false);
  const [submitting, setSubmitting] = React.useState(false);

  const [stagePills, setStagePills] = React.useState<{ key: string; label: string; primary?: boolean }[]>([]);
  const [stageError, setStageError] = React.useState("");

  // Consume drag-drop payloads from GlobalDropVeil
  React.useEffect(() => {
    if (!pendingDrop) return;
    if (pendingDrop.kind === "batch") {
      setMode("batch");
      setBatchUrls((prev) => (prev.trim() ? `${prev.trim()}\n${pendingDrop.value}` : pendingDrop.value));
    } else if (pendingDrop.kind === "json") {
      setMode("single");
      setOverrides((o) => ({ ...o, jsonPath: pendingDrop.value }));
      setAdvExpanded(true);
    } else if (pendingDrop.kind === "ass") {
      setMode("single");
      setOverrides((o) => ({ ...o, assPath: pendingDrop.value }));
      setAdvExpanded(true);
    } else {
      setMode("single");
      setSingleInput(pendingDrop.value);
    }
    consumePendingDrop();
  }, [pendingDrop, consumePendingDrop]);

  // Debounced pipeline stage plan preview
  React.useEffect(() => {
    if (!api) return;
    const timer = setTimeout(async () => {
      try {
        const command = mode === "batch" ? "batch" : "pipeline";
        const params: Record<string, unknown> =
          mode === "batch"
            ? { urls: batchUrls.split(/\r?\n/).map((s) => s.trim()).filter(Boolean) }
            : buildPipelineParams(singleInput, overrides);
        const res = await api.previewStages(command, params, buildOverridesEnv(overrides));
        const pills = (res.stages || []).map((key) => ({
          key,
          label: formatStageLabel(key),
          primary: key === "harness" || key.startsWith("harness(") || key === "translate" || key === "mfa",
        }));
        setStagePills(pills);
        setStageError((res.errors || []).join("；"));
      } catch {
        // ignore transient preview failures
      }
    }, 180);
    return () => clearTimeout(timer);
  }, [api, mode, singleInput, batchUrls, overrides]);

  const pickMedia = async () => {
    const files = await getPlatform().pickFiles({
      title: "选择本地视频、听录 JSON 或双语 ASS",
      defaultPath: settings?.workspace_dir,
      multi: true,
      filters: [
        { name: "音视频与字幕", extensions: ["mp4", "mkv", "webm", "mov", "avi", "flv", "m4v", "json", "ass"] },
        { name: "所有文件", extensions: ["*"] },
      ],
    });
    if (files.length > 0) {
      useWorkbenchStore.getState().handleDroppedPaths(files);
    }
  };

  const handleSubmit = async () => {
    if (!api || submitting) return;
    const isBatch = mode === "batch";
    const urls = batchUrls.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    if (!isBatch && !singleInput.trim() && !overrides.jsonPath.trim() && !overrides.assPath.trim()) {
      toast.warning("请先粘贴视频链接或拖入本地视频 / JSON / ASS");
      return;
    }
    if (isBatch && urls.length === 0) {
      toast.warning("请在批量输入框中每行填写一个视频链接或本地路径");
      return;
    }

    setSubmitting(true);
    try {
      const command = isBatch ? "batch" : "pipeline";
      const params: Record<string, unknown> = isBatch
        ? {
            urls,
            ...(batchReport.trim() ? { report: batchReport.trim() } : {}),
            ...(overrides.srcLang.trim() ? { source_lang: overrides.srcLang.trim() } : {}),
            ...(overrides.tgtLang.trim() ? { target_lang: overrides.tgtLang.trim() } : {}),
          }
        : buildPipelineParams(singleInput, overrides);
      const res = await api.submitJob(command, params, buildOverridesEnv(overrides));
      if (isBatch) setBatchUrls("");
      else setSingleInput("");
      setLogExpanded(true);
      await refreshJobs();
      if (res.job?.id) void selectJob(res.job.id);
      toast.success(isBatch ? `已将 ${urls.length} 个任务加入队列` : "制作任务已加入队列");
    } catch (err) {
      toast.error(`提交失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setSubmitting(false);
    }
  };

  const apiProvider =
    health?.active_models?.translate?.provider || health?.flags?.translate_provider || "deepseek";
  const engineLine = [
    (health?.flags?.asr_engine || "parakeet").toUpperCase(),
    health?.harness?.backend === "api"
      ? `API (${apiProvider})`
      : `HARNESS (${health?.harness?.provider || "antigravity"})`,
    health?.flags?.mfa_enabled ? "MFA 对轴" : "原生词级时间戳",
    health?.flags?.skip_burn ? "仅出字幕" : "硬压成片",
  ].join(" · ");

  return (
    <div className="h-full overflow-y-auto px-6 py-5">
      <div className="mx-auto flex max-w-[1040px] flex-col gap-4">
        {/* Hero Creation Card (Raycast-inspired Focused Composer) */}
        <Card className="p-5 flex flex-col gap-4 focus-within:ring-1 focus-within:ring-accent/25 transition-shadow">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-[19px] font-semibold tracking-tight text-ink">开始制作</h1>
              <p className="mt-0.5 text-[12px] text-ink-muted">{engineLine}</p>
            </div>
            <SegmentedControl
              id="deck-mode"
              size="sm"
              value={mode}
              onChange={(k) => setMode(k as "single" | "batch")}
              items={[
                { key: "single", label: "单个视频" },
                { key: "batch", label: "批量链接" },
              ]}
            />
          </div>

          {mode === "single" ? (
            <div className="flex items-center gap-2">
              <Input
                value={singleInput}
                onChange={(e) => setSingleInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") void handleSubmit();
                }}
                placeholder="粘贴 YouTube / B 站视频链接，或拖入本地视频 / JSON / ASS..."
                clearable
                onClear={() => setSingleInput("")}
                className="flex-1 [&_input]:h-10.5 [&_input]:text-[13.5px]"
              />
              <Button variant="outline" size="lg" onClick={() => void pickMedia()} title="选择本地视频、JSON 或 ASS">
                <FolderOpen className="size-4" />
              </Button>
              <Button variant="primary" size="lg" disabled={submitting} onClick={() => void handleSubmit()}>
                <Play className="size-4 fill-current" />
                开始制作
              </Button>
            </div>
          ) : (
            <div className="flex flex-col gap-2.5">
              <textarea
                value={batchUrls}
                onChange={(e) => setBatchUrls(e.target.value)}
                rows={4}
                placeholder="每行粘贴一个视频链接，或直接拖入多个本地视频..."
                className="w-full rounded-xl border border-line-strong bg-canvas/70 p-3 text-[13px] text-ink placeholder:text-ink-subtle outline-none focus:border-accent focus:bg-surface focus:ring-2 focus:ring-accent/20 resize-y"
              />
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Input
                  value={batchReport}
                  onChange={(e) => setBatchReport(e.target.value)}
                  placeholder="批量报告文件名（可选）"
                  className="max-w-xs"
                />
                <Button variant="primary" size="md" disabled={submitting} onClick={() => void handleSubmit()}>
                  <Play className="size-4 fill-current" />
                  批量加入队列
                </Button>
              </div>
            </div>
          )}

          {/* Live planned stage flow */}
          {stagePills.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5 border-t border-line/70 pt-3">
              <span className="text-[11.5px] font-medium text-ink-subtle mr-1 shrink-0">预计流程</span>
              {stagePills.map((st, idx) => (
                <span key={st.key} className="inline-flex items-center gap-1 whitespace-nowrap">
                  {idx > 0 ? <ChevronRight className="size-3 text-ink-subtle/70 shrink-0" /> : null}
                  <Badge tone={st.primary ? "accent" : "neutral"}>{st.label}</Badge>
                </span>
              ))}
            </div>
          ) : null}

          {stageError ? <Badge tone="danger">{stageError}</Badge> : null}

          {health?.flags?.skip_burn !== false && overrides.skipBurn !== "0" ? (
            <div className="text-[11.5px] text-ink-muted">
              当前默认<strong className="font-medium text-ink">仅生成双语字幕文件</strong>
              ，不会耗时压制视频；可在「字幕审校」检查译文与样式满意后再一键硬压。
            </div>
          ) : null}
        </Card>

        <DeckOverridesCard
          expanded={advExpanded}
          onToggle={() => setAdvExpanded((v) => !v)}
          value={overrides}
          onChange={setOverrides}
        />

        <TaskQueueCard />

        <TelemetryPanel />

        <LiveLogDrawer expanded={logExpanded} onToggle={() => setLogExpanded((v) => !v)} />
      </div>
    </div>
  );
}
