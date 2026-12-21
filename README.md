<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/banner-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/banner-light.svg" />
    <img alt="SubFlow Parakeet" src="assets/banner-light.svg" width="100%" />
  </picture>

  <br />
  <br />

  <p>
    <strong>跨平台、硬件自适应的视频字幕自动化流水线与原生 Qt Quick 桌面工作台。</strong><br />
    以结构化 <code>.json</code> 为唯一主字幕源，一站贯通下载、多引擎语音识别、双语义翻译、MFA 声学对轴、双语审校与 HDR 安全硬压。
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
    <a href="#硬件与系统适配"><img alt="Platforms" src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-475569?style=flat-square" /></a>
  </p>

  <p>
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><strong>下载 Windows 发行包</strong></a> &nbsp;&middot;&nbsp;
    <a href="#快速开始">快速开始</a> &nbsp;&middot;&nbsp;
    <a href="#桌面工作台">桌面工作台</a> &nbsp;&middot;&nbsp;
    <a href="#系统架构与设计">系统架构</a> &nbsp;&middot;&nbsp;
    <a href="#硬件与系统适配">硬件适配</a> &nbsp;&middot;&nbsp;
    <a href="#参考手册与常见问题">文档与 FAQ</a>
  </p>
</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-deck-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-deck-light.png" />
    <img alt="SubFlow Parakeet 原生桌面工作台" src="docs/images/workbench-deck-light.png" width="100%" />
  </picture>
  <sub>基于 PySide6 (Qt Quick Direct3D 11) 原生构建 &mdash; 7 阶段实时进度、队列编排、引擎遥测，以及随系统自动切换的浅色 / 深色外观。</sub>
</p>

---

## 核心亮点

- **JSON-First 唯一主源**：原始听录 `.json` 只读不可变，所有翻译、断句、对轴、校对与 ASS 导出均围绕 `.beautified.json` 原子演进。
- **防伤词多引擎听录**：默认采用 **Parakeet TDT ONNX**（Silero VAD + 100ms RMS 能量谷底切窗，英文路由 `v2`、25 语种路由 `v3`，无独显自动 `int8`），并支持 **Qwen3-ASR** 与 **WhisperX** 自动回退。
- **双语义翻译与双门禁**：支持 **AI Harness 沙盒**（`antigravity` / `codex` / `deepseek` 自主完成联网 `glossary` 查证、审阅、翻译、断句与 `inspect-frame` 帧核查）与 **直连 LLM API**（两阶段翻译 + 外置 `split_prompt.md` 独立断句 + Tavily 联网 `glossary`）。
- **词级声学对轴与成片质检**：支持翻译后窗口化 **MFA** 声学对轴、受保护中文字幕标点清洗（自动保护 URL / 版本号 / 小数 / 缩写）、4:3 复古封面去黑边、HDR10/HLG 203-nit 安全硬压及独立 `proofread` 纯译文校对。
- **原生桌面端与零命令行安装**：Windows 发行包内置约 70 KB 原生启动器 `SubFlowParakeet.exe`，首次运行直接弹出高 DPI 图形化安装向导；桌面端支持 DWM 标题栏同步、任务栏实时进度与 `Ctrl + = / - / 0` 矢量缩放。
- **跨设备自适应与稳定调度**：自动探测 CUDA 12.1–12.8 / Apple MPS / CPU / NVENC 并匹配安装档位；`batch` 模式按 `max(1, (os.cpu_count() or 1) // 4)` 自动分配并发，支持断点续跑与两段式 `Ctrl+C` 进程树清理。

---

## 快速开始

### Windows 图形化安装（推荐）

1. 前往 [Releases](https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest) 下载 `SubFlow-Parakeet-v3.0.0-windows.zip` 并解压到任意英文目录（例如 `D:\Tools\SubFlow-Parakeet`）。
2. 双击根目录 **`SubFlowParakeet.exe`**，在图形化安装向导中确认硬件画像、档位与国内镜像后点击 **「开始一键安装」**，装完即刻进入工作台。
3. 在工作台 **「设置」** 中填入 LLM API Key（`providers.json`），或将 `SEMANTIC_BACKEND` 切换为 `harness` 配合本机已登录的 `agy` / `codex` / `dsh` CLI 运行。

### 从源码安装（Windows / Linux / macOS）

```powershell
# Windows (PowerShell 7，或直接双击根目录 install.bat)
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
.\scripts\setup.ps1 -Profile recommended -Mirror cn
```

```bash
# Linux / macOS（自动适配 brew / apt / dnf / pacman 与 CUDA / MPS / CPU）
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
chmod +x scripts/setup.sh scripts/update.sh
./scripts/setup.sh --profile recommended --mirror cn
```

