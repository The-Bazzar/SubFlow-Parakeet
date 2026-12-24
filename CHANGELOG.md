# Changelog

All notable changes to **SubFlow Parakeet（烤肉工作台）** are documented in this file.

## [4.1.1] - 2026-12-24

### Fixed
- **Antigravity (`agy`) Windows 沙盒首次调用 `python.exe` 拒绝访问**：
  - 将会话权限配置 `agy_settings.json` 迁移至 `agy` 官方权限语法（精确目录 `write_file(<job_dir>/out)` + `command(regex:...)`），移除已废弃的 `write_file(.../**)`、`edit_file(...)` 与 `run_command(...)` 规则，彻底消除 `permission_grant_store` 告警。
  - 动态只读挂载（`read_file(...)`）`.venv`、`pyvenv.cfg` 指向的底层 Python 运行时目录（如 `uv/python/...`）、源码包目录、FFmpeg 目录及当前绑定视频，确保 `commit-review`、`verify-bundle`、`inspect-frame` 在 Windows 沙盒内首次调用即成功，不再白白触发一次 `拒绝访问` 重试。

## [4.1.0] - 2026-12-24

### Added
- **AI Harness 全阶段断点续传与网络假死自救**：
  - 实时落盘会话检查点 `work/session_state.json`，即便在 Phase 1 联网考据阶段断网或被中断，重跑时自动使用原会话（`agy --resume` / `codex exec resume` / `dsh --session-id`）接续工作，远程会话失效时自动平滑回退新会话。
  - 新增 **30 秒活性心跳与断流透传**（`[Heartbeat]` / `[Network]` / `[Stream]`）：深度思考或代理波动重连期间不再黑屏静默，实时同步至进度条与运行日志。
  - 新增 **网络假死看门狗**（`HARNESS_STALL_TIMEOUT`，默认 360 秒，`0` 可关闭）：进程连续无输出且内部日志无推进时自动终止僵死连接并在同任务内自动续跑（最多 2 次）。
- **三家 Harness 模型与推理强度彻底隔离**：
  - 新增分引擎独立配置 `AGY_MODEL` / `CODEX_MODEL` / `DSH_MODEL` 与 `AGY_EFFORT` / `CODEX_EFFORT` / `DSH_EFFORT`，并拦截旧共享键 `HARNESS_MODEL` / `HARNESS_EFFORT` 的跨厂商串台。
  - 新增 `agy` 模型与 `--effort` 冲突自动防呆（内置档位模型与 Orchestrator 模型自动跳过 `--effort`，设置页同步锁定并提示）。
- **高质量中文本位提示词与质检规则**：
  - 提示词补齐虚词/连词真实逻辑映射、具象画面自检、补全汉语悬空省略、严控破折号 `——`、核心标题/双关多候选择优与校对阶段反锚定重写规则。
  - `HARNESS_SENTENCE_PART_SIZE` 兜底默认值统一调整为 `40`，并增加多片周期复读核心规则与破折号滥用质检告警。

### Fixed
- **口语分句器修复专名数字拆断**：新增 `SpokenTranscriptSegmenter`，杜绝 `Half-Life 3`、`Windows 11` 等名称末尾数字被 `pySBD` 误拆至下一句。
- **MKV 字幕点击试听与单句跳转**：修复点击字幕行跳转错位与 MKV 片段无法起播问题，增强无声轨道兼容性与单句循环体验。
- **桌面工作台可靠性与交互细节修复**：
  - 修复日志中残留控制字符（如 `\x07` 响铃符导致 `0002026-...` 乱码）与 OSC 转义污染；
  - 修复 Windows 无控制台窗口下「停止任务」偶发挂死（5 秒后自动升级终止进程树，按钮在停止中切换为红色「强制终止」）；
  - 修复任务记录未回填 `output_dir` 导致「去审校」与「打开任务目录」无法直达对应视频项目；
  - 修复 WebSocket 重连后未自动补拉最新进度与日志；标题栏版本徽章改为动态读取当前版本号。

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

- **AI 助手原生接入**：新增根目录 `llms.txt` 与标准 Agent Skill `skills/subflow-parakeet/SKILL.md`，支持主流 AI 编程助手直接完成硬件探测、安装、配置与排障。
- **本地守护进程安全加固**：新增跨平台工作区路径守卫 `path_guard.py`（兼容 Windows 8.3 短路径与 macOS `/private` 软链映射），清理 API 异常与日志注入风险，CodeQL 零告警通过。

### Changed
- **ASS 字幕样式工坊**：重构为 16:9 暗场 / 亮场 / 分屏 / 网格实时监视器与 90% 标题安全区，配套 Radix 精密滑块与 5 组可视化成片预设卡片。
- **全面退役 v3（PySide6/QML）前端**：移除旧版 Qt/QML 代码、C# 启动器与 `PySide6` 依赖（依赖体积缩减约 250 MB）；`setup` / `update` / `doctor` / `gui` 与发行包全面切换至 v4，同时自动兼容读取旧版 `qt-desktop/settings.json` 用户偏好。

## [3.0.0] - 2026-12-18

### Added
- **原生桌面工作台（PySide6 Qt Quick Direct3D 11）**：高刷 165Hz 动画、Windows 11 DWM 标题栏融色、任务栏实时进度条、高分屏矢量缩放、双语字幕审校、GPU 实时 ASS 样式工坊、工具链版本管理器与一键脱敏诊断包。
- **轻量原生 Windows 启动器 (`dist/SubFlowParakeet.exe`)**：原生 Win64 封装，注册 Windows `AppUserModelID`，支持 `--info` / `--doctor` / `--check` / `--reset-ui` / `--export-diag` 维护参数与首次缺失环境一键拉起安装向导。
- **全设备硬件自探引擎与 `subtitle-translation doctor`**：自动识别 NVIDIA RTX 50/40/30/20 CUDA 驱动版本（`cu128` / `cu124` / `cu121`）、Apple Silicon `MPS`、纯 CPU `int8` 轻量模式及 FFmpeg 硬件编码器。
- **跨平台分档一键安装与安全更新**：新增 Windows `install.bat` / `update.bat` 及跨平台 `scripts/setup.ps1` / `scripts/setup.sh` / `scripts/update.ps1` / `scripts/update.sh`，支持 `recommended` / `lite` / `full` / `headless` 四档安装与国内镜像源加速。
- **媒体与翻译质量增强**：多音轨原声智能挑选、快速降采样场景检测、HDR10/HLG 203-nit 安全字幕硬压、AI Harness 关键帧核查工具（`inspect-frame`）、受保护中文字幕标点清洗、4:3 视频封面自动去黑边。
- **工程质量与零泄漏发版门禁**：AST 代码健康棘轮（`scripts/check_code_health.py`）、文档路径巡检（`scripts/check_agents_md.py`）与一键零泄漏开源发布导出器（`scripts/export_oss_release.py`）。
