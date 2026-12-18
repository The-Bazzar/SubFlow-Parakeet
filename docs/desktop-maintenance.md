# 烤肉工作台（桌面端）封装与后期维护手册

本文档面向后续功能迭代、依赖升级与故障排查，记录桌面应用（PySide6 Qt Quick Direct3D 11 165Hz）的封装架构、公开维护接口及扩展约定。

## 1. 启动与封装架构

桌面端采用 **轻量原生 Windows 启动器 + 活体 `.venv` 运行时** 的封装方式（不打数 GB PyInstaller 单文件包），兼顾原生任务栏图标/进度条体验与即时 `git pull` / 依赖更新能力：

```text
桌面快捷方式 / 任务栏固定
  └─ dist/SubFlowParakeet.exe               ← 由 scripts/build_desktop_launcher.ps1 编译 (~12 KB 原生 Win64 EXE)
       └─ .venv/Scripts/pythonw.exe    ← 无黑框启动（维护 CLI 参数自动切 python.exe 输出到终端）
            └─ scripts/desktop.pyw     ← 统一调用 desktop_app.maintenance.run_desktop_cli()
                 ├─ 维护模式 (--info / --check / --reset-ui / --export-diag)
                 └─ 桌面模式 → desktop_app/qml_launcher.py
                      ├─ 注册 Windows AppUserModelID (SubFlow.Parakeet.Workbench)
                      ├─ 安装全局崩溃守卫 (sys.excepthook + threading.excepthook → crash.log)
                      ├─ 单实例唤醒 (SingleInstanceGuard) + 系统托盘
                      └─ QML Direct3D 11 主窗口 (core/subtitle_translation/desktop_app/qml/Main.qml)
```

### 重新封装原生启动器与更新桌面快捷方式

```powershell
# 仅重新编译 dist\SubFlowParakeet.exe（修改版本号或图标后执行）
powershell -ExecutionPolicy Bypass -File scripts\build_desktop_launcher.ps1

# 重新编译并同步更新桌面快捷方式
powershell -ExecutionPolicy Bypass -File scripts\build_desktop_launcher.ps1 -UpdateDesktopShortcut
```

> 产物 `dist\SubFlowParakeet.exe` 位于 `.gitignore` 忽略的 `dist/` 目录，源码 `scripts/launcher/WorkbenchLauncher.cs` 与构建脚本 `scripts/build_desktop_launcher.ps1` 受 Git 版本控制。

---

## 2. 维护 CLI 接口

原生启动器与 `scripts/desktop.pyw` 均支持以下维护参数（在 PowerShell 中可直接执行）：

| 命令 | 作用 |
| --- | --- |
| `dist\SubFlowParakeet.exe --info` | 输出 JSON 格式的版本、Git commit、PySide6/Python 版本与全部配置/日志路径 |
| `dist\SubFlowParakeet.exe --check` | 运行无界面自检（PySide6 导入、QML 资产完整性、AST 代码健康门禁、文档路径巡检） |
| `dist\SubFlowParakeet.exe --reset-ui` | 重置窗口尺寸/位置/缩放/主题为默认值（保留工作区路径，不碰 `.env`） |
| `dist\SubFlowParakeet.exe --export-diag [路径.zip]` | 导出脱敏诊断包（含版本信息、UI 配置、脱敏日志与近期任务摘要；**严禁包含 `.env` / `cookies.txt` / `providers.json`**） |
| `dist\SubFlowParakeet.exe --workspace <目录>` | 临时指定本次启动的默认视频工作区 |
| `dist\SubFlowParakeet.exe --project-dir <目录>` | 临时指定配置根目录 |

> 在 PowerShell 终端里查看原生 WinExe 的标准输出时，若未自动刷新可追加 `| Out-String`（例如 `.\dist\SubFlowParakeet.exe --info | Out-String`），或直接调用 `.venv\Scripts\python.exe scripts\desktop.pyw --info`。

---

## 3. 应用内维护入口与本地数据路径

- **应用内入口**：`设置 → 外观与桌面 → 维护与关于` 卡片提供一键：
  - **复制版本**：复制版本号、Git SHA、PySide6/Python 版本串
  - **导出诊断包**：后台生成脱敏 ZIP 并自动在资源管理器定位
  - **数据与日志目录**：打开 `%LOCALAPPDATA%\subtitle-translation-parakeet\qt-desktop\`
  - **重置窗口与缩放**：立即恢复默认窗口位置、尺寸与 `100%` 缩放（保留当前主题与字体偏好）
  - **全量刷新**：同步重探环境、工作区项目与本地工具链
- **运行数据目录**（与代码仓库分离，升级代码不会丢失用户偏好）：
  - `%LOCALAPPDATA%\subtitle-translation-parakeet\qt-desktop\settings.json`（窗口状态、缩放、主题、字体、工作区）
  - `%LOCALAPPDATA%\subtitle-translation-parakeet\qt-desktop\desktop.log`（`pythonw.exe` 标准输出/错误日志）
  - `%LOCALAPPDATA%\subtitle-translation-parakeet\qt-desktop\crash.log`（未处理异常自动归档，超过 512 KiB 自动轮转）
  - `%LOCALAPPDATA%\subtitle-translation-parakeet\qt-desktop\diagnostics\`（导出的脱敏诊断包）

---

## 4. Python 公开维护 API

外部脚本或自动化测试可直接从 `core/subtitle_translation/desktop_app/__init__.py` 导入稳定接口：

- `launch_desktop_app(project_dir=..., workspace_dir=..., width=..., height=...)`
- `run_desktop_cli(argv=..., default_project_dir=...)`
- `collect_app_info(project_dir, workspace_dir=None)`
- `export_diagnostics_bundle(project_dir, workspace_dir=None, output_path=None)`
- `reset_ui_settings(keep_workspace=True, reset_appearance=True)`
- `run_self_check(project_dir)`
- `install_crash_guard(show_dialog=True)`
- `set_windows_app_user_model_id(app_id=APP_USER_MODEL_ID)`

---

## 5. 后续迭代与扩展指南

1. **新增 `.env` 可视化设置项**：
   - 在 `core/subtitle_translation/examples/.env.example` 与 `core/subtitle_translation/gui/config_api.py` 注册键名、校验规则与默认值；
   - 若属于高频开关，同步添加到 `core/subtitle_translation/desktop_app/qml/pages/RackPage.qml` 的「常用设置」卡片与 `saveCommon()` 键列表。
2. **新增工具箱动作或后台任务**：
   - 在 `core/subtitle_translation/gui/jobs.py` 注册子命令与参数校验；
   - 在 `core/subtitle_translation/desktop_app/qml/pages/ModulesPage.qml` 与 `core/subtitle_translation/desktop_app/qml_bridge.py` 暴露对应 Slot。
3. **新增 QML 通用组件或页面**：
   - 通用控件放 `core/subtitle_translation/desktop_app/qml/components/`，页面放 `core/subtitle_translation/desktop_app/qml/pages/`；
   - 边框统一使用整数 `1px` / `2px` 像素宽度避免 150% DPI 模糊，所有重页面通过 `Loader` 延迟加载以保持 165 Hz 流畅度；
   - 若新增静态资源子目录，记得同步补充到 `pyproject.toml` 的 `[tool.setuptools.package-data]`。
4. **每次更新后的必跑回归门禁**：
   ```powershell
   .venv\Scripts\python.exe scripts\check_code_health.py
   .venv\Scripts\python.exe scripts\check_agents_md.py
   .venv\Scripts\python.exe -m unittest tests.test_desktop_maintenance tests.test_desktop_app tests.test_gui_api tests.test_gui_jobs
   ```
