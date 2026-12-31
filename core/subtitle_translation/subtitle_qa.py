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
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")
_CJK_REPEAT_RE = re.compile(r"([\u3400-\u4dbf\u4e00-\u9fff]{3,12})(?:[\s，、,]*\1){2,}")
_LATIN_REPEAT_RE = re.compile(r"\b([A-Za-z]+(?:\s+[A-Za-z]+){1,4})(?:[\s,.;:]*\1){2,}\b", re.IGNORECASE)
_TABLE_ROW_RE = re.compile(r"^\s*\|(.+)\|\s*$")
_TABLE_SEP_CELL_RE = re.compile(r"^:?-{2,}:?$")
_BULLET_TERM_RE = re.compile(r"^\s*[-*]\s+`?([^:`\->\n]{2,60})`?\s*(?::|：|->|→|=>)\s*(.+?)\s*$")
_PAREN_NOTE_RE = re.compile(r"[（(][^）)]{1,40}[）)]")
_GLOSSARY_PAREN_ALIAS_RE = re.compile(
    r"(?:可(?:自然)?简称(?:为)?|简称(?:为)?|缩写(?:为)?|亦(?:称(?:为)?|作|熟知为|译作|译为)|又称(?:为)?|或(?:称|作|译为|译作)?|也可(?:译为|译作|简称(?:为)?))"
    r"[:：\s]*([^，,。；;）)]{2,24})"
)
_GLOSSARY_NOTE_ALIAS_RE = re.compile(
    r"(?:后续(?:口播)?(?:可)?(?:自然)?简称(?:为)?|可(?:自然)?简称(?:为)?|简称(?:为)?|亦(?:熟知为|称(?:为)?|译作|译为)|也可(?:自然)?(?:译为|译作|简称(?:为)?))"
    r"[:：\s]*([《「“\"'`]?[^，,。；;）)\s《「“\"'`]{2,24}[》」”\"'`]?)"
)
_GLOSSARY_BOOK_TITLE_RE = re.compile(r"《[^》]{1,20}》")
_GLOSSARY_ACRONYM_RE = re.compile(r"^[A-Z0-9][A-Za-z0-9./+-]{1,12}$")
_ALIAS_STOP_WORDS = frozenset({"中文", "英文", "全称", "简称", "原名", "音译", "意译", "译名", "直译"})
_HEADER_WORDS = frozenset({
    "term", "source", "english", "original", "glossary", "原文", "术语", "原词", "英文", "词条",
    "target", "translation", "chinese", "译名", "译文", "中文", "翻译", "说明", "备注", "notes", "note",
})

