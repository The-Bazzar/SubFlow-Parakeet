import { describe, expect, it } from "vitest";
import { evaluateOnboardingTrigger, isPlaceholderSecret } from "@/lib/onboarding";
import type { DesktopSettings } from "@/lib/types";

function baseSettings(overrides: Partial<DesktopSettings> = {}): DesktopSettings {
  return {
    workspace_dir: "D:\\Videos",
    project_dir: "D:\\SubFlow",
    theme: "auto",
    accent_preset: "google_blue",
    ui_font: "auto",
    mono_font: "auto",
    ui_zoom: 1,
    minimize_to_tray: false,
    auto_scroll_logs: true,
    onboarding_completed: false,
    window_width: 1360,
    window_height: 860,
    window_x: null,
    window_y: null,
    window_maximized: false,
    ...overrides,
  };
}

describe("isPlaceholderSecret", () => {
  it("treats empty strings and template placeholders as unconfigured", () => {
    expect(isPlaceholderSecret("")).toBe(true);
    expect(isPlaceholderSecret("  ")).toBe(true);
    expect(isPlaceholderSecret("sk-xxx")).toBe(true);
    expect(isPlaceholderSecret("sk-or-v1-xxx")).toBe(true);
    expect(isPlaceholderSecret("xxx")).toBe(true);
    expect(isPlaceholderSecret("tvly-xxx")).toBe(true);
    expect(isPlaceholderSecret("keychain:bad_xxx")).toBe(true);
  });

  it("accepts real API keys and valid keychain references", () => {
    expect(isPlaceholderSecret("demo-provider-token-12345")).toBe(false);
    expect(isPlaceholderSecret("valid-key-sample-001")).toBe(false);
    expect(isPlaceholderSecret("keychain:DEEPSEEK_API_KEY")).toBe(false);
    expect(isPlaceholderSecret("keychain:TEST_KEY_XXX")).toBe(false);
  });
});

describe("evaluateOnboardingTrigger", () => {
  it("returns done when already completed", () => {
    expect(
      evaluateOnboardingTrigger({
        settings: baseSettings({ onboarding_completed: true }),
        health: { flags: { semantic_backend: "api", api_key_configured: false } },
        healthLoading: false,
        harnessAccounts: {},
        projectsLoading: false,
        projectsCount: 0,
      })
    ).toBe("done");
  });

  it("waits while health flags or project scan are still loading", () => {
    expect(
      evaluateOnboardingTrigger({
        settings: baseSettings(),
        health: {},
        healthLoading: true,
        harnessAccounts: {},
        projectsLoading: false,
        projectsCount: 0,
      })
    ).toBe("wait");

    expect(
      evaluateOnboardingTrigger({
        settings: baseSettings(),
        health: { flags: { semantic_backend: "api", api_key_configured: false } },
        healthLoading: false,
        harnessAccounts: {},
        projectsLoading: true,
        projectsCount: 0,
      })
    ).toBe("wait");
  });

  it("auto-completes silently for returning users who already configured an API key, Harness CLI, or projects", () => {
    expect(
      evaluateOnboardingTrigger({
        settings: baseSettings(),
        health: { flags: { semantic_backend: "api", api_key_configured: true } },
        healthLoading: false,
        harnessAccounts: {},
        projectsLoading: false,
        projectsCount: 0,
      })
    ).toBe("auto_complete");

    expect(
      evaluateOnboardingTrigger({
        settings: baseSettings(),
        health: {
          flags: { semantic_backend: "harness", api_key_configured: false },
          harness: { backend: "harness", provider: "antigravity", probing: false, active_cli: { ok: true } },
        },
        healthLoading: false,
        harnessAccounts: {},
        projectsLoading: false,
        projectsCount: 0,
      })
    ).toBe("auto_complete");

    expect(
      evaluateOnboardingTrigger({
        settings: baseSettings(),
        health: { flags: { semantic_backend: "api", api_key_configured: false } },
        healthLoading: false,
        harnessAccounts: {},
        projectsLoading: false,
        projectsCount: 2,
      })
    ).toBe("auto_complete");
  });

  it("shows onboarding wizard for brand-new unconfigured users even if another unrelated provider key exists in OS env", () => {
    expect(
      evaluateOnboardingTrigger({
        settings: baseSettings(),
        health: { flags: { semantic_backend: "api", api_key_configured: false, any_cloud_api_key_configured: true } },
        healthLoading: false,
        harnessAccounts: {},
        projectsLoading: false,
        projectsCount: 0,
      })
    ).toBe("show");
  });
});
