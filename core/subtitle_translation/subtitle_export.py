"""Transcript JSON I/O, SRT/ASS subtitle serialization, Aegisub metadata, and description translation."""

from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
import sys
import tempfile
from collections.abc import Mapping
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from subtitle_translation.artifacts import atomic_write_json, atomic_write_text, file_sha256, json_sha256
from subtitle_translation.ass_baseline import (
    AssConflictError,
    inspect_ass_targets_overwrite,
    record_exported_ass_files,
)
from subtitle_translation.chapters import (
    read_original_chapters,
    strip_description_chapter_block,
    translated_chapters,
)
from subtitle_translation.facade_compat import resolve_compat
from subtitle_translation.language_utils import render_prompt_template
from subtitle_translation.llm_session import (
    _ORIG_LLM_JSON_ONCE,
    _ORIG_LOG,
    LLMConfig,
    LLMObjectRequest,
    _read_text_file,
    llm_json_once,
)
from subtitle_translation.project_logging import log, logged_stage
from subtitle_translation.project_metadata import (
    load_glossary_prompt_context,
    read_metadata,
    read_metadata_header,
)
from subtitle_translation.prompt_defaults import (
    _JSON_FORMAT,
    _JSON_OBJECT_FORMAT,
    _RETRIEVED_CONTEXT_RULES,
    DESCRIPTION_TRANSLATE_PROMPT,
)
from subtitle_translation.rag_store import EmbeddingRetriever
from subtitle_translation.scene_detection import detect_project_scenes
from subtitle_translation.transcript_models import (
    AssOutputMode,
    SceneDetectionOptions,
    SplitEvent,
    Transcript,
    TranscriptContext,
    TranscriptSegment,
)

_ORIG_READ_ORIGINAL_CHAPTERS = read_original_chapters


def load_transcript(json_path: str) -> Transcript:
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    with open(json_path, encoding="utf-8") as f:
        data = json.load(f)
    segments = [
        TranscriptSegment.from_json(i + 1, seg)
        for i, seg in enumerate(data.get("segments", []))
    ]
    if not segments:
        log_fn("ERROR", f"Error: no segments found in JSON: {json_path}")
        sys.exit(1)
    return Transcript(
        path=os.path.abspath(json_path),
        language=str(data.get("language", "en")),
        segments=segments,
        raw={k: v for k, v in data.items() if k != "segments"},
    )


_ORIG_LOAD_TRANSCRIPT = load_transcript


def save_transcript(transcript: Transcript, output_path: str) -> None:
    destination = os.path.abspath(output_path)
    payload = transcript.to_json()
    payload.pop("word_segments", None)
    atomic_write_json(destination, payload)
    transcript.path = destination


def load_or_create_beautified(
    ctx: TranscriptContext,
    source: Transcript,
    video_path: str,
    options: SceneDetectionOptions,
    skip_scene_detection: bool,
    force: bool,
    source_identity: str = "",
    *,
    write_output: bool = True,
) -> Transcript:
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    load_transcript_fn = resolve_compat("load_transcript", load_transcript, _ORIG_LOAD_TRANSCRIPT)
    if not skip_scene_detection:
        detect_project_scenes(ctx, video_path, options)
    if (
        os.path.abspath(source.path) != os.path.abspath(ctx.beautified_json)
        and os.path.isfile(ctx.beautified_json)
        and not force
    ):
        try:
            cached = load_transcript_fn(ctx.beautified_json)
        except (OSError, ValueError, TypeError, KeyError, SystemExit):
            cached = None
        if cached is not None and (not source_identity or cached.raw.get("_source_first_input") == source_identity):
            if "word_segments" in cached.raw:
                cached.raw.pop("word_segments")
                if write_output:
                    save_transcript(cached, ctx.beautified_json)
            log_fn("INFO", f"Beautified JSON cache: {ctx.beautified_json}")
            return cached

    transcript = source if write_output else copy.deepcopy(source)
    if source_identity:
        transcript.raw["_source_first_input"] = source_identity
    if write_output:
        save_transcript(transcript, ctx.beautified_json)
        log_fn("INFO", f"Beautified JSON: {ctx.beautified_json}")
    return transcript


