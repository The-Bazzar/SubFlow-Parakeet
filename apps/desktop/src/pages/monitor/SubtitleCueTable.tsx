import * as React from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { AlertTriangle, Play, Replace, RotateCcw, Search, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { getPlatform } from "@/lib/platform";
import { buildQcMap, type CueQcMetrics } from "@/lib/subtitleQc";
import { cn, formatCueTimestamp } from "@/lib/utils";
import { isCueDirty, isCueEnglishCleaned, useMonitorStore, type CueRow as CueItem } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

interface Props {
  showReplace: boolean;
  onCloseReplace: () => void;
}

/**
 * Zero-collapse CSS Grid mirror auto-grow textarea.
 * Eliminates the `height: 0px -> scrollHeight` virtualizer jump bug (#3) completely.
 */
function AutoGrowTextarea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const { value, className, style, ...rest } = props;
  const textValue = String(value ?? "");

  return (
    <div className="grid w-full">
      <div
        aria-hidden="true"
        className={cn(
          className,
          "col-start-1 row-start-1 invisible pointer-events-none whitespace-pre-wrap break-words"
        )}
      >
        {textValue.endsWith("\n") ? `${textValue} ` : textValue || " "}
      </div>
      <textarea
        rows={1}
        value={value}
        style={{ overflow: "hidden", ...style }}
        className={cn(className, "col-start-1 row-start-1")}
        {...rest}
      />
    </div>
  );
}

interface CueRowProps {
  cue: CueItem;
  rowIndex: number;
  cueNumber: number;
  startY: number;
  isSelected: boolean;
  editable: boolean;
  hasPrimaryVideo: boolean;
  qc?: CueQcMetrics;
  measureElement: (node: HTMLElement | null) => void;
  onSelect: (uid: string) => void;
  onFocusCue: (uid: string) => void;
  onEdit: (uid: string, patch: { zh?: string; displayEn?: string }) => void;
  onResetDisplayEn: (uid: string) => void;
  onOpenPlayer: (uid: string, startSec: number) => void;
  onFocusByIndex: (nextIndex: number, field: "zh" | "en") => void;
}

