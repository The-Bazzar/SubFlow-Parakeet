"""Two focused requests: translate complete sentences, then split subtitles."""

from __future__ import annotations

import copy
import json
import re
import time
from collections import Counter
from typing import Any

from .artifacts import json_sha256
from .model_context import window_for
from .project_logging import log, logged_stage
from .subtitle_qa import audit_bilingual_row, detect_number_drift, parse_glossary_terms
from .translation_context import TranslationContext

try:
    from openai import OpenAIError
except ImportError:  # pragma: no cover - optional runtime guard
    _REPAIR_ERRORS: tuple[type[Exception], ...] = (OSError, ValueError, RuntimeError)
else:
    _REPAIR_ERRORS = (OSError, ValueError, RuntimeError, OpenAIError)

TRANSLATE_VERSION = "translation-whole-sentences-v3"
SPLIT_VERSION = "subtitle-split-v3"
TRANSLATE_TEMPERATURE = 0.3
SPLIT_TEMPERATURE = 0.1
TRANSLATE_ATTEMPTS = 3
SPLIT_ATTEMPTS = 2
TRANSLATE_RETRY_DELAY = 3.0

TRANSLATE_PROTOCOL = """TRANSLATE COMPLETE SENTENCES:
Return {"items":[{"id":<sentence id>,"${TARGET_LANG_CODE}":<natural full translation>}]}.
Translate the complete meaning, tone, names and quantities. Do not omit, merge,
split or add sentences. Every target must be nonempty. Do not return source text,
subtitle parts, timestamps, character counts or explanations."""

# Keep this identical to examples/split_prompt.example.md. It is the offline
# fallback when no editable split_prompt.md or packaged example is available.
SPLIT_PROMPT_FALLBACK = """Style preference:
- Split according to natural pause points in ${SOURCE_LANG}, while keeping each ${TARGET_LANG} part aligned to the matching source-language part.
- These inputs are already selected as long subtitle candidates; actively split them when there is a natural boundary.
- Prefer natural pause points: commas, clause boundaries, conjunctions, and breath groups.
- Use as many split parts as the sentence naturally needs. There is no two-part limit; long multi-clause segments may become 3, 4, 5, or more subtitle events.
- Prefer coherent subtitle events over tiny fragments, but do not keep a long multi-clause segment under-split just to avoid more than two parts.
- Keep single subtitle lines comfortable to scan in BOTH languages: for Chinese, aim for 12–20 characters per event and actively split lines over ~22 characters (stay within ~26 chars); for English, aim for 40–70 characters per event and actively split lines over ~75–80 characters whenever a natural comma or clause boundary exists (stay within ~90 chars) even if the paired Chinese line is already short, unless splitting would break core syntax.
- Keep every split event readable as a complete thought.
- For the source-language array, split by copying exact contiguous spans from the input source text. Do not correct, remove, add, or paraphrase source-language words.
- Avoid splitting names, fixed terms, quoted titles, or tightly bound phrases.
- Avoid overusing em-dashes (`——` / `—`): split parentheticals, appositives, and explanations into natural flowing clauses instead of chaining dashes.
- Preserve or adjust punctuation according to Netflix Timed Text conventions for ${TARGET_LANG}; for Simplified Chinese / zh-Hans / zh-CN, omit trailing commas/periods, avoid English-style commas inside closing quotes (`，」`), and use Pangu spacing between Chinese characters and Latin/digits."""

SPLIT_PROTOCOL = """SUBTITLE SPLIT (the style preference above is authoritative):
Input items have "id", "source" and "translation".
Return {"items":[{"id":<id>,"source_parts":[<exact source spans>],"target_parts":[<matching target parts>]}]}.
"source_parts" must be exact contiguous spans of "source", in order, with no
gaps and no corrections. When joined with single spaces they must cover every
word of "source". "target_parts" must have the same length, align one-to-one,
contain no empty strings and read naturally. If an input is a short complete
sentence, keep it one part even though the style text mentions long candidates.
Do not split inside a word, name, fixed term, quoted title or tightly bound
phrase."""


def _batch_prompt(style, protocol, ctx):
    """Attach the shared JSON contract and one stage protocol to a style prompt."""
    from . import translate_cli as t

    return (style + "\n\n" + t._JSON_FORMAT + "\n\n" + t._JSON_BATCH_FORMAT
            + "\n\n" + t.render_prompt_template(protocol, ctx))


