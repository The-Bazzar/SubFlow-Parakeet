"""Structured subtitle document loading, ASS style parsing, validation, and atomic saving."""

from __future__ import annotations

import argparse
import contextlib
import copy
import importlib.resources
import math
import os
import re
from pathlib import Path
from typing import Any, Literal

from ..artifacts import atomic_write_json, file_sha256, json_sha256, read_json_object
from ..ass_baseline import (
    AssConflictError,
    allocate_versioned_ass_path,
    inspect_ass_targets_overwrite,
)
from ..config import ProjectConfig
from ..subtitle_qa import audit_bilingual_row, detect_number_drift, parse_glossary_terms
from .project_scanner import ConflictError, _classify_project_dir

# Mirrors project_metadata.GLOSSARY_FALLBACK_MARKER to avoid importing openai on the fast read path.
_GLOSSARY_FALLBACK_MARKER = "<!-- subtitle-translation: glossary fallback -->"


def _load_sibling_glossary_terms(project_dir: Path) -> list[tuple[str, str]]:
    glossary_path = project_dir / "glossary.md"
    if not glossary_path.is_file():
        return []
    try:
        raw_text = glossary_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    cleaned = "\n".join(
        line
        for line in raw_text.splitlines()
        if not line.lstrip("\ufeff").lstrip().startswith(_GLOSSARY_FALLBACK_MARKER)
    ).strip()
    return parse_glossary_terms(cleaned) if cleaned else []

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
        resource = importlib.resources.files("subtitle_translation").joinpath("examples").joinpath("template.ass.example")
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
            with contextlib.suppress(ValueError):
                play_res_x = int(line.split(":", 1)[1].strip())
        elif line.lower().startswith("playresy:"):
            with contextlib.suppress(ValueError):
                play_res_y = int(line.split(":", 1)[1].strip())
        elif in_styles and line.startswith("Format:"):
            format_fields = [part.strip() for part in line.split(":", 1)[1].split(",")]
        elif in_styles and line.startswith("Style:") and format_fields:
            parts = [part.strip() for part in line.split(":", 1)[1].split(",", len(format_fields) - 1)]
            if len(parts) != len(format_fields):
                continue
            row = dict(zip(format_fields, parts, strict=False))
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
            isinstance(seg_start, bool)
            or isinstance(seg_end, bool)
            or not isinstance(seg_start, (int, float))
            or not isinstance(seg_end, (int, float))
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
                isinstance(ev_start, bool)
                or isinstance(ev_end, bool)
                or not isinstance(ev_start, (int, float))
                or not isinstance(ev_end, (int, float))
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


