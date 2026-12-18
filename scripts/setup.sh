#!/usr/bin/env bash
# =============================================================================
# setup.sh — SubFlow Parakeet (烤肉工作台) 全设备自适应一键安装脚本 (Linux / macOS / WSL)
# =============================================================================
set -euo pipefail

PROFILE=""
MIRROR=""
INSTALL_MFA=0
NO_DESKTOP_ENTRY=0
NON_INTERACTIVE=0

while [ "$#" -gt 0 ]; do
    case "$1" in
        --profile)
            PROFILE="${2:-}"
            shift 2
            ;;
        --profile=*)
            PROFILE="${1#*=}"
            shift
            ;;
        --mirror)
            MIRROR="${2:-}"
            shift 2
            ;;
        --mirror=*)
            MIRROR="${1#*=}"
            shift
            ;;
        --mfa)
            INSTALL_MFA=1
            shift
            ;;
        --no-desktop-entry)
            NO_DESKTOP_ENTRY=1
            shift
            ;;
        --non-interactive|-y)
            NON_INTERACTIVE=1
            shift
            ;;
        -h|--help)
            echo "Usage: ./scripts/setup.sh [--profile recommended|lite|full|headless] [--mirror default|cn] [--mfa] [--no-desktop-entry] [--non-interactive]"
            exit 0
            ;;
        *)
            echo "Error: unsupported setup argument: $1" >&2
            exit 2
            ;;
    esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
EXAMPLES_DIR="$PROJECT_ROOT/core/subtitle_translation/examples"
OS_UNAME="$(uname -s)"

if [ -z "$PROFILE" ]; then
    if [ "$NON_INTERACTIVE" = "0" ] && [ -t 0 ]; then
        echo ""
        echo "请选择安装档位（直接回车选择推荐档位）："
        echo "  [1] recommended  桌面工作台 + Parakeet ONNX (自动匹配 CUDA/MPS/CPU) [推荐]"
        echo "  [2] lite         轻量极速模式（桌面 + Parakeet CPU int8，不装 PyTorch）"
        echo "  [3] full         完整全能模式（桌面 + Parakeet + WhisperX/PyTorch + MFA）"
        echo "  [4] headless     纯 CLI / 无头服务器模式（不装 PySide6 桌面依赖）"
        read -r -p "输入 1/2/3/4 [默认 1]: " choice || choice=""
        case "$choice" in
            2) PROFILE="lite" ;;
            3) PROFILE="full" ;;
            4) PROFILE="headless" ;;
            *) PROFILE="recommended" ;;
        esac
    else
        PROFILE="recommended"
    fi
fi

case "$PROFILE" in
    recommended|lite|full|headless) ;;
    *) echo "Error: --profile must be recommended, lite, full, or headless (got: $PROFILE)" >&2; exit 2 ;;
esac

if [ -z "$MIRROR" ]; then
    if [ "$NON_INTERACTIVE" = "0" ] && [ -t 0 ]; then
        read -r -p "是否启用国内下载镜像 (清华 PyPI + hf-mirror)? [y/N]: " mchoice || mchoice=""
        case "$mchoice" in
            y|Y|yes|YES|cn|CN) MIRROR="cn" ;;
            *) MIRROR="default" ;;
        esac
    else
        MIRROR="default"
    fi
fi

if [ "$MIRROR" = "cn" ]; then
    export UV_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"
    export HF_ENDPOINT="https://hf-mirror.com"
    echo "  已启用国内镜像: PyPI=Tsinghua, HuggingFace=hf-mirror.com"
fi

copy_config_if_missing() {
    local example_name="$1"
    local target_name="$2"
    local example_path="$EXAMPLES_DIR/$example_name"
    local target_path="$PROJECT_ROOT/$target_name"
    if [ -f "$example_path" ] && [ ! -f "$target_path" ]; then
        cp "$example_path" "$target_path"
        echo "  created $target_name from $example_name"
    fi
}

CREATED_FRESH_ENV=0
update_env_from_example() {
    local example_path="$EXAMPLES_DIR/.env.example"
    local env_path="$PROJECT_ROOT/.env"
    [ -f "$example_path" ] || return 0
    if [ ! -f "$env_path" ]; then
        cp "$example_path" "$env_path"
        echo "  created .env from .env.example"
        CREATED_FRESH_ENV=1
        return 0
    fi

    local tmp
    tmp="$(mktemp)"
    awk -v env_path="$env_path" '
        BEGIN {
            while ((getline line < env_path) > 0) {
                key = line
                sub(/^[[:space:]]*/, "", key)
                if (key ~ /^[A-Za-z_][A-Za-z0-9_]*[[:space:]]*=/) {
                    sub(/[[:space:]]*=.*/, "", key)
                    existing[key] = 1
                }
            }
            close(env_path)
            pending_count = 0
        }
        /^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)[[:space:]]*=/ {
            key = $0
            sub(/^[[:space:]]*/, "", key)
            sub(/[[:space:]]*=.*/, "", key)
            if (!(key in existing)) {
                for (i = 1; i <= pending_count; i++) {
                    print pending[i]
                }
                pending_count = 0
                print $0
                existing[key] = 1
            } else {
                pending_count = 0
            }
            next
        }
        /^[[:space:]]*($|#)/ {
            pending[++pending_count] = $0
            next
        }
        {
            pending_count = 0
        }
    ' "$example_path" > "$tmp"

    if [ -s "$tmp" ]; then
        {
            echo ""
            echo "# Added by setup from .env.example"
            cat "$tmp"
        } >> "$env_path"
        echo "  updated .env with missing template variables"
    else
        echo "  .env: up to date"
    fi
    rm -f "$tmp"
}