_TYPO_EQUIV_TRANS = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201b": "'",
    "\u02bc": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
})


def source_ranges(source: str, parts: list[str], language: str) -> list[tuple[int, int]]:
    """Locate excerpts locally; tolerates smart-quote/dash typographic equivalents while slicing frozen source."""
    norm_source = source.translate(_TYPO_EQUIV_TRANS)
    ranges, cursor = [], 0
    for part in parts:
        if not isinstance(part, str) or not part.strip():
            raise ValueError("empty source excerpt")
        begin = cursor
        while cursor < len(source) and source[cursor].isspace():
            cursor += 1
        norm_part = part.translate(_TYPO_EQUIV_TRANS)
        pattern = r"\s+".join(re.escape(word) for word in norm_part.split())
        match = re.compile(pattern).match(norm_source, cursor)
        if not match:
            raise ValueError("source excerpts cannot be located in the frozen text")
        cursor = match.end()
        if (language not in {"zh", "ja", "ko"} and cursor < len(source)
                and source[cursor - 1].isalnum() and source[cursor].isalnum()):
            raise ValueError("source excerpt cuts inside a word")
        while cursor < len(source) and source[cursor].isspace():
            cursor += 1
        ranges.append((begin, cursor))
    if not ranges or cursor != len(source):
        raise ValueError("source excerpts leave unlocated text")
    return ranges


def whole_event(segment, whole, plan_key, *, display_en: str = ""):
    from . import translate_cli as t

    pending = segment.segment_timing.get("quality") == "pending"
    cleaned_display = display_en.strip() if isinstance(display_en, str) else ""
    if cleaned_display == segment.text.strip():
        cleaned_display = ""
    return t.SplitEvent(None if pending else segment.start, None if pending else segment.end,
                        segment.text, whole, json_sha256([plan_key, 0, len(segment.text)])[:24],
                        (0, len(segment.text)), cleaned_display)


def translation_row_text(row, ctx):
    from . import translate_cli as t

    whole = t.LanguageFields.from_ctx(ctx).get_target(row)
    if not isinstance(whole, str) or not whole.strip():
        raise ValueError("whole translation must be a nonempty string")
    whole = t._strip_speaker_labels(whole)
    if not whole:
        raise ValueError("whole translation must be a nonempty string")
    return whole


def split_row_events(row, segment, ctx, plan_key):
    """Parse one split response row and build validated bilingual events."""
    from . import translate_cli as t

    source = row.get("source_parts")
    target = row.get("target_parts")
    if not isinstance(source, list) or not isinstance(target, list) or not source or len(source) != len(target):
        raise ValueError("split response needs equal nonempty source_parts and target_parts")
    if any(not isinstance(part, str) or not part.strip() for part in [*source, *target]):
        raise ValueError("split parts must be nonempty strings")
    target = [t._strip_speaker_labels(part) for part in target]
    if any(not part for part in target):
        raise ValueError("split target parts must be nonempty strings")

    ranges = source_ranges(segment.text, source, ctx.source_lang_code)
    raw_display = row.get("display_source_parts")
    display_parts: list[str] | None = None
    if isinstance(raw_display, list) and len(raw_display) == len(ranges):
        cleaned_display = [p.strip() for p in raw_display if isinstance(p, str) and p.strip()]
        if len(cleaned_display) == len(ranges):
            display_parts = cleaned_display

    if len(ranges) == 1:
        disp = display_parts[0] if display_parts else ""
        return [whole_event(segment, target[0], plan_key, display_en=disp)]
    if segment.segment_timing.get("quality") == "pending":
        events = []
        for idx, ((a, b), zh) in enumerate(zip(ranges, target, strict=False)):
            raw_en = segment.text[a:b].strip()
            disp = display_parts[idx] if (display_parts and display_parts[idx] != raw_en) else ""
            events.append(t.SplitEvent(None, None, raw_en, zh, json_sha256([plan_key, a, b])[:24], (a, b), disp))
        return events

    boundaries = t.source_word_boundaries(segment)
    by_offset = {item["offset"]: item["id"] for item in boundaries}
    cuts = [0, *[b for a, b in ranges]]
    if any(cut not in by_offset for cut in cuts):
        raise ValueError("source excerpts have no reliable word timing boundary")
    events = t.source_events_from_boundaries(segment, boundaries, [by_offset[cut] for cut in cuts], plan_key)
    for idx, (event, zh) in enumerate(zip(events, target, strict=False)):
        event.zh = zh
        if display_parts and display_parts[idx] != event.en.strip():
            event.display_en = display_parts[idx]
    return events


