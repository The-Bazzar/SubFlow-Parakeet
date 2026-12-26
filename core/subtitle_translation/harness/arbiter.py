"""Deterministic local verification gates and lossless import back into MFA/export."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import math
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from ..artifacts import atomic_write_json, atomic_write_text, file_sha256, json_sha256, read_json_object, text_sha256
from ..bilingual_translation import log_events, log_translation, source_ranges, split_row_events, translation_row_text, whole_event
from ..chapters import Chapter, translated_chapters
from ..process import capture_command
from ..project_logging import log
from ..source_review import (
    REVIEW_POLICY,
    REVIEW_SCHEMA,
    SourceUnit,
    compose_adopted_text,
    fallback_review,
    publish_review,
    review_input_identity,
    validate_review,
)
from .adapter import HARNESS_SPLIT_VERSION, HARNESS_WHOLE_VERSION, load_harness_session_state
from .bundle import verify_input_integrity


MAX_REPORTED_ERRORS = 30
_PLACEHOLDER_PATTERNS = (
    re.compile(r"^\s*(?:\.{3,}|…+|todo|tbd|n/a|待翻译|待译|略)\s*$", re.IGNORECASE),
    re.compile(r"^\s*\[(?:todo|tbd|placeholder|translate|待翻译)\]\s*$", re.IGNORECASE),
)
_COMMON_NON_PROPER_CAPS = frozenset(
    {
        "Most", "When", "At", "This", "That", "There", "Then", "They", "These", "Those",
        "It", "He", "She", "We", "You", "So", "But", "And", "Or", "If", "Because",
        "Although", "However", "Now", "Well", "Here", "What", "Where", "Why", "How",
        "Who", "Which", "For", "From", "With", "Without", "In", "On", "To", "Of", "By",
        "As", "After", "Before", "While", "Until", "Since", "During", "Still", "Even",
        "Just", "Only", "Also", "Maybe", "Perhaps", "Honestly", "Actually", "Basically",
        "Obviously", "Apparently", "Eventually", "Finally", "Suddenly", "Meanwhile",
    }
)
_MID_COMMA_CAP_RE = re.compile(r",\s+([A-Z][a-z]+)\b")
_DUPLICATE_FUNC_WORD_RE = re.compile(
    r"\b(the|a|an|of|to|in|is|was|are|were|it|that|and|for|with|on|at|or|but|from|by)\s+\1\b",
    re.IGNORECASE,
)
_SPOKEN_SUBREDDIT_RE = re.compile(r"\br(?:\s+slash\s+|/slash\s*)[A-Za-z0-9_-]+", re.IGNORECASE)
_CAMEL_LOWER_PREFIX_RE = re.compile(r"^[a-z][A-Z]")
_WORD_COUNT_RE = re.compile(r"[A-Za-z0-9']+")
_ZH_BRACKET_PAIRS: tuple[tuple[str, str], ...] = (("「", "」"), ("《", "》"), ("（", "）"))
_ZH_TRAILING_BAD_PUNC_RE = re.compile(r"[。，,]+(?=[」』》）\"'”’\s]*$)")
_ZH_MID_QUOTE_COMMA_RE = re.compile(r"[，,]\s*」(?=\s*\S)")
_MAX_ZH_EVENT_CHARS = 26
_MAX_EN_EVENT_CHARS = 90
_MIN_ZH_EM_DASH_SENTENCES = 10
_MIN_ZH_EM_DASH_COUNT = 4
_MAX_ZH_EM_DASH_RATIO = 0.08


def lint_bundle_deliverables(
    parsed_rows: dict[int, dict[str, Any]],
    segments_by_id: dict[int, Any],
    *,
    source_lang_code: str,
    target_lang_code: str,
) -> list[dict[str, Any]]:
    """Return non-blocking display quality warnings on verified subtitle deliverables."""
    warnings: list[dict[str, Any]] = []
    check_en = (source_lang_code or "").strip().lower().startswith("en")
    check_en_target = (target_lang_code or "").strip().lower().startswith("en")
    check_zh = (target_lang_code or "").strip().lower().startswith("zh")
    total_en_quotes = 0
    zh_sentence_count = 0
    zh_em_dash_sentences = 0

    for sid in sorted(parsed_rows):
        row = parsed_rows[sid]
        if check_en:
            if "source_parts" in row:
                en_parts = row.get("display_source_parts") or row["source_parts"]
                en_joined = " ".join(en_parts)
            else:
                seg = segments_by_id.get(sid)
                en_joined = row.get("display_source") or (seg.text if seg is not None else "")
            total_en_quotes += en_joined.count('"')
            snippet = en_joined[:90] + ("..." if len(en_joined) > 90 else "")
            spoken = _SPOKEN_SUBREDDIT_RE.search(en_joined)
            if spoken:
                warnings.append(
                    {
                        "code": "spoken_symbol_in_display",
                        "sentence_id": sid,
                        "message": f"Sentence #{sid} display English still has spoken symbol {spoken.group(0)!r}: {snippet!r}",
                    }
                )
            dup = _DUPLICATE_FUNC_WORD_RE.search(en_joined)
            if dup:
                warnings.append(
                    {
                        "code": "duplicate_word_in_display",
                        "sentence_id": sid,
                        "message": f"Sentence #{sid} display English still has duplicate word {dup.group(0)!r}: {snippet!r}",
                    }
                )
            for match in _MID_COMMA_CAP_RE.finditer(en_joined):
                if match.group(1) in _COMMON_NON_PROPER_CAPS:
                    warnings.append(
                        {
                            "code": "mid_sentence_cap_in_display",
                            "sentence_id": sid,
                            "message": f"Sentence #{sid} display English has stray cap after comma (', {match.group(1)}'): {snippet!r}",
                        }
                    )
                    break
            if "source_parts" in row:
                for idx, part in enumerate(en_parts):
                    en_len = len(str(part).strip())
                    if en_len > _MAX_EN_EVENT_CHARS:
                        warnings.append(
                            {
                                "code": "overlong_en_event",
                                "sentence_id": sid,
                                "event_index": idx,
                                "message": f"Sentence #{sid} part #{idx + 1} English subtitle is long ({en_len} chars > {_MAX_EN_EVENT_CHARS})",
                            }
                        )
                        break

        if check_en_target:
            target_parts_en = [str(p) for p in (row.get("target_parts") or [])]
            for idx, part in enumerate(target_parts_en):
                en_len = len(part.strip())
                if en_len > _MAX_EN_EVENT_CHARS:
                    warnings.append(
                        {
                            "code": "overlong_en_event",
                            "sentence_id": sid,
                            "event_index": idx,
                            "message": f"Sentence #{sid} part #{idx + 1} English subtitle is long ({en_len} chars > {_MAX_EN_EVENT_CHARS})",
                        }
                    )
                    break

        if check_zh:
            whole = str(row.get("whole") or "")
            target_parts = [str(p) for p in (row.get("target_parts") or [])]
            zh_texts = target_parts if target_parts else ([whole] if whole else [])
            if zh_texts:
                zh_sentence_count += 1
                em_dash_total = sum(z.count("——") for z in zh_texts)
                if em_dash_total > 0:
                    zh_em_dash_sentences += 1
                if em_dash_total >= 2:
                    warnings.append(
                        {
                            "code": "paired_em_dash_in_zh",
                            "sentence_id": sid,
                            "message": f"Sentence #{sid} Chinese subtitle uses multiple em-dashes (—— x{em_dash_total}); prefer natural clause breaks over parenthetical dashes",
                        }
                    )
            for left, right in _ZH_BRACKET_PAIRS:
                if whole.count(left) != whole.count(right):
                    warnings.append(
                        {
                            "code": "unbalanced_zh_brackets",
                            "sentence_id": sid,
                            "message": f"Sentence #{sid} Chinese text has unbalanced {left}{right} brackets",
                        }
                    )
                    break
            if any("『" in z or "』" in z for z in zh_texts):
                warnings.append(
                    {
                        "code": "double_corner_brackets_in_zh",
                        "sentence_id": sid,
                        "message": f"Sentence #{sid} Chinese subtitle uses 『』 instead of 「」",
                    }
                )
            for idx, part in enumerate(target_parts):
                stripped_part = part.strip()
                if stripped_part and _ZH_TRAILING_BAD_PUNC_RE.search(stripped_part):
                    warnings.append(
                        {
                            "code": "trailing_zh_punctuation",
                            "sentence_id": sid,
                            "event_index": idx,
                            "message": f"Sentence #{sid} part #{idx + 1} Chinese subtitle ends with trailing period/comma ({stripped_part[-6:]!r})",
                        }
                    )
                    break
            for idx, part in enumerate(target_parts):
                if _ZH_MID_QUOTE_COMMA_RE.search(part):
                    warnings.append(
                        {
                            "code": "english_style_quote_comma_in_zh",
                            "sentence_id": sid,
                            "event_index": idx,
                            "message": f"Sentence #{sid} part #{idx + 1} Chinese subtitle uses English-style comma inside closing quote (，」); omit the comma before 」",
                        }
                    )
                    break
            for idx, part in enumerate(target_parts):
                compact_len = len(re.sub(r"\s+", "", part))
                if compact_len > _MAX_ZH_EVENT_CHARS:
                    warnings.append(
                        {
                            "code": "overlong_target_event",
                            "sentence_id": sid,
                            "event_index": idx,
                            "message": f"Sentence #{sid} part #{idx + 1} Chinese subtitle is long ({compact_len} chars > {_MAX_ZH_EVENT_CHARS})",
                        }
                    )
                    break

    if (
        check_zh
        and zh_sentence_count >= _MIN_ZH_EM_DASH_SENTENCES
        and zh_em_dash_sentences >= _MIN_ZH_EM_DASH_COUNT
        and (zh_em_dash_sentences / zh_sentence_count) >= _MAX_ZH_EM_DASH_RATIO
    ):
        pct = int(round((zh_em_dash_sentences / zh_sentence_count) * 100))
        warnings.append(
            {
                "code": "excessive_em_dash_in_zh",
                "message": (
                    f"Chinese subtitles overuse em-dashes (—— appears in {zh_em_dash_sentences}/"
                    f"{zh_sentence_count} sentences, {pct}%); reserve —— for abrupt interruptions"
                ),
            }
        )

    if check_en and total_en_quotes % 2 == 1:
        warnings.append(
            {
                "code": "unbalanced_quotes_in_display",
                "message": f"Rendered English display track has an odd number of double quotes ({total_en_quotes})",
            }
        )
    return warnings[:MAX_REPORTED_ERRORS]


def lint_english_source(transcript: Any, review_payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Return non-blocking English ASR surface-quality warnings mapped to ASR unit IDs."""
    source_map = review_payload.get("source_map") or []
    warnings: list[dict[str, Any]] = []

    def _unit_ids_for_segment(seg: Any) -> list[int]:
        sr = getattr(seg, "source_range", None)
        if sr is not None and source_map:
            sa, sb = sr
            ids = [int(r["id"]) for r in source_map if r["range"][0] < sb and r["range"][1] > sa]
            if ids:
                return ids
        refs = getattr(seg, "source_refs", None) or []
        parsed: list[int] = []
        for ref in refs:
            tail = str(ref).split(":")[-1]
            if tail.isdigit():
                parsed.append(int(tail))
        return parsed or [int(seg.index)]

    for seg in getattr(transcript, "segments", []):
        txt = (seg.text or "").strip()
        if not txt:
            continue
        unit_ids = _unit_ids_for_segment(seg)
        snippet = txt[:90] + ("..." if len(txt) > 90 else "")

        if txt[0].islower() and not txt.startswith("r/") and not _CAMEL_LOWER_PREFIX_RE.match(txt):
            warnings.append(
                {
                    "code": "lowercase_start",
                    "sentence_id": seg.index,
                    "unit_ids": unit_ids,
                    "message": f"Sentence #{seg.index} starts lowercase (possible false period split in previous unit): {snippet!r}",
                }
            )

        for m in _MID_COMMA_CAP_RE.finditer(txt):
            word = m.group(1)
            if word in _COMMON_NON_PROPER_CAPS:
                warnings.append(
                    {
                        "code": "mid_sentence_cap_after_comma",
                        "sentence_id": seg.index,
                        "unit_ids": unit_ids,
                        "message": f"Sentence #{seg.index} has stray capitalization after comma (', {word}'): {snippet!r}",
                    }
                )
                break

        dup = _DUPLICATE_FUNC_WORD_RE.search(txt)
        if dup:
            warnings.append(
                {
                    "code": "duplicate_adjacent_word",
                    "sentence_id": seg.index,
                    "unit_ids": unit_ids,
                    "message": f"Sentence #{seg.index} has likely ASR duplicate word {dup.group(0)!r}: {snippet!r}",
                }
            )

        sub = _SPOKEN_SUBREDDIT_RE.search(txt)
        if sub:
            warnings.append(
                {
                    "code": "spoken_symbol_form",
                    "sentence_id": seg.index,
                    "unit_ids": unit_ids,
                    "message": f"Sentence #{seg.index} has spoken symbol form {sub.group(0)!r} (consider normalizing in source_review or display_source_parts): {snippet!r}",
                }
            )

        inner = txt[:-1] if txt[-1] in ".!?" else txt
        if len(_WORD_COUNT_RE.findall(inner)) >= 35 and not any(ch in inner for ch in ",;:.?!—–"):
            warnings.append(
                {
                    "code": "long_unpunctuated_run",
                    "sentence_id": seg.index,
                    "unit_ids": unit_ids,
                    "message": f"Sentence #{seg.index} is a long unpunctuated run-on (>=35 words without punctuation): {snippet!r}",
                }
            )

        if len(warnings) >= MAX_REPORTED_ERRORS:
            break

    return warnings


