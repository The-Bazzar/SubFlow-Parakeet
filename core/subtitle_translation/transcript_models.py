"""Core transcript, web-evidence, and subtitle pipeline data models."""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
from urllib.parse import urlparse

from .language_utils import (
    get_language_keyed_value,
    iso_639_suffix,
    normalized_response_key,
)

# --- JSON / domain / string utility primitives -------------------------------


def _float_or_none(value) -> float | None:
    if value is None:
        return None
    try:
        if isinstance(value, float) and math.isnan(value):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def prune_empty_json(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        return text if text else None
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            clean_item = prune_empty_json(item)
            if clean_item is not None:
                result[key] = clean_item
        return result or None
    if isinstance(value, list):
        result = []
        for item in value:
            clean_item = prune_empty_json(item)
            if clean_item is not None:
                result.append(clean_item)
        return result or None
    return value


def require_json_object(data, label: str = "response") -> dict:
    if not isinstance(data, dict):
        raise ValueError(f"{label} is not a JSON object")
    return data


def require_non_empty_string(data: dict, key: str, label: str) -> str:
    value = str(data.get(key, "")).strip()
    if not value:
        raise ValueError(f'{label} JSON object missing non-empty "{key}"')
    return value


def unique_non_empty_strings(values, max_items: int = 0) -> list[str]:
    if not isinstance(values, list):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        value = re.sub(r"\s+", " ", str(raw).strip())
        if not value:
            continue
        key = value.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(value[:200])
        if max_items and len(result) >= max_items:
            break
    return result


def normalize_tavily_domain(domain: str) -> str:
    raw = str(domain or "").strip().lower()
    if not raw:
        return ""
    raw = re.sub(r"^\*\.", "", raw)
    parse_target = raw if "://" in raw else f"//{raw}"
    parsed = urlparse(parse_target)
    host = (parsed.netloc or parsed.path).split("/")[0]
    host = host.split("@")[-1].split(":")[0].strip().strip(".")
    if host.startswith("www."):
        host = host[4:]
    return host if "." in host else ""


def json_string_list(value) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    if isinstance(value, str):
        return [value]
    return []


def unique_tavily_domains(domains) -> list[str]:
    if isinstance(domains, str):
        domains = [domains]
    result: list[str] = []
    seen: set[str] = set()
    for raw in domains or []:
        domain = normalize_tavily_domain(str(raw))
        if not domain or domain in seen:
            continue
        seen.add(domain)
        result.append(domain)
    return result


def tavily_url_host(url: str) -> str:
    parsed = urlparse(str(url or "").strip())
    host = parsed.netloc.lower()
    if not host and parsed.path and "://" not in str(url):
        host = parsed.path.split("/")[0].lower()
    host = host.split("@")[-1].split(":")[0].strip(".")
    return host[4:] if host.startswith("www.") else host


def tavily_url_matches_domains(url: str, preferred_domains: list[str]) -> bool:
    host = tavily_url_host(url)
    if not host:
        return False
    return any(host == domain or host.endswith(f".{domain}") for domain in unique_tavily_domains(preferred_domains))


def tavily_url_key(url: str) -> str:
    raw = str(url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme and parsed.netloc:
        path = parsed.path.rstrip("/")
        query = f"?{parsed.query}" if parsed.query else ""
        return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}{query}"
    return raw.rstrip("/").casefold()


# --- Core enums & transcript models ------------------------------------------


class SplitStatus(str, Enum):
    PENDING = "pending"
    OK = "ok"
    FALLBACK = "fallback"
    UNSPLIT = "unsplit"
    SKIPPED = "skipped"

    @staticmethod
    def normalize(value: str) -> str:
        try:
            return SplitStatus((value or "").strip()).value
        except ValueError:
            return ""


class SplitReason(str, Enum):
    BELOW_THRESHOLDS = "below_thresholds"
    NO_USABLE_PARTS = "no_usable_parts"
    PART_COUNT_MISMATCH = "part_count_mismatch"
    TOKEN_RECONSTRUCT_FAILED = "token_reconstruct_failed"
    WORD_ALIGNMENT_FAILED = "word_alignment_failed"
    PARSE_FAILED = "parse_failed"
    EXCEPTION = "exception"
    AI_SPLIT_INVALID = "ai_split_invalid"
    WORD_TIMING_UNAVAILABLE = "word_timing_unavailable"

    @staticmethod
    def normalize(value: str) -> str:
        try:
            return SplitReason((value or "").strip()).value
        except ValueError:
            return ""


class AssOutputMode(str, Enum):
    SOURCE = "source"
    TARGET = "target"
    BILINGUAL = "bilingual"

    @staticmethod
    def normalize(value: AssOutputMode | str) -> AssOutputMode:
        if isinstance(value, AssOutputMode):
            return value
        try:
            return AssOutputMode(str(value).strip())
        except ValueError as e:
            raise ValueError(f"unknown ASS output mode: {value}") from e


@dataclass
class TranscriptWord:
    text: str
    start: float | None = None
    end: float | None = None
    score: float | None = None
    source_range: tuple[int, int] | None = None

    @staticmethod
    def from_json(data: dict) -> TranscriptWord:
        return TranscriptWord(
            text=str(data.get("word") or data.get("text") or "").strip(),
            start=_float_or_none(data.get("start")),
            end=_float_or_none(data.get("end")),
            score=_float_or_none(data.get("score")),
            source_range=tuple(data["source_range"]) if data.get("source_range") else None,
        )

    def to_json(self) -> dict[str, Any]:
        result: dict[str, Any] = {"word": self.text}
        if self.start is not None:
            result["start"] = round(self.start, 3)
        if self.end is not None:
            result["end"] = round(self.end, 3)
        if self.score is not None:
            result["score"] = self.score
        if self.source_range is not None:
            result["source_range"] = list(self.source_range)
        return result


@dataclass
class SplitEvent:
    start: float | None
    end: float | None
    en: str
    zh: str
    id: str = ""
    source_range: tuple[int, int] | None = None
    display_en: str = ""

    def display_source_text(self) -> str:
        return self.display_en.strip() or self.en

    @staticmethod
    def from_json(data: dict) -> SplitEvent:
        raw_en = str(data.get("en", ""))
        raw_display = str(data.get("display_en", "") or "").strip()
        return SplitEvent(
            start=None if data.get("timing_status") == "pending" else float(data.get("start", 0.0)),
            end=None if data.get("timing_status") == "pending" else float(data.get("end", 0.0)),
            en=raw_en,
            zh=str(data.get("zh", "")),
            id=str(data.get("id", "")),
            source_range=tuple(data["source_range"]) if data.get("source_range") else None,
            display_en=raw_display if raw_display and raw_display != raw_en.strip() else "",
        )

    def to_json(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "en": self.en,
            "zh": self.zh,
        }
        if self.display_en and self.display_en.strip() != self.en.strip():
            data["display_en"] = self.display_en.strip()
        if self.start is None or self.end is None:
            data["timing_status"] = "pending"
        else:
            data.update(start=round(self.start, 3), end=round(self.end, 3))
        if self.id:
            data["id"] = self.id
        if self.source_range is not None:
            data["source_range"] = list(self.source_range)
        return data


@dataclass
class TranscriptSegment:
    index: int
    start: float
    end: float
    text: str
    words: list[TranscriptWord] = field(default_factory=list)
    proofread_text: str = ""
    translation: str = ""
    split_events: list[SplitEvent] = field(default_factory=list)
    split_status: str = ""
    split_reason: str = ""
    split_reason_detail: str = ""
    original_start: float | None = None
    original_end: float | None = None
    event_plan_key: str = ""
    translation_key: str = ""
    proofread_key: str = ""
    word_timing: dict = field(default_factory=dict)
    source_range: tuple[int, int] | None = None
    source_refs: list[str] = field(default_factory=list)
    text_origin: str = ""
    segment_timing: dict = field(default_factory=dict)
    manual_review: dict = field(default_factory=dict)

    @staticmethod
    def from_json(index: int, data: dict) -> TranscriptSegment:
        words = [TranscriptWord.from_json(w) for w in data.get("words", [])]
        start = _float_or_none(data.get("start"))
        end = _float_or_none(data.get("end"))
        if start is None:
            starts = [w.start for w in words if w.start is not None]
            start = min(starts) if starts else 0.0
        if end is None:
            ends = [w.end for w in words if w.end is not None]
            end = max(ends) if ends else start
        events = [SplitEvent.from_json(e) for e in data.get("split_events", [])]
        return TranscriptSegment(
            index=int(data.get("id", index)),
            start=float(start),
            end=float(end),
            text=str(data.get("text", "")).strip(),
            words=words,
            proofread_text=str(data.get("proofread_text", "")).strip(),
            translation=str(data.get("translation", "")).strip(),
            split_events=events,
            split_status=SplitStatus.normalize(str(data.get("split_status", ""))),
            split_reason=SplitReason.normalize(str(data.get("split_reason", ""))),
            split_reason_detail=str(data.get("split_reason_detail", "")).strip(),
            original_start=_float_or_none(data.get("original_start")),
            original_end=_float_or_none(data.get("original_end")),
            event_plan_key=str(data.get("event_plan_key", "")),
            translation_key=str(data.get("translation_key", "")),
            proofread_key=str(data.get("proofread_key", "")),
            word_timing=dict(data.get("word_timing") or {}),
            source_range=tuple(data["source_range"]) if data.get("source_range") else None,
            source_refs=list(data.get("source_refs") or []),
            text_origin=str(data.get("text_origin") or ""),
            segment_timing=dict(data.get("segment_timing") or {}),
            manual_review=dict(data.get("manual_review") or {}),
        )

    def en_text(self) -> str:
        return self.proofread_text or self.text

    def source_text(self) -> str:
        return self.text

    def to_json(self) -> dict:
        data = {
            "id": self.index,
            "start": round(self.start, 3),
            "end": round(self.end, 3),
            "text": self.text,
            "words": [w.to_json() for w in self.words],
        }
        if self.original_start is not None:
            data["original_start"] = round(self.original_start, 3)
        if self.original_end is not None:
            data["original_end"] = round(self.original_end, 3)
        if self.proofread_text:
            data["proofread_text"] = self.proofread_text
        if self.translation:
            data["translation"] = self.translation
        if self.split_events:
            data["split_events"] = [e.to_json() for e in self.split_events]
        if self.split_status:
            data["split_status"] = self.split_status
        if self.split_reason:
            data["split_reason"] = self.split_reason
        if self.split_reason_detail:
            data["split_reason_detail"] = self.split_reason_detail
        for name in ("event_plan_key", "translation_key", "proofread_key"):
            if getattr(self, name):
                data[name] = getattr(self, name)
        if self.word_timing:
            data["word_timing"] = self.word_timing
        if self.source_range is not None:
            data["source_range"] = list(self.source_range)
        for name in ("source_refs", "text_origin", "segment_timing", "manual_review"):
            if getattr(self, name):
                data[name] = getattr(self, name)
        return data


@dataclass
class Transcript:
    path: str
    language: str
    segments: list[TranscriptSegment]
    raw: dict = field(default_factory=dict)
    _asr_fallback_source: Any = field(default=None, repr=False, compare=False)

    @property
    def dir(self) -> str:
        return os.path.dirname(os.path.abspath(self.path))

    @property
    def base(self) -> str:
        name = os.path.splitext(os.path.basename(self.path))[0]
        return name[:-11] if name.endswith(".beautified") else name

    def text_lines(self) -> list[str]:
        return [s.en_text() for s in self.segments]

    def to_json(self) -> dict:
        data = dict(self.raw)
        data["language"] = self.language
        data["segments"] = [s.to_json() for s in self.segments]
        data["pipeline"] = {
            "source": "translate_srt.py",
            "format": "json-first-transcript",
        }
        return data


@dataclass
class TranscriptContext:
    input_json: str
    dir: str
    base: str
    source_lang: str
    target_lang: str
    beautified_json: str
    split_source_srt: str
    split_target_srt: str
    source_ass: str
    target_ass: str
    bilingual_ass: str
    desc: str
    target_desc: str
    source_lang_code: str
    target_lang_code: str
    info_json: str
    tags: str
    glossary: str
    scenes_json: str
    scenechange_txt: str
    web_evidence_json: str

    @staticmethod
    def from_json(
        json_path: str,
        output_ass: str = "",
        source_lang: str = "source",
        target_lang: str = "zh",
        beautified_json: str = "",
    ) -> TranscriptContext:
        abs_path = os.path.abspath(json_path)
        directory = os.path.dirname(abs_path)
        name = os.path.splitext(os.path.basename(abs_path))[0]
        base = name[:-11] if name.endswith(".beautified") else name
        source_suffix = iso_639_suffix(source_lang, "source")
        target_suffix = iso_639_suffix(target_lang, "target")
        return TranscriptContext(
            input_json=abs_path,
            dir=directory,
            base=base,
            source_lang=source_lang,
            target_lang=target_lang,
            beautified_json=(
                os.path.abspath(beautified_json)
                if beautified_json
                else os.path.join(directory, f"{base}.beautified.json")
            ),
            split_source_srt=os.path.join(directory, f"{base}.split.{source_suffix}.srt"),
            split_target_srt=os.path.join(directory, f"{base}.split.{target_suffix}.srt"),
            source_ass=os.path.join(directory, f"{base}.{source_suffix}.ass"),
            target_ass=os.path.join(directory, f"{base}.{target_suffix}.ass"),
            bilingual_ass=output_ass or os.path.join(directory, f"{base}.{source_suffix}-{target_suffix}.ass"),
            desc=os.path.join(directory, f"{base}.description"),
            target_desc=os.path.join(directory, f"{base}.{target_suffix}.description"),
            source_lang_code=source_suffix,
            target_lang_code=target_suffix,
            info_json=os.path.join(directory, f"{base}.info.json"),
            tags=os.path.join(directory, f"{base}.tags.txt"),
            glossary=os.path.join(directory, "glossary.md"),
            scenes_json=os.path.join(directory, f"{base}.scenes.json"),
            scenechange_txt=os.path.join(directory, f"{base}.scenechange.txt"),
            web_evidence_json=os.path.join(directory, f"{base}.web_evidence.json"),
        )


@dataclass(frozen=True)
class LanguageFields:
    source_key: str
    target_key: str

    @staticmethod
    def from_ctx(ctx: TranscriptContext) -> LanguageFields:
        return LanguageFields(ctx.source_lang_code, ctx.target_lang_code)

    def source_candidates(self) -> set[str]:
        return {normalized_response_key(self.source_key)} if self.source_key else set()

    def target_candidates(self) -> set[str]:
        return {normalized_response_key(self.target_key)} if self.target_key else set()

    def build(self, source=None, target=None, extra: dict | None = None) -> dict:
        fields: dict = {}
        if source is not None:
            fields[self.source_key] = source
        if target is not None:
            fields[self.target_key] = target
        if extra:
            fields.update(extra)
        return prune_empty_json(fields) or {}

    def get_source(self, item: dict):
        return get_language_keyed_value(item, self.source_candidates())

    def get_target(self, item: dict):
        return get_language_keyed_value(item, self.target_candidates())


# --- Web evidence, scene options, domain preferences & LLM batch item --------


@dataclass
class WebEvidenceEntry:
    url: str
    title: str = ""
    content: str = ""
    domain: str = ""
    preferred_domain_hit: bool = False
    rank: int = 0

    @staticmethod
    def from_json_value(data) -> WebEvidenceEntry:
        data = require_json_object(data, "web evidence entry")
        url = str(data.get("url", "")).strip()
        title = str(data.get("title", "")).strip()
        content = str(data.get("content", "")).strip()
        domain = str(data.get("domain", "")).strip() or tavily_url_host(url)
        return WebEvidenceEntry(
            url=url,
            title=title,
            content=content,
            domain=domain,
            preferred_domain_hit=bool(data.get("preferred_domain_hit", False)),
            rank=int(data.get("rank", 0) or 0),
        )

    def to_json_value(self) -> dict:
        return prune_empty_json(
            {
                "url": self.url.strip(),
                "title": self.title.strip(),
                "content": self.content.strip(),
                "domain": (self.domain.strip() or tavily_url_host(self.url)),
                "preferred_domain_hit": self.preferred_domain_hit,
                "rank": self.rank,
            }
        ) or {}


@dataclass
class WebEvidenceRecord:
    query: str
    topic_hints: list[str] = field(default_factory=list)
    preferred_domains: list[str] = field(default_factory=list)
    search_stage: str = ""
    results: list[WebEvidenceEntry] = field(default_factory=list)

    @staticmethod
    def from_json_value(data) -> WebEvidenceRecord:
        data = require_json_object(data, "web evidence record")
        raw_results = data.get("results", [])
        results = []
        if isinstance(raw_results, list):
            for item in raw_results:
                try:
                    entry = WebEvidenceEntry.from_json_value(item)
                except (ValueError, TypeError, KeyError):
                    continue
                if entry.url and (entry.title or entry.content):
                    results.append(entry)
        return WebEvidenceRecord(
            query=str(data.get("query", "")).strip(),
            topic_hints=unique_non_empty_strings(json_string_list(data.get("topic_hints", [])), 24),
            preferred_domains=unique_tavily_domains(json_string_list(data.get("preferred_domains", []))),
            search_stage=str(data.get("search_stage", "")).strip(),
            results=results,
        )

    def to_json_value(self) -> dict:
        return prune_empty_json(
            {
                "query": self.query.strip(),
                "topic_hints": unique_non_empty_strings(self.topic_hints, 24),
                "preferred_domains": unique_tavily_domains(self.preferred_domains),
                "search_stage": self.search_stage.strip(),
                "results": [entry.to_json_value() for entry in self.results if entry.url],
            }
        ) or {}


@dataclass
class WebEvidenceSidecar:
    version: int = 1
    records: list[WebEvidenceRecord] = field(default_factory=list)

    @staticmethod
    def from_json_value(data) -> WebEvidenceSidecar:
        if isinstance(data, list):
            raw_records = data
            version = 1
        else:
            data = require_json_object(data, "web evidence sidecar")
            raw_records = data.get("records", [])
            version = int(data.get("version", 1) or 1)
        records = []
        if isinstance(raw_records, list):
            for item in raw_records:
                try:
                    record = WebEvidenceRecord.from_json_value(item)
                except (ValueError, TypeError, KeyError):
                    continue
                if record.query and record.results:
                    records.append(record)
        return WebEvidenceSidecar(version=max(1, version), records=records)

    def to_json_value(self) -> dict:
        return {
            "version": max(1, int(self.version or 1)),
            "records": [record.to_json_value() for record in self.records if record.query and record.results],
        }

    def has_records(self) -> bool:
        return any(record.query and record.results for record in self.records)

    def unique_entries(self) -> list[tuple[WebEvidenceRecord, WebEvidenceEntry]]:
        seen_urls: set[str] = set()
        pairs: list[tuple[WebEvidenceRecord, WebEvidenceEntry]] = []
        for record in self.records:
            for entry in record.results:
                url_key = tavily_url_key(entry.url)
                if not url_key or url_key in seen_urls:
                    continue
                seen_urls.add(url_key)
                pairs.append((record, entry))
        return pairs

    def prompt_text(self, max_chars: int = 0) -> str:
        blocks = [
            f"Source: {entry.url}\n{entry.content[:500]}"
            for _, entry in self.unique_entries()
            if entry.url and entry.content
        ]
        text = "\n\n".join(blocks).strip()
        if max_chars and len(text) > max_chars:
            return text[:max_chars].rstrip()
        return text


@dataclass
class GlossaryBuildArtifact:
    markdown: str
    web_evidence: WebEvidenceSidecar = field(default_factory=WebEvidenceSidecar)


@dataclass
class SceneDetectionOptions:
    scene_threshold: float = 0.15
    min_scene_interval_frames: int = 2
    fps: float = 24.0
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"


@dataclass(frozen=True)
class TavilyTopicDomains:
    name: str
    keywords: tuple[str, ...] = ()
    domains: tuple[str, ...] = ()

    @staticmethod
    def from_json_value(name: str, data) -> TavilyTopicDomains:
        topic_name = str(name or "").strip()
        keywords = []
        domains = []
        if isinstance(data, dict):
            topic_name = str(data.get("name") or topic_name).strip()
            keywords = json_string_list(data.get("keywords", []))
            domains = data.get("domains", data.get("sites", []))
        elif isinstance(data, list):
            domains = data
        if topic_name and topic_name not in keywords:
            keywords = [topic_name, *list(keywords or [])]
        return TavilyTopicDomains(
            name=topic_name,
            keywords=tuple(unique_non_empty_strings(list(keywords or []))),
            domains=tuple(unique_tavily_domains(domains)),
        )

    def merge(self, other: TavilyTopicDomains) -> TavilyTopicDomains:
        return TavilyTopicDomains(
            name=self.name or other.name,
            keywords=tuple(unique_non_empty_strings([*self.keywords, *other.keywords])),
            domains=tuple(unique_tavily_domains([*self.domains, *other.domains])),
        )


@dataclass(frozen=True)
class TavilyDomainPreferences:
    global_domains: tuple[str, ...] = ()
    topics: tuple[TavilyTopicDomains, ...] = ()

    @staticmethod
    def from_json_value(data) -> TavilyDomainPreferences:
        if not isinstance(data, dict):
            return TavilyDomainPreferences()
        global_raw = data.get("global_domains", data.get("global", []))
        if isinstance(global_raw, dict):
            global_raw = global_raw.get("domains", global_raw.get("sites", []))

        topics_by_name: dict[str, TavilyTopicDomains] = {}
        raw_topics = data.get("topics", [])
        if isinstance(raw_topics, dict):
            topic_items = raw_topics.items()
        elif isinstance(raw_topics, list):
            topic_items = ((str(item.get("name", "")) if isinstance(item, dict) else "", item) for item in raw_topics)
        else:
            topic_items = []
        for raw_name, raw_topic in topic_items:
            topic = TavilyTopicDomains.from_json_value(raw_name, raw_topic)
            if not topic.name or not topic.domains:
                continue
            key = topic.name.casefold()
            topics_by_name[key] = topics_by_name[key].merge(topic) if key in topics_by_name else topic

        return TavilyDomainPreferences(
            global_domains=tuple(unique_tavily_domains(global_raw)),
            topics=tuple(topics_by_name.values()),
        )

    def merge(self, other: TavilyDomainPreferences) -> TavilyDomainPreferences:
        topics_by_name = {topic.name.casefold(): topic for topic in self.topics}
        for topic in other.topics:
            key = topic.name.casefold()
            topics_by_name[key] = topics_by_name[key].merge(topic) if key in topics_by_name else topic
        return TavilyDomainPreferences(
            global_domains=tuple(unique_tavily_domains([*self.global_domains, *other.global_domains])),
            topics=tuple(topics_by_name.values()),
        )


@dataclass
class LLMBatchItem:
    id: int
    fields: dict

    def to_json_value(self) -> dict:
        return prune_empty_json({"id": self.id, **self.fields}) or {"id": self.id}
