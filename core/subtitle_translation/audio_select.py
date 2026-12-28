"""Multi-track original audio selection (avoids YouTube AI dubs, commentary, and AD tracks)."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .process import capture_command
from .project_logging import log

_ISO639_B2T: dict[str, str] = {
    "alb": "sqi",
    "arm": "hye",
    "baq": "eus",
    "bur": "mya",
    "chi": "zho",
    "cze": "ces",
    "dut": "nld",
    "fre": "fra",
    "geo": "kat",
    "ger": "deu",
    "gre": "ell",
    "ice": "isl",
    "mac": "mkd",
    "mao": "mri",
    "may": "msa",
    "per": "fas",
    "rum": "ron",
    "slo": "slk",
    "tib": "bod",
    "wel": "cym",
}

_ISO639_1_TO_2T: dict[str, str] = {
    "en": "eng",
    "ja": "jpn",
    "fr": "fra",
    "de": "deu",
    "es": "spa",
    "it": "ita",
    "pt": "por",
    "ru": "rus",
    "ko": "kor",
    "zh": "zho",
    "nl": "nld",
    "sv": "swe",
    "no": "nor",
    "nb": "nob",
    "da": "dan",
    "fi": "fin",
    "pl": "pol",
    "cs": "ces",
    "hu": "hun",
    "tr": "tur",
    "ar": "ara",
    "he": "heb",
    "hi": "hin",
    "th": "tha",
    "vi": "vie",
    "id": "ind",
    "uk": "ukr",
    "el": "ell",
    "ro": "ron",
}

_SPECIAL_LANGS = {"und", "mis", "mul", "zxx", "qaa", ""}

_TITLE_LANG_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"粤语|粵語|廣東話|广东话|cantonese", "yue"),
    (r"国语|國語|普通话|普通話|mandarin", "zho"),
    (r"\benglish\b|英语|英語", "eng"),
    (r"\bjapanese\b|日本語|日语|日語", "jpn"),
    (r"fran[cç]ais|\bfrench\b|法语", "fra"),
    (r"deutsch|\bgerman\b|德语", "deu"),
    (r"espa[nñ]ol|castellano|\bspanish\b|西班牙语", "spa"),
    (r"italiano|\bitalian\b", "ita"),
    (r"portugu[eê]s|\bportuguese\b", "por"),
    (r"русский|\brussian\b|俄语", "rus"),
    (r"한국어|\bkorean\b|韩语", "kor"),
    (r"中文|\bchinese\b", "zho"),
)

_RE_EFFECTS = re.compile(
    r"music\s*(?:&|and)\s*effects|(?<![A-Za-z])M\s*&\s*E(?![A-Za-z])|music\s+only|isolated\s+score|"
    r"\binstrumental\b|\bkaraoke\b|伴奏|纯音乐|純音樂",
    re.I,
)
_RE_COMMENT = re.compile(
    r"\bcommentar(?:y|ies)\b|\bcommentaire|\bkommentar|\bcomentario|\bcommento|"
    r"コメンタリー|评论|評論|解说音轨|導演講評|导演讲评",
    re.I,
)
_RE_DESCRIPTION = re.compile(
    r"audio\s*-?\s*descri|described\s+video|descriptive\s+(?:video|audio)|visual(?:ly)?[\s-]*impaired|"
    r"for\s+the\s+blind|audiodescri|h[öo]rfilm|口述影像|视障|視障|音频描述|口述|解説放送|音声ガイド",
    re.I,
)
# Case-sensitive to avoid matching "ADR" or Roman numeral "VI" in ordinary titles
_RE_DESCRIPTION_CS = re.compile(r"(?<![A-Za-z])(AD|DVS)(?![A-Za-z])|[\(\[]\s*VI\s*[\)\]]")
_RE_DUB = re.compile(r"\bdub(?:bed)?\b|(?<![A-Za-z])VF[FQI]?(?![A-Za-z])|配音|吹替|doblaje|synchron", re.I)
_RE_ORIGINAL = re.compile(r"\boriginal\b|(?<![A-Za-z])VO(?:ST)?(?![A-Za-z])|原声|原聲|原音|オリジナル|o-?ton", re.I)


def norm_lang(tag: str | None, title: str = "") -> tuple[str, str]:
    """Normalize language tag to ISO 639-2/T; infer missing/und language from track title."""
    raw = (tag or "").strip().lower().replace("_", "-")
    base = raw.split("-")[0]
    base = _ISO639_B2T.get(base, base)
    base = _ISO639_1_TO_2T.get(base, base)
    if base == "cmn":
        base = "zho"
    norm_title = unicodedata.normalize("NFKC", title or "").lower()
    hint = next((code for pat, code in _TITLE_LANG_PATTERNS if re.search(pat, norm_title)), None)
    if base == "zho" and hint == "yue":
        return "yue", "title_refines_zh"
    if base in _SPECIAL_LANGS or not re.fullmatch(r"[a-z]{3}", base):
        if hint:
            return hint, "title"
        return ("zxx" if base == "zxx" else "und"), "none"
    return base, "tag"


@dataclass(frozen=True)
class AudioTrack:
    index: int
    language: str
    role: str  # dialogue | effects | comment | description
    original: bool
    dub: bool
    default: bool
    title: str


@dataclass(frozen=True)
class AudioSelection:
    stream_index: int | None
    map_spec: str
    filter_spec: str
    reason: str
    ambiguous: bool = False
    candidates_summary: str = ""


DEFAULT_AUDIO_SELECTION = AudioSelection(
    stream_index=None,
    map_spec="0:a:0?",
    filter_spec="[0:a]",
    reason="default_single_or_unprobed",
)


def describe_track(stream: Mapping[str, Any]) -> AudioTrack:
    """Classify ffprobe audio stream role and original/dub hints without guessing on unknown titles."""
    raw_tags_val = stream.get("tags")
    raw_tags = raw_tags_val if isinstance(raw_tags_val, Mapping) else {}
    tags = {str(k).lower(): v for k, v in raw_tags.items()}
    title = unicodedata.normalize("NFKC", str(tags.get("title") or ""))
    raw_flags = stream.get("disposition")
    flags = raw_flags if isinstance(raw_flags, Mapping) else {}
    language, _ = norm_lang(str(tags.get("language") or ""), title)

    if flags.get("clean_effects") or flags.get("karaoke") or _RE_EFFECTS.search(title) or language == "zxx":
        role = "effects"
    elif flags.get("comment") or _RE_COMMENT.search(title):
        role = "comment"
    elif (
        flags.get("visual_impaired")
        or flags.get("descriptions")
        or _RE_DESCRIPTION.search(title)
        or _RE_DESCRIPTION_CS.search(title)
    ):
        role = "description"
    else:
        role = "dialogue"

    raw_idx = stream.get("index", 0)
    idx = int(raw_idx) if isinstance(raw_idx, int) and raw_idx >= 0 else 0
    return AudioTrack(
        index=idx,
        language="" if language in _SPECIAL_LANGS else language,
        role=role,
        original=bool(flags.get("original") or _RE_ORIGINAL.search(title)),
        dub=bool(flags.get("dub") or _RE_DUB.search(title)),
        default=bool(flags.get("default")),
        title=title,
    )


def _format_tracks(tracks: Sequence[AudioTrack]) -> str:
    parts = []
    for t in tracks:
        flags = [f for f, on in (("orig", t.original), ("dub", t.dub), ("default", t.default)) if on]
        flag_str = f" [{','.join(flags)}]" if flags else ""
        title_str = f" title={t.title!r}" if t.title else ""
        parts.append(f"0:{t.index}({t.language or 'und'}/{t.role}{flag_str}{title_str})")
    return "; ".join(parts)


def _anchor_language(tracks: Sequence[AudioTrack], preferred: str | None) -> str | None:
    known = [t for t in tracks if t.language]
    if not known:
        return ""
    if preferred and any(t.language == preferred for t in known):
        return preferred
    for group in (
        [t for t in known if t.role == "dialogue" and t.original and not t.dub],
        [t for t in known if t.original],
        [t for t in known if t.role == "dialogue" and not t.dub],
        [t for t in known if t.role == "dialogue" and t.default],
    ):
        if group:
            langs = {t.language for t in group}
            if len(langs) == 1:
                return group[0].language
    langs = {t.language for t in known}
    return known[0].language if len(langs) == 1 else None


def select_audio_stream_from_streams(
    streams: Sequence[Mapping[str, Any]],
    *,
    preferred_language: str = "",
) -> AudioSelection:
    """Select the canonical original dialogue audio stream from ffprobe audio stream metadata."""
    if len(streams) <= 1:
        return DEFAULT_AUDIO_SELECTION

    tracks = [describe_track(s) for s in streams]
    summary = _format_tracks(tracks)
    pref_norm = norm_lang(preferred_language, "")[0] if preferred_language.strip() else ""
    pref = None if pref_norm in _SPECIAL_LANGS else pref_norm

    anchored = _anchor_language(tracks, pref)
    pool = [t for t in tracks if t.language == anchored] if anchored is not None else list(tracks)
    dialogue = [t for t in pool if t.role == "dialogue"]
    if not dialogue and anchored is not None:
        dialogue = [t for t in tracks if t.role == "dialogue"]

    if not dialogue:
        return AudioSelection(
            stream_index=None,
            map_spec="0:a:0?",
            filter_spec="[0:a]",
            reason="no_dialogue_track_fallback",
            ambiguous=True,
            candidates_summary=summary,
        )

    originals = [t for t in dialogue if t.original and not t.dub]
    non_dubs = [t for t in dialogue if not t.dub]
    candidates = originals or non_dubs or dialogue

    if len(candidates) == 1:
        chosen = candidates[0]
        if originals:
            reason = "original_audio_stream"
        elif any(t.dub for t in tracks):
            reason = "non_dub_dialogue_stream"
        elif any(t.role in {"comment", "description", "effects"} for t in tracks):
            reason = "filtered_dialogue_stream"
        else:
            reason = "preferred_language_stream" if pref else "matched_dialogue_stream"
        return AudioSelection(
            stream_index=chosen.index,
            map_spec=f"0:{chosen.index}",
            filter_spec=f"[0:{chosen.index}]",
            reason=reason,
            ambiguous=False,
            candidates_summary=summary,
        )

    defaults = [t for t in candidates if t.default]
    if len(defaults) == 1:
        chosen = defaults[0]
        return AudioSelection(
            stream_index=chosen.index,
            map_spec=f"0:{chosen.index}",
            filter_spec=f"[0:{chosen.index}]",
            reason="preferred_language_default" if pref else "default_dialogue_stream",
            ambiguous=False,
            candidates_summary=summary,
        )

    return AudioSelection(
        stream_index=None,
        map_spec="0:a:0?",
        filter_spec="[0:a]",
        reason="ambiguous_audio_fallback",
        ambiguous=True,
        candidates_summary=summary,
    )


def probe_audio_streams(video: str | Path, ffprobe: str = "ffprobe") -> list[dict[str, Any]] | None:
    """Probe audio stream metadata via ffprobe; return None if unavailable or probe fails."""
    result = capture_command(
        [ffprobe, "-v", "error", "-select_streams", "a", "-show_streams", "-of", "json", str(video)],
        timeout=30,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        return None
    streams = payload.get("streams")
    return [s for s in streams if isinstance(s, dict)] if isinstance(streams, list) else None


def resolve_audio_selection(
    video: str | Path,
    *,
    ffprobe: str = "ffprobe",
    preferred_language: str = "",
) -> AudioSelection:
    """Probe a video and pick the best original dialogue audio stream (zero overhead on single track)."""
    streams = probe_audio_streams(video, ffprobe=ffprobe)
    if not streams or len(streams) <= 1:
        return DEFAULT_AUDIO_SELECTION
    selection = select_audio_stream_from_streams(streams, preferred_language=preferred_language)
    if selection.ambiguous:
        log(
            "WARNING",
            f"Multi-track audio selection ambiguous ({selection.reason}); falling back to 0:a:0. "
            f"Candidates: {selection.candidates_summary}",
        )
    elif selection.stream_index is not None:
        log(
            "INFO",
            f"Selected audio stream {selection.map_spec} ({selection.reason}) from: {selection.candidates_summary}",
        )
    return selection
