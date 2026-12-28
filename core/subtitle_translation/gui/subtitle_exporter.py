"""Multi-format subtitle export (WebVTT, Bilingual/Target SRT, TXT, Markdown) and scene cuts loader."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..artifacts import atomic_write_text, read_json_object

EXPORT_FORMATS = frozenset({"vtt", "srt_bilingual", "srt_target", "txt_bilingual", "markdown"})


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
) -> dict[str, Any]:
    """Read a subtitle JSON file and atomically write the requested multi-format export alongside it."""
    src = Path(subtitle_json_path).resolve()
    payload = read_json_object(src)
    cues = extract_cues_from_payload(payload)
    base_name = src.name
    stem = base_name[: -len(".beautified.json")] if base_name.lower().endswith(".beautified.json") else src.stem
    content, suffix = render_export_content(cues, fmt, title=stem, bilingual=bilingual)
    out_path = src.with_name(f"{stem}{suffix}")
    atomic_write_text(out_path, content)
    return {
        "ok": True,
        "format": fmt.strip().lower(),
        "path": str(out_path),
        "filename": out_path.name,
        "cue_count": len(cues),
        "bytes": len(content.encode("utf-8")),
    }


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
    "export_subtitle_format",
    "extract_cues_from_payload",
    "load_scene_cuts_for_project",
    "render_export_content",
]
