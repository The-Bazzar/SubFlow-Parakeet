"""Normalize provider SourceResult v1 outputs into standard subtitle transcript JSON."""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from typing import Any

from ..sentence_segmenter import SpokenTranscriptSegmenter
from .schema import SourceResult, WordTiming

_PAUSE_SPLIT_MIN_DURATION = 15.0
_PAUSE_SPLIT_LONG_WORDS = 40
_PAUSE_SPLIT_LONG_WORDS_MIN_DURATION = 10.0
_PAUSE_SPLIT_MIN_GAP = 0.6
_PAUSE_SPLIT_CLAUSE_DURATION = 25.0
_PAUSE_SPLIT_CLAUSE_GAP = 0.25
_PAUSE_SPLIT_MIN_SIDE_WORDS = 4
_PAUSE_SPLIT_MIN_SIDE_SECONDS = 2.0
_CLAUSE_PUNCT = (",", ";", ":", "\u2014", "\uff0c", "\uff1b", "\uff1a", "\u3001")
_FALLBACK_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？])\s+")
_BOUNDARY_WORD_CLEAN_RE = re.compile(r"^[^\w']+|[^\w']+$")
_BOUNDARY_CONJ_FOLLOWERS = frozenset(
    {"and", "but", "or", "so", "which", "that", "who", "where", "when", "while", "because", "then"}
)
_WINDOW_DEDUP_MAX_GAP_SECONDS = 0.50
_WINDOW_DEDUP_MAX_WORDS = 4
# Silent structural punctuation/closing symbols emitted as standalone continuation tokens
# by Parakeet TDT's duration head; they must not stretch the preceding word's end timestamp.
_NON_EXTENDING_PUNCT_CHARS = frozenset(
    ".,!?;:\u2026\u3002\uff0c\uff01\uff1f\uff1b\uff1a\u3001"
    "\"'\u201c\u201d\u2018\u2019\u00ab\u00bb\u2039\u203a\u300c\u300d\u300e\u300f"
    "()[]{}\uff08\uff09\u3010\u3011\u300a\u300b\u3008\u3009\u3014\u3015"
    "\u2014\u2013\u2015-\uff0d"
)


def _is_non_extending_punct(piece: str) -> bool:
    stripped = piece.strip()
    return bool(stripped) and all(ch in _NON_EXTENDING_PUNCT_CHARS for ch in stripped)