> [!TIP]
> 无独显或轻薄本可将档位改为 `lite`（约 600 MB，自动跳过 4 GB CUDA PyTorch 并启用 Parakeet ONNX `int8`）；日常更新运行 [update.bat](update.bat) 或 `./scripts/update.sh`，增量补全 `.env` 新键且绝不覆盖已有配置。

### 常用起跑命令

```bash
subtitle-translation gui                                              # 启动原生桌面工作台
subtitle-translation doctor                                           # 输出硬件、工具链与配置体检
subtitle-translation pipeline "https://example.com/watch?v=demo"      # 单视频全流程制作
subtitle-translation batch "URL1" "URL2" --report "batch-result.json" # 批量队列执行与报告导出
```

---

## 桌面工作台

除主制作台外，工作台内置双语审校与 GPU 实时 ASS 样式工坊，所有截图均支持浅色 / 深色自动切换：

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-monitor-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-monitor.png" />
        <img alt="双语字幕原地审校" src="docs/images/workbench-monitor.png" width="100%" />
      </picture>
      <strong>双语字幕原地审校</strong><br />
      <sub>按精确 / 粗轴 / 兜底筛选，双击时间轴联动 <code>mpv</code> 起播，原地修稿并无损重导 ASS</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-ass-studio-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-ass-studio.png" />
        <img alt="GPU 实时 ASS 样式工坊" src="docs/images/workbench-ass-studio.png" width="100%" />
      </picture>
      <strong>GPU 实时 ASS 样式工坊</strong><br />
      <sub>16:9 暗景 / 亮景 / 彩底实时预览，所见即所得调整字号、描边、护眼底框与风格预设</sub>
    </td>
  </tr>
</table>

---

## 系统架构与设计

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/architecture-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="assets/architecture-light.svg" />
    <img alt="SubFlow Parakeet 端到端 JSON-First 流水线架构" src="assets/architecture-light.svg" width="100%" />
  </picture>
</p>

### 与常见字幕脚本流程的差异

| 维度 | 传统 SRT 脚本拼接流程 | SubFlow Parakeet |
| --- | --- | --- |
| **字幕主源** | 纯文本 SRT 反复覆盖，容易丢失词轴与校对记录 | 结构化 `.json` 唯一主源，原始听录只读不可变 |
| **语音识别** | 长音频整段直推 Whisper，易产生幻觉或切断单词 | Parakeet ONNX + VAD/RMS 谷底切窗，无独显自动 `int8` |
| **翻译与断句** | 单轮直译，术语前后不一致，长句断行割裂 | AI Harness 沙盒双门禁 / API 两阶段翻译 + 独立断句 |
| **时间轴精度** | 依赖粗句级时间戳，换气或切镜位置漂移 | 翻译后窗口化 MFA 词级强制对轴 + 场景切点检测 |
| **审校与交付** | 外部文本改轴、命令行盲压、HDR 字幕过曝刺眼 | 原生桌面原地审校、`mpv` 联动、实时 ASS 工坊与 203-nit HDR 硬压 |

---

## 硬件与系统适配

安装脚本与 `subtitle-translation doctor` 通过 [hardware.py](core/subtitle_translation/hardware.py) 自动识别当前设备并写入最优运行时与 `.env` 初始值：

