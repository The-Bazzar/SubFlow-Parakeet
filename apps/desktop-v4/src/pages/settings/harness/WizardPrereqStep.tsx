import { AlertTriangle, Check, CheckCircle2, Copy, ExternalLink } from "lucide-react";
import { Button } from "@/components/ui/button";
import { getPlatform } from "@/lib/platform";
import type { HarnessInstallGuide } from "@/lib/types";
import { cn } from "@/lib/utils";

interface Props {
  guide: HarnessInstallGuide;
  copiedCmd: string | null;
  onCopy: (key: string, text: string, tip?: string) => void;
}

export function WizardPrereqStep({ guide, copiedCmd, onCopy }: Props) {
  const allPrereqsOk = guide.prereqs.every((p) => p.ok);

  return (
    <div className="rounded-xl border border-line bg-surface p-3.5 flex flex-col gap-2.5">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span
            className={cn(
              "flex size-5 items-center justify-center rounded-full text-[11px] font-semibold",
              allPrereqsOk ? "bg-ok-soft text-ok" : "bg-warn-soft text-warn"
            )}
          >
            {allPrereqsOk ? <Check className="size-3" /> : "1"}
          </span>
          <span className="text-[13px] font-medium text-ink">步骤 1 · 运行时环境检测</span>
        </div>
        {guide.proxy_active && guide.proxy_url ? (
          <span className="rounded bg-subtle px-2 py-0.5 font-mono text-[11px] text-ink-muted">
            自动继承代理 {guide.proxy_url}
          </span>
        ) : null}
      </div>

      <div className="flex flex-col gap-2">
        {guide.prereqs.map((item) => (
          <div
            key={item.id}
            className="flex items-center justify-between gap-3 rounded-lg border border-line/80 bg-canvas/50 px-3 py-2"
          >
            <div className="flex min-w-0 flex-1 items-start gap-2">
              {item.ok ? (
                <CheckCircle2 className="size-4 text-ok shrink-0 mt-0.5" />
              ) : (
                <AlertTriangle className={cn("size-4 shrink-0 mt-0.5", item.warn ? "text-warn" : "text-danger")} />
              )}
              <div className="min-w-0">
                <div className="text-[12.5px] font-medium text-ink">{item.label}</div>
                <div className="text-[11.5px] text-ink-muted">{item.detail}</div>
              </div>
            </div>

            {!item.ok ? (
              <div className="flex items-center gap-1.5 shrink-0">
                {item.install_hint ? (
                  <Button
                    variant="outline"
                    size="xs"
                    onClick={() => onCopy(`prereq-${item.id}`, item.install_hint!, "已复制安装命令")}
                  >
                    {copiedCmd === `prereq-${item.id}` ? <Check className="size-3 text-ok" /> : <Copy className="size-3" />}
                    复制安装命令
                  </Button>
                ) : null}
                {item.download_url ? (
                  <Button variant="outline" size="xs" onClick={() => void getPlatform().openExternal(item.download_url!)}>
                    <ExternalLink className="size-3" />
                    前往下载
                  </Button>
                ) : null}
              </div>
            ) : null}
          </div>
        ))}
      </div>
    </div>
  );
}
