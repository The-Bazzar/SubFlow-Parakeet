#!/usr/bin/env bash
set -euo pipefail

# Build and package the SubFlow Parakeet Tauri 2 desktop app for macOS / Linux.
# Usage:
#   ./scripts/build_v4_tauri.sh [--skip-tests] [--no-bundle] [--bundle-runtime]

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
APP_DIR="${REPO_ROOT}/apps/desktop-v4"
DIST_DIR="${REPO_ROOT}/dist"

SKIP_TESTS=0
NO_BUNDLE=0
BUNDLE_RUNTIME=0

for arg in "$@"; do
  case "$arg" in
    --skip-tests) SKIP_TESTS=1 ;;
    --no-bundle) NO_BUNDLE=1 ;;
    --bundle-runtime) BUNDLE_RUNTIME=1 ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

if ! command -v cargo >/dev/null 2>&1; then
  echo "Rust / Cargo not found. Install rustup first: https://rustup.rs" >&2
  exit 1
fi

if ! command -v pnpm >/dev/null 2>&1; then
  echo "pnpm not found. Install Node.js 22+ and pnpm 10+ first." >&2
  exit 1
fi

PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
if [ ! -x "$PYTHON_BIN" ]; then
  PYTHON_BIN="$(command -v python3 || command -v python)"
fi

if [ "$BUNDLE_RUNTIME" -eq 1 ]; then
  echo ">>> Staging self-contained Python/uv runtime into Tauri bundle resources..."
  "$PYTHON_BIN" "${REPO_ROOT}/scripts/stage_bundled_runtime.py" --output-dir "${APP_DIR}/src-tauri/resources"
fi

cd "$APP_DIR"
if [ ! -d "node_modules" ]; then
  echo ">>> Installing frontend dependencies with pnpm..."
  pnpm install --frozen-lockfile
fi

if [ "$SKIP_TESTS" -eq 0 ]; then
  echo ">>> Running TypeScript typecheck & Vitest unit tests..."
  pnpm run typecheck
  pnpm run test
fi

echo ">>> Building Tauri 2 release application..."
if [ "$NO_BUNDLE" -eq 1 ]; then
  pnpm run build:renderer
  pnpm exec tauri build --no-bundle
else
  case "$(uname -s)" in
    Darwin)
      pnpm exec tauri build --bundles dmg,app
      ;;
    Linux)
      NO_STRIP=true pnpm exec tauri build --bundles deb,appimage
      ;;
    *)
      pnpm run tauri:build
      ;;
  esac
fi

mkdir -p "$DIST_DIR"
echo "[OK] Tauri build complete. Inspect ${APP_DIR}/src-tauri/target/release/bundle/ for platform bundles."
