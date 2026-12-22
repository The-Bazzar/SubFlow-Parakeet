import {
  app,
  BrowserWindow,
  dialog,
  ipcMain,
  Menu,
  nativeTheme,
  screen,
  shell,
  Tray,
  nativeImage,
} from "electron";
import { spawn, type ChildProcess } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";

interface BackendInfo {
  baseUrl: string;
  token: string;
  version: string;
  pid: number;
}

const REPO_ROOT = path.resolve(__dirname, "../../..");
let mainWindow: BrowserWindow | null = null;
let tray: Tray | null = null;
let pyProc: ChildProcess | null = null;
let backendInfo: BackendInfo | null = null;
let isQuitting = false;
let minimizeToTrayPref = false;

function resolvePythonExecutable(): string {
  if (process.env.SUBFLOW_PYTHON && fs.existsSync(process.env.SUBFLOW_PYTHON)) {
    return process.env.SUBFLOW_PYTHON;
  }
  const winVenv = path.join(REPO_ROOT, ".venv", "Scripts", "python.exe");
  if (fs.existsSync(winVenv)) return winVenv;
  const unixVenv = path.join(REPO_ROOT, ".venv", "bin", "python");
  if (fs.existsSync(unixVenv)) return unixVenv;
  return process.platform === "win32" ? "python.exe" : "python3";
}

function resolveProjectDir(): string {
  return process.env.SUBFLOW_PROJECT_DIR || REPO_ROOT;
}

async function startPythonDaemon(): Promise<BackendInfo> {
  // Allow connecting to an already-running external daemon in dev / QA tests
  if (process.env.SUBFLOW_API_URL && process.env.SUBFLOW_API_TOKEN) {
    return {
      baseUrl: process.env.SUBFLOW_API_URL.replace(/\/+$/, ""),
      token: process.env.SUBFLOW_API_TOKEN,
      version: "4.0.0-alpha.1",
      pid: 0,
    };
  }

  const pythonExe = resolvePythonExecutable();
  const projectDir = resolveProjectDir();
  const token = crypto.randomBytes(24).toString("base64url");
  const args = [
    "-m",
    "subtitle_translation.gui.server",
    "--host",
    "127.0.0.1",
    "--port",
    process.env.SUBFLOW_PORT || "0",
    "--token",
    token,
    "--project-dir",
    projectDir,
    "--parent-pid",
    String(process.pid),
  ];
  if (process.env.SUBFLOW_WORKSPACE) {
    args.push("--workspace", process.env.SUBFLOW_WORKSPACE);
  }

  const corePath = path.join(REPO_ROOT, "core");
  const env = {
    ...process.env,
    PYTHONPATH: process.env.PYTHONPATH ? `${corePath}${path.delimiter}${process.env.PYTHONPATH}` : corePath,
    PYTHONUTF8: "1",
    SUBTITLE_TRANSLATION_PROJECT_DIR: projectDir,
  };

  return await new Promise<BackendInfo>((resolve, reject) => {
    const child = spawn(pythonExe, args, {
      cwd: projectDir,
      env,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    });
    pyProc = child;

    let settled = false;
    let stderrBuf = "";
    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        reject(new Error(`Python daemon startup timed out.\n${stderrBuf}`));
      }
    }, 20_000);

    child.stderr?.on("data", (chunk: Buffer) => {
      stderrBuf += chunk.toString("utf-8");
      if (stderrBuf.length > 4000) stderrBuf = stderrBuf.slice(-4000);
    });

    const rl = readline.createInterface({ input: child.stdout! });
    rl.on("line", (line: string) => {
      if (settled) return;
      const trimmed = line.trim();
      if (!trimmed.startsWith("{")) return;
      try {
        const parsed = JSON.parse(trimmed);
        if (parsed.event === "ready" && parsed.url) {
          settled = true;
          clearTimeout(timer);
          resolve({
            baseUrl: String(parsed.url),
            token: String(parsed.token || token),
            version: String(parsed.version || "4.0.0"),
            pid: Number(parsed.pid || child.pid || 0),
          });
        }
      } catch {
        // ignore non-ready log lines
      }
    });

    child.on("exit", (code) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`Python daemon exited prematurely with code ${code}.\n${stderrBuf}`));
      }
      pyProc = null;
    });
  });
}

async function stopPythonDaemon(): Promise<void> {
  const info = backendInfo;
  const child = pyProc;
  pyProc = null;
  if (!child || child.killed) return;

  if (info?.baseUrl && info?.token) {
    try {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 1200);
      await fetch(`${info.baseUrl}/api/lifecycle/shutdown`, {
        method: "POST",
        headers: { "X-SubFlow-Token": info.token },
        signal: controller.signal,
      });
      clearTimeout(timeout);
    } catch {
      // Fall through to hard kill
    }
  }

  await new Promise<void>((resolve) => {
    const t = setTimeout(() => {
      if (child.pid && process.platform === "win32") {
        spawn("taskkill", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true });
      } else {
        try {
          child.kill("SIGKILL");
        } catch {
          // ignore
        }
      }
      resolve();
    }, 1500);
    child.once("exit", () => {
      clearTimeout(t);
      resolve();
    });
  });
}

