"""Tavily domain preferences, search execution, bilingual query planning, and web evidence records."""

from __future__ import annotations

import json
import os
import re
import unicodedata
from typing import Optional

from tavily import TavilyClient

from subtitle_translation.facade_compat import resolve_compat
from subtitle_translation.language_utils import render_prompt_template
from subtitle_translation.llm_session import (
    LLMConfig,
    LLMObjectRequest,
    TavilyQueryOutput,
    TavilySearchPlan,
    _ORIG_CONFIG_ROOT,
    _ORIG_LLM_JSON_ONCE,
    _ORIG_LOG,
    _config_root,
    llm_json_once,
)
from subtitle_translation.project_logging import log
from subtitle_translation.project_metadata import (
    filter_video_description_for_glossary,
    read_video_metadata_fields,
)
from subtitle_translation.prompt_defaults import (
    _JSON_FORMAT,
    _JSON_OBJECT_FORMAT,
    _TAVILY_QUERY_FORMAT,
    _TAVILY_QUERY_PROMPT,
    _TAVILY_QUERY_TRANSLATE_FORMAT,
    _TAVILY_QUERY_TRANSLATE_PROMPT,
)
from subtitle_translation.rag_store import EmbeddingRetriever
from subtitle_translation.transcript_models import (
    TavilyDomainPreferences,
    Transcript,
    TranscriptContext,
    WebEvidenceEntry,
    WebEvidenceRecord,
    tavily_url_host,
    tavily_url_key,
    tavily_url_matches_domains,
    unique_non_empty_strings,
    unique_tavily_domains,
)

_ORIG_TAVILY_CLIENT = TavilyClient

GENERIC_TAVILY_TAGS = {
    "video",
    "youtube",
    "podcast",
    "reaction",
    "short",
    "shorts",
    "vlog",
    "interview",
    "clips",
    "clip",
    "highlights",
    "highlight",
    "trailer",
    "official",
    "channel",
    "tag",
    "tags",
    "generic tag",
}


def tavily_query_system_prompt(ctx: TranscriptContext) -> str:
    return (
        render_prompt_template(_TAVILY_QUERY_PROMPT, ctx)
        + "\n\n"
        + _JSON_FORMAT
        + "\n\n"
        + _JSON_OBJECT_FORMAT
        + "\n\n"
        + _TAVILY_QUERY_FORMAT
    )


def tavily_query_translate_system_prompt(ctx: TranscriptContext) -> str:
    return (
        render_prompt_template(_TAVILY_QUERY_TRANSLATE_PROMPT, ctx)
        + "\n\n"
        + _JSON_FORMAT
        + "\n\n"
        + _JSON_OBJECT_FORMAT
        + "\n\n"
        + _TAVILY_QUERY_TRANSLATE_FORMAT
    )


def load_tavily_domain_preferences(base_dir: str = "") -> TavilyDomainPreferences:
    config_root_fn = resolve_compat("_config_root", _config_root, _ORIG_CONFIG_ROOT)
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    root = base_dir or config_root_fn()
    preferences = TavilyDomainPreferences()
    for filename in ("tavily_domains.example.json", "tavily_domains.json"):
        path = os.path.join(root, filename)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                preferences = preferences.merge(TavilyDomainPreferences.from_json_value(json.load(f)))
        except (json.JSONDecodeError, OSError) as e:
            log_fn("WARNING", f"  Warning: failed to load {filename}: {e}")
    return preferences


_ORIG_LOAD_TAVILY_DOMAIN_PREFERENCES = load_tavily_domain_preferences


def select_tavily_preferred_domains(
    query: str,
    fields: dict,
    preferences: TavilyDomainPreferences,
    topic_hints: Optional[list[str]] = None,
) -> list[str]:
    domains: list[str] = [*preferences.global_domains]
    tags = fields.get("tags", [])
    if not isinstance(tags, list):
        tags = []
    haystack = "\n".join(
        str(part)
        for part in [
            query,
            fields.get("title", ""),
            fields.get("uploader", ""),
            fields.get("description", ""),
            " ".join(str(tag) for tag in tags),
            " ".join(str(hint) for hint in (topic_hints or [])),
        ]
        if part
    )
    match_text = tavily_query_dedupe_key(haystack)
    for topic in preferences.topics:
        keywords = unique_non_empty_strings([topic.name, *topic.keywords])
        keyword_keys = [tavily_query_dedupe_key(keyword) for keyword in keywords]
        if any(key and key in match_text for key in keyword_keys):
            domains.extend(topic.domains)
    return unique_tavily_domains(domains)


