"""Workspace browser, structured subtitle editor, artifact I/O, and media helpers."""

from __future__ import annotations

import argparse
import copy
import importlib.resources
import json
import math
import mimetypes
import os
import re
import string
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..artifacts import atomic_write_json, atomic_write_text, file_sha256, json_sha256, read_json_object
from ..config import ProjectConfig


VIDEO_EXTS = frozenset({".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".m4v"})
MEDIA_EXTS = VIDEO_EXTS | frozenset({".wav", ".mp3", ".m4a", ".png", ".jpg", ".jpeg", ".webp"})
SKIP_SCAN_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", ".asr_work", "chroma_db"})
MAX_ARTIFACT_BYTES = 8 * 1024 * 1024

MIME_OVERRIDES = {
    ".mkv": "video/x-matroska",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".flv": "video/x-flv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


class ConflictError(Exception):
    """Raised when optimistic concurrency (SHA-256) check fails."""


def _iso_mtime(stat_result: os.stat_result) -> str:
    return datetime.fromtimestamp(stat_result.st_mtime, tz=timezone.utc).astimezone().isoformat(timespec="seconds")


def _windows_drives() -> list[dict[str, Any]]:
    drives: list[dict[str, Any]] = []
    for letter in string.ascii_uppercase:
        root = Path(f"{letter}:\\")
        if root.exists():
            drives.append({
                "name": f"{letter}:\\",
                "path": str(root),
                "is_dir": True,
                "size": 0,
                "modified": None,
                "ext": "",
            })
    return drives


def list_directory(path: str | None = None, *, mode: str = "all") -> dict[str, Any]:
    if mode not in {"all", "dir", "file"}:
        raise ValueError("mode must be 'all', 'dir', or 'file'")
    if not path or not str(path).strip():
        if os.name == "nt":
            return {
                "path": "",
                "parent": None,
                "roots": _windows_drives(),
                "entries": _windows_drives(),
            }
        target = Path("/")
    else:
        target = Path(path).expanduser().resolve()
        if not target.exists():
            raise FileNotFoundError(f"path does not exist: {target}")
        if not target.is_dir():
            target = target.parent

    entries: list[dict[str, Any]] = []
    try:
        with os.scandir(target) as iterator:
            for item in iterator:
                try:
                    is_dir = item.is_dir()
                    if mode == "dir" and not is_dir:
                        continue
                    stat_res = item.stat()
                except OSError:
                    continue
                entries.append({
                    "name": item.name,
                    "path": str(Path(item.path).resolve()),
                    "is_dir": is_dir,
                    "size": 0 if is_dir else stat_res.st_size,
                    "modified": _iso_mtime(stat_res),
                    "ext": "" if is_dir else Path(item.name).suffix.lower(),
                })
    except PermissionError as error:
        raise PermissionError(f"无法读取目录: {target}") from error

    entries.sort(key=lambda entry: (not entry["is_dir"], entry["name"].lower()))
    parent_path = str(target.parent) if target.parent != target else ("" if os.name == "nt" else None)
    roots = _windows_drives() if os.name == "nt" else [{"name": "/", "path": "/", "is_dir": True}]
    return {
        "path": str(target),
        "parent": parent_path,
        "roots": roots,
        "entries": entries,
    }


def _classify_project_dir(
    directory: Path,
    *,
    is_workspace_root: bool = False,
    only_standard: bool = True,
) -> dict[str, Any] | None:
    if not directory.is_dir():
        return None
    dir_resolved = str(directory.resolve())
    beautified_jsons: list[str] = []
    asr_jsons: list[str] = []
    videos: list[dict[str, Any]] = []
    ass_files: list[str] = []
    srt_files: list[str] = []
    descriptions: list[str] = []
    glossary: str | None = None
    source_review: str | None = None
    scenes: str | None = None
    web_evidence: str | None = None
    log_file: str | None = None
    thumbnail: str | None = None
    has_info_json = False
    has_stage_cache_json = False
    has_asr_work = False
    latest_mtime = 0.0

    try:
        with os.scandir(dir_resolved) as it:
            entries = sorted(it, key=lambda e: e.name.lower())
    except OSError:
        return None

    for entry in entries:
        name = entry.name
        if name == ".asr_work":
            try:
                has_asr_work = entry.is_dir()
            except OSError:
                has_asr_work = False
            continue
        try:
            if not entry.is_file():
                continue
            st = entry.stat()
            latest_mtime = max(latest_mtime, st.st_mtime)
        except OSError:
            continue

        lower = name.lower()
        resolved = os.path.join(dir_resolved, name)
        if lower == "glossary.md":
            glossary = resolved
        elif lower == "subtitle-translation.log":
            log_file = resolved
        elif lower.endswith(".beautified.json"):
            beautified_jsons.append(resolved)
        elif lower.endswith(".source_review.json"):
            source_review = resolved
        elif lower.endswith(".scenes.json"):
            scenes = resolved
        elif lower.endswith(".web_evidence.json"):
            web_evidence = resolved
        elif lower.endswith(".info.json"):
            has_info_json = True
        elif lower.endswith((".prepare.json", ".asr.json")):
            has_stage_cache_json = True
        elif lower.endswith(".json"):
            if lower not in {
                "providers.json",
                "tavily_domains.json",
                "asr_runtime.json",
                "batch-result.json",
                "package.json",
                "package-lock.json",
                "tsconfig.json",
            }:
                asr_jsons.append(resolved)
        elif lower.endswith(".ass"):
            if lower != "template.ass":
                ass_files.append(resolved)
        elif lower.endswith(".srt"):
            srt_files.append(resolved)
        elif lower.endswith(".description"):
            descriptions.append(resolved)
        else:
            _, ext = os.path.splitext(lower)
            if ext in VIDEO_EXTS:
                role = "original" if ".original." in lower else ("burned" if "burned" in lower else "edit")
                videos.append({
                    "name": name,
                    "path": resolved,
                    "ext": ext,
                    "size": st.st_size,
                    "role": role,
                })
            elif ext in {".png", ".jpg", ".jpeg", ".webp"} and thumbnail is None:
                thumbnail = resolved

    harness_traces: list[str] = []
    if has_asr_work:
        harness_jobs_path = os.path.join(dir_resolved, ".asr_work", "harness_jobs")
        if os.path.isdir(harness_jobs_path):
            trace_hits: list[tuple[float, str]] = []
            try:
                with os.scandir(harness_jobs_path) as job_it:
                    for job_entry in job_it:
                        if not job_entry.is_dir():
                            continue
                        try:
                            with os.scandir(job_entry.path) as run_it:
                                for run_entry in run_it:
                                    if not run_entry.is_dir():
                                        continue
                                    try:
                                        with os.scandir(run_entry.path) as f_it:
                                            for f_entry in f_it:
                                                fn = f_entry.name
                                                if fn.startswith("trace_") and fn.endswith(".md") and f_entry.is_file():
                                                    trace_hits.append((f_entry.stat().st_mtime, f_entry.path))
                                    except OSError:
                                        continue
                        except OSError:
                            continue
                trace_hits.sort(key=lambda item: item[0], reverse=True)
                harness_traces = [path for _, path in trace_hits[:10]]
            except OSError:
                harness_traces = []

    has_core_pipeline_artifact = any((
        beautified_jsons,
        asr_jsons,
        glossary,
        source_review,
        scenes,
        web_evidence,
        log_file,
        harness_traces,
        has_asr_work,
        has_stage_cache_json,
    ))
    has_downloaded_project = (not is_workspace_root) and bool(videos) and (has_info_json or bool(descriptions))
    is_standard = has_core_pipeline_artifact or has_downloaded_project

    if only_standard:
        if not is_standard:
            return None
    elif not any((beautified_jsons, asr_jsons, videos, ass_files, glossary, descriptions)):
        return None

    def _video_priority(item: dict[str, Any]) -> tuple[int, str]:
        ext_score = 0 if item["ext"] in {".mp4", ".webm"} else 1
        role_score = {"edit": 0, "original": 1, "burned": 2}.get(item["role"], 3)
        return (role_score * 2 + ext_score, item["name"].lower())

    videos.sort(key=_video_priority)
    return {
        "name": directory.name,
        "path": str(directory.resolve()),
        "modified_at": datetime.fromtimestamp(latest_mtime, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
        if latest_mtime
        else None,
        "thumbnail": thumbnail,
        "is_standard": is_standard,
        "primary_beautified": beautified_jsons[0] if beautified_jsons else None,
        "primary_video": videos[0]["path"] if videos else None,
        "artifacts": {
            "beautified_jsons": beautified_jsons,
            "asr_jsons": asr_jsons,
            "videos": videos,
            "ass_files": ass_files,
            "srt_files": srt_files,
            "descriptions": descriptions,
            "glossary": glossary,
            "source_review": source_review,
            "scenes": scenes,
            "web_evidence": web_evidence,
            "log": log_file,
            "harness_traces": harness_traces,
        },
        "badges": {
            "has_video": bool(videos),
            "has_asr": bool(asr_jsons),
            "has_glossary": glossary is not None,
            "has_beautified": bool(beautified_jsons),
            "has_ass": bool(ass_files),
            "has_scenes": scenes is not None,
            "has_harness_trace": bool(harness_traces),
        },
    }


def scan_projects(workspace_dir: Path, *, only_standard: bool = True) -> dict[str, Any]:
    root = Path(workspace_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"workspace directory does not exist: {root}")

    projects: list[dict[str, Any]] = []
    root_project = _classify_project_dir(root, is_workspace_root=True, only_standard=only_standard)
    if root_project is not None:
        projects.append(root_project)

    try:
        subdirs = sorted(
            (item for item in root.iterdir() if item.is_dir() and not item.name.startswith(".") and item.name not in SKIP_SCAN_DIRS),
            key=lambda p: p.name.lower(),
        )
    except OSError:
        subdirs = []

    for sub in subdirs:
        info = _classify_project_dir(sub, is_workspace_root=False, only_standard=only_standard)
        if info is not None:
            projects.append(info)

    projects.sort(key=lambda item: item.get("modified_at") or "", reverse=True)

    batch_report_path = root / "batch-result.json"
    batch_log_path = root / "batch-result.log"
    batch_report = None
    if batch_report_path.is_file():
        try:
            batch_report = read_json_object(batch_report_path)
        except (OSError, ValueError):
            batch_report = None

    return {
        "workspace_dir": str(root),
        "projects": projects,
        "batch_report_path": str(batch_report_path) if batch_report_path.is_file() else None,
        "batch_report": batch_report,
        "batch_log_path": str(batch_log_path) if batch_log_path.is_file() else None,
    }


def _ass_color_to_css(raw: str, fallback: str = "#ffffff") -> str:
    value = (raw or "").strip().upper()
    if value.startswith("&H"):
        hex_body = value[2:].rstrip("&")
    elif value.startswith("H"):
        hex_body = value[1:].rstrip("&")
    else:
        return fallback
    if not re.fullmatch(r"[0-9A-F]{6,8}", hex_body):
        return fallback
    hex_body = hex_body.zfill(8)
    aa = int(hex_body[0:2], 16)
    bb = int(hex_body[2:4], 16)
    gg = int(hex_body[4:6], 16)
    rr = int(hex_body[6:8], 16)
    alpha = round(1.0 - (aa / 255.0), 3)
    if alpha >= 0.999:
        return f"#{rr:02x}{gg:02x}{bb:02x}"
    return f"rgba({rr}, {gg}, {bb}, {alpha})"


def parse_ass_styles(template_path: Path | None) -> dict[str, Any]:
    text = ""
    source_path = None
    if template_path and template_path.is_file():
        text = template_path.read_text(encoding="utf-8", errors="replace")
        source_path = str(template_path)
    else:
        resource = importlib.resources.files("subtitle_translation").joinpath("examples", "template.ass.example")
        text = resource.read_text(encoding="utf-8")

    play_res_x = 1920
    play_res_y = 1080
    styles: dict[str, dict[str, Any]] = {}
    format_fields: list[str] = []
    in_styles = False

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("[") and line.endswith("]"):
            in_styles = line.lower() == "[v4+ styles]"
            continue
        if line.lower().startswith("playresx:"):
            try:
                play_res_x = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif line.lower().startswith("playresy:"):
            try:
                play_res_y = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif in_styles and line.startswith("Format:"):
            format_fields = [part.strip() for part in line.split(":", 1)[1].split(",")]
        elif in_styles and line.startswith("Style:") and format_fields:
            parts = [part.strip() for part in line.split(":", 1)[1].split(",", len(format_fields) - 1)]
            if len(parts) != len(format_fields):
                continue
            row = dict(zip(format_fields, parts))
            name = row.get("Name", "")
            if not name:
                continue
            try:
                font_size = float(row.get("Fontsize", 48))
            except ValueError:
                font_size = 48.0
            try:
                outline = float(row.get("Outline", 2))
            except ValueError:
                outline = 2.0
            try:
                margin_v = int(float(row.get("MarginV", 20)))
            except ValueError:
                margin_v = 20
            styles[name] = {
                "name": name,
                "font_name": row.get("Fontname", "sans-serif"),
                "font_size": font_size,
                "primary_color": _ass_color_to_css(row.get("PrimaryColour", ""), "#ffffff"),
                "outline_color": _ass_color_to_css(row.get("OutlineColour", ""), "#1a1a1a"),
                "back_color": _ass_color_to_css(row.get("BackColour", ""), "rgba(0,0,0,0)"),
                "bold": row.get("Bold", "0") in {"-1", "1", "true", "True"},
                "italic": row.get("Italic", "0") in {"-1", "1", "true", "True"},
                "border_style": int(row.get("BorderStyle", "1") or 1),
                "outline": outline,
                "margin_v": margin_v,
            }

    return {
        "source_path": source_path,
        "play_res_x": play_res_x,
        "play_res_y": play_res_y,
        "styles": styles,
    }


def _resolve_template_path(project_dir: Path) -> Path | None:
    candidate = Path(project_dir).resolve() / "template.ass"
    return candidate if candidate.is_file() else None


_FAST_LANG_ALIASES = {
    "english": "en",
    "eng": "en",
    "chinese": "zh",
    "zho": "zh",
    "chi": "zh",
    "mandarin": "zh",
    "simplified chinese": "zh",
    "traditional chinese": "zh",
    "japanese": "ja",
    "jpn": "ja",
    "korean": "ko",
    "kor": "ko",
    "french": "fr",
    "fra": "fr",
    "german": "de",
    "deu": "de",
    "spanish": "es",
    "spa": "es",
    "russian": "ru",
    "rus": "ru",
    "italian": "it",
    "ita": "it",
    "portuguese": "pt",
    "por": "pt",
}


def _fast_iso_lang(value: Any, fallback: str) -> str:
    raw = str(value or "").strip()
    if not raw:
        return fallback
    low = raw.lower().replace("_", "-")
    if low in _FAST_LANG_ALIASES:
        return _FAST_LANG_ALIASES[low]
    primary = low.split("-", 1)[0].strip()
    if primary in _FAST_LANG_ALIASES:
        return _FAST_LANG_ALIASES[primary]
    if re.fullmatch(r"[a-z]{2,3}", primary):
        return primary
    cleaned = re.sub(r"[^a-z0-9]+", "-", low).strip("-")
    return cleaned or fallback


def _validate_completed_translation_fast(payload: dict[str, Any]) -> None:
    """Pure-stdlib equivalent of proofread.load_completed_translation validation (avoids 1.3s cold import)."""
    rows = payload.get("segments")
    pipeline = payload.get("pipeline")
    if (
        not isinstance(pipeline, dict)
        or pipeline.get("format") != "json-first-transcript"
        or not isinstance(rows, list)
        or not rows
    ):
        raise ValueError("proofread requires a completed translation working JSON, not original ASR, ASS or SRT")

    seen_ids: set[int] = set()
    for row in rows:
        if not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] in seen_ids:
            raise ValueError("proofread requires unique integer sentence IDs")
        seen_ids.add(row["id"])
        for field in ("text", "translation", "event_plan_key", "translation_key"):
            val = row.get(field)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"sentence #{row['id']} has no completed {field}; run translate first")
        events = row.get("split_events")
        if not isinstance(events, list) or not events:
            raise ValueError("proofread requires existing bilingual events")

        seg_start = row.get("start")
        seg_end = row.get("end")
        if (
            type(seg_start) not in (int, float)
            or type(seg_end) not in (int, float)
            or not math.isfinite(seg_start)
            or not math.isfinite(seg_end)
            or row.get("timing_status") == "pending"
            or not 0 <= seg_start < seg_end
        ):
            raise ValueError("proofread requires finite completed timing, not pending text checkpoints")

        seg_timing = row.get("segment_timing")
        if isinstance(seg_timing, dict) and seg_timing.get("quality") == "pending":
            raise ValueError(f"sentence #{row['id']} has an invalid or pending source event plan")

        text = row["text"]
        offset = 0
        previous_end = float(seg_start)
        ev_ids: set[str] = set()
        for event in events:
            if not isinstance(event, dict):
                raise ValueError("proofread requires finite completed timing, not pending text checkpoints")
            ev_start = event.get("start")
            ev_end = event.get("end")
            if (
                type(ev_start) not in (int, float)
                or type(ev_end) not in (int, float)
                or not math.isfinite(ev_start)
                or not math.isfinite(ev_end)
            ):
                raise ValueError("proofread requires finite completed timing, not pending text checkpoints")
            if event.get("timing_status") == "pending" or not 0 <= ev_start < ev_end:
                raise ValueError("proofread cannot align or repair pending/invalid timing")
            for k in ("id", "en", "zh"):
                v = event.get(k)
                if not isinstance(v, str) or not v.strip():
                    raise ValueError("proofread requires nonempty event IDs and bilingual text")
            ev_id = event["id"]
            sr = event.get("source_range")
            if ev_id in ev_ids or not isinstance(sr, (list, tuple)) or len(sr) != 2:
                raise ValueError(f"sentence #{row['id']} has an invalid or pending source event plan")
            ev_ids.add(ev_id)
            s_idx, e_idx = sr[0], sr[1]
            if type(s_idx) is not int or type(e_idx) is not int or s_idx != offset or not s_idx < e_idx <= len(text):
                raise ValueError(f"sentence #{row['id']} has an invalid or pending source event plan")
            if event["en"] != text[s_idx:e_idx].strip():
                raise ValueError(f"sentence #{row['id']} has an invalid or pending source event plan")
            if ev_start < previous_end - 0.001 or ev_end <= ev_start or ev_end > float(seg_end) + 0.001:
                raise ValueError(f"sentence #{row['id']} has an invalid or pending source event plan")
            previous_end = float(ev_end)
            offset = e_idx
        if offset != len(text):
            raise ValueError(f"sentence #{row['id']} has an invalid or pending source event plan")


def _resolve_language_pair_fast(env: dict[str, str], payload: dict[str, Any]) -> tuple[str, str]:
    stored = payload.get("subtitle_languages")
    if stored is not None and not isinstance(stored, dict):
        raise ValueError("invalid subtitle_languages metadata")
    stored_dict = stored if isinstance(stored, dict) else {}
    if stored_dict and any(not isinstance(stored_dict.get(k), str) or not stored_dict[k] for k in ("source", "target")):
        raise ValueError("subtitle_languages must contain source and target ISO codes")
    src_raw = stored_dict.get("source") or env.get("SOURCE_LANG") or payload.get("language") or "en"
    tgt_raw = stored_dict.get("target") or env.get("TARGET_LANG") or "zh"
    return _fast_iso_lang(src_raw, "source"), _fast_iso_lang(tgt_raw, "target")


def load_subtitle_document(path: Path, project_dir: Path) -> dict[str, Any]:
    target = Path(path).expanduser().resolve()
    if not target.is_file():
        raise FileNotFoundError(f"subtitle JSON does not exist: {target}")
    if target.suffix.lower() != ".json":
        raise ValueError("subtitle studio requires a .json file")

    payload = read_json_object(target)
    digest = file_sha256(target)
    project_root = Path(project_dir).resolve()
    config = ProjectConfig.load(project_root, target.parent)

    editable = True
    readonly_reason: str | None = None
    source_lang = ""
    target_lang = ""
    try:
        _validate_completed_translation_fast(payload)
        source_lang, target_lang = _resolve_language_pair_fast(config.values, payload)
    except ValueError:
        editable = False
        readonly_reason = "该字幕 JSON 尚未完成翻译或缺少完整双语事件结构，当前以只读模式预览"
        stored = payload.get("subtitle_languages") if isinstance(payload.get("subtitle_languages"), dict) else {}
        source_lang = str(stored.get("source") or payload.get("language") or config.get("SOURCE_LANG", "en"))
        target_lang = str(stored.get("target") or config.get("TARGET_LANG", "zh"))

    raw_segments = payload.get("segments") if isinstance(payload.get("segments"), list) else []
    segments_out: list[dict[str, Any]] = []
    stats = {"segments": 0, "events": 0, "fallback_count": 0, "coarse_count": 0, "proofread_count": 0}

    for idx, row in enumerate(raw_segments):
        if not isinstance(row, dict):
            continue
        seg_id = row.get("id", idx)
        split_status = str(row.get("split_status") or "")
        seg_timing = row.get("segment_timing") if isinstance(row.get("segment_timing"), dict) else {}
        seg_quality = str(seg_timing.get("quality") or row.get("timing_status") or "")
        has_proofread = bool(row.get("proofread_key"))
        if has_proofread:
            stats["proofread_count"] += 1
        if split_status == "whole_fallback":
            stats["fallback_count"] += 1

        events_out: list[dict[str, Any]] = []
        raw_events = row.get("split_events") if isinstance(row.get("split_events"), list) else []
        for ev_idx, ev in enumerate(raw_events):
            if not isinstance(ev, dict):
                continue
            ev_timing_status = str(ev.get("timing_status") or "")
            ev_timing = ev.get("timing") if isinstance(ev.get("timing"), dict) else {}
            ev_quality = str(ev_timing.get("quality") or ev_timing_status or seg_quality)
            is_coarse = ev_timing_status == "coarse" or ev_quality == "coarse" or seg_quality == "coarse"
            if is_coarse:
                stats["coarse_count"] += 1
            raw_en = str(ev.get("en") or "")
            raw_display_en = str(ev.get("display_en") or "").strip()
            effective_display_en = raw_display_en or raw_en
            events_out.append({
                "id": str(ev.get("id") or f"{seg_id}:{ev_idx}"),
                "start": ev.get("start"),
                "end": ev.get("end"),
                "en": raw_en,
                "display_en": effective_display_en,
                "has_display_en": bool(raw_display_en and raw_display_en != raw_en.strip()),
                "zh": str(ev.get("zh") or ""),
                "timing_status": ev_timing_status,
                "timing_quality": ev_quality,
                "coarse": is_coarse,
            })
        stats["segments"] += 1
        stats["events"] += len(events_out)
        segments_out.append({
            "id": seg_id,
            "start": row.get("start"),
            "end": row.get("end"),
            "text": str(row.get("text") or ""),
            "translation": str(row.get("translation") or ""),
            "split_status": split_status,
            "timing_quality": seg_quality,
            "has_proofread": has_proofread,
            "split_events": events_out,
        })

    project_info = _classify_project_dir(target.parent, is_workspace_root=False, only_standard=False)
    sibling_videos = project_info["artifacts"]["videos"] if project_info else []
    ass_files = project_info["artifacts"]["ass_files"] if project_info else []
    primary_ass_path = _find_primary_bilingual_ass(target, source_lang, target_lang, ass_files)
    json_mtime = float(target.stat().st_mtime)
    ass_mtime = float(primary_ass_path.stat().st_mtime) if primary_ass_path and primary_ass_path.is_file() else None
    ass_modified_externally = bool(ass_mtime is not None and ass_mtime > json_mtime + 1.5)
    template_path = _resolve_template_path(project_root)

    return {
        "path": str(target),
        "project_path": str(target.parent),
        "sha256": digest,
        "editable": editable,
        "readonly_reason": readonly_reason,
        "source_lang": source_lang,
        "target_lang": target_lang,
        "stats": stats,
        "segments": segments_out,
        "videos": sibling_videos,
        "ass_path": str(primary_ass_path) if primary_ass_path else None,
        "json_mtime": round(json_mtime, 3),
        "ass_mtime": round(ass_mtime, 3) if ass_mtime is not None else None,
        "ass_modified_externally": ass_modified_externally,
        "ass_styles": parse_ass_styles(template_path),
    }


def _find_primary_bilingual_ass(
    subtitle_json: Path,
    source_lang: str,
    target_lang: str,
    ass_files: list[str],
) -> Path | None:
    stem = subtitle_json.name
    if stem.lower().endswith(".beautified.json"):
        base = stem[: -len(".beautified.json")]
    else:
        base = subtitle_json.stem
    preferred_name = f"{base}.{source_lang}-{target_lang}.ass".lower()
    for raw in ass_files:
        p = Path(raw)
        if p.name.lower() == preferred_name and p.is_file():
            return p.resolve()
    for raw in ass_files:
        p = Path(raw)
        if f".{source_lang}-{target_lang}.ass" in p.name.lower() and p.is_file():
            return p.resolve()
    for raw in ass_files:
        p = Path(raw)
        if p.is_file():
            return p.resolve()
    return None


def validate_subtitle_patches(segments_patch: Any) -> list[str]:
    """Return user-facing validation errors for subtitle patches without exposing internals."""
    if not isinstance(segments_patch, list):
        return ["segments_patch 必须是数组"]
    errors: list[str] = []
    for entry in segments_patch:
        if not isinstance(entry, dict) or type(entry.get("id")) is not int:
            errors.append("每个句段补丁必须包含整数 id")
            continue
        seg_id = entry["id"]
        if "translation" in entry:
            trans = entry["translation"]
            if not isinstance(trans, str) or not trans.strip():
                errors.append(f"句段 #{seg_id} 的整句译文不能为空")
        if "split_events" in entry:
            evs = entry["split_events"]
            if not isinstance(evs, list):
                errors.append(f"句段 #{seg_id} 的 split_events 必须是数组")
                continue
            for ev in evs:
                if not isinstance(ev, dict) or not isinstance(ev.get("id"), str):
                    errors.append(f"句段 #{seg_id} 存在缺少 id 的字幕事件")
                    continue
                ev_id = ev["id"]
                if "zh" in ev:
                    if not isinstance(ev["zh"], str) or not ev["zh"].strip():
                        errors.append(f"字幕事件 {ev_id} 的目标译文不能为空")
                if "display_en" in ev and ev["display_en"] is not None:
                    if not isinstance(ev["display_en"], str):
                        errors.append(f"字幕事件 {ev_id} 的英文展示文本必须是字符串")
                if "start" in ev and "end" in ev:
                    try:
                        s_val = float(ev["start"])
                        e_val = float(ev["end"])
                    except (TypeError, ValueError):
                        errors.append(f"字幕事件 {ev_id} 的起止时间格式无效")
                        continue
                    if not (math.isfinite(s_val) and math.isfinite(e_val) and 0.0 <= s_val < e_val):
                        errors.append(f"字幕事件 {ev_id} 的起止时间无效 ({s_val:.3f} -> {e_val:.3f})")
        if len(errors) >= 5:
            break
    return errors


def save_subtitle_document(
    path: Path,
    project_dir: Path,
    expected_sha256: str,
    segments_patch: list[dict[str, Any]],
    *,
    reexport: bool = True,
) -> dict[str, Any]:
    target = Path(path).expanduser().resolve()
    if not target.is_file():
        raise FileNotFoundError(f"subtitle JSON does not exist: {target}")
    if not isinstance(segments_patch, list):
        raise ValueError("segments must be a list")

    current_hash = file_sha256(target)
    if expected_sha256 and current_hash != expected_sha256:
        raise ConflictError("字幕文件在编辑期间已被外部修改，请刷新后重试")

    from .. import proofread as pr

    payload = read_json_object(target)
    transcript = pr.load_completed_translation(target, payload)
    project_root = Path(project_dir).resolve()
    config = ProjectConfig.load(project_root, target.parent)
    source_lang, target_lang = pr.language_pair(
        argparse.Namespace(source_lang="", target_lang=""),
        config.values,
        payload,
    )

    patch_by_id: dict[int, dict[str, Any]] = {}
    for entry in segments_patch:
        if not isinstance(entry, dict) or type(entry.get("id")) is not int:
            raise ValueError("每个句段补丁必须包含整数 id")
        patch_by_id[entry["id"]] = entry

    changed_events = 0
    changed_segments = 0
    for segment in transcript.segments:
        patch = patch_by_id.get(segment.index)
        if patch is None:
            continue
        if "translation" in patch:
            new_trans = patch["translation"]
            if not isinstance(new_trans, str) or not new_trans.strip():
                raise ValueError(f"句段 #{segment.index} 的整句译文不能为空")
            cleaned = new_trans.strip()
            if cleaned != segment.translation:
                segment.translation = cleaned
                changed_segments += 1
        if "split_events" in patch:
            raw_ev_patches = patch["split_events"]
            if not isinstance(raw_ev_patches, list):
                raise ValueError(f"句段 #{segment.index} 的 split_events 必须是数组")
            ev_by_id = {}
            for ev_patch in raw_ev_patches:
                if not isinstance(ev_patch, dict) or not isinstance(ev_patch.get("id"), str):
                    raise ValueError("每个字幕事件补丁必须包含字符串 id")
                ev_by_id[ev_patch["id"]] = ev_patch
            for event in segment.split_events:
                ev_patch = ev_by_id.get(event.id)
                if ev_patch is None:
                    continue
                ev_changed = False
                if "zh" in ev_patch:
                    new_zh = ev_patch["zh"]
                    if not isinstance(new_zh, str) or not new_zh.strip():
                        raise ValueError(f"字幕事件 {event.id} 的目标译文不能为空")
                    cleaned_zh = new_zh.strip()
                    if cleaned_zh != event.zh:
                        event.zh = cleaned_zh
                        ev_changed = True
                if "display_en" in ev_patch and ev_patch["display_en"] is not None:
                    new_display_en = ev_patch["display_en"]
                    if not isinstance(new_display_en, str):
                        raise ValueError(f"字幕事件 {event.id} 的英文展示文本必须是字符串")
                    cleaned_en = new_display_en.strip()
                    normalized_en = "" if (not cleaned_en or cleaned_en == event.en.strip()) else cleaned_en
                    if normalized_en != (event.display_en or ""):
                        event.display_en = normalized_en
                        ev_changed = True
                if "start" in ev_patch or "end" in ev_patch:
                    new_start = float(ev_patch.get("start", event.start if event.start is not None else 0.0))
                    new_end = float(ev_patch.get("end", event.end if event.end is not None else 0.0))
                    if not (math.isfinite(new_start) and math.isfinite(new_end) and 0.0 <= new_start < new_end):
                        raise ValueError(f"字幕事件 {event.id} 的起止时间无效 ({new_start} -> {new_end})")
                    if event.start != round(new_start, 3) or event.end != round(new_end, 3):
                        event.start = round(new_start, 3)
                        event.end = round(new_end, 3)
                        ev_changed = True
                if ev_changed:
                    changed_events += 1
            timed_starts = [e.start for e in segment.split_events if e.start is not None]
            timed_ends = [e.end for e in segment.split_events if e.end is not None]
            if timed_starts and timed_ends:
                new_seg_start = min(timed_starts)
                new_seg_end = max(timed_ends)
                if new_seg_start < new_seg_end:
                    segment.start = new_seg_start
                    segment.end = new_seg_end

    # Reflect any manually trimmed timestamps onto payload before publish_results / JSON write
    for row, segment in zip(payload.get("segments", []), transcript.segments):
        row["start"] = round(segment.start, 3)
        row["end"] = round(segment.end, 3)
        for event_dict, event_obj in zip(row.get("split_events", []), segment.split_events):
            if event_obj.start is not None:
                event_dict["start"] = round(event_obj.start, 3)
            if event_obj.end is not None:
                event_dict["end"] = round(event_obj.end, 3)

    args = argparse.Namespace(output_json=None, output=None)
    destination, ctx = pr.output_paths(args, target, source_lang, target_lang)

    exported_files: list[str] = []
    if reexport:
        import translate_srt as t
        from ..stages import _ffprobe_path

        project_info = _classify_project_dir(target.parent, is_workspace_root=False, only_standard=False)
        primary_video = str((project_info or {}).get("primary_video") or "")
        ffmpeg_bin = config.resolve_tool("FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "ffmpeg") or "ffmpeg"
        ffprobe_bin = _ffprobe_path(ffmpeg_bin)
        local_template = _resolve_template_path(project_root)
        if local_template is not None:
            t.load_template(str(local_template))
            pr.publish_results(
                transcript,
                payload,
                target,
                current_hash,
                destination,
                current_hash,
                ctx,
                str(local_template),
                env=config.values,
                video_path=primary_video,
                ffprobe_path=ffprobe_bin,
            )
        else:
            resource = importlib.resources.files("subtitle_translation").joinpath("examples", "template.ass.example")
            with importlib.resources.as_file(resource) as fallback_template:
                t.load_template(str(fallback_template))
                pr.publish_results(
                    transcript,
                    payload,
                    target,
                    current_hash,
                    destination,
                    current_hash,
                    ctx,
                    str(fallback_template),
                    env=config.values,
                    video_path=primary_video,
                    ffprobe_path=ffprobe_bin,
                )
        exported_files = [str(Path(getattr(ctx, field)).resolve()) for field in pr.EXPORT_FIELDS]
    else:
        updated = copy.deepcopy(payload)
        for row, segment in zip(updated["segments"], transcript.segments):
            row["translation"] = segment.translation
            for event_dict, event_obj in zip(row["split_events"], segment.split_events):
                event_dict["zh"] = event_obj.zh
                cleaned_display_en = str(getattr(event_obj, "display_en", "") or "").strip()
                if cleaned_display_en and cleaned_display_en != str(event_obj.en or "").strip():
                    event_dict["display_en"] = cleaned_display_en
                else:
                    event_dict.pop("display_en", None)
        updated.pop("word_segments", None)
        updated["subtitle_languages"] = {
            **updated.get("subtitle_languages", {}),
            "source": ctx.source_lang_code,
            "target": ctx.target_lang_code,
        }
        atomic_write_json(destination, updated)
        marker = target.parent / ".asr_work" / "text_events" / (json_sha256(str(target)) + ".timed.json")
        if marker.is_file():
            try:
                manifest = read_json_object(marker)
                if manifest.get("sha256") == current_hash:
                    atomic_write_json(marker, {**manifest, "sha256": file_sha256(destination)})
            except (OSError, ValueError):
                pass

    refreshed = load_subtitle_document(destination, project_root)
    refreshed["saved"] = True
    refreshed["changed_segments"] = changed_segments
    refreshed["changed_events"] = changed_events
    refreshed["exported_files"] = exported_files
    return refreshed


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
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass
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


def open_in_file_manager(path: Path) -> None:
    target = Path(path).expanduser().resolve()
    if not target.exists():
        raise FileNotFoundError(f"路径不存在: {target}")
    if os.name == "nt":
        if target.is_file():
            subprocess.Popen(["explorer.exe", f"/select,{target}"])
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
