# Changelog

All notable changes to **SubFlow Parakeet（烤肉工作台）** are documented in this file.

## [6.0.0] - 2026-12-29

### Added
- **全新 Liquid Glass 桌面工作台架构与流畅动效体系**：
  - 彻底移除传统左侧边栏，升级为**完全居中对称三段液态玻璃顶栏导航岛**（`开始制作 | 字幕审校 | 工具箱`）+ 右侧独立圆形液态玻璃设置球；支持 `Liquid Glass / Frosted / Solid` 三档材质与自动/浅色/深色外观自适应。
  - **开始制作页双区聚焦架构**：上方为一体化 Spotlight 创建胶囊（`单个 / 批量` 滑动切换 + 渐进展开流程预览 + 批量多行手风琴抽屉），下方为常驻「最近任务」列表（原地手风琴展开 7 阶段进度条），点击「日志 / 遥测 / 控制台」从右侧平滑滑出全高液态玻璃控制台，支持像素级弹簧展宽全屏与缩小。
  - **全屏字幕审校与单栏阅读式设置中心**：字幕审校表独享 100% 宽度，项目画廊改为左侧按需滑出的液态玻璃抽屉；设置页改为顶部 7 分类弹簧滑动玻璃导航条 + 居中分组卡片 + 底部浮动保存条。
  - **自适应悬浮液态玻璃滚动条与弹性通知岛**：滚轮感知主题色点亮、直触膨胀拖拽与自动隐藏；右下角通知全面重构为半透明液态玻璃语义微光卡片，带弹性入场、悬停暂停的底部倒计时细线与内置右对齐关闭按钮。
  - **全新统一 v6 品牌视觉与 GitHub 门面**：以光学液态玻璃圆角方标（声波光柱 + 纪录片暖金双语字幕轨 + 微光青绿对轴光点）全面统一 Windows `.ico` / Tauri 图标 / 桌面顶栏徽标，同步焕新双主题 Hero Banner、架构图、1280×640 Social Preview、6 张全新 v6 实机截图及中英文档。
- **开源高性价比核心能力与多格式导出扩展**：
  - **共享确定性翻译质检器与成本估算**（`subtitle_qa.py`、`model_pricing.py`）：统一覆盖视觉宽度、复读退化、未译残留、数字守恒与 `glossary.md` 术语一致性检查；本地遥测面板新增离线名义 USD 费用估算与缓存命中节省统计。
  - **中文盘古空格 + 可选 OpenCC 简繁地域转换**（`zh_punctuation.py`）：受保护区域外自动补齐中英/数字盘古空格，新增可选 `ZH_VARIANT`（`tw`/`twp`/`hk`/`cn`）。
  - **MFA 口语展开与 alass 风格单调 DP Tier-2 对齐回退**（`aligned_transcript.py`、`windowed_mfa.py`）：大幅扩展缩写/技术词展开；当 `source_review` 局部改词导致严格连续匹配失败时自动触发 ≥70% 匹配度的单调 DP 锚点回退，不再轻易崩落整句粗轴。
  - **Aegisub TPP / Netflix 可选显示时序增强**（`display_timing.py`）：新增默认关闭的 `SUBTITLE_LEAD_IN_SECONDS`、`SUBTITLE_TARGET_CPS`、`SUBTITLE_MAX_DURATION_SECONDS`、`SUBTITLE_SCENE_SNAP_SECONDS` 环境变量。
  - **剪辑与协作多格式导出升级**（`subtitle_exporter.py`、`ExportSubtitleDialog.tsx`）：工作区导出同步应用显示时序平滑与中文标点规范，并新增 **FCPXML 1.9 可编辑标题轨**（DaVinci Resolve / Final Cut Pro）与 **CSV 双语 CPS 审校表**（共 7 种格式）。

### Performance
- **GPU 合成与 React 重渲染深度优化**：移除全屏 SVG `<feTurbulence>` 与冗余 4 层嵌套 `backdrop-filter`，将真实模糊收敛至悬浮交互层；任务列表阶段面板按需懒挂载（展开才渲染）、收窄高频 store 订阅、合并 WebSocket 80ms 进度批处理，并为字幕表拆出 `React.memo` 行组件与 `useDeferredValue` 搜索。
- **ASR 与 LLM 吞吐增强**：`asr/audio.py` 改用 NumPy 向量化 RMS 与全声道真混音下采样，Parakeet 新增逐窗进度上报；`llm_session.py` 复用持久 OpenAI 连接池、新增直连 API 缓存/思考 token 遥测、401/402/403/404 快速失败与轻量 `json_repair` 兜底。

