"""Local media Range streaming, FFmpeg audio waveform peaks extraction, and mpv launcher."""

from __future__ import annotations

import array
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from ...config import ProjectConfig
from .. import workspace_api
from ..settings import desktop_config_dir
from . import schemas
from .path_guard import resolve_scoped_existing_path
from .state import ServerState

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/media", tags=["media"])
_SUBTITLE_EXTS = frozenset({".ass", ".srt", ".vtt"})

_NATIVE_WEB_MEDIA_MIME: dict[str, str] = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/mp4",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
}
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_AUTO_PEAKS_PER_SEC = 15.0
_AUTO_MIN_BUCKETS = 1600
_AUTO_MAX_BUCKETS = 48000


class OpenMpvPayload(BaseModel):
    media_path: str
    subtitle_path: str = ""
    start: float = 0.0


def _state(request: Request) -> ServerState:
    return request.app.state.server_state


def _resolve_media_tool(st: ServerState, binary: str, sibling_of: str = "") -> str:
    """Resolve ffmpeg/ffprobe/mpv honoring platform .env keys, sibling binaries, and standard install dirs."""
    if sibling_of:
        sib_parent = Path(sibling_of).parent
        sib_name = f"{binary}.exe" if os.name == "nt" and not binary.lower().endswith(".exe") else binary
        sib_candidate = sib_parent / sib_name
        if sib_candidate.is_file():
            return str(sib_candidate.resolve())

    cfg = ProjectConfig.load(st.project_dir, st.workspace_dir)
    key_map: dict[str, tuple[str, ...]] = {
        "ffmpeg": ("FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "FFMPEG_PATH"),
        "ffprobe": ("FFPROBE_PATH_WIN" if os.name == "nt" else "FFPROBE_PATH_LINUX", "FFPROBE_PATH"),
        "mpv": ("MPV_PATH_WIN" if os.name == "nt" else "MPV_PATH_LINUX", "MPV_PATH"),
    }
    for env_key in key_map.get(binary.lower(), (f"{binary.upper()}_PATH",)):
        resolved = cfg.resolve_tool(env_key, binary)
        if resolved:
            return resolved
    found = shutil.which(binary)
    return found or binary


def _downsample_pcm_peaks(raw_bytes: bytes, target_buckets: int) -> tuple[int, list[float]]:
    """Compute normalized amplitude peaks from mono s16le PCM (NumPy fast path + array fallback)."""
    usable_len = len(raw_bytes) - (len(raw_bytes) % 2)
    total_samples = usable_len // 2
    if total_samples == 0:
        return 0, [0.0] * max(64, target_buckets)

    actual_buckets = max(64, min(target_buckets, total_samples))
    try:
        import numpy as np  # type: ignore[import-not-found]

        pcm = np.frombuffer(raw_bytes, dtype="<i2", count=total_samples)
        # Map each sample to its bucket and take max absolute amplitude per bucket via reduceat
        edges = np.linspace(0, total_samples, num=actual_buckets + 1, dtype=np.int64)
        starts = edges[:-1]
        abs_pcm = np.abs(pcm.astype(np.int32))
        bucket_peaks = np.maximum.reduceat(abs_pcm, starts)
        max_amp = int(bucket_peaks.max()) if bucket_peaks.size else 1
        scale = float(max(1, max_amp))
        peaks = [round(float(v) / scale, 3) for v in bucket_peaks.tolist()]
        return total_samples, peaks
    except (ImportError, ValueError, RuntimeError):
        logger.debug("Falling back to pure-Python waveform downsampling")

    samples = array.array("h")
    samples.frombytes(raw_bytes[:usable_len])
    step = total_samples / float(actual_buckets)
    raw_peaks: list[int] = []
    max_amp = 1
    for i in range(actual_buckets):
        start_idx = int(i * step)
        end_idx = max(start_idx + 1, int((i + 1) * step))
        chunk = samples[start_idx:end_idx]
        peak = max(abs(min(chunk)), abs(max(chunk)))
        raw_peaks.append(peak)
        if peak > max_amp:
            max_amp = peak
    scale = float(max_amp)
    return total_samples, [round(p / scale, 3) for p in raw_peaks]


def probe_duration_seconds(ffprobe_exe: str, media_path: Path) -> float:
    cmd = [
        ffprobe_exe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=_CREATE_NO_WINDOW,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            val = float(proc.stdout.strip())
            if val > 0:
                return val
    except (OSError, subprocess.SubprocessError, ValueError):
        logger.debug("ffprobe duration lookup fell back to PCM sample count for %s", media_path.name)
    return 0.0


def _extract_waveform_peaks(
    ffmpeg_exe: str,
    ffprobe_exe: str,
    media_path: Path,
    buckets: int,
) -> dict[str, Any]:
    """Decode mono 8 kHz s16le PCM via FFmpeg in a single pass and downsample to normalized peaks."""
    stat = media_path.stat()
    cache_dir = desktop_config_dir() / "peaks_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_tag = "auto" if buckets <= 0 else str(max(64, buckets))
    digest = hashlib.sha256(
        f"v2|{media_path.resolve()}|{stat.st_size}|{stat.st_mtime_ns}|{cache_tag}".encode()
    ).hexdigest()[:24]
    cache_file = cache_dir / f"{digest}.json"
    if cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and isinstance(cached.get("peaks"), list):
                cached["cached"] = True
                return cached
        except (OSError, ValueError):
            logger.debug("Ignoring unreadable peaks cache %s", cache_file)

    sample_rate = 8000
    cmd = [
        ffmpeg_exe,
        "-hide_banner",
        "-nostdin",
        "-v",
        "error",
        "-i",
        str(media_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "s16le",
        "pipe:1",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            timeout=180,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise HTTPException(status_code=500, detail=f"FFmpeg 波形提取失败: {exc}") from exc

    if proc.returncode != 0 and not proc.stdout:
        stderr_tail = proc.stderr.decode("utf-8", errors="replace").strip()[-300:]
        raise HTTPException(status_code=500, detail=f"FFmpeg 解码失败: {stderr_tail}")

    raw_bytes = proc.stdout
    approx_samples = (len(raw_bytes) - (len(raw_bytes) % 2)) // 2

    duration = probe_duration_seconds(ffprobe_exe, media_path)
    if duration <= 0 and approx_samples > 0:
        duration = approx_samples / float(sample_rate)

    if buckets <= 0:
        target_buckets = max(
            _AUTO_MIN_BUCKETS,
            min(_AUTO_MAX_BUCKETS, int(round(max(1.0, duration) * _AUTO_PEAKS_PER_SEC))),
        )
    else:
        target_buckets = max(64, buckets)

    _total_samples, peaks = _downsample_pcm_peaks(raw_bytes, target_buckets)

    payload: dict[str, Any] = {
        "path": str(media_path),
        "duration": round(duration, 3),
        "buckets": len(peaks),
        "peaks": peaks,
        "cached": False,
    }
    try:
        cache_file.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    except OSError:
        logger.debug("Could not persist waveform cache %s", cache_file)
    return payload


def _iter_file_range(path: Path, start: int, end: int, chunk_size: int = 256 * 1024) -> Iterator[bytes]:
    with path.open("rb") as fh:
        fh.seek(start)
        remaining = end - start + 1
        while remaining > 0:
            data = fh.read(min(chunk_size, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


_ACTIVE_PREVIEW_LOCK = threading.Lock()
_ACTIVE_PREVIEW_PROCS: set[subprocess.Popen[bytes]] = set()


def _terminate_preview_proc(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
        try:
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            proc.kill()
    except OSError:
        logger.debug("Preview FFmpeg process already exited")


def close_all_preview_streams() -> None:
    """Terminate all active FFmpeg preview transcode subprocesses."""
    with _ACTIVE_PREVIEW_LOCK:
        procs = list(_ACTIVE_PREVIEW_PROCS)
        _ACTIVE_PREVIEW_PROCS.clear()
    for proc in procs:
        _terminate_preview_proc(proc)


def _iter_ffmpeg_stream(cmd: list[str]) -> Iterator[bytes]:
    # Replace any older preview transcode process so paused/abandoned streams never leak FFmpeg
    close_all_preview_streams()
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        creationflags=_CREATE_NO_WINDOW,
    )
    with _ACTIVE_PREVIEW_LOCK:
        _ACTIVE_PREVIEW_PROCS.add(proc)
    try:
        assert proc.stdout is not None
        while True:
            chunk = proc.stdout.read(64 * 1024)
            if not chunk:
                break
            yield chunk
    finally:
        with _ACTIVE_PREVIEW_LOCK:
            _ACTIVE_PREVIEW_PROCS.discard(proc)
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                logger.debug("Preview FFmpeg stdout already closed")
        _terminate_preview_proc(proc)


@router.get("/stream")
def stream_media(
    request: Request,
    path: str = Query(...),
    transcode: bool = Query(default=False),
    start: float = Query(default=0.0, ge=0.0),
    _s: int = Query(default=0, ge=0),
) -> StreamingResponse:
    """Serve local video/audio with HTTP 206 byte ranges or FFmpeg fMP4 fallback."""
    st = _state(request)
    try:
        scoped = resolve_scoped_existing_path(
            path,
            (st.workspace_dir, st.project_dir),
            want_file=True,
            allowed_exts=frozenset(workspace_api.MEDIA_EXTS),
        )
        resolved, _mime = workspace_api.resolve_media_path(scoped)
    except PermissionError as exc:
        logger.warning("Blocked out-of-scope media stream request: %s", exc)
        raise HTTPException(status_code=403, detail="媒体文件路径超出工作区范围或格式不支持") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="媒体文件不存在") from exc
    except (ValueError, OSError) as exc:
        logger.warning("Failed to resolve media stream path: %s", exc)
        raise HTTPException(status_code=400, detail="无法读取媒体文件") from exc

    ext = resolved.suffix.lower()
    native_mime = _NATIVE_WEB_MEDIA_MIME.get(ext)

    if native_mime and not transcode:
        file_size = resolved.stat().st_size
        range_header = request.headers.get("range", "").strip()
        if range_header:
            match = _RANGE_RE.match(range_header)
            if not match:
                raise HTTPException(status_code=416, detail="Invalid Range header")
            raw_start, raw_end = match.group(1), match.group(2)
            if raw_start == "" and raw_end:
                suffix_len = int(raw_end)
                byte_start = max(0, file_size - suffix_len)
                byte_end = file_size - 1
            else:
                byte_start = int(raw_start) if raw_start else 0
                byte_end = int(raw_end) if raw_end else file_size - 1
            byte_end = min(byte_end, file_size - 1)
            if byte_start >= file_size or byte_start > byte_end:
                raise HTTPException(status_code=416, detail="Requested Range Not Satisfiable")
            content_length = byte_end - byte_start + 1
            headers = {
                "Content-Range": f"bytes {byte_start}-{byte_end}/{file_size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(content_length),
                "Cache-Control": "no-store",
            }
            return StreamingResponse(
                _iter_file_range(resolved, byte_start, byte_end),
                status_code=206,
                media_type=native_mime,
                headers=headers,
            )

        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(file_size),
            "Cache-Control": "no-store",
        }
        return StreamingResponse(
            _iter_file_range(resolved, 0, max(0, file_size - 1)),
            status_code=200,
            media_type=native_mime,
            headers=headers,
        )

    ffmpeg_exe = _resolve_media_tool(st, "ffmpeg")
    cmd = workspace_api.ffmpeg_preview_command(ffmpeg_exe, resolved, start=start)
    return StreamingResponse(
        _iter_ffmpeg_stream(cmd),
        status_code=200,
        media_type="video/mp4",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/peaks", response_model=schemas.MediaPeaksResponse)
def get_media_peaks(
    request: Request,
    path: str = Query(...),
    buckets: int = Query(default=0, ge=0, le=60000),
) -> dict[str, Any]:
    """Return normalized waveform peaks for the requested audio/video file (buckets=0 auto-scales by duration)."""
    st = _state(request)
    try:
        scoped = resolve_scoped_existing_path(
            path,
            (st.workspace_dir, st.project_dir),
            want_file=True,
            allowed_exts=frozenset(workspace_api.MEDIA_EXTS),
        )
        resolved, _mime = workspace_api.resolve_media_path(scoped)
    except PermissionError as exc:
        logger.warning("Blocked out-of-scope media peaks request: %s", exc)
        raise HTTPException(status_code=403, detail="媒体文件路径超出工作区范围或格式不支持") from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="媒体文件不存在") from exc
    except (ValueError, OSError) as exc:
        logger.warning("Failed to resolve media peaks path: %s", exc)
        raise HTTPException(status_code=400, detail="无法读取媒体文件") from exc

    ffmpeg_exe = _resolve_media_tool(st, "ffmpeg")
    ffprobe_exe = _resolve_media_tool(st, "ffprobe", sibling_of=ffmpeg_exe)
    return _extract_waveform_peaks(ffmpeg_exe, ffprobe_exe, resolved, buckets)


@router.post("/open-mpv", response_model=schemas.OkResponse)
def open_in_mpv(payload: OpenMpvPayload, request: Request) -> dict[str, Any]:
    """Launch local mpv player at the given timestamp with optional ASS subtitle."""
    st = _state(request)
    try:
        media = resolve_scoped_existing_path(
            payload.media_path,
            (st.workspace_dir, st.project_dir),
            want_file=True,
            allowed_exts=frozenset(workspace_api.MEDIA_EXTS),
        )
    except PermissionError as exc:
        logger.warning("Blocked invalid mpv media path: %s", exc)
        raise HTTPException(status_code=404, detail="未在工作区内找到有效的视频文件") from exc

    mpv_exe = _resolve_media_tool(st, "mpv")
    if not (Path(mpv_exe).is_file() or shutil.which(mpv_exe)):
        raise HTTPException(status_code=404, detail="未找到 mpv 播放器，请在「设置 → 环境与更新」中安装或配置 MPV_PATH")

    cmd = [mpv_exe, "--force-window=yes"]
    if payload.start > 0.05:
        cmd.append(f"--start={float(payload.start):.3f}")
    if payload.subtitle_path:
        try:
            sub = resolve_scoped_existing_path(
                payload.subtitle_path,
                (st.workspace_dir, st.project_dir),
                want_file=True,
                allowed_exts=_SUBTITLE_EXTS,
            )
            cmd.append(f"--sub-file={sub}")
        except PermissionError:
            logger.debug("Skipping out-of-scope subtitle path for mpv")
    cmd.extend(["--", str(media)])

    try:
        subprocess.Popen(cmd, creationflags=_CREATE_NO_WINDOW)
        return {"ok": True, "command": cmd[0]}
    except OSError as exc:
        logger.warning("Failed to launch mpv: %s", exc)
        raise HTTPException(status_code=500, detail="启动 mpv 播放器失败") from exc
