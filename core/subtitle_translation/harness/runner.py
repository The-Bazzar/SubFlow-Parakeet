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
from .bundle_import import ImportedHarnessBundle, import_verified_bundle
from .bundle_verify import extract_part_tail_context, inspect_partial_bundle, run_verify_bundle
from .review_gate import prepare_skipped_knowledge_sentences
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
DEFAULT_SESSION_BATCH_PARTS = 5
MIN_STAGED_SESSION_UNITS = 60
MAX_REPAIR_ROUNDS = 2
MAX_STALL_RECOVERIES = 2


def _parse_bool_flag(raw: Any, *, default: bool = False) -> bool:
    if raw is None:
        return default
    text = str(raw).strip().lower()
    if not text:
        return default
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


def _should_use_staged_sessions(config: ProjectConfig, unit_count: int) -> bool:
    raw = (config.get("HARNESS_STAGED_SESSIONS", "auto") or "auto").strip().lower()
    if raw in {"0", "false", "no", "off"}:
        return False
    if raw in {"1", "true", "yes", "on"}:
        return True
    return unit_count >= MIN_STAGED_SESSION_UNITS


def _format_part_range(part_nums: list[int]) -> str:
    if not part_nums:
        return ""
    ordered = sorted(set(part_nums))
    if ordered == list(range(ordered[0], ordered[-1] + 1)):
        return f"{ordered[0]}" if len(ordered) == 1 else f"{ordered[0]}-{ordered[-1]}"
    return ",".join(str(n) for n in ordered)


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


def _initial_prompt(job_dir: Path, *, proofread_enabled: bool = True) -> str:
    polish_note = (
        "Before running verify-bundle, complete the Phase 2.5 standalone target-language read-through polish pass "
        "so subtitles sound genuinely idiomatic with natural word order (no stiff English clause-order inversion). "
        if proofread_enabled
        else "Self-check each part as you write it so it is publication-ready on the first write (do NOT blindly re-read "
        "or rewrite every completed part); run verify-bundle directly and fix only reported errors/quality_warnings or "
        "genuinely awkward lines. "
    )
    return (
        f"Read TASK.md in the current workspace ({job_dir.name}) and complete the entire subtitle translation "
        "semantic workflow autonomously. Strictly follow every style, compact JSON, and anti-translationese rule in "
        "TASK.md and input/prompts/. "
        f"{polish_note}"
        "Run the required local verification gates until verify-bundle returns ok:true, then immediately finish "
        "with a concise one-sentence summary (no file link lists)."
    )


def _phase1_only_prompt(job_dir: Path) -> str:
    return (
        f"Read TASK.md in the current workspace ({job_dir.name}) and execute ONLY Phase 1 "
        "(Research, Glossary, Source Review, and commit-review). "
        "Batch related terms into concise web searches (typically 4–10 targeted queries), write out/glossary.md and "
        "out/source_review.json, and run commit-review until ok:true (resolving genuine source_lint_warnings). "
        "STOP immediately once commit-review succeeds — do NOT start Phase 2 translation in this session "
        "(Phase 2 will run in fresh clean sessions without raw web-search history). "
        "Finish with a concise one-sentence Phase 1 summary."
    )


