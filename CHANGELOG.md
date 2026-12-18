# Changelog

All notable changes to **SubFlow Parakeet（烤肉工作台）** are documented in this file.

## [3.0.0] - 2026-12-18

### Added
- **原生桌面工作台（PySide6 Qt Quick Direct3D 11）**：高刷 165Hz 动画、Windows 11 DWM 标题栏融色、任务栏实时进度条、高分屏矢量缩放、双语字幕审校、GPU 实时 ASS 样式工坊、工具链版本管理器与一键脱敏诊断包。
- **轻量原生 Windows 启动器 (`dist/SubFlowParakeet.exe`)**：48 KB 原生 Win64 封装，注册 Windows `AppUserModelID`，支持 `--info` / `--doctor` / `--check` / `--reset-ui` / `--export-diag` 维护参数与首次缺失环境一键拉起安装向导。
- **全设备硬件自探引擎与 `subtitle-translation doctor`**：自动识别 NVIDIA RTX 50/40/30/20 CUDA 驱动版本（`cu128` / `cu124` / `cu121`）、Apple Silicon `MPS`、纯 CPU `int8` 轻量模式及 FFmpeg 硬件编码器。
- **跨平台分档一键安装与安全更新**：新增 Windows `install.bat` / `update.bat` 及跨平台 `scripts/setup.ps1` / `scripts/setup.sh` / `scripts/update.ps1` / `scripts/update.sh`，支持 `recommended` / `lite` / `full` / `headless` 四档安装与国内镜像源加速。
- **媒体与翻译质量增强**：多音轨原声智能挑选、快速降采样场景检测、HDR10/HLG 203-nit 安全字幕硬压、AI Harness 关键帧核查工具（`inspect-frame`）、受保护中文字幕标点清洗、4:3 视频封面自动去黑边。
- **工程质量与零泄漏发版门禁**：AST 代码健康棘轮（`scripts/check_code_health.py`）、文档路径巡检（`scripts/check_agents_md.py`）与一键零泄漏开源发布导出器（`scripts/export_oss_release.py`）。
