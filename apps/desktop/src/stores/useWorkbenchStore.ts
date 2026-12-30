import { create } from "zustand";
import { toast } from "sonner";
import { SubFlowApiClient } from "@/lib/api";
import { applyFontVariables } from "@/lib/fonts";
import { getPlatform } from "@/lib/platform";
import { invokeSettingsSaver } from "@/lib/settingsSaveBus";
import { applyThemeAndAccent } from "@/lib/theme";
import type {
  DesktopSettings,
  ExternalToolStatus,
  HarnessAccountInfo,
  HarnessAuthSession,
  HarnessInstallSession,
  JobProgress,
  JobRecord,
  LocalFontEntry,
  LogLine,
  NavTab,
  ProjectSummary,
  SettingsSection,
} from "@/lib/types";

const ZOOM_STEPS = [0.8, 0.9, 1.0, 1.1, 1.25, 1.5];

interface DroppedPayload {
  kind: "single" | "batch" | "json" | "ass";
  value: string;
  ts: number;
}

export interface ToolUpdateProgress {
  percent: number;
  message: string;
  running: boolean;
}

export interface UnsavedGuardRequest {
  title: string;
  description: string;
  saveLabel?: string;
  discardLabel?: string;
  onSave?: () => Promise<boolean>;
  onDiscard: () => void;
}

interface WorkbenchState {
  api: SubFlowApiClient | null;
  ready: boolean;
  bootError: string | null;
  appVersion: string;
  wsConnected: boolean;

  activeTab: NavTab;
  settingsSection: SettingsSection;
  navExpanded: boolean;
  commandOpen: boolean;
  shortcutsOpen: boolean;
  onboardingOpen: boolean;
  quitConfirmOpen: boolean;
  unsavedGuard: UnsavedGuardRequest | null;
  settingsDirty: boolean;
  settingsResetNonce: number;

  settings: DesktopSettings | null;
  effectiveTheme: "light" | "dark";
  localFonts: LocalFontEntry[];
  fontsLoading: boolean;
  externalTools: ExternalToolStatus[];
  externalToolsLoading: boolean;

  health: Record<string, any>;
  healthLoading: boolean;
  harnessAccounts: Record<string, HarnessAccountInfo>;
  harnessAuthSessions: Record<string, HarnessAuthSession | null>;
  harnessInstallSessions: Record<string, HarnessInstallSession | null>;
  harnessInstallTick: number;
  harnessWizardOpen: boolean;
  harnessWizardProvider: string;
  toolUpdateProgress: Record<string, ToolUpdateProgress>;
  toolsVersionTick: number;

  jobs: JobRecord[];
  jobProgress: Record<string, JobProgress>;
  selectedJobId: string;
  logsByJob: Record<string, LogLine[]>;
  logTotalsByJob: Record<string, number>;

  projects: ProjectSummary[];
  projectsLoading: boolean;
  pendingDrop: DroppedPayload | null;
  pendingAdvSearch: string;
  pendingCfgFileKey: string;

  bootstrap: () => Promise<void>;
  setTab: (tab: NavTab) => void;
  navigateTab: (tab: NavTab) => void;
  openSettingsSection: (sec: SettingsSection, opts?: { envSearch?: string; cfgKey?: string }) => void;
  navigateSettingsSection: (sec: SettingsSection, opts?: { envSearch?: string; cfgKey?: string }) => void;
  toggleNavExpanded: () => void;
  setCommandOpen: (open: boolean) => void;
  setShortcutsOpen: (open: boolean) => void;
  setOnboardingOpen: (open: boolean) => void;
  completeOnboarding: () => Promise<void>;
  setQuitConfirmOpen: (open: boolean) => void;
  openHarnessWizard: (provider?: string) => void;
  closeHarnessWizard: () => void;
  requestUnsavedGuard: (req: UnsavedGuardRequest) => void;
  closeUnsavedGuard: () => void;
  setSettingsDirty: (dirty: boolean) => void;

  updateSettings: (patch: Partial<DesktopSettings>, silent?: boolean) => Promise<void>;
  cycleTheme: () => Promise<void>;
  zoomIn: () => Promise<void>;
  zoomOut: () => Promise<void>;
  resetZoom: () => Promise<void>;
  pickWorkspaceDir: () => Promise<void>;
  pickProjectDir: () => Promise<void>;