@dataclass(frozen=True)
class ImportedHarnessBundle:
    transcript: Any
    text_checkpoint: Path
    review: dict[str, Any] | None
    translated_metadata: dict[str, Any] | None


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
    import translate_srt as t
    from .. import windowed_mfa

    source = t.load_transcript(manifest["source_json_path"])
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
    segments = transcript.segments
    chunks = [segments[i : i + part_size] for i in range(0, len(segments), part_size)] or [[]]
    total_parts = len(chunks)
    parts_meta: list[dict[str, Any]] = []
    for part_index, chunk in enumerate(chunks, start=1):
        input_rel = f"work/sentences_part_{part_index:03d}.json"
        output_rel = f"out/subtitles_part_{part_index:03d}.json"
        part_payload = {
            "part": part_index,
            "total_parts": total_parts,
            "source_lang": manifest["source_lang_code"],
            "target_lang": manifest["target_lang_code"],
            "split_enabled": bool(manifest["split_enabled"]),
            "sentences": [{"id": seg.index, "source": seg.text} for seg in chunk],
        }
        part_path = job_dir / input_rel
        atomic_write_json(part_path, part_payload)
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
    import translate_srt as t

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
        elif glossary_text.startswith(t.GLOSSARY_FALLBACK_MARKER):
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


