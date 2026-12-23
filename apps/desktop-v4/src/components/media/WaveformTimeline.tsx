import * as React from "react";
import { AudioLines, Crosshair, Focus, Minus, Plus, ZoomIn, ZoomOut } from "lucide-react";
import { toast } from "sonner";
import { cn, formatCueTimestamp, formatSpanLabel, formatTimestampShort } from "@/lib/utils";
import { useMonitorStore, type CueRow } from "@/stores/useMonitorStore";
import { useWorkbenchStore } from "@/stores/useWorkbenchStore";

type DragMode = {
  uid: string;
  edge: "start" | "end";
  initialStart: number;
  initialEnd: number;
  minBound: number;
  maxBound: number;
};

type MinimapDrag = {
  mode: "thumb" | "track";
  grabOffsetPx: number;
};

const DEFAULT_PX_PER_SEC = 72; // ~11s window on 800px canvas regardless of video length
const MAX_PX_PER_SEC = 400; // 400px per second -> even 0.25s cues are 100px wide!
const MIN_CUE_DURATION = 0.15;

const ZOOM_PRESETS = [
  { key: "overview", label: "概览", pxPerSec: 18, title: "约 45 秒窗口 · 浏览段落节奏" },
  { key: "standard", label: "标准", pxPerSec: 72, title: "约 11 秒窗口 · 日常双语审校" },
  { key: "precision", label: "精调", pxPerSec: 200, title: "约 4 秒窗口 · 密集字幕精细微调" },
] as const;

