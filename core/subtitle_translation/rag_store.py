"""Optional Chroma RAG vector store, single-input embeddings, and chunk builders."""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from openai import OpenAI

try:
    from langchain_core.documents import Document as _LangChainDocument
    from langchain_core.embeddings import Embeddings as _LangChainEmbeddings

    Document: Any = _LangChainDocument
    Embeddings: Any = _LangChainEmbeddings
except ImportError:

    @dataclass
    class _FallbackDocument:
        page_content: str
        metadata: dict[str, Any] = field(default_factory=dict)

    class _FallbackEmbeddings:
        """Minimal fallback base class when optional `[rag]` dependencies are not installed."""

    Document = _FallbackDocument
    Embeddings = _FallbackEmbeddings


import contextlib

from subtitle_translation.artifacts import atomic_write_json
from subtitle_translation.facade_compat import resolve_compat
from subtitle_translation.llm_session import (
    _ORIG_CONFIG_ROOT,
    _ORIG_LOAD_PROVIDERS,
    _ORIG_LOG,
    _ORIG_OPENAI,
    _config_root,
    _read_text_file,
    env_flag,
    env_int,
    load_providers,
    resolve_provider_model,
)
from subtitle_translation.project_logging import log, logged_stage
from subtitle_translation.prompt_defaults import _BUILTIN_PROVIDERS
from subtitle_translation.transcript_models import (
    SplitEvent,
    Transcript,
    TranscriptContext,
    TranscriptSegment,
    WebEvidenceSidecar,
    unique_non_empty_strings,
)

TRANSCRIPT_CHUNK_MAX_SECONDS = 60.0
TRANSCRIPT_CHUNK_MAX_SEGMENTS = 24
TRANSCRIPT_CHUNK_OVERLAP_SECONDS = 10.0
TRANSCRIPT_CHUNK_OVERLAP_MAX_SEGMENTS = 4
TRANSCRIPT_CHUNK_OVERLAP_MAX_RATIO = 0.25
CHROMA_WRITE_BATCH_SIZE = 64
_ORIG_CHROMA_WRITE_BATCH_SIZE = CHROMA_WRITE_BATCH_SIZE


def embedding_enabled_for_stage(only_scenes: bool) -> bool:
    return not only_scenes


@dataclass
class EmbeddingConfig:
    enabled: bool = False
    provider: str = "openai"
    model: str = ""
    store: str = "chroma"
    chroma_dir: str = ""
    top_k: int = 6
    chunk_chars: int = 800

    @staticmethod
    def from_env(env: dict[str, str], ctx: TranscriptContext) -> EmbeddingConfig:
        enabled = env_flag(env.get("EMBEDDING_ENABLED", "0"))
        provider = (env.get("EMBEDDING_PROVIDER", "openai") or "openai").strip()
        model = resolve_provider_model(provider, env.get("EMBEDDING_MODEL", ""))
        store = (env.get("EMBEDDING_STORE", "chroma") or "chroma").lower()
        chroma_dir = env.get("EMBEDDING_CHROMA_DIR", "") or os.path.join(ctx.dir, "chroma_db")
        return EmbeddingConfig(
            enabled=enabled,
            provider=provider,
            model=model,
            store=store,
            chroma_dir=chroma_dir,
            top_k=env_int(env.get("EMBEDDING_TOP_K", ""), 6),
            chunk_chars=env_int(env.get("EMBEDDING_CHUNK_CHARS", ""), 800),
        )


@dataclass
class EmbeddingChunk:
    chunk_id: str
    source: str
    text: str
    start: float | None = None
    end: float | None = None
    metadata: dict = field(default_factory=dict)
    context_text: str | None = None

    def to_document(self) -> Any:
        metadata: dict[str, Any] = {
            "id": self.chunk_id,
            "source": self.source,
        }
        if self.start is not None:
            metadata["start"] = self.start
        if self.end is not None:
            metadata["end"] = self.end
        if self.context_text and self.context_text != self.text:
            metadata["context_text"] = self.context_text
        metadata.update(self.metadata)
        return Document(page_content=self.text, metadata=metadata)


def documents_to_retrieved_context(documents: list[Any]) -> list[dict[str, Any]]:
    contexts: list[dict[str, Any]] = []
    for doc in documents:
        metadata = dict(doc.metadata or {})
        context_text = metadata.pop("context_text", doc.page_content)
        data: dict[str, Any] = {
            "id": str(metadata.pop("id", "")),
            "source": str(metadata.pop("source", "")),
            "text": str(context_text),
        }
        for key in ("start", "end"):
            if key in metadata:
                data[key] = metadata.pop(key)
        if metadata:
            data["metadata"] = metadata
        contexts.append(data)
    return contexts


