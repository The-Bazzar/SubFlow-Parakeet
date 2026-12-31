import * as React from "react";
import { ChevronDown, ChevronRight, FolderOpen, Play, SlidersHorizontal, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { getPlatform } from "@/lib/platform";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";
import {
  buildOverridesEnv,
  countActiveOverrides,
  DeckOverridesCard,
  EMPTY_OVERRIDES,
  type DeckOverridesState,
} from "./deck/DeckOverridesCard";
import { TaskQueueCard } from "./deck/TaskQueueCard";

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
    else if (trimmed.toLowerCase().endsWith(".json")) params.json = trimmed;
    else if (trimmed.toLowerCase().endsWith(".ass")) params.existing_ass = trimmed;
    else params.video = trimmed;
  }
  if (!params.json && overrides.jsonPath.trim()) params.json = overrides.jsonPath.trim();
  if (!params.existing_ass && overrides.assPath.trim()) params.existing_ass = overrides.assPath.trim();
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
  const [inspectorOpen, setInspectorOpen] = React.useState(false);
  const [inspectorTab, setInspectorTab] = React.useState<"logs" | "telemetry">("logs");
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

  const overrideCount = countActiveOverrides(overrides);
  const hasDraftInput = Boolean(
    singleInput.trim() || batchUrls.trim() || overrideCount > 0 || advExpanded || stageError
  );

  // Debounced pipeline stage plan preview (only query backend when user is actively drafting/configuring)
  React.useEffect(() => {
    if (!api) return;
    const shouldPreview = Boolean(singleInput.trim() || batchUrls.trim() || overrideCount > 0 || advExpanded);
    if (!shouldPreview) {
      setStagePills([]);
      setStageError("");
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const batchItems = batchUrls.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
        const batchRemoteUrls = batchItems.filter((line) => /^https?:\/\//i.test(line));
        const batchLocalFirst = batchItems.find((line) => !/^https?:\/\//i.test(line)) || "";
        const useBatchPreview = mode === "batch" && batchRemoteUrls.length > 0;
        const command = useBatchPreview ? "batch" : "pipeline";
        const params: Record<string, unknown> = useBatchPreview
          ? { urls: batchRemoteUrls }
          : buildPipelineParams(mode === "batch" ? batchLocalFirst : singleInput, overrides);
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
    }, 200);
    return () => clearTimeout(timer);
  }, [api, mode, singleInput, batchUrls, overrides, overrideCount, advExpanded]);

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
      const envOverrides = buildOverridesEnv(overrides);
      let lastJobId = "";
      let submittedCount = 0;

      if (isBatch) {
        const remoteUrls = urls.filter((line) => /^https?:\/\//i.test(line));
        const localPaths = urls.filter((line) => !/^https?:\/\//i.test(line));

        // Remote URLs use native `batch` wave scheduler; local video/JSON/ASS files queue cleanly as individual `pipeline` jobs.
        if (remoteUrls.length > 0) {
          const res = await api.submitJob(
            "batch",
            {
              urls: remoteUrls,
              ...(batchReport.trim() ? { report: batchReport.trim() } : {}),
              ...(overrides.srcLang.trim() ? { source_lang: overrides.srcLang.trim() } : {}),
              ...(overrides.tgtLang.trim() ? { target_lang: overrides.tgtLang.trim() } : {}),
            },
            envOverrides
          );
          if (res.job?.id) lastJobId = res.job.id;
          submittedCount += remoteUrls.length;
        }
        for (const localPath of localPaths) {
          const res = await api.submitJob("pipeline", buildPipelineParams(localPath, overrides), envOverrides);
          if (res.job?.id) lastJobId = res.job.id;
          submittedCount += 1;
        }
        setBatchUrls("");
      } else {
        const res = await api.submitJob("pipeline", buildPipelineParams(singleInput, overrides), envOverrides);
        if (res.job?.id) lastJobId = res.job.id;
        submittedCount = 1;
        setSingleInput("");
      }

      await refreshJobs();
      if (lastJobId) void selectJob(lastJobId);
      toast.success(isBatch ? `已将 ${submittedCount} 个任务加入队列` : "制作任务已加入队列");
    } catch (err) {
      toast.error(`提交失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setSubmitting(false);
    }
  };

  const apiProvider =
    health?.active_models?.translate?.provider || health?.flags?.translate_provider || "deepseek";
  const navigateSettingsSection = useWorkbenchStore((s) => s.navigateSettingsSection);
  const engineSummaryItems = [
    (health?.flags?.asr_engine || "parakeet").toUpperCase(),
    health?.harness?.backend === "api"
      ? `API · ${apiProvider}`
      : `Harness · ${HARNESS_PROVIDER_NAMES[(health?.harness?.provider || "antigravity").toLowerCase()] || health?.harness?.provider || "Antigravity"}`,
    health?.flags?.mfa_mode === "auto"
      ? "MFA 自动"
      : health?.flags?.mfa_enabled
        ? "MFA 对轴"
        : "原生词级轴",
    health?.flags?.skip_burn ? "仅出字幕" : "硬压成片",
  ];

  return (
    <div className="@container relative flex h-full min-h-0 flex-col overflow-hidden">
      <div className="mx-auto flex h-full min-h-0 w-full max-w-[1060px] flex-col gap-4 px-6 py-5 overflow-hidden">
        {/* Zone 1: Single Sculpted Spotlight Creation Capsule (persistent mode switch + smooth accordion expansion) */}
        <div className="shrink-0 flex flex-col gap-2">
          <Card className="overflow-hidden rounded-2xl focus-within:border-accent/45 focus-within:ring-2 focus-within:ring-accent/20 transition-[border-color,box-shadow]">
            <div className="p-2.5 flex flex-col">
              {/* Persistent Top Bar: SegmentedControl NEVER unmounts so pill glides smoothly between 单个 / 批量 */}
              <div className="flex items-center gap-2">
                <SegmentedControl
                  id="deck-mode"
                  size="sm"
                  value={mode}
                  onChange={(k) => setMode(k as "single" | "batch")}
                  items={[
                    { key: "single", label: "单个" },
                    { key: "batch", label: "批量" },
                  ]}
                />

                {mode === "single" ? (
                  <div key="deck-single-bar" className="sf-tab-enter flex min-w-0 flex-1 items-center">
                    <Input
                      value={singleInput}
                      onChange={(e) => setSingleInput(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") void handleSubmit();
                      }}
                      placeholder="粘贴 YouTube / B 站视频链接，或直接拖入本地视频 / JSON / ASS..."
                      clearable
                      onClear={() => setSingleInput("")}
                      className="flex-1 [&_input]:h-10.5 [&_input]:rounded-xl [&_input]:border-transparent [&_input]:bg-transparent [&_input]:shadow-none [&_input]:text-[13.5px] [&_input]:hover:border-transparent [&_input]:focus:border-transparent [&_input]:focus:bg-transparent [&_input]:focus:ring-0"
                    />
                  </div>
                ) : (
                  <div
                    key="deck-batch-bar"
                    className="sf-tab-enter flex h-10.5 min-w-0 flex-1 items-center px-2.5 text-[12.5px] text-ink-muted select-none"
                  >
                    <span className="truncate">批量队列模式 · 每行填写一个视频链接或本地路径</span>
                  </div>
                )}

                <button
                  type="button"
                  onClick={() => setAdvExpanded((v) => !v)}
                  title="展开或收起本次运行参数覆盖"
                  className={cn(
                    "inline-flex h-9 shrink-0 items-center gap-1.5 rounded-xl border px-2.5 text-[12px] font-medium transition-colors cursor-pointer select-none",
                    advExpanded || overrideCount > 0
                      ? "border-accent/35 bg-accent-soft text-accent-ink"
                      : "border-transparent text-ink-muted hover:bg-subtle hover:text-ink"
                  )}
                >
                  <SlidersHorizontal className="size-3.5" />
                  <span className="hidden md:inline">参数</span>
                  {overrideCount > 0 ? (
                    <span className="rounded-full bg-accent px-1.5 py-0 font-mono text-[10px] font-semibold text-accent-fg leading-4">
                      {overrideCount}
                    </span>
                  ) : null}
                  <ChevronDown
                    className={cn("size-3 transition-transform duration-200", advExpanded ? "rotate-180" : "")}
                  />
                </button>

                <Button
                  variant="outline"
                  size="icon"
                  className="size-9.5 rounded-xl shrink-0"
                  onClick={() => void pickMedia()}
                  title="浏览选择本地视频、听录 JSON 或双语 ASS"
                  aria-label="浏览本地文件"
                >
                  <FolderOpen className="size-4" />
                </Button>

                <Button
                  variant="primary"
                  size="md"
                  className="h-9.5 rounded-xl px-4 shrink-0"
                  disabled={submitting}
                  onClick={() => void handleSubmit()}
                >
                  <Play className="size-3.5 fill-current" />
                  {mode === "batch" ? "批量入队" : "开始制作"}
                </Button>
              </div>

              {/* Smooth GPU Accordion for Batch Multi-Line Drawer */}
              <div className="sf-accordion" data-open={mode === "batch" ? "true" : "false"} data-batch-drawer="true">
                <div>
                  <div className="flex flex-col gap-2.5 border-t border-line/65 mt-2 pt-2.5 px-1">
                    <textarea
                      value={batchUrls}
                      onChange={(e) => setBatchUrls(e.target.value)}
                      rows={3}
                      placeholder="每行粘贴一个视频链接，或直接拖入多个本地视频..."
                      className="w-full rounded-xl border border-line-strong bg-canvas/75 p-2.5 text-[13px] text-ink placeholder:text-ink-subtle outline-none transition-[border-color,background-color,box-shadow] focus:border-accent focus:bg-surface-solid focus:ring-2 focus:ring-accent/22 resize-y"
                    />
                    <div className="flex flex-wrap items-center justify-between gap-2 pb-0.5">
                      <Input
                        value={batchReport}
                        onChange={(e) => setBatchReport(e.target.value)}
                        placeholder="批量报告文件名（可选）"
                        className="max-w-xs"
                      />
                      <span className="text-[11.5px] text-ink-subtle font-mono tabular-nums">
                        {batchUrls.split(/\r?\n/).map((s) => s.trim()).filter(Boolean).length} 个待入队链接
                      </span>
                    </div>
                  </div>
                </div>
              </div>

              {/* Progressive Disclosure: Planned Stages appear cleanly ONLY when drafting or configuring */}
              <div className="sf-accordion" data-open={hasDraftInput ? "true" : "false"}>
                <div>
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line/65 mt-2 px-2 pt-2 pb-0.5">
                    {stagePills.length > 0 ? (
                      <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1 min-w-0 text-[11.5px]">
                        <span className="inline-flex items-center gap-1 font-medium text-ink-subtle mr-1 shrink-0">
                          <Sparkles className="size-3 text-accent" />
                          预计流程
                        </span>
                        {stagePills.map((st, idx) => (
                          <span key={st.key} className="inline-flex items-center gap-1.5 whitespace-nowrap">
                            {idx > 0 ? <ChevronRight className="size-3 text-ink-subtle/45 shrink-0" /> : null}
                            <span
                              className={cn(
                                "inline-flex items-center gap-1",
                                st.primary ? "font-medium text-accent-ink" : "text-ink-muted"
                              )}
                            >
                              <span
                                className={cn(
                                  "size-1.5 rounded-full shrink-0",
                                  st.primary ? "bg-accent" : "bg-ink-subtle/40"
                                )}
                              />
                              <span>{st.label}</span>
                            </span>
                          </span>
                        ))}
                      </div>
                    ) : null}
                    {stageError ? <Badge tone="danger">{stageError}</Badge> : null}
                  </div>
                </div>
              </div>
            </div>

            <DeckOverridesCard
              embedded
              expanded={advExpanded}
              onToggle={() => setAdvExpanded((v) => !v)}
              value={overrides}
              onChange={setOverrides}
            />
          </Card>

          {/* Quiet Whisper Engine Metadata Line (zero borders, zero competing boxes) */}
          <div className="flex items-center justify-between px-1.5 text-[11.5px] text-ink-subtle">
            <button
              type="button"
              onClick={() => navigateSettingsSection("env")}
              title="点击前往设置调整默认语音识别、翻译与压制策略"
              className="inline-flex flex-wrap items-center gap-1.5 hover:text-ink transition-colors cursor-pointer"
            >
              {engineSummaryItems.map((item, idx) => (
                <span key={item} className="inline-flex items-center gap-1.5">
                  {idx > 0 ? <span className="opacity-45">·</span> : null}
                  <span className={idx === 1 ? "font-medium text-accent-ink/90" : ""}>{item}</span>
                </span>
              ))}
            </button>
            <span className="hidden sm:inline opacity-80">支持直接拖拽视频、JSON 或 ASS 至窗口任意位置</span>
          </div>
        </div>

        {/* Zone 2: Clean Always-Visible Task List Card (inline stage expansion + on-demand Slide-Over Glass Console) */}
        <TaskQueueCard
          inspectorOpen={inspectorOpen}
          onInspectorOpenChange={setInspectorOpen}
          inspectorTab={inspectorTab}
          onInspectorTabChange={setInspectorTab}
        />
      </div>
    </div>
  );
}
