import type { CueRow } from "@/stores/useMonitorStore";

export type SemanticQcCode =
  | "repetition_degradation"
  | "untranslated_target"
  | "number_drift"
  | "glossary_term_mismatch"
  | "overwide_target";

export interface QcFlag {
  code: "empty_zh" | "overlap" | "too_short" | "too_long" | "too_fast" | SemanticQcCode;
  label: string;
  severity: "warn" | "danger";
  message?: string;
}

const SEMANTIC_QC_CODES = new Set<string>([
  "repetition_degradation",
  "untranslated_target",
  "number_drift",
  "glossary_term_mismatch",
  "overwide_target",
]);

function isSemanticQcCode(code: string): code is SemanticQcCode {
  return SEMANTIC_QC_CODES.has(code);
}

export interface CueQcMetrics {
  durationSec: number;
  zhChars: number;
  cps: number;
  flags: QcFlag[];
  hasIssue: boolean;
}

const NON_COUNTABLE_RE = /[\s.,!?;:'"()[\]{}<>，。！？；：、“”‘’（）【】《》—…·\-]/g;

export function countReadableChars(text: string): number {
  if (!text) return 0;
  return text.replace(NON_COUNTABLE_RE, "").length;
}

export function evaluateCueQc(cue: CueRow, nextCue?: CueRow | null): CueQcMetrics {
  const durationSec = Math.max(0, Number((cue.end - cue.start).toFixed(3)));
  const zhChars = countReadableChars(cue.zh);
  const cps = durationSec > 0.05 ? Number((zhChars / durationSec).toFixed(1)) : zhChars > 0 ? 99.9 : 0;
  const flags: QcFlag[] = [];

  if (!cue.zh.trim()) {
    flags.push({ code: "empty_zh", label: "缺译文", severity: "danger" });
  }
  if (nextCue && cue.end > nextCue.start + 0.015) {
    flags.push({ code: "overlap", label: "轴重叠", severity: "danger" });
  }
  if (durationSec < 0.55) {
    flags.push({ code: "too_short", label: "过短", severity: "warn" });
  } else if (durationSec > 7.5) {
    flags.push({ code: "too_long", label: "过长", severity: "warn" });
  }
  if (zhChars >= 6 && cps > 18) {
    flags.push({ code: "too_fast", label: `超速 ${Math.round(cps)}字/s`, severity: "warn" });
  }

  // Only surface backend semantic QA flags while the cue matches its last loaded/saved text.
  if (cue.qaFlags?.length && cue.zh === cue.origZh && cue.displayEn === cue.origDisplayEn) {
    const flagIndexByCode = new Map<string, number>();
    flags.forEach((f, idx) => flagIndexByCode.set(f.code, idx));
    for (const qf of cue.qaFlags) {
      if (!isSemanticQcCode(qf.code)) continue;
      const severity: "warn" | "danger" = qf.severity === "danger" ? "danger" : "warn";
      const existingIdx = flagIndexByCode.get(qf.code);
      if (existingIdx !== undefined) {
        const existing = flags[existingIdx];
        if (severity === "danger") {
          existing.severity = "danger";
        }
        if (qf.message) {
          const parts = existing.message ? existing.message.split("；") : [];
          if (!parts.includes(qf.message)) {
            parts.push(qf.message);
            existing.message = parts.join("；");
          }
        }
        continue;
      }
      flagIndexByCode.set(qf.code, flags.length);
      flags.push({
        code: qf.code,
        label: qf.label,
        severity,
        ...(qf.message ? { message: qf.message } : {}),
      });
    }
  }

  flags.sort((a, b) => (a.severity === b.severity ? 0 : a.severity === "danger" ? -1 : 1));

  return {
    durationSec,
    zhChars,
    cps,
    flags,
    hasIssue: flags.length > 0,
  };
}

export function buildQcMap(cues: CueRow[]): Map<string, CueQcMetrics> {
  const map = new Map<string, CueQcMetrics>();
  for (let i = 0; i < cues.length; i++) {
    map.set(cues[i].uid, evaluateCueQc(cues[i], i + 1 < cues.length ? cues[i + 1] : null));
  }
  return map;
}