### Fixed
- **安全与自举可靠性加固**：
  - 修复 Windows `open_external` 命令注入隐患（改用 Win32 原生 `ShellExecuteW` + 严格 HTTP(S) URL 校验，彻底淘汰 `cmd /C start`）；本地守护进程鉴权令牌改由 `SUBFLOW_DAEMON_TOKEN` 环境变量传递；拒绝 `Origin: null` 请求；`/api/tools/cookies-test` 接入本机路径安全校验。
  - 修复首次启动自举器（`bootstrap.rs`）提前写入 `bundle-manifest.json` 导致中断升级无法自愈的问题、`uv sync` Windows 4KB `stdout` 管道死锁风险，以及升级覆盖不清理旧版已删 `.py` 文件的问题。
- **核心音视频、HDR、对轴、批处理与桌面交互 P0 修复**：
  - 修复 `hdr_ass.py` 203-nit 亮度适配仅命中纯白 `#FFFFFF` 而跳过默认暖黄/浅灰模板样式、以及 UTF-8 BOM 解析失效的问题。
  - 修复 `pipeline --output` 视频路径串台、`mfa_pipeline.py` 多音轨未应用原声轨选择、`subtitle_export.py` 正文 `{` 未转义被 libass 吞字、`stage_burn.py` 附带封面流误重编码、`proofread.py` 重导丢失伴随视频 YCbCr/LayoutRes 元数据、`translate_cli.py` Harness 模式下 `PROOFREAD=1` 双重校对或无 Key 报错、`batch/scheduler.py` 单任务 `SystemExit` 掀翻整批、`rag_store.py` 校对 `top_k=1` 自我回声、以及守护进程停止竞态/历史裁剪泄漏/日志重复扫描/损坏 zip 异常。
  - 修复审校表保存时 `.join(" ")` 给中文整句插入多余空格且清空撤销栈的问题（保存后继续支持 `Ctrl+Z` 撤销）；修复多选/拖入多个本地视频被误投给 `batch` 导致报错的问题；`setup-asr` 按钮默认改为 `device: "auto"` 适配全平台硬件。

## [5.0.0] - 2026-12-28

