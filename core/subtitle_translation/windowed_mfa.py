"""Text-first planning and bounded, source-anchored post-translation alignment.

Upgrades over v1:
- Reversible English spoken-form ``.lab`` normalization (numbers/currency/years/
  ordinals/initials/compounds) mapped losslessly back to unchanged display text.
- Configurable acoustic window padding (``MFA_WINDOW_PADDING``) to prevent edge
  syllable clipping on tight ASR boundaries.
- Relaxed acoustic guardrails (``MAX_WINDOW_UNITS=24``, ``MAX_WORD_SECONDS=3.0``,
  ``MAX_WORD_GAP=6.0``) reducing false-positive window rejections.
- 3-tier timing fallback: Windowed MFA (G2P) -> ASR (Parakeet) word timestamps
  preserving split events -> whole-sentence coarse fallback.
"""

from __future__ import annotations

import copy
import math
import time
import uuid
import wave
from pathlib import Path
from typing import Any

from .aligned_transcript import map_display_words, map_expanded_mfa_words, prepare_mfa_lab
from .artifacts import file_sha256, json_sha256, read_json_object, text_sha256
from .mfa import CORPUS_POLICY, MFA_WSL_HF_PROFILE, align_window_corpus, canonical_audio_duration, validate_alignment
from .mfa_pipeline import canonical_audio
from .project_logging import log, logged_stage
from .review_proofread import source_events_are_valid
from .scene_detection import detect_project_scenes
from .sentence_segmenter import segment_spoken_sentences
from .source_alignment import text_tokens
from .source_review import compose_adopted_text
from .subtitle_export import has_subtitle_text, load_transcript
from .transcript_models import SplitEvent, Transcript, TranscriptSegment, TranscriptWord

POLICY = "post-translation-windowed-mfa-v2"
MAX_WINDOW_SECONDS = 60.0
MAX_WINDOW_UNITS = 24
MAX_WORD_SECONDS = 3.0
MAX_WORD_GAP = 6.0
DEFAULT_WINDOW_PADDING = 0.0
DEFAULT_TIGHT_GAP_MERGE_SECONDS = 0.0
ACTIVE_TIGHT_GAP_MERGE_SECONDS = 0.35
MERGE_MIN_CUT_SECONDS = 25.0
HALO_MAX_EXTRA_SECONDS = 25.0
POSTPROCESS_POLICY = "coarse-output-scene-only-v3"
ASR_FALLBACK_BOUNDARY_TOLERANCE = 0.75


def _resolve_window_padding(config: Any) -> float:
    if config is None:
        return DEFAULT_WINDOW_PADDING
    raw = str(config.get("MFA_WINDOW_PADDING", "0.25") or "").strip()
    if not raw:
        return 0.25
    try:
        value = float(raw)
    except ValueError:
        return 0.25
    if not math.isfinite(value):
        return 0.25
    return max(0.0, min(1.0, value))


def _resolve_tight_gap_merge(config: Any) -> float:
    if config is None:
        return DEFAULT_TIGHT_GAP_MERGE_SECONDS
    raw = str(config.get("MFA_MERGE_TIGHT_GAP_SECONDS", "") or "").strip()
    if not raw:
        return ACTIVE_TIGHT_GAP_MERGE_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return ACTIVE_TIGHT_GAP_MERGE_SECONDS
    if not math.isfinite(value):
        return ACTIVE_TIGHT_GAP_MERGE_SECONDS
    return max(0.0, min(2.0, value))


def text_source(review, source):
    text = review["text"]
    if (review["language"] != "en" or text_sha256(text) != review["text_sha256"]
            or compose_adopted_text(review["items"], "en") != (text, review["source_map"])):
        raise ValueError("invalid adopted text for windowed MFA")
    segments = []
    covered = 0
    for span in segment_spoken_sentences(text, language="en"):
        if text[covered:span.start].strip():
            raise ValueError("sentence contexts lost source text")
        start = span.start + len(span.sent) - len(span.sent.lstrip())
        end = span.end - len(span.sent) + len(span.sent.rstrip())
        covered = span.end
        if start == end:
            continue
        entries = [r for r in review["source_map"] if r["range"][0] < end and r["range"][1] > start]
        items = [i for i in review["items"] if i["id"] in {r["id"] for r in entries}]
        if not items:
            raise ValueError("source context has no timing provenance")
        begin, finish = min(i["input_range"][0] for i in items), max(i["input_range"][1] for i in items)
        if (type(begin) not in (int, float) or type(finish) not in (int, float)
                or not math.isfinite(begin) or not math.isfinite(finish) or not 0 <= begin < finish):
            raise ValueError("invalid source coarse timing")
        segment = TranscriptSegment(len(segments) + 1, begin, finish, text[start:end])
        segment.source_range = (start, end)
        segment.source_refs = list(dict.fromkeys(ref for i in items for ref in i["source_refs"]))
        segment.text_origin = "glossary_corrected" if any(i["decision"] == "edit" for i in items) else "glossary_selected"
        segment.segment_timing = {"quality": "pending", "basis": "source_input_range", "text_planned": True}
        segments.append(segment)
    if text[covered:].strip() or not segments:
        raise ValueError("incomplete source sentence contexts")
    raw = copy.deepcopy(source.raw)
    raw.pop("word_segments", None)
    raw["_asr"] = {"schema_version": 2, "pipeline": POLICY, "final_text_sha256": review["text_sha256"],
                   "source_review_generation": review.get("generation", "")}
    return Transcript(source.path, "en", segments, raw)


