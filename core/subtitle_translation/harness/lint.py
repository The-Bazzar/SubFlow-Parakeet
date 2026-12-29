"""Non-blocking surface-quality linters for harness source review and deliverables."""

from __future__ import annotations

import re
from typing import Any

MAX_REPORTED_ERRORS = 30
_COMMON_NON_PROPER_CAPS = frozenset(
    {
        "Most", "When", "At", "This", "That", "There", "Then", "They", "These", "Those",
        "It", "He", "She", "We", "You", "So", "But", "And", "Or", "If", "Because",
        "Although", "However", "Now", "Well", "Here", "What", "Where", "Why", "How",
        "Who", "Which", "For", "From", "With", "Without", "In", "On", "To", "Of", "By",
        "As", "After", "Before", "While", "Until", "Since", "During", "Still", "Even",
        "Just", "Only", "Also", "Maybe", "Perhaps", "Honestly", "Actually", "Basically",
        "Obviously", "Apparently", "Eventually", "Finally", "Suddenly", "Meanwhile",
    }
)
_MID_COMMA_CAP_RE = re.compile(r",\s+([A-Z][a-z]+)\b")
_DUPLICATE_FUNC_WORD_RE = re.compile(
    r"\b(the|a|an|of|to|in|is|was|are|were|it|that|and|for|with|on|at|or|but|from|by)\s+\1\b",
    re.IGNORECASE,
)
_SPOKEN_SUBREDDIT_RE = re.compile(r"\br(?:\s+slash\s+|/slash\s*)[A-Za-z0-9_-]+", re.IGNORECASE)
_CAMEL_LOWER_PREFIX_RE = re.compile(r"^[a-z][A-Z]")
_WORD_COUNT_RE = re.compile(r"[A-Za-z0-9']+")
_ZH_BRACKET_PAIRS: tuple[tuple[str, str], ...] = (("「", "」"), ("《", "》"), ("（", "）"))
_ZH_TRAILING_BAD_PUNC_RE = re.compile(r"[。，,]+(?=[」』》）\"'”’\s]*$)")
_ZH_MID_QUOTE_COMMA_RE = re.compile(r"[，,]\s*」(?=\s*\S)")
_MAX_ZH_EVENT_CHARS = 26
_MAX_EN_EVENT_CHARS = 90
_MIN_ZH_EM_DASH_SENTENCES = 10
_MIN_ZH_EM_DASH_COUNT = 4
_MAX_ZH_EM_DASH_RATIO = 0.08


