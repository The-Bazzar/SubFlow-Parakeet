"""Source tokenization, word-boundary projection, and source-first batch execution."""

from __future__ import annotations

import copy
import math
import re
import time
import unicodedata

from subtitle_translation.artifacts import json_sha256
from subtitle_translation.facade_compat import resolve_compat
from subtitle_translation.llm_session import (
    _ORIG_CHAT_SESSION,
    ChatSession,
    CompletionRetryTemplate,
    LLMBatchRequest,
    LLMConfig,
    _extract_json_value,
    is_context_length_error,
)
from subtitle_translation.transcript_models import (
    LLMBatchItem,
    SplitEvent,
    Transcript,
    TranscriptSegment,
    require_json_object,
)

SOURCE_FIRST_VERSION = "whisperx-source-first-v1"


def normalize_token_text(text: str) -> str:
    return (
        text.lower()
        .replace("\u2018", "'")
        .replace("\u2019", "'")
        .replace("\u201b", "'")
        .replace("\u02bc", "'")
        .replace("\u201c", '"')
        .replace("\u201d", '"')
    )


def is_token_char(char: str) -> bool:
    return unicodedata.category(char)[0] in ("L", "N")


def is_dash_char(char: str) -> bool:
    return unicodedata.category(char) == "Pd" or char in "\u2212"


def text_tokens(text: str) -> list[str]:
    normalized = normalize_token_text(text)
    tokens: list[str] = []
    current: list[str] = []
    for i, char in enumerate(normalized):
        if is_token_char(char):
            current.append(char)
            continue
        if (
            is_dash_char(char)
            and current
            and i + 1 < len(normalized)
            and is_token_char(normalized[i + 1])
        ):
            continue
        if (
            char == "'"
            and current
            and i + 1 < len(normalized)
            and is_token_char(normalized[i + 1])
        ):
            current.append(char)
            continue
        if current:
            tokens.append("".join(current))
            current = []
    if current:
        tokens.append("".join(current))
    return tokens


def source_first_hash(value) -> str:
    return json_sha256(value)


def source_first_model_identity(llm: LLMConfig) -> dict:
    config = {key: value for key, value in llm.cfg().items() if key != "model_info"}
    return {"provider": llm.provider, "model": llm.model_name(), "config": config}


def source_first_context(transcript: Transcript, segment: TranscriptSegment) -> dict:
    position = next(i for i, item in enumerate(transcript.segments) if item is segment)
    return {
        "context_before": [s.source_text() for s in transcript.segments[max(0, position - 1) : position]],
        "context_after": [s.source_text() for s in transcript.segments[position + 1 : position + 2]],
    }


def source_word_boundaries(segment: TranscriptSegment) -> list[dict]:
    """Expose only boundaries backed by a complete, ordered word-to-text mapping."""
    if segment.word_timing.get("status") == "unavailable":
        raise ValueError("word timing explicitly unavailable")
    words = [word for word in segment.words if text_tokens(word.text)]
    expected = text_tokens(segment.text)
    actual: list[str] = []
    word_ends: dict[int, int] = {}
    previous_end = segment.start
    for index, word in enumerate(words):
        if (
            word.start is None
            or word.end is None
            or not math.isfinite(word.start)
            or not math.isfinite(word.end)
            or word.start < previous_end - 0.001
            or word.end <= word.start
            or word.end > segment.end + 0.001
        ):
            raise ValueError("incomplete, overlapping or invalid word timing")
        actual.extend(text_tokens(word.text))
        word_ends[len(actual)] = index + 1
        previous_end = word.end
    if not expected or expected != actual:
        raise ValueError("words do not cover the complete source text")
    boundaries = [{"id": "b0", "offset": 0, "word_index": 0}]
    for match in re.finditer(r"\s+", segment.text):
        offset = match.end()
        count = len(text_tokens(segment.text[:offset]))
        if (
            0 < count < len(expected)
            and count in word_ends
            and text_tokens(segment.text[:offset]) + text_tokens(segment.text[offset:]) == expected
            and word_ends[count] != boundaries[-1]["word_index"]
        ):
            boundaries.append({"id": f"b{len(boundaries)}", "offset": offset, "word_index": word_ends[count]})
    boundaries.append({"id": f"b{len(boundaries)}", "offset": len(segment.text), "word_index": len(words)})
    return boundaries