_ARABIC_NUM_PART = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_ZH_DIGIT_MAP: dict[str, int] = {
    "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
_ZH_SMALL_UNITS: dict[str, int] = {"十": 10, "百": 100, "千": 1000}
_EN_SCALE_WORDS: dict[str, Decimal] = {
    "thousand": Decimal(1_000),
    "million": Decimal(1_000_000),
    "billion": Decimal(1_000_000_000),
    "trillion": Decimal(1_000_000_000_000),
}
_EN_SCALE_CHARS: dict[str, Decimal] = {
    "k": Decimal(1_000),
    "K": Decimal(1_000),
    "M": Decimal(1_000_000),
    "B": Decimal(1_000_000_000),
    "T": Decimal(1_000_000_000_000),
}
_ZH_SCALE_WORDS: dict[str, Decimal] = {
    "百": Decimal(100),
    "千": Decimal(1_000),
    "万": Decimal(10_000),
    "百万": Decimal(1_000_000),
    "千万": Decimal(10_000_000),
    "亿": Decimal(100_000_000),
    "十亿": Decimal(1_000_000_000),
    "万亿": Decimal(1_000_000_000_000),
}
_ZH_TRAILING_SCALE_RE = re.compile(r"(万亿|十亿|千万|百万|[万亿])$")
_ZH_ADVERB_FEN_RE = re.compile(r"^分(?!钟|秒)")

# Enforce case sensitivity on single-letter scale chars (`500M` yes, `500m` meters no).
_SOURCE_NUM_SENSITIVE_RE = re.compile(
    rf"(?<![A-Za-z0-9_.])(?:"
    rf"(?P<ver_raw>(?:[vV](?=\d+(?:\.\d+){{2,}}))?(?P<ver>\d+(?:\.\d+){{2,}}))(?![A-Za-z0-9_]|\.\d)"
    rf"|(?P<num>{_ARABIC_NUM_PART})"
    rf"(?:\s*(?P<pct>%|％|(?:(?i:percent|per\s+cent))(?![A-Za-z0-9_]))"
    rf"|(?P<mult>[x×X])(?![A-Za-z0-9_])"
    rf"|\s*(?P<scale_word>(?i:trillion|billion|million|thousand))(?![A-Za-z0-9_])"
    rf"|(?P<scale_char>[kKMBT])(?![A-Za-z0-9_]))?"
    rf"(?![A-Za-z0-9_])"
    rf")"
)
_TARGET_NUM_RE = re.compile(
    rf"(?P<pct_hundred>百分百)"
    rf"|百分之(?P<pct_num>{_ARABIC_NUM_PART}|[零〇一二两三四五六七八九十百千万亿]+(?:点[零〇一二三四五六七八九]+)?(?:万亿|十亿|千万|百万|[万亿])?)"
    rf"|(?<![A-Za-z0-9_.])(?P<ver_raw>(?:[vV](?=\d+(?:\.\d+){{2,}}))?(?P<ver>\d+(?:\.\d+){{2,}}))(?![A-Za-z0-9_]|\.\d)"
    rf"|(?<![A-Za-z0-9_.])(?P<num>{_ARABIC_NUM_PART})"
    rf"(?:\s*(?P<pct>%|％|(?:(?i:percent|per\s+cent))(?![A-Za-z0-9_]))"
    rf"|\s*(?P<zh_scale>万亿|十亿|千万|百万|[亿万千百])(?P<zh_scale_mult>倍)?"
    rf"|(?P<en_mult>[x×X])(?![A-Za-z0-9_])"
    rf"|\s*(?P<zh_mult>倍)"
    rf"|\s*(?P<scale_word>(?i:trillion|billion|million|thousand))(?![A-Za-z0-9_])"
    rf"|(?P<scale_char>[kKMBT])(?![A-Za-z0-9_]))?"
    rf"(?![A-Za-z0-9_])"
    rf"|(?P<zh_year>[零〇一二三四五六七八九]{{4}})(?=年)"
    rf"|(?P<zh_num>[零〇一二两三四五六七八九十][零〇一二两三四五六七八九十百千万亿]*(?:点[零〇一二三四五六七八九]+)?(?:万亿|十亿|千万|百万|[万亿])?)"
    rf"(?:\s*(?P<zh_num_pct>%|％)|\s*(?P<zh_num_mult>倍))?"
)

_APPROX_PREFIX_RE = re.compile(r"(?:约|大约|大概|将近|近|约莫|左右|差不多)\s*$")
_APPROX_SUFFIX_RE = re.compile(r"^\s*(?:左右|上下|多|余|来)")
_ZH_NEG_PREFIX_RE = re.compile(r"(?:(?<!正)负|零下)\s*$")
_EN_NEG_WORD_PREFIX_RE = re.compile(r"\b(?:minus|negative)\s+$", re.IGNORECASE)
_EN_BELOW_ZERO_SUFFIX_RE = re.compile(r"^\s*(?:°|degrees?\s+)?below\s+zero\b", re.IGNORECASE)
_ZH_NUMERAL_CHARS = frozenset("零〇一二两三四五六七八九十百千万亿")

_SOURCE_UNIT_SPECS: tuple[tuple[re.Pattern[str], str, str, Decimal | None], ...] = (
    # Speed before distance so "miles per hour" / "km/h" match as speed
    (re.compile(r"^\s*(?:mph|miles?\s+per\s+hour)(?![A-Za-z])", re.IGNORECASE), "speed", "mph", Decimal("1609.344")),
    (re.compile(r"^\s*(?:km/h|kph|kilomet(?:er|re)s?\s+per\s+hour)(?![A-Za-z])", re.IGNORECASE), "speed", "kph", Decimal("1000")),
    # Duration
    (re.compile(r"^\s*(?:seconds?|secs?)(?![A-Za-z])", re.IGNORECASE), "duration", "sec", Decimal("1")),
    (re.compile(r"^\s*(?:minutes?|mins?)(?![A-Za-z])", re.IGNORECASE), "duration", "min", Decimal("60")),
    (re.compile(r"^\s*(?:hours?|hrs?)(?![A-Za-z])", re.IGNORECASE), "duration", "hour", Decimal("3600")),
    (re.compile(r"^\s*(?:days?)(?![A-Za-z])", re.IGNORECASE), "duration", "day", Decimal("86400")),
    (re.compile(r"^\s*(?:weeks?)(?![A-Za-z])", re.IGNORECASE), "duration", "week", Decimal("604800")),
    (re.compile(r"^\s*(?:months?)(?![A-Za-z])", re.IGNORECASE), "duration", "month", None),
    (re.compile(r"^\s*(?:years?)(?![A-Za-z])", re.IGNORECASE), "duration", "year", None),
    # Distance
    (re.compile(r"^\s*(?:mm|millimet(?:er|re)s?)(?![A-Za-z])", re.IGNORECASE), "distance", "mm", Decimal("0.001")),
    (re.compile(r"^\s*(?:cm|centimet(?:er|re)s?)(?![A-Za-z])", re.IGNORECASE), "distance", "cm", Decimal("0.01")),
    (re.compile(r"^\s*(?:km|kilomet(?:er|re)s?)(?![A-Za-z])", re.IGNORECASE), "distance", "km", Decimal("1000")),
    (re.compile(r"^\s*(?:met(?:er|re)s?)(?![A-Za-z])", re.IGNORECASE), "distance", "m", Decimal("1")),
    (re.compile(r"^\s*(?:inches?)(?![A-Za-z])", re.IGNORECASE), "distance", "inch", Decimal("0.0254")),
    (re.compile(r"^\s*(?:feet|foot|ft)(?![A-Za-z])", re.IGNORECASE), "distance", "foot", Decimal("0.3048")),
    (re.compile(r"^\s*(?:yards?|yd)(?![A-Za-z])", re.IGNORECASE), "distance", "yard", Decimal("0.9144")),
    (re.compile(r"^\s*(?:miles?|mi)(?![A-Za-z])", re.IGNORECASE), "distance", "mile", Decimal("1609.344")),
    # Mass
    (re.compile(r"^\s*(?:mg|milligrams?)(?![A-Za-z])", re.IGNORECASE), "mass", "mg", Decimal("0.001")),
    (re.compile(r"^\s*(?:kg|kilograms?)(?![A-Za-z])", re.IGNORECASE), "mass", "kg", Decimal("1000")),
    (re.compile(r"^\s*(?:grams?)(?![A-Za-z])", re.IGNORECASE), "mass", "g", Decimal("1")),
    (re.compile(r"^\s*(?:ounces?|oz)(?![A-Za-z])", re.IGNORECASE), "mass", "oz", Decimal("28.349523125")),
    (re.compile(r"^\s*(?:pounds?|lbs?)(?![A-Za-z])", re.IGNORECASE), "mass", "lb", Decimal("453.59237")),
    (re.compile(r"^\s*(?:tons?|tonnes?)(?![A-Za-z])", re.IGNORECASE), "mass", "ton", Decimal("1000000")),
    # Volume
    (re.compile(r"^\s*(?:ml|millilit(?:er|re)s?)(?![A-Za-z])", re.IGNORECASE), "volume", "ml", Decimal("1")),
    (re.compile(r"^\s*(?:lit(?:er|re)s?)(?![A-Za-z])", re.IGNORECASE), "volume", "l", Decimal("1000")),
    (re.compile(r"^\s*(?:gallons?|gal)(?![A-Za-z])", re.IGNORECASE), "volume", "gal", Decimal("3785.411784")),
    # Temperature (specific scales before generic degrees)
    (re.compile(r"^\s*(?:°\s*F|℉|degrees?\s+fahrenheit|fahrenheit)(?![A-Za-z])", re.IGNORECASE), "temperature", "deg_f", None),
    (re.compile(r"^\s*(?:°\s*C|℃|degrees?\s+celsius|celsius)(?![A-Za-z])", re.IGNORECASE), "temperature", "deg_c", None),
    (re.compile(r"^\s*(?:degrees?|°)(?![A-Za-z])", re.IGNORECASE), "temperature", "deg", None),
)

_TARGET_UNIT_SPECS: tuple[tuple[re.Pattern[str], str, str, Decimal | None], ...] = (
    # Speed before distance
    (re.compile(r"^\s*(?:(?:公里|千米)(?:每小时|/小时|/h)|km/h)(?![A-Za-z])", re.IGNORECASE), "speed", "kph", Decimal("1000")),
    (re.compile(r"^\s*(?:英里(?:每小时|/小时|/h)|mph)(?![A-Za-z])", re.IGNORECASE), "speed", "mph", Decimal("1609.344")),
    # Duration
    (re.compile(r"^\s*(?:秒钟|秒)"), "duration", "sec", Decimal("1")),
    (re.compile(r"^\s*(?:分钟|分(?!之|数|级|类|配|享|析|别|钟|钱|店|部|散|裂|明|毫))"), "duration", "min", Decimal("60")),
    (re.compile(r"^\s*(?:个?小时|钟头)"), "duration", "hour", Decimal("3600")),
    (re.compile(r"^\s*(?:天|日(?!期|本|子|常|历|记|报))"), "duration", "day", Decimal("86400")),
    (re.compile(r"^\s*(?:周|个?星期|个?礼拜)"), "duration", "week", Decimal("604800")),
    (re.compile(r"^\s*个月"), "duration", "month", None),
    (re.compile(r"^\s*(?:年|岁)"), "duration", "year", None),
    # Distance
    (re.compile(r"^\s*(?:毫米|mm(?![A-Za-z]))", re.IGNORECASE), "distance", "mm", Decimal("0.001")),
    (re.compile(r"^\s*(?:厘米|公分|cm(?![A-Za-z]))", re.IGNORECASE), "distance", "cm", Decimal("0.01")),
    (re.compile(r"^\s*(?:公里|千米|km(?![A-Za-z]))", re.IGNORECASE), "distance", "km", Decimal("1000")),
    (re.compile(r"^\s*英寸"), "distance", "inch", Decimal("0.0254")),
    (re.compile(r"^\s*英尺"), "distance", "foot", Decimal("0.3048")),
    (re.compile(r"^\s*(?:英里|迈)"), "distance", "mile", Decimal("1609.344")),
    (re.compile(r"^\s*码"), "distance", "yard", Decimal("0.9144")),
    (re.compile(r"^\s*米(?![粒面粉饭线兰格])"), "distance", "m", Decimal("1")),
    # Mass
    (re.compile(r"^\s*(?:毫克|mg(?![A-Za-z]))", re.IGNORECASE), "mass", "mg", Decimal("0.001")),
    (re.compile(r"^\s*(?:公斤|千克|kg(?![A-Za-z]))", re.IGNORECASE), "mass", "kg", Decimal("1000")),
    (re.compile(r"^\s*克(?![服隆星])"), "mass", "g", Decimal("1")),
    (re.compile(r"^\s*斤"), "mass", "jin", Decimal("500")),
    (re.compile(r"^\s*盎司"), "mass", "oz", Decimal("28.349523125")),
    (re.compile(r"^\s*磅"), "mass", "lb", Decimal("453.59237")),
    (re.compile(r"^\s*吨"), "mass", "ton", Decimal("1000000")),
    # Volume
    (re.compile(r"^\s*(?:毫升|ml(?![A-Za-z]))", re.IGNORECASE), "volume", "ml", Decimal("1")),
    (re.compile(r"^\s*升(?![级高起降华温])"), "volume", "l", Decimal("1000")),
    (re.compile(r"^\s*加仑"), "volume", "gal", Decimal("3785.411784")),
    # Temperature
    (re.compile(r"^\s*(?:华氏度|°\s*F|℉)", re.IGNORECASE), "temperature", "deg_f", None),
    (re.compile(r"^\s*(?:摄氏度|°\s*C|℃)", re.IGNORECASE), "temperature", "deg_c", None),
    (re.compile(r"^\s*(?:度|°)"), "temperature", "deg", None),
)

_ZH_SIMPLE_NUM = rf"(?:{_ARABIC_NUM_PART}|[零〇一二两三四五六七八九十百千万亿]+(?:点[零〇一二三四五六七八九]+)?)"
_ZH_COMPOUND_HM_RE = re.compile(rf"(?P<h>{_ZH_SIMPLE_NUM})\s*个?小时\s*(?:零\s*)?(?P<m>{_ZH_SIMPLE_NUM})\s*分钟?")
_ZH_COMPOUND_MS_RE = re.compile(rf"(?P<m>{_ZH_SIMPLE_NUM})\s*分钟?\s*(?:零\s*)?(?P<s>{_ZH_SIMPLE_NUM})\s*秒钟?")
_ZH_COMPOUND_HALF_H_RE = re.compile(rf"(?P<h>{_ZH_SIMPLE_NUM})\s*个半小时")
_ZH_COMPOUND_HALF_M_RE = re.compile(rf"(?P<m>{_ZH_SIMPLE_NUM})\s*(?:个半分钟|分半)")
_ZH_HALF_HOUR_RE = re.compile(r"(?<![零〇一二两三四五六七八九十百千万亿0-9个])半个?小时")
_ZH_HALF_MIN_RE = re.compile(r"(?<![零〇一二两三四五六七八九十百千万亿0-9个])半分钟")
_ZH_QUARTER_HOUR_RE = re.compile(r"(?P<q>[一三])刻钟")
_EN_COMPOUND_HM_RE = re.compile(
    rf"(?<![A-Za-z0-9_.])(?P<h>{_ARABIC_NUM_PART})\s*(?:hours?|hrs?)\s*(?:and\s+)?(?P<m>{_ARABIC_NUM_PART})\s*(?:minutes?|mins?)(?![A-Za-z])",
    re.IGNORECASE,
)
_EN_COMPOUND_MS_RE = re.compile(
    rf"(?<![A-Za-z0-9_.])(?P<m>{_ARABIC_NUM_PART})\s*(?:minutes?|mins?)\s*(?:and\s+)?(?P<s>{_ARABIC_NUM_PART})\s*(?:seconds?|secs?)(?![A-Za-z])",
    re.IGNORECASE,
)

NumericKey = tuple[str, Decimal | str]


@dataclass
class _QuantityToken:
    raw: str
    kind: str
    value: Decimal | str
    start: int
    end: int
    family: str | None = None
    unit: str | None = None
    base_value: Decimal | None = None
    unit_scale: Decimal | None = None
    approximate: bool = False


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
    text = raw.strip().strip("`*_\"'「」『』“”‘’").strip()
    text = _PAREN_NOTE_RE.sub("", text).strip()
    return text.strip("`*_\"'「」『』“”‘’").strip()


def _clean_alias_candidate(raw: str) -> str:
    text = raw.strip().strip("`*_\"'「」『』“”‘’").strip()
    if len(text) < 2 or len(text) > 24 or text in _ALIAS_STOP_WORDS:
        return ""
    return text


def _extract_glossary_aliases(raw_target: str, note_cell: str = "") -> list[str]:
    aliases: list[str] = []
    seen: set[str] = set()

    def _add(candidate: str) -> None:
        cleaned = _clean_alias_candidate(candidate)
        if not cleaned:
            return
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            aliases.append(cleaned)

    for match in _PAREN_NOTE_RE.finditer(raw_target):
        inner = match.group(0)[1:-1].strip()
        if not inner:
            continue
        alias_hit = _GLOSSARY_PAREN_ALIAS_RE.search(inner)
        if alias_hit:
            _add(alias_hit.group(1))
        for title_match in _GLOSSARY_BOOK_TITLE_RE.finditer(inner):
            _add(title_match.group(0))
        if _GLOSSARY_ACRONYM_RE.fullmatch(inner):
            _add(inner)

    if note_cell:
        for note_match in _GLOSSARY_NOTE_ALIAS_RE.finditer(note_cell):
            _add(note_match.group(1))
    return aliases


def _merge_target_aliases(cleaned_target: str, aliases: Sequence[str]) -> str:
    if not aliases:
        return cleaned_target
    existing = [v.strip() for v in re.split(r"[/／|｜]", cleaned_target) if v.strip()]
    existing_keys = {v.lower() for v in existing}
    extras = [alias for alias in aliases if alias.lower() not in existing_keys]
    if not extras:
        return cleaned_target
    return " / ".join([cleaned_target, *extras])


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
            raw_tgt = cells[1]
            note_cell = " ".join(cells[2:]) if len(cells) >= 3 else ""
            tgt = _clean_term_cell(raw_tgt)
            if not src or not tgt or len(src) < 2:
                continue
            if src.lower() in _HEADER_WORDS or tgt.lower() in _HEADER_WORDS:
                continue
            tgt = _merge_target_aliases(tgt, _extract_glossary_aliases(raw_tgt, note_cell))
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
            parts = re.split(r"\s+[—–-]{1,2}\s+|[;；]", m_bul.group(2), maxsplit=1)
            raw_tgt = parts[0]
            note_part = parts[1] if len(parts) > 1 else ""
            tgt = _clean_term_cell(raw_tgt)
            if not src or not tgt or len(src) < 2 or len(tgt) > 40:
                continue
            if src.lower() in _HEADER_WORDS or tgt.lower() in _HEADER_WORDS:
                continue
            tgt = _merge_target_aliases(tgt, _extract_glossary_aliases(raw_tgt, note_part))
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


def _parse_arabic_decimal(raw: str) -> Decimal | None:
    cleaned = raw.replace(",", "")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def _parse_zh_numeral(text: str) -> Decimal | None:
    """Parse a positional Chinese numeral expression (e.g. '二十万', '三点一四') to an exact Decimal."""
    if not text:
        return None
    if text == "百":
        return Decimal(100)

    trailing_scale = Decimal(1)
    int_and_frac = text
    scale_match = _ZH_TRAILING_SCALE_RE.search(text)
    if scale_match and "点" in text:
        int_and_frac = text[: scale_match.start()]
        trailing_scale = _ZH_SCALE_WORDS[scale_match.group(1)]

    if "点" in int_and_frac:
        parts = int_and_frac.split("点")
        if len(parts) != 2 or not parts[0] or not parts[1]:
            return None
        int_part_str, frac_part_str = parts
    else:
        int_part_str, frac_part_str = int_and_frac, ""

    result = 0
    yi_section = 0
    section = 0
    current = 0
    last_unit = 0
    saw_zero = False
    has_pending_digit = False

    for ch in int_part_str:
        if ch in _ZH_DIGIT_MAP:
            digit = _ZH_DIGIT_MAP[ch]
            if digit == 0:
                if has_pending_digit:
                    section += current
                    current = 0
                last_unit = 0
                saw_zero = True
                has_pending_digit = False
            else:
                if has_pending_digit:
                    return None
                current = digit
                saw_zero = False
                has_pending_digit = True
        elif ch in _ZH_SMALL_UNITS:
            unit = _ZH_SMALL_UNITS[ch]
            if current == 0:
                if saw_zero:
                    return None
                current = 1
            section += current * unit
            current = 0
            last_unit = unit
            saw_zero = False
            has_pending_digit = False
        elif ch == "万":
            section += current
            if section == 0:
                return None
            yi_section += section * 10_000
            section = 0
            current = 0
            last_unit = 10_000
            saw_zero = False
            has_pending_digit = False
        elif ch == "亿":
            yi_section += section + current
            if yi_section == 0:
                return None
            result += yi_section * 100_000_000
            yi_section = 0
            section = 0
            current = 0
            last_unit = 100_000_000
            saw_zero = False
            has_pending_digit = False
        else:
            return None

    if current and not saw_zero and last_unit in (100, 1000, 10_000, 100_000_000):
        current *= last_unit // 10

    value = Decimal(result + yi_section + section + current)
    if frac_part_str:
        frac_digits: list[str] = []
        for ch in frac_part_str:
            digit = _ZH_DIGIT_MAP.get(ch)
            if digit is None:
                return None
            frac_digits.append(str(digit))
        value += Decimal(f"0.{''.join(frac_digits)}")
    return value * trailing_scale


def _match_unit(
    tail: str,
    specs: tuple[tuple[re.Pattern[str], str, str, Decimal | None], ...],
) -> tuple[str, str, Decimal | None, int] | None:
    for pattern, family, unit, scale in specs:
        m = pattern.match(tail)
        if m is not None:
            return family, unit, scale, m.end()
    return None


def _compute_base_value(value: Decimal, family: str | None, unit: str | None, scale: Decimal | None) -> Decimal | None:
    if family is None:
        return None
    if family == "temperature":
        if unit == "deg_f":
            return (value - Decimal(32)) * Decimal(5) / Decimal(9)
        return value
    if scale is not None:
        return value * scale
    return None


def _has_unary_minus_source(text: str, start: int) -> bool:
    if start > 0 and text[start - 1] in ("-", "−"):
        if start == 1:
            return True
        prev = text[start - 2]
        if prev.isalnum() or prev == "_":
            return False
        if prev.isspace():
            before_space = text[: start - 1].rstrip()
            if before_space and before_space[-1].isdigit():
                return False
        return True
    return bool(_EN_NEG_WORD_PREFIX_RE.search(text[:start]))


def _has_unary_minus_target(text: str, start: int) -> bool:
    if _ZH_NEG_PREFIX_RE.search(text[:start]):
        return True
    if start > 0 and text[start - 1] in ("-", "−"):
        if start == 1:
            return True
        prev = text[start - 2]
        if prev.isdigit() or ("A" <= prev <= "Z") or ("a" <= prev <= "z") or prev in _ZH_NUMERAL_CHARS:
            return False
        if prev.isspace():
            before_space = text[: start - 1].rstrip()
            if before_space and (before_space[-1].isdigit() or before_space[-1] in _ZH_NUMERAL_CHARS):
                return False
        return True
    return False


def _parse_simple_zh_or_arabic(raw: str) -> Decimal | None:
    if not raw:
        return None
    return _parse_arabic_decimal(raw) if raw[0].isdigit() else _parse_zh_numeral(raw)


def _extract_source_tokens(source: str) -> list[_QuantityToken]:
    tokens: list[_QuantityToken] = []
    compound_spans: list[tuple[int, int]] = []
    for pattern, unit_a_sec, unit_b_sec in (
        (_EN_COMPOUND_HM_RE, Decimal(3600), Decimal(60)),
        (_EN_COMPOUND_MS_RE, Decimal(60), Decimal(1)),
    ):
        for m in pattern.finditer(source):
            a_val = _parse_arabic_decimal(m.group(1))
            b_val = _parse_arabic_decimal(m.group(2))
            if a_val is None or b_val is None:
                continue
            total_sec = a_val * unit_a_sec + b_val * unit_b_sec
            compound_spans.append((m.start(), m.end()))
            tokens.append(
                _QuantityToken(
                    raw=m.group(0),
                    kind="plain",
                    value=total_sec,
                    start=m.start(),
                    end=m.end(),
                    family="duration",
                    unit="compound_duration",
                    base_value=total_sec,
                    unit_scale=Decimal(1),
                )
            )

    for match in _SOURCE_NUM_SENSITIVE_RE.finditer(source):
        if any(cs <= match.start() and match.end() <= ce for cs, ce in compound_spans):
            continue
        if match.group("ver") is not None:
            tokens.append(
                _QuantityToken(
                    raw=match.group("ver_raw"),
                    kind="version",
                    value=match.group("ver"),
                    start=match.start(),
                    end=match.end(),
                )
            )
            continue
        raw_num = match.group("num")
        value = _parse_arabic_decimal(raw_num)
        if value is None:
            continue
        cleaned_num = raw_num.replace(",", "")
        int_digits = cleaned_num.split(".", 1)[0]
        is_decimal = "." in cleaned_num
        is_significant = len(int_digits) >= 2 or is_decimal
        is_neg = _has_unary_minus_source(source, match.start())
        tail = source[match.end() :]
        if not is_neg and _EN_BELOW_ZERO_SUFFIX_RE.match(tail):
            is_neg = True

        if match.group("pct") is not None:
            signed_val = -value if is_neg else value
            raw_label = f"-{match.group(0)}" if is_neg and not match.group(0).startswith(("-", "−")) else match.group(0)
            tokens.append(
                _QuantityToken(raw=raw_label, kind="percent", value=signed_val, start=match.start(), end=match.end())
            )
        elif match.group("mult") is not None:
            if is_significant:
                tokens.append(
                    _QuantityToken(raw=match.group(0), kind="multiplier", value=value, start=match.start(), end=match.end())
                )
        elif match.group("scale_word") is not None:
            scale = _EN_SCALE_WORDS[match.group("scale_word").lower()]
            signed_val = -(value * scale) if is_neg else (value * scale)
            raw_label = f"-{match.group(0)}" if is_neg and not match.group(0).startswith(("-", "−")) else match.group(0)
            tokens.append(
                _QuantityToken(raw=raw_label, kind="plain", value=signed_val, start=match.start(), end=match.end())
            )
        elif match.group("scale_char") is not None:
            scale = _EN_SCALE_CHARS[match.group("scale_char")]
            signed_val = -(value * scale) if is_neg else (value * scale)
            raw_label = f"-{match.group(0)}" if is_neg and not match.group(0).startswith(("-", "−")) else match.group(0)
            tokens.append(
                _QuantityToken(raw=raw_label, kind="plain", value=signed_val, start=match.start(), end=match.end())
            )
        else:
            unit_match = _match_unit(tail, _SOURCE_UNIT_SPECS)
            if not is_significant and not (is_neg and unit_match is not None and unit_match[0] == "temperature"):
                continue
            signed_val = -value if is_neg else value
            raw_label = f"-{raw_num}" if is_neg else raw_num
            family = unit_match[0] if unit_match else None
            unit = unit_match[1] if unit_match else None
            unit_scale = unit_match[2] if unit_match else None
            end_pos = match.end() + (unit_match[3] if unit_match else 0)
            base_val = _compute_base_value(signed_val, family, unit, unit_scale)
            tokens.append(
                _QuantityToken(
                    raw=raw_label,
                    kind="plain",
                    value=signed_val,
                    start=match.start(),
                    end=end_pos,
                    family=family,
                    unit=unit,
                    base_value=base_val,
                    unit_scale=unit_scale,
                )
            )
    return tokens


def _extract_target_tokens(target: str) -> list[_QuantityToken]:
    tokens: list[_QuantityToken] = []
    for match in _TARGET_NUM_RE.finditer(target):
        if match.group("pct_hundred") is not None:
            tokens.append(
                _QuantityToken(raw=match.group(0), kind="percent", value=Decimal(100), start=match.start(), end=match.end())
            )
            continue
        pct_num = match.group("pct_num")
        if pct_num is not None:
            val = _parse_simple_zh_or_arabic(pct_num)
            if val is not None:
                is_neg = _has_unary_minus_target(target, match.start())
                tokens.append(
                    _QuantityToken(
                        raw=match.group(0),
                        kind="percent",
                        value=-val if is_neg else val,
                        start=match.start(),
                        end=match.end(),
                    )
                )
            continue
        if match.group("ver") is not None:
            tokens.append(
                _QuantityToken(
                    raw=match.group("ver_raw"),
                    kind="version",
                    value=match.group("ver"),
                    start=match.start(),
                    end=match.end(),
                )
            )
            continue

        raw_num = match.group("num")
        if raw_num is not None:
            val = _parse_arabic_decimal(raw_num)
            if val is None:
                continue
            is_neg = _has_unary_minus_target(target, match.start())
            if match.group("pct") is not None:
                tokens.append(
                    _QuantityToken(
                        raw=match.group(0),
                        kind="percent",
                        value=-val if is_neg else val,
                        start=match.start(),
                        end=match.end(),
                    )
                )
            elif match.group("zh_scale") is not None:
                scaled = val * _ZH_SCALE_WORDS[match.group("zh_scale")]
                kind = "multiplier" if match.group("zh_scale_mult") else "plain"
                signed = -scaled if (is_neg and kind == "plain") else scaled
                unit_match = _match_unit(target[match.end() :], _TARGET_UNIT_SPECS) if kind == "plain" else None
                family, unit, unit_scale, end_ext = unit_match if unit_match else (None, None, None, 0)
                approx = bool(_APPROX_PREFIX_RE.search(target[: match.start()]) or _APPROX_SUFFIX_RE.match(target[match.end() + end_ext :]))
                tokens.append(
                    _QuantityToken(
                        raw=match.group(0),
                        kind=kind,
                        value=signed,
                        start=match.start(),
                        end=match.end() + end_ext,
                        family=family,
                        unit=unit,
                        base_value=_compute_base_value(signed, family, unit, unit_scale),
                        unit_scale=unit_scale,
                        approximate=approx,
                    )
                )
            elif match.group("en_mult") is not None or match.group("zh_mult") is not None:
                tokens.append(
                    _QuantityToken(raw=match.group(0), kind="multiplier", value=val, start=match.start(), end=match.end())
                )
            elif match.group("scale_word") is not None:
                scaled = val * _EN_SCALE_WORDS[match.group("scale_word").lower()]
                signed = -scaled if is_neg else scaled
                tokens.append(
                    _QuantityToken(raw=match.group(0), kind="plain", value=signed, start=match.start(), end=match.end())
                )
            elif match.group("scale_char") is not None:
                scaled = val * _EN_SCALE_CHARS[match.group("scale_char")]
                signed = -scaled if is_neg else scaled
                tokens.append(
                    _QuantityToken(raw=match.group(0), kind="plain", value=signed, start=match.start(), end=match.end())
                )
            else:
                signed = -val if is_neg else val
                unit_match = _match_unit(target[match.end() :], _TARGET_UNIT_SPECS)
                family, unit, unit_scale, end_ext = unit_match if unit_match else (None, None, None, 0)
                approx = bool(_APPROX_PREFIX_RE.search(target[: match.start()]) or _APPROX_SUFFIX_RE.match(target[match.end() + end_ext :]))
                tokens.append(
                    _QuantityToken(
                        raw=match.group(0),
                        kind="plain",
                        value=signed,
                        start=match.start(),
                        end=match.end() + end_ext,
                        family=family,
                        unit=unit,
                        base_value=_compute_base_value(signed, family, unit, unit_scale),
                        unit_scale=unit_scale,
                        approximate=approx,
                    )
                )
            continue

        zh_year = match.group("zh_year")
        if zh_year is not None:
            digits = "".join(str(_ZH_DIGIT_MAP[ch]) for ch in zh_year)
            tokens.append(
                _QuantityToken(
                    raw=zh_year,
                    kind="plain",
                    value=Decimal(digits),
                    start=match.start(),
                    end=match.end(),
                    family="duration",
                    unit="year",
                )
            )
            continue

        zh_num = match.group("zh_num")
        if zh_num is not None:
            if zh_num == "十" and _ZH_ADVERB_FEN_RE.match(target[match.end() :]):
                continue
            val = _parse_zh_numeral(zh_num)
            if val is None:
                continue
            is_neg = _has_unary_minus_target(target, match.start())
            if match.group("zh_num_pct") is not None:
                tokens.append(
                    _QuantityToken(
                        raw=match.group(0),
                        kind="percent",
                        value=-val if is_neg else val,
                        start=match.start(),
                        end=match.end(),
                    )
                )
            elif match.group("zh_num_mult") is not None:
                tokens.append(
                    _QuantityToken(raw=match.group(0), kind="multiplier", value=val, start=match.start(), end=match.end())
                )
            else:
                signed = -val if is_neg else val
                unit_match = _match_unit(target[match.end() :], _TARGET_UNIT_SPECS)
                family, unit, unit_scale, end_ext = unit_match if unit_match else (None, None, None, 0)
                approx = bool(_APPROX_PREFIX_RE.search(target[: match.start()]) or _APPROX_SUFFIX_RE.match(target[match.end() + end_ext :]))
                tokens.append(
                    _QuantityToken(
                        raw=match.group(0),
                        kind="plain",
                        value=signed,
                        start=match.start(),
                        end=match.end() + end_ext,
                        family=family,
                        unit=unit,
                        base_value=_compute_base_value(signed, family, unit, unit_scale),
                        unit_scale=unit_scale,
                        approximate=approx,
                    )
                )

    # Extract compound Chinese durations (e.g. 1小时30分钟, 一个半小时, 半小时, 1分30秒)
    for m in _ZH_COMPOUND_HM_RE.finditer(target):
        h_val = _parse_simple_zh_or_arabic(m.group("h"))
        m_val = _parse_simple_zh_or_arabic(m.group("m"))
        if h_val is not None and m_val is not None:
            total = h_val * Decimal(3600) + m_val * Decimal(60)
            approx = bool(_APPROX_PREFIX_RE.search(target[: m.start()]) or _APPROX_SUFFIX_RE.match(target[m.end() :]))
            tokens.append(
                _QuantityToken(
                    raw=m.group(0),
                    kind="plain",
                    value=total,
                    start=m.start(),
                    end=m.end(),
                    family="duration",
                    unit="compound_duration",
                    base_value=total,
                    unit_scale=Decimal(60),
                    approximate=approx,
                )
            )
    for m in _ZH_COMPOUND_MS_RE.finditer(target):
        m_val = _parse_simple_zh_or_arabic(m.group("m"))
        s_val = _parse_simple_zh_or_arabic(m.group("s"))
        if m_val is not None and s_val is not None:
            total = m_val * Decimal(60) + s_val
            approx = bool(_APPROX_PREFIX_RE.search(target[: m.start()]) or _APPROX_SUFFIX_RE.match(target[m.end() :]))
            tokens.append(
                _QuantityToken(
                    raw=m.group(0),
                    kind="plain",
                    value=total,
                    start=m.start(),
                    end=m.end(),
                    family="duration",
                    unit="compound_duration",
                    base_value=total,
                    unit_scale=Decimal(1),
                    approximate=approx,
                )
            )
    for m in _ZH_COMPOUND_HALF_H_RE.finditer(target):
        h_val = _parse_simple_zh_or_arabic(m.group("h"))
        if h_val is not None:
            total = (h_val + Decimal("0.5")) * Decimal(3600)
            approx = bool(_APPROX_PREFIX_RE.search(target[: m.start()]) or _APPROX_SUFFIX_RE.match(target[m.end() :]))
            tokens.append(
                _QuantityToken(
                    raw=m.group(0),
                    kind="plain",
                    value=total,
                    start=m.start(),
                    end=m.end(),
                    family="duration",
                    unit="compound_duration",
                    base_value=total,
                    unit_scale=Decimal(1800),
                    approximate=approx,
                )
            )
    for m in _ZH_COMPOUND_HALF_M_RE.finditer(target):
        m_val = _parse_simple_zh_or_arabic(m.group("m"))
        if m_val is not None:
            total = (m_val + Decimal("0.5")) * Decimal(60)
            approx = bool(_APPROX_PREFIX_RE.search(target[: m.start()]) or _APPROX_SUFFIX_RE.match(target[m.end() :]))
            tokens.append(
                _QuantityToken(
                    raw=m.group(0),
                    kind="plain",
                    value=total,
                    start=m.start(),
                    end=m.end(),
                    family="duration",
                    unit="compound_duration",
                    base_value=total,
                    unit_scale=Decimal(30),
                    approximate=approx,
                )
            )
    for pattern, total_sec in ((_ZH_HALF_HOUR_RE, Decimal(1800)), (_ZH_HALF_MIN_RE, Decimal(30))):
        for m in pattern.finditer(target):
            approx = bool(_APPROX_PREFIX_RE.search(target[: m.start()]) or _APPROX_SUFFIX_RE.match(target[m.end() :]))
            tokens.append(
                _QuantityToken(
                    raw=m.group(0),
                    kind="plain",
                    value=total_sec,
                    start=m.start(),
                    end=m.end(),
                    family="duration",
                    unit="compound_duration",
                    base_value=total_sec,
                    unit_scale=total_sec,
                    approximate=approx,
                )
            )
    for m in _ZH_QUARTER_HOUR_RE.finditer(target):
        q = Decimal(1) if m.group("q") == "一" else Decimal(3)
        total_sec = q * Decimal(900)
        tokens.append(
            _QuantityToken(
                raw=m.group(0),
                kind="plain",
                value=total_sec,
                start=m.start(),
                end=m.end(),
                family="duration",
                unit="compound_duration",
                base_value=total_sec,
                unit_scale=Decimal(900),
            )
        )
    return tokens


def _spans_overlap(a: _QuantityToken, b: _QuantityToken) -> bool:
    return a.start < b.end and b.start < a.end


def _units_exact_compatible(src: _QuantityToken, tgt: _QuantityToken) -> bool:
    if src.family is None or tgt.family is None:
        return True
    if src.family != tgt.family:
        return False
    if src.unit == tgt.unit:
        return True
    # Generic "degrees" / "度" is compatible with either Celsius or Fahrenheit when value is identical
    return src.family == "temperature" and (src.unit == "deg" or tgt.unit == "deg")


def _is_valid_unit_conversion(src: _QuantityToken, tgt: _QuantityToken) -> bool:
    if src.kind != "plain" or tgt.kind != "plain":
        return False
    if src.family is None or tgt.family is None or src.family != tgt.family:
        return False
    if src.base_value is None or tgt.base_value is None:
        return False
    if src.unit == tgt.unit and src.unit != "compound_duration":
        return False
    if src.family == "temperature":
        # Only allow genuine scale conversion (F <-> C/generic 度), not arbitrary +/- drift
        if not ((src.unit == "deg_f" and tgt.unit in ("deg_c", "deg")) or (tgt.unit == "deg_f" and src.unit in ("deg_c", "deg"))):
            return False
        diff = abs(tgt.base_value - src.base_value)
        tol = max(Decimal("3.0"), abs(src.base_value) * Decimal("0.15"))
        return diff <= tol
    if src.family == "duration":
        if src.base_value <= 0 or tgt.base_value <= 0:
            return False
        diff = abs(tgt.base_value - src.base_value)
        rel_tol = Decimal("0.15") if tgt.approximate else Decimal("0.02")
        abs_tol = Decimal("1")
        return diff <= max(src.base_value * rel_tol, abs_tol)
    # Linear physical units: distance, speed, mass, volume
    if src.base_value <= 0 or tgt.base_value <= 0:
        return False
    diff = abs(tgt.base_value - src.base_value)
    rel_tol = Decimal("0.20") if tgt.approximate else Decimal("0.10")
    unit_tol = (tgt.unit_scale or Decimal(0)) * (Decimal("1") if tgt.approximate else Decimal("0.5"))
    return diff <= max(src.base_value * rel_tol, unit_tol)


def _mark_consumed(idx: int, tgt_tokens: list[_QuantityToken], used: set[int]) -> None:
    chosen = tgt_tokens[idx]
    used.add(idx)
    for other_idx, other in enumerate(tgt_tokens):
        if other_idx not in used and _spans_overlap(chosen, other):
            used.add(other_idx)


def detect_number_drift(source: str, target: str) -> list[str]:
    """Return significant numeric tokens in ``source`` missing or altered in ``target``."""
    if not source or not target:
        return []
    src_tokens = _extract_source_tokens(source)
    if not src_tokens:
        return []
    tgt_tokens = _extract_target_tokens(target)
    used: set[int] = set()
    missing: list[str] = []

    for src in src_tokens:
        # Pass 1: exact (kind, value) + exact unit match (highest priority)
        matched_idx: int | None = None
        if src.unit != "compound_duration":
            for idx, tgt in enumerate(tgt_tokens):
                if idx in used or tgt.unit == "compound_duration":
                    continue
                if tgt.kind == src.kind and tgt.value == src.value and src.unit is not None and tgt.unit == src.unit:
                    matched_idx = idx
                    break
            # Pass 2: exact (kind, value) + compatible unit (e.g. unitless target or generic "度")
            if matched_idx is None:
                for idx, tgt in enumerate(tgt_tokens):
                    if idx in used or tgt.unit == "compound_duration":
                        continue
                    if tgt.kind == src.kind and tgt.value == src.value and _units_exact_compatible(src, tgt):
                        matched_idx = idx
                        break
        # Pass 3: numerically validated physical/duration unit conversion
        if matched_idx is None:
            for idx, tgt in enumerate(tgt_tokens):
                if idx in used:
                    continue
                if _is_valid_unit_conversion(src, tgt):
                    matched_idx = idx
                    break
        if matched_idx is not None:
            _mark_consumed(matched_idx, tgt_tokens, used)
        else:
            missing.append(src.raw)
    return missing


def _term_present_in_source(term: str, source: str) -> bool:
    if not term or not source:
        return False
    if _CJK_CHAR_RE.search(term):
        return term in source
    pattern = r"(?<![A-Za-z0-9_])" + re.escape(term) + r"(?![A-Za-z0-9_])"
    return bool(re.search(pattern, source, re.IGNORECASE))


def _target_matches_glossary(target: str, expected_cell: str) -> bool:
    # Allow alternative slash-separated glosses ("译名A / 译名B") and Pangu spacing differences in CJK terms
    variants = [v.strip() for v in re.split(r"[/／|｜]", expected_cell) if v.strip()]
    target_lower = target.lower()
    target_compact: str | None = None
    for variant in variants:
        v_lower = variant.lower()
        if v_lower in target_lower:
            return True
        if _CJK_CHAR_RE.search(variant):
            if target_compact is None:
                target_compact = re.sub(r"\s+", "", target_lower)
            if re.sub(r"\s+", "", v_lower) in target_compact:
                return True
    return False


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


def audit_bilingual_row(
    source: str,
    target: str,
    *,
    source_lang: str = "en",
    target_lang: str = "zh",
    terms: Sequence[tuple[str, str]] = (),
    check_number_drift: bool = True,
    max_visual_width: float = 0.0,
) -> list[dict[str, str]]:
    """Run deterministic QA checks on a single bilingual ``(source, target)`` pair."""
    if not (target or "").strip():
        return []
    findings: list[dict[str, str]] = []

    rep = detect_repetition_degradation(target)
    if rep:
        findings.append(
            {
                "code": "repetition_degradation",
                "severity": "danger",
                "label": "重复循环",
                "message": f"target contains repeated loop phrase {rep!r}",
            }
        )

    if detect_untranslated_leakage(source, target, source_lang=source_lang, target_lang=target_lang):
        findings.append(
            {
                "code": "untranslated_target",
                "severity": "danger",
                "label": "疑似漏译",
                "message": f"target appears untranslated ({target[:60]!r})",
            }
        )

    if check_number_drift:
        missing_numbers = detect_number_drift(source, target)
        if missing_numbers:
            findings.append(
                {
                    "code": "number_drift",
                    "severity": "warn",
                    "label": "数字偏差",
                    "message": f"target omits source numbers {missing_numbers!r}",
                }
            )

    if terms:
        for src_term, expected_tgt in check_glossary_compliance(source, target, terms)[:2]:
            findings.append(
                {
                    "code": "glossary_term_mismatch",
                    "severity": "warn",
                    "label": "术语不一致",
                    "message": f"contains glossary term {src_term!r} but target omits {expected_tgt!r}",
                }
            )

    if max_visual_width > 0:
        width = visual_width(target)
        if width > max_visual_width:
            findings.append(
                {
                    "code": "overwide_target",
                    "severity": "warn",
                    "label": "字幕过宽",
                    "message": f"target visual width {width:g} exceeds {max_visual_width:g}",
                }
            )

    return findings


def audit_bilingual_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    source_lang: str = "en",
    target_lang: str = "zh",
    glossary_markdown: str = "",
    max_warnings: int = 30,
    check_number_drift: bool = True,
    max_visual_width: float = 0.0,
) -> list[dict[str, Any]]:
    """Run deterministic QA checks across bilingual rows ``{"id", "source", "target"}``."""
    terms = parse_glossary_terms(glossary_markdown) if glossary_markdown else []
    warnings: list[dict[str, Any]] = []
    for row in rows:
        sid = row.get("id")
        src = str(row.get("source") or "")
        tgt = str(row.get("target") or "")
        for finding in audit_bilingual_row(
            src,
            tgt,
            source_lang=source_lang,
            target_lang=target_lang,
            terms=terms,
            check_number_drift=check_number_drift,
            max_visual_width=max_visual_width,
        ):
            warnings.append(
                {
                    "code": finding["code"],
                    "sentence_id": sid,
                    "message": f"Sentence #{sid} {finding['message']}",
                }
            )
            if len(warnings) >= max_warnings:
                return warnings[:max_warnings]
    return warnings[:max_warnings]


__all__ = [
    "audit_bilingual_row",
    "audit_bilingual_rows",
    "check_glossary_compliance",
    "detect_number_drift",
    "detect_repetition_degradation",
    "detect_untranslated_leakage",
    "parse_glossary_terms",
    "visual_width",
]
