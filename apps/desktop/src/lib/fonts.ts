/**
 * Dual-Source Typography System:
 * 1) Offline bundled free-commercial OFL preset fonts (always available on every machine)
 * 2) Live-enumerated local Windows OS installed fonts (via GET /api/system/fonts)
 * Strictly quotes every CSS font-family token so names with digits/spaces (e.g. "LXGW 975 Gothic SC")
 * always render with crisp DirectWrite ClearType and never fall back to serif.
 */

import type { LocalFontEntry } from "./types";

export interface FontPreset {
  id: string;
  label: string;
  badge: string;
  description: string;
  cssStack: string;
  samplePreview: string;
}

export const BUNDLED_UI_PRESETS: FontPreset[] = [
  {
    id: "auto",
    label: "清晰原生优选（ClearType 锐利中文 / 本机优选）",
    badge: "默认推荐",
    description: "Windows 下优先采用原生 ClearType 锐利字体（或本机精选无衬线），避免网页字体亚像素发虚",
    cssStack: '"Segoe UI Variable Text", "Segoe UI", "Inter Variable", "Microsoft YaHei UI", "PingFang SC", system-ui, sans-serif',
    samplePreview: "SubFlow 烤肉工作台 · 01:24.85",
  },
  {
    id: "preset:inter-noto",
    label: "Inter + 思源黑体 (Noto Sans SC)",
    badge: "内置 · OFL 免费商用",
    description: "Linear / Vercel 风格高清晰几何无衬线，离线内置无需本机安装",
    cssStack: '"Inter Variable", "Noto Sans SC", system-ui, sans-serif',
    samplePreview: "Inter + 思源黑体 · 双语字幕校对",
  },
  {
    id: "preset:jakarta-noto",
    label: "Plus Jakarta Sans + 思源黑体",
    badge: "内置 · OFL 免费商用",
    description: "柔和现代的出版级标题气质，适合词表与长文阅读",
    cssStack: '"Plus Jakarta Sans Variable", "Noto Sans SC", system-ui, sans-serif',
    samplePreview: "Plus Jakarta Sans · 术语知识库",
  },
  {
    id: "preset:system",
    label: "系统原生无衬线 (Segoe UI / 微软雅黑)",
    badge: "系统原生",
    description: "完全跟随 Windows 桌面默认字体",
    cssStack: '"Segoe UI Variable", "Segoe UI", "Microsoft YaHei UI", system-ui, sans-serif',
    samplePreview: "Windows 原生字体清晰渲染",
  },
];

export const BUNDLED_MONO_PRESETS: FontPreset[] = [
  {
    id: "auto",
    label: "JetBrains Mono（内置默认）",
    badge: "内置 · OFL 免费商用",
    description: "时间码、代码与 .env 键值清晰易辨，数字等宽对齐",
    cssStack: '"JetBrains Mono Variable", "Cascadia Mono", Consolas, monospace',
    samplePreview: "00:12.340 --> 00:15.890",
  },
  {
    id: "preset:jetbrains",
    label: "JetBrains Mono",
    badge: "内置 · OFL 免费商用",
    description: "开发者经典等宽字体，高 x-height 兼顾小字号清晰度",
    cssStack: '"JetBrains Mono Variable", Consolas, monospace',
    samplePreview: "ASR_ENGINE=parakeet # 42.0s",
  },
  {
    id: "preset:ibm-plex-mono",
    label: "IBM Plex Mono",
    badge: "内置 · OFL 免费商用",
    description: "精准机械质感，适合 JSON 与技术术语对照",
    cssStack: '"IBM Plex Mono", Consolas, monospace',
    samplePreview: '{"id": 42, "zh": "精准对轴"}',
  },
];

const GENERIC_FAMILIES = new Set([
  "sans-serif",
  "serif",
  "monospace",
  "system-ui",
  "ui-sans-serif",
  "ui-monospace",
  "cursive",
  "fantasy",
]);

