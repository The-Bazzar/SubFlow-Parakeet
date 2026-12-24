"""High-level orchestration for AI Harness semantic execution and recovery."""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from ..artifacts import file_sha256, read_json_object
from ..bilingual_translation import SPLIT_PROMPT_FALLBACK
from ..chapters import Chapter, read_original_chapters
from ..config import ProjectConfig, canonical_harness_provider, resolve_harness_provider, resolve_positive_int
from ..project_logging import log, logged_stage
from ..source_review import SourceUnit
from .adapter import HarnessAdapter, HarnessRuntimeInfo
from .antigravity import AntigravityAdapter
from .codex import CodexAdapter
from .deepseek import DeepSeekHarnessAdapter
from .arbiter import (
    ImportedHarnessBundle,
    import_verified_bundle,
    inspect_partial_bundle,
    prepare_skipped_knowledge_sentences,
    run_verify_bundle,
)
from .bundle import (
    BUNDLE_SCHEMA,
    DEFAULT_SENTENCE_PART_SIZE,
    JOB_MANIFEST_NAME,
    build_chapters_manifest,
    build_metadata_payload,
    compute_job_identity,
    prepare_job_bundle,
)


DEFAULT_HARNESS_TIMEOUT = 1800
MAX_REPAIR_ROUNDS = 2
MAX_STALL_RECOVERIES = 2


@dataclass(frozen=True)
class HarnessWorkflowOutcome:
    imported: ImportedHarnessBundle
    chapters: list[Chapter]
    job_dir: Path
    runtime: HarnessRuntimeInfo


def resolve_harness_adapter(config: ProjectConfig) -> HarnessAdapter:
    provider = resolve_harness_provider(config.values)
    if provider == "antigravity":
        return AntigravityAdapter()
    if provider in {"codex", "openai"}:
        return CodexAdapter()
    if provider in {"deepseek", "dsh"}:
        return DeepSeekHarnessAdapter()
    raise ValueError(
        f"Unsupported HARNESS_PROVIDER: {provider!r} (supported: antigravity, codex, deepseek)"
    )


def preflight_harness(config: ProjectConfig) -> HarnessRuntimeInfo:
    adapter = resolve_harness_adapter(config)
    return adapter.preflight(config)


def _initial_prompt(job_dir: Path) -> str:
    return (
        f"Read TASK.md in the current workspace ({job_dir.name}) and complete the entire subtitle translation "
        "semantic workflow autonomously. Strictly follow every style and anti-translationese rule in TASK.md "
        "and input/prompts/ (including translate_prompt.md, split_prompt.md, and proofread_prompt.md). "
        "Before running verify-bundle, complete the Phase 2.5 target-language read-through polish pass so "
        "subtitles sound genuinely idiomatic with natural word order (no stiff English clause-order inversion). "
        "Run the required local verification gates until verify-bundle returns ok:true, then immediately finish "
        "with a concise one-sentence summary (no file link lists)."
    )


def _candidate_mtime(job_dir: Path) -> float:
    out_dir = job_dir / "out"
    target = out_dir if out_dir.is_dir() else job_dir
    try:
        return target.stat().st_mtime
    except OSError:
        return 0.0


