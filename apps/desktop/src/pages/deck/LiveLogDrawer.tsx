import * as React from "react";
import { AnimatePresence, motion } from "framer-motion";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  AlertTriangle,
  ArrowDown,
  ChevronDown,
  Copy,
  RefreshCw,
  Search,
  Terminal,
  WrapText,
} from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import type { LogLine } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

// Strip ANSI CSI/OSC escapes and stray C0 control bytes without triggering lint rules.
const ESC = String.fromCharCode(27);
const BEL = String.fromCharCode(7);
const ANSI_ESCAPE_RE = new RegExp(`${ESC}(?:\\[[0-9;?]*[A-Za-z]|\\][^${BEL}${ESC}]*(?:${BEL}|${ESC}\\\\))`, "g");
const C0_CONTROL_RE = new RegExp(
  `[${String.fromCharCode(0)}-${String.fromCharCode(8)}${String.fromCharCode(11)}${String.fromCharCode(12)}${String.fromCharCode(14)}-${String.fromCharCode(31)}${String.fromCharCode(127)}]`,
  "g"
);

// Detect tqdm / yt-dlp carriage-return progress frames so consecutive ticks collapse cleanly
const PROGRESS_TICK_RE = /^(?:\s*\d{1,3}%\|.*\|.*|\s*\[download\]\s+\d{1,3}(?:\.\d+)?%\s+of\b.*)$/;
const INTERNAL_MARKER_RE = /^OUTPUT_[A-Z0-9_]+=/;
const EMPTY_LOG_LINES: LogLine[] = [];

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

interface NormalizedLogRow {
  key: string;
  index: number;
  level: string;
  shortTime: string;
  stage: string;
  structured: boolean;
  body: string;
  plain: string;
  muted: boolean;
}

/**
 * Infer real severity for unstructured subprocess output (e.g. Python tracebacks, stderr errors)
 * so errors never hide behind default blue INFO badges.
 */
function inferEffectiveLevel(line: LogLine, body: string, structured: boolean): string {
  const explicit = (line.level || "").toUpperCase();
  if (structured && explicit) return explicit;
  if (explicit && explicit !== "INFO") return explicit;
  if (
    /^(?:traceback\b|error[:\s]|fatal[:\s]|critical[:\s]|runtimeerror:|valueerror:|oserror:|filenotfounderror:|exception:)/i.test(
      body
    ) ||
    /\berror:\s/i.test(body)
  ) {
    return "ERROR";
  }
  if (/^(?:warning[:\s]|warn[:\s]|\[warn\])/i.test(body)) {
    return "WARNING";
  }
  return explicit || "INFO";
}

function levelStyle(
  level: string,
  muted: boolean
): { label: string; badge: string; text: string } {
  if (muted) {
    return {
      label: "PROG",
      badge: "bg-subtle text-ink-subtle border-line",
      text: "text-ink-subtle",
    };
  }
  switch (level) {
    case "ERROR":
    case "CRITICAL":
      return {
        label: level === "CRITICAL" ? "CRIT" : "ERR",
        badge: "bg-danger-soft text-danger border-danger/35",
        text: "text-danger",
      };
    case "WARNING":
      return {
        label: "WARN",
        badge: "bg-warn-soft text-warn border-warn/35",
        text: "text-warn",
      };
    case "SUCCESS":
      return {
        label: "OK",
        badge: "bg-ok-soft text-ok border-ok/35",
        text: "text-ok",
      };
    case "DEBUG":
    case "TRACE":
      return {
        label: level === "TRACE" ? "TRC" : "DBG",
        badge: "bg-subtle text-ink-subtle border-line",
        text: "text-ink-subtle",
      };
    default:
      return {
        label: "INFO",
        badge: "bg-accent-soft text-accent-ink border-accent/25",
        text: "text-ink",
      };
  }
}