def merge_tavily_results(
    preferred_results: list[dict],
    general_results: Optional[list[dict]] = None,
    preferred_domains: Optional[list[str]] = None,
    max_results: int = 0,
) -> list[dict]:
    domains = unique_tavily_domains(preferred_domains or [])
    decorated: list[tuple[int, int, dict]] = []
    order = 0
    for stage_bonus, results in ((1, preferred_results), (0, general_results or [])):
        for result in results or []:
            if not isinstance(result, dict):
                continue
            url = str(result.get("url", "")).strip()
            if not url:
                continue
            domain_score = 10 if tavily_url_matches_domains(url, domains) else 0
            decorated.append((-(domain_score + stage_bonus), order, result))
            order += 1
    decorated.sort(key=lambda item: (item[0], item[1]))

    merged: list[dict] = []
    seen_urls: set[str] = set()
    for _, _, result in decorated:
        url_key = tavily_url_key(str(result.get("url", "")))
        if not url_key or url_key in seen_urls:
            continue
        seen_urls.add(url_key)
        merged.append(result)
        if max_results and len(merged) >= max_results:
            break
    return merged


def build_web_evidence_record(
    query: str,
    results: list[dict],
    topic_hints: Optional[list[str]] = None,
    preferred_domains: Optional[list[str]] = None,
    search_stage: str = "",
) -> WebEvidenceRecord:
    clean_query = re.sub(r"\s+", " ", str(query or "").strip())
    domains = unique_tavily_domains(preferred_domains or [])
    entries: list[WebEvidenceEntry] = []
    seen_urls: set[str] = set()
    for rank, item in enumerate(results or [], 1):
        if not isinstance(item, dict):
            continue
        url = str(item.get("url", "")).strip()
        url_key = tavily_url_key(url)
        if not url or not url_key or url_key in seen_urls:
            continue
        seen_urls.add(url_key)
        title = re.sub(r"\s+", " ", str(item.get("title", "")).strip())[:300]
        content = re.sub(r"\s+", " ", str(item.get("content", "")).strip())[:1600]
        if not title and not content:
            continue
        domain = str(item.get("domain", "")).strip() or tavily_url_host(url)
        entries.append(
            WebEvidenceEntry(
                url=url[:1000],
                title=title,
                content=content,
                domain=domain,
                preferred_domain_hit=tavily_url_matches_domains(url, domains),
                rank=rank,
            )
        )
    return WebEvidenceRecord(
        query=clean_query,
        topic_hints=unique_non_empty_strings(topic_hints or [], 24),
        preferred_domains=domains,
        search_stage=str(search_stage or "").strip(),
        results=entries,
    )


def _tavily_client_search(
    client,
    query: str,
    max_results: int,
    include_domains: Optional[list[str]] = None,
) -> list[dict]:
    kwargs = {
        "query": query,
        "max_results": max_results,
        "search_depth": "basic",
    }
    if include_domains:
        kwargs["include_domains"] = include_domains
    data = client.search(**kwargs)
    if not isinstance(data, dict):
        return []
    results = data.get("results", [])
    return results if isinstance(results, list) else []


