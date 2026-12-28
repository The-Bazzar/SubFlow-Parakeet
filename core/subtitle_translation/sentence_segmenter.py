"""Spoken-transcript sentence segmentation built on pySBD.

pySBD's default pipeline enables document-layout heuristics designed for PDFs and
Word files (``ListItemReplacer.add_line_break`` and
``replace_periods_before_numeric_references``). On continuous single-line ASR
transcripts, those heuristics falsely split phrases ending in numerals or
letters whenever multiple numbers/letters occur anywhere in the video (for
example ``Half-Life`` | ``3. Next``, ``Dota`` | ``2. Valve``, ``Episode`` |
``2.``, ``Season`` | ``3.``, ``Plan`` | ``b.``).

This module provides a language-agnostic spoken-transcript segmenter that skips
those document-list rules while preserving all language-specific abbreviation,
decimal, date, URL, ellipsis, and punctuation rules.
"""

from __future__ import annotations

from typing import Any

import pysbd
import pysbd.processor
import pysbd.utils

_PROCESSOR_CACHE: dict[type, type] = {}


class _SpokenTranscriptMixin:
    """pySBD Processor override tuned for continuous spoken transcripts."""

    text: Any
    lang: Any
    replace_abbreviations: Any
    replace_numbers: Any
    replace_continuous_punctuation: Any
    split_into_segments: Any

    def process(self) -> list[str]:
        if not self.text:
            return []
        self.text = self.text.replace("\n", "\r")
        self.replace_abbreviations()
        self.replace_numbers()
        self.replace_continuous_punctuation()
        self.text = pysbd.utils.Text(self.text).apply(
            self.lang.Abbreviation.WithMultiplePeriodsAndEmailRule,
            self.lang.GeoLocationRule,
            self.lang.FileFormatRule,
        )
        return self.split_into_segments()


def _spoken_processor_class(base_cls: type) -> type:
    cached = _PROCESSOR_CACHE.get(base_cls)
    if cached is None:
        cached = type(
            f"_Spoken{base_cls.__name__}",
            (_SpokenTranscriptMixin, base_cls),
            {},
        )
        _PROCESSOR_CACHE[base_cls] = cached
    return cached


class SpokenTranscriptSegmenter(pysbd.Segmenter):
    """Lossless pySBD Segmenter without document list-item splitting."""

    def __init__(self, language: str = "en", *, char_span: bool = True) -> None:
        super().__init__(language=language, clean=False, char_span=char_span)
        base_cls = getattr(self.language_module, "Processor", pysbd.processor.Processor)
        self._processor_cls = _spoken_processor_class(base_cls)

    def processor(self, text: str) -> pysbd.processor.Processor:
        return self._processor_cls(text, self.language_module, char_span=self.char_span)


def segment_spoken_sentences(text: str, *, language: str = "en") -> list[Any]:
    """Segment continuous spoken text into lossless character-span sentences."""
    if not text:
        return []
    result: Any = SpokenTranscriptSegmenter(language=language, char_span=True).segment(text)
    return list(result) if isinstance(result, list) else [result]