def _identity(version, segment, prompt, llm, ctx, transcript, **extra):
    from . import translate_cli as t

    return json_sha256({
        "version": version, "source": segment.text, "id": segment.index,
        "project": ctx.dir, "generation": transcript.raw.get("_batch_artifact", {}),
        "source_input": transcript.raw.get("_source_first_input", ""),
        "prompt": prompt, "model": t.source_first_model_identity(llm),
        "languages": [ctx.source_lang_code, ctx.target_lang_code],
        **extra,
    })


def _round_logger(label, ctx, *, extra=None, on_validated=None):
    state = {"number": 0, "start": 0.0}

    def log_round(event, **data):
        if event == "request":
            state["number"] += 1
            state["start"] = time.monotonic()
            ids = ",".join(str(i) for i in data["ids"])
            message = f"request attempt={data['attempt']}/{data['attempts']} items={len(data['ids'])} ids=[{ids}] chars={data['chars']}"
        elif event == "response":
            message = f"response chars={data['chars']} elapsed={time.monotonic() - state['start']:.2f}s"
        elif event == "validated":
            message = f"validated accepted={len(data['accepted'])} failed={len(data['failed'])}"
            if extra is not None:
                message += " " + extra(data)
            message += f" retry={str(data['retry']).lower()}"
            if data["failed"]:
                message += " failed_ids=[" + ",".join(str(i) for i in data["failed"]) + "]"
        else:
            message = f"{event} type={data.get('kind', '')} elapsed={time.monotonic() - state['start']:.2f}s"
        level = "ERROR" if event == "error" else "WARNING" if event == "aborted" else "INFO"
        log(level, f'{label} LLM round {state["number"]}: {message} project={ctx.base!r}')
        if event == "validated" and on_validated is not None:
            on_validated(state["number"], data)

    return log_round


def log_translation(segment, ctx, whole, *, cached=False, level="INFO"):
    cache = " cache=hit" if cached else ""
    log(level, f'Translate sentence #{segment.index}{cache} project={ctx.base!r} '
               f'{ctx.source_lang_code}={json.dumps(segment.text, ensure_ascii=False)} '
               f'{ctx.target_lang_code}={json.dumps(whole, ensure_ascii=False)}')


def log_events(segment, ctx, whole, events, status, prefix, *, cached=False, warning=None, level="INFO"):
    effective_level = level if status in {"split", "unsplit"} else "WARNING"
    cache = " cache=hit" if cached else ""
    detail = (f"{prefix} sentence #{segment.index} status={status} events={len(events)}{cache} project={ctx.base!r}"
              f" {ctx.source_lang_code}={json.dumps(segment.text, ensure_ascii=False)}"
              f" {ctx.target_lang_code}={json.dumps(whole, ensure_ascii=False)}")
    if warning:
        detail += f" reason={json.dumps(warning, ensure_ascii=False)}; keeping whole bilingual sentence"
    log(effective_level, detail)
    for index, subtitle in enumerate(events, 1):
        timing = ("pending" if subtitle.start is None or subtitle.end is None
                  else f"{subtitle.start:.3f}-{subtitle.end:.3f}s")
        log(effective_level, f"{prefix} event #{segment.index}.{index} id={subtitle.id} status={status}{cache} "
                             f"time={timing} project={ctx.base!r}"
                             f" {ctx.source_lang_code}={json.dumps(subtitle.en, ensure_ascii=False)}"
                             f" {ctx.target_lang_code}={json.dumps(subtitle.zh, ensure_ascii=False)}")


def _whole_events(transcript, ctx):
    """Build one whole-sentence event per translated segment (SPLIT_ENABLED=0)."""

    changed = False
    for segment in transcript.segments:
        if not segment.translation:
            continue
        if (not segment.split_events or len(segment.split_events) != 1
                or segment.split_events[0].en != segment.text or segment.split_status != "unsplit"):
            segment.split_events = [whole_event(
                segment, segment.translation,
                segment.translation_key or f"no-split:{segment.index}",
            )]
            segment.event_plan_key = ""
            segment.split_status = "unsplit"
            segment.split_reason = segment.split_reason_detail = ""
            segment.proofread_key = ""
            changed = True
        log_events(segment, ctx, segment.translation, segment.split_events, "unsplit", "Split:")
    return changed


