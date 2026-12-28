export interface CookieBrowserOption {
  value: string;
  label: string;
}

export const COOKIE_BROWSERS: CookieBrowserOption[] = [
  { value: "firefox", label: "Firefox（推荐 · 无需关浏览器）" },
  { value: "chrome", label: "Google Chrome" },
  { value: "edge", label: "Microsoft Edge" },
  { value: "brave", label: "Brave" },
  { value: "vivaldi", label: "Vivaldi" },
  { value: "opera", label: "Opera" },
  { value: "chromium", label: "Chromium" },
  { value: "safari", label: "Safari (macOS)" },
];

const KNOWN_BROWSER_SET = new Set(COOKIE_BROWSERS.map((b) => b.value));

export function parseBrowserSpec(raw?: string): { browser: string; profile: string } {
  const clean = (raw || "").trim();
  if (!clean) return { browser: "chrome", profile: "" };
  const colonIdx = clean.indexOf(":");
  if (colonIdx < 0) {
    const lower = clean.toLowerCase();
    return { browser: KNOWN_BROWSER_SET.has(lower) ? lower : "chrome", profile: "" };
  }
  const left = clean.slice(0, colonIdx).trim().toLowerCase();
  const right = clean.slice(colonIdx + 1).trim();
  return {
    browser: KNOWN_BROWSER_SET.has(left) ? left : "chrome",
    profile: right,
  };
}

export function formatBrowserSpec(browser: string, profile: string): string {
  const b = (browser || "chrome").trim().toLowerCase() || "chrome";
  const p = (profile || "").trim();
  return p ? `${b}:${p}` : b;
}