def _phase2_batch_prompt(
    job_dir: Path,
    *,
    batch_parts: list[tuple[int, str, str]],
    part_range_spec: str,
    total_parts: int,
    is_final_batch: bool,
    needs_metadata: bool,
    proofread_enabled: bool,
    tail_context: list[dict[str, Any]],
) -> str:
    input_files = ", ".join(inp for _, _, inp in batch_parts)
    output_files = ", ".join(out for _, out, _ in batch_parts)
    lines = [
        f"Read TASK.md in the current workspace ({job_dir.name}) and execute ONLY this Phase 2 translation batch "
        f"(parts {part_range_spec} of {total_parts}).",
        "Phase 1 (out/glossary.md, out/source_review.json, commit-review) is ALREADY committed and frozen — do NOT redo Phase 1 or modify out/glossary.md / out/source_review.json.",
        "First read input/prompts/translate_prompt.md, input/prompts/split_prompt.md, and out/glossary.md so every style, compact JSON, bilingual length, Pangu-spacing, and terminology rule is fresh at the top of your context.",
        f"- Assigned input files: {input_files}",
        f"- Assigned output files to write: {output_files}",
        "- Do NOT translate or rewrite parts outside this batch.",
        "- Use the compact zero-redundancy JSON format in TASK.md (unsplit cues: {\"id\":N,\"zh\":\"...\"}; split cues: {\"id\":N,\"source_parts\":[...],\"target_parts\":[...]} without redundant \"zh\"; minimal whitespace).",
    ]
    if tail_context:
        lines.append("")
        lines.append("Recent translated context from the immediately preceding part (read-only, for tone/pronoun/callback continuity):")
        for item in tail_context:
            src_piece = f"EN: {item['source']} -> " if item.get("source") else ""
            lines.append(f"  #{item['id']}: {src_piece}{item['translation']}")
        lines.append("")
    if needs_metadata and is_final_batch:
        lines.append("- Also translate input/metadata.json into out/metadata.json as specified in TASK.md.")
    if proofread_enabled:
        lines.append(
            "- Before running verify-bundle, read input/prompts/proofread_prompt.md and polish ONLY this batch's output files."
        )
    else:
        lines.append(
            "- Self-check each assigned part as you write it so it is publication-ready on the first write; do NOT blindly re-read or rewrite clean files."
        )
    if is_final_batch:
        lines.append(
            "- Run the full verify-bundle command from TASK.md until it returns ok:true (fixing any reported errors or quality_warnings), then finish with a concise one-sentence summary."
        )
    else:
        lines.append(
            f"- Run the batch verification command by appending `--parts {part_range_spec}` to the verify-bundle command in TASK.md "
            f"(i.e. `... verify-bundle --job-dir \"{job_dir}\" --parts {part_range_spec}`) until ok:true (fixing any reported errors or quality_warnings in this batch), "
            "then STOP immediately with a concise one-sentence summary."
        )
    return "\n".join(lines)


