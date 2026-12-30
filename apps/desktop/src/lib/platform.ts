/**
 * Thin desktop OS capability bridge.
 * Auto-selects: Tauri 2 native bridge -> pure Web fallback.
 * All React UI components call `getPlatform()` so OS interactions stay decoupled from UI components.
 */

import { invoke } from "@tauri-apps/api/core";
import { listen } from "@tauri-apps/api/event";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { open as tauriOpenDialog } from "@tauri-apps/plugin-dialog";
import type { ExternalToolStatus, LaunchToolResult, ProjectSummary } from "./types";

export interface KeychainStatus {
  available: boolean;
  backendLabel: string;
  platform: string;
}

export interface AppUpdateAsset {
  name: string;
  size: number;
  downloadUrl: string;
}

export interface AppUpdateInfo {
  currentVersion: string;
  latestVersion: string;
  updateAvailable: boolean;
  releaseUrl: string;
  releaseNotes: string;
  publishedAt: string;
  assets: AppUpdateAsset[];
}

export interface NativeProjectScanResult {
  workspace_dir: string;
  projects: ProjectSummary[];
  batch_report_path?: string | null;
  batch_log_path?: string | null;
}

export interface BackendConfig {
  baseUrl: string;
  token: string;
  version: string;
  pid?: number;
}

export interface BootstrapProgress {
  phase:
    | "idle"
    | "copying_runtime"
    | "syncing_deps"
    | "initializing_config"
    | "starting_server"
    | "ready"
    | "failed"
    | string;
  percent: number;
  title: string;
  detail: string;
  logs: string[];
  error?: string | null;
  needsBootstrap: boolean;
}

export interface PickFilesOptions {
  title?: string;
  filters?: { name: string; extensions: string[] }[];
  multi?: boolean;
  defaultPath?: string;
}

export interface NativeFileDropEvent {
  type: "enter" | "leave" | "drop";
  paths?: string[];
}

export interface ExternalToolsConfigInput {
  aegisubPath?: string;
  subtitleEditPath?: string;
  externalPlayerPath?: string;
}

export interface LaunchExternalToolParams {
  tool: "aegisub" | "subtitle_edit" | "player";
  filePath: string;
  subtitlePath?: string;
  startSec?: number;
  configuredPath?: string;
}

export interface PlatformBridge {
  readonly runtime: "tauri" | "web";
  getBackendConfig(): Promise<BackendConfig>;
  getBootstrapStatus?(): Promise<BootstrapProgress>;
  onBootstrapProgress?(cb: (progress: BootstrapProgress) => void): () => void;
  retryBootstrap?(proxyUrl?: string): Promise<void>;
  pickDirectory(title: string, defaultPath?: string): Promise<string | null>;
  pickFiles(opts?: PickFilesOptions): Promise<string[]>;
  openInExplorer(targetPath: string): Promise<void>;
  openExternal(url: string): Promise<void>;
  detectExternalTools(config?: ExternalToolsConfigInput): Promise<ExternalToolStatus[]>;
  launchExternalTool(params: LaunchExternalToolParams): Promise<LaunchToolResult>;
  resolveDroppedPath(file: File): string | null;
  onNativeFileDrop?(cb: (evt: NativeFileDropEvent) => void): () => void;
  windowControl(action: "minimize" | "maximize" | "close" | "force-quit" | "isMaximized"): Promise<boolean | void>;
  onWindowMaximizedChange(cb: (maximized: boolean) => void): () => void;
  onWindowFocusChange?(cb: (focused: boolean) => void): () => void;
  onCloseRequested(cb: () => void): () => void;
  setZoomFactor(factor: number): Promise<void>;
  setMinimizeToTray(enabled: boolean): Promise<void>;
  setWindowTheme?(dark: boolean): Promise<void>;
  setTaskbarProgress(state: "none" | "indeterminate" | "normal" | "error", value?: number): Promise<void>;
  scanWorkspaceProjects?(workspaceDir: string, onlyStandard?: boolean): Promise<NativeProjectScanResult>;
  keychainStatus?(): Promise<KeychainStatus>;
  keychainGetSecret?(key: string): Promise<string | null>;
  keychainSetSecret?(key: string, value: string): Promise<void>;
  keychainDeleteSecret?(key: string): Promise<boolean>;
  sendNativeNotification?(title: string, body: string): Promise<boolean>;
  checkAppUpdate?(proxyUrl?: string): Promise<AppUpdateInfo>;
}

declare global {
  interface Window {
    __TAURI_INTERNALS__?: unknown;
  }
}

function isTauriRuntime(): boolean {
  return typeof window !== "undefined" && Boolean(window.__TAURI_INTERNALS__);
}