def lint_bundle_deliverables(
    parsed_rows: dict[int, dict[str, Any]],
    segments_by_id: dict[int, Any],
    *,
    source_lang_code: str,
    target_lang_code: str,
    glossary_markdown: str = "",
) -> list[dict[str, Any]]:
    """Return non-blocking display quality warnings on verified subtitle deliverables."""
    from ..subtitle_qa import audit_bilingual_rows

    warnings: list[dict[str, Any]] = []
    qa_rows: list[dict[str, Any]] = []
    check_en = (source_lang_code or "").strip().lower().startswith("en")
    check_en_target = (target_lang_code or "").strip().lower().startswith("en")
    check_zh = (target_lang_code or "").strip().lower().startswith("zh")
    total_en_quotes = 0
    zh_sentence_count = 0
    zh_em_dash_sentences = 0

    for sid in sorted(parsed_rows):
        row = parsed_rows[sid]
        if check_en:
            if "source_parts" in row:
                en_parts = row.get("display_source_parts") or row["source_parts"]
                en_joined = " ".join(en_parts)
            else:
                seg = segments_by_id.get(sid)
                en_joined = row.get("display_source") or (seg.text if seg is not None else "")
            total_en_quotes += en_joined.count('"')
            snippet = en_joined[:90] + ("..." if len(en_joined) > 90 else "")
            spoken = _SPOKEN_SUBREDDIT_RE.search(en_joined)
            if spoken:
                warnings.append(
                    {
                        "code": "spoken_symbol_in_display",
                        "sentence_id": sid,
                        "message": f"Sentence #{sid} display English still has spoken symbol {spoken.group(0)!r}: {snippet!r}",
                    }
                )
            dup = _DUPLICATE_FUNC_WORD_RE.search(en_joined)
            if dup:
                warnings.append(
                    {
                        "code": "duplicate_word_in_display",
                        "sentence_id": sid,
                        "message": f"Sentence #{sid} display English still has duplicate word {dup.group(0)!r}: {snippet!r}",
                    }
                )
            for match in _MID_COMMA_CAP_RE.finditer(en_joined):
                if match.group(1) in _COMMON_NON_PROPER_CAPS:
                    warnings.append(
                        {
                            "code": "mid_sentence_cap_in_display",
                            "sentence_id": sid,
                            "message": f"Sentence #{sid} display English has stray cap after comma (', {match.group(1)}'): {snippet!r}",
                        }
                    )
                    break
            if "source_parts" in row:
                for idx, part in enumerate(en_parts):
                    en_len = len(str(part).strip())
                    if en_len > _MAX_EN_EVENT_CHARS:
                        warnings.append(
                            {
                                "code": "overlong_en_event",
                                "sentence_id": sid,
                                "event_index": idx,
                                "message": f"Sentence #{sid} part #{idx + 1} English subtitle is long ({en_len} chars > {_MAX_EN_EVENT_CHARS})",
                            }
                        )
                        break

        if check_en_target:
            target_parts_en = [str(p) for p in (row.get("target_parts") or [])]
            for idx, part in enumerate(target_parts_en):
                en_len = len(part.strip())
                if en_len > _MAX_EN_EVENT_CHARS:
                    warnings.append(
                        {
                            "code": "overlong_en_event",
                            "sentence_id": sid,
                            "event_index": idx,
                            "message": f"Sentence #{sid} part #{idx + 1} English subtitle is long ({en_len} chars > {_MAX_EN_EVENT_CHARS})",
                        }
                    )
                    break

        if check_zh:
            whole = str(row.get("whole") or "")
            target_parts = [str(p) for p in (row.get("target_parts") or [])]
            zh_texts = target_parts if target_parts else ([whole] if whole else [])
            if zh_texts:
                zh_sentence_count += 1
                em_dash_total = sum(z.count("——") for z in zh_texts)
                if em_dash_total > 0:
                    zh_em_dash_sentences += 1
                if em_dash_total >= 2:
                    warnings.append(
                        {
                            "code": "paired_em_dash_in_zh",
                            "sentence_id": sid,
                            "message": f"Sentence #{sid} Chinese subtitle uses multiple em-dashes (—— x{em_dash_total}); prefer natural clause breaks over parenthetical dashes",
                        }
                    )
            for left, right in _ZH_BRACKET_PAIRS:
                if whole.count(left) != whole.count(right):
                    warnings.append(
                        {
                            "code": "unbalanced_zh_brackets",
                            "sentence_id": sid,
                            "message": f"Sentence #{sid} Chinese text has unbalanced {left}{right} brackets",
                        }
                    )
                    break
            if any("『" in z or "』" in z for z in zh_texts):
                warnings.append(
                    {
                        "code": "double_corner_brackets_in_zh",
                        "sentence_id": sid,
                        "message": f"Sentence #{sid} Chinese subtitle uses 『』 instead of 「」",
                    }
                )
            for idx, part in enumerate(target_parts):
                stripped_part = part.strip()
                if stripped_part and _ZH_TRAILING_BAD_PUNC_RE.search(stripped_part):
                    warnings.append(
                        {
                            "code": "trailing_zh_punctuation",
                            "sentence_id": sid,
                            "event_index": idx,
                            "message": f"Sentence #{sid} part #{idx + 1} Chinese subtitle ends with trailing period/comma ({stripped_part[-6:]!r})",
                        }
                    )
                    break
            for idx, part in enumerate(target_parts):
                if _ZH_MID_QUOTE_COMMA_RE.search(part):
                    warnings.append(
                        {
                            "code": "english_style_quote_comma_in_zh",
                            "sentence_id": sid,
                            "event_index": idx,
                            "message": f"Sentence #{sid} part #{idx + 1} Chinese subtitle uses English-style comma inside closing quote (，」); omit the comma before 」",
                        }
                    )
                    break
            for idx, part in enumerate(target_parts):
                compact_len = len(re.sub(r"\s+", "", part))
                if compact_len > _MAX_ZH_EVENT_CHARS:
                    warnings.append(
                        {
                            "code": "overlong_target_event",
                            "sentence_id": sid,
                            "event_index": idx,
                            "message": f"Sentence #{sid} part #{idx + 1} Chinese subtitle is long ({compact_len} chars > {_MAX_ZH_EVENT_CHARS})",
                        }
                    )
                    break

    if (
        check_zh
        and zh_sentence_count >= _MIN_ZH_EM_DASH_SENTENCES
        and zh_em_dash_sentences >= _MIN_ZH_EM_DASH_COUNT
        and (zh_em_dash_sentences / zh_sentence_count) >= _MAX_ZH_EM_DASH_RATIO
    ):
        pct = int(round((zh_em_dash_sentences / zh_sentence_count) * 100))
        warnings.append(
            {
                "code": "excessive_em_dash_in_zh",
                "message": (
                    f"Chinese subtitles overuse em-dashes (—— appears in {zh_em_dash_sentences}/"
                    f"{zh_sentence_count} sentences, {pct}%); reserve —— for abrupt interruptions"
                ),
            }
        )

    if check_en and total_en_quotes % 2 == 1:
        warnings.append(
            {
                "code": "unbalanced_quotes_in_display",
                "message": f"Rendered English display track has an odd number of double quotes ({total_en_quotes})",
            }
        )

    for sid in sorted(parsed_rows):
        row = parsed_rows[sid]
        seg = segments_by_id.get(sid)
        src_text = " ".join(row["source_parts"]) if "source_parts" in row else (seg.text if seg is not None else "")
        tgt_text = str(row.get("whole") or "").strip() or " ".join(str(p) for p in (row.get("target_parts") or []))
        qa_rows.append({"id": sid, "source": src_text, "target": tgt_text})
    warnings.extend(
        audit_bilingual_rows(
            qa_rows,
            source_lang=source_lang_code,
            target_lang=target_lang_code,
            glossary_markdown=glossary_markdown,
            max_warnings=MAX_REPORTED_ERRORS,
        )
    )
    return warnings[:MAX_REPORTED_ERRORS]


