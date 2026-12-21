<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg" />
    <img alt="SubFlow Parakeet" src="assets/banner-light.svg" width="100%" />
  </picture>

  <br />
  <br />

  <p>
    <strong>Cross-platform, hardware-adaptive subtitle automation pipeline and native Qt Quick workbench.</strong><br />
    Structured <code>.json</code> as the single source of truth from media ingest and multi-engine ASR to dual semantic translation, MFA forced alignment, bilingual review, and HDR-safe hardsub burning.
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
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><strong>Download Windows Release</strong></a> &nbsp;&middot;&nbsp;
    <a href="#quick-start">Quick Start</a> &nbsp;&middot;&nbsp;
    <a href="#desktop-workbench">Workbench</a> &nbsp;&middot;&nbsp;
    <a href="#architecture-and-design">Architecture</a> &nbsp;&middot;&nbsp;
    <a href="#hardware-and-os-matrix">Hardware Matrix</a> &nbsp;&middot;&nbsp;
    <a href="#reference-and-faq">Reference &amp; FAQ</a>
  </p>
</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-deck-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-deck-light.png" />
    <img alt="SubFlow Parakeet Native Desktop Workbench" src="docs/images/workbench-deck-light.png" width="100%" />
  </picture>
  <sub>Built natively on PySide6 (Qt Quick Direct3D 11) &mdash; 7-stage live progress telemetry, job queue orchestration, engine diagnostics, and adaptive Light / Dark themes.</sub>
</p>

---

## Highlights

- **JSON-first single source of truth**: Raw transcription `.json` is immutable; translation, cue splitting, acoustic alignment, review, and ASS export evolve atomically via `.beautified.json`.
- **Word-safe multi-engine ASR**: Driven by **Parakeet TDT ONNX** (Silero VAD + 100ms RMS energy-valley chunking, automatic `v2` English / `v3` 25-language routing, CPU `int8` fallback), with **Qwen3-ASR** and **WhisperX** support.
- **Dual semantic backends behind deterministic gates**: Run an isolated **AI Harness sandbox** (`antigravity` / `codex` / `deepseek` with autonomous `glossary` research, review, translation, splitting, and `inspect-frame` verification) or **Direct LLM API** (two-stage translation + external `split_prompt.md` + Tavily `glossary`).
- **Word-level alignment & mastering quality**: Post-translation windowed **MFA** forced alignment, protected Chinese punctuation normalization, 4:3 pillarbox cover cropping, HDR10/HLG 203-nit safe burning, and standalone `proofread` passes.
- **Native desktop UI & GUI first-run setup**: Windows releases ship a ~70 KB native `SubFlowParakeet.exe` launcher with an embedded DPI-aware Setup Wizard; the workbench supports Windows 11 DWM title-bar sync, native taskbar progress, and vector HiDPI zoom (`Ctrl + = / - / 0`).
- **Hardware auto-detection & resilient batching**: Automatically detects CUDA 12.1–12.8 / Apple MPS / CPU / NVENC to select install profiles; `batch` caps concurrency via `max(1, (os.cpu_count() or 1) // 4)` with checkpoint resume and two-stage `Ctrl+C` process-tree cleanup.

---

## Quick Start

### Windows GUI Installer (Recommended)

1. Download `SubFlow-Parakeet-v3.0.0-windows.zip` from [Releases](https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest) and extract it to an ASCII path (e.g. `D:\Tools\SubFlow-Parakeet`).
2. Double-click **`SubFlowParakeet.exe`** at the extracted root, review your detected hardware profile in the GUI Setup Wizard, and click install—the desktop workbench launches automatically when finished.
3. Open **Settings** to enter your LLM API key (`providers.json`) or switch `SEMANTIC_BACKEND` to `harness` with an authenticated `agy` / `codex` / `dsh` CLI.

### Install from Source (Windows / Linux / macOS)

```powershell
# Windows (PowerShell 7, or double-click install.bat)
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
.\scripts\setup.ps1 -Profile recommended
```

```bash
# Linux / macOS (auto-adapts to brew / apt / dnf / pacman and CUDA / MPS / CPU)
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
chmod +x scripts/setup.sh scripts/update.sh
./scripts/setup.sh --profile recommended
```

> [!TIP]
> On CPU-only laptops, select the `lite` profile (~600 MB) to skip the 4 GB CUDA PyTorch download and run quantized Parakeet ONNX `int8`. Update anytime with [update.bat](update.bat) or `./scripts/update.sh`—newly added `.env` keys are appended without overwriting existing local configuration.

### Common Commands

