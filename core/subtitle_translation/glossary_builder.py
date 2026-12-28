"""Glossary knowledge-base construction, Tavily tool session, finalizer, and fallback."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass

from subtitle_translation.facade_compat import resolve_compat
from subtitle_translation.language_utils import render_prompt_template
from subtitle_translation.llm_session import (
    _ORIG_CHAT_SESSION,
    _ORIG_LLM_JSON_ONCE,
    _ORIG_LOAD_PROMPT,
    _ORIG_LOG,
    ChatSession,
    CompletionRetryTemplate,
    GlossaryOutput,
    LLMConfig,
    LLMObjectRequest,
    _read_text_file,
    env_int,
    llm_json_once,
    load_prompt,
)
from subtitle_translation.project_logging import log, logged_stage
from subtitle_translation.project_metadata import (
    GLOSSARY_FALLBACK_MARKER,
    ensure_local_metadata_in_glossary,
    read_video_metadata_fields,
    write_glossary_file,
)
from subtitle_translation.prompt_defaults import (
    _GLOSSARY_FINALIZER_FORMAT,
    _GLOSSARY_FORMAT,
    _GLOSSARY_PROMPT_FALLBACK,
    _JSON_FORMAT,
    _JSON_OBJECT_FORMAT,
    _RETRIEVED_CONTEXT_RULES,
)
from subtitle_translation.rag_store import (
    EmbeddingRetriever,
    load_web_evidence_sidecar,
    write_web_evidence_sidecar,
)
from subtitle_translation.tavily_search import (
    _ORIG_BUILD_TAVILY_SEARCH_PLAN,
    _ORIG_LOAD_TAVILY_DOMAIN_PREFERENCES,
    _ORIG_TAVILY_SEARCH,
    build_tavily_search_plan,
    build_web_evidence_record,
    load_tavily_domain_preferences,
    select_tavily_preferred_domains,
    tavily_domain_preferences_to_json,
    tavily_search,
)
from subtitle_translation.transcript_models import (
    GlossaryBuildArtifact,
    TavilyDomainPreferences,
    Transcript,
    TranscriptContext,
    WebEvidenceRecord,
    WebEvidenceSidecar,
    json_string_list,
    unique_non_empty_strings,
    unique_tavily_domains,
)


def glossary_base_prompt(ctx: TranscriptContext, retriever: EmbeddingRetriever | None) -> str:
    load_prompt_fn = resolve_compat("load_prompt", load_prompt, _ORIG_LOAD_PROMPT)
    return render_prompt_template(load_prompt_fn("glossary_prompt", _GLOSSARY_PROMPT_FALLBACK), ctx) + (
        "\n\n" + _RETRIEVED_CONTEXT_RULES if retriever is not None else ""
    )


def glossary_system_prompt(ctx: TranscriptContext, retriever: EmbeddingRetriever | None) -> str:
    return (
        glossary_base_prompt(ctx, retriever)
        + "\n\n"
        + _JSON_FORMAT
        + "\n\n"
        + _JSON_OBJECT_FORMAT
        + "\n\n"
        + render_prompt_template(_GLOSSARY_FORMAT, ctx)
    )


def glossary_finalizer_system_prompt(ctx: TranscriptContext, retriever: EmbeddingRetriever | None) -> str:
    return glossary_base_prompt(ctx, retriever) + "\n\n" + render_prompt_template(_GLOSSARY_FINALIZER_FORMAT, ctx)


@dataclass(frozen=True)
class GlossaryBuildOptions:
    tavily_key: str = ""
    tavily_max_results: int = 20
    tavily_max_queries: int = 15
    retriever: EmbeddingRetriever | None = None
    force: bool = False

    @staticmethod
    def from_env(env: dict[str, str], retriever: EmbeddingRetriever | None = None, force: bool = False) -> GlossaryBuildOptions:
        return GlossaryBuildOptions(
            tavily_key=env.get("TAVILY_API_KEY", ""),
            tavily_max_results=env_int(env.get("TAVILY_MAX_RESULTS", ""), 20),
            tavily_max_queries=env_int(env.get("TAVILY_MAX_QUERIES", ""), 15),
            retriever=retriever,
            force=force,
        )

    def use_tool_session(self) -> bool:
        return bool(self.tavily_key and int(self.tavily_max_queries or 0) > 0)


@dataclass(frozen=True)
class GlossaryRequestArgs:
    metadata_fields: dict
    retriever: EmbeddingRetriever | None = None
    tavily_preferences: TavilyDomainPreferences | None = None


@dataclass(frozen=True)
class GlossaryToolRuntime:
    tavily_key: str
    metadata_fields: dict
    preferences: TavilyDomainPreferences
    max_results: int

    def execute_tavily_search(self, args: dict) -> dict:
        tavily_search_fn = resolve_compat("tavily_search", tavily_search, _ORIG_TAVILY_SEARCH)
        query = re.sub(r"\s+", " ", str(args.get("query", "")).strip())
        topic_hints = json_string_list(args.get("topic_hints", []))
        requested_domains = unique_tavily_domains(json_string_list(args.get("preferred_domains", [])))
        if not query:
            return {"error": "missing query", "results": []}

        preferred_domains = unique_tavily_domains(
            [
                *select_tavily_preferred_domains(
                    query,
                    self.metadata_fields,
                    self.preferences,
                    topic_hints=topic_hints,
                ),
                *requested_domains,
            ]
        )
        results = tavily_search_fn(
            query,
            self.tavily_key,
            max_results=max(1, min(self.max_results, 3)),
            preferred_domains=preferred_domains,
        )
        return {
            "query": query,
            "topic_hints": unique_non_empty_strings(topic_hints, 24),
            "preferred_domains": preferred_domains,
            "results": [
                {
                    "url": str(item.get("url", ""))[:500],
                    "title": str(item.get("title", ""))[:200],
                    "content": str(item.get("content", ""))[:1000],
                }
                for item in results
                if isinstance(item, dict)
            ],
        }


def glossary_tavily_tool_schema() -> dict:
    return {
        "type": "function",
        "function": {
            "name": "tavily_search",
            "description": (
                "Search the web for authoritative terminology, names, works, quotes, "
                "background concepts, and ASR corrections needed to build the glossary."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Compact keyword query. Correct likely ASR errors before searching.",
                    },
                    "topic_hints": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional topic/category hints used to select preferred domains.",
                    },
                    "preferred_domains": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional extra authoritative domains to prefer for this query.",
                    },
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    }


def get_message_value(value, key: str, default=None):
    if isinstance(value, dict):
        return value.get(key, default)
    return getattr(value, key, default)


def tool_call_to_message_value(tool_call) -> dict:
    function = get_message_value(tool_call, "function")
    return {
        "id": str(get_message_value(tool_call, "id", "")),
        "type": str(get_message_value(tool_call, "type", "function") or "function"),
        "function": {
            "name": str(get_message_value(function, "name", "")),
            "arguments": str(get_message_value(function, "arguments", "") or "{}"),
        },
    }


def assistant_message_to_json_value(message) -> dict:
    data = {
        "role": str(get_message_value(message, "role", "assistant") or "assistant"),
        "content": get_message_value(message, "content", None),
    }
    tool_calls = get_message_value(message, "tool_calls", None) or []
    if tool_calls:
        data["tool_calls"] = [tool_call_to_message_value(call) for call in tool_calls]
    return data


def parse_tool_arguments(tool_call) -> dict:
    function = get_message_value(tool_call, "function")
    raw_args = str(get_message_value(function, "arguments", "") or "{}")
    try:
        args = json.loads(raw_args)
    except json.JSONDecodeError:
        return {}
    return args if isinstance(args, dict) else {}


def is_glossary_tool_call_format_issue(choice, message) -> bool:
    if get_message_value(message, "tool_calls", None):
        return False
    finish_reason = str(get_message_value(choice, "finish_reason", "") or "").strip()
    if finish_reason == "tool_calls":
        return True
    content = str(get_message_value(message, "content", "") or "").strip()
    return bool(content and "tool_calls" in content and not content.startswith("{"))


def build_glossary_request_fields(
    transcript: Transcript,
    ctx: TranscriptContext,
    args: GlossaryRequestArgs,
) -> dict:
    metadata_fields = args.metadata_fields
    title = metadata_fields["title"]
    desc_text = metadata_fields["description"]
    tags = metadata_fields["tags"]
    transcript_text = "\n".join(transcript.text_lines())
    request_fields = {
        "title": title,
        "uploader": metadata_fields["uploader"],
        "url": metadata_fields["webpage_url"],
        "upload_time": metadata_fields["upload_time"],
        "source_language": ctx.source_lang_code,
        "target_language": ctx.target_lang_code,
        "description": desc_text[:1000],
        "tags": tags[:20],
    }
    if args.tavily_preferences is not None:
        request_fields["tavily_domain_preferences"] = tavily_domain_preferences_to_json(args.tavily_preferences)
        request_fields["tool_instructions"] = (
            "Use tavily_search when web evidence is needed. Prefer compact keyword queries, "
            "correct likely ASR mistakes before searching, and use the provided domain preferences."
        )
    if args.retriever is not None:
        query = "\n".join([title, desc_text[:2000], " ".join(tags[:20]), transcript_text[:4000]]).strip()
        retrieved = args.retriever.retrieve_texts([query], top_k=12)
        if retrieved:
            request_fields["retrieved_context"] = retrieved[0]
    if "retrieved_context" not in request_fields:
        request_fields["transcript_excerpt"] = transcript_text[:8000]
    return request_fields


def build_glossary_finalizer_request_fields(request_fields: dict, sidecar: WebEvidenceSidecar) -> dict:
    fields = {
        key: value
        for key, value in request_fields.items()
        if key not in {"tavily_domain_preferences", "tool_instructions"}
    }
    if sidecar.has_records():
        fields["web_evidence"] = sidecar.to_json_value()
    fields["finalization_instruction"] = (
        "Search is complete or unavailable. Build the final glossary now; do not request more tools."
    )
    return fields


def local_glossary_markdown_from_evidence(request_fields: dict, sidecar: WebEvidenceSidecar) -> str:
    title = str(request_fields.get("title", "") or "").strip()
    source_language = str(request_fields.get("source_language", "") or "").strip()
    target_language = str(request_fields.get("target_language", "") or "").strip()
    heading = "# 术语知识库" + (f" - {title}" if title else "")
    lines = [
        heading,
        "",
        "## 背景",
        "- 远端模型未返回可解析的 glossary 格式；以下为本地根据已获取网页证据生成的保守草稿。",
    ]
    if source_language or target_language:
        lines.append(f"- 语言方向：{source_language or '?'} -> {target_language or '?'}")
    lines.extend(
        [
            "",
            "## 核心术语",
            "| 原文术语 | 推荐译法 | 说明 |",
            "|---|---|---|",
            "| (?) | (?) | 请根据下方网页证据人工补充和确认。 |",
            "",
            "## 态度基调",
            "- 待人工根据视频内容补充。",
            "",
            "## 关键论点",
            "- 待人工根据视频内容补充。",
        ]
    )
    if sidecar.has_records():
        lines.extend(["", "## 网页证据"])
        for record in sidecar.records:
            if not record.query or not record.results:
                continue
            lines.append(f"- Query: {record.query}")
            for entry in record.results[:3]:
                label = entry.title or entry.domain or entry.url
                summary = re.sub(r"\s+", " ", entry.content).strip()[:300]
                if entry.url:
                    lines.append(f"  - {label}: {entry.url}")
                if summary:
                    lines.append(f"    - {summary}")
    return "\n".join(lines).rstrip() + "\n"


def finalize_glossary_from_evidence(
    request_fields: dict,
    sidecar: WebEvidenceSidecar,
    ctx: TranscriptContext,
    llm: LLMConfig,
    options: GlossaryBuildOptions,
) -> GlossaryBuildArtifact:
    chat_session_cls = resolve_compat("ChatSession", ChatSession, _ORIG_CHAT_SESSION)
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    request = LLMObjectRequest(build_glossary_finalizer_request_fields(request_fields, sidecar))
    session = chat_session_cls(
        llm,
        glossary_finalizer_system_prompt(ctx, options.retriever),
        temperature=0.3,
        disable_response_format=True,
    )
    try:
        content, glossary_output = session.ask_validated(
            request.to_json_text(),
            lambda value: GlossaryOutput.from_model_content(value),
            retry_template=CompletionRetryTemplate(
                attempts=3,
                label="Glossary finalizer",
            ),
            retry_feedback=lambda _answer, error, _attempt: (
                "INVALID FORMAT. The previous response could not be parsed: "
                f"{error}\n\n"
                "Do not output <tool_call>, tool_calls, search requests, analysis prose, or markdown outside the allowed wrapper.\n"
                "Return only one of these two formats:\n"
                '1. A JSON object exactly like {"markdown": "..."}\n'
                "2. A tagged markdown block exactly wrapped by <GLOSSARY_MARKDOWN> and </GLOSSARY_MARKDOWN>\n"
                "Use the existing web_evidence in the previous user JSON. Do not ask for more search."
            ),
        )
    except Exception as e:
        log_fn("WARNING", f"Warning: glossary finalizer failed; using local web-evidence draft: {e}")
        return GlossaryBuildArtifact(
            markdown=local_glossary_markdown_from_evidence(request_fields, sidecar),
            web_evidence=sidecar,
        )
    log_fn("DEBUG", f"Glossary finalizer response received: chars={len(content)}")
    markdown_text = glossary_output.markdown if isinstance(glossary_output, GlossaryOutput) else str(glossary_output)
    return GlossaryBuildArtifact(markdown=markdown_text, web_evidence=sidecar)


def build_glossary_with_tools(
    transcript: Transcript,
    ctx: TranscriptContext,
    llm: LLMConfig,
    options: GlossaryBuildOptions,
) -> GlossaryBuildArtifact:
    load_prefs_fn = resolve_compat(
        "load_tavily_domain_preferences",
        load_tavily_domain_preferences,
        _ORIG_LOAD_TAVILY_DOMAIN_PREFERENCES,
    )
    chat_session_cls = resolve_compat("ChatSession", ChatSession, _ORIG_CHAT_SESSION)
    log_fn = resolve_compat("log", log, _ORIG_LOG)

    metadata_fields = read_video_metadata_fields(ctx)
    preferences = load_prefs_fn()
    runtime = GlossaryToolRuntime(
        tavily_key=options.tavily_key,
        metadata_fields=metadata_fields,
        preferences=preferences,
        max_results=options.tavily_max_results,
    )
    request_fields = build_glossary_request_fields(
        transcript,
        ctx,
        GlossaryRequestArgs(
            metadata_fields=metadata_fields,
            retriever=options.retriever,
            tavily_preferences=preferences,
        ),
    )
    request = LLMObjectRequest(request_fields)
    session = chat_session_cls(
        llm,
        glossary_system_prompt(ctx, options.retriever)
        + "\n\n"
        + (
            "You may call tavily_search for web evidence before returning the final glossary JSON. "
            "When tool calls are no longer available, return the best final glossary JSON using the evidence already provided."
        ),
        temperature=0.3,
        disable_response_format=True,
    )
    session.messages.append({"role": "user", "content": request.to_json_text()})
    tools = [glossary_tavily_tool_schema()]
    max_tool_queries = max(0, int(options.tavily_max_queries or 0))
    used_tool_queries = 0
    max_format_retries = max(1, max_tool_queries)
    format_retries = 0
    evidence_records: list[WebEvidenceRecord] = []

    for _ in range(max_tool_queries + max_format_retries + 2):
        allow_tools = used_tool_queries < max_tool_queries
        kwargs = {
            "tools": tools,
            "tool_choice": "auto" if allow_tools else "none",
        }
        response = session.create(
            retry_template=CompletionRetryTemplate(
                attempts=3,
                label="Glossary tool completion",
            ),
            **kwargs,
        )
        choice = response.choices[0]
        message = choice.message
        tool_calls = get_message_value(message, "tool_calls", None) or []
        if allow_tools and is_glossary_tool_call_format_issue(choice, message):
            format_retries += 1
            if format_retries > max_format_retries:
                raise RuntimeError("glossary tool call format retry limit reached")
            log_fn(
                "INFO",
                f"Glossary: malformed tool-call response, retrying ({format_retries}/{max_format_retries})",
            )
            continue
        if tool_calls and allow_tools:
            format_retries = 0
            session.messages.append(assistant_message_to_json_value(message))
            for tool_call in tool_calls:
                tool_name = get_message_value(get_message_value(tool_call, "function"), "name", "")
                if used_tool_queries >= max_tool_queries:
                    tool_result = {"error": "Tavily query budget exhausted", "results": []}
                elif tool_name != "tavily_search":
                    used_tool_queries += 1
                    tool_result = {"error": f"unknown tool: {tool_name}", "results": []}
                else:
                    used_tool_queries += 1
                    tool_result = runtime.execute_tavily_search(parse_tool_arguments(tool_call))
                    record = build_web_evidence_record(
                        tool_result.get("query", ""),
                        tool_result.get("results", []),
                        topic_hints=json_string_list(tool_result.get("topic_hints", [])),
                        preferred_domains=json_string_list(tool_result.get("preferred_domains", [])),
                        search_stage="tool",
                    )
                    if record.query and record.results:
                        evidence_records.append(record)
                log_fn(
                    "INFO",
                    f"Glossary tool result ({tool_name}, {used_tool_queries}/{max_tool_queries}): {tool_result.get('query', '')}",
                )
                session.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(get_message_value(tool_call, "id", "")),
                        "content": json.dumps(tool_result, ensure_ascii=False),
                    }
                )
            continue
        if tool_calls:
            raise RuntimeError("glossary Tavily query budget reached before final answer")
        content = str(get_message_value(message, "content", "") or "")
        log_fn("DEBUG", f"Glossary response received: chars={len(content)}")
        sidecar = WebEvidenceSidecar(records=evidence_records)
        if sidecar.has_records():
            return finalize_glossary_from_evidence(request_fields, sidecar, ctx, llm, options)
        try:
            return GlossaryBuildArtifact(
                markdown=GlossaryOutput.from_model_content(content).markdown,
                web_evidence=sidecar,
            )
        except Exception as e:
            log_fn("INFO", f"Glossary: final response was not parseable; using finalizer retry: {e}")
            return finalize_glossary_from_evidence(request_fields, sidecar, ctx, llm, options)

    raise RuntimeError("glossary tool session ended without final answer")


_ORIG_BUILD_GLOSSARY_WITH_TOOLS = build_glossary_with_tools


def write_glossary_generation_fallback(ctx: TranscriptContext) -> str:
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    metadata = ensure_local_metadata_in_glossary("", ctx)
    if not metadata:
        return ""
    glossary = write_glossary_file(ctx, f"{GLOSSARY_FALLBACK_MARKER}\n{metadata}")
    if glossary:
        log_fn("INFO", f"Glossary fallback: {ctx.glossary}")
    return glossary


def build_tavily_search_evidence(
    transcript: Transcript,
    ctx: TranscriptContext,
    llm: LLMConfig,
    metadata_fields: dict,
    options: GlossaryBuildOptions,
) -> WebEvidenceSidecar:
    if not options.tavily_key or int(options.tavily_max_queries or 0) <= 0:
        return WebEvidenceSidecar()

    load_prefs_fn = resolve_compat(
        "load_tavily_domain_preferences",
        load_tavily_domain_preferences,
        _ORIG_LOAD_TAVILY_DOMAIN_PREFERENCES,
    )
    build_plan_fn = resolve_compat(
        "build_tavily_search_plan",
        build_tavily_search_plan,
        _ORIG_BUILD_TAVILY_SEARCH_PLAN,
    )
    tavily_search_fn = resolve_compat("tavily_search", tavily_search, _ORIG_TAVILY_SEARCH)
    log_fn = resolve_compat("log", log, _ORIG_LOG)

    records: list[WebEvidenceRecord] = []
    domain_preferences = load_prefs_fn()
    search_plan = build_plan_fn(
        transcript,
        ctx,
        llm,
        max_queries=max(1, options.tavily_max_queries),
        retriever=options.retriever,
    )
    per_query_results = max(1, min(options.tavily_max_results, 3))
    for q in search_plan.queries:
        preferred_domains = select_tavily_preferred_domains(
            q,
            metadata_fields,
            domain_preferences,
            topic_hints=search_plan.topic_hints,
        )
        domain_hint = f" ({len(preferred_domains)} preferred domains)" if preferred_domains else ""
        log_fn("INFO", f"  Searching: {q[:60]}{domain_hint}")
        results = tavily_search_fn(q, options.tavily_key, per_query_results, preferred_domains=preferred_domains)
        record = build_web_evidence_record(
            q,
            results,
            topic_hints=search_plan.topic_hints,
            preferred_domains=preferred_domains,
            search_stage="fallback",
        )
        if record.query and record.results:
            records.append(record)

    return WebEvidenceSidecar(records=records)


@logged_stage("glossary")
def build_glossary(
    transcript: Transcript,
    ctx: TranscriptContext,
    llm: LLMConfig,
    options: GlossaryBuildOptions | None = None,
) -> str:
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    build_with_tools_fn = resolve_compat(
        "build_glossary_with_tools",
        build_glossary_with_tools,
        _ORIG_BUILD_GLOSSARY_WITH_TOOLS,
    )
    llm_once_fn = resolve_compat("llm_json_once", llm_json_once, _ORIG_LLM_JSON_ONCE)

    options = options or GlossaryBuildOptions()
    metadata_fields = read_video_metadata_fields(ctx)
    cached_glossary = _read_text_file(ctx.glossary) if os.path.isfile(ctx.glossary) else ""
    if (
        not options.force
        and cached_glossary.strip()
        and not cached_glossary.lstrip().startswith(GLOSSARY_FALLBACK_MARKER)
    ):
        glossary = write_glossary_file(ctx, ensure_local_metadata_in_glossary(cached_glossary, ctx))
        if (
            options.tavily_key
            and int(options.tavily_max_queries or 0) > 0
            and not load_web_evidence_sidecar(ctx.web_evidence_json).has_records()
        ):
            sidecar = build_tavily_search_evidence(transcript, ctx, llm, metadata_fields, options)
            write_web_evidence_sidecar(ctx, sidecar)
            if sidecar.has_records():
                log_fn("INFO", f"Web evidence: {ctx.web_evidence_json}")
        log_fn("INFO", f"Glossary cache: {ctx.glossary}")
        return glossary

    title = metadata_fields["title"]
    tags = metadata_fields["tags"]
    desc_text = metadata_fields["description"]
    transcript_text = "\n".join(transcript.text_lines())

    if options.use_tool_session():
        log_fn(
            "INFO",
            f"Glossary: generating with {llm.provider} / {llm.model_name()} (Tavily queries={options.tavily_max_queries})",
        )
        try:
            artifact = build_with_tools_fn(
                transcript,
                ctx,
                llm,
                options,
            )
            write_web_evidence_sidecar(ctx, artifact.web_evidence)
            glossary = write_glossary_file(ctx, ensure_local_metadata_in_glossary(artifact.markdown, ctx))
            log_fn("INFO", f"Glossary: {ctx.glossary}")
            if artifact.web_evidence.has_records():
                log_fn("INFO", f"Web evidence: {ctx.web_evidence_json}")
            return glossary
        except Exception as e:
            log_fn("WARNING", f"Warning: glossary tool session failed: {e}")
            log_fn("INFO", "Glossary: falling back to query-agent Tavily search")

    sidecar = build_tavily_search_evidence(transcript, ctx, llm, metadata_fields, options)
    write_web_evidence_sidecar(ctx, sidecar)
    search_text = sidecar.prompt_text(max_chars=4000)

    request_fields = {
        "title": title,
        "transcript_excerpt": transcript_text[:8000],
        "description": desc_text[:1000],
        "tags": tags[:20],
        "search_results": search_text[:4000] if search_text else "",
    }
    if options.retriever is not None:
        query = "\n".join([title, desc_text[:2000], " ".join(tags[:20]), transcript_text[:4000]]).strip()
        retrieved = options.retriever.retrieve_texts([query], top_k=12)
        if retrieved:
            request_fields["retrieved_context"] = retrieved[0]

    request = LLMObjectRequest(request_fields)
    log_fn("INFO", f"Glossary: generating with {llm.provider} / {llm.model_name()}")
    try:
        response_obj = llm_once_fn(
            llm,
            glossary_system_prompt(ctx, options.retriever),
            request,
            temperature=0.3,
            raw_label="build_glossary",
            disable_response_format=True,
        )
        glossary_output = GlossaryOutput.from_json_value(response_obj)
        glossary = ensure_local_metadata_in_glossary(glossary_output.markdown, ctx)
    except Exception as e:
        log_fn("WARNING", f"Warning: glossary generation failed: {e}")
        return write_glossary_generation_fallback(ctx)

    glossary = write_glossary_file(ctx, glossary)
    log_fn("INFO", f"Glossary: {ctx.glossary}")
    if sidecar.has_records():
        log_fn("INFO", f"Web evidence: {ctx.web_evidence_json}")
    return glossary


_ORIG_BUILD_GLOSSARY = build_glossary