class SingleInputEmbeddings(Embeddings):
    def __init__(self, client: OpenAI, model: str, *, on_use: Callable[[], None] | None = None):
        self.client = client
        self.model = model
        self.on_use = on_use

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        response = self.client.embeddings.create(
            model=self.model,
            input=text,
            encoding_format="float",
        )
        if len(response.data) != 1:
            raise ValueError("Embedding response must contain exactly one vector")
        if self.on_use is not None:
            self.on_use()
            self.on_use = None
        return response.data[0].embedding


def embedding_function(config: EmbeddingConfig, env: dict[str, str]) -> SingleInputEmbeddings:
    providers_fn = resolve_compat("load_providers", load_providers, _ORIG_LOAD_PROVIDERS)
    providers = providers_fn()
    if config.provider not in providers:
        raise ValueError(f"unknown embedding provider: {config.provider}")
    provider_cfg = providers[config.provider]
    if not config.model:
        raise ValueError(
            f"embedding model is empty for provider {config.provider}; "
            "set EMBEDDING_MODEL or provider.default_model"
        )
    key_name = provider_cfg["env_key"]
    api_key = env.get(key_name, "")
    if not api_key:
        raise ValueError(f"{key_name} not found in environment or .env file")
    openai_cls = resolve_compat("OpenAI", OpenAI, _ORIG_OPENAI)
    client = openai_cls(
        base_url=provider_cfg["url"],
        api_key=api_key,
        default_headers=provider_cfg.get("extra_headers", {}),
    )
    config_root_fn = resolve_compat("_config_root", _config_root, _ORIG_CONFIG_ROOT)
    providers_path = Path(config_root_fn()) / "providers.json"

    def record_use():
        from subtitle_translation.model_context import cache_used_model

        cache_used_model(
            providers_path,
            config.provider,
            provider_cfg,
            _BUILTIN_PROVIDERS.get(config.provider),
            config.model,
        )

    return SingleInputEmbeddings(client, config.model, on_use=record_use)


def open_chroma_store(config: EmbeddingConfig, env: dict[str, str]):
    if config.store != "chroma":
        raise ValueError(f"unsupported EMBEDDING_STORE={config.store}; only chroma is available")
    try:
        from langchain_chroma import Chroma
    except ImportError as exc:
        raise RuntimeError(
            "Chroma RAG dependencies are not installed. "
            "Install optional RAG support (`uv sync --extra desktop --extra rag`) "
            "or set EMBEDDING_ENABLED=0."
        ) from exc
    os.makedirs(config.chroma_dir, exist_ok=True)
    return Chroma(
        persist_directory=config.chroma_dir,
        embedding_function=embedding_function(config, env),
    )


_ORIG_OPEN_CHROMA_STORE = open_chroma_store


class EmbeddingRetriever:
    def __init__(self, config: EmbeddingConfig, env: dict[str, str]):
        open_store_fn = resolve_compat("open_chroma_store", open_chroma_store, _ORIG_OPEN_CHROMA_STORE)
        self.config = config
        self.vector_store = open_store_fn(config, env)

    def retrieve_texts(self, texts: list[str], top_k: int | None = None) -> list[list[dict]]:
        clean_texts = [text.strip() for text in texts]
        if not clean_texts:
            return []
        limit = top_k or self.config.top_k
        return [
            documents_to_retrieved_context(self.vector_store.similarity_search(text, k=limit))
            for text in clean_texts
        ]

    def retrieve_texts_excluding(
        self,
        texts: list[str],
        *,
        top_k: int | None = None,
        exclude_ids: list[set[str]] | None = None,
    ) -> list[list[dict]]:
        """Retrieve up to ``top_k`` chunks per query while filtering self-echo chunk IDs."""
        clean_texts = [text.strip() for text in texts]
        if not clean_texts:
            return []
        limit = max(1, int(top_k or self.config.top_k))
        results: list[list[dict]] = []
        for idx, text in enumerate(clean_texts):
            excluded = exclude_ids[idx] if (exclude_ids is not None and idx < len(exclude_ids)) else set()
            fetch_k = limit + len(excluded)
            docs = self.vector_store.similarity_search(text, k=fetch_k)
            contexts = documents_to_retrieved_context(docs)
            if excluded:
                contexts = [item for item in contexts if item.get("id") not in excluded]
            results.append(contexts[:limit])
        return results


_ORIG_EMBEDDING_RETRIEVER = EmbeddingRetriever