  refreshHealth: () => Promise<void>;
  refreshHarnessAccount: (
    provider: string,
    opts?: { includeModels?: boolean; refresh?: boolean }
  ) => Promise<HarnessAccountInfo | null>;
  refreshFonts: (force?: boolean) => Promise<void>;
  refreshExternalTools: () => Promise<void>;
  refreshJobs: () => Promise<void>;
  selectJob: (jobId: string) => Promise<void>;
  refreshProjects: () => Promise<void>;
  handleDroppedPaths: (paths: string[]) => void;
  consumePendingDrop: () => void;
  clearPendingAdvNav: () => void;
  hasRunningJobs: () => boolean;
}

let wsInstance: WebSocket | null = null;
let wsReconnectTimer: ReturnType<typeof setTimeout> | null = null;
let wsHasConnectedOnce = false;
let bootstrapInFlight = false;
const pendingLogBatches = new Map<string, LogLine[]>();
const pendingProgressUpdates = new Map<string, JobProgress>();
let pendingLogFlushTimer: ReturnType<typeof setTimeout> | null = null;
const ENV_SETUP_COMMANDS = new Set(["setup-asr", "setup-mfa", "init"]);

function applyVisualPrefs(settings: DesktopSettings, localFonts: LocalFontEntry[]): "light" | "dark" {
  const eff = applyThemeAndAccent(
    settings.theme,
    settings.accent_preset,
    settings.windows_accent,
    settings.surface_material
  );
  applyFontVariables(settings.ui_font, settings.mono_font, localFonts);
  const plat = getPlatform();
  void plat.setZoomFactor(settings.ui_zoom || 1.0);
  void plat.setMinimizeToTray(Boolean(settings.minimize_to_tray));
  void plat.setWindowTheme?.(eff === "dark");
  return eff;
}

