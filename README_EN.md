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
    Structured <code>.json</code> as the single source of truth from media ingest and CFR transcoding to multi-engine ASR, dual semantic translation, windowed MFA forced alignment, interactive bilingual review, and HDR-safe hardsub burning.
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
    <a href="#interface-preview">Preview</a> &nbsp;&middot;&nbsp;
    <a href="#key-capabilities">Capabilities</a> &nbsp;&middot;&nbsp;
    <a href="#comparison">Comparison</a> &nbsp;&middot;&nbsp;
    <a href="#pipeline-architecture">Architecture</a> &nbsp;&middot;&nbsp;
    <a href="#quick-start">Quick Start</a> &nbsp;&middot;&nbsp;
    <a href="#reference-and-faq">Reference &amp; FAQ</a>
  </p>
</div>

---

## Interface Preview

Built natively with **PySide6 (Qt Quick Direct3D 11)** with zero browser shell overhead. Every preview below adapts automatically to GitHub's light and dark color schemes.

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-deck-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-deck-light.png" />
    <img alt="SubFlow Parakeet Production Deck" src="docs/images/workbench-deck-light.png" width="100%" />
  </picture>
  <p><sub><strong>Production Deck</strong> &mdash; 7-stage real-time progress telemetry, queue orchestration, engine diagnostics, and adaptive Light / Dark themes</sub></p>
</div>

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-monitor-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-monitor.png" />
        <img alt="Bilingual Subtitle Review" src="docs/images/workbench-monitor.png" width="100%" />
      </picture>
      <br />
      <strong>In-Place Bilingual Review</strong><br />
      <sub>Filter by alignment confidence (exact / coarse / fallback), double-click timestamps to seek in <code>mpv</code>, edit cues inline, and re-export ASS</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-ass-studio-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-ass-studio.png" />
        <img alt="ASS Style Studio" src="docs/images/workbench-ass-studio.png" width="100%" />
      </picture>
      <br />
      <strong>GPU Real-Time ASS Style Studio</strong><br />
      <sub>16:9 dark / bright / color backdrop preview with live typography, stroke, translucent box styling, and curated one-click presets</sub>
    </td>
  </tr>
</table>

---

## Key Capabilities