### Added
- **开箱即用零 Python 安装器与首次启动图形化自举**：
  - Windows NSIS 安装程序（`SubFlow-Parakeet-5.0.0-x64-setup.exe`，约 28 MB）现内置精简核心代码、`pyproject.toml`、`uv.lock` 与 `uv.exe`（通过 `scripts/stage_bundled_runtime.py` + `tauri.conf.json` `resources/runtime` 打包）。
  - 新增 Rust 首次启动自举器（`bootstrap.rs`）与 React 图形化安装引导页（`RuntimeBootstrapScreen.tsx`）：在无 Python / 无 Git 的全新电脑上双击安装后，自动部署至 `%LOCALAPPDATA%\subtitle-translation-parakeet\runtime\`，自动读取系统代理并通过内置 `uv` 静默配好独立 Python 3.13 虚拟环境与默认配置，支持页面内填代理一键重试，彻底告别两步解压与黑框脚本；后续安装新版本自动比对 `bundle-manifest.json` 触发平滑升级。
- **结构化 JSONL 事件总线、SQLite 持久化存储与 OpenAPI 强类型契约**：
  - 新增 `events.py` 结构化事件流与 WAL 模式 SQLite 任务/事件/耗时统计库（`gui/job_store.py`，自动平滑迁移旧版 `jobs.json`），不再仅靠终端日志正则猜测阶段进度；开始制作页新增可折叠「运行统计与耗时遥测」面板（`TelemetryPanel.tsx`）。
  - FastAPI 桌面后端全面切换为 Pydantic v2 响应模型（`gui/server/schemas.py`），并新增 `scripts/export_openapi.py` 自动生成前端 `api.generated.ts` 契约，纳入 CI 漂移校验门禁。
- **Tauri 2 Rust 原生能力下沉**：
  - 新增零额外第三方依赖的 Rust 原生模块：本地项目目录扫描器（`project_scanner.rs`）、系统安全凭据库（`keychain.rs`，支持 Windows DPAPI / macOS Keychain / Linux Secret Service）、桌面原生任务通知（`notifications.rs`）与 GitHub Releases 语义化版本自检更新器（`updater.rs`），并在设置页提供统一能力状态卡片（`NativeCapabilitiesCard.tsx`）。
- **多格式字幕引导导出与场景切点吸附**：
  - 字幕审校页新增引导式多格式导出对话框（`ExportSubtitleDialog.tsx`），支持导出 `WebVTT (.vtt)`、双语/纯中文 `SRT`、纯文本双语稿 `.txt` 与带时间戳 `Markdown` 笔记，含场景推荐说明、自动命名预览与导出一键定位文件目录；审校表支持一键吸附至场景切点。
- **Python 工程底座全面现代化与跨平台三端发布流水线**：
  - CLI 全面升级为 **Typer + Rich**（`subtitle-translation doctor` 输出结构化彩色面板），统一核心代码至 `core/subtitle_translation/` 包（保留 4 行薄兼容别名层），正式退役 20 个历史单命令 `.ps1/.sh` 包装脚本。
  - 建立统一 11 项跨平台本地与 CI 质量门禁（`scripts/check_all.py`）：AST 代码健康棘轮、文档路径校验、严格 Ruff、Pyright `0 errors`、OpenAPI TS 契约校验、`pytest`、前端 TypeScript/Vitest/Vite 构建、Rust `cargo test`/`clippy -D warnings`；新增 macOS/Linux 打包脚本 `scripts/build_v4_tauri.sh` 与三平台 GitHub Actions Release 工作流（`.github/workflows/release.yml`）。
- **Parakeet ONNX CUDA 验证、尾标点轴修复与 Harness 均衡分批**：
  - 增强 Parakeet TDT ONNX CUDA 真实执行设备校验（显式 `cuda` 模式拦截静默回退 CPU，`auto` 模式告警并平滑回退，修复 ONNX Runtime ≥ 1.24 软链 `.onnx.data` 加载并新增 Windows cuDNN 9 DLL 探测）；修复尾随感叹号/引号/括号子词拉长前词结束时间的问题。
  - AI Harness 自动分阶段阈值优化为 ≥ 120 句并按最多 10 卷均衡切分（`HARNESS_SESSION_BATCH_PARTS=10`），`PROOFREAD=0` 自动省略冗余校对提示词，绑定视频时为分片注入只读时间锚点 `"t"`。

### Fixed
- **Windows 资源管理器定位目录与导出后选中文件不准确**：将旧 `explorer.exe /select,` 命令行拼接彻底替换为 Win32 原生 COM API `ILCreateFromPathW` + `SHOpenFolderAndSelectItems`（精确定位并高亮目标文件）及 `ShellExecuteW`（直接打开文件夹），彻底解决路径含空格、逗号、括号或中文时退回“文档”目录的问题（`shell_open.rs` 与 `gui/artifact_media.py`）。

## [4.2.2] - 2026-12-26

### Performance
- **AI Harness 质量优先省流架构（长视频预计降低 55%–70% Token 消耗）**：
  - **紧凑零冗余输出 JSON 协议**：不拆句的短句支持极简写法 `{"id": N, "zh": "..."}`（自动映射整句原文，无需重复抄写 `source_parts`/`target_parts`）；拆成 2+ 条的长句允许省略重复的整句 `"zh"`（导入时自动拼接），同时完全向后兼容旧版全量格式。
  - **分阶段清爽会话 + 长片滚批衔接**（`HARNESS_STAGED_SESSIONS=auto` / `HARNESS_SESSION_BATCH_PARTS=5`）：长视频（≥60 句）自动将 Phase 1（联网考据、术语表、源稿纠错与 `commit-review`）与 Phase 2（分卷翻译）拆为独立会话，提交考据后即丢弃冗余原始网页搜索结果；Phase 2 每 5 卷开启一次全新轻上下文会话，并自动附带上一卷末尾 6 句双语译文作为只读衔接上下文，显著削减 `cache_read` 滚雪球并防止超长单会话断流。
  - **分批门禁验证与 `PROOFREAD` 分级润色**：`verify-bundle` 新增 `--parts` 选项支持批次级即时校验；Phase 2.5 正式遵循 `PROOFREAD` 开关——`PROOFREAD=0` 时首遍默读自查并仅定向修复 `verify-bundle` 报错/告警条目，`PROOFREAD=1` 时开启独立全卷通读润色；多段会话轨迹按 `trace_stage_<ms>.md` 独立留存互不覆盖。

### Added
- **双语单屏舒适长度约束与本地质检门禁**：
  - 模板提示词与 Harness 规范明确中英双向单屏长度目标：中文理想 12–20 字（超 22 字有自然停顿即拆条），英文理想 40–70 字符（超 75–80 字符即便中文较短也主动拆条，避免等宽字体或 4:3 画面下英文折行顶到中文）。
  - `arbiter.py` 将中文单条超长告警 `overlong_target_event` 由 30 字收紧至 **26 字**，并新增英文单条超长告警 `overlong_en_event`（**90 字符**，同时覆盖英译中源轨与中译英译轨）。
- **简体中文盘古空格与对话引号规范**：
  - 模板提示词与 Harness 红线统一约定中英/数字之间保留 1 个半角盘古空格、引述原话/古籍统一使用直角引号「」并禁用英式 `，」` 插叙写法；`arbiter.py` 新增 `english_style_quote_comma_in_zh` 质检告警自动拦截句中 `，」`。

### Fixed
- **Antigravity (`agy`) 沙盒首次调用门禁读取源 JSON 报 `Permission denied`**：在 `antigravity.py` 的会话只读白名单中显式挂载 `job_manifest.json` 指向的 `source_json_path`，消除 `commit-review` / `verify-bundle` 首次执行的权限重试损耗。

## [4.2.1] - 2026-12-25

### Performance
- **场景检测 CUDA 硬解加速与实时流式进度**：
  - 支持 NVIDIA CUDA 硬件解码 + `scale_cuda` GPU 降采样缩放 + `-skip_frame noref` 跳帧加速，长视频（如 4K60）场景检测大幅提速，非 CUDA 环境或硬解失败时自动透明回退 CPU。
  - 场景检测改为流式读取 FFmpeg `out_time_us` 输出并实时上报进度条与当前扫描时间戳，超时上限改为按视频时长动态计算，彻底解决长视频场景检测静默卡死与误报超时。
- **稳轴代理体积优化（默认节省 ~75% 磁盘空间）**：
  - `PREPARE_VIDEO_CQ` 默认值由 `12` 调整为 `22`、`PREPARE_AUDIO_CODEC` 默认由 `flac` 调整为 `aac`（192k），NVENC 稳轴编码显式启用 `-rc vbr -cq <cq> -b:v 0`，4K60 代理文件体积显著缩减，消除单项目动辄十余 GB 的无谓膨胀。
- **实时日志面板虚拟化与 WebSocket 防洪峰**：
  - `LiveLogDrawer` 切换为 `@tanstack/react-virtual` 虚拟滚动，前端对日志帧实行 `60ms` 批量合帧；后端 WS 队列扩容至 `1024` 并为 `job_updated`/`health_updated` 控制帧预留高水位槽位；AI Harness 批量导入逐条事件日志降为 `DEBUG`，彻底消除千行日志洪峰导致的界面卡顿与状态丢帧。

### Fixed
- **稳轴转码静默产出残片**：移除 `prepare_video` 在 NVENC 非零退出时仍接受残缺输出文件的错误回退，严格要求 `exit == 0` 才算成功，否则告警并自动回退 CPU 编码；`-movflags +faststart` 改为仅对 `.mp4/.m4v/.mov` 生效，不再向 `.mkv` 传参。
- **硬压选片与特殊字符路径**：字幕审校页「字幕硬压」新增 `pickBurnVideoPath`，优先使用 `.original.*` 原片保留 10-bit/HDR 画质与原码率；新增 `escape_ffmpeg_filter_path`，修复路径含撇号 `'` 或方括号 `[]` 时 FFmpeg `ass=` 滤镜报错失败的问题。
- **代理连通性检测与审校竞态**：修复设置页「测试代理连通性」前端与后端协议字段错配导致的 `0ms` / 通用报错问题；为 `useMonitorStore` 切换项目与加载附属文件增加单调递增序列号守卫，消除快速切项目时的异步覆写竞态；刷新审校项目时同步更新工作区项目列表，新生成的硬压成片与附属文件即时可见。
- **Tauri 2 窗口状态与优雅停机**：最小化、隐藏或 Windows `-32000` 坐标下不再污染已保存的窗口位置与尺寸；清理 Rust 编译器告警，并将后端停机等待延长至 `1.5s`（在窗口隐藏后的后台线程执行）以保证取消状态干净落盘。
- **环境探测缓存同步与设置页对齐**：`setup-asr`/`setup-mfa`/`init` 完成、切换工作区或保存环境/下载配置后自动失效 SWR 探针缓存并刷新；修复开始制作页 API 模式提供商名称读取错误；下载与压制页补齐编码器/音频编解码选项并对齐默认占位与参数；清除后端多处硬编码版本号。

