import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

const SHORTCUTS = [
  { keys: "Ctrl + K", desc: "打开全局命令面板（跳转项目 / 页面 / 设置）" },
  { keys: "Ctrl + 1 ~ 4", desc: "切换 开始制作 / 字幕审校 / 工具箱 / 设置" },
  { keys: "Ctrl + F", desc: "设置页：聚焦全局设置与 .env 搜索框" },
  { keys: "Ctrl + S", desc: "保存当前字幕（并重导 ASS）或当前配置" },
  { keys: "Space", desc: "字幕审校：播放 / 暂停视频预览" },
  { keys: "S / L", desc: "字幕审校：单句试听选中字幕 / 单句循环试听" },
  { keys: "[ / ] · Alt+[ / ]", desc: "字幕审校：将选中字幕起点 / 终点对齐到播放头" },
  { keys: "Alt + ← / →", desc: "字幕审校：视频快退 / 快进 1 秒（Shift 为 0.2 秒）" },
  { keys: "Alt + ↑ / ↓", desc: "字幕审校：切换到上一条 / 下一条字幕" },
  { keys: "Ctrl + Z / Y", desc: "撤销 / 重做字幕文字与波形时间轴微调" },
  { keys: "Ctrl + H", desc: "字幕审校：批量查找与替换" },
  { keys: "Ctrl + = / - / 0", desc: "放大 / 缩小 / 复位 100% 原生矢量缩放" },
  { keys: "Ctrl + / · F1", desc: "打开或关闭此快捷键面板" },
];

export function ShortcutsDialog() {
  const open = useWorkbenchStore((s) => s.shortcutsOpen);
  const setOpen = useWorkbenchStore((s) => s.setShortcutsOpen);

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>键盘快捷键</DialogTitle>
        </DialogHeader>
        <div className="mt-3 flex flex-col divide-y divide-line">
          {SHORTCUTS.map((s) => (
            <div key={s.keys} className="flex items-center justify-between gap-4 py-2.5 text-[13px]">
              <span className="text-ink">{s.desc}</span>
              <kbd className="shrink-0 rounded-md border border-line-strong bg-subtle px-2 py-0.5 font-mono text-[11px] font-medium text-ink-muted">
                {s.keys}
              </kbd>
            </div>
          ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}
