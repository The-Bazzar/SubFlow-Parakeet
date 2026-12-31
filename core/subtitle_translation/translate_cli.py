"""
translate_srt.py - JSON-first subtitle pipeline CLI & compatibility facade.

Flow:
  WhisperX/Parakeet JSON -> glossary -> joint bilingual translation -> timing -> ASS

Business logic lives in dedicated submodules under ``subtitle_translation/``:
  - ``llm_session``      (LLMConfig, env/provider/prompt loading, ChatSession, JSON extraction)
  - ``rag_store``        (optional Chroma vector store, single-input embeddings, chunking)
  - ``scene_detection``  (read-only ffprobe/CUDA/CPU scene detection sidecars)
  - ``project_metadata`` (video metadata reading, description filtering, glossary file I/O)
  - ``tavily_search``    (domain preferences, Tavily search, bilingual query planning)
  - ``glossary_builder`` (tool-calling glossary workflow, finalizer, fallback)
  - ``source_alignment`` (tokenization, word-boundary projection, source-first batching)
  - ``review_proofread`` (source review publication, MFA prep, target-only proofreading)
  - ``subtitle_export``  (transcript JSON I/O, SRT/ASS export, Aegisub metadata, description translation)

All public and legacy symbols are re-exported here for backwards compatibility.
"""

from __future__ import annotations

import argparse
import math
import os
import subprocess  # noqa: F401 - kept for legacy test monkeypatch compatibility
import sys
import time  # noqa: F401 - kept for legacy test monkeypatch compatibility
from pathlib import Path
from collections.abc import Sequence

import langcodes  # noqa: F401
import language_data  # noqa: F401
from openai import OpenAI  # noqa: F401
from tavily import TavilyClient  # noqa: F401

