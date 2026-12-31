"""Multi-format subtitle export (WebVTT, Bilingual/Target SRT, TXT, Markdown, CSV, FCPXML) and scene cuts loader."""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from collections.abc import Mapping
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from ..artifacts import atomic_write_text, read_json_object
from ..display_timing import DisplayTimingConfig, apply_display_timing
from ..zh_punctuation import (
    convert_zh_variant,
    is_chinese_lang,
    normalize_zh_subtitle_text,
    should_normalize_zh_punctuation,
)
from .project_scanner import VIDEO_EXTS, _classify_project_dir

logger = logging.getLogger(__name__)

EXPORT_FORMATS = frozenset({
    "vtt",
    "srt_bilingual",
    "srt_target",
    "txt_bilingual",
    "markdown",
    "fcpxml",
    "csv",
})

_STANDARD_FCPXML_RATES: tuple[tuple[int, int], ...] = (
    (24000, 1001),
    (24, 1),
    (25, 1),
    (30000, 1001),
    (30, 1),
    (50, 1),
    (60000, 1001),
    (60, 1),
)
_FPS_ALIAS_MAP: dict[str, tuple[int, int]] = {
    "23.976": (24000, 1001),
    "23.98": (24000, 1001),
    "24": (24, 1),
    "25": (25, 1),
    "29.97": (30000, 1001),
    "30": (30, 1),
    "50": (50, 1),
    "59.94": (60000, 1001),
    "60": (60, 1),
}
_FPS_FORMAT_LABELS: dict[tuple[int, int], str] = {
    (24000, 1001): "2398",
    (24, 1): "24",
    (25, 1): "25",
    (30000, 1001): "2997",
    (30, 1): "30",
    (50, 1): "50",
    (60000, 1001): "5994",
    (60, 1): "60",
}
_FPS_DISPLAY_LABELS: dict[tuple[int, int], str] = {
    (24000, 1001): "23.976",
    (30000, 1001): "29.97",
    (60000, 1001): "59.94",
}
_RES_FORMAT_LABELS: dict[tuple[int, int], str] = {
    (1280, 720): "720p",
    (1920, 1080): "1080p",
    (2560, 1440): "1440p",
    (3840, 2160): "2160p",
}
_DROP_FRAME_SPECS: dict[tuple[int, int], tuple[int, int]] = {
    (30000, 1001): (30, 2),
    (60000, 1001): (60, 4),
}
_TIMECODE_RE = re.compile(r"^(\d{1,3}):([0-5]\d):([0-5]\d)([:;])(\d{2,3})$")
_EXP_RE = re.compile(r"[eE]([+-]?\d+)")
_ILLEGAL_XML_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_MAX_NUMERIC_TOKEN_LEN = 64
_DEFAULT_FPS = (30000, 1001)
_MAX_DIMENSION = 16384


def _strip_illegal_xml_chars(text: str) -> str:
    return _ILLEGAL_XML_CHARS_RE.sub("", text)


def _parse_bounded_fraction(text: str, label: str) -> Fraction:
    if len(text) > _MAX_NUMERIC_TOKEN_LEN:
        raise ValueError(f"Invalid {label}: value too long")
    exp_match = _EXP_RE.search(text)
    if exp_match:
        try:
            exp_val = int(exp_match.group(1))
        except ValueError as exc:
            raise ValueError(f"Invalid {label}: {text!r}") from exc
        if abs(exp_val) > 12:
            raise ValueError(f"Invalid {label} (exponent out of range): {text!r}")
    try:
        frac = Fraction(text)
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        raise ValueError(f"Invalid {label}: {text!r}") from exc
    return frac


@dataclass(frozen=True)
class FcpxmlTimelineSpec:
    """Rational frame-rate, dimension, and starting timecode metadata for FCPXML 1.9 export."""

    fps_num: int = 30000
    fps_den: int = 1001
    width: int = 1920
    height: int = 1080
    start_tc_seconds: float = 0.0
    source: str = "fallback"  # "explicit" | "probed" | "fallback"
    vfr_detected: bool = False
    note: str = ""
    drop_frame: bool = False


@dataclass
class _ExportCue:
    start: float
    end: float
    en: str
    zh: str


def _parse_stream_rational(raw: Any) -> Fraction | None:
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text or "/" not in text:
        return None
    num_s, den_s = text.split("/", 1)
    try:
        num = int(num_s.strip())
        den = int(den_s.strip())
    except ValueError:
        return None
    if num <= 0 or den <= 0:
        return None
    return Fraction(num, den)


def _is_sane_fps(rate: Fraction | None) -> bool:
    if rate is None:
        return False
    try:
        val = float(rate)
    except OverflowError:
        return False
    return math.isfinite(val) and 1.0 <= val <= 240.0


def _snap_to_standard_fps(rate: Fraction) -> tuple[int, int]:
    target = float(rate)
    best_num, best_den = min(
        _STANDARD_FCPXML_RATES,
        key=lambda pair: abs((pair[0] / pair[1]) - target),
    )
    return best_num, best_den


