<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg" />
    <img alt="SubFlow Parakeet" src="assets/banner-light.svg" width="100%" />
  </picture>

  <br />
  <br />

  <p>
    <strong>跨平台视频字幕自动化流水线与现代桌面工作台（Tauri 2 + React 19 + FastAPI）。</strong><br />
    以结构化 <code>.json</code> 为唯一主字幕源，贯通下载、多引擎语音识别、语义翻译、MFA 声学对轴、双语文字质检、Aegisub 联动与 HDR 硬压。
  </p>

  <p>
    <strong>简体中文</strong> &nbsp;|&nbsp; <a href="README_EN.md">English</a> &nbsp;|&nbsp; <a href="llms.txt">llms.txt</a>
  </p>

  <p>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/tests.yml"><img alt="CI Tests" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/tests.yml?branch=main&style=flat-square&label=CI%20Tests" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/codeql.yml?branch=main&style=flat-square&label=CodeQL" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><img alt="Latest Release" src="https://img.shields.io/github/v/release/The-Bazzar/SubFlow-Parakeet?style=flat-square&color=1a73e8&label=Release" /></a>
    <a href="LICENSE"><img alt="License GPL-3.0" src="https://img.shields.io/badge/License-GPL--3.0-1f6feb?style=flat-square" /></a>
    <a href="pyproject.toml"><img alt="Python 3.10-3.13" src="https://img.shields.io/badge/Python-3.10--3.13-3776ab?style=flat-square" /></a>
    <a href="#硬件与系统适配"><img alt="Platforms" src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-475569?style=flat-square" /></a>
  </p>

  <p>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><strong>下载发行版</strong></a> &nbsp;&middot;&nbsp;
    <a href="#快速开始">快速开始</a> &nbsp;&middot;&nbsp;
    <a href="#ai-助手一键上手">AI 助手接入</a> &nbsp;&middot;&nbsp;
    <a href="#桌面工作台">桌面工作台</a> &nbsp;&middot;&nbsp;
    <a href="#系统架构">系统架构</a> &nbsp;&middot;&nbsp;
    <a href="#参考与常见问题">文档与 FAQ</a>
  </p>
</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-deck-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-deck-light.png" />
    <img alt="SubFlow Parakeet 桌面工作台" src="docs/images/workbench-deck-light.png" width="100%" />
  </picture>
  <sub>Tauri 2 (WebView2) + React 19 + FastAPI 解耦工作台 &mdash; 实时阶段进度、批量编排、双语文字质检、Aegisub 联动与自适应浅色 / 深色外观。</sub>
</p>

---

## 核心特性

- **JSON-First 主字幕源**：原始听录 `.json` 保持只读，翻译、断句、对轴、校对与 ASS 导出全部围绕 `.beautified.json` 原子演进。
- **防伤词多引擎听录**：默认搭载 **Parakeet TDT ONNX**（Silero VAD + 100ms RMS 能量谷底切窗，英文路由 `v2`、25 语种路由 `v3`，CPU 自动 `int8` 量化），支持 **Qwen3-ASR** 与 **WhisperX**。
- **双模式语义翻译**：支持 **AI Harness**（`antigravity` / `codex` / `deepseek` 自主完成联网术语查证、审阅、翻译、断句与 `inspect-frame` 帧核查）与 **直连 LLM API**（在线拉取模型列表、两阶段翻译与外置 `split_prompt.md` 独立断句）。
- **专注双语字幕质检与外部专业工具联动**：
  - 虚拟化双语字幕表支持同时审校并编辑 **中文译文** 与 **清洁展示英文（`display_en`）**，提供实时质检（时长、CPS 读速、轴重叠、空译文、英文已清洗筛选）与全局查找替换（`Ctrl+H` + 整批撤销）；
  - 导出 `.ass` 自动写入 `[Aegisub Project Garbage]` 关联项目视频与音轨，一键在 **Aegisub / Subtitle Edit / 外部播放器（mpv / PotPlayer / VLC / 系统默认）** 中打开并支持点击时间码起播；
  - 自动检测外部 Aegisub 精修更新，保存重导前弹出覆盖保护确认，并支持直接硬压外部精修后的 `.ass`。