<table>
  <tr>
    <td width="50%" valign="top">
      <strong>Native Desktop Workbench &amp; GUI Setup</strong>
      <ul>
        <li>Qt Quick Direct3D 11 native rendering with Windows 11 DWM title-bar sync, native taskbar progress, and system tray integration.</li>
        <li>Vector HiDPI zoom (<code>Ctrl + = / - / 0</code>) and one-click redacted diagnostics archive export.</li>
        <li>~70 KB native <code>SubFlowParakeet.exe</code> launcher embeds a DPI-aware GUI Setup Wizard for zero-CLI first-run setup on Windows.</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <strong>Multi-Engine ASR &amp; Word-Safe Chunking</strong>
      <ul>
        <li><strong>Parakeet TDT ONNX</strong> default engine with two-stage Silero VAD + 100ms RMS energy-valley splitting.</li>
        <li>Automatic <code>v2</code> (English) and <code>v3</code> (25 European languages) routing; automatic <code>int8</code> quantization on CPU-only machines.</li>
        <li><strong>Qwen3-ASR</strong> (CJK multilingual) and <strong>WhisperX</strong> support; original raw <code>.json</code> transcripts are never overwritten.</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>Dual Semantic Backends &amp; Local Gates</strong>
      <ul>
        <li><strong>AI Harness mode</strong> (<code>SEMANTIC_BACKEND=harness</code>): integrates <code>antigravity</code> / <code>codex</code> / <code>deepseek</code> inside an isolated sandbox for <code>glossary</code> research, review, translation, cue splitting, and <code>inspect-frame</code> checks.</li>
        <li><strong>Direct LLM API mode</strong> (<code>SEMANTIC_BACKEND=api</code>, default): two-stage translation with external <code>split_prompt.md</code>, Tavily <code>glossary</code> lookup, and optional Chroma retrieval.</li>
        <li>All outputs pass deterministic local structural gates before writing back to master JSON.</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <strong>Windowed MFA Alignment &amp; Mastering</strong>
      <ul>
        <li>Post-translation windowed <strong>Montreal Forced Aligner (MFA)</strong> acoustic alignment for English sources (<code>MFA_ENABLED=1</code>), or Parakeet native word timing.</li>
        <li>Protected Chinese punctuation normalization (<code>ZH_PUNCTUATION_NORMALIZE=1</code>) preserving URLs, version strings, decimals, and acronyms.</li>
        <li>4:3 pillarbox cover cropping, HDR10/HLG 203-nit safe burning, and standalone <code>proofread</code> passes.</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>Hardware Auto-Detection &amp; Profiles</strong>
      <ul>
        <li><a href="core/subtitle_translation/hardware.py">hardware.py</a> detects OS, CPU architecture, GPU vendor, driver CUDA ceiling, and hardware video encoders.</li>
        <li>Selects <code>recommended</code> / <code>lite</code> / <code>full</code> / <code>headless</code> profiles automatically—CPU laptops skip 4 GB CUDA PyTorch.</li>
        <li>Cross-platform installers support mirror acceleration and non-destructive incremental <code>.env</code> updates.</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <strong>Scheduling, Resume &amp; Maintainability</strong>
      <ul>
        <li><code>batch</code> mode caps concurrency via <code>max(1, (os.cpu_count() or 1) // 4)</code> and emits structured execution reports.</li>
        <li>Checkpoint resume across all stages with two-stage <code>Ctrl+C</code> (graceful drain first, full process-tree kill second).</li>
        <li>First-class maintenance hooks: <code>--info</code>, <code>--doctor</code>, <code>--check</code>, <code>--reset-ui</code>, and <code>--export-diag</code>.</li>
      </ul>
    </td>
  </tr>
</table>

---

## Comparison

| Stage | Typical Ad-Hoc Subtitle Scripts | SubFlow Parakeet |
| --- | --- | --- |
| **Source of Truth** | Plain-text SRT overwritten repeatedly; word timing lost | Structured `.json` single source of truth; raw ASR immutable |
| **Speech Recognition** | Long clips fed directly to Whisper; hallucinations & clipped words | Parakeet ONNX + VAD/RMS valley splitting; automatic CPU `int8` |
| **Translation & Splitting** | Single-pass translation with drifting terms & awkward line breaks | Sandboxed AI Harness w/ deterministic gates or 2-stage API split |
| **Timing Precision** | Coarse sentence spans drifting across breaths and scene cuts | Post-translation windowed MFA word alignment + scene-cut detection |
| **Review & Delivery** | Manual text editing, blind CLI burn, blown-out HDR captions | Native bilingual review, `mpv` seek, live ASS Studio, 203-nit HDR burn |

---

## Pipeline Architecture

```mermaid
flowchart TB
    subgraph S1["1. Media Ingest & Multi-Engine ASR"]
        direction LR
        A["Video URL / Local File"] --> B["Download & CFR Prepare<br/>yt-dlp + FFmpeg"]
        B --> C["Multi-Engine ASR<br/>Parakeet ONNX · Qwen3-ASR · WhisperX"]
        C --> D[("Immutable Raw .json")]
    end

    subgraph S2["2. Dual Semantic Translation & Gates"]
        direction LR
        E{"Semantic Backend"}
        E -->|"harness"| F["AI Harness Sandbox<br/>glossary · review · translate · split · frames"]
        E -->|"api (default)"| G["Direct LLM API<br/>Tavily glossary · 2-stage translate & split"]
        F --> H["Deterministic Local Gates"]
        G --> H
    end

    subgraph S3["3. Acoustic Alignment, Review & Mastering"]
        direction LR
        I["Windowed MFA Alignment<br/>& Scene Cut Detection"] --> J[("Master .beautified.json")]
        J --> K["In-Place Bilingual Review<br/>& 16:9 ASS Style Studio"]
        K --> L["Bilingual ASS Export<br/>/ HDR 203-nit Safe Burn"]
    end

    D --> E
    H --> I
```

---

## Hardware and OS Matrix

Installers and `subtitle-translation doctor` inspect hardware automatically and generate tailored runtime defaults:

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

> [!TIP]
> On Windows, the fastest path is the pre-packaged release archive—double-clicking `SubFlowParakeet.exe` opens a native GUI Setup Wizard with zero command-line steps required.

### 1. Windows GUI Installer (Recommended)

1. Download `SubFlow-Parakeet-v3.0.0-windows.zip` from [Releases](https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest) and extract it to an ASCII path (for example, `D:\Tools\SubFlow-Parakeet`).
2. Double-click **`SubFlowParakeet.exe`** at the extracted root, review your detected hardware profile and options in the Setup Wizard, and click install.
3. Launch the workbench and open **Settings** to configure your LLM API key (`providers.json`) or switch to `SEMANTIC_BACKEND=harness` with an authenticated `agy` / `codex` / `dsh` CLI.

### 2. Windows Source Checkout (CLI)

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

### 3. Linux & macOS

```bash
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
chmod +x scripts/setup.sh scripts/update.sh

# Auto-adapts to brew / apt / dnf / pacman and CUDA / MPS / CPU
./scripts/setup.sh --profile recommended

# Launch the desktop workbench or run hardware diagnostics
subtitle-translation gui
subtitle-translation doctor
```

### Updating & Repairing

- **Windows**: Run [update.bat](update.bat) or `.\scripts\update.ps1`; launch `.\SubFlowParakeet.exe --setup` anytime to switch profiles or add optional tools.
- **Linux / macOS**: Run `./scripts/update.sh`.
- Updates fast-forward cleanly on clean working trees and append newly added `.env` keys without ever overwriting existing local secrets or preferences.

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
.\SubFlowParakeet.exe --export-diag           # Export a redacted diagnostics archive (zero secrets/cookies)
.\SubFlowParakeet.exe --workspace "D:\Videos" # Override workspace directory for the current session
```

</details>

<details>
<summary><strong>CLI Subcommands (subtitle-translation)</strong></summary>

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

- **Can this run without a discrete NVIDIA GPU?**
  Yes. Hardware detection automatically selects the `cpu` or `mps` backend and recommends the `lite` profile (~600 MB) using quantized Parakeet ONNX `int8`, skipping the 4 GB CUDA PyTorch download.
- **When should I choose AI Harness vs. Direct LLM API?**
  Direct API mode (`SEMANTIC_BACKEND=api`, default) works out of the box with any OpenAI-compatible, DeepSeek, or Gemini API key in `providers.json`. AI Harness mode (`SEMANTIC_BACKEND=harness`) delegates glossary research, review, translation, splitting, and frame verification to a local authenticated `agy` / `codex` / `dsh` agent behind deterministic local gates.
- **Is Montreal Forced Aligner (MFA) required?**
  No. Enabling `MFA_ENABLED=1` adds post-translation word-level acoustic alignment for English sources; disabling it (`MFA_ENABLED=0`) falls back cleanly to Parakeet's native word timestamps.
- **Which source languages are supported?**
  Parakeet TDT routes English to `v2` and 25 European languages to `v3`; CJK and additional languages are supported via `Qwen3-ASR` or `WhisperX`.
- **How do I export a sanitized open-source release archive?**
  Run `.\scripts\export_oss_release.ps1 -InitGit` to execute zero-leak auditing and build the clean public repo, `source.zip`, `windows.zip`, and `SHA256SUMS.txt`.

</details>

---

## Project Layout & Documentation

```text
SubFlow-Parakeet/
├── assets/                   # Application icon and adaptive light / dark banners
├── core/
│   ├── subtitle_translation/ # Core pipeline, hardware probe, ASR/MFA bridges, AI Harness & Qt Quick UI
│   ├── translate_srt.py      # Translation, splitting, alignment, and subtitle export engine
│   └── whisper_worker.py     # Isolated WhisperX worker process
├── docs/                     # CLI/env reference, desktop maintenance, logging & MFA guides
├── scripts/                  # Cross-platform installers, native launcher source & OSS exporter
└── tests/                    # Cross-platform automated unit test suite
```

| Document | Description |
| --- | --- |
| [docs/cli-and-env.md](docs/cli-and-env.md) | Complete CLI subcommand and `.env` configuration reference |
| [docs/desktop-maintenance.md](docs/desktop-maintenance.md) | Desktop packaging layout, maintenance hooks, and crash diagnostics |
| [docs/logging.md](docs/logging.md) | Structured logging format, stage progress telemetry, and troubleshooting |
| [docs/mfa-installation-preferences.md](docs/mfa-installation-preferences.md) | MFA forced alignment installation guide and preferences |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup, testing workflow, and contribution guidelines |
| [SECURITY.md](SECURITY.md) | Secret isolation boundaries and vulnerability reporting policy |
| [CHANGELOG.md](CHANGELOG.md) | Release history and changelog |

> [!IMPORTANT]
> Local configuration and secrets (`.env`, `providers.json`, `cookies.txt`, `tavily_domains.json`, `asr_runtime.json`, custom prompts, logs, and media files) are strictly isolated via `.gitignore` and automated zero-leak export checks.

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

Licensed under the **GNU General Public License v3.0 (GPL-3.0)**. See [LICENSE](LICENSE) for full terms.

Acknowledgments:
- Upstream JSON-first subtitle pipeline architecture: [Subtitle-translation](LICENSE)
- ASR & Forced Alignment: [NVIDIA Parakeet TDT](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2), [onnx-asr](https://github.com/istupakov/onnx-asr), [WhisperX](https://github.com/m-bain/whisperX), [Montreal Forced Aligner (MFA)](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner)
- Desktop & Media Stack: [PySide6](https://doc.qt.io/qtforpython-6/), [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org/), [mpv](https://mpv.io/), [uv](https://github.com/astral-sh/uv)
