# SubFlow Parakeet Desktop Workbench (`apps/desktop/`)

Modern Liquid Glass desktop architecture combining a lightweight **Tauri 2 (WebView2)** native shell with a **React 19 + Tailwind CSS v4 + Framer Motion + CodeMirror 6** workbench UI and a decoupled local **FastAPI + WebSocket + SQLite** Python daemon.

## Architecture Boundaries

```text
apps/desktop/
├── src/                      # 100% shell-agnostic React 19 Liquid Glass UI
│   ├── components/           # Floating 3-tab glass island, detached settings orb, Radix UI, CodeMirror 6
│   ├── pages/                # Deck (+ slide-over Console/Telemetry), Monitor (QC + 7-format Export), Modules, Settings
│   ├── stores/               # Zustand state (useWorkbenchStore, useMonitorStore)
│   └── lib/
│       ├── platform.ts       # Single OS capability abstraction (Tauri 2 / Web)
│       ├── api.ts            # Typed REST + WebSocket client (synced with api.generated.ts)
│       ├── subtitleQc.ts     # Pure subtitle QC engine (CPS, duration, overlap, missing target)
│       └── settingsIndex.ts  # Global cross-section Settings search index
├── src-tauri/                # Production Tauri 2 Rust native shell
│   ├── Cargo.toml            # Dependencies & size-optimized release profile
│   ├── tauri.conf.json       # Window, tray, CSP, WebView2 & NSIS installer config
│   ├── capabilities/         # Granular Tauri 2 permission declarations
│   └── src/
│       ├── backend.rs        # Python FastAPI daemon supervision (SUBFLOW_DAEMON_TOKEN env)
│       ├── bootstrap.rs      # Atomic zero-Python first-run uv bootstrapper & version sync
│       ├── shell_open.rs     # Win32 ShellExecuteW + SHOpenFolderAndSelectItems native bridges
│       ├── project_scanner.rs# Fast native workspace directory scanner
│       ├── keychain.rs       # OS credential store (Win32 DPAPI / macOS / Linux)
│       ├── external_tools.rs # Native discovery & launch for Aegisub / Subtitle Edit / players
│       ├── notifications.rs  # Native desktop task completion notifications
│       ├── updater.rs        # GitHub Releases semantic version update checker
│       ├── lib.rs            # IPC commands, tray, close guard, taskbar progress & zoom
│       └── main.rs           # Windows subsystem entry point
```

## Development & Packaging

### Prerequisites (Windows)
- **WebView2 Runtime** (pre-installed on Windows 11 / modern Windows 10)
- **Node.js 20+** and **pnpm**
- **Rust (`rustup`, `stable-x86_64-pc-windows-msvc`)** + **Visual Studio 2022 C++ Build Tools** (required only for compiling the Rust shell locally; end users running the built `.exe` do not need Rust or MSVC)
- **Python 3.10–3.13** with `desktop` extras (`uv sync --extra desktop`)

### Common Commands

```powershell
# Launch Tauri 2 dev workbench with Vite HMR (from repo root)
.\scripts\dev_desktop.ps1

# Build & package portable EXE + self-contained NSIS installer into dist/
.\scripts\build_desktop.ps1 -BundleRuntime

# Run frontend static checks & unit tests
cd apps/desktop
pnpm run typecheck
pnpm run test
```

## Maintenance & Extension Hooks

- **CLI flags supported by `SubFlowParakeet.exe`**:
  - `--info` / `--version`: print JSON runtime & resolved project/Python paths and exit
  - `--project-dir <DIR>`: override the configuration / `.venv` root directory
  - `--workspace <DIR>`: override the initial video workspace directory
- **Adding a new OS capability**:
  1. Add the method to `PlatformBridge` in `src/lib/platform.ts` (with Tauri 2 + Web fallback).
  2. Expose the corresponding `#[tauri::command]` in `src-tauri/src/lib.rs` and register it in `tauri::generate_handler![]`.
  3. Grant only the minimum required scope in `src-tauri/capabilities/default.json`.
- **Adding a new backend API**:
  - Add a FastAPI route under `core/subtitle_translation/gui/server/`, wire the typed client method in `src/lib/api.ts`, and add unit tests in `tests/test_v4_server.py`.