function createTauriBridge(): PlatformBridge {
  return {
    runtime: "tauri",

    async getBackendConfig(): Promise<BackendConfig> {
      return await invoke<BackendConfig>("get_backend_config");
    },

    async getBootstrapStatus(): Promise<BootstrapProgress> {
      return await invoke<BootstrapProgress>("get_bootstrap_status");
    },

    onBootstrapProgress(cb: (progress: BootstrapProgress) => void): () => void {
      let unlisten: (() => void) | null = null;
      let disposed = false;
      void listen<BootstrapProgress>("subflow://bootstrap", (event) => cb(event.payload))
        .then((fn) => {
          if (disposed) fn();
          else unlisten = fn;
        })
        .catch(() => {});
      return () => {
        disposed = true;
        unlisten?.();
      };
    },

    async retryBootstrap(proxyUrl?: string): Promise<void> {
      await invoke("retry_bootstrap", { proxyUrl: proxyUrl?.trim() || null });
    },

    async pickDirectory(title: string, defaultPath?: string): Promise<string | null> {
      const res = await tauriOpenDialog({
        title: title || "选择目录",
        defaultPath: defaultPath || undefined,
        directory: true,
        multiple: false,
      });
      return typeof res === "string" ? res : null;
    },

    async pickFiles(opts?: PickFilesOptions): Promise<string[]> {
      const res = await tauriOpenDialog({
        title: opts?.title || "选择文件",
        defaultPath: opts?.defaultPath || undefined,
        multiple: Boolean(opts?.multi),
        directory: false,
        filters: opts?.filters,
      });
      if (!res) return [];
      return Array.isArray(res) ? res : [res];
    },

    async openInExplorer(targetPath: string): Promise<void> {
      if (!targetPath) return;
      await invoke("open_in_explorer", { path: targetPath });
    },

    async openExternal(url: string): Promise<void> {
      if (!url) return;
      await invoke("open_external", { url });
    },

    async detectExternalTools(config?: ExternalToolsConfigInput): Promise<ExternalToolStatus[]> {
      return await invoke<ExternalToolStatus[]>("detect_external_tools", {
        config: {
          aegisubPath: config?.aegisubPath || null,
          subtitleEditPath: config?.subtitleEditPath || null,
          externalPlayerPath: config?.externalPlayerPath || null,
        },
      });
    },

    async launchExternalTool(params: LaunchExternalToolParams): Promise<LaunchToolResult> {
      return await invoke<LaunchToolResult>("launch_external_tool", {
        tool: params.tool,
        filePath: params.filePath,
        subtitlePath: params.subtitlePath || null,
        startSec: params.startSec ?? 0,
        configuredPath: params.configuredPath || null,
      });
    },

    resolveDroppedPath(file: File): string | null {
      return (file as File & { path?: string }).path || null;
    },

    onNativeFileDrop(cb: (evt: NativeFileDropEvent) => void): () => void {
      let unlisten: (() => void) | null = null;
      let disposed = false;
      void getCurrentWebview()
        .onDragDropEvent((event) => {
          const p = event.payload;
          if (p.type === "enter" || p.type === "over") {
            cb({ type: "enter", paths: "paths" in p ? p.paths : undefined });
          } else if (p.type === "drop") {
            cb({ type: "drop", paths: p.paths });
          } else {
            cb({ type: "leave" });
          }
        })
        .then((fn) => {
          if (disposed) fn();
          else unlisten = fn;
        })
        .catch(() => {});
      return () => {
        disposed = true;
        unlisten?.();
      };
    },

    async windowControl(action): Promise<boolean | void> {
      const win = getCurrentWindow();
      switch (action) {
        case "minimize":
          await win.minimize();
          return true;
        case "maximize":
          await win.toggleMaximize();
          return await win.isMaximized();
        case "close":
          await win.close();
          return true;
        case "force-quit":
          await invoke("force_quit");
          return true;
        case "isMaximized":
          return await win.isMaximized();
        default:
          return false;
      }
    },

    onWindowMaximizedChange(cb: (maximized: boolean) => void): () => void {
      const win = getCurrentWindow();
      let unlisten: (() => void) | null = null;
      let disposed = false;
      void win
        .onResized(() => {
          void win.isMaximized().then(cb).catch(() => {});
        })
        .then((fn) => {
          if (disposed) fn();
          else unlisten = fn;
        })
        .catch(() => {});
      return () => {
        disposed = true;
        unlisten?.();
      };
    },

    onWindowFocusChange(cb: (focused: boolean) => void): () => void {
      const win = getCurrentWindow();
      let unlisten: (() => void) | null = null;
      let disposed = false;
      void win
        .onFocusChanged(({ payload }) => cb(Boolean(payload)))
        .then((fn) => {
          if (disposed) fn();
          else unlisten = fn;
        })
        .catch(() => {});
      return () => {
        disposed = true;
        unlisten?.();
      };
    },

    onCloseRequested(cb: () => void): () => void {
      let unlisten: (() => void) | null = null;
      let disposed = false;
      void listen("subflow://request-close", () => cb())
        .then((fn) => {
          if (disposed) fn();
          else unlisten = fn;
        })
        .catch(() => {});
      return () => {
        disposed = true;
        unlisten?.();
      };
    },

    async setZoomFactor(factor: number): Promise<void> {
      await invoke("set_zoom_factor", { factor });
    },

    async setMinimizeToTray(enabled: boolean): Promise<void> {
      await invoke("set_minimize_to_tray", { enabled });
    },

    async setWindowTheme(dark: boolean): Promise<void> {
      try {
        await invoke("set_window_background", { dark });
      } catch {
        // Ignore on older host builds lacking set_window_background
      }
    },

    async setTaskbarProgress(state, value): Promise<void> {
      await invoke("set_taskbar_progress", { state, value: value ?? null });
    },

    async scanWorkspaceProjects(workspaceDir: string, onlyStandard = true): Promise<NativeProjectScanResult> {
      return await invoke<NativeProjectScanResult>("scan_workspace_projects", {
        workspaceDir,
        onlyStandard,
      });
    },

    async keychainStatus(): Promise<KeychainStatus> {
      return await invoke<KeychainStatus>("keychain_status");
    },

    async keychainGetSecret(key: string): Promise<string | null> {
      return await invoke<string | null>("keychain_get_secret", { key });
    },

    async keychainSetSecret(key: string, value: string): Promise<void> {
      await invoke("keychain_set_secret", { key, value });
    },

    async keychainDeleteSecret(key: string): Promise<boolean> {
      return await invoke<boolean>("keychain_delete_secret", { key });
    },

    async sendNativeNotification(title: string, body: string): Promise<boolean> {
      return await invoke<boolean>("send_native_notification", { title, body });
    },

    async checkAppUpdate(proxyUrl?: string): Promise<AppUpdateInfo> {
      return await invoke<AppUpdateInfo>("check_app_update", { proxyUrl: proxyUrl || null });
    },
  };
}

