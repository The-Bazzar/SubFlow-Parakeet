import { beforeEach, describe, expect, it, vi } from "vitest";
import type { DesktopSettings, JobRecord } from "@/lib/types";
import { useWorkbenchStore } from "../useWorkbenchStore";

vi.mock("sonner", () => ({
  toast: {
    info: vi.fn(),
    success: vi.fn(),
    error: vi.fn(),
  },
}));

function makeSettings(overrides: Partial<DesktopSettings> = {}): DesktopSettings {
  return {
    project_dir: "/proj",
    workspace_dir: "/ws",
    theme: "auto",
    accent_preset: "blue",
    windows_accent: false,
    ui_font: "preset:inter",
    mono_font: "preset:jetbrains-mono",
    ui_zoom: 1.0,
    minimize_to_tray: false,
    aegisub_path: "",
    subtitle_edit_path: "",
    external_player_path: "",
    ...overrides,
  } as DesktopSettings;
}

function makeJob(id: string, status: JobRecord["status"]): JobRecord {
  return {
    id,
    command: "pipeline",
    status,
    summary: `job-${id}`,
    created_at: "2026-12-27T00:00:00Z",
    started_at: "2026-12-27T00:00:01Z",
    exit_code: null,
    workspace_dir: "/ws",
  };
}