def transcript_chunk_id(segments: list[TranscriptSegment]) -> str:
    first = segments[0]
    last = segments[-1]
    if first.index == last.index:
        return f"transcript:{first.index}"
    return f"transcript:{first.index}-{last.index}"


def transcript_chunk_line(seg: TranscriptSegment) -> str:
    return f"[{seg.index}] {seg.source_text().strip()}"


def embedding_timestamp(seconds: float) -> str:
    total_ms = max(0, int(round(float(seconds) * 1000)))
    ms = total_ms % 1000
    total_seconds = total_ms // 1000
    s = total_seconds % 60
    total_minutes = total_seconds // 60
    m = total_minutes % 60
    h = total_minutes // 60
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def transcript_chunk_context_line(seg: TranscriptSegment) -> str:
    return (
        f"[{seg.index} {embedding_timestamp(seg.start)}-{embedding_timestamp(seg.end)}] "
        f"{seg.source_text().strip()}"
    )


def transcript_chunk_len(lines: list[str]) -> int:
    return sum(len(line) for line in lines) + max(0, len(lines) - 1)


def transcript_chunk_duration(segments: list[TranscriptSegment]) -> float:
    if not segments:
        return 0.0
    return max(0.0, float(segments[-1].end) - float(segments[0].start))


def transcript_overlap_segments(segments: list[TranscriptSegment], chunk_len: int) -> list[TranscriptSegment]:
    if not segments:
        return []
    window_start = float(segments[-1].end) - TRANSCRIPT_CHUNK_OVERLAP_SECONDS
    candidates = [seg for seg in segments if float(seg.end) > window_start][-TRANSCRIPT_CHUNK_OVERLAP_MAX_SEGMENTS:]
    if not candidates:
        candidates = [segments[-1]]

    max_overlap_len = max(
        len(transcript_chunk_line(candidates[-1])),
        int(chunk_len * TRANSCRIPT_CHUNK_OVERLAP_MAX_RATIO),
    )
    selected: list[TranscriptSegment] = []
    selected_lines: list[str] = []
    for seg in reversed(candidates):
        line = transcript_chunk_line(seg)
        projected = transcript_chunk_len([line, *selected_lines])
        if selected and projected > max_overlap_len:
            break
        selected.insert(0, seg)
        selected_lines.insert(0, line)
    return selected or [segments[-1]]


def build_embedding_chunks(transcript: Transcript, chunk_chars: int) -> list[EmbeddingChunk]:
    chunks: list[EmbeddingChunk] = []
    current_segments: list[TranscriptSegment] = []
    current_lines: list[str] = []
    current_len = 0
    max_chars = max(1, chunk_chars)

    def flush() -> None:
        nonlocal current_segments, current_lines, current_len
        if not current_segments:
            return
        first = current_segments[0]
        last = current_segments[-1]
        chunks.append(
            EmbeddingChunk(
                chunk_id=transcript_chunk_id(current_segments),
                source="transcript",
                text="\n".join(current_lines),
                start=first.start,
                end=last.end,
                metadata={
                    "language": transcript.language,
                    "segment_ids": [seg.index for seg in current_segments],
                },
                context_text="\n".join(transcript_chunk_context_line(seg) for seg in current_segments),
            )
        )
        overlap_segments = transcript_overlap_segments(current_segments, current_len)
        current_segments = list(overlap_segments)
        current_lines = [transcript_chunk_line(seg) for seg in current_segments]
        current_len = transcript_chunk_len(current_lines)

    for seg in transcript.segments:
        text = seg.source_text().strip()
        if not text:
            continue
        line = transcript_chunk_line(seg)
        extra_len = len(line) + (1 if current_lines else 0)
        next_segments = current_segments + [seg]
        if current_lines and (
            current_len + extra_len > max_chars
            or len(next_segments) > TRANSCRIPT_CHUNK_MAX_SEGMENTS
            or transcript_chunk_duration(next_segments) > TRANSCRIPT_CHUNK_MAX_SECONDS
        ):
            flush()
            if current_segments and current_segments[-1].index == seg.index:
                continue
            extra_len = len(line) + (1 if current_lines else 0)
        current_segments.append(seg)
        current_lines.append(line)
        current_len += extra_len

    flush()
    return chunks