install_system_pkg() {
    local pkg="$1"
    if [ "$OS_UNAME" = "Darwin" ]; then
        if command -v brew &>/dev/null; then
            brew install "$pkg" || true
        else
            echo "  [WARN] 未检测到 Homebrew，请手动安装 $pkg (https://brew.sh)"
        fi
    elif command -v apt-get &>/dev/null; then
        sudo apt-get update -qq && sudo apt-get install -y "$pkg"
    elif command -v dnf &>/dev/null; then
        sudo dnf install -y "$pkg"
    elif command -v pacman &>/dev/null; then
        sudo pacman -Sy --noconfirm "$pkg"
    else
        echo "  [WARN] 未识别系统包管理器，请手动安装 $pkg"
    fi
}

install_cli_shim() {
    local python_bin="$PROJECT_ROOT/.venv/bin/python"
    local shim_path="/usr/local/bin/subtitle-translation"
    local shim_temp
    shim_temp="$(mktemp)"
    printf '#!/usr/bin/env bash\nexec %q -m subtitle_translation --project-dir %q "$@"\n' \
        "$python_bin" "$PROJECT_ROOT" > "$shim_temp"
    chmod 0755 "$shim_temp"
    if [ "$(id -u)" -eq 0 ] || [ -w "/usr/local/bin" ]; then
        install -m 0755 "$shim_temp" "$shim_path"
    elif command -v sudo &>/dev/null && [ "$NON_INTERACTIVE" = "0" ]; then
        if ! sudo install -m 0755 "$shim_temp" "$shim_path"; then
            mkdir -p "$HOME/.local/bin"
            install -m 0755 "$shim_temp" "$HOME/.local/bin/subtitle-translation"
        fi
    else
        mkdir -p "$HOME/.local/bin"
        install -m 0755 "$shim_temp" "$HOME/.local/bin/subtitle-translation"
        echo "  installed user shim to $HOME/.local/bin/subtitle-translation"
    fi
    rm -f "$shim_temp"
}

echo "=========================================================="
echo " SubFlow Parakeet (烤肉工作台) — 全设备自适应安装 ($OS_UNAME | $PROFILE)"
echo "=========================================================="

echo ">>> 1/5 准备本地配置文件..."
update_env_from_example
copy_config_if_missing "providers.example.json" "providers.json"
copy_config_if_missing "tavily_domains.example.json" "tavily_domains.json"
copy_config_if_missing "glossary_prompt.example.md" "glossary_prompt.md"
copy_config_if_missing "translate_prompt.example.md" "translate_prompt.md"
copy_config_if_missing "proofread_prompt.example.md" "proofread_prompt.md"
copy_config_if_missing "split_prompt.example.md" "split_prompt.md"
copy_config_if_missing "template.ass.example" "template.ass"

[ -f "$PROJECT_ROOT/.env" ] && set -a && source <(tr -d '\r' < "$PROJECT_ROOT/.env") && set +a

echo ">>> 2/5 检查 uv 与媒体工具链..."
if ! command -v uv &>/dev/null; then
    echo "  安装 uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
else
    echo "  uv: $(uv --version)"
fi

if ! command -v ffmpeg &>/dev/null; then
    echo "  安装 ffmpeg..."
    install_system_pkg ffmpeg
else
    echo "  ffmpeg: $(ffmpeg -version 2>&1 | head -1)"
fi

if ! command -v yt-dlp &>/dev/null; then
    echo "  安装 yt-dlp..."
    if [ "$OS_UNAME" = "Darwin" ] && command -v brew &>/dev/null; then
        brew install yt-dlp || true
    elif [ -w "/usr/local/bin" ]; then
        curl -LsSf https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o /usr/local/bin/yt-dlp
        chmod a+rx /usr/local/bin/yt-dlp
    else
        mkdir -p "$HOME/.local/bin"
        curl -LsSf https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp -o "$HOME/.local/bin/yt-dlp"
        chmod a+rx "$HOME/.local/bin/yt-dlp"
    fi
else
    echo "  yt-dlp: $(yt-dlp --version 2>&1 | head -1)"
fi

echo ">>> 3/5 创建/同步项目 .venv 与 Python 依赖 ($PROFILE)..."
cd "$PROJECT_ROOT"
uv venv .venv --clear --python ">=3.11,<3.14"

SYNC_EXTRAS=(--inexact)
if [ "$PROFILE" != "headless" ]; then
    SYNC_EXTRAS+=(--extra desktop)
