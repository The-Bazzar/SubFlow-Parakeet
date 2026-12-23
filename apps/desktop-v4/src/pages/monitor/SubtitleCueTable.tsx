import * as React from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Play, Replace, Search, StepForward } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { buildQcMap } from "@/lib/subtitleQc";
import { cn, formatCueTimestamp } from "@/lib/utils";
import { useMonitorStore } from "@/stores/useMonitorStore";

interface Props {
  showReplace: boolean;
  onCloseReplace: () => void;
}

export function SubtitleCueTable({ showReplace, onCloseReplace }: Props) {
  const doc = useMonitorStore((s) => s.doc);
  const docLoading = useMonitorStore((s) => s.docLoading);
  const cues = useMonitorStore((s) => s.cues);
  const selectedCueUid = useMonitorStore((s) => s.selectedCueUid);
  const selectionSource = useMonitorStore((s) => s.selectionSource);
  const selectionSeq = useMonitorStore((s) => s.selectionSeq);
  const currentTime = useMonitorStore((s) => s.currentTime);
  const isPlaying = useMonitorStore((s) => s.isPlaying);
  const setSelectedCueUid = useMonitorStore((s) => s.setSelectedCueUid);
  const editCue = useMonitorStore((s) => s.editCue);
  const requestSeek = useMonitorStore((s) => s.requestSeek);
  const playCueRange = useMonitorStore((s) => s.playCueRange);
  const replaceAllInTarget = useMonitorStore((s) => s.replaceAllInTarget);

  const [filterMode, setFilterMode] = React.useState<"all" | "qc" | "dirty" | "coarse">("all");
  const [search, setSearch] = React.useState("");
  const [findTxt, setFindTxt] = React.useState("");
  const [replaceTxt, setReplaceTxt] = React.useState("");
  const [followPlayhead, setFollowPlayhead] = React.useState(true);

  const parentRef = React.useRef<HTMLDivElement | null>(null);

  const cueNumberByUid = React.useMemo(() => {
    const m = new Map<string, number>();
    for (let i = 0; i < cues.length; i++) m.set(cues[i].uid, i + 1);
    return m;
  }, [cues]);

  const qcByUid = React.useMemo(() => buildQcMap(cues), [cues]);
  const qcIssueCount = React.useMemo(() => {
    let n = 0;
    for (const m of qcByUid.values()) {
      if (m.hasIssue) n++;
    }
    return n;
  }, [qcByUid]);

  const filteredCues = React.useMemo(() => {
    const q = search.trim().toLowerCase();
    return cues.filter((c) => {
      if (filterMode === "qc" && !qcByUid.get(c.uid)?.hasIssue) return false;
      if (filterMode === "dirty" && c.zh === c.origZh && c.start === c.origStart && c.end === c.origEnd) {
        return false;
      }
      if (filterMode === "coarse" && !c.coarse) return false;
      if (!q) return true;
      return c.zh.toLowerCase().includes(q) || c.en.toLowerCase().includes(q);
    });
  }, [cues, filterMode, search, qcByUid]);

  const matchCount = React.useMemo(() => {
    if (!findTxt) return 0;
    const low = findTxt.toLowerCase();
    let n = 0;
    for (const c of cues) {
      if (c.zh.toLowerCase().includes(low)) n++;
    }
    return n;
  }, [cues, findTxt]);

  const dirtyCount = React.useMemo(
    () => cues.filter((c) => c.zh !== c.origZh || c.start !== c.origStart || c.end !== c.origEnd).length,
    [cues]
  );
  const coarseCount = React.useMemo(() => cues.filter((c) => c.coarse).length, [cues]);

  const rowVirtualizer = useVirtualizer({
    count: filteredCues.length,
    getScrollElement: () => parentRef.current,
    getItemKey: (index) => filteredCues[index]?.uid ?? index,
    estimateSize: () => 82,
    overscan: 8,
  });

  // Reset scroll position to top cleanly when switching filter mode or search query
  React.useEffect(() => {
    if (parentRef.current) {
      parentRef.current.scrollTop = 0;
    }
  }, [filterMode, search]);

  // Auto-scroll virtual list to follow active cue while playing
  const activeIdx = React.useMemo(() => {
    if (!isPlaying || !followPlayhead) return -1;
    return filteredCues.findIndex((c) => currentTime >= c.start && currentTime <= c.end);
  }, [filteredCues, currentTime, isPlaying, followPlayhead]);

  React.useEffect(() => {
    if (activeIdx >= 0) {
      rowVirtualizer.scrollToIndex(activeIdx, { align: "auto" });
    }
  }, [activeIdx, rowVirtualizer]);

  // Scroll cue table to center the cue when the user selects a block in WaveformTimeline
  const lastTimelineSeqRef = React.useRef(selectionSeq);
  React.useEffect(() => {
    if (selectionSeq === lastTimelineSeqRef.current) return;
    lastTimelineSeqRef.current = selectionSeq;
    if (selectionSource !== "timeline" || !selectedCueUid) return;
    const idx = filteredCues.findIndex((c) => c.uid === selectedCueUid);
    if (idx >= 0) {
      rowVirtualizer.scrollToIndex(idx, { align: "center" });
    }
  }, [selectionSeq, selectionSource, selectedCueUid, filteredCues, rowVirtualizer]);

  const focusCueByIndex = React.useCallback(
    (nextIndex: number) => {
      if (nextIndex < 0 || nextIndex >= filteredCues.length) return;
      const target = filteredCues[nextIndex];
      setSelectedCueUid(target.uid, "list");
      rowVirtualizer.scrollToIndex(nextIndex, { align: "auto" });
      requestAnimationFrame(() => {
        const el = parentRef.current?.querySelector<HTMLTextAreaElement>(
          `textarea[data-cue-uid="${CSS.escape(target.uid)}"]`
        );
        el?.focus();
      });
    },
    [filteredCues, rowVirtualizer, setSelectedCueUid]
  );

  const editable = Boolean(doc?.editable);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-xl border border-line bg-surface">
      {/* Compact Filter & Search Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-canvas/60 px-3 py-1.5 shrink-0">
        <div className="flex items-center gap-2 flex-1 min-w-[200px]">
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            leadingIcon={<Search className="size-3.5" />}
            placeholder="搜索双语字幕原文或译文..."
            clearable
            onClear={() => setSearch("")}
            className="max-w-xs"
          />
          <SegmentedControl
            id="cue-filter"
            size="sm"
            value={filterMode}
            onChange={(k) => setFilterMode(k as "all" | "qc" | "dirty" | "coarse")}
            items={[
              { key: "all", label: "全部", badge: cues.length },
              { key: "qc", label: "质检", badge: qcIssueCount },
              { key: "dirty", label: "已改", badge: dirtyCount },
              { key: "coarse", label: "粗轴", badge: coarseCount },
            ]}
          />
        </div>

        <button
          type="button"
          onClick={() => setFollowPlayhead((f) => !f)}
          className={cn(
            "rounded-md border px-2 py-1 text-xs transition-colors cursor-pointer shrink-0",
            followPlayhead
              ? "border-accent/35 bg-accent-soft text-accent-ink font-medium"
              : "border-line bg-surface text-ink-muted hover:text-ink"
          )}
        >
          播放跟随：{followPlayhead ? "开" : "关"}
        </button>
      </div>

      {/* Collapsible Find & Replace Bar (Ctrl+H) */}
      {showReplace ? (
        <div className="flex flex-wrap items-center gap-2 border-b border-line bg-accent-soft/35 px-3 py-2 shrink-0">
          <Replace className="size-3.5 text-accent shrink-0" />
          <Input
            value={findTxt}
            onChange={(e) => setFindTxt(e.target.value)}
            placeholder="查找译文..."
            clearable
            onClear={() => setFindTxt("")}
            className="w-44"
          />
          <Input
            value={replaceTxt}
            onChange={(e) => setReplaceTxt(e.target.value)}
            placeholder="替换为..."
            clearable
            onClear={() => setReplaceTxt("")}
            className="w-44"
          />
          {findTxt ? (
            <span className="font-mono text-[11px] text-ink-muted tabular-nums">
              命中 {matchCount} 条
            </span>
          ) : null}
          <Button
            variant="primary"
            size="xs"
            disabled={!editable || !findTxt || matchCount === 0}
            onClick={() => {
              const count = replaceAllInTarget(findTxt, replaceTxt);
              toast.success(
                count > 0 ? `已批量替换 ${count} 条字幕（按 Ctrl+Z 可整批撤销）` : "未找到匹配项"
              );
            }}
          >
            全部替换
          </Button>
          <Button variant="ghost" size="xs" onClick={onCloseReplace}>
            收起
          </Button>
        </div>
      ) : null}

      {/* Virtualized Cue List */}
      <div ref={parentRef} className="min-h-0 flex-1 overflow-y-auto">
        {docLoading ? (
          <div className="py-16 text-center text-xs text-ink-subtle">正在加载双语字幕...</div>
        ) : filteredCues.length === 0 ? (
          <div className="py-16 text-center text-xs text-ink-subtle">当前筛选条件下没有字幕条目</div>
        ) : (
          <div style={{ height: `${rowVirtualizer.getTotalSize()}px`, position: "relative", width: "100%" }}>
            {rowVirtualizer.getVirtualItems().map((vRow) => {
              const cue = filteredCues[vRow.index];
              const isSelected = cue.uid === selectedCueUid;
              const isActiveNow = currentTime >= cue.start && currentTime <= cue.end;
              const isDirty = cue.zh !== cue.origZh || cue.start !== cue.origStart || cue.end !== cue.origEnd;
              const qc = qcByUid.get(cue.uid);
              const lineCount = Math.max(1, Math.min(3, cue.zh.split("\n").length));

              return (
                <div
                  key={cue.uid}
                  data-index={vRow.index}
                  ref={rowVirtualizer.measureElement}
                  style={{
                    position: "absolute",
                    top: 0,
                    left: 0,
                    width: "100%",
                    transform: `translateY(${vRow.start}px)`,
                  }}
                  onClick={() => setSelectedCueUid(cue.uid, "list")}
                  className={cn(
                    "flex items-start gap-3 border-b border-line/70 px-3 py-2 transition-colors",
                    isSelected
                      ? "bg-accent-soft/70"
                      : isActiveNow
                        ? "bg-accent-soft/35"
                        : "hover:bg-subtle/45"
                  )}
                >
                  {/* Cue Index, QC Metrics & Accurate Timecode Seek Chip */}
                  <div className="flex w-40 shrink-0 flex-col gap-1 pt-0.5">
                    <div className="flex flex-wrap items-center gap-1">
                      <span className="font-mono text-[11px] font-semibold text-ink-subtle tabular-nums">
                        #{cueNumberByUid.get(cue.uid) ?? vRow.index + 1}
                      </span>
                      {isDirty ? <span className="size-1.5 rounded-full bg-warn" title="已修改未保存" /> : null}
                      {qc ? (
                        <span
                          data-cue-cps="true"
                          title={`时长 ${qc.durationSec.toFixed(2)}s · ${qc.zhChars} 字 · 读速 ${qc.cps} 字/秒`}
                          className={cn(
                            "font-mono text-[10px] tabular-nums",
                            qc.hasIssue ? "text-warn font-medium" : "text-ink-subtle"
                          )}
                        >
                          {qc.durationSec.toFixed(1)}s·{Math.round(qc.cps)}字/s
                        </span>
                      ) : null}
                      {cue.coarse ? <Badge tone="warn" className="text-[9.5px] px-1 py-0">粗轴</Badge> : null}
                    </div>
                    <div className="flex items-center gap-1">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedCueUid(cue.uid, "list");
                          requestSeek(cue.start, true);
                        }}
                        title={`点击跳至 ${formatCueTimestamp(cue.start)} 并连续播放`}
                        className="inline-flex items-center gap-1 rounded bg-subtle px-1.5 py-0.5 font-mono text-[10.5px] text-ink-muted hover:bg-accent-soft hover:text-accent-ink transition-colors cursor-pointer tabular-nums w-fit"
                      >
                        <Play className="size-2.5 fill-current shrink-0" />
                        <span>
                          {formatCueTimestamp(cue.start)}–{formatCueTimestamp(cue.end)}
                        </span>
                      </button>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          playCueRange(cue.uid, cue.start, cue.end, false);
                        }}
                        title="单句试听此条字幕（播完自动停）"
                        className="inline-flex size-5 items-center justify-center rounded bg-subtle/70 text-ink-subtle hover:bg-accent-soft hover:text-accent-ink transition-colors cursor-pointer shrink-0"
                      >
                        <StepForward className="size-2.5" />
                      </button>
                    </div>
                    {qc && qc.flags.length > 0 ? (
                      <div className="flex flex-wrap gap-1">
                        {qc.flags.slice(0, 2).map((fl) => (
                          <Badge
                            key={fl.code}
                            tone={fl.severity === "danger" ? "danger" : "warn"}
                            className="text-[9.5px] px-1 py-0"
                          >
                            {fl.label}
                          </Badge>
                        ))}
                      </div>
                    ) : null}
                  </div>

                  {/* Bilingual Source + Editable Target (supports multiline & Enter jump) */}
                  <div className="min-w-0 flex-1 flex flex-col gap-1">
                    <div
                      title={cue.en}
                      className={cn(
                        "text-[12px] leading-snug text-ink-muted select-text break-words",
                        isSelected ? "" : "line-clamp-2"
                      )}
                    >
                      {cue.en}
                    </div>
                    <textarea
                      rows={lineCount}
                      data-cue-input="true"
                      data-cue-uid={cue.uid}
                      value={cue.zh}
                      disabled={!editable}
                      title={editable ? "Enter 跳至下一句 · Shift+Enter 换行 · Ctrl+Z 撤销" : "只读模式"}
                      onFocus={() => setSelectedCueUid(cue.uid, "list")}
                      onChange={(e) => editCue(cue.uid, { zh: e.target.value })}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                          e.preventDefault();
                          focusCueByIndex(vRow.index + 1);
                        }
                      }}
                      className={cn(
                        "min-h-[30px] w-full resize-none rounded-md border bg-surface px-2.5 py-1 text-[13.5px] font-medium leading-snug text-ink outline-none transition-colors",
                        isSelected
                          ? "border-accent/45 focus:border-accent focus:ring-2 focus:ring-accent/20"
                          : "border-transparent hover:border-line-strong focus:border-accent",
                        !editable ? "opacity-75 cursor-default" : ""
                      )}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