def split_markdown_sections(text: str) -> list[tuple[str, list[str]]]:
    sections: list[tuple[str, list[str]]] = []
    current_heading = ""
    current_lines: list[str] = []
    heading_pattern = re.compile(r"^(#{1,6})\s+(.+?)\s*$")

    def flush() -> None:
        nonlocal current_lines
        if current_lines:
            sections.append((current_heading, current_lines))
            current_lines = []

    for line in text.splitlines():
        match = heading_pattern.match(line)
        if match:
            flush()
            current_heading = match.group(2).strip()
        current_lines.append(line)
    flush()
    return sections


def build_glossary_chunks(ctx: TranscriptContext, chunk_chars: int) -> list[EmbeddingChunk]:
    if not os.path.isfile(ctx.glossary) or os.path.getsize(ctx.glossary) <= 0:
        return []
    text = _read_text_file(ctx.glossary).strip()
    if not text:
        return []

    chunks: list[EmbeddingChunk] = []
    max_chars = max(1, chunk_chars)

    def append_chunk(current_lines: list[str], heading: str) -> None:
        if not current_lines:
            return
        index = len(chunks) + 1
        chunks.append(
            EmbeddingChunk(
                chunk_id=f"glossary:{index}",
                source="glossary",
                text="\n".join(current_lines).strip(),
                metadata={
                    "kind": "project_glossary",
                    "path": ctx.glossary,
                    "heading": heading,
                },
            )
        )

    for heading, section_lines in split_markdown_sections(text):
        current_lines: list[str] = []
        current_len = 0
        for line in section_lines:
            extra_len = len(line) + (1 if current_lines else 0)
            if current_lines and current_len + extra_len > max_chars:
                append_chunk(current_lines, heading)
                current_lines = []
                current_len = 0
                extra_len = len(line)
            current_lines.append(line)
            current_len += extra_len
        append_chunk(current_lines, heading)

    return chunks


def clip_text_for_embedding(text: str, max_chars: int) -> str:
    clean = re.sub(r"\s+", " ", str(text or "").strip())
    if len(clean) <= max_chars:
        return clean
    cut = clean[:max_chars]
    boundary = max(cut.rfind(". "), cut.rfind("; "), cut.rfind(", "), cut.rfind(" "))
    if boundary >= max_chars // 2:
        cut = cut[:boundary]
    return cut.rstrip()


def load_web_evidence_sidecar(path: str) -> WebEvidenceSidecar:
    if not path or not os.path.isfile(path):
        return WebEvidenceSidecar()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError, ValueError):
        return WebEvidenceSidecar()
    try:
        return WebEvidenceSidecar.from_json_value(data)
    except Exception:
        return WebEvidenceSidecar()


def write_web_evidence_sidecar(ctx: TranscriptContext, sidecar: WebEvidenceSidecar) -> WebEvidenceSidecar:
    if not sidecar.has_records():
        if os.path.isfile(ctx.web_evidence_json):
            with contextlib.suppress(OSError):
                os.remove(ctx.web_evidence_json)
        return sidecar
    atomic_write_json(ctx.web_evidence_json, sidecar.to_json_value())
    return sidecar


def build_web_evidence_chunks(ctx: TranscriptContext, chunk_chars: int) -> list[EmbeddingChunk]:
    sidecar = load_web_evidence_sidecar(ctx.web_evidence_json)
    if not sidecar.has_records():
        return []

    chunks: list[EmbeddingChunk] = []
    max_chars = max(240, int(chunk_chars or 1))
    for index, (record, entry) in enumerate(sidecar.unique_entries(), 1):
        query_text = "; ".join(unique_non_empty_strings([record.query], 3))
        topic_text = ", ".join(unique_non_empty_strings(record.topic_hints, 8))
        lines = []
        if query_text:
            lines.append(f"Query: {query_text}")
        if entry.domain:
            lines.append(f"Domain: {entry.domain}")
        if entry.title:
            lines.append(f"Title: {entry.title}")
        lines.append(f"URL: {entry.url}")
        if topic_text:
            lines.append(f"Topic hints: {topic_text}")
        if entry.content:
            lines.extend(["Evidence:", entry.content])
        context_text = "\n".join(lines).strip()
        if not context_text:
            continue
        chunks.append(
            EmbeddingChunk(
                chunk_id=f"web_evidence:{index}",
                source="web_evidence",
                text=clip_text_for_embedding(context_text, max_chars),
                metadata={
                    "kind": "web_evidence",
                    "path": ctx.web_evidence_json,
                    "url": entry.url,
                    "domain": entry.domain,
                    "query": record.query,
                    "search_stage": record.search_stage,
                },
                context_text=context_text,
            )
        )
    return chunks