```bash
subtitle-translation gui                                              # Launch the native desktop workbench
subtitle-translation doctor                                           # Inspect hardware, tools & config readiness
subtitle-translation pipeline "https://example.com/watch?v=demo"      # End-to-end single-video pipeline
subtitle-translation batch "URL1" "URL2" --report "batch-result.json" # Batch processing with structured report
```

---

## Desktop Workbench

Alongside the Production Deck, the workbench integrates an in-place bilingual editor and a GPU real-time ASS Style Studio—every screenshot adapts automatically to Light and Dark themes:

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-monitor-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-monitor.png" />
        <img alt="In-Place Bilingual Review" src="docs/images/workbench-monitor.png" width="100%" />
      </picture>
      <strong>In-Place Bilingual Review</strong><br />
      <sub>Filter by alignment confidence (exact / coarse / fallback), double-click timestamps to seek in <code>mpv</code>, edit cues inline, and re-export ASS</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-ass-studio-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-ass-studio.png" />
        <img alt="GPU Real-Time ASS Style Studio" src="docs/images/workbench-ass-studio.png" width="100%" />
      </picture>
      <strong>GPU Real-Time ASS Style Studio</strong><br />
      <sub>16:9 dark / bright / color backdrop preview with live typography, stroke, translucent box styling, and curated one-click presets</sub>
    </td>
  </tr>
</table>

---

## Architecture and Design

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg" />
    <img alt="SubFlow Parakeet End-to-End JSON-First Pipeline Architecture" src="assets/architecture-light.svg" width="100%" />
  </picture>
</p>

### How It Compares to Ad-Hoc Subtitle Scripts

| Stage | Typical Ad-Hoc Subtitle Scripts | SubFlow Parakeet |
| --- | --- | --- |
| **Source of Truth** | Plain-text SRT overwritten repeatedly; word timing lost | Structured `.json` single source of truth; raw ASR immutable |
| **Speech Recognition** | Long clips fed directly to Whisper; hallucinations & clipped words | Parakeet ONNX + VAD/RMS valley splitting; automatic CPU `int8` |
| **Translation & Splitting** | Single-pass translation with drifting terms & awkward line breaks | Sandboxed AI Harness w/ deterministic gates or 2-stage API split |
| **Timing Precision** | Coarse sentence spans drifting across breaths and scene cuts | Post-translation windowed MFA word alignment + scene-cut detection |
| **Review & Delivery** | Manual text editing, blind CLI burn, blown-out HDR captions | Native bilingual review, `mpv` seek, live ASS Studio, 203-nit HDR burn |

---

## Hardware and OS Matrix

Installers and `subtitle-translation doctor` inspect hardware via [hardware.py](core/subtitle_translation/hardware.py) and configure matched runtime defaults:

