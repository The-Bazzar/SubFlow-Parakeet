import { contextBridge, ipcRenderer, webFrame, webUtils } from "electron";

const subflowNative = {
  runtime: "electron" as const,
  getBackendConfig: () => ipcRenderer.invoke("subflow:get-backend-config"),
  pickDirectory: (title: string, defaultPath?: string) =>
    ipcRenderer.invoke("subflow:pick-directory", title, defaultPath),
  pickFiles: (opts: {
    title?: string;
    filters?: { name: string; extensions: string[] }[];
    multi?: boolean;
    defaultPath?: string;
  }) => ipcRenderer.invoke("subflow:pick-files", opts),
  openInExplorer: (targetPath: string) => ipcRenderer.invoke("subflow:open-in-explorer", targetPath),
  openExternal: (url: string) => ipcRenderer.invoke("subflow:open-external", url),
  resolveDroppedPath: (file: File): string | null => {
    try {
      const p = webUtils.getPathForFile(file);
      return p || null;
    } catch {
      return null;
    }
  },
  windowControl: (action: "minimize" | "maximize" | "close" | "force-quit" | "isMaximized") =>
    ipcRenderer.invoke("subflow:window-control", action),
  onWindowMaximizedChange: (cb: (maximized: boolean) => void) => {
    const listener = (_ev: Electron.IpcRendererEvent, maximized: boolean) => cb(Boolean(maximized));
    ipcRenderer.on("subflow:window-maximized", listener);
    return () => ipcRenderer.removeListener("subflow:window-maximized", listener);
  },
  onCloseRequested: (cb: () => void) => {
    const listener = () => cb();
    ipcRenderer.on("subflow:request-close", listener);
    return () => ipcRenderer.removeListener("subflow:request-close", listener);
  },
  setZoomFactor: async (factor: number) => {
    const clamped = Math.max(0.75, Math.min(1.5, Number(factor) || 1));
    webFrame.setZoomFactor(clamped);
  },
  setMinimizeToTray: (enabled: boolean) => ipcRenderer.invoke("subflow:set-minimize-to-tray", enabled),
  setTaskbarProgress: (state: "none" | "indeterminate" | "normal" | "error", value?: number) =>
    ipcRenderer.invoke("subflow:set-taskbar-progress", state, value),
};

contextBridge.exposeInMainWorld("subflowNative", subflowNative);
