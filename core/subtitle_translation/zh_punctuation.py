"""Chinese subtitle punctuation normalizer with span protection for technical literals."""

from __future__ import annotations

import re
from collections.abc import Mapping
from ipaddress import IPv6Address

_CJK_RANGE = r"\u3400-\u4dbf\u4e00-\u9fff"
_HAS_CJK_RE = re.compile(rf"[{_CJK_RANGE}]")
_CHINESE_MARKS = "，。？！：；、……“”‘’「」『』（）【】《》"
_CLOSERS = "\"'”’」』»›）)]】》〉"

# Ordered protection patterns: technical spans & English literals are locked before prose cleanup.
_CLI_VALUE = rf"""(?:"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|[^\s"{_CHINESE_MARKS}]+)"""
_CLAUSE_STOP = rf"[,.:;?!][ \t]+(?=[{_CJK_RANGE}])|[,;](?=[{_CJK_RANGE}])"
_CLI_OPTION = rf"--[A-Za-z][\w-]*(?:={_CLI_VALUE})?"
_CLI_COMMAND = (
    r"(?<![A-Za-z0-9_])(?:git|pip|python|pwsh|powershell|cmd|curl|echo)(?=[ \t])"
    rf"(?:(?:\"(?:\\.|[^\"\\\r\n])*\"|'(?:\\.|[^'\\\r\n])*')|{_CLI_OPTION}|(?!{_CLAUSE_STOP})[^\r\n{_CHINESE_MARKS}])+"
)
_URL_PAT = rf"(?:https?://|www\.)(?:(?!{_CLAUSE_STOP})[^\s\"'{_CHINESE_MARKS}])+"
_PATH_PAT = rf"(?:[A-Za-z]:[\\/]|(?<![A-Za-z0-9_])/(?=[\w.~-]))(?:(?!{_CLAUSE_STOP})[^\s\"'{_CHINESE_MARKS}])+"
_IPV6_RAW = r"(?i:(?=[a-f0-9]*:[a-f0-9]*:)(?:[a-f0-9]|::)[a-f0-9:]*(?<![a-f0-9]:)(?:\.[0-9]+)*)"
_IPV6_ENDPOINT = rf"\[(?P<ipv6_host>{_IPV6_RAW})\]:[0-9]+"
_IPV6_ADDR = rf"(?<![A-Za-z0-9_])(?P<ipv6_bare>{_IPV6_RAW})(?![A-Za-z0-9_])"
_ABBREV_PAT = r"(?<![A-Za-z])(?:[A-Za-z]\.)+(?![A-Za-z])"
_VERSION_DEC_PAT = r"(?<![A-Za-z0-9_])v?\d+(?:\.\d+)+(?![A-Za-z0-9_])|(?<=[A-Za-z0-9_])\.(?=[A-Za-z0-9_])"
_NUM_SEP_PAT = r"\d+(?:[:,]\d+)+"
_CONTRACTION_PAT = r"(?<![A-Za-z])[A-Za-z]+'[A-Za-z]+(?![A-Za-z])|(?<![A-Za-z])[A-Za-z]+[sS]'(?=[ \t]+|[.,!?;:]|\Z)"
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

_ASCII_TO_FULLWIDTH = str.maketrans(",:;?!", "，：；？！")
_ELLIPSIS_RE = re.compile(r"\.{3,}")
_MARK_SPACES_RE = re.compile(rf"[ \t]*([{re.escape(_CHINESE_MARKS)}])[ \t]*")
_TRAILING_DOT_COMMA_RE = re.compile(
    rf"[。，]+(?=[{re.escape(_CLOSERS)}。， \t\r\n]*\Z)"
)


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


def normalize_zh_subtitle_text(text: str) -> str:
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
    # Remove extra ASCII spaces sitting right between a protected token and adjacent Chinese punctuation
    result = re.sub(rf"[ \t]+(?=[{_CHINESE_MARKS}])", "", result)
    result = re.sub(rf"(?<=[{_CHINESE_MARKS}])[ \t]+", "", result)
    # Strip terminal fullwidth period/comma (including right before closing quotes/brackets), keeping ？ ！ ……
    stripped = _TRAILING_DOT_COMMA_RE.sub("", result)
    # Do not wipe punctuation-only lines
    if not stripped.strip(" \t\r\n" + _CLOSERS):
        return result
    return stripped
