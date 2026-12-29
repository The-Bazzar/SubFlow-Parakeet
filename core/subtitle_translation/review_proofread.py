"""Source review publication, MFA review preparation, and target-only proofreading stages."""

from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path

from subtitle_translation import source_review
from subtitle_translation.artifacts import file_sha256, json_sha256, text_sha256
from subtitle_translation.facade_compat import resolve_compat
from subtitle_translation.glossary_builder import (
    _ORIG_BUILD_GLOSSARY,
    GlossaryBuildOptions,
    build_glossary,
)
from subtitle_translation.language_utils import normalized_response_key, render_prompt_template
from subtitle_translation.llm_session import (
    _ORIG_CHAT_SESSION,
    _ORIG_CONFIG_ROOT,
    _ORIG_GLOSSARY_LLM_FROM_ENV,
    _ORIG_LOG,
    _ORIG_TRANSLATE_LLM_FROM_ENV,
    ChatSession,
    _config_root,
    _read_text_file,
    _strip_speaker_labels,
    glossary_llm_from_env,
    is_context_length_error,
    make_language_item,
    make_source_item,
    translate_llm_from_env,
)
from subtitle_translation.project_logging import log, logged_stage
from subtitle_translation.project_metadata import read_video_metadata_fields
from subtitle_translation.prompt_defaults import (
    _EVENT_PROOFREAD_PROTOCOL,
    _JSON_BATCH_FORMAT,
    _JSON_FORMAT,
    _RETRIEVED_CONTEXT_RULES,
)
from subtitle_translation.rag_store import (
    _ORIG_REFRESH_EMBEDDING_RETRIEVER,
    EmbeddingConfig,
    EmbeddingRetriever,
    load_web_evidence_sidecar,
    refresh_embedding_retriever,
)
from subtitle_translation.source_alignment import (
    SOURCE_FIRST_VERSION,
    source_first_batch,
    source_first_context,
    source_first_hash,
    source_first_model_identity,
)
from subtitle_translation.subtitle_export import _ORIG_LOAD_TRANSCRIPT, load_transcript
from subtitle_translation.transcript_models import (
    LanguageFields,
    SplitEvent,
    TranscriptContext,
    TranscriptSegment,
)


@logged_stage("source_review")
def build_source_review(transcript, ctx, llm, *, force: bool = False, admission_guard=None) -> dict:
    """Publish a text-only adopted draft without changing ASR text or its word axis."""
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    load_transcript_fn = resolve_compat("load_transcript", load_transcript, _ORIG_LOAD_TRANSCRIPT)

    glossary_path = os.path.abspath(ctx.glossary)
    glossary = _read_text_file(glossary_path)
    asr_provider = str(transcript.raw.get("_asr_provider") or "whisperx")
    units = [
        source_review.SourceUnit(
            segment.index,
            segment.source_text(),
            segment.start,
            segment.end,
            f"{asr_provider}:{segment.index}",
        )
        for segment in transcript.segments
    ]
    input_hash = file_sha256(ctx.input_json)
    disk_source = load_transcript_fn(ctx.input_json)
    if [(segment.index, segment.source_text()) for segment in disk_source.segments] != [
        (unit.id, unit.text) for unit in units
    ]:
        raise ValueError("source input changed before review")
    if file_sha256(ctx.input_json) != input_hash:
        raise ValueError("source input changed while taking review snapshot")
    metadata = read_video_metadata_fields(ctx)
    evidence = load_web_evidence_sidecar(ctx.web_evidence_json).prompt_text(max_chars=4000)
    prompt = (
        _JSON_FORMAT
        + "\n\n"
        + source_review.REVIEW_PROTOCOL
        + f"\nSource language key: {ctx.source_lang_code}\n\nFULL GLOSSARY:\n"
        + glossary
        + "\n\nPROJECT CONTEXT (not acoustic verification):\n"
        + json.dumps({"metadata": metadata, "web_evidence": evidence}, ensure_ascii=False)
    )
    context = {
        "project": ctx.dir,
        "input": input_hash,
        "generation": transcript.raw.get("_batch_artifact", {}),
        "model": source_first_model_identity(llm),
        "prompt": prompt,
    }
    identity = source_review.review_input_identity(units, ctx.source_lang_code, glossary, context)

    pointer = Path(ctx.dir) / f"{ctx.base}.source_review.json"
    if not force:
        cached = source_review.load_review(pointer, identity, glossary, units)
        if cached is not None:
            log_fn("INFO", f"Source review cache: {pointer}")
            return cached
    bounded_llm = copy.copy(llm)
    bounded_llm.request_timeout = 120.0
    bounded_llm.api_max_retries = 0
    accepted = {}
    errors = {}
    by_id = {unit.id: unit for unit in units}
    source_review.validate_units(units)
    batch_size = max(1, min(8, llm.batch_size))
    for start in range(0, len(units), batch_size):
        batch = units[start : start + batch_size]
        request = [make_source_item(unit.id, ctx, unit.text) for unit in batch]
        for item in request:
            segment = next(segment for segment in transcript.segments if segment.index == item.id)
            item.fields.update(source_first_context(transcript, segment))
        valid, failed = source_first_batch(
            bounded_llm,
            prompt,
            request,
            lambda item_id, row: source_review.validate_review(row, by_id[item_id], ctx.source_lang_code),
            admission_guard,
        )
        accepted.update(valid)
        errors.update(failed)
    items = [
        accepted.get(unit.id) or source_review.fallback_review(unit, "source_review_request_failed")
        for unit in units
    ]
    if file_sha256(ctx.input_json) != context["input"]:
        raise ValueError("source input changed during review; generation not published")
    if admission_guard:
        admission_guard()
    result = source_review.publish_review(
        pointer,
        identity,
        Path(glossary_path),
        glossary,
        units,
        items,
        ctx.source_lang_code,
        provenance={
            "provider": llm.provider,
            "model": llm.model_name(),
            "prompt_sha256": json_sha256(prompt),
            "input_file_sha256": input_hash,
        },
    )
    log_fn("INFO", f"Source review: {pointer} (fallback={len(errors)})")
    return result