function createTray(): void {
  if (tray) return;
  const iconPng = path.join(REPO_ROOT, "apps", "desktop-v4", "src-tauri", "icons", "icon.png");
  const icon = fs.existsSync(iconPng) ? nativeImage.createFromPath(iconPng) : nativeImage.createEmpty();
  tray = new Tray(icon);
  tray.setToolTip("烤肉工作台 · SubFlow Parakeet v4");
  const menu = Menu.buildFromTemplate([
    {
      label: "显示主窗口",
      click: () => {
        if (!mainWindow) return;
        mainWindow.show();
        mainWindow.focus();
      },
    },
    { type: "separator" },
    {
      label: "退出烤肉工作台",
      click: () => {
        isQuitting = true;
        app.quit();
      },
    },
  ]);
  tray.setContextMenu(menu);
  tray.on("double-click", () => {
    mainWindow?.show();
    mainWindow?.focus();
  });
}

function registerIpcHandlers(): void {
  ipcMain.handle("subflow:get-backend-config", () => {
    return backendInfo;
  });

  ipcMain.handle("subflow:pick-directory", async (_ev, title: string, defaultPath?: string) => {
    if (!mainWindow) return null;
    const res = await dialog.showOpenDialog(mainWindow, {
      title: title || "选择目录",
      defaultPath: defaultPath || undefined,
      properties: ["openDirectory", "createDirectory"],
    });
    return res.canceled || res.filePaths.length === 0 ? null : res.filePaths[0];
  });

  ipcMain.handle(
    "subflow:pick-files",
    async (
      _ev,
      opts: {
        title?: string;
        filters?: { name: string; extensions: string[] }[];
        multi?: boolean;
        defaultPath?: string;
      }
    ) => {
      if (!mainWindow) return [];
      const properties: ("openFile" | "multiSelections")[] = ["openFile"];
      if (opts?.multi) properties.push("multiSelections");
      const res = await dialog.showOpenDialog(mainWindow, {
        title: opts?.title || "选择文件",
        defaultPath: opts?.defaultPath || undefined,
        filters: opts?.filters,
        properties,
      });
      return res.canceled ? [] : res.filePaths;
    }
  );

  ipcMain.handle("subflow:open-in-explorer", async (_ev, targetPath: string) => {
    if (!targetPath) return;
    try {
      if (fs.existsSync(targetPath) && fs.statSync(targetPath).isFile()) {
        shell.showItemInFolder(targetPath);
      } else {
        await shell.openPath(targetPath);
      }
    } catch {
      // ignore invalid path
    }
  });

  ipcMain.handle("subflow:open-external", async (_ev, url: string) => {
    if (url && /^https?:\/\//i.test(url)) {
      await shell.openExternal(url);
    }
  });

  ipcMain.handle("subflow:window-control", (_ev, action: string) => {
    if (!mainWindow) return false;
    switch (action) {
      case "minimize":
        mainWindow.minimize();
        return true;
      case "maximize":
        if (mainWindow.isMaximized()) mainWindow.unmaximize();
        else mainWindow.maximize();
        return mainWindow.isMaximized();
      case "close":
        mainWindow.close();
        return true;
      case "force-quit":
        isQuitting = true;
        mainWindow.hide();
        app.quit();
        return true;
      case "isMaximized":
        return mainWindow.isMaximized();
      default:
        return false;
    }
  });

  ipcMain.handle("subflow:set-minimize-to-tray", (_ev, enabled: boolean) => {
    minimizeToTrayPref = Boolean(enabled);
  });

  ipcMain.handle("subflow:set-taskbar-progress", (_ev, state: string, value?: number) => {
    if (!mainWindow) return;
    if (state === "none") mainWindow.setProgressBar(-1);
    else if (state === "indeterminate") mainWindow.setProgressBar(2, { mode: "indeterminate" });
    else if (state === "error") mainWindow.setProgressBar(Math.max(0.05, Math.min(1, value ?? 1)), { mode: "error" });
    else mainWindow.setProgressBar(Math.max(0, Math.min(1, value ?? 0)), { mode: "normal" });
  });
}

interface SavedWindowPrefs {
  window_width?: number;
  window_height?: number;
  window_x?: number | null;
  window_y?: number | null;
  window_maximized?: boolean;
  minimize_to_tray?: boolean;
}

async function fetchSavedWindowPrefs(): Promise<SavedWindowPrefs> {
  if (!backendInfo?.baseUrl || !backendInfo?.token) return {};
  try {
    const res = await fetch(`${backendInfo.baseUrl}/api/settings`, {
      headers: { "X-SubFlow-Token": backendInfo.token },
    });
    if (!res.ok) return {};
    return (await res.json()) as SavedWindowPrefs;
  } catch {
    return {};
  }
}

