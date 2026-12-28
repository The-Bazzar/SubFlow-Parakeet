"""Read-only video scene detection and ffprobe media probing (sidecars only)."""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import time
from typing import Any

from subtitle_translation.artifacts import atomic_write_json, atomic_write_text, json_sha256, read_json_object
from subtitle_translation.facade_compat import resolve_compat
from subtitle_translation.llm_session import _read_text_file, subprocess_text
from subtitle_translation.process import run_command as run_managed_command
from subtitle_translation.project_logging import log, logged_stage
from subtitle_translation.transcript_models import SceneDetectionOptions, TranscriptContext

_ORIG_LOG = log
_ORIG_RUN_MANAGED_COMMAND = run_managed_command

_CUDA_SCENE_CAP_CACHE: dict[str, bool] = {}
_FFMPEG_DURATION_LINE_RE = re.compile(r"Duration:\s*\d{2}:\d{2}:\d{2}(?:\.\d+)?")
_SCENE_PTS_RE = re.compile(r"pts_time:([0-9.]+)")


def get_frame_rate(video_path: str, executable: str = "ffprobe") -> float:
    cmd = [
        executable,
        "-v",
        "quiet",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=r_frame_rate",
        "-of",
        "csv=p=0",
        video_path,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=30)
        if getattr(result, "returncode", 0) != 0:
            return 24.0
        fps_str = subprocess_text(result.stdout).strip()
        if "/" in fps_str:
            num, den = fps_str.split("/")
            value = float(num) / float(den) if den != "0" else 0.0
        else:
            value = float(fps_str) if fps_str else 0.0
        if math.isfinite(value) and value > 0:
            return value
    except (subprocess.TimeoutExpired, FileNotFoundError, ValueError, ZeroDivisionError):
        pass
    return 24.0


_ORIG_GET_FRAME_RATE = get_frame_rate


def get_media_duration(video_path: str, executable: str = "ffprobe") -> float:
    cmd = [
        executable,
        "-v",
        "quiet",
        "-show_entries",
        "format=duration",
        "-of",
        "csv=p=0",
        video_path,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=30)
        if getattr(result, "returncode", 0) != 0:
            return 0.0
        raw = subprocess_text(result.stdout).strip()
        value = float(raw) if raw else 0.0
        if math.isfinite(value) and value > 0:
            return value
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError, ValueError):
        pass
    return 0.0


def ffmpeg_supports_cuda_scene_scale(executable: str = "ffmpeg") -> bool:
    """Return True if host has an NVIDIA driver and FFmpeg supports CUDA hwaccel + scale_cuda."""
    key = str(executable or "ffmpeg")
    cached = _CUDA_SCENE_CAP_CACHE.get(key)
    if cached is not None:
        return cached
    if not shutil.which("nvidia-smi"):
        _CUDA_SCENE_CAP_CACHE[key] = False
        return False
    try:
        hw = subprocess.run([key, "-hide_banner", "-hwaccels"], capture_output=True, timeout=6)
        if getattr(hw, "returncode", 1) != 0:
            _CUDA_SCENE_CAP_CACHE[key] = False
            return False
        hw_lines = {line.strip().lower() for line in subprocess_text(hw.stdout).splitlines()}
        if "cuda" not in hw_lines:
            _CUDA_SCENE_CAP_CACHE[key] = False
            return False
        flt = subprocess.run([key, "-hide_banner", "-filters"], capture_output=True, timeout=6)
        ok = getattr(flt, "returncode", 1) == 0 and "scale_cuda" in subprocess_text(flt.stdout)
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        ok = False
    _CUDA_SCENE_CAP_CACHE[key] = ok
    return ok


