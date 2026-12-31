import { AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { basename } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";

function describeConflictReason(reason: string): string {
  switch (reason) {
    case "missing_baseline":
      return "尚未记录该文件的导出基线（可能是历史产物或外部导入）";
    case "mtime_changed":
      return "文件修改时间晚于上次导出的基线记录";
    case "content_changed":
    default:
      return "文件内容指纹与上次导出的基线不一致";
  }
}

export function AssConflictDialog() {
  const conflict = useMonitorStore((s) => s.pendingAssConflict);
  const resolveAssConflict = useMonitorStore((s) => s.resolveAssConflict);
  const busy = Boolean(conflict?.resolving);

  const fileNames =
    conflict && conflict.conflictingPaths.length > 0
      ? conflict.conflictingPaths.map((p) => basename(p))
      : conflict?.assPath
        ? [basename(conflict.assPath)]
        : [];

  return (
    <Dialog
      open={Boolean(conflict)}
      onOpenChange={(open) => {
        if (!open && !busy) void resolveAssConflict("cancel");
      }}
    >
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <AlertTriangle className="size-4 text-warn" />
            外部 ASS 字幕存在冲突保护
          </DialogTitle>
          <DialogDescription className="pt-1 leading-relaxed">
            检测到{" "}
            <span className="font-mono text-ink">{fileNames.join("、")}</span>{" "}
            {describeConflictReason(conflict?.reason || "")}。直接覆盖可能丢失在 Aegisub
            或其它工具中的精修时间轴与特效。
          </DialogDescription>
        </DialogHeader>
        {conflict?.reprompted ? (
          <div className="mt-2 rounded-lg border border-warn/40 bg-warn-soft/75 px-3 py-1.5 text-[12px] text-warn">
            检测到外部 ASS 在确认期间再次发生变更，请重新确认当前最新版本。
          </div>
        ) : null}
        {conflict?.assSha256 ? (
          <div className="mt-2 rounded-lg border border-line bg-subtle/50 px-3 py-1.5 font-mono text-[11px] text-ink-muted">
            当前冲突快照指纹：{conflict.assSha256.slice(0, 16)}…
          </div>
        ) : null}
        <div className="mt-4 flex flex-wrap justify-end gap-2">
          <Button
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={() => void resolveAssConflict("cancel")}
          >
            取消
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => void resolveAssConflict("json_only")}
          >
            仅存 JSON（保留外部 ASS）
          </Button>
          <Button
            variant="tonal"
            size="sm"
            disabled={busy}
            onClick={() => void resolveAssConflict("save_new")}
          >
            另存新版 ASS（保留外部 ASS）
          </Button>
          <Button
            variant="danger"
            size="sm"
            disabled={busy}
            onClick={() => void resolveAssConflict("overwrite")}
          >
            {busy ? "处理中..." : "确认覆盖此版 ASS"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