let cachedTauriBridge: PlatformBridge | null = null;

const webFallbackBridge: PlatformBridge = {
  runtime: "web",
  async getBackendConfig(): Promise<BackendConfig> {
    const params = new URLSearchParams(window.location.search);
    const baseUrl =
      params.get("api") ||
      (import.meta.env.VITE_API_URL as string | undefined) ||
      "http://127.0.0.1:8765";
    const token =
      params.get("token") ||
      (import.meta.env.VITE_API_TOKEN as string | undefined) ||
      "";
    return { baseUrl: baseUrl.replace(/\/+$/, ""), token, version: "6.0.0-web" };
  },
  async pickDirectory(): Promise<string | null> {
    return null;
  },
  async pickFiles(): Promise<string[]> {
    return [];
  },
  async openInExplorer(): Promise<void> {},
  async openExternal(url: string): Promise<void> {
    window.open(url, "_blank", "noopener,noreferrer");
  },
  async detectExternalTools(): Promise<ExternalToolStatus[]> {
    return [];
  },
  async launchExternalTool(): Promise<LaunchToolResult> {
    throw new Error("浏览器预览模式不支持直接启动本地外部程序，请使用桌面端运行");
  },
  resolveDroppedPath(file: File): string | null {
    return (file as File & { path?: string }).path || null;
  },
  async windowControl(): Promise<boolean> {
    return false;
  },
  onWindowMaximizedChange(): () => void {
    return () => {};
  },
  onWindowFocusChange(cb: (focused: boolean) => void): () => void {
    const onFocus = () => cb(true);
    const onBlur = () => cb(false);
    window.addEventListener("focus", onFocus);
    window.addEventListener("blur", onBlur);
    return () => {
      window.removeEventListener("focus", onFocus);
      window.removeEventListener("blur", onBlur);
    };
  },
  onCloseRequested(): () => void {
    return () => {};
  },
  async setZoomFactor(factor: number): Promise<void> {
    document.documentElement.style.zoom = String(Math.max(0.75, Math.min(1.5, factor)));
  },
  async setMinimizeToTray(): Promise<void> {},
  async setWindowTheme(): Promise<void> {},
  async setTaskbarProgress(): Promise<void> {},
  async keychainStatus(): Promise<KeychainStatus> {
    return { available: false, backendLabel: "Browser Mode (Unavailable)", platform: "web" };
  },
  async sendNativeNotification(): Promise<boolean> {
    return false;
  },
};

export function getPlatform(): PlatformBridge {
  if (isTauriRuntime()) {
    if (!cachedTauriBridge) cachedTauriBridge = createTauriBridge();
    return cachedTauriBridge;
  }
  return webFallbackBridge;
}
