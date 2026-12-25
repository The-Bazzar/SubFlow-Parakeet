import * as React from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { AlertTriangle, ArrowDown, ChevronDown, Copy, RefreshCw, Search, Terminal } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import type { LogLine } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

// Strip ANSI CSI/OSC escapes and stray C0 control bytes (e.g. BEL \x07) without triggering no-control-regex lint rules.
const ESC = String.fromCharCode(27);
const BEL = String.fromCharCode(7);
const ANSI_ESCAPE_RE = new RegExp(`${ESC}(?:\\[[0-9;?]*[A-Za-z]|\\][^${BEL}${ESC}]*(?:${BEL}|${ESC}\\\\))`, "g");
const C0_CONTROL_RE = new RegExp(
  `[${String.fromCharCode(0)}-${String.fromCharCode(8)}${String.fromCharCode(11)}${String.fromCharCode(12)}${String.fromCharCode(14)}-${String.fromCharCode(31)}${String.fromCharCode(127)}]`,
  "g"
);

function cleanLogText(input: string | undefined): string {
  if (!input) return "";
  return input.replace(ANSI_ESCAPE_RE, "").replace(C0_CONTROL_RE, "");
}

function formatShortTime(timestamp: string | undefined): string {
  if (!timestamp) return "";
  const match = /\b(\d{2}:\d{2}:\d{2})/.exec(timestamp);
  return match ? match[1] : timestamp.slice(0, 8);
}

function linePlainText(line: LogLine): string {
  const base = line.text || cleanLogText(line.raw);
  return cleanLogText(base);
}

function levelBadgeStyle(level: string): { label: string; badge: string; text: string } {
  switch (level) {
    case "ERROR":
    case "CRITICAL":
      return {
        label: level === "CRITICAL" ? "CRIT" : "ERR",
        badge: "bg-[#fb7185]/18 text-[#fda4af] border-[#fb7185]/35",
        text: "text-[#fda4af]",
      };
    case "WARNING":
      return {
        label: "WARN",
        badge: "bg-[#f59e0b]/18 text-[#fcd34d] border-[#f59e0b]/35",
        text: "text-[#fde68a]",
      };
    case "SUCCESS":
      return {
        label: "OK",
        badge: "bg-[#22c55e]/18 text-[#86efac] border-[#22c55e]/35",
        text: "text-[#86efac]",
      };
    case "DEBUG":
    case "TRACE":
      return {
        label: level === "TRACE" ? "TRC" : "DBG",
        badge: "bg-white/[0.06] text-[#94a3b8] border-white/[0.08]",
        text: "text-[#94a3b8]",
      };
    default:
      return {
        label: "INFO",
        badge: "bg-[#38bdf8]/12 text-[#7dd3fc] border-[#38bdf8]/25",
        text: "text-[#dbe4f0]",
      };
  }
}

