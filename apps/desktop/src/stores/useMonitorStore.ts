import { create } from "zustand";
import { toast } from "sonner";
import type {
  ArtifactDocument,
  ProjectSummary,
  SplitEventItem,
  SubtitleDocument,
} from "@/lib/types";
import { useWorkbenchStore } from "./useWorkbenchStore";

export interface CueRow {
  uid: string;
  segmentId: number;
  eventId: string;
  start: number;
  end: number;
  rawEn: string;
  displayEn: string;
  en: string; // Effective displayed English (mirrors displayEn for QC helpers)
  zh: string;
  origStart: number;
  origEnd: number;
  origDisplayEn: string;
  origZh: string;
  coarse: boolean;
}

interface CueChange {
  uid: string;
  prevZh: string;
  nextZh: string;
  prevDisplayEn: string;
  nextDisplayEn: string;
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
  undoStack: UndoEntry[];
  redoStack: UndoEntry[];

  // Artifact Studio state
  selectedArtifactPath: string;
  artifactDoc: ArtifactDocument | null;
  artifactDraft: string;
  artifactLoading: boolean;
  artifactSaving: boolean;
  artifactMode: "preview" | "edit" | "split";

  openProject: (project: ProjectSummary) => Promise<void>;
  reloadCurrentProject: () => Promise<void>;
  syncProjectSummary: (projects: ProjectSummary[]) => void;
  setActiveView: (view: "subtitles" | "artifacts") => void;
  setSelectedCueUid: (uid: string) => void;
  editCue: (
    uid: string,
    patch: { zh?: string; displayEn?: string; start?: number; end?: number },
    recordUndo?: boolean
  ) => void;
  resetCueDisplayEn: (uid: string) => void;
  undo: () => void;
  redo: () => void;
  replaceAllInCues: (
    find: string,
    replaceWith: string,
    scope?: "zh" | "en",
    caseSensitive?: boolean
  ) => number;
  saveSubtitles: (reexport?: boolean) => Promise<boolean>;
  dirtyCount: () => number;
  isArtifactDirty: () => boolean;

  openArtifact: (filePath: string) => Promise<void>;
  setArtifactDraft: (content: string) => void;
  setArtifactMode: (mode: "preview" | "edit" | "split") => void;
  saveArtifact: () => Promise<boolean>;
}

export function isCueDirty(c: CueRow): boolean {
  return (
    c.zh !== c.origZh ||
    c.displayEn !== c.origDisplayEn ||
    c.start !== c.origStart ||
    c.end !== c.origEnd
  );
}

export function isCueEnglishCleaned(c: CueRow): boolean {
  return c.displayEn.trim() !== "" && c.displayEn.trim() !== c.rawEn.trim();
}

const CJK_BOUNDARY_RE = /[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]/;

/**
 * Join split cue translations back into a segment-level sentence without inserting
 * spurious ASCII spaces between CJK characters (while keeping spaces between Latin words).
 */
export function joinCueTranslations(parts: string[]): string {
  let out = "";
  for (const raw of parts) {
    const piece = raw.trim();
    if (!piece) continue;
    if (!out) {
      out = piece;
      continue;
    }
    const prevChar = out[out.length - 1];
    const nextChar = piece[0];
    if (CJK_BOUNDARY_RE.test(prevChar) || CJK_BOUNDARY_RE.test(nextChar)) {
      out += piece;
    } else {
      out += ` ${piece}`;
    }
  }
  return out;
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
              display_en: seg.text,
              zh: seg.translation,
            },
          ];
    for (const ev of evs) {
      const rawEn = ev.en || seg.text || "";
      const displayEn = (ev.display_en && ev.display_en.trim()) ? ev.display_en : rawEn;
      const zh = ev.zh || seg.translation || "";
      const start = Number(ev.start ?? seg.start ?? 0);
      const end = Number(ev.end ?? seg.end ?? 0);
      rows.push({
        uid: `${seg.id}::${ev.id}`,
        segmentId: seg.id,
        eventId: ev.id,
        start,
        end,
        rawEn,
        displayEn,
        en: displayEn,
        zh,
        origStart: start,
        origEnd: end,
        origDisplayEn: displayEn,
        origZh: zh,
        coarse: Boolean(ev.coarse) || coarse,
      });
    }
  }
  return rows;
}

let projectLoadSeq = 0;
let artifactLoadSeq = 0;

