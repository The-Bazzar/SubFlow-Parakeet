"""Chinese subtitle punctuation normalizer with span protection for technical literals."""

from __future__ import annotations

import re
from collections.abc import Mapping
from ipaddress import IPv6Address

_CJK_RANGE = r"\u3400-\u4dbf\u4e00-\u9fff"
_HAS_CJK_RE = re.compile(rf"[{_CJK_RANGE}]")
_CHINESE_MARKS = "，。？！：；、……“”‘’「」『』（）【】《》"
_FINAL_CHINESE_MARKS = "，。？！：；、……「」『』（）【】《》"
_CLOSERS = "\"'”’」』»›）)]】》〉"

# Ordered protection patterns: technical spans & English literals are locked before prose cleanup.
_CLI_VALUE = rf"""(?:"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|[^\s"{_CHINESE_MARKS}{_CJK_RANGE}]+)"""
_CLAUSE_STOP = rf"[,.:;?!][ \t]+(?=[{_CJK_RANGE}])|[,;](?=[{_CJK_RANGE}])"
_CLI_OPTION = rf"--[A-Za-z][\w-]*(?:={_CLI_VALUE})?"
_CLI_COMMAND = (
    r"(?<![A-Za-z0-9_])(?:git|pip|python|pwsh|powershell|cmd|curl|echo)(?=[ \t])"
    rf"(?:(?:\"(?:\\.|[^\"\\\r\n])*\"|'(?:\\.|[^'\\\r\n])*')|{_CLI_OPTION}|(?!{_CLAUSE_STOP})[^\r\n{_CHINESE_MARKS}{_CJK_RANGE}])+"
)
_URL_PAT = rf"(?:https?://|www\.)(?:(?!{_CLAUSE_STOP})[^\s\"'{_CHINESE_MARKS}{_CJK_RANGE}])+"
_PATH_PAT = rf"(?:[A-Za-z]:[\\/]|(?<![A-Za-z0-9_])/(?=[\w.~-]))(?:(?!{_CLAUSE_STOP})[^\s\"'{_CHINESE_MARKS}{_CJK_RANGE}])+"
_IPV6_RAW = r"(?i:(?=[a-f0-9]*:[a-f0-9]*:)(?:[a-f0-9]|::)[a-f0-9:]*(?<![a-f0-9]:)(?:\.[0-9]+)*)"
_IPV6_ENDPOINT = rf"\[(?P<ipv6_host>{_IPV6_RAW})\]:[0-9]+"
_IPV6_ADDR = rf"(?<![A-Za-z0-9_])(?P<ipv6_bare>{_IPV6_RAW})(?![A-Za-z0-9_])"
_ABBREV_PAT = r"(?<![A-Za-z])(?:[A-Za-z]\.)+(?![A-Za-z])"
_VERSION_DEC_PAT = r"(?<![A-Za-z0-9_])v?\d+(?:\.\d+)+(?![A-Za-z0-9_])|(?<=[A-Za-z0-9_])\.(?=[A-Za-z0-9_])"
_NUM_SEP_PAT = r"\d+(?:[:,]\d+)+"
_CONTRACTION_PAT = (
    r"(?<![A-Za-z])[A-Za-z]+['’][A-Za-z]+(?![A-Za-z])"
    r"|(?<![A-Za-z])[A-Za-z]+[sS]['’](?=[ \t]+|[.,!?;:]|\Z)"
    r"|(?<![A-Za-z0-9])\d{2,}['’]s(?![A-Za-z0-9])"
)
_PAIRED_ENG_QUOTE = rf"""(?:"[^"\r\n{_CJK_RANGE}]+"|(?<![A-Za-z])'[^'\r\n{_CJK_RANGE}]+'(?![A-Za-z]))"""
_INLINE_MARKUP = r"`[^`\r\n]*`|\{[^{}\r\n]*\}|<[^<>\r\n]*>|\\[Nnh]|C\+\+"

_PROTECTED_RE = re.compile(
    "|".join((
        _INLINE_MARKUP,
        _CLI_COMMAND,
        _CLI_OPTION,
        _URL_PAT,
        _PATH_PAT,
        _IPV6_ENDPOINT,
        _IPV6_ADDR,
        _ABBREV_PAT,
        _VERSION_DEC_PAT,
        _NUM_SEP_PAT,
        _CONTRACTION_PAT,
        _PAIRED_ENG_QUOTE,
    )),
    re.I,
)

_ASCII_TO_FULLWIDTH = str.maketrans(",:;?!“”‘’", "，：；？！「」「」")
_ELLIPSIS_RE = re.compile(r"\.{3,}|…+")
_MARK_SPACES_RE = re.compile(rf"[ \t]*([{re.escape(_CHINESE_MARKS)}])[ \t]*")
_TRAILING_DOT_COMMA_RE = re.compile(
    rf"[。，：]+(?=[{re.escape(_CLOSERS)}。，： \t\r\n]*\Z)"
)
_PANGU_CJK_TO_ALNUM_RE = re.compile(rf"([{_CJK_RANGE}])([A-Za-z0-9])")
_PANGU_ALNUM_TO_CJK_RE = re.compile(rf"([A-Za-z0-9])([{_CJK_RANGE}])")
_OPENCC_PROFILES: dict[str, str] = {
    "tw": "s2tw",
    "twp": "s2twp",
    "zh-tw": "s2twp",
    "hk": "s2hk",
    "zh-hk": "s2hk",
    "t": "s2t",
    "zh-hant": "s2t",
    "cn": "t2s",
    "zh-cn": "t2s",
    "zh-hans": "t2s",
}
_OPENCC_CACHE: dict[str, object] = {}


def is_chinese_lang(lang: str | None) -> bool:
    return (lang or "").strip().lower().startswith("zh")


