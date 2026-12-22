import * as React from "react";
import { ChevronDown, Copy, RefreshCw, Search, Terminal } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

export function LiveLogDrawer({ expanded, onToggle }: { expanded: boolean; onToggle: () => void }) {
  const selectedJobId = useWorkbenchStore((s) => s.selectedJobId);
  const logsByJob = useWorkbenchStore((s) => s.logsByJob);
  const selectJob = useWorkbenchStore((s) => s.selectJob);
  const autoScroll = useWorkbenchStore((s) => s.settings?.auto_scroll_logs ?? true);
  const updateSettings = useWorkbenchStore((s) => s.updateSettings);

  const [filter, setFilter] = React.useState("");
  const scrollRef = React.useRef<HTMLDivElement | null>(null);

  const rawLines = selectedJobId ? logsByJob[selectedJobId] || [] : [];

  // Ensure logs are fetched when the drawer is opened and cache is empty
  React.useEffect(() => {
    if (expanded && selectedJobId && rawLines.length === 0) {
      void selectJob(selectedJobId);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expanded, selectedJobId]);
  const filtered = React.useMemo(() => {
    const q = filter.trim().toLowerCase();
    if (!q) return rawLines;
    return rawLines.filter((l) => (l.text || l.raw || "").toLowerCase().includes(q));
  }, [rawLines, filter]);

  React.useEffect(() => {
    if (expanded && autoScroll && scrollRef.current) {
      scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
    }
  }, [filtered.length, expanded, autoScroll]);

  const copyLogs = async () => {
    const text = filtered.map((l) => l.raw || l.text).join("\n");
    if (!text) return;
    await navigator.clipboard.writeText(text);
    toast.success("已复制当前日志到剪贴板");
  };

  return (
    <Card className="overflow-hidden">
      <div
        onClick={onToggle}
        className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-subtle/55 transition-colors cursor-pointer select-none"
      >
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex size-8 items-center justify-center rounded-lg bg-subtle text-ink-muted">
            <Terminal className="size-4" />
          </div>
          <span className="text-[13.5px] font-medium text-ink">实时运行日志</span>
          {selectedJobId ? (
            <span className="truncate font-mono text-xs text-ink-subtle">
              任务 {selectedJobId.slice(0, 10)} · {rawLines.length} 行
            </span>
          ) : null}
        </div>

        <div className="flex items-center gap-3" onClick={(e) => e.stopPropagation()}>
          <label className="hidden sm:inline-flex items-center gap-1.5 text-xs text-ink-muted cursor-pointer">
            <Switch checked={autoScroll} onCheckedChange={(c) => void updateSettings({ auto_scroll_logs: c }, true)} />
            <span>自动滚屏</span>
          </label>
          <ChevronDown
            onClick={onToggle}
            className={cn(
              "size-4 text-ink-subtle transition-transform duration-200 cursor-pointer",
              expanded ? "rotate-180 text-accent" : ""
            )}
          />
        </div>
      </div>

      <div className="sf-accordion" data-open={expanded ? "true" : "false"}>
        <div>
          <div className="border-t border-line p-3 flex flex-col gap-2">
            <div className="flex items-center gap-2">
              <Input
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                leadingIcon={<Search className="size-3.5" />}
                placeholder="筛选日志关键字（如 ERROR / MFA / Parakeet）..."
                clearable
                onClear={() => setFilter("")}
              />
              <Button
                variant="outline"
                size="sm"
                disabled={!selectedJobId}
                onClick={() => selectedJobId && void selectJob(selectedJobId)}
                title="重新拉取最新日志"
              >
                <RefreshCw className="size-3.5" />
                刷新
              </Button>
              <Button variant="outline" size="sm" onClick={() => void copyLogs()}>
                <Copy className="size-3.5" />
                复制
              </Button>
            </div>

            <div
              ref={scrollRef}
              className="h-64 overflow-y-auto rounded-lg border border-line bg-[#0d1016] p-3 font-mono text-[12px] leading-relaxed text-[#d7dfec]"
            >
              {filtered.length === 0 ? (
                <div className="py-12 text-center text-xs text-[#6f7c91]">暂无可显示的日志输出</div>
              ) : (
                filtered.map((line, i) => {
                  const lvl = (line.level || "").toUpperCase();
                  const color =
                    lvl === "ERROR"
                      ? "text-[#fb7185]"
                      : lvl === "WARNING"
                        ? "text-[#fbbf24]"
                        : lvl === "SUCCESS"
                          ? "text-[#4ade80]"
                          : "text-[#d7dfec]";
                  return (
                    <div key={`${line.index ?? i}-${i}`} className={cn("whitespace-pre-wrap break-all", color)}>
                      {line.raw || line.text}
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      </div>
    </Card>
  );
}
