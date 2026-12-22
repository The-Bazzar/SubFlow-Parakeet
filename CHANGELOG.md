# Changelog

All notable changes to **SubFlow Parakeet（烤肉工作台）** are documented in this file.

## [4.0.0] - 2026-12-22

### Added
- **下一代桌面工作台 v4（Tauri 2 WebView2 + React 19 + Tailwind CSS v4 + CodeMirror 6 + FastAPI）**：
  - 采用 **Tauri 2 原生 Rust 轻壳**（~10–15 MB 便携 `.exe` + 面向当前用户的 NSIS 安装器，空闲内存 ~45 MB）与解耦的本地回环 **FastAPI + WebSocket** 守护进程，前后端通过统一 `PlatformBridge` 隔离，保留完整维护与扩展接口。
  - **NLE 专业级音频波形时间轴**：后端按视频总时长自适应提取高达 48,000 点高精度语音峰值（NumPy 向量化 + 磁盘缓存）；前端改为绝对时间比例缩放（`px/s`，最高 `400 px/s`），内置 `概览 / 标准 / 精调` 预设、全片全景导航条（Minimap）与起止轴精确微调栏（`±0.1s` / `Shift±0.05s` / 播放头吸附 / 聚焦微调），彻底解决长视频密集字幕调轴难题。
  - **内嵌视频预览与 `.mkv` 深跳续流**：支持原生 MP4/WebM Range 206 流与 `.mkv` 实时 FFmpeg fMP4 转码预览、双语字幕实时叠加与跨小时精准深跳。
  - **字幕质检（QC）与 Aegisub 快捷听校**：每条字幕实时计算时长与 CPS 读速，自动标记「轴重叠 / 缺译文 / 过短 / 过长 / 超速」并提供「质检」一键筛选；新增 `S` 单句试听、`L` 单句循环、`[` / `]`（及 `Alt+[` / `Alt+]`）起止点吸附播放头、`Alt+←/→/↑/↓` 键盘快速审校。
  - **两栏设置中心与全局检索（Linear / VS Code 风格）**：重构为左侧分组目录 + `Ctrl+F` 跨分区全局搜索（同时检索界面设置项与全量 `.env` 键名）；`.env` 表单支持左侧差异蓝条标记、一键「恢复默认」、「已自定义」筛选与吸底悬浮保存条；新增本机已装字体 + 内置免费商用字体的双源排版系统。
  - **工作区项目管理增强**：支持按最近修改 / 名称排序、「全部 / 待成片 / 已硬压」状态筛选、视频格式体积元信息以及右键 / `...` 快捷菜单（打开目录 / mpv 播放 / 独立校对 / 字幕硬压）。
  - **附属文件与词表工作室**：集成 CodeMirror 6（中文搜索面板、词表/提示词对照示例分屏）与 Markdown 成品预览（含目录浮层与时间戳联动跳播）。
- **Tauri 2 一键开发与封装脚本**：新增 `scripts/dev_v4.ps1`（默认 Tauri 2 热重载，支持 `-Shell electron` 与 `-Prod`）与 `scripts/build_v4_tauri.ps1`（自动校验前端类型与单测、打包 `dist/SubFlowParakeet-v4.exe` 与 NSIS 安装器并输出 SHA-256）。

### Changed
- **ASS 字幕样式工坊**：重构为粘性双栏布局（左侧 16:9 预览随滚动常驻），修复超大字号在预览画布溢出裁切问题（模拟 libass 安全边距自动换行），补齐 5 组预设卡片布局与悬浮保存条。
- **维护与关于信息同步**：版本号升级至 `4.0.0`，运行时信息按实际壳层（Tauri 2 WebView2 / Electron / Web）与 FastAPI / Python 版本准确展示，同时完整保留 v3（PySide6）CLI 与维护入口兼容。

## [3.0.0] - 2026-12-18

### Added
- **原生桌面工作台（PySide6 Qt Quick Direct3D 11）**：高刷 165Hz 动画、Windows 11 DWM 标题栏融色、任务栏实时进度条、高分屏矢量缩放、双语字幕审校、GPU 实时 ASS 样式工坊、工具链版本管理器与一键脱敏诊断包。
- **轻量原生 Windows 启动器 (`dist/SubFlowParakeet.exe`)**：原生 Win64 封装，注册 Windows `AppUserModelID`，支持 `--info` / `--doctor` / `--check` / `--reset-ui` / `--export-diag` 维护参数与首次缺失环境一键拉起安装向导。
- **全设备硬件自探引擎与 `subtitle-translation doctor`**：自动识别 NVIDIA RTX 50/40/30/20 CUDA 驱动版本（`cu128` / `cu124` / `cu121`）、Apple Silicon `MPS`、纯 CPU `int8` 轻量模式及 FFmpeg 硬件编码器。
- **跨平台分档一键安装与安全更新**：新增 Windows `install.bat` / `update.bat` 及跨平台 `scripts/setup.ps1` / `scripts/setup.sh` / `scripts/update.ps1` / `scripts/update.sh`，支持 `recommended` / `lite` / `full` / `headless` 四档安装与国内镜像源加速。
- **媒体与翻译质量增强**：多音轨原声智能挑选、快速降采样场景检测、HDR10/HLG 203-nit 安全字幕硬压、AI Harness 关键帧核查工具（`inspect-frame`）、受保护中文字幕标点清洗、4:3 视频封面自动去黑边。
- **工程质量与零泄漏发版门禁**：AST 代码健康棘轮（`scripts/check_code_health.py`）、文档路径巡检（`scripts/check_agents_md.py`）与一键零泄漏开源发布导出器（`scripts/export_oss_release.py`）。
