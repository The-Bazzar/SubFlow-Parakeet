import { AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { getPlatform } from "@/lib/platform";
import { useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function QuitConfirmDialog() {
  const open = useWorkbenchStore((s) => s.quitConfirmOpen);
  const setOpen = useWorkbenchStore((s) => s.setQuitConfirmOpen);
  const hasJobs = useWorkbenchStore((s) => s.hasRunningJobs());
  const settingsDirty = useWorkbenchStore((s) => s.settingsDirty);
  const cueDirtyCount = useMonitorStore((s) => s.dirtyCount());
  const artDirty = useMonitorStore((s) => s.isArtifactDirty());

  const reasons: string[] = [];
  if (hasJobs) reasons.push("仍有后台任务正在队列或执行中（退出将终止 FFmpeg / ASR / yt-dlp 子进程）");
  if (cueDirtyCount > 0) reasons.push(`字幕审校有 ${cueDirtyCount} 条未保存修改`);
  if (artDirty) reasons.push("词表 / 附属文件编辑器有未保存修改");
  if (settingsDirty) reasons.push("设置页面有未保存修改");

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <div className="flex items-center gap-2.5">
            <div className="flex size-8 items-center justify-center rounded-full bg-danger-soft text-danger">
              <AlertTriangle className="size-4" />
            </div>
            <DialogTitle>确认退出烤肉工作台</DialogTitle>
          </div>
          <DialogDescription className="pt-2">
            {reasons.length > 0 ? (
              <span className="flex flex-col gap-1">
                <span>检测到以下未完成状态，确定要直接关闭吗？</span>
                {reasons.map((r) => (
                  <span key={r} className="text-ink font-medium">
                    · {r}
                  </span>
                ))}
              </span>
            ) : (
              "确定要关闭烤肉工作台吗？"
            )}
          </DialogDescription>
        </DialogHeader>
        <div className="mt-4 flex items-center justify-end gap-2">
          <Button variant="outline" onClick={() => setOpen(false)}>
            继续留在此处
          </Button>
          <Button
            variant="danger"
            onClick={() => {
              setOpen(false);
              void getPlatform().windowControl("force-quit");
            }}
          >
            {hasJobs ? "终止并退出" : "放弃并退出"}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
