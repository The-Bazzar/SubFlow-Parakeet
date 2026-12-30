import * as React from "react";
import {
  AudioLines,
  Download,
  FileCheck2,
  Film,
  FolderOpen,
  Languages,
  Mic,
  Play,
  Stethoscope,
  Wrench,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { getPlatform } from "@/lib/platform";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

interface ModuleField {
  key: string;
  label: string;
  placeholder: string;
  required?: boolean;
  pickKind?: "file" | "dir";
  filters?: { name: string; extensions: string[] }[];
}

interface ModuleSpec {
  id: string;
  title: string;
  subtitle: string;
  category: string;
  icon: typeof Download;
  fields: ModuleField[];
  fixedParams?: Record<string, unknown>;
}

const VIDEO_FILTER = [{ name: "视频与音频", extensions: ["mp4", "mkv", "webm", "mov", "avi", "flv", "m4v", "wav", "mp3", "m4a"] }];
const JSON_FILTER = [{ name: "字幕 JSON", extensions: ["json"] }];
const ASS_FILTER = [{ name: "ASS 字幕", extensions: ["ass"] }];

const MODULES: ModuleSpec[] = [
  {
    id: "download",
    title: "视频下载 (yt-dlp)",
    subtitle: "仅下载源视频、简介与元数据（含自动代理与 cookies 支持）",
    category: "下载与预处理",
    icon: Download,
    fields: [{ key: "url", label: "视频链接", placeholder: "https://www.youtube.com/watch?v=...", required: true }],
  },
  {
    id: "prepare-video",
    title: "稳轴转码 (CFR)",
    subtitle: "将 VFR 可变帧率源转为恒定帧率成片素材，杜绝压制音画漂移",
    category: "下载与预处理",
    icon: Film,
    fields: [
      {
        key: "original_video",
        label: "原始视频路径",
        placeholder: "选择或粘贴本地视频路径",
        required: true,
        pickKind: "file",
        filters: VIDEO_FILTER,
      },
    ],
  },
  {
    id: "whisper",
    title: "独立语音识别 (ASR)",
    subtitle: "运行 Parakeet TDT / Qwen3-ASR / WhisperX 生成词级时间戳 JSON",
    category: "语音与翻译",
    icon: Mic,
    fields: [
      {
        key: "video",
        label: "视频或音频路径",
        placeholder: "选择 .mp4 / .wav 路径",
        required: true,
        pickKind: "file",
        filters: VIDEO_FILTER,
      },
      { key: "lang", label: "源语言（可选）", placeholder: "留空自动检测，如 en / ja" },
    ],
  },
  {
    id: "translate",
    title: "术语考据 + 双语翻译",
    subtitle: "从听录 JSON 构建 glossary.md、执行双语断句翻译并导出 ASS/SRT",
    category: "语音与翻译",
    icon: Languages,
    fields: [
      {
        key: "json",
        label: "听录 JSON 路径",
        placeholder: "选择 .json 或 .beautified.json",
        required: true,
        pickKind: "file",
        filters: JSON_FILTER,
      },
    ],
  },
  {
    id: "proofread",
    title: "独立双语校对",
    subtitle: "冻结原文与时间轴，仅精修目标译文并原子重导字幕",
    category: "语音与翻译",
    icon: FileCheck2,
    fields: [
      {
        key: "json",
        label: "已完成翻译 JSON",
        placeholder: "选择 .beautified.json",
        required: true,
        pickKind: "file",
        filters: JSON_FILTER,
      },
    ],
  },
  {
    id: "merge-ass",
    title: "双语 ASS 字幕合并",
    subtitle: "将独立的中文字幕与英文字幕 ASS 合并为双语排版文件",
    category: "语音与翻译",
    icon: AudioLines,
    fields: [
      { key: "zh_ass", label: "中文字幕 ASS", placeholder: "选择 .zh.ass", required: true, pickKind: "file", filters: ASS_FILTER },
      { key: "en_ass", label: "英文字幕 ASS", placeholder: "选择 .en.ass", required: true, pickKind: "file", filters: ASS_FILTER },
    ],
  },
  {
    id: "burn",
    title: "字幕硬压 (NVENC / x264)",
    subtitle: "将双语 ASS 字幕与视频硬压合成为高画质成片",
    category: "语音与翻译",
    icon: Film,
    fields: [
      { key: "video", label: "源视频路径", placeholder: "选择本地视频", required: true, pickKind: "file", filters: VIDEO_FILTER },
      { key: "subtitle", label: "ASS 字幕路径", placeholder: "选择 .ass 字幕文件", required: true, pickKind: "file", filters: ASS_FILTER },
    ],
  },
  {
    id: "setup-asr",
    title: "安装 / 修复 Parakeet ASR",
    subtitle: "自动检测本机 GPU / CPU 并安装 ONNX 推理环境与 Parakeet TDT 权重",
    category: "环境维护",
    icon: Wrench,
    fields: [],
    fixedParams: { provider: "parakeet", device: "auto" },
  },
  {
    id: "setup-mfa",
    title: "安装 / 修复 MFA 声学对轴",
    subtitle: "部署 Montreal Forced Aligner 英文词级强制对齐模型",
    category: "环境维护",
    icon: Wrench,
    fields: [],
  },
  {
    id: "init",
    title: "初始化配置模板 (init)",
    subtitle: "在配置目录补齐 .env、providers.json 与 template.ass 初始模板",
    category: "环境维护",
    icon: Stethoscope,
    fields: [],
  },
];

const CATEGORIES = ["下载与预处理", "语音与翻译", "环境维护"];

export function ModulesPage() {
  const api = useWorkbenchStore((s) => s.api);
  const wsDir = useWorkbenchStore((s) => s.settings?.workspace_dir);
  const refreshJobs = useWorkbenchStore((s) => s.refreshJobs);
  const selectJob = useWorkbenchStore((s) => s.selectJob);
  const setTab = useWorkbenchStore((s) => s.setTab);

  const [values, setValues] = React.useState<Record<string, Record<string, string>>>({});
  const [activeCategory, setActiveCategory] = React.useState<string>("all");
  const [busyId, setBusyId] = React.useState<string>("");

  const setField = (modId: string, key: string, val: string) => {
    setValues((prev) => ({ ...prev, [modId]: { ...(prev[modId] || {}), [key]: val } }));
  };

  const runModule = async (mod: ModuleSpec) => {
    if (!api) return;
    const raw = values[mod.id] || {};
    const missing = mod.fields.filter((f) => f.required && !(raw[f.key] || "").trim());
    if (missing.length > 0) {
      toast.warning(`请先填写「${missing[0].label}」`);
      return;
    }

    const params: Record<string, unknown> = { ...(mod.fixedParams || {}) };
    for (const f of mod.fields) {
      const v = (raw[f.key] || "").trim();
      if (v) params[f.key] = v;
    }
    setBusyId(mod.id);
    try {
      const res = await api.submitJob(mod.id, params, {});
      await refreshJobs();
      if (res.job?.id) void selectJob(res.job.id);
      toast.success(`已提交工具任务「${mod.title}」`);
      setTab("deck");
    } catch (err) {
      toast.error(`提交失败：${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusyId("");
    }
  };

  const visibleCategories = activeCategory === "all" ? CATEGORIES : CATEGORIES.filter((c) => c === activeCategory);

  return (
    <div className="@container h-full overflow-y-auto px-6 py-5">
      <div className="mx-auto flex max-w-[1040px] flex-col gap-6 pb-4">
        {/* Unified Studio Header + Category Filter Strip */}
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="text-[18px] font-semibold tracking-[-0.02em] text-ink">工具箱</h1>
            <p className="mt-0.5 text-[12px] text-ink-muted">按需单独执行流水线子环节或环境维护工具</p>
          </div>
          <SegmentedControl
            id="modules-category"
            size="sm"
            value={activeCategory}
            onChange={setActiveCategory}
            items={[
              { key: "all", label: "全部" },
              { key: "下载与预处理", label: "下载预处理" },
              { key: "语音与翻译", label: "语音翻译" },
              { key: "环境维护", label: "环境维护" },
            ]}
          />
        </div>

        <div key={activeCategory} className="sf-tab-enter flex flex-col gap-6">
        {visibleCategories.map((cat) => {
          const items = MODULES.filter((m) => m.category === cat);
          const isUtilityRow = items.every((m) => m.fields.length === 0);

          return (
            <section key={cat} className="flex flex-col gap-2.5">
              <h2 className="px-1 text-[12.5px] font-semibold tracking-[0.01em] text-ink-muted">{cat}</h2>
              <div
                className={
                  isUtilityRow
                    ? "grid grid-cols-1 @[660px]:grid-cols-3 gap-3"
                    : "grid grid-cols-1 @[680px]:grid-cols-2 gap-3.5"
                }
              >
                {items.map((mod) => {
                  const Icon = mod.icon;
                  const modVals = values[mod.id] || {};
                  return (
                    <Card key={mod.id} interactive className="p-4 flex flex-col justify-between gap-3">
                      <div className="flex items-start gap-3">
                        <div className="flex size-9 shrink-0 items-center justify-center rounded-xl border border-accent/20 bg-accent-soft text-accent shadow-[inset_0_1px_0_var(--glass-rim-soft)]">
                          <Icon className="size-4" />
                        </div>
                        <div className="min-w-0 flex-1">
                          <div className="text-[13.5px] font-semibold text-ink">{mod.title}</div>
                          <div className="mt-0.5 text-[12px] text-ink-muted leading-relaxed">{mod.subtitle}</div>
                        </div>
                      </div>

                      {mod.fields.length > 0 ? (
                        <div className="flex flex-col gap-2">
                          {mod.fields.map((f) => (
                            <div key={f.key} className="flex flex-col gap-1">
                              <label className="text-[11.5px] font-medium text-ink-muted">
                                {f.label}
                                {f.required ? <span className="ml-0.5 text-danger">*</span> : null}
                              </label>
                              <div className="flex gap-1.5">
                                <Input
                                  value={modVals[f.key] || ""}
                                  onChange={(e) => setField(mod.id, f.key, e.target.value)}
                                  onKeyDown={(e) => {
                                    if (e.key === "Enter") void runModule(mod);
                                  }}
                                  placeholder={f.placeholder}
                                  mono={Boolean(f.pickKind)}
                                  clearable
                                  onClear={() => setField(mod.id, f.key, "")}
                                />
                                {f.pickKind ? (
                                  <Button
                                    variant="outline"
                                    size="icon"
                                    title={`浏览选择${f.label}`}
                                    onClick={async () => {
                                      const files = await getPlatform().pickFiles({
                                        title: f.label,
                                        defaultPath: wsDir,
                                        filters: f.filters,
                                      });
                                      if (files[0]) setField(mod.id, f.key, files[0]);
                                    }}
                                  >
                                    <FolderOpen className="size-3.5" />
                                  </Button>
                                ) : null}
                              </div>
                            </div>
                          ))}
                        </div>
                      ) : null}

                      <div className="flex items-center justify-between gap-2 border-t border-line/65 pt-2.5">
                        <span className="font-mono text-[11px] text-ink-subtle">{mod.id}</span>
                        <Button
                          variant={mod.fields.length === 0 ? "tonal" : "primary"}
                          size="xs"
                          disabled={busyId === mod.id}
                          onClick={() => void runModule(mod)}
                        >
                          <Play className="size-3 fill-current" />
                          立即执行
                        </Button>
                      </div>
                    </Card>
                  );
                })}
              </div>
            </section>
          );
        })}
        </div>
      </div>
    </div>
  );
}
