"""Deterministic Gate 2: subtitle part/metadata validation and partial resume inspection."""

from __future__ import annotations

import contextlib
import re
from pathlib import Path
from typing import Any

from ..artifacts import file_sha256, read_json_object
from ..bilingual_translation import source_ranges, translation_row_text
from ..llm_session import _strip_speaker_labels
from ..source_alignment import source_word_boundaries
from ..transcript_models import TranscriptContext
from .adapter import load_harness_session_state
from .bundle import verify_input_integrity
from .lint import MAX_REPORTED_ERRORS, lint_bundle_deliverables
from .review_gate import _build_frozen_transcript, _chapters_from_manifest

_PLACEHOLDER_PATTERNS = (
    re.compile(r"^\s*(?:\.{3,}|…+|todo|tbd|n/a|待翻译|待译|略)\s*$", re.IGNORECASE),
    re.compile(r"^\s*\[(?:todo|tbd|placeholder|translate|待翻译)\]\s*$", re.IGNORECASE),
)
_CJK_NO_JOIN_END = frozenset("，。！？；：、…「《（—-")
_CJK_NO_JOIN_START = frozenset("」》）")


def _looks_like_placeholder(text: str) -> bool:
    return any(pattern.match(text) for pattern in _PLACEHOLDER_PATTERNS)