async function persistWindowBounds(win: BrowserWindow): Promise<void> {
  if (!backendInfo?.baseUrl || !backendInfo?.token || win.isDestroyed()) return;
  const maximized = win.isMaximized();
  const bounds = maximized ? win.getNormalBounds() : win.getBounds();
  try {
    await fetch(`${backendInfo.baseUrl}/api/settings`, {
      method: "PUT",
      headers: {
        "Content-Type": "application/json",
        "X-SubFlow-Token": backendInfo.token,
      },
      body: JSON.stringify({
        patch: {
          window_width: Math.max(960, bounds.width),
          window_height: Math.max(620, bounds.height),
          window_x: bounds.x,
          window_y: bounds.y,
          window_maximized: maximized,
        },
      }),
    });
  } catch {
    // ignore shutdown race
  }
}

async function createMainWindow(): Promise<void> {
  const isDark = nativeTheme.shouldUseDarkColors;
  const iconPng = path.join(REPO_ROOT, "apps", "desktop-v4", "src-tauri", "icons", "icon.png");
  const saved = await fetchSavedWindowPrefs();
  if (typeof saved.minimize_to_tray === "boolean") {
    minimizeToTrayPref = saved.minimize_to_tray;
  }

  let width = Math.max(960, Number(saved.window_width) || 1380);
  let height = Math.max(620, Number(saved.window_height) || 880);
  let x: number | undefined;
  let y: number | undefined;

  if (typeof saved.window_x === "number" && typeof saved.window_y === "number") {
    const disp = screen.getDisplayMatching({ x: saved.window_x, y: saved.window_y, width, height });
    const wa = disp.workArea;
    width = Math.min(width, wa.width);
    height = Math.min(height, wa.height);
    if (
      saved.window_x >= wa.x - 100 &&
      saved.window_x < wa.x + wa.width - 120 &&
      saved.window_y >= wa.y - 40 &&
      saved.window_y < wa.y + wa.height - 100
    ) {
      x = saved.window_x;
      y = saved.window_y;
    }
  }

  mainWindow = new BrowserWindow({
    width,
    height,
    ...(x !== undefined && y !== undefined ? { x, y } : {}),
    minWidth: 960,
    minHeight: 620,
    frame: false,
    show: false,
    backgroundColor: isDark ? "#111318" : "#f7f8fa",
    icon: fs.existsSync(iconPng) ? iconPng : undefined,
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
    },
  });

  if (saved.window_maximized && process.env.SUBFLOW_HEADLESS_QA !== "1") {
    mainWindow.maximize();
  }

  let boundsTimer: ReturnType<typeof setTimeout> | null = null;
  const scheduleBoundsSave = () => {
    if (process.env.SUBFLOW_HEADLESS_QA === "1") return;
    if (boundsTimer) clearTimeout(boundsTimer);
    boundsTimer = setTimeout(() => {
      if (mainWindow) void persistWindowBounds(mainWindow);
    }, 450);
  };

  mainWindow.on("resize", scheduleBoundsSave);
  mainWindow.on("move", scheduleBoundsSave);

  mainWindow.on("maximize", () => {
    mainWindow?.webContents.send("subflow:window-maximized", true);
    scheduleBoundsSave();
  });
  mainWindow.on("unmaximize", () => {
    mainWindow?.webContents.send("subflow:window-maximized", false);
    scheduleBoundsSave();
  });

  mainWindow.on("close", (event) => {
    if (isQuitting) return;
    if (minimizeToTrayPref) {
      event.preventDefault();
      mainWindow?.hide();
      return;
    }
    if (mainWindow && !mainWindow.isDestroyed() && !mainWindow.webContents.isDestroyed()) {
      event.preventDefault();
      mainWindow.webContents.send("subflow:request-close");
    }
  });

  mainWindow.once("ready-to-show", () => {
    if (process.env.SUBFLOW_HEADLESS_QA === "1") {
      mainWindow?.showInactive();
    } else {
      mainWindow?.show();
    }
  });

  const devUrl = process.env.VITE_DEV_SERVER_URL;
  if (devUrl) {
    await mainWindow.loadURL(devUrl);
  } else {
    await mainWindow.loadFile(path.join(__dirname, "../dist/index.html"));
  }
}

const gotSingleLock = process.env.SUBFLOW_ALLOW_MULTI === "1" ? true : app.requestSingleInstanceLock();
if (!gotSingleLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  });

  app.whenReady().then(async () => {
    registerIpcHandlers();
    try {
      backendInfo = await startPythonDaemon();
    } catch (err) {
      dialog.showErrorBox("SubFlow Parakeet v4 启动失败", String(err));
      app.quit();
      return;
    }
    createTray();
    await createMainWindow();
  });

  app.on("before-quit", async (event) => {
    if (pyProc && !isQuitting) {
      event.preventDefault();
      isQuitting = true;
      await stopPythonDaemon();
      app.quit();
    }
  });

  app.on("window-all-closed", async () => {
    isQuitting = true;
    await stopPythonDaemon();
    app.quit();
  });
}
