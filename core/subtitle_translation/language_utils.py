"""Language code normalization and prompt-template variable substitution."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

import langcodes
import language_data  # noqa: F401

if TYPE_CHECKING:
    from .transcript_models import TranscriptContext


_ISO_639_ALIASES = {
    "english": "en",
    "eng": "en",
    "japanese": "ja",
    "jpn": "ja",
    "korean": "ko",
    "kor": "ko",
    "chinese": "zh",
    "mandarin": "zh",
    "cmn": "zh",
    "zho": "zh",
    "chi": "zh",
    "simplified chinese": "zh",
    "chinese simplified": "zh",
    "traditional chinese": "zh",
    "chinese traditional": "zh",
    "french": "fr",
    "fra": "fr",
    "fre": "fr",
    "german": "de",
    "deu": "de",
    "ger": "de",
    "spanish": "es",
    "spa": "es",
    "italian": "it",
    "ita": "it",
    "portuguese": "pt",
    "por": "pt",
    "russian": "ru",
    "rus": "ru",
}

_PROMPT_NAME_ALIASES = {
    "en": "English",
    "eng": "English",
    "ja": "Japanese",
    "jpn": "Japanese",
    "ko": "Korean",
    "kor": "Korean",
    "zh": "Chinese",
    "zh-hans": "Simplified Chinese",
    "zh-cn": "Simplified Chinese",
    "zh-hant": "Traditional Chinese",
    "zh-tw": "Traditional Chinese",
    "cmn": "Mandarin Chinese",
    "fr": "French",
    "fra": "French",
    "fre": "French",
    "de": "German",
    "deu": "German",
    "ger": "German",
    "es": "Spanish",
    "spa": "Spanish",
    "it": "Italian",
    "ita": "Italian",
    "pt": "Portuguese",
    "por": "Portuguese",
    "ru": "Russian",
    "rus": "Russian",
}

_LANGCODES_ERRORS = (ValueError, TypeError, LookupError, getattr(langcodes, "LanguageTagError", ValueError))


def safe_lang_suffix(value: str, fallback: str) -> str:
    suffix = re.sub(r"[^A-Za-z0-9_-]+", "-", (value or "").strip().lower()).strip("-")
    return suffix or fallback


def iso_639_suffix(value: str, fallback: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return fallback

    for candidate in (raw, raw.replace("_", "-")):
        try:
            standardized = langcodes.standardize_tag(candidate)
            language = langcodes.Language.get(standardized)
            if language.is_valid() and language.language and language.language != "und":
                return safe_lang_suffix(language.language, fallback)
        except _LANGCODES_ERRORS:
            continue
    try:
        language = langcodes.find(raw)
        if language.language and language.language != "und":
            return safe_lang_suffix(language.language, fallback)
    except _LANGCODES_ERRORS:
        language = None

    lowered = re.sub(r"\s+", " ", raw.lower())
    return _ISO_639_ALIASES.get(lowered) or safe_lang_suffix(raw, fallback)


def language_prompt_name(value: str, fallback: str) -> str:
    raw = (value or "").strip()
    if not raw:
        return fallback

    lowered = re.sub(r"\s+", " ", raw.lower().replace("_", "-"))
    if lowered in _PROMPT_NAME_ALIASES:
        return _PROMPT_NAME_ALIASES[lowered]

    for candidate in (raw, raw.replace("_", "-")):
        try:
            standardized = langcodes.standardize_tag(candidate)
            language = langcodes.Language.get(standardized)
            if language.is_valid() and language.language and language.language != "und":
                return language.display_name("en")
        except _LANGCODES_ERRORS:
            continue
    try:
        language = langcodes.find(raw)
        if language.language and language.language != "und":
            return language.display_name("en")
    except _LANGCODES_ERRORS:
        language = None

    return raw


def render_language_template(
    text: str,
    source_lang: str,
    target_lang: str,
    source_lang_code: str = "",
    target_lang_code: str = "",
) -> str:
    replacements = {
        "${SOURCE_LANG}": language_prompt_name(source_lang, "source language"),
        "${TARGET_LANG}": language_prompt_name(target_lang, "target language"),
        "${SOURCE_LANG_CODE}": source_lang_code or iso_639_suffix(source_lang, "source"),
        "${TARGET_LANG_CODE}": target_lang_code or iso_639_suffix(target_lang, "target"),
    }
    for key, value in replacements.items():
        text = text.replace(key, value)
    return text


def render_prompt_template(text: str, ctx: TranscriptContext) -> str:
    return render_language_template(
        text,
        ctx.source_lang,
        ctx.target_lang,
        ctx.source_lang_code,
        ctx.target_lang_code,
    )


def normalized_response_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


def get_language_keyed_value(item: dict, candidates: set[str]):
    for key, value in item.items():
        if normalized_response_key(str(key)) in candidates:
            return value
    return None
