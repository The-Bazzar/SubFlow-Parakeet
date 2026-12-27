<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg" />
    <img alt="SubFlow Parakeet" src="assets/banner-light.svg" width="100%" />
  </picture>

  <br />
  <br />

  <p>
    <strong>Cross-platform video subtitle automation pipeline and modern desktop workbench (Tauri 2 + React 19 + FastAPI).</strong><br />
    Structured <code>.json</code> as the single source of truth from media ingest and multi-engine ASR to semantic translation, MFA alignment, bilingual text QC with Aegisub handoff, and HDR hardsub burning.
  </p>

  <p>
    <a href="README.md">简体中文</a> &nbsp;|&nbsp; <strong>English</strong> &nbsp;|&nbsp; <a href="llms.txt">llms.txt</a>
  </p>

  <p>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/tests.yml"><img alt="CI Tests" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/tests.yml?branch=main&style=flat-square&label=CI%20Tests" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/codeql.yml?branch=main&style=flat-square&label=CodeQL" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><img alt="Latest Release" src="https://img.shields.io/github/v/release/The-Bazzar/SubFlow-Parakeet?style=flat-square&color=1a73e8&label=Release" /></a>
    <a href="LICENSE"><img alt="License GPL-3.0" src="https://img.shields.io/badge/License-GPL--3.0-1f6feb?style=flat-square" /></a>
    <a href="pyproject.toml"><img alt="Python 3.10-3.13" src="https://img.shields.io/badge/Python-3.10--3.13-3776ab?style=flat-square" /></a>
    <a href="#hardware-support"><img alt="Platforms" src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-475569?style=flat-square" /></a>
  </p>

  <p>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><strong>Download Release</strong></a> &nbsp;&middot;&nbsp;
    <a href="#quick-start">Quick Start</a> &nbsp;&middot;&nbsp;
    <a href="#install-with-ai-agents">For AI Agents</a> &nbsp;&middot;&nbsp;
    <a href="#desktop-workbench">Workbench</a> &nbsp;&middot;&nbsp;
    <a href="#architecture">Architecture</a> &nbsp;&middot;&nbsp;
    <a href="#reference-and-faq">Reference &amp; FAQ</a>
  </p>
</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-deck-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-deck-light.png" />
    <img alt="SubFlow Parakeet Desktop Workbench" src="docs/images/workbench-deck-light.png" width="100%" />
  </picture>
  <sub>Tauri 2 (WebView2) + React 19 + FastAPI workbench &mdash; live stage telemetry, batch queueing, bilingual text QC with Aegisub handoff, and adaptive Light / Dark themes.</sub>
</p>

---

## Features

- **JSON-first source of truth**: Raw transcription `.json` stays immutable; translation, cue splitting, acoustic alignment, proofreading, and ASS export evolve atomically via `.beautified.json`.
- **Word-safe multi-engine ASR**: Powered by **Parakeet TDT ONNX** (Silero VAD + 100ms RMS energy-valley chunking, `v2` English / `v3` 25-language routing, automatic CPU `int8`), with **Qwen3-ASR** and **WhisperX** support.
- **Dual semantic backends**: Run **AI Harness** (`antigravity` / `codex` / `deepseek` with autonomous glossary research, review, translation, splitting, and `inspect-frame` verification) or **Direct LLM API** (live provider model discovery and two-stage translation + independent `split_prompt.md`).
- **Focused bilingual text QC & external pro-tool handoff**:
  - Virtualized bilingual cue table supports inline editing of both **target translation** and **cleaned display English (`display_en`)**, real-time QC badges (duration, CPS speed, overlap, missing target, cleaned English), and scoped Find & Replace (`Ctrl+H` with batch undo);
  - Exported `.ass` files automatically embed `[Aegisub Project Garbage]` referencing the companion video/audio for one-click **Aegisub / Subtitle Edit / external player (mpv, PotPlayer, VLC, or system default)** handoff with clickable timecode jump;
  - Automatic external `.ass` modification detection warns before overwriting Aegisub edits and allows burning the externally refined `.ass` directly.