export const useMonitorStore = create<MonitorState>((set, get) => ({
  selectedProject: null,
  activeView: "subtitles",

  doc: null,
  docLoading: false,
  docSaving: false,
  cues: [],
  selectedCueUid: "",
  undoStack: [],
  redoStack: [],

  selectedArtifactPath: "",
  artifactDoc: null,
  artifactDraft: "",
  artifactLoading: false,
  artifactSaving: false,
  artifactMode: "preview",

  async openProject(project) {
    const api = useWorkbenchStore.getState().api;
    if (!api) return;
    const reqId = ++projectLoadSeq;
    // Invalidate any in-flight artifact request from a previous project
    artifactLoadSeq++;
    set({
      selectedProject: project,
      docLoading: true,
      cues: [],
      doc: null,
      undoStack: [],
      redoStack: [],
    });

    const subPath =
      project.primary_beautified ||
      project.artifacts?.beautified_jsons?.[0] ||
      project.artifacts?.asr_jsons?.[0] ||
      "";
    if (subPath) {
      try {
        const doc = await api.loadSubtitles(subPath);
        if (reqId !== projectLoadSeq) return;
        const cues = flattenSegments(doc);
        set({
          doc,
          cues,
          selectedCueUid: cues[0]?.uid || "",
          docLoading: false,
        });
      } catch (err) {
        if (reqId !== projectLoadSeq) return;
        set({ docLoading: false });
        toast.error(`读取字幕失败：${err instanceof Error ? err.message : String(err)}`);
      }
    } else {
      set({ docLoading: false });
    }

    if (reqId !== projectLoadSeq) return;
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

  async reloadCurrentProject() {
    const cur = get().selectedProject;
    if (!cur) return;
    await useWorkbenchStore.getState().refreshProjects();
    const fresh = useWorkbenchStore
      .getState()
      .projects.find((p) => p.path.toLowerCase() === cur.path.toLowerCase());
    await get().openProject(fresh || cur);
  },

  syncProjectSummary(projects) {
    const cur = get().selectedProject;
    if (!cur || !projects.length) return;
    const fresh = projects.find((p) => p.path.toLowerCase() === cur.path.toLowerCase());
    if (fresh && fresh !== cur) {
      set({ selectedProject: fresh });
    }
  },

  setActiveView(view) {
    set({ activeView: view });
  },

  setSelectedCueUid(uid) {
    set({ selectedCueUid: uid });
  },

  editCue(uid, patch, recordUndo = true) {
    const prevCues = get().cues;
    const idx = prevCues.findIndex((c) => c.uid === uid);
    if (idx < 0) return;
    const old = prevCues[idx];
    const nextZh = patch.zh !== undefined ? patch.zh : old.zh;
    const nextDisplayEn = patch.displayEn !== undefined ? patch.displayEn : old.displayEn;
    const nextStart = patch.start !== undefined ? Number(patch.start.toFixed(3)) : old.start;
    const nextEnd = patch.end !== undefined ? Number(patch.end.toFixed(3)) : old.end;
    if (
      nextZh === old.zh &&
      nextDisplayEn === old.displayEn &&
      nextStart === old.start &&
      nextEnd === old.end
    ) {
      return;
    }

    const updated = [...prevCues];
    updated[idx] = {
      ...old,
      zh: nextZh,
      displayEn: nextDisplayEn,
      en: nextDisplayEn,
      start: nextStart,
      end: nextEnd,
    };

    const change: CueChange = {
      uid,
      prevZh: old.zh,
      nextZh,
      prevDisplayEn: old.displayEn,
      nextDisplayEn,
      prevStart: old.start,
      nextStart,
      prevEnd: old.end,
      nextEnd,
    };

    const now = Date.now();
    const label =
      nextStart !== old.start || nextEnd !== old.end
        ? "调整时间轴"
        : nextDisplayEn !== old.displayEn
          ? "编辑英文"
          : "编辑译文";

    set((s) => {
      if (!recordUndo) return { cues: updated };
      const stack = s.undoStack;
      const top = stack[stack.length - 1];
      if (
        (label === "编辑译文" || label === "编辑英文") &&
        top &&
        top.label === label &&
        top.changes.length === 1 &&
        top.changes[0].uid === uid &&
        now - top.ts < 1200
      ) {
        const merged: UndoEntry = {
          label,
          ts: now,
          changes: [{ ...top.changes[0], nextZh, nextDisplayEn }],
        };
        return {
          cues: updated,
          undoStack: [...stack.slice(0, -1), merged],
          redoStack: [],
        };
      }
      const entry: UndoEntry = {
        label,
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

  resetCueDisplayEn(uid) {
    const cue = get().cues.find((c) => c.uid === uid);
    if (!cue || cue.displayEn === cue.rawEn) return;
    get().editCue(uid, { displayEn: cue.rawEn }, true);
  },

  undo() {
    const stack = get().undoStack;
    if (stack.length === 0) return;
    const last = stack[stack.length - 1];
    const map = new Map(last.changes.map((ch) => [ch.uid, ch]));
    set((s) => ({
      cues: s.cues.map((c) => {
        const ch = map.get(c.uid);
        return ch
          ? {
              ...c,
              zh: ch.prevZh,
              displayEn: ch.prevDisplayEn,
              en: ch.prevDisplayEn,
              start: ch.prevStart,
              end: ch.prevEnd,
            }
          : c;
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
        return ch
          ? {
              ...c,
              zh: ch.nextZh,
              displayEn: ch.nextDisplayEn,
              en: ch.nextDisplayEn,
              start: ch.nextStart,
              end: ch.nextEnd,
            }
          : c;
      }),
      redoStack: s.redoStack.slice(0, -1),
      undoStack: [...s.undoStack, last],
    }));
  },

  replaceAllInCues(find, replaceWith, scope = "zh", caseSensitive = false) {
    if (!find) return 0;
    const flags = caseSensitive ? "g" : "gi";
    const escaped = find.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const re = new RegExp(escaped, flags);
    const changes: CueChange[] = [];
    const nextCues = get().cues.map((c) => {
      const targetText = scope === "en" ? c.displayEn : c.zh;
      if (!re.test(targetText)) return c;
      re.lastIndex = 0;
      const replaced = targetText.replace(re, replaceWith);
      if (replaced === targetText) return c;
      const nextZh = scope === "zh" ? replaced : c.zh;
      const nextDisplayEn = scope === "en" ? replaced : c.displayEn;
      changes.push({
        uid: c.uid,
        prevZh: c.zh,
        nextZh,
        prevDisplayEn: c.displayEn,
        nextDisplayEn,
        prevStart: c.start,
        nextStart: c.start,
        prevEnd: c.end,
        nextEnd: c.end,
      });
      return { ...c, zh: nextZh, displayEn: nextDisplayEn, en: nextDisplayEn };
    });
    if (changes.length > 0) {
      const entry: UndoEntry = {
        label: `批量替换${scope === "en" ? "英文" : "译文"} (${changes.length} 条)`,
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

    const bySeg = new Map<number, CueRow[]>();
    for (const c of cues) {
      const list = bySeg.get(c.segmentId) || [];
      list.push(c);
      bySeg.set(c.segmentId, list);
    }

    const patches: Record<string, unknown>[] = [];
    for (const [segId, list] of bySeg.entries()) {
      if (!list.some(isCueDirty)) continue;
      patches.push({
        id: segId,
        translation: joinCueTranslations(list.map((c) => c.zh)),
        split_events: list.map((c) => ({
          id: c.eventId,
          zh: c.zh.trim(),
          display_en: c.displayEn.trim(),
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
      });
      toast.success(
        reexport
          ? `已保存 ${patches.length} 处改动并重新导出 ASS / SRT（已自动关联 Aegisub 视频）`
          : `已仅保存 ${patches.length} 处 JSON 改动（保留现有外部 ASS 文件）`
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
      if (isCueDirty(c)) n++;
    }
    return n;
  },

  isArtifactDirty() {
    const { artifactDoc, artifactDraft } = get();
    return Boolean(artifactDoc && artifactDoc.writable && artifactDraft !== artifactDoc.content);
  },

  async openArtifact(filePath) {
    const api = useWorkbenchStore.getState().api;
    if (!api || !filePath) return;
    const reqId = ++artifactLoadSeq;
    set({ selectedArtifactPath: filePath, artifactLoading: true });
    try {
      const doc = await api.readArtifact(filePath);
      if (reqId !== artifactLoadSeq) return;
      set({
        artifactDoc: doc,
        artifactDraft: doc.content || "",
        artifactLoading: false,
      });
    } catch (err) {
      if (reqId !== artifactLoadSeq) return;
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
