<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg" />
    <img alt="SubFlow Parakeet v6 — Liquid Glass Subtitle Pipeline & Desktop Workbench" src="assets/banner-light.svg" width="100%" />
  </picture>

  <br />
  <br />

  <p>
    <strong>Cross-platform video subtitle automation pipeline &amp; Liquid Glass desktop workbench crafted for long-form essayists and documentary subtitlers.</strong><br />
    Structured <code>.json</code> as the single source of truth from media ingest and word-safe multi-engine ASR to AI Harness / 2-stage translation, windowed MFA alignment, bilingual QC, 7-format NLE export, and 203-nit HDR burning.
  </p>

  <p>
    <a href="README.md">简体中文</a> &nbsp;|&nbsp; <strong>English</strong> &nbsp;|&nbsp; <a href="llms.txt">llms.txt</a> &nbsp;|&nbsp; <a href="CHANGELOG.md">Changelog</a>
  </p>

  <p>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/tests.yml"><img alt="CI Tests" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/tests.yml?branch=main&style=flat-square&label=CI%20Tests" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/codeql.yml?branch=main&style=flat-square&label=CodeQL" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><img alt="Latest Release" src="https://img.shields.io/github/v/release/The-Bazzar/SubFlow-Parakeet?style=flat-square&color=1557c7&label=Release" /></a>
    <a href="LICENSE"><img alt="License GPL-3.0" src="https://img.shields.io/badge/License-GPL--3.0-059669?style=flat-square" /></a>
    <a href="pyproject.toml"><img alt="Python 3.10-3.13" src="https://img.shields.io/badge/Python-3.10--3.13-3776ab?style=flat-square" /></a>
    <a href="#hardware-support"><img alt="Platforms" src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-475569?style=flat-square" /></a>
    <a href="https://space.bilibili.com/96621291"><img alt="Bilibili Channel" src="https://img.shields.io/badge/Bilibili-%E5%80%AA%E8%B0%85-00aeec?style=flat-square&logo=bilibili&logoColor=white" /></a>
  </p>

  <p>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><strong>Download v6.0</strong></a> &nbsp;&middot;&nbsp;
    <a href="#quick-start">Quick Start</a> &nbsp;&middot;&nbsp;
    <a href="#install-with-ai-agents">For AI Agents</a> &nbsp;&middot;&nbsp;
    <a href="#v6-liquid-glass-workbench">Workbench</a> &nbsp;&middot;&nbsp;
    <a href="#architecture">Architecture</a> &nbsp;&middot;&nbsp;
    <a href="#reference-and-faq">Reference &amp; FAQ</a>
  </p>
</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-deck-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-deck-light.png" />
    <img alt="SubFlow Parakeet v6 Liquid Glass Desktop Workbench" src="docs/images/workbench-deck-light.png" width="100%" />
  </picture>
  <sub><strong>v6 Liquid Glass Workbench</strong> (Tauri 2 + React 19 + FastAPI + SQLite) &mdash; centered 3-tab floating glass island, detached settings orb, Spotlight composer, inline 7-stage progress, and slide-over telemetry console with USD cost &amp; cache-savings estimates.</sub>
</p>

---

## Highlights