- **Lightweight Tauri 2 desktop shell**: 12–14 MB WebView2 binary with dual-source typography (bundled OFL presets + local OS fonts), command palette (`Ctrl+K`), two-pane Settings with `Ctrl+F` global `.env` search, CodeMirror 6 split editing, and live ASS Style Studio.
- **Hardware auto-detection & batch scheduling**: Automatically detects CUDA 12.1–12.8 / Apple MPS / CPU / NVENC; `batch` scales concurrency to host cores with checkpoint resume and clean process-tree teardown.

---

## Quick Start

### Install with AI Agents

Using **Claude Code, Cursor, Codex, Antigravity, or Windsurf**? Paste the prompt below to let your AI agent handle cloning, hardware detection, installation, and interactive configuration:

```text
Clone https://github.com/The-Bazzar/SubFlow-Parakeet, read llms.txt and skills/subflow-parakeet/SKILL.md first, detect my OS and GPU to install the matching profile, verify readiness with `subtitle-translation doctor`, and walk me through configuring `.env` and my translation provider.
```

The repository ships a standard [llms.txt](llms.txt) and Agent Skill at [skills/subflow-parakeet/SKILL.md](skills/subflow-parakeet/SKILL.md) covering installation decisions, CLI contracts, and troubleshooting playbooks.

### Windows Release

Download from [Releases](https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest) *(pre-built desktop installers currently target **Windows**; Linux / macOS can run the CLI natively or launch the desktop workbench from source via `scripts/dev_v4.sh`)*:

1. **Initialize runtime**: Extract `SubFlow-Parakeet-v*-windows.zip` into a permanent folder (e.g. `D:\Tools\SubFlow-Parakeet` — **do not delete it after installation**, as the desktop app uses its `.venv`), make sure PowerShell 7 is installed (`winget install Microsoft.PowerShell`), and run `install.bat` once.
2. **Launch desktop workbench (pick one)**:
   - `SubFlow-Parakeet-*-x64-setup.exe` (~12 MB): standard per-user Windows installer with Desktop/Start Menu shortcuts, uninstall entry, and automatic WebView2 bootstrapper.
   - `SubFlowParakeet-v4.exe` (~14 MB): single-file portable executable.

On first launch, a **3-step onboarding wizard** guides you to choose a workspace directory, enter an LLM API key with one-click connectivity testing (or switch to **AI Harness**), and verify ASR readiness.

### Minimal `.env` Quick Start (3–5 Keys)

The full authoritative template lives at [core/subtitle_translation/examples/.env.example](core/subtitle_translation/examples/.env.example) (with essential keys grouped at the top). A minimal working `.env` only needs:

```dotenv
SEMANTIC_BACKEND=api
TRANSLATE_PROVIDER=deepseek
DEEPSEEK_API_KEY=sk-your-key
PIPELINE_SKIP_BURN=1
# Optional proxy for YouTube / HuggingFace downloads:
# YTDLP_PROXY_ENABLED=1
# YTDLP_PROXY=http://127.0.0.1:7890
```

### From Source (Cross-Platform CLI / Desktop Dev)

```powershell
# Windows (PowerShell 7)
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
.\scripts\setup.ps1 -Profile recommended

# Launch Tauri 2 dev workbench (requires Node.js 20+, pnpm, Rust & VS C++ Build Tools)
.\scripts\dev_v4.ps1

# Build portable EXE + Windows NSIS installer into dist/
.\scripts\build_v4_tauri.ps1
```

```bash
# Linux / macOS (full CLI & backend support; auto-adapts to brew / apt / dnf / pacman and CUDA / MPS / CPU)
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
chmod +x scripts/setup.sh scripts/update.sh scripts/dev_v4.sh
./scripts/setup.sh --profile recommended

# Optional: launch Tauri 2 desktop workbench in dev mode on Linux / macOS (requires Node.js 20+, pnpm, Rust)
./scripts/dev_v4.sh
```

