export type SurfaceMaterial = "liquid" | "frosted" | "solid";

export interface AccentPreset {
  key: string;
  label: string;
  hex: string;
  darkHex: string;
  secondaryHex: string;
}

export const ACCENT_PRESETS: AccentPreset[] = [
  { key: "google_blue", label: "冰川钴蓝", hex: "#1d6fe8", darkHex: "#5da3ff", secondaryHex: "#38bdf8" },
  { key: "teal", label: "松石青绿", hex: "#0c8577", darkHex: "#2dd4bf", secondaryHex: "#34d399" },
  { key: "terracotta", label: "琥珀赤陶", hex: "#c95b1e", darkHex: "#fb923c", secondaryHex: "#f59e0b" },
  { key: "sage", label: "翡翠苔绿", hex: "#2e7d45", darkHex: "#4ade80", secondaryHex: "#2dd4bf" },
  { key: "violet", label: "暮光靛紫", hex: "#635bff", darkHex: "#9b8cff", secondaryHex: "#38bdf8" },
  { key: "slate", label: "石墨铂银", hex: "#475569", darkHex: "#94a3b8", secondaryHex: "#60a5fa" },
  { key: "system", label: "跟随系统色", hex: "#1d6fe8", darkHex: "#5da3ff", secondaryHex: "#38bdf8" },
];

export const MATERIAL_PRESETS: {
  key: SurfaceMaterial;
  label: string;
  desc: string;
}[] = [
  {
    key: "liquid",
    label: "液态玻璃",
    desc: "多层折射高光、通透模糊与柔和氛围底光",
  },
  {
    key: "frosted",
    label: "柔和磨砂",
    desc: "轻量磨砂质感与细腻边线，更低 GPU 开销",
  },
  {
    key: "solid",
    label: "纯净极简",
    desc: "高对比度实色工作台，无透明与底光干扰",
  },
];

export function normalizeSurfaceMaterial(raw?: string | null): SurfaceMaterial {
  const clean = String(raw || "liquid").trim().toLowerCase();
  if (clean === "frosted" || clean === "solid" || clean === "liquid") return clean;
  return "liquid";
}

function hexToRgb(hex: string): [number, number, number] {
  const clean = hex.replace("#", "").trim();
  const full = clean.length === 3 ? clean.split("").map((c) => c + c).join("") : clean;
  if (full.length !== 6) return [29, 111, 232];
  const n = Number.parseInt(full, 16);
  if (Number.isNaN(n)) return [29, 111, 232];
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function rgbToHex(r: number, g: number, b: number): string {
  const clamp = (v: number) => Math.max(0, Math.min(255, Math.round(v)));
  return `#${[clamp(r), clamp(g), clamp(b)].map((v) => v.toString(16).padStart(2, "0")).join("")}`;
}

function lighten(hex: string, factor: number): string {
  const [r, g, b] = hexToRgb(hex);
  return rgbToHex(r + (255 - r) * factor, g + (255 - g) * factor, b + (255 - b) * factor);
}

function darken(hex: string, factor: number): string {
  const [r, g, b] = hexToRgb(hex);
  return rgbToHex(r * (1 - factor), g * (1 - factor), b * (1 - factor));
}

export function resolveEffectiveTheme(mode: "auto" | "light" | "dark"): "light" | "dark" {
  if (mode === "dark") return "dark";
  if (mode === "light") return "light";
  if (typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches) {
    return "dark";
  }
  return "light";
}

export function applyThemeAndAccent(
  mode: "auto" | "light" | "dark",
  accentPreset: string,
  windowsAccent?: string | null,
  surfaceMaterial?: SurfaceMaterial | string | null
): "light" | "dark" {
  const effective = resolveEffectiveTheme(mode);
  if (typeof document === "undefined") return effective;
  const root = document.documentElement;
  root.classList.toggle("dark", effective === "dark");

  const material = normalizeSurfaceMaterial(surfaceMaterial);
  root.dataset.material = material;

  const found = ACCENT_PRESETS.find((a) => a.key === accentPreset) || ACCENT_PRESETS[0];
  let primary = effective === "dark" ? found.darkHex : found.hex;
  if (accentPreset === "system" && windowsAccent && /^#[0-9a-fA-F]{6}$/.test(windowsAccent)) {
    primary = effective === "dark" ? lighten(windowsAccent, 0.28) : windowsAccent;
  }

  const [r, g, b] = hexToRgb(primary);
  const [sr, sg, sb] = hexToRgb(found.secondaryHex);
  const softAlpha = effective === "dark" ? 0.16 : 0.11;
  const borderAlpha = effective === "dark" ? 0.34 : 0.25;
  const glowAlpha = effective === "dark" ? 0.32 : 0.28;
  const inkAccent = effective === "dark" ? lighten(primary, 0.26) : darken(primary, 0.20);
  const luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
  const fg = luminance > 0.62 ? "#07101f" : "#ffffff";

  const ambScale = material === "solid" ? 0 : material === "frosted" ? 0.52 : 1;
  const amb1Alpha = (effective === "dark" ? 0.22 : 0.21) * ambScale;
  const amb2Alpha = (effective === "dark" ? 0.13 : 0.17) * ambScale;

  root.style.setProperty("--accent", primary);
  root.style.setProperty("--accent-rgb", `${r}, ${g}, ${b}`);
  root.style.setProperty("--accent-soft", `rgba(${r}, ${g}, ${b}, ${softAlpha})`);
  root.style.setProperty("--accent-border", `rgba(${r}, ${g}, ${b}, ${borderAlpha})`);
  root.style.setProperty("--accent-glow", `rgba(${r}, ${g}, ${b}, ${glowAlpha})`);
  root.style.setProperty("--accent-ink", inkAccent);
  root.style.setProperty("--accent-fg", fg);
  root.style.setProperty("--ambient-1", `rgba(${r}, ${g}, ${b}, ${amb1Alpha.toFixed(3)})`);
  root.style.setProperty("--ambient-2", `rgba(${sr}, ${sg}, ${sb}, ${amb2Alpha.toFixed(3)})`);
  return effective;
}