def _matching_job_candidates(
    *,
    project_dir: Path,
    source_json_path: Path,
    source_units: list[SourceUnit],
    source_lang_code: str,
    target_lang_code: str,
    mfa_enabled: bool,
    split_enabled: bool,
    skip_knowledge: bool,
    glossary_prompt: str,
    translate_prompt: str,
    split_prompt: str,
    proofread_prompt: str,
    metadata: dict[str, Any],
    chapters: list[Chapter],
    has_metadata: bool,
    existing_glossary_path: Path | None = None,
    reuse_glossary: bool = False,
    admission_guard: Callable[[], None] | None = None,
) -> list[Path]:
    """Return newest-first job directories matching exact input identity and source snapshots."""
    source_resolved = source_json_path.resolve()
    source_sha256 = file_sha256(source_resolved)
    identity = compute_job_identity(
        source_json_sha256=source_sha256,
        source_lang_code=source_lang_code,
        target_lang_code=target_lang_code,
        mfa_enabled=mfa_enabled,
        split_enabled=split_enabled,
        skip_knowledge=skip_knowledge,
        glossary_prompt=glossary_prompt,
        translate_prompt=translate_prompt,
        split_prompt=split_prompt,
        proofread_prompt=proofread_prompt,
    )
    identity_root = project_dir / ".asr_work" / "harness_jobs" / identity
    if not identity_root.is_dir():
        return []

    try:
        candidates = [entry for entry in identity_root.iterdir() if entry.is_dir()]
    except OSError:
        return []
    candidates.sort(key=lambda path: (_candidate_mtime(path), path.name), reverse=True)

    expected_units = [asdict(unit) for unit in source_units]
    expected_chapters = build_chapters_manifest(chapters)
    expected_metadata = build_metadata_payload(metadata, chapters)
    expected_glossary_sha = (
        file_sha256(existing_glossary_path)
        if (reuse_glossary and not skip_knowledge and existing_glossary_path and existing_glossary_path.is_file())
        else None
    )

    matched: list[Path] = []
    for candidate in candidates:
        if admission_guard:
            admission_guard()
        manifest_path = candidate / JOB_MANIFEST_NAME
        if not manifest_path.is_file():
            continue
        try:
            manifest = read_json_object(manifest_path)
            cand_source = Path(str(manifest.get("source_json_path") or "")).resolve()
            cand_metadata = read_json_object(candidate / "input" / "metadata.json")
        except (OSError, ValueError):
            continue

        if (
            manifest.get("schema_version") != BUNDLE_SCHEMA
            or manifest.get("job_identity") != identity
            or manifest.get("source_json_sha256") != source_sha256
            or cand_source != source_resolved
            or bool(manifest.get("has_metadata")) != bool(has_metadata)
            or manifest.get("chapters") != expected_chapters
            or manifest.get("source_units") != expected_units
            or cand_metadata != expected_metadata
        ):
            continue

        if expected_glossary_sha is not None:
            cand_glossary = candidate / "out" / "glossary.md"
            try:
                if not cand_glossary.is_file() or file_sha256(cand_glossary) != expected_glossary_sha:
                    continue
            except OSError:
                continue

        matched.append(candidate.resolve())
    return matched


def find_verified_job_bundle(
    *,
    project_dir: Path,
    source_json_path: Path,
    source_units: list[SourceUnit],
    source_lang_code: str,
    target_lang_code: str,
    mfa_enabled: bool,
    split_enabled: bool,
    skip_knowledge: bool,
    glossary_prompt: str,
    translate_prompt: str,
    split_prompt: str,
    proofread_prompt: str,
    metadata: dict[str, Any],
    chapters: list[Chapter],
    has_metadata: bool,
    existing_glossary_path: Path | None = None,
    reuse_glossary: bool = False,
    admission_guard: Callable[[], None] | None = None,
) -> tuple[Path, dict[str, Any]] | None:
    """Return the newest existing harness job bundle matching these exact inputs and passing verify-bundle."""
    for candidate in _matching_job_candidates(
        project_dir=project_dir,
        source_json_path=source_json_path,
        source_units=source_units,
        source_lang_code=source_lang_code,
        target_lang_code=target_lang_code,
        mfa_enabled=mfa_enabled,
        split_enabled=split_enabled,
        skip_knowledge=skip_knowledge,
        glossary_prompt=glossary_prompt,
        translate_prompt=translate_prompt,
        split_prompt=split_prompt,
        proofread_prompt=proofread_prompt,
        metadata=metadata,
        chapters=chapters,
        has_metadata=has_metadata,
        existing_glossary_path=existing_glossary_path,
        reuse_glossary=reuse_glossary,
        admission_guard=admission_guard,
    ):
        report = run_verify_bundle(candidate)
        if report.get("ok"):
            return candidate, report
    return None