def build_scene_detection_command(
    video_path: str,
    threshold: float,
    *,
    executable: str = "ffmpeg",
    use_cuda: bool = False,
) -> list[str]:
    cmd: list[str] = [
        executable,
        "-hide_banner",
        "-nostdin",
        "-stats_period",
        "1",
        "-progress",
        "pipe:1",
        "-skip_frame",
        "noref",
    ]
    if use_cuda:
        cmd.extend(["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"])
        vf = f"scale_cuda=320:-2:format=nv12,hwdownload,format=nv12,select='gt(scene,{threshold})',showinfo"
    else:
        vf = f"scale=320:-2:flags=fast_bilinear,select='gt(scene,{threshold})',showinfo"
    cmd.extend([
        "-i",
        video_path,
        "-an",
        "-sn",
        "-dn",
        "-filter:v",
        vf,
        "-f",
        "null",
        "-",
    ])
    return cmd


def _run_scene_detection_pass(
    cmd: list[str],
    min_interval_sec: float,
    *,
    timeout: float,
) -> tuple[int, list[float]]:
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    run_cmd_fn = resolve_compat("run_managed_command", run_managed_command, _ORIG_RUN_MANAGED_COMMAND)
    times: list[float] = []
    progress_state: dict[str, str] = {"out_time": "", "speed": ""}
    duration_logged = [False]
    last_progress_log = [0.0]

    def _on_stderr(line: str) -> None:
        if not duration_logged[0]:
            dm = _FFMPEG_DURATION_LINE_RE.search(line)
            if dm:
                duration_logged[0] = True
                log_fn("INFO", f"Scene detection media {dm.group(0)}")
        m = _SCENE_PTS_RE.search(line)
        if not m:
            return
        try:
            t_val = float(m.group(1))
        except ValueError:
            return
        if not times or t_val - times[-1] >= min_interval_sec:
            times.append(t_val)

    def _on_stdout(line: str) -> None:
        key, sep, val = line.partition("=")
        if not sep:
            return
        k = key.strip()
        v = val.strip()
        if k == "out_time":
            progress_state["out_time"] = v
        elif k == "speed":
            progress_state["speed"] = v
        elif k == "progress" and v == "continue":
            now = time.monotonic()
            out_t = progress_state.get("out_time") or ""
            if out_t and out_t != "N/A" and (now - last_progress_log[0] >= 2.0):
                last_progress_log[0] = now
                sp = progress_state.get("speed") or ""
                sp_part = f" speed={sp}" if sp and sp != "N/A" else ""
                log_fn("INFO", f"Scene detection progress: time={out_t}{sp_part} cuts={len(times)}")

    result = run_cmd_fn(
        cmd,
        timeout=timeout,
        stall_timeout=180.0,
        on_stdout_line=_on_stdout,
        on_stderr_line=_on_stderr,
    )
    return int(result.returncode), times


def get_scene_changes(
    video_path: str,
    threshold: float,
    min_interval_sec: float,
    executable: str = "ffmpeg",
    *,
    hwaccel: str = "auto",
    timeout: float | None = None,
    duration_sec: float | None = None,
) -> list[float] | None:
    if not video_path or not os.path.isfile(video_path):
        return []
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    effective_timeout = (
        float(timeout)
        if timeout is not None
        else max(900.0, float(duration_sec or 0.0) * 0.5 + 300.0)
    )
    use_cuda = hwaccel == "cuda" or (hwaccel == "auto" and ffmpeg_supports_cuda_scene_scale(executable))
    mode_label = "CUDA" if use_cuda else "CPU"
    log_fn("INFO", f"Scene detection: threshold={threshold:.2f} mode={mode_label}")

    if use_cuda:
        cuda_cmd = build_scene_detection_command(video_path, threshold, executable=executable, use_cuda=True)
        try:
            rc, times = _run_scene_detection_pass(cuda_cmd, min_interval_sec, timeout=effective_timeout)
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return None
        if rc == 0:
            return times
        log_fn("INFO", f"Scene detection: CUDA pass exited with code {rc}; falling back to CPU")

    cpu_cmd = build_scene_detection_command(video_path, threshold, executable=executable, use_cuda=False)
    try:
        rc, times = _run_scene_detection_pass(cpu_cmd, min_interval_sec, timeout=effective_timeout)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return None
    if rc != 0:
        log_fn("WARNING", f"Scene detection failed: ffmpeg exit code {rc}")
        return None
    return times