def source_events_from_boundaries(
    segment: TranscriptSegment,
    boundaries: list[dict],
    selected: list[str],
    plan_key: str,
) -> list[SplitEvent]:
    if not isinstance(selected, list) or any(not isinstance(value, str) for value in selected):
        raise ValueError("source split must return boundary IDs")
    by_id = {item["id"]: item for item in boundaries}
    if (
        len(selected) < 2
        or len(set(selected)) != len(selected)
        or selected[0] != boundaries[0]["id"]
        or selected[-1] != boundaries[-1]["id"]
        or any(value not in by_id for value in selected)
    ):
        raise ValueError("missing, duplicate or unknown boundary ID")
    cuts = [by_id[value] for value in selected]
    if any(left["offset"] >= right["offset"] for left, right in zip(cuts, cuts[1:], strict=False)):
        raise ValueError("boundary IDs are out of order")
    words = [word for word in segment.words if text_tokens(word.text)]
    events = []
    for left, right in zip(cuts, cuts[1:], strict=False):
        start, end = left["offset"], right["offset"]
        text = segment.text[start:end].strip()
        if not text or left["word_index"] >= right["word_index"]:
            raise ValueError("empty source event")
        events.append(
            SplitEvent(
                float(words[left["word_index"]].start),
                float(words[right["word_index"] - 1].end),
                text,
                "",
                source_first_hash([plan_key, start, end])[:24],
                (start, end),
            )
        )
    events[0].start = segment.start
    events[-1].end = segment.end
    return events


def source_first_rows(answer: str, expected_ids: list[int]) -> dict[int, dict]:
    payload = require_json_object(_extract_json_value(answer))
    if set(payload) != {"items"} or not isinstance(payload["items"], list):
        raise ValueError('response must contain only an "items" array')
    rows = {}
    for item in payload["items"]:
        if not isinstance(item, dict) or type(item.get("id")) is not int:
            raise ValueError("invalid sentence ID")
        if item["id"] not in expected_ids or item["id"] in rows:
            raise ValueError("unknown or duplicate sentence ID")
        rows[item["id"]] = item
    return rows


def source_first_batch(
    llm,
    prompt: str,
    items: list[LLMBatchItem],
    validate,
    admission_guard=None,
    *,
    round_log=None,
    session=None,
    attempts=2,
    retry_delay=0.0,
    history=None,
) -> tuple[dict, dict]:
    chat_session_cls = resolve_compat("ChatSession", ChatSession, _ORIG_CHAT_SESSION)
    accepted, errors = {}, {}
    pending = list(items)
    for attempt in range(attempts):
        if not pending:
            break
        if admission_guard:
            admission_guard()

        expected_ids = [item.id for item in pending]

        def parse_response(answer, expected_ids=expected_ids):
            if round_log:
                round_log("response", chars=len(answer))
            return source_first_rows(answer, expected_ids)

        request_started = False
        retry_blocked = False
        request = LLMBatchRequest(pending).to_json_text()
        if history is not None:
            history.prepare(session, request)
        history_snapshot = copy.deepcopy(session.messages) if session is not None else None
        try:
            conversation = session if session is not None else chat_session_cls(llm, prompt, temperature=0.2)
            if round_log:
                round_log(
                    "request",
                    attempt=attempt + 1,
                    attempts=attempts,
                    ids=[item.id for item in pending],
                    chars=len(request),
                )
            request_started = True
            _, rows = conversation.ask_validated(
                request,
                parse_response,
                retry_template=CompletionRetryTemplate(attempts=1),
            )
        except Exception as error:
            if session is not None:
                session.messages[:] = history_snapshot
                session.last_prompt_tokens = session.usage_messages = None
                session.request_start = None
                retry_blocked = is_context_length_error(error)
                if retry_blocked and history is not None and attempt + 1 < attempts:
                    retry_blocked = not history.recover_overflow(session)
            rows = {}
            errors.update({item.id: str(error) for item in pending})
            if round_log and request_started:
                round_log("error", kind=type(error).__name__)
        except BaseException as error:
            if session is not None:
                session.messages[:] = history_snapshot
                session.last_prompt_tokens = session.usage_messages = None
                session.request_start = None
            if round_log and request_started:
                round_log("aborted", kind=type(error).__name__)
            raise
        remaining, valid_ids = [], []
        rows_map = rows if isinstance(rows, dict) else {}
        for item in pending:
            try:
                if item.id not in rows_map:
                    raise ValueError(errors.get(item.id, "missing sentence ID"))
                accepted[item.id] = validate(item.id, rows_map[item.id])
                valid_ids.append(item.id)
                errors.pop(item.id, None)
            except (TypeError, ValueError, KeyError) as error:
                errors[item.id] = str(error)
                remaining.append(item)
        if round_log and request_started:
            round_log(
                "validated",
                accepted=valid_ids,
                failed=[item.id for item in remaining],
                retry=bool(remaining) and not retry_blocked and attempt + 1 < attempts,
            )
        pending = remaining
        if retry_blocked:
            break
        if pending and attempt + 1 < attempts and retry_delay:
            if admission_guard:
                admission_guard()
            time.sleep(retry_delay * (attempt + 1))
    if admission_guard:
        admission_guard()
    return accepted, errors
