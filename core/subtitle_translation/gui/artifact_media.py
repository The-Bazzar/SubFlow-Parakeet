"""Workspace artifact preview/write, media streaming command, and native OS file helpers."""

from __future__ import annotations

import contextlib
import json
import mimetypes
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from ..artifacts import atomic_write_text, file_sha256
from .project_scanner import MEDIA_EXTS, MIME_OVERRIDES, ConflictError

MAX_ARTIFACT_BYTES = 8 * 1024 * 1024


def _artifact_policy(path: Path) -> tuple[bool, bool, str]:
    """Return (allowed, writable, format) for a workspace artifact path."""
    lower = path.name.lower()
    if lower == "glossary.md":
        return True, True, "markdown"
    if lower.endswith(".description"):
        return True, True, "text"
    if lower.endswith(".tags.txt"):
        return True, True, "text"
    if lower.endswith(".ass"):
        return True, True, "ass"
    if lower.endswith(".srt"):
        return True, True, "srt"
    if lower.endswith((".source_review.json", ".scenes.json", ".web_evidence.json", ".info.json")):
        return True, False, "json"
    if lower in {"batch-result.json"}:
        return True, False, "json"
    if lower in {"batch-result.txt", "subtitle-translation.log", "batch-result.log"} or lower.endswith(
        (".scenechange.txt", ".log")
    ):
        return True, False, "text"
    if lower.startswith("trace_") and lower.endswith(".md") and "harness_jobs" in {p.lower() for p in path.parts}:
        return True, False, "markdown"
    return False, False, "text"


def read_artifact(path: Path) -> dict[str, Any]:
    target = Path(path).expanduser().resolve()
    allowed, writable, fmt = _artifact_policy(target)
    if not allowed:
        raise PermissionError(f"不允许通过产物接口访问此文件类型: {target.name}")
    if not target.is_file():
        raise FileNotFoundError(f"文件不存在: {target}")
    size = target.stat().st_size
    if size > MAX_ARTIFACT_BYTES:
        raise ValueError(f"文件超过预览大小限制 ({MAX_ARTIFACT_BYTES // (1024 * 1024)} MiB)")
    content = target.read_text(encoding="utf-8", errors="replace")
    parsed_json = None
    if fmt == "json":
        try:
            parsed_json = json.loads(content)
        except ValueError:
            parsed_json = None
    return {
        "path": str(target),
        "name": target.name,
        "format": fmt,
        "writable": writable,
        "size": size,
        "sha256": file_sha256(target),
        "content": content,
        "json": parsed_json,
    }


def write_artifact(path: Path, content: str, *, expected_sha256: str | None = None) -> dict[str, Any]:
    target = Path(path).expanduser().resolve()
    allowed, writable, _ = _artifact_policy(target)
    if not allowed or not writable:
        raise PermissionError(f"该产物为只读或不允许写入: {target.name}")
    if not isinstance(content, str):
        raise ValueError("content must be a string")
    if expected_sha256 and target.is_file() and file_sha256(target) != expected_sha256:
        raise ConflictError("文件在编辑期间已被外部修改，请重新加载后再保存")
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, content.replace("\r\n", "\n"))
    return read_artifact(target)


def resolve_media_path(path: Path) -> tuple[Path, str]:
    target = Path(path).expanduser().resolve()
    if not target.is_file():
        raise FileNotFoundError(f"媒体文件不存在: {target}")
    ext = target.suffix.lower()
    if ext not in MEDIA_EXTS:
        raise PermissionError(f"不支持的媒体文件扩展名: {ext}")
    mime = MIME_OVERRIDES.get(ext) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
    return target, mime


def ffmpeg_preview_command(ffmpeg_exe: str, media_path: Path, start: float = 0.0) -> list[str]:
    start_sec = max(0.0, float(start))
    args = [ffmpeg_exe, "-hide_banner", "-loglevel", "error"]
    if start_sec > 0.0:
        args.extend(["-ss", f"{start_sec:.3f}"])
    args.extend([
        "-i",
        str(media_path),
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-sn",
        "-dn",
        "-map_chapters",
        "-1",
        "-vf",
        "scale='min(1280,iw)':-2",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-tune",
        "zerolatency",
        "-crf",
        "24",
        "-g",
        "30",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "frag_keyframe+empty_moov+default_base_moof",
        "-f",
        "mp4",
        "pipe:1",
    ])
    return args


def native_dialog_available() -> bool:
    if os.name != "nt" and not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY") and sys.platform != "darwin":
        return False
    try:
        import tkinter  # noqa: F401
        return True
    except Exception:
        return False


def open_native_dialog(
    kind: str,
    *,
    initial_dir: str | None = None,
    filetypes: list[list[str]] | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    if kind not in {"open_file", "save_file", "select_dir"}:
        raise ValueError("kind must be open_file, save_file, or select_dir")
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    with contextlib.suppress(Exception):
        root.attributes("-topmost", True)
    kwargs: dict[str, Any] = {}
    if initial_dir and Path(initial_dir).is_dir():
        kwargs["initialdir"] = str(Path(initial_dir).resolve())
    if title:
        kwargs["title"] = title
    if filetypes and kind != "select_dir":
        kwargs["filetypes"] = [(str(item[0]), str(item[1])) for item in filetypes if len(item) == 2]
    try:
        if kind == "select_dir":
            selected = filedialog.askdirectory(**kwargs)
        elif kind == "save_file":
            selected = filedialog.asksaveasfilename(**kwargs)
        else:
            selected = filedialog.askopenfilename(**kwargs)
    finally:
        root.destroy()
    return {"cancelled": not bool(selected), "path": str(Path(selected).resolve()) if selected else None}


def _windows_reveal_file(target: Path) -> bool:
    """Use Win32 SHOpenFolderAndSelectItems so spaces, commas, and CJK paths select reliably."""
    import ctypes

    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return False
    ole32 = windll.ole32
    shell32 = windll.shell32
    shell32.ILCreateFromPathW.argtypes = [ctypes.c_wchar_p]
    shell32.ILCreateFromPathW.restype = ctypes.c_void_p
    shell32.ILFree.argtypes = [ctypes.c_void_p]
    shell32.SHOpenFolderAndSelectItems.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_ulong,
    ]
    shell32.SHOpenFolderAndSelectItems.restype = ctypes.c_long

    hr_init = ole32.CoInitializeEx(None, 0x2 | 0x4)
    should_uninit = hr_init in (0, 1)
    try:
        pidl = shell32.ILCreateFromPathW(str(target))
        if not pidl:
            return False
        try:
            hr = shell32.SHOpenFolderAndSelectItems(pidl, 0, None, 0)
            return int(hr) >= 0
        finally:
            shell32.ILFree(pidl)
    finally:
        if should_uninit:
            ole32.CoUninitialize()


def open_in_file_manager(path: Path) -> None:
    target = Path(path).expanduser().resolve()
    if not target.exists():
        raise FileNotFoundError(f"路径不存在: {target}")
    if os.name == "nt":
        if target.is_file():
            if not _windows_reveal_file(target):
                os.startfile(str(target.parent))  # type: ignore[attr-defined]
        else:
            os.startfile(str(target))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        if target.is_file():
            subprocess.Popen(["open", "-R", str(target)])
        else:
            subprocess.Popen(["open", str(target)])
    else:
        folder = target if target.is_dir() else target.parent
        subprocess.Popen(["xdg-open", str(folder)])