def _validate_metadata_output(job_dir: Path, manifest: dict[str, Any]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    if not manifest.get("has_metadata"):
        return None, []
    meta_path = job_dir / "out" / "metadata.json"
    if not meta_path.is_file():
        return None, [{"code": "missing_metadata", "message": "out/metadata.json is required for this video"}]
    try:
        data = read_json_object(meta_path)
    except (OSError, ValueError) as error:
        return None, [{"code": "invalid_metadata_json", "message": f"out/metadata.json is invalid JSON: {error}"}]

    errors: list[dict[str, Any]] = []
    title = data.get("title", "")
    description = data.get("description", "")
    tags = data.get("tags", [])
    chapters_out = data.get("chapters", [])
    if not isinstance(title, str):
        errors.append({"code": "invalid_metadata", "message": "metadata.title must be a string"})
    if not isinstance(description, str):
        errors.append({"code": "invalid_metadata", "message": "metadata.description must be a string"})
    if not isinstance(tags, list) or any(not isinstance(tag, str) for tag in tags):
        errors.append({"code": "invalid_metadata", "message": "metadata.tags must be a list of strings"})

    expected_chapters = _chapters_from_manifest(manifest)
    if expected_chapters:
        if not isinstance(chapters_out, list):
            errors.append({"code": "invalid_metadata", "message": "metadata.chapters must be a list"})
        else:
            seen_ids: set[int] = set()
            expected_ids = {chapter.id for chapter in expected_chapters}
            for item in chapters_out:
                if not isinstance(item, dict):
                    errors.append({"code": "invalid_chapter", "message": "each chapter must be an object with id and title"})
                    continue
                cid = item.get("id")
                ctitle = item.get("title")
                if type(cid) is not int or cid not in expected_ids:
                    errors.append({"code": "invalid_chapter_id", "message": f"unexpected chapter id: {cid!r}"})
                    continue
                if cid in seen_ids:
                    errors.append({"code": "duplicate_chapter_id", "message": f"duplicate chapter id: {cid}"})
                    continue
                if not isinstance(ctitle, str) or not ctitle.strip():
                    errors.append({"code": "empty_chapter_title", "message": f"chapter {cid} title must be non-empty"})
                    continue
                seen_ids.add(cid)
            missing_ids = sorted(expected_ids - seen_ids)
            if missing_ids:
                errors.append({"code": "missing_chapter_ids", "message": f"missing chapter ids: {missing_ids}"})
    elif chapters_out not in ([], None):
        errors.append({"code": "unexpected_chapters", "message": "metadata.chapters must be an empty array when input has no chapters"})

    if errors:
        return None, errors
    return {
        "title": title,
        "description": description,
        "tags": tags,
        "chapters": chapters_out if isinstance(chapters_out, list) else [],
    }, []


def _derive_whole_translation(cleaned_targets: list[str], target_lang_code: str) -> str:
    """Derive a sentence-level translation from split target_parts when whole text is omitted."""
    if len(cleaned_targets) == 1:
        return cleaned_targets[0]
    code = (target_lang_code or "").strip().lower()
    if code.startswith(("zh", "ja", "ko")):
        out = cleaned_targets[0]
        sep = "、" if code.startswith("ja") else "，"
        for nxt in cleaned_targets[1:]:
            if not out or not nxt or out[-1] in _CJK_NO_JOIN_END or nxt[0] in _CJK_NO_JOIN_START:
                out += nxt
            else:
                out += sep + nxt
        return out
    return " ".join(cleaned_targets)


def _parse_part_selection(spec: str, total_parts: int) -> set[int]:
    """Parse 1-based part selectors like '1-5' or '1,2,3' into a validated set of part indices."""
    raw = (spec or "").strip()
    if not raw:
        raise ValueError("parts selector must not be empty")
    selected: set[int] = set()
    for token in raw.split(","):
        piece = token.strip()
        if not piece:
            continue
        if "-" in piece:
            lo_s, hi_s = piece.split("-", 1)
            lo = int(lo_s.strip())
            hi = int(hi_s.strip())
            if lo <= 0 or hi < lo or hi > total_parts:
                raise ValueError(f"part range {piece!r} out of bounds (1..{total_parts})")
            selected.update(range(lo, hi + 1))
        else:
            idx = int(piece)
            if idx <= 0 or idx > total_parts:
                raise ValueError(f"part index {idx} out of bounds (1..{total_parts})")
            selected.add(idx)
    if not selected:
        raise ValueError("parts selector resolved to empty set")
    return selected


def extract_part_tail_context(
    job_dir: Path,
    part_output_rel: str,
    *,
    max_items: int = 6,
) -> list[dict[str, Any]]:
    """Extract the last few translated sentences from a completed part for cross-session continuity."""
    if max_items <= 0 or not part_output_rel:
        return []
    out_path = job_dir / part_output_rel
    if not out_path.is_file():
        return []
    try:
        out_data = read_json_object(out_path)
    except (OSError, ValueError):
        return []
    items = out_data.get("items")
    if not isinstance(items, list) or not items:
        return []

    source_by_id: dict[int, str] = {}
    in_name = Path(part_output_rel).name.replace("subtitles_part_", "sentences_part_")
    in_path = job_dir / "work" / in_name
    if in_path.is_file():
        try:
            in_data = read_json_object(in_path)
            for sitem in in_data.get("sentences") or in_data.get("items") or []:
                if isinstance(sitem, dict) and isinstance(sitem.get("id"), int):
                    source_by_id[sitem["id"]] = str(sitem.get("source") or "")
        except (OSError, ValueError):
            pass

    tail: list[dict[str, Any]] = []
    for row in items[-max_items:]:
        if not isinstance(row, dict) or not isinstance(row.get("id"), int):
            continue
        sid = row["id"]
        tp = row.get("target_parts")
        if isinstance(tp, list) and tp:
            tr_text = " / ".join(str(p).strip() for p in tp if str(p).strip())
        else:
            tr_text = ""
            for key in ("zh", "translation", "text"):
                val = row.get(key)
                if isinstance(val, str) and val.strip():
                    tr_text = val.strip()
                    break
            if not tr_text:
                for key, val in row.items():
                    if key not in {"id", "source", "source_parts", "display_source", "display_source_parts"} and isinstance(val, str) and val.strip():
                        tr_text = val.strip()
                        break
        if not tr_text:
            continue
        entry: dict[str, Any] = {"id": sid, "translation": tr_text}
        if sid in source_by_id and source_by_id[sid]:
            entry["source"] = source_by_id[sid]
        tail.append(entry)
    return tail


def _validate_part_output(
    job_dir: Path,
    part_info: dict[str, Any],
    segments_by_id: dict[int, Any],
    ctx: Any,
    *,
    split_enabled: bool,
    mfa_enabled: bool,
) -> tuple[dict[int, dict[str, Any]], int, list[dict[str, Any]]]:
    errors: list[dict[str, Any]] = []
    parsed_rows: dict[int, dict[str, Any]] = {}
    total_events = 0

    input_path = job_dir / part_info["input_file"]
    output_path = job_dir / part_info["output_file"]
    if not input_path.is_file() or file_sha256(input_path) != part_info["input_sha256"]:
        errors.append({"code": "work_file_tampered", "message": f"{part_info['input_file']} was modified"})
        return parsed_rows, total_events, errors
    if not output_path.is_file():
        errors.append({"code": "missing_part_output", "message": f"{part_info['output_file']} is missing"})
        return parsed_rows, total_events, errors
    try:
        part_data = read_json_object(output_path)
    except (OSError, ValueError) as error:
        errors.append({"code": "invalid_part_json", "message": f"{part_info['output_file']}: {error}"})
        return parsed_rows, total_events, errors
    raw_items = part_data.get("items")
    if not isinstance(raw_items, list):
        errors.append({"code": "invalid_part_schema", "message": f"{part_info['output_file']} must contain an 'items' list"})
        return parsed_rows, total_events, errors

    expected_ids = list(part_info["sentence_ids"])
    expected_set = set(expected_ids)
    part_seen: set[int] = set()
    for row in raw_items:
        if not isinstance(row, dict):
            errors.append({"code": "invalid_item", "file": part_info["output_file"], "message": "each item must be a JSON object"})
            continue
        sid = row.get("id")
        if type(sid) is not int or sid not in expected_set:
            errors.append({"id": sid, "file": part_info["output_file"], "code": "unexpected_id", "message": f"unexpected sentence id {sid!r}"})
            continue
        if sid in part_seen:
            errors.append({"id": sid, "file": part_info["output_file"], "code": "duplicate_id", "message": f"duplicate sentence id {sid}"})
            continue
        part_seen.add(sid)

        segment = segments_by_id[sid]

        if split_enabled:
            raw_source_parts = row.get("source_parts")
            raw_target_parts = row.get("target_parts")
            has_explicit_whole = any(
                key in row and row[key] is not None
                for key in (ctx.target_lang_code, "translation")
            )
            if raw_target_parts is None and raw_source_parts is None:
                try:
                    whole = translation_row_text(row, ctx)
                except ValueError as error:
                    errors.append({"id": sid, "file": part_info["output_file"], "code": "invalid_translation", "message": str(error)})
                    continue
                if _looks_like_placeholder(whole):
                    errors.append({"id": sid, "file": part_info["output_file"], "code": "placeholder_translation", "message": "translation appears to be a placeholder"})
                    continue
                cleaned_targets = [_strip_speaker_labels(whole)]
                if not cleaned_targets[0] or _looks_like_placeholder(cleaned_targets[0]):
                    errors.append({"id": sid, "file": part_info["output_file"], "code": "invalid_translation", "message": "translation must be non-empty"})
                    continue
                source_parts = [segment.text]
            else:
                if not isinstance(raw_target_parts, list) or not raw_target_parts:
                    errors.append({"id": sid, "file": part_info["output_file"], "code": "invalid_split", "message": "split response needs nonempty target_parts"})
                    continue
                if any(not isinstance(p, str) or not p.strip() for p in raw_target_parts):
                    errors.append({"id": sid, "file": part_info["output_file"], "code": "invalid_split", "message": "split target_parts must be nonempty strings"})
                    continue
                cleaned_targets = [_strip_speaker_labels(p) for p in raw_target_parts]
                if any(not p for p in cleaned_targets):
                    errors.append({"id": sid, "file": part_info["output_file"], "code": "invalid_split", "message": "split target parts must be actual nonempty translations"})
                    continue
                if any(_looks_like_placeholder(p) for p in cleaned_targets):
                    errors.append({"id": sid, "file": part_info["output_file"], "code": "placeholder_translation", "message": "translation appears to be a placeholder"})
                    continue
                if raw_source_parts is None:
                    if len(cleaned_targets) == 1:
                        source_parts = [segment.text]
                    else:
                        errors.append({"id": sid, "file": part_info["output_file"], "code": "invalid_split", "message": "split response with multiple target_parts requires matching source_parts"})
                        continue
                else:
                    if not isinstance(raw_source_parts, list) or len(raw_source_parts) != len(cleaned_targets):
                        errors.append({"id": sid, "file": part_info["output_file"], "code": "invalid_split", "message": "split response needs equal nonempty source_parts and target_parts"})
                        continue
                    if any(not isinstance(p, str) or not p.strip() for p in raw_source_parts):
                        errors.append({"id": sid, "file": part_info["output_file"], "code": "invalid_split", "message": "split parts must be nonempty strings"})
                        continue
                    source_parts = raw_source_parts

                if has_explicit_whole:
                    try:
                        whole = translation_row_text(row, ctx)
                    except ValueError as error:
                        errors.append({"id": sid, "file": part_info["output_file"], "code": "invalid_translation", "message": str(error)})
                        continue
                    if _looks_like_placeholder(whole):
                        errors.append({"id": sid, "file": part_info["output_file"], "code": "placeholder_translation", "message": "translation appears to be a placeholder"})
                        continue
                else:
                    whole = _derive_whole_translation(cleaned_targets, ctx.target_lang_code)

            try:
                ranges = source_ranges(segment.text, source_parts, ctx.source_lang_code)
            except ValueError as error:
                errors.append({"id": sid, "file": part_info["output_file"], "code": "source_range_error", "message": str(error)})
                continue
            if not mfa_enabled and len(ranges) > 1:
                try:
                    boundaries = source_word_boundaries(segment)
                    by_offset = {item["offset"]: item["id"] for item in boundaries}
                    cuts = [0, *[b for _a, b in ranges]]
                    if any(cut not in by_offset for cut in cuts):
                        raise ValueError("source excerpts have no reliable ASR word timing boundary")
                except ValueError as error:
                    errors.append({"id": sid, "file": part_info["output_file"], "code": "word_boundary_error", "message": str(error)})
                    continue
            cleaned_display_parts: list[str] | None = None
            if "display_source_parts" in row and row["display_source_parts"] is not None:
                raw_disp = row["display_source_parts"]
                if not isinstance(raw_disp, list) or len(raw_disp) != len(source_parts):
                    errors.append(
                        {
                            "id": sid,
                            "file": part_info["output_file"],
                            "code": "invalid_display_source",
                            "message": "display_source_parts must be a list matching the length of source_parts",
                        }
                    )
                    continue
                if any(not isinstance(p, str) or not p.strip() or _looks_like_placeholder(p) for p in raw_disp):
                    errors.append(
                        {
                            "id": sid,
                            "file": part_info["output_file"],
                            "code": "invalid_display_source",
                            "message": "display_source_parts entries must be non-empty non-placeholder strings",
                        }
                    )
                    continue
                cleaned_display_parts = [p.strip() for p in raw_disp]
            elif len(source_parts) == 1 and "display_source" in row and row["display_source"] is not None:
                raw_disp_src = row["display_source"]
                if not isinstance(raw_disp_src, str) or not raw_disp_src.strip() or _looks_like_placeholder(raw_disp_src):
                    errors.append(
                        {
                            "id": sid,
                            "file": part_info["output_file"],
                            "code": "invalid_display_source",
                            "message": "display_source must be a non-empty non-placeholder string",
                        }
                    )
                    continue
                cleaned_display_parts = [raw_disp_src.strip()]
            total_events += len(ranges)
            parsed_entry: dict[str, Any] = {
                "id": sid,
                "whole": whole,
                "source_parts": source_parts,
                "target_parts": cleaned_targets,
            }
            if cleaned_display_parts is not None:
                parsed_entry["display_source_parts"] = cleaned_display_parts
            parsed_rows[sid] = parsed_entry
        else:
            try:
                whole = translation_row_text(row, ctx)
            except ValueError as error:
                errors.append({"id": sid, "file": part_info["output_file"], "code": "invalid_translation", "message": str(error)})
                continue
            if _looks_like_placeholder(whole):
                errors.append({"id": sid, "file": part_info["output_file"], "code": "placeholder_translation", "message": "translation appears to be a placeholder"})
                continue
            cleaned_display_source = ""
            if "display_source" in row and row["display_source"] is not None:
                raw_disp_src = row["display_source"]
                if not isinstance(raw_disp_src, str) or not raw_disp_src.strip() or _looks_like_placeholder(raw_disp_src):
                    errors.append(
                        {
                            "id": sid,
                            "file": part_info["output_file"],
                            "code": "invalid_display_source",
                            "message": "display_source must be a non-empty non-placeholder string",
                        }
                    )
                    continue
                cleaned_display_source = raw_disp_src.strip()
            total_events += 1
            parsed_entry = {"id": sid, "whole": whole}
            if cleaned_display_source:
                parsed_entry["display_source"] = cleaned_display_source
            parsed_rows[sid] = parsed_entry

    missing = [sid for sid in expected_ids if sid not in part_seen]
    if missing:
        errors.append({"file": part_info["output_file"], "code": "missing_ids", "message": f"missing sentence ids: {missing[:20]}"})
    return parsed_rows, total_events, errors


def inspect_partial_bundle(job_dir: Path) -> dict[str, Any]:
    """Inspect a harness job directory and report which committed phases/parts/sessions can be safely resumed."""
    empty: dict[str, Any] = {
        "resumable": False,
        "review_committed": False,
        "phase1_resumable": False,
        "total_parts": 0,
        "completed_parts": [],
        "pending_parts": [],
        "metadata_ok": False,
        "session": None,
    }
    try:
        manifest = verify_input_integrity(job_dir)
    except (OSError, ValueError):
        return empty

    saved_session = load_harness_session_state(job_dir)
    phase1_only = {
        **empty,
        "session": saved_session,
        "phase1_resumable": bool(saved_session and saved_session.get("conversation_id")),
        "resumable": bool(saved_session and saved_session.get("conversation_id")),
    }

    try:
        state = read_json_object(job_dir / "work" / "review_state.json")
    except (OSError, ValueError):
        return phase1_only

    if state.get("job_identity") != manifest["job_identity"]:
        return phase1_only

    skip_knowledge = bool(manifest["skip_knowledge"])
    if not skip_knowledge:
        glossary_path = job_dir / "out" / "glossary.md"
        review_path = job_dir / "out" / "source_review.json"
        try:
            if (
                not glossary_path.is_file()
                or file_sha256(glossary_path) != state.get("glossary_sha256")
                or not review_path.is_file()
                or file_sha256(review_path) != state.get("source_review_sha256")
            ):
                return phase1_only
        except OSError:
            return phase1_only

    try:
        transcript = _build_frozen_transcript(manifest, state["review"])
    except (OSError, ValueError):
        return phase1_only

    ctx = TranscriptContext.from_json(
        manifest["source_json_path"],
        "",
        manifest["source_lang_code"],
        manifest["target_lang_code"],
    )
    segments_by_id = {seg.index: seg for seg in transcript.segments}
    split_enabled = bool(manifest["split_enabled"])
    mfa_enabled = bool(manifest["mfa_enabled"])
    parts = list(state.get("parts") or [])

    completed_parts: list[str] = []
    pending_parts: list[str] = []
    for part_info in parts:
        _, _, part_errors = _validate_part_output(
            job_dir,
            part_info,
            segments_by_id,
            ctx,
            split_enabled=split_enabled,
            mfa_enabled=mfa_enabled,
        )
        if not part_errors:
            completed_parts.append(str(part_info["output_file"]))
        else:
            pending_parts.append(str(part_info["output_file"]))

    _, meta_errors = _validate_metadata_output(job_dir, manifest)
    metadata_ok = len(meta_errors) == 0
    has_metadata = bool(manifest.get("has_metadata"))
    review_committed = not skip_knowledge
    phase1_resumable = (not review_committed) and bool(saved_session and saved_session.get("conversation_id"))
    resumable = review_committed or bool(completed_parts) or (has_metadata and metadata_ok) or phase1_resumable
    return {
        "resumable": resumable,
        "review_committed": review_committed,
        "phase1_resumable": phase1_resumable,
        "total_parts": len(parts),
        "completed_parts": completed_parts,
        "pending_parts": pending_parts,
        "metadata_ok": metadata_ok,
        "session": saved_session,
    }


def _verify_bundle_detailed(
    job_dir: Path,
    *,
    parts: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    try:
        manifest = verify_input_integrity(job_dir)
    except (OSError, ValueError) as error:
        return {
            "ok": False,
            "stage": "verify-bundle",
            "error_count": 1,
            "errors": [{"code": "input_integrity_error", "message": str(error)}],
        }, None

    state_path = job_dir / "work" / "review_state.json"
    if not state_path.is_file():
        return {
            "ok": False,
            "stage": "verify-bundle",
            "error_count": 1,
            "errors": [{"code": "missing_review_state", "message": "run commit-review before verify-bundle"}],
        }, None

    try:
        state = read_json_object(state_path)
    except (OSError, ValueError) as error:
        return {
            "ok": False,
            "stage": "verify-bundle",
            "error_count": 1,
            "errors": [{"code": "invalid_review_state", "message": str(error)}],
        }, None

    errors: list[dict[str, Any]] = []
    if state.get("job_identity") != manifest["job_identity"]:
        errors.append({"code": "review_state_mismatch", "message": "review_state.json does not match current job"})

    if not manifest["skip_knowledge"]:
        glossary_path = job_dir / "out" / "glossary.md"
        review_path = job_dir / "out" / "source_review.json"
        if not glossary_path.is_file() or file_sha256(glossary_path) != state.get("glossary_sha256"):
            errors.append({"code": "glossary_changed_after_commit", "message": "out/glossary.md changed after commit-review; re-run commit-review"})
        if not review_path.is_file() or file_sha256(review_path) != state.get("source_review_sha256"):
            errors.append({"code": "source_review_changed_after_commit", "message": "out/source_review.json changed after commit-review; re-run commit-review"})

    if errors:
        return {
            "ok": False,
            "stage": "verify-bundle",
            "error_count": len(errors),
            "errors": errors[:MAX_REPORTED_ERRORS],
        }, None

    try:
        transcript = _build_frozen_transcript(manifest, state["review"])
    except (OSError, ValueError) as error:
        return {
            "ok": False,
            "stage": "verify-bundle",
            "error_count": 1,
            "errors": [{"code": "frozen_transcript_error", "message": str(error)}],
        }, None

    ctx = TranscriptContext.from_json(
        manifest["source_json_path"],
        "",
        manifest["source_lang_code"],
        manifest["target_lang_code"],
    )
    segments_by_id = {seg.index: seg for seg in transcript.segments}
    split_enabled = bool(manifest["split_enabled"])
    mfa_enabled = bool(manifest["mfa_enabled"])
    parsed_rows: dict[int, dict[str, Any]] = {}
    total_events = 0

    all_parts = state.get("parts", [])
    selected_indices: set[int] | None = None
    if parts is not None and str(parts).strip():
        try:
            selected_indices = _parse_part_selection(str(parts), len(all_parts))
        except ValueError as error:
            return {
                "ok": False,
                "stage": "verify-bundle",
                "error_count": 1,
                "errors": [{"code": "invalid_parts_selector", "message": str(error)}],
            }, None

    checked_parts: list[dict[str, Any]] = []
    for pos, part_info in enumerate(all_parts, start=1):
        part_num = int(part_info.get("part_index") or pos)
        if selected_indices is not None and part_num not in selected_indices:
            continue
        checked_parts.append(part_info)
        part_rows, part_events, part_errors = _validate_part_output(
            job_dir,
            part_info,
            segments_by_id,
            ctx,
            split_enabled=split_enabled,
            mfa_enabled=mfa_enabled,
        )
        parsed_rows.update(part_rows)
        total_events += part_events
        errors.extend(part_errors)

    metadata_obj: dict[str, Any] | None = None
    if selected_indices is None:
        metadata_obj, meta_errors = _validate_metadata_output(job_dir, manifest)
        errors.extend(meta_errors)

    if errors:
        return {
            "ok": False,
            "stage": "verify-bundle",
            "error_count": len(errors),
            "errors": errors[:MAX_REPORTED_ERRORS],
        }, None

    glossary_markdown = ""
    glossary_out_path = job_dir / "out" / "glossary.md"
    if glossary_out_path.is_file():
        with contextlib.suppress(OSError):
            glossary_markdown = glossary_out_path.read_text(encoding="utf-8")

    quality_warnings = lint_bundle_deliverables(
        parsed_rows,
        segments_by_id,
        source_lang_code=manifest["source_lang_code"],
        target_lang_code=manifest["target_lang_code"],
        glossary_markdown=glossary_markdown,
    )
    report: dict[str, Any] = {
        "ok": True,
        "stage": "verify-bundle",
        "sentence_count": len(parsed_rows),
        "event_count": total_events,
        "part_count": len(checked_parts),
    }
    if selected_indices is not None:
        report["partial"] = True
        report["parts_checked"] = sorted(selected_indices)
    if quality_warnings:
        report["quality_warnings"] = quality_warnings

    return (
        report,
        {
            "manifest": manifest,
            "state": state,
            "parsed_rows": parsed_rows,
            "metadata": metadata_obj,
        },
    )


def run_verify_bundle(job_dir: Path, *, parts: str | None = None) -> dict[str, Any]:
    """Deterministic Gate 2: validate all (or selected batch) subtitle parts and metadata before exit."""
    report, _ = _verify_bundle_detailed(job_dir, parts=parts)
    return report