## [4.2.0] - 2026-12-25

### Added
- **专注双语字幕质检与外部专业工具联动**：
  - 虚拟化双语字幕表支持同时编辑中文译文与清洗后的展示英文（`display_en`），新增多行软换行自适应撑高、英文已清洗筛选与一键还原、`Ctrl+H` 分作用域批量查找替换与整批撤销。
  - 导出 `.ass` 自动写入 `[Aegisub Project Garbage]` 关联伴随视频与音轨，新增 Tauri 原生外部工具探测与启动器（支持 Aegisub、Subtitle Edit、mpv / PotPlayer / VLC / 系统默认播放器及点击时间码起播）。
  - 新增外部 `.ass` 修改检测：在 Aegisub 精修后返回工作台自动提示，保存重导前弹出「仅存 JSON / 覆盖重导」覆盖保护弹窗，并支持直接硬压外部精修 `.ass`。
- **全链路启动与环境探测提速**：
  - Tauri 2 主窗口与本地 Python FastAPI 后端并行冷启动，按本地保存的主题设置原生窗口底色消除暗色白闪，加载期展示骨架屏。
  - 新增基于配置文件指纹的持久化 SWR 探针缓存（`probe_cache.py`）与 `--fast` MFA 快速探针，环境健康、Harness 账号/模型列表与本地媒体工具二次打开毫秒级直出并后台静默刷新。
  - 前端首屏按需拆包与可选字体懒加载（首屏 CSS 缩减 84%，CodeMirror 与 Markdown 引擎按需加载）；工作区项目扫描改用 `os.scandir`（提速约 9 倍）并移出首屏阻塞路径。

