import { describe, expect, it } from "vitest";
import { quoteCssFontFamily, resolveMonoFontStack, resolveUiFontStack } from "../fonts";
import { MOTION } from "../motion";
import { parseTimestampStr, formatCueTimestamp, formatSpanLabel, formatTimecode } from "../utils";
import { buildQcMap, countReadableChars, evaluateCueQc } from "../subtitleQc";
import { useMonitorStore } from "../../stores/useMonitorStore";

describe("Dual-source font & motion primitives", () => {
  it("quotes font names containing digits and spaces safely", () => {
    expect(quoteCssFontFamily("LXGW 975 Gothic SC")).toBe('"LXGW 975 Gothic SC"');
    expect(quoteCssFontFamily("Alibaba PuHuiTi 2.0")).toBe('"Alibaba PuHuiTi 2.0"');
    expect(quoteCssFontFamily("sans-serif")).toBe("sans-serif");
  });

  it("resolves bundled presets and prefers local curated CJK under auto", () => {
    const stackPreset = resolveUiFontStack("preset:inter-noto", []);
    expect(stackPreset).toContain('"Inter Variable"');
    expect(stackPreset).toContain('"Noto Sans SC"');

    const stackAutoWithLocal = resolveUiFontStack("auto", [
      {
        family: "LXGW 975 Gothic SC",
        label: "霞鹜 975 黑体",
        short_label: "霞鹜 975 黑体",
        badge: "OFL",
        is_mono: false,
        recommended: true,
      },
    ]);
    expect(stackAutoWithLocal).toContain('"LXGW 975 Gothic SC"');

    const monoStack = resolveMonoFontStack("Maple Mono NF CN");
    expect(monoStack).toContain('"Maple Mono NF CN"');
  });

  it("defines critically damped spring & timecode helpers", () => {
    expect(MOTION.springSnappy.type).toBe("spring");
    expect(parseTimestampStr("02:45")).toBe(165);
    expect(parseTimestampStr("1:02:03.500")).toBeCloseTo(3723.5, 2);
    expect(formatTimecode(84.85)).toBe("01:24.85");
    expect(formatTimecode(3725.42)).toBe("1:02:05.42");
    expect(formatCueTimestamp(0.72)).toBe("00:00.7");
    expect(formatCueTimestamp(3725.4)).toBe("1:02:05.4");
    expect(formatSpanLabel(3.84)).toBe("3.8s");
    expect(formatSpanLabel(11.2)).toBe("11s");
    expect(formatSpanLabel(125)).toBe("2m5s");
  });

  it("never overwrites full long-video duration with shorter partial stream duration", () => {
    useMonitorStore.setState({ duration: 3312.4, currentTime: 0, isPlaying: false });
    useMonitorStore.getState().setPlaybackState(13.43, 16.65, true);
    expect(useMonitorStore.getState().duration).toBe(3312.4);
    expect(useMonitorStore.getState().currentTime).toBe(13.43);
    useMonitorStore.getState().setPlaybackState(14.0, 3315.0, true);
    expect(useMonitorStore.getState().duration).toBe(3315.0);
  });

  it("supports atomic undo/redo for batch replace in Monitor store", () => {
    useMonitorStore.setState({
      cues: [
        { uid: "1::1:0", segmentId: 1, eventId: "1:0", start: 0, end: 1, en: "a", zh: "档案一", origStart: 0, origEnd: 1, origZh: "档案一", coarse: false },
        { uid: "2::2:0", segmentId: 2, eventId: "2:0", start: 1, end: 2, en: "b", zh: "档案二", origStart: 1, origEnd: 2, origZh: "档案二", coarse: false },
      ],
      undoStack: [],
      redoStack: [],
    });
    const replaced = useMonitorStore.getState().replaceAllInTarget("档案", "绝密档案");
    expect(replaced).toBe(2);
    expect(useMonitorStore.getState().dirtyCount()).toBe(2);
    useMonitorStore.getState().undo();
    expect(useMonitorStore.getState().dirtyCount()).toBe(0);
    expect(useMonitorStore.getState().cues[0].zh).toBe("档案一");
    useMonitorStore.getState().redo();
    expect(useMonitorStore.getState().dirtyCount()).toBe(2);
    expect(useMonitorStore.getState().cues[1].zh).toBe("绝密档案二");
  });

  it("evaluates subtitle QC metrics (CPS, short/long, overlap, empty) accurately", () => {
    expect(countReadableChars("你好，世界！2027")).toBe(8);
    const cues = [
      { uid: "1", segmentId: 1, eventId: "1:0", start: 0.0, end: 0.4, en: "Fast", zh: "这是一条明显过短且语速极快的字幕内容测试", origStart: 0, origEnd: 0.4, origZh: "", coarse: false },
      { uid: "2", segmentId: 2, eventId: "2:0", start: 0.35, end: 2.8, en: "Overlap", zh: "正常语速的一句中文译文", origStart: 0.35, origEnd: 2.8, origZh: "", coarse: false },
      { uid: "3", segmentId: 3, eventId: "3:0", start: 3.0, end: 5.0, en: "Empty", zh: "   ", origStart: 3.0, origEnd: 5.0, origZh: "", coarse: false },
    ];
    const map = buildQcMap(cues);
    expect(map.get("1")?.flags.map((f) => f.code)).toEqual(["overlap", "too_short", "too_fast"]);
    expect(map.get("2")?.hasIssue).toBe(false);
    expect(evaluateCueQc(cues[2], null).flags.map((f) => f.code)).toEqual(["empty_zh"]);
  });

  it("supports Aegisub snapSelectedEdgeToPlayhead & playSelectedCue in Monitor store", () => {
    useMonitorStore.setState({
      doc: { path: "demo.json", sha256: "abc", editable: true, source_lang: "en", target_lang: "zh", segments: [] },
      cues: [
        { uid: "1::1:0", segmentId: 1, eventId: "1:0", start: 1.0, end: 4.0, en: "Line 1", zh: "第一句", origStart: 1.0, origEnd: 4.0, origZh: "第一句", coarse: false },
      ],
      selectedCueUid: "1::1:0",
      currentTime: 1.5,
      duration: 60,
      undoStack: [],
      redoStack: [],
    });
    const snapped = useMonitorStore.getState().snapSelectedEdgeToPlayhead("start");
    expect(snapped.ok).toBe(true);
    expect(useMonitorStore.getState().cues[0].start).toBe(1.5);
    useMonitorStore.getState().playSelectedCue(true);
    expect(useMonitorStore.getState().playWindow?.loop).toBe(true);
    expect(useMonitorStore.getState().playWindow?.start).toBe(1.5);
    expect(useMonitorStore.getState().playWindow?.end).toBe(4.0);
  });
});
