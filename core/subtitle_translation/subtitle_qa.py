"""Deterministic bilingual subtitle QA and glossary compliance checks.

Inspired by LinguaGacha, GalTransl, and VideoLingo QA gates: catches LLM
degradation/repetition loops, untranslated source leakage, number drift,
visual-width overlength, and glossary terminology violations across both
AI Harness and direct-API workflows.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_CJK_REPEAT_RE = re.compile(r"([\u3400-\u4dbf\u4e00-\u9fff]{3,12})(?:[\s，、,]*\1){2,}")
_LATIN_REPEAT_RE = re.compile(r"\b([A-Za-z]+(?:\s+[A-Za-z]+){1,4})(?:[\s,.;:]*\1){2,}\b", re.IGNORECASE)
_SIGNIFICANT_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_.])\d{2,}(?:[.,]\d+)?%?(?![A-Za-z0-9_])")
_TABLE_ROW_RE = re.compile(r"^\s*\|(.+)\|\s*$")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")
_BULLET_TERM_RE = re.compile(r"^\s*[-*]\s+`?([^:`\->\n]{2,60})`?\s*(?::|：|->|→|=>)\s*(.+?)\s*$")
_PAREN_NOTE_RE = re.compile(r"[（(][^）)]{1,40}[）)]")
_HEADER_WORDS = frozenset({
    "term", "source", "english", "original", "glossary", "原文", "术语", "原词", "英文", "词条",
    "target", "translation", "chinese", "译名", "译文", "中文", "翻译", "说明", "备注", "notes", "note",
})
_ZH_NUMBER_SCALE_WORDS = ("万", "亿", "千", "百", "十", "零", "一", "二", "两", "三", "四", "五", "六", "七", "八", "九")


def visual_width(text: str) -> float:
    """Compute display visual width (CJK/Fullwidth=2.0, Latin/digits=1.0, narrow punct/space=0.5)."""
    width = 0.0
    for ch in text:
        if ch.isspace():
            width += 0.5
            continue
        ea = unicodedata.east_asian_width(ch)
        if ea in {"W", "F"}:
            width += 2.0
        elif ch in ".,;:'\"!|iIl1":
            width += 0.65
        else:
            width += 1.0
    return round(width, 2)


def _clean_term_cell(raw: str) -> str:
    text = raw.strip().strip("`*_\"'「」『』").strip()
    text = _PAREN_NOTE_RE.sub("", text).strip()
    return text


def parse_glossary_terms(markdown: str) -> list[tuple[str, str]]:
    """Extract canonical ``(source_term, target_term)`` pairs from glossary Markdown tables/bullets."""
    if not markdown or not markdown.strip():
        return []
    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for raw_line in markdown.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m_tbl = _TABLE_ROW_RE.match(line)
        if m_tbl:
            cells = [c.strip() for c in m_tbl.group(1).split("|")]
            if len(cells) < 2:
                continue
            if all(_TABLE_SEP_CELL_RE.fullmatch(c.replace(" ", "")) for c in cells if c):
                continue
            src = _clean_term_cell(cells[0])
            tgt = _clean_term_cell(cells[1])
            if not src or not tgt or len(src) < 2:
                continue
            if src.lower() in _HEADER_WORDS or tgt.lower() in _HEADER_WORDS:
                continue
            # Support multi-variant target cells like "译名A / 译名B" -> store primary or pipe-split later
            key = (src.lower(), tgt)
            if key not in seen:
                seen.add(key)
                pairs.append((src, tgt))
            continue

        m_bul = _BULLET_TERM_RE.match(line)
        if m_bul:
            src = _clean_term_cell(m_bul.group(1))
            # Stop target at explanatory em-dash or semicolon if present
            raw_tgt = re.split(r"\s+[—–-]{1,2}\s+|[;；]", m_bul.group(2), maxsplit=1)[0]
            tgt = _clean_term_cell(raw_tgt)
            if not src or not tgt or len(src) < 2 or len(tgt) > 40:
                continue
            if src.lower() in _HEADER_WORDS or tgt.lower() in _HEADER_WORDS:
                continue
            key = (src.lower(), tgt)
            if key not in seen:
                seen.add(key)
                pairs.append((src, tgt))
    return pairs


def detect_repetition_degradation(text: str) -> str | None:
    """Return the repeated phrase if ``text`` shows an LLM repetition/degradation loop."""
    if not text or len(text) < 12:
        return None
    m_cjk = _CJK_REPEAT_RE.search(text)
    if m_cjk:
        return m_cjk.group(1)
    m_lat = _LATIN_REPEAT_RE.search(text)
    if m_lat:
        return m_lat.group(1)
    return None


def detect_untranslated_leakage(
    source: str,
    target: str,
    *,
    source_lang: str = "en",
    target_lang: str = "zh",
) -> bool:
    """Flag target lines that failed to translate long non-CJK prose into Chinese/Japanese/Korean."""
    tgt_lang = (target_lang or "").strip().lower()
    src_lang = (source_lang or "").strip().lower()
    if not tgt_lang.startswith(("zh", "ja", "ko")) or src_lang == tgt_lang:
        return False
    src_words = _LATIN_WORD_RE.findall(source or "")
    if len(src_words) < 6:
        return False
    cjk_count = len(_CJK_CHAR_RE.findall(target or ""))
    tgt_words = _LATIN_WORD_RE.findall(target or "")
    return cjk_count == 0 and len(tgt_words) >= 5


def detect_number_drift(source: str, target: str) -> list[str]:
    """Return significant numeric tokens in ``source`` completely absent from ``target``."""
    if not source or not target:
        return []
    src_nums = _SIGNIFICANT_NUMBER_RE.findall(source)
    if not src_nums:
        return []
    # If target uses Chinese numeral words (e.g. "二十万" for "200,000"), avoid noisy false positives.
    has_chinese_num_conversion = any(ch in target for ch in _ZH_NUMBER_SCALE_WORDS)

    norm_target = target.replace(",", "")
    missing: list[str] = []
    for raw in src_nums:
        digits_only = raw.replace(",", "").rstrip("%")
        if digits_only in norm_target:
            continue
        # Skip large round numbers when Chinese scale words like 万/亿/千 are present
        if has_chinese_num_conversion and (digits_only.endswith("00") or len(digits_only) >= 4):
            continue
        # Skip short two-digit numbers if target uses Chinese numerals
        if has_chinese_num_conversion and len(digits_only) == 2 and "." not in digits_only:
            continue
        if raw not in missing:
            missing.append(raw)
    return missing


def _term_present_in_source(term: str, source: str) -> bool:
    if not term or not source:
        return False
    if _CJK_CHAR_RE.search(term):
        return term in source
    pattern = r"(?<![A-Za-z0-9_])" + re.escape(term) + r"(?![A-Za-z0-9_])"
    return bool(re.search(pattern, source, re.IGNORECASE))


def _target_matches_glossary(target: str, expected_cell: str) -> bool:
    # Allow alternative slash-separated glosses ("译名A / 译名B")
    variants = [v.strip() for v in re.split(r"[/／|｜]", expected_cell) if v.strip()]
    target_lower = target.lower()
    return any(v.lower() in target_lower for v in variants)


def check_glossary_compliance(
    source: str,
    target: str,
    terms: Sequence[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Return glossary ``(source_term, expected_target)`` pairs matched in source but absent in target."""
    if not source or not target or not terms:
        return []
    violations: list[tuple[str, str]] = []
    for src_term, tgt_term in terms:
        # Skip keep-as-is terms if identical
        if _term_present_in_source(src_term, source) and not _target_matches_glossary(target, tgt_term):
            violations.append((src_term, tgt_term))
    return violations