def load_text_checkpoint(source, review, ctx, force=False):
    identity = json_sha256({"policy": POLICY, "review": review, "source": source.to_json(),
                           "project": ctx.dir, "languages": [ctx.source_lang_code, ctx.target_lang_code]})
    root = Path(ctx.dir) / ".asr_work" / "text_events" / identity
    root.mkdir(parents=True, exist_ok=True)
    path = root / "translated.json"
    fresh = text_source(review, source)
    fresh.raw["_source_first_input"] = identity
    fresh.raw = {k: v for k, v in fresh.to_json().items() if k != "segments"}
    if not force:
        try:
            cached = load_transcript(str(path))
            cached.raw.pop("word_segments", None)
            if (cached.raw == fresh.raw and len(cached.segments) == len(fresh.segments)
                    and all((a.index, a.text, round(a.start, 3), round(a.end, 3), a.source_range, a.source_refs, a.segment_timing)
                            == (b.index, b.text, round(b.start, 3), round(b.end, 3), b.source_range, b.source_refs, b.segment_timing)
                            and not a.words and (source_events_are_valid(a) or not a.split_events)
                            for a, b in zip(cached.segments, fresh.segments, strict=False))):
                return cached, path
        except (OSError, ValueError, TypeError, KeyError, SystemExit):
            # Invalid checkpoints are rebuilt from the immutable adopted text.
            pass
    return fresh, path


def _merge_tight_gap_groups(
    groups: list[dict[str, Any]],
    *,
    merge_tight_gap_seconds: float,
) -> list[dict[str, Any]]:
    """Coalesce adjacent low-pause groups into continuous acoustic runs within window budgets."""
    if merge_tight_gap_seconds <= 0.0 or len(groups) <= 1:
        return groups

    runs: list[list[dict[str, Any]]] = [[groups[0]]]
    for group in groups[1:]:
        prev = runs[-1][-1]
        gap = group["_begin"] - prev["_end"]
        if gap <= merge_tight_gap_seconds:
            runs[-1].append(group)
        else:
            runs.append([group])

    merged: list[dict[str, Any]] = []
    for run in runs:
        pos = 0
        total = len(run)
        while pos < total:
            first = run[pos]
            if not first["eligible"]:
                merged.append(first)
                pos += 1
                continue

            max_end = pos
            run_begin = first["_begin"]
            run_end = first["_end"]
            low = first["low"]
            for candidate in range(pos + 1, total):
                nxt = run[candidate]
                if not nxt["eligible"]:
                    break
                cand_begin = min(run_begin, nxt["_begin"])
                cand_end = max(run_end, nxt["_end"])
                cand_units = nxt["high"] - low + 1
                if cand_end - cand_begin <= MAX_WINDOW_SECONDS and cand_units <= MAX_WINDOW_UNITS:
                    max_end = candidate
                    run_begin, run_end = cand_begin, cand_end
                else:
                    break

            cut = max_end
            if max_end < total - 1 and max_end > pos:
                best_cut = None
                best_key = (-1.0, -1)
                for c in range(pos, max_end + 1):
                    seg_dur = run[c]["_end"] - first["_begin"]
                    if seg_dur < MERGE_MIN_CUT_SECONDS:
                        continue
                    gap_after = max(0.0, run[c + 1]["_begin"] - run[c]["_end"])
                    key = (gap_after, c)
                    if key > best_key:
                        best_key = key
                        best_cut = c
                if best_cut is not None:
                    cut = best_cut

            chunk = run[pos : cut + 1]
            if len(chunk) == 1:
                merged.append(chunk[0])
            else:
                merged.append(
                    {
                        "low": chunk[0]["low"],
                        "high": chunk[-1]["high"],
                        "segments": [sid for g in chunk for sid in g["segments"]],
                        "_begin": min(g["_begin"] for g in chunk),
                        "_end": max(g["_end"] for g in chunk),
                        "eligible": True,
                    }
                )
            pos = cut + 1
    return merged


