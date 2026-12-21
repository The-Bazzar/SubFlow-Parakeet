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
    以结构化 <code>.json</code> 为唯一主字幕源，贯通下载、稳轴转码、多引擎语音识别、双语义翻译、MFA 强制声学对轴、双语审校与 HDR 安全硬压。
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
    <a href="https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest"><strong>下载 Windows 发行包</strong></a> &nbsp;&middot;&nbsp;
    <a href="#界面预览">界面预览</a> &nbsp;&middot;&nbsp;
    <a href="#核心能力">核心能力</a> &nbsp;&middot;&nbsp;
    <a href="#架构对比">架构对比</a> &nbsp;&middot;&nbsp;
    <a href="#流水线架构">流水线架构</a> &nbsp;&middot;&nbsp;
    <a href="#快速开始">快速开始</a> &nbsp;&middot;&nbsp;
    <a href="#常见问题与参考">参考与 FAQ</a>
  </p>
</div>

---

## 界面预览

工作台采用 **PySide6 (Qt Quick Direct3D 11)** 原生渲染，无浏览器套壳与前端构建依赖；以下全部界面预览均随 GitHub 浅色 / 深色主题自动切换。

<div align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-deck-dark.png" />
    <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-deck-light.png" />
    <img alt="SubFlow Parakeet 制作台" src="docs/images/workbench-deck-light.png" width="100%" />
  </picture>
  <p><sub><strong>制作台</strong> &mdash; 7 阶段实时进度追踪、队列调度、硬件与引擎状态遥测，以及自适应浅色 / 深色外观</sub></p>
</div>

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-monitor-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-monitor.png" />
        <img alt="双语字幕审校视图" src="docs/images/workbench-monitor.png" width="100%" />
      </picture>
      <br />
      <strong>双语字幕原地审校</strong><br />
      <sub>按精确 / 粗轴 / 兜底筛选，双击时间轴联动 <code>mpv</code> 起播，原地修稿并无损重导 ASS</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-ass-studio-dark.png" />
        <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-ass-studio.png" />
        <img alt="ASS 样式工坊视图" src="docs/images/workbench-ass-studio.png" width="100%" />
      </picture>
      <br />
      <strong>GPU 实时 ASS 样式工坊</strong><br />
      <sub>16:9 暗景 / 亮景 / 彩底实时预览，支持字体排版、描边阴影、半透明护眼底框与风格预设</sub>
    </td>
  </tr>
</table>

---

## 核心能力