def _finite_time(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def aggregate_subword_tokens_to_words(
    tokens: Sequence[str],
    timestamps: Sequence[float],
    *,
    end_timestamps: Sequence[float] | None = None,
    window_start: float = 0.0,
    window_end: float | None = None,
    min_word_duration: float = 0.02,
) -> list[WordTiming]:
    """Aggregate SentencePiece / BPE subword tokens + timestamps into WordTiming items.

    Uses true per-token `end_timestamps` when provided (e.g. Parakeet TDT duration head
    in `onnx-asr`), preserving real inter-word silence pauses instead of stretching each
    word up to the start of the next word.
    """
    if len(tokens) != len(timestamps):
        raise ValueError(
            f"token/timestamp length mismatch: {len(tokens)} tokens vs {len(timestamps)} timestamps"
        )
    if end_timestamps is not None and len(end_timestamps) != len(tokens):
        raise ValueError(
            f"token/end_timestamp length mismatch: {len(tokens)} tokens vs {len(end_timestamps)} end_timestamps"
        )
    if not tokens:
        return []

    parsed_starts: list[float] = []
    for idx, ts in enumerate(timestamps):
        rel = _finite_time(ts, f"token timestamp #{idx}")
        if rel < -0.001:
            raise ValueError(f"negative token timestamp: {rel}")
        parsed_starts.append(max(0.0, rel) + window_start)

    parsed_ends: list[float] | None = None
    if end_timestamps is not None:
        parsed_ends = []
        for idx, ts in enumerate(end_timestamps):
            rel = _finite_time(ts, f"token end_timestamp #{idx}")
            if rel < -0.001:
                raise ValueError(f"negative token end_timestamp: {rel}")
            parsed_ends.append(max(parsed_starts[idx], max(0.0, rel) + window_start))

    raw_spans: list[tuple[str, float, float]] = []
    for idx, token in enumerate(tokens):
        if not isinstance(token, str):
            raise ValueError(f"token #{idx} is not a string")
        start = parsed_starts[idx]
        if parsed_ends is not None:
            end = parsed_ends[idx]
            if idx + 1 < len(parsed_starts) and parsed_starts[idx + 1] >= start:
                end = min(end, max(start, parsed_starts[idx + 1]))
        elif idx + 1 < len(parsed_starts):
            end = max(start, parsed_starts[idx + 1])
        elif window_end is not None and window_end >= start:
            end = min(window_end, max(start + min_word_duration, start + 0.25))
            end = max(start, min(window_end, end))
        else:
            end = start + min_word_duration
        raw_spans.append((token, start, end))

    has_markers = any(
        token.startswith((" ", "\u2581")) for token, _, _ in raw_spans if token
    )

    words: list[WordTiming] = []
    current_text = ""
    current_start: float | None = None
    current_end: float = 0.0

    def flush() -> None:
        nonlocal current_text, current_start, current_end
        cleaned = current_text.strip()
        if cleaned and current_start is not None:
            start = current_start
            end = max(start, current_end)
            if end == start:
                end = start + min_word_duration
                if window_end is not None:
                    end = min(end, max(start, window_end))
            words.append(WordTiming(word=cleaned, start=start, end=end))
        current_text = ""
        current_start = None
        current_end = 0.0

    for token, start, end in raw_spans:
        if not token or token in {"<blk>", "<pad>", "<s>", "</s>", "<unk>"}:
            continue
        is_space_only = not token.replace("\u2581", "").strip()
        if is_space_only:
            flush()
            continue
        normalized_piece = token.replace("\u2581", " ")
        starts_new_word = (
            normalized_piece[0].isspace() if has_markers else True
        )
        piece_text = normalized_piece.lstrip() if starts_new_word else normalized_piece
        if starts_new_word and current_text:
            flush()
        is_continuation = not starts_new_word and bool(current_text)
        if current_start is None:
            current_start = start
        current_text += piece_text
        if not (is_continuation and _is_non_extending_punct(piece_text)):
            current_end = max(current_end, end)

    flush()

    clamped: list[WordTiming] = []
    previous_end = window_start
    for word in words:
        start = max(previous_end, word.start)
        end = max(start, word.end)
        if window_end is not None and window_end >= window_start:
            start = min(start, window_end)
            end = min(max(start, end), window_end)
        clamped.append(WordTiming(word=word.word, start=start, end=end))
        previous_end = end
    return clamped


def _sanitize_words(
    words: Sequence[WordTiming],
    *,
    seg_start: float,
    seg_end: float,
) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    prev_end = seg_start
    for item in words:
        text = str(item.word or "").strip()
        if not text:
            continue
        start = _finite_time(item.start, "word.start")
        end = _finite_time(item.end, "word.end")
        start = max(prev_end, min(start, seg_end))
        end = max(start, min(end, seg_end))
        sanitized.append(
            {
                "word": text,
                "start": round(start, 4),
                "end": round(end, 4),
            }
        )
        prev_end = end
    return sanitized


def _words_cover_text(text: str, words: Sequence[dict[str, Any]]) -> bool:
    if not words:
        return False
    joined = " ".join(w["word"] for w in words)
    alnum_text = "".join(ch.casefold() for ch in text if ch.isalnum())
    alnum_words = "".join(ch.casefold() for ch in joined if ch.isalnum())
    return bool(alnum_text) and alnum_text == alnum_words


def _sentence_char_spans(text: str, language: str) -> list[tuple[int, int]]:
    lang = (language or "en").strip().lower().split("-")[0]
    segmenter = None
    for candidate in (lang, "en"):
        try:
            segmenter = SpokenTranscriptSegmenter(language=candidate, char_span=True)
            break
        except (ValueError, KeyError):
            continue
    spans: list[tuple[int, int]] = []
    if segmenter is not None:
        raw_items: Any = segmenter.segment(text)
        for item in raw_items:
            raw = text[item.start : item.end]
            leading = len(raw) - len(raw.lstrip())
            trailing = len(raw) - len(raw.rstrip())
            start = item.start + leading
            end = item.end - trailing
            if start < end:
                spans.append((start, end))
    if not spans:
        cursor = 0
        for match in _FALLBACK_SENTENCE_SPLIT_RE.finditer(text):
            part = text[cursor : match.start()]
            if part.strip():
                leading = len(part) - len(part.lstrip())
                trailing = len(part) - len(part.rstrip())
                spans.append((cursor + leading, match.start() - trailing))
            cursor = match.end()
        tail = text[cursor:]
        if tail.strip():
            leading = len(tail) - len(tail.lstrip())
            trailing = len(tail) - len(tail.rstrip())
            spans.append((cursor + leading, len(text) - trailing))
    return spans or [(0, len(text))]


def _locate_word_char_spans(text: str, words: Sequence[dict[str, Any]]) -> list[tuple[int, int]] | None:
    spans: list[tuple[int, int]] = []
    cursor = 0
    length = len(text)
    for word in words:
        token = word["word"]
        while cursor < length and text[cursor].isspace():
            cursor += 1
        pos = text.find(token, cursor)
        if pos == -1:
            return None
        # Reject jumping across non-whitespace characters (keeps exact character alignment).
        if text[cursor:pos].strip():
            return None
        spans.append((pos, pos + len(token)))
        cursor = pos + len(token)
    if text[cursor:].strip():
        return None
    return spans


def _split_long_unpunctuated_slice(
    text: str,
    words: list[dict[str, Any]],
    word_spans: list[tuple[int, int]],
) -> list[tuple[str, list[dict[str, Any]]]]:
    """Fallback split on strong inter-word pauses when a single sentence is unusually long."""
    if len(words) < _PAUSE_SPLIT_MIN_SIDE_WORDS * 2:
        return [(text, words)]
    duration = words[-1]["end"] - words[0]["start"]
    needs_split = (
        duration > _PAUSE_SPLIT_MIN_DURATION
        or (len(words) > _PAUSE_SPLIT_LONG_WORDS and duration > _PAUSE_SPLIT_LONG_WORDS_MIN_DURATION)
    )
    if not needs_split:
        return [(text, words)]

    best_idx: int | None = None
    best_score = -1.0
    midpoint = 0.5 * (words[0]["start"] + words[-1]["end"])
    half_span = max(0.001, 0.5 * duration)

    for idx in range(_PAUSE_SPLIT_MIN_SIDE_WORDS, len(words) - _PAUSE_SPLIT_MIN_SIDE_WORDS + 1):
        left_dur = words[idx - 1]["end"] - words[0]["start"]
        right_dur = words[-1]["end"] - words[idx]["start"]
        if left_dur < _PAUSE_SPLIT_MIN_SIDE_SECONDS or right_dur < _PAUSE_SPLIT_MIN_SIDE_SECONDS:
            continue
        gap = words[idx]["start"] - words[idx - 1]["end"]
        is_clause = words[idx - 1]["word"].endswith(_CLAUSE_PUNCT)
        eligible = gap >= _PAUSE_SPLIT_MIN_GAP or (
            duration > _PAUSE_SPLIT_CLAUSE_DURATION and is_clause and gap >= _PAUSE_SPLIT_CLAUSE_GAP
        )
        if not eligible:
            continue
        balance = 1.0 - min(1.0, abs(words[idx]["start"] - midpoint) / half_span)
        clause_bonus = 0.35 if is_clause else 0.0
        score = gap + clause_bonus + 0.4 * balance
        if score > best_score:
            best_score = score
            best_idx = idx

    if best_idx is None:
        return [(text, words)]

    origin = word_spans[0][0]
    left_words = words[:best_idx]
    right_words = words[best_idx:]
    left_spans = word_spans[:best_idx]
    right_spans = word_spans[best_idx:]
    left_text = text[left_spans[0][0] - origin : left_spans[-1][1] - origin].strip()
    right_text = text[right_spans[0][0] - origin : right_spans[-1][1] - origin].strip()
    if not left_text or not right_text:
        return [(text, words)]
    return (
        _split_long_unpunctuated_slice(left_text, left_words, left_spans)
        + _split_long_unpunctuated_slice(right_text, right_words, right_spans)
    )


def split_window_into_sentence_segments(
    text: str,
    words: list[dict[str, Any]],
    language: str,
) -> list[dict[str, Any]]:
    """Split a word-timed recognition window into WhisperX-granularity sentence segments.

    Mirrors WhisperX's alignment-stage sentence splitting (`pySBD` + real word timestamps,
    with an acoustic pause fallback for very long unpunctuated stretches). Never invents
    word timestamps or cuts inside a word token.
    """
    cleaned = text.strip()
    if not cleaned or not words or not _words_cover_text(cleaned, words):
        return []

    word_spans = _locate_word_char_spans(cleaned, words)
    if word_spans is None:
        return []

    sentence_spans = _sentence_char_spans(cleaned, language)
    cut_indices: list[int] = [0]
    word_cursor = 0
    total_words = len(words)
    for _span_start, span_end in sentence_spans[:-1]:
        while word_cursor < total_words and word_spans[word_cursor][1] <= span_end:
            word_cursor += 1
        # Only cut at clean inter-word boundaries; never split inside a word token.
        if (
            word_cursor > cut_indices[-1]
            and word_cursor < total_words
            and word_spans[word_cursor - 1][1] <= span_end <= word_spans[word_cursor][0]
        ):
            cut_indices.append(word_cursor)
    if cut_indices[-1] != total_words:
        cut_indices.append(total_words)

    segments: list[dict[str, Any]] = []
    for start_idx, end_idx in zip(cut_indices, cut_indices[1:], strict=False):
        slice_words = words[start_idx:end_idx]
        slice_spans = word_spans[start_idx:end_idx]
        if not slice_words:
            continue
        slice_text = cleaned[slice_spans[0][0] : slice_spans[-1][1]].strip()
        if not slice_text:
            continue
        for sub_text, sub_words in _split_long_unpunctuated_slice(slice_text, slice_words, slice_spans):
            if not sub_text or not sub_words or not _words_cover_text(sub_text, sub_words):
                continue
            segments.append(
                {
                    "start": round(float(sub_words[0]["start"]), 4),
                    "end": round(float(sub_words[-1]["end"]), 4),
                    "text": sub_text,
                    "words": sub_words,
                }
            )
    return segments


def _clean_boundary_token(token: str) -> str:
    return _BOUNDARY_WORD_CLEAN_RE.sub("", token.strip()).casefold()


def _dedupe_cross_window_segments(
    prev_segments: Sequence[dict[str, Any]],
    next_segments: list[dict[str, Any]],
    *,
    prev_win_end: float,
    next_win_start: float,
) -> list[dict[str, Any]]:
    """Strip duplicate echo word(s) at adjacent ASR window boundaries without altering intra-window speech."""
    if not prev_segments or not next_segments:
        return next_segments
    if next_win_start - prev_win_end > _WINDOW_DEDUP_MAX_GAP_SECONDS:
        return next_segments

    prev_seg = prev_segments[-1]
    next_seg = next_segments[0]
    prev_words = prev_seg.get("words") or []
    next_words = next_seg.get("words") or []
    if prev_words and next_words:
        word_gap = float(next_words[0]["start"]) - float(prev_words[-1]["end"])
        if word_gap > _WINDOW_DEDUP_MAX_GAP_SECONDS:
            return next_segments

    prev_raw = [w["word"] for w in prev_words] if prev_words else prev_seg["text"].split()
    next_raw = [w["word"] for w in next_words] if next_words else next_seg["text"].split()
    if not prev_raw or not next_raw:
        return next_segments

    prev_norm = [_clean_boundary_token(w) for w in prev_raw]
    next_norm = [_clean_boundary_token(w) for w in next_raw]
    max_k = min(_WINDOW_DEDUP_MAX_WORDS, len(prev_norm), len(next_norm))
    overlap_k = 0
    for k in range(max_k, 0, -1):
        tail = prev_norm[-k:]
        head = next_norm[:k]
        if all(tail) and tail == head:
            overlap_k = k
            break
    if overlap_k == 0:
        return next_segments

    if overlap_k == 1:
        windows_overlap = next_win_start < prev_win_end - 0.01
        first_raw = next_raw[0].strip()
        prev_ended_sentence = prev_seg["text"].rstrip().endswith((".", "!", "?", "。", "！", "？"))
        starts_lower = bool(first_raw) and first_raw[0].islower()
        comma_before_clause = (
            first_raw.endswith(",")
            and len(next_raw) >= 2
            and (
                _clean_boundary_token(next_raw[1]) in _BOUNDARY_CONJ_FOLLOWERS
                or next_raw[1][0].islower()
            )
        )
        single_ghost_word = len(next_raw) == 1
        if not (
            windows_overlap
            or starts_lower
            or comma_before_clause
            or single_ghost_word
            or not prev_ended_sentence
        ):
            return next_segments

    if overlap_k >= len(next_raw):
        return next_segments[1:]

    updated = dict(next_seg)
    prev_ended_sentence = prev_seg["text"].rstrip().endswith((".", "!", "?", "。", "！", "？"))
    if next_words:
        spans = _locate_word_char_spans(next_seg["text"], next_words)
        if spans is None:
            return next_segments
        trimmed_words = [dict(w) for w in next_words[overlap_k:]]
        trimmed_text = next_seg["text"][spans[overlap_k][0] :].lstrip(" \t,;:—–-")
        if not trimmed_text or not trimmed_words:
            return next_segments[1:]
        if prev_ended_sentence and trimmed_text[0].islower() and not trimmed_text.startswith("r/"):
            trimmed_text = trimmed_text[0].upper() + trimmed_text[1:]
            first_word = trimmed_words[0]["word"]
            if first_word and first_word[0].islower():
                trimmed_words[0]["word"] = first_word[0].upper() + first_word[1:]
        updated["text"] = trimmed_text
        updated["words"] = trimmed_words
        updated["start"] = round(float(trimmed_words[0]["start"]), 4)
        updated["end"] = round(max(float(trimmed_words[0]["start"]), float(trimmed_words[-1]["end"])), 4)
    else:
        trimmed_text = " ".join(next_raw[overlap_k:]).lstrip(" \t,;:—–-")
        if not trimmed_text:
            return next_segments[1:]
        if prev_ended_sentence and trimmed_text[0].islower() and not trimmed_text.startswith("r/"):
            trimmed_text = trimmed_text[0].upper() + trimmed_text[1:]
        updated["text"] = trimmed_text

    return [updated, *next_segments[1:]]


def normalize_source_results_to_transcript(
    results: Sequence[SourceResult],
    *,
    language: str,
    provider: str,
    backend: str,
    model: str,
    runtime_version: str = "",
) -> dict[str, Any]:
    """Convert ordered SourceResult v1 items into standard WhisperX-compatible JSON."""
    if not isinstance(language, str) or not language.strip():
        raise ValueError("normalized transcript requires a nonempty ISO language code")
    lang_code = language.strip().lower()
    segments: list[dict[str, Any]] = []
    timing_bases: list[str] = []
    prev_win_end: float | None = None

    for item in results:
        if item.status == "failed":
            raise RuntimeError(f"ASR window {item.input_id} failed: {item.error or 'unknown error'}")
        if item.status == "empty" or not item.text.strip():
            continue
        timing_bases.append(item.timing_basis)
        win_start = _finite_time(item.input_range["start"], f"{item.input_id}.start")
        win_end = _finite_time(item.input_range["end"], f"{item.input_id}.end")
        if win_start < 0 or win_end < win_start:
            raise ValueError(f"invalid input_range for {item.input_id}: [{win_start}, {win_end}]")

        window_segments: list[dict[str, Any]] = []
        if item.native_segments:
            for seg in item.native_segments:
                seg_text = seg.text.strip()
                if not seg_text:
                    continue
                seg_start = max(0.0, _finite_time(seg.start, "segment.start"))
                seg_end = max(seg_start, _finite_time(seg.end, "segment.end"))
                words = _sanitize_words(seg.words, seg_start=seg_start, seg_end=seg_end)
                if words and not _words_cover_text(seg_text, words):
                    words = []
                split_segs = split_window_into_sentence_segments(seg_text, words, lang_code) if words else []
                if split_segs:
                    window_segments.extend(split_segs)
                else:
                    window_segments.append(
                        {
                            "start": round(seg_start, 4),
                            "end": round(seg_end, 4),
                            "text": seg_text,
                            "words": words,
                        }
                    )
        else:
            seg_text = item.text.strip()
            words = _sanitize_words(item.native_words, seg_start=win_start, seg_end=win_end)
            if words and not _words_cover_text(seg_text, words):
                words = []
            split_segs = split_window_into_sentence_segments(seg_text, words, lang_code) if words else []
            if split_segs:
                window_segments.extend(split_segs)
            else:
                if words:
                    seg_start = min(win_end, max(win_start, words[0]["start"]))
                    seg_end = max(seg_start, min(win_end, words[-1]["end"]))
                else:
                    seg_start, seg_end = win_start, win_end
                window_segments.append(
                    {
                        "start": round(seg_start, 4),
                        "end": round(seg_end, 4),
                        "text": seg_text,
                        "words": words,
                    }
                )

        if segments and window_segments and prev_win_end is not None:
            window_segments = _dedupe_cross_window_segments(
                segments,
                window_segments,
                prev_win_end=prev_win_end,
                next_win_start=win_start,
            )
        segments.extend(window_segments)
        prev_win_end = win_end

    segments.sort(key=lambda seg: (seg["start"], seg["end"]))

    unique_bases = list(dict.fromkeys(timing_bases))
    if not unique_bases:
        overall_basis = "empty"
    elif len(unique_bases) == 1:
        overall_basis = unique_bases[0]
    else:
        overall_basis = "mixed"

    return {
        "language": lang_code,
        "segments": segments,
        "_asr": {
            "schema_version": 1,
            "provider": provider,
            "backend": backend,
            "model": model,
            "runtime_version": runtime_version,
            "timing_basis": overall_basis,
            "sources": [item.summary_dict() for item in results],
        },
    }