export const useWorkbenchStore = create<WorkbenchState>((set, get) => ({
  api: null,
  ready: false,
  bootError: null,
  appVersion: "6.0.0",
  wsConnected: false,

  activeTab: "deck",
  settingsSection: "env",
  navExpanded: true,
  commandOpen: false,
  shortcutsOpen: false,
  onboardingOpen: false,
  quitConfirmOpen: false,
  unsavedGuard: null,
  settingsDirty: false,
  settingsResetNonce: 0,

  settings: null,
  effectiveTheme: "light",
  localFonts: [],
  fontsLoading: false,
  externalTools: [],
  externalToolsLoading: false,

  health: {},
  healthLoading: false,
  harnessAccounts: {},
  harnessAuthSessions: {},
  harnessInstallSessions: {},
  harnessInstallTick: 0,
  harnessWizardOpen: false,
  harnessWizardProvider: "antigravity",
  toolUpdateProgress: {},
  toolsVersionTick: 0,

  jobs: [],
  jobProgress: {},
  selectedJobId: "",
  logsByJob: {},
  logTotalsByJob: {},

  projects: [],
  projectsLoading: false,
  pendingDrop: null,
  pendingAdvSearch: "",
  pendingCfgFileKey: "",

  async bootstrap() {
    if (get().api || bootstrapInFlight) return;
    bootstrapInFlight = true;
    if (get().bootError) set({ bootError: null });
    try {
      const platform = getPlatform();
      const cfg = await platform.getBackendConfig();
      const api = new SubFlowApiClient(cfg.baseUrl, cfg.token);
      set({ api, appVersion: cfg.version || "6.0.0" });

      // Phase 1 (Critical path): only fetch tiny local settings, jobs & cached health so first paint is instant
      const [settings, jobsRes, healthRes] = await Promise.all([
        api.getSettings(),
        api.listJobs().catch(() => ({ jobs: [], progress: {} })),
        api.getEnvHealth().catch(() => ({ loading: false, data: {} })),
      ]);

      const eff = applyVisualPrefs(settings, []);
      const firstJobId = jobsRes.jobs[0]?.id || "";

      set({
        ready: true,
        bootError: null,
        settings,
        effectiveTheme: eff,
        navExpanded: settings.nav_expanded ?? true,
        jobs: jobsRes.jobs,
        jobProgress: jobsRes.progress,
        selectedJobId: firstJobId,
        health: healthRes.data || {},
        healthLoading: Boolean(healthRes.loading),
        projectsLoading: true,
        fontsLoading: true,
      });

      // Phase 2 (Non-blocking background hydration): projects scan (prefer native Rust IPC), OS fonts, external tools, logs
      const scanProjectsFast = async () => {
        if (platform.scanWorkspaceProjects && settings.workspace_dir) {
          try {
            return await platform.scanWorkspaceProjects(settings.workspace_dir, true);
          } catch {
            // Fall back to Python HTTP scanner below
          }
        }
        return await api.listProjects(true);
      };
      void scanProjectsFast()
        .then((projRes) => {
          set({ projects: projRes.projects || [], projectsLoading: false });
        })
        .catch(() => {
          set({ projectsLoading: false });
        });

      void api
        .getSystemFonts(false)
        .then((fontsRes) => {
          const curSettings = get().settings;
          const installed = fontsRes.installed || [];
          set({ localFonts: installed, fontsLoading: false });
          if (curSettings) {
            applyFontVariables(curSettings.ui_font, curSettings.mono_font, installed);
          }
        })
        .catch(() => {
          set({ fontsLoading: false });
        });

      if (firstJobId) {
        void get().selectJob(firstJobId);
      }

      void get().refreshExternalTools();

      const initHarness = (healthRes.data as Record<string, any> | undefined)?.harness;
      if (
        initHarness &&
        !initHarness.probing &&
        initHarness.backend === "harness" &&
        initHarness.active_cli?.ok &&
        initHarness.provider
      ) {
        void get().refreshHarnessAccount(String(initHarness.provider).toLowerCase(), { includeModels: true });
      }

      // Connect real-time WebSocket event stream with auto-reconnect and missed-event resync
      const connectWs = () => {
        if (wsInstance && wsInstance.readyState <= WebSocket.OPEN) return;
        const ws = new WebSocket(api.wsEventsUrl());
        wsInstance = ws;
        ws.onopen = () => {
          const isReconnect = wsHasConnectedOnce;
          wsHasConnectedOnce = true;
          set({ wsConnected: true });
          if (isReconnect) {
            void get().refreshJobs();
            const curJob = get().selectedJobId;
            if (curJob) void get().selectJob(curJob);
          }
        };
        ws.onclose = () => {
          set({ wsConnected: false });
          wsInstance = null;
          if (wsReconnectTimer) clearTimeout(wsReconnectTimer);
          wsReconnectTimer = setTimeout(connectWs, 2000);
        };
        ws.onmessage = (ev) => {
          try {
            const msg = JSON.parse(String(ev.data || "{}"));
            const t = String(msg.type || "");
            if (t === "health_loading") {
              set({ healthLoading: Boolean(msg.loading) });
            } else if (t === "health_updated") {
              set({
                healthLoading: Boolean(msg.loading),
                ...(msg.data ? { health: msg.data } : {}),
              });
              const harnessData = msg.data?.harness;
              if (
                harnessData &&
                !harnessData.probing &&
                harnessData.backend === "harness" &&
                harnessData.active_cli?.ok &&
                harnessData.provider
              ) {
                const prov = String(harnessData.provider).toLowerCase();
                if (!get().harnessAccounts[prov]) {
                  void get().refreshHarnessAccount(prov, { includeModels: true });
                }
              }
            } else if (t === "harness_auth_session") {
              const prov = String(msg.provider || "").toLowerCase();
              const sess = (msg.session ?? null) as HarnessAuthSession | null;
              if (prov) {
                set((s) => ({
                  harnessAuthSessions: { ...s.harnessAuthSessions, [prov]: sess },
                  harnessAccounts: s.harnessAccounts[prov]
                    ? { ...s.harnessAccounts, [prov]: { ...s.harnessAccounts[prov], auth_session: sess } }
                    : s.harnessAccounts,
                }));
              }
            } else if (t === "harness_account_updated") {
              const prov = String(msg.provider || "").toLowerCase();
              const acc = msg.account as HarnessAccountInfo | undefined;
              const sess = (msg.session ?? acc?.auth_session ?? null) as HarnessAuthSession | null;
              if (prov && acc) {
                set((s) => ({
                  harnessAccounts: { ...s.harnessAccounts, [prov]: acc },
                  harnessAuthSessions: { ...s.harnessAuthSessions, [prov]: sess },
                }));
                if (sess?.status === "succeeded") {
                  const who = acc.account ? `（${acc.account}）` : "";
                  toast.success(`${acc.display_name} 登录成功${who}`);
                } else if (sess?.status === "failed" && sess.message) {
                  toast.error(`${acc.display_name} 登录失败：${sess.message}`);
                }
              }
            } else if (t === "harness_install_session") {
              const prov = String(msg.provider || "").toLowerCase();
              const sess = (msg.session ?? null) as HarnessInstallSession | null;
              if (prov) {
                set((s) => ({
                  harnessInstallSessions: { ...s.harnessInstallSessions, [prov]: sess },
                }));
              }
            } else if (t === "harness_install_done") {
              const prov = String(msg.provider || "").toLowerCase();
              const sess = (msg.session ?? null) as HarnessInstallSession | null;
              const acc = msg.account as HarnessAccountInfo | undefined;
              if (prov) {
                set((s) => ({
                  harnessInstallSessions: { ...s.harnessInstallSessions, [prov]: sess },
                  harnessInstallTick: s.harnessInstallTick + 1,
                  ...(acc ? { harnessAccounts: { ...s.harnessAccounts, [prov]: acc } } : {}),
                }));
                if (sess?.status === "succeeded") {
                  toast.success(`${acc?.display_name || prov.toUpperCase()} 安装完成`);
                } else if (sess?.status === "failed") {
                  toast.error(sess.message || `${prov.toUpperCase()} 安装失败`);
                }
              }
            } else if (t === "settings_updated" && msg.data) {
              const nextSettings = msg.data as DesktopSettings;
              const nextEff = applyVisualPrefs(nextSettings, get().localFonts);
              set({ settings: nextSettings, effectiveTheme: nextEff });
            } else if (t === "log" || t === "job_log") {
              const inner = msg.data && typeof msg.data === "object" ? msg.data : msg;
              const jid = String(msg.job_id || inner.job_id || "");
              const line = (msg.line || msg.entry || inner.line || inner.entry) as LogLine | undefined;
              if (jid && line) {
                const bucket = pendingLogBatches.get(jid);
                if (bucket) bucket.push(line);
                else pendingLogBatches.set(jid, [line]);
              }
              if (jid && msg.progress) {
                pendingProgressUpdates.set(jid, msg.progress as JobProgress);
              }
              if ((pendingLogBatches.size > 0 || pendingProgressUpdates.size > 0) && !pendingLogFlushTimer) {
                pendingLogFlushTimer = setTimeout(() => {
                  pendingLogFlushTimer = null;
                  const logSnapshot = pendingLogBatches.size > 0 ? new Map(pendingLogBatches) : null;
                  const progSnapshot = pendingProgressUpdates.size > 0 ? new Map(pendingProgressUpdates) : null;
                  pendingLogBatches.clear();
                  pendingProgressUpdates.clear();
                  if (!logSnapshot && !progSnapshot) return;
                  set((s) => {
                    const patch: Partial<WorkbenchState> = {};
                    if (logSnapshot) {
                      const nextLogsByJob = { ...s.logsByJob };
                      const nextLogTotals = { ...s.logTotalsByJob };
                      let logsChanged = false;
                      for (const [jobId, incoming] of logSnapshot.entries()) {
                        const prev = nextLogsByJob[jobId] || [];
                        let lastIdx = prev.length > 0 ? prev[prev.length - 1]?.index : undefined;
                        const fresh: LogLine[] = [];
                        for (const item of incoming) {
                          if (item.index !== undefined && lastIdx !== undefined && item.index <= lastIdx) {
                            continue;
                          }
                          fresh.push(item);
                          if (item.index !== undefined) lastIdx = item.index;
                        }
                        if (fresh.length === 0) continue;
                        const combined = [...prev, ...fresh];
                        nextLogsByJob[jobId] = combined.length > 2500 ? combined.slice(-2000) : combined;
                        const maxIdx = lastIdx !== undefined ? lastIdx + 1 : combined.length;
                        nextLogTotals[jobId] = Math.max(nextLogTotals[jobId] || 0, combined.length, maxIdx);
                        logsChanged = true;
                      }
                      if (logsChanged) {
                        patch.logsByJob = nextLogsByJob;
                        patch.logTotalsByJob = nextLogTotals;
                      }
                    }
                    if (progSnapshot) {
                      const nextProgress = { ...s.jobProgress };
                      for (const [jobId, prog] of progSnapshot.entries()) {
                        nextProgress[jobId] = prog;
                      }
                      patch.jobProgress = nextProgress;
                    }
                    return patch;
                  });
                }, 80);
              }
            } else if (t === "queue_updated") {
              const inner = msg.data && typeof msg.data === "object" ? msg.data : msg;
              const activeId = String(inner.active_job_id || "");
              const curJobs = get().jobs;
              if (activeId && !curJobs.some((j) => j.id === activeId)) {
                void get().refreshJobs();
              }
            } else if (t.startsWith("job") || msg.job) {
              const rawJob = msg.job || (t === "job_updated" && msg.data && typeof msg.data === "object" && "id" in msg.data ? msg.data : undefined);
              const job = rawJob as JobRecord | undefined;
              const jid = String(msg.job_id || job?.id || "");
              if (job && jid) {
                const prevStatus = get().jobs.find((j) => j.id === jid)?.status;
                set((s) => {
                  const exists = s.jobs.some((j) => j.id === jid);
                  const jobs = exists ? s.jobs.map((j) => (j.id === jid ? job : j)) : [job, ...s.jobs];
                  const running = jobs.find((j) => j.status === "running" || j.status === "stopping");
                  const nextProgress = (msg.progress || job.progress) as JobProgress | undefined;
                  const prog = nextProgress ? { ...s.jobProgress, [jid]: nextProgress } : s.jobProgress;
                  if (running) {
                    const pct = Number(prog[running.id]?.overall_percent || 0);
                    void getPlatform().setTaskbarProgress(pct > 0 ? "normal" : "indeterminate", pct / 100);
                  } else {
                    void getPlatform().setTaskbarProgress("none");
                  }
                  const selectedStillExists = jobs.some((j) => j.id === s.selectedJobId);
                  return {
                    jobs,
                    jobProgress: prog,
                    selectedJobId: selectedStillExists ? s.selectedJobId : jid,
                  };
                });
                const wasActive = prevStatus === "running" || prevStatus === "stopping";
                if (wasActive && (job.status === "succeeded" || job.status === "failed")) {
                  const title = job.status === "succeeded" ? "任务已完成 · SubFlow Parakeet" : "任务执行失败 · SubFlow Parakeet";
                  const body = job.status === "succeeded"
                    ? `${job.command}：${job.summary || job.id}`
                    : `${job.command} 失败：${job.error || job.summary || job.id}`;
                  void getPlatform().sendNativeNotification?.(title, body);
                }
                if (job.status === "succeeded") {
                  if (ENV_SETUP_COMMANDS.has(job.command)) {
                    void get().refreshHealth();
                  } else {
                    void get().refreshProjects();
                  }
                }
              } else {
                void get().refreshJobs();
              }
            } else if (t === "tool_update_progress") {
              const tid = String(msg.tool_id || "");
              if (tid) {
                set((s) => ({
                  toolUpdateProgress: {
                    ...s.toolUpdateProgress,
                    [tid]: {
                      percent: Math.max(0, Math.min(100, Number(msg.percent || 0))),
                      message: String(msg.message || "更新中..."),
                      running: true,
                    },
                  },
                }));
              }
            } else if (t === "tool_update_done") {
              const tid = String(msg.tool_id || "");
              set((s) => {
                const next = { ...s.toolUpdateProgress };
                if (tid) delete next[tid];
                return { toolUpdateProgress: next, toolsVersionTick: s.toolsVersionTick + 1 };
              });
              if (msg.ok) toast.success(`工具 ${tid} 更新完成`);
              else toast.error(`工具 ${tid} 更新失败：${msg.error || "未知错误"}`);
            }
          } catch {
            // ignore malformed frames
          }
        };
      };
      connectWs();

      // Reactively follow Windows OS light/dark theme switches when theme === "auto"
      if (typeof window !== "undefined" && window.matchMedia) {
        const mq = window.matchMedia("(prefers-color-scheme: dark)");
        mq.addEventListener("change", () => {
          const curSettings = get().settings;
          if (curSettings && curSettings.theme === "auto") {
            const nextEff = applyThemeAndAccent(
              "auto",
              curSettings.accent_preset,
              curSettings.windows_accent,
              curSettings.surface_material
            );
            void getPlatform().setWindowTheme?.(nextEff === "dark");
            set({ effectiveTheme: nextEff });
          }
        });
      }
    } catch (err) {
      set({ bootError: err instanceof Error ? err.message : String(err) });
    } finally {
      bootstrapInFlight = false;
    }
  },

  setTab(tab) {
    set({ activeTab: tab });
    if (tab === "monitor" && get().projects.length === 0) {
      void get().refreshProjects();
    }
  },

  navigateTab(tab) {
    if (get().activeTab === tab) return;
    if (get().activeTab === "settings" && get().settingsDirty) {
      get().requestUnsavedGuard({
        title: "离开设置页前是否保存修改？",
        description: "当前设置分区存在尚未保存的修改（也可直接按 Ctrl+S 快速保存）。",
        saveLabel: "保存并切换",
        discardLabel: "放弃并切换",
        onSave: () => invokeSettingsSaver(),
        onDiscard: () => {
          set((s) => ({ settingsDirty: false, settingsResetNonce: s.settingsResetNonce + 1 }));
          get().setTab(tab);
        },
      });
      return;
    }
    get().setTab(tab);
  },

  openSettingsSection(sec, opts) {
    const normalized: SettingsSection =
      sec === "advanced" ? (opts?.cfgKey ? "config_files" : "env_all") : sec;
    set({
      activeTab: "settings",
      settingsSection: normalized,
      pendingAdvSearch: opts?.envSearch || "",
      pendingCfgFileKey: opts?.cfgKey || "",
    });
  },

  navigateSettingsSection(sec, opts) {
    const normalized: SettingsSection =
      sec === "advanced" ? (opts?.cfgKey ? "config_files" : "env_all") : sec;
    const curSec = get().settingsSection === "advanced" ? "env_all" : get().settingsSection;
    const leavingDirtySection =
      get().activeTab === "settings" && get().settingsDirty && normalized !== curSec;
    if (leavingDirtySection) {
      get().requestUnsavedGuard({
        title: "切换设置分区前是否保存？",
        description: "当前设置分区存在尚未保存的修改（也可直接按 Ctrl+S 快速保存）。",
        saveLabel: "保存并切换",
        discardLabel: "放弃并切换",
        onSave: () => invokeSettingsSaver(),
        onDiscard: () => {
          set((s) => ({ settingsDirty: false, settingsResetNonce: s.settingsResetNonce + 1 }));
          get().openSettingsSection(normalized, opts);
        },
      });
      return;
    }
    get().openSettingsSection(normalized, opts);
  },

  toggleNavExpanded() {
    const next = !get().navExpanded;
    set({ navExpanded: next });
    const api = get().api;
    if (api && get().settings) {
      void api
        .updateSettings({ nav_expanded: next })
        .then((updated) => {
          if (updated) set({ settings: updated });
        })
        .catch(() => {});
    }
  },

  setCommandOpen(open) {
    set({ commandOpen: open });
  },

  setShortcutsOpen(open) {
    set({ shortcutsOpen: open });
  },

  setOnboardingOpen(open) {
    set({ onboardingOpen: open });
  },

  async completeOnboarding() {
    set({ onboardingOpen: false });
    if (get().settings && !get().settings?.onboarding_completed) {
      await get().updateSettings({ onboarding_completed: true }, true);
    }
  },

  setQuitConfirmOpen(open) {
    set({ quitConfirmOpen: open });
  },

  openHarnessWizard(provider) {
    const raw = (provider || get().health?.harness?.provider || "antigravity").toLowerCase();
    const canonical = raw === "agy" ? "antigravity" : raw === "openai" ? "codex" : raw === "dsh" ? "deepseek" : raw;
    set({
      activeTab: "settings",
      settingsSection: "env",
      harnessWizardOpen: true,
      harnessWizardProvider: canonical,
    });
  },

  closeHarnessWizard() {
    set({ harnessWizardOpen: false });
  },

  requestUnsavedGuard(req) {
    set({ unsavedGuard: req });
  },

  closeUnsavedGuard() {
    set({ unsavedGuard: null });
  },

  setSettingsDirty(dirty) {
    set({ settingsDirty: dirty });
  },

  async updateSettings(patch, silent = false) {
    const api = get().api;
    if (!api) return;
    const prevWs = get().settings?.workspace_dir;
    const prevProj = get().settings?.project_dir;
    const prevToolsSig = [
      get().settings?.aegisub_path || "",
      get().settings?.subtitle_edit_path || "",
      get().settings?.external_player_path || "",
    ].join("|");
    const updated = await api.updateSettings(patch);
    const eff = applyVisualPrefs(updated, get().localFonts);
    set({ settings: updated, effectiveTheme: eff });
    const nextToolsSig = [
      updated.aegisub_path || "",
      updated.subtitle_edit_path || "",
      updated.external_player_path || "",
    ].join("|");
    if (nextToolsSig !== prevToolsSig) {
      void get().refreshExternalTools();
    }
    if (updated.workspace_dir !== prevWs) {
      void get().refreshProjects();
      void get().refreshHealth();
      if (!silent) toast.success(`工作区已切换至 ${updated.workspace_dir}`);
    }
    if (updated.project_dir !== prevProj) {
      void get().refreshHealth();
      if (!silent) toast.success(`配置目录已切换至 ${updated.project_dir}`);
    }
  },

  async cycleTheme() {
    const cur = get().settings?.theme || "auto";
    const order: ("auto" | "light" | "dark")[] = ["auto", "light", "dark"];
    const next = order[(order.indexOf(cur) + 1) % order.length];
    await get().updateSettings({ theme: next }, true);
    const names = { auto: "跟随系统", light: "浅色外观", dark: "深色外观" };
    toast.info(`外观已切换为：${names[next]}`, { id: "sf-theme" });
  },

  async zoomIn() {
    const cur = get().settings?.ui_zoom ?? 1.0;
    const next = ZOOM_STEPS.find((z) => z > cur + 0.005) ?? ZOOM_STEPS[ZOOM_STEPS.length - 1];
    await get().updateSettings({ ui_zoom: next }, true);
    toast.info(`界面缩放：${Math.round(next * 100)}%`, { id: "sf-zoom" });
  },

  async zoomOut() {
    const cur = get().settings?.ui_zoom ?? 1.0;
    const rev = [...ZOOM_STEPS].reverse();
    const next = rev.find((z) => z < cur - 0.005) ?? ZOOM_STEPS[0];
    await get().updateSettings({ ui_zoom: next }, true);
    toast.info(`界面缩放：${Math.round(next * 100)}%`, { id: "sf-zoom" });
  },

  async resetZoom() {
    await get().updateSettings({ ui_zoom: 1.0 }, true);
    toast.info("界面缩放已恢复 100%", { id: "sf-zoom" });
  },

  async pickWorkspaceDir() {
    const dir = await getPlatform().pickDirectory("选择输出工作区目录", get().settings?.workspace_dir);
    if (dir) await get().updateSettings({ workspace_dir: dir });
  },

  async pickProjectDir() {
    const dir = await getPlatform().pickDirectory("选择配置根目录 (--project-dir)", get().settings?.project_dir);
    if (dir) await get().updateSettings({ project_dir: dir });
  },

  async refreshHealth() {
    const api = get().api;
    if (!api) return;
    set({ healthLoading: true });
    await api.refreshEnvHealth();
  },

  async refreshHarnessAccount(provider, opts = {}) {
    const api = get().api;
    if (!api || !provider) return null;
    try {
      const info = await api.getHarnessAccount(provider, opts);
      set((s) => ({
        harnessAccounts: { ...s.harnessAccounts, [info.provider]: info },
        harnessAuthSessions: { ...s.harnessAuthSessions, [info.provider]: info.auth_session ?? null },
      }));
      return info;
    } catch {
      return null;
    }
  },

  async refreshFonts(force = false) {
    const api = get().api;
    if (!api) return;
    set({ fontsLoading: true });
    try {
      const res = await api.getSystemFonts(force);
      const settings = get().settings;
      if (settings) applyFontVariables(settings.ui_font, settings.mono_font, res.installed);
      set({ localFonts: res.installed, fontsLoading: false });
      if (force) toast.success(`已扫描到本机 ${res.count} 个字体家族`);
    } catch {
      set({ fontsLoading: false });
    }
  },

  async refreshExternalTools() {
    set({ externalToolsLoading: true });
    try {
      const s = get().settings;
      const tools = await getPlatform().detectExternalTools({
        aegisubPath: s?.aegisub_path,
        subtitleEditPath: s?.subtitle_edit_path,
        externalPlayerPath: s?.external_player_path,
      });
      set({ externalTools: tools, externalToolsLoading: false });
    } catch {
      set({ externalToolsLoading: false });
    }
  },

  async refreshJobs() {
    const api = get().api;
    if (!api) return;
    const res = await api.listJobs();
    const prevSelected = get().selectedJobId;
    const validIds = new Set(res.jobs.map((j) => j.id));
    const nextSelected = prevSelected && validIds.has(prevSelected) ? prevSelected : (res.jobs[0]?.id || "");

    set((s) => {
      const nextLogs: Record<string, LogLine[]> = {};
      const nextTotals: Record<string, number> = {};
      for (const id of validIds) {
        if (s.logsByJob[id]) nextLogs[id] = s.logsByJob[id];
        if (s.logTotalsByJob[id] !== undefined) nextTotals[id] = s.logTotalsByJob[id];
      }
      return {
        jobs: res.jobs,
        jobProgress: { ...res.progress },
        logsByJob: nextLogs,
        logTotalsByJob: nextTotals,
        selectedJobId: nextSelected,
      };
    });

    if (nextSelected && (nextSelected !== prevSelected || !(get().logsByJob[nextSelected]?.length))) {
      void get().selectJob(nextSelected);
    }
  },

  async selectJob(jobId) {
    set({ selectedJobId: jobId });
    const api = get().api;
    if (!api || !jobId) return;
    try {
      const logs = await api.getJobLogs(jobId, 0, 1500, true);
      const fetched = logs.lines ?? logs.entries ?? [];
      const fetchedTotal = typeof logs.total === "number" ? logs.total : fetched.length;
      set((s) => {
        const existing = s.logsByJob[jobId] || [];
        if (fetched.length === 0) {
          return existing.length > 0
            ? {}
            : {
                logsByJob: { ...s.logsByJob, [jobId]: [] },
                logTotalsByJob: { ...s.logTotalsByJob, [jobId]: fetchedTotal },
              };
        }
        const maxFetchedIdx = fetched[fetched.length - 1]?.index;
        const newerLive =
          maxFetchedIdx !== undefined
            ? existing.filter((l) => l.index !== undefined && l.index > maxFetchedIdx)
            : [];
        const merged = newerLive.length > 0 ? [...fetched, ...newerLive] : fetched;
        const maxIdx = merged[merged.length - 1]?.index;
        const total = Math.max(fetchedTotal, merged.length, maxIdx !== undefined ? maxIdx + 1 : 0);
        return {
          logsByJob: {
            ...s.logsByJob,
            [jobId]: merged,
          },
          logTotalsByJob: {
            ...s.logTotalsByJob,
            [jobId]: total,
          },
        };
      });
    } catch {
      // ignore transient or deleted-job log fetch errors
    }
  },

  async refreshProjects() {
    const api = get().api;
    const wsDir = get().settings?.workspace_dir;
    const platform = getPlatform();
    if (!api && !platform.scanWorkspaceProjects) return;
    set({ projectsLoading: true });
    try {
      if (platform.scanWorkspaceProjects && wsDir) {
        try {
          const nativeRes = await platform.scanWorkspaceProjects(wsDir, true);
          set({ projects: nativeRes.projects || [], projectsLoading: false });
          return;
        } catch {
          // Fall back to HTTP scanner
        }
      }
      if (!api) {
        set({ projectsLoading: false });
        return;
      }
      const res = await api.listProjects(true);
      set({ projects: res.projects || [], projectsLoading: false });
    } catch {
      set({ projectsLoading: false });
    }
  },

  handleDroppedPaths(paths) {
    const cleaned = paths.map((p) => p.trim()).filter(Boolean);
    if (cleaned.length === 0) return;
    if (cleaned.length > 1) {
      set({
        activeTab: "deck",
        pendingDrop: { kind: "batch", value: cleaned.join("\n"), ts: Date.now() },
      });
      toast.info(`已导入 ${cleaned.length} 个文件至批量队列`);
      return;
    }
    const one = cleaned[0];
    const low = one.toLowerCase();
    const kind = low.endsWith(".json") ? "json" : low.endsWith(".ass") ? "ass" : "single";
    set({
      activeTab: "deck",
      pendingDrop: { kind, value: one, ts: Date.now() },
    });
    toast.info(`已导入至「开始制作」`);
  },

  consumePendingDrop() {
    set({ pendingDrop: null });
  },

  clearPendingAdvNav() {
    set({ pendingAdvSearch: "", pendingCfgFileKey: "" });
  },

  hasRunningJobs() {
    return get().jobs.some((j) => j.status === "running" || j.status === "stopping" || j.status === "queued");
  },
}));
