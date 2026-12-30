import { AnimatePresence, motion } from "framer-motion";
import { RotateCcw, Save } from "lucide-react";
import { Button } from "@/components/ui/button";

interface FloatingSaveBarProps {
  visible: boolean;
  saving?: boolean;
  message?: string;
  onDiscard?: () => void;
  onSave: () => void;
}

/** Floating Liquid Glass sticky bottom save bar so users never hunt for Save. */
export function FloatingSaveBar({
  visible,
  saving = false,
  message = "当前分区存在未保存修改",
  onDiscard,
  onSave,
}: FloatingSaveBarProps) {
  return (
    <AnimatePresence>
      {visible ? (
        <motion.div
          key="floating-savebar"
          data-floating-savebar="true"
          initial={{ opacity: 0, y: 14, scale: 0.98 }}
          animate={{
            opacity: 1,
            y: 0,
            scale: 1,
            transition: { type: "spring", stiffness: 480, damping: 36 },
          }}
          exit={{
            opacity: 0,
            y: 10,
            scale: 0.98,
            transition: { duration: 0.15, ease: [0.32, 0.72, 0, 1] },
          }}
          className="sf-glass-overlay pointer-events-auto sticky bottom-3 z-30 mx-auto mt-3 flex w-full max-w-2xl items-center justify-between gap-3 rounded-2xl border border-accent/30 px-4 py-2.5 shadow-[var(--shadow-popover)]"
        >
          <div className="flex items-center gap-2.5 text-xs text-ink">
            <span className="size-2 rounded-full bg-warn shadow-[0_0_8px_rgba(251,191,36,0.65)] shrink-0" />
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
        </motion.div>
      ) : null}
    </AnimatePresence>
  );
}