export function quoteCssFontFamily(family: string): string {
  const cleaned = String(family || "")
    .replace(/["';{}<>]/g, "")
    .trim();
  if (!cleaned) return "";
  if (GENERIC_FAMILIES.has(cleaned.toLowerCase())) {
    return cleaned.toLowerCase();
  }
  return `"${cleaned}"`;
}

export function resolveUiFontStack(setting: string, localFonts: LocalFontEntry[] = []): string {
  const key = (setting || "auto").trim();
  const preset = BUNDLED_UI_PRESETS.find((p) => p.id === key);
  if (preset) {
    if (key === "auto") {
      // If user has a curated CJK font locally installed, prefer it seamlessly after Inter for CJK
      const preferredOrder = [
        "LXGW 975 Gothic SC",
        "HarmonyOS Sans SC",
        "MiSans",
        "Alibaba PuHuiTi 3.0",
        "Alibaba PuHuiTi 2.0",
        "Source Han Sans SC",
      ];
      const installedSet = new Set(localFonts.map((f) => f.family.toLowerCase()));
      const matched = preferredOrder.find((name) => installedSet.has(name.toLowerCase()));
      if (matched) {
        return `"Segoe UI Variable Text", "Inter Variable", ${quoteCssFontFamily(matched)}, "Microsoft YaHei UI", system-ui, sans-serif`;
      }
    }
    return preset.cssStack;
  }
  const quoted = quoteCssFontFamily(key);
  if (!quoted) return BUNDLED_UI_PRESETS[0].cssStack;
  return `${quoted}, "Segoe UI Variable Text", "Inter Variable", "Microsoft YaHei UI", system-ui, sans-serif`;
}

export function resolveMonoFontStack(setting: string): string {
  const key = (setting || "auto").trim();
  const preset = BUNDLED_MONO_PRESETS.find((p) => p.id === key);
  if (preset) return preset.cssStack;
  const quoted = quoteCssFontFamily(key);
  if (!quoted) return BUNDLED_MONO_PRESETS[0].cssStack;
  return `${quoted}, "JetBrains Mono Variable", Consolas, monospace`;
}

const loadedFontPacks = new Set<string>();

function loadOptionalFontPack(pack: "noto-sc" | "jakarta" | "ibm-plex-mono"): void {
  if (typeof document === "undefined" || loadedFontPacks.has(pack)) return;
  loadedFontPacks.add(pack);
  if (pack === "noto-sc") {
    void Promise.all([
      import("@fontsource/noto-sans-sc/400.css"),
      import("@fontsource/noto-sans-sc/500.css"),
      import("@fontsource/noto-sans-sc/600.css"),
      import("@fontsource/noto-sans-sc/700.css"),
    ]);
  } else if (pack === "jakarta") {
    void import("@fontsource-variable/plus-jakarta-sans");
  } else if (pack === "ibm-plex-mono") {
    void Promise.all([
      import("@fontsource/ibm-plex-mono/400.css"),
      import("@fontsource/ibm-plex-mono/500.css"),
    ]);
  }
}

export function ensureAllBundledFontPreviews(): void {
  loadOptionalFontPack("noto-sc");
  loadOptionalFontPack("jakarta");
  loadOptionalFontPack("ibm-plex-mono");
}

export function applyFontVariables(
  uiFontSetting: string,
  monoFontSetting: string,
  localFonts: LocalFontEntry[] = []
): void {
  if (typeof document === "undefined") return;
  const uiKey = (uiFontSetting || "auto").trim();
  const monoKey = (monoFontSetting || "auto").trim();
  if (uiKey === "preset:inter-noto") {
    loadOptionalFontPack("noto-sc");
  } else if (uiKey === "preset:jakarta-noto") {
    loadOptionalFontPack("jakarta");
    loadOptionalFontPack("noto-sc");
  }
  if (monoKey === "preset:ibm-plex-mono") {
    loadOptionalFontPack("ibm-plex-mono");
  }
  const root = document.documentElement;
  root.style.setProperty("--font-sans-stack", resolveUiFontStack(uiFontSetting, localFonts));
  root.style.setProperty("--font-mono-stack", resolveMonoFontStack(monoFontSetting));
}
