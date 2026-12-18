"""Pure-Python native Windows 11 Direct3D 11 (Qt Quick 165Hz) desktop workbench."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from .maintenance import (
    APP_USER_MODEL_ID,
    collect_app_info,
    export_diagnostics_bundle,
    install_crash_guard,
    reset_ui_settings,
    run_desktop_cli,
    run_self_check,
    set_windows_app_user_model_id,
)
from .settings import desktop_log_file, resolve_default_workspace

APP_TITLE = "烤肉工作台 · SubFlow Parakeet"
logger = logging.getLogger(__name__)


def ensure_stdio_streams() -> None:
    """Redirect None stdout/stderr under pythonw.exe so print/logging never crashes."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        stream = desktop_log_file().open("a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        stream = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def _show_error_dialog(message: str) -> None:
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, message, "烤肉工作台 启动失败", 0x10)
            return
        except (OSError, AttributeError, TypeError, ValueError) as exc:
            logger.debug("Native startup error dialog unavailable: %s", exc)
    print(f"Error: {message}", file=sys.stderr, flush=True)


def launch_desktop_app(
    *,
    project_dir: Path,
    workspace_dir: Path | None = None,
    width: int | None = None,
    height: int | None = None,
) -> int:
    """Start the native Direct3D 11 Qt Quick 165Hz desktop workbench."""
    ensure_stdio_streams()
    set_windows_app_user_model_id()
    install_crash_guard(show_dialog=True)
    os.environ["SUBTITLE_GUI_DESKTOP"] = "1"
    os.environ["SUBTITLE_TRANSLATION_PROJECT_DIR"] = str(Path(project_dir).expanduser().resolve())

    try:
        from .qml_launcher import launch_qml_desktop_app
    except ImportError as exc:
        _show_error_dialog(
            "未检测到 PySide6 (Qt Quick) 桌面依赖。\n"
            "请在项目根目录执行：\n  uv pip install PySide6 darkdetect\n\n"
            f"详细错误：{exc}"
        )
        return 1

    try:
        return launch_qml_desktop_app(
            project_dir=project_dir,
            workspace_dir=workspace_dir,
            width=width,
            height=height,
        )
    except Exception as exc:  # noqa: BLE001
        _show_error_dialog(f"启动烤肉工作台失败：\n{exc}")
        return 1


__all__ = [
    "APP_TITLE",
    "APP_USER_MODEL_ID",
    "collect_app_info",
    "ensure_stdio_streams",
    "export_diagnostics_bundle",
    "install_crash_guard",
    "launch_desktop_app",
    "reset_ui_settings",
    "resolve_default_workspace",
    "run_desktop_cli",
    "run_self_check",
    "set_windows_app_user_model_id",
]