def _split_translated_events(transcript, ctx, llm, split_system, budget, *, checkpoint=None, admission_guard=None):
    """Run only the split phase; no glossary/RAG and no conversation history."""
    from . import translate_cli as t

    split_plans = {}
    split_results = {}
    changed = False

    def prepare_split(batch):
        if admission_guard:
            admission_guard()
        pending = []
        for segment in batch:
            if not segment.translation:
                continue
            key = _identity(
                SPLIT_VERSION, segment, split_system, llm, ctx, transcript,
                translation=segment.translation,
            )
            if (segment.event_plan_key == key and segment.split_status != "fallback"
                    and t.source_events_are_valid(segment)
                    and t.has_subtitle_text(segment.split_events)):
                status = "split" if len(segment.split_events) > 1 else "unsplit"
                log_events(segment, ctx, segment.translation, segment.split_events, status, "Split cache:", cached=True)
                continue
            split_plans[segment.index] = (segment, key)
            pending.append(t.LLMBatchItem(segment.index, {"source": segment.text, "translation": segment.translation}))
        return pending

    def validate_split(item_id, row):
        segment, key = split_plans[item_id]
        events = split_row_events(row, segment, ctx, key)
        split_results[item_id] = events
        return events

    def split_events_detail(data):
        return "events=[" + ",".join(f"#{i}:{len(split_results.get(i, ()))}" for i in data["accepted"]) + "]"

    split_round_log = _round_logger("Split", ctx, extra=split_events_detail)

    for start in range(0, len(transcript.segments), budget):
        pending = prepare_split(transcript.segments[start:start + budget])
        if not pending:
            continue
        split_session = t.ChatSession(llm, split_system, temperature=SPLIT_TEMPERATURE)
        accepted, errors = t.source_first_batch(
            llm, split_system, pending, validate_split, admission_guard,
            round_log=split_round_log, session=split_session, attempts=SPLIT_ATTEMPTS, retry_delay=0.0,
        )
        for item_id, events in accepted.items():
            segment, key = split_plans[item_id]
            segment.split_events = events
            segment.event_plan_key = key
            segment.split_status = "ok" if len(events) > 1 else "unsplit"
            segment.split_reason = segment.split_reason_detail = ""
            segment.proofread_key = ""
            changed = True
            log_events(segment, ctx, segment.translation, events, "split" if len(events) > 1 else "unsplit", "Split:")
        for item_id, error in errors.items():
            segment, key = split_plans[item_id]
            segment.split_events = [whole_event(segment, segment.translation, key)]
            segment.event_plan_key = ""
            segment.split_status = "fallback"
            segment.split_reason = segment.split_reason_detail = ""
            segment.proofread_key = ""
            changed = True
            log_events(segment, ctx, segment.translation, segment.split_events, "whole_fallback", "Split:", warning=error)
        if checkpoint:
            checkpoint()

    return changed


def _qa_defect_score(findings: list[dict[str, str]]) -> tuple[int, int]:
    danger = sum(1 for item in findings if item.get("severity") == "danger")
    return (danger, len(findings))


def _danger_code_counts(findings: list[dict[str, str]]) -> Counter[str]:
    return Counter(item.get("code", "") for item in findings if item.get("severity") == "danger")


