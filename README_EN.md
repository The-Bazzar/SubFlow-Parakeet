<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg" />
    <img alt="SubFlow Parakeet" src="assets/banner-light.svg" width="100%" />
  </picture>

  <br />
  <br />

  <p>
    <strong>Cross-Platform, Hardware-Adaptive Subtitle Automation Pipeline &amp; Native Qt Quick Workbench</strong><br />
    Structured <code>.json</code> as the single source of truth from media download and CFR transcoding to multi-engine ASR, dual semantic translation, windowed MFA forced alignment, interactive bilingual review, and HDR-safe hardsub burning.
  </p>

  <p>
    <a href="README.md">简体中文</a> &nbsp;|&nbsp; <strong>English</strong>
  </p>

  <p>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/tests.yml"><img alt="CI Tests" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/tests.yml?branch=main&style=flat-square&label=CI%20Tests" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/codeql.yml?branch=main&style=flat-square&label=CodeQL" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><img alt="Latest Release" src="https://img.shields.io/github/v/release/The-Bazzar/SubFlow-Parakeet?style=flat-square&color=1a73e8&label=Release" /></a>
    <a href="LICENSE"><img alt="License GPL-3.0" src="https://img.shields.io/badge/License-GPL--3.0-1f6feb?style=flat-square" /></a>
    <a href="pyproject.toml"><img alt="Python 3.10-3.13" src="https://img.shields.io/badge/Python-3.10--3.13-3776ab?style=flat-square" /></a>
    <a href="#hardware-and-os-matrix"><img alt="Platforms" src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-475569?style=flat-square" /></a>
  </p>

  <p>
    <a href="#interface-preview">Preview</a> &nbsp;&middot;&nbsp;
    <a href="#key-capabilities">Capabilities</a> &nbsp;&middot;&nbsp;
    <a href="#pipeline-architecture">Architecture</a> &nbsp;&middot;&nbsp;
    <a href="#hardware-and-os-matrix">Hardware Matrix</a> &nbsp;&middot;&nbsp;
    <a href="#quick-start">Quick Start</a> &nbsp;&middot;&nbsp;
    <a href="#maintenance-and-cli-reference">CLI &amp; Maintenance</a> &nbsp;&middot;&nbsp;
    <a href="#documentation-index">Docs</a>
  </p>
</div>

---

## Interface Preview

Built natively on **PySide6 (Qt Quick Direct3D 11)** with zero browser runtime overhead, adapting automatically to system light and dark themes.

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-deck-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-deck-light.png" />
    <img alt="SubFlow Parakeet Workbench" src="docs/images/workbench-deck-light.png" width="100%" />
  </picture>
  <p><sub>Production Deck: multi-stage real-time progress tracking, job queue orchestration, hardware telemetry, and adaptive Light / Dark themes</sub></p>
</div>

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <img alt="Bilingual Subtitle Review" src="docs/images/workbench-monitor.png" width="100%" />
      <br />
      <strong>In-Place Bilingual Review</strong><br />
      <sub>Filter by alignment confidence (exact / coarse / fallback), double-click timestamps to seek in <code>mpv</code>, edit cues inline, and re-export ASS</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img alt="ASS Style Studio" src="docs/images/workbench-ass-studio.png" width="100%" />
      <br />
      <strong>GPU Real-Time ASS Style Studio</strong><br />
      <sub>16:9 dark / bright / color backdrop preview with live typography, stroke, translucent box styling, and curated one-click presets</sub>
    </td>
  </tr>
</table>

---

## Key Capabilities