- **轻量 Tauri 2 桌面壳与现代工作流**：12–14 MB 原生 WebView2 封装，内置双源字体系统（OFL 预设 + 本机字体）、命令面板（`Ctrl+K`）、两栏设置与 `Ctrl+F` 全量 `.env` 检索、CodeMirror 6 词表/配置双栏编辑及成片 ASS 样式工坊。
- **硬件自适应与批量调度**：自动探测 CUDA 12.1–12.8 / Apple MPS / CPU / NVENC；`batch` 模式按 CPU 核数动态并发，支持断点续跑与进程树清理。

---

## 快速开始

### AI 助手一键上手

如果你使用 **Claude Code、Cursor、Codex、Antigravity、Windsurf** 等 AI 编程助手，直接将下方提示词发给 AI，即可自动完成克隆、硬件探测、依赖安装与向导式配置：

```text
请克隆 https://github.com/The-Bazzar/SubFlow-Parakeet，先阅读仓库根目录的 llms.txt 和 skills/subflow-parakeet/SKILL.md，检测我当前电脑的系统与显卡并安装最匹配的运行档位，运行 subtitle-translation doctor 验证通过后，引导我完成 .env 与翻译模型配置。
```

仓库内置标准化的 [llms.txt](llms.txt) 与 [skills/subflow-parakeet/SKILL.md](skills/subflow-parakeet/SKILL.md)，供任意 AI Agent 直接读取安装决策树、CLI 契约与排障流程。

### Windows 发行版

前往 [Releases](https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest) 下载（桌面安装包当前首发 **Windows**，Linux / macOS 见下方源码安装与 `scripts/dev_v4.sh`）：

1. **初始化运行环境**：将 `SubFlow-Parakeet-v*-windows.zip` 解压至固定目录（例如 `D:\Tools\SubFlow-Parakeet`，**请勿解压在桌面后顺手删除**，桌面端运行依赖该 `.venv`），确保已安装 PowerShell 7（`winget install Microsoft.PowerShell`），双击运行一次 `install.bat`。
2. **启动桌面工作台（二选一）**：
   - `SubFlow-Parakeet-*-x64-setup.exe`（约 12 MB）：标准 Windows 安装向导（当前用户安装，含桌面/开始菜单快捷方式、系统卸载入口及 WebView2 自动补装）。
   - `SubFlowParakeet-v4.exe`（约 14 MB）：绿色单文件便携版，解压即用。

首次进入工作台会自动弹出 **「3 步新手向导」**，可直接选择输出目录、填入 API Key 并一键测试连通性（或切换至高阶 **AI Harness** 模式）。

### 最小 `.env` 快速配置（仅需 3–5 项）

完整模板位于 [core/subtitle_translation/examples/.env.example](core/subtitle_translation/examples/.env.example)（顶部第 1 节已归类核心必填项），手动调试最小配置只需：

```dotenv
SEMANTIC_BACKEND=api
TRANSLATE_PROVIDER=deepseek
DEEPSEEK_API_KEY=sk-你的密钥
PIPELINE_SKIP_BURN=1
# 国内下载 YouTube 如需代理可启用以下两行：
# YTDLP_PROXY_ENABLED=1
# YTDLP_PROXY=http://127.0.0.1:7890
```

### 从源码安装（CLI 全平台 / 桌面端源码启动）

```powershell
# Windows (PowerShell 7)
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
.\scripts\setup.ps1 -Profile recommended -Mirror cn

# 启动 Tauri 2 开发模式（需 Node.js 20+、pnpm、Rust 与 VS C++ Build Tools）
.\scripts\dev_v4.ps1

# 构建便携版 EXE 与 Windows NSIS 安装器至 dist/
.\scripts\build_v4_tauri.ps1
```

```bash
# Linux / macOS（CLI 与后端全支持，自动适配 brew / apt / dnf / pacman 与 CUDA / MPS / CPU）
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
chmod +x scripts/setup.sh scripts/update.sh scripts/dev_v4.sh
./scripts/setup.sh --profile recommended --mirror cn

# 可选：在 Linux / macOS 下以源码方式启动 Tauri 2 桌面端开发模式（需 Node.js 20+、pnpm、Rust）
./scripts/dev_v4.sh
```