<table>
  <tr>
    <td width="50%" valign="top">
      <strong>v6 Liquid Glass Desktop Workbench</strong><br />
      <ul>
        <li>Replaces the traditional sidebar with a <strong>centered 3-tab Liquid Glass island</strong> and detached circular settings orb, featuring <code>Liquid Glass / Frosted / Solid</code> materials and Light / Dark themes.</li>
        <li>2-zone Deck combines a Spotlight single/batch composer with an inline 7-stage task feed and spring-animated slide-over Console &amp; Telemetry drawer (SQLite metrics, nominal USD cost, and cache savings).</li>
        <li>Hardened Tauri 2 Rust shell with Win32 <code>ShellExecuteW</code> / <code>SHOpenFolderAndSelectItems</code>, OS keychain (DPAPI / Keychain / Secret Service), native project scanner, and command palette (<code>Ctrl+K</code>).</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <strong>JSON-First Truth &amp; Word-Safe Multi-Engine ASR</strong><br />
      <ul>
        <li>Raw transcription <code>.json</code> stays strictly immutable; translation, cue splitting, MFA alignment, proofreading, and export evolve atomically through <code>.beautified.json</code>.</li>
        <li>Ships with <strong>Parakeet TDT ONNX</strong> (Silero VAD + NumPy vectorized RMS valley chunking, <code>v2</code> English / <code>v3</code> 25-language routing, automatic CPU <code>int8</code>), plus <strong>Qwen3-ASR</strong> and <strong>WhisperX</strong>.</li>
        <li>Multi-file drag-and-drop and mixed URL/local batch queueing scale dynamically across CPU cores and NVENC pools with checkpoint resume and two-stage graceful shutdown.</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>Dual Semantic Backends &amp; Shared QA Gates</strong><br />
      <ul>
        <li>Run <strong>AI Harness</strong> (<code>antigravity</code> / <code>codex</code> / <code>deepseek</code> with autonomous glossary lookup, source review, <code>inspect-frame</code> visual checks, and deterministic gates) or <strong>Direct LLM API</strong> (live model discovery + two-stage translation &amp; independent <code>split_prompt.md</code>).</li>
        <li>Shared deterministic QA (<code>subtitle_qa.py</code>) guards against overlong lines, repetition loops, untranslated leaks, numeric drift, and glossary violations.</li>
        <li>Built-in CJK Pangu spacing and optional OpenCC script conversion (<code>ZH_VARIANT=tw|twp|hk|cn</code>).</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <strong>Windowed MFA · 7-Format Export · 203-nit HDR</strong><br />
      <ul>
        <li>Post-translation corpus MFA word alignment with alass-style <strong>Tier-2 monotonic DP fallback</strong> for edited source review text, plus optional TPP lead-in and shot-cut snapping.</li>
        <li>Full-width bilingual QC table supports inline Chinese + cleaned English (<code>display_en</code>) editing with persistent <code>Ctrl+Z</code> undo across saves, one-click <strong>Aegisub / Subtitle Edit / external player</strong> handoff (<code>[Aegisub Project Garbage]</code>), and external <code>.ass</code> overwrite protection.</li>
        <li>Guided <strong>7-format export</strong>: <code>ASS</code>, bilingual/ZH <code>SRT</code>, <code>WebVTT</code>, <strong><code>FCPXML 1.9</code></strong> (DaVinci Resolve / Final Cut Pro), <strong><code>CSV</code></strong> CPS review sheets, <code>TXT</code>, and <code>Markdown</code>, plus 203-nit HDR-safe hardsub burning.</li>
      </ul>
    </td>
  </tr>
</table>

---

## Quick Start

### Install with AI Agents

Using **Claude Code, Cursor, Codex, Antigravity, or Windsurf**? Paste the prompt below to let your AI agent handle cloning, hardware detection, installation, and interactive configuration:

```text
Clone https://github.com/The-Bazzar/SubFlow-Parakeet, read llms.txt and skills/subflow-parakeet/SKILL.md first, detect my OS and GPU to install the matching profile, verify readiness with `subtitle-translation doctor`, and walk me through configuring `.env` and my translation provider.
```

The repository ships a standard [llms.txt](llms.txt) and Agent Skill at [skills/subflow-parakeet/SKILL.md](skills/subflow-parakeet/SKILL.md) covering installation decisions, CLI contracts, and troubleshooting playbooks.

### Prebuilt Releases (Recommended: Zero-Python Out-of-the-Box)

Download from [Releases](https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest) (all artifacts ship with `SHA256SUMS.txt` checksums):