from subtitle_translation import source_review  # noqa: F401
from subtitle_translation.artifacts import (
    atomic_write_json, atomic_write_text, file_sha256, json_sha256, read_json_object,  # noqa: F401
)
from subtitle_translation.ass_baseline import AssConflictError
from subtitle_translation.chapters import (
    original_chapter_media, read_original_chapters, translated_chapters,  # noqa: F401
)
from subtitle_translation.glossary_builder import (
    GlossaryBuildOptions, GlossaryRequestArgs, GlossaryToolRuntime,  # noqa: F401
    assistant_message_to_json_value, build_glossary, build_glossary_finalizer_request_fields,  # noqa: F401
    build_glossary_request_fields, build_glossary_with_tools, build_tavily_search_evidence,  # noqa: F401
    finalize_glossary_from_evidence, get_message_value, glossary_base_prompt,  # noqa: F401
    glossary_finalizer_system_prompt, glossary_system_prompt, glossary_tavily_tool_schema,  # noqa: F401
    is_glossary_tool_call_format_issue, local_glossary_markdown_from_evidence,  # noqa: F401
    parse_tool_arguments, tool_call_to_message_value, write_glossary_generation_fallback,  # noqa: F401
)
from subtitle_translation.language_utils import (
    get_language_keyed_value, iso_639_suffix, language_prompt_name, normalized_response_key,  # noqa: F401
    render_language_template, render_prompt_template, safe_lang_suffix,  # noqa: F401
)
from subtitle_translation.llm_session import (
    ChatSession, CompletionRetryTemplate, GlossaryOutput, LLMBatchRequest, LLMConfig,  # noqa: F401
    LLMObjectRequest, TavilyQueryOutput, TavilySearchPlan, _config_root, _env_api_key,  # noqa: F401
    _extract_json_value, _load_provider_snapshot, _provider_key_name, _read_text_file,  # noqa: F401
    _strip_json_fence, _strip_speaker_labels, env_flag, env_int, get_api_key,  # noqa: F401
    glossary_llm_from_env, is_context_length_error, llm_json_once, load_env, load_prompt,  # noqa: F401
    load_providers, make_language_item, make_source_item, needs_translate_llm,  # noqa: F401
    proofread_llm_from_env, proofread_retrieval_top_k_from_env, required_glossary_provider,  # noqa: F401
    resolve_provider_model, subprocess_text, translate_llm_from_env,  # noqa: F401
)
from subtitle_translation.process import run_command as run_managed_command  # noqa: F401
from subtitle_translation.project_logging import log, logged_stage, project_run, validate_log_level  # noqa: F401
from subtitle_translation.project_metadata import (
    DESCRIPTION_NOISE_PATTERNS, GLOSSARY_FALLBACK_MARKER, build_local_glossary_metadata_section,  # noqa: F401
    ensure_local_metadata_in_glossary, filter_video_description_for_glossary, load_description,  # noqa: F401
    load_glossary, load_glossary_prompt_context, read_metadata, read_metadata_header,  # noqa: F401
    read_video_metadata_fields, write_glossary_file,  # noqa: F401
)
from subtitle_translation.prompt_defaults import (
    DESCRIPTION_TRANSLATE_PROMPT, _BUILTIN_PROVIDERS, _EVENT_PROOFREAD_PROTOCOL,  # noqa: F401
    _GLOSSARY_FINALIZER_FORMAT, _GLOSSARY_FORMAT, _GLOSSARY_PROMPT_FALLBACK,  # noqa: F401
    _JSON_BATCH_FORMAT, _JSON_FORMAT, _JSON_OBJECT_FORMAT, _PROOFREAD_PROMPT_FALLBACK,  # noqa: F401
    _RETRIEVED_CONTEXT_RULES, _TAVILY_QUERY_FORMAT, _TAVILY_QUERY_PROMPT,  # noqa: F401
    _TAVILY_QUERY_TRANSLATE_FORMAT, _TAVILY_QUERY_TRANSLATE_PROMPT, _TRANSLATE_PROMPT_FALLBACK,  # noqa: F401
)
from subtitle_translation.rag_store import (
    CHROMA_WRITE_BATCH_SIZE, TRANSCRIPT_CHUNK_MAX_SECONDS, TRANSCRIPT_CHUNK_MAX_SEGMENTS,  # noqa: F401
    TRANSCRIPT_CHUNK_OVERLAP_MAX_RATIO, TRANSCRIPT_CHUNK_OVERLAP_MAX_SEGMENTS,  # noqa: F401
    TRANSCRIPT_CHUNK_OVERLAP_SECONDS, Document, EmbeddingChunk, EmbeddingConfig,  # noqa: F401
    EmbeddingRetriever, Embeddings, SingleInputEmbeddings, build_embedding_chunks,  # noqa: F401
    build_embedding_index, build_glossary_chunks, build_translation_memory_chunks,  # noqa: F401
    build_web_evidence_chunks, clear_embedding_chunks, clip_text_for_embedding,  # noqa: F401
    documents_to_retrieved_context, embedding_enabled_for_stage, embedding_function,  # noqa: F401
    embedding_timestamp, existing_embedding_chunk_ids, is_embedding_chunk_id,  # noqa: F401
    load_web_evidence_sidecar, open_chroma_store, refresh_embedding_retriever,  # noqa: F401
    split_markdown_sections, transcript_chunk_context_line, transcript_chunk_duration,  # noqa: F401
    transcript_chunk_id, transcript_chunk_len, transcript_chunk_line,  # noqa: F401
    transcript_overlap_segments, write_web_evidence_sidecar,  # noqa: F401
)
from subtitle_translation.review_proofread import (
    _proofread_source_events, build_source_review, prepare_mfa_review, proofread_batches,  # noqa: F401
    proofread_retrieval_query, proofread_target_events, source_events_are_valid,  # noqa: F401
    validate_target_events,  # noqa: F401
)
from subtitle_translation.scene_detection import (
    _CUDA_SCENE_CAP_CACHE, _FFMPEG_DURATION_LINE_RE, _SCENE_PTS_RE, _run_scene_detection_pass,  # noqa: F401
    build_scene_detection_command, detect_project_scenes, ffmpeg_supports_cuda_scene_scale,  # noqa: F401
    get_frame_rate, get_media_duration, get_scene_changes, scene_timecode, scenechange_text,  # noqa: F401
    write_scene_change_sidecars,  # noqa: F401
)
from subtitle_translation.source_alignment import (
    SOURCE_FIRST_VERSION, is_dash_char, is_token_char, normalize_token_text,  # noqa: F401
    source_events_from_boundaries, source_first_batch, source_first_context, source_first_hash,  # noqa: F401
    source_first_model_identity, source_first_rows, source_word_boundaries, text_tokens,  # noqa: F401
)
from subtitle_translation.subtitle_export import (
    ASS_BILINGUAL_STYLE, ASS_OUTPUT_TRACKS, AssTrack, _apply_aegisub_project_garbage,  # noqa: F401
    _validate_events, all_events, ass_escape, ass_time, bilingual_ass_text, check_ass_targets_preflight,  # noqa: F401
    export_subtitles, has_subtitle_text, load_or_create_beautified, load_template, load_transcript,  # noqa: F401
    log_exported_subtitle_paths, publish_translation_outputs, resolve_isolated_asr_checkpoint, save_transcript,  # noqa: F401
    srt_time, translate_description, write_ass, write_srt_events,  # noqa: F401
)
from subtitle_translation.tavily_search import (
    GENERIC_TAVILY_TAGS, _tavily_client_search, build_tavily_search_plan,  # noqa: F401
    build_web_evidence_record, is_substantive_tavily_tag, load_tavily_domain_preferences,  # noqa: F401
    merge_source_and_target_tavily_queries, merge_tavily_queries_with_fallbacks,  # noqa: F401
    merge_tavily_results, normalize_tavily_query, select_tavily_preferred_domains,  # noqa: F401
    tavily_domain_preferences_to_json, tavily_query_dedupe_key, tavily_query_system_prompt,  # noqa: F401
    tavily_query_translate_system_prompt, tavily_search, translate_tavily_query_output,  # noqa: F401
    unique_tavily_queries,  # noqa: F401
)
from subtitle_translation.transcript_models import (
    AssOutputMode, GlossaryBuildArtifact, LLMBatchItem, LanguageFields, SceneDetectionOptions,  # noqa: F401
    SplitEvent, SplitReason, SplitStatus, TavilyDomainPreferences, TavilyTopicDomains,  # noqa: F401
    Transcript, TranscriptContext, TranscriptSegment, TranscriptWord, WebEvidenceEntry,  # noqa: F401
    WebEvidenceRecord, WebEvidenceSidecar, _float_or_none, json_string_list,  # noqa: F401
    normalize_tavily_domain, prune_empty_json, require_json_object, require_non_empty_string,  # noqa: F401
    tavily_url_host, tavily_url_key, tavily_url_matches_domains, unique_non_empty_strings,  # noqa: F401
    unique_tavily_domains,  # noqa: F401
)