const CueRow = React.memo(function CueRow({
  cue,
  rowIndex,
  cueNumber,
  startY,
  isSelected,
  editable,
  hasPrimaryVideo,
  qc,
  measureElement,
  onSelect,
  onFocusCue,
  onEdit,
  onResetDisplayEn,
  onOpenPlayer,
  onFocusByIndex,
}: CueRowProps) {
  const dirty = isCueDirty(cue);
  const enCleaned = isCueEnglishCleaned(cue);

  return (
    <div
      data-index={rowIndex}
      ref={measureElement}
      style={{
        position: "absolute",
        top: 0,
        left: 0,
        width: "100%",
        transform: `translate3d(0, ${startY}px, 0)`,
      }}
      onClick={() => onSelect(cue.uid)}
      className={cn(
        "group relative flex items-start gap-5 border-b border-line/65 px-5 py-3 transition-colors",
        isSelected ? "bg-accent-soft/45" : "hover:bg-subtle/40"
      )}
    >
      {isSelected ? (
        <span className="absolute left-0 top-1.5 bottom-1.5 w-[3px] rounded-r bg-accent shadow-[0_0_8px_var(--accent-glow)]" />
      ) : null}

      {/* Column 1: Index, Timecode Launcher & QC Badges */}
      <div className="flex w-44 shrink-0 flex-col gap-1.5 pt-0.5">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="font-mono text-[11.5px] font-semibold text-ink-subtle tabular-nums">
            #{cueNumber}
          </span>
          {dirty ? (
            <span
              className="size-1.5 rounded-full bg-warn shadow-[0_0_6px_rgba(251,191,36,0.55)]"
              title="已修改未保存"
            />
          ) : null}
          {qc ? (
            <span
              data-cue-cps="true"
              title={`时长 ${qc.durationSec.toFixed(2)}s · ${qc.zhChars} 字 · 读速 ${qc.cps} 字/秒`}
              className={cn(
                "font-mono text-[11px] tabular-nums",
                qc.hasIssue ? "text-warn font-medium" : "text-ink-subtle"
              )}
            >
              {qc.durationSec.toFixed(1)}s · {Math.round(qc.cps)}字/s
            </span>
          ) : null}
          {cue.coarse ? (
            <Badge tone="warn" className="text-[10.5px] px-1.5 py-0">
              粗轴
            </Badge>
          ) : null}
        </div>

        <button
          type="button"
          disabled={!hasPrimaryVideo}
          onClick={(e) => {
            e.stopPropagation();
            onOpenPlayer(cue.uid, cue.start);
          }}
          title={
            hasPrimaryVideo
              ? `点击用外部播放器从 ${formatCueTimestamp(cue.start)} 起播`
              : "当前项目无本地视频"
          }
          className="inline-flex w-fit items-center gap-1.5 rounded-full border border-line bg-subtle/90 px-2.5 py-0.5 font-mono text-[11px] text-ink-muted hover:border-accent/30 hover:bg-accent-soft hover:text-accent-ink disabled:opacity-50 transition-colors cursor-pointer tabular-nums"
        >
          <Play className="size-2.5 fill-current shrink-0" />
          <span>
            {formatCueTimestamp(cue.start)} – {formatCueTimestamp(cue.end)}
          </span>
        </button>

        {qc && qc.flags.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {qc.flags.slice(0, 3).map((fl) => (
              <Badge
                key={fl.code}
                tone={fl.severity === "danger" ? "danger" : "warn"}
                title={fl.message || fl.label}
                className="text-[10.5px] px-1.5 py-0"
              >
                {fl.label}
              </Badge>
            ))}
          </div>
        ) : null}
      </div>

      {/* Column 2: Clean Borderless-Until-Focused Bilingual Editor (Display EN + ZH) */}
      <div className="min-w-0 flex-1 flex flex-col gap-1">
        <div className="flex items-start gap-1.5">
          <AutoGrowTextarea
            data-cue-input="true"
            data-cue-uid={cue.uid}
            data-cue-field="en"
            value={cue.displayEn}
            disabled={!editable}
            title={
              enCleaned
                ? `实际导出英文（原始对齐文本：${cue.rawEn}）`
                : "实际导出英文（可点击微调拼写或格式）"
            }
            onFocus={() => onFocusCue(cue.uid)}
            onChange={(e) => onEdit(cue.uid, { displayEn: e.target.value })}
            onKeyDown={(e) => {
              if (e.altKey && e.key === "ArrowUp") {
                e.preventDefault();
                onFocusByIndex(rowIndex - 1, "en");
                return;
              }
              if (e.altKey && e.key === "ArrowDown") {
                e.preventDefault();
                onFocusByIndex(rowIndex + 1, "en");
                return;
              }
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                onFocusByIndex(rowIndex, "zh");
              }
            }}
            className={cn(
              "min-h-[24px] w-full resize-none rounded-lg border border-transparent bg-transparent px-2 py-0.5 text-[12.5px] leading-snug text-ink-muted outline-none transition-colors",
              editable
                ? "hover:border-line-strong/70 hover:bg-surface/70 focus:border-accent/60 focus:bg-surface-solid focus:text-ink focus:ring-2 focus:ring-accent/18"
                : "cursor-default"
            )}
          />
          {enCleaned ? (
            <div className="flex items-center gap-1 shrink-0 pt-0.5">
              <span
                title={`已清洗（原始识别：${cue.rawEn}）`}
                className="inline-flex items-center gap-0.5 rounded-full bg-accent-soft px-2 py-0.5 text-[10.5px] font-medium text-accent-ink select-none"
              >
                <Sparkles className="size-2.5" />
                <span>已清洗</span>
              </span>
              {editable ? (
                <button
                  type="button"
                  title={`还原为原始对齐英文：${cue.rawEn}`}
                  onClick={(e) => {
                    e.stopPropagation();
                    onResetDisplayEn(cue.uid);
                  }}
                  className="opacity-0 group-hover:opacity-100 focus:opacity-100 inline-flex size-5 items-center justify-center rounded-md text-ink-subtle hover:bg-subtle hover:text-ink transition-opacity cursor-pointer"
                >
                  <RotateCcw className="size-3" />
                </button>
              ) : null}
            </div>
          ) : null}
        </div>

        <AutoGrowTextarea
          data-cue-input="true"
          data-cue-uid={cue.uid}
          data-cue-field="zh"
          value={cue.zh}
          disabled={!editable}
          title={editable ? "Enter 下一句 · Alt+↑/↓ 上下切句 · Shift+Enter 换行 · Ctrl+Z 撤销" : "只读模式"}
          onFocus={() => onFocusCue(cue.uid)}
          onChange={(e) => onEdit(cue.uid, { zh: e.target.value })}
          onKeyDown={(e) => {
            if (e.altKey && e.key === "ArrowUp") {
              e.preventDefault();
              onFocusByIndex(rowIndex - 1, "zh");
              return;
            }
            if (e.altKey && e.key === "ArrowDown") {
              e.preventDefault();
              onFocusByIndex(rowIndex + 1, "zh");
              return;
            }
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              onFocusByIndex(rowIndex + 1, "zh");
            }
          }}
          className={cn(
            "min-h-[30px] w-full resize-none rounded-lg border px-2 py-1 text-[15px] font-medium leading-snug text-ink outline-none transition-colors",
            isSelected
              ? "border-accent/40 bg-surface-solid/95 focus:border-accent focus:bg-surface-solid focus:ring-2 focus:ring-accent/22"
              : "border-transparent bg-transparent hover:border-line-strong/75 hover:bg-surface/80 focus:border-accent focus:bg-surface-solid focus:ring-2 focus:ring-accent/22",
            !editable ? "opacity-75 cursor-default" : ""
          )}
        />
      </div>
    </div>
  );
});

