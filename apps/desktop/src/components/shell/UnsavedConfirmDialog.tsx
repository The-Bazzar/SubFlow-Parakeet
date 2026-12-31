import * as React from "react";
import { AlertTriangle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function UnsavedConfirmDialog() {
  const req = useWorkbenchStore((s) => s.unsavedGuard);
  const close = useWorkbenchStore((s) => s.closeUnsavedGuard);
  const [saving, setSaving] = React.useState(false);

  const handleSaveAndContinue = async () => {
    if (!req?.onSave || saving) return;
    setSaving(true);
    try {
      const ok = await req.onSave();
      if (ok) {
        const proceed = req.onDiscard;
        close();
        proceed();
      }
    } finally {
      setSaving(false);
    }
  };

  const handleDiscard = () => {
    if (!req) return;
    const proceed = req.onDiscard;
    close();
    proceed();
  };

  return (
    <Dialog open={Boolean(req)} onOpenChange={(o) => { if (!o && !saving) close(); }}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <div className="flex items-center gap-2.5">
            <div className="flex size-8 items-center justify-center rounded-full bg-warn-soft text-warn">
              <AlertTriangle className="size-4" />
            </div>
            <DialogTitle>{req?.title || "有未保存的更改"}</DialogTitle>
          </div>
          <DialogDescription className="pt-2">
            {req?.description || "当前页面有尚未保存的修改，继续操作将丢失这些更改。"}
          </DialogDescription>
        </DialogHeader>
        <div className="mt-4 flex items-center justify-end gap-2">
          <Button variant="outline" disabled={saving} onClick={close}>
            取消
          </Button>
          <Button variant="danger" disabled={saving} onClick={handleDiscard}>
            {req?.discardLabel || "放弃更改"}
          </Button>
          {req?.onSave ? (
            <Button variant="primary" disabled={saving} onClick={() => void handleSaveAndContinue()}>
              {saving ? "保存中..." : req.saveLabel || "保存并继续"}
            </Button>
          ) : null}
        </div>
      </DialogContent>
    </Dialog>
  );
}
