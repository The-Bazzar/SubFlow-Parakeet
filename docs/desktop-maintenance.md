# 烤肉工作台（桌面端）封装与后期维护手册

本文档面向后续功能迭代、依赖升级与故障排查，记录 **v4 现代桌面端（Tauri 2 WebView2 + React 19 + FastAPI）** 的封装架构、公开维护接口及扩展约定。

---

## 1. v4 桌面端封装架构（Tauri 2 + FastAPI 本地守护进程）

v4 将表现层、原生系统壳层与 Python 计算后端严格解耦为三层，兼顾极小体积（~10–15 MB 原生 `.exe`）与即改即用的热更新/维护空间：

```text
dist/SubFlowParakeet-v4.exe（或 NSIS 每用户安装器）
  ├─ Tauri 2 Rust 轻壳（apps/desktop-v4/src-tauri/）
  │    ├─ 系统托盘、单实例唤醒、关闭拦截、任务栏原生进度条、WebView2 1:1 矢量缩放
  │    ├─ 启动并监管 .venv/Scripts/python.exe -m subtitle_translation.gui.server
  │    └─ 退出时先调用 /api/lifecycle/shutdown 优雅停机，再清理进程树防止孤儿进程
  ├─ React 19 + Tailwind v4 + CodeMirror 6 前端（apps/desktop-v4/src/）
  │    └─ 所有 OS 能力统一经 src/lib/platform.ts (PlatformBridge) 调用，不耦合具体壳层
  └─ 本地回环 FastAPI + WebSocket 服务（core/subtitle_translation/gui/server/）
       └─ 127.0.0.1 随机端口 + 每会话随机 X-SubFlow-Token + Origin 白名单守卫
```

### 一键开发调试与打包封装

```powershell
# 开发模式（默认 Tauri 2 + Vite HMR 热重载）
.\scripts\dev_v4.ps1

# 可选回退 Electron 壳进行调试或 CDP 自动化回归
.\scripts\dev_v4.ps1 -Shell electron

# 一键运行前端类型检查 + Vitest 单测 + 编译 Tauri 2 便携 EXE 与 NSIS 安装器
.\scripts\build_v4_tauri.ps1
```

产物输出至 `dist/`（由 `.gitignore` 忽略，不污染 Git 仓）：
- `dist/SubFlowParakeet-v4.exe`：独立绿色便携版 Tauri 2 原生主程序（约 14 MB，免安装、不写注册表，依赖系统已装 WebView2）
- `dist/SubFlow-Parakeet-4.0.0-x64-setup.exe`：面向当前用户（免管理员 UAC）的中文/英文 NSIS 安装器（约 12 MB，自动创建桌面/开始菜单快捷方式、注册卸载入口并在缺 WebView2 时自动补装）

> **共同前提**：便携版与安装器打包的均是轻量前端桌面壳，不包含 Python `.venv`、FFmpeg 与语音模型；首次使用需先在项目目录运行一次 `install.bat` 或 `scripts/setup.ps1` 初始化后端环境。

### v4 维护参数与扩展接口

| 命令 | 作用 |
| --- | --- |
| `dist\SubFlowParakeet-v4.exe --info` | 输出 JSON 格式的版本、Tauri 壳层、解析后的项目根目录与 `.venv` Python 路径 |
| `dist\SubFlowParakeet-v4.exe --project-dir <目录>` | 显式指定项目配置与 `.venv` 根目录 |
| `dist\SubFlowParakeet-v4.exe --workspace <目录>` | 临时指定本次启动的视频工作区目录 |

> 独立打包后的 `.exe` 若被安装或移动到任意目录，会按 `CLI --project-dir` → 环境变量 `SUBFLOW_PROJECT_DIR` → 向上探测 `core/subtitle_translation` → 读取 `%LOCALAPPDATA%\subtitle-translation-parakeet\desktop\settings.json`（兼容旧版 `qt-desktop\settings.json`）中的 `project_dir` 顺序自动定位后端运行时。

---

## 2. 维护 CLI 参数（`subtitle-translation gui`）