def audit_bilingual_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    source_lang: str = "en",
    target_lang: str = "zh",
    glossary_markdown: str = "",
    max_warnings: int = 30,
) -> list[dict[str, Any]]:
    """Run deterministic QA checks across bilingual rows ``{"id", "source", "target"}``."""
    terms = parse_glossary_terms(glossary_markdown) if glossary_markdown else []
    warnings: list[dict[str, Any]] = []
    for row in rows:
        sid = row.get("id")
        src = str(row.get("source") or "")
        tgt = str(row.get("target") or "")
        if not tgt.strip():
            continue

        rep = detect_repetition_degradation(tgt)
        if rep:
            warnings.append(
                {
                    "code": "repetition_degradation",
                    "sentence_id": sid,
                    "message": f"Sentence #{sid} target contains repeated loop phrase {rep!r}",
                }
            )

        if detect_untranslated_leakage(src, tgt, source_lang=source_lang, target_lang=target_lang):
            warnings.append(
                {
                    "code": "untranslated_target",
                    "sentence_id": sid,
                    "message": f"Sentence #{sid} target appears untranslated ({tgt[:60]!r})",
                }
            )

        if terms:
            for src_term, expected_tgt in check_glossary_compliance(src, tgt, terms)[:2]:
                warnings.append(
                    {
                        "code": "glossary_term_mismatch",
                        "sentence_id": sid,
                        "message": f"Sentence #{sid} contains glossary term {src_term!r} but target omits {expected_tgt!r}",
                    }
                )

        if len(warnings) >= max_warnings:
            break
    return warnings[:max_warnings]


__all__ = [
    "audit_bilingual_rows",
    "check_glossary_compliance",
    "detect_number_drift",
    "detect_repetition_degradation",
    "detect_untranslated_leakage",
    "parse_glossary_terms",
    "visual_width",
]