describe("useWorkbenchStore", () => {
  const mockApi = {
    updateSettings: vi.fn(),
    listJobs: vi.fn(),
    getJobLogs: vi.fn(),
    listProjects: vi.fn(),
    refreshEnvHealth: vi.fn(),
  };

  beforeEach(() => {
    vi.clearAllMocks();
    useWorkbenchStore.setState({
      api: mockApi as never,
      ready: true,
      activeTab: "deck",
      settingsSection: "env",
      harnessWizardOpen: false,
      harnessWizardProvider: "antigravity",
      settings: makeSettings(),
      localFonts: [],
      health: {},
      jobs: [],
      jobProgress: {},
      selectedJobId: "",
      logsByJob: {},
      projects: [],
      pendingDrop: null,
      pendingAdvSearch: "",
      pendingCfgFileKey: "",
    });
  });

  it("normalizes legacy advanced section navigation and clears pending search state", () => {
    const store = useWorkbenchStore.getState();

    store.openSettingsSection("advanced", { envSearch: "PROXY" });
    expect(useWorkbenchStore.getState().activeTab).toBe("settings");
    expect(useWorkbenchStore.getState().settingsSection).toBe("env_all");
    expect(useWorkbenchStore.getState().pendingAdvSearch).toBe("PROXY");

    store.openSettingsSection("advanced", { cfgKey: "providers" });
    expect(useWorkbenchStore.getState().settingsSection).toBe("config_files");
    expect(useWorkbenchStore.getState().pendingCfgFileKey).toBe("providers");

    store.clearPendingAdvNav();
    expect(useWorkbenchStore.getState().pendingAdvSearch).toBe("");
    expect(useWorkbenchStore.getState().pendingCfgFileKey).toBe("");
  });

  it("canonicalizes Harness provider aliases when opening the wizard", () => {
    const store = useWorkbenchStore.getState();

    store.openHarnessWizard("agy");
    expect(useWorkbenchStore.getState().harnessWizardOpen).toBe(true);
    expect(useWorkbenchStore.getState().harnessWizardProvider).toBe("antigravity");

    store.openHarnessWizard("dsh");
    expect(useWorkbenchStore.getState().harnessWizardProvider).toBe("deepseek");

    store.openHarnessWizard("openai");
    expect(useWorkbenchStore.getState().harnessWizardProvider).toBe("codex");

    store.closeHarnessWizard();
    expect(useWorkbenchStore.getState().harnessWizardOpen).toBe(false);
  });

  it("routes dropped paths by file type and batch count", () => {
    const store = useWorkbenchStore.getState();

    store.handleDroppedPaths(["  ", ""]);
    expect(useWorkbenchStore.getState().pendingDrop).toBeNull();

    store.handleDroppedPaths(["/ws/demo.beautified.json"]);
    expect(useWorkbenchStore.getState().pendingDrop?.kind).toBe("json");
    expect(useWorkbenchStore.getState().activeTab).toBe("deck");

    store.handleDroppedPaths(["/ws/demo.en-zh.ass"]);
    expect(useWorkbenchStore.getState().pendingDrop?.kind).toBe("ass");

    store.handleDroppedPaths(["/ws/video.mp4"]);
    expect(useWorkbenchStore.getState().pendingDrop?.kind).toBe("single");

    store.handleDroppedPaths(["/ws/a.mp4", "/ws/b.mp4"]);
    expect(useWorkbenchStore.getState().pendingDrop?.kind).toBe("batch");
    expect(useWorkbenchStore.getState().pendingDrop?.value).toBe("/ws/a.mp4\n/ws/b.mp4");

    store.consumePendingDrop();
    expect(useWorkbenchStore.getState().pendingDrop).toBeNull();
  });

  it("detects running, stopping, and queued jobs accurately", () => {
    useWorkbenchStore.setState({ jobs: [makeJob("1", "succeeded"), makeJob("2", "failed")] });
    expect(useWorkbenchStore.getState().hasRunningJobs()).toBe(false);

    useWorkbenchStore.setState({ jobs: [makeJob("1", "succeeded"), makeJob("2", "queued")] });
    expect(useWorkbenchStore.getState().hasRunningJobs()).toBe(true);

    useWorkbenchStore.setState({ jobs: [makeJob("1", "stopping")] });
    expect(useWorkbenchStore.getState().hasRunningJobs()).toBe(true);
  });

  it("cycles theme and steps zoom with boundary clamping", async () => {
    mockApi.updateSettings.mockImplementation(async (patch: Partial<DesktopSettings>) => ({
      ...useWorkbenchStore.getState().settings!,
      ...patch,
    }));

    await useWorkbenchStore.getState().cycleTheme();
    expect(useWorkbenchStore.getState().settings?.theme).toBe("light");
    await useWorkbenchStore.getState().cycleTheme();
    expect(useWorkbenchStore.getState().settings?.theme).toBe("dark");
    await useWorkbenchStore.getState().cycleTheme();
    expect(useWorkbenchStore.getState().settings?.theme).toBe("auto");

    await useWorkbenchStore.getState().zoomIn();
    expect(useWorkbenchStore.getState().settings?.ui_zoom).toBe(1.1);
    await useWorkbenchStore.getState().resetZoom();
    expect(useWorkbenchStore.getState().settings?.ui_zoom).toBe(1.0);

    // Clamp at minimum zoom (0.8)
    useWorkbenchStore.setState({ settings: makeSettings({ ui_zoom: 0.8 }) });
    await useWorkbenchStore.getState().zoomOut();
    expect(useWorkbenchStore.getState().settings?.ui_zoom).toBe(0.8);
  });

  it("merges newer live WS log lines when selectJob fetches an older HTTP snapshot", async () => {
    useWorkbenchStore.setState({
      logsByJob: {
        "job-1": [
          { index: 1, raw: "old", text: "old", timestamp: "10:00:01", level: "INFO", stage: "run", message: "old" },
          { index: 3, raw: "live-newest", text: "live-newest", timestamp: "10:00:03", level: "INFO", stage: "run", message: "live-newest" },
        ],
      },
    });
    mockApi.getJobLogs.mockResolvedValue({
      total: 2400,
      lines: [
        { index: 1, raw: "old", text: "old", timestamp: "10:00:01", level: "INFO", stage: "run", message: "old" },
        { index: 2, raw: "snapshot-2", text: "snapshot-2", timestamp: "10:00:02", level: "INFO", stage: "run", message: "snapshot-2" },
      ],
    });

    await useWorkbenchStore.getState().selectJob("job-1");
    const merged = useWorkbenchStore.getState().logsByJob["job-1"];
    expect(merged.map((l) => l.index)).toEqual([1, 2, 3]);
    expect(merged[2].message).toBe("live-newest");
    expect(useWorkbenchStore.getState().logTotalsByJob["job-1"]).toBe(2400);
  });

  it("prunes stale job logs and updates selectedJobId on refreshJobs", async () => {
    useWorkbenchStore.setState({
      selectedJobId: "deleted-job",
      logsByJob: {
        "deleted-job": [{ index: 1, raw: "stale", text: "stale", timestamp: "10:00:00", level: "INFO", stage: "run", message: "stale" }],
        "job-alive": [{ index: 1, raw: "keep", text: "keep", timestamp: "10:00:01", level: "INFO", stage: "run", message: "keep" }],
      },
    });
    mockApi.listJobs.mockResolvedValue({
      jobs: [makeJob("job-alive", "succeeded")],
      progress: {},
    });
    mockApi.getJobLogs.mockResolvedValue({ lines: [] });

    await useWorkbenchStore.getState().refreshJobs();
    const state = useWorkbenchStore.getState();
    expect(state.selectedJobId).toBe("job-alive");
    expect(state.logsByJob["deleted-job"]).toBeUndefined();
    expect(state.logsByJob["job-alive"]).toHaveLength(1);
  });

  it("guards cross-tab and settings-section navigation when settingsDirty is true and resets cleanly on discard", () => {
    useWorkbenchStore.setState({
      activeTab: "settings",
      settingsSection: "common",
      settingsDirty: true,
      settingsResetNonce: 0,
      unsavedGuard: null,
    });

    // Attempting to leave settings via navigateTab must open unsavedGuard instead of leaking dirty state
    useWorkbenchStore.getState().navigateTab("deck");
    expect(useWorkbenchStore.getState().activeTab).toBe("settings");
    expect(useWorkbenchStore.getState().unsavedGuard).not.toBeNull();

    // Discarding increments settingsResetNonce, clears settingsDirty, and completes navigation
    useWorkbenchStore.getState().unsavedGuard?.onDiscard();
    expect(useWorkbenchStore.getState().activeTab).toBe("deck");
    expect(useWorkbenchStore.getState().settingsDirty).toBe(false);
    expect(useWorkbenchStore.getState().settingsResetNonce).toBe(1);

    // Same guard protects switching settings sub-sections via CommandPalette / TelemetryBar
    useWorkbenchStore.setState({
      activeTab: "settings",
      settingsSection: "common",
      settingsDirty: true,
      unsavedGuard: null,
    });
    useWorkbenchStore.getState().navigateSettingsSection("appearance");
    expect(useWorkbenchStore.getState().settingsSection).toBe("common");
    expect(useWorkbenchStore.getState().unsavedGuard).not.toBeNull();
    useWorkbenchStore.getState().unsavedGuard?.onDiscard();
    expect(useWorkbenchStore.getState().settingsSection).toBe("appearance");
    expect(useWorkbenchStore.getState().settingsDirty).toBe(false);
    expect(useWorkbenchStore.getState().settingsResetNonce).toBe(2);
  });

  it("persists navExpanded toggle without throwing when api resolves", () => {
    mockApi.updateSettings.mockResolvedValue(makeSettings({ nav_expanded: false }));
    useWorkbenchStore.setState({ navExpanded: true });
    useWorkbenchStore.getState().toggleNavExpanded();
    expect(useWorkbenchStore.getState().navExpanded).toBe(false);
    expect(mockApi.updateSettings).toHaveBeenCalledWith({ nav_expanded: false });
  });
});