def plan_windows(
    review,
    segments,
    duration,
    *,
    padding_seconds: float = 0.0,
    merge_tight_gap_seconds: float = 0.0,
):
    """Merge shared/crossed provenance ranges, optional tight-gap runs, and halo context."""
    ranges = review["source_map"]
    items = {i["id"]: i for i in review["items"]}
    total_samples = round(duration * 16000)
    pad_samples = max(0, round(max(0.0, float(padding_seconds)) * 16000))
    groups = []
    for segment in segments:
        start, end = segment.source_range
        indices = [i for i, r in enumerate(ranges) if r["range"][0] < end and r["range"][1] > start]
        if not indices:
            raise ValueError("event context has no source window")
        low, high = min(indices), max(indices)
        if groups and low <= groups[-1]["high"]:
            groups[-1]["high"] = max(high, groups[-1]["high"])
            groups[-1]["segments"].append(segment.index)
        else:
            groups.append({"low": low, "high": high, "segments": [segment.index]})
    for group in groups:
        entries = ranges[group["low"]:group["high"] + 1]
        units = [items[r["id"]] for r in entries]
        begin = min(i["input_range"][0] for i in units)
        end = max(i["input_range"][1] for i in units)
        if not 0 <= begin < end <= duration + 0.001:
            raise ValueError("source timing is outside canonical audio")
        group.update(
            _begin=begin,
            _end=end,
            eligible=end - begin <= MAX_WINDOW_SECONDS and len(units) <= MAX_WINDOW_UNITS,
        )

    groups = _merge_tight_gap_groups(groups, merge_tight_gap_seconds=merge_tight_gap_seconds)

    for idx, group in enumerate(groups):
        low, high = group["low"], group["high"]
        group["source_range"] = [ranges[low]["range"][0], ranges[high]["range"][1]]
        align_low, align_high = low, high
        if merge_tight_gap_seconds > 0.0 and group["eligible"]:
            if idx > 0 and low > 0 and (group["_begin"] - groups[idx - 1]["_end"]) <= merge_tight_gap_seconds:
                left_unit = items[ranges[low - 1]["id"]]
                cand_begin = min(group["_begin"], left_unit["input_range"][0])
                if group["_end"] - cand_begin <= MAX_WINDOW_SECONDS + HALO_MAX_EXTRA_SECONDS:
                    align_low = low - 1
            if (
                idx + 1 < len(groups)
                and high + 1 < len(ranges)
                and (groups[idx + 1]["_begin"] - group["_end"]) <= merge_tight_gap_seconds
            ):
                right_unit = items[ranges[high + 1]["id"]]
                cur_begin = min(
                    items[r["id"]]["input_range"][0] for r in ranges[align_low : align_high + 1]
                )
                cand_end = max(group["_end"], right_unit["input_range"][1])
                if cand_end - cur_begin <= MAX_WINDOW_SECONDS + HALO_MAX_EXTRA_SECONDS:
                    align_high = high + 1
        group["align_low"] = align_low
        group["align_high"] = align_high
        group["align_source_range"] = [ranges[align_low]["range"][0], ranges[align_high]["range"][1]]
        align_units = [items[r["id"]] for r in ranges[align_low : align_high + 1]]
        align_begin = min(i["input_range"][0] for i in align_units)
        align_end = max(i["input_range"][1] for i in align_units)
        group["_raw_start"] = math.floor(align_begin * 16000)
        group["_raw_end"] = min(total_samples, math.ceil(align_end * 16000))

    for idx, group in enumerate(groups):
        raw_start = group.pop("_raw_start")
        raw_end = group.pop("_raw_end")
        align_low = group.pop("align_low")
        align_high = group.pop("align_high")
        left_bound = 0
        if align_low > 0:
            if align_low == group["low"] and idx > 0:
                prev_end_sec = groups[idx - 1]["_end"]
            else:
                prev_end_sec = items[ranges[align_low - 1]["id"]]["input_range"][1]
            prev_raw_end = min(total_samples, math.ceil(prev_end_sec * 16000))
            left_bound = (prev_raw_end + raw_start) // 2 if prev_raw_end <= raw_start else raw_start
        right_bound = total_samples
        if align_high + 1 < len(ranges):
            if align_high == group["high"] and idx + 1 < len(groups):
                next_start_sec = groups[idx + 1]["_begin"]
            else:
                next_start_sec = items[ranges[align_high + 1]["id"]]["input_range"][0]
            next_raw_start = math.floor(next_start_sec * 16000)
            right_bound = (raw_end + next_raw_start) // 2 if raw_end <= next_raw_start else raw_end
        group["start_sample"] = max(0, left_bound, raw_start - pad_samples)
        group["end_sample"] = min(total_samples, right_bound, raw_end + pad_samples)

    for group in groups:
        group.pop("_begin", None)
        group.pop("_end", None)
    return groups