export function SubtitleCueTable({ showReplace, onCloseReplace }: Props) {
  const settings = useWorkbenchStore((s) => s.settings);
  const activeTab = useWorkbenchStore((s) => s.activeTab);
  const project = useMonitorStore((s) => s.selectedProject);
  const doc = useMonitorStore((s) => s.doc);
  const docLoading = useMonitorStore((s) => s.docLoading);
  const cues = useMonitorStore((s) => s.cues);
  const selectedCueUid = useMonitorStore((s) => s.selectedCueUid);
  const setSelectedCueUid = useMonitorStore((s) => s.setSelectedCueUid);
  const editCue = useMonitorStore((s) => s.editCue);
  const resetCueDisplayEn = useMonitorStore((s) => s.resetCueDisplayEn);
  const replaceAllInCues = useMonitorStore((s) => s.replaceAllInCues);

  const [filterMode, setFilterMode] = React.useState<"all" | "qc" | "dirty" | "cleaned" | "coarse">("all");
  const [search, setSearch] = React.useState("");
  const deferredSearch = React.useDeferredValue(search);
  const [findTxt, setFindTxt] = React.useState("");
  const [replaceTxt, setReplaceTxt] = React.useState("");
  const [replaceScope, setReplaceScope] = React.useState<"zh" | "en">("zh");
  // Keep actively edited cue visible in `qc` / `dirty` filters until user moves on (bug #4 fix)
  const [pinnedUid, setPinnedUid] = React.useState<string>("");

  const parentRef = React.useRef<HTMLDivElement | null>(null);
  const lastScrollTopRef = React.useRef<number>(0);
  const pendingFocusRafRef = React.useRef<number | null>(null);

  React.useEffect(() => {
    setPinnedUid("");
  }, [filterMode, search, doc?.path]);

  React.useEffect(() => {
    return () => {
      if (pendingFocusRafRef.current !== null) {
        cancelAnimationFrame(pendingFocusRafRef.current);
      }
    };
  }, []);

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

  const dirtyCount = React.useMemo(() => cues.filter(isCueDirty).length, [cues]);
  const cleanedCount = React.useMemo(() => cues.filter(isCueEnglishCleaned).length, [cues]);
  const coarseCount = React.useMemo(() => cues.filter((c) => c.coarse).length, [cues]);

  const filteredCues = React.useMemo(() => {
    const q = deferredSearch.trim().toLowerCase();
    return cues.filter((c) => {
      const keepPinned = Boolean(pinnedUid && c.uid === pinnedUid && !q);
      if (!keepPinned) {
        if (filterMode === "qc" && !qcByUid.get(c.uid)?.hasIssue) return false;
        if (filterMode === "dirty" && !isCueDirty(c)) return false;
        if (filterMode === "cleaned" && !isCueEnglishCleaned(c)) return false;
        if (filterMode === "coarse" && !c.coarse) return false;
      }
      if (!q) return true;
      return (
        c.zh.toLowerCase().includes(q) ||
        c.displayEn.toLowerCase().includes(q) ||
        c.rawEn.toLowerCase().includes(q)
      );
    });
  }, [cues, filterMode, deferredSearch, qcByUid, pinnedUid]);

  const matchCount = React.useMemo(() => {
    if (!findTxt) return 0;
    const low = findTxt.toLowerCase();
    let n = 0;
    for (const c of cues) {
      const target = replaceScope === "en" ? c.displayEn : c.zh;
      if (target.toLowerCase().includes(low)) n++;
    }
    return n;
  }, [cues, findTxt, replaceScope]);

  const rowVirtualizer = useVirtualizer({
    count: filteredCues.length,
    getScrollElement: () => parentRef.current,
    getItemKey: (index) => filteredCues[index]?.uid ?? index,
    estimateSize: () => 88,
    overscan: 10,
  });

  React.useEffect(() => {
    if (parentRef.current) {
      parentRef.current.scrollTop = 0;
    }
  }, [filterMode, search]);

  // Recover virtualizer viewport height & exact scroll position via RAF when Monitor returns from `display: none`
  React.useEffect(() => {
    const el = parentRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    let prevH = el.clientHeight;
    let rafId = 0;
    const ro = new ResizeObserver((entries) => {
      const h = Math.round(entries[0]?.contentRect?.height ?? el.clientHeight);
      if (prevH === 0 && h > 0) {
        cancelAnimationFrame(rafId);
        rafId = requestAnimationFrame(() => {
          rowVirtualizer.measure();
          if (parentRef.current && lastScrollTopRef.current > 0) {
            parentRef.current.scrollTop = lastScrollTopRef.current;
          }
        });
      }
      prevH = h;
    });
    ro.observe(el);
    return () => {
      cancelAnimationFrame(rafId);
      ro.disconnect();
    };
  }, [rowVirtualizer]);

  React.useEffect(() => {
    if (activeTab !== "monitor") return;
    const rafId = requestAnimationFrame(() => {
      rowVirtualizer.measure();
      if (parentRef.current && lastScrollTopRef.current > 0) {
        parentRef.current.scrollTop = lastScrollTopRef.current;
      }
    });
    return () => cancelAnimationFrame(rafId);
  }, [activeTab, rowVirtualizer]);

  // Bounded multi-RAF focus helper so jumping past virtualizer overscan always focuses reliably (bug #3 fix)
  const focusCueByIndex = React.useCallback(
    (nextIndex: number, field: "zh" | "en" = "zh") => {
      if (nextIndex < 0 || nextIndex >= filteredCues.length) return;
      const target = filteredCues[nextIndex];
      setSelectedCueUid(target.uid);
      rowVirtualizer.scrollToIndex(nextIndex, { align: "auto" });

      if (pendingFocusRafRef.current !== null) {
        cancelAnimationFrame(pendingFocusRafRef.current);
      }
      const selector = `textarea[data-cue-uid="${CSS.escape(target.uid)}"][data-cue-field="${field}"]`;
      let attempts = 0;
      const tryFocus = () => {
        const el = parentRef.current?.querySelector<HTMLTextAreaElement>(selector);
        if (el) {
          pendingFocusRafRef.current = null;
          el.focus();
          return;
        }
        if (++attempts < 8) {
          pendingFocusRafRef.current = requestAnimationFrame(tryFocus);
        } else {
          pendingFocusRafRef.current = null;
        }
      };
      pendingFocusRafRef.current = requestAnimationFrame(tryFocus);
    },
    [filteredCues, rowVirtualizer, setSelectedCueUid]
  );

  const jumpToNextQcIssue = React.useCallback(() => {
    const issueIndices: number[] = [];
    for (let i = 0; i < filteredCues.length; i++) {
      if (qcByUid.get(filteredCues[i].uid)?.hasIssue) {
        issueIndices.push(i);
      }
    }
    if (issueIndices.length === 0) {
      toast.info("当前筛选范围内没有质检告警");
      return;
    }
    const curIdx = filteredCues.findIndex((c) => c.uid === selectedCueUid);
    const nextIdx = issueIndices.find((idx) => idx > curIdx) ?? issueIndices[0];
    focusCueByIndex(nextIdx, "zh");
  }, [filteredCues, qcByUid, selectedCueUid, focusCueByIndex]);

  const primaryVideo =
    project?.primary_video || project?.artifacts?.videos?.[0]?.path || doc?.videos?.[0]?.path || "";
  const primaryAss = doc?.ass_path || project?.artifacts?.ass_files?.[0] || "";

  const openCueInExternalPlayer = async (startSec: number) => {
    if (!primaryVideo) {
      toast.warning("当前项目暂无本地视频文件");
      return;
    }
    try {
      const res = await getPlatform().launchExternalTool({
        tool: "player",
        filePath: primaryVideo,
        subtitlePath: primaryAss || undefined,
        startSec,
        configuredPath: settings?.external_player_path,
      });
      if (!res.sought) {
        const stamp = formatCueTimestamp(startSec);
        try {
          await navigator.clipboard.writeText(stamp);
        } catch {
          // ignore clipboard denial
        }
        toast.info(`${res.message}（已复制时间码 ${stamp}）`);
      } else {
        toast.success(res.message);
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleFocusCue = React.useCallback(
    (uid: string) => {
      setSelectedCueUid(uid);
      if (filterMode === "qc" || filterMode === "dirty") setPinnedUid(uid);
    },
    [setSelectedCueUid, filterMode]
  );

  const handleOpenPlayerForCue = React.useCallback(
    (uid: string, startSec: number) => {
      setSelectedCueUid(uid);
      void openCueInExternalPlayer(startSec);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [setSelectedCueUid, primaryVideo, primaryAss, settings?.external_player_path]
  );

  const editable = Boolean(doc?.editable);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden">
      {/* Compact Filter & Search Toolbar (centered full-width editorial measure) */}
      <div className="border-b border-line bg-canvas/20 px-5 py-2 shrink-0">
        <div className="mx-auto flex max-w-[1260px] flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2 flex-1 min-w-[220px]">
            <Input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              leadingIcon={<Search className="size-3.5" />}
              placeholder="搜索双语字幕原文或译文..."
              clearable
              onClear={() => setSearch("")}
              className="w-64 max-w-xs"
            />
            <SegmentedControl
              id="cue-filter"
              size="sm"
              value={filterMode}
              onChange={(k) => setFilterMode(k as "all" | "qc" | "dirty" | "cleaned" | "coarse")}
              items={[
                { key: "all", label: "全部", badge: cues.length },
                { key: "qc", label: "质检", badge: qcIssueCount },
                { key: "dirty", label: "已改", badge: dirtyCount },
                ...(cleanedCount > 0 ? [{ key: "cleaned", label: "英文已清洗", badge: cleanedCount }] : []),
                ...(coarseCount > 0 ? [{ key: "coarse", label: "粗轴", badge: coarseCount }] : []),
              ]}
            />
          </div>

          {qcIssueCount > 0 ? (
            <Button
              variant="outline"
              size="xs"
              onClick={jumpToNextQcIssue}
              title="定位下一条存在读速、时长、重叠或语义质检告警的字幕"
              className="shrink-0"
            >
              <AlertTriangle className="size-3.5 text-warn" />
              <span>下一条质检</span>
            </Button>
          ) : null}
        </div>
      </div>

      {/* Collapsible Find & Replace Bar (Ctrl+H) with smooth GPU accordion */}
      <div className="sf-accordion shrink-0" data-open={showReplace ? "true" : "false"}>
        <div>
          <div className="border-b border-line bg-accent-soft/35 px-5 py-2">
            <div className="mx-auto flex max-w-[1260px] flex-wrap items-center gap-2">
              <Replace className="size-3.5 text-accent shrink-0" />
              <SegmentedControl
                id="replace-scope"
                size="sm"
                value={replaceScope}
                onChange={(k) => setReplaceScope(k as "zh" | "en")}
                items={[
                  { key: "zh", label: "译文" },
                  { key: "en", label: "英文" },
                ]}
              />
              <Input
                value={findTxt}
                onChange={(e) => setFindTxt(e.target.value)}
                placeholder={replaceScope === "en" ? "查找展示英文..." : "查找中文译文..."}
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
                <span className="font-mono text-[11.5px] text-ink-muted tabular-nums">
                  命中 {matchCount} 条
                </span>
              ) : null}
              <Button
                variant="primary"
                size="xs"
                disabled={!editable || !findTxt || matchCount === 0}
                onClick={() => {
                  const count = replaceAllInCues(findTxt, replaceTxt, replaceScope);
                  toast.success(
                    count > 0
                      ? `已批量替换 ${count} 条${replaceScope === "en" ? "英文" : "译文"}（按 Ctrl+Z 可整批撤销）`
                      : "未找到匹配项"
                  );
                }}
              >
                全部替换
              </Button>
              <Button variant="ghost" size="xs" onClick={onCloseReplace}>
                收起
              </Button>
            </div>
          </div>
        </div>
      </div>

      {/* Virtualized Precision Subtitle Table (Crystal Reading Surface) */}
      <div
        ref={parentRef}
        onScroll={() => {
          const el = parentRef.current;
          if (el && el.clientHeight > 0) lastScrollTopRef.current = el.scrollTop;
        }}
        className="min-h-0 flex-1 overflow-y-auto bg-surface-solid/55"
      >
        {docLoading ? (
          <div className="flex flex-col gap-2.5 p-4 animate-pulse">
            {[0, 1, 2, 3, 4].map((i) => (
              <div key={i} className="flex items-start gap-4 rounded-xl border border-line/60 bg-canvas/40 px-4 py-3">
                <div className="w-40 space-y-2">
                  <div className="h-3.5 w-20 rounded bg-subtle" />
                  <div className="h-5 w-32 rounded-md bg-subtle/80" />
                </div>
                <div className="flex-1 space-y-2">
                  <div className="h-4 w-3/4 rounded bg-subtle/70" />
                  <div className="h-5 w-4/5 rounded bg-subtle" />
                </div>
              </div>
            ))}
          </div>
        ) : filteredCues.length === 0 ? (
          <div className="py-20 text-center text-[13px] text-ink-subtle">当前筛选条件下没有字幕条目</div>
        ) : (
          <div className="mx-auto max-w-[1260px]" style={{ height: `${rowVirtualizer.getTotalSize()}px`, position: "relative", width: "100%" }}>
            {rowVirtualizer.getVirtualItems().map((vRow) => {
              const cue = filteredCues[vRow.index];
              if (!cue) return null;
              return (
                <CueRow
                  key={cue.uid}
                  cue={cue}
                  rowIndex={vRow.index}
                  cueNumber={cueNumberByUid.get(cue.uid) ?? vRow.index + 1}
                  startY={vRow.start}
                  isSelected={cue.uid === selectedCueUid}
                  editable={editable}
                  hasPrimaryVideo={Boolean(primaryVideo)}
                  qc={qcByUid.get(cue.uid)}
                  measureElement={rowVirtualizer.measureElement}
                  onSelect={setSelectedCueUid}
                  onFocusCue={handleFocusCue}
                  onEdit={editCue}
                  onResetDisplayEn={resetCueDisplayEn}
                  onOpenPlayer={handleOpenPlayerForCue}
                  onFocusByIndex={focusCueByIndex}
                />
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