_ORIG_BUILD_SOURCE_REVIEW = build_source_review


@logged_stage("source_prepare")
def prepare_mfa_review(source, ctx, env, video_path: str, args, admission_guard=None):
    from subtitle_translation.mfa import MfaRuntime

    config_root_fn = resolve_compat("_config_root", _config_root, _ORIG_CONFIG_ROOT)
    glossary_llm_fn = resolve_compat("glossary_llm_from_env", glossary_llm_from_env, _ORIG_GLOSSARY_LLM_FROM_ENV)
    translate_llm_fn = resolve_compat("translate_llm_from_env", translate_llm_from_env, _ORIG_TRANSLATE_LLM_FROM_ENV)
    refresh_emb_fn = resolve_compat(
        "refresh_embedding_retriever",
        refresh_embedding_retriever,
        _ORIG_REFRESH_EMBEDDING_RETRIEVER,
    )
    build_glossary_fn = resolve_compat("build_glossary", build_glossary, _ORIG_BUILD_GLOSSARY)
    build_review_fn = resolve_compat("build_source_review", build_source_review, _ORIG_BUILD_SOURCE_REVIEW)

    if ctx.source_lang_code != "en":
        raise ValueError("the managed MFA profile currently supports English source text only")
    runtime = MfaRuntime.for_project(Path(config_root_fn()), env)
    media = Path(video_path) if video_path else Path(ctx.dir) / f"{ctx.base}.wav"
    if not media.is_file():
        raise ValueError("MFA_ENABLED=1 requires --video or a same-name WAV alongside the input JSON")
    if not env.get("TRANSLATE_PROVIDER", "").strip():
        raise ValueError("TRANSLATE_PROVIDER is required for MFA translation")
    original = copy.deepcopy(source)
    for segment in original.segments:
        segment.proofread_text = ""
    if args.skip_knowledge:
        asr_provider = str(original.raw.get("_asr_provider") or "whisperx")
        units = [
            source_review.SourceUnit(
                segment.index,
                segment.text,
                segment.start,
                segment.end,
                f"{asr_provider}:{segment.index}",
            )
            for segment in original.segments
        ]
        source_review.validate_units(units)
        items = [source_review.fallback_review(unit, "knowledge_skipped") for unit in units]
        text, ranges = source_review.compose_adopted_text(items, ctx.source_lang_code)
        review = {
            "language": ctx.source_lang_code,
            "text": text,
            "text_sha256": text_sha256(text),
            "items": items,
            "source_map": ranges,
            "generation": "knowledge_skipped",
            "skipped": True,
        }
    else:
        if admission_guard:
            admission_guard()
        llm = glossary_llm_fn(env, translate_llm_fn(env, args.batch_size), batch_size=args.batch_size)
        embedding_config = EmbeddingConfig.from_env(env, ctx)
        retriever = (
            refresh_emb_fn(original, embedding_config, env, ctx, fatal=True)
            if embedding_config.enabled
            else None
        )
        if admission_guard:
            admission_guard()
        build_glossary_fn(original, ctx, llm, GlossaryBuildOptions.from_env(env, retriever=retriever))
        if admission_guard:
            admission_guard()
        review_ctx = copy.copy(ctx)
        review_ctx.glossary = os.path.abspath(args.glossary or ctx.glossary)
        review = build_review_fn(original, review_ctx, llm, force=args.force, admission_guard=admission_guard)
    if admission_guard:
        admission_guard()
    return review, media, runtime


