---
name: subflow-parakeet
description: Install, configure, operate, and troubleshoot SubFlow Parakeet (video subtitle automation pipeline and v6 Liquid Glass Tauri 2 desktop workbench). Use when a user asks to set up SubFlow Parakeet, generate bilingual subtitles for YouTube/Bilibili/local videos, batch-process videos, export FCPXML/CSV/ASS/SRT/VTT, adjust ASS styles, or diagnose ASR/MFA/yt-dlp/FFmpeg issues.
---

# SubFlow Parakeet Agent Skill

Follow this workflow when operating **SubFlow Parakeet** on behalf of a user.

## 1. Environment Installation & Verification

1. **Check OS and GPU first**:
   - Windows: require PowerShell 7 (`pwsh`). If missing, install via `winget install Microsoft.PowerShell`.
   - Check GPU (`nvidia-smi` on Windows/Linux, `uname -m` on macOS) and ask the user whether they want the China mirror (`-Mirror cn` / `--mirror cn`) if downloads are slow.
2. **Select install profile**:
   - `recommended`: NVIDIA GPU or Apple Silicon desktop workstation (Parakeet ONNX + desktop workbench + MFA).
   - `lite`: CPU-only laptop (Parakeet ONNX `int8`, ~600 MB).
   - `full`: Needs WhisperX / PyTorch in addition to Parakeet.
   - `headless`: Linux server / WSL CLI-only deployment.
3. **Run the installer** from the repository root:
   - Windows: `.\scripts\setup.ps1 -Profile <profile>` (add `-Mirror cn` if needed)
   - Linux / macOS: `./scripts/setup.sh --profile <profile>` (add `--mirror cn` if needed)
4. **Verify readiness**:
   ```bash
   subtitle-translation doctor
   ```
   Confirm `hardware`, `ffmpeg`, `yt-dlp`, `asr`, and `mfa` (if enabled) are ready before running media jobs.

## 2. Configuration (`.env` & Translation Backend)

Configuration files live in the project root (created from `core/subtitle_translation/examples/` during setup). Never expose or commit `.env`, `providers.json`, or `cookies.txt`.

Choose one of two semantic backends in `.env`:

- **Direct LLM API (`SEMANTIC_BACKEND=api`)**:
  - Edit `providers.json` for endpoints/models and set the matching `*_API_KEY` in `.env`.
  - Set `TRANSLATE_PROVIDER` (and optionally `TRANSLATE_MODEL`, `GLOSSARY_PROVIDER`, `EMBEDDING_PROVIDER`).
- **AI Harness (`SEMANTIC_BACKEND=harness`)**:
  - Set `HARNESS_PROVIDER` to `antigravity`, `codex`, or `deepseek` when the matching CLI (`agy`, `codex`, `dsh`) is signed in locally.

Key workflow toggles in `.env`:

| Key | Purpose |
| --- | --- |
| `ASR_ENGINE` | `parakeet` (default), `qwen_asr`, or `whisperx` |
| `MFA_ENABLED` | `auto` (template default: windowed MFA when English & ready, else ASR fallback), `1` (strict), or `0` (ASR word timestamps) |
| `PIPELINE_SKIP_BURN` | `1` to output `.ass` / `.srt` / `.beautified.json` only without burning hardsubs |
| `PROOFREAD` | `1` to enable standalone post-split target proofread pass |
| `ZH_VARIANT` | Optional OpenCC Chinese regional script conversion (`cn`, `tw`, `twp`, `hk`; empty = disabled) |
| `SUBTITLE_SCENE_SNAP_SECONDS` | Optional display-only shot-cut snap tolerance (default `0`, disabled) |
| `BURN_OVC` / `BURN_BACKEND` | Hardsub encoder (`hevc_nvenc`, `h264_nvenc`, `libx264`, etc.) and backend (`ffmpeg` or `mpv`) |
| `HF_HOME` | Relocate HuggingFace ASR model cache to another drive |

See [docs/cli-and-env.md](../../docs/cli-and-env.md) for the full variable reference.

## 3. Running Subtitle Workflows

Always run media commands from the user's chosen **output/workspace directory** (new project folders are created in the current working directory; `--project-dir` sets only the config root).

- **Single video (URL or local file)**:
  ```bash
  subtitle-translation pipeline "<URL_OR_LOCAL_VIDEO>"
  ```
- **Multiple videos (concurrent batch with report)**:
  ```bash
  subtitle-translation batch "<URL1>" "<URL2>" --report "batch-result.json"
  ```
- **Re-translate or re-split from existing ASR JSON**:
  ```bash
  subtitle-translation translate "<video>.json" --video "<video>.mkv" --lang en --target-lang zh
  ```
- **Standalone target proofread + atomic ASS/SRT re-export**:
  ```bash
  subtitle-translation proofread "<video>.beautified.json"
  ```
- **Desktop Workbench (v6 · Tauri 2 Liquid Glass)**:
  - Zero-Python Windows installer: run `SubFlow-Parakeet-*-x64-setup.exe` (bundles `uv.exe` and auto-provisions Python 3.13 graphically on first run).
  - Source dev launch: `.\scripts\dev_desktop.ps1` (Windows) or `./scripts/dev_desktop.sh` (macOS/Linux).
  - Build self-contained Windows EXE + NSIS installer: `.\scripts\build_desktop.ps1 -BundleRuntime`.

## 4. Troubleshooting Checklist

- **YouTube HTTP 403 / login / age-gate**: Put `cookies.txt` in the execution directory, configure proxy in `.env`, and update `yt-dlp` (Nightly channel recommended via Desktop Settings -> Environment & Updates).
- **Interrupted translation / rate limit**: Re-run the same `pipeline` or `batch` command; completed download, ASR `.json`, and translation checkpoints resume automatically.
- **Inspect failures**: Read `subtitle-translation.log` inside the video project folder (or `batch-result.log` in the batch execution directory) and run `subtitle-translation doctor`.
- **Update safely**: Run `update.bat` (Windows) or `./scripts/update.sh` (Linux/macOS) to sync dependencies and append new `.env` keys.
