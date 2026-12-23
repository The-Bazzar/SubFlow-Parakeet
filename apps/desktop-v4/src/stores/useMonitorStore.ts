import { create } from "zustand";
import { toast } from "sonner";
import type {
  ArtifactDocument,
  ProjectSummary,
  SplitEventItem,
  SubtitleDocument,
  WaveformPeaksResponse,
} from "@/lib/types";
import { useWorkbenchStore } from "./useWorkbenchStore";

export interface CueRow {
  uid: string;
  segmentId: number;
  eventId: string;
  start: number;
  end: number;
  en: string;
  zh: string;
  origStart: number;
  origEnd: number;
  origZh: string;
  coarse: boolean;
}

interface CueChange {
  uid: string;
  prevZh: string;
  nextZh: string;
  prevStart: number;
  nextStart: number;
  prevEnd: number;
  nextEnd: number;
}

interface UndoEntry {
  label: string;
  changes: CueChange[];
  ts: number;
}

interface MonitorState {
  selectedProject: ProjectSummary | null;
  activeView: "subtitles" | "artifacts";

  doc: SubtitleDocument | null;
  docLoading: boolean;
  docSaving: boolean;
  cues: CueRow[];
  selectedCueUid: string;
  selectionSource: "list" | "timeline" | "auto";
  selectionSeq: number;
  undoStack: UndoEntry[];
  redoStack: UndoEntry[];

  // Video & Waveform state
  currentTime: number;
  duration: number;
  isPlaying: boolean;
  seekRequest: { time: number; autoPlay?: boolean; seq: number } | null;
  playWindow: { start: number; end: number; loop: boolean; cueUid: string; seq: number } | null;
  peaks: WaveformPeaksResponse | null;
  peaksLoading: boolean;

  // Artifact Studio state
  selectedArtifactPath: string;
  artifactDoc: ArtifactDocument | null;
  artifactDraft: string;
  artifactLoading: boolean;
  artifactSaving: boolean;
  artifactMode: "preview" | "edit" | "split";

  openProject: (project: ProjectSummary) => Promise<void>;
  setActiveView: (view: "subtitles" | "artifacts") => void;
  setSelectedCueUid: (uid: string, source?: "list" | "timeline" | "auto") => void;
  editCue: (uid: string, patch: { zh?: string; start?: number; end?: number }, recordUndo?: boolean) => void;
  undo: () => void;
  redo: () => void;
  replaceAllInTarget: (find: string, replaceWith: string, caseSensitive?: boolean) => number;
  saveSubtitles: (reexport?: boolean) => Promise<boolean>;
  dirtyCount: () => number;
  isArtifactDirty: () => boolean;

  setPlaybackState: (time: number, duration?: number, isPlaying?: boolean) => void;
  requestSeek: (time: number, autoPlay?: boolean) => void;
  playCueRange: (cueUid: string, start: number, end: number, loop?: boolean) => void;
  playSelectedCue: (loop?: boolean) => void;
  clearPlayWindow: () => void;
  nudgeSelectedEdge: (edge: "start" | "end", delta: number) => void;
  snapSelectedEdgeToPlayhead: (edge: "start" | "end") => { ok: boolean; reason?: string };
  stepSelectedCue: (delta: -1 | 1) => void;
  loadWaveform: (mediaPath: string) => Promise<void>;

  openArtifact: (filePath: string) => Promise<void>;
  setArtifactDraft: (content: string) => void;
  setArtifactMode: (mode: "preview" | "edit" | "split") => void;
  saveArtifact: () => Promise<boolean>;
}

function flattenSegments(doc: SubtitleDocument): CueRow[] {
  const rows: CueRow[] = [];
  for (const seg of doc.segments || []) {
    const coarse = (seg.timing_quality || seg.segment_timing?.quality || "").toLowerCase() === "coarse";
    const evs: SplitEventItem[] =
      seg.split_events && seg.split_events.length > 0
        ? seg.split_events
        : [
            {
              id: `${seg.id}:0`,
              start: seg.start,
              end: seg.end,
              en: seg.text,
              zh: seg.translation,
            },
          ];
    for (const ev of evs) {
      rows.push({
        uid: `${seg.id}::${ev.id}`,
        segmentId: seg.id,
        eventId: ev.id,
        start: Number(ev.start ?? seg.start ?? 0),
        end: Number(ev.end ?? seg.end ?? 0),
        en: ev.display_en || ev.en || seg.text || "",
        zh: ev.zh || seg.translation || "",
        origStart: Number(ev.start ?? seg.start ?? 0),
        origEnd: Number(ev.end ?? seg.end ?? 0),
        origZh: ev.zh || seg.translation || "",
        coarse: Boolean(ev.coarse) || coarse,
      });
    }
  }
  return rows;
}