def srt_time(seconds: float) -> str:
    milliseconds = int(round(max(0.0, seconds) * 1000))
    h, remainder = divmod(milliseconds, 3600000)
    m, remainder = divmod(remainder, 60000)
    s, ms = divmod(remainder, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def has_subtitle_text(events: list[SplitEvent]) -> bool:
    return all(
        isinstance(event.en, str)
        and event.en.strip()
        and isinstance(event.zh, str)
        and event.zh.strip()
        for event in events
    )


def _validate_events(events: list[SplitEvent]) -> None:
    for event in events:
        if event.start is None or event.end is None:
            raise ValueError("cannot export text events before timing is complete")
        if not math.isfinite(event.start) or not math.isfinite(event.end) or event.end <= event.start:
            raise ValueError("cannot export invalid subtitle timing")
    if not has_subtitle_text(events):
        raise ValueError("cannot export empty subtitle text")


@logged_stage("export")
def write_srt_events(output_path: str, events: list[SplitEvent], field_name: str, *, validate: bool = True) -> None:
    if validate:
        _validate_events(events)
    lines = []
    for i, event in enumerate(events, 1):
        assert event.start is not None and event.end is not None
        text = event.display_source_text() if field_name == "en" else getattr(event, field_name)
        lines.append(f"{i}\n")
        lines.append(f"{srt_time(event.start)} --> {srt_time(event.end)}\n")
        lines.append(f"{ass_escape(text)}\n\n")
    atomic_write_text(output_path, "".join(lines))


def ass_time(seconds: float) -> str:
    centiseconds = int(round(max(0.0, seconds) * 100))
    h, remainder = divmod(centiseconds, 360000)
    m, remainder = divmod(remainder, 6000)
    s, cs = divmod(remainder, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def load_template(template_path: str) -> tuple[str, str]:
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    with open(template_path, encoding="utf-8") as f:
        content = f.read()
    events_pos = content.find("\n[Events]\n")
    if events_pos == -1:
        log_fn("ERROR", "Error: template.ass missing [Events] section.")
        sys.exit(1)
    header = content[: events_pos + 1]
    events_section = content[events_pos + 1 :]
    match = re.search(r"Format:.*", events_section)
    if not match:
        log_fn("ERROR", "Error: template.ass [Events] section missing Format line.")
        sys.exit(1)
    return header, "\n[Events]\n" + match.group(0) + "\n"


_ORIG_LOAD_TEMPLATE = load_template


def ass_escape(text: str) -> str:
    return " ".join(text.replace("\\N", " ").split())


def ass_dialogue_escape(text: str) -> str:
    """Flatten line breaks and escape literal ``{`` so libass does not eat prose/code braces."""
    return re.sub(r"(?<!\\)\{", r"\\{", ass_escape(text))


def bilingual_ass_text(source_text: str, target_text: str) -> str:
    return f"{ass_dialogue_escape(target_text)}\\N{{\\rbi-en}}{ass_dialogue_escape(source_text)}"


def all_events(transcript: Transcript) -> list[SplitEvent]:
    events: list[SplitEvent] = []
    for seg in transcript.segments:
        if seg.split_events:
            events.extend(seg.split_events)
        else:
            events.append(SplitEvent(seg.start, seg.end, seg.source_text(), seg.translation))
    _validate_events(events)
    return events


@dataclass(frozen=True)
class AssTrack:
    field_name: str
    style: str


ASS_BILINGUAL_STYLE = "bi-zh"


ASS_OUTPUT_TRACKS: dict[AssOutputMode, tuple[AssTrack, ...]] = {
    AssOutputMode.SOURCE: (AssTrack("en", "bi-en"),),
    AssOutputMode.TARGET: (AssTrack("zh", "bi-zh"),),
}


def _apply_aegisub_project_garbage(
    header: str,
    output_path: str,
    video_path: str,
    *,
    base_dir: str = "",
) -> str:
    """Attach standard [Aegisub Project Garbage] linking the companion video/audio when present."""
    raw_video = str(video_path or "").strip()
    if not raw_video or "[aegisub project garbage]" in header.lower():
        return header
    video_p = Path(raw_video)
    out_dir = Path(base_dir).resolve() if base_dir else Path(output_path).resolve().parent
    try:
        rel_video = os.path.relpath(str(video_p.resolve()), str(out_dir))
    except ValueError:
        rel_video = str(video_p.resolve())
    ending = "\r\n" if "\r\n" in header else "\n"
    garbage_block = (
        f"[Aegisub Project Garbage]{ending}"
        f"Audio File: {rel_video}{ending}"
        f"Video File: {rel_video}{ending}"
        f"{ending}"
    )
    match = re.search(r"(?im)^\[V4\+ Styles\]", header)
    if match:
        idx = match.start()
        prefix = header[:idx]
        if prefix and not prefix.endswith(ending + ending):
            prefix = prefix.rstrip("\r\n") + ending + ending
        return prefix + garbage_block + header[idx:]
    sep = "" if header.endswith(ending + ending) else (ending if header.endswith(ending) else ending + ending)
    return header + sep + garbage_block


@logged_stage("export")
def write_ass(
    output_path: str,
    template_path: str,
    title: str,
    events: list[SplitEvent],
    mode: AssOutputMode | str,
    *,
    validate: bool = True,
    video_info: Mapping[str, Any] | None = None,
    video_path: str = "",
    aegisub_base_dir: str = "",
) -> None:
    load_template_fn = resolve_compat("load_template", load_template, _ORIG_LOAD_TEMPLATE)
    output_mode = AssOutputMode.normalize(mode)
    if validate:
        _validate_events(events)
    header, events_header = load_template_fn(template_path)
    header = re.sub(r"Title:\s*.*", f"Title: {title}", header)
    if video_info:
        from subtitle_translation.hdr_ass import apply_video_ass_header

        header = apply_video_ass_header(header, video_info)
    if video_path:
        header = _apply_aegisub_project_garbage(header, output_path, video_path, base_dir=aegisub_base_dir)
    lines = [header, events_header]
    if output_mode == AssOutputMode.BILINGUAL:
        for event in events:
            assert event.start is not None and event.end is not None
            lines.append(
                f"Dialogue: 0,{ass_time(event.start)},{ass_time(event.end)},"
                f"{ASS_BILINGUAL_STYLE},,0,0,0,,{bilingual_ass_text(event.display_source_text(), event.zh)}\n"
            )
    else:
        for track in ASS_OUTPUT_TRACKS[output_mode]:
            for event in events:
                assert event.start is not None and event.end is not None
                raw_text = event.display_source_text() if track.field_name == "en" else getattr(event, track.field_name)
                text = ass_dialogue_escape(str(raw_text))
                lines.append(
                    f"Dialogue: 0,{ass_time(event.start)},{ass_time(event.end)},"
                    f"{track.style},,0,0,0,,{text}\n"
                )
    atomic_write_text(output_path, "".join(lines))


_ORIG_WRITE_ASS = write_ass


@logged_stage("export")
def export_subtitles(
    transcript: Transcript,
    ctx: TranscriptContext,
    template_path: str,
    *,
    env: Mapping[str, str] | None = None,
    video_path: str = "",
    ffprobe_path: str = "",
    record_baseline: bool = True,
) -> list[SplitEvent]:
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    write_ass_fn = resolve_compat("write_ass", write_ass, _ORIG_WRITE_ASS)
    events = all_events(transcript)
    if env is not None:
        from subtitle_translation.display_timing import (
            DisplayTimingConfig,
            apply_display_timing,
            load_scene_cuts,
        )

        timing_config = DisplayTimingConfig.from_env(env)
        if timing_config.enabled:
            cuts = load_scene_cuts(ctx.scenes_json) if timing_config.respect_scene_cuts else ()
            events, stats = apply_display_timing(events, timing_config, scene_cuts=cuts)
            if stats.changed:
                log_fn(
                    "INFO",
                    f"Display timing: bridged={stats.bridged_count}, tail_held={stats.tail_held_count}, "
                    f"overlap_fixed={stats.overlap_fixed_count}, cut_clamped={stats.scene_cut_clamped_count} "
                    f"(bridge<={timing_config.gap_bridge_seconds:.2f}s, hold={timing_config.tail_hold_seconds:.2f}s)",
                )
    if env is not None:
        from subtitle_translation.zh_punctuation import (
            is_chinese_lang,
            normalize_zh_subtitle_text,
            should_normalize_zh_punctuation,
        )

        if is_chinese_lang(ctx.target_lang_code):
            normalize_punc = should_normalize_zh_punctuation(env)
            zh_variant = str(env.get("ZH_VARIANT", "") or "").strip()
            if normalize_punc or zh_variant:
                from subtitle_translation.zh_punctuation import convert_zh_variant

                events = [
                    SplitEvent(
                        ev.start,
                        ev.end,
                        ev.en,
                        (
                            normalize_zh_subtitle_text(ev.zh, zh_variant=zh_variant)
                            if normalize_punc
                            else convert_zh_variant(ev.zh, zh_variant)
                        ),
                        ev.id,
                        ev.source_range,
                        ev.display_en,
                    )
                    for ev in events
                ]
    video_info: dict[str, Any] | None = None
    probe_target = video_path or ""
    if probe_target and os.path.isfile(probe_target):
        from subtitle_translation.hdr_ass import probe_video_stream

        video_info = probe_video_stream(probe_target, ffprobe=ffprobe_path or "ffprobe")
    # Prefer the Aegisub-friendly edit video (<base>.mkv) when linking [Aegisub Project Garbage]
    edit_mkv = os.path.join(ctx.dir, ctx.base + ".mkv")
    aegisub_video = (
        edit_mkv
        if os.path.isfile(edit_mkv)
        else (probe_target if probe_target and os.path.isfile(probe_target) else "")
    )
    # Render ASS first so a broken template cannot leave fresh SRTs behind.
    write_ass_fn(
        ctx.source_ass,
        template_path,
        ctx.base,
        events,
        AssOutputMode.SOURCE,
        validate=False,
        video_info=video_info,
        video_path=aegisub_video,
        aegisub_base_dir=ctx.dir,
    )
    write_ass_fn(
        ctx.target_ass,
        template_path,
        ctx.base,
        events,
        AssOutputMode.TARGET,
        validate=False,
        video_info=video_info,
        video_path=aegisub_video,
        aegisub_base_dir=ctx.dir,
    )
    write_ass_fn(
        ctx.bilingual_ass,
        template_path,
        ctx.base,
        events,
        AssOutputMode.BILINGUAL,
        validate=False,
        video_info=video_info,
        video_path=aegisub_video,
        aegisub_base_dir=ctx.dir,
    )
    write_srt_events(ctx.split_source_srt, events, "en", validate=False)
    write_srt_events(ctx.split_target_srt, events, "zh", validate=False)
    if record_baseline:
        ass_targets = [Path(ctx.source_ass), Path(ctx.target_ass), Path(ctx.bilingual_ass)]
        record_exported_ass_files(Path(ctx.dir), ass_targets)
    return events


_ORIG_EXPORT_SUBTITLES = export_subtitles
_EXPORT_OUTPUT_FIELDS = ("split_source_srt", "split_target_srt", "source_ass", "target_ass", "bilingual_ass")
_UNSET_HASH = object()


def check_ass_targets_preflight(
    ctx: TranscriptContext,
    *,
    mode_label: str,
    allow_force_hint: bool = False,
) -> bool:
    """Preflight-check all target ASS outputs before running semantic or export work."""
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    ass_check = inspect_ass_targets_overwrite(
        [ctx.bilingual_ass, ctx.source_ass, ctx.target_ass],
        project_dir=Path(ctx.dir),
        primary_path=Path(ctx.bilingual_ass),
    )
    if not ass_check["modified"]:
        return True
    names = ", ".join(Path(p).name for p in ass_check["conflicting_paths"])
    hint = (
        " Set FORCE_REBUILD=1 to overwrite."
        if allow_force_hint
        else " Move or back up the edited ASS files (or pass -o for a new bilingual path when mono ASS files are clean) before retrying."
    )
    log_fn(
        "ERROR",
        f"External ASS modification detected ({ass_check['reason']}): {names}. "
        f"Refusing to overwrite during {mode_label}.{hint}",
    )
    return False


def resolve_isolated_asr_checkpoint(
    ctx: TranscriptContext,
    transcript: Transcript,
    beautified_dest: Path,
    source_identity: str,
    *,
    force_or_rerun: bool,
) -> tuple[Transcript, str]:
    """Return an isolated text checkpoint path (resuming only when safe) without touching beautified JSON."""
    checkpoint_key = json_sha256(
        {
            "version": "asr-text-checkpoint-v1",
            "beautified": str(beautified_dest),
            "source_identity": source_identity,
        }
    )
    isolated = Path(ctx.dir) / ".asr_work" / "text_events" / f"{checkpoint_key}.json"
    if not force_or_rerun and not beautified_dest.is_file() and isolated.is_file():
        load_transcript_fn = resolve_compat("load_transcript", load_transcript, _ORIG_LOAD_TRANSCRIPT)
        try:
            resumed = load_transcript_fn(str(isolated))
            if resumed.raw.get("_source_first_input") == source_identity:
                return resumed, str(isolated)
        except (OSError, ValueError, TypeError, KeyError, SystemExit):
            pass
    return transcript, str(isolated)


def log_exported_subtitle_paths(ctx: TranscriptContext) -> None:
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    log_fn("INFO", f"SRT:      {ctx.split_source_srt}")
    log_fn("INFO", f"          {ctx.split_target_srt}")
    log_fn("INFO", f"ASS:      {ctx.source_ass}")
    log_fn("INFO", f"          {ctx.target_ass}")
    log_fn("INFO", f"          {ctx.bilingual_ass}")


@logged_stage("export")
def publish_translation_outputs(
    transcript: Transcript,
    ctx: TranscriptContext,
    template_path: str,
    *,
    env: Mapping[str, str] | None = None,
    video_path: str = "",
    ffprobe_path: str = "",
    publish_json: bool = False,
    input_json_path: str | Path | None = None,
    expected_input_sha256: str | None = None,
    expected_beautified_sha256: Any = _UNSET_HASH,
    protect_external_ass: bool = True,
    timing_marker: Path | None = None,
    timing_key: str | None = None,
    admission_guard=None,
) -> list[SplitEvent]:
    """Stage ASS/SRT and working JSON, verify external ASS/JSON invariants, and atomically publish."""
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    export_subtitles_fn = resolve_compat("export_subtitles", export_subtitles, _ORIG_EXPORT_SUBTITLES)
    beautified_dest = Path(ctx.beautified_json).resolve()
    project_dir = Path(ctx.dir).resolve()

    with ExitStack() as stack:
        directories: dict[Path, Path] = {}
        staged_ctx = copy.copy(ctx)
        staged_exports: list[tuple[Path, Path]] = []

        def temporary(target: Path) -> Path:
            parent = target.parent
            if parent not in directories:
                directories[parent] = Path(
                    stack.enter_context(tempfile.TemporaryDirectory(prefix=".translate-", dir=parent))
                )
            return directories[parent] / target.name

        for field in _EXPORT_OUTPUT_FIELDS:
            target = Path(getattr(ctx, field)).resolve()
            staged_path = temporary(target)
            setattr(staged_ctx, field, str(staged_path))
            staged_exports.append((staged_path, target))

        if export_subtitles_fn is _ORIG_EXPORT_SUBTITLES:
            events = export_subtitles_fn(
                transcript,
                staged_ctx,
                template_path,
                env=env,
                video_path=video_path,
                ffprobe_path=ffprobe_path,
                record_baseline=False,
            )
        else:
            events = export_subtitles_fn(
                transcript,
                staged_ctx,
                template_path,
                env=env,
                video_path=video_path,
                ffprobe_path=ffprobe_path,
            )

        staged_json: Path | None = None
        if publish_json:
            payload = transcript.to_json()
            payload.pop("word_segments", None)
            staged_json = temporary(beautified_dest)
            atomic_write_json(staged_json, payload)

        if admission_guard:
            admission_guard()

        if input_json_path is not None and expected_input_sha256 and file_sha256(input_json_path) != expected_input_sha256:
            raise ValueError("source JSON changed during translation; results were not published")

        if expected_beautified_sha256 is not _UNSET_HASH:
            current_beautified_sha = file_sha256(beautified_dest) if beautified_dest.is_file() else None
            if current_beautified_sha != expected_beautified_sha256:
                raise ValueError("working JSON changed during translation; results were not published")

        if protect_external_ass:
            ass_targets = [target for _, target in staged_exports if target.suffix.lower() == ".ass"]
            check_result = inspect_ass_targets_overwrite(
                ass_targets,
                project_dir=project_dir,
                primary_path=Path(ctx.bilingual_ass).resolve(),
            )
            if check_result["modified"]:
                names = ", ".join(Path(p).name for p in check_result["conflicting_paths"])
                raise AssConflictError(
                    ass_path=str(check_result["ass_path"]),
                    ass_sha256=str(check_result["ass_sha256"]),
                    reason=str(check_result["reason"]),
                    conflicting_paths=check_result["conflicting_paths"],
                    detail=(
                        f"External ASS modification detected ({check_result['reason']}): {names}. "
                        "Refusing to overwrite."
                    ),
                )

        replace_pairs: list[tuple[Path, Path]] = [
            (staged_path, target) for staged_path, target in staged_exports if staged_path.exists()
        ]
        if staged_json is not None:
            replace_pairs.append((staged_json, beautified_dest))

        backups: dict[Path, Path | None] = {}
        attempted: list[Path] = []
        for _, target in replace_pairs:
            backup = temporary(target).with_name(target.name + ".before") if target.exists() else None
            if backup is not None:
                shutil.copy2(target, backup)
            backups[target] = backup

        committed = False
        try:
            for staged_path, target in replace_pairs:
                attempted.append(target)
                os.replace(staged_path, target)
            committed = True
        finally:
            if not committed:
                for target in reversed(attempted):
                    try:
                        backup_path = backups[target]
                        if backup_path is None:
                            target.unlink(missing_ok=True)
                        else:
                            os.replace(backup_path, target)
                    except OSError:
                        log_fn("ERROR", f"Could not restore output after interrupted publish: {target}")

    if staged_json is not None:
        transcript.path = str(beautified_dest)
    written_ass = [target for _, target in replace_pairs if target.suffix.lower() == ".ass"]
    if written_ass:
        record_exported_ass_files(project_dir, written_ass)
    if timing_marker is not None and beautified_dest.is_file():
        if admission_guard:
            admission_guard()
        atomic_write_json(timing_marker, {"key": timing_key, "sha256": file_sha256(beautified_dest)})
    return events


@logged_stage("metadata")
def translate_description(
    ctx: TranscriptContext,
    llm: LLMConfig,
    retriever: EmbeddingRetriever | None = None,
    glossary_path: str = "",
    ffmpeg_path: str | None = None,
) -> str:
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    read_chapters_fn = resolve_compat("read_original_chapters", read_original_chapters, _ORIG_READ_ORIGINAL_CHAPTERS)
    llm_once_fn = resolve_compat("llm_json_once", llm_json_once, _ORIG_LLM_JSON_ONCE)

    title, webpage_url, tags = read_metadata(ctx)
    metadata_header = read_metadata_header(ctx)
    desc_text = _read_text_file(ctx.desc) if os.path.isfile(ctx.desc) else ""
    try:
        chapters = read_chapters_fn(ctx.dir, ctx.base, ffmpeg_path)
    except (OSError, ValueError) as error:
        log_fn("WARNING", f"Warning: original chapter extraction failed: {error}")
        chapters = []
    if not desc_text.strip() and not title and not chapters:
        if metadata_header:
            atomic_write_text(ctx.target_desc, metadata_header)
        return ctx.target_desc
    effective_desc = strip_description_chapter_block(desc_text) if chapters else desc_text
    request_fields = {
        "title": title,
        "url": webpage_url,
        "description": effective_desc,
        "tags": tags,
    }
    if chapters:
        request_fields["chapters"] = [chapter.to_request() for chapter in chapters]
    if retriever is not None:
        query = "\n".join(
            part
            for part in [
                title,
                webpage_url,
                desc_text,
                " ".join(tags),
                "\n".join(chapter.title for chapter in chapters),
            ]
            if part
        ).strip()
        if query:
            retrieved = retriever.retrieve_texts([query], top_k=6)
            if retrieved:
                request_fields["retrieved_context"] = retrieved[0]
    request = LLMObjectRequest(request_fields)
    try:
        system_prompt = render_prompt_template(DESCRIPTION_TRANSLATE_PROMPT, ctx)
        glossary_context = load_glossary_prompt_context(glossary_path or ctx.glossary)
        if glossary_context:
            system_prompt += glossary_context
        if retriever is not None:
            system_prompt += "\n\n" + _RETRIEVED_CONTEXT_RULES
        response_obj = llm_once_fn(
            llm,
            system_prompt + "\n\n" + _JSON_FORMAT + "\n\n" + _JSON_OBJECT_FORMAT,
            request,
            temperature=0.3,
            raw_label="translate_description",
        )
        translated_title = str(response_obj.get("title", "")).strip()
        translated_desc = str(response_obj.get("description", "")).strip()
        translated_tags_raw = response_obj.get("tags", [])
        if isinstance(translated_tags_raw, list):
            translated_tags = [str(tag).strip() for tag in translated_tags_raw if str(tag).strip()]
        elif isinstance(translated_tags_raw, str):
            translated_tags = [tag.strip() for tag in re.split(r"[,，\n]+", translated_tags_raw) if tag.strip()]
        else:
            translated_tags = []
        chapter_output = translated_chapters(chapters, response_obj.get("chapters"))
    except Exception as e:
        log_fn("WARNING", f"Warning: description translation failed: {e}")
        return ctx.target_desc

    parts = []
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
    log_fn("INFO", f"Description: {ctx.target_desc}")
    return ctx.target_desc
