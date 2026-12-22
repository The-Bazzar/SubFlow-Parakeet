export interface AccentPreset {
  key: string;
  label: string;
  hex: string;
  darkHex: string;
}

export const ACCENT_PRESETS: AccentPreset[] = [
  { key: "google_blue", label: "钴蓝", hex: "#1a73e8", darkHex: "#5b9dff" },
  { key: "teal", label: "青绿", hex: "#0d7a6f", darkHex: "#34d399" },
  { key: "terracotta", label: "暖陶橙", hex: "#c85a17", darkHex: "#fb923c" },
  { key: "sage", label: "鼠尾草", hex: "#386a20", darkHex: "#86efac" },
  { key: "slate", label: "石板灰", hex: "#455a64", darkHex: "#94a3b8" },
  { key: "system", label: "跟随系统色", hex: "#1a73e8", darkHex: "#5b9dff" },
];

function hexToRgb(hex: string): [number, number, number] {
  const clean = hex.replace("#", "").trim();
  const full = clean.length === 3 ? clean.split("").map((c) => c + c).join("") : clean;
  if (full.length !== 6) return [26, 115, 232];
  const n = Number.parseInt(full, 16);
  if (Number.isNaN(n)) return [26, 115, 232];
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
  windowsAccent?: string | null
): "light" | "dark" {
  const effective = resolveEffectiveTheme(mode);
  if (typeof document === "undefined") return effective;
  const root = document.documentElement;
  root.classList.toggle("dark", effective === "dark");

  const found = ACCENT_PRESETS.find((a) => a.key === accentPreset) || ACCENT_PRESETS[0];
  let primary = effective === "dark" ? found.darkHex : found.hex;
  if (accentPreset === "system" && windowsAccent && /^#[0-9a-fA-F]{6}$/.test(windowsAccent)) {
    primary = effective === "dark" ? lighten(windowsAccent, 0.28) : windowsAccent;
  }

  const [r, g, b] = hexToRgb(primary);
  const softAlpha = effective === "dark" ? 0.16 : 0.11;
  const inkAccent = effective === "dark" ? lighten(primary, 0.28) : darken(primary, 0.22);
  const luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255;
  const fg = luminance > 0.62 ? "#0d1320" : "#ffffff";

  root.style.setProperty("--accent", primary);
  root.style.setProperty("--accent-soft", `rgba(${r}, ${g}, ${b}, ${softAlpha})`);
  root.style.setProperty("--accent-ink", inkAccent);
  root.style.setProperty("--accent-fg", fg);
  return effective;
}