<table>
  <tr>
    <td width="50%" valign="top">
      <strong>原生桌面工作台与图形化安装</strong>
      <ul>
        <li>Qt Quick Direct3D 11 原生渲染，同步 Windows 11 DWM 标题栏、任务栏实时进度与系统托盘。</li>
        <li>支持高分屏矢量缩放（<code>Ctrl + = / - / 0</code>）与一键脱敏诊断包导出。</li>
        <li>约 70 KB 原生启动器 <code>SubFlowParakeet.exe</code> 内嵌 DPI 感知图形化安装向导，首次运行免命令行一键建环境。</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <strong>多引擎语音识别与防伤词切窗</strong>
      <ul>
        <li>默认主力 <strong>Parakeet TDT ONNX</strong>：Silero VAD + 100ms RMS 能量谷底两级防伤词切窗。</li>
        <li>英文自动路由 <code>v2</code>、25 种欧洲语言路由 <code>v3</code>；无独显机器自动启用 <code>int8</code> 量化。</li>
        <li>支持 <strong>Qwen3-ASR</strong>（中日韩多语种）与 <strong>WhisperX</strong> 回退；原始听录 <code>.json</code> 永不覆盖。</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>双语义翻译与确定性双门禁</strong>
      <ul>
        <li><strong>AI Harness 模式</strong>（<code>SEMANTIC_BACKEND=harness</code>）：支持 <code>antigravity</code> / <code>codex</code> / <code>deepseek</code>，沙盒内自主完成联网 <code>glossary</code> 查证、审阅、整句翻译、断句与 <code>inspect-frame</code> 帧核查。</li>
        <li><strong>直连 LLM API 模式</strong>（<code>SEMANTIC_BACKEND=api</code>，默认）：两阶段翻译与外置 <code>split_prompt.md</code> 独立断句，集成 Tavily 联网 <code>glossary</code> 与可选 Chroma 检索。</li>
        <li>全部译文经本地确定性双门禁校验后回流主档。</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <strong>窗口化 MFA 对轴与成片质检</strong>
      <ul>
        <li>英文源文支持翻译后窗口化 <strong>Montreal Forced Aligner (MFA)</strong> 声学对轴（<code>MFA_ENABLED=1</code>），亦可直接使用 Parakeet 原生词轴。</li>
        <li>内置受保护中文标点清洗（<code>ZH_PUNCTUATION_NORMALIZE=1</code>），自动保护 URL、版本号、小数与英文缩写。</li>
        <li>支持 4:3 复古封面去黑边、HDR10/HLG 203-nit 防过曝硬压与独立 <code>proofread</code> 纯译文校对。</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <strong>跨设备硬件自探与档位适配</strong>
      <ul>
        <li><a href="core/subtitle_translation/hardware.py">hardware.py</a> 自动识别 OS、CPU 架构、GPU 型号、驱动最高 CUDA 版本与硬件编码器。</li>
        <li>自动选择 <code>recommended</code> / <code>lite</code> / <code>full</code> / <code>headless</code> 依赖组合，纯 CPU 轻薄本跳过 4 GB CUDA PyTorch。</li>
        <li>全平台安装与更新脚本内置国内镜像加速与增量 <code>.env</code> 键补全。</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <strong>并发调度、断点续跑与维护接口</strong>
      <ul>
        <li><code>batch</code> 模式按 <code>max(1, (os.cpu_count() or 1) // 4)</code> 自动分配并发配额，并输出结构化任务报告。</li>
        <li>全流水线支持断点恢复与两段式 <code>Ctrl+C</code>（首次温和停止，再次清理整棵进程树）。</li>
        <li>提供 <code>--info</code> / <code>--doctor</code> / <code>--check</code> / <code>--reset-ui</code> / <code>--export-diag</code> 完整维护接口。</li>
      </ul>
    </td>
  </tr>
</table>

---

## 架构对比

| 环节 | 常见传统字幕脚本流程 | SubFlow Parakeet |
| --- | --- | --- |
| **字幕主源** | 纯文本 SRT 反复覆盖，容易丢词轴与审校痕迹 | 结构化 `.json` 唯一主源，原始听录只读不可变 |
| **语音听录** | 整段音频直推 Whisper，长句易幻觉或切断单词 | Parakeet ONNX + VAD/RMS 谷底切窗，无独显自动 `int8` |
| **翻译断句** | 单轮直译，术语前后漂移，长难句断句割裂 | AI Harness 沙盒双门禁 / API 两阶段翻译 + 独立断句 |
| **时间轴精度** | 依赖粗切句时间，换气、快语速或切镜易偏移 | 翻译后窗口化 MFA 词级声学对轴 + 场景切点检测 |
| **交付与审校** | 外部文本改轴、命令行盲压、HDR 字幕过曝刺眼 | 原生桌面原地双语审校、`mpv` 联动、实时 ASS 工坊与 HDR 203-nit 压制 |

---

## 流水线架构

```mermaid
flowchart TB
    subgraph S1["1. 采集与多引擎语音识别"]
        direction LR
        A["视频链接 / 本地媒体"] --> B["下载与稳轴转码<br/>yt-dlp + FFmpeg"]
        B --> C["多引擎语音识别<br/>Parakeet ONNX · Qwen3-ASR · WhisperX"]
        C --> D[("只读原始听录 .json")]
    end

    subgraph S2["2. 双语义翻译与确定性门禁"]
        direction LR
        E{"语义后端"}
        E -->|"harness"| F["AI Harness 隔离沙盒<br/>glossary · 审阅 · 翻译 · 断句 · 帧核查"]
        E -->|"api (默认)"| G["直连 LLM API<br/>Tavily glossary · 两阶段翻译与断句"]
        F --> H["本地确定性双门禁校验"]
        G --> H
    end

    subgraph S3["3. 声学对轴、审校与成片交付"]
        direction LR
        I["窗口化 MFA 声学对轴<br/>与场景切换检测"] --> J[("审校主档 .beautified.json")]
        J --> K["桌面原地双语审校<br/>与 16:9 ASS 样式工坊"]
        K --> L["双语 ASS 导出<br/>/ HDR 203-nit 安全硬压"]
    end

    D --> E
    H --> I
```

---

## 硬件与系统适配矩阵

运行安装脚本或 `subtitle-translation doctor` 时，系统自动识别设备能力并生成匹配的运行时与初始 `.env`：

| 设备类型 | 探测后端 | 推荐档位 | 默认加速方案 |
| --- | --- | --- | --- |
| Windows / Linux（NVIDIA RTX 50 Blackwell） | `cuda128` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu128` + NVENC |
| Windows / Linux（NVIDIA RTX 20 / 30 / 40，CUDA 12.4–12.7） | `cuda124` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu124` + NVENC |
| Windows / Linux（NVIDIA CUDA 12.1–12.3） | `cuda121` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu121` + NVENC |
| macOS（Apple Silicon M1 / M2 / M3 / M4） | `mps` | `recommended` / `lite` | Parakeet ONNX CPU `int8` + PyTorch MPS + VideoToolbox |
| Windows / Linux（AMD / Intel 核显或纯 CPU） | `cpu` | `lite`（约 600 MB） | Parakeet ONNX CPU `int8`（免装 4 GB CUDA PyTorch） |
| Linux 无头服务器 / WSL | `cuda*` / `cpu` | `headless` | CLI + Web 后台（跳过 PySide6 桌面依赖） |

---

## 快速开始

> [!TIP]
> Windows 用户推荐使用发行版自带的图形化安装向导（零命令行），国内网络环境下勾选「国内镜像加速」即可流畅完成全部依赖部署。

### 1. Windows 图形化一键安装（推荐）

1. 前往 [Releases](https://github.com/The-Bazzar/SubFlow-Parakeet/releases/latest) 下载 `SubFlow-Parakeet-v3.0.0-windows.zip`，解压至任意英文目录（例如 `D:\Tools\SubFlow-Parakeet`）。
2. 双击根目录的 **`SubFlowParakeet.exe`**，在自动弹出的图形化安装向导中确认硬件画像、档位（默认「推荐桌面全套」）与镜像源，点击 **「开始一键安装」**。
3. 安装完成后点击 **「立即启动烤肉工作台」**，进入 **「设置」** 页面配置 LLM API Key（`providers.json`）或切换 `SEMANTIC_BACKEND=harness`（配合已登录的 `agy` / `codex` / `dsh` CLI）。

### 2. Windows 源码克隆安装（命令行）

```powershell
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet

# 交互式向导（或直接双击根目录 install.bat）
.\scripts\setup.ps1

# 常用静默安装示例
.\scripts\setup.ps1 -Profile recommended -Mirror cn -NonInteractive   # 国内镜像推荐全套
.\scripts\setup.ps1 -Profile lite -Mirror cn -NonInteractive          # 无独显 / 轻薄本轻量版
.\scripts\setup.ps1 -Profile full -InstallMfa -InstallMpv             # 完整版（含 WhisperX + MFA + mpv）
```

### 3. Linux / macOS 安装

```bash
git clone https://github.com/The-Bazzar/SubFlow-Parakeet.git
cd SubFlow-Parakeet
chmod +x scripts/setup.sh scripts/update.sh

# 自动适配 brew / apt / dnf / pacman 与 CUDA / MPS / CPU
./scripts/setup.sh --profile recommended --mirror cn

# 启动桌面工作台或输出硬件与环境体检报告
subtitle-translation gui
subtitle-translation doctor
```

### 日常更新与修复

- **Windows**：双击根目录 [update.bat](update.bat) 或运行 `.\scripts\update.ps1`；随时运行 `.\SubFlowParakeet.exe --setup` 可重新切换安装档位或补装组件。
- **Linux / macOS**：执行 `./scripts/update.sh`。
- 更新过程仅在工作树干净时快进拉取，并增量补齐 `.env` 新增键，**绝不覆盖**已有密钥与偏好设置。

---

## 常见问题与参考

<details>
<summary><strong>Windows 原生启动器维护参数（SubFlowParakeet.exe）</strong></summary>

```powershell
.\SubFlowParakeet.exe --setup                 # 打开图形化安装 / 修复向导
.\SubFlowParakeet.exe --info                  # 输出版本、Git SHA、硬件画像与配置 / 日志路径
.\SubFlowParakeet.exe --doctor                # 输出硬件、工具链与 ASR / 翻译配置体检 JSON
.\SubFlowParakeet.exe --check                 # 无界面自检（PySide6 / QML / 代码健康 / 文档路径）
.\SubFlowParakeet.exe --reset-ui              # 重置窗口几何、缩放与主题（保留工作区与 .env）
.\SubFlowParakeet.exe --export-diag           # 导出脱敏诊断包（严禁包含 .env / cookies / 密钥）
.\SubFlowParakeet.exe --workspace "D:\Videos" # 临时指定本次启动的视频工作区
```

</details>

<details>
<summary><strong>CLI 常用子命令参考（subtitle-translation）</strong></summary>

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
  可以。安装器会自动识别为 `cpu` / `mps` 后端并推荐 `lite` 档位（约 600 MB），启用 Parakeet ONNX `int8` 量化模型，无需下载 4 GB CUDA PyTorch。
- **AI Harness 模式与直连 LLM API 模式有什么区别？**
  直连 API 模式（`SEMANTIC_BACKEND=api`，默认）只需在 `providers.json` 填入任意 OpenAI 兼容 / DeepSeek / Gemini API Key；AI Harness 模式（`SEMANTIC_BACKEND=harness`）调用本机已登录的 `agy` / `codex` / `dsh` 代理在隔离沙盒中自主完成术语检索、整句翻译、自然断句与关键帧核查。
- **必须安装 MFA 声学对轴吗？**
  不是必须。英文源文启用 `MFA_ENABLED=1` 可获得词级强制声学对轴；关闭 MFA（`MFA_ENABLED=0`）时流水线直接使用 Parakeet 原生词级时间戳，同样可完整输出双语字幕。
- **支持哪些源语言？**
  Parakeet TDT 自动对英文路由 `v2`、对 25 种欧洲语言路由 `v3`；中日韩等语种可切换至 `Qwen3-ASR` 或 `WhisperX`。
- **如何从本地开发仓导出零泄漏的开源发行包？**
  运行 `.\scripts\export_oss_release.ps1 -InitGit`，会自动执行密钥与本机路径审计并生成干净仓库、`source.zip`、`windows.zip` 与 `SHA256SUMS.txt`。

</details>

---

## 仓库结构与文档索引

```text
SubFlow-Parakeet/
├── assets/                   # 应用图标与自适应浅色 / 深色横幅
├── core/
│   ├── subtitle_translation/ # 核心流水线、硬件自探、ASR/MFA 桥接、AI Harness 与 Qt Quick 工作台
│   ├── translate_srt.py      # 翻译、断句、对轴与字幕导出主引擎
│   └── whisper_worker.py     # WhisperX 独立隔离工作进程
├── docs/                     # CLI/环境变量、桌面维护、日志排查与 MFA 文档
├── scripts/                  # 跨平台安装/更新脚本、原生启动器源码与零泄漏发行导出器
└── tests/                    # 跨平台自动化单元测试套件
```

| 文档 | 内容说明 |
| --- | --- |
| [docs/cli-and-env.md](docs/cli-and-env.md) | 全部 CLI 子命令参数与 `.env` 环境变量说明 |
| [docs/desktop-maintenance.md](docs/desktop-maintenance.md) | 桌面端封装结构、维护接口、崩溃恢复与诊断排查手册 |
| [docs/logging.md](docs/logging.md) | 结构化运行日志格式、阶段进度解析与排障方法 |
| [docs/mfa-installation-preferences.md](docs/mfa-installation-preferences.md) | MFA 声学对轴安装偏好与常见问题 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 本地开发、测试规范与提交流程 |
| [SECURITY.md](SECURITY.md) | 隐私隔离边界与安全漏洞报告规范 |
| [CHANGELOG.md](CHANGELOG.md) | 版本发布与演进记录 |

> [!IMPORTANT]
> 本仓库通过 `.gitignore` 与自动化零泄漏审计隔离全部本机配置与敏感数据（`.env`、`providers.json`、`cookies.txt`、`tavily_domains.json`、`asr_runtime.json`、自定义提示词、日志与媒体文件），公开代码与脱敏诊断包均严禁包含任何密钥或个人路径。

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

本项目基于 **GNU General Public License v3.0 (GPL-3.0)** 协议开源，详见 [LICENSE](LICENSE)。

致谢以下开源项目与基础生态：
- 上游 JSON-first 字幕流水线架构：[Subtitle-translation](LICENSE)
- 语音识别与声学对轴：[NVIDIA Parakeet TDT](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2)、[onnx-asr](https://github.com/istupakov/onnx-asr)、[WhisperX](https://github.com/m-bain/whisperX)、[Montreal Forced Aligner (MFA)](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner)
- 桌面与媒体基础设施：[PySide6](https://doc.qt.io/qtforpython-6/)、[yt-dlp](https://github.com/yt-dlp/yt-dlp)、[FFmpeg](https://ffmpeg.org/)、[mpv](https://mpv.io/)、[uv](https://github.com/astral-sh/uv)
