import { create } from "zustand";
import { toast } from "sonner";
import { ApiError } from "@/lib/api";
import type {
  ArtifactDocument,
  CueQaFlag,
  ProjectSummary,
  SplitEventItem,
  SubtitleDocument,
} from "@/lib/types";
import { basename } from "@/lib/utils";
import { useWorkbenchStore } from "./useWorkbenchStore";

export type AssConflictResolution = "json_only" | "save_new" | "overwrite" | "cancel";

export interface SaveSubtitlesOptions {
  assPolicy?: "protect" | "overwrite" | "save_new";
  overwriteAssSha256?: string | null;
}

export interface PendingAssConflict {
  assPath: string;
  assSha256: string;
  conflictingPaths: string[];
  reason: string;
  detail: string;
  attempt: number;
  reprompted: boolean;
  resolving: boolean;
  resolve: (saved: boolean) => void;
}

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
  qaFlags?: CueQaFlag[];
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
  pendingAssConflict: PendingAssConflict | null;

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
  saveSubtitles: (reexport?: boolean, options?: SaveSubtitlesOptions) => Promise<boolean>;
  resolveAssConflict: (action: AssConflictResolution) => Promise<boolean>;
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
        qaFlags: ev.qa_flags,
      });
    }
  }
  return rows;
}

function buildDirtyPatches(cues: CueRow[]): Record<string, unknown>[] {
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
  return patches;
}

function extractAssConflict(
  err: unknown
): Omit<PendingAssConflict, "resolve" | "attempt" | "reprompted" | "resolving"> | null {
  if (!(err instanceof ApiError)) return null;
  if (err.status !== 409 || err.code !== "ass_external_conflict") return null;
  const payload = err.payload || {};
  const assPath = typeof payload.ass_path === "string" ? payload.ass_path : "";
  const rawPaths = payload.conflicting_paths;
  const conflictingPaths = Array.isArray(rawPaths)
    ? rawPaths.filter((item): item is string => typeof item === "string" && item.length > 0)
    : assPath
      ? [assPath]
      : [];
  return {
    assPath,
    assSha256: typeof payload.ass_sha256 === "string" ? payload.ass_sha256 : "",
    conflictingPaths: conflictingPaths.length > 0 ? conflictingPaths : assPath ? [assPath] : [],
    reason: typeof payload.reason === "string" ? payload.reason : "content_changed",
    detail: typeof payload.detail === "string" ? payload.detail : err.message,
  };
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
  pendingAssConflict: null,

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

  async saveSubtitles(reexport = true, options) {
    if (get().docSaving || get().pendingAssConflict) return false;
    const api = useWorkbenchStore.getState().api;
    const { doc, cues } = get();
    if (!api || !doc || !doc.editable) return false;

    const patches = buildDirtyPatches(cues);
    if (patches.length === 0) {
      toast.info("没有需要保存的字幕改动");
      return true;
    }

    const assPolicy = options?.assPolicy ?? "protect";
    set({ docSaving: true });
    try {
      const res = await api.saveSubtitles(
        doc.path,
        doc.sha256,
        patches,
        reexport,
        reexport
          ? {
              assPolicy,
              overwriteAssSha256: options?.overwriteAssSha256 ?? null,
            }
          : undefined
      );
      const refreshedCues = flattenSegments(res);
      set({
        doc: res,
        cues: refreshedCues,
        docSaving: false,
      });
      if (!reexport) {
        toast.success(`已仅保存 ${patches.length} 处 JSON 改动（保留现有外部 ASS 文件）`);
      } else if (assPolicy === "save_new") {
        const savedName = res.saved_ass_path ? basename(res.saved_ass_path) : "";
        toast.success(
          savedName
            ? `已保存 ${patches.length} 处改动并另存新版 ASS（${savedName}，已保留原外部 ASS）`
            : `已保存 ${patches.length} 处改动并另存新版 ASS（保留现有外部 ASS 文件）`
        );
      } else {
        toast.success(
          `已保存 ${patches.length} 处改动并重新导出 ASS / SRT（已自动关联 Aegisub 视频）`
        );
      }
      return true;
    } catch (err) {
      set({ docSaving: false });
      const conflict = extractAssConflict(err);
      if (conflict && reexport && assPolicy !== "save_new") {
        if (assPolicy === "overwrite") {
          toast.warning("检测到外部 ASS 在确认期间再次发生变更，请重新确认");
        }
        return new Promise<boolean>((resolve) => {
          set({
            pendingAssConflict: {
              ...conflict,
              attempt: 1,
              reprompted: assPolicy === "overwrite",
              resolving: false,
              resolve,
            },
          });
        });
      }
      toast.error(`保存字幕失败：${err instanceof Error ? err.message : String(err)}`);
      return false;
    }
  },

  async resolveAssConflict(action) {
    const conflict = get().pendingAssConflict;
    if (!conflict || conflict.resolving) return false;
    if (action === "cancel") {
      set({ pendingAssConflict: null });
      conflict.resolve(false);
      return false;
    }
    const api = useWorkbenchStore.getState().api;
    const { doc, cues } = get();
    if (!api || !doc || !doc.editable) {
      set({ pendingAssConflict: null });
      conflict.resolve(false);
      return false;
    }
    const patches = buildDirtyPatches(cues);
    if (patches.length === 0) {
      set({ pendingAssConflict: null });
      conflict.resolve(true);
      return true;
    }
    const reexport = action !== "json_only";
    const reqOptions: SaveSubtitlesOptions | undefined = !reexport
      ? undefined
      : action === "save_new"
        ? { assPolicy: "save_new" }
        : {
            assPolicy: "overwrite",
            overwriteAssSha256: conflict.assSha256,
          };

    set({
      docSaving: true,
      pendingAssConflict: { ...conflict, resolving: true },
    });
    try {
      const res = await api.saveSubtitles(doc.path, doc.sha256, patches, reexport, reqOptions);
      set({
        doc: res,
        cues: flattenSegments(res),
        docSaving: false,
        pendingAssConflict: null,
      });
      if (!reexport) {
        toast.success(`已仅保存 ${patches.length} 处 JSON 改动（保留现有外部 ASS 文件）`);
      } else if (action === "save_new") {
        const savedName = res.saved_ass_path ? basename(res.saved_ass_path) : "";
        toast.success(
          savedName
            ? `已保存 ${patches.length} 处改动并另存新版 ASS（${savedName}，已保留原外部 ASS）`
            : `已保存 ${patches.length} 处改动并另存新版 ASS（保留现有外部 ASS 文件）`
        );
      } else {
        toast.success(
          `已保存 ${patches.length} 处改动并重新导出 ASS / SRT（已自动关联 Aegisub 视频）`
        );
      }
      conflict.resolve(true);
      return true;
    } catch (err) {
      const fresh = extractAssConflict(err);
      if (fresh && action === "overwrite") {
        // Update conflict in place while retaining the original resolve callback (no nested promise deadlock).
        set({
          docSaving: false,
          pendingAssConflict: {
            ...fresh,
            attempt: conflict.attempt + 1,
            reprompted: true,
            resolving: false,
            resolve: conflict.resolve,
          },
        });
        toast.warning("检测到外部 ASS 在确认期间再次发生变更，请重新确认");
        return false;
      }
      set({ docSaving: false, pendingAssConflict: null });
      toast.error(`保存字幕失败：${err instanceof Error ? err.message : String(err)}`);
      conflict.resolve(false);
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
