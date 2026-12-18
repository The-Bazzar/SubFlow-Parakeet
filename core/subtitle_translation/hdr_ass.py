"""HDR (PQ/HLG) 203-nit subtitle reference white burn copy, BT.2020 ASS layout, and FFmpeg color passthrough."""

from __future__ import annotations

import json
import math
import re
from fractions import Fraction
from pathlib import Path
from typing import Any, Mapping

from .process import capture_command

HDR_TRANSFERS: tuple[str, ...] = ("smpte2084", "arib-std-b67")

_COLOR_SPACE_TO_ASS_MATRIX: dict[str, str] = {
    "bt709": "709",
    "bt470bg": "601",
    "smpte170m": "601",
    "fcc": "FCC",
    "smpte240m": "240M",
    # libass 0.17.5 does not parse TV.2020/PC.2020 and silently falls back to BT.601.
    # "None" instructs libass to follow the frame's own BT.2020 color metadata.
    "bt2020nc": "None",
    "bt2020c": "None",
}

_PURE_WHITE_RE = re.compile(r"^&H(?:[0-9A-F]{2})?FFFFFF$", re.I)
_OVERRIDE_BLOCK_RE = re.compile(r"\{[^}]*\}")
_BENIGN_OVERRIDE_RE = re.compile(r"^\{\\(?:i[01]?|fs[1-9][0-9]*|r[^\\}]*)\}$")
_RESET_STYLE_RE = re.compile(r"\{\\r([^\\}]*)\}")

_TEN_BIT_ENCODERS = frozenset({
    "hevc_nvenc",
    "libx265",
    "av1_nvenc",
    "libsvtav1",
    "libaom-av1",
    "hevc_qsv",
    "hevc_amf",
    "hevc_videotoolbox",
    "prores",
    "prores_ks",
})


