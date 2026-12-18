"""Background async task helper, timestamp formatting, and external mpv preview launcher."""

from __future__ import annotations

import os
import shutil
import subprocess
import threading
import traceback
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal


class AsyncTaskSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)


class AsyncTaskHandle(QObject):
    """Run a blocking Python function off the UI thread and emit Qt signals safely."""

    def __init__(self, fn: Callable[[], Any], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.signals = AsyncTaskSignals(self)
        self._fn = fn

    def start(self) -> None:
        def _run() -> None:
            try:
                result = self._fn()
            except Exception as exc:  # noqa: BLE001
                detail = str(exc).strip() or traceback.format_exc(limit=3)
                self.signals.failed.emit(detail)
            else:
                self.signals.finished.emit(result)

        threading.Thread(target=_run, daemon=True, name="subtitle-qt-bg").start()


def run_in_background(
    parent: QObject,
    fn: Callable[[], Any],
    *,
    on_success: Callable[[Any], None] | None = None,
    on_error: Callable[[str], None] | None = None,
) -> AsyncTaskHandle:
    handle = AsyncTaskHandle(fn, parent)
    if on_success is not None:
        handle.signals.finished.connect(on_success)
    if on_error is not None:
        handle.signals.failed.connect(on_error)

    def _cleanup(_: object = None) -> None:
        handle.deleteLater()

    handle.signals.finished.connect(_cleanup)
    handle.signals.failed.connect(_cleanup)
    handle.start()
    return handle


def format_seconds(seconds: float | None) -> str:
    if seconds is None:
        return "--:--.--"
    clamped = max(0.0, float(seconds))
    total_ms = int(round(clamped * 1000))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}.{ms // 10:02d}"
    return f"{m:02d}:{s:02d}.{ms // 10:02d}"


def resolve_mpv_executable(project_dir: Path, workspace_dir: Path) -> str | None:
    from ..config import ProjectConfig

    config = ProjectConfig.load(project_dir, workspace_dir)
    key = "MPV_PATH_WIN" if os.name == "nt" else "MPV_PATH_LINUX"
    return config.resolve_tool(key, "mpv") or shutil.which("mpv")


def launch_mpv_preview(
    *,
    project_dir: Path,
    workspace_dir: Path,
    video_path: Path,
    subtitle_path: Path | None = None,
    start_seconds: float | None = None,
) -> None:
    """Launch mpv directly (or OS default player fallback) at the requested timestamp with ASS subtitles."""
    video = Path(video_path).resolve()
    if not video.is_file():
        raise FileNotFoundError(f"视频文件不存在: {video}")

    mpv = resolve_mpv_executable(project_dir, workspace_dir)
    if mpv:
        cmd = [mpv, str(video)]
        if subtitle_path and Path(subtitle_path).is_file():
            cmd.append(f"--sub-file={Path(subtitle_path).resolve()}")
        if start_seconds is not None and start_seconds > 0.05:
            cmd.append(f"--start={max(0.0, start_seconds - 0.15):.2f}")
        cmd.append("--force-window=yes")
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        subprocess.Popen(cmd, **kwargs)
        return

    if os.name == "nt":
        os.startfile(str(video))  # type: ignore[attr-defined]
    else:
        subprocess.Popen(["xdg-open", str(video)])