def _repair_batch_qa_issues(
    session,
    accepted,
    plans,
    ctx,
    terms,
    history,
    admission_guard,
    *,
    qa_repair: bool = True,
) -> None:
    """Audit accepted whole-sentence translations and optionally run 1 targeted repair round."""
    from . import translate_cli as t

    flagged: dict[int, tuple[Any, str, list[dict[str, str]]]] = {}
    for item_id, current_target in list(accepted.items()):
        segment = plans[item_id][0]
        findings = audit_bilingual_row(
            segment.text,
            current_target,
            source_lang=ctx.source_lang_code,
            target_lang=ctx.target_lang_code,
            terms=terms,
            max_visual_width=0.0,
        )
        if findings:
            for finding in findings:
                log(
                    "WARNING",
                    f"Translate QA sentence #{item_id} code={finding['code']} "
                    f"severity={finding['severity']} project={ctx.base!r} {finding['message']}",
                )
            flagged[item_id] = (segment, current_target, findings)

    if not qa_repair or not flagged or session is None:
        return
    if admission_guard:
        admission_guard()

    repair_items = [
        t.LLMBatchItem(
            item_id,
            {
                ctx.source_lang_code: segment.text,
                "previous_target": current_target,
                "qa_issues": [f["message"] for f in findings],
            },
        )
        for item_id, (segment, current_target, findings) in flagged.items()
    ]
    expected_ids = list(flagged)
    request = t.LLMBatchRequest(repair_items).to_json_text()
    history_snapshot = copy.deepcopy(session.messages)
    if history is not None:
        history.prepare(session, request)

    ids_text = ",".join(str(i) for i in expected_ids)
    log(
        "INFO",
        f"Translate QA repair: request items={len(expected_ids)} ids=[{ids_text}] "
        f"chars={len(request)} project={ctx.base!r}",
    )
    try:
        _, rows = session.ask_validated(
            request,
            lambda answer: t.source_first_rows(answer, expected_ids),
            retry_template=t.CompletionRetryTemplate(attempts=1, base_delay=0.0),
        )
    except _REPAIR_ERRORS as error:
        session.messages[:] = history_snapshot
        session.last_prompt_tokens = session.usage_messages = None
        session.request_start = None
        log(
            "WARNING",
            f"Translate QA repair failed type={type(error).__name__}; "
            f"keeping original translations project={ctx.base!r}",
        )
        return

    rows_map = rows if isinstance(rows, dict) else {}
    repaired_count = 0
    for item_id, (segment, current_target, original_findings) in flagged.items():
        if item_id not in rows_map:
            continue
        try:
            candidate = translation_row_text(rows_map[item_id], ctx)
        except (TypeError, ValueError, KeyError) as error:
            log(
                "WARNING",
                f"Translate QA repair invalid sentence #{item_id} error={error}; "
                f"keeping original translation project={ctx.base!r}",
            )
            continue
        candidate_findings = audit_bilingual_row(
            segment.text,
            candidate,
            source_lang=ctx.source_lang_code,
            target_lang=ctx.target_lang_code,
            terms=terms,
            max_visual_width=0.0,
        )
        old_score = _qa_defect_score(original_findings)
        new_score = _qa_defect_score(candidate_findings)
        old_drift = Counter(detect_number_drift(segment.text, current_target))
        new_drift = Counter(detect_number_drift(segment.text, candidate))
        old_danger_codes = _danger_code_counts(original_findings)
        new_danger_codes = _danger_code_counts(candidate_findings)
        if new_score < old_score and new_danger_codes <= old_danger_codes and new_drift <= old_drift:
            accepted[item_id] = candidate
            repaired_count += 1
            if history is not None:
                history.remember(item_id, segment.text, candidate)
            log(
                "INFO",
                f"Translate QA repair accepted sentence #{item_id} "
                f"defects={old_score}->{new_score} project={ctx.base!r}",
            )
        else:
            log(
                "WARNING",
                f"Translate QA repair rejected sentence #{item_id} "
                f"defects={old_score}->{new_score}; keeping original translation project={ctx.base!r}",
            )

    if repaired_count == 0:
        session.messages[:] = history_snapshot
        session.last_prompt_tokens = session.usage_messages = None
        session.request_start = None


