import { describe, expect, it } from "vitest";
import { evaluateCueQc } from "../subtitleQc";
import type { CueRow } from "@/stores/useMonitorStore";

function makeCue(overrides: Partial<CueRow> = {}): CueRow {
  return {
    uid: "1::1:0",
    segmentId: 1,
    eventId: "1:0",
    start: 0.0,
    end: 3.0,
    rawEn: "Parakeet hit 2048 tokens.",
    displayEn: "Parakeet hit 2048 tokens.",
    en: "Parakeet hit 2048 tokens.",
    zh: "新引擎表现不错。",
    origStart: 0.0,
    origEnd: 3.0,
    origDisplayEn: "Parakeet hit 2048 tokens.",
    origZh: "新引擎表现不错。",
    coarse: false,
    ...overrides,
  };
}

describe("evaluateCueQc", () => {
  it("merges duplicate semantic messages, ignores exact duplicates, and sorts danger before warn", () => {
    const cue = makeCue({
      end: 9.0,
      qaFlags: [
        {
          code: "glossary_term_mismatch",
          severity: "warn",
          label: "术语不一致",
          message: "contains glossary term 'Parakeet' but target omits '鹦鹉引擎'",
        },
        {
          code: "glossary_term_mismatch",
          severity: "warn",
          label: "术语不一致",
          message: "contains glossary term 'Parakeet' but target omits '鹦鹉引擎'",
        },
        {
          code: "glossary_term_mismatch",
          severity: "warn",
          label: "术语不一致",
          message: "contains glossary term 'SubFlow' but target omits '字幕流'",
        },
        {
          code: "number_drift",
          severity: "warn",
          label: "数字偏差",
          message: "target omits source numbers ['2048']",
        },
        {
          code: "repetition_degradation",
          severity: "danger",
          label: "重复循环",
          message: "target contains repeated loop phrase '测试'",
        },
        {
          code: "untranslated_target",
          severity: "danger",
          label: "疑似漏译",
          message: "target remains mostly English",
        },
      ],
    });

    const qc = evaluateCueQc(cue);
    expect(qc.hasIssue).toBe(true);
    expect(qc.flags).toEqual([
      {
        code: "repetition_degradation",
        severity: "danger",
        label: "重复循环",
        message: "target contains repeated loop phrase '测试'",
      },
      {
        code: "untranslated_target",
        severity: "danger",
        label: "疑似漏译",
        message: "target remains mostly English",
      },
      {
        code: "too_long",
        severity: "warn",
        label: "过长",
      },
      {
        code: "glossary_term_mismatch",
        severity: "warn",
        label: "术语不一致",
        message:
          "contains glossary term 'Parakeet' but target omits '鹦鹉引擎'；contains glossary term 'SubFlow' but target omits '字幕流'",
      },
      {
        code: "number_drift",
        severity: "warn",
        label: "数字偏差",
        message: "target omits source numbers ['2048']",
      },
    ]);
    // Top 3 visible pills in SubtitleCueTable must include both danger flags instead of hiding them behind warnings.
    expect(qc.flags.slice(0, 3).map((f) => f.code)).toEqual([
      "repetition_degradation",
      "untranslated_target",
      "too_long",
    ]);
  });

  it("suppresses stale backend qaFlags after local zh or displayEn edits while keeping live timing/CPS checks", () => {
    const qaFlags = [
      {
        code: "glossary_term_mismatch",
        severity: "warn",
        label: "术语不一致",
        message: "contains glossary term 'Parakeet' but target omits '鹦鹉引擎'",
      },
    ];

    const editedZhCue = makeCue({
      end: 0.4,
      zh: "鹦鹉引擎达到了预期。",
      qaFlags,
    });
    const zhQc = evaluateCueQc(editedZhCue);
    expect(zhQc.flags.map((f) => f.code)).toEqual(["too_short", "too_fast"]);

    const editedEnCue = makeCue({
      displayEn: "It hit 2048 tokens.",
      en: "It hit 2048 tokens.",
      qaFlags,
    });
    const enQc = evaluateCueQc(editedEnCue);
    expect(enQc.flags).toEqual([]);
    expect(enQc.hasIssue).toBe(false);
  });
});
