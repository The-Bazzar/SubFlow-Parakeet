<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg" />
    <img alt="SubFlow Parakeet v6 — Liquid Glass Subtitle Pipeline & Desktop Workbench" src="assets/banner-light.svg" width="100%" />
  </picture>

  <br />
  <br />

  <p>
    <strong>面向长视频考据、纪录片与硬核字幕工匠的跨平台自动化流水线 &amp; Liquid Glass 桌面工作台。</strong><br />
    以结构化 <code>.json</code> 为唯一主字幕源，贯通下载、防伤词多引擎听录、AI Harness / 双阶段翻译、窗口化 MFA 声学对轴、双语质检、7 格式剪辑导出与 203-nit HDR 硬压。
  </p>

  <p>
    <strong>简体中文</strong> &nbsp;|&nbsp; <a href="README_EN.md">English</a> &nbsp;|&nbsp; <a href="llms.txt">llms.txt</a> &nbsp;|&nbsp; <a href="CHANGELOG.md">更新日志</a>
  </p>

  <p>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/tests.yml"><img alt="CI Tests" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/tests.yml?branch=main&style=flat-square&label=CI%20Tests" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/codeql.yml?branch=main&style=flat-square&label=CodeQL" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><img alt="Latest Release" src="https://img.shields.io/github/v/release/The-Bazzar/SubFlow-Parakeet?style=flat-square&color=1557c7&label=Release" /></a>
    <a href="LICENSE"><img alt="License GPL-3.0" src="https://img.shields.io/badge/License-GPL--3.0-059669?style=flat-square" /></a>
    <a href="pyproject.toml"><img alt="Python 3.10-3.13" src="https://img.shields.io/badge/Python-3.10--3.13-3776ab?style=flat-square" /></a>
    <a href="#硬件与系统适配"><img alt="Platforms" src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-475569?style=flat-square" /></a>
    <a href="https://space.bilibili.com/96621291"><img alt="Bilibili 倪谅" src="https://img.shields.io/badge/Bilibili-%E5%80%AA%E8%B0%85-00aeec?style=flat-square&logo=bilibili&logoColor=white" /></a>
  </p>

  <p>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><strong>下载 v6.0 发行版</strong></a> &nbsp;&middot;&nbsp;
    <a href="#快速开始">快速开始</a> &nbsp;&middot;&nbsp;
    <a href="#ai-助手一键上手">AI 助手接入</a> &nbsp;&middot;&nbsp;
    <a href="#v6-液态玻璃工作台">工作台画廊</a> &nbsp;&middot;&nbsp;
    <a href="#系统架构">系统架构</a> &nbsp;&middot;&nbsp;
    <a href="#参考与常见问题">文档与 FAQ</a>
  </p>
</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-deck-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-deck-light.png" />
    <img alt="SubFlow Parakeet v6 Liquid Glass 桌面工作台" src="docs/images/workbench-deck-light.png" width="100%" />
  </picture>
  <sub><strong>v6 Liquid Glass 桌面工作台</strong>（Tauri 2 + React 19 + FastAPI + SQLite）&mdash; 居中三段液态玻璃导航岛、独立圆形设置球、Spotlight 任务胶囊、原地 7 阶段进度展开与滑出式遥测控制台（含 USD 费用与缓存节省统计）。</sub>
</p>

---

## 核心特性