> [!TIP]
> On CPU-only laptops, choose `-Profile lite` / `--profile lite` (~600 MB, Parakeet ONNX `int8`). Update anytime via [update.bat](update.bat) or `./scripts/update.sh`.

### Common CLI Commands

```bash
subtitle-translation doctor                                           # Inspect hardware, tools & config
subtitle-translation pipeline "https://example.com/watch?v=demo"      # Single-video pipeline
subtitle-translation batch "URL1" "URL2" --report "batch-result.json" # Concurrent batch queue
subtitle-translation proofread "video.beautified.json"                # Standalone proofread & re-export
```

---

## Desktop Workbench

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-monitor-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-monitor.png" />
        <img alt="Bilingual Text QC & Aegisub Handoff" src="docs/images/workbench-monitor.png" width="100%" />
      </picture>
      <strong>Bilingual Text QC &amp; Aegisub Handoff</strong><br />
      <sub>Full-height bilingual table (with <code>display_en</code> editing), CPS QC filters, one-click Aegisub / external player launch, and external ASS overwrite protection</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-ass-studio-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-ass-studio.png" />
        <img alt="Live ASS Style Studio" src="docs/images/workbench-ass-studio.png" width="100%" />
      </picture>
      <strong>Live ASS Style Studio</strong><br />
      <sub>16:9 dark / light / split monitor, 90% title-safe guide, Radix precision sliders, and 5 visual style presets</sub>
    </td>
  </tr>
</table>

---

## Architecture

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg" />
    <img alt="SubFlow Parakeet End-to-End JSON-First Pipeline Architecture" src="assets/architecture-light.svg" width="100%" />
  </picture>
</p>

| Stage | Typical SRT Scripts | SubFlow Parakeet v4 |
| --- | --- | --- |
| **Source of Truth** | Plain-text SRT overwritten repeatedly; word timing lost | Structured `.json` single source of truth; raw ASR immutable |
| **Speech Recognition** | Long clips fed straight to ASR; hallucinations & clipped words | Parakeet ONNX + VAD/RMS valley chunking; automatic CPU `int8` |
| **Translation & Split** | Single-pass translation with drifting terms & awkward breaks | Sandboxed AI Harness gates or live-model 2-stage API splitting |
| **Timing Precision** | Coarse sentence spans; tough to edit dense hour-long timelines | Post-translation MFA alignment + auto-embedded `[Aegisub Project Garbage]` video/audio binding |
| **Review & Delivery** | Manual text edits, blind CLI burn, blown-out HDR captions | Focused bilingual text QC, one-click Aegisub / external player handoff, live ASS Studio, 203-nit HDR burn |

---

## Hardware Support

Installers and `subtitle-translation doctor` inspect hardware via [hardware.py](core/subtitle_translation/hardware.py) and select matching backends:

| Device Profile | Detected Backend | Recommended Profile | Default Acceleration Stack |
| --- | --- | --- | --- |
| Windows / Linux (NVIDIA RTX 50 Blackwell) | `cuda128` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu128` + NVENC |
| Windows / Linux (NVIDIA RTX 20 / 30 / 40, CUDA 12.4–12.7) | `cuda124` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu124` + NVENC |
| Windows / Linux (NVIDIA CUDA 12.1–12.3) | `cuda121` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu121` + NVENC |
| macOS (Apple Silicon M1–M4) | `mps` | `recommended` / `lite` | Parakeet ONNX CPU `int8` + PyTorch MPS + VideoToolbox |
| Windows / Linux (iGPU or CPU-only) | `cpu` | `lite` (~600 MB) | Parakeet ONNX CPU `int8` |
| Linux Headless Server / WSL | `cuda*` / `cpu` | `headless` | CLI + FastAPI backend |

---

## Reference and FAQ

<details>
<summary><strong>Desktop Launch Flags &amp; Full CLI Subcommands</strong></summary>

```powershell
# v4 Tauri 2 desktop binary
.\dist\SubFlowParakeet-v4.exe --info                  # Print version, shell runtime, and resolved paths
.\dist\SubFlowParakeet-v4.exe --project-dir "D:\App"  # Override project / .venv root directory
.\dist\SubFlowParakeet-v4.exe --workspace "D:\Videos" # Override video workspace directory
```

```bash
# CLI subcommands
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
<summary><strong>Frequently Asked Questions (FAQ)</strong></summary>