def tavily_search(
    query: str,
    api_key: str,
    max_results: int = 5,
    preferred_domains: Optional[list[str]] = None,
) -> list[dict]:
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    client_cls = resolve_compat("TavilyClient", TavilyClient, _ORIG_TAVILY_CLIENT)
    max_results = max(1, int(max_results or 1))
    domains = unique_tavily_domains(preferred_domains or [])
    try:
        client = client_cls(api_key=api_key)
    except Exception as e:
        log_fn("WARNING", f"  Warning: Tavily client init failed: {e}")
        return []

    preferred_results: list[dict] = []
    if domains:
        try:
            preferred_results = _tavily_client_search(client, query, max_results, include_domains=domains)
        except Exception as e:
            log_fn("WARNING", f"  Warning: Tavily preferred-domain search failed: {e}")

    preferred_unique = merge_tavily_results(preferred_results, preferred_domains=domains, max_results=max_results)
    if domains and len(preferred_unique) >= max_results:
        return preferred_unique

    general_results: list[dict] = []
    try:
        general_results = _tavily_client_search(client, query, max_results)
    except Exception as e:
        log_fn("WARNING", f"  Warning: Tavily search failed: {e}")

    return merge_tavily_results(preferred_results, general_results, preferred_domains=domains, max_results=max_results)


_ORIG_TAVILY_SEARCH = tavily_search


def is_substantive_tavily_tag(tag: str) -> bool:
    clean = re.sub(r"\s+", " ", str(tag).strip())
    if len(clean) < 3:
        return False
    lowered = clean.lower().strip("#")
    if lowered in GENERIC_TAVILY_TAGS:
        return False
    if re.fullmatch(r"[\W_]+", clean):
        return False
    return True


def tavily_query_dedupe_key(query: str) -> str:
    clean = unicodedata.normalize("NFKC", str(query))
    clean = "".join(ch for ch in clean if unicodedata.category(ch) != "Cf")
    clean = clean.casefold()
    clean = re.sub(r"[`'’‘´]", "", clean)
    clean = re.sub(r"[‐‑‒–—―-]+", " ", clean)
    clean = re.sub(r"[^\w\s+#]+", " ", clean, flags=re.UNICODE)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


def normalize_tavily_query(query: str) -> str:
    return re.sub(r"\s+", " ", str(query).strip())[:200].rstrip()


def unique_tavily_queries(
    raw_queries: list[str],
    max_queries: int,
    seen_keys: Optional[set[str]] = None,
) -> list[str]:
    query_by_key: dict[str, str] = {}
    seen = seen_keys if seen_keys is not None else set()
    for raw in raw_queries:
        if len(query_by_key) >= max_queries:
            break
        query = normalize_tavily_query(raw)
        if not query:
            continue
        key = tavily_query_dedupe_key(query)
        if not key or key in seen:
            continue
        seen.add(key)
        query_by_key[key] = query
    return list(query_by_key.values())


def merge_tavily_queries_with_fallbacks(agent_queries: list[str], fields: dict, max_queries: int = 8) -> list[str]:
    title = str(fields.get("title", "")).strip()
    uploader = str(fields.get("uploader", "")).strip()
    tags = fields.get("tags", [])
    candidates: list[str] = []
    if title:
        candidates.append(title)
        if uploader:
            candidates.append(f"{title} {uploader}")
        if isinstance(tags, list):
            for tag in tags:
                clean_tag = re.sub(r"\s+", " ", str(tag).strip())
                if is_substantive_tavily_tag(clean_tag):
                    candidates.append(f"{title} {clean_tag}")
    candidates.extend(agent_queries)

    return unique_tavily_queries(candidates, max_queries)


def merge_source_and_target_tavily_queries(
    source_queries: list[str],
    target_queries: list[str],
    max_queries_per_language: int,
) -> list[str]:
    max_queries_per_language = max(1, int(max_queries_per_language or 1))
    seen: set[str] = set()
    source_unique = unique_tavily_queries(source_queries, max_queries_per_language, seen)
    target_unique = unique_tavily_queries(target_queries, max_queries_per_language, seen)

    queries: list[str] = []
    max_len = max(len(source_unique), len(target_unique))
    for idx in range(max_len):
        if idx < len(source_unique):
            queries.append(source_unique[idx])
        if idx < len(target_unique):
            queries.append(target_unique[idx])
    return queries


