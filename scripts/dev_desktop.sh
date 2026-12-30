#!/usr/bin/env bash
# Launch the SubFlow Parakeet Desktop Workbench (Tauri 2 + Vite HMR) on Linux / macOS.
# Usage:
#   ./scripts/dev_desktop.sh          # Start Vite HMR + `pnpm run tauri:dev`
#   ./scripts/dev_desktop.sh --prod   # Build Tauri release bundle and run it
set -euo pipefail

PROD_MODE=0
for arg in "$@"; do
  case "$arg" in
    --prod) PROD_MODE=1 ;;
    -h|--help)
      echo "Usage: $0 [--prod]"
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_DIR="$REPO_ROOT/apps/desktop"
VITE_PID=""

cleanup() {
  if [[ -n "$VITE_PID" ]] && kill -0 "$VITE_PID" 2>/dev/null; then
    kill "$VITE_PID" 2>/dev/null || true
    wait "$VITE_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

if [[ -d "$HOME/.cargo/bin" ]] && [[ ":$PATH:" != *":$HOME/.cargo/bin:"* ]]; then
  export PATH="$HOME/.cargo/bin:$PATH"
fi

if ! command -v pnpm >/dev/null 2>&1; then
  echo "pnpm not found in PATH. Install Node.js 20+ and pnpm first." >&2
  exit 1
fi
if ! command -v cargo >/dev/null 2>&1; then
  echo "Rust / Cargo not found in PATH. Install Rustup (https://rustup.rs) first." >&2
  exit 1
fi

export SUBFLOW_PROJECT_DIR="$REPO_ROOT"
cd "$APP_DIR"

if [[ ! -d "$APP_DIR/node_modules" ]]; then
  echo ">>> Installing frontend dependencies with pnpm..."
  pnpm install --frozen-lockfile
fi

if [[ "$PROD_MODE" -eq 1 ]]; then
  echo ">>> Building Tauri 2 production bundle..."
  pnpm run tauri:build
  EXE="$APP_DIR/src-tauri/target/release/subflow-parakeet-desktop"
  if [[ ! -x "$EXE" ]]; then
    echo "Built Tauri executable not found at $EXE" >&2
    exit 1
  fi
  echo ">>> Launching SubFlow Parakeet (Tauri 2 Release)..."
  exec "$EXE" --project-dir "$REPO_ROOT"
fi

echo ">>> Starting Vite HMR server on http://127.0.0.1:5174 ..."
pnpm run dev:renderer >/tmp/subflow-v4-vite.log 2>&1 &
VITE_PID=$!

READY=0
for _ in $(seq 1 40); do
  if ! kill -0 "$VITE_PID" 2>/dev/null; then
    echo "Vite dev server exited unexpectedly. See /tmp/subflow-v4-vite.log" >&2
    exit 1
  fi
  if curl -fsS --max-time 1 http://127.0.0.1:5174 >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 0.25
done

if [[ "$READY" -ne 1 ]]; then
  echo "Vite dev server did not start within 10 seconds. See /tmp/subflow-v4-vite.log" >&2
  exit 1
fi

echo ">>> Launching Tauri 2 desktop workbench (Vite HMR)..."
pnpm run tauri:dev