| 设备类型 | 探测后端 | 推荐档位 | 默认加速方案 |
| --- | --- | --- | --- |
| Windows / Linux（NVIDIA RTX 50 Blackwell） | `cuda128` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu128` + NVENC |
| Windows / Linux（NVIDIA RTX 20 / 30 / 40，CUDA 12.4–12.7） | `cuda124` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu124` + NVENC |
| Windows / Linux（NVIDIA CUDA 12.1–12.3） | `cuda121` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu121` + NVENC |
| macOS（Apple Silicon M1 / M2 / M3 / M4） | `mps` | `recommended` / `lite` | Parakeet ONNX CPU `int8` + PyTorch MPS + VideoToolbox |
| Windows / Linux（AMD / Intel 核显或纯 CPU） | `cpu` | `lite`（约 600 MB） | Parakeet ONNX CPU `int8`（免装 4 GB CUDA PyTorch） |
| Linux 无头服务器 / WSL | `cuda*` / `cpu` | `headless` | CLI + Web 后台（跳过 PySide6 桌面依赖） |

---

## 参考手册与常见问题

<details>
<summary><strong>Windows 原生启动器维护参数（SubFlowParakeet.exe）</strong></summary>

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
<summary><strong>完整 CLI 子命令参考（subtitle-translation）</strong></summary>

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
<summary><strong>常见问题（FAQ）</strong></summary>

- **没有 NVIDIA 独立显卡能运行吗？**
  可以。安装器自动识别为 `cpu` / `mps` 并推荐 `lite` 档位（约 600 MB），启用 Parakeet ONNX `int8` 量化模型，无需下载 4 GB CUDA PyTorch。
- **AI Harness 模式与直连 LLM API 模式怎么选？**
  直连 API 模式（`SEMANTIC_BACKEND=api`，默认）填入任意 OpenAI 兼容 / DeepSeek / Gemini API Key 即可开箱使用；AI Harness 模式（`SEMANTIC_BACKEND=harness`）调用本机已登录的 `agy` / `codex` / `dsh` 在隔离沙盒中自主完成术语查证、审阅、翻译、断句与帧核查。
- **必须安装 MFA 声学对轴吗？**
  不是必须。英文源文开启 `MFA_ENABLED=1` 可获得词级强制声学对轴；关闭时（`MFA_ENABLED=0`）直接使用 Parakeet 原生词级时间戳，同样完整输出双语字幕。
- **支持哪些源语言？**
  Parakeet TDT 自动对英文路由 `v2`、对 25 种欧洲语言路由 `v3`；中日韩等语种可切换至 `Qwen3-ASR` 或 `WhisperX`。
- **如何从本地开发仓导出零泄漏的开源发行包？**
  执行 `.\scripts\export_oss_release.ps1 -InitGit`，自动执行密钥与路径审计并生成干净公开仓、`source.zip`、`windows.zip` 与 `SHA256SUMS.txt`。

</details>

---

## 项目结构与文档

```text
SubFlow-Parakeet/
├── assets/                   # 应用图标与自适应浅色 / 深色横幅与架构图
├── core/
│   ├── subtitle_translation/ # 流水线、硬件自探、ASR/MFA 桥接、AI Harness 与 Qt Quick 工作台
│   ├── translate_srt.py      # 翻译、断句、对轴与字幕导出主引擎
│   └── whisper_worker.py     # WhisperX 独立隔离工作进程
├── docs/                     # CLI/环境变量、桌面维护、日志排查与 MFA 文档
├── scripts/                  # 跨平台安装/更新脚本、原生启动器源码与零泄漏发行导出器
└── tests/                    # 跨平台自动化单元测试套件
```

| 文档 | 说明 |
| --- | --- |
| [docs/cli-and-env.md](docs/cli-and-env.md) | 全量 CLI 子命令参数与 `.env` 环境变量参考 |
| [docs/desktop-maintenance.md](docs/desktop-maintenance.md) | 桌面端封装结构、维护接口、崩溃恢复与诊断排查手册 |
| [docs/logging.md](docs/logging.md) | 结构化运行日志格式、阶段进度解析与排障方法 |
| [docs/mfa-installation-preferences.md](docs/mfa-installation-preferences.md) | MFA 声学对轴安装偏好与常见问题 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 开发环境搭建、测试规范与贡献流程 |
| [SECURITY.md](SECURITY.md) | 隐私隔离边界与安全漏洞报告机制 |
| [CHANGELOG.md](CHANGELOG.md) | 版本发布与演进记录 |

> [!IMPORTANT]
> 本仓库通过 `.gitignore` 与自动化审计门禁隔离全部敏感文件（`.env`、`providers.json`、`cookies.txt`、`tavily_domains.json`、`asr_runtime.json`、自定义提示词、日志与媒体文件），公开代码与脱敏诊断包均严禁包含任何密钥或本机路径。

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

## 参与贡献与开源协议

欢迎通过 Issue 提交问题反馈或功能建议，提交流程与测试要求详见 [CONTRIBUTING.md](CONTRIBUTING.md)。

本项目遵循 **GNU General Public License v3.0 (GPL-3.0)** 协议开源，详见 [LICENSE](LICENSE)。

致谢以下开源项目与基础生态：
- 上游 JSON-first 字幕流水线架构：[Subtitle-translation](LICENSE)
- 语音识别与声学对轴：[NVIDIA Parakeet TDT](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2)、[onnx-asr](https://github.com/istupakov/onnx-asr)、[WhisperX](https://github.com/m-bain/whisperX)、[Montreal Forced Aligner (MFA)](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner)
- 桌面与媒体基础设施：[PySide6](https://doc.qt.io/qtforpython-6/)、[yt-dlp](https://github.com/yt-dlp/yt-dlp)、[FFmpeg](https://ffmpeg.org/)、[mpv](https://mpv.io/)、[uv](https://github.com/astral-sh/uv)