def probe_video_stream(video: str | Path, ffprobe: str = "ffprobe") -> dict[str, Any] | None:
    """Probe primary video stream geometry, rotation, pix_fmt, and color/HDR metadata."""
    result = capture_command(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_streams", "-of", "json", str(video)],
        timeout=30,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        return None
    streams = payload.get("streams")
    if isinstance(streams, list) and streams and isinstance(streams[0], dict):
        return streams[0]
    return None


def is_hdr_video(video: Mapping[str, Any] | None) -> bool:
    if not video:
        return False
    return str(video.get("color_transfer") or "").strip().lower() in HDR_TRANSFERS


def ass_ycbcr_matrix(video: Mapping[str, Any]) -> str | None:
    """Resolve libass-safe YCbCr Matrix value from ffprobe video color metadata."""
    color_space = str(video.get("color_space") or "").strip().lower()
    matrix = _COLOR_SPACE_TO_ASS_MATRIX.get(color_space)
    if matrix is None:
        return None
    if matrix == "None":
        return "None"
    color_range = str(video.get("color_range") or "").strip().lower()
    prefix = "PC" if color_range == "pc" else "TV"
    return f"{prefix}.{matrix}"


def display_dimensions(video: Mapping[str, Any]) -> tuple[int, int] | None:
    """Compute integer display (width, height) honoring SAR/DAR and 90/270-degree rotation."""
    width = video.get("width")
    height = video.get("height")
    if type(width) is not int or width <= 0 or type(height) is not int or height <= 0:
        return None

    def _parse_ratio(key: str) -> Fraction | None:
        raw = video.get(key)
        if raw in (None, "", "N/A", "0:1", "0:0"):
            return None
        try:
            frac = Fraction(str(raw).replace(":", "/"))
            return frac if frac > 0 else None
        except (ValueError, ZeroDivisionError):
            return None

    sar = _parse_ratio("sample_aspect_ratio")
    if sar is not None:
        disp_w: Fraction | int = width * sar
    else:
        dar = _parse_ratio("display_aspect_ratio")
        disp_w = (height * dar) if dar is not None else width
    axes = (max(1, int(round(disp_w))), height)

    rotation: Any = None
    side_data = video.get("side_data_list")
    if isinstance(side_data, list):
        rotation = next((item["rotation"] for item in side_data if isinstance(item, Mapping) and "rotation" in item), None)
    if rotation is None:
        tags = video.get("tags")
        if isinstance(tags, Mapping):
            rotation = tags.get("rotate")
    if rotation is not None:
        try:
            if Fraction(str(rotation)) % 180 == 90:
                return (axes[1], axes[0])
        except (ValueError, ZeroDivisionError):
            pass
    return axes


def _first_line_ending(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _script_info_bounds(lines: list[str]) -> tuple[int, int] | None:
    start: int | None = None
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.lower() == "[script info]":
            start = idx
            continue
        if start is not None and stripped.startswith("[") and stripped.endswith("]"):
            return (start, idx)
    return (start, len(lines)) if start is not None else None


def apply_video_ass_header(text: str, video: Mapping[str, Any] | None) -> str:
    """Apply YCbCr Matrix and unset LayoutResX/Y to an ASS script's [Script Info] section."""
    if not video:
        return text
    lines = text.splitlines(keepends=True)
    bounds = _script_info_bounds(lines)
    if bounds is None:
        return text
    ending = _first_line_ending(text)
    start, end = bounds
    if not lines[start].endswith(("\r", "\n")):
        lines[start] += ending
    body = list(lines[start + 1 : end])

    matrix = ass_ycbcr_matrix(video)
    if matrix is not None:
        body = [ln for ln in body if ln.partition(":")[0].strip().casefold() != "ycbcr matrix"]
        body.insert(0, f"YCbCr Matrix: {matrix}{ending}")

    dims = display_dimensions(video)
    if dims is not None:
        explicit_nonzero: dict[str, int] = {}
        for ln in body:
            k, sep, v = ln.partition(":")
            if sep and k.strip().casefold() in {"layoutresx", "layoutresy"}:
                try:
                    val = int(v.strip())
                    if val > 0:
                        explicit_nonzero[k.strip().casefold()] = val
                except ValueError:
                    pass
        if not ("layoutresx" in explicit_nonzero and "layoutresy" in explicit_nonzero):
            body = [ln for ln in body if ln.partition(":")[0].strip().casefold() not in {"layoutresx", "layoutresy"}]
            if body and not body[-1].endswith(("\r", "\n")):
                body[-1] += ending
            body.append(f"LayoutResX: {dims[0]}{ending}")
            body.append(f"LayoutResY: {dims[1]}{ending}")

    return "".join(lines[: start + 1] + body + lines[end:])


def capped_reference_white_nits(video: Mapping[str, Any]) -> float:
    """ITU-R BT.2408 203 cd/m² reference white, capped by mastering peak luminance if lower."""
    target = 203.0
    side_data = video.get("side_data_list")
    if not isinstance(side_data, list):
        return target
    for item in side_data:
        if not isinstance(item, Mapping):
            continue
        name = item.get("side_data_type")
        try:
            if name == "Content light level metadata" and int(item.get("max_content", 0)) > 0:
                target = min(target, max(100.0, float(int(item["max_content"]))))
            if name == "Mastering display metadata" and Fraction(str(item.get("max_luminance", 0))) > 0:
                target = min(target, float(Fraction(str(item["max_luminance"]))))
        except (ValueError, TypeError, ZeroDivisionError, OverflowError):
            continue
    return target


def reference_white_code(video: Mapping[str, Any], transfer: str | None = None) -> int:
    """Compute 8-bit neutral RGB code hitting 203 cd/m² reference white under PQ or HLG."""
    trc = (transfer or str(video.get("color_transfer") or "smpte2084")).strip().lower()
    target = capped_reference_white_nits(video)
    if trc == "arib-std-b67":
        scene = (target / 1000.0) ** (1.0 / 1.2)
        if scene <= 1.0 / 12.0:
            signal = math.sqrt(3.0 * scene)
        else:
            signal = 0.17883277 * math.log(12.0 * scene - 0.28466892) + 0.55991073
    else:
        lum = (target / 10000.0) ** (2610.0 / 16384.0)
        signal = ((3424.0 / 4096.0 + 2413.0 / 128.0 * lum) / (1.0 + 2392.0 / 128.0 * lum)) ** (2523.0 / 32.0)
    return max(0, min(255, math.floor(255.0 * signal)))


def _white_styles(lines: list[str]) -> set[str]:
    white: set[str] = set()
    in_styles = False
    columns: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_styles = stripped.lower() == "[v4+ styles]"
            columns = []
            continue
        if not in_styles:
            continue
        if line.startswith("Format:"):
            columns = [c.strip().lower() for c in line.partition(":")[2].split(",")]
        elif line.startswith("Style:") and "name" in columns and "primarycolour" in columns:
            vals = [v.strip() for v in line.partition(":")[2].split(",")]
            if len(vals) == len(columns):
                name = vals[columns.index("name")]
                color = vals[columns.index("primarycolour")]
                if _PURE_WHITE_RE.fullmatch(color):
                    white.add(name)
    return white


def build_hdr_burn_ass(text: str, video: Mapping[str, Any] | None) -> str:
    """Create a temporary HDR-adapted ASS copy without modifying the user's source ASS file."""
    if not is_hdr_video(video):
        return text
    assert video is not None
    adapted = apply_video_ass_header(text, video)
    lines = adapted.splitlines(keepends=True)
    white = _white_styles(lines)
    if not white:
        return adapted

    code = reference_white_code(video)
    tag = rf"{{\1c&H{code:02X}{code:02X}{code:02X}&}}"

    in_events = False
    event_cols: list[str] = []
    out_lines: list[str] = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            in_events = stripped.lower() == "[events]"
            event_cols = []
            out_lines.append(line)
            continue
        if not in_events:
            out_lines.append(line)
            continue
        if line.startswith("Format:"):
            event_cols = [c.strip().lower() for c in line.partition(":")[2].split(",")]
            out_lines.append(line)
            continue
        if not line.startswith("Dialogue:") or not event_cols or "text" not in event_cols or "style" not in event_cols:
            out_lines.append(line)
            continue

        line_ending = "\r\n" if line.endswith("\r\n") else ("\n" if line.endswith("\n") else "")
        payload = line[len("Dialogue:") : len(line) - len(line_ending)]
        max_splits = len(event_cols) - 1
        parts = payload.split(",", max_splits)
        if len(parts) != len(event_cols):
            out_lines.append(line)
            continue

        style_name = parts[event_cols.index("style")].strip()
        effect = parts[event_cols.index("effect")].strip() if "effect" in event_cols else ""
        body = parts[event_cols.index("text")]
        if effect or not body:
            out_lines.append(line)
            continue

        overrides = _OVERRIDE_BLOCK_RE.findall(body)
        if any(not _BENIGN_OVERRIDE_RE.fullmatch(blk) for blk in overrides):
            out_lines.append(line)
            continue

        style_is_white = style_name in white
        has_white_reset = any(m.group(1).strip() in white for m in _RESET_STYLE_RE.finditer(body))
        if not style_is_white and not has_white_reset:
            out_lines.append(line)
            continue

        new_body = (tag + body) if style_is_white else body
        if has_white_reset:
            new_body = _RESET_STYLE_RE.sub(
                lambda m: (m.group(0) + tag) if m.group(1).strip() in white else m.group(0),
                new_body,
            )
        parts[event_cols.index("text")] = new_body
        out_lines.append("Dialogue:" + ",".join(parts) + line_ending)
    return "".join(out_lines)


def encoder_supports_10bit(encoder: str) -> bool:
    return (encoder or "").strip().lower() in _TEN_BIT_ENCODERS


def ffmpeg_color_passthrough_args(video: Mapping[str, Any] | None, *, encoder: str = "") -> list[str]:
    """Return FFmpeg output color signaling tags and p010le pixel format for 10/12-bit sources."""
    if not video:
        return []
    args: list[str] = []
    for key, flag in (
        ("color_range", "-color_range"),
        ("color_space", "-colorspace"),
        ("color_transfer", "-color_trc"),
        ("color_primaries", "-color_primaries"),
    ):
        val = str(video.get(key) or "").strip()
        if val and val.lower() not in {"unknown", "unspecified"}:
            args.extend([flag, val])
    pix_fmt = str(video.get("pix_fmt") or "").strip().lower()
    if any(tok in pix_fmt for tok in ("10", "12", "p010", "p012")) and encoder_supports_10bit(encoder):
        args.extend(["-pix_fmt", "p010le"])
    return args