| Area | Overview |
| --- | --- |
| **Native Desktop Workbench** | PySide6 Qt Quick Direct3D 11 native UI with Windows 11 DWM title-bar sync, native taskbar progress, vector HiDPI zoom (`Ctrl + = / - / 0`), and system tray integration. |
| **GUI First-Run Installer** | Windows releases ship a ~70 KB native launcher (`SubFlowParakeet.exe`) at the archive root. When `.venv` is absent, it launches a Per-Monitor-V2 DPI-aware GUI Setup Wizard with automatic hardware detection, profile selection, mirror toggles, and live installation progress. |
| **Multi-Engine ASR** | Powered by **Parakeet TDT ONNX** by default (two-stage Silero VAD + 100ms RMS energy-valley splitting, automatic `v2` English / `v3` 25-language routing, automatic `int8` quantization on CPU-only machines), with **Qwen3-ASR** and **WhisperX** support. Original transcription `.json` files are never overwritten. |
| **Dual Semantic Translation** | **AI Harness mode** (`SEMANTIC_BACKEND=harness`, supporting `antigravity` / `codex` / `deepseek`) autonomously researches `glossary` terms, reviews transcripts, translates, splits cues, and validates video frames (`inspect-frame`) inside an isolated sandbox behind deterministic local gates; **Direct LLM API mode** (`SEMANTIC_BACKEND=api`, default) runs two-stage translation, external `split_prompt.md` splitting, Tavily `glossary` research, and optional Chroma terminology retrieval. |
| **Acoustic Alignment & Mastering** | Post-translation windowed **Montreal Forced Aligner (MFA)** alignment for English sources (`MFA_ENABLED=1`), or Parakeet native word-level timing; includes protected Chinese punctuation normalization (`ZH_PUNCTUATION_NORMALIZE=1`), 4:3 pillarbox cover cropping, HDR10/HLG 203-nit safe burning, and standalone `proofread` passes. |
| **Concurrency & Resilience** | Batch mode calculates worker concurrency via `max(1, (os.cpu_count() or 1) // 4)`, supports checkpoint resume, and handles two-stage `Ctrl+C` (graceful drain first, full process-tree termination second). |

---

## Pipeline Architecture

```mermaid
flowchart LR
    A[Video URL / Local Media] --> B[Download & CFR Prepare<br/>yt-dlp + FFmpeg]
    B --> C[Multi-Engine ASR<br/>Parakeet ONNX / Qwen3-ASR / WhisperX]
    C --> D[(Structured Raw .json<br/>Immutable Source)]
    D --> E{Semantic Backend}
    E -->|harness| F[AI Harness Sandbox<br/>glossary + translate + split + frames]
    E -->|api| G[Direct LLM API<br/>Tavily glossary + 2-stage translate]
    F --> H[Deterministic Local Gates]
    G --> H
    H --> I[Windowed MFA Alignment<br/>& Scene Cut Detection]
    I --> J[(Master .beautified.json)]
    J --> K[Bilingual Review & ASS Studio]
    K --> L[Bilingual ASS / HDR-Safe Burn]
```

---

## Hardware and OS Matrix

Installers and `subtitle-translation doctor` automatically inspect OS, CPU architecture, GPU model, maximum driver CUDA version, and hardware video encoders via [core/subtitle_translation/hardware.py](core/subtitle_translation/hardware.py):

| Device Profile | Detected Backend | Recommended Profile | Default Acceleration Stack |
| --- | --- | --- | --- |
| Windows / Linux (NVIDIA RTX 50 Blackwell) | `cuda128` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu128` + NVENC |
| Windows / Linux (NVIDIA RTX 20 / 30 / 40, CUDA 12.4–12.7) | `cuda124` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu124` + NVENC |
| Windows / Linux (NVIDIA CUDA 12.1–12.3) | `cuda121` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu121` + NVENC |
| macOS (Apple Silicon M1 / M2 / M3 / M4) | `mps` | `recommended` / `lite` | Parakeet ONNX CPU `int8` + PyTorch MPS + VideoToolbox |
| Windows / Linux (AMD / Intel iGPU or CPU-only) | `cpu` | `lite` (~600 MB) | Parakeet ONNX CPU `int8` (skips 4 GB CUDA PyTorch) |
| Linux Headless Server / WSL | `cuda*` / `cpu` | `headless` | CLI + Web backend (skips PySide6 desktop stack) |

---

## Quick Start

### Option 1: Windows GUI Installer (Recommended)

1. Download `SubFlow-Parakeet-v3.0.0-windows.zip` from [Releases](https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest) and extract it to an ASCII path (for example, `D:\Tools\SubFlow-Parakeet`).
2. Double-click **`SubFlowParakeet.exe`** at the extracted root.
3. On first launch, the native GUI Setup Wizard detects your hardware, lets you choose an install profile and mirror, and launches the desktop workbench immediately upon completion.
4. Open **Settings** to configure your LLM API key (`providers.json`) or switch to `SEMANTIC_BACKEND=harness` with an authenticated `agy` / `codex` / `dsh` CLI.

### Option 2: Windows Source Checkout (CLI)

```powershell
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet

# Interactive setup wizard (or double-click install.bat)
.\scripts\setup.ps1

# Non-interactive examples
.\scripts\setup.ps1 -Profile recommended -NonInteractive
.\scripts\setup.ps1 -Profile lite -NonInteractive
.\scripts\setup.ps1 -Profile full -InstallMfa -InstallMpv
```

### Option 3: Linux & macOS

```bash
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
chmod +x scripts/setup.sh scripts/update.sh

# Interactive setup (adapts to brew / apt / dnf / pacman and CUDA / MPS / CPU)
./scripts/setup.sh

