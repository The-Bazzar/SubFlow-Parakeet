import * as React from "react";
import { Check, Copy, Download, FolderSearch, Loader2, Terminal, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { HarnessInstallGuide, HarnessInstallSession } from "@/lib/types";
import { cn } from "@/lib/utils";

interface Props {
  selected: string;
  guide: HarnessInstallGuide;
  installed: boolean;
  executablePath: string;
  liveInstallSession: HarnessInstallSession | null;
  copiedCmd: string | null;
  onStartInstall: () => void;
  onCancelInstall: () => void;
  onPickExecutable: () => void;
  onClearCustomPath: () => void;
  onCopy: (key: string, text: string, tip?: string) => void;
}

export function WizardInstallStep({
  selected,
  guide,
  installed,
  executablePath,
  liveInstallSession,
  copiedCmd,
  onStartInstall,
  onCancelInstall,
  onPickExecutable,
  onClearCustomPath,
  onCopy,
}: Props) {
  const isInstalling = liveInstallSession?.status === "running";
  const logRef = React.useRef<HTMLDivElement | null>(null);

  React.useEffect(() => {
    if (logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight;
    }
  }, [liveInstallSession?.logs?.length]);

  return (
    <div className="rounded-xl border border-line bg-surface p-3.5 flex flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span
            className={cn(
              "flex size-5 items-center justify-center rounded-full text-[11px] font-semibold",
              installed ? "bg-ok-soft text-ok" : "bg-accent-soft text-accent-ink"
            )}
          >
            {installed ? <Check className="size-3" /> : "2"}
          </span>
          <span className="text-[13px] font-medium text-ink">步骤 2 · 安装或指定 CLI 可执行文件</span>
        </div>
        {executablePath ? (
          <span className="max-w-[260px] truncate font-mono text-[11px] text-ink-subtle" title={executablePath}>
            {executablePath}
          </span>
        ) : null}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Button
          variant={installed ? "outline" : "primary"}
          size="sm"
          disabled={!guide.can_auto_install || isInstalling}
          onClick={onStartInstall}
          title={guide.auto_install_blocked_reason || guide.auto_install_command_display}
        >
          {isInstalling ? <Loader2 className="size-3.5 animate-spin" /> : <Download className="size-3.5" />}
          {isInstalling ? "正在后台安装..." : guide.auto_install_label}
        </Button>

        {isInstalling ? (
          <Button variant="ghost" size="sm" onClick={onCancelInstall}>
            <X className="size-3.5" />
            取消安装
          </Button>
        ) : null}

        <Button variant="outline" size="sm" onClick={onPickExecutable}>
          <FolderSearch className="size-3.5" />
          已安装？选择可执行文件
        </Button>

        {guide.configured_path ? (
          <Button variant="ghost" size="sm" onClick={onClearCustomPath}>
            <X className="size-3.5" />
            清除自定义路径
          </Button>
        ) : null}
      </div>

      {guide.configured_path && !installed ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-warn/40 bg-warn-soft/50 px-3 py-2 text-xs">
          <div className="min-w-0 flex-1 text-ink">
            <div className="font-medium">
              检测到 .env 中配置了失效的自定义路径 <code className="font-mono">{guide.path_env_key}</code>
            </div>
            <div className="mt-0.5 truncate font-mono text-[11px] text-ink-muted" title={guide.configured_path}>
              当前值：{guide.configured_path}
            </div>
            {guide.auto_detected_path ? (
              <div className="mt-0.5 truncate text-[11px] text-ok">本机已检测到可用 CLI：{guide.auto_detected_path}</div>
            ) : null}
          </div>
          <Button variant="tonal" size="xs" onClick={onClearCustomPath}>
            清除覆盖并自动探测
          </Button>
        </div>
      ) : null}

      {!guide.can_auto_install && guide.auto_install_blocked_reason ? (
        <div className="text-xs text-warn">{guide.auto_install_blocked_reason}</div>
      ) : null}

      {liveInstallSession && (liveInstallSession.status === "running" || liveInstallSession.logs.length > 0) ? (
        <div className="flex flex-col gap-1.5">
          <div className="flex items-center justify-between text-[11.5px]">
            <span className="inline-flex items-center gap-1.5 text-ink-muted">
              <Terminal className="size-3.5" />
              <span>{liveInstallSession.message}</span>
            </span>
            <Badge
              tone={
                liveInstallSession.status === "succeeded"
                  ? "ok"
                  : liveInstallSession.status === "failed"
                    ? "danger"
                    : liveInstallSession.status === "running"
                      ? "accent"
                      : "neutral"
              }
            >
              {liveInstallSession.status === "running"
                ? "安装中"
                : liveInstallSession.status === "succeeded"
                  ? "已完成"
                  : liveInstallSession.status === "failed"
                    ? "失败"
                    : "已取消"}
            </Badge>
          </div>
          <div
            ref={logRef}
            className="max-h-36 overflow-y-auto rounded-lg border border-line bg-[#0d1016] px-3 py-2 font-mono text-[11.5px] leading-relaxed text-[#dbe4f0]"
          >
            {liveInstallSession.logs.length === 0 ? (
              <div className="text-[#64748b]">正在等待安装输出...</div>
            ) : (
              liveInstallSession.logs.map((line, idx) => (
                <div key={idx} className="whitespace-pre-wrap break-all">
                  {line}
                </div>
              ))
            )}
          </div>
        </div>
      ) : null}

      <div className="flex flex-col gap-1.5 pt-1 border-t border-line/70">
        <div className="text-[11.5px] text-ink-subtle">手动终端安装命令（也可在 PowerShell / 终端执行后点上方「重新检测」）：</div>
        {guide.manual_commands.map((item, idx) => {
          const key = `cmd-${selected}-${idx}`;
          return (
            <div key={key} className="flex items-center gap-2 rounded-lg bg-canvas/70 border border-line/70 px-2.5 py-1.5">
              <div className="min-w-0 flex-1">
                <div className="text-[11px] text-ink-subtle">{item.label}</div>
                <code className="block truncate font-mono text-[11.5px] text-ink">{item.command}</code>
              </div>
              <Button variant="ghost" size="xs" onClick={() => onCopy(key, item.command)}>
                {copiedCmd === key ? <Check className="size-3.5 text-ok" /> : <Copy className="size-3.5" />}
                {copiedCmd === key ? "已复制" : "复制"}
              </Button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