def find_resumable_job_bundle(
    *,
    project_dir: Path,
    source_json_path: Path,
    source_units: list[SourceUnit],
    source_lang_code: str,
    target_lang_code: str,
    mfa_enabled: bool,
    split_enabled: bool,
    skip_knowledge: bool,
    glossary_prompt: str,
    translate_prompt: str,
    split_prompt: str,
    proofread_prompt: str,
    metadata: dict[str, Any],
    chapters: list[Chapter],
    has_metadata: bool,
    existing_glossary_path: Path | None = None,
    reuse_glossary: bool = False,
    provider: str | None = None,
    admission_guard: Callable[[], None] | None = None,
) -> tuple[Path, dict[str, Any]] | None:
    """Return the newest incomplete harness job bundle with committed review, validated parts, or resumable Phase 1 session."""
    target_provider = canonical_harness_provider(provider) if provider else ""
    best: tuple[int, int, Path, dict[str, Any]] | None = None
    for rank, candidate in enumerate(
        _matching_job_candidates(
            project_dir=project_dir,
            source_json_path=source_json_path,
            source_units=source_units,
            source_lang_code=source_lang_code,
            target_lang_code=target_lang_code,
            mfa_enabled=mfa_enabled,
            split_enabled=split_enabled,
            skip_knowledge=skip_knowledge,
            glossary_prompt=glossary_prompt,
            translate_prompt=translate_prompt,
            split_prompt=split_prompt,
            proofread_prompt=proofread_prompt,
            metadata=metadata,
            chapters=chapters,
            has_metadata=has_metadata,
            existing_glossary_path=existing_glossary_path,
            reuse_glossary=reuse_glossary,
            admission_guard=admission_guard,
        )
    ):
        info = inspect_partial_bundle(candidate)
        if not info.get("resumable"):
            continue
        has_deliverable_progress = (
            bool(info.get("review_committed"))
            or bool(info.get("completed_parts"))
            or (has_metadata and bool(info.get("metadata_ok")))
        )
        if not has_deliverable_progress:
            # Phase 1 session-only resume requires matching provider and a saved conversation_id.
            sess = info.get("session") or {}
            sess_prov = canonical_harness_provider(str(sess.get("provider") or ""))
            if not sess.get("conversation_id") or (target_provider and sess_prov != target_provider):
                continue
            score = 1
        else:
            score = (
                2
                + len(info.get("completed_parts") or []) * 10
                + (5 if info.get("review_committed") else 0)
                + (1 if info.get("metadata_ok") else 0)
            )
        if best is None or score > best[0] or (score == best[0] and rank < best[1]):
            best = (score, rank, candidate, info)
    if best is None:
        return None
    return best[2], best[3]


def _phase1_resume_prompt(job_dir: Path) -> str:
    return (
        f"RESUME interrupted session in workspace ({job_dir.name}). "
        "Your previous connection was interrupted before Phase 1 finished. "
        "Do NOT repeat web searches you already completed — continue directly from your research to write "
        "out/glossary.md and out/source_review.json, run commit-review, then complete Phase 2, Phase 2.5, "
        "and verify-bundle until ok:true."
    )


def _stall_resume_prompt(job_dir: Path, partial_info: dict[str, Any]) -> str:
    if partial_info.get("review_committed") or partial_info.get("completed_parts"):
        return _resume_prompt(job_dir, partial_info)
    return _phase1_resume_prompt(job_dir)


def _resume_prompt(job_dir: Path, resume_info: dict[str, Any]) -> str:
    completed = resume_info.get("completed_parts") or []
    pending = resume_info.get("pending_parts") or []
    lines = [
        f"Read TASK.md in the current workspace ({job_dir.name}) and RESUME this partially completed subtitle translation job.",
        "Do NOT redo already completed deliverables:",
    ]
    if resume_info.get("review_committed"):
        lines.append("- Phase 1 (out/glossary.md, out/source_review.json, commit-review) is already committed and verified; keep it intact.")
    if completed:
        lines.append(f"- Already verified subtitle part files ({len(completed)}/{resume_info.get('total_parts', len(completed) + len(pending))}): {', '.join(completed)} — do NOT re-translate them.")
    if pending:
        lines.append(f"- Complete the remaining missing/incomplete subtitle part files: {', '.join(pending)}.")
    if not resume_info.get("metadata_ok"):
        lines.append("- Write/fix out/metadata.json as required by TASK.md.")
    lines.append(
        "After completing the remaining parts, run a Phase 2.5 read-through polish pass on the newly completed parts "
        "(keeping glossary terms and style consistent with completed parts, fixing any English display issues via display_source_parts), "
        "run verify-bundle until it returns ok:true, and immediately finish with a concise one-sentence summary."
    )
    return "\n".join(lines)