def source_events_are_valid(segment: TranscriptSegment) -> bool:
    offset = 0
    ids = set()
    previous_end = segment.start
    for event in segment.split_events:
        if not event.id or event.id in ids or event.source_range is None:
            return False
        ids.add(event.id)
        if not isinstance(event.source_range, (list, tuple)) or len(event.source_range) != 2:
            return False
        start, end = event.source_range
        if type(start) is not int or type(end) is not int or start != offset or not start < end <= len(segment.text):
            return False
        if event.en != segment.text[start:end].strip():
            return False
        if segment.segment_timing.get("quality") == "pending":
            if event.start is not None or event.end is not None:
                return False
            offset = end
            continue
        if event.start is None or event.end is None:
            return False
        if (
            not math.isfinite(event.start)
            or not math.isfinite(event.end)
            or event.start < previous_end - 0.001
            or event.end <= event.start
            or event.end > segment.end + 0.001
        ):
            return False
        previous_end, offset = event.end, end
    return bool(segment.split_events) and offset == len(segment.text)


def validate_target_events(row: dict, segment: TranscriptSegment, ctx: TranscriptContext) -> tuple[str, list[str]]:
    fields = LanguageFields.from_ctx(ctx)

    def canonical_keys(item):
        return {ctx.target_lang_code if normalized_response_key(key) in fields.target_candidates() else key for key in item}

    if len(row) != 3 or canonical_keys(row) != {"id", ctx.target_lang_code, "split_events"}:
        raise ValueError("proofreading must return only sentence ID, whole target and target events")

    def target_text(item):
        value = fields.get_target(item)
        if not isinstance(value, str) or not value.strip():
            raise ValueError("proofreading must provide a nonempty target string")
        value = _strip_speaker_labels(value)
        if not value:
            raise ValueError("proofreading must provide a nonempty target string")
        return value

    whole = target_text(row)
    events = row["split_events"]
    expected = [event.id for event in segment.split_events]
    if not isinstance(events, list) or len(events) != len(expected):
        raise ValueError("proofreading event count mismatch")
    by_id = {}
    for event in events:
        if not isinstance(event, dict) or len(event) != 2 or canonical_keys(event) != {"id", ctx.target_lang_code}:
            raise ValueError("proofreading cannot edit source text or time")
        event_id = event["id"]
        if not isinstance(event_id, str) or event_id not in expected or event_id in by_id:
            raise ValueError("unknown or duplicate event ID")
        by_id[event_id] = target_text(event)
    return whole, [by_id[item_id] for item_id in expected]


def _proofread_source_events(segment, ctx):
    if segment.segment_timing.get("text_planned"):
        return [
            {"id": e.id, ctx.source_lang_code: e.en, "source_range": list(e.source_range)}
            for e in segment.split_events
        ]
    return [
        {"id": e.id, ctx.source_lang_code: e.en, "start": round(e.start, 3), "end": round(e.end, 3)}
        for e in segment.split_events
    ]


def proofread_retrieval_query(event: SplitEvent) -> str:
    return "\n".join(
        [
            "ASR correction glossary proofread source-language proper names terminology",
            f"Source: {event.en}",
            f"Target: {event.zh}",
        ]
    )


def proofread_batches(segments, event_budget):
    batch, count = [], 0
    for segment in segments:
        size = len(segment.split_events)
        if batch and count + size > event_budget:
            yield batch
            batch, count = [], 0
        batch.append(segment)
        count += size
    if batch:
        yield batch


