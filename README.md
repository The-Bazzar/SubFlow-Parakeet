<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg" />
    <img alt="SubFlow Parakeet" src="assets/banner-light.svg" width="100%" />
  </picture>

  <br />
  <br />

  <p>
    <strong>跨平台、硬件自适应的视频字幕自动化流水线与原生 Qt Quick 桌面工作台</strong><br />
    以结构化 <code>.json</code> 为唯一主字幕源，覆盖下载、稳轴转码、多引擎语音识别、双语义翻译、MFA 强制声学对轴、双语审校与 HDR 安全硬压。
  </p>

  <p>
    <strong>简体中文</strong> &nbsp;|&nbsp; <a href="README_EN.md">English</a>
  </p>

  <p>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/tests.yml"><img alt="CI Tests" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/tests.yml?branch=main&style=flat-square&label=CI%20Tests" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/actions/workflows/codeql.yml"><img alt="CodeQL" src="https://img.shields.io/github/actions/workflow/status/The-Bazzar/SubFlow-Parakeet/codeql.yml?branch=main&style=flat-square&label=CodeQL" /></a>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><img alt="Latest Release" src="https://img.shields.io/github/v/release/The-Bazzar/SubFlow-Parakeet?style=flat-square&color=1a73e8&label=Release" /></a>
    <a href="LICENSE"><img alt="License GPL-3.0" src="https://img.shields.io/badge/License-GPL--3.0-1f6feb?style=flat-square" /></a>
    <a href="pyproject.toml"><img alt="Python 3.10-3.13" src="https://img.shields.io/badge/Python-3.10--3.13-3776ab?style=flat-square" /></a>
    <a href="#硬件与系统适配矩阵"><img alt="Platforms" src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-475569?style=flat-square" /></a>
  </p>

  <p>
    <a href="#界面预览">界面预览</a> &nbsp;&middot;&nbsp;
    <a href="#核心特性">核心特性</a> &nbsp;&middot;&nbsp;
    <a href="#端到端流水线架构">流水线架构</a> &nbsp;&middot;&nbsp;
    <a href="#硬件与系统适配矩阵">硬件适配</a> &nbsp;&middot;&nbsp;
    <a href="#快速开始">快速开始</a> &nbsp;&middot;&nbsp;
    <a href="#维护接口与命令行参考">维护与 CLI</a> &nbsp;&middot;&nbsp;
    <a href="#文档与目录索引">文档索引</a>
  </p>
</div>

---

## 界面预览

工作台基于 **PySide6 (Qt Quick Direct3D 11)** 原生构建，无浏览器套壳与前端构建链，自动跟随浅色 / 深色系统外观。

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-deck-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-deck-light.png" />
    <img alt="SubFlow Parakeet Workbench" src="docs/images/workbench-deck-light.png" width="100%" />
  </picture>
  <p><sub>制作台视图：多阶段实时进度追踪、队列管理、状态遥测与自适应浅色 / 深色主题（随 GitHub 外观自动切换）</sub></p>
</div>

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <img alt="双语字幕审校视图" src="docs/images/workbench-monitor.png" width="100%" />
      <br />
      <strong>双语字幕原地审校</strong><br />
      <sub>支持按精确 / 粗轴 / 兜底状态筛选、双击时间轴联动 <code>mpv</code> 起播、原地修改译文并重导 ASS</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img alt="ASS 样式工坊视图" src="docs/images/workbench-ass-studio.png" width="100%" />
      <br />
      <strong>GPU 实时 ASS 样式工坊</strong><br />
      <sub>16:9 暗景 / 亮景 / 彩底实时预览，支持字体排版、描边阴影、半透明护眼底框与一键风格预设</sub>
    </td>
  </tr>
</table>

---

## 核心特性

