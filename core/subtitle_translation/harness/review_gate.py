"""Deterministic Gate 1: source review validation and sentence part planning."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from ..artifacts import atomic_write_json, atomic_write_text, file_sha256, read_json_object, text_sha256
from ..chapters import Chapter
from ..project_metadata import GLOSSARY_FALLBACK_MARKER
from ..source_review import (
    REVIEW_POLICY,
    REVIEW_SCHEMA,
    SourceUnit,
    compose_adopted_text,
    fallback_review,
    validate_review,
)
from ..subtitle_export import load_transcript
from .bundle import format_compact_list_json, verify_input_integrity
from .lint import MAX_REPORTED_ERRORS, lint_english_source


def _units_from_manifest(manifest: dict[str, Any]) -> list[SourceUnit]:
    return [
        SourceUnit(
            id=int(item["id"]),
            text=str(item["text"]),
            start=float(item["start"]),
            end=float(item["end"]),
            source_id=str(item["source_id"]),
        )
        for item in manifest["source_units"]
    ]


def _chapters_from_manifest(manifest: dict[str, Any]) -> list[Chapter]:
    return [
        Chapter(id=int(item["id"]), start_time=float(item["start_time"]), title=str(item["title"]))
        for item in manifest.get("chapters", [])
    ]


def _parse_source_review_submission(
    raw: dict[str, Any],
    units: list[SourceUnit],
    source_lang_code: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    errors: list[dict[str, Any]] = []
    by_id = {unit.id: unit for unit in units}

    if "edits" in raw and "items" in raw:
        return [], [{"code": "invalid_schema", "message": "source_review.json must contain either 'edits' or 'items', not both"}]

    if "edits" in raw:
        raw_edits = raw.get("edits")
        if not isinstance(raw_edits, list):
            return [], [{"code": "invalid_schema", "message": "'edits' must be a JSON array"}]
        edits_by_id: dict[int, dict[str, Any]] = {}
        for entry in raw_edits:
            if not isinstance(entry, dict):
                errors.append({"code": "invalid_item", "message": "each edit entry must be a JSON object"})
                continue
            item_id = entry.get("id")
            if type(item_id) is not int or item_id not in by_id:
                errors.append({"id": item_id, "code": "unknown_id", "message": f"unknown or non-integer ASR unit id: {item_id!r}"})
                continue
            if item_id in edits_by_id:
                errors.append({"id": item_id, "code": "duplicate_id", "message": f"duplicate edit for unit id {item_id}"})
                continue
            row = {
                "id": item_id,
                source_lang_code: entry.get(source_lang_code),
                "decision": "edit",
                "basis": entry.get("basis"),
                "reason": entry.get("reason", ""),
            }
            edits_by_id[item_id] = row
        if errors:
            return [], errors
        validated: list[dict[str, Any]] = []
        for unit in units:
            if unit.id in edits_by_id:
                try:
                    validated.append(
                        validate_review(edits_by_id[unit.id], unit, source_lang_code, language=source_lang_code)
                    )
                except ValueError as error:
                    errors.append({"id": unit.id, "code": "review_validation_failed", "message": str(error)})
            else:
                validated.append(
                    validate_review(
                        {
                            "id": unit.id,
                            source_lang_code: unit.text,
                            "decision": "keep",
                            "basis": "candidate",
                            "reason": "",
                        },
                        unit,
                        source_lang_code,
                        language=source_lang_code,
                    )
                )
        return validated, errors

    if "items" in raw:
        raw_items = raw.get("items")
        if not isinstance(raw_items, list):
            return [], [{"code": "invalid_schema", "message": "'items' must be a JSON array"}]
        rows_by_id: dict[int, dict[str, Any]] = {}
        for entry in raw_items:
            if not isinstance(entry, dict):
                errors.append({"code": "invalid_item", "message": "each review item must be a JSON object"})
                continue
            item_id = entry.get("id")
            if type(item_id) is not int or item_id not in by_id:
                errors.append({"id": item_id, "code": "unknown_id", "message": f"unknown or non-integer ASR unit id: {item_id!r}"})
                continue
            if item_id in rows_by_id:
                errors.append({"id": item_id, "code": "duplicate_id", "message": f"duplicate item for unit id {item_id}"})
                continue
            rows_by_id[item_id] = entry
        missing = [unit.id for unit in units if unit.id not in rows_by_id]
        if missing:
            errors.append({"code": "missing_ids", "message": f"missing unit ids: {missing[:20]}"})
        if errors:
            return [], errors
        validated = []
        for unit in units:
            try:
                validated.append(
                    validate_review(rows_by_id[unit.id], unit, source_lang_code, language=source_lang_code)
                )
            except ValueError as error:
                errors.append({"id": unit.id, "code": "review_validation_failed", "message": str(error)})
        return validated, errors

    return [], [{"code": "invalid_schema", "message": "source_review.json must contain an 'edits' or 'items' array"}]


def _build_frozen_transcript(manifest: dict[str, Any], review_payload: dict[str, Any]):
    from .. import windowed_mfa

    source = load_transcript(manifest["source_json_path"])
    if manifest["mfa_enabled"]:
        return windowed_mfa.text_source(review_payload, source)
    cloned = copy.deepcopy(source)
    cloned.raw.pop("word_segments", None)
    for seg in cloned.segments:
        seg.proofread_text = ""
        seg.translation = ""
        seg.split_events = []
        seg.split_status = seg.split_reason = seg.split_reason_detail = ""
        seg.event_plan_key = seg.translation_key = seg.proofread_key = ""
    return cloned


def _write_sentence_parts(
    job_dir: Path,
    manifest: dict[str, Any],
    transcript: Any,
    review_payload: dict[str, Any],
    *,
    glossary_sha256: str,
    source_review_sha256: str,
) -> dict[str, Any]:
    work_dir = job_dir / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    for stale in work_dir.glob("sentences_part_*.json"):
        stale.unlink(missing_ok=True)

    part_size = int(manifest.get("sentence_part_size") or 100)
    include_frame_time = bool(str(manifest.get("video_path") or "").strip()) and int(
        manifest.get("max_inspect_frames") or 0
    ) > 0
    segments = transcript.segments
    chunks = [segments[i : i + part_size] for i in range(0, len(segments), part_size)] or [[]]
    total_parts = len(chunks)
    parts_meta: list[dict[str, Any]] = []
    for part_index, chunk in enumerate(chunks, start=1):
        input_rel = f"work/sentences_part_{part_index:03d}.json"
        output_rel = f"out/subtitles_part_{part_index:03d}.json"
        sentence_rows: list[dict[str, Any]] = []
        for seg in chunk:
            row: dict[str, Any] = {"id": seg.index}
            if include_frame_time and seg.start is not None:
                row["t"] = max(0, int(seg.start))
            row["source"] = seg.text
            sentence_rows.append(row)
        part_path = job_dir / input_rel
        atomic_write_text(
            part_path,
            format_compact_list_json(
                {
                    "part": part_index,
                    "total_parts": total_parts,
                    "source_lang": manifest["source_lang_code"],
                    "target_lang": manifest["target_lang_code"],
                    "split_enabled": bool(manifest["split_enabled"]),
                },
                "sentences",
                sentence_rows,
            ),
        )
        parts_meta.append(
            {
                "part": part_index,
                "input_file": input_rel,
                "output_file": output_rel,
                "sentence_ids": [seg.index for seg in chunk],
                "input_sha256": file_sha256(part_path),
            }
        )

    review_state = {
        "schema_version": 1,
        "job_identity": manifest["job_identity"],
        "skip_knowledge": bool(manifest["skip_knowledge"]),
        "glossary_sha256": glossary_sha256,
        "source_review_sha256": source_review_sha256,
        "review": review_payload,
        "sentence_count": len(segments),
        "parts": parts_meta,
    }
    atomic_write_json(work_dir / "review_state.json", review_state)
    return review_state


def prepare_skipped_knowledge_sentences(job_dir: Path) -> dict[str, Any]:
    """Pre-generate work/sentences_part_*.json when PIPELINE_SKIP_KNOWLEDGE=1."""
    manifest = verify_input_integrity(job_dir)
    units = _units_from_manifest(manifest)
    items = [fallback_review(unit, "knowledge_skipped") for unit in units]
    source_lang = manifest["source_lang_code"]
    text, source_map = compose_adopted_text(items, source_lang)
    review_payload = {
        "schema_version": REVIEW_SCHEMA,
        "policy": REVIEW_POLICY,
        "language": source_lang,
        "generation": "knowledge-skipped",
        "items": items,
        "text": text,
        "text_sha256": text_sha256(text),
        "source_map": source_map,
    }
    transcript = _build_frozen_transcript(manifest, review_payload)
    return _write_sentence_parts(
        job_dir,
        manifest,
        transcript,
        review_payload,
        glossary_sha256="",
        source_review_sha256="",
    )


def run_commit_review(job_dir: Path) -> dict[str, Any]:
    """Deterministic Gate 1: validate glossary + source_review, then run pySBD sentence planning."""
    try:
        manifest = verify_input_integrity(job_dir)
    except (OSError, ValueError) as error:
        return {
            "ok": False,
            "stage": "commit-review",
            "error_count": 1,
            "errors": [{"code": "input_integrity_error", "message": str(error)}],
        }

    if manifest["skip_knowledge"]:
        state = prepare_skipped_knowledge_sentences(job_dir)
        return {
            "ok": True,
            "stage": "commit-review",
            "sentence_count": state["sentence_count"],
            "parts": [p["input_file"] for p in state["parts"]],
            "expected_output_parts": [p["output_file"] for p in state["parts"]],
        }

    errors: list[dict[str, Any]] = []
    glossary_path = job_dir / "out" / "glossary.md"
    review_path = job_dir / "out" / "source_review.json"
    glossary_text = ""
    if not glossary_path.is_file():
        errors.append({"code": "missing_glossary", "message": "out/glossary.md is missing"})
    else:
        glossary_text = glossary_path.read_text(encoding="utf-8", errors="replace").strip()
        if not glossary_text:
            errors.append({"code": "empty_glossary", "message": "out/glossary.md must be non-empty"})
        elif glossary_text.startswith(GLOSSARY_FALLBACK_MARKER):
            errors.append({"code": "fallback_glossary", "message": "out/glossary.md cannot be a metadata-only fallback"})

    units = _units_from_manifest(manifest)
    source_lang = manifest["source_lang_code"]
    validated_items: list[dict[str, Any]] = []
    if not review_path.is_file():
        errors.append({"code": "missing_source_review", "message": "out/source_review.json is missing"})
    else:
        try:
            raw_review = read_json_object(review_path)
        except (OSError, ValueError) as error:
            errors.append({"code": "invalid_json", "message": f"out/source_review.json is invalid JSON: {error}"})
        else:
            validated_items, review_errors = _parse_source_review_submission(raw_review, units, source_lang)
            errors.extend(review_errors)

    if errors:
        return {
            "ok": False,
            "stage": "commit-review",
            "error_count": len(errors),
            "errors": errors[:MAX_REPORTED_ERRORS],
        }

    try:
        text, source_map = compose_adopted_text(validated_items, source_lang)
        review_payload = {
            "schema_version": REVIEW_SCHEMA,
            "policy": REVIEW_POLICY,
            "language": source_lang,
            "items": validated_items,
            "text": text,
            "text_sha256": text_sha256(text),
            "source_map": source_map,
        }
        transcript = _build_frozen_transcript(manifest, review_payload)
        state = _write_sentence_parts(
            job_dir,
            manifest,
            transcript,
            review_payload,
            glossary_sha256=file_sha256(glossary_path),
            source_review_sha256=file_sha256(review_path),
        )
    except (OSError, ValueError) as error:
        return {
            "ok": False,
            "stage": "commit-review",
            "error_count": 1,
            "errors": [{"code": "sentence_planning_failed", "message": str(error)}],
        }

    result_payload: dict[str, Any] = {
        "ok": True,
        "stage": "commit-review",
        "sentence_count": state["sentence_count"],
        "parts": [p["input_file"] for p in state["parts"]],
        "expected_output_parts": [p["output_file"] for p in state["parts"]],
    }
    if source_lang == "en":
        lint_warnings = lint_english_source(transcript, review_payload)
        if lint_warnings:
            result_payload["source_lint_warnings"] = lint_warnings
    return result_payload