@logged_stage("proofread")
def proofread_target_events(
    transcript,
    ctx,
    llm,
    system_prompt,
    retriever=None,
    *,
    retrieval_top_k=1,
    admission_guard=None,
):
    chat_session_cls = resolve_compat("ChatSession", ChatSession, _ORIG_CHAT_SESSION)
    log_fn = resolve_compat("log", log, _ORIG_LOG)

    prompt = system_prompt + ("\n\n" + _RETRIEVED_CONTEXT_RULES if retriever is not None else "")
    prompt += (
        "\n\n"
        + _JSON_FORMAT
        + "\n\n"
        + _JSON_BATCH_FORMAT
        + "\n\n"
        + render_prompt_template(_EVENT_PROOFREAD_PROTOCOL, ctx)
    )
    plans, changed = {}, False
    budget = max(1, llm.batch_size)

    def current_target(segment):
        return {
            "id": segment.index,
            ctx.target_lang_code: segment.translation,
            "split_events": [{"id": e.id, ctx.target_lang_code: e.zh} for e in segment.split_events],
        }

    def base_identity(segment, fields):
        return source_first_hash(
            {
                "version": SOURCE_FIRST_VERSION,
                "plan": segment.event_plan_key,
                "source": segment.text,
                "input": fields,
                "prompt": prompt,
                "model": source_first_model_identity(llm),
                "languages": [ctx.source_lang_code, ctx.target_lang_code],
            }
        )

    for segment in transcript.segments:
        if not source_events_are_valid(segment):
            raise ValueError(f"invalid source event plan #{segment.index}")
        validate_target_events(current_target(segment), segment, ctx)

    def prepare_batch(batch):
        if admission_guard:
            admission_guard()
        events = [event for segment in batch for event in segment.split_events]
        if retriever is not None:
            queries = [proofread_retrieval_query(e) for e in events]
            limit = max(1, retrieval_top_k)
            if isinstance(retriever, EmbeddingRetriever):
                self_ids = [
                    {f"translation_memory:{segment.index}:{ev_idx}"}
                    for segment in batch
                    for ev_idx in range(1, len(segment.split_events) + 1)
                ]
                contexts = retriever.retrieve_texts_excluding(queries, top_k=limit, exclude_ids=self_ids)
            else:
                contexts = retriever.retrieve_texts(queries, top_k=limit)
        else:
            contexts = [[] for _ in events]
        if len(contexts) != len(events):
            raise ValueError("proofreading retrieval lost events")
        pending, offset = [], 0
        for segment in batch:
            fields = {"split_events": _proofread_source_events(segment, ctx)}
            for item, context in zip(fields["split_events"], contexts[offset : offset + len(segment.split_events)], strict=False):
                if context:
                    item["retrieved_context"] = context
            offset += len(segment.split_events)
            base_key = base_identity(segment, fields)
            if segment.proofread_key == source_first_hash([base_key, current_target(segment)]):
                continue
            plans[segment.index] = fields
            pending.append(segment)
        return pending

    session = None

    def apply_batch(batch, without_rag=False):
        nonlocal changed
        requests, keys = [], {}
        for segment in batch:
            fields = copy.deepcopy(plans[segment.index])
            if without_rag:
                for item in fields["split_events"]:
                    item.pop("retrieved_context", None)
            keys[segment.index] = base_identity(segment, fields)
            fields[ctx.target_lang_code] = segment.translation
            for event, item in zip(segment.split_events, fields["split_events"], strict=False):
                item[ctx.target_lang_code] = event.zh
            requests.append(make_language_item(segment.index, ctx, source=segment.text, extra=fields))
        by_id = {segment.index: segment for segment in batch}
        accepted, errors = source_first_batch(
            llm,
            prompt,
            requests,
            lambda item_id, row: validate_target_events(row, by_id[item_id], ctx),
            admission_guard,
            session=session,
            attempts=3,
            retry_delay=3.0,
        )
        for item_id, (whole, parts) in accepted.items():
            segment = by_id[item_id]
            segment.translation = whole
            for event, part in zip(segment.split_events, parts, strict=False):
                event.zh = part
            segment.proofread_key = source_first_hash([keys[item_id], current_target(segment)])
            changed = True
        if not errors:
            return
        failed = [by_id[item_id] for item_id in errors]
        if all(is_context_length_error(error) for error in errors.values()):
            if len(failed) > 1:
                mid = len(failed) // 2
                log_fn("WARNING", "Proofread context limit: splitting the sentence batch")
                apply_batch(failed[:mid], without_rag)
                apply_batch(failed[mid:], without_rag)
                return
            if not without_rag and any(
                item.get("retrieved_context") for item in plans[failed[0].index]["split_events"]
            ):
                log_fn("WARNING", f"Proofread context limit: retrying sentence #{failed[0].index} without RAG")
                apply_batch(failed, True)
                return
        ids = ", ".join(f"#{i}" for i in errors)
        log_fn("WARNING", f"Warning: target proofreading kept existing translation for {ids}")

    for batch in proofread_batches(transcript.segments, budget):
        pending = prepare_batch(batch)
        log_fn("INFO", f"Target proofread: {len(pending)} pending sentence(s) in current batch")
        if not pending:
            continue
        if session is None:
            session = chat_session_cls(llm, prompt, temperature=0.2)
        apply_batch(pending)
    return changed