- **YouTube login / HTTP 403 / age-gate errors**: Enable browser cookie import or configure `cookies.txt` and proxy in **Settings -> Download & Burn**, and switch `yt-dlp` to the `Nightly` channel in **Settings -> Environment & Updates**.
- **Export bilingual subtitles without re-encoding video**: Enable **Subtitles Only** (or set `PIPELINE_SKIP_BURN=1` in `.env`) to emit `.en-zh.ass`, `.split.zh.srt` / `.split.en.srt`, and `.beautified.json`.
- **Precision timing & styling adjustments**: Click **Open in Aegisub** (with auto-embedded `[Aegisub Project Garbage]` video/audio metadata) or **Subtitle Edit** from the Review toolbar; returning to the workbench automatically detects external `.ass` edits with overwrite protection and direct hardsub burning.
- **Resuming interrupted jobs**: Re-submit the same URL or drop the existing `.json` into the workbench; completed download, ASR, and translation checkpoints resume automatically.
- **Moving ASR model cache off the system drive**: Set the `HF_HOME` environment variable (e.g. `D:\HF_Cache`); media outputs always stay in the selected workspace folder.

</details>

### Documentation Index

| Document | Description |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Developer codebase map, end-to-end data flow, naming legend, and protocol notes |
| [llms.txt](llms.txt) | Machine-readable project index and setup tree for LLMs & AI agents |
| [skills/subflow-parakeet/SKILL.md](skills/subflow-parakeet/SKILL.md) | Agent Skill guide for setup, configuration, pipeline runs, and debugging |
| [apps/desktop-v4/README.md](apps/desktop-v4/README.md) | v4 desktop architecture, Tauri 2 packaging, and IPC extension guide |
| [docs/desktop-maintenance.md](docs/desktop-maintenance.md) | Desktop packaging layout, maintenance flags, and diagnostics |
| [docs/cli-and-env.md](docs/cli-and-env.md) | Complete CLI subcommand and `.env` configuration reference |
| [docs/logging.md](docs/logging.md) | Structured log format, stage telemetry, and troubleshooting |
| [docs/mfa-installation-preferences.md](docs/mfa-installation-preferences.md) | MFA forced alignment guide and preferences |
| [CONTRIBUTING.md](CONTRIBUTING.md) / [SECURITY.md](SECURITY.md) / [CHANGELOG.md](CHANGELOG.md) | Contributing workflow, security policy, and release history |

---

## License & Acknowledgments

Distributed under the **GNU General Public License v3.0 (GPL-3.0)**. See [LICENSE](LICENSE) for details.

Acknowledgments: [Subtitle-translation](https://github.com/The-Bazzar/Subtitle-translation), [NVIDIA Parakeet TDT](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2), [onnx-asr](https://github.com/istupakov/onnx-asr), [WhisperX](https://github.com/m-bain/whisperX), [Montreal Forced Aligner](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner), [Tauri 2](https://v2.tauri.app/), [React](https://react.dev/), [CodeMirror 6](https://codemirror.net/), [FastAPI](https://fastapi.tiangolo.com/), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org/), [mpv](https://mpv.io/), [uv](https://github.com/astral-sh/uv).