def parse_fps_rational(value: str | int | float) -> tuple[int, int]:
    """Parse a standard FPS alias, float, or positive rational string into canonical ``(fps_num, fps_den)``."""
    if isinstance(value, bool):
        raise ValueError(f"Invalid FPS value: {value!r}")
    text = str(value).strip()
    if not text:
        raise ValueError("FPS value cannot be empty")
    if len(text) > _MAX_NUMERIC_TOKEN_LEN:
        raise ValueError(f"Invalid FPS value: {value!r}")
    if text in _FPS_ALIAS_MAP:
        return _FPS_ALIAS_MAP[text]
    if "/" in text:
        parsed = _parse_stream_rational(text)
        if not _is_sane_fps(parsed):
            raise ValueError(f"Invalid rational FPS: {value!r}")
        assert parsed is not None
        return parsed.numerator, parsed.denominator
    dec = _parse_bounded_fraction(text, "FPS value")
    if not _is_sane_fps(dec):
        raise ValueError(f"FPS out of supported range [1, 240]: {value!r}")
    try:
        dec_val = float(dec)
    except OverflowError as exc:
        raise ValueError(f"FPS out of supported range [1, 240]: {value!r}") from exc
    # Snap decimal NTSC approximations (e.g. 23.976024) to canonical broadcast rates
    for std_num, std_den in _STANDARD_FCPXML_RATES:
        std_val = std_num / std_den
        if abs(dec_val - std_val) / std_val < 0.0005:
            return std_num, std_den
    return dec.numerator, dec.denominator


def _format_fps_label(fps_num: int, fps_den: int) -> str:
    pair = (fps_num, fps_den)
    if pair in _FPS_DISPLAY_LABELS:
        return _FPS_DISPLAY_LABELS[pair]
    if fps_den == 1:
        return str(fps_num)
    return f"{fps_num / fps_den:.3f}".rstrip("0").rstrip(".")


def _fcpxml_format_name(spec: FcpxmlTimelineSpec) -> str:
    res_label = _RES_FORMAT_LABELS.get((spec.width, spec.height), f"{spec.width}x{spec.height}p")
    fps_label = _FPS_FORMAT_LABELS.get((spec.fps_num, spec.fps_den), str(round(spec.fps_num / spec.fps_den)))
    return f"FFVideoFormat{res_label}{fps_label}"


def _fmt_fcpxml_time(frames: int, fps_num: int, fps_den: int) -> str:
    if frames <= 0:
        return "0s"
    return f"{frames * fps_den}/{fps_num}s"


def _parse_timecode_with_flag(
    value: str | int | float,
    fps_num: int = 30000,
    fps_den: int = 1001,
) -> tuple[float, bool]:
    """Parse ``HH:MM:SS[:;]FF`` or non-negative seconds into ``(seconds, drop_frame)``."""
    if isinstance(value, bool):
        raise ValueError(f"Invalid timecode value: {value!r}")
    if isinstance(value, (int, float)):
        try:
            sec = float(value)
        except OverflowError as exc:
            raise ValueError(f"Invalid start timecode seconds: {value!r}") from exc
        if not math.isfinite(sec) or sec < 0.0:
            raise ValueError(f"Invalid start timecode seconds: {value!r}")
        return sec, False
    text = str(value).strip()
    if not text:
        raise ValueError("Timecode value cannot be empty")
    if len(text) > _MAX_NUMERIC_TOKEN_LEN:
        raise ValueError(f"Invalid start timecode: {value!r}")
    match = _TIMECODE_RE.match(text)
    if match:
        hh, mm, ss, sep, ff_raw = (
            int(match.group(1)),
            int(match.group(2)),
            int(match.group(3)),
            match.group(4),
            match.group(5),
        )
        nominal_fps = max(1, round(fps_num / fps_den))
        max_frame_digits = max(2, len(str(max(0, nominal_fps - 1))))
        if len(ff_raw) > max_frame_digits:
            raise ValueError(f"Timecode frame field has too many digits for {nominal_fps} fps: {text}")
        ff = int(ff_raw)
        if ff >= nominal_fps:
            raise ValueError(f"Timecode frame {ff} out of range for {nominal_fps} fps: {text}")
        is_df = sep == ";"
        if is_df:
            df_spec = _DROP_FRAME_SPECS.get((fps_num, fps_den))
            if df_spec is None:
                raise ValueError(f"Drop-frame timecode requires 29.97 or 59.94 fps: {text}")
            nom, drop_per_min = df_spec
            if mm % 10 != 0 and ss == 0 and ff < drop_per_min:
                raise ValueError(f"Invalid dropped frame label in drop-frame timecode: {text}")
            total_minutes = hh * 60 + mm
            total_frames = ((hh * 3600) + (mm * 60) + ss) * nom + ff - drop_per_min * (
                total_minutes - total_minutes // 10
            )
        else:
            total_frames = ((hh * 3600) + (mm * 60) + ss) * nominal_fps + ff
        return float(Fraction(total_frames * fps_den, fps_num)), is_df

    frac = _parse_bounded_fraction(text, "start timecode")
    if frac < 0:
        raise ValueError(f"Start timecode cannot be negative: {value!r}")
    try:
        sec_out = float(frac)
    except OverflowError as exc:
        raise ValueError(f"Invalid start timecode: {value!r}") from exc
    if not math.isfinite(sec_out):
        raise ValueError(f"Invalid start timecode: {value!r}")
    return sec_out, False


