import * as React from "react";
import {
  AlertCircle,
  CheckCircle2,
  Download,
  FileCode2,
  FileSpreadsheet,
  FileText,
  FolderOpen,
  Info,
  Loader2,
  Subtitles,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { getPlatform } from "@/lib/platform";
import type { ExportSubtitleResponse, SubtitleDocument } from "@/lib/types";
import { basename } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export type SubtitleExportFormatId =
  | "vtt"
  | "srt_bilingual"
  | "srt_target"
  | "fcpxml"
  | "csv"
  | "txt_bilingual"
  | "markdown";

export interface ExportFormatSpec {
  id: SubtitleExportFormatId;
  title: string;
  ext: string;
  badge: string;
  scene: string;
  preview: string;
  icon: "vtt" | "srt" | "txt" | "md" | "fcpxml" | "csv";
}

export const EXPORT_FORMAT_SPECS: readonly ExportFormatSpec[] = [
  {
    id: "vtt",
    title: "WebVTT 双语字幕",
    ext: ".export.bilingual.vtt",
    badge: "网页 / YouTube",
    scene: "适用于 YouTube 外挂字幕、网页 HTML5 播放器与在线课程平台，保留中英双语与毫秒级时间码。",
    preview: "00:00:01.250 --> 00:00:03.500\n你好，世界。\nHello world.",
    icon: "vtt",
  },
  {
    id: "srt_bilingual",
    title: "SRT 双语字幕",
    ext: ".export.bilingual.srt",
    badge: "剪辑 / B 站 CC",
    scene: "适用于剪映、Premiere Pro、DaVinci Resolve 或 B 站 CC 字幕上传，单轨双语（中文在上、英文在下）。",
    preview: "1\n00:00:01,250 --> 00:00:03,500\n你好，世界。\nHello world.",
    icon: "srt",
  },
  {
    id: "srt_target",
    title: "SRT 纯中文译文",
    ext: ".export.target.srt",
    badge: "短视频 / 简洁观影",
    scene: "仅保留中文译文，不含英文原句，适合纯中文播放器、配音工具或只需要单语字幕的场景。",
    preview: "1\n00:00:01,250 --> 00:00:03,500\n你好，世界。",
    icon: "srt",
  },
  {
    id: "fcpxml",
    title: "FCPXML 1.9 可编辑标题轨",
    ext: ".export.fcpxml",
    badge: "DaVinci / Final Cut Pro",
    scene: "直接导入 DaVinci Resolve 或 Final Cut Pro 生成可二次调样式与动效的 Basic Title 字幕轨。",
    preview: '<title ref="r2" lane="1" name="Cue 1">\n  <text-style ref="ts1">你好，世界。&#10;Hello world.</text-style>\n</title>',
    icon: "fcpxml",
  },
  {
    id: "csv",
    title: "CSV 双语审校表格",
    ext: ".export.review.csv",
    badge: "Excel / 团队协作审校",
    scene: "包含序号、起止时间码、时长、中文读速 CPS 与双语对照列，方便用 Excel 或在线表格协同校对。",
    preview: '1,00:00:01,250,00:00:03,500,2.250,1.8,"你好，世界。","Hello world."',
    icon: "csv",
  },
  {
    id: "txt_bilingual",
    title: "双语时间码纯文本",
    ext: ".export.transcript.txt",
    badge: "通读 / AI 总结",
    scene: "轻量纯文本格式，带 [MM:SS] 时间码与中英对照，方便通读全文或直接发给大模型写简介、做提炼。",
    preview: "[00:01] 你好，世界。\n        Hello world.",
    icon: "txt",
  },
  {
    id: "markdown",
    title: "Markdown 结构化逐字稿",
    ext: ".export.transcript.md",
    badge: "Obsidian / Notion",
    scene: "整理为标准 Markdown 三列表格（时间码 / 中文 / 英文），适合直接归档到知识库、博客或公众号排版。",
    preview: "| `00:01` | 你好，世界。 | Hello world. |",
    icon: "md",
  },
];

function FormatIcon({ kind }: { kind: ExportFormatSpec["icon"] }) {
  switch (kind) {
    case "vtt":
    case "fcpxml":
      return <FileCode2 className="size-4 text-accent" />;
    case "srt":
      return <Subtitles className="size-4 text-accent" />;
    case "txt":
      return <FileText className="size-4 text-accent" />;
    case "md":
    case "csv":
      return <FileSpreadsheet className="size-4 text-accent" />;
  }
}

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  doc: SubtitleDocument | null;
  dirtyCount: number;
  cueCount: number;
}