> [!TIP]
> 纯 CPU 轻薄本可选 `-Profile lite` / `--profile lite`（约 600 MB，启用 Parakeet ONNX `int8`）。日常升级执行 [update.bat](update.bat) 或 `./scripts/update.sh`。

### 常用 CLI 命令

```bash
subtitle-translation doctor                                           # 硬件、工具链与配置体检
subtitle-translation pipeline "https://example.com/watch?v=demo"      # 单视频全流程制作
subtitle-translation batch "URL1" "URL2" --report "batch-result.json" # 批量队列执行与报告导出
subtitle-translation proofread "video.beautified.json"                # 独立译文校对并重导字幕
```

---

## 桌面工作台

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-monitor-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-monitor.png" />
        <img alt="双语字幕质检与 Aegisub 联动台" src="docs/images/workbench-monitor.png" width="100%" />
      </picture>
      <strong>双语字幕质检与 Aegisub 联动台</strong><br />
      <sub>全屏双语文字质检（含 <code>display_en</code> 编辑）、CPS 异常筛选、一键 Aegisub / 外部播放器起播与外部 ASS 覆盖保护</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-ass-studio-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-ass-studio.png" />
        <img alt="实时 ASS 样式工坊" src="docs/images/workbench-ass-studio.png" width="100%" />
      </picture>
      <strong>实时 ASS 样式工坊</strong><br />
      <sub>16:9 暗场 / 亮场 / 分屏实时监视器、90% 安全区参考框、Radix 精密滑块与 5 组可视化成片预设</sub>
    </td>
  </tr>
</table>

---

## 系统架构

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg" />
    <img alt="SubFlow Parakeet 端到端 JSON-First 流水线架构" src="assets/architecture-light.svg" width="100%" />
  </picture>
</p>

| 维度 | 传统 SRT 脚本拼接 | SubFlow Parakeet v4 |
| --- | --- | --- |
| **字幕主源** | 纯文本 SRT 反复覆盖，丢失词轴与校对记录 | 结构化 `.json` 唯一主源，原始听录只读 |
| **语音识别** | 长音频整段直推，易出现幻觉或切断单词 | Parakeet ONNX + VAD/RMS 谷底切窗，无独显自动 `int8` |
| **翻译与断句** | 单轮直译，术语漂移且断行生硬 | AI Harness 沙盒双门禁 / 在线模型发现 + 两阶段独立断句 |
| **时间轴精度** | 依赖粗句级时间戳，长视频密集台词难调轴 | 翻译后窗口化 MFA 声学对轴 + 导出 ASS 自动写入 Aegisub 视频/音轨元数据 |
| **审校与成片** | 外部文本改轴、命令行盲压、HDR 过曝刺眼 | 专注双语文字质检、一键 Aegisub / 外部播放器联动、实时 ASS 工坊与 203-nit HDR 硬压 |

---

## 硬件与系统适配

安装脚本与 `subtitle-translation doctor` 通过 [hardware.py](core/subtitle_translation/hardware.py) 自动识别硬件并匹配后端：

| 设备类型 | 探测后端 | 推荐档位 | 默认加速栈 |
| --- | --- | --- | --- |
| Windows / Linux（NVIDIA RTX 50 Blackwell） | `cuda128` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu128` + NVENC |
| Windows / Linux（NVIDIA RTX 20 / 30 / 40，CUDA 12.4–12.7） | `cuda124` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu124` + NVENC |
| Windows / Linux（NVIDIA CUDA 12.1–12.3） | `cuda121` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu121` + NVENC |
| macOS（Apple Silicon M1–M4） | `mps` | `recommended` / `lite` | Parakeet ONNX CPU `int8` + PyTorch MPS + VideoToolbox |
| Windows / Linux（核显或纯 CPU） | `cpu` | `lite`（约 600 MB） | Parakeet ONNX CPU `int8` |
| Linux 无头服务器 / WSL | `cuda*` / `cpu` | `headless` | CLI + FastAPI 后台 |

---

## 参考与常见问题

<details>
<summary><strong>桌面端启动参数与完整 CLI 子命令</strong></summary>

```powershell
# v4 Tauri 2 桌面端
.\dist\SubFlowParakeet-v4.exe --info                  # 输出版本、运行时与解析路径
.\dist\SubFlowParakeet-v4.exe --project-dir "D:\App"  # 指定配置与 .venv 目录
.\dist\SubFlowParakeet-v4.exe --workspace "D:\Videos" # 指定本次启动的工作区目录
```

```bash
# CLI 子命令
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
<summary><strong>常见问题（FAQ）</strong></summary>

