"""Native Windows desktop launcher shim delegating to the pure-Python PySide6 workbench."""

from __future__ import annotations

from pathlib import Path

from ..desktop_app import APP_TITLE, ensure_stdio_streams as _ensure_stdio_streams
from ..desktop_app import launch_desktop_app
from ..desktop_app.settings import desktop_config_dir as _desktop_storage_dir

DEFAULT_WINDOW_WIDTH = 1480
DEFAULT_WINDOW_HEIGHT = 920
MIN_WINDOW_WIDTH = 1080
MIN_WINDOW_HEIGHT = 680

__all__ = [
    "APP_TITLE",
    "DEFAULT_WINDOW_WIDTH",
    "DEFAULT_WINDOW_HEIGHT",
    "MIN_WINDOW_WIDTH",
    "MIN_WINDOW_HEIGHT",
    "_desktop_storage_dir",
    "_ensure_stdio_streams",
    "serve_desktop_gui",
]


def serve_desktop_gui(
    *,
    host: str = "127.0.0.1",
    port: int = 0,
    project_dir: Path,
    workspace_dir: Path | None = None,
    auth_token: str | None = None,
    is_loopback: bool = True,
    width: int = DEFAULT_WINDOW_WIDTH,
    height: int = DEFAULT_WINDOW_HEIGHT,
) -> int:
    """Launch the pure-Python PySide6 native desktop workbench (no browser/WebView/HTTP server)."""
    del host, port, auth_token, is_loopback
    return launch_desktop_app(
        project_dir=project_dir,
        workspace_dir=workspace_dir,
        width=width,
        height=height,
    )
