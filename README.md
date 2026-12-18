# SubFlow Parakeet

[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
[![Python 3.10-3.13](https://img.shields.io/badge/Python-3.10%20--%203.13-3776AB.svg)](pyproject.toml)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-lightgrey.svg)](#硬件与系统适配矩阵)

**SubFlow Parakeet（烤肉工作台）** 是一套跨平台、硬件自适应的视频字幕自动化制作工具链与原生桌面工作台。项目以结构化 `.json` 作为唯一主字幕源，完整覆盖视频下载、稳轴转码、多引擎语音识别（Parakeet TDT ONNX / Qwen3-ASR / WhisperX）、AI Harness 与直连 LLM API 双语义翻译、窗口化 MFA 精准声学对轴、交互式双语审校、ASS 样式可视化编辑以及 HDR 安全硬压。

---

## 核心特性

### 1. 原生桌面工作台
- 基于 **PySide6 (Qt Quick Direct3D 11)** 构建，无浏览器套壳与前端构建依赖，支持 Windows 11 DWM 标题栏同步、任务栏实时进度条、高分屏矢量缩放（`Ctrl + = / - / 0`）与系统托盘常驻。
- 内置多阶段实时进度面板、双语字幕原地审校（支持 `mpv` 双击时间轴定位起播）、GPU 实时预览 ASS 样式工坊、外部工具链版本管理以及一键脱敏诊断包导出。
- Windows 提供约 60 KB 的轻量原生启动器（`SubFlowParakeet.exe`），注册独立 `AppUserModelID`；**首次运行未检测到 `.venv` 时直接在窗口内打开图形化安装向导**（硬件自探、档位点选、国内镜像与快捷方式勾选、实时进度条与日志），装完即刻启动桌面工作台；日常维护可传入 `--setup` / `--doctor` / `--info` 等参数。

### 2. 多引擎语音识别与设备自适应
- **Parakeet TDT ONNX（默认主力）**：原生 ONNX Runtime 推理，采用两级防伤词切窗（Silero VAD 过滤静音 + 100ms RMS 能量谷底切分），英文自动路由 `v2`、25 种欧洲语言自动路由 `v3`；无独显或轻薄本自动启用 `int8` 量化。
- **Qwen3-ASR 与 WhisperX**：支持中日韩等多语种识别或自动回退 WhisperX。原始识别 `.json` 永不被覆盖，SRT 仅作为检查输出。

### 3. 双语义翻译工作流
- **AI Harness 模式（`SEMANTIC_BACKEND=harness`）**：支持 `antigravity`（`agy`）、`codex` 与 `deepseek`（`dsh`），在隔离沙盒中自主完成联网术语 `glossary` 查证、源文局部审阅、整句翻译、自然断句与视频简介/章节翻译，经本地确定性双门禁校验后回流，并支持关键帧视觉核查（`inspect-frame`）。
- **直连 LLM API 模式（`SEMANTIC_BACKEND=api`，默认）**：完整两阶段翻译（整句翻译后由外置 `split_prompt.md` 独立断句）、Tavily 联网 `glossary` 查证、可选 Chroma 术语检索与上下文窗口自动压缩。

### 4. 对轴、成片质量与并发调度
- **精准声学对轴**：英文源文支持翻译后窗口化 **MFA** 声学对轴（`MFA_ENABLED=1`）；亦可关闭 MFA 直接使用 Parakeet 原生词轴。
- **成片细节处理**：支持受保护的中文字幕标点清洗（`ZH_PUNCTUATION_NORMALIZE=1`，自动保护 URL、版本号、小数、命令行参数与英文缩写）、4:3 复古视频封面自动去黑边、HDR10/HLG 203-nit 亮度压制防过曝以及独立 `proofread` 纯译文校对。
- **资源调度与断点恢复**：Batch 批量模式按 `max(1, (os.cpu_count() or 1) // 4)` 自动计算并发配额，支持断点恢复与两次 `Ctrl+C`（首次温和停止，再次强杀进程树）。

---

## 硬件与系统适配矩阵

安装脚本通过 [core/subtitle_translation/hardware.py](core/subtitle_translation/hardware.py) 自动探测当前机器的操作系统、CPU 架构、GPU 型号、驱动最高支持 CUDA 版本及硬件编码器，并选择匹配的运行时与 `.env` 初始配置：

| 设备类型 | 探测后端 | 推荐安装档位 | 默认加速方案 |
| --- | --- | --- | --- |
| Windows / Linux（NVIDIA RTX 50 Blackwell） | `cuda128` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu128` + NVENC |
| Windows / Linux（NVIDIA RTX 20/30/40，CUDA 12.4–12.7） | `cuda124` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu124` + NVENC |
| Windows / Linux（NVIDIA CUDA 12.1–12.3） | `cuda121` | `recommended` / `full` | Parakeet ONNX CUDA + PyTorch `cu121` + NVENC |
| macOS（Apple Silicon M1 / M2 / M3 / M4） | `mps` | `recommended` / `lite` | Parakeet ONNX CPU `int8` + PyTorch MPS + VideoToolbox |
| Windows / Linux（AMD / Intel 核显或纯 CPU） | `cpu` | `lite`（约 600 MB） | Parakeet ONNX CPU `int8`（无需安装 4 GB CUDA PyTorch） |
| Linux 无头服务器 / WSL | `cuda*` / `cpu` | `headless` | CLI + Web 后台（跳过 PySide6 桌面依赖） |

---

## 安装与快速开始

### Windows 10 / 11

1. **推荐（图形化零命令行安装）**：到 Releases 下载 `SubFlow-Parakeet-v3.0.0-windows.zip` 解压，直接双击根目录的 **`SubFlowParakeet.exe`**，在图形化安装向导中确认档位与国内镜像后点击「开始一键安装」，完成后点击「立即启动烤肉工作台」即可。
2. **命令行 / 源码克隆方式**：若通过 `git clone` 获取源码，可直接双击根目录的 `install.bat`，或在 PowerShell 7 中执行：

   ```powershell
   # 交互式安装向导（直接回车采用默认推荐档位）
   .\scripts\setup.ps1

   # 非交互安装示例
   .\scripts\setup.ps1 -Profile recommended -Mirror cn -NonInteractive   # 国内镜像推荐全套
   .\scripts\setup.ps1 -Profile lite -Mirror cn -NonInteractive          # 轻薄本 / 无独显轻量版
   .\scripts\setup.ps1 -Profile full -InstallMfa -InstallMpv             # 完整版（含 WhisperX + MFA + mpv）
   ```

3. 启动后在桌面端「设置」页面填入 LLM API Key（`providers.json`），或将 `SEMANTIC_BACKEND` 设为 `harness` 配合已登录的 `agy` / `codex` / `dsh` CLI 运行。如需重新配置或切换安装档位，随时执行 `.\SubFlowParakeet.exe --setup`。

### Linux / macOS

```bash
chmod +x scripts/setup.sh scripts/update.sh

# 交互式安装（自动适配 brew / apt / dnf / pacman 与 CUDA / MPS / CPU）
./scripts/setup.sh

# 国内镜像 + 推荐档位静默安装
./scripts/setup.sh --profile recommended --mirror cn --non-interactive

# 启动桌面工作台或查看硬件与环境体检
subtitle-translation gui
subtitle-translation doctor
```

### 日常更新与环境体检

- **Windows 更新**：双击根目录 `update.bat` 或运行 `.\scripts\update.ps1`（工作树干净时自动 `git pull --ff-only`，增量补全 `.env` 新键且不覆盖已有配置，同步依赖并重新编译原生启动器）。
- **Linux / macOS 更新**：执行 `./scripts/update.sh`。
- **硬件与环境体检**：随时运行 `subtitle-translation doctor` 或 `.\dist\SubFlowParakeet.exe --doctor`。

---

## 维护接口与常用命令

### 原生桌面启动器维护参数

```powershell
.\SubFlowParakeet.exe --setup                 # 打开图形化安装/修复向导（可切换档位或补装组件）
.\SubFlowParakeet.exe --info                  # 输出版本、Git SHA、硬件画像与配置/日志路径
.\SubFlowParakeet.exe --doctor                # 输出硬件、工具链与 ASR/翻译配置体检 JSON
.\SubFlowParakeet.exe --check                 # 无界面自检（PySide6 / QML / 代码健康 / 文档路径）
.\SubFlowParakeet.exe --reset-ui              # 重置窗口几何、缩放与主题（保留工作区与 .env）
.\SubFlowParakeet.exe --export-diag           # 导出脱敏诊断包（严禁包含 .env / cookies / 密钥）
.\SubFlowParakeet.exe --workspace "D:\Videos" # 临时指定本次启动的视频工作区
```

### CLI 常用子命令

```text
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

---

## 相关文档

- [CLI 与环境配置说明](docs/cli-and-env.md)
- [桌面端封装与后期维护手册](docs/desktop-maintenance.md)
- [日志格式与排查说明](docs/logging.md)
- [MFA 安装偏好与说明](docs/mfa-installation-preferences.md)
- [参与贡献指南](CONTRIBUTING.md)
- [安全与隐私规范](SECURITY.md)
- [变更记录](CHANGELOG.md)

---

## 隐私隔离与发行打包

本仓库通过 `.gitignore` 与自动化审计门禁隔离全部本机敏感文件（`.env`、`providers.json`、`cookies.txt`、`tavily_domains.json`、`asr_runtime.json`、本地自定义提示词、日志与媒体文件）。如需从本地开发目录导出经过零泄漏校验的干净 Git 仓库与 Release 压缩包，可执行：

```powershell
.\scripts\export_oss_release.ps1 -InitGit
```

---

## 许可协议与致谢

本项目采用 **GNU General Public License v3.0 (GPL-3.0)** 开源，详见 [LICENSE](LICENSE)。

致谢以下开源项目与基础工具生态：
- 上游 JSON-first 字幕流水线项目 [Subtitle-translation](LICENSE)
- [NVIDIA Parakeet TDT](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) 与 [onnx-asr](https://github.com/istupakov/onnx-asr)
- [WhisperX](https://github.com/m-bain/whisperX) 与 [Montreal Forced Aligner (MFA)](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner)
- [PySide6](https://doc.qt.io/qtforpython-6/)、[yt-dlp](https://github.com/yt-dlp/yt-dlp)、[FFmpeg](https://ffmpeg.org/)、[mpv](https://mpv.io/)、[uv](https://github.com/astral-sh/uv)