export function LiveLogDrawer({
  expanded,
  onToggle,
  embedded = false,
}: {
  expanded: boolean;
  onToggle: () => void;
  embedded?: boolean;
}) {
  const selectedJobId = useWorkbenchStore((s) => s.selectedJobId);
  const activeTab = useWorkbenchStore((s) => s.activeTab);
  const rawLinesFromStore = useWorkbenchStore((s) => (s.selectedJobId ? s.logsByJob[s.selectedJobId] : undefined));
  const rawTotalFromStore = useWorkbenchStore((s) => (s.selectedJobId ? s.logTotalsByJob[s.selectedJobId] ?? 0 : 0));
  const selectJob = useWorkbenchStore((s) => s.selectJob);
  const autoScroll = useWorkbenchStore((s) => s.settings?.auto_scroll_logs ?? true);
  const updateSettings = useWorkbenchStore((s) => s.updateSettings);

  const [filter, setFilter] = React.useState("");
  const [onlyIssues, setOnlyIssues] = React.useState(false);
  const [softWrap, setSoftWrap] = React.useState(true);
  const [issueCursor, setIssueCursor] = React.useState(-1);
  const [pinnedToBottom, setPinnedToBottom] = React.useState(true);

  const scrollRef = React.useRef<HTMLDivElement | null>(null);
  const pinnedToBottomRef = React.useRef<boolean>(true);
  const lastWidthRef = React.useRef<number>(0);
  const lastHeightRef = React.useRef<number>(0);
  const lastScrollTopRef = React.useRef<number>(0);
  const programmaticScrollRef = React.useRef<boolean>(false);

  React.useEffect(() => {
    pinnedToBottomRef.current = pinnedToBottom;
  }, [pinnedToBottom]);

  const rawLines = rawLinesFromStore || EMPTY_LOG_LINES;
  const totalCount = Math.max(rawLines.length, rawTotalFromStore);
  const isTailWindow = totalCount > rawLines.length;

  // Normalize raw stream: drop empty lines, collapse consecutive tqdm/yt-dlp progress redraws, infer unstructured errors
  const normalizedRows = React.useMemo<NormalizedLogRow[]>(() => {
    const out: NormalizedLogRow[] = [];
    for (let i = 0; i < rawLines.length; i++) {
      const line = rawLines[i];
      const shortTime = formatShortTime(line.timestamp);
      const structured = Boolean(shortTime);
      const body = structured
        ? cleanLogText(line.message || line.text || line.raw)
        : linePlainText(line);
      if (!body.trim()) continue;

      const isProgressTick = !structured && PROGRESS_TICK_RE.test(body);
      const isInternalMarker = !structured && INTERNAL_MARKER_RE.test(body);
      const stage = (line.stage || "").trim();
      const level = inferEffectiveLevel(line, body, structured);
      const row: NormalizedLogRow = {
        key: line.index !== undefined ? `${selectedJobId}-${line.index}` : `${selectedJobId}-i-${i}`,
        index: line.index ?? i,
        level,
        shortTime,
        stage,
        structured,
        body,
        plain: linePlainText(line),
        muted: isProgressTick || isInternalMarker,
      };

      // Collapse back-to-back carriage-return progress frames so only the freshest frame stays visible
      if (isProgressTick && out.length > 0 && out[out.length - 1].muted && !out[out.length - 1].structured) {
        out[out.length - 1] = row;
      } else {
        out.push(row);
      }
    }
    return out;
  }, [rawLines, selectedJobId]);

  const issueCount = React.useMemo(
    () =>
      normalizedRows.reduce((acc, r) => {
        return acc + (r.level === "WARNING" || r.level === "ERROR" || r.level === "CRITICAL" ? 1 : 0);
      }, 0),
    [normalizedRows]
  );

  const filtered = React.useMemo(() => {
    const q = filter.trim().toLowerCase();
    return normalizedRows.filter((r) => {
      if (onlyIssues) {
        if (r.level !== "WARNING" && r.level !== "ERROR" && r.level !== "CRITICAL") return false;
      }
      if (!q) return true;
      return r.plain.toLowerCase().includes(q) || r.stage.toLowerCase().includes(q);
    });
  }, [normalizedRows, filter, onlyIssues]);

  // Reset highlight and scroll pin cleanly whenever job or filter changes
  React.useEffect(() => {
    setIssueCursor(-1);
    setPinnedToBottom(true);
  }, [selectedJobId, onlyIssues]);

  // Ensure logs are fetched when opened and cache is empty
  React.useEffect(() => {
    if ((expanded || embedded) && selectedJobId && rawLines.length === 0) {
      void selectJob(selectedJobId);
    }
  }, [expanded, embedded, selectedJobId, rawLines.length, selectJob]);

  const rowVirtualizer = useVirtualizer({
    count: filtered.length,
    getScrollElement: () => scrollRef.current,
    getItemKey: (index) => filtered[index]?.key ?? `${selectedJobId}-${index}`,
    estimateSize: (index) => {
      if (!softWrap) return 24;
      const row = filtered[index];
      if (!row) return 24;
      const containerW = lastWidthRef.current || 640;
      const textBudgetPx = Math.max(160, containerW - (row.structured ? 205 : 24));
      const charsPerLine = Math.max(24, Math.floor(textBudgetPx / 7.4));
      const estLines = Math.max(1, Math.ceil(row.body.length / charsPerLine));
      return estLines * 20 + 6;
    },
    overscan: 16,
  });

  const scrollToEndSafely = React.useCallback(() => {
    const el = scrollRef.current;
    if (!el || filtered.length === 0) return;
    programmaticScrollRef.current = true;
    rowVirtualizer.scrollToIndex(filtered.length - 1, { align: "end" });
    requestAnimationFrame(() => {
      if (scrollRef.current) {
        scrollRef.current.scrollTop = scrollRef.current.scrollHeight;
      }
      requestAnimationFrame(() => {
        programmaticScrollRef.current = false;
      });
    });
  }, [filtered.length, rowVirtualizer]);

  const jumpToBottom = React.useCallback(() => {
    setPinnedToBottom(true);
    scrollToEndSafely();
  }, [scrollToEndSafely]);

  // Re-measure cleanly on width change (debounced to prevent ResizeObserver loop warnings)
  // or when returning from keep-alive `display: none` (height 0 -> positive).
  React.useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    lastWidthRef.current = el.clientWidth;
    lastHeightRef.current = el.clientHeight;
    if (typeof ResizeObserver === "undefined") return;
    let rafId = 0;
    let timerId = 0;
    const applyResize = (becameVisible: boolean) => {
      cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => {
        rowVirtualizer.measure();
        if (filtered.length > 0) {
          if (autoScroll && pinnedToBottomRef.current) {
            scrollToEndSafely();
          } else if (becameVisible && scrollRef.current && lastScrollTopRef.current > 0) {
            programmaticScrollRef.current = true;
            scrollRef.current.scrollTop = lastScrollTopRef.current;
            requestAnimationFrame(() => {
              programmaticScrollRef.current = false;
            });
          }
        }
      });
    };
    const ro = new ResizeObserver((entries) => {
      const rect = entries[0]?.contentRect;
      const w = Math.round(rect?.width ?? el.clientWidth);
      const h = Math.round(rect?.height ?? el.clientHeight);
      const becameVisible = lastHeightRef.current === 0 && h > 0;
      const widthChanged = w > 40 && Math.abs(w - lastWidthRef.current) > 4;
      lastHeightRef.current = h;
      if (w > 40) lastWidthRef.current = w;
      if (becameVisible) {
        window.clearTimeout(timerId);
        applyResize(true);
      } else if (widthChanged) {
        window.clearTimeout(timerId);
        timerId = window.setTimeout(() => applyResize(false), 90);
      }
    });
    ro.observe(el);
    return () => {
      window.clearTimeout(timerId);
      cancelAnimationFrame(rafId);
      ro.disconnect();
    };
  }, [rowVirtualizer, autoScroll, filtered.length, scrollToEndSafely]);

  // Explicitly restore virtualizer scroll position when Deck tab or embedded console panel becomes visible
  React.useEffect(() => {
    if (activeTab !== "deck" || !expanded || filtered.length === 0) return;
    const rafId = requestAnimationFrame(() => {
      rowVirtualizer.measure();
      if (autoScroll && pinnedToBottomRef.current) {
        scrollToEndSafely();
      } else if (scrollRef.current) {
        programmaticScrollRef.current = true;
        scrollRef.current.scrollTop = lastScrollTopRef.current;
        requestAnimationFrame(() => {
          programmaticScrollRef.current = false;
        });
      }
    });
    return () => cancelAnimationFrame(rafId);
  }, [activeTab, expanded, embedded, filtered.length, autoScroll, rowVirtualizer, scrollToEndSafely]);

  React.useEffect(() => {
    rowVirtualizer.measure();
  }, [softWrap, rowVirtualizer]);

  // Auto-follow bottom on new incoming log lines AND when wrapped tail rows finish dynamic height measurement
  const totalVirtualSize = rowVirtualizer.getTotalSize();
  React.useEffect(() => {
    if (!expanded && !embedded) return;
    if (autoScroll && pinnedToBottom && filtered.length > 0) {
      scrollToEndSafely();
    }
  }, [filtered.length, selectedJobId, expanded, embedded, autoScroll, pinnedToBottom, totalVirtualSize, scrollToEndSafely]);

  const handleViewportScroll = React.useCallback(() => {
    if (programmaticScrollRef.current) return;
    const el = scrollRef.current;
    if (!el || el.clientHeight === 0) return;
    lastScrollTopRef.current = el.scrollTop;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    const nearBottom = distanceFromBottom <= 44;
    setPinnedToBottom((prev) => (prev === nearBottom ? prev : nearBottom));
  }, []);

  const copyLogs = async () => {
    const text = filtered.map((r) => r.plain).join("\n");
    if (!text) return;
    await navigator.clipboard.writeText(text);
    toast.success("已复制干净日志到剪贴板");
  };

  const jumpToNextIssue = () => {
    const issueIndices: number[] = [];
    for (let i = 0; i < filtered.length; i++) {
      const lvl = filtered[i].level;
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
    setPinnedToBottom(false);
    programmaticScrollRef.current = true;
    rowVirtualizer.scrollToIndex(nextPos, { align: "center" });
    requestAnimationFrame(() => {
      programmaticScrollRef.current = false;
    });
  };

  const body = (
    <div
      className={cn(
        "flex flex-col gap-2.5",
        embedded ? "min-h-0 flex-1 px-4 py-3" : "border-t border-line p-3.5"
      )}
    >
      {/* Clean Single-Row Console Toolbar */}
      <div className="flex flex-wrap items-center gap-1.5 shrink-0">
        <Input
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          leadingIcon={<Search className="size-3.5" />}
          placeholder="搜索日志关键字、阶段或报错..."
          clearable
          onClear={() => setFilter("")}
          className="flex-1 min-w-[180px]"
        />
        <Button
          variant={onlyIssues ? "tonal" : "outline"}
          size="xs"
          onClick={() => setOnlyIssues((v) => !v)}
          title="仅显示 WARNING / ERROR 日志"
        >
          <AlertTriangle className={cn("size-3.5", onlyIssues ? "text-warn" : "")} />
          警告{issueCount > 0 ? ` (${issueCount})` : ""}
        </Button>
        {issueCount > 0 && !onlyIssues ? (
          <Button variant="outline" size="xs" onClick={jumpToNextIssue} title="定位下一条警告或错误">
            <ArrowDown className="size-3.5 text-warn" />
            定位
          </Button>
        ) : null}
        <Button
          variant={softWrap ? "tonal" : "outline"}
          size="iconSm"
          onClick={() => setSoftWrap((v) => !v)}
          title={softWrap ? "当前自动换行（点击切换单行横滚）" : "当前单行横滚（点击开启自动换行）"}
        >
          <WrapText className="size-3.5" />
        </Button>
        <Button
          variant="ghost"
          size="iconSm"
          disabled={!selectedJobId}
          onClick={() => selectedJobId && void selectJob(selectedJobId)}
          title="重新拉取最新日志"
        >
          <RefreshCw className="size-3.5" />
        </Button>
        <Button variant="ghost" size="iconSm" onClick={() => void copyLogs()} title="复制当前日志">
          <Copy className="size-3.5" />
        </Button>
        {embedded ? (
          <label
            title="新日志到来时自动滚到底部（向上翻看历史时自动暂停）"
            className="ml-1 inline-flex items-center gap-1.5 text-[11.5px] text-ink-muted cursor-pointer select-none whitespace-nowrap"
          >
            <Switch checked={autoScroll} onCheckedChange={(c) => void updateSettings({ auto_scroll_logs: c }, true)} />
            <span>自动滚屏</span>
          </label>
        ) : null}
      </div>

      {/* Theme-Harmonized Adaptive Log Viewport */}
      <div className={cn("relative flex flex-col overflow-hidden rounded-xl border border-line bg-console shadow-[inset_0_1px_4px_rgba(12,19,34,0.06)] dark:shadow-[inset_0_2px_8px_rgba(0,0,0,0.42)]", embedded ? "min-h-0 flex-1" : "h-64")}>
        {isTailWindow ? (
          <div className="flex h-6 shrink-0 items-center justify-between border-b border-line/70 bg-surface/55 px-3 font-mono text-[10.5px] text-ink-subtle select-none">
            <span>仅展示末尾 {rawLines.length} 行（总计 {totalCount} 行）</span>
            <span>已自动折叠连续进度帧</span>
          </div>
        ) : null}
        <div
          ref={scrollRef}
          onScroll={handleViewportScroll}
          className={cn(
            "min-h-0 flex-1 w-full overflow-y-auto px-3 py-2.5 font-mono text-[12px] leading-[1.6] text-ink",
            softWrap ? "overflow-x-hidden" : "overflow-x-auto"
          )}
        >
          {filtered.length === 0 ? (
            <div className="flex h-full items-center justify-center text-xs text-ink-subtle">
              {onlyIssues ? "当前任务暂无警告或错误日志" : "暂无可显示的日志输出"}
            </div>
          ) : (
            <div
              style={{
                height: `${rowVirtualizer.getTotalSize()}px`,
                position: "relative",
                width: softWrap ? "100%" : "max-content",
                minWidth: "100%",
              }}
            >
              {rowVirtualizer.getVirtualItems().map((vRow) => {
                const i = vRow.index;
                const row = filtered[i];
                if (!row) return null;
                const style = levelStyle(row.level, row.muted);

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
                      width: softWrap ? "100%" : "max-content",
                      minWidth: "100%",
                      transform: `translateY(${vRow.start}px)`,
                    }}
                  >
                    {!row.structured ? (
                      <div
                        className={cn(
                          "rounded px-1.5 py-[2px] -mx-1.5 hover:bg-subtle/75",
                          softWrap ? "whitespace-pre-wrap break-words" : "whitespace-pre",
                          style.text,
                          issueCursor === i ? "bg-warn-soft/80 ring-1 ring-warn/40" : ""
                        )}
                      >
                        {row.body}
                      </div>
                    ) : (
                      <div
                        className={cn(
                          "flex items-start gap-2 rounded px-1.5 py-[2px] -mx-1.5 hover:bg-subtle/75",
                          issueCursor === i ? "bg-warn-soft/80 ring-1 ring-warn/40" : ""
                        )}
                      >
                        <span className="w-[56px] shrink-0 text-[11px] text-ink-subtle tabular-nums select-none pt-[1px]">
                          {row.shortTime}
                        </span>
                        <span
                          className={cn(
                            "shrink-0 inline-flex items-center justify-center rounded border px-1 py-0 text-[10px] font-semibold tracking-tight leading-[1.45] w-[40px] select-none mt-[1px]",
                            style.badge
                          )}
                        >
                          {style.label}
                        </span>
                        {row.stage && row.stage !== "-" ? (
                          <span className="shrink-0 max-w-[112px] truncate rounded bg-subtle px-1.5 py-0 text-[10.5px] font-medium text-ink-muted leading-[1.55] select-none mt-[0.5px]">
                            {row.stage}
                          </span>
                        ) : null}
                        <span
                          className={cn(
                            "min-w-0 flex-1",
                            softWrap ? "whitespace-pre-wrap break-words" : "whitespace-pre",
                            style.text
                          )}
                        >
                          {row.body}
                        </span>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* Floating Liquid Glass "Back to Bottom" pill when user scrolls up */}
        <AnimatePresence>
          {!pinnedToBottom && filtered.length > 0 ? (
            <motion.button
              key="back-to-bottom-pill"
              type="button"
              initial={{ opacity: 0, y: 8, scale: 0.94 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: 6, scale: 0.94 }}
              transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
              onClick={jumpToBottom}
              className="sf-glass-overlay absolute bottom-3 right-3.5 inline-flex h-7 items-center gap-1.5 rounded-full border border-accent/35 px-3 text-[11.5px] font-medium text-ink shadow-[var(--shadow-popover)] hover:border-accent/55 transition-colors cursor-pointer"
            >
              <ArrowDown className="size-3 text-accent" />
              <span>回到底部</span>
            </motion.button>
          ) : null}
        </AnimatePresence>
      </div>
    </div>
  );

  if (embedded) return body;

  return (
    <Card className="overflow-hidden">
      <div
        onClick={onToggle}
        className="flex items-center justify-between gap-3 px-4 py-3 hover:bg-subtle/55 transition-colors cursor-pointer select-none"
      >
        <div className="flex items-center gap-3 min-w-0">
          <div className="flex size-8 items-center justify-center rounded-xl bg-subtle text-ink-muted">
            <Terminal className="size-4" />
          </div>
          <span className="text-[13.5px] font-medium text-ink">实时运行日志</span>
          {selectedJobId ? (
            <span className="truncate font-mono text-xs text-ink-subtle">
              任务 {selectedJobId.slice(0, 10)} · {isTailWindow ? `末尾 ${rawLines.length}/${totalCount}` : `${rawLines.length}`} 行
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
        <div>{body}</div>
      </div>
    </Card>
  );
}