export function WaveformTimeline({ compact = false }: { compact?: boolean }) {
  const effectiveTheme = useWorkbenchStore((s) => s.effectiveTheme);
  const selectedProjectPath = useMonitorStore((s) => s.selectedProject?.path || "");
  const docEditable = useMonitorStore((s) => Boolean(s.doc?.editable));
  const peaks = useMonitorStore((s) => s.peaks);
  const peaksLoading = useMonitorStore((s) => s.peaksLoading);
  const cues = useMonitorStore((s) => s.cues);
  const selectedCueUid = useMonitorStore((s) => s.selectedCueUid);
  const selectionSource = useMonitorStore((s) => s.selectionSource);
  const selectionSeq = useMonitorStore((s) => s.selectionSeq);
  const currentTime = useMonitorStore((s) => s.currentTime);
  const storeDuration = useMonitorStore((s) => s.duration);
  const requestSeek = useMonitorStore((s) => s.requestSeek);
  const playCueRange = useMonitorStore((s) => s.playCueRange);
  const setSelectedCueUid = useMonitorStore((s) => s.setSelectedCueUid);
  const editCue = useMonitorStore((s) => s.editCue);

  const canvasRef = React.useRef<HTMLCanvasElement | null>(null);
  const containerRef = React.useRef<HTMLDivElement | null>(null);
  const minimapRef = React.useRef<HTMLDivElement | null>(null);

  const [pxPerSec, setPxPerSec] = React.useState(DEFAULT_PX_PER_SEC);
  const [viewStart, setViewStart] = React.useState(0);
  const [canvasSize, setCanvasSize] = React.useState({ width: 720, height: compact ? 52 : 74 });
  const [showTrimBar, setShowTrimBar] = React.useState(!compact);
  const [cursorStyle, setCursorStyle] = React.useState<"pointer" | "ew-resize">("pointer");
  const [dragPreview, setDragPreview] = React.useState<{ x: number; label: string } | null>(null);

  React.useEffect(() => {
    setShowTrimBar(!compact);
  }, [compact]);

  const dragRef = React.useRef<DragMode | null>(null);
  const minimapDragRef = React.useRef<MinimapDrag | null>(null);
  const prevTimeRef = React.useRef<number>(currentTime);
  const lastSyncedSelectionSeqRef = React.useRef<number>(selectionSeq);

  // Reset timeline viewport cleanly when switching projects
  React.useEffect(() => {
    setPxPerSec(DEFAULT_PX_PER_SEC);
    setViewStart(0);
    setDragPreview(null);
    dragRef.current = null;
  }, [selectedProjectPath]);

  // Observe container resize for crisp 1:1 HiDPI canvas
  React.useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const syncSize = () => {
      const w = Math.max(200, Math.round(el.clientWidth));
      const h = compact ? 52 : 74;
      setCanvasSize((prev) => (prev.width === w && prev.height === h ? prev : { width: w, height: h }));
    };
    syncSize();
    const ro = new ResizeObserver(syncSize);
    ro.observe(el);
    return () => ro.disconnect();
  }, [compact]);

  const totalDuration = React.useMemo(() => {
    const maxCue = cues.reduce((mx, c) => (c.end > mx ? c.end : mx), 0);
    return Math.max(storeDuration, peaks?.duration || 0, maxCue, 10);
  }, [storeDuration, peaks, cues]);

  const minPxPerSec = React.useMemo(
    () => Math.max(0.15, Math.min(12, canvasSize.width / Math.max(1, totalDuration))),
    [canvasSize.width, totalDuration]
  );

  const effectivePxPerSec = Math.max(minPxPerSec, Math.min(MAX_PX_PER_SEC, pxPerSec));
  const visibleSpan = Math.min(totalDuration, canvasSize.width / effectivePxPerSec);

  const selectedEntry = React.useMemo(() => {
    if (!selectedCueUid) return null;
    const idx = cues.findIndex((c) => c.uid === selectedCueUid);
    if (idx < 0) return null;
    return { cue: cues[idx], idx };
  }, [cues, selectedCueUid]);

  const getCueBounds = React.useCallback(
    (idx: number) => {
      const target = cues[idx];
      if (!target) return { minBound: 0, maxBound: totalDuration };
      const prevCue = idx > 0 ? cues[idx - 1] : null;
      const nextCue = idx < cues.length - 1 ? cues[idx + 1] : null;
      const minBound = prevCue && prevCue.segmentId === target.segmentId ? prevCue.end + 0.02 : 0;
      const maxBound = nextCue && nextCue.segmentId === target.segmentId ? nextCue.start - 0.02 : totalDuration;
      return {
        minBound: Math.max(0, minBound),
        maxBound: Math.min(totalDuration, maxBound),
      };
    },
    [cues, totalDuration]
  );

  // Clamp viewStart when scale or totalDuration changes
  React.useEffect(() => {
    const maxStart = Math.max(0, totalDuration - visibleSpan);
    setViewStart((v) => Math.max(0, Math.min(maxStart, v)));
  }, [totalDuration, visibleSpan]);

  // Follow playhead ONLY when currentTime actually moves — never fight manual wheel/minimap scroll
  React.useEffect(() => {
    const prevT = prevTimeRef.current;
    prevTimeRef.current = currentTime;
    if (dragRef.current || minimapDragRef.current) return;
    if (Math.abs(currentTime - prevT) < 0.0005) return;
    setViewStart((curStart) => {
      if (currentTime < curStart || currentTime > curStart + visibleSpan * 0.9) {
        return Math.max(0, Math.min(totalDuration - visibleSpan, currentTime - visibleSpan * 0.22));
      }
      return curStart;
    });
  }, [currentTime, visibleSpan, totalDuration]);

  // When user clicks/selects a cue from SubtitleCueTable, reveal it cleanly in the waveform viewport
  React.useEffect(() => {
    if (selectionSeq === lastSyncedSelectionSeqRef.current) return;
    lastSyncedSelectionSeqRef.current = selectionSeq;
    if (selectionSource !== "list" || !selectedEntry) return;
    const { cue } = selectedEntry;
    setViewStart((curStart) => {
      const pad = visibleSpan * 0.08;
      if (cue.start >= curStart + pad && cue.end <= curStart + visibleSpan - pad) {
        return curStart;
      }
      const cueMid = (cue.start + cue.end) / 2;
      return Math.max(0, Math.min(totalDuration - visibleSpan, cueMid - visibleSpan * 0.35));
    });
  }, [selectionSeq, selectionSource, selectedEntry, visibleSpan, totalDuration]);

  // Smooth zoom helper anchored around a time point (cursor, selected cue, playhead, or viewport center)
  const applyZoom = React.useCallback(
    (nextScale: number, anchorRatio?: number) => {
      const clampedScale = Math.max(minPxPerSec, Math.min(MAX_PX_PER_SEC, Number(nextScale.toFixed(2))));
      const oldSpan = visibleSpan;
      const newSpan = Math.min(totalDuration, canvasSize.width / clampedScale);
      setPxPerSec(clampedScale);
      setViewStart((curStart) => {
        if (anchorRatio !== undefined) {
          const anchorTime = curStart + anchorRatio * oldSpan;
          return Math.max(0, Math.min(totalDuration - newSpan, anchorTime - anchorRatio * newSpan));
        }
        // Prefer anchoring on selected cue if visible, else playhead if visible, else viewport center
        let anchorTime = curStart + oldSpan * 0.5;
        let ratio = 0.5;
        if (
          selectedEntry &&
          selectedEntry.cue.end >= curStart &&
          selectedEntry.cue.start <= curStart + oldSpan
        ) {
          anchorTime = (selectedEntry.cue.start + selectedEntry.cue.end) / 2;
          ratio = Math.max(0.15, Math.min(0.85, (anchorTime - curStart) / Math.max(0.1, oldSpan)));
        } else if (currentTime >= curStart && currentTime <= curStart + oldSpan) {
          anchorTime = currentTime;
          ratio = Math.max(0.15, Math.min(0.85, (anchorTime - curStart) / Math.max(0.1, oldSpan)));
        }
        return Math.max(0, Math.min(totalDuration - newSpan, anchorTime - ratio * newSpan));
      });
    },
    [minPxPerSec, visibleSpan, totalDuration, canvasSize.width, selectedEntry, currentTime]
  );

  // Focus & auto-zoom on selected cue so even tiny 0.5s dense cues become big & effortless to trim
  const focusSelectedCue = React.useCallback(() => {
    if (!selectedEntry) return;
    const { cue } = selectedEntry;
    const cueDur = Math.max(0.25, cue.end - cue.start);
    const neededPx = Math.min(280, Math.max(effectivePxPerSec, 140 / cueDur));
    const nextPx = Math.max(minPxPerSec, Math.min(MAX_PX_PER_SEC, Number(neededPx.toFixed(1))));
    const newSpan = Math.min(totalDuration, canvasSize.width / nextPx);
    const cueMid = (cue.start + cue.end) / 2;
    setPxPerSec(nextPx);
    setViewStart(Math.max(0, Math.min(totalDuration - newSpan, cueMid - newSpan * 0.5)));
  }, [selectedEntry, effectivePxPerSec, minPxPerSec, totalDuration, canvasSize.width]);

  // Native non-passive wheel listener: Ctrl/Alt+Wheel zooms at cursor, plain wheel pans smoothly
  React.useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const rect = canvas.getBoundingClientRect();
      const relX = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
      if (e.ctrlKey || e.metaKey || e.altKey) {
        const factor = e.deltaY < 0 ? 1.32 : 1 / 1.32;
        applyZoom(effectivePxPerSec * factor, relX);
      } else {
        const rawDelta = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
        const deltaSec = (rawDelta / 380) * visibleSpan;
        setViewStart((curStart) => Math.max(0, Math.min(totalDuration - visibleSpan, curStart + deltaSec)));
      }
    };
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, [applyZoom, effectivePxPerSec, totalDuration, visibleSpan]);

  const timeToX = React.useCallback(
    (t: number, width: number) => ((t - viewStart) / Math.max(0.05, visibleSpan)) * width,
    [viewStart, visibleSpan]
  );

  const xToTime = React.useCallback(
    (x: number, width: number) =>
      Math.max(0, Math.min(totalDuration, viewStart + (x / Math.max(1, width)) * visibleSpan)),
    [viewStart, visibleSpan, totalDuration]
  );

  // High-DPI Canvas render pass (ruler + anti-aliased audio peaks + subtitle cue blocks + playhead)
  React.useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const width = canvasSize.width;
    const height = canvasSize.height;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);

    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.save();
    ctx.scale(dpr, dpr);

    const rootStyle = getComputedStyle(document.documentElement);
    const sansFont = rootStyle.getPropertyValue("--font-sans-stack").trim() || '"Inter Variable", "Noto Sans SC", sans-serif';
    const monoFont = rootStyle.getPropertyValue("--font-mono-stack").trim() || '"JetBrains Mono Variable", Consolas, monospace';
    const accent = rootStyle.getPropertyValue("--accent").trim() || "#1a73e8";

    const isDark = effectiveTheme === "dark";
    const rulerH = 18;
    const waveTop = rulerH + 2;
    const waveH = height - waveTop - 3;
    const midY = waveTop + waveH / 2;

    ctx.fillStyle = isDark ? "#12151e" : "#f3f5f9";
    ctx.fillRect(0, 0, width, height);

    ctx.fillStyle = isDark ? "#181c28" : "#e9edf4";
    ctx.fillRect(0, 0, width, rulerH);
    ctx.strokeStyle = isDark ? "rgba(255,255,255,0.08)" : "rgba(15,23,42,0.08)";
    ctx.beginPath();
    ctx.moveTo(0, rulerH);
    ctx.lineTo(width, rulerH);
    ctx.stroke();

    // Precision adaptive time ruler with minor subdivisions
    const tickCandidates = [0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600];
    const targetTicks = Math.max(4, Math.floor(width / 96));
    const stepSec = tickCandidates.find((s) => visibleSpan / s <= targetTicks) || 600;
    const subDivs = stepSec >= 1 ? 5 : 2;
    const subStep = stepSec / subDivs;
    const firstSub = Math.ceil(viewStart / subStep) * subStep;

    ctx.strokeStyle = isDark ? "rgba(255,255,255,0.07)" : "rgba(15,23,42,0.07)";
    for (let t = firstSub; t <= viewStart + visibleSpan + 0.001; t += subStep) {
      const x = timeToX(t, width);
      ctx.beginPath();
      ctx.moveTo(x, rulerH - 3);
      ctx.lineTo(x, rulerH);
      ctx.stroke();
    }

    const firstTick = Math.ceil(viewStart / stepSec) * stepSec;
    ctx.font = `10px ${monoFont}`;
    ctx.fillStyle = isDark ? "#8793aa" : "#5e6a7e";
    ctx.strokeStyle = isDark ? "rgba(255,255,255,0.16)" : "rgba(15,23,42,0.16)";
    ctx.textBaseline = "middle";
    for (let t = firstTick; t <= viewStart + visibleSpan + 0.001; t += stepSec) {
      const x = timeToX(t, width);
      ctx.beginPath();
      ctx.moveTo(x, rulerH - 6);
      ctx.lineTo(x, rulerH);
      ctx.stroke();
      const label = stepSec < 1 ? formatCueTimestamp(t) : formatTimestampShort(t);
      ctx.fillText(label, x + 4, rulerH / 2);
    }

    // Anti-aliased audio peaks (max-pool when zoomed out, interpolate when zoomed deep in)
    const arr = peaks?.peaks;
    const peaksDur = peaks?.duration || totalDuration;
    if (arr && arr.length > 0 && peaksDur > 0) {
      const barWidth = 2;
      const gap = 1;
      const stride = barWidth + gap;
      const count = Math.floor(width / stride);
      ctx.fillStyle = isDark ? "rgba(148, 163, 184, 0.36)" : "rgba(71, 85, 105, 0.30)";
      const len = arr.length;
      for (let i = 0; i < count; i++) {
        const px = i * stride;
        const t0 = xToTime(px, width);
        const t1 = xToTime(px + stride, width);
        const f0 = (t0 / peaksDur) * (len - 1);
        const f1 = (t1 / peaksDur) * (len - 1);
        const i0 = Math.min(len - 1, Math.max(0, Math.floor(f0)));
        const i1 = Math.min(len - 1, Math.max(i0, Math.ceil(f1)));
        let amp = 0;
        if (i1 - i0 <= 1) {
          const frac = Math.max(0, Math.min(1, f0 - i0));
          amp = (arr[i0] || 0) * (1 - frac) + (arr[Math.min(len - 1, i0 + 1)] || 0) * frac;
        } else {
          for (let k = i0; k <= i1; k++) {
            const v = arr[k] || 0;
            if (v > amp) amp = v;
          }
        }
        const barH = Math.max(2, Math.max(0.04, amp) * (waveH * 0.86));
        ctx.fillRect(px, midY - barH / 2, barWidth, barH);
      }
    } else {
      ctx.strokeStyle = isDark ? "rgba(255,255,255,0.08)" : "rgba(15,23,42,0.1)";
      ctx.beginPath();
      ctx.moveTo(0, midY);
      ctx.lineTo(width, midY);
      ctx.stroke();
    }

    // Subtitle cue region blocks (draw non-selected first, selected on top so handles never hide)
    const drawCueBlock = (c: CueRow, isSelected: boolean) => {
      const x1 = timeToX(c.start, width);
      const x2 = timeToX(c.end, width);
      const bw = Math.max(3, x2 - x1);
      const isActive = currentTime >= c.start && currentTime <= c.end;
      const isDirty = c.zh !== c.origZh || c.start !== c.origStart || c.end !== c.origEnd;

      ctx.fillStyle = isSelected
        ? isDark
          ? "rgba(91, 157, 255, 0.36)"
          : "rgba(26, 115, 232, 0.24)"
        : isActive
          ? isDark
            ? "rgba(91, 157, 255, 0.22)"
            : "rgba(26, 115, 232, 0.16)"
          : isDirty
            ? "rgba(245, 158, 11, 0.18)"
            : isDark
              ? "rgba(148, 163, 184, 0.14)"
              : "rgba(100, 116, 139, 0.13)";

      ctx.beginPath();
      ctx.roundRect(x1, waveTop + 3, bw, waveH - 6, 4);
      ctx.fill();

      ctx.strokeStyle = isSelected
        ? accent
        : isDirty
          ? "#f59e0b"
          : isDark
            ? "rgba(255,255,255,0.18)"
            : "rgba(15,23,42,0.18)";
      ctx.lineWidth = isSelected ? 1.75 : 1;
      ctx.stroke();

      if (docEditable && isSelected && bw >= 12) {
        ctx.fillStyle = accent;
        ctx.fillRect(x1, waveTop + 3, 3.5, waveH - 6);
        ctx.fillRect(x2 - 3.5, waveTop + 3, 3.5, waveH - 6);
      }

      if (bw > 44) {
        const label = c.zh || c.en;
        ctx.save();
        ctx.beginPath();
        ctx.rect(x1 + 4, waveTop + 3, bw - 8, waveH - 6);
        ctx.clip();
        ctx.font = `11px ${sansFont}`;
        const labelW = Math.min(bw - 10, ctx.measureText(label).width + 8);
        const pillY = height - 21;
        ctx.fillStyle = isDark ? "rgba(18, 21, 30, 0.78)" : "rgba(255, 255, 255, 0.84)";
        ctx.beginPath();
        ctx.roundRect(x1 + 5, pillY, labelW, 15, 3);
        ctx.fill();
        ctx.fillStyle = isDark ? "#eef3fb" : "#0f172a";
        ctx.textBaseline = "middle";
        ctx.fillText(label, x1 + 9, pillY + 8);
        ctx.restore();
      }
    };

    let selectedVisible: CueRow | null = null;
    for (let i = 0; i < cues.length; i++) {
      const c = cues[i];
      if (c.end < viewStart || c.start > viewStart + visibleSpan) continue;
      if (c.uid === selectedCueUid) {
        selectedVisible = c;
      } else {
        drawCueBlock(c, false);
      }
    }
    if (selectedVisible) {
      drawCueBlock(selectedVisible, true);
    }

    // Playhead
    const playX = timeToX(currentTime, width);
    if (playX >= 0 && playX <= width) {
      ctx.strokeStyle = "#ef4444";
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(playX, 0);
      ctx.lineTo(playX, height);
      ctx.stroke();

      ctx.fillStyle = "#ef4444";
      ctx.beginPath();
      ctx.moveTo(playX - 5, 0);
      ctx.lineTo(playX + 5, 0);
      ctx.lineTo(playX, 7);
      ctx.closePath();
      ctx.fill();
    }

    ctx.restore();
  }, [
    effectiveTheme,
    peaks,
    cues,
    selectedCueUid,
    currentTime,
    viewStart,
    visibleSpan,
    totalDuration,
    canvasSize,
    docEditable,
    timeToX,
    xToTime,
  ]);

  // Prioritize the currently selected cue when hit-testing edges so adjacent dense blocks never collide
  const hitTestEdge = (clientX: number): { cue: CueRow; idx: number; edge: "start" | "end" } | null => {
    if (!docEditable) return null;
    const canvas = canvasRef.current;
    if (!canvas) return null;
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;

    const checkCue = (c: CueRow, idx: number): { cue: CueRow; idx: number; edge: "start" | "end" } | null => {
      if (c.end < viewStart || c.start > viewStart + visibleSpan) return null;
      const x1 = timeToX(c.start, rect.width);
      const x2 = timeToX(c.end, rect.width);
      const bw = x2 - x1;
      if (bw < 10) return null; // Too narrow to safely grab an edge without zooming in
      const threshold = Math.min(7, bw * 0.34);
      const dStart = Math.abs(x - x1);
      const dEnd = Math.abs(x - x2);
      if (dStart <= threshold && dStart <= dEnd) return { cue: c, idx, edge: "start" };
      if (dEnd <= threshold) return { cue: c, idx, edge: "end" };
      return null;
    };

    if (selectedEntry) {
      const selHit = checkCue(selectedEntry.cue, selectedEntry.idx);
      if (selHit) return selHit;
    }

    for (let i = 0; i < cues.length; i++) {
      if (selectedEntry && i === selectedEntry.idx) continue;
      const hit = checkCue(cues[i], i);
      if (hit) return hit;
    }
    return null;
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const edgeHit = hitTestEdge(e.clientX);
    if (edgeHit) {
      canvas.setPointerCapture(e.pointerId);
      setSelectedCueUid(edgeHit.cue.uid, "timeline");
      const { minBound, maxBound } = getCueBounds(edgeHit.idx);
      dragRef.current = {
        uid: edgeHit.cue.uid,
        edge: edgeHit.edge,
        initialStart: edgeHit.cue.start,
        initialEnd: edgeHit.cue.end,
        minBound,
        maxBound,
      };
      setDragPreview({
        x: Math.max(64, Math.min(rect.width - 64, e.clientX - rect.left)),
        label: `${formatCueTimestamp(edgeHit.cue.start)} → ${formatCueTimestamp(edgeHit.cue.end)}`,
      });
      return;
    }

    const t = xToTime(e.clientX - rect.left, rect.width);
    requestSeek(t);
    const hitCue = cues.find((c) => t >= c.start && t <= c.end);
    if (hitCue) setSelectedCueUid(hitCue.uid, "timeline");
  };

  const handleDoubleClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    if (hitTestEdge(e.clientX)) return;
    const rect = canvas.getBoundingClientRect();
    const t = xToTime(e.clientX - rect.left, rect.width);
    const hitCue = cues.find((c) => t >= c.start && t <= c.end);
    if (hitCue) {
      playCueRange(hitCue.uid, hitCue.start, hitCue.end, false);
    }
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();

    if (dragRef.current) {
      const t = xToTime(e.clientX - rect.left, rect.width);
      const d = dragRef.current;
      const liveCue = cues.find((c) => c.uid === d.uid);
      if (!liveCue) return;
      if (d.edge === "start") {
        const clamped = Math.max(d.minBound, Math.min(liveCue.end - MIN_CUE_DURATION, t));
        editCue(d.uid, { start: clamped }, false);
        setDragPreview({
          x: Math.max(64, Math.min(rect.width - 64, e.clientX - rect.left)),
          label: `${formatCueTimestamp(clamped)} → ${formatCueTimestamp(liveCue.end)}`,
        });
      } else {
        const clamped = Math.max(liveCue.start + MIN_CUE_DURATION, Math.min(d.maxBound, t));
        editCue(d.uid, { end: clamped }, false);
        setDragPreview({
          x: Math.max(64, Math.min(rect.width - 64, e.clientX - rect.left)),
          label: `${formatCueTimestamp(liveCue.start)} → ${formatCueTimestamp(clamped)}`,
        });
      }
      return;
    }

    const edgeHit = hitTestEdge(e.clientX);
    setCursorStyle(edgeHit ? "ew-resize" : "pointer");
  };

  const finishDrag = (pointerId?: number) => {
    const d = dragRef.current;
    if (!d) return;
    dragRef.current = null;
    setDragPreview(null);
    if (pointerId !== undefined) {
      try {
        canvasRef.current?.releasePointerCapture(pointerId);
      } catch {
        // ignore
      }
    }
    const finalCue = cues.find((c) => c.uid === d.uid);
    if (finalCue && (finalCue.start !== d.initialStart || finalCue.end !== d.initialEnd)) {
      editCue(d.uid, { start: d.initialStart, end: d.initialEnd }, false);
      editCue(d.uid, { start: finalCue.start, end: finalCue.end }, true);
    }
  };

  // Interactive full-video minimap scrollbar handlers
  const minimapWidth = Math.max(120, canvasSize.width);
  const maxScroll = Math.max(0, totalDuration - visibleSpan);
  const thumbWidthPx =
    totalDuration > 0 ? Math.max(28, Math.min(minimapWidth, (visibleSpan / totalDuration) * minimapWidth)) : minimapWidth;
  const thumbMaxLeft = Math.max(0, minimapWidth - thumbWidthPx);
  const thumbLeftPx = maxScroll > 0.001 ? (viewStart / maxScroll) * thumbMaxLeft : 0;

  const panFromMinimapClientX = (clientX: number, grabOffsetPx: number) => {
    const el = minimapRef.current;
    if (!el || maxScroll <= 0.001 || thumbMaxLeft <= 0) return;
    const rect = el.getBoundingClientRect();
    const nextLeft = Math.max(0, Math.min(thumbMaxLeft, clientX - rect.left - grabOffsetPx));
    setViewStart((nextLeft / thumbMaxLeft) * maxScroll);
  };

  const handleMinimapDown = (e: React.PointerEvent<HTMLDivElement>) => {
    const el = minimapRef.current;
    if (!el || maxScroll <= 0.001) return;
    el.setPointerCapture(e.pointerId);
    const rect = el.getBoundingClientRect();
    const relX = e.clientX - rect.left;
    const insideThumb = relX >= thumbLeftPx && relX <= thumbLeftPx + thumbWidthPx;
    const grabOffset = insideThumb ? relX - thumbLeftPx : thumbWidthPx / 2;
    minimapDragRef.current = { mode: insideThumb ? "thumb" : "track", grabOffsetPx: grabOffset };
    panFromMinimapClientX(e.clientX, grabOffset);
  };

  const handleMinimapMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!minimapDragRef.current) return;
    panFromMinimapClientX(e.clientX, minimapDragRef.current.grabOffsetPx);
  };

  const handleMinimapUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!minimapDragRef.current) return;
    minimapDragRef.current = null;
    try {
      minimapRef.current?.releasePointerCapture(e.pointerId);
    } catch {
      // ignore
    }
  };

  // Precision micro-trim helpers for the selected cue
  const nudgeSelectedEdge = (edge: "start" | "end", delta: number) => {
    if (!docEditable || !selectedEntry) return;
    const { cue, idx } = selectedEntry;
    const { minBound, maxBound } = getCueBounds(idx);
    if (edge === "start") {
      const next = Math.max(minBound, Math.min(cue.end - MIN_CUE_DURATION, cue.start + delta));
      editCue(cue.uid, { start: next }, true);
    } else {
      const next = Math.max(cue.start + MIN_CUE_DURATION, Math.min(maxBound, cue.end + delta));
      editCue(cue.uid, { end: next }, true);
    }
  };

  const snapSelectedEdgeToPlayhead = (edge: "start" | "end") => {
    if (!docEditable || !selectedEntry) return;
    const { cue, idx } = selectedEntry;
    const { minBound, maxBound } = getCueBounds(idx);
    if (edge === "start") {
      if (currentTime > cue.end - MIN_CUE_DURATION) {
        toast.info("当前播放头晚于字幕终点，请先移动播放头或调整终点");
        return;
      }
      const next = Math.max(minBound, Math.min(cue.end - MIN_CUE_DURATION, currentTime));
      editCue(cue.uid, { start: next }, true);
    } else {
      if (currentTime < cue.start + MIN_CUE_DURATION) {
        toast.info("当前播放头早于字幕起点，请先移动播放头或调整起点");
        return;
      }
      const next = Math.max(cue.start + MIN_CUE_DURATION, Math.min(maxBound, currentTime));
      editCue(cue.uid, { end: next }, true);
    }
  };

  const selectedDuration = selectedEntry ? Math.max(0, selectedEntry.cue.end - selectedEntry.cue.start) : 0;
  const playheadPct = totalDuration > 0 ? Math.max(0, Math.min(100, (currentTime / totalDuration) * 100)) : 0;
  const selectedPct =
    selectedEntry && totalDuration > 0
      ? Math.max(0, Math.min(100, (selectedEntry.cue.start / totalDuration) * 100))
      : null;

  return (
    <div
      ref={containerRef}
      data-waveform-timeline="true"
      className="relative flex flex-col overflow-hidden rounded-xl border border-line bg-surface shrink-0"
    >
      {/* Header Bar with Absolute Time-Scale Presets & Window Readout */}
      <div className="flex h-6.5 items-center justify-between gap-2 border-b border-line bg-canvas/70 px-2.5 text-[11px] text-ink-muted select-none">
        <div className="flex items-center gap-1.5 min-w-0">
          <AudioLines className="size-3.5 text-accent shrink-0" />
          <span className="font-medium text-ink shrink-0">波形时间轴</span>
          <span className="truncate text-ink-subtle">
            {peaksLoading
              ? "正在提取高精度波形峰值..."
              : docEditable
                ? "滚轮平移 · Ctrl+滚轮缩放 · 拖动边界或用下方微调栏调轴"
                : "只读模式 · 点击或滚轮浏览时间轴"}
          </span>
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <div className="inline-flex items-center rounded-md border border-line bg-subtle/80 p-0.5">
            {ZOOM_PRESETS.map((preset) => {
              const active = Math.abs(effectivePxPerSec - preset.pxPerSec) / preset.pxPerSec < 0.22;
              return (
                <button
                  key={preset.key}
                  type="button"
                  title={preset.title}
                  onClick={() => applyZoom(preset.pxPerSec)}
                  className={cn(
                    "rounded px-1.5 py-0 text-[10.5px] leading-4 transition-colors cursor-pointer",
                    active ? "bg-surface text-ink font-medium shadow-2xs" : "text-ink-muted hover:text-ink"
                  )}
                >
                  {preset.label}
                </button>
              );
            })}
          </div>

          <button
            type="button"
            onClick={() => applyZoom(effectivePxPerSec / 1.45)}
            title="缩小视野 (Ctrl+向下滚轮)"
            className="inline-flex size-5 items-center justify-center rounded hover:bg-subtle hover:text-ink cursor-pointer"
          >
            <ZoomOut className="size-3" />
          </button>
          <span
            data-waveform-span="true"
            title={`当前时间轴比例 ${Math.round(effectivePxPerSec)} px/s`}
            className="min-w-[54px] text-center font-mono text-[10.5px] tabular-nums text-ink"
          >
            窗口 {formatSpanLabel(visibleSpan)}
          </span>
          <button
            type="button"
            onClick={() => applyZoom(effectivePxPerSec * 1.45)}
            title="放大视野 (Ctrl+向上滚轮，最高 400 px/s)"
            className="inline-flex size-5 items-center justify-center rounded hover:bg-subtle hover:text-ink cursor-pointer"
          >
            <ZoomIn className="size-3" />
          </button>
          <button
            type="button"
            onClick={() => setShowTrimBar((v) => !v)}
            title={showTrimBar ? "收起起止轴精确微调栏" : "展开起止轴精确微调栏"}
            className={cn(
              "ml-0.5 rounded border px-1.5 py-0 text-[10.5px] leading-4 transition-colors cursor-pointer",
              showTrimBar
                ? "border-accent/35 bg-accent-soft text-accent-ink font-medium"
                : "border-line bg-surface text-ink-muted hover:text-ink"
            )}
          >
            微调栏
          </button>
        </div>
      </div>

      {/* Main High-DPI Waveform + Subtitle Blocks Canvas */}
      <canvas
        ref={canvasRef}
        style={{ height: `${canvasSize.height}px` }}
        onPointerDown={handlePointerDown}
        onDoubleClick={handleDoubleClick}
        onPointerMove={handlePointerMove}
        onPointerUp={(e) => finishDrag(e.pointerId)}
        onPointerCancel={(e) => finishDrag(e.pointerId)}
        className={cn("w-full block select-none", cursorStyle === "ew-resize" ? "cursor-ew-resize" : "cursor-pointer")}
      />

      {/* Interactive Full-Video Minimap / Scrollbar */}
      <div
        ref={minimapRef}
        data-waveform-minimap="true"
        onPointerDown={handleMinimapDown}
        onPointerMove={handleMinimapMove}
        onPointerUp={handleMinimapUp}
        onPointerCancel={handleMinimapUp}
        title="全景导航条：点击或拖动滑块可快速跨小时定位"
        className="relative h-3 w-full border-t border-line/70 bg-canvas/90 cursor-ew-resize select-none"
      >
        {selectedPct !== null ? (
          <span
            style={{ left: `${selectedPct}%` }}
            className="pointer-events-none absolute top-0 bottom-0 w-[2px] bg-accent/80"
          />
        ) : null}
        <span
          style={{ left: `${playheadPct}%` }}
          className="pointer-events-none absolute top-0 bottom-0 w-[1.5px] bg-rose-500/90"
        />
        <div
          data-waveform-thumb="true"
          style={{
            transform: `translate3d(${thumbLeftPx}px, 0, 0)`,
            width: `${thumbWidthPx}px`,
          }}
          className="absolute top-[2px] bottom-[2px] left-0 rounded-full bg-ink/25 hover:bg-ink/40 transition-colors"
        />
      </div>

      {/* Selected-Cue Precision Micro-Trim Bar (single-row, zero wrap/clipping) */}
      {selectedEntry && showTrimBar ? (
        <div
          data-waveform-trimbar="true"
          className="flex h-7 items-center justify-between gap-2 overflow-x-auto border-t border-line bg-canvas/60 px-2.5 text-[11px] select-none whitespace-nowrap"
        >
          <div className="flex items-center gap-1.5 shrink-0">
            <span className="font-mono font-semibold text-accent-ink tabular-nums">
              #{selectedEntry.idx + 1}
            </span>
            <span
              className={cn(
                "rounded px-1.5 py-0 font-mono text-[10px] tabular-nums",
                selectedDuration < 0.6 || selectedDuration > 7.5
                  ? "bg-warn/15 text-warn font-medium"
                  : "bg-subtle text-ink-muted"
              )}
              title="当前选中字幕时长"
            >
              {selectedDuration.toFixed(2)}s
            </span>
          </div>

          <div className="flex items-center gap-2.5 shrink-0">
            {/* Start Edge Precision Controls */}
            <div className="flex items-center gap-1">
              <span className="text-ink-subtle">起点</span>
              <button
                type="button"
                disabled={!docEditable}
                title="起点提前 0.1s（按住 Shift 微调 0.05s）"
                onClick={(e) => nudgeSelectedEdge("start", e.shiftKey ? -0.05 : -0.1)}
                className="inline-flex h-5 items-center gap-0.5 rounded border border-line bg-surface px-1 font-mono text-[10px] text-ink-muted hover:border-line-strong hover:text-ink disabled:opacity-40 cursor-pointer"
              >
                <Minus className="size-2.5" />
                0.1
              </button>
              <span
                data-trim-start="true"
                className="min-w-[44px] text-center font-mono text-[10.5px] font-medium text-ink tabular-nums"
              >
                {formatCueTimestamp(selectedEntry.cue.start)}
              </span>
              <button
                type="button"
                disabled={!docEditable}
                title="起点延后 0.1s（按住 Shift 微调 0.05s）"
                onClick={(e) => nudgeSelectedEdge("start", e.shiftKey ? 0.05 : 0.1)}
                className="inline-flex h-5 items-center gap-0.5 rounded border border-line bg-surface px-1 font-mono text-[10px] text-ink-muted hover:border-line-strong hover:text-ink disabled:opacity-40 cursor-pointer"
              >
                <Plus className="size-2.5" />
                0.1
              </button>
              <button
                type="button"
                disabled={!docEditable}
                title="将起点设为当前视频播放头时间"
                onClick={() => snapSelectedEdgeToPlayhead("start")}
                className="inline-flex h-5 items-center gap-0.5 rounded border border-line bg-surface px-1.5 text-[10px] text-ink-muted hover:border-accent/45 hover:text-accent-ink disabled:opacity-40 cursor-pointer"
              >
                <Crosshair className="size-2.5" />
                设为当前
              </button>
            </div>

            {/* End Edge Precision Controls */}
            <div className="flex items-center gap-1">
              <span className="text-ink-subtle">终点</span>
              <button
                type="button"
                disabled={!docEditable}
                title="终点提前 0.1s（按住 Shift 微调 0.05s）"
                onClick={(e) => nudgeSelectedEdge("end", e.shiftKey ? -0.05 : -0.1)}
                className="inline-flex h-5 items-center gap-0.5 rounded border border-line bg-surface px-1 font-mono text-[10px] text-ink-muted hover:border-line-strong hover:text-ink disabled:opacity-40 cursor-pointer"
              >
                <Minus className="size-2.5" />
                0.1
              </button>
              <span
                data-trim-end="true"
                className="min-w-[44px] text-center font-mono text-[10.5px] font-medium text-ink tabular-nums"
              >
                {formatCueTimestamp(selectedEntry.cue.end)}
              </span>
              <button
                type="button"
                disabled={!docEditable}
                title="终点延后 0.1s（按住 Shift 微调 0.05s）"
                onClick={(e) => nudgeSelectedEdge("end", e.shiftKey ? 0.05 : 0.1)}
                className="inline-flex h-5 items-center gap-0.5 rounded border border-line bg-surface px-1 font-mono text-[10px] text-ink-muted hover:border-line-strong hover:text-ink disabled:opacity-40 cursor-pointer"
              >
                <Plus className="size-2.5" />
                0.1
              </button>
              <button
                type="button"
                disabled={!docEditable}
                title="将终点设为当前视频播放头时间"
                onClick={() => snapSelectedEdgeToPlayhead("end")}
                className="inline-flex h-5 items-center gap-0.5 rounded border border-line bg-surface px-1.5 text-[10px] text-ink-muted hover:border-accent/45 hover:text-accent-ink disabled:opacity-40 cursor-pointer"
              >
                <Crosshair className="size-2.5" />
                设为当前
              </button>
            </div>
          </div>

          <button
            type="button"
            onClick={focusSelectedCue}
            title="将当前选中字幕居中并在密集时自动放大波形便于拖轴"
            className="inline-flex h-5 items-center gap-1 rounded border border-line bg-surface px-1.5 text-[10.5px] text-ink-muted hover:border-accent/45 hover:text-accent-ink cursor-pointer shrink-0"
          >
            <Focus className="size-3" />
            聚焦微调
          </button>
        </div>
      ) : null}

      {dragPreview ? (
        <div
          style={{ left: `${dragPreview.x}px` }}
          className="pointer-events-none absolute top-7.5 -translate-x-1/2 rounded-md border border-accent/40 bg-elevated/95 px-2 py-0.5 font-mono text-[10.5px] font-semibold text-accent-ink shadow-sm tabular-nums"
        >
          {dragPreview.label}
        </div>
      ) : null}
    </div>
  );
}
