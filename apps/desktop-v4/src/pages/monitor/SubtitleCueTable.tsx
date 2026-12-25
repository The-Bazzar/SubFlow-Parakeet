import * as React from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Play, Replace, RotateCcw, Search, Sparkles } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { getPlatform } from "@/lib/platform";
import { buildQcMap } from "@/lib/subtitleQc";
import { cn, formatCueTimestamp } from "@/lib/utils";
import { isCueDirty, isCueEnglishCleaned, useMonitorStore } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

interface Props {
  showReplace: boolean;
  onCloseReplace: () => void;
}

function AutoGrowTextarea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  const ref = React.useRef<HTMLTextAreaElement | null>(null);
  const { value, className, style, ...rest } = props;

  React.useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${el.scrollHeight}px`;
  }, [value]);

  React.useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    let lastWidth = el.clientWidth;
    const ro = new ResizeObserver(() => {
      if (el.clientWidth !== lastWidth) {
        lastWidth = el.clientWidth;
        el.style.height = "0px";
        el.style.height = `${el.scrollHeight}px`;
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  return (
    <textarea
      ref={ref}
      rows={1}
      value={value}
      style={{ overflow: "hidden", ...style }}
      className={className}
      {...rest}
    />
  );
}

export function SubtitleCueTable({ showReplace, onCloseReplace }: Props) {
  const settings = useWorkbenchStore((s) => s.settings);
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
  const [findTxt, setFindTxt] = React.useState("");
  const [replaceTxt, setReplaceTxt] = React.useState("");
  const [replaceScope, setReplaceScope] = React.useState<"zh" | "en">("zh");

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

  const dirtyCount = React.useMemo(() => cues.filter(isCueDirty).length, [cues]);
  const cleanedCount = React.useMemo(() => cues.filter(isCueEnglishCleaned).length, [cues]);
  const coarseCount = React.useMemo(() => cues.filter((c) => c.coarse).length, [cues]);

  const filteredCues = React.useMemo(() => {
    const q = search.trim().toLowerCase();
    return cues.filter((c) => {
      if (filterMode === "qc" && !qcByUid.get(c.uid)?.hasIssue) return false;
      if (filterMode === "dirty" && !isCueDirty(c)) return false;
      if (filterMode === "cleaned" && !isCueEnglishCleaned(c)) return false;
      if (filterMode === "coarse" && !c.coarse) return false;
      if (!q) return true;
      return (
        c.zh.toLowerCase().includes(q) ||
        c.displayEn.toLowerCase().includes(q) ||
        c.rawEn.toLowerCase().includes(q)
      );
    });
  }, [cues, filterMode, search, qcByUid]);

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
    estimateSize: () => 86,
    overscan: 10,
  });

  React.useEffect(() => {
    if (parentRef.current) {
      parentRef.current.scrollTop = 0;
    }
  }, [filterMode, search]);

  const focusCueByIndex = React.useCallback(
    (nextIndex: number, field: "zh" | "en" = "zh") => {
      if (nextIndex < 0 || nextIndex >= filteredCues.length) return;
      const target = filteredCues[nextIndex];
      setSelectedCueUid(target.uid);
      rowVirtualizer.scrollToIndex(nextIndex, { align: "auto" });
      requestAnimationFrame(() => {
        const el = parentRef.current?.querySelector<HTMLTextAreaElement>(
          `textarea[data-cue-uid="${CSS.escape(target.uid)}"][data-cue-field="${field}"]`
        );
        el?.focus();
      });
    },
    [filteredCues, rowVirtualizer, setSelectedCueUid]
  );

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

  const editable = Boolean(doc?.editable);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden rounded-xl border border-line bg-surface shadow-[var(--shadow-card)]">
      {/* Compact Filter & Search Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-canvas/55 px-3.5 py-2 shrink-0">
        <div className="flex flex-wrap items-center gap-2 flex-1 min-w-[220px]">
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            leadingIcon={<Search className="size-3.5" />}
            placeholder="搜索双语字幕原文或译文..."
            clearable
            onClear={() => setSearch("")}
            className="w-60 max-w-xs"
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
      </div>

      {/* Collapsible Find & Replace Bar (Ctrl+H) */}
      {showReplace ? (
        <div className="flex flex-wrap items-center gap-2 border-b border-line bg-accent-soft/35 px-3.5 py-2 shrink-0">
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
      ) : null}

      {/* Virtualized Precision Subtitle Table */}
      <div ref={parentRef} className="min-h-0 flex-1 overflow-y-auto">
        {docLoading ? (
          <div className="py-20 text-center text-[13px] text-ink-subtle">正在加载双语字幕...</div>
        ) : filteredCues.length === 0 ? (
          <div className="py-20 text-center text-[13px] text-ink-subtle">当前筛选条件下没有字幕条目</div>
        ) : (
          <div style={{ height: `${rowVirtualizer.getTotalSize()}px`, position: "relative", width: "100%" }}>
            {rowVirtualizer.getVirtualItems().map((vRow) => {
              const cue = filteredCues[vRow.index];
              const isSelected = cue.uid === selectedCueUid;
              const dirty = isCueDirty(cue);
              const enCleaned = isCueEnglishCleaned(cue);
              const qc = qcByUid.get(cue.uid);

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
                  onClick={() => setSelectedCueUid(cue.uid)}
                  className={cn(
                    "group relative flex items-start gap-4 border-b border-line/75 px-4 py-2.5 transition-colors",
                    isSelected ? "bg-accent-soft/55" : "hover:bg-subtle/40"
                  )}
                >
                  {isSelected ? (
                    <span className="absolute left-0 top-1.5 bottom-1.5 w-[2.5px] rounded-r bg-accent" />
                  ) : null}

                  {/* Column 1: Index, Timecode Launcher & QC Badges */}
                  <div className="flex w-44 shrink-0 flex-col gap-1.5 pt-0.5">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-[11.5px] font-semibold text-ink-subtle tabular-nums">
                        #{cueNumberByUid.get(cue.uid) ?? vRow.index + 1}
                      </span>
                      {dirty ? (
                        <span className="size-1.5 rounded-full bg-warn" title="已修改未保存" />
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
                      disabled={!primaryVideo}
                      onClick={(e) => {
                        e.stopPropagation();
                        setSelectedCueUid(cue.uid);
                        void openCueInExternalPlayer(cue.start);
                      }}
                      title={
                        primaryVideo
                          ? `点击用外部播放器从 ${formatCueTimestamp(cue.start)} 起播`
                          : "当前项目无本地视频"
                      }
                      className="inline-flex w-fit items-center gap-1.5 rounded-md bg-subtle/85 px-2 py-0.5 font-mono text-[11px] text-ink-muted hover:bg-accent-soft hover:text-accent-ink disabled:opacity-50 transition-colors cursor-pointer tabular-nums"
                    >
                      <Play className="size-2.5 fill-current shrink-0" />
                      <span>
                        {formatCueTimestamp(cue.start)} – {formatCueTimestamp(cue.end)}
                      </span>
                    </button>

                    {qc && qc.flags.length > 0 ? (
                      <div className="flex flex-wrap gap-1">
                        {qc.flags.slice(0, 2).map((fl) => (
                          <Badge
                            key={fl.code}
                            tone={fl.severity === "danger" ? "danger" : "warn"}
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
                    {/* English Display Track (editable display_en with raw ASR diff tooltip) */}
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
                        onFocus={() => setSelectedCueUid(cue.uid)}
                        onChange={(e) => editCue(cue.uid, { displayEn: e.target.value })}
                        onKeyDown={(e) => {
                          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                            e.preventDefault();
                            focusCueByIndex(vRow.index, "zh");
                          }
                        }}
                        className={cn(
                          "min-h-[24px] w-full resize-none rounded-md border border-transparent bg-transparent px-2 py-0.5 text-[12.5px] leading-snug text-ink-muted outline-none transition-colors",
                          editable
                            ? "hover:border-line-strong/70 hover:bg-surface/60 focus:border-accent/60 focus:bg-surface focus:text-ink focus:ring-2 focus:ring-accent/15"
                            : "cursor-default"
                        )}
                      />
                      {enCleaned ? (
                        <div className="flex items-center gap-1 shrink-0 pt-0.5">
                          <span
                            title={`已清洗（原始识别：${cue.rawEn}）`}
                            className="inline-flex items-center gap-0.5 rounded bg-accent-soft px-1.5 py-0.5 text-[10.5px] font-medium text-accent-ink select-none"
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
                                resetCueDisplayEn(cue.uid);
                              }}
                              className="opacity-0 group-hover:opacity-100 focus:opacity-100 inline-flex size-5 items-center justify-center rounded text-ink-subtle hover:bg-subtle hover:text-ink transition-opacity cursor-pointer"
                            >
                              <RotateCcw className="size-3" />
                            </button>
                          ) : null}
                        </div>
                      ) : null}
                    </div>

                    {/* Chinese Target Track */}
                    <AutoGrowTextarea
                      data-cue-input="true"
                      data-cue-uid={cue.uid}
                      data-cue-field="zh"
                      value={cue.zh}
                      disabled={!editable}
                      title={editable ? "Enter 跳至下一句 · Shift+Enter 换行 · Ctrl+Z 撤销" : "只读模式"}
                      onFocus={() => setSelectedCueUid(cue.uid)}
                      onChange={(e) => editCue(cue.uid, { zh: e.target.value })}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                          e.preventDefault();
                          focusCueByIndex(vRow.index + 1, "zh");
                        }
                      }}
                      className={cn(
                        "min-h-[30px] w-full resize-none rounded-md border px-2 py-1 text-[14px] font-medium leading-snug text-ink outline-none transition-colors",
                        isSelected
                          ? "border-accent/40 bg-surface focus:border-accent focus:ring-2 focus:ring-accent/20"
                          : "border-transparent bg-transparent hover:border-line-strong/80 hover:bg-surface/75 focus:border-accent focus:bg-surface focus:ring-2 focus:ring-accent/20",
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