### Changed
- **视觉层次与响应式布局精修**：
  - 建立三层表面层级（`chrome` / `canvas` / `surface`）、中性石墨暗色模式与 Windows ClearType 锐利字体栈，全面切换为 Tailwind v4 `@container` 容器查询响应式布局，消除中等/窄窗口下的按钮掉行、标题挤压与右缘裁切。
  - 将 `AssStudioSection`、`HarnessAccountCard`、`HarnessInstallWizard` 拆分为聚焦子模块，精简多余解释性提示文案，新增实时日志列对齐与「定位警告」平滑跳转。

### Fixed
- 修复 10 项日常使用缺陷：`display_en` 编辑重导、多屏负坐标窗口恢复、`explorer /select` 定位、ASS 透明度保留、工具并发更新锁、运行中任务删除 409 拦截、结构化字段级 422 校验提示、`yt-dlp` 重复清缓存与链接复用。
- 修复实时日志「定位警告」滚动外层折叠容器导致黑屏、高于 100% 缩放时主壳体溢出裁切、批量模式预计流程未中文化、重名 Harness 轨迹无法区分。
- 修复 Markdown 预览在中文紧邻全角标点时 `**「...」**` 未解析为加粗的 CommonMark 兼容问题，以及右上角「目录」浮层遮挡正文第一行的问题。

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