export function LiveLogDrawer({ expanded, onToggle }: { expanded: boolean; onToggle: () => void }) {
  const selectedJobId = useWorkbenchStore((s) => s.selectedJobId);
  const logsByJob = useWorkbenchStore((s) => s.logsByJob);
  const selectJob = useWorkbenchStore((s) => s.selectJob);
  const autoScroll = useWorkbenchStore((s) => s.settings?.auto_scroll_logs ?? true);
  const updateSettings = useWorkbenchStore((s) => s.updateSettings);

  const [filter, setFilter] = React.useState("");
  const [onlyIssues, setOnlyIssues] = React.useState(false);
  const [issueCursor, setIssueCursor] = React.useState(-1);
  const scrollRef = React.useRef<HTMLDivElement | null>(null);

  const rawLines = selectedJobId ? logsByJob[selectedJobId] || [] : [];

  // Ensure logs are fetched when the drawer is opened and cache is empty
  React.useEffect(() => {
    if (expanded && selectedJobId && rawLines.length === 0) {
      void selectJob(selectedJobId);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [expanded, selectedJobId]);

  const issueCount = React.useMemo(
    () =>
      rawLines.reduce((acc, l) => {
        const lvl = (l.level || "").toUpperCase();
        return acc + (lvl === "WARNING" || lvl === "ERROR" || lvl === "CRITICAL" ? 1 : 0);
      }, 0),
    [rawLines]
  );

  const filtered = React.useMemo(() => {
    const q = filter.trim().toLowerCase();
    return rawLines.filter((l) => {
      if (onlyIssues) {
        const lvl = (l.level || "").toUpperCase();
        if (lvl !== "WARNING" && lvl !== "ERROR" && lvl !== "CRITICAL") return false;
      }
      if (!q) return true;
      return linePlainText(l).toLowerCase().includes(q);
    });
  }, [rawLines, filter, onlyIssues]);

  const rowVirtualizer = useVirtualizer({
    count: filtered.length,
    getScrollElement: () => scrollRef.current,
    getItemKey: (index) => {
      const line = filtered[index];
      return line?.index !== undefined ? `${selectedJobId}-${line.index}` : `${selectedJobId}-i-${index}`;
    },
    estimateSize: () => 23,
    overscan: 20,
  });

  React.useEffect(() => {
    if (!expanded) return;
    rowVirtualizer.measure();
    if (autoScroll && filtered.length > 0) {
      requestAnimationFrame(() => {
        if (scrollRef.current) {
          scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
        }
      });
    }
  }, [filtered.length, expanded, autoScroll, rowVirtualizer]);

  const copyLogs = async () => {
    const text = filtered.map((l) => linePlainText(l)).join("\n");
    if (!text) return;
    await navigator.clipboard.writeText(text);
    toast.success("已复制干净日志到剪贴板");
  };

  const jumpToNextIssue = () => {
    const issueIndices: number[] = [];
    for (let i = 0; i < filtered.length; i++) {
      const lvl = (filtered[i].level || "").toUpperCase();
      if (lvl === "WARNING" || lvl === "ERROR" || lvl === "CRITICAL") {
        issueIndices.push(i);
      }
    }
    if (issueIndices.length === 0) {
      toast.info("当前筛选结果中没有警告或错误");
      return;
    }
    const nextPos = issueIndices.find((idx) => idx > issueCursor) ?? issueIndices[0];
    setIssueCursor(nextPos);
    rowVirtualizer.scrollToIndex(nextPos, { align: "center" });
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
              {issueCount > 0 ? ` · ${issueCount} 条警告/错误` : ""}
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
            <div className="flex flex-wrap items-center gap-2">
              <Input
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                leadingIcon={<Search className="size-3.5" />}
                placeholder="筛选日志（ERROR / MFA / Parakeet）..."
                clearable
                onClear={() => setFilter("")}
                className="flex-1 min-w-[200px]"
              />
              <Button
                variant={onlyIssues ? "tonal" : "outline"}
                size="sm"
                onClick={() => setOnlyIssues((v) => !v)}
                title="仅显示 WARNING / ERROR 日志"
              >
                <AlertTriangle className={cn("size-3.5", onlyIssues ? "text-warn" : "")} />
                仅看警告{issueCount > 0 ? ` (${issueCount})` : ""}
              </Button>
              {issueCount > 0 && !onlyIssues ? (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={jumpToNextIssue}
                  title="定位下一条警告或错误日志"
                >
                  <ArrowDown className="size-3.5 text-warn" />
                  定位警告
                </Button>
              ) : null}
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
              className="h-64 overflow-y-auto rounded-lg border border-line bg-[#0d1016] px-3 py-2.5 font-mono text-[12px] leading-[1.6] text-[#dbe4f0]"
            >
              {filtered.length === 0 ? (
                <div className="py-12 text-center text-xs text-[#6f7c91]">
                  {onlyIssues ? "当前任务暂无警告或错误日志" : "暂无可显示的日志输出"}
                </div>
              ) : (
                <div
                  style={{
                    height: `${rowVirtualizer.getTotalSize()}px`,
                    position: "relative",
                    width: "100%",
                  }}
                >
                  {rowVirtualizer.getVirtualItems().map((vRow) => {
                    const i = vRow.index;
                    const line = filtered[i];
                    if (!line) return null;
                    const lvl = (line.level || "INFO").toUpperCase();
                    const style = levelBadgeStyle(lvl);
                    const shortTime = formatShortTime(line.timestamp);
                    const stage = (line.stage || "").trim();
                    const structured = Boolean(shortTime);
                    const body = structured
                      ? cleanLogText(line.message || line.text || line.raw)
                      : linePlainText(line);

                    return (
                      <div
                        key={vRow.key}
                        data-index={i}
                        data-log-row={i}
                        ref={rowVirtualizer.measureElement}
                        style={{
                          position: "absolute",
                          top: 0,
                          left: 0,
                          width: "100%",
                          transform: `translateY(${vRow.start}px)`,
                        }}
                      >
                        {!structured ? (
                          <div
                            className={cn(
                              "whitespace-pre-wrap break-all py-[1px] rounded px-1.5 -mx-1.5",
                              style.text,
                              issueCursor === i ? "bg-warn/15 ring-1 ring-warn/30" : ""
                            )}
                          >
                            {body}
                          </div>
                        ) : (
                          <div
                            className={cn(
                              "flex items-start gap-2.5 py-[2px] hover:bg-white/[0.035] rounded px-1.5 -mx-1.5",
                              issueCursor === i ? "bg-warn/15 ring-1 ring-warn/30" : ""
                            )}
                          >
                            <span className="w-[58px] shrink-0 text-[11px] text-[#64748b] tabular-nums select-none pt-[1px]">
                              {shortTime}
                            </span>
                            <span
                              className={cn(
                                "shrink-0 inline-flex items-center justify-center rounded border px-1 py-0 text-[10.5px] font-semibold tracking-tight leading-[1.45] w-[42px] select-none mt-[1px]",
                                style.badge
                              )}
                            >
                              {style.label}
                            </span>
                            {stage && stage !== "-" ? (
                              <span className="shrink-0 max-w-[92px] truncate rounded bg-white/[0.06] px-1.5 py-0 text-[10.5px] text-[#c4b5fd] leading-[1.5] select-none mt-[0.5px]">
                                {stage}
                              </span>
                            ) : null}
                            <span className={cn("min-w-0 flex-1 whitespace-pre-wrap break-words", style.text)}>
                              {body}
                            </span>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </Card>
  );
}
