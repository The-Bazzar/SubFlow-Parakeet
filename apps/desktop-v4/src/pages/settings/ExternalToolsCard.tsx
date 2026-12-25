import * as React from "react";
import { ExternalLink, FolderSearch, Play, RefreshCw, Sparkles, Subtitles, X } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { getPlatform } from "@/lib/platform";
import type { DesktopSettings } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

interface ToolSpec {
  id: "aegisub" | "subtitle_edit" | "player";
  settingKey: keyof Pick<DesktopSettings, "aegisub_path" | "subtitle_edit_path" | "external_player_path">;
  title: string;
  desc: string;
  icon: typeof Sparkles;
}

const TOOL_SPECS: ToolSpec[] = [
  {
    id: "aegisub",
    settingKey: "aegisub_path",
    title: "Aegisub",
    desc: "专业打轴与特效编辑",
    icon: Sparkles,
  },
  {
    id: "subtitle_edit",
    settingKey: "subtitle_edit_path",
    title: "Subtitle Edit",
    desc: "桌面字幕编辑工具",
    icon: Subtitles,
  },
  {
    id: "player",
    settingKey: "external_player_path",
    title: "外部播放器",
    desc: "支持 mpv / PotPlayer / VLC，未检测到时使用系统默认",
    icon: Play,
  },
];

export function ExternalToolsCard() {
  const settings = useWorkbenchStore((s) => s.settings);
  const externalTools = useWorkbenchStore((s) => s.externalTools);
  const loading = useWorkbenchStore((s) => s.externalToolsLoading);
  const refreshExternalTools = useWorkbenchStore((s) => s.refreshExternalTools);
  const updateSettings = useWorkbenchStore((s) => s.updateSettings);

  React.useEffect(() => {
    if (externalTools.length === 0) {
      void refreshExternalTools();
    }
  }, [externalTools.length, refreshExternalTools]);

  const pickExecutable = async (spec: ToolSpec) => {
    const files = await getPlatform().pickFiles({
      title: `选择 ${spec.title} 可执行文件`,
      multi: false,
      filters: [{ name: "可执行程序", extensions: ["exe", "app", "*"] }],
    });
    const picked = files[0];
    if (!picked) return;
    await updateSettings({ [spec.settingKey]: picked }, true);
    toast.success(`已设置 ${spec.title} 路径`);
  };

  const clearConfigured = async (spec: ToolSpec) => {
    await updateSettings({ [spec.settingKey]: "" }, true);
    toast.info(`已清除自定义路径，恢复自动探测`);
  };

  return (
    <section className="flex flex-col gap-2.5">
      <div className="flex items-center justify-between gap-2">
        <div>
          <h3 className="text-[14px] font-semibold text-ink">外部工具</h3>
        </div>
        <Button
          variant="outline"
          size="xs"
          disabled={loading}
          onClick={async () => {
            await refreshExternalTools();
            toast.success("已重新探测本机外部字幕编辑器与播放器");
          }}
        >
          <RefreshCw className={cn("size-3.5", loading ? "animate-spin" : "")} />
          重新探测
        </Button>
      </div>

      <Card className="divide-y divide-line">
        {TOOL_SPECS.map((spec) => {
          const Icon = spec.icon;
          const status = externalTools.find((t) => t.id === spec.id);
          const configuredVal = String(settings?.[spec.settingKey] || "").trim();
          const detectedOk = Boolean(status?.installed);
          const isSystemDefault = status?.source === "system_default";

          const showDownload = Boolean(status?.downloadUrl && (!status.installed || isSystemDefault));

          return (
            <div key={spec.id} className="flex items-center justify-between gap-4 px-4 py-3">
              <div className="flex min-w-0 flex-1 items-center gap-3">
                <div
                  className={cn(
                    "flex size-8 items-center justify-center rounded-lg shrink-0",
                    detectedOk && !isSystemDefault
                      ? "bg-accent-soft text-accent"
                      : "bg-subtle text-ink-muted"
                  )}
                >
                  <Icon className="size-4" />
                </div>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[13.5px] font-medium text-ink">{spec.title}</span>
                    {status ? (
                      <Badge
                        tone={
                          !status.installed
                            ? "neutral"
                            : status.source === "system_default"
                              ? "warn"
                              : "ok"
                        }
                        dot
                      >
                        {status.source === "configured"
                          ? `${status.detectedLabel} · 已指定`
                          : status.source === "detected"
                            ? status.detectedLabel
                            : status.source === "system_default"
                              ? "系统默认"
                              : "未安装"}
                      </Badge>
                    ) : null}
                  </div>
                  <div
                    className="mt-0.5 truncate font-mono text-[11px] text-ink-subtle"
                    title={status?.executable || configuredVal || spec.desc}
                  >
                    {status?.executable || configuredVal || spec.desc}
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-1.5 shrink-0">
                <Button variant="outline" size="xs" onClick={() => void pickExecutable(spec)}>
                  <FolderSearch className="size-3.5" />
                  指定程序
                </Button>
                {configuredVal ? (
                  <Button
                    variant="ghost"
                    size="iconSm"
                    title="清除手动指定路径，改回自动探测"
                    onClick={() => void clearConfigured(spec)}
                  >
                    <X className="size-3.5" />
                  </Button>
                ) : null}
                {showDownload && status?.downloadUrl ? (
                  <Button
                    variant="ghost"
                    size="xs"
                    onClick={() => void getPlatform().openExternal(status.downloadUrl)}
                    title="打开官方下载页面"
                  >
                    <ExternalLink className="size-3" />
                    下载
                  </Button>
                ) : null}
              </div>
            </div>
          );
        })}
      </Card>
    </section>
  );
}