def _translate_whole_sentences(transcript, ctx, llm, system_prompt, retriever, budget, *,
                               checkpoint=None, admission_guard=None, qa_repair=False,
                               glossary_markdown=""):
    """Phase 1: translate complete sentences with the shared session, glossary and RAG."""
    from . import translate_cli as t

    style = system_prompt + ("\n\n" + t._RETRIEVED_CONTEXT_RULES if retriever is not None else "")
    prompt = _batch_prompt(style, TRANSLATE_PROTOCOL, ctx)
    window = window_for(llm)
    history = TranslationContext(window, ctx.source_lang_code, ctx.target_lang_code,
                                 llm.cfg().get("request_kwargs") or {})
    terms = parse_glossary_terms(glossary_markdown) if glossary_markdown else []
    plans = {}
    changed = False

    def prepare_batch(batch):
        if admission_guard:
            admission_guard()
        retrieved = retriever.retrieve_texts([segment.text for segment in batch]) if retriever is not None else [[] for _ in batch]
        if len(retrieved) != len(batch):
            raise ValueError("translation retrieval lost source items")
        pending = []
        for segment, retrieved_context in zip(batch, retrieved, strict=False):
            key = _identity(
                TRANSLATE_VERSION, segment, prompt, llm, ctx, transcript,
                context={"retrieved_context": retrieved_context},
                history_policy="recent-pairs-v1", context_tokens=window,
            )
            if segment.translation_key == key and isinstance(segment.translation, str) and segment.translation.strip():
                log("TRACE", f"Translation cache hit: sentence #{segment.index}")
                log_translation(segment, ctx, segment.translation, cached=True)
                continue
            plans[segment.index] = (segment, key)
            pending.append(t.make_source_item(segment.index, ctx, segment.text, retrieved_context=retrieved_context))
        return pending

    def validate(item_id, row):
        whole = translation_row_text(row, ctx)
        history.remember(item_id, plans[item_id][0].text, whole)
        return whole

    def log_failed(number, data):
        for item_id in data["failed"]:
            status = "retry" if data["retry"] else "failed"
            log("WARNING", f'Translate LLM round {number}: sentence #{item_id} status={status}')

    round_log = _round_logger("Translate", ctx, on_validated=log_failed)
    session = None
    for start in range(0, len(transcript.segments), budget):
        pending = prepare_batch(transcript.segments[start:start + budget])
        if not pending:
            continue
        if session is None:
            session = t.ChatSession(llm, prompt, temperature=TRANSLATE_TEMPERATURE)
        accepted, errors = t.source_first_batch(
            llm, prompt, pending, validate, admission_guard,
            round_log=round_log, session=session, attempts=TRANSLATE_ATTEMPTS,
            retry_delay=TRANSLATE_RETRY_DELAY, history=history,
        )
        if accepted:
            _repair_batch_qa_issues(
                session,
                accepted,
                plans,
                ctx,
                terms,
                history,
                admission_guard,
                qa_repair=qa_repair,
            )
        for item_id, whole in accepted.items():
            segment, key = plans[item_id]
            if segment.translation != whole or segment.translation_key != key:
                segment.translation, segment.translation_key = whole, key
                segment.proofread_key = ""
                segment.split_events, segment.event_plan_key = [], ""
                segment.split_status = segment.split_reason = segment.split_reason_detail = ""
                changed = True
            log_translation(segment, ctx, whole)
        if checkpoint and accepted:
            checkpoint()
        if errors:
            raise ValueError("bilingual translation failed: " + "; ".join(f"#{i}: {e}" for i, e in errors.items()))
    return changed


@logged_stage("translate")
def translate_events(transcript, ctx, llm, system_prompt, retriever=None, *, split_enabled=True,
                     checkpoint=None, admission_guard=None, qa_repair=False, glossary_markdown=""):
    """Translate complete sentences, then split them into subtitle events.

    Phase 1 uses the shared translation session, glossary and RAG; phase 2 uses
    a small prompt with only id/source/translation. Neither phase asks the model
    for time: event times are projected locally from ASR words or by windowed MFA.
    """
    from . import translate_cli as t

    budget = max(1, llm.batch_size)
    changed = _translate_whole_sentences(
        transcript, ctx, llm, system_prompt, retriever, budget,
        checkpoint=checkpoint, admission_guard=admission_guard,
        qa_repair=qa_repair, glossary_markdown=glossary_markdown,
    )

    if not split_enabled:
        whole_changed = _whole_events(transcript, ctx)
        if checkpoint and (changed or whole_changed):
            checkpoint()
        return changed or whole_changed

    # Phase 2: split only; no glossary/RAG and no conversation history.
    split_style = t.render_prompt_template(t.load_prompt("split_prompt", SPLIT_PROMPT_FALLBACK), ctx)
    split_system = _batch_prompt(split_style, SPLIT_PROTOCOL, ctx)
    split_changed = _split_translated_events(
        transcript, ctx, llm, split_system, budget,
        checkpoint=checkpoint, admission_guard=admission_guard,
    )
    return changed or split_changed
