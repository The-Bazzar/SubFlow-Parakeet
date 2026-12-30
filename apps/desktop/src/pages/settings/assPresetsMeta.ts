import type { AssStyleState } from "@/lib/types";

export interface PresetVisualMeta {
  zhColor: string;
  enColor: string;
  outlineColor: string;
  outlinePx: number;
  bold: boolean;
  serif: boolean;
  frostedBox?: boolean;
  zhSize: number;
  borderStyle: number;
  shortDesc: string;
}

/**
 * Visual swatch signatures aligned with backend `ASS_STYLE_PRESETS`
 * (`core/subtitle_translation/gui/ass_style_parser.py`).
 */
export const PRESET_VISUAL_META: Record<string, PresetVisualMeta> = {
  classic_warm: {
    zhColor: "#fff2cc",
    enColor: "#d4d4d8",
    outlineColor: "#1a1a1a",
    outlinePx: 2,
    bold: true,
    serif: true,
    zhSize: 90,
    borderStyle: 1,
    shortDesc: "衬线暖米黄 · 深描边",
  },
  frosted_box: {
    zhColor: "#ffffff",
    enColor: "#e4e8ee",
    outlineColor: "#141414",
    outlinePx: 1,
    bold: true,
    serif: false,
    frostedBox: true,
    zhSize: 80,
    borderStyle: 4,
    shortDesc: "磨砂护眼条 · 亮场清晰",
  },
  documentary: {
    zhColor: "#fcfcfc",
    enColor: "#e2e2e6",
    outlineColor: "#121212",
    outlinePx: 1.4,
    bold: true,
    serif: true,
    zhSize: 78,
    borderStyle: 1,
    shortDesc: "克制电影白 · 细描边",
  },
  bilibili_bold: {
    zhColor: "#ffd54f",
    enColor: "#f5f5f5",
    outlineColor: "#101010",
    outlinePx: 2.2,
    bold: true,
    serif: false,
    zhSize: 96,
    borderStyle: 1,
    shortDesc: "高能粗黄字 · 强对比",
  },
  minimal_clean: {
    zhColor: "#f5f7fa",
    enColor: "#d2d6de",
    outlineColor: "#181a1e",
    outlinePx: 1,
    bold: false,
    serif: false,
    zhSize: 74,
    borderStyle: 1,
    shortDesc: "无衬线细描边 · 通透",
  },
};

export function detectMatchingPresetId(cur: AssStyleState | null): string {
  if (!cur) return "";
  const hex = (cur.primaryHex || "").toLowerCase();
  for (const [id, spec] of Object.entries(PRESET_VISUAL_META)) {
    const boxMatch = (cur.borderStyle === 3 || cur.borderStyle === 4) === Boolean(spec.frostedBox);
    if (
      boxMatch &&
      hex === spec.zhColor.toLowerCase() &&
      Math.abs(cur.zhSize - spec.zhSize) <= 2 &&
      Boolean(cur.bold) === spec.bold
    ) {
      return id;
    }
  }
  return "";
}