- **Windows Installer (Recommended for First-Time Zero-Python Setup)**: `SubFlow-Parakeet-*-x64-setup.exe` (~28 MB, per-user install, bundles `resources/runtime/` core package + `uv.exe`). First launch runs a graphical atomic bootstrapper to provision an isolated Python 3.13 environment under `%LOCALAPPDATA%` (with inline proxy retry and zero terminal windows), then opens the **3-step onboarding wizard**.
- **Windows Standalone Desktop Shell**: `SubFlowParakeet.exe` (single portable desktop binary without bundled `resources/runtime/`; requires an already-initialized runtime under `%LOCALAPPDATA%\subtitle-translation-parakeet\runtime`, a sibling `runtime/` resource folder, or a local source checkout/`.venv`. For first-time zero-Python machines, use the NSIS installer above).
- **Cross-Platform Source Archive**: `SubFlow-Parakeet-v*-source.zip` (extract and run `install.bat` or `./scripts/setup.sh` to initialize from source).
- **macOS (Apple Silicon)**: `.dmg` disk image; **Linux (x64)**: `.AppImage` / `.deb`.

### Minimal `.env` Quick Start (3–5 Keys)

The full authoritative template lives at [core/subtitle_translation/examples/.env.example](core/subtitle_translation/examples/.env.example) (essential keys grouped at the top). A minimal working `.env` only needs:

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
.\scripts\dev_desktop.ps1

# Build portable EXE + self-contained Windows NSIS installer into dist/
.\scripts\build_desktop.ps1 -BundleRuntime
```

```bash
# Linux / macOS (full CLI & backend support; auto-adapts to brew / apt / dnf / pacman and CUDA / MPS / CPU)
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
chmod +x scripts/setup.sh scripts/update.sh scripts/dev_desktop.sh
./scripts/setup.sh --profile recommended

# Optional: launch Tauri 2 desktop workbench in dev mode on Linux / macOS (requires Node.js 20+, pnpm, Rust)
./scripts/dev_desktop.sh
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

## v6 Liquid Glass Workbench

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-monitor-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-monitor.png" />
        <img alt="v6 Full-Width Bilingual Subtitle QC & 7-Format Export" src="docs/images/workbench-monitor.png" width="100%" />
      </picture>
      <strong>Full-Width Bilingual QC &amp; 7-Format Export</strong><br />
      <sub>100%-width virtualized table (with <code>display_en</code> editing &amp; persistent undo across saves), CPS filters, one-click Aegisub / player launch, and FCPXML 1.9 / CSV / VTT / SRT / TXT / MD export</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-ass-studio-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-ass-studio.png" />
        <img alt="v6 Live ASS Style Studio" src="docs/images/workbench-ass-studio.png" width="100%" />
      </picture>
      <strong>Live ASS Style Studio</strong><br />
      <sub>7-section spring navigation + 16:9 dark / light / split monitor, 90% title-safe guide, full local font picker, Radix sliders, and 5 visual mastering presets</sub>
    </td>
  </tr>
</table>

---

## Architecture

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg" />
    <img alt="SubFlow Parakeet v6 End-to-End JSON-First Pipeline Architecture" src="assets/architecture-light.svg" width="100%" />
  </picture>
</p>

| Stage | Typical SRT Scripts | SubFlow Parakeet v6 |
| --- | --- | --- |
| **Source of Truth** | Plain-text SRT overwritten repeatedly; word timing lost | Structured `.json` single source of truth; raw ASR immutable |
| **Speech Recognition** | Long clips fed straight to ASR; hallucinations & clipped words | Parakeet ONNX + VAD / NumPy RMS valley chunking; auto CPU `int8` |
| **Translation & QA** | Single-pass translation with drifting terms & awkward breaks | Sandboxed AI Harness / 2-stage API + shared QA, Pangu/OpenCC & USD telemetry |
| **Timing Precision** | Coarse sentence spans; tough to edit dense hour-long timelines | Windowed MFA + Tier-2 DP fallback + auto `[Aegisub Project Garbage]` binding |
| **Review & Delivery** | Manual text edits, blind CLI burn, blown-out HDR captions | Liquid Glass QC workbench, Aegisub handoff, 7-format NLE export (FCPXML 1.9 / CSV) & 203-nit HDR burn |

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
# Tauri 2 desktop binary
.\dist\SubFlowParakeet.exe --info                  # Print version, shell runtime, and resolved paths
.\dist\SubFlowParakeet.exe --project-dir "D:\App"  # Override project / .venv root directory
.\dist\SubFlowParakeet.exe --workspace "D:\Videos" # Override video workspace directory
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

