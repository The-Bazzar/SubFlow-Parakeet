"""Sandboxed video frame inspection for AI Harness visual disambiguation."""

from __future__ import annotations

import hashlib
import math
import uuid
from pathlib import Path
from typing import Any

from ..facade_compat import resolve_module_compat
from ..process import capture_command
from .bundle import verify_input_integrity


DEFAULT_MAX_INSPECT_FRAMES = 24
INSPECT_FRAME_TIMEOUT_SECONDS = 10.0
_ORIG_CAPTURE_COMMAND = capture_command
_ARBITER_MODULE = "subtitle_translation.harness.arbiter"


def _parse_crop_spec(raw: str | None) -> tuple[float, float, float, float] | None:
    if raw is None or not str(raw).strip():
        return None
    parts = [p.strip() for p in str(raw).split(",")]
    if len(parts) != 4:
        raise ValueError("crop must have 4 comma-separated floats: left,top,right,bottom")
    vals = tuple(float(p) for p in parts)
    if any(not math.isfinite(v) for v in vals):
        raise ValueError("crop coordinates must be finite numbers")
    left, top, right, bottom = vals
    if not (0.0 <= left < right <= 1.0 and 0.0 <= top < bottom <= 1.0):
        raise ValueError("crop coordinates must satisfy 0 <= left < right <= 1 and 0 <= top < bottom <= 1")
    return left, top, right, bottom


def build_inspect_frame_filter(crop: tuple[float, float, float, float] | None) -> str:
    """Build FFmpeg video filter for preview frame extraction with optional normalized crop zoom."""
    if crop is None:
        return "scale=1280:720:force_original_aspect_ratio=decrease"
    left, top, right, bottom = crop
    x = f"floor(iw*{left})"
    y = f"floor(ih*{top})"
    w = f"ceil(iw*{right})-{x}"
    h = f"ceil(ih*{bottom})-{y}"
    return (
        f"crop=w={w}:h={h}:x={x}:y={y}:exact=1,"
        "scale=w='clip(round(720*iw/ih),1,1280)':h='clip(round(1280*ih/iw),1,720)'"
    )


def run_inspect_frame(job_dir: Path, *, at: float, crop: str | None = None) -> dict[str, Any]:
    """Read-only sandboxed video frame extraction for AI Harness visual disambiguation."""
    try:
        manifest = verify_input_integrity(job_dir)
    except (OSError, ValueError) as error:
        return {"ok": False, "stage": "inspect-frame", "reason": "invalid_manifest", "message": str(error)}

    video_str = str(manifest.get("video_path") or "").strip()
    if not video_str or not Path(video_str).is_file():
        return {
            "ok": False,
            "stage": "inspect-frame",
            "reason": "no_video",
            "message": "No source video file is bound to this harness job.",
        }

    try:
        ts = float(at)
    except (TypeError, ValueError):
        return {"ok": False, "stage": "inspect-frame", "reason": "invalid_timestamp", "message": "Timestamp must be a finite number."}
    if not math.isfinite(ts) or ts < 0.0:
        return {
            "ok": False,
            "stage": "inspect-frame",
            "reason": "timestamp_out_of_range",
            "message": f"Timestamp must be >= 0, got {at!r}",
        }
    max_sec = float(manifest.get("max_video_seconds") or 0.0)
    if max_sec > 0.0 and ts > max_sec + 30.0:
        return {
            "ok": False,
            "stage": "inspect-frame",
            "reason": "timestamp_out_of_range",
            "message": f"Timestamp {ts:.2f}s exceeds job timeline bound ({max_sec + 30.0:.2f}s).",
        }

    try:
        parsed_crop = _parse_crop_spec(crop)
    except ValueError as error:
        return {"ok": False, "stage": "inspect-frame", "reason": "invalid_crop", "message": str(error)}

    snapped = round(ts * 12.0) / 12.0
    crop_key = "" if parsed_crop is None else ",".join(f"{v:.4f}" for v in parsed_crop)
    digest = hashlib.sha256(f"{snapped:.6f}|{crop_key}".encode("utf-8")).hexdigest()[:16]

    frames_dir = job_dir / "out" / "_frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    out_path = frames_dir / f"{digest}.jpg"
    rel_path = f"out/_frames/{digest}.jpg"

    if out_path.is_file() and out_path.stat().st_size > 0:
        return {
            "ok": True,
            "stage": "inspect-frame",
            "path": rel_path,
            "timestamp": snapped,
            "cached": True,
        }

    max_frames = int(manifest.get("max_inspect_frames", DEFAULT_MAX_INSPECT_FRAMES))
    used_frames = sum(1 for p in frames_dir.glob("*.jpg") if p.is_file() and not p.name.startswith("."))
    if max_frames <= 0 or used_frames >= max_frames:
        return {
            "ok": False,
            "stage": "inspect-frame",
            "reason": "quota_exceeded",
            "limit": max_frames,
            "used": used_frames,
            "message": f"Frame inspection quota reached ({used_frames}/{max_frames}).",
        }

    ffmpeg = str(manifest.get("ffmpeg_executable") or "ffmpeg")
    vf = build_inspect_frame_filter(parsed_crop)
    tmp_path = frames_dir / f".{digest}.{uuid.uuid4().hex}.jpg"
    cmd = [
        ffmpeg,
        "-nostdin",
        "-v",
        "error",
        "-ss",
        f"{snapped:.6f}",
        "-threads",
        "2",
        "-i",
        video_str,
        "-vf",
        vf,
        "-q:v",
        "3",
        "-frames:v",
        "1",
        "-y",
        str(tmp_path),
    ]
    capture_fn = resolve_module_compat(_ARBITER_MODULE, "capture_command", capture_command, _ORIG_CAPTURE_COMMAND)
    try:
        res = capture_fn(cmd, cwd=frames_dir, timeout=INSPECT_FRAME_TIMEOUT_SECONDS)
        if res.returncode != 0 or not tmp_path.is_file() or tmp_path.stat().st_size == 0:
            detail = (res.stderr or res.stdout or f"ffmpeg exit {res.returncode}").strip()
            return {
                "ok": False,
                "stage": "inspect-frame",
                "reason": "extract_failed",
                "message": detail[:300],
            }
        tmp_path.replace(out_path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink()

    return {
        "ok": True,
        "stage": "inspect-frame",
        "path": rel_path,
        "timestamp": snapped,
        "cached": False,
    }