def lint_english_source(transcript: Any, review_payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Return non-blocking English ASR surface-quality warnings mapped to ASR unit IDs."""
    source_map = review_payload.get("source_map") or []
    warnings: list[dict[str, Any]] = []

    def _unit_ids_for_segment(seg: Any) -> list[int]:
        sr = getattr(seg, "source_range", None)
        if sr is not None and source_map:
            sa, sb = sr
            ids = [int(r["id"]) for r in source_map if r["range"][0] < sb and r["range"][1] > sa]
            if ids:
                return ids
        refs = getattr(seg, "source_refs", None) or []
        parsed: list[int] = []
        for ref in refs:
            tail = str(ref).split(":")[-1]
            if tail.isdigit():
                parsed.append(int(tail))
        return parsed or [int(seg.index)]

    for seg in getattr(transcript, "segments", []):
        txt = (seg.text or "").strip()
        if not txt:
            continue
        unit_ids = _unit_ids_for_segment(seg)
        snippet = txt[:90] + ("..." if len(txt) > 90 else "")

        if txt[0].islower() and not txt.startswith("r/") and not _CAMEL_LOWER_PREFIX_RE.match(txt):
            warnings.append(
                {
                    "code": "lowercase_start",
                    "sentence_id": seg.index,
                    "unit_ids": unit_ids,
                    "message": f"Sentence #{seg.index} starts lowercase (possible false period split in previous unit): {snippet!r}",
                }
            )

        for m in _MID_COMMA_CAP_RE.finditer(txt):
            word = m.group(1)
            if word in _COMMON_NON_PROPER_CAPS:
                warnings.append(
                    {
                        "code": "mid_sentence_cap_after_comma",
                        "sentence_id": seg.index,
                        "unit_ids": unit_ids,
                        "message": f"Sentence #{seg.index} has stray capitalization after comma (', {word}'): {snippet!r}",
                    }
                )
                break

        dup = _DUPLICATE_FUNC_WORD_RE.search(txt)
        if dup:
            warnings.append(
                {
                    "code": "duplicate_adjacent_word",
                    "sentence_id": seg.index,
                    "unit_ids": unit_ids,
                    "message": f"Sentence #{seg.index} has likely ASR duplicate word {dup.group(0)!r}: {snippet!r}",
                }
            )

        sub = _SPOKEN_SUBREDDIT_RE.search(txt)
        if sub:
            warnings.append(
                {
                    "code": "spoken_symbol_form",
                    "sentence_id": seg.index,
                    "unit_ids": unit_ids,
                    "message": f"Sentence #{seg.index} has spoken symbol form {sub.group(0)!r} (consider normalizing in source_review or display_source_parts): {snippet!r}",
                }
            )

        inner = txt[:-1] if txt[-1] in ".!?" else txt
        if len(_WORD_COUNT_RE.findall(inner)) >= 35 and not any(ch in inner for ch in ",;:.?!—–"):
            warnings.append(
                {
                    "code": "long_unpunctuated_run",
                    "sentence_id": seg.index,
                    "unit_ids": unit_ids,
                    "message": f"Sentence #{seg.index} is a long unpunctuated run-on (>=35 words without punctuation): {snippet!r}",
                }
            )

        if len(warnings) >= MAX_REPORTED_ERRORS:
            break

    return warnings