- **YouTube login / HTTP 403 / age-gate errors**: Enable browser cookie import (Firefox recommended on Windows) or configure `cookies.txt` and proxy in **Settings -> Download & Burn**, and switch `yt-dlp` to the `Nightly` channel in **Settings -> Environment & Updates**.
- **Export bilingual subtitles or NLE tracks without re-encoding video**: Enable **Subtitles Only** (or set `PIPELINE_SKIP_BURN=1` in `.env`) and use **Multi-Format Export** in the Review view to emit `.en-zh.ass`, `FCPXML 1.9` (DaVinci Resolve / Final Cut Pro), `CSV` CPS review sheets, `WebVTT`, or bilingual `SRT`.
- **Precision timing & styling adjustments**: Click **Aegisub** (auto-linked via `[Aegisub Project Garbage]`) or **Subtitle Edit** from the Review toolbar; returning to the workbench detects external `.ass` changes with overwrite protection and direct burning.
- **Traditional Chinese (`ZH_VARIANT`) or optional display-timing tuning**: Configure optional opt-in `.env` keys (`ZH_VARIANT=twp|tw|hk`, `SUBTITLE_LEAD_IN_SECONDS`, `SUBTITLE_TARGET_CPS`, `SUBTITLE_SCENE_SNAP_SECONDS`); all default off to preserve existing setups.
- **Resuming interrupted jobs**: Re-submit the same URL or drop the existing `.json` into the workbench; completed download, ASR, and translation checkpoints resume automatically.
- **Moving ASR model cache off the system drive**: Set the `HF_HOME` environment variable (e.g. `D:\HF_Cache`); media outputs always stay in the selected workspace folder.

</details>

### Documentation Index

| Document | Description |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Developer codebase map, end-to-end data flow, naming legend, and protocol notes |
| [llms.txt](llms.txt) | Machine-readable project index and setup tree for LLMs & AI agents |
| [skills/subflow-parakeet/SKILL.md](skills/subflow-parakeet/SKILL.md) | Agent Skill guide for setup, configuration, pipeline runs, and debugging |
| [apps/desktop/README.md](apps/desktop/README.md) | Desktop architecture, Tauri 2 packaging, and IPC extension guide |
| [docs/desktop-maintenance.md](docs/desktop-maintenance.md) | Desktop packaging layout, maintenance flags, and diagnostics |
| [docs/cli-and-env.md](docs/cli-and-env.md) | Complete CLI subcommand and `.env` configuration reference |
| [docs/logging.md](docs/logging.md) | Structured log format, stage telemetry, and troubleshooting |
| [docs/mfa-installation-preferences.md](docs/mfa-installation-preferences.md) | MFA forced alignment guide and preferences |
| [CONTRIBUTING.md](CONTRIBUTING.md) / [SECURITY.md](SECURITY.md) / [CHANGELOG.md](CHANGELOG.md) | Contributing workflow, security policy, and release history |

---

## Creator Channel, License & Acknowledgments

> *Per Aspera Ad Astra.* — Forged in real-world production across 360+ long-form translated documentaries and video essays on [Bilibili (**倪谅**)](https://space.bilibili.com/96621291).

Distributed under the **GNU General Public License v3.0 (GPL-3.0)**. See [LICENSE](LICENSE) for details.

Acknowledgments: [Subtitle-translation](https://github.com/The-Bazzar/Subtitle-translation), [NVIDIA Parakeet TDT](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2), [onnx-asr](https://github.com/istupakov/onnx-asr), [WhisperX](https://github.com/m-bain/whisperX), [Montreal Forced Aligner](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner), [Tauri 2](https://v2.tauri.app/), [React](https://react.dev/), [Framer Motion](https://motion.dev/), [CodeMirror 6](https://codemirror.net/), [FastAPI](https://fastapi.tiangolo.com/), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org/), [mpv](https://mpv.io/), [uv](https://github.com/astral-sh/uv).