<table>
  <tr>
    <td width="50%" valign="top">
      <strong>Liquid Glass 现代工作台（v6 全新架构）</strong><br />
      <ul>
        <li>彻底告别传统左侧边栏，采用<strong>居中三段液态玻璃顶栏导航岛</strong> + 独立设置球，支持 <code>Liquid Glass / Frosted / Solid</code> 三材质与浅/深色自适应。</li>
        <li>开始制作页融合 Spotlight 胶囊、批量手风琴抽屉、原地展开 7 阶段进度与右侧弹性全高控制台（含 SQLite 历史遥测、USD 费用估算与缓存命中节省）。</li>
        <li>原生 Tauri 2 壳层内置 Win32 <code>ShellExecuteW</code> / <code>SHOpenFolderAndSelectItems</code> 精确定位、DPAPI 系统密钥库、Rust 高速项目扫描与命令面板（<code>Ctrl+K</code>）。</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <strong>JSON-First 主字幕源 &amp; 防伤词多引擎听录</strong><br />
      <ul>
        <li>原始听录 <code>.json</code> 永久只读，翻译、断句、MFA 对轴、校对与多格式导出全部围绕 <code>.beautified.json</code> 原子演进，随时可无损重跑或回溯。</li>
        <li>默认搭载 <strong>Parakeet TDT ONNX</strong>（Silero VAD + NumPy 向量化 RMS 能量谷底切窗，英文路由 <code>v2</code>、25 语种路由 <code>v3</code>，无独显自动 <code>int8</code> 量化），同时支持 <strong>Qwen3-ASR</strong> 与 <strong>WhisperX</strong>。</li>
        <li>支持多本地视频直拖与链接混排队列，自动按 CPU 核数与 NVENC 池动态并发调度，支持断点续跑与两段式优雅停机。</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>双模式语义翻译 &amp; 共享确定性质检</strong><br />
      <ul>
        <li><strong>AI Harness</strong>（<code>antigravity</code> / <code>codex</code> / <code>deepseek</code>）在沙盒内自主完成联网术语查证、源稿纠错、分卷翻译、<code>inspect-frame</code> 画面核查与双门禁验收；<strong>直连 LLM API</strong> 支持模型在线发现与两阶段独立断句。</li>
        <li>内置共享质检器（<code>subtitle_qa.py</code>）统一拦截单屏过宽、复读退化、未译残留、数字错漏与术语漂移。</li>
        <li>中文自动补齐盘古空格与直角引号规范，可选 <code>ZH_VARIANT</code>（OpenCC <code>tw / twp / hk / cn</code>）一键输出繁简地域变体。</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <strong>窗口化 MFA 对轴 · 7 格式导出 · HDR 203-nit</strong><br />
      <ul>
        <li>翻译后整项目单次语料 MFA 词级对轴，源文局部改词时自动触发 alass 风格 <strong>Tier-2 单调 DP 回退</strong>；可选 TPP 提前入场与场景切点吸附。</li>
        <li>全屏双语字幕审校台支持同时编辑中文与清洁英文（<code>display_en</code>）、保存保留 <code>Ctrl+Z</code> 撤销栈、一键联动 <strong>Aegisub / Subtitle Edit / 外部播放器</strong>（自动写入 <code>[Aegisub Project Garbage]</code>）与外部精修覆盖保护。</li>
        <li>引导导出 <strong>7 种专业格式</strong>：<code>ASS</code>、双语/纯中文 <code>SRT</code>、<code>WebVTT</code>、<strong>DaVinci Resolve / Final Cut Pro <code>FCPXML 1.9</code></strong>、<strong><code>CSV</code> CPS 审校表</strong>、<code>TXT</code> 与 <code>Markdown</code>；硬压自动适配 203-nit HDR 安全色阶。</li>
      </ul>
    </td>
  </tr>
</table>

---

## 快速开始

### AI 助手一键上手

如果你使用 **Claude Code、Cursor、Codex、Antigravity、Windsurf** 等 AI 编程助手，直接发送下方提示词，即可自动完成克隆、硬件探测、依赖安装与向导式配置：

```text
请克隆 https://github.com/The-Bazzar/SubFlow-Parakeet，先阅读仓库根目录的 llms.txt 和 skills/subflow-parakeet/SKILL.md，检测我当前电脑的系统与显卡并安装最匹配的运行档位，运行 subtitle-translation doctor 验证通过后，引导我完成 .env 与翻译模型配置。
```

仓库内置标准化的 [llms.txt](llms.txt) 与 [skills/subflow-parakeet/SKILL.md](skills/subflow-parakeet/SKILL.md)，供任意 AI Agent 直接读取安装决策树、CLI 契约与排障流程。

### 发行版下载（推荐：零 Python 开箱即用）

前往 [Releases](https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest) 按平台下载（全部产物附 `SHA256SUMS.txt` 校验）：

- **Windows 安装器（推荐，零 Python 开箱即用）**：`SubFlow-Parakeet-*-x64-setup.exe`（约 28 MB，当前用户安装无需管理员权限，随包携带 `resources/runtime/` 与 `uv.exe`）。首次启动以图形化界面自动配置隔离 Python 3.13 环境（支持界面内填代理重试，原子清单提交，断网中断可自动自愈），完成后直接进入 **「3 步新手向导」**。
- **Windows 便携单文件桌面端**：`SubFlowParakeet.exe`（免安装桌面壳二进制，本身不包含随包 `resources/runtime/`；需在已通过安装器/源码初始化过的环境、`%LOCALAPPDATA%\subtitle-translation-parakeet\runtime` 已就绪，或同目录附带 `runtime/` 资源/源码 `.venv` 时使用；全新无 Python 机器请优先使用上方 NSIS 安装器）。
- **跨平台源码包**：`SubFlow-Parakeet-v*-source.zip`（解压后可运行 `install.bat` / `./scripts/setup.sh` 从源码初始化）。
- **macOS (Apple Silicon)**：`.dmg` 镜像；**Linux (x64)**：`.AppImage` / `.deb`。

