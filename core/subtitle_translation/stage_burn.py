"""Subtitle hard-burn stage supporting FFmpeg (with HDR adaptation) and mpv backends."""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Sequence
from pathlib import Path

from .audio_select import resolve_audio_selection
from .config import ProjectConfig
from .events import emit_artifact, emit_stage_progress
from .facade_compat import resolve_module_compat
from .hdr_ass import build_hdr_burn_ass, ffmpeg_color_passthrough_args, is_hdr_video, probe_video_stream
from .process import capture_command, run_command
from .project_logging import log, logged_stage
from .stage_common import (
    _FASTSTART_EXTS,
    StageResult,
    _absolute,
    _ffprobe_path,
    escape_ffmpeg_filter_path,
)

_STAGES_MODULE = "subtitle_translation.stages"
_ORIG_CAPTURE_COMMAND = capture_command
_ORIG_RUN_COMMAND = run_command
_ORIG_PROBE_VIDEO_STREAM = probe_video_stream


def _source_bitrate_kbps(video: Path, ffprobe: str) -> int:
    capture_fn = resolve_module_compat(_STAGES_MODULE, "capture_command", capture_command, _ORIG_CAPTURE_COMMAND)
    for arguments in (
        ["-v", "error", "-select_streams", "v:0", "-show_entries", "stream=bit_rate", "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
        ["-v", "error", "-show_entries", "format=bit_rate", "-of", "default=noprint_wrappers=1:nokey=1", str(video)],
    ):
        result = capture_fn([ffprobe, *arguments])
        try:
            value = int(float(result.stdout.strip().splitlines()[0]))
        except (IndexError, ValueError):
            value = 0
        if value > 0:
            return max(1, (value + 999) // 1000)
    duration_result = capture_fn([
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(video),
    ])
    try:
        duration = float(duration_result.stdout.strip().splitlines()[0])
    except (IndexError, ValueError):
        duration = 0.0
    if duration > 0:
        return max(1, int((video.stat().st_size * 8 / duration) / 1000 + 0.999))
    return 0


_ORIG_SOURCE_BITRATE_KBPS = _source_bitrate_kbps


def _encode_options(value: str) -> list[str]:
    result: list[str] = []
    for part in value.split(","):
        item = part.strip()
        if not item:
            continue
        if "=" not in item:
            result.extend(["-qp", item])
            continue
        key, option_value = item.split("=", 1)
        result.extend(["-b:v" if key in {"b", "b:v"} else f"-{key}", option_value])
    return result


@logged_stage("burn")
def burn_video(
    video: str | Path,
    subtitle: str | Path,
    config: ProjectConfig,
    *,
    output: str = "",
    ovc: str = "",
    ovcopts: str = "",
    oac: str = "",
    resolution: str = "",
    backend: str = "",
    extra_args: Sequence[str] = (),
    dry_run: bool = False,
) -> StageResult:
    run_fn = resolve_module_compat(_STAGES_MODULE, "run_command", run_command, _ORIG_RUN_COMMAND)
    probe_fn = resolve_module_compat(_STAGES_MODULE, "probe_video_stream", probe_video_stream, _ORIG_PROBE_VIDEO_STREAM)
    bitrate_fn = resolve_module_compat(_STAGES_MODULE, "_source_bitrate_kbps", _source_bitrate_kbps, _ORIG_SOURCE_BITRATE_KBPS)

    video_path = _absolute(video)
    subtitle_path = _absolute(subtitle)
    if not video_path.is_file():
        return StageResult.fail(1, f"video file not found: {video_path}")
    if not subtitle_path.is_file():
        return StageResult.fail(1, f"subtitle file not found: {subtitle_path}")
    normalized_backend = (backend or config.get("BURN_BACKEND", "ffmpeg")).strip().lower() or "ffmpeg"
    if not extra_args:
        try:
            extra_args = json.loads(config.get("BURN_EXTRA_ARGS_JSON", "[]") or "[]")
            if not isinstance(extra_args, list) or any(not isinstance(arg, str) for arg in extra_args):
                raise ValueError("BURN_EXTRA_ARGS_JSON must be a JSON array of strings")
        except ValueError as error:
            return StageResult.fail(2, str(error))
    if normalized_backend not in {"ffmpeg", "mpv"}:
        return StageResult.fail(2, f"unsupported burn backend: {backend}")
    tool_key = (
        ("MPV_PATH_WIN" if os.name == "nt" else "MPV_PATH_LINUX")
        if normalized_backend == "mpv"
        else ("FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX")
    )
    tool = config.resolve_tool(tool_key, normalized_backend)
    if not tool:
        return StageResult.fail(127, f"{normalized_backend} command not found")
    output_path = _absolute(output) if output else video_path.parent / "burned.mkv"
    ovc = ovc or config.get("BURN_OVC", "hevc_nvenc")
    ovcopts = ovcopts or config.get("BURN_OVCOPTS", "source-bitrate")
    oac = oac or config.get("BURN_OAC", "aac")
    if ovcopts.strip().lower() in {"source", "source-bitrate", "source_bitrate", "match-source", "auto"}:
        ffmpeg_for_probe = (
            config.resolve_tool("FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "ffmpeg")
            if normalized_backend == "mpv"
            else tool
        )
        bitrate = bitrate_fn(video_path, _ffprobe_path(ffmpeg_for_probe or tool))
        if bitrate:
            prefix = "rc=vbr," if "nvenc" in ovc.lower() else ""
            ovcopts = f"{prefix}b={bitrate}k,maxrate={int(bitrate * 1.25)}k,bufsize={bitrate * 2}k"
        else:
            ovcopts = "qp=20"
    temp_hdr_ass: Path | None = None
    try:
        if normalized_backend == "mpv":
            command = [
                tool,
                str(video_path),
                f"--o={output_path}",
                f"--ovc={ovc}",
                f"--ovcopts={ovcopts}",
                f"--oac={oac}",
                f"--sub-file={subtitle_path}",
            ]
            if resolution:
                parts = resolution.lower().split("x", 1)
                if len(parts) == 2 and all(parts):
                    width, height = parts
                    command.append(
                        "--vf-add=lavfi="
                        f"[scale={width}:{height}:force_original_aspect_ratio=decrease,"
                        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2]"
                    )
        else:
            ffprobe_bin = _ffprobe_path(tool)
            video_meta = probe_fn(video_path, ffprobe=ffprobe_bin)
            burn_subtitle = subtitle_path
            if video_meta and is_hdr_video(video_meta):
                adapted_text = build_hdr_burn_ass(subtitle_path.read_text(encoding="utf-8-sig"), video_meta)
                temp_hdr_ass = output_path.parent / f".{subtitle_path.stem}.hdr.{uuid.uuid4().hex}.ass"
                temp_hdr_ass.write_text(adapted_text, encoding="utf-8")
                burn_subtitle = temp_hdr_ass
                log("INFO", f"HDR ({video_meta.get('color_transfer')}) detected; using temporary 203-nit reference white ASS copy")
            escaped_subtitle = escape_ffmpeg_filter_path(burn_subtitle)
            video_filter = f"ass='{escaped_subtitle}'"
            if resolution:
                parts = resolution.lower().split("x", 1)
                if len(parts) == 2 and all(parts):
                    width, height = parts
                    video_filter += f",scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2"
            audio_sel = resolve_audio_selection(
                video_path,
                ffprobe=ffprobe_bin,
                preferred_language=config.get("SOURCE_LANG", ""),
            )
            color_args = ffmpeg_color_passthrough_args(video_meta, encoder=ovc)
            faststart_args = ["-movflags", "+faststart"] if output_path.suffix.lower() in _FASTSTART_EXTS else []
            command = [
                tool,
                "-i",
                str(video_path),
                "-vf",
                video_filter,
                "-c:v:0",
                ovc,
                "-c:v:1",
                "copy",
                *color_args,
                *_encode_options(ovcopts),
                "-c:a",
                oac,
                "-map",
                "0:v:0?",
                "-map",
                audio_sel.map_spec,
                "-map",
                "0:v:1?",
                "-map_metadata",
                "0",
                "-disposition:v:1",
                "attached_pic",
                *faststart_args,
                "-y",
                str(output_path),
            ]
        command.extend(str(arg) for arg in extra_args)
        if dry_run:
            log("INFO", '[DRY RUN] ' + ' '.join(command))
            return StageResult.ok()
        emit_stage_progress("burn", 5, detail=f"使用 {normalized_backend} ({ovc}) 硬压字幕…")
        result = run_fn(command, cwd=video_path.parent, label=f"{normalized_backend} burn")
        if result.returncode != 0:
            return StageResult.fail(result.returncode, f"{normalized_backend} subtitle burn failed", result.args)
        if not output_path.is_file() or output_path.stat().st_size == 0:
            return StageResult.fail(1, f"ffmpeg did not create a non-empty output: {output_path}", result.args)
        emit_artifact("OUTPUT_BURNED", output_path.resolve(), stage="burn")
        return StageResult.ok(burned_video=str(output_path.resolve()))
    finally:
        if temp_hdr_ass is not None and temp_hdr_ass.exists():
            temp_hdr_ass.unlink()