def should_normalize_zh_punctuation(env: Mapping[str, str] | None) -> bool:
    if not env:
        return False
    raw = str(env.get("ZH_PUNCTUATION_NORMALIZE", "") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _valid_ipv6(candidate: str) -> bool:
    try:
        IPv6Address(candidate)
        return True
    except ValueError:
        return False


def _protected_spans(text: str) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for match in _PROTECTED_RE.finditer(text):
        host = match.group("ipv6_host")
        bare = match.group("ipv6_bare")
        if host is not None and not _valid_ipv6(host):
            continue
        if bare is not None and not _valid_ipv6(bare):
            continue
        start, end = match.span()
        # Trim trailing sentence punctuation erroneously swept into a URL/path/command
        while end > start and text[end - 1] in ".,;:?!" and (text[end - 1] != "." or bare is None):
            # Preserve dotted abbreviations (e.g. U.S. / e.g.)
            if text[end - 1] == "." and re.fullmatch(_ABBREV_PAT, text[start:end]):
                break
            end -= 1
        if end > start:
            spans.append((start, end))
    if not spans:
        return []
    spans.sort()
    merged: list[tuple[int, int]] = [spans[0]]
    for start, end in spans[1:]:
        prev_s, prev_e = merged[-1]
        if start <= prev_e:
            merged[-1] = (prev_s, max(prev_e, end))
        else:
            merged.append((start, end))
    return merged


def apply_pangu_spacing(text: str) -> str:
    """Insert a single half-width space between CJK characters and ASCII alphanumerics outside protected spans."""
    if not text or not _HAS_CJK_RE.search(text):
        return text
    spans = _protected_spans(text)
    if not spans:
        spaced = _PANGU_CJK_TO_ALNUM_RE.sub(r"\1 \2", text)
        return _PANGU_ALNUM_TO_CJK_RE.sub(r"\1 \2", spaced)

    parts: list[str] = []
    cursor = 0
    for start, end in spans:
        if start > cursor:
            seg = text[cursor:start]
            seg = _PANGU_CJK_TO_ALNUM_RE.sub(r"\1 \2", seg)
            seg = _PANGU_ALNUM_TO_CJK_RE.sub(r"\1 \2", seg)
            parts.append(seg)
        # Ensure Pangu spacing at the left/right boundary of a protected literal (e.g. "查看https://..." -> "查看 https://...")
        token = text[start:end]
        if parts and parts[-1] and _HAS_CJK_RE.fullmatch(parts[-1][-1]) and token and token[0].isascii() and token[0].isalnum():
            parts.append(" ")
        parts.append(token)
        if end < len(text) and token and token[-1].isascii() and token[-1].isalnum() and _HAS_CJK_RE.fullmatch(text[end]):
            parts.append(" ")
        cursor = end
    if cursor < len(text):
        seg = text[cursor:]
        seg = _PANGU_CJK_TO_ALNUM_RE.sub(r"\1 \2", seg)
        seg = _PANGU_ALNUM_TO_CJK_RE.sub(r"\1 \2", seg)
        parts.append(seg)
    return "".join(parts)


def convert_zh_variant(text: str, variant: str) -> str:
    """Optionally convert Chinese script/regional idioms via lazy-imported OpenCC (s2twp/s2hk/s2t/t2s)."""
    profile = _OPENCC_PROFILES.get((variant or "").strip().lower().replace("_", "-"))
    if not profile or not text or not _HAS_CJK_RE.search(text):
        return text
    converter = _OPENCC_CACHE.get(profile)
    if converter is None:
        try:
            from opencc import OpenCC  # type: ignore[import-not-found]
        except ImportError:
            return text
        converter = OpenCC(profile)
        _OPENCC_CACHE[profile] = converter
    convert_fn = getattr(converter, "convert", None)
    return str(convert_fn(text)) if callable(convert_fn) else text


def normalize_zh_subtitle_text(text: str, *, pangu: bool = True, zh_variant: str = "") -> str:
    """Normalize Chinese subtitle punctuation while preserving URLs, paths, versions, CLI args, and English literals."""
    if not text or not _HAS_CJK_RE.search(text):
        return text

    spans = _protected_spans(text)
    tokens: list[tuple[bool, str]] = []
    cursor = 0
    for start, end in spans:
        if start > cursor:
            tokens.append((False, text[cursor:start]))
        tokens.append((True, text[start:end]))
        cursor = end
    if cursor < len(text):
        tokens.append((False, text[cursor:]))

    rebuilt_parts: list[str] = []
    for protected, chunk in tokens:
        if protected:
            rebuilt_parts.append(chunk)
            continue
        cleaned = _ELLIPSIS_RE.sub("……", chunk)
        cleaned = cleaned.translate(_ASCII_TO_FULLWIDTH)
        cleaned = _MARK_SPACES_RE.sub(r"\1", cleaned)
        rebuilt_parts.append(cleaned)

    result = "".join(rebuilt_parts)
    if pangu:
        result = apply_pangu_spacing(result)
    # Remove extra ASCII spaces sitting right between a protected token and adjacent Chinese punctuation
    result = re.sub(rf"[ \t]+(?=[{_FINAL_CHINESE_MARKS}])", "", result)
    result = re.sub(rf"(?<=[{_FINAL_CHINESE_MARKS}])[ \t]+", "", result)
    # Strip terminal fullwidth period/comma (including right before closing quotes/brackets), keeping ？ ！ ……
    stripped = _TRAILING_DOT_COMMA_RE.sub("", result)
    # Do not wipe punctuation-only lines
    final_text = result if not stripped.strip(" \t\r\n" + _CLOSERS) else stripped
    if zh_variant:
        final_text = convert_zh_variant(final_text, zh_variant)
    return final_text