# Launch the desktop workbench or inspect hardware diagnostics
subtitle-translation gui
subtitle-translation doctor
```

### Updating & Repairing

- **Windows**: Run [update.bat](update.bat) or `.\scripts\update.ps1`; launch `.\SubFlowParakeet.exe --setup` anytime to change profiles or install optional components.
- **Linux / macOS**: Run `./scripts/update.sh`.
- Updates fast-forward cleanly when the working tree is clean and append newly introduced `.env` keys without overwriting existing user secrets or preferences.

---

## Maintenance and CLI Reference

<details>
<summary><strong>Expand: Windows Native Launcher Flags (SubFlowParakeet.exe)</strong></summary>

```powershell
.\SubFlowParakeet.exe --setup                 # Open the GUI Setup / Repair Wizard
.\SubFlowParakeet.exe --info                  # Print version, Git SHA, hardware profile, and config paths
.\SubFlowParakeet.exe --doctor                # Output hardware, toolchain, and ASR/translation diagnostics JSON
.\SubFlowParakeet.exe --check                 # Run headless self-checks (PySide6 / QML / code health / docs)
.\SubFlowParakeet.exe --reset-ui              # Reset window geometry, zoom, and theme (keeps .env & workspace)
.\SubFlowParakeet.exe --export-diag           # Export a redacted diagnostics archive (zero secrets/cookies)
.\SubFlowParakeet.exe --workspace "D:\Videos" # Override workspace directory for the current session
```

</details>

<details>
<summary><strong>Expand: CLI Subcommands (subtitle-translation)</strong></summary>

```bash
subtitle-translation gui
subtitle-translation doctor
subtitle-translation pipeline "URL"
subtitle-translation batch "URL1" "URL2" --report "batch-result.json"
subtitle-translation translate "video.json" --video "video.mkv" --lang en --target-lang zh
subtitle-translation translate "video.json" --only-glossary
subtitle-translation translate "video.json" --video "video.mkv" --only-scenes
subtitle-translation proofread "video.beautified.json"
subtitle-translation merge-ass "video.zh.ass" "video.en.ass"
subtitle-translation setup-asr parakeet --device auto
subtitle-translation setup-mfa
```

</details>

<details>
<summary><strong>Expand: Zero-Leak Open-Source Release Export</strong></summary>

Local secrets (`.env`, `providers.json`, `cookies.txt`, `tavily_domains.json`, `asr_runtime.json`, custom prompts, logs, and media files) are isolated via `.gitignore` and automated leak checks. To export a sanitized public repository and release archives:

```powershell
.\scripts\export_oss_release.ps1 -InitGit
```

</details>

---

## Documentation Index

| Document | Description |
| --- | --- |
| [docs/cli-and-env.md](docs/cli-and-env.md) | Complete CLI subcommand and `.env` configuration reference |
| [docs/desktop-maintenance.md](docs/desktop-maintenance.md) | Desktop packaging layout, maintenance hooks, and crash diagnostics |
| [docs/logging.md](docs/logging.md) | Structured logging format, stage progress telemetry, and troubleshooting |
| [docs/mfa-installation-preferences.md](docs/mfa-installation-preferences.md) | MFA forced alignment installation guide and preferences |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup, testing workflow, and contribution guidelines |
| [SECURITY.md](SECURITY.md) | Secret isolation boundaries and vulnerability reporting policy |
| [CHANGELOG.md](CHANGELOG.md) | Release history and changelog |

---

## Star History

<div align="center">
  <a href="https://star-history.com/#The-Bazzar/SubFlow-Parakeet&Date">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=The-Bazzar/SubFlow-Parakeet&type=Date&theme=dark" />
      <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=The-Bazzar/SubFlow-Parakeet&type=Date" />
      <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=The-Bazzar/SubFlow-Parakeet&type=Date" width="100%" />
    </picture>
  </a>
</div>

---

## License & Acknowledgments

Distributed under the **GNU General Public License v3.0 (GPL-3.0)**. See [LICENSE](LICENSE) for details.

Acknowledgments:
- Upstream JSON-first subtitle pipeline architecture: [Subtitle-translation](LICENSE)
- [NVIDIA Parakeet TDT](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) & [onnx-asr](https://github.com/istupakov/onnx-asr)
- [WhisperX](https://github.com/m-bain/whisperX) & [Montreal Forced Aligner (MFA)](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner)
- [PySide6](https://doc.qt.io/qtforpython-6/), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org/), [mpv](https://mpv.io/), and [uv](https://github.com/astral-sh/uv)