| Device Profile | Detected Backend | Recommended Profile | Default Acceleration Stack |
| --- | --- | --- | --- |
| Windows / Linux (NVIDIA RTX 50 Blackwell) | `cuda128` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu128` + NVENC |
| Windows / Linux (NVIDIA RTX 20 / 30 / 40, CUDA 12.4–12.7) | `cuda124` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu124` + NVENC |
| Windows / Linux (NVIDIA CUDA 12.1–12.3) | `cuda121` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu121` + NVENC |
| macOS (Apple Silicon M1 / M2 / M3 / M4) | `mps` | `recommended` / `lite` | Parakeet ONNX CPU `int8` + PyTorch MPS + VideoToolbox |
| Windows / Linux (AMD / Intel iGPU or CPU-only) | `cpu` | `lite` (~600 MB) | Parakeet ONNX CPU `int8` (skips 4 GB CUDA PyTorch) |
| Linux Headless Server / WSL | `cuda*` / `cpu` | `headless` | CLI + Web backend (skips PySide6 desktop stack) |

---

## Reference and FAQ

<details>
<summary><strong>Windows Native Launcher Flags (SubFlowParakeet.exe)</strong></summary>

```powershell
.\SubFlowParakeet.exe --setup                 # Open the GUI Setup / Repair Wizard
.\SubFlowParakeet.exe --info                  # Print version, Git SHA, hardware profile, and config paths
.\SubFlowParakeet.exe --doctor                # Output hardware, toolchain, and ASR/translation diagnostics JSON
.\SubFlowParakeet.exe --check                 # Run headless self-checks (PySide6 / QML / code health / docs)
.\SubFlowParakeet.exe --reset-ui              # Reset window geometry, zoom, and theme (keeps .env & workspace)
.\SubFlowParakeet.exe --export-diag           # Export logs & diagnostics ZIP for bug reports (keys redacted)
.\SubFlowParakeet.exe --workspace "D:\Videos" # Override workspace directory for the current session
```

</details>

<details>
<summary><strong>Full CLI Subcommands (subtitle-translation)</strong></summary>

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
<summary><strong>Frequently Asked Questions (FAQ)</strong></summary>

- **YouTube downloads fail with login required, HTTP 403, or age-gate errors—how do I fix that?**
  In Desktop **Settings -> Download & Burn**, enable browser cookie import (or place an exported `cookies.txt` in the project directory) and configure a proxy if needed. Switching `yt-dlp` to the `Nightly` channel in **Settings -> Environment & Updates** resolves most upstream extractor breakages.
- **I only want bilingual subtitle files for Premiere / DaVinci Resolve / CapCut without re-encoding video—how?**
  Enable **Subtitles Only** in the UI (or set `SKIP_BURN=1` in `.env`). The pipeline outputs `.en-zh.ass`, `.split.zh.srt` / `.split.en.srt`, and `.beautified.json` while skipping hardsub video encoding.
- **If translation is interrupted by a rate limit, network drop, or reboot, do I have to re-run ASR from scratch?**
  No. The raw ASR `.json` and completed translation checkpoints remain on disk. Re-running the same URL or local file skips download and transcription automatically and resumes from the unfinished stage—or drop the existing `.json` straight into the workbench.
- **Will ASR models fill up my system drive? Can I move the cache?**
  Parakeet, Qwen3-ASR, and WhisperX models are stored in the standard HuggingFace cache; set the `HF_HOME` environment variable (e.g. `D:\HF_Cache`) to store them on another drive. Video and subtitle outputs stay inside the workspace folder selected in the bottom-left sidebar.
- **Hardsub fonts look wrong, or subtitles look blown out on HDR videos—how do I adjust them?**
  Pick any locally installed font in **Settings -> Subtitle Styles** with live 16:9 preview. For HDR10 / HLG footage, hardsub encoding automatically caps subtitle peak luminance at 203 nits to prevent eye-straining white captions.
- **Double-clicking a cue does not start video playback, or the window layout looks off?**
  Timeline click-to-seek requires `mpv` (verify its path in **Settings -> Environment & Updates** or install it via `.\SubFlowParakeet.exe --setup`). To reset window geometry or zoom without touching your workspace or config, run `.\SubFlowParakeet.exe --reset-ui`.

</details>

---

## Project Layout & Documentation

```text
SubFlow-Parakeet/
├── assets/                   # App icon and adaptive light / dark banners & architecture diagrams
├── core/
│   ├── subtitle_translation/ # Core pipeline, hardware probe, ASR/MFA bridges, AI Harness & Qt Quick UI
│   ├── translate_srt.py      # Translation, splitting, alignment, and subtitle export engine
│   └── whisper_worker.py     # Isolated WhisperX worker process
├── docs/                     # CLI/env reference, desktop maintenance, logging & MFA guides
├── scripts/                  # Cross-platform install / update scripts and Windows native launcher source
└── tests/                    # Cross-platform automated unit test suite
```

| Document | Description |
| --- | --- |
| [docs/cli-and-env.md](docs/cli-and-env.md) | Complete CLI subcommand and `.env` configuration reference |
| [docs/desktop-maintenance.md](docs/desktop-maintenance.md) | Desktop packaging layout, maintenance hooks, and crash diagnostics |
| [docs/logging.md](docs/logging.md) | Structured logging format, stage progress telemetry, and troubleshooting |
| [docs/mfa-installation-preferences.md](docs/mfa-installation-preferences.md) | MFA forced alignment installation guide and preferences |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup, testing workflow, and contribution guidelines |
| [SECURITY.md](SECURITY.md) | Local configuration boundaries and vulnerability reporting policy |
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

## Contributing & License

Issues, bug reports, and pull requests are welcome—see [CONTRIBUTING.md](CONTRIBUTING.md) for local setup and test requirements.

Distributed under the **GNU General Public License v3.0 (GPL-3.0)**. See [LICENSE](LICENSE) for details.

Acknowledgments:
- Upstream JSON-first subtitle pipeline architecture: [Subtitle-translation](LICENSE)
- ASR & Forced Alignment: [NVIDIA Parakeet TDT](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2), [onnx-asr](https://github.com/istupakov/onnx-asr), [WhisperX](https://github.com/m-bain/whisperX), [Montreal Forced Aligner (MFA)](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner)
- Desktop & Media Stack: [PySide6](https://doc.qt.io/qtforpython-6/), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org/), [mpv](https://mpv.io/), [uv](https://github.com/astral-sh/uv)