# --- CLI ----------------------------------------------------------------------


def infer_video_path(ctx: TranscriptContext) -> str:
    for ext in (".webm", ".mkv", ".mp4", ".mov", ".m4v"):
        candidate = os.path.join(ctx.dir, ctx.base + ext)
        if os.path.isfile(candidate):
            return candidate
    return ""


def main(
    argv: Sequence[str] | None = None,
    *,
    admission_guard=None,
    stage_overrides=None,
    rerun_translation: bool = False,
) -> int:
    script_dir = _config_root()
    env = load_env(script_dir)
    if stage_overrides:
        env = {**env, **stage_overrides}

    parser = argparse.ArgumentParser(
        prog="subtitle-translation translate",
        description="Translate WhisperX JSON to bilingual ASS. Normal translate runs regenerate translation and enabled proofreading.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  subtitle-translation translate video.json --video video.webm
  subtitle-translation translate video.json --source-lang en --target-lang zh
  subtitle-translation translate video.json -o video.en-zh.ass
  subtitle-translation translate video.json --only-scenes --video video.webm
""",
    )
    parser.add_argument("json", help="WhisperX .json transcript path")
    parser.add_argument("--video", help="Media path for scene detection and optional MFA audio extraction")
    parser.add_argument("-t", "--template", help="template.ass path")
    parser.add_argument("-o", "--output", help="Output bilingual .ass path")
    parser.add_argument("--source-lang", "--lang", help="Source language name/tag for this project")
    parser.add_argument("--target-lang", help="Target language name/tag for prompts and ISO 639 output suffix (default: zh)")
    parser.add_argument("--only-output-path", dest="print_output_path", action="store_true", help="Print computed bilingual ASS path and exit")
    parser.add_argument("--only-scenes", action="store_true")
    parser.add_argument("--only-glossary", action="store_true")
    parser.add_argument(
        "--export-only",
        action="store_true",
        help="Re-export ASS/SRT directly from existing .beautified.json without re-running translation or MFA",
    )
    parser.add_argument("--beautified-json", help=argparse.SUPPRESS)
    parser.add_argument("--glossary", metavar="PATH")
    args = parser.parse_args(argv)
    from subtitle_translation.config import (
        ProjectConfig,
        resolve_mfa_mode,
        resolve_positive_int,
        resolve_semantic_backend,
    )
    try:
        settings = ProjectConfig(Path(script_dir), env)
        validate_log_level(env.get("LOG_LEVEL", "INFO"))
        args.mfa_mode = resolve_mfa_mode(None, env)
        args.mfa = args.mfa_mode != "off"
        args.semantic_backend = resolve_semantic_backend(env)
        if args.semantic_backend == "harness":
            resolve_positive_int(env, "HARNESS_TIMEOUT", 1800)
            resolve_positive_int(env, "HARNESS_SENTENCE_PART_SIZE", 40)
            resolve_positive_int(env, "HARNESS_MAX_CONCURRENCY", 1)
        args.batch_size = int(env.get("TRANSLATE_BATCH_SIZE", "20") or "20")
        args.scene_threshold = float(env.get("SCENE_THRESHOLD", "0.15") or "0.15")
        args.min_scene_interval_frames = int(env.get("SCENE_MIN_INTERVAL_FRAMES", "2") or "2")
        if args.batch_size < 1:
            raise ValueError("TRANSLATE_BATCH_SIZE must be positive")
        if not math.isfinite(args.scene_threshold) or not 0 <= args.scene_threshold <= 1:
            raise ValueError("SCENE_THRESHOLD must be finite and between 0 and 1")
        if args.min_scene_interval_frames < 0:
            raise ValueError("SCENE_MIN_INTERVAL_FRAMES must be nonnegative")
        args.skip_scene_detection = settings.flag("PIPELINE_SKIP_SCENE_DETECTION") and not args.only_scenes
        args.skip_knowledge = settings.flag("PIPELINE_SKIP_KNOWLEDGE") and not args.only_glossary
        args.no_split = not settings.flag("SPLIT_ENABLED", True)
        args.proofread = settings.flag("PROOFREAD", True)
        args.no_proofread = False
        args.reuse_glossary = settings.flag("GLOSSARY_REUSE")
        args.force = settings.flag("FORCE_REBUILD")
    except ValueError as error:
        parser.error(str(error))
    args.rerun_translation = rerun_translation and not (
        args.only_scenes or args.only_glossary or args.print_output_path or args.export_only
    )
    if args.print_output_path or not os.path.isfile(args.json):
        return _run_translate_command(args, env, script_dir, admission_guard)
    log_directory = Path(args.video or args.json).resolve().parent
    try:
        with project_run(log_directory, env.get("LOG_LEVEL", "INFO")):
            if args.rerun_translation:
                log("INFO", "Explicit translate: regenerating translation and enabled proofreading; not loading saved text results")
            code = _run_translate_command(args, env, script_dir, admission_guard)
            if code:
                log("ERROR", f"Translation failed with exit code {code}")
            return code
    except OSError as error:
        log("ERROR", f"Project log or file operation failed: {type(error).__name__}")
        return 1


def _run_translate_command(args, env, script_dir, admission_guard):
    admission_kwargs = {"admission_guard": admission_guard} if admission_guard else {}

    if not os.path.isfile(args.json):
        log("ERROR", f"Error: JSON file not found: {args.json}")
        sys.exit(1)

    source = load_transcript(args.json)
    source_lang = args.source_lang or env.get("SOURCE_LANG", "") or source.language or "source"
    target_lang = args.target_lang or env.get("TARGET_LANG", "") or "zh"
    ctx = TranscriptContext.from_json(
        args.json,
        args.output or "",
        source_lang,
        target_lang,
        args.beautified_json or "",
    )
    embedding_config = EmbeddingConfig.from_env(env, ctx)
    embedding_active = (
        embedding_config.enabled
        and embedding_enabled_for_stage(args.only_scenes)
        and getattr(args, "semantic_backend", "api") != "harness"
    )
    if args.print_output_path:
        print(os.path.abspath(ctx.bilingual_ass))
        print(f"OUTPUT_ASS={os.path.abspath(ctx.bilingual_ass)}")
        return
    video_path = args.video or infer_video_path(ctx)
    if args.only_scenes and (not video_path or not os.path.isfile(video_path)):
        log("ERROR", "Error: --only-scenes requires an existing video")
        return 2
    template_path = args.template or os.path.join(script_dir, "template.ass")
    log("INFO", f"JSON:     {os.path.abspath(args.json)}")
    log("INFO", f"Source:   {ctx.source_lang}")
    log("INFO", f"Target:   {ctx.target_lang}")
    if video_path:
        log("INFO", f"Video:    {video_path}")
    if embedding_active:
        log("INFO", f"Embedding: {embedding_config.provider} / {embedding_config.model}")
        log("INFO", f"Embedding DB: {embedding_config.chroma_dir}")

    if embedding_active and embedding_config.store != "chroma":
            log("ERROR", f"Error: unsupported EMBEDDING_STORE={embedding_config.store}; only chroma is available.")
            sys.exit(1)

    from subtitle_translation.config import ProjectConfig, resolve_effective_mfa
    from subtitle_translation.stages import _ffprobe_path

    if (
        getattr(args, "mfa_mode", "off") == "auto"
        and not args.only_scenes
        and not args.only_glossary
        and not args.export_only
    ):
        media_candidate = Path(video_path) if video_path else Path(ctx.dir) / f"{ctx.base}.wav"
        effective_mfa, mfa_reason = resolve_effective_mfa(
            "auto",
            project_dir=Path(script_dir),
            env=env,
            source_lang_code=ctx.source_lang_code,
            media_path=media_candidate,
            fast=False,
        )
        if not effective_mfa:
            log("INFO", f"MFA auto fallback to ASR word timing: {mfa_reason}", stage="translate")
            args.mfa = False
            args.mfa_mode = "off"

    scene_config = ProjectConfig(Path(script_dir), env)
    ffmpeg_path = scene_config.resolve_tool(
        "FFMPEG_PATH_WIN" if os.name == "nt" else "FFMPEG_PATH_LINUX", "ffmpeg"
    ) or "ffmpeg"
    scene_options = SceneDetectionOptions(
        scene_threshold=args.scene_threshold,
        min_scene_interval_frames=args.min_scene_interval_frames,
        ffmpeg_path=ffmpeg_path,
        ffprobe_path=_ffprobe_path(ffmpeg_path),
    )
    if args.export_only:
        if not os.path.isfile(ctx.beautified_json):
            log("ERROR", f"Error: --export-only requires an existing beautified JSON: {ctx.beautified_json}")
            return 2
        if not os.path.isfile(template_path):
            log("ERROR", f"Error: template.ass not found: {template_path}")
            return 1
        force_rebuild = env_flag(str(env.get("FORCE_REBUILD", "0") or "0"))
        if not force_rebuild and not check_ass_targets_preflight(ctx, mode_label="--export-only", allow_force_hint=True):
            return 1
        beautified_sha = file_sha256(ctx.beautified_json)
        transcript = load_transcript(ctx.beautified_json)
        export_video = str(original_chapter_media(ctx.dir, ctx.base) or video_path or "")
        try:
            publish_translation_outputs(
                transcript, ctx, template_path, env=env, video_path=export_video,
                ffprobe_path=scene_options.ffprobe_path, publish_json=False,
                input_json_path=ctx.beautified_json, expected_input_sha256=beautified_sha,
                protect_external_ass=not force_rebuild,
            )
        except (AssConflictError, OSError, ValueError) as error:
            log("ERROR", f"Error: --export-only failed: {error}")
            return 1
        log_exported_subtitle_paths(ctx)
        return 0
    if not args.only_scenes and not args.only_glossary and not check_ass_targets_preflight(ctx, mode_label="translate"):
        return 1
    if getattr(args, "semantic_backend", "api") == "harness" and not args.only_scenes and not args.only_glossary:
        return _run_harness_translate_command(
            args,
            env,
            source,
            ctx,
            scene_config,
            video_path,
            scene_options,
            template_path,
            ffmpeg_path,
            admission_guard,
        )
    input_json_sha256 = file_sha256(args.json)
    beautified_dest = Path(ctx.beautified_json).resolve()
    initial_beautified_sha256 = file_sha256(beautified_dest) if beautified_dest.is_file() else None
    knowledge_done = args.mfa and not args.only_scenes and not args.only_glossary
    text_checkpoint = ctx.beautified_json
    timing_marker = timing_key = None
    if knowledge_done:
        try:
            if admission_guard:
                admission_guard()
            from subtitle_translation import windowed_mfa

            review, mfa_media, mfa_runtime = prepare_mfa_review(source, ctx, env, video_path, args, admission_guard)
            transcript, text_checkpoint = windowed_mfa.load_text_checkpoint(
                source, review, ctx, args.force or args.rerun_translation
            )
        except (OSError, ValueError) as error:
            log("ERROR", f"Error: MFA source preparation failed: {error}")
            return 1
    source_identity = source_first_hash(
        {
            "version": SOURCE_FIRST_VERSION,
            "source": source.to_json(),
            "timeline_policy": "asr-direct-no-beautify-v2",
        }
    )
    if admission_guard:
        admission_guard()
    if not knowledge_done:
        stage_only_mode = args.only_scenes or args.only_glossary
        force_or_rerun = args.force or args.rerun_translation
        if stage_only_mode:
            transcript = load_or_create_beautified(
                ctx, source, video_path, scene_options, args.skip_scene_detection,
                force_or_rerun, source_identity=source_identity,
            )
        else:
            transcript = load_or_create_beautified(
                ctx, source, video_path, scene_options, args.skip_scene_detection,
                force_or_rerun, source_identity=source_identity, write_output=False,
            )
            transcript, text_checkpoint = resolve_isolated_asr_checkpoint(
                ctx, transcript, beautified_dest, source_identity, force_or_rerun=force_or_rerun,
            )
    for segment in transcript.segments:
        segment.proofread_text = ""
        if args.rerun_translation:
            segment.translation = ""
            segment.split_events = []
            segment.split_status = segment.split_reason = segment.split_reason_detail = ""
        if args.force or args.rerun_translation:
            segment.event_plan_key = ""
            segment.translation_key = segment.proofread_key = ""
    retriever = None
    if embedding_active:
        retriever = refresh_embedding_retriever(
            transcript,
            embedding_config,
            env,
            ctx,
            fatal=True,
        )

    if args.only_scenes:
        print(f"OUTPUT_SCENES={os.path.abspath(ctx.scenes_json)}")
        print(f"OUTPUT_SCENECHANGE={os.path.abspath(ctx.scenechange_txt)}")
        return

    llm = None
    if needs_translate_llm(args):
        provider = env.get("TRANSLATE_PROVIDER", "").strip()
        if not provider:
            log("ERROR", f"Error: TRANSLATE_PROVIDER not set in .env. Available: {', '.join(load_providers())}")
            sys.exit(1)
        llm = translate_llm_from_env(env, args.batch_size)

    if not knowledge_done and not args.skip_knowledge and not required_glossary_provider(env):
        log(
            "ERROR",
            f"Error: GLOSSARY_PROVIDER or TRANSLATE_PROVIDER not set in .env. Available: {', '.join(load_providers())}",
        )
        sys.exit(1)

    if not knowledge_done and not args.skip_knowledge:
        glossary_llm = glossary_llm_from_env(env, llm, batch_size=args.batch_size)
        build_glossary(
            transcript,
            ctx,
            glossary_llm,
            GlossaryBuildOptions.from_env(
                env,
                retriever=retriever,
                force=args.only_glossary and not args.reuse_glossary,
            ),
        )
        if embedding_active:
            updated_retriever = refresh_embedding_retriever(
                transcript,
                embedding_config,
                env,
                ctx,
                warning_label="glossary index update failed",
            )
            retriever = updated_retriever or retriever

    if args.only_glossary:
        if not args.skip_knowledge and not args.reuse_glossary:
            try:
                build_source_review(
                    source,
                    ctx,
                    glossary_llm,
                    force=args.only_glossary and not args.reuse_glossary,
                )
            except (OSError, ValueError) as error:
                log("ERROR", f"Error: source review publication failed: {error}")
                return 1
            print(f"OUTPUT_SOURCE_REVIEW={os.path.join(ctx.dir, ctx.base + '.source_review.json')}")
        print(f"OUTPUT_GLOSSARY={os.path.abspath(ctx.glossary)}")
        return

    if llm is None:
        log("ERROR", f"Error: TRANSLATE_PROVIDER not set in .env. Available: {', '.join(load_providers())}")
        sys.exit(1)

    system_prompt = render_prompt_template(
        load_prompt("translate_prompt", _TRANSLATE_PROMPT_FALLBACK),
        ctx,
    )
    proofread_prompt = render_prompt_template(
        load_prompt("proofread_prompt", _PROOFREAD_PROMPT_FALLBACK),
        ctx,
    )
    desc_context = load_description(ctx.desc)
    glossary_path = args.glossary or ctx.glossary
    raw_glossary = ""
    if glossary_path and os.path.isfile(glossary_path):
        try:
            raw_glossary = "\n".join(
                line
                for line in _read_text_file(glossary_path).splitlines()
                if not line.startswith(GLOSSARY_FALLBACK_MARKER)
            ).strip()
        except OSError:
            raw_glossary = ""
    glossary_text = load_glossary_prompt_context(glossary_path)
    if desc_context:
        system_prompt += desc_context
        proofread_prompt += desc_context
    if glossary_text:
        system_prompt += glossary_text
        proofread_prompt += glossary_text

    try:
        if admission_guard:
            admission_guard()
        from subtitle_translation.bilingual_translation import translate_events

        def _save_text_checkpoint() -> None:
            Path(text_checkpoint).parent.mkdir(parents=True, exist_ok=True)
            save_transcript(transcript, str(text_checkpoint))

        # Two sequential LLM stages: whole-sentence translation, then split; timing is local.
        changed = translate_events(
            transcript,
            ctx,
            llm,
            system_prompt,
            retriever,
            split_enabled=not args.no_split,
            checkpoint=_save_text_checkpoint,
            qa_repair=env_flag(env.get("TRANSLATE_QA_REPAIR", "0")),
            glossary_markdown=raw_glossary,
            **admission_kwargs,
        )
    except ValueError as error:
        log("ERROR", f"Error: {error}")
        return 1
    if knowledge_done:
        try:
            if admission_guard:
                admission_guard()
            save_transcript(transcript, str(text_checkpoint))
            transcript._asr_fallback_source = source
            transcript, timing_marker, timing_key = windowed_mfa.finish_timing(
                transcript,
                review,
                mfa_media,
                mfa_runtime,
                scene_config,
                ctx,
                video_path,
                scene_options,
                args.skip_scene_detection,
                args.force or args.rerun_translation,
                admission_guard,
            )
            changed = True
        except (OSError, ValueError) as error:
            log("ERROR", f"Error: windowed MFA failed: {error}")
            return 1
    if embedding_active:
        updated_retriever = refresh_embedding_retriever(
            transcript,
            embedding_config,
            env,
            ctx,
            warning_label="translation memory index update failed",
        )
        retriever = updated_retriever or retriever
    if args.proofread and not args.no_proofread and env.get("PROOFREAD", "1") != "0":
        proofread_llm = proofread_llm_from_env(env, llm, args.batch_size)
        changed = (
            proofread_target_events(
                transcript,
                ctx,
                proofread_llm,
                proofread_prompt,
                retriever,
                retrieval_top_k=proofread_retrieval_top_k_from_env(env),
                **admission_kwargs,
            )
            or changed
        )
    publish_json = bool(changed) or not beautified_dest.is_file()
    if publish_json:
        transcript.raw["subtitle_languages"] = {"source": ctx.source_lang_code, "target": ctx.target_lang_code}

    if admission_guard:
        admission_guard()
    if not os.path.isfile(template_path):
        log("ERROR", f"Error: template.ass not found: {template_path}")
        sys.exit(1)

    export_video = str(original_chapter_media(ctx.dir, ctx.base) or args.video or "")
    try:
        publish_translation_outputs(
            transcript, ctx, template_path, env=env, video_path=export_video,
            ffprobe_path=scene_options.ffprobe_path, publish_json=publish_json,
            input_json_path=args.json, expected_input_sha256=input_json_sha256,
            expected_beautified_sha256=initial_beautified_sha256, protect_external_ass=True,
            timing_marker=timing_marker if publish_json else None,
            timing_key=timing_key if publish_json else None, admission_guard=admission_guard,
        )
    except (AssConflictError, OSError, ValueError) as error:
        log("ERROR", f"Error: subtitle publish failed: {error}")
        return 1

    if os.path.isfile(ctx.desc) or original_chapter_media(ctx.dir, ctx.base) is not None:
        if admission_guard:
            admission_guard()
        translate_description(ctx, llm, retriever=retriever, glossary_path=glossary_path, ffmpeg_path=ffmpeg_path)
    log_exported_subtitle_paths(ctx)


def _run_harness_translate_command(
    args,
    env,
    source,
    ctx,
    scene_config,
    video_path,
    scene_options,
    template_path,
    ffmpeg_path,
    admission_guard,
):
    from subtitle_translation import windowed_mfa
    from subtitle_translation.harness import run_harness_semantic_workflow, write_translated_metadata
    from subtitle_translation.mfa import MfaRuntime

    admission_kwargs = {"admission_guard": admission_guard} if admission_guard else {}
    mfa_media = mfa_runtime = None
    input_json_sha256 = file_sha256(args.json)
    beautified_dest = Path(ctx.beautified_json).resolve()
    initial_beautified_sha256 = file_sha256(beautified_dest) if beautified_dest.is_file() else None
    timing_marker = timing_key = None

    if args.mfa:
        try:
            if ctx.source_lang_code != "en":
                raise ValueError("MFA path currently supports English source transcripts only")
            mfa_runtime = MfaRuntime.for_project(Path(_config_root()), env)
            wav = Path(ctx.dir) / f"{ctx.base}.wav"
            mfa_media = Path(video_path) if video_path else wav
            if not mfa_media.is_file():
                raise ValueError(f"MFA requires --video or canonical audio: {mfa_media}")
        except (OSError, ValueError) as error:
            log("ERROR", f"Error: MFA preflight failed before harness run: {error}")
            return 1
    elif not args.skip_scene_detection and video_path and os.path.isfile(video_path):
        detect_project_scenes(ctx, video_path, scene_options)

    try:
        outcome = run_harness_semantic_workflow(
            source,
            ctx,
            scene_config,
            mfa_enabled=args.mfa,
            split_enabled=not args.no_split,
            skip_knowledge=args.skip_knowledge,
            reuse_glossary=args.reuse_glossary,
            reuse_verified_bundle=not (args.force or args.rerun_translation),
            ffmpeg_path=ffmpeg_path,
            video_path=video_path or original_chapter_media(ctx.dir, ctx.base),
            admission_guard=admission_guard,
        )
    except (OSError, ValueError, TimeoutError) as error:
        log("ERROR", f"Error: AI harness semantic stage failed: {error}")
        return 1

    transcript = outcome.imported.transcript
    review = outcome.imported.review
    if args.mfa:
        try:
            if admission_guard:
                admission_guard()
            transcript._asr_fallback_source = source
            transcript, timing_marker, timing_key = windowed_mfa.finish_timing(
                transcript,
                review,
                mfa_media,
                mfa_runtime,
                scene_config,
                ctx,
                video_path,
                scene_options,
                args.skip_scene_detection,
                args.force or args.rerun_translation,
                admission_guard,
            )
        except (OSError, ValueError) as error:
            log("ERROR", f"Error: windowed MFA failed: {error}")
            return 1

    if args.proofread and not args.no_proofread and env.get("PROOFREAD", "0") != "0":
        if env_flag(env.get("HARNESS_POST_API_PROOFREAD", "0")):
            proofread_provider = env.get("PROOFREAD_PROVIDER", "").strip() or env.get("TRANSLATE_PROVIDER", "").strip()
            if not proofread_provider:
                log("ERROR", "Error: HARNESS_POST_API_PROOFREAD=1 requires PROOFREAD_PROVIDER or TRANSLATE_PROVIDER")
                return 1
            base_llm = translate_llm_from_env(env, args.batch_size) if env.get("TRANSLATE_PROVIDER", "").strip() else None
            proofread_llm = proofread_llm_from_env(env, base_llm, args.batch_size)
            proofread_prompt = render_prompt_template(
                load_prompt("proofread_prompt", _PROOFREAD_PROMPT_FALLBACK), ctx
            )
            desc_context = load_description(ctx.desc)
            glossary_text = load_glossary_prompt_context(args.glossary or ctx.glossary)
            if desc_context:
                proofread_prompt += desc_context
            if glossary_text:
                proofread_prompt += glossary_text
            proofread_target_events(
                transcript,
                ctx,
                proofread_llm,
                proofread_prompt,
                None,
                retrieval_top_k=proofread_retrieval_top_k_from_env(env),
                **admission_kwargs,
            )
        else:
            log(
                "INFO",
                "Harness mode: Phase 2.5 proofreading handled inside harness session "
                "(set HARNESS_POST_API_PROOFREAD=1 to run an extra direct-API proofread pass)",
            )

    transcript.raw["subtitle_languages"] = {"source": ctx.source_lang_code, "target": ctx.target_lang_code}
    if admission_guard:
        admission_guard()
    if not os.path.isfile(template_path):
        log("ERROR", f"Error: template.ass not found: {template_path}")
        sys.exit(1)

    export_video = str(original_chapter_media(ctx.dir, ctx.base) or args.video or "")
    try:
        publish_translation_outputs(
            transcript, ctx, template_path, env=env, video_path=export_video,
            ffprobe_path=scene_options.ffprobe_path, publish_json=True,
            input_json_path=args.json, expected_input_sha256=input_json_sha256,
            expected_beautified_sha256=initial_beautified_sha256, protect_external_ass=True,
            timing_marker=timing_marker, timing_key=timing_key, admission_guard=admission_guard,
        )
    except (AssConflictError, OSError, ValueError) as error:
        log("ERROR", f"Error: harness subtitle publish failed: {error}")
        return 1
    write_translated_metadata(ctx, outcome.imported.translated_metadata, outcome.chapters)
    log_exported_subtitle_paths(ctx)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

__all__ = [
    "ASS_BILINGUAL_STYLE", "ASS_OUTPUT_TRACKS", "AssOutputMode", "AssTrack", "CHROMA_WRITE_BATCH_SIZE", "ChatSession",
    "CompletionRetryTemplate", "DESCRIPTION_NOISE_PATTERNS", "DESCRIPTION_TRANSLATE_PROMPT", "Document", "EmbeddingChunk", "EmbeddingConfig",
    "EmbeddingRetriever", "Embeddings", "GENERIC_TAVILY_TAGS", "GLOSSARY_FALLBACK_MARKER", "GlossaryBuildArtifact", "GlossaryBuildOptions",
    "GlossaryOutput", "GlossaryRequestArgs", "GlossaryToolRuntime", "LLMBatchItem", "LLMBatchRequest", "LLMConfig",
    "LLMObjectRequest", "LanguageFields", "OpenAI", "Path", "SOURCE_FIRST_VERSION", "SceneDetectionOptions",
    "Sequence", "SingleInputEmbeddings", "SplitEvent", "SplitReason", "SplitStatus", "TRANSCRIPT_CHUNK_MAX_SECONDS",
    "TRANSCRIPT_CHUNK_MAX_SEGMENTS", "TRANSCRIPT_CHUNK_OVERLAP_MAX_RATIO", "TRANSCRIPT_CHUNK_OVERLAP_MAX_SEGMENTS", "TRANSCRIPT_CHUNK_OVERLAP_SECONDS", "TavilyClient", "TavilyDomainPreferences",
    "TavilyQueryOutput", "TavilySearchPlan", "TavilyTopicDomains", "Transcript", "TranscriptContext", "TranscriptSegment",
    "TranscriptWord", "WebEvidenceEntry", "WebEvidenceRecord", "WebEvidenceSidecar", "_BUILTIN_PROVIDERS", "_CUDA_SCENE_CAP_CACHE",
    "_EVENT_PROOFREAD_PROTOCOL", "_FFMPEG_DURATION_LINE_RE", "_GLOSSARY_FINALIZER_FORMAT", "_GLOSSARY_FORMAT", "_GLOSSARY_PROMPT_FALLBACK", "_JSON_BATCH_FORMAT",
    "_JSON_FORMAT", "_JSON_OBJECT_FORMAT", "_PROOFREAD_PROMPT_FALLBACK", "_RETRIEVED_CONTEXT_RULES", "_SCENE_PTS_RE", "_TAVILY_QUERY_FORMAT",
    "_TAVILY_QUERY_PROMPT", "_TAVILY_QUERY_TRANSLATE_FORMAT", "_TAVILY_QUERY_TRANSLATE_PROMPT", "_TRANSLATE_PROMPT_FALLBACK", "_apply_aegisub_project_garbage", "_config_root",
    "_env_api_key", "_extract_json_value", "_float_or_none", "_load_provider_snapshot", "_proofread_source_events", "_provider_key_name",
    "_read_text_file", "_run_harness_translate_command", "_run_scene_detection_pass", "_run_translate_command", "_strip_json_fence", "_strip_speaker_labels",
    "_tavily_client_search", "_validate_events", "all_events", "argparse", "ass_escape", "ass_time",
    "assistant_message_to_json_value", "atomic_write_json", "atomic_write_text", "bilingual_ass_text", "build_embedding_chunks", "build_embedding_index",
    "build_glossary", "build_glossary_chunks", "build_glossary_finalizer_request_fields", "build_glossary_request_fields", "build_glossary_with_tools", "build_local_glossary_metadata_section",
    "build_scene_detection_command", "build_source_review", "build_tavily_search_evidence", "build_tavily_search_plan", "build_translation_memory_chunks", "build_web_evidence_chunks",
    "build_web_evidence_record", "clear_embedding_chunks", "clip_text_for_embedding", "detect_project_scenes", "documents_to_retrieved_context", "embedding_enabled_for_stage",
    "embedding_function", "embedding_timestamp", "ensure_local_metadata_in_glossary", "env_flag", "env_int", "existing_embedding_chunk_ids",
    "export_subtitles", "ffmpeg_supports_cuda_scene_scale", "file_sha256", "filter_video_description_for_glossary", "finalize_glossary_from_evidence", "get_api_key",
    "get_frame_rate", "get_language_keyed_value", "get_media_duration", "get_message_value", "get_scene_changes", "glossary_base_prompt",
    "glossary_finalizer_system_prompt", "glossary_llm_from_env", "glossary_system_prompt", "glossary_tavily_tool_schema", "has_subtitle_text", "infer_video_path",
    "is_context_length_error", "is_dash_char", "is_embedding_chunk_id", "is_glossary_tool_call_format_issue", "is_substantive_tavily_tag", "is_token_char",
    "iso_639_suffix", "json_sha256", "json_string_list", "langcodes", "language_data", "language_prompt_name",
    "llm_json_once", "load_description", "load_env", "load_glossary", "load_glossary_prompt_context", "load_or_create_beautified",
    "load_prompt", "load_providers", "load_tavily_domain_preferences", "load_template", "load_transcript", "load_web_evidence_sidecar",
    "local_glossary_markdown_from_evidence", "log", "logged_stage", "main", "make_language_item", "make_source_item",
    "math", "merge_source_and_target_tavily_queries", "merge_tavily_queries_with_fallbacks", "merge_tavily_results", "needs_translate_llm", "normalize_tavily_domain",
    "normalize_tavily_query", "normalize_token_text", "normalized_response_key", "open_chroma_store", "original_chapter_media", "os",
    "parse_tool_arguments", "prepare_mfa_review", "project_run", "proofread_batches", "proofread_llm_from_env", "proofread_retrieval_query",
    "proofread_retrieval_top_k_from_env", "proofread_target_events", "prune_empty_json", "read_json_object", "read_metadata", "read_metadata_header",
    "read_original_chapters", "read_video_metadata_fields", "refresh_embedding_retriever", "render_language_template", "render_prompt_template", "require_json_object",
    "require_non_empty_string", "required_glossary_provider", "resolve_provider_model", "run_managed_command", "safe_lang_suffix", "save_transcript",
    "scene_timecode", "scenechange_text", "select_tavily_preferred_domains", "source_events_are_valid", "source_events_from_boundaries", "source_first_batch",
    "source_first_context", "source_first_hash", "source_first_model_identity", "source_first_rows", "source_review", "source_word_boundaries",
    "split_markdown_sections", "srt_time", "subprocess", "subprocess_text", "sys", "tavily_domain_preferences_to_json",
    "tavily_query_dedupe_key", "tavily_query_system_prompt", "tavily_query_translate_system_prompt", "tavily_search", "tavily_url_host", "tavily_url_key",
    "tavily_url_matches_domains", "text_tokens", "time", "tool_call_to_message_value", "transcript_chunk_context_line", "transcript_chunk_duration",
    "transcript_chunk_id", "transcript_chunk_len", "transcript_chunk_line", "transcript_overlap_segments", "translate_description", "translate_llm_from_env",
    "translate_tavily_query_output", "translated_chapters", "unique_non_empty_strings", "unique_tavily_domains", "unique_tavily_queries", "validate_log_level",
    "validate_target_events", "write_ass", "write_glossary_file", "write_glossary_generation_fallback", "write_scene_change_sidecars", "write_srt_events",
    "write_web_evidence_sidecar",
]
