import * as React from "react";
import { AnimatePresence, motion } from "framer-motion";
import { UploadCloud } from "lucide-react";
import { MOTION } from "@/lib/motion";
import { getPlatform } from "@/lib/platform";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function GlobalDropVeil() {
  const handleDroppedPaths = useWorkbenchStore((s) => s.handleDroppedPaths);
  const [dragging, setDragging] = React.useState(false);
  const depthRef = React.useRef(0);

  React.useEffect(() => {
    const plat = getPlatform();
    if (plat.onNativeFileDrop) {
      return plat.onNativeFileDrop((evt) => {
        if (evt.type === "enter") {
          setDragging(true);
        } else if (evt.type === "leave") {
          setDragging(false);
        } else if (evt.type === "drop") {
          setDragging(false);
          if (evt.paths && evt.paths.length > 0) {
            handleDroppedPaths(evt.paths);
          }
        }
      });
    }

    const onDragEnter = (e: DragEvent) => {
      if (!e.dataTransfer?.types?.includes("Files")) return;
      e.preventDefault();
      depthRef.current += 1;
      setDragging(true);
    };
    const onDragOver = (e: DragEvent) => {
      if (!e.dataTransfer?.types?.includes("Files")) return;
      e.preventDefault();
    };
    const onDragLeave = (e: DragEvent) => {
      if (!e.dataTransfer?.types?.includes("Files")) return;
      depthRef.current = Math.max(0, depthRef.current - 1);
      if (depthRef.current === 0) setDragging(false);
    };
    const onDrop = (e: DragEvent) => {
      e.preventDefault();
      depthRef.current = 0;
      setDragging(false);
      const files = Array.from(e.dataTransfer?.files || []);
      if (files.length === 0) return;
      const plat = getPlatform();
      const paths = files.map((f) => plat.resolveDroppedPath(f) || f.name).filter(Boolean);
      if (paths.length > 0) handleDroppedPaths(paths);
    };
    window.addEventListener("dragenter", onDragEnter);
    window.addEventListener("dragover", onDragOver);
    window.addEventListener("dragleave", onDragLeave);
    window.addEventListener("drop", onDrop);
    return () => {
      window.removeEventListener("dragenter", onDragEnter);
      window.removeEventListener("dragover", onDragOver);
      window.removeEventListener("dragleave", onDragLeave);
      window.removeEventListener("drop", onDrop);
    };
  }, [handleDroppedPaths]);

  return (
    <AnimatePresence>
      {dragging ? (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={MOTION.backdrop}
          className="fixed inset-0 z-50 flex items-center justify-center bg-base/70 backdrop-blur-md pointer-events-none"
        >
          <motion.div
            initial={{ scale: 0.94, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ scale: 0.96, opacity: 0 }}
            transition={MOTION.modal}
            className="sf-glass-overlay flex flex-col items-center gap-3 rounded-3xl border-2 border-dashed border-accent/65 px-12 py-9 shadow-[var(--shadow-modal)]"
          >
            <div className="sf-glass-btn-primary flex size-13 items-center justify-center rounded-2xl">
              <UploadCloud className="size-6" />
            </div>
            <div className="text-[16px] font-semibold text-ink">松手导入至「开始制作」</div>
            <div className="text-xs text-ink-muted">支持单个或多个本地视频、听录 JSON 与双语 ASS</div>
          </motion.div>
        </motion.div>
      ) : null}
    </AnimatePresence>
  );
}