export const useMonitorStore = create<MonitorState>((set, get) => ({
  selectedProject: null,
  activeView: "subtitles",

  doc: null,
  docLoading: false,
  docSaving: false,
  cues: [],
  selectedCueUid: "",
  selectionSource: "auto",
  selectionSeq: 0,
  undoStack: [],
  redoStack: [],

  currentTime: 0,
  duration: 0,
  isPlaying: false,
  seekRequest: null,
  playWindow: null,
  peaks: null,
  peaksLoading: false,

  selectedArtifactPath: "",
  artifactDoc: null,
  artifactDraft: "",
  artifactLoading: false,
  artifactSaving: false,
  artifactMode: "preview",

  async openProject(project) {
    const api = useWorkbenchStore.getState().api;
    if (!api) return;
    set({
      selectedProject: project,
      docLoading: true,
      cues: [],
      doc: null,
      undoStack: [],
      redoStack: [],
      peaks: null,
      currentTime: 0,
      duration: 0,
      isPlaying: false,
      playWindow: null,
    });

    const subPath =
      project.primary_beautified ||
      project.artifacts?.beautified_jsons?.[0] ||
      project.artifacts?.asr_jsons?.[0] ||
      "";
    if (subPath) {
      try {
        const doc = await api.loadSubtitles(subPath);
        const cues = flattenSegments(doc);
        const maxCueEnd = cues.reduce((mx, c) => (c.end > mx ? c.end : mx), 0);
        set((s) => ({
          doc,
          cues,
          selectedCueUid: cues[0]?.uid || "",
          selectionSource: "auto",
          selectionSeq: s.selectionSeq + 1,
          duration: Math.max(s.duration, maxCueEnd),
          docLoading: false,
        }));
      } catch (err) {
        set({ docLoading: false });
        toast.error(`读取字幕失败：${err instanceof Error ? err.message : String(err)}`);
      }
    } else {
      set({ docLoading: false });
    }

    const mediaPath =
      project.primary_video ||
      project.artifacts?.videos?.[0]?.path ||
      get().doc?.videos?.[0]?.path ||
      "";
    if (mediaPath) {
      void get().loadWaveform(mediaPath);
    }

    // Preload default artifact (glossary.md > descriptions > source_review > web_evidence > harness trace)
    const defaultArt =
      project.artifacts?.glossary ||
      project.artifacts?.descriptions?.[0] ||
      project.artifacts?.source_review ||
      project.artifacts?.web_evidence ||
      project.artifacts?.scenes ||
      project.artifacts?.log ||
      project.artifacts?.harness_traces?.[0] ||
      "";
    if (defaultArt) {
      void get().openArtifact(defaultArt);
    } else {
      set({ selectedArtifactPath: "", artifactDoc: null, artifactDraft: "" });
    }
  },

  setActiveView(view) {
    set({ activeView: view });
  },

  setSelectedCueUid(uid, source = "auto") {
    set((s) => ({
      selectedCueUid: uid,
      selectionSource: source,
      selectionSeq: s.selectionSeq + 1,
    }));
  },

  editCue(uid, patch, recordUndo = true) {
    const prevCues = get().cues;
    const idx = prevCues.findIndex((c) => c.uid === uid);
    if (idx < 0) return;
    const old = prevCues[idx];
    const nextZh = patch.zh !== undefined ? patch.zh : old.zh;
    const nextStart = patch.start !== undefined ? Number(patch.start.toFixed(3)) : old.start;
    const nextEnd = patch.end !== undefined ? Number(patch.end.toFixed(3)) : old.end;
    if (nextZh === old.zh && nextStart === old.start && nextEnd === old.end) return;

    const updated = [...prevCues];
    updated[idx] = { ...old, zh: nextZh, start: nextStart, end: nextEnd };

    const change: CueChange = {
      uid,
      prevZh: old.zh,
      nextZh,
      prevStart: old.start,
      nextStart,
      prevEnd: old.end,
      nextEnd,
    };

    const now = Date.now();
    const isTextOnly = nextStart === old.start && nextEnd === old.end;

    set((s) => {
      if (!recordUndo) return { cues: updated };
      const stack = s.undoStack;
      const top = stack[stack.length - 1];
      if (
        isTextOnly &&
        top &&
        top.label === "编辑译文" &&
        top.changes.length === 1 &&
        top.changes[0].uid === uid &&
        now - top.ts < 1200
      ) {
        const merged: UndoEntry = {
          label: "编辑译文",
          ts: now,
          changes: [{ ...top.changes[0], nextZh }],
        };
        return {
          cues: updated,
          undoStack: [...stack.slice(0, -1), merged],
          redoStack: [],
        };
      }
      const entry: UndoEntry = {
        label: isTextOnly ? "编辑译文" : "调整时间轴",
        ts: now,
        changes: [change],
      };
      return {
        cues: updated,
        undoStack: [...stack.slice(-199), entry],
        redoStack: [],
      };
    });
  },

  undo() {
    const stack = get().undoStack;
    if (stack.length === 0) return;
    const last = stack[stack.length - 1];
    const map = new Map(last.changes.map((ch) => [ch.uid, ch]));
    set((s) => ({
      cues: s.cues.map((c) => {
        const ch = map.get(c.uid);
        return ch ? { ...c, zh: ch.prevZh, start: ch.prevStart, end: ch.prevEnd } : c;
      }),
      undoStack: s.undoStack.slice(0, -1),
      redoStack: [...s.redoStack, last],
    }));
  },

  redo() {
    const stack = get().redoStack;
    if (stack.length === 0) return;
    const last = stack[stack.length - 1];
    const map = new Map(last.changes.map((ch) => [ch.uid, ch]));
    set((s) => ({
      cues: s.cues.map((c) => {
        const ch = map.get(c.uid);
        return ch ? { ...c, zh: ch.nextZh, start: ch.nextStart, end: ch.nextEnd } : c;
      }),
      redoStack: s.redoStack.slice(0, -1),
      undoStack: [...s.undoStack, last],
    }));
  },

  replaceAllInTarget(find, replaceWith, caseSensitive = false) {
    if (!find) return 0;
    const flags = caseSensitive ? "g" : "gi";
    const escaped = find.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const re = new RegExp(escaped, flags);
    const changes: CueChange[] = [];
    const nextCues = get().cues.map((c) => {
      if (!re.test(c.zh)) return c;
      re.lastIndex = 0;
      const replaced = c.zh.replace(re, replaceWith);
      if (replaced !== c.zh) {
        changes.push({
          uid: c.uid,
          prevZh: c.zh,
          nextZh: replaced,
          prevStart: c.start,
          nextStart: c.start,
          prevEnd: c.end,
          nextEnd: c.end,
        });
      }
      return { ...c, zh: replaced };
    });
    if (changes.length > 0) {
      const entry: UndoEntry = {
        label: `批量替换 (${changes.length} 条)`,
        ts: Date.now(),
        changes,
      };
      set((s) => ({
        cues: nextCues,
        undoStack: [...s.undoStack.slice(-199), entry],
        redoStack: [],
      }));
    }
    return changes.length;
  },

  async saveSubtitles(reexport = true) {
    const api = useWorkbenchStore.getState().api;
    const { doc, cues } = get();
    if (!api || !doc || !doc.editable) return false;

    // Group modified cues by segmentId
    const bySeg = new Map<number, CueRow[]>();
    for (const c of cues) {
      const list = bySeg.get(c.segmentId) || [];
      list.push(c);
      bySeg.set(c.segmentId, list);
    }

    const patches: Record<string, unknown>[] = [];
    for (const [segId, list] of bySeg.entries()) {
      const dirty = list.some(
        (c) => c.zh !== c.origZh || c.start !== c.origStart || c.end !== c.origEnd
      );
      if (!dirty) continue;
      patches.push({
        id: segId,
        translation: list.map((c) => c.zh.trim()).filter(Boolean).join(" "),
        split_events: list.map((c) => ({
          id: c.eventId,
          zh: c.zh.trim(),
          start: c.start,
          end: c.end,
        })),
      });
    }

    if (patches.length === 0) {
      toast.info("没有需要保存的字幕改动");
      return true;
    }

    set({ docSaving: true });
    try {
      const res = await api.saveSubtitles(doc.path, doc.sha256, patches, reexport);
      const refreshedCues = flattenSegments(res);
      set({
        doc: res,
        cues: refreshedCues,
        docSaving: false,
        undoStack: [],
        redoStack: [],
      });
      toast.success(
        reexport
          ? `已保存 ${patches.length} 处改动并重新导出 ASS / SRT`
          : `已保存 ${patches.length} 处字幕改动`
      );
      return true;
    } catch (err) {
      set({ docSaving: false });
      toast.error(`保存字幕失败：${err instanceof Error ? err.message : String(err)}`);
      return false;
    }
  },

  dirtyCount() {
    let n = 0;
    for (const c of get().cues) {
      if (c.zh !== c.origZh || c.start !== c.origStart || c.end !== c.origEnd) n++;
    }
    return n;
  },

  isArtifactDirty() {
    const { artifactDoc, artifactDraft } = get();
    return Boolean(artifactDoc && artifactDoc.writable && artifactDraft !== artifactDoc.content);
  },

  setPlaybackState(time, duration, isPlaying) {
    set((s) => {
      const safeDuration =
        duration !== undefined && Number.isFinite(duration) && duration > 0
          ? Math.max(s.duration, duration)
          : s.duration;
      return {
        currentTime: time,
        duration: safeDuration,
        isPlaying: isPlaying !== undefined ? isPlaying : s.isPlaying,
      };
    });
  },

  requestSeek(time, autoPlay) {
    const safe = Math.max(0, time);
    set((s) => ({
      currentTime: safe,
      playWindow: null,
      seekRequest: { time: safe, autoPlay, seq: (s.seekRequest?.seq || 0) + 1 },
    }));
  },

  playCueRange(cueUid, start, end, loop = false) {
    const safeStart = Math.max(0, start);
    const safeEnd = Math.max(safeStart + 0.12, end);
    set((s) => ({
      selectedCueUid: cueUid,
      currentTime: safeStart,
      playWindow: {
        cueUid,
        start: safeStart,
        end: safeEnd,
        loop,
        seq: (s.playWindow?.seq || 0) + 1,
      },
    }));
  },

  playSelectedCue(loop = false) {
    const { cues, selectedCueUid, playCueRange } = get();
    const cue = cues.find((c) => c.uid === selectedCueUid) || cues[0];
    if (!cue) return;
    playCueRange(cue.uid, cue.start, cue.end, loop);
  },

  clearPlayWindow() {
    if (get().playWindow !== null) {
      set({ playWindow: null });
    }
  },

  nudgeSelectedEdge(edge, delta) {
    const { doc, cues, selectedCueUid, duration, peaks, editCue } = get();
    if (!doc?.editable) return;
    const idx = cues.findIndex((c) => c.uid === selectedCueUid);
    if (idx < 0) return;
    const cue = cues[idx];
    const maxCueEnd = cues.reduce((mx, c) => (c.end > mx ? c.end : mx), 0);
    const totalDur = Math.max(duration, peaks?.duration || 0, maxCueEnd, 10);
    const prevCue = idx > 0 ? cues[idx - 1] : null;
    const nextCue = idx < cues.length - 1 ? cues[idx + 1] : null;
    const minBound = prevCue && prevCue.segmentId === cue.segmentId ? prevCue.end + 0.02 : 0;
    const maxBound = nextCue && nextCue.segmentId === cue.segmentId ? nextCue.start - 0.02 : totalDur;
    if (edge === "start") {
      const next = Math.max(minBound, Math.min(cue.end - 0.15, cue.start + delta));
      editCue(cue.uid, { start: next }, true);
    } else {
      const next = Math.max(cue.start + 0.15, Math.min(maxBound, cue.end + delta));
      editCue(cue.uid, { end: next }, true);
    }
  },

  snapSelectedEdgeToPlayhead(edge) {
    const { doc, cues, selectedCueUid, currentTime, duration, peaks, editCue } = get();
    if (!doc?.editable) return { ok: false, reason: "当前字幕为只读模式" };
    const idx = cues.findIndex((c) => c.uid === selectedCueUid);
    if (idx < 0) return { ok: false, reason: "请先选中一条字幕" };
    const cue = cues[idx];
    const maxCueEnd = cues.reduce((mx, c) => (c.end > mx ? c.end : mx), 0);
    const totalDur = Math.max(duration, peaks?.duration || 0, maxCueEnd, 10);
    const prevCue = idx > 0 ? cues[idx - 1] : null;
    const nextCue = idx < cues.length - 1 ? cues[idx + 1] : null;
    const minBound = prevCue && prevCue.segmentId === cue.segmentId ? prevCue.end + 0.02 : 0;
    const maxBound = nextCue && nextCue.segmentId === cue.segmentId ? nextCue.start - 0.02 : totalDur;
    if (edge === "start") {
      if (currentTime > cue.end - 0.15) {
        return { ok: false, reason: "当前播放头晚于字幕终点，请先移动播放头或调整终点" };
      }
      const next = Math.max(minBound, Math.min(cue.end - 0.15, currentTime));
      editCue(cue.uid, { start: next }, true);
      return { ok: true };
    }
    if (currentTime < cue.start + 0.15) {
      return { ok: false, reason: "当前播放头早于字幕起点，请先移动播放头或调整起点" };
    }
    const next = Math.max(cue.start + 0.15, Math.min(maxBound, currentTime));
    editCue(cue.uid, { end: next }, true);
    return { ok: true };
  },

  stepSelectedCue(delta) {
    const { cues, selectedCueUid, setSelectedCueUid } = get();
    if (cues.length === 0) return;
    const cur = cues.findIndex((c) => c.uid === selectedCueUid);
    const nextIdx = Math.max(0, Math.min(cues.length - 1, (cur < 0 ? 0 : cur) + delta));
    setSelectedCueUid(cues[nextIdx].uid, "timeline");
  },

  async loadWaveform(mediaPath) {
    const api = useWorkbenchStore.getState().api;
    if (!api || !mediaPath) return;
    set({ peaksLoading: true });
    try {
      const peaks = await api.getWaveformPeaks(mediaPath, 0);
      set((s) => ({
        peaks,
        peaksLoading: false,
        duration: Math.max(s.duration, peaks.duration || 0),
      }));
    } catch {
      set({ peaksLoading: false });
    }
  },

  async openArtifact(filePath) {
    const api = useWorkbenchStore.getState().api;
    if (!api || !filePath) return;
    set({ selectedArtifactPath: filePath, artifactLoading: true });
    try {
      const doc = await api.readArtifact(filePath);
      set({
        artifactDoc: doc,
        artifactDraft: doc.content || "",
        artifactLoading: false,
      });
    } catch (err) {
      set({ artifactLoading: false });
      toast.error(`读取附属文件失败：${err instanceof Error ? err.message : String(err)}`);
    }
  },

  setArtifactDraft(content) {
    set({ artifactDraft: content });
  },

  setArtifactMode(mode) {
    set({ artifactMode: mode });
  },

  async saveArtifact() {
    const api = useWorkbenchStore.getState().api;
    const { artifactDoc, artifactDraft } = get();
    if (!api || !artifactDoc || !artifactDoc.writable) return false;
    set({ artifactSaving: true });
    try {
      const res = await api.writeArtifact(artifactDoc.path, artifactDraft, artifactDoc.sha256);
      set({ artifactDoc: res, artifactDraft: res.content, artifactSaving: false });
      toast.success(`已保存 ${res.name}`);
      return true;
    } catch (err) {
      set({ artifactSaving: false });
      toast.error(`保存失败：${err instanceof Error ? err.message : String(err)}`);
      return false;
    }
  },
}));