所有无头体检与维护操作均可通过统一命令 `subtitle-translation gui` 执行：

| 命令 | 作用 |
| --- | --- |
| `subtitle-translation gui --info` | 输出 JSON 格式的版本、Git commit、FastAPI / Python 版本与全部配置 / 日志路径 |
| `subtitle-translation gui --doctor` | 输出硬件、工具链与 ASR / 翻译配置体检 JSON |
| `subtitle-translation gui --check` | 运行无界面自检（v4 后端依赖、代码健康门禁与文档路径巡检） |
| `subtitle-translation gui --reset-ui` | 重置窗口尺寸 / 位置 / 缩放 / 主题为默认值（保留工作区路径，不碰 `.env`） |
| `subtitle-translation gui --export-diag [路径.zip]` | 导出脱敏诊断包（自动隐藏密钥，**严禁包含 `.env` / `cookies.txt` / `providers.json`**） |
| `subtitle-translation gui --server` | 直接以前台方式启动本地回环 FastAPI + WebSocket 守护进程 |

---

## 3. 应用内维护入口与本地数据路径

- **应用内入口**：`设置 → 外观与字体 → 维护与关于` 卡片提供一键：
  - **复制版本**：复制当前版本、Git SHA、壳层（Tauri 2 WebView2 / Electron）与 Python 版本串；
  - **导出脱敏诊断包**：后台生成脱敏 ZIP 并自动在资源管理器中定位；
  - **打开项目配置目录**：直达 `--project-dir` 根目录；
  - **重置外观与缩放**：恢复默认主题、字体与 `100%` 矢量缩放（保留工作区与 `.env`）。
- **运行数据目录**（与代码仓库彻底分离，升级不丢失用户偏好，首次自动兼容读取旧版 `qt-desktop\settings.json`）：
  - `%LOCALAPPDATA%\subtitle-translation-parakeet\desktop\settings.json`（窗口状态、缩放、主题、双源字体、工作区）
  - `%LOCALAPPDATA%\subtitle-translation-parakeet\desktop\peaks_cache\`（高精度音频波形峰值缓存）
  - `%LOCALAPPDATA%\subtitle-translation-parakeet\desktop\diagnostics\`（导出的脱敏诊断包）
  - `%LOCALAPPDATA%\subtitle-translation-parakeet\desktop\crash.log`（未处理异常自动归档，超过 512 KiB 轮转）

---

## 4. 后续迭代与扩展指南

1. **新增 OS 原生能力（Tauri IPC）**：
   - 在 `apps/desktop-v4/src/lib/platform.ts` 的 `PlatformBridge` 增加方法签名与回退实现；
   - 在 `apps/desktop-v4/src-tauri/src/lib.rs` 新增 `#[tauri::command]` 并注册到 `generate_handler![]`，同时仅在 `apps/desktop-v4/src-tauri/capabilities/default.json` 授予最小权限。
2. **新增后端 HTTP / WebSocket 接口**：
   - 在 `core/subtitle_translation/gui/server/` 对应路由模块添加端点，在 `apps/desktop-v4/src/lib/api.ts` 补齐类型化调用，并在 `tests/test_v4_server.py` 增加回归测试。
3. **新增 `.env` 参数或设置检索项**：
   - 在 `core/subtitle_translation/examples/.env.example` 与 `core/subtitle_translation/gui/config_api.py` 注册键名、类型与默认值；
   - 如属于常用视觉配置，同步添加到 `apps/desktop-v4/src/lib/settingsIndex.ts` 即可自动进入设置左上角 `Ctrl+F` 全局检索。
4. **每次更新后的必跑回归门禁**：
   ```powershell
   # 后端与工程门禁
   .venv\Scripts\python.exe scripts\check_code_health.py
   .venv\Scripts\python.exe scripts\check_agents_md.py
   .venv\Scripts\python.exe -m unittest tests.test_v4_server tests.test_desktop_maintenance tests.test_gui_api tests.test_gui_jobs

   # 前端类型检查与单测
   cd apps\desktop-v4
   pnpm run typecheck
   pnpm run test
   ```