| 维度 | 能力说明 |
| --- | --- |
| **原生桌面工作台** | PySide6 Qt Quick Direct3D 11 原生渲染，支持 Windows 11 DWM 标题栏同步、任务栏实时进度条、高分屏矢量缩放（`Ctrl + = / - / 0`）与系统托盘常驻。 |
| **图形化零门槛安装** | Windows Release 根目录提供约 70 KB 原生启动器 `SubFlowParakeet.exe`；首次运行未检测到 `.venv` 时直接在窗口内弹出高 DPI 图形化安装向导（硬件自探、档位点选、国内镜像与进度日志），装完即刻进入工作台。 |
| **多引擎语音识别** | 默认主力 **Parakeet TDT ONNX**（Silero VAD + 100ms RMS 能量谷底两级防伤词切窗，英文路由 `v2`、25 种欧洲语言路由 `v3`，无独显自动启用 `int8`）；同时支持 **Qwen3-ASR** 与 **WhisperX** 自动回退。原始听录 `.json` 永不覆盖。 |
| **双语义翻译工作流** | **AI Harness 模式**（`SEMANTIC_BACKEND=harness`，支持 `antigravity` / `codex` / `deepseek`）在隔离沙盒中自主完成联网术语 `glossary` 查证、局部审阅、整句翻译、自然断句与简介章节翻译，经本地确定性双门禁校验后回流并支持 `inspect-frame` 关键帧核查；**直连 API 模式**（`SEMANTIC_BACKEND=api`，默认）提供两阶段翻译、外置 `split_prompt.md` 断句、Tavily 联网 `glossary` 查证与可选 Chroma 术语检索。 |
| **精准对轴与成片质量** | 英文源文支持翻译后窗口化 **Montreal Forced Aligner (MFA)** 强制声学对轴（`MFA_ENABLED=1`），亦可关闭 MFA 直接使用 Parakeet 原生词轴；内置受保护中文字幕标点清洗（`ZH_PUNCTUATION_NORMALIZE=1`，自动保护 URL、版本号、小数、参数与缩写）、4:3 复古封面去黑边、HDR10/HLG 203-nit 安全硬压及独立 `proofread` 纯译文校对。 |
| **并发调度与容错恢复** | `batch` 批量模式按 `max(1, (os.cpu_count() or 1) // 4)` 自动分配并发配额；全流程支持断点续跑与两次 `Ctrl+C`（首次温和停止当前任务，再次立即清理进程树）。 |

---

## 端到端流水线架构

```mermaid
flowchart LR
    A[视频链接 / 本地视频] --> B[下载与稳轴转码<br/>yt-dlp + FFmpeg]
    B --> C[多引擎语音识别<br/>Parakeet ONNX / Qwen3-ASR / WhisperX]
    C --> D[(结构化原始 .json<br/>只读主源)]
    D --> E{双语义翻译后端}
    E -->|harness| F[AI Harness 沙盒<br/>glossary + 翻译 + 断句 + 帧核查]
    E -->|api| G[直连 LLM API<br/>Tavily glossary + 两阶段翻译断句]
    F --> H[确定性双门禁校验]
    G --> H
    H --> I[窗口化 MFA 声学对轴<br/>与场景切换检测]
    I --> J[(审校主档 .beautified.json)]
    J --> K[桌面双语审校与 ASS 工坊]
    K --> L[双语 ASS 导出 / HDR 安全硬压]
```

---

## 硬件与系统适配矩阵

安装程序与 `subtitle-translation doctor` 通过 [core/subtitle_translation/hardware.py](core/subtitle_translation/hardware.py) 自动识别当前设备的操作系统、CPU 架构、GPU 型号、驱动最高支持 CUDA 版本及硬件编码器，并写入匹配的依赖组合与初始 `.env`：

| 设备类型 | 探测后端 | 推荐档位 | 默认加速与运行时方案 |
| --- | --- | --- | --- |
| Windows / Linux（NVIDIA RTX 50 Blackwell） | `cuda128` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu128` + NVENC |
| Windows / Linux（NVIDIA RTX 20 / 30 / 40，CUDA 12.4–12.7） | `cuda124` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu124` + NVENC |
| Windows / Linux（NVIDIA CUDA 12.1–12.3） | `cuda121` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu121` + NVENC |
| macOS（Apple Silicon M1 / M2 / M3 / M4） | `mps` | `recommended` / `lite` | Parakeet ONNX CPU `int8` + PyTorch MPS + VideoToolbox |
| Windows / Linux（AMD / Intel 核显或纯 CPU 轻薄本） | `cpu` | `lite`（约 600 MB） | Parakeet ONNX CPU `int8`（免装 4 GB CUDA PyTorch） |
| Linux 无头服务器 / WSL | `cuda*` / `cpu` | `headless` | CLI + Web 后台（跳过 PySide6 桌面依赖） |

---

## 快速开始

### 方式一：Windows 图形化一键安装（推荐）

1. 前往 [Releases](https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest) 下载 `SubFlow-Parakeet-v3.0.0-windows.zip` 并解压至任意英文目录（例如 `D:\Tools\SubFlow-Parakeet`）。
2. 直接双击根目录的 **`SubFlowParakeet.exe`**。
3. 首次运行将自动打开图形化安装向导：确认硬件画像、安装档位（默认「推荐桌面全套」）与镜像源后点击 **「开始一键安装」**，完成后点击 **「立即启动烤肉工作台」**。
4. 进入桌面端 **「设置」** 页面，在 `providers.json` 中填入 LLM API Key，或切换 `SEMANTIC_BACKEND=harness` 配合已登录的 `agy` / `codex` / `dsh` CLI 使用。

### 方式二：Windows 源码克隆与命令行安装

```powershell
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet

# 交互式安装向导（或直接双击根目录 install.bat）
.\scripts\setup.ps1

# 常用非交互参数示例
.\scripts\setup.ps1 -Profile recommended -Mirror cn -NonInteractive   # 国内镜像推荐全套
.\scripts\setup.ps1 -Profile lite -Mirror cn -NonInteractive          # 无独显 / 轻薄本轻量版
.\scripts\setup.ps1 -Profile full -InstallMfa -InstallMpv             # 完整版（含 WhisperX + MFA + mpv）
```

### 方式三：Linux / macOS 安装

```bash
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
chmod +x scripts/setup.sh scripts/update.sh

# 交互式安装（自动适配 brew / apt / dnf / pacman 与 CUDA / MPS / CPU）
./scripts/setup.sh

# 国内镜像静默安装
./scripts/setup.sh --profile recommended --mirror cn --non-interactive

# 启动桌面工作台或查看硬件与环境体检
subtitle-translation gui
subtitle-translation doctor
```

### 日常更新与修复

- **Windows**：双击根目录 [update.bat](update.bat) 或运行 `.\scripts\update.ps1`；如需切换档位或补装组件，运行 `.\SubFlowParakeet.exe --setup`。
- **Linux / macOS**：运行 `./scripts/update.sh`。
- 更新过程仅在工作树干净时拉取上游代码，增量补齐 `.env` 新增配置项而**绝不覆盖**本机已有密钥与偏好。

---

## 维护接口与命令行参考

<details>
<summary><strong>展开：Windows 原生启动器维护参数（SubFlowParakeet.exe）</strong></summary>

```powershell
.\SubFlowParakeet.exe --setup                 # 打开图形化安装 / 修复向导（可切换档位或补装组件）
.\SubFlowParakeet.exe --info                  # 输出版本、Git SHA、硬件画像与配置 / 日志路径
.\SubFlowParakeet.exe --doctor                # 输出硬件、工具链与 ASR / 翻译配置体检 JSON
.\SubFlowParakeet.exe --check                 # 无界面自检（PySide6 / QML / 代码健康 / 文档路径）
.\SubFlowParakeet.exe --reset-ui              # 重置窗口几何、缩放与主题（保留工作区与 .env）
.\SubFlowParakeet.exe --export-diag           # 导出脱敏诊断包（严禁包含 .env / cookies / 密钥）
.\SubFlowParakeet.exe --workspace "D:\Videos" # 临时指定本次启动的视频工作区
```

</details>

<details>
<summary><strong>展开：CLI 常用子命令参考（subtitle-translation）</strong></summary>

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
<summary><strong>展开：零泄漏开源发行导出命令</strong></summary>

本仓库通过 `.gitignore` 与自动化审计门禁隔离全部敏感文件（`.env`、`providers.json`、`cookies.txt`、`tavily_domains.json`、`asr_runtime.json`、自定义提示词、日志与媒体文件）。从本地开发仓导出干净公开仓库与 Release 归档：

```powershell
.\scripts\export_oss_release.ps1 -InitGit
```

</details>

---

## 文档与目录索引

| 路径 / 文档 | 说明 |
| --- | --- |
| [docs/cli-and-env.md](docs/cli-and-env.md) | 全量 CLI 子命令参数与 `.env` 环境变量参考 |
| [docs/desktop-maintenance.md](docs/desktop-maintenance.md) | 桌面端封装结构、维护接口、崩溃恢复与诊断排查手册 |
| [docs/logging.md](docs/logging.md) | 结构化运行日志格式、阶段进度解析与排障方法 |
| [docs/mfa-installation-preferences.md](docs/mfa-installation-preferences.md) | MFA 声学对轴安装偏好与常见问题 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 本地开发、测试规范与提交流程 |
| [SECURITY.md](SECURITY.md) | 隐私隔离边界与安全漏洞报告机制 |
| [CHANGELOG.md](CHANGELOG.md) | 版本发布与演进记录 |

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

## 开源协议与致谢

本项目遵循 **GNU General Public License v3.0 (GPL-3.0)** 协议发布，详见 [LICENSE](LICENSE)。

致谢以下开源项目与基础工具生态：
- 上游 JSON-first 字幕流水线架构 [Subtitle-translation](LICENSE)
- [NVIDIA Parakeet TDT](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) 与 [onnx-asr](https://github.com/istupakov/onnx-asr)
- [WhisperX](https://github.com/m-bain/whisperX) 与 [Montreal Forced Aligner (MFA)](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner)
- [PySide6](https://doc.qt.io/qtforpython-6/)、[yt-dlp](https://github.com/yt-dlp/yt-dlp)、[FFmpeg](https://ffmpeg.org/)、[mpv](https://mpv.io/)、[uv](https://github.com/astral-sh/uv)
