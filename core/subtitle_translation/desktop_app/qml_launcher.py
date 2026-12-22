"""Qt Quick 6.12 (Direct3D 11 165Hz GPU) desktop launcher with Win11 DWM caption, centering & native tray."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer, QUrl, Qt
from PySide6.QtGui import QFont, QIcon
from PySide6.QtQml import QQmlApplicationEngine, qmlRegisterType
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .maintenance import install_crash_guard, set_windows_app_user_model_id
from .qml_ass_preview import AssPreviewCanvas
from .qml_bridge import ThemeBridge, WorkbenchBridge
from .settings import MIN_WINDOW_HEIGHT, MIN_WINDOW_WIDTH, resolve_default_workspace
from .single_instance import SingleInstanceGuard
from .state import AppController


QML_DIR = Path(__file__).resolve().parent / "qml"
_ASS_CANVAS_REGISTERED = False
_WEB_ENGINE_INITIALIZED = False
logger = logging.getLogger(__name__)


def _init_web_engine_if_available() -> bool:
    """Initialize QtWebEngineQuick before QApplication creation (skipped in offscreen/test mode)."""
    global _WEB_ENGINE_INITIALIZED
    if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
        return False
    if os.environ.get("SUBFLOW_DISABLE_WEBENGINE", "").strip() == "1":
        return False
    if _WEB_ENGINE_INITIALIZED:
        return True
    if QApplication.instance() is not None:
        return False
    try:
        from PySide6.QtWebEngineQuick import QtWebEngineQuick

        QtWebEngineQuick.initialize()
        _WEB_ENGINE_INITIALIZED = True
        return True
    except (ImportError, RuntimeError, OSError) as exc:
        logger.debug("QtWebEngineQuick unavailable; using RichText fallback: %s", exc)
        return False


def _ensure_qml_types_registered() -> None:
    global _ASS_CANVAS_REGISTERED
    if not _ASS_CANVAS_REGISTERED:
        qmlRegisterType(AssPreviewCanvas, "SubFlow", 1, 0, "AssPreviewCanvas")
        _ASS_CANVAS_REGISTERED = True


def create_qml_runtime(
    controller: AppController,
    *,
    app: QApplication | None = None,
) -> tuple[QQmlApplicationEngine, Any, ThemeBridge, WorkbenchBridge]:
    """Build QML engine, register bridges, and load Main.qml (used by both launcher and unit tests)."""
    _ensure_qml_types_registered()
    if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
        QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.NativeTextRendering)
    else:
        # Qt 6 GPU analytic Bezier vector CurveTextRendering: eliminates both SDF CJK atlas thrashing
        # AND Windows 150% fractional-DPI GDI jagged edges ("毛刺") on modern OTF/VF fonts like MiSans.
        QQuickWindow.setTextRenderType(QQuickWindow.TextRenderType.CurveTextRendering)

    QQuickStyle.setStyle("Basic")

    theme_bridge = ThemeBridge(controller)
    web_ok = _WEB_ENGINE_INITIALIZED and os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen"
    workbench = WorkbenchBridge(controller, web_preview_available=web_ok)
    if app is not None:
        app.setFont(QFont(theme_bridge.uiFont, 10))

    engine = QQmlApplicationEngine()
    ctx = engine.rootContext()
    ctx.setContextProperty("themeBridge", theme_bridge)
    ctx.setContextProperty("workbench", workbench)
    ctx.setContextProperty("jobModel", workbench.job_model)
    ctx.setContextProperty("projectModel", workbench.project_model)
    ctx.setContextProperty("subtitleModel", workbench.subtitle_model)

    qml_errors: list[str] = []
    engine.warnings.connect(lambda warns: qml_errors.extend(w.toString() for w in warns))

    main_qml = QML_DIR / "Main.qml"
    engine.load(QUrl.fromLocalFile(str(main_qml)))
    if not engine.rootObjects():
        detail = "\n".join(qml_errors) or f"Failed to load {main_qml}"
        raise RuntimeError(f"QML initialization failed:\n{detail}")

    root_win = engine.rootObjects()[0]

    icon_path = controller.project_dir / "assets" / "app.ico"
    if icon_path.is_file():
        ico = QIcon(str(icon_path))
        if app is not None:
            app.setWindowIcon(ico)
        if hasattr(root_win, "setIcon"):
            root_win.setIcon(ico)

    # Sync Windows 11 DWM dark/light caption color, taskbar progress & live monitor DPI info
    if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen":
        try:
            theme_bridge.attach_window(root_win)
            workbench.attach_window(root_win)
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
            logger.debug("Native window hooks skipped: %s", exc)
    else:
        theme_bridge.syncWindowDisplay()

    return engine, root_win, theme_bridge, workbench


def _attach_native_tray(
    app: QApplication,
    root_win: Any,
    theme_bridge: ThemeBridge,
    workbench: WorkbenchBridge,
    icon: QIcon,
) -> tuple[QSystemTrayIcon | None, QMenu | None]:
    if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen":
        return None, None
    if not QSystemTrayIcon.isSystemTrayAvailable():
        return None, None

    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("烤肉工作台 · 空闲就绪")

    menu = QMenu()
    status_act = menu.addAction("状态：空闲就绪")
    status_act.setEnabled(False)
    menu.addSeparator()
    show_act = menu.addAction("显示主窗口")
    show_act.triggered.connect(lambda _c=False: root_win.bringToFront())
    theme_act = menu.addAction("切换主题模式")
    theme_act.triggered.connect(lambda _c=False: theme_bridge.cycleTheme())
    menu.addSeparator()
    quit_act = menu.addAction("退出烤肉工作台")
    quit_act.triggered.connect(lambda _c=False: root_win.performForceQuit())

    tray.setContextMenu(menu)

    def _on_activated(reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            root_win.bringToFront()

    tray.activated.connect(_on_activated)
    tray.messageClicked.connect(lambda: root_win.bringToFront())
    tray.show()

    root_win.setProperty("trayAvailable", True)

    notified_once = {"done": False}

    def _on_hidden_to_tray() -> None:
        if not notified_once["done"]:
            notified_once["done"] = True
            tray.showMessage(
                "烤肉工作台",
                "已最小化到系统托盘，右键托盘图标可随时显示或退出。",
                QSystemTrayIcon.MessageIcon.Information,
                3000,
            )

    root_win.requestHideToTray.connect(_on_hidden_to_tray)

    def _sync_status() -> None:
        s = workbench.activeJobSummary or "空闲就绪"
        status_act.setText(f"状态：{s}")
        tray.setToolTip(f"烤肉工作台 · {s}")

    workbench.queueStateChanged.connect(_sync_status)

    def _on_job_updated(job: dict[str, Any]) -> None:
        st = str(job.get("status") or "")
        if st in {"succeeded", "failed"} and not root_win.isVisible():
            title = "烤肉任务已完成" if st == "succeeded" else "烤肉任务失败"
            body = f"{job.get('command')} · {job.get('error') or job.get('summary') or job.get('id')}"
            ico = QSystemTrayIcon.MessageIcon.Critical if st == "failed" else QSystemTrayIcon.MessageIcon.Information
            tray.showMessage(title, body, ico, 4500)

    workbench.controller.job_updated.connect(_on_job_updated)

    def _cleanup_tray() -> None:
        tray.hide()
        tray.deleteLater()
        menu.deleteLater()

    workbench.quitRequested.connect(_cleanup_tray)
    return tray, menu


def launch_qml_desktop_app(
    *,
    project_dir: Path,
    workspace_dir: Path | None = None,
    width: int | None = None,
    height: int | None = None,
) -> int:
    """Launch the native Direct3D 11 165Hz Qt Quick desktop workbench."""
    set_windows_app_user_model_id()
    install_crash_guard(show_dialog=True)
    _init_web_engine_if_available()
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("SubFlow Parakeet Workbench")
    app.setOrganizationName("SubtitleTranslation")
    app.setFont(QFont("Microsoft YaHei UI", 10))

    guard = SingleInstanceGuard(parent=app)
    if not guard.try_acquire():
        return 0

    resolved_project = Path(project_dir).expanduser().resolve()
    resolved_workspace = resolve_default_workspace(resolved_project, workspace_dir)

    controller = AppController(project_dir=resolved_project, workspace_dir=resolved_workspace)
    if width and width >= MIN_WINDOW_WIDTH:
        controller.settings.window_width = int(width)
    if height and height >= MIN_WINDOW_HEIGHT:
        controller.settings.window_height = int(height)

    engine, root_win, theme_bridge, workbench = create_qml_runtime(controller, app=app)
    guard.activate_requested.connect(lambda: root_win.bringToFront())

    icon_path = resolved_project / "assets" / "app.ico"
    app_icon = QIcon(str(icon_path)) if icon_path.is_file() else QIcon()
    _tray, _menu = _attach_native_tray(app, root_win, theme_bridge, workbench, app_icon)

    # Lightweight OS dark/light theme polling when set to "auto" (zero thread hang on exit)
    theme_poll = QTimer(app)
    theme_poll.setInterval(2500)
    theme_poll.timeout.connect(theme_bridge.refresh_system_theme)
    theme_poll.start()

    exit_code = int(app.exec())
    theme_poll.stop()
    guard.close()
    del engine
    controller.shutdown()
    app.processEvents()
    return exit_code