def _find_primary_bilingual_ass(
    subtitle_json: Path,
    source_lang: str,
    target_lang: str,
    ass_files: list[str],
) -> Path | None:
    stem = subtitle_json.name
    base = stem[:-len(".beautified.json")] if stem.lower().endswith(".beautified.json") else subtitle_json.stem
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
        raw_stored = payload.get("subtitle_languages")
        stored = raw_stored if isinstance(raw_stored, dict) else {}
        source_lang = str(stored.get("source") or payload.get("language") or config.get("SOURCE_LANG", "en"))
        target_lang = str(stored.get("target") or config.get("TARGET_LANG", "zh"))

    raw_segments_val = payload.get("segments")
    raw_segments = raw_segments_val if isinstance(raw_segments_val, list) else []
    glossary_terms = _load_sibling_glossary_terms(target.parent)
    max_visual_width = 52.0 if target_lang.strip().lower().startswith("zh") else 0.0
    segments_out: list[dict[str, Any]] = []
    stats = {"segments": 0, "events": 0, "fallback_count": 0, "coarse_count": 0, "proofread_count": 0, "qa_issues": 0}

    for idx, row in enumerate(raw_segments):
        if not isinstance(row, dict):
            continue
        seg_id = row.get("id", idx)
        split_status = str(row.get("split_status") or "")
        raw_seg_timing = row.get("segment_timing")
        seg_timing = raw_seg_timing if isinstance(raw_seg_timing, dict) else {}
        seg_quality = str(seg_timing.get("quality") or row.get("timing_status") or "")
        has_proofread = bool(row.get("proofread_key"))
        if has_proofread:
            stats["proofread_count"] += 1
        if split_status == "whole_fallback":
            stats["fallback_count"] += 1

        events_out: list[dict[str, Any]] = []
        raw_events_val = row.get("split_events")
        raw_events = raw_events_val if isinstance(raw_events_val, list) else []
        valid_events = [ev for ev in raw_events if isinstance(ev, dict)]
        whole_drift_remaining: set[str] | None = None
        if len(valid_events) > 1:
            joined_src = " ".join(
                (str(ev.get("display_en") or "").strip() or str(ev.get("en") or "")).strip()
                for ev in valid_events
            ).strip()
            joined_tgt = " ".join(str(ev.get("zh") or "").strip() for ev in valid_events).strip()
            whole_drift_remaining = set(detect_number_drift(joined_src, joined_tgt))
        for ev_idx, ev in enumerate(raw_events):
            if not isinstance(ev, dict):
                continue
            ev_timing_status = str(ev.get("timing_status") or "")
            raw_ev_timing = ev.get("timing")
            ev_timing = raw_ev_timing if isinstance(raw_ev_timing, dict) else {}
            ev_quality = str(ev_timing.get("quality") or ev_timing_status or seg_quality)
            is_coarse = ev_timing_status == "coarse" or ev_quality == "coarse" or seg_quality == "coarse"
            if is_coarse:
                stats["coarse_count"] += 1
            raw_en = str(ev.get("en") or "")
            raw_display_en = str(ev.get("display_en") or "").strip()
            effective_display_en = raw_display_en or raw_en
            zh_text = str(ev.get("zh") or "")
            qa_flags = audit_bilingual_row(
                effective_display_en,
                zh_text,
                source_lang=source_lang,
                target_lang=target_lang,
                terms=glossary_terms,
                check_number_drift=(whole_drift_remaining is None),
                max_visual_width=max_visual_width,
            )
            if whole_drift_remaining and zh_text.strip():
                ev_missing = [
                    tok for tok in detect_number_drift(effective_display_en, zh_text) if tok in whole_drift_remaining
                ]
                if ev_missing:
                    qa_flags.append(
                        {
                            "code": "number_drift",
                            "severity": "warn",
                            "label": "数字偏差",
                            "message": f"target omits source numbers {ev_missing!r}",
                        }
                    )
            if qa_flags:
                stats["qa_issues"] += 1
            events_out.append({
                "id": str(ev.get("id") or f"{seg_id}:{ev_idx}"),
                "start": ev.get("start"),
                "end": ev.get("end"),
                "en": raw_en,
                "display_en": effective_display_en,
                "has_display_en": bool(raw_display_en and raw_display_en != raw_en.strip()),
                "zh": zh_text,
                "timing_status": ev_timing_status,
                "timing_quality": ev_quality,
                "coarse": is_coarse,
                "qa_flags": qa_flags,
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
    stem = target.name
    base = stem[:-len(".beautified.json")] if stem.lower().endswith(".beautified.json") else target.stem
    canonical_bilingual_ass = target.parent / f"{base}.{source_lang}-{target_lang}.ass"
    sibling_ass_targets = [
        canonical_bilingual_ass,
        target.parent / f"{base}.{source_lang}.ass",
        target.parent / f"{base}.{target_lang}.ass",
    ]
    json_mtime = float(target.stat().st_mtime)
    ass_mtime = float(primary_ass_path.stat().st_mtime) if primary_ass_path and primary_ass_path.is_file() else None
    ass_check = inspect_ass_targets_overwrite(
        sibling_ass_targets,
        project_dir=target.parent,
        primary_path=canonical_bilingual_ass,
    )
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
        "ass_modified_externally": bool(ass_check["modified"]),
        "ass_sha256": ass_check["ass_sha256"],
        "ass_conflict_reason": ass_check["reason"],
        "ass_conflicting_paths": ass_check["conflicting_paths"],
        "ass_styles": parse_ass_styles(template_path),
    }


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
                if "zh" in ev and (not isinstance(ev["zh"], str) or not ev["zh"].strip()):
                    errors.append(f"字幕事件 {ev_id} 的目标译文不能为空")
                if "display_en" in ev and ev["display_en"] is not None and not isinstance(ev["display_en"], str):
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
    ass_policy: Literal["protect", "overwrite", "save_new"] = "protect",
    overwrite_ass_sha256: str | None = None,
) -> dict[str, Any]:
    target = Path(path).expanduser().resolve()
    if not target.is_file():
        raise FileNotFoundError(f"subtitle JSON does not exist: {target}")
    if not isinstance(segments_patch, list):
        raise ValueError("segments must be a list")
    if ass_policy not in {"protect", "overwrite", "save_new"}:
        raise ValueError(f"unsupported ass_policy: {ass_policy}")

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

    for row, segment in zip(payload.get("segments", []), transcript.segments, strict=False):
        row["start"] = round(segment.start, 3)
        row["end"] = round(segment.end, 3)
        for event_dict, event_obj in zip(row.get("split_events", []), segment.split_events, strict=False):
            if event_obj.start is not None:
                event_dict["start"] = round(event_obj.start, 3)
            if event_obj.end is not None:
                event_dict["end"] = round(event_obj.end, 3)

    args = argparse.Namespace(output_json=None, output=None)
    destination, ctx = pr.output_paths(args, target, source_lang, target_lang)

    exported_files: list[str] = []
    saved_ass_path: str | None = None
    if reexport:
        from ..stage_common import _ffprobe_path
        from ..subtitle_export import load_template

        project_info = _classify_project_dir(target.parent, is_workspace_root=False, only_standard=False)
        primary_video = str((project_info or {}).get("primary_video") or "")
        ffmpeg_bin = config.resolve_tool("FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "ffmpeg") or "ffmpeg"
        ffprobe_bin = _ffprobe_path(ffmpeg_bin)
        export_ctx = ctx
        export_fields: tuple[str, ...] = pr.EXPORT_FIELDS
        protect_external_ass = True
        confirmed_sha: str | None = None
        if ass_policy == "protect":
            ass_check = inspect_ass_targets_overwrite(
                [ctx.bilingual_ass, ctx.source_ass, ctx.target_ass],
                project_dir=destination.parent,
                primary_path=Path(ctx.bilingual_ass).resolve(),
            )
            if ass_check["modified"]:
                names = ", ".join(Path(p).name for p in ass_check["conflicting_paths"])
                raise AssConflictError(
                    ass_path=str(ass_check["ass_path"]),
                    ass_sha256=str(ass_check["ass_sha256"]),
                    reason=str(ass_check["reason"]),
                    conflicting_paths=ass_check["conflicting_paths"],
                    detail=(
                        f"External ASS modification detected ({ass_check['reason']}): {names}. "
                        "Refusing to overwrite without confirmation."
                    ),
                )
        elif ass_policy == "save_new":
            export_fields = ("split_source_srt", "split_target_srt", "bilingual_ass")
            protect_external_ass = True
        elif ass_policy == "overwrite":
            confirmed_sha = (overwrite_ass_sha256 or "").strip() or None
            if confirmed_sha is None:
                ass_check = inspect_ass_targets_overwrite(
                    [ctx.bilingual_ass, ctx.source_ass, ctx.target_ass],
                    project_dir=destination.parent,
                    primary_path=Path(ctx.bilingual_ass).resolve(),
                )
                if ass_check["modified"]:
                    names = ", ".join(Path(p).name for p in ass_check["conflicting_paths"])
                    raise AssConflictError(
                        ass_path=str(ass_check["ass_path"]),
                        ass_sha256=str(ass_check["ass_sha256"]),
                        reason=str(ass_check["reason"]),
                        conflicting_paths=ass_check["conflicting_paths"],
                        detail=(
                            f"External ASS modification detected ({ass_check['reason']}): {names}. "
                            "Confirmation digest is required to overwrite."
                        ),
                    )
        local_template = _resolve_template_path(project_root)

        def _publish_with_template(template_str: str) -> None:
            nonlocal export_ctx, saved_ass_path
            load_template(template_str)
            max_attempts = 4 if ass_policy == "save_new" else 1
            for attempt in range(max_attempts):
                if ass_policy == "save_new":
                    new_ass_path = allocate_versioned_ass_path(Path(ctx.bilingual_ass))
                    export_ctx = copy.copy(ctx)
                    export_ctx.bilingual_ass = str(new_ass_path)
                    saved_ass_path = str(new_ass_path.resolve())
                try:
                    pr.publish_results(
                        transcript,
                        payload,
                        target,
                        current_hash,
                        destination,
                        current_hash,
                        export_ctx,
                        template_str,
                        env=config.values,
                        video_path=primary_video,
                        ffprobe_path=ffprobe_bin,
                        protect_external_ass=protect_external_ass,
                        overwrite_ass_sha256=confirmed_sha,
                        export_fields=export_fields,
                    )
                    return
                except AssConflictError:
                    if ass_policy == "save_new" and attempt + 1 < max_attempts:
                        continue
                    raise

        if local_template is not None:
            _publish_with_template(str(local_template))
        else:
            resource = importlib.resources.files("subtitle_translation").joinpath("examples").joinpath("template.ass.example")
            with importlib.resources.as_file(resource) as fallback_template:
                _publish_with_template(str(fallback_template))
        exported_files = [str(Path(getattr(export_ctx, field)).resolve()) for field in export_fields]
    else:
        updated = copy.deepcopy(payload)
        for row, segment in zip(updated["segments"], transcript.segments, strict=False):
            row["translation"] = segment.translation
            for event_dict, event_obj in zip(row["split_events"], segment.split_events, strict=False):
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
    if saved_ass_path is not None:
        refreshed["saved_ass_path"] = saved_ass_path
    return refreshed
