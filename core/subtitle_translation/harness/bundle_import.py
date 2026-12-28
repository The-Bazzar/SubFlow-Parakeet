"""Lossless import of verified harness deliverables back into project state and metadata."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..artifacts import atomic_write_text, file_sha256, json_sha256
from ..bilingual_translation import log_events, log_translation, split_row_events, whole_event
from ..chapters import Chapter, translated_chapters
from ..project_logging import log
from ..project_metadata import ensure_local_metadata_in_glossary, read_metadata_header
from ..source_review import publish_review, review_input_identity
from ..subtitle_export import save_transcript
from ..transcript_models import SplitStatus
from .adapter import HARNESS_SPLIT_VERSION, HARNESS_WHOLE_VERSION
from .bundle_verify import _verify_bundle_detailed
from .review_gate import _build_frozen_transcript, _units_from_manifest


@dataclass(frozen=True)
class ImportedHarnessBundle:
    transcript: Any
    text_checkpoint: Path
    review: dict[str, Any] | None
    translated_metadata: dict[str, Any] | None


def import_verified_bundle(
    job_dir: Path,
    source: Any,
    ctx: Any,
    adapter_identity: dict[str, Any],
    *,
    admission_guard: Callable[[], None] | None = None,
) -> ImportedHarnessBundle:
    """Independently re-verify harness deliverables and import them into project state."""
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
        glossary_text = ensure_local_metadata_in_glossary(raw_glossary, ctx)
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
            segment.split_status = SplitStatus.OK if len(events) > 1 else SplitStatus.UNSPLIT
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
            segment.split_status = SplitStatus.UNSPLIT
            segment.event_plan_key = ""
            log_events(segment, ctx, whole, [event], "unsplit", "Harness split", level="DEBUG")

    if admission_guard:
        admission_guard()
    if manifest["mfa_enabled"]:
        save_transcript(transcript, str(text_checkpoint))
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
    if translated_metadata is None:
        return None
    metadata_header = read_metadata_header(ctx)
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
