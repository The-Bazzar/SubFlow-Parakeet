import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ArtifactDocument, ProjectSummary, SubtitleDocument } from "@/lib/types";
import { isCueDirty, isCueEnglishCleaned, joinCueTranslations, useMonitorStore } from "../useMonitorStore";
import { useWorkbenchStore } from "../useWorkbenchStore";

vi.mock("sonner", () => ({
  toast: {
    info: vi.fn(),
    success: vi.fn(),
    error: vi.fn(),
  },
}));

function makeProject(overrides: Partial<ProjectSummary> = {}): ProjectSummary {
  return {
    name: "Demo_Video",
    path: "/ws/Demo_Video",
    primary_video: "/ws/Demo_Video/demo.mp4",
    primary_beautified: "/ws/Demo_Video/demo.beautified.json",
    badges: {
      has_video: true,
      has_beautified: true,
      has_glossary: true,
      has_ass: true,
    },
    artifacts: {
      videos: [{ name: "demo.mp4", path: "/ws/Demo_Video/demo.mp4", ext: ".mp4", size: 1024, role: "source" }],
      beautified_jsons: ["/ws/Demo_Video/demo.beautified.json"],
      asr_jsons: [],
      srt_files: [],
      ass_files: ["/ws/Demo_Video/demo.en-zh.ass"],
      glossary: "/ws/Demo_Video/glossary.md",
      descriptions: [],
      source_review: null,
      web_evidence: null,
      scenes: null,
      log: null,
      harness_traces: [],
    },
    ...overrides,
  };
}

function makeSubtitleDoc(overrides: Partial<SubtitleDocument> = {}): SubtitleDocument {
  return {
    path: "/ws/Demo_Video/demo.beautified.json",
    sha256: "sha-v1",
    editable: true,
    source_lang: "en",
    target_lang: "zh",
    segments: [
      {
        id: 1,
        start: 0.5,
        end: 4.0,
        text: "Hello C++ world.",
        translation: "你好 C++ 世界。",
        timing_quality: "fine",
        split_events: [
          {
            id: "1:0",
            start: 0.5,
            end: 2.0,
            en: "Hello C++",
            display_en: "Hello C++",
            zh: "你好 C++",
          },
          {
            id: "1:1",
            start: 2.0,
            end: 4.0,
            en: "uh world.",
            display_en: "world.",
            zh: "世界。",
          },
        ],
      },
      {
        id: 2,
        start: 4.2,
        end: 6.0,
        text: "Unchanged line.",
        translation: "保持不变。",
        timing_quality: "coarse",
        split_events: [],
      },
    ],
    ...overrides,
  };
}

function makeArtifactDoc(overrides: Partial<ArtifactDocument> = {}): ArtifactDocument {
  return {
    path: "/ws/Demo_Video/glossary.md",
    name: "glossary.md",
    writable: true,
    sha256: "art-sha-1",
    content: "# 术语表\n\n- Demo: 示例\n",
    ...overrides,
  };
}