export function ExportSubtitleDialog({ open, onOpenChange, doc, dirtyCount, cueCount }: Props) {
  const api = useWorkbenchStore((s) => s.api);
  const [busyId, setBusyId] = React.useState<string>("");
  const [exportedMap, setExportedMap] = React.useState<Record<string, ExportSubtitleResponse>>({});

  React.useEffect(() => {
    if (!open) {
      setBusyId("");
    }
  }, [open]);

  React.useEffect(() => {
    setExportedMap({});
  }, [doc?.path]);

  const docPath = doc?.path || "";
  const projectDir = doc?.project_path || (docPath ? docPath.replace(/[\\/][^\\/]+$/, "") : "");
  const stem = React.useMemo(() => {
    const name = basename(docPath);
    if (name.toLowerCase().endsWith(".beautified.json")) {
      return name.slice(0, -".beautified.json".length);
    }
    return name.replace(/\.json$/i, "") || "subtitles";
  }, [docPath]);

  const runExport = async (spec: ExportFormatSpec) => {
    if (!api || !docPath || busyId) return;
    setBusyId(spec.id);
    try {
      const res = await api.exportSubtitles(docPath, spec.id, true);
      setExportedMap((prev) => ({ ...prev, [spec.id]: res }));
      toast.success(`已导出 ${spec.title}：${res.filename}`, {
        action: {
          label: "定位文件",
          onClick: () => void getPlatform().openInExplorer(res.path),
        },
      });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId("");
    }
  };

  const runExportAll = async () => {
    if (!api || !docPath || busyId) return;
    setBusyId("__all__");
    let okCount = 0;
    let lastPath = "";
    try {
      for (const spec of EXPORT_FORMAT_SPECS) {
        const res = await api.exportSubtitles(docPath, spec.id, true);
        setExportedMap((prev) => ({ ...prev, [spec.id]: res }));
        okCount += 1;
        lastPath = res.path;
      }
      toast.success(`已一次性导出全部 ${okCount} 种格式至当前项目目录`, {
        action: lastPath
          ? {
              label: "打开目录",
              onClick: () => void getPlatform().openInExplorer(lastPath),
            }
          : undefined,
      });
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyId("");
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl max-h-[86vh] flex flex-col overflow-hidden">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Download className="size-4 text-accent" />
            多格式字幕与逐字稿导出
          </DialogTitle>
          <DialogDescription className="pt-0.5 leading-relaxed">
            将当前字幕（共 <span className="font-mono text-ink">{cueCount}</span> 条）按不同平台与分发用途导出到当前项目目录。
          </DialogDescription>
        </DialogHeader>

        {/* Usage Guide Banner */}
        <div className="mt-2 flex flex-col gap-2">
          <div className="flex items-start gap-2 rounded-lg border border-line bg-subtle/50 px-3 py-2 text-[12px] leading-relaxed text-ink-muted">
            <Info className="size-4 text-accent shrink-0 mt-0.5" />
            <div>
              <strong className="font-medium text-ink">不会覆盖你的主力 ASS / Aegisub 精修文件：</strong>
              硬压视频仍使用项目内原有的双语 <code className="font-mono text-ink">.ass</code>；
              下方导出的文件均带 <code className="font-mono text-ink">.export.*</code> 后缀，专门用于平台外挂字幕、剪辑软件导入或图文归档。
            </div>
          </div>

          {dirtyCount > 0 ? (
            <div className="flex items-center gap-2 rounded-lg border border-warn/40 bg-warn-soft/50 px-3 py-2 text-[12px] text-ink">
              <AlertCircle className="size-4 text-warn shrink-0" />
              <span>
                当前表格还有 <strong className="font-semibold">{dirtyCount}</strong> 处未保存修改，导出会读取磁盘上最近一次保存的版本；建议先点击「保存重导」后再导出。
              </span>
            </div>
          ) : null}
        </div>

        {/* Format Cards */}
        <div className="mt-3 flex-1 overflow-y-auto pr-1 flex flex-col gap-2.5">
          {EXPORT_FORMAT_SPECS.map((spec) => {
            const done = exportedMap[spec.id];
            const isBusy = busyId === spec.id || busyId === "__all__";
            return (
              <div
                key={spec.id}
                className="flex flex-col gap-2 rounded-xl border border-line bg-surface p-3 hover:border-line-strong transition-colors"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-start gap-2.5 min-w-0">
                    <div className="mt-0.5 flex size-8 items-center justify-center rounded-lg bg-subtle shrink-0">
                      <FormatIcon kind={spec.icon} />
                    </div>
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[13.5px] font-semibold text-ink">{spec.title}</span>
                        <Badge tone="accent">{spec.badge}</Badge>
                        {done ? (
                          <Badge tone="ok" dot>
                            已导出
                          </Badge>
                        ) : null}
                      </div>
                      <p className="mt-0.5 text-[12px] leading-relaxed text-ink-muted">{spec.scene}</p>
                      <div className="mt-1 font-mono text-[11px] text-ink-subtle truncate" title={`${stem}${spec.ext}`}>
                        输出文件：{stem}
                        {spec.ext}
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0">
                    {done ? (
                      <Button
                        variant="ghost"
                        size="xs"
                        title="在资源管理器中定位该文件"
                        onClick={() => void getPlatform().openInExplorer(done.path)}
                      >
                        <FolderOpen className="size-3.5" />
                        定位
                      </Button>
                    ) : null}
                    <Button
                      variant={done ? "outline" : "tonal"}
                      size="xs"
                      disabled={!docPath || Boolean(busyId)}
                      onClick={() => void runExport(spec)}
                    >
                      {isBusy ? (
                        <Loader2 className="size-3.5 animate-spin" />
                      ) : done ? (
                        <CheckCircle2 className="size-3.5 text-ok" />
                      ) : (
                        <Download className="size-3.5" />
                      )}
                      {done ? "重新导出" : "导出"}
                    </Button>
                  </div>
                </div>

                <pre className="rounded-lg bg-canvas/75 border border-line/70 px-2.5 py-1.5 font-mono text-[11px] leading-snug text-ink-muted overflow-x-auto whitespace-pre-wrap">
                  {spec.preview}
                </pre>
              </div>
            );
          })}
        </div>

        {/* Footer Actions */}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3 shrink-0">
          <Button
            variant="outline"
            size="sm"
            disabled={!projectDir}
            onClick={() => void getPlatform().openInExplorer(projectDir)}
          >
            <FolderOpen className="size-3.5" />
            打开项目目录
          </Button>
          <div className="flex items-center gap-2">
            <Button variant="ghost" size="sm" onClick={() => onOpenChange(false)}>
              关闭
            </Button>
            <Button
              variant="primary"
              size="sm"
              disabled={!docPath || Boolean(busyId)}
              onClick={() => void runExportAll()}
            >
              {busyId === "__all__" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : (
                <Download className="size-3.5" />
              )}
              一键导出全部 {EXPORT_FORMAT_SPECS.length} 种格式
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
