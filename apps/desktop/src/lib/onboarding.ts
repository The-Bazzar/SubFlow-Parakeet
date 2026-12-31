import type { DesktopSettings, HarnessAccountInfo } from "@/lib/types";

const PLACEHOLDER_EXACT = new Set([
  "xxx",
  "sk-xxx",
  "sk-or-v1-xxx",
  "tvly-xxx",
  "your-api-key",
  "your_api_key",
  "changeme",
  "replace-me",
  "replace_me",
  "<api_key>",
  "<api-key>",
]);

const KEYCHAIN_REF_RE = /^keychain:[A-Z][A-Z0-9_]{1,63}$/;

export function isPlaceholderSecret(value?: string | null): boolean {
  const clean = (value || "").trim();
  if (!clean) return true;
  if (KEYCHAIN_REF_RE.test(clean)) return false;
  const lower = clean.toLowerCase();
  if (PLACEHOLDER_EXACT.has(lower)) return true;
  return lower.endsWith("-xxx") || lower.endsWith("_xxx");
}

export type OnboardingDecision = "done" | "wait" | "auto_complete" | "show";

/**
 * Decide whether the first-run onboarding wizard should appear automatically.
 *
 * Non-intrusive rule:
 * - Already completed -> "done"
 * - Health probe still initializing -> "wait"
 * - Existing configured user (real API key configured, authenticated Harness CLI,
 *   or existing workspace projects) -> "auto_complete" (persist silently without modal)
 * - Fresh unconfigured user -> "show"
 */
export function evaluateOnboardingTrigger(params: {
  settings: DesktopSettings | null;
  health: Record<string, any>;
  healthLoading: boolean;
  harnessAccounts: Record<string, HarnessAccountInfo>;
  projectsLoading: boolean;
  projectsCount: number;
}): OnboardingDecision {
  const { settings, health, healthLoading, harnessAccounts, projectsLoading, projectsCount } = params;
  if (!settings) return "wait";
  if (settings.onboarding_completed) return "done";

  const flags = health?.flags;
  if (!flags || typeof flags !== "object") {
    return "wait";
  }

  // Wait briefly if workspace project scan is still running so returning users aren't interrupted
  if (projectsLoading && projectsCount === 0) {
    return "wait";
  }

  const backend = String(flags.semantic_backend || health?.harness?.backend || "api").toLowerCase();
  const harnessProvider = String(health?.harness?.provider || "antigravity").toLowerCase();

  // If user is on harness mode and health or account probe is still settling, wait before deciding
  if (backend === "harness" && (healthLoading || health?.harness?.probing)) {
    return "wait";
  }

  const hasConfiguredApiKey = backend === "api" && Boolean(flags.api_key_configured);
  const harnessCliReady = Boolean(health?.harness?.active_cli?.ok);
  const harnessAuthed = Boolean(harnessAccounts[harnessProvider]?.authenticated);
  const hasConfiguredHarness = backend === "harness" && (harnessAuthed || harnessCliReady);

  if (hasConfiguredApiKey || hasConfiguredHarness || projectsCount > 0) {
    return "auto_complete";
  }

  return "show";
}