- **YouTube 下载提示登录、403 或年龄限制**：在 **「设置 → 下载与压制」** 开启浏览器 Cookies 读取或配置 `cookies.txt` 与代理，并在 **「设置 → 环境与更新」** 将 `yt-dlp` 切至 `Nightly` 通道更新。
- **只需要双语字幕文件，不重新压制视频**：开启 **「仅出字幕」**（或 `.env` 设置 `PIPELINE_SKIP_BURN=1`），直接输出 `.en-zh.ass`、`.split.zh.srt` / `.split.en.srt` 与 `.beautified.json`。
- **需要精细调轴或特效排版怎么办**：在 **「字幕审校」** 顶栏点击 **「在 Aegisub 中打开」**（已自动写入 `[Aegisub Project Garbage]` 关联视频与音轨）或 **「Subtitle Edit」** 进行专业精调；返回工作台后会自动检测外部 `.ass` 更新，支持直接硬压并在重导时提供覆盖保护。
- **中途断网或限流能否断点续跑**：重新提交同一链接或将已有 `.json` 拖入制作台即可跳过已完成的下载与听录阶段继续执行。
- **如何把语音模型缓存移出 C 盘**：设置环境变量 `HF_HOME`（如 `D:\HF_Cache`）；视频与字幕产物始终写入工作区目录。

</details>

### 文档索引

| 文档 | 说明 |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 外部开发者代码地图、端到端数据流、命名对照与协议约定 |
| [llms.txt](llms.txt) | 面向 LLM 与 AI 编程助手的项目索引与安装决策树 |
| [skills/subflow-parakeet/SKILL.md](skills/subflow-parakeet/SKILL.md) | AI Agent 标准技能手册（安装、配置、运行与排障） |
| [apps/desktop-v4/README.md](apps/desktop-v4/README.md) | v4 桌面端架构边界、Tauri 2 构建封装与 IPC 扩展指南 |
| [docs/desktop-maintenance.md](docs/desktop-maintenance.md) | 桌面端封装结构、维护参数与诊断排查手册 |
| [docs/cli-and-env.md](docs/cli-and-env.md) | 全量 CLI 参数与 `.env` 环境变量参考 |
| [docs/logging.md](docs/logging.md) | 结构化运行日志与阶段进度排查 |
| [docs/mfa-installation-preferences.md](docs/mfa-installation-preferences.md) | MFA 声学对轴配置与偏好 |
| [CONTRIBUTING.md](CONTRIBUTING.md) / [SECURITY.md](SECURITY.md) / [CHANGELOG.md](CHANGELOG.md) | 贡献指南、安全策略与版本记录 |

---

## 开源协议与致谢

本项目基于 **GNU General Public License v3.0 (GPL-3.0)** 开源，详见 [LICENSE](LICENSE)。

致谢：[Subtitle-translation](https://github.com/The-Bazzar/Subtitle-translation)、[NVIDIA Parakeet TDT](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2)、[onnx-asr](https://github.com/istupakov/onnx-asr)、[WhisperX](https://github.com/m-bain/whisperX)、[Montreal Forced Aligner](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner)、[Tauri 2](https://v2.tauri.app/)、[React](https://react.dev/)、[CodeMirror 6](https://codemirror.net/)、[FastAPI](https://fastapi.tiangolo.com/)、[yt-dlp](https://github.com/yt-dlp/yt-dlp)、[FFmpeg](https://ffmpeg.org/)、[mpv](https://mpv.io/)、[uv](https://github.com/astral-sh/uv)。
