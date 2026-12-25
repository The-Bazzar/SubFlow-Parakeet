import { describe, expect, it } from "vitest";
import { quoteCssFontFamily, resolveMonoFontStack, resolveUiFontStack } from "../fonts";
import { MOTION } from "../motion";
import { parseTimestampStr, formatCueTimestamp, formatSpanLabel, formatTimecode } from "../utils";
import { buildQcMap, countReadableChars, evaluateCueQc } from "../subtitleQc";
import { isCueEnglishCleaned, useMonitorStore } from "../../stores/useMonitorStore";

describe("Dual-source font, QC, and Monitor store primitives", () => {
  it("quotes font names containing digits and spaces safely", () => {
    expect(quoteCssFontFamily("LXGW 975 Gothic SC")).toBe('"LXGW 975 Gothic SC"');
    expect(quoteCssFontFamily("Alibaba PuHuiTi 2.0")).toBe('"Alibaba PuHuiTi 2.0"');
    expect(quoteCssFontFamily("sans-serif")).toBe("sans-serif");
  });

  it("prefers ClearType sharp native stack under auto and supports bundled presets", () => {
    const stackAuto = resolveUiFontStack("auto", []);
    expect(stackAuto).toContain('"Segoe UI Variable Text"');
    expect(stackAuto).toContain('"Microsoft YaHei UI"');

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

  it("supports displayEn editing, reset-to-raw, and scoped batch replace with undo/redo", () => {
    useMonitorStore.setState({
      cues: [
        {
          uid: "1::1:0",
          segmentId: 1,
          eventId: "1:0",
          start: 0,
          end: 2,
          rawEn: "r slash gaming",
          displayEn: "r/gaming",
          en: "r/gaming",
          zh: "档案一",
          origStart: 0,
          origEnd: 2,
          origDisplayEn: "r/gaming",
          origZh: "档案一",
          coarse: false,
        },
        {
          uid: "2::2:0",
          segmentId: 2,
          eventId: "2:0",
          start: 2,
          end: 4,
          rawEn: "Half Life three",
          displayEn: "Half-Life 3",
          en: "Half-Life 3",
          zh: "档案二",
          origStart: 2,
          origEnd: 4,
          origDisplayEn: "Half-Life 3",
          origZh: "档案二",
          coarse: false,
        },
      ],
      undoStack: [],
      redoStack: [],
    });

    expect(isCueEnglishCleaned(useMonitorStore.getState().cues[0])).toBe(true);

    // Replace in Chinese target track
    const replacedZh = useMonitorStore.getState().replaceAllInCues("档案", "绝密档案", "zh");
    expect(replacedZh).toBe(2);
    expect(useMonitorStore.getState().dirtyCount()).toBe(2);
    useMonitorStore.getState().undo();
    expect(useMonitorStore.getState().dirtyCount()).toBe(0);
    expect(useMonitorStore.getState().cues[0].zh).toBe("档案一");
    useMonitorStore.getState().redo();
    expect(useMonitorStore.getState().cues[1].zh).toBe("绝密档案二");

    // Replace in English display track + reset to raw
    const replacedEn = useMonitorStore.getState().replaceAllInCues("Half-Life 3", "Half-Life: Alyx", "en");
    expect(replacedEn).toBe(1);
    expect(useMonitorStore.getState().cues[1].displayEn).toBe("Half-Life: Alyx");
    useMonitorStore.getState().resetCueDisplayEn("2::2:0");
    expect(useMonitorStore.getState().cues[1].displayEn).toBe("Half Life three");
    expect(isCueEnglishCleaned(useMonitorStore.getState().cues[1])).toBe(false);
  });

  it("evaluates subtitle QC metrics (CPS, short/long, overlap, empty) accurately", () => {
    expect(countReadableChars("你好，世界！2027")).toBe(8);
    const cues = [
      {
        uid: "1",
        segmentId: 1,
        eventId: "1:0",
        start: 0.0,
        end: 0.4,
        rawEn: "Fast",
        displayEn: "Fast",
        en: "Fast",
        zh: "这是一条明显过短且语速极快的字幕内容测试",
        origStart: 0,
        origEnd: 0.4,
        origDisplayEn: "Fast",
        origZh: "",
        coarse: false,
      },
      {
        uid: "2",
        segmentId: 2,
        eventId: "2:0",
        start: 0.35,
        end: 2.8,
        rawEn: "Overlap",
        displayEn: "Overlap",
        en: "Overlap",
        zh: "正常语速的一句中文译文",
        origStart: 0.35,
        origEnd: 2.8,
        origDisplayEn: "Overlap",
        origZh: "",
        coarse: false,
      },
      {
        uid: "3",
        segmentId: 3,
        eventId: "3:0",
        start: 3.0,
        end: 5.0,
        rawEn: "Empty",
        displayEn: "Empty",
        en: "Empty",
        zh: "   ",
        origStart: 3.0,
        origEnd: 5.0,
        origDisplayEn: "Empty",
        origZh: "",
        coarse: false,
      },
    ];
    const map = buildQcMap(cues);
    expect(map.get("1")?.flags.map((f) => f.code)).toEqual(["overlap", "too_short", "too_fast"]);
    expect(map.get("2")?.hasIssue).toBe(false);
    expect(evaluateCueQc(cues[2], null).flags.map((f) => f.code)).toEqual(["empty_zh"]);
  });
});