### 最小 `.env` 快速配置（仅需 3–5 项）

完整权威模板位于 [core/subtitle_translation/examples/.env.example](core/subtitle_translation/examples/.env.example)（顶部第 1 节已归类核心必填项），最小工作配置只需：

```dotenv
SEMANTIC_BACKEND=api
TRANSLATE_PROVIDER=deepseek
DEEPSEEK_API_KEY=sk-你的密钥
PIPELINE_SKIP_BURN=1
# 国内下载 YouTube 如需代理可启用以下两行：
# YTDLP_PROXY_ENABLED=1
# YTDLP_PROXY=http://127.0.0.1:7890
```

### 从源码安装（全平台 CLI / 桌面端源码构建）

```powershell
# Windows (PowerShell 7)
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
.\scripts\setup.ps1 -Profile recommended -Mirror cn

# 启动 Tauri 2 开发模式（需 Node.js 20+、pnpm、Rust 与 VS C++ Build Tools）
.\scripts\dev_desktop.ps1

# 构建带自举运行时的便携版 EXE 与 Windows NSIS 安装器至 dist/
.\scripts\build_desktop.ps1 -BundleRuntime
```

```bash
# Linux / macOS（CLI 与后端全支持，自动适配 brew / apt / dnf / pacman 与 CUDA / MPS / CPU）
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
chmod +x scripts/setup.sh scripts/update.sh scripts/dev_desktop.sh
./scripts/setup.sh --profile recommended --mirror cn

# 可选：在 Linux / macOS 下启动 Tauri 2 桌面端开发模式（需 Node.js 20+、pnpm、Rust）
./scripts/dev_desktop.sh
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

## v6 液态玻璃工作台

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-monitor-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-monitor.png" />
        <img alt="v6 全屏双语字幕质检与 Aegisub 联动台" src="docs/images/workbench-monitor.png" width="100%" />
      </picture>
      <strong>全屏双语字幕质检 &amp; 7 格式导出</strong><br />
      <sub>100% 宽度虚拟化双语表（含 <code>display_en</code> 编辑与保存保留撤销栈）、CPS 实时筛查、一键 Aegisub / 外部播放器起播、FCPXML 1.9 / CSV / VTT / SRT / TXT / MD 引导导出</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-ass-studio-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-ass-studio.png" />
        <img alt="v6 实时 ASS 样式工坊" src="docs/images/workbench-ass-studio.png" width="100%" />
      </picture>
      <strong>实时 ASS 样式工坊</strong><br />
      <sub>顶部 7 分类弹簧导航 + 16:9 暗场 / 亮场 / 分屏监视器、90% 安全区参考框、本机全字体检索、Radix 精密滑块与 5 组可视化成片预设</sub>
    </td>
  </tr>
</table>

---

## 系统架构

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg" />
    <img alt="SubFlow Parakeet v6 端到端 JSON-First 流水线架构" src="assets/architecture-light.svg" width="100%" />
  </picture>
</p>

| 维度 | 传统 SRT 脚本拼接 | SubFlow Parakeet v6 |
| --- | --- | --- |
| **字幕主源** | 纯文本 SRT 反复覆盖，丢失词轴与校对历史 | 结构化 `.json` 唯一主源，原始听录只读留存 |
| **语音识别** | 长音频整段直推，易出现幻觉或切断单词 | Parakeet ONNX + VAD / NumPy 向量化 RMS 谷底切窗，无独显自动 `int8` |
| **翻译与质检** | 单轮直译，术语漂移且断行生硬 | AI Harness 双门禁 / 两阶段 API + 共享确定性质检、盘古空格/OpenCC 与费用遥测 |
| **时间轴精度** | 依赖粗句级时间戳，长视频密集台词难调轴 | 窗口化 MFA 词级对轴 + Tier-2 单调 DP 回退 + 自动写入 `[Aegisub Project Garbage]` |
| **审校与交付** | 外部纯文本改轴、命令行盲压、HDR 过曝刺眼 | v6 Liquid Glass 工作台、Aegisub 双向保护、7 格式剪辑导出（含 FCPXML 1.9 / CSV）与 203-nit HDR 硬压 |

---

## 硬件与系统适配

安装脚本与 `subtitle-translation doctor` 通过 [hardware.py](core/subtitle_translation/hardware.py) 自动识别硬件并匹配加速栈：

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
# Tauri 2 桌面端（便携 EXE）
.\dist\SubFlowParakeet.exe --info                  # 输出版本、运行时与解析路径
.\dist\SubFlowParakeet.exe --project-dir "D:\App"  # 指定配置与 .venv 目录
.\dist\SubFlowParakeet.exe --workspace "D:\Videos" # 指定本次启动的工作区目录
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

- **YouTube 下载提示登录、403 或年龄限制**：在 **「设置 → 下载与压制」** 开启浏览器 Cookies 读取（推荐 Firefox 直读）或配置 `cookies.txt` 与代理，并在 **「设置 → 环境与更新」** 将 `yt-dlp` 切至 `Nightly` 通道更新。
- **只需要双语字幕或剪辑轨，不重新压制视频**：开启 **「仅出字幕」**（或 `.env` 设置 `PIPELINE_SKIP_BURN=1`），并在字幕审校页点击 **「多格式导出」** 一键导出 `.en-zh.ass`、`FCPXML 1.9`（DaVinci Resolve / Final Cut Pro）、`CSV` 审校表、`WebVTT` 或双语 `SRT`。
- **需要精细调轴或特效排版怎么办**：在 **「字幕审校」** 顶栏点击 **「Aegisub」**（已自动写入 `[Aegisub Project Garbage]` 关联视频与音轨）或 **「Subtitle Edit」** 精调；返回工作台会自动检测外部 `.ass` 更新，支持直接硬压并在重导时提供覆盖保护。
- **需要繁体中文（台/港）或 TPP 时序微调**：在 `.env` 配置可选开关 `ZH_VARIANT=twp`（或 `tw`/`hk`），以及默认关闭的 `SUBTITLE_LEAD_IN_SECONDS`、`SUBTITLE_TARGET_CPS`、`SUBTITLE_SCENE_SNAP_SECONDS`，不影响既有配置兼容性。
- **中途断网或限流能否断点续跑**：重新提交同一链接或将已有 `.json` 拖入制作台，即可自动跳过已完成的下载、听录与已翻译批次继续执行。
- **如何把语音模型缓存移出 C 盘**：设置系统环境变量 `HF_HOME`（如 `D:\HF_Cache`）；视频与字幕产物始终写入所选工作区目录。

</details>

### 文档索引

| 文档 | 说明 |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 外部开发者代码地图、端到端数据流、命名对照与协议约定 |
| [llms.txt](llms.txt) | 面向 LLM 与 AI 编程助手的项目索引与安装决策树 |
| [skills/subflow-parakeet/SKILL.md](skills/subflow-parakeet/SKILL.md) | AI Agent 标准技能手册（安装、配置、运行与排障） |
| [apps/desktop/README.md](apps/desktop/README.md) | 桌面端架构边界、Tauri 2 构建封装与 IPC 扩展指南 |
| [docs/desktop-maintenance.md](docs/desktop-maintenance.md) | 桌面端封装结构、维护参数与诊断排查手册 |
| [docs/cli-and-env.md](docs/cli-and-env.md) | 全量 CLI 参数与 `.env` 环境变量参考 |
| [docs/logging.md](docs/logging.md) | 结构化运行日志与阶段进度排查 |
| [docs/mfa-installation-preferences.md](docs/mfa-installation-preferences.md) | MFA 声学对轴配置与偏好 |
| [CONTRIBUTING.md](CONTRIBUTING.md) / [SECURITY.md](SECURITY.md) / [CHANGELOG.md](CHANGELOG.md) | 贡献指南、安全策略与版本记录 |

---

## 创作者频道、开源协议与致谢

> *Per Aspera Ad Astra.* — 本项目诞生并持续打磨于 [B 站频道 **倪谅**](https://space.bilibili.com/96621291) 360+ 期长视频考据、纪录片与硬核熟肉制作实战，欢迎交流双语字幕工艺与工作流优化。

本项目基于 **GNU General Public License v3.0 (GPL-3.0)** 开源，详见 [LICENSE](LICENSE)。

致谢：[Subtitle-translation](https://github.com/The-Bazzar/Subtitle-translation)、[NVIDIA Parakeet TDT](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2)、[onnx-asr](https://github.com/istupakov/onnx-asr)、[WhisperX](https://github.com/m-bain/whisperX)、[Montreal Forced Aligner](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner)、[Tauri 2](https://v2.tauri.app/)、[React](https://react.dev/)、[Framer Motion](https://motion.dev/)、[CodeMirror 6](https://codemirror.net/)、[FastAPI](https://fastapi.tiangolo.com/)、[yt-dlp](https://github.com/yt-dlp/yt-dlp)、[FFmpeg](https://ffmpeg.org/)、[mpv](https://mpv.io/)、[uv](https://github.com/astral-sh/uv)。