_ORIG_GET_SCENE_CHANGES = get_scene_changes


def scene_timecode(seconds: float) -> str:
    total_ms = max(0, int(round(float(seconds) * 1000)))
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def scenechange_text(times: list[float]) -> str:
    return "".join(f"{float(t):.6f}\n" for t in times)


def write_scene_change_sidecars(
    ctx: TranscriptContext,
    video_path: str,
    options: SceneDetectionOptions,
    scene_changes: list[float],
    *,
    scene_input_key: str = "",
) -> None:
    payload = {
        "scene_input_key": scene_input_key,
        "video": os.path.abspath(video_path) if video_path else "",
        "fps": options.fps,
        "threshold": options.scene_threshold,
        "min_interval_sec": options.min_scene_interval_frames * (1.0 / options.fps),
        "scene_changes": [
            {
                "index": idx,
                "time": round(float(t), 6),
                "frame": int(round(float(t) * options.fps)),
                "timecode": scene_timecode(float(t)),
            }
            for idx, t in enumerate(scene_changes, 1)
        ],
    }
    # The JSON is the cache gate; write the plain time list first so a failure
    # cannot leave a new JSON identity next to a stale scenechange.txt.
    atomic_write_text(ctx.scenechange_txt, scenechange_text(scene_changes))
    atomic_write_json(ctx.scenes_json, payload)


_ORIG_WRITE_SCENE_CHANGE_SIDECARS = write_scene_change_sidecars


@logged_stage("scene_detection")
def detect_project_scenes(ctx, video_path, options):
    """Detect and cache scene changes without reading or modifying subtitles."""
    if not video_path or not os.path.isfile(video_path):
        return []
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    get_fps_fn = resolve_compat("get_frame_rate", get_frame_rate, _ORIG_GET_FRAME_RATE)
    get_scenes_fn = resolve_compat("get_scene_changes", get_scene_changes, _ORIG_GET_SCENE_CHANGES)
    write_sidecars_fn = resolve_compat(
        "write_scene_change_sidecars", write_scene_change_sidecars, _ORIG_WRITE_SCENE_CHANGE_SIDECARS
    )

    stat = os.stat(video_path)
    options.fps = get_fps_fn(video_path, options.ffprobe_path)
    identity = json_sha256(
        {
            "video": os.path.abspath(video_path),
            "size": stat.st_size,
            "mtime_ns": stat.st_mtime_ns,
            "threshold": options.scene_threshold,
            "min_interval_frames": options.min_scene_interval_frames,
            "fps": options.fps,
            "ffmpeg": options.ffmpeg_path,
            "ffprobe": options.ffprobe_path,
        }
    )
    try:
        cached = read_json_object(ctx.scenes_json)
        if cached.get("scene_input_key") == identity and os.path.isfile(ctx.scenechange_txt):
            times = [float(row["time"]) for row in cached["scene_changes"]]
            if _read_text_file(ctx.scenechange_txt) == scenechange_text(times):
                return times
    except (OSError, ValueError, KeyError, TypeError):
        pass
    duration_sec = get_media_duration(video_path, options.ffprobe_path)
    scene_kwargs: dict[str, Any] = {"executable": options.ffmpeg_path}
    if duration_sec > 0:
        scene_kwargs["duration_sec"] = duration_sec
    changes = get_scenes_fn(
        video_path,
        options.scene_threshold,
        options.min_scene_interval_frames / options.fps,
        **scene_kwargs,
    )
    if changes is None:
        log_fn("WARNING", "Scene detection failed; sidecars were not updated")
        return []
    write_sidecars_fn(ctx, video_path, options, changes, scene_input_key=identity)
    return changes