fi
if [ "$PROFILE" = "full" ]; then
    SYNC_EXTRAS+=(--extra asr)
fi
uv sync "${SYNC_EXTRAS[@]}"

PYTHON_BIN="$PROJECT_ROOT/.venv/bin/python"

echo ">>> 4/5 硬件探测与自适应加速安装..."
DETECTED_BACKEND="$("$PYTHON_BIN" -m subtitle_translation --project-dir "$PROJECT_ROOT" doctor --recommend-env --profile "$PROFILE" | "$PYTHON_BIN" -c 'import json,sys; d=json.load(sys.stdin); print(d["hardware"]["torch_backend"])')"
echo "  探测推荐后端: $DETECTED_BACKEND"

if [ "$CREATED_FRESH_ENV" = "1" ]; then
    "$PYTHON_BIN" - "$PROJECT_ROOT" "$PROFILE" <<'PYEOF'
import sys
from pathlib import Path
from subtitle_translation.hardware import detect_hardware_profile, recommended_env_defaults

root = Path(sys.argv[1])
profile = sys.argv[2]
env_path = root / ".env"
updates = recommended_env_defaults(detect_hardware_profile(), install_profile=profile)
lines = env_path.read_text(encoding="utf-8").splitlines()
seen = set()
out = []
for line in lines:
    stripped = line.strip()
    matched = None
    for k in updates:
        if stripped.startswith(f"{k}="):
            matched = k
            break
    if matched is not None:
        out.append(f"{matched}={updates[matched]}")
        seen.add(matched)
    else:
        out.append(line)
for k, v in updates.items():
    if k not in seen:
        out.append(f"{k}={v}")
env_path.write_text("\n".join(out) + "\n", encoding="utf-8")
PYEOF
    echo "  已按本机硬件自动初始化 .env 推荐参数"
fi

if [ "$PROFILE" = "full" ]; then
    TORCH_TARGET="${TORCH_BACKEND:-auto}"
    if [ "$TORCH_TARGET" = "auto" ]; then
        TORCH_TARGET="$DETECTED_BACKEND"
    fi
    echo "  安装适配 PyTorch 后端: $TORCH_TARGET"
    case "$TORCH_TARGET" in
        cuda128)
            uv pip install --python "$PYTHON_BIN" torch==2.8.0+cu128 torchaudio==2.8.0+cu128 --index-url https://download.pytorch.org/whl/cu128
            ;;
        cuda124)
            uv pip install --python "$PYTHON_BIN" torch==2.6.0+cu124 torchaudio==2.6.0+cu124 --index-url https://download.pytorch.org/whl/cu124
            ;;
        cuda121)
            uv pip install --python "$PYTHON_BIN" torch==2.5.1+cu121 torchaudio==2.5.1+cu121 --index-url https://download.pytorch.org/whl/cu121
            ;;
        mps)
            uv pip install --python "$PYTHON_BIN" "torch>=2.5,<2.9" "torchaudio>=2.5,<2.9"
            ;;
        *)
            uv pip install --python "$PYTHON_BIN" torch==2.8.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cpu
            ;;
    esac
fi

PARAKEET_DEV="$DETECTED_BACKEND"
if [ "$PROFILE" = "lite" ]; then
    PARAKEET_DEV="cpu"
fi
echo ">>> 5/5 安装 Parakeet ONNX 运行时与命令入口..."
"$PYTHON_BIN" -m subtitle_translation --project-dir "$PROJECT_ROOT" setup-asr parakeet --device "$PARAKEET_DEV" || \
    echo "  [WARN] Parakeet 自动安装未完成，可稍后重试: subtitle-translation setup-asr parakeet"

install_cli_shim

if [ "$INSTALL_MFA" = "1" ] || [ "$PROFILE" = "full" ]; then
    "$PYTHON_BIN" -m subtitle_translation --project-dir "$PROJECT_ROOT" setup-mfa || \
        echo "  [WARN] MFA 安装未完成，可稍后重试: subtitle-translation setup-mfa"
fi

if [ "$OS_UNAME" = "Linux" ] && [ "$PROFILE" != "headless" ] && [ "$NO_DESKTOP_ENTRY" = "0" ]; then
    APP_DIR="$HOME/.local/share/applications"
    mkdir -p "$APP_DIR"
    cat > "$APP_DIR/subflow-parakeet.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=SubFlow Parakeet Workbench
Comment=Native Qt Quick Subtitle Translation Workbench
Exec=$PYTHON_BIN $PROJECT_ROOT/scripts/desktop.pyw
Path=$PROJECT_ROOT
Terminal=false
Categories=AudioVideo;Video;
EOF
    echo "  已生成 Linux 桌面入口: $APP_DIR/subflow-parakeet.desktop"
fi

echo ""
"$PYTHON_BIN" -m subtitle_translation --project-dir "$PROJECT_ROOT" doctor || true
echo ""
echo "=========================================================="
echo " 安装完成！启动桌面端：subtitle-translation gui"
echo "=========================================================="