def parse_timecode_to_seconds(
    value: str | int | float,
    fps_num: int = 30000,
    fps_den: int = 1001,
) -> float:
    """Parse ``HH:MM:SS[:;]FF`` or non-negative seconds into frame-exact timeline seconds."""
    seconds, _ = _parse_timecode_with_flag(value, fps_num, fps_den)
    return seconds


def _format_timecode_from_frames(
    frames: int,
    fps_num: int,
    fps_den: int,
    *,
    drop_frame: bool = False,
) -> str:
    safe_frames = max(0, int(frames))
    df_spec = _DROP_FRAME_SPECS.get((fps_num, fps_den)) if drop_frame else None
    if df_spec is not None:
        nom, drop_per_min = df_spec
        frames_per_10min = nom * 600 - drop_per_min * 9
        frames_per_min = nom * 60 - drop_per_min
        ten_min_blocks, rem = divmod(safe_frames, frames_per_10min)
        extra_drops = 0 if rem < drop_per_min else drop_per_min * ((rem - drop_per_min) // frames_per_min)
        adj = safe_frames + drop_per_min * 9 * ten_min_blocks + extra_drops
        ff = adj % nom
        total_sec = adj // nom
        ss = total_sec % 60
        mm = (total_sec // 60) % 60
        hh = total_sec // 3600
        return f"{hh:02d}:{mm:02d}:{ss:02d};{ff:02d}"

    nominal_fps = max(1, round(fps_num / fps_den))
    frame_digits = max(2, len(str(max(0, nominal_fps - 1))))
    ff = safe_frames % nominal_fps
    total_sec = safe_frames // nominal_fps
    ss = total_sec % 60
    mm = (total_sec // 60) % 60
    hh = total_sec // 3600
    return f"{hh:02d}:{mm:02d}:{ss:02d}:{ff:0{frame_digits}d}"


format_timecode_from_frames = _format_timecode_from_frames


def _spec_to_metadata(spec: FcpxmlTimelineSpec) -> dict[str, Any]:
    fps = Fraction(spec.fps_num, spec.fps_den)
    tc_frames = max(0, int(round(Fraction(str(max(0.0, float(spec.start_tc_seconds)))) * fps)))
    use_df = bool(spec.drop_frame and (spec.fps_num, spec.fps_den) in _DROP_FRAME_SPECS)
    return {
        "fps_num": spec.fps_num,
        "fps_den": spec.fps_den,
        "fps_label": _format_fps_label(spec.fps_num, spec.fps_den),
        "width": spec.width,
        "height": spec.height,
        "start_tc": _format_timecode_from_frames(tc_frames, spec.fps_num, spec.fps_den, drop_frame=use_df),
        "start_tc_seconds": round(float(Fraction(tc_frames * spec.fps_den, spec.fps_num)), 6),
        "source": spec.source,
        "vfr_detected": spec.vfr_detected,
        "note": spec.note,
    }


def _resolve_ffprobe_from_env(env: Mapping[str, str] | None) -> str:
    env_map = env or {}
    ffprobe_keys = ("FFPROBE_PATH_WIN" if os.name == "nt" else "FFPROBE_PATH_LINUX", "FFPROBE_PATH")
    for key in ffprobe_keys:
        raw = str(env_map.get(key) or "").strip()
        if raw:
            cand = Path(raw).expanduser()
            if cand.is_file():
                return str(cand.resolve())
            found = shutil.which(raw)
            if found:
                return found
    ffmpeg_keys = ("FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "FFMPEG_PATH")
    for key in ffmpeg_keys:
        raw = str(env_map.get(key) or "").strip()
        if raw:
            ffmpeg_path = Path(raw).expanduser()
            if ffmpeg_path.is_file():
                sibling_name = f"ffprobe{ffmpeg_path.suffix}" if ffmpeg_path.suffix else "ffprobe"
                sibling = ffmpeg_path.with_name(sibling_name)
                if sibling.is_file():
                    return str(sibling.resolve())
            elif ffmpeg_path.is_dir():
                exe = "ffprobe.exe" if os.name == "nt" else "ffprobe"
                for sub in (ffmpeg_path / exe, ffmpeg_path / "bin" / exe):
                    if sub.is_file():
                        return str(sub.resolve())
    return shutil.which("ffprobe") or "ffprobe"


def _find_sibling_video(subtitle_json_path: Path, stem: str) -> Path | None:
    folder = subtitle_json_path.parent
    edit_proxy = folder / f"{stem}.mkv"
    if edit_proxy.is_file():
        return edit_proxy
    classified = _classify_project_dir(folder, is_workspace_root=True, only_standard=False)
    videos = (classified or {}).get("artifacts", {}).get("videos") or []
    stem_lower = stem.lower()
    prefix = f"{stem_lower}."
    direct_matches: list[Path] = []
    original_matches: list[Path] = []
    for video in videos:
        name_lower = str(video.get("name", "")).lower()
        if not name_lower.startswith(prefix):
            continue
        tail = name_lower[len(prefix) :]
        if not tail:
            continue
        if f".{tail}" in VIDEO_EXTS:
            direct_matches.append(Path(str(video["path"])))
        elif tail.startswith("original.") and f".{tail[len('original.'):]}" in VIDEO_EXTS:
            original_matches.append(Path(str(video["path"])))
    if direct_matches:
        return direct_matches[0]
    if original_matches:
        return original_matches[0]
    return None


def probe_video_timeline_spec(
    video_path: Path,
    *,
    ffprobe_exe: str = "ffprobe",
) -> FcpxmlTimelineSpec | None:
    """Probe a video file's dimensions, rational frame rate, VFR status, and starting timecode via ffprobe."""
    cmd = [
        ffprobe_exe,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,r_frame_rate,avg_frame_rate:stream_tags=timecode:format_tags=timecode",
        "-of",
        "json",
        str(video_path),
    ]
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
            creationflags=creationflags,
        )
        if proc.returncode != 0:
            logger.debug("ffprobe exited with code %s for %s: %s", proc.returncode, video_path, proc.stderr.strip())
            return None
        data = json.loads(proc.stdout or "{}")
        if not isinstance(data, dict):
            return None
        streams = data.get("streams")
        if not isinstance(streams, list) or not streams or not isinstance(streams[0], dict):
            return None
        stream = streams[0]
        raw_w = stream.get("width")
        raw_h = stream.get("height")
        if not isinstance(raw_w, int) or isinstance(raw_w, bool) or not isinstance(raw_h, int) or isinstance(raw_h, bool):
            return None
        if raw_w <= 0 or raw_h <= 0:
            return None

        r_rate = _parse_stream_rational(stream.get("r_frame_rate"))
        avg_rate = _parse_stream_rational(stream.get("avg_frame_rate"))
        r_sane = _is_sane_fps(r_rate)
        avg_sane = _is_sane_fps(avg_rate)

        vfr_detected = False
        note = ""
        if not r_sane:
            vfr_detected = True
            if avg_sane and avg_rate is not None:
                fps_num, fps_den = _snap_to_standard_fps(avg_rate)
                note = (
                    f"检测到异常/可变帧率（r_frame_rate={stream.get('r_frame_rate')}, "
                    f"avg_frame_rate={stream.get('avg_frame_rate')}），已回落至标准帧率 "
                    f"{_format_fps_label(fps_num, fps_den)} fps。"
                )
            else:
                fps_num, fps_den = _DEFAULT_FPS
                note = "无法读取有效恒定帧率，已回落至默认 29.97 fps。"
        elif avg_sane and r_rate is not None and avg_rate is not None:
            r_val = float(r_rate)
            avg_val = float(avg_rate)
            if abs(r_val - avg_val) / max(r_val, avg_val) > 0.02:
                vfr_detected = True
                fps_num, fps_den = _snap_to_standard_fps(avg_rate)
                note = (
                    f"检测到可变帧率（r={stream.get('r_frame_rate')}, avg={stream.get('avg_frame_rate')}），"
                    f"已近似为标准恒定帧率 {_format_fps_label(fps_num, fps_den)} fps。"
                )
            else:
                fps_num, fps_den = r_rate.numerator, r_rate.denominator
        else:
            assert r_rate is not None
            fps_num, fps_den = r_rate.numerator, r_rate.denominator

        # Snap near-NTSC broadcast fractions (e.g. 29970/1000 -> 30000/1001) on CFR streams
        if not vfr_detected:
            rate_val = fps_num / fps_den
            for std_num, std_den in _STANDARD_FCPXML_RATES:
                std_val = std_num / std_den
                if abs(rate_val - std_val) / std_val < 0.0005:
                    fps_num, fps_den = std_num, std_den
                    break

        start_tc_seconds = 0.0
        drop_frame = False
        raw_stream_tags = stream.get("tags")
        stream_tags: dict[str, Any] = raw_stream_tags if isinstance(raw_stream_tags, dict) else {}
        raw_fmt_obj = data.get("format")
        fmt_obj: dict[str, Any] = raw_fmt_obj if isinstance(raw_fmt_obj, dict) else {}
        raw_fmt_tags = fmt_obj.get("tags")
        fmt_tags: dict[str, Any] = raw_fmt_tags if isinstance(raw_fmt_tags, dict) else {}
        raw_tc = stream_tags.get("timecode") or fmt_tags.get("timecode")
        if isinstance(raw_tc, str) and raw_tc.strip():
            try:
                start_tc_seconds, drop_frame = _parse_timecode_with_flag(raw_tc.strip(), fps_num, fps_den)
            except (ValueError, ZeroDivisionError) as exc:
                logger.debug("Ignoring invalid probed timecode %r for %s: %s", raw_tc, video_path, exc)

        return FcpxmlTimelineSpec(
            fps_num=fps_num,
            fps_den=fps_den,
            width=raw_w,
            height=raw_h,
            start_tc_seconds=start_tc_seconds,
            source="probed",
            vfr_detected=vfr_detected,
            note=note,
            drop_frame=drop_frame,
        )
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, ZeroDivisionError) as exc:
        logger.debug("ffprobe timeline probe failed for %s: %s", video_path, exc)
        return None


def resolve_fcpxml_timeline(
    *,
    video_path: Path | None = None,
    env: Mapping[str, str] | None = None,
    fps: str | int | float | None = None,
    width: int | None = None,
    height: int | None = None,
    start_tc: str | int | float | None = None,
) -> FcpxmlTimelineSpec:
    """Resolve an ``FcpxmlTimelineSpec`` from explicit overrides, probed video metadata, or safe defaults."""
    has_fps = fps is not None and str(fps).strip() != ""
    has_width = width is not None
    has_height = height is not None
    has_tc = start_tc is not None and str(start_tc).strip() != ""
    all_explicit = has_fps and has_width and has_height and has_tc

    if has_width and (isinstance(width, bool) or not isinstance(width, int) or width <= 0 or width > _MAX_DIMENSION):
        raise ValueError(f"Invalid timeline width: {width!r}")
    if has_height and (isinstance(height, bool) or not isinstance(height, int) or height <= 0 or height > _MAX_DIMENSION):
        raise ValueError(f"Invalid timeline height: {height!r}")

    probed: FcpxmlTimelineSpec | None = None
    if not all_explicit and video_path is not None and video_path.is_file():
        ffprobe_exe = _resolve_ffprobe_from_env(env)
        probed = probe_video_timeline_spec(video_path, ffprobe_exe=ffprobe_exe)

    base = probed if probed is not None else FcpxmlTimelineSpec(source="fallback")
    fps_num, fps_den = parse_fps_rational(fps) if has_fps else (base.fps_num, base.fps_den)  # type: ignore[arg-type]
    resolved_width = width if has_width and width is not None else base.width
    resolved_height = height if has_height and height is not None else base.height

    if has_tc:
        start_tc_seconds, drop_frame = _parse_timecode_with_flag(start_tc, fps_num, fps_den)  # type: ignore[arg-type]
    else:
        start_tc_seconds = base.start_tc_seconds
        drop_frame = bool(base.drop_frame and (fps_num, fps_den) in _DROP_FRAME_SPECS)

    if has_fps or has_width or has_height or has_tc:
        vfr_detected = False if has_fps else base.vfr_detected
        note = "" if has_fps else base.note
        if (
            has_fps
            and not has_tc
            and probed is not None
            and probed.start_tc_seconds > 0.0
            and (fps_num, fps_den) != (probed.fps_num, probed.fps_den)
        ):
            converted_frames = max(
                0,
                int(round(Fraction(str(max(0.0, float(start_tc_seconds)))) * Fraction(fps_num, fps_den))),
            )
            converted_tc = _format_timecode_from_frames(
                converted_frames,
                fps_num,
                fps_den,
                drop_frame=drop_frame,
            )
            tc_note = (
                f"已按原视频起始秒数（{probed.start_tc_seconds:.3f}s）换算起始时间码为 {converted_tc}；"
                "如需指定固定时间码标签请手动填写起始时间码。"
            )
            note = f"{note} {tc_note}".strip() if note else tc_note
        if probed is None:
            fallback_fields: list[str] = []
            if not has_fps:
                fallback_fields.append(f"帧率 {_format_fps_label(fps_num, fps_den)} fps")
            if not has_width or not has_height:
                fallback_fields.append(f"分辨率 {resolved_width}×{resolved_height}")
            if fallback_fields:
                fallback_note = f"未探测到同名视频，{'、'.join(fallback_fields)} 使用默认值。"
                note = f"{note} {fallback_note}".strip() if note else fallback_note
        return FcpxmlTimelineSpec(
            fps_num=fps_num,
            fps_den=fps_den,
            width=resolved_width,
            height=resolved_height,
            start_tc_seconds=start_tc_seconds,
            source="explicit",
            vfr_detected=vfr_detected,
            note=note,
            drop_frame=drop_frame,
        )
    return base


def _fmt_srt_ts(seconds: float) -> str:
    total_ms = max(0, int(round(float(seconds) * 1000.0)))
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    s = total_sec % 60
    m = (total_sec // 60) % 60
    h = total_sec // 3600
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _fmt_vtt_ts(seconds: float) -> str:
    return _fmt_srt_ts(seconds).replace(",", ".")


def _fmt_short_ts(seconds: float) -> str:
    total_sec = max(0, int(float(seconds)))
    s = total_sec % 60
    m = (total_sec // 60) % 60
    h = total_sec // 3600
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def _to_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return default


def extract_cues_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Flatten subtitle JSON segments/split_events into ordered exportable cue dicts."""
    cues: list[dict[str, Any]] = []
    for seg in payload.get("segments") or []:
        if not isinstance(seg, dict):
            continue
        seg_start = _to_float(seg.get("start"), 0.0)
        seg_end = _to_float(seg.get("end"), seg_start)
        events = seg.get("split_events")
        if isinstance(events, list) and events:
            for ev in events:
                if not isinstance(ev, dict):
                    continue
                start = _to_float(ev.get("start"), seg_start)
                end = _to_float(ev.get("end"), seg_end)
                en = str(ev.get("display_en") or ev.get("en") or seg.get("text") or "").strip()
                zh = str(ev.get("zh") or seg.get("translation") or "").strip()
                cues.append({"start": start, "end": max(start, end), "en": en, "zh": zh})
        else:
            en = str(seg.get("text") or "").strip()
            zh = str(seg.get("translation") or "").strip()
            cues.append({"start": seg_start, "end": max(seg_start, seg_end), "en": en, "zh": zh})
    return cues


def render_export_content(
    cues: list[dict[str, Any]],
    fmt: str,
    *,
    title: str = "SubFlow Parakeet Transcript",
    bilingual: bool = True,
    timeline: FcpxmlTimelineSpec | None = None,
) -> tuple[str, str]:
    """Render cues into ``(content, file_suffix)`` for the requested export format."""
    norm = fmt.strip().lower()
    if norm not in EXPORT_FORMATS:
        raise ValueError(f"Unsupported export format: {fmt}")

    if norm == "vtt":
        lines = ["WEBVTT", ""]
        for idx, cue in enumerate(cues, 1):
            lines.append(str(idx))
            lines.append(f"{_fmt_vtt_ts(cue['start'])} --> {_fmt_vtt_ts(cue['end'])}")
            if bilingual and cue["zh"] and cue["en"]:
                lines.append(cue["zh"])
                lines.append(cue["en"])
            else:
                lines.append(cue["zh"] or cue["en"])
            lines.append("")
        return "\n".join(lines).rstrip() + "\n", ".export.bilingual.vtt" if bilingual else ".export.vtt"

    if norm == "srt_bilingual":
        lines = []
        for idx, cue in enumerate(cues, 1):
            lines.append(str(idx))
            lines.append(f"{_fmt_srt_ts(cue['start'])} --> {_fmt_srt_ts(cue['end'])}")
            if cue["zh"] and cue["en"]:
                lines.append(cue["zh"])
                lines.append(cue["en"])
            else:
                lines.append(cue["zh"] or cue["en"])
            lines.append("")
        return "\n".join(lines).rstrip() + "\n", ".export.bilingual.srt"

    if norm == "srt_target":
        lines = []
        for idx, cue in enumerate(cues, 1):
            lines.append(str(idx))
            lines.append(f"{_fmt_srt_ts(cue['start'])} --> {_fmt_srt_ts(cue['end'])}")
            lines.append(cue["zh"] or cue["en"])
            lines.append("")
        return "\n".join(lines).rstrip() + "\n", ".export.target.srt"

    if norm == "txt_bilingual":
        lines = []
        for cue in cues:
            ts = _fmt_short_ts(cue["start"])
            if cue["zh"] and cue["en"]:
                lines.append(f"[{ts}] {cue['zh']}")
                lines.append(f"       {cue['en']}")
            else:
                lines.append(f"[{ts}] {cue['zh'] or cue['en']}")
        return "\n".join(lines).rstrip() + "\n", ".export.transcript.txt"

    if norm == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["index", "start", "end", "duration_sec", "target_cps", "target", "source"])
        for idx, cue in enumerate(cues, 1):
            dur = max(0.0, float(cue["end"]) - float(cue["start"]))
            readable = sum(1 for ch in str(cue["zh"] or "") if ch.isalnum())
            cps = round(readable / dur, 1) if dur > 0.05 else 0.0
            writer.writerow([
                idx,
                _fmt_srt_ts(cue["start"]),
                _fmt_srt_ts(cue["end"]),
                f"{dur:.3f}",
                f"{cps:.1f}",
                cue["zh"],
                cue["en"],
            ])
        return buf.getvalue(), ".export.review.csv"

    if norm == "fcpxml":
        # Final Cut Pro / DaVinci Resolve FCPXML 1.9 editable Basic Title clips
        spec = timeline if timeline is not None else FcpxmlTimelineSpec(source="fallback")
        fps = Fraction(spec.fps_num, spec.fps_den)
        tc_start_frames = max(0, int(round(Fraction(str(max(0.0, float(spec.start_tc_seconds)))) * fps)))
        cue_frames: list[tuple[int, int, int, dict[str, Any]]] = []
        lane_ends: list[int] = []
        prev_orig_end = -1.0
        for cue in cues:
            raw_start = float(cue["start"])
            raw_end = float(cue["end"])
            safe_start = raw_start if (math.isfinite(raw_start) and raw_start >= 0.0) else 0.0
            safe_end = raw_end if (math.isfinite(raw_end) and raw_end >= safe_start) else safe_start
            s_frames = max(0, int(round(Fraction(str(safe_start)) * fps)))
            e_frames = max(s_frames + 1, int(round(Fraction(str(safe_end)) * fps)))
            if not lane_ends:
                lane = 1
                lane_ends.append(e_frames)
            elif s_frames >= lane_ends[0]:
                lane = 1
                lane_ends[0] = e_frames
            elif safe_start >= prev_orig_end:
                # Non-overlapping source cues that collided only due to frame rounding/1-frame clamping stay on lane 1.
                s_frames = lane_ends[0]
                e_frames = max(s_frames + 1, e_frames)
                lane = 1
                lane_ends[0] = e_frames
            else:
                assigned = -1
                for lane_idx, end_frame in enumerate(lane_ends):
                    if end_frame <= s_frames:
                        assigned = lane_idx
                        break
                if assigned >= 0:
                    lane = assigned + 1
                    lane_ends[assigned] = e_frames
                else:
                    lane_ends.append(e_frames)
                    lane = len(lane_ends)
            prev_orig_end = max(prev_orig_end, safe_end)
            cue_frames.append((s_frames, e_frames, lane, cue))
        # Compute total duration after clamping and lane placement so the last title never overflows the gap.
        total_frames = max(1, max((e for _, e, _, _ in cue_frames), default=1))
        tc_start_str = _fmt_fcpxml_time(tc_start_frames, spec.fps_num, spec.fps_den)
        total_dur_str = _fmt_fcpxml_time(total_frames, spec.fps_num, spec.fps_den)
        tc_format = "DF" if (spec.drop_frame and (spec.fps_num, spec.fps_den) in _DROP_FRAME_SPECS) else "NDF"
        safe_title = _strip_illegal_xml_chars(title)

        root = ET.Element("fcpxml", {"version": "1.9"})
        resources = ET.SubElement(root, "resources")
        ET.SubElement(
            resources,
            "format",
            {
                "id": "r1",
                "name": _fcpxml_format_name(spec),
                "frameDuration": f"{spec.fps_den}/{spec.fps_num}s",
                "width": str(spec.width),
                "height": str(spec.height),
            },
        )
        ET.SubElement(
            resources,
            "effect",
            {
                "id": "r2",
                "name": "Basic Title",
                "uid": ".../Titles.localized/Bumper:Opener.localized/Basic Title.localized/Basic Title.moti",
            },
        )
        library = ET.SubElement(root, "library")
        event = ET.SubElement(library, "event", {"name": safe_title})
        project = ET.SubElement(event, "project", {"name": safe_title})
        sequence = ET.SubElement(
            project,
            "sequence",
            {
                "format": "r1",
                "duration": total_dur_str,
                "tcStart": tc_start_str,
                "tcFormat": tc_format,
            },
        )
        spine = ET.SubElement(sequence, "spine")
        gap = ET.SubElement(
            spine,
            "gap",
            {
                "name": "Gap",
                "offset": tc_start_str,
                "duration": total_dur_str,
                "start": tc_start_str,
            },
        )
        for idx, (s_frames, e_frames, lane, cue) in enumerate(cue_frames, 1):
            d_frames = e_frames - s_frames
            body_text = _strip_illegal_xml_chars(
                f"{cue['zh']}\n{cue['en']}"
                if (bilingual and cue["zh"] and cue["en"])
                else (cue["zh"] or cue["en"])
            )
            title_el = ET.SubElement(
                gap,
                "title",
                {
                    "ref": "r2",
                    "lane": str(lane),
                    "name": f"Cue {idx}",
                    "offset": _fmt_fcpxml_time(tc_start_frames + s_frames, spec.fps_num, spec.fps_den),
                    "duration": _fmt_fcpxml_time(d_frames, spec.fps_num, spec.fps_den),
                    "start": "0s",
                },
            )
            text_el = ET.SubElement(title_el, "text")
            ts_el = ET.SubElement(text_el, "text-style", {"ref": f"ts{idx}"})
            ts_el.text = body_text
            ts_def = ET.SubElement(title_el, "text-style-def", {"id": f"ts{idx}"})
            ET.SubElement(
                ts_def,
                "text-style",
                {
                    "font": "PingFang SC",
                    "fontSize": "52",
                    "fontColor": "1 1 1 1",
                    "alignment": "center",
                },
            )

        ET.indent(root, space="  ")
        xml_body = ET.tostring(root, encoding="unicode")
        return f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n{xml_body}\n', ".export.fcpxml"

    # markdown
    lines = [
        f"# {title}",
        "",
        f"> Exported by SubFlow Parakeet · {len(cues)} cues",
        "",
        "| Time | Target | Source |",
        "| :--- | :--- | :--- |",
    ]
    for cue in cues:
        ts = _fmt_short_ts(cue["start"])
        zh = cue["zh"].replace("|", "\\|").replace("\n", " ")
        en = cue["en"].replace("|", "\\|").replace("\n", " ")
        lines.append(f"| `{ts}` | {zh} | {en} |")
    lines.append("")
    return "\n".join(lines), ".export.transcript.md"


def export_subtitle_format(
    subtitle_json_path: Path,
    fmt: str,
    *,
    bilingual: bool = True,
    env: Mapping[str, str] | None = None,
    fps: str | int | float | None = None,
    width: int | None = None,
    height: int | None = None,
    start_tc: str | int | float | None = None,
) -> dict[str, Any]:
    """Read a subtitle JSON file and atomically write the requested multi-format export alongside it.

    When ``env`` is provided, applies the same export-only display timing smoothing and CJK
    punctuation/OpenCC normalization used by CLI ASS/SRT exports without modifying the JSON.
    For ``fcpxml`` exports, resolves timeline parameters by priority: explicit overrides >
    probed sibling video via ``ffprobe`` > fallback ``1920x1080 @ 30000/1001 fps``.
    """
    src = Path(subtitle_json_path).resolve()
    payload = read_json_object(src)
    cues = extract_cues_from_payload(payload)

    if env is not None and cues:
        timing_cfg = DisplayTimingConfig.from_env(env)
        if timing_cfg.enabled:
            cuts_data = load_scene_cuts_for_project(src.parent) if timing_cfg.respect_scene_cuts else {"cuts": []}
            models = [_ExportCue(c["start"], c["end"], c["en"], c["zh"]) for c in cues]
            smoothed, _ = apply_display_timing(models, timing_cfg, scene_cuts=cuts_data.get("cuts") or ())
            cues = [{"start": m.start, "end": m.end, "en": m.en, "zh": m.zh} for m in smoothed]

        raw_langs = payload.get("subtitle_languages")
        stored_langs: dict[str, Any] = raw_langs if isinstance(raw_langs, dict) else {}
        target_lang = str(stored_langs.get("target") or env.get("TARGET_LANG") or "zh")
        if is_chinese_lang(target_lang):
            normalize_punc = should_normalize_zh_punctuation(env)
            zh_variant = str(env.get("ZH_VARIANT", "") or "").strip()
            if normalize_punc or zh_variant:
                cues = [
                    {
                        **c,
                        "zh": (
                            normalize_zh_subtitle_text(c["zh"], zh_variant=zh_variant)
                            if normalize_punc
                            else convert_zh_variant(c["zh"], zh_variant)
                        ),
                    }
                    for c in cues
                ]

    norm_fmt = fmt.strip().lower()
    base_name = src.name
    stem = base_name[: -len(".beautified.json")] if base_name.lower().endswith(".beautified.json") else src.stem
    timeline_spec: FcpxmlTimelineSpec | None = None
    if norm_fmt == "fcpxml":
        sibling_video = _find_sibling_video(src, stem)
        timeline_spec = resolve_fcpxml_timeline(
            video_path=sibling_video,
            env=env,
            fps=fps,
            width=width,
            height=height,
            start_tc=start_tc,
        )
    content, suffix = render_export_content(cues, norm_fmt, title=stem, bilingual=bilingual, timeline=timeline_spec)
    out_path = src.with_name(f"{stem}{suffix}")
    atomic_write_text(out_path, content)
    result: dict[str, Any] = {
        "ok": True,
        "format": norm_fmt,
        "path": str(out_path),
        "filename": out_path.name,
        "cue_count": len(cues),
        "bytes": len(content.encode("utf-8")),
    }
    if timeline_spec is not None:
        result["timeline"] = _spec_to_metadata(timeline_spec)
    return result


def load_scene_cuts_for_project(project_dir_or_file: Path) -> dict[str, Any]:
    """Load scene cut timestamps (seconds) from a project's ``.scenes.json`` sidecar."""
    target = Path(project_dir_or_file).resolve()
    folder = target if target.is_dir() else target.parent
    scenes_files = sorted(folder.glob("*.scenes.json"))
    if not scenes_files:
        return {"path": None, "cuts": [], "count": 0}
    scene_file = scenes_files[0]
    cuts: list[float] = []
    try:
        raw = json.loads(scene_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"path": str(scene_file), "cuts": [], "count": 0}

    candidates = []
    if isinstance(raw, dict):
        for key in ("scenes", "cuts", "timestamps", "scene_changes"):
            val = raw.get(key)
            if isinstance(val, list):
                candidates = val
                break
    elif isinstance(raw, list):
        candidates = raw

    for item in candidates:
        if isinstance(item, (int, float)):
            val_f = float(item)
            if val_f >= 0:
                cuts.append(round(val_f, 3))
        elif isinstance(item, dict):
            for k in ("time", "timestamp", "pts_time", "start"):
                v = item.get(k)
                if isinstance(v, (int, float)) and float(v) >= 0:
                    cuts.append(round(float(v), 3))
                    break

    unique_sorted = sorted(set(cuts))
    return {"path": str(scene_file), "cuts": unique_sorted, "count": len(unique_sorted)}


__all__ = [
    "EXPORT_FORMATS",
    "FcpxmlTimelineSpec",
    "export_subtitle_format",
    "extract_cues_from_payload",
    "format_timecode_from_frames",
    "load_scene_cuts_for_project",
    "parse_fps_rational",
    "parse_timecode_to_seconds",
    "probe_video_timeline_spec",
    "render_export_content",
    "resolve_fcpxml_timeline",
]