def _repair_prompt(report: dict[str, Any]) -> str:
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    return (
        "Local verification failed for the deliverables in out/. "
        "Fix all reported issues inside out/ (re-running commit-review first if glossary or source_review changed), "
        "re-run verify-bundle until it returns ok:true, and then finish.\n\n"
        f"Verification report:\n{payload}"
    )


@logged_stage("harness")
def run_harness_semantic_workflow(
    source: Any,
    ctx: Any,
    config: ProjectConfig,
    *,
    mfa_enabled: bool,
    split_enabled: bool,
    skip_knowledge: bool,
    reuse_glossary: bool = False,
    reuse_verified_bundle: bool = False,
    ffmpeg_path: str | None = None,
    video_path: str | Path | None = None,
    admission_guard: Callable[[], None] | None = None,
) -> HarnessWorkflowOutcome:
    """Delegate the remote semantic workflow to the configured AI Harness and verify deliverables."""
    import translate_srt as t

    if admission_guard:
        admission_guard()
    adapter = resolve_harness_adapter(config)
    runtime = adapter.preflight(config)
    adapter_identity = adapter.identity(config, runtime)

    timeout_seconds = float(resolve_positive_int(config.values, "HARNESS_TIMEOUT", DEFAULT_HARNESS_TIMEOUT))
    part_size = resolve_positive_int(config.values, "HARNESS_SENTENCE_PART_SIZE", DEFAULT_SENTENCE_PART_SIZE)
    raw_quota = (config.get("HARNESS_MAX_INSPECT_FRAMES", "24") or "24").strip()
    max_inspect_frames = int(raw_quota) if raw_quota.isdigit() else 24
    bound_video = Path(video_path) if video_path else None

    title, webpage_url, tags = t.read_metadata(ctx)
    desc_text = t._read_text_file(ctx.desc) if os.path.isfile(ctx.desc) else ""
    try:
        chapters = read_original_chapters(ctx.dir, ctx.base, ffmpeg_path)
    except (OSError, ValueError) as error:
        log("WARNING", f"Warning: original chapter extraction failed: {error}")
        chapters = []

    asr_provider = str(source.raw.get("_asr_provider") or "whisperx")
    units = [
        SourceUnit(
            id=seg.index,
            text=seg.text,
            start=float(seg.start),
            end=float(seg.end),
            source_id=f"{asr_provider}:{seg.index}",
        )
        for seg in source.segments
    ]

    glossary_prompt = t.render_prompt_template(
        t.load_prompt("glossary_prompt", t._GLOSSARY_PROMPT_FALLBACK), ctx
    )
    translate_prompt = t.render_prompt_template(
        t.load_prompt("translate_prompt", t._TRANSLATE_PROMPT_FALLBACK), ctx
    )
    split_prompt = t.render_prompt_template(
        t.load_prompt("split_prompt", SPLIT_PROMPT_FALLBACK), ctx
    )
    proofread_prompt = t.render_prompt_template(
        t.load_prompt("proofread_prompt", t._PROOFREAD_PROMPT_FALLBACK), ctx
    )

    metadata_dict = {
        "title": title,
        "url": webpage_url,
        "description": desc_text,
        "tags": tags,
    }
    has_metadata = os.path.isfile(ctx.desc) or bool(chapters)
    existing_glossary_path = Path(ctx.glossary) if os.path.isfile(ctx.glossary) else None

    if reuse_verified_bundle:
        reused = find_verified_job_bundle(
            project_dir=Path(ctx.dir),
            source_json_path=Path(source.path),
            source_units=units,
            source_lang_code=ctx.source_lang_code,
            target_lang_code=ctx.target_lang_code,
            mfa_enabled=mfa_enabled,
            split_enabled=split_enabled,
            skip_knowledge=skip_knowledge,
            glossary_prompt=glossary_prompt,
            translate_prompt=translate_prompt,
            split_prompt=split_prompt,
            proofread_prompt=proofread_prompt,
            metadata=metadata_dict,
            chapters=chapters,
            has_metadata=has_metadata,
            existing_glossary_path=existing_glossary_path,
            reuse_glossary=reuse_glossary,
            admission_guard=admission_guard,
        )
        if reused is not None:
            reused_job_dir, reused_report = reused
            log(
                "INFO",
                f"Reusing verified harness bundle job={reused_job_dir.name} "
                f"(sentences={reused_report.get('sentence_count', 0)}, "
                f"events={reused_report.get('event_count', 0)})",
            )
            imported = import_verified_bundle(
                reused_job_dir,
                source,
                ctx,
                adapter_identity,
                admission_guard=admission_guard,
            )
            return HarnessWorkflowOutcome(
                imported=imported,
                chapters=chapters,
                job_dir=reused_job_dir,
                runtime=runtime,
            )

    resumed_info: dict[str, Any] | None = None
    job_dir: Path | None = None
    if reuse_verified_bundle:
        resumed = find_resumable_job_bundle(
            project_dir=Path(ctx.dir),
            source_json_path=Path(source.path),
            source_units=units,
            source_lang_code=ctx.source_lang_code,
            target_lang_code=ctx.target_lang_code,
            mfa_enabled=mfa_enabled,
            split_enabled=split_enabled,
            skip_knowledge=skip_knowledge,
            glossary_prompt=glossary_prompt,
            translate_prompt=translate_prompt,
            split_prompt=split_prompt,
            proofread_prompt=proofread_prompt,
            metadata=metadata_dict,
            chapters=chapters,
            has_metadata=has_metadata,
            existing_glossary_path=existing_glossary_path,
            reuse_glossary=reuse_glossary,
            provider=runtime.provider,
            admission_guard=admission_guard,
        )
        if resumed is not None:
            job_dir, resumed_info = resumed
            if resumed_info.get("phase1_resumable") and not resumed_info.get("review_committed"):
                sess = resumed_info.get("session") or {}
                sid = str(sess.get("conversation_id") or "")
                log(
                    "INFO",
                    f"Resuming interrupted Phase 1 harness session job={job_dir.name} "
                    f"provider={runtime.provider} session={sid[:8] or '-'}",
                )
            else:
                log(
                    "INFO",
                    f"Resuming partial harness bundle job={job_dir.name} "
                    f"(review_committed={resumed_info.get('review_committed', False)}, "
                    f"completed_parts={len(resumed_info.get('completed_parts') or [])}/{resumed_info.get('total_parts', 0)}, "
                    f"metadata_ok={resumed_info.get('metadata_ok', False)})",
                )

    if job_dir is None:
        job_dir = prepare_job_bundle(
            project_dir=Path(ctx.dir),
            source_json_path=Path(source.path),
            source_units=units,
            source_lang_code=ctx.source_lang_code,
            target_lang_code=ctx.target_lang_code,
            source_lang_name=ctx.source_lang,
            target_lang_name=ctx.target_lang,
            mfa_enabled=mfa_enabled,
            split_enabled=split_enabled,
            skip_knowledge=skip_knowledge,
            glossary_prompt=glossary_prompt,
            translate_prompt=translate_prompt,
            split_prompt=split_prompt,
            proofread_prompt=proofread_prompt,
            metadata=metadata_dict,
            chapters=chapters,
            has_metadata=has_metadata,
            sentence_part_size=part_size,
            existing_glossary_path=existing_glossary_path,
            reuse_glossary=reuse_glossary,
            video_path=bound_video if (bound_video and bound_video.is_file()) else None,
            ffmpeg_executable=ffmpeg_path or "ffmpeg",
            max_inspect_frames=max_inspect_frames,
        )
        if skip_knowledge:
            prepare_skipped_knowledge_sentences(job_dir)

    log(
        "INFO",
        f"Launching harness provider={runtime.provider} version={runtime.version} "
        f"model={runtime.model or 'default'} units={len(units)} job={job_dir.name}",
    )

    deadline = time.monotonic() + timeout_seconds
    conversation_id: str | None = None
    resume_on_next_call = False
    phase1_session_fallback_available = False
    if resumed_info is not None:
        if resumed_info.get("phase1_resumable") and not resumed_info.get("review_committed"):
            sess = resumed_info.get("session") or {}
            saved_cid = str(sess.get("conversation_id") or "").strip()
            if saved_cid:
                conversation_id = saved_cid
                resume_on_next_call = True
                phase1_session_fallback_available = True
                prompt = _phase1_resume_prompt(job_dir)
            else:
                prompt = _initial_prompt(job_dir)
        else:
            prompt = _resume_prompt(job_dir, resumed_info)
    else:
        prompt = _initial_prompt(job_dir)

    last_report: dict[str, Any] = {}
    repair_rounds_used = 0
    stall_recoveries_used = 0

    while True:
        if admission_guard:
            admission_guard()
        remaining = deadline - time.monotonic()
        if remaining <= 1.0:
            raise TimeoutError("harness semantic workflow exceeded HARNESS_TIMEOUT")

        used_resume_id = conversation_id if resume_on_next_call else None
        run_result = adapter.run_job(
            job_dir,
            prompt,
            config,
            resume_conversation_id=used_resume_id,
            timeout_seconds=remaining,
            admission_guard=admission_guard,
        )
        if run_result.conversation_id:
            conversation_id = run_result.conversation_id

        last_report = run_verify_bundle(job_dir)
        if last_report.get("ok"):
            if run_result.timed_out or run_result.stalled:
                log(
                    "WARNING",
                    f"Harness process stopped after producing a verified bundle "
                    f"(sentences={last_report.get('sentence_count', 0)}, "
                    f"events={last_report.get('event_count', 0)}); accepting verified deliverables",
                )
            break

        if run_result.timed_out:
            raise TimeoutError("harness process timed out")

        if run_result.stalled:
            stall_recoveries_used += 1
            if stall_recoveries_used > MAX_STALL_RECOVERIES:
                raise TimeoutError("harness process stalled repeatedly without progress")
            partial = inspect_partial_bundle(job_dir)
            prompt = _stall_resume_prompt(job_dir, partial)
            # For Phase 2+ completed parts, a fresh session on remaining parts keeps context clean;
            # for Phase 1 stalls, resume the existing conversation_id to preserve completed web research.
            resume_on_next_call = bool(conversation_id and not partial.get("review_committed"))
            log(
                "WARNING",
                f"[Watchdog] 检测到网络假死/长时间无响应，自动续跑 ({stall_recoveries_used}/{MAX_STALL_RECOVERIES}) "
                f"(mode={'resume-session' if resume_on_next_call else 'fresh-from-checkpoint'})",
            )
            continue

        # If a cross-run Phase 1 --resume failed (e.g. expired remote session), fall back cleanly to a fresh session once.
        if phase1_session_fallback_available and used_resume_id and run_result.exit_code != 0:
            phase1_session_fallback_available = False
            partial = inspect_partial_bundle(job_dir)
            if not partial.get("review_committed") and not partial.get("completed_parts"):
                log(
                    "WARNING",
                    f"Resuming previous Phase 1 session ({used_resume_id[:8]}) failed (exit={run_result.exit_code}); "
                    "starting a fresh session in the same workspace",
                )
                conversation_id = None
                resume_on_next_call = False
                prompt = _initial_prompt(job_dir)
                continue
        phase1_session_fallback_available = False

        summary = "; ".join(err.get("message", str(err)) for err in last_report.get("errors", [])[:5])
        log(
            "WARNING",
            f"Harness verification attempt {repair_rounds_used + 1}/{1 + MAX_REPAIR_ROUNDS} failed: "
            f"exit={run_result.exit_code} errors={last_report.get('error_count', 0)} ({summary})",
        )
        if repair_rounds_used >= MAX_REPAIR_ROUNDS or not conversation_id:
            detail = run_result.stderr_tail or summary
            raise ValueError(f"harness semantic workflow failed verification: {detail}")
        repair_rounds_used += 1
        resume_on_next_call = True
        prompt = _repair_prompt(last_report)

    imported = import_verified_bundle(
        job_dir,
        source,
        ctx,
        adapter_identity,
        admission_guard=admission_guard,
    )
    return HarnessWorkflowOutcome(
        imported=imported,
        chapters=chapters,
        job_dir=job_dir,
        runtime=runtime,
    )