describe("useMonitorStore", () => {
  const mockApi = {
    loadSubtitles: vi.fn(),
    saveSubtitles: vi.fn(),
    readArtifact: vi.fn(),
    writeArtifact: vi.fn(),
  };

  beforeEach(() => {
    vi.clearAllMocks();
    useWorkbenchStore.setState({
      api: mockApi as never,
      projects: [],
    });
    useMonitorStore.setState({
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
    });
  });

  it("opens a project, flattens segments with cleaned English detection, and loads default artifact", async () => {
    const project = makeProject();
    mockApi.loadSubtitles.mockResolvedValue(makeSubtitleDoc());
    mockApi.readArtifact.mockResolvedValue(makeArtifactDoc());

    await useMonitorStore.getState().openProject(project);
    await Promise.resolve();

    const state = useMonitorStore.getState();
    expect(state.cues).toHaveLength(3);
    expect(state.selectedCueUid).toBe("1::1:0");
    expect(state.cues[0].coarse).toBe(false);
    expect(isCueEnglishCleaned(state.cues[0])).toBe(false);
    expect(state.cues[1].rawEn).toBe("uh world.");
    expect(state.cues[1].displayEn).toBe("world.");
    expect(isCueEnglishCleaned(state.cues[1])).toBe(true);
    expect(state.cues[2].uid).toBe("2::2:0");
    expect(state.cues[2].coarse).toBe(true);
    expect(mockApi.readArtifact).toHaveBeenCalledWith("/ws/Demo_Video/glossary.md");
  });

  it("supports editCue, resetCueDisplayEn, undo, and redo while tracking dirty state", async () => {
    mockApi.loadSubtitles.mockResolvedValue(makeSubtitleDoc());
    mockApi.readArtifact.mockResolvedValue(makeArtifactDoc());
    await useMonitorStore.getState().openProject(makeProject());

    const store = useMonitorStore.getState();
    store.editCue("1::1:0", { zh: "哈喽 C++" });
    expect(useMonitorStore.getState().dirtyCount()).toBe(1);
    expect(isCueDirty(useMonitorStore.getState().cues[0])).toBe(true);

    // Edit timing on a different cue pushes a distinct undo entry
    store.editCue("1::1:1", { start: 2.1234, end: 3.9876 });
    expect(useMonitorStore.getState().cues[1].start).toBe(2.123);
    expect(useMonitorStore.getState().cues[1].end).toBe(3.988);
    expect(useMonitorStore.getState().dirtyCount()).toBe(2);
    expect(useMonitorStore.getState().undoStack).toHaveLength(2);

    // Reset cleaned English back to raw ASR English
    store.resetCueDisplayEn("1::1:1");
    expect(useMonitorStore.getState().cues[1].displayEn).toBe("uh world.");

    // Undo reset -> back to cleaned English
    useMonitorStore.getState().undo();
    expect(useMonitorStore.getState().cues[1].displayEn).toBe("world.");

    // Redo reset -> back to raw ASR English
    useMonitorStore.getState().redo();
    expect(useMonitorStore.getState().cues[1].displayEn).toBe("uh world.");
  });

  it("replaces text across zh or en scopes with regex escaping and atomic undo", async () => {
    mockApi.loadSubtitles.mockResolvedValue(makeSubtitleDoc());
    mockApi.readArtifact.mockResolvedValue(makeArtifactDoc());
    await useMonitorStore.getState().openProject(makeProject());

    // Metacharacters like C++ must be escaped cleanly
    const zhHits = useMonitorStore.getState().replaceAllInCues("c++", "Rust", "zh", false);
    expect(zhHits).toBe(1);
    expect(useMonitorStore.getState().cues[0].zh).toBe("你好 Rust");

    // Case-sensitive search should skip mismatched casing
    const enMiss = useMonitorStore.getState().replaceAllInCues("WORLD", "Earth", "en", true);
    expect(enMiss).toBe(0);

    const enHit = useMonitorStore.getState().replaceAllInCues("world", "Earth", "en", false);
    expect(enHit).toBe(1);
    expect(useMonitorStore.getState().cues[1].displayEn).toBe("Earth.");

    // Undo reverts batch en replace atomically
    useMonitorStore.getState().undo();
    expect(useMonitorStore.getState().cues[1].displayEn).toBe("world.");
  });

  it("joins CJK segment translations without spurious spaces while keeping Latin spaces", () => {
    expect(joinCueTranslations(["你好，", "世界。"])).toBe("你好，世界。");
    expect(joinCueTranslations(["你好 C++", "世界。"])).toBe("你好 C++世界。");
    expect(joinCueTranslations(["Hello", "world."])).toBe("Hello world.");
    expect(joinCueTranslations(["  ", "第一句", "", "第二句 "])).toBe("第一句第二句");
  });

  it("saves only dirty segments with CJK-aware joining and preserves undo history after save", async () => {
    const initialDoc = makeSubtitleDoc();
    mockApi.loadSubtitles.mockResolvedValue(initialDoc);
    mockApi.readArtifact.mockResolvedValue(makeArtifactDoc());
    await useMonitorStore.getState().openProject(makeProject());

    // Clean state should skip network call
    expect(await useMonitorStore.getState().saveSubtitles(true)).toBe(true);
    expect(mockApi.saveSubtitles).not.toHaveBeenCalled();

    useMonitorStore.getState().editCue("1::1:0", { zh: "修改后的译文" });
    const updatedDoc = makeSubtitleDoc({ sha256: "sha-v2" });
    updatedDoc.segments[0].split_events![0].zh = "修改后的译文";
    mockApi.saveSubtitles.mockResolvedValue(updatedDoc);

    const ok = await useMonitorStore.getState().saveSubtitles(false);
    expect(ok).toBe(true);
    expect(mockApi.saveSubtitles).toHaveBeenCalledTimes(1);
    const [pathArg, shaArg, patchesArg, reexportArg] = mockApi.saveSubtitles.mock.calls[0];
    expect(pathArg).toBe(initialDoc.path);
    expect(shaArg).toBe("sha-v1");
    expect(reexportArg).toBe(false);
    // Only segment 1 was dirty; segment 2 must not be patched; CJK join inserts no space
    expect(patchesArg).toHaveLength(1);
    expect(patchesArg[0].id).toBe(1);
    expect(patchesArg[0].translation).toBe("修改后的译文世界。");
    expect(useMonitorStore.getState().doc?.sha256).toBe("sha-v2");
    expect(useMonitorStore.getState().dirtyCount()).toBe(0);
    // Undo stack stays intact after saving so Ctrl+Z continues to work
    expect(useMonitorStore.getState().undoStack).toHaveLength(1);
    useMonitorStore.getState().undo();
    expect(useMonitorStore.getState().cues[0].zh).toBe("你好 C++");
    expect(useMonitorStore.getState().dirtyCount()).toBe(1);
  });

  it("tracks artifact dirty state and persists edits via writeArtifact", async () => {
    const art = makeArtifactDoc();
    mockApi.readArtifact.mockResolvedValue(art);
    await useMonitorStore.getState().openArtifact(art.path);

    expect(useMonitorStore.getState().isArtifactDirty()).toBe(false);
    useMonitorStore.getState().setArtifactDraft("# 术语表\n\n- Demo: 新示例\n");
    expect(useMonitorStore.getState().isArtifactDirty()).toBe(true);

    mockApi.writeArtifact.mockResolvedValue({
      ...art,
      sha256: "art-sha-2",
      content: "# 术语表\n\n- Demo: 新示例\n",
    });
    const ok = await useMonitorStore.getState().saveArtifact();
    expect(ok).toBe(true);
    expect(mockApi.writeArtifact).toHaveBeenCalledWith(
      art.path,
      "# 术语表\n\n- Demo: 新示例\n",
      "art-sha-1"
    );
    expect(useMonitorStore.getState().isArtifactDirty()).toBe(false);
  });
});
