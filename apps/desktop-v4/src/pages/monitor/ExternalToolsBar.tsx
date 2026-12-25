import * as React from "react";
import {
  AlertTriangle,
  ExternalLink,
  FileCheck2,
  Film,
  FolderOpen,
  Play,
  RefreshCw,
  Settings2,
  Sparkles,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { getPlatform } from "@/lib/platform";
import type { ProjectSummary, SubtitleDocument } from "@/lib/types";
import { basename } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

interface Props {
  project: ProjectSummary | null;
  doc: SubtitleDocument | null;
  onSubmitFollowup: (cmd: "proofread" | "burn") => void;
}

export function ExternalToolsBar({ project, doc, onSubmitFollowup }: Props) {
  const settings = useWorkbenchStore((s) => s.settings);
  const externalTools = useWorkbenchStore((s) => s.externalTools);
  const openSettingsSection = useWorkbenchStore((s) => s.openSettingsSection);
  const reloadCurrentProject = useMonitorStore((s) => s.reloadCurrentProject);

  const aegisub = externalTools.find((t) => t.id === "aegisub");
  const subtitleEdit = externalTools.find((t) => t.id === "subtitle_edit");
  const player = externalTools.find((t) => t.id === "player");

  const primaryAss = doc?.ass_path || project?.artifacts?.ass_files?.[0] || "";
  const primaryVideo =
    project?.primary_video || project?.artifacts?.videos?.[0]?.path || doc?.videos?.[0]?.path || "";

  const launchAegisub = async () => {
    if (!primaryAss) {
      toast.warning("当前项目尚未生成双语 ASS 文件");
      return;
    }
    if (aegisub && !aegisub.installed) {
      toast.info("尚未检测到 Aegisub，已为你跳转到外部工具设置进行配置", {
        action: {
          label: "去设置",
          onClick: () => openSettingsSection("env"),
        },
      });
      openSettingsSection("env");
      return;
    }
    try {
      const res = await getPlatform().launchExternalTool({
        tool: "aegisub",
        filePath: primaryAss,
        configuredPath: settings?.aegisub_path,
      });
      toast.success(res.message);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const launchSubtitleEdit = async () => {
    if (!primaryAss) {
      toast.warning("当前项目尚未生成双语 ASS 文件");
      return;
    }
    if (subtitleEdit && !subtitleEdit.installed) {
      toast.info("尚未检测到 Subtitle Edit，请在「设置 → 环境与更新」中配置路径");
      openSettingsSection("env");
      return;
    }
    try {
      const res = await getPlatform().launchExternalTool({
        tool: "subtitle_edit",
        filePath: primaryAss,
        configuredPath: settings?.subtitle_edit_path,
      });
      toast.success(res.message);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const launchPlayer = async () => {
    if (!primaryVideo) {
      toast.warning("当前项目暂无本地视频文件");
      return;
    }
    try {
      const res = await getPlatform().launchExternalTool({
        tool: "player",
        filePath: primaryVideo,
        subtitlePath: primaryAss || undefined,
        startSec: 0,
        configuredPath: settings?.external_player_path,
      });
      toast.success(res.message);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  if (!project) return null;

  const playerLabel = player?.detectedLabel || "外部播放器";

  return (
    <div className="flex flex-col gap-2 shrink-0">
      {/* Compact External Handoff Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line bg-surface px-3 py-2 shadow-[var(--shadow-card)]">
        <div className="flex flex-wrap items-center gap-1.5 min-w-0">
          <Button
            variant="tonal"
            size="xs"
            disabled={!primaryAss}
            onClick={() => void launchAegisub()}
            title={
              aegisub?.installed
                ? `用 Aegisub 打开 ${basename(primaryAss)}（已自动关联视频与音轨）`
                : "未检测到 Aegisub，点击前往设置配置路径"
            }
          >
            <Sparkles className="size-3.5" />
            <span>在 Aegisub 中打开</span>
            {aegisub && !aegisub.installed ? (
              <span className="ml-0.5 text-[10.5px] opacity-70">(去配置)</span>
            ) : null}
          </Button>

          {subtitleEdit?.installed ? (
            <Button
              variant="outline"
              size="xs"
              disabled={!primaryAss}
              onClick={() => void launchSubtitleEdit()}
              title={`用 Subtitle Edit 打开 ${basename(primaryAss)}`}
            >
              <ExternalLink className="size-3.5" />
              <span>Subtitle Edit</span>
            </Button>
          ) : null}

          <Button
            variant="outline"
            size="xs"
            disabled={!primaryVideo}
            onClick={() => void launchPlayer()}
            title={`用 ${playerLabel} 打开视频并挂载字幕`}
          >
            <Play className="size-3 fill-current" />
            <span>{playerLabel} 播放</span>
          </Button>

          <span className="mx-0.5 hidden sm:inline-block h-4 w-px bg-line-strong" />

          <Button
            variant="ghost"
            size="xs"
            disabled={!project.primary_beautified}
            onClick={() => onSubmitFollowup("proofread")}
            title="提交独立 AI 校对任务"
          >
            <FileCheck2 className="size-3.5" />
            <span>独立校对</span>
          </Button>

          <Button
            variant="ghost"
            size="xs"
            disabled={!primaryVideo || !primaryAss}
            onClick={() => onSubmitFollowup("burn")}
            title="将最新双语 ASS 硬压进视频"
          >
            <Film className="size-3.5" />
            <span>字幕硬压</span>
          </Button>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {primaryAss ? (
            <Badge tone={doc?.ass_modified_externally ? "warn" : "ok"} className="hidden lg:inline-flex">
              {doc?.ass_modified_externally ? "ASS 外部已更新" : "ASS 已关联视频"}
            </Badge>
          ) : null}
          <Button
            variant="ghost"
            size="iconSm"
            title="重新读取当前项目字幕状态"
            onClick={() => void reloadCurrentProject()}
          >
            <RefreshCw className="size-3.5" />
          </Button>
          <Button
            variant="ghost"
            size="iconSm"
            title={primaryAss ? `在资源管理器高亮 ${basename(primaryAss)}` : "打开项目目录"}
            onClick={() => void getPlatform().openInExplorer(primaryAss || project.path)}
          >
            <FolderOpen className="size-3.5" />
          </Button>
          <Button
            variant="ghost"
            size="iconSm"
            title="配置外部工具路径（Aegisub / Subtitle Edit / 播放器）"
            onClick={() => openSettingsSection("env")}
          >
            <Settings2 className="size-3.5" />
          </Button>
        </div>
      </div>

      {/* External ASS Modification Guard Banner */}
      {doc?.ass_modified_externally ? (
        <div className="flex items-center justify-between gap-3 rounded-xl border border-warn/35 bg-warn-soft/80 px-3 py-2 text-[12.5px] text-warn">
          <div className="flex min-w-0 flex-1 items-center gap-2">
            <AlertTriangle className="size-4 shrink-0" />
            <span className="truncate" title={basename(primaryAss)}>
              <span className="font-mono font-medium">{basename(primaryAss)}</span> 已由外部工具更新
            </span>
          </div>
          <div className="flex items-center gap-1.5 shrink-0">
            <Button variant="outline" size="xs" onClick={() => onSubmitFollowup("burn")}>
              直接硬压
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