def crop_audio(audio, path, start, end):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{uuid.uuid4().hex}.wav")
    try:
        with wave.open(str(audio), "rb") as source, wave.open(str(temporary), "wb") as target:
            target.setparams(source.getparams())
            source.setpos(start)
            remaining = end - start
            while remaining:
                count = min(remaining, 16000 * 30)
                data = source.readframes(count)
                if len(data) != count * 2:
                    raise ValueError("truncated canonical window")
                target.writeframes(data)
                remaining -= count
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _collect_asr_words(source_transcript: Any) -> list[dict[str, Any]]:
    if source_transcript is None:
        return []
    collected: list[dict[str, Any]] = []
    for seg in getattr(source_transcript, "segments", []):
        for w in getattr(seg, "words", []):
            if (
                w.start is None
                or w.end is None
                or not math.isfinite(w.start)
                or not math.isfinite(w.end)
                or w.end <= w.start
            ):
                continue
            collected.append({"word": w.text, "start": float(w.start), "end": float(w.end)})
    return collected


def _tokens_fuzzy_compatible(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(a) < 4 or len(b) < 4 or abs(len(a) - len(b)) > 1:
        return False
    # Fast Levenshtein <= 1 check
    i = j = diffs = 0
    while i < len(a) and j < len(b):
        if a[i] == b[j]:
            i += 1
            j += 1
        else:
            diffs += 1
            if diffs > 1:
                return False
            if len(a) > len(b):
                i += 1
            elif len(b) > len(a):
                j += 1
            else:
                i += 1
                j += 1
    diffs += (len(a) - i) + (len(b) - j)
    return diffs <= 1


def _fuzzy_dp_project_segment(
    segment: Any,
    candidates: list[dict[str, Any]],
    flat_tokens: list[str],
    token_owner: list[int],
    target_tokens: list[str],
    tokenize,
) -> tuple[list[dict[str, Any]], list[tuple[float, float]]] | None:
    """Bounded monotonic DP alignment (alass-inspired) for Tier-2 fallback when source_review fixed 1-2 typos.

    Maps target tokens to candidate ASR words monotonically; only accepts if >= 70% of target
    tokens match and every split event receives monotonic anchored timing inside the coarse span.
    """
    n_t = len(target_tokens)
    n_c = len(flat_tokens)
    if n_t < 2 or n_c < 2 or n_t * n_c > 40_000:
        return None

    # Semi-global Smith-Waterman-style alignment: free leading/trailing skips in candidates
    # Scores: exact=+3, fuzzy=+1, mismatch=-2, gap_t=-2, gap_c=-1
    dp = [[0] * (n_c + 1) for _ in range(n_t + 1)]
    bt = [[0] * (n_c + 1) for _ in range(n_t + 1)]  # 1=diag, 2=up(skip target), 3=left(skip cand)
    for i in range(1, n_t + 1):
        dp[i][0] = -2 * i
        bt[i][0] = 2

    for i in range(1, n_t + 1):
        ti = target_tokens[i - 1]
        row_dp = dp[i]
        prev_dp = dp[i - 1]
        row_bt = bt[i]
        for j in range(1, n_c + 1):
            cj = flat_tokens[j - 1]
            if ti == cj:
                sub = 3
            elif _tokens_fuzzy_compatible(ti, cj):
                sub = 1
            else:
                sub = -2
            diag = prev_dp[j - 1] + sub
            up = prev_dp[j] - 2
            left = row_dp[j - 1] - 1
            if diag >= up and diag >= left:
                row_dp[j] = diag
                row_bt[j] = 1
            elif up >= left:
                row_dp[j] = up
                row_bt[j] = 2
            else:
                row_dp[j] = left
                row_bt[j] = 3

    best_j = max(range(1, n_c + 1), key=lambda j: dp[n_t][j])
    if dp[n_t][best_j] <= 0:
        return None

    # Backtrack target_index -> candidate_word_index (None if unanchored)
    anchor_word: list[int | None] = [None] * n_t
    matched_count = 0
    i, j = n_t, best_j
    while i > 0:
        move = bt[i][j]
        if move == 1 and j > 0:
            if target_tokens[i - 1] == flat_tokens[j - 1] or _tokens_fuzzy_compatible(target_tokens[i - 1], flat_tokens[j - 1]):
                anchor_word[i - 1] = token_owner[j - 1]
                matched_count += 1
            i -= 1
            j -= 1
        elif move == 2 or j == 0:
            i -= 1
        else:
            j -= 1

    if matched_count / n_t < 0.70:
        return None

    # Build monotonic display word timings for each token in segment.text
    event_times: list[tuple[float, float]] = []
    token_cursor = 0
    prev_ev_end = 0.0
    mapped_words: list[dict[str, Any]] = []
    seg_sa = segment.source_range[0] if segment.source_range is not None else 0

    for event in segment.split_events:
        ev_toks = tokenize(event.en)
        if not ev_toks or token_cursor + len(ev_toks) > n_t:
            return None
        ev_anchors: list[int] = [
            w for k in range(token_cursor, token_cursor + len(ev_toks)) if (w := anchor_word[k]) is not None
        ]
        if not ev_anchors:
            return None
        first_w = candidates[min(ev_anchors)]
        last_w = candidates[max(ev_anchors)]
        ev_start, ev_end = float(first_w["start"]), float(last_w["end"])
        if ev_end <= ev_start or ev_start < prev_ev_end - 0.001:
            return None
        # Clamp tiny rounding overlap
        ev_start = max(ev_start, prev_ev_end)
        if ev_end <= ev_start:
            return None
        event_times.append((ev_start, ev_end))
        prev_ev_end = ev_end

        left, right = event.source_range
        for offset_idx, tok in enumerate(ev_toks):
            w_idx = anchor_word[token_cursor + offset_idx]
            if w_idx is not None:
                w = candidates[w_idx]
                mapped_words.append(
                    {
                        "word": tok,
                        "start": float(w["start"]),
                        "end": float(w["end"]),
                        "source_range": [left + seg_sa, right + seg_sa],
                    }
                )
        token_cursor += len(ev_toks)

    if token_cursor != n_t or not mapped_words:
        return None
    return mapped_words, event_times


def _project_segment_from_asr_words(
    segment: Any,
    asr_words: list[dict[str, Any]],
    tokenize,
) -> tuple[list[dict[str, Any]], list[tuple[float, float]]] | None:
    """Tier-2 fallback: match segment and its split_events onto Parakeet/ASR word timing.

    Prefers an exact, unique contiguous token-sequence match within the segment's
    coarse time envelope (±0.75s). When ``source_review`` fixed 1–2 ASR typos inside
    a window that failed MFA, falls back to bounded monotonic DP alignment (>=70%
    token match, every split event anchored) before giving up to Tier-3 coarse.
    """
    if not asr_words or not segment.split_events:
        return None
    low_t = max(0.0, float(segment.start) - ASR_FALLBACK_BOUNDARY_TOLERANCE)
    high_t = float(segment.end) + ASR_FALLBACK_BOUNDARY_TOLERANCE
    candidates = [w for w in asr_words if w["end"] >= low_t and w["start"] <= high_t]
    if not candidates:
        return None

    target_tokens = tokenize(segment.text)
    if not target_tokens:
        return None

    # Expand candidate words into (token, word_index) pairs for exact contiguous search
    flat_tokens: list[str] = []
    token_owner: list[int] = []
    for idx, item in enumerate(candidates):
        toks = tokenize(item["word"])
        for tok in toks:
            flat_tokens.append(tok)
            token_owner.append(idx)

    needed = len(target_tokens)
    matches: list[tuple[int, int]] = []
    if len(flat_tokens) >= needed:
        for pos in range(len(flat_tokens) - needed + 1):
            if flat_tokens[pos : pos + needed] != target_tokens:
                continue
            # Require match to begin and end cleanly on word boundaries
            if pos > 0 and token_owner[pos] == token_owner[pos - 1]:
                continue
            end_pos = pos + needed
            if end_pos < len(flat_tokens) and token_owner[end_pos - 1] == token_owner[end_pos]:
                continue
            matches.append((token_owner[pos], token_owner[end_pos - 1] + 1))

    if len(matches) != 1:
        if len(matches) == 0:
            return _fuzzy_dp_project_segment(
                segment, candidates, flat_tokens, token_owner, target_tokens, tokenize
            )
        return None

    w_start, w_end = matches[0]
    matched_words = candidates[w_start:w_end]
    # Enforce monotonic ordering on matched ASR words
    prev_end = 0.0
    for item in matched_words:
        if item["start"] < prev_end - 0.001 or item["end"] <= item["start"]:
            return None
        prev_end = item["end"]

    try:
        mapped = map_display_words(segment.text, matched_words, tokenize)
    except ValueError:
        return None

    event_times: list[tuple[float, float]] = []
    prev_ev_end = 0.0
    for event in segment.split_events:
        left, right = event.source_range
        selected = [w for w in mapped if left <= w["source_range"][0] and w["source_range"][1] <= right]
        if not selected or tokenize(" ".join(w["word"] for w in selected)) != tokenize(event.en):
            return None
        ev_start, ev_end = float(selected[0]["start"]), float(selected[-1]["end"])
        if ev_end <= ev_start or ev_start < prev_ev_end - 0.001:
            return None
        event_times.append((ev_start, ev_end))
        prev_ev_end = ev_end

    if segment.source_range is not None:
        sa = segment.source_range[0]
        for w in mapped:
            w["source_range"] = [p + sa for p in w["source_range"]]
    return mapped, event_times


project_segment_from_asr_words = _project_segment_from_asr_words


def _prepare_window_entries(
    windows: list[dict[str, Any]],
    review: dict[str, Any],
    audio: Path,
    audio_hash: str,
    batch_artifact: Any,
    work: Path,
    deadline: float,
    tokenize,
    admission_guard=None,
) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for window in windows:
        if admission_guard:
            admission_guard()
        a, b = window.get("align_source_range") or window["source_range"]
        text = review["text"][a:b]
        lab_text, atom_plan = prepare_mfa_lab(text, tokenize)
        window["lab_text"] = lab_text or text
        window["atom_plan"] = atom_plan
        identity = {
            "policy": POLICY,
            "audio": audio_hash,
            "samples": [window["start_sample"], window["end_sample"]],
            "text": text,
            "lab_text": window["lab_text"],
            "generation": batch_artifact,
        }
        wid = json_sha256(identity)
        root = work / "windows" / wid
        window["id"] = wid
        window["failure"] = "window_limit_exceeded" if window["eligible"] is False else "mfa_project_timeout"
        if window["eligible"] and deadline > time.monotonic():
            crop_audio(audio, root / "input.wav", window["start_sample"], window["end_sample"])
            entries.append({"id": wid, "audio": root / "input.wav", "text": text, "lab_text": window["lab_text"]})
    return entries


def _decode_window_alignment(
    window: dict[str, Any],
    alignment: dict[str, Any] | None,
    review: dict[str, Any],
    runtime: Any,
    tokenize,
) -> tuple[list[dict[str, Any]], str]:
    a, b = window.get("align_source_range") or window["source_range"]
    text = review["text"][a:b]
    lab_text = window["lab_text"]
    atom_plan = window["atom_plan"]
    mapped: list[dict[str, Any]] = []
    failure = window["failure"]
    if alignment is not None:
        failure = alignment.get("reason") or "invalid_window_alignment"
        try:
            if alignment["status"] != "available":
                raise ValueError(failure)
            window_duration = (window["end_sample"] - window["start_sample"]) / 16000
            try:
                words = validate_alignment(
                    {"schema_version": 1, "mfa_version": runtime.version, "words": alignment["words"]},
                    lab_text,
                    window_duration,
                    runtime.version,
                    tokenize,
                )
                used_expanded = True
            except ValueError:
                # Compatibility fallback for unexpanded legacy/fixture alignments
                words = validate_alignment(
                    {"schema_version": 1, "mfa_version": runtime.version, "words": alignment["words"]},
                    text,
                    window_duration,
                    runtime.version,
                    tokenize,
                )
                used_expanded = False
            if (any(w["end"] - w["start"] > MAX_WORD_SECONDS for w in words)
                    or any(y["start"] - x["end"] > MAX_WORD_GAP for x, y in zip(words, words[1:], strict=False))):
                raise ValueError("abnormal_window_timing")
            if used_expanded and atom_plan:
                mapped = map_expanded_mfa_words(text, words, atom_plan, tokenize)
            else:
                mapped = map_display_words(text, words, tokenize)
            for word in mapped:
                word["source_range"] = [p + a for p in word["source_range"]]
                word["start"] += window["start_sample"] / 16000
                word["end"] += window["start_sample"] / 16000
        except (KeyError, TypeError, ValueError) as error:
            mapped, failure = [], str(error)
    return mapped, failure


def align_events(
    transcript,
    review,
    media,
    runtime,
    config,
    ctx,
    admission_guard=None,
    *,
    source_transcript=None,
):
    if admission_guard:
        admission_guard()
    result = copy.deepcopy(transcript)
    local = Path(ctx.dir) / ".asr_work"
    audio = canonical_audio(media, config, local, transcript.raw.get("_batch_artifact", {}), admission_guard)
    audio_hash = file_sha256(audio)
    duration = canonical_audio_duration(audio)
    padding_seconds = _resolve_window_padding(config)
    merge_tight_gap = _resolve_tight_gap_merge(config)
    windows = plan_windows(
        review,
        result.segments,
        duration,
        padding_seconds=padding_seconds,
        merge_tight_gap_seconds=merge_tight_gap,
    )
    deadline = time.monotonic() + max(300.0, 4 * duration)
    aligner_tag = "mfa-wsl-hf" if getattr(runtime, "profile", "") == MFA_WSL_HF_PROFILE else "mfa-window"
    window_policy = {
        "version": POLICY,
        "max_seconds": MAX_WINDOW_SECONDS,
        "max_units": MAX_WINDOW_UNITS,
        "max_word_seconds": MAX_WORD_SECONDS,
        "max_word_gap": MAX_WORD_GAP,
        "padding_samples": round(padding_seconds * 16000),
        "execution": CORPUS_POLICY,
    }
    if merge_tight_gap > 0.0:
        window_policy["merge_tight_gap_seconds"] = merge_tight_gap
    result.raw["_asr"].update(
        aligner=aligner_tag,
        window_policy=window_policy,
        audio_sha256=audio_hash,
        audio_duration=duration,
        window_count=len(windows),
    )
    work = runtime.work_directory / json_sha256(str(Path(ctx.dir).resolve())) if runtime.work_directory else local / "mfa"
    batch_artifact = transcript.raw.get("_batch_artifact", {})
    entries = _prepare_window_entries(
        windows, review, audio, audio_hash, batch_artifact, work, deadline, text_tokens, admission_guard
    )
    remaining = deadline - time.monotonic()
    results = (align_window_corpus(entries, runtime, work, text_tokens, admission_guard=admission_guard, time_budget=remaining)
               if entries and remaining > 0 else {})
    asr_words = _collect_asr_words(
        source_transcript if source_transcript is not None else getattr(transcript, "_asr_fallback_source", None)
    )

    decoded_windows: list[tuple[dict[str, Any], list[dict[str, Any]], str]] = []
    retry_segments = []
    retry_window_indices: set[int] = set()
    segments_by_id = {seg.index: seg for seg in result.segments}

    for idx, window in enumerate(windows):
        if admission_guard:
            admission_guard()
        mapped, failure = _decode_window_alignment(window, results.get(window["id"]), review, runtime, text_tokens)
        decoded_windows.append((window, mapped, failure))
        if not mapped and merge_tight_gap > 0.0 and len(window["segments"]) > 1:
            retry_window_indices.add(idx)
            for sid in window["segments"]:
                if sid in segments_by_id:
                    retry_segments.append(segments_by_id[sid])

    final_windows: list[tuple[dict[str, Any], list[dict[str, Any]], str]] = []
    if retry_segments and deadline > time.monotonic():
        retry_plan = plan_windows(
            review,
            retry_segments,
            duration,
            padding_seconds=padding_seconds,
            merge_tight_gap_seconds=0.0,
        )
        retry_entries = _prepare_window_entries(
            retry_plan, review, audio, audio_hash, batch_artifact, work, deadline, text_tokens, admission_guard
        )
        retry_remaining = deadline - time.monotonic()
        retry_results = (
            align_window_corpus(
                retry_entries, runtime, work, text_tokens, admission_guard=admission_guard, time_budget=retry_remaining
            )
            if retry_entries and retry_remaining > 0
            else {}
        )
        retry_by_seg: dict[int, list[tuple[dict[str, Any], list[dict[str, Any]], str]]] = {}
        for sub_win in retry_plan:
            sub_mapped, sub_failure = _decode_window_alignment(
                sub_win, retry_results.get(sub_win["id"]), review, runtime, text_tokens
            )
            key_sid = sub_win["segments"][0]
            retry_by_seg.setdefault(key_sid, []).append((sub_win, sub_mapped, sub_failure))
        for idx, item in enumerate(decoded_windows):
            if idx not in retry_window_indices:
                final_windows.append(item)
                continue
            emitted_sub = False
            for sid in item[0]["segments"]:
                for sub_item in retry_by_seg.get(sid, ()):
                    final_windows.append(sub_item)
                    emitted_sub = True
            if not emitted_sub:
                final_windows.append(item)
    else:
        final_windows = decoded_windows

    for window, mapped, failure in final_windows:
        if admission_guard:
            admission_guard()
        for segment in result.segments:
            if segment.index not in window["segments"]:
                continue
            sa, sb = segment.source_range
            words = [w for w in mapped if sa <= w["source_range"][0] and w["source_range"][1] <= sb]
            valid = bool(words) and "".join(text_tokens(" ".join(w["word"] for w in words))) == "".join(text_tokens(segment.text))
            event_times = []
            for event in segment.split_events:
                left, right = event.source_range
                selected = [w for w in words if sa + left <= w["source_range"][0] and w["source_range"][1] <= sa + right]
                complete = bool(selected) and text_tokens(" ".join(w["word"] for w in selected)) == text_tokens(event.en)
                valid = valid and complete
                if selected:
                    event_times.append((selected[0]["start"], selected[-1]["end"]))
            if valid:
                coarse_bounds = [segment.start, segment.end]
                for event, (start, end) in zip(segment.split_events, event_times, strict=False):
                    r_start = round(float(start), 3)
                    r_end = max(r_start, round(float(end), 3))
                    event.start, event.end = r_start, r_end
                segment.start = segment.split_events[0].start
                segment.end = segment.split_events[-1].end
                segment.words = [TranscriptWord.from_json(w) for w in words]
                segment.word_timing = {"status": "available", "aligner": aligner_tag}
                segment.segment_timing = {"quality": "aligned", "basis": "mfa_words", "text_planned": True,
                                          "input_range": coarse_bounds}
                continue

            # Tier-2 fallback: preserve split_events using ASR (Parakeet) word timestamps
            asr_projection = _project_segment_from_asr_words(segment, asr_words, text_tokens)
            if asr_projection is not None:
                fb_words, fb_event_times = asr_projection
                coarse_bounds = [segment.start, segment.end]
                for event, (start, end) in zip(segment.split_events, fb_event_times, strict=False):
                    r_start = round(float(start), 3)
                    r_end = max(r_start, round(float(end), 3))
                    event.start, event.end = r_start, r_end
                segment.start = segment.split_events[0].start
                segment.end = segment.split_events[-1].end
                segment.words = [TranscriptWord.from_json(w) for w in fb_words]
                segment.word_timing = {"status": "available", "aligner": "asr-word-fallback"}
                segment.segment_timing = {
                    "quality": "asr_fallback",
                    "basis": "asr_words",
                    "text_planned": True,
                    "input_range": coarse_bounds,
                    "mfa_failure": failure,
                }
                log(
                    "WARNING",
                    f"Warning: MFA #{segment.index}: {failure}; fell back to ASR word timestamps "
                    f"(preserved {len(segment.split_events)} split event(s))",
                )
                continue

            # Tier-3 fallback: whole bilingual sentence at coarse bounds
            coarse_display_en = ""
            if any(ev.display_en for ev in segment.split_events):
                joined_disp = " ".join(ev.display_source_text() for ev in segment.split_events).strip()
                if joined_disp and joined_disp != segment.text.strip():
                    coarse_display_en = joined_disp
            segment.split_events = [SplitEvent(segment.start, segment.end, segment.text, segment.translation,
                                   json_sha256([segment.event_plan_key, "coarse-whole"])[:24], (0, len(segment.text)),
                                   coarse_display_en)]
            segment.words = []
            segment.split_status = "unsplit"
            segment.split_reason = segment.split_reason_detail = ""
            segment.word_timing = {"status": "unavailable", "aligner": aligner_tag}
            segment.segment_timing = {"quality": "coarse", "basis": "source_input_range", "text_planned": True}
            log("WARNING", f'Warning: MFA #{segment.index}: {failure}; keeping whole bilingual sentence at source coarse times')
    if file_sha256(audio) != audio_hash:
        raise ValueError("canonical audio changed during windowed MFA")
    return merge_coarse_overlaps(result, review)


def merge_coarse_overlaps(transcript, review):
    """Project overlapping coarse contexts together, without guessed word times."""
    grouped = []
    for segment in transcript.segments:
        grouped.append(segment)
        while len(grouped) > 1:
            left, right = grouped[-2:]
            if (left.end <= right.start + 0.001 or not any(
                    s.segment_timing.get("quality") == "coarse" for s in (left, right))):
                break
            start, end = left.source_range[0], right.source_range[1]
            merged = copy.deepcopy(left)
            merged.start, merged.end = min(left.start, right.start), max(left.end, right.end)
            merged.text = review["text"][start:end]
            merged.source_range = (start, end)
            merged.source_refs = list(dict.fromkeys(left.source_refs + right.source_refs))
            merged.translation = " ".join([left.translation, right.translation])
            merged.event_plan_key = json_sha256([POSTPROCESS_POLICY, left.event_plan_key, right.event_plan_key, start, end])
            merged.translation_key = json_sha256([merged.event_plan_key, left.translation_key, right.translation_key])
            merged.proofread_key = ""
            merged.words = []
            merged.split_status = "unsplit"
            merged.split_reason = merged.split_reason_detail = ""
            merged.word_timing = {"status": "unavailable", "aligner": "mfa-window"}
            merged.segment_timing = {"quality": "coarse", "basis": "source_input_range", "text_planned": True}
            if right.text_origin == "glossary_corrected":
                merged.text_origin = right.text_origin
            merged.split_events = [SplitEvent(merged.start, merged.end, merged.text, merged.translation,
                                   merged.event_plan_key[:24], (0, len(merged.text)))]
            grouped[-2:] = [merged]
            log("WARNING", f'Warning: MFA coarse overlap: merged contexts #{left.index}/#{right.index}; preserved complete bilingual text')
    transcript.segments = grouped
    return transcript


@logged_stage("mfa")
def finish_timing(
    transcript,
    review,
    media,
    runtime,
    config,
    ctx,
    video,
    options,
    skip,
    force,
    admission_guard=None,
    *,
    source_transcript=None,
):
    options = copy.deepcopy(options)
    timed = align_events(
        transcript,
        review,
        media,
        runtime,
        config,
        ctx,
        admission_guard,
        source_transcript=source_transcript,
    )
    if not skip:
        if admission_guard:
            admission_guard()
        detect_project_scenes(ctx, video, options)
    key = json_sha256({"policy": POLICY, "postprocess": POSTPROCESS_POLICY, "timed": timed.to_json()})
    marker = Path(ctx.dir) / ".asr_work" / "text_events" / (json_sha256(str(Path(ctx.beautified_json).resolve())) + ".timed.json")
    if not force:
        try:
            manifest = read_json_object(marker)
            if manifest["key"] == key and manifest["sha256"] == file_sha256(ctx.beautified_json):
                cached = load_transcript(ctx.beautified_json)
                if all(source_events_are_valid(s) and has_subtitle_text(s.split_events)
                       for s in cached.segments):
                    return cached, marker, key
        except (OSError, ValueError, TypeError, KeyError, SystemExit):
            # A stale timed projection does not invalidate translated text.
            pass
    return timed, marker, key