_CJK_NO_JOIN_END = frozenset("，。！？；：、…「《（—-")
_CJK_NO_JOIN_START = frozenset("」》）")


def _derive_whole_translation(cleaned_targets: list[str], target_lang_code: str) -> str:
    """Derive a sentence-level translation from split target_parts when whole text is omitted."""
    if len(cleaned_targets) == 1:
        return cleaned_targets[0]
    code = (target_lang_code or "").strip().lower()
    if code.startswith(("zh", "ja", "ko")):
        out = cleaned_targets[0]
        sep = "、" if code.startswith("ja") else "，"
        for nxt in cleaned_targets[1:]:
            if not out or not nxt:
                out += nxt
            elif out[-1] in _CJK_NO_JOIN_END or nxt[0] in _CJK_NO_JOIN_START:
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

    # Optionally load matching frozen source texts for side-by-side reference
    source_by_id: dict[int, str] = {}
    in_name = Path(part_output_rel).name.replace("subtitles_part_", "sentences_part_")
    in_path = job_dir / "work" / in_name
    if in_path.is_file():
        try:
            in_data = read_json_object(in_path)
            for sitem in in_data.get("items") or []:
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
    import translate_srt as t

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
                # Compact unsplit shorthand: {"id": N, "<target_lang>": "..."} -> single cue covering full sentence
                try:
                    whole = translation_row_text(row, ctx)
                except ValueError as error:
                    errors.append({"id": sid, "file": part_info["output_file"], "code": "invalid_translation", "message": str(error)})
                    continue
                if _looks_like_placeholder(whole):
                    errors.append({"id": sid, "file": part_info["output_file"], "code": "placeholder_translation", "message": "translation appears to be a placeholder"})
                    continue
                cleaned_targets = [t._strip_speaker_labels(whole)]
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
                cleaned_targets = [t._strip_speaker_labels(p) for p in raw_target_parts]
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
                    boundaries = t.source_word_boundaries(segment)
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
    import translate_srt as t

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

    ctx = t.TranscriptContext.from_json(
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
    import translate_srt as t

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

    ctx = t.TranscriptContext.from_json(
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

    quality_warnings = lint_bundle_deliverables(
        parsed_rows,
        segments_by_id,
        source_lang_code=manifest["source_lang_code"],
        target_lang_code=manifest["target_lang_code"],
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


def import_verified_bundle(
    job_dir: Path,
    source: Any,
    ctx: Any,
    adapter_identity: dict[str, Any],
    *,
    admission_guard: Callable[[], None] | None = None,
) -> ImportedHarnessBundle:
    """Independently re-verify harness deliverables and import them into project state."""
    import translate_srt as t
    from .. import windowed_mfa

    if admission_guard:
        admission_guard()
    report, verified = _verify_bundle_detailed(job_dir)
    if not report.get("ok") or verified is None:
        summary = "; ".join(err.get("message", str(err)) for err in report.get("errors", [])[:5])
        raise ValueError(f"harness deliverables failed local verification: {summary}")

    manifest = verified["manifest"]
    state = verified["state"]
    parsed_rows = verified["parsed_rows"]
    translated_metadata = verified["metadata"]

    if file_sha256(manifest["source_json_path"]) != manifest["source_json_sha256"]:
        raise ValueError("source JSON changed during harness execution")

    if admission_guard:
        admission_guard()

    glossary_text = ""
    if not manifest["skip_knowledge"]:
        raw_glossary = (job_dir / "out" / "glossary.md").read_text(encoding="utf-8", errors="replace").strip()
        glossary_text = t.ensure_local_metadata_in_glossary(raw_glossary, ctx)
        atomic_write_text(ctx.glossary, glossary_text)
    elif os.path.isfile(ctx.glossary):
        glossary_text = Path(ctx.glossary).read_text(encoding="utf-8", errors="replace").strip()

    review: dict[str, Any] | None = None
    if manifest["mfa_enabled"]:
        if manifest["skip_knowledge"]:
            review = state["review"]
        else:
            units = _units_from_manifest(manifest)
            context = {
                "backend": "harness",
                "harness": adapter_identity,
                "prompt": manifest["prompt_digests"]["glossary"],
            }
            identity = review_input_identity(units, manifest["source_lang_code"], glossary_text, context)
            if admission_guard:
                admission_guard()
            pointer_path = Path(ctx.dir) / f"{ctx.base}.source_review.json"
            review = publish_review(
                pointer_path,
                identity,
                Path(ctx.glossary),
                glossary_text,
                units,
                state["review"]["items"],
                manifest["source_lang_code"],
                provenance={
                    "provider": f"harness:{adapter_identity.get('provider', 'unknown')}",
                    "model": str(adapter_identity.get("model", "default")),
                    "prompt_sha256": str(manifest["prompt_digests"]["glossary"]),
                    "input_file_sha256": str(manifest["source_json_sha256"]),
                },
            )
        transcript, text_checkpoint = windowed_mfa.load_text_checkpoint(source, review, ctx, force=True)
    else:
        transcript = _build_frozen_transcript(manifest, state["review"])
        text_checkpoint = Path(ctx.beautified_json)

    split_enabled = bool(manifest["split_enabled"])
    prompt_digests = manifest["prompt_digests"]
    batch_artifact = transcript.raw.get("_batch_artifact")
    source_input = transcript.raw.get("_source_first_input")

    for segment in transcript.segments:
        row = parsed_rows[segment.index]
        whole = row["whole"]
        whole_key = json_sha256(
            {
                "version": HARNESS_WHOLE_VERSION,
                "source": segment.text,
                "id": segment.index,
                "prompt": prompt_digests["translate"],
                "harness": adapter_identity,
                "languages": [ctx.source_lang_code, ctx.target_lang_code],
                "project": ctx.dir,
                "input": source_input,
                "generation": batch_artifact,
            }
        )
        segment.proofread_text = ""
        segment.translation = whole
        segment.translation_key = whole_key
        segment.proofread_key = ""
        segment.split_reason = ""
        segment.split_reason_detail = ""
        log_translation(segment, ctx, whole, level="DEBUG")

        if split_enabled:
            plan_key = json_sha256(
                {
                    "version": HARNESS_SPLIT_VERSION,
                    "source": segment.text,
                    "id": segment.index,
                    "translation": whole,
                    "prompt": prompt_digests["split"],
                    "harness": adapter_identity,
                    "languages": [ctx.source_lang_code, ctx.target_lang_code],
                    "project": ctx.dir,
                    "input": source_input,
                    "generation": batch_artifact,
                }
            )
            split_payload: dict[str, Any] = {
                "source_parts": row["source_parts"],
                "target_parts": row["target_parts"],
            }
            if row.get("display_source_parts"):
                split_payload["display_source_parts"] = row["display_source_parts"]
            events = split_row_events(
                split_payload,
                segment,
                ctx,
                plan_key,
            )
            segment.split_events = events
            segment.split_status = t.SplitStatus.OK if len(events) > 1 else t.SplitStatus.UNSPLIT
            segment.event_plan_key = plan_key
            log_events(
                segment,
                ctx,
                whole,
                events,
                "split" if len(events) > 1 else "unsplit",
                "Harness split",
                level="DEBUG",
            )
        else:
            event = whole_event(segment, whole, whole_key, display_en=row.get("display_source", ""))
            segment.split_events = [event]
            segment.split_status = t.SplitStatus.UNSPLIT
            segment.event_plan_key = ""
            log_events(segment, ctx, whole, [event], "unsplit", "Harness split", level="DEBUG")

    if admission_guard:
        admission_guard()
    if manifest["mfa_enabled"]:
        t.save_transcript(transcript, str(text_checkpoint))
    log(
        "INFO",
        f"Imported verified harness bundle: sentences={len(transcript.segments)} "
        f"events={sum(len(s.split_events) for s in transcript.segments)}",
        stage="harness",
    )
    return ImportedHarnessBundle(
        transcript=transcript,
        text_checkpoint=Path(text_checkpoint),
        review=review,
        translated_metadata=translated_metadata,
    )


def write_translated_metadata(ctx: Any, translated_metadata: dict[str, Any] | None, chapters: list[Chapter]) -> str | None:
    """Write target-language .description matching translate_description with exact original chapter timestamps."""
    import translate_srt as t

    if translated_metadata is None:
        return None
    metadata_header = t.read_metadata_header(ctx)
    translated_title = str(translated_metadata.get("title", "")).strip()
    translated_desc = str(translated_metadata.get("description", "")).strip()
    translated_tags = [str(tag).strip() for tag in translated_metadata.get("tags", []) if str(tag).strip()]
    chapter_output = translated_chapters(chapters, translated_metadata.get("chapters")) if chapters else []

    parts: list[str] = []
    if translated_title:
        parts.append(f"{translated_title}\n\n")
    parts.append(metadata_header)
    if translated_desc:
        parts.append(translated_desc + "\n")
    if chapter_output:
        if translated_desc:
            parts.append("\n")
        parts.append("章节：\n")
        parts.extend(f"{chapter.timecode} {chapter.title}\n" for chapter in chapter_output)
    if translated_tags:
        if translated_desc or chapter_output:
            parts.append("\n")
        parts.append(f"标签：{', '.join(translated_tags)}\n")
    atomic_write_text(ctx.target_desc, "".join(parts))
    log("INFO", f"Description: {ctx.target_desc}")
    return ctx.target_desc


DEFAULT_MAX_INSPECT_FRAMES = 24
INSPECT_FRAME_TIMEOUT_SECONDS = 10.0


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
    try:
        res = capture_command(cmd, cwd=frames_dir, timeout=INSPECT_FRAME_TIMEOUT_SECONDS)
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="subtitle-translation _harness-tool")
    subparsers = parser.add_subparsers(dest="action", required=True)
    commit_sub = subparsers.add_parser("commit-review")
    commit_sub.add_argument("--job-dir", required=True)
    verify_sub = subparsers.add_parser("verify-bundle")
    verify_sub.add_argument("--job-dir", required=True)
    verify_sub.add_argument("--parts", default=None, help="Optional 1-based part selector (e.g. '1-5' or '1,2,3') for batch validation")
    inspect_sub = subparsers.add_parser("inspect-frame")
    inspect_sub.add_argument("--job-dir", required=True)
    inspect_sub.add_argument("--at", type=float, required=True)
    inspect_sub.add_argument("--crop", default=None)
    args = parser.parse_args(argv)
    job_dir = Path(args.job_dir).expanduser().resolve()
    if args.action == "commit-review":
        result = run_commit_review(job_dir)
    elif args.action == "verify-bundle":
        result = run_verify_bundle(job_dir, parts=args.parts)
    else:
        result = run_inspect_frame(job_dir, at=args.at, crop=args.crop)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1
