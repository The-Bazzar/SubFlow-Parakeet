import { RotateCcw, Save } from "lucide-react";
import { Button } from "@/components/ui/button";

interface FloatingSaveBarProps {
  visible: boolean;
  saving?: boolean;
  message?: string;
  onDiscard?: () => void;
  onSave: () => void;
}

/** Linear / Discord-style sticky bottom save bar so users never have to scroll to find Save. */
export function FloatingSaveBar({
  visible,
  saving = false,
  message = "当前分区存在未保存修改",
  onDiscard,
  onSave,
}: FloatingSaveBarProps) {
  if (!visible) return null;
  return (
    <div
      data-floating-savebar="true"
      className="sf-tab-enter pointer-events-auto sticky bottom-3 z-30 mx-auto mt-3 flex w-full max-w-2xl items-center justify-between gap-3 rounded-xl border border-accent/35 bg-elevated/95 px-4 py-2.5 shadow-[var(--shadow-popover)] backdrop-blur-md"
    >
      <div className="flex items-center gap-2 text-xs text-ink">
        <span className="size-2 rounded-full bg-warn shrink-0" />
        <span className="font-medium">{message}</span>
        <span className="hidden sm:inline text-ink-subtle font-mono text-[11px]">· Ctrl+S 快速保存</span>
      </div>
      <div className="flex items-center gap-1.5 shrink-0">
        {onDiscard ? (
          <Button variant="ghost" size="xs" disabled={saving} onClick={onDiscard}>
            <RotateCcw className="size-3" />
            放弃
          </Button>
        ) : null}
        <Button variant="primary" size="xs" disabled={saving} onClick={onSave}>
          <Save className="size-3" />
          {saving ? "保存中..." : "立即保存"}
        </Button>
      </div>
    </div>
  );
}