def build_translation_memory_chunks(transcript: Transcript, ctx: TranscriptContext) -> list[EmbeddingChunk]:
    chunks: list[EmbeddingChunk] = []
    for seg in transcript.segments:
        events = seg.split_events or []
        if not events and seg.translation.strip():
            events = [SplitEvent(seg.start, seg.end, seg.source_text(), seg.translation)]
        for event_index, event in enumerate(events, 1):
            source_text = event.en.strip()
            target_text = event.zh.strip()
            if not source_text or not target_text:
                continue
            chunks.append(
                EmbeddingChunk(
                    chunk_id=f"translation_memory:{seg.index}:{event_index}",
                    source="translation_memory",
                    text=(
                        f"[{seg.index}.{event_index}]\n"
                        f"SOURCE({ctx.source_lang_code}): {source_text}\n"
                        f"TARGET({ctx.target_lang_code}): {target_text}"
                    ),
                    start=event.start,
                    end=event.end,
                    metadata={
                        "segment_id": seg.index,
                        "event_index": event_index,
                        "source_lang": ctx.source_lang_code,
                        "target_lang": ctx.target_lang_code,
                    },
                )
            )
    return chunks


def is_embedding_chunk_id(chunk_id: str) -> bool:
    return chunk_id.startswith(("transcript:", "glossary:", "web_evidence:", "translation_memory:"))


def existing_embedding_chunk_ids(store) -> list[str]:
    if not hasattr(store, "get"):
        return []
    try:
        data = store.get(include=[])
    except TypeError:
        data = store.get()
    except Exception:
        return []
    ids = data.get("ids", []) if isinstance(data, dict) else []
    return [str(chunk_id) for chunk_id in ids if is_embedding_chunk_id(str(chunk_id))]


def clear_embedding_chunks(store, chunk_ids: list[str] | None = None) -> None:
    ids = chunk_ids if chunk_ids is not None else existing_embedding_chunk_ids(store)
    ids = [str(chunk_id) for chunk_id in ids if is_embedding_chunk_id(str(chunk_id))]
    if not ids or not hasattr(store, "delete"):
        return
    store.delete(ids=ids)


def build_embedding_index(
    transcript: Transcript,
    config: EmbeddingConfig,
    env: dict[str, str],
    ctx: TranscriptContext | None = None,
    existing_chunk_ids: list[str] | None = None,
) -> str:
    if not config.enabled:
        return ""
    open_store_fn = resolve_compat("open_chroma_store", open_chroma_store, _ORIG_OPEN_CHROMA_STORE)
    batch_size = resolve_compat("CHROMA_WRITE_BATCH_SIZE", CHROMA_WRITE_BATCH_SIZE, _ORIG_CHROMA_WRITE_BATCH_SIZE)
    log_fn = resolve_compat("log", log, _ORIG_LOG)

    chunks = build_embedding_chunks(transcript, config.chunk_chars)
    if ctx is not None:
        chunks.extend(build_glossary_chunks(ctx, config.chunk_chars))
        chunks.extend(build_web_evidence_chunks(ctx, config.chunk_chars))
        chunks.extend(build_translation_memory_chunks(transcript, ctx))
    store = open_store_fn(config, env)
    clear_embedding_chunks(store, existing_chunk_ids)
    for start in range(0, len(chunks), batch_size):
        batch = chunks[start : start + batch_size]
        store.add_documents(
            [chunk.to_document() for chunk in batch],
            ids=[chunk.chunk_id for chunk in batch],
        )
    log_fn("INFO", f"Embedding index: {config.chroma_dir} ({len(chunks)} chunks)")
    return config.chroma_dir


_ORIG_BUILD_EMBEDDING_INDEX = build_embedding_index


@logged_stage("embedding")
def refresh_embedding_retriever(
    transcript: Transcript,
    config: EmbeddingConfig,
    env: dict[str, str],
    ctx: TranscriptContext,
    fatal: bool = False,
    warning_label: str = "embedding index failed",
) -> EmbeddingRetriever | None:
    build_index_fn = resolve_compat("build_embedding_index", build_embedding_index, _ORIG_BUILD_EMBEDDING_INDEX)
    retriever_cls = resolve_compat("EmbeddingRetriever", EmbeddingRetriever, _ORIG_EMBEDDING_RETRIEVER)
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    try:
        build_index_fn(transcript, config, env, ctx)
        return retriever_cls(config, env)
    except Exception as e:
        if fatal:
            log_fn("ERROR", f"Error: {warning_label}: {e}")
            sys.exit(1)
        log_fn("WARNING", f"Warning: {warning_label}: {e}")
        return None


_ORIG_REFRESH_EMBEDDING_RETRIEVER = refresh_embedding_retriever
