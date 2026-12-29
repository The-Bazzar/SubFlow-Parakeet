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
  const navigateSettingsSection = useWorkbenchStore((s) => s.navigateSettingsSection);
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
          onClick: () => navigateSettingsSection("env"),
        },
      });
      navigateSettingsSection("env");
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
      navigateSettingsSection("env");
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
    <div className="flex flex-col shrink-0">
      {/* Slim Borderless Studio Handoff Ribbon (aligned with centered editorial measure) */}
      <div className="border-b border-line bg-canvas/30 px-5 py-1.5">
        <div className="mx-auto flex max-w-[1260px] flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1 min-w-0">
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
              <span>Aegisub</span>
              {aegisub && !aegisub.installed ? (
                <span className="text-[10.5px] opacity-70">(去配置)</span>
              ) : null}
            </Button>

            {subtitleEdit?.installed ? (
              <Button
                variant="ghost"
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
              variant="ghost"
              size="xs"
              disabled={!primaryVideo}
              onClick={() => void launchPlayer()}
              title={`用 ${playerLabel} 打开视频并挂载字幕`}
            >
              <Play className="size-3 fill-current" />
              <span>{playerLabel}</span>
            </Button>

            <span className="mx-1 hidden sm:inline-block h-3.5 w-px bg-line-strong/70" />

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
              <Badge tone={doc?.ass_modified_externally ? "warn" : "ok"} dot className="hidden lg:inline-flex mr-1">
                {doc?.ass_modified_externally ? "ASS 外部已更新" : "ASS 已关联"}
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
              onClick={() => navigateSettingsSection("env")}
            >
              <Settings2 className="size-3.5" />
            </Button>
          </div>
        </div>
      </div>

      {/* External ASS Modification Guard Banner */}
      {doc?.ass_modified_externally ? (
        <div className="border-b border-warn/30 bg-warn-soft/75 px-5 py-1.5 text-[12px] text-warn">
          <div className="mx-auto flex max-w-[1260px] items-center justify-between gap-3">
            <div className="flex min-w-0 flex-1 items-center gap-2">
              <AlertTriangle className="size-3.5 shrink-0" />
              <span className="truncate" title={basename(primaryAss)}>
                <span className="font-mono font-medium">{basename(primaryAss)}</span> 已由外部工具更新
              </span>
            </div>
            <Button variant="outline" size="xs" className="shrink-0" onClick={() => onSubmitFollowup("burn")}>
              直接硬压
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