def translate_tavily_query_output(
    source_queries: list[str],
    ctx: TranscriptContext,
    llm: LLMConfig,
    topic_hints: Optional[list[str]] = None,
) -> TavilyQueryOutput:
    if not source_queries or ctx.source_lang_code == ctx.target_lang_code:
        return TavilyQueryOutput([])
    llm_once_fn = resolve_compat("llm_json_once", llm_json_once, _ORIG_LLM_JSON_ONCE)
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    fields = {
        "source_language": ctx.source_lang_code,
        "target_language": ctx.target_lang_code,
        "queries": source_queries,
    }
    if topic_hints:
        fields["topic_hints"] = topic_hints
    request = LLMObjectRequest(fields)
    try:
        response_obj = llm_once_fn(
            llm,
            tavily_query_translate_system_prompt(ctx),
            request,
            temperature=0.1,
            raw_label="translate_tavily_query_output",
        )
        return TavilyQueryOutput.from_json_value(response_obj, max_queries=len(source_queries))
    except Exception as e:
        log_fn("WARNING", f"  Warning: Tavily query translation failed: {e}")
        return TavilyQueryOutput([])


def build_tavily_search_plan(
    transcript: Transcript,
    ctx: TranscriptContext,
    llm: LLMConfig,
    max_queries: int = 8,
    retriever: EmbeddingRetriever | None = None,
) -> TavilySearchPlan:
    llm_once_fn = resolve_compat("llm_json_once", llm_json_once, _ORIG_LLM_JSON_ONCE)
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    fields = read_video_metadata_fields(ctx)
    description = filter_video_description_for_glossary(fields["description"], max_chars=1200)[0]
    retrieved_context: list[dict] = []
    if retriever is not None:
        semantic_query = "\n".join(
            part
            for part in [
                fields["title"],
                fields["uploader"],
                " ".join(fields["tags"][:20]),
                description,
            ]
            if part
        ).strip()
        if not semantic_query:
            semantic_query = "\n".join(transcript.text_lines()[:50]).strip()
        if semantic_query:
            retrieved = retriever.retrieve_texts([semantic_query], top_k=8)
            if retrieved:
                retrieved_context = retrieved[0]
    request_fields = {
        "title": fields["title"],
        "uploader": fields["uploader"],
        "url": fields["webpage_url"],
        "upload_time": fields["upload_time"],
        "description": description,
        "tags": fields["tags"][:20],
        "source_language": ctx.source_lang_code,
        "target_language": ctx.target_lang_code,
    }
    if retrieved_context:
        request_fields["retrieved_transcript_context"] = retrieved_context
    else:
        request_fields["transcript_excerpt"] = "\n".join(transcript.text_lines())[:3000]
    request = LLMObjectRequest(request_fields)
    try:
        response_obj = llm_once_fn(
            llm,
            tavily_query_system_prompt(ctx),
            request,
            temperature=0.2,
            raw_label="build_tavily_search_plan",
        )
        agent_output = TavilyQueryOutput.from_json_value(response_obj, max_queries=max_queries)
        source_queries = merge_tavily_queries_with_fallbacks(agent_output.queries, fields, max_queries=max_queries)
        target_output = translate_tavily_query_output(
            source_queries,
            ctx,
            llm,
            topic_hints=agent_output.topic_hints,
        )
        queries = merge_source_and_target_tavily_queries(
            source_queries,
            target_output.queries,
            max_queries_per_language=max_queries,
        )
        topic_hints = unique_non_empty_strings([*agent_output.topic_hints, *target_output.topic_hints], 32)
        return TavilySearchPlan(queries=queries, topic_hints=topic_hints)
    except Exception as e:
        log_fn("WARNING", f"  Warning: Tavily query agent failed: {e}")
        source_queries = merge_tavily_queries_with_fallbacks([], fields, max_queries=max_queries)
        target_output = translate_tavily_query_output(source_queries, ctx, llm)
        queries = merge_source_and_target_tavily_queries(
            source_queries,
            target_output.queries,
            max_queries_per_language=max_queries,
        )
        return TavilySearchPlan(queries=queries, topic_hints=target_output.topic_hints)


_ORIG_BUILD_TAVILY_SEARCH_PLAN = build_tavily_search_plan


def tavily_domain_preferences_to_json(preferences: TavilyDomainPreferences) -> dict:
    return {
        "global_domains": list(preferences.global_domains),
        "topics": [
            {
                "name": topic.name,
                "keywords": list(topic.keywords),
                "domains": list(topic.domains),
            }
            for topic in preferences.topics
        ],
    }