def _metadata_only_prompt(job_dir: Path) -> str:
    return (
        f"Read TASK.md in the current workspace ({job_dir.name}). All subtitle parts are already completed and verified. "
        "Read out/glossary.md and input/metadata.json, write out/metadata.json, run the full verify-bundle command "
        "until ok:true, and finish with a concise one-sentence summary."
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


def _phase1_resume_prompt(job_dir: Path, *, staged: bool = False) -> str:
    if staged:
        return (
            f"RESUME interrupted Phase 1 session in workspace ({job_dir.name}). "
            "Your previous connection was interrupted before Phase 1 finished. "
            "Do NOT repeat web searches you already completed — continue directly from your research to write "
            "out/glossary.md and out/source_review.json, run commit-review until ok:true, and then STOP immediately "
            "(Phase 2 will run in separate fresh sessions)."
        )
    return (
        f"RESUME interrupted session in workspace ({job_dir.name}). "
        "Your previous connection was interrupted before Phase 1 finished. "
        "Do NOT repeat web searches you already completed — continue directly from your research to write "
        "out/glossary.md and out/source_review.json, run commit-review, then complete Phase 2, Phase 2.5, "
        "and verify-bundle until ok:true."
    )


def _stall_resume_prompt(job_dir: Path, partial_info: dict[str, Any], *, proofread_enabled: bool = True) -> str:
    if partial_info.get("review_committed") or partial_info.get("completed_parts"):
        return _resume_prompt(job_dir, partial_info, proofread_enabled=proofread_enabled)
    return _phase1_resume_prompt(job_dir)


def _resume_prompt(job_dir: Path, resume_info: dict[str, Any], *, proofread_enabled: bool = True) -> str:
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
    if proofread_enabled:
        lines.append(
            "After completing the remaining parts, run a Phase 2.5 read-through polish pass on the newly completed parts "
            "(keeping glossary terms and style consistent with completed parts, fixing any English display issues via display_source / display_source_parts), "
            "run verify-bundle until it returns ok:true, and immediately finish with a concise one-sentence summary."
        )
    else:
        lines.append(
            "Self-check the newly completed parts as you write them (do NOT blindly rewrite clean files), "
            "run verify-bundle until it returns ok:true (fixing any reported errors or quality_warnings), "
            "and immediately finish with a concise one-sentence summary."
        )
    return "\n".join(lines)


def _repair_prompt(report: dict[str, Any], *, parts_spec: str | None = None) -> str:
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    verify_hint = (
        f"re-run verify-bundle with `--parts {parts_spec}` until it returns ok:true"
        if parts_spec
        else "re-run verify-bundle until it returns ok:true"
    )
    return (
        "Local verification failed for the deliverables in out/. "
        "Fix all reported issues inside out/ (re-running commit-review first if glossary or source_review changed), "
        f"{verify_hint}, and then finish.\n\n"
        f"Verification report:\n{payload}"
    )


def _run_staged_harness_sessions(
    *,
    adapter: HarnessAdapter,
    job_dir: Path,
    config: ProjectConfig,
    deadline: float,
    skip_knowledge: bool,
    has_metadata: bool,
    proofread_enabled: bool,
    batch_parts: int,
    resumed_info: dict[str, Any] | None,
    admission_guard: Callable[[], None] | None,
) -> dict[str, Any]:
    """Run Phase 1 in an isolated session, then Phase 2 in clean rolling part batches."""
    partial = inspect_partial_bundle(job_dir)
    if not skip_knowledge and not partial.get("review_committed"):
        log("INFO", f"Staged harness Stage 1 (Phase 1 research & source review) starting job={job_dir.name}")
        conversation_id: str | None = None
        resume_on_next_call = False
        phase1_fallback_available = False
        if resumed_info and resumed_info.get("phase1_resumable") and not resumed_info.get("review_committed"):
            saved_cid = str((resumed_info.get("session") or {}).get("conversation_id") or "").strip()
            if saved_cid:
                conversation_id = saved_cid
                resume_on_next_call = True
                phase1_fallback_available = True
                prompt = _phase1_resume_prompt(job_dir, staged=True)
            else:
                prompt = _phase1_only_prompt(job_dir)
        else:
            prompt = _phase1_only_prompt(job_dir)

        repair_rounds = 0
        stall_recoveries = 0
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

            # Defensive fast-path: if the agent already finished the entire verified bundle in Stage 1, accept it.
            full_report = run_verify_bundle(job_dir)
            if full_report.get("ok"):
                return full_report

            partial = inspect_partial_bundle(job_dir)
            if partial.get("review_committed"):
                log(
                    "INFO",
                    f"Stage 1 committed (parts={partial.get('total_parts', 0)}); "
                    "clearing Phase 1 search history and switching to clean Stage 2 sessions",
                )
                break

            if run_result.timed_out:
                raise TimeoutError("harness process timed out during Phase 1")

            if run_result.stalled:
                stall_recoveries += 1
                if stall_recoveries > MAX_STALL_RECOVERIES:
                    raise TimeoutError("harness process stalled repeatedly during Phase 1")
                resume_on_next_call = bool(conversation_id)
                prompt = _phase1_resume_prompt(job_dir, staged=True)
                log(
                    "WARNING",
                    f"[Watchdog] Phase 1 检测到网络假死/长时间无响应，自动续跑 ({stall_recoveries}/{MAX_STALL_RECOVERIES})",
                )
                continue

            if phase1_fallback_available and used_resume_id and run_result.exit_code != 0:
                phase1_fallback_available = False
                log(
                    "WARNING",
                    f"Resuming previous Phase 1 session ({used_resume_id[:8]}) failed (exit={run_result.exit_code}); "
                    "starting a fresh Phase 1 session",
                )
                conversation_id = None
                resume_on_next_call = False
                prompt = _phase1_only_prompt(job_dir)
                continue
            phase1_fallback_available = False

            if repair_rounds >= MAX_REPAIR_ROUNDS or not conversation_id:
                detail = run_result.stderr_tail or "commit-review did not complete in Stage 1"
                raise ValueError(f"harness Stage 1 failed before commit-review: {detail}")
            repair_rounds += 1
            resume_on_next_call = True
            prompt = (
                "Stage 1 is incomplete: commit-review has not yet succeeded and generated work/review_state.json. "
                "Finish writing out/glossary.md and out/source_review.json, run commit-review until ok:true, then stop."
            )

    # Check if full bundle is already verified (e.g. skip_knowledge + cached outputs or agent finished early)
    full_report = run_verify_bundle(job_dir)
    if full_report.get("ok"):
        return full_report

    state = read_json_object(job_dir / "work" / "review_state.json")
    all_parts = state.get("parts") or []
    partial = inspect_partial_bundle(job_dir)
    pending_set = set(partial.get("pending_parts") or [])
    part_by_num: dict[int, dict[str, Any]] = {}
    pending_tuples: list[tuple[int, str, str]] = []
    for pos, part_info in enumerate(all_parts, start=1):
        part_num = int(part_info.get("part_index") or pos)
        out_rel = str(part_info.get("output_file") or "")
        in_rel = str(part_info.get("input_file") or "")
        part_by_num[part_num] = part_info
        if out_rel in pending_set:
            pending_tuples.append((part_num, out_rel, in_rel))

    if not pending_tuples:
        # All subtitle parts are already valid; only metadata or final verification remains.
        batches: list[list[tuple[int, str, str]]] = [[]]
    else:
        step = max(1, int(batch_parts))
        batches = [pending_tuples[i : i + step] for i in range(0, len(pending_tuples), step)]

    total_batches = len(batches)
    for batch_idx, chunk in enumerate(batches, start=1):
        is_final_batch = batch_idx == total_batches
        current_chunk = list(chunk)
        batch_range = _format_part_range([p[0] for p in current_chunk])

        if not current_chunk:
            prompt = _metadata_only_prompt(job_dir)
            log("INFO", f"Staged harness Stage 2 metadata finalization session job={job_dir.name}")
        else:
            first_part_num = current_chunk[0][0]
            tail_context: list[dict[str, Any]] = []
            if first_part_num > 1 and (first_part_num - 1) in part_by_num:
                prev_out = str(part_by_num[first_part_num - 1].get("output_file") or "")
                tail_context = extract_part_tail_context(job_dir, prev_out, max_items=6)
            latest_partial = inspect_partial_bundle(job_dir)
            prompt = _phase2_batch_prompt(
                job_dir,
                batch_parts=current_chunk,
                part_range_spec=batch_range,
                total_parts=len(all_parts),
                is_final_batch=is_final_batch,
                needs_metadata=has_metadata and not latest_partial.get("metadata_ok"),
                proofread_enabled=proofread_enabled,
                tail_context=tail_context,
            )
            log(
                "INFO",
                f"Staged harness Stage 2 batch {batch_idx}/{total_batches} (parts={batch_range}/{len(all_parts)}, "
                f"fresh_session=true, tail_ctx={len(tail_context)}, proofread={'full' if proofread_enabled else 'targeted'})",
            )

        conversation_id = None
        resume_on_next_call = False
        repair_rounds = 0
        stall_recoveries = 0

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

            if is_final_batch:
                report = run_verify_bundle(job_dir)
            else:
                report = run_verify_bundle(job_dir, parts=batch_range)

            if report.get("ok"):
                if run_result.timed_out or run_result.stalled:
                    log(
                        "WARNING",
                        f"Stage 2 batch {batch_idx}/{total_batches} stopped after passing verification; accepting deliverables",
                    )
                else:
                    log(
                        "INFO",
                        f"Stage 2 batch {batch_idx}/{total_batches} verified "
                        f"(parts={batch_range or 'final'}, sentences={report.get('sentence_count', 0)}, "
                        f"events={report.get('event_count', 0)})",
                    )
                if is_final_batch:
                    return report
                break

            if run_result.timed_out:
                raise TimeoutError("harness process timed out")

            if run_result.stalled:
                stall_recoveries += 1
                if stall_recoveries > MAX_STALL_RECOVERIES:
                    raise TimeoutError("harness process stalled repeatedly without progress")
                # Start a fresh session covering only the parts in this batch that are still pending.
                latest_partial = inspect_partial_bundle(job_dir)
                still_pending = set(latest_partial.get("pending_parts") or [])
                remaining_chunk = [item for item in current_chunk if item[1] in still_pending]
                if remaining_chunk:
                    current_chunk = remaining_chunk
                    batch_range = _format_part_range([p[0] for p in current_chunk])
                    first_num = current_chunk[0][0]
                    tail_ctx = (
                        extract_part_tail_context(job_dir, str(part_by_num[first_num - 1].get("output_file") or ""), max_items=6)
                        if first_num > 1 and (first_num - 1) in part_by_num
                        else []
                    )
                    prompt = _phase2_batch_prompt(
                        job_dir,
                        batch_parts=current_chunk,
                        part_range_spec=batch_range,
                        total_parts=len(all_parts),
                        is_final_batch=is_final_batch,
                        needs_metadata=has_metadata and not latest_partial.get("metadata_ok"),
                        proofread_enabled=proofread_enabled,
                        tail_context=tail_ctx,
                    )
                else:
                    prompt = _metadata_only_prompt(job_dir)
                conversation_id = None
                resume_on_next_call = False
                log(
                    "WARNING",
                    f"[Watchdog] Stage 2 批次 {batch_idx}/{total_batches} 检测到网络假死，开启干净会话续跑 "
                    f"({stall_recoveries}/{MAX_STALL_RECOVERIES}, remaining_parts={batch_range or 'metadata'})",
                )
                continue

            summary = "; ".join(err.get("message", str(err)) for err in report.get("errors", [])[:5])
            log(
                "WARNING",
                f"Stage 2 batch {batch_idx}/{total_batches} verification attempt {repair_rounds + 1}/{1 + MAX_REPAIR_ROUNDS} failed: "
                f"exit={run_result.exit_code} errors={report.get('error_count', 0)} ({summary})",
            )
            if repair_rounds >= MAX_REPAIR_ROUNDS or not conversation_id:
                detail = run_result.stderr_tail or summary
                raise ValueError(f"harness semantic workflow failed verification: {detail}")
            repair_rounds += 1
            resume_on_next_call = True
            prompt = _repair_prompt(report, parts_spec=None if is_final_batch else batch_range)

    final_report = run_verify_bundle(job_dir)
    if not final_report.get("ok"):
        summary = "; ".join(err.get("message", str(err)) for err in final_report.get("errors", [])[:5])
        raise ValueError(f"harness semantic workflow failed final verification: {summary}")
    return final_report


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
    from ..language_utils import render_prompt_template
    from ..llm_session import _read_text_file, load_prompt
    from ..project_metadata import read_metadata
    from ..prompt_defaults import (
        _GLOSSARY_PROMPT_FALLBACK,
        _PROOFREAD_PROMPT_FALLBACK,
        _TRANSLATE_PROMPT_FALLBACK,
    )

    if admission_guard:
        admission_guard()
    adapter = resolve_harness_adapter(config)
    runtime = adapter.preflight(config)
    adapter_identity = adapter.identity(config, runtime)

    timeout_seconds = float(resolve_positive_int(config.values, "HARNESS_TIMEOUT", DEFAULT_HARNESS_TIMEOUT))
    part_size = resolve_positive_int(config.values, "HARNESS_SENTENCE_PART_SIZE", DEFAULT_SENTENCE_PART_SIZE)
    batch_parts = resolve_positive_int(config.values, "HARNESS_SESSION_BATCH_PARTS", DEFAULT_SESSION_BATCH_PARTS)
    proofread_enabled = _parse_bool_flag(config.get("PROOFREAD", "0"), default=False)
    raw_quota = (config.get("HARNESS_MAX_INSPECT_FRAMES", "24") or "24").strip()
    max_inspect_frames = int(raw_quota) if raw_quota.isdigit() else 24
    bound_video = Path(video_path) if video_path else None

    title, webpage_url, tags = read_metadata(ctx)
    desc_text = _read_text_file(ctx.desc) if os.path.isfile(ctx.desc) else ""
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
    staged_sessions = _should_use_staged_sessions(config, len(units))

    glossary_prompt = render_prompt_template(
        load_prompt("glossary_prompt", _GLOSSARY_PROMPT_FALLBACK), ctx
    )
    translate_prompt = render_prompt_template(
        load_prompt("translate_prompt", _TRANSLATE_PROMPT_FALLBACK), ctx
    )
    split_prompt = render_prompt_template(
        load_prompt("split_prompt", SPLIT_PROMPT_FALLBACK), ctx
    )
    proofread_prompt = render_prompt_template(
        load_prompt("proofread_prompt", _PROOFREAD_PROMPT_FALLBACK), ctx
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
            proofread_enabled=proofread_enabled,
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
        f"model={runtime.model or 'default'} units={len(units)} part_size={part_size} "
        f"staged={'on' if staged_sessions else 'off'} proofread={'full' if proofread_enabled else 'targeted'} "
        f"job={job_dir.name}",
    )

    deadline = time.monotonic() + timeout_seconds
    if staged_sessions:
        _run_staged_harness_sessions(
            adapter=adapter,
            job_dir=job_dir,
            config=config,
            deadline=deadline,
            skip_knowledge=skip_knowledge,
            has_metadata=has_metadata,
            proofread_enabled=proofread_enabled,
            batch_parts=batch_parts,
            resumed_info=resumed_info,
            admission_guard=admission_guard,
        )
    else:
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
                    prompt = _initial_prompt(job_dir, proofread_enabled=proofread_enabled)
            else:
                prompt = _resume_prompt(job_dir, resumed_info, proofread_enabled=proofread_enabled)
        else:
            prompt = _initial_prompt(job_dir, proofread_enabled=proofread_enabled)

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
                prompt = _stall_resume_prompt(job_dir, partial, proofread_enabled=proofread_enabled)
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
                    prompt = _initial_prompt(job_dir, proofread_enabled=proofread_enabled)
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
