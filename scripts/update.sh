#!/usr/bin/env bash
# =============================================================================
# update.sh — SubFlow Parakeet (烤肉工作台) 一键安全更新脚本 (Linux / macOS / WSL)
# =============================================================================
set -euo pipefail

MIRROR="default"
SKIP_PULL=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --mirror) MIRROR="${2:-default}"; shift 2 ;;
        --mirror=*) MIRROR="${1#*=}"; shift ;;
        --skip-pull) SKIP_PULL=1; shift ;;
        *) echo "Error: unsupported argument: $1" >&2; exit 2 ;;
    esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
PYTHON_BIN="$PROJECT_ROOT/.venv/bin/python"

if [ "$MIRROR" = "cn" ]; then
    export UV_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"
    export HF_ENDPOINT="https://hf-mirror.com"
fi

echo "=========================================================="
echo " SubFlow Parakeet (烤肉工作台) — 一键安全更新"
echo "=========================================================="

if [ "$SKIP_PULL" = "0" ] && [ -d "$PROJECT_ROOT/.git" ] && command -v git &>/dev/null; then
    cd "$PROJECT_ROOT"
    if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
        echo "  [WARN] 检测到本地未提交改动，已跳过 git pull（保留你的修改）"
    else
        git pull --ff-only || echo "  [WARN] git pull 未完成，继续同步本地依赖"
    fi
fi

if [ ! -x "$PYTHON_BIN" ]; then
    echo "Error: 未检测到 .venv，请先运行 ./scripts/setup.sh" >&2
    exit 1
fi

cd "$PROJECT_ROOT"
SYNC_ARGS=(sync --inexact)
if "$PYTHON_BIN" -c "import fastapi" >/dev/null 2>&1; then
    SYNC_ARGS+=(--extra desktop)
fi
"$PYTHON_BIN" -c "import whisperx" >/dev/null 2>&1 && SYNC_ARGS+=(--extra asr)
uv "${SYNC_ARGS[@]}"

"$PYTHON_BIN" -c "from pathlib import Path; from subtitle_translation.gui import config_api; config_api.sync_missing_env_keys(Path('$PROJECT_ROOT'))" >/dev/null 2>&1 || true

"$PYTHON_BIN" -m subtitle_translation --project-dir "$PROJECT_ROOT" doctor || true
echo "更新完成！"
