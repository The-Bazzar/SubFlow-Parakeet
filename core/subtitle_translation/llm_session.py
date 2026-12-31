"""LLM provider configuration, env/prompt loading, ChatSession, and JSON protocol helpers."""

from __future__ import annotations

import copy
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from openai import OpenAI

from subtitle_translation.artifacts import read_json_object
from subtitle_translation.config import _unquote_env_value
from subtitle_translation.events import emit_metric
from subtitle_translation.facade_compat import resolve_compat
from subtitle_translation.project_logging import current_stage, log
from subtitle_translation.prompt_defaults import _BUILTIN_PROVIDERS
from subtitle_translation.secret_vault import is_keychain_ref, resolve_env_secrets
from subtitle_translation.transcript_models import (
    LanguageFields,
    LLMBatchItem,
    TranscriptContext,
    json_string_list,
    prune_empty_json,
    require_json_object,
    require_non_empty_string,
    unique_non_empty_strings,
)

_ORIG_OPENAI = OpenAI
_ORIG_LOG = log


def env_flag(value: str) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def env_int(value: str, default: int) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed > 0 else default


def _config_root() -> str:
    configured = os.environ.get("SUBTITLE_TRANSLATION_PROJECT_DIR", "").strip()
    if configured:
        return os.path.abspath(configured)
    return os.path.abspath(os.getcwd())


_ORIG_CONFIG_ROOT = _config_root


def load_providers() -> dict:
    config_root_fn = resolve_compat("_config_root", _config_root, _ORIG_CONFIG_ROOT)
    config_path = os.path.join(config_root_fn(), "providers.json")
    try:
        info = os.stat(config_path)
        signature = (info.st_ino, info.st_mtime_ns, info.st_size)
    except OSError:
        signature = None
    return _load_provider_snapshot(config_path, signature)


_ORIG_LOAD_PROVIDERS = load_providers


@lru_cache(maxsize=8)
def _load_provider_snapshot(config_path, signature):
    providers = dict(_BUILTIN_PROVIDERS)
    if signature is not None:
        try:
            providers.update(read_json_object(config_path))
        except (ValueError, OSError):
            # An unreadable local configuration leaves the built-in providers available.
            pass
    return providers


def load_env(script_dir: str) -> dict[str, str]:
    env = dict(os.environ)
    env_path = os.path.join(script_dir, ".env")
    if os.path.isfile(env_path):
        with open(env_path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                key, val = key.strip(), val.strip()
                unquoted = _unquote_env_value(val)
                if is_keychain_ref(unquoted):
                    val = unquoted
                if key and key not in env:
                    env[key] = val
    return resolve_env_secrets(env)


_ORIG_LOAD_ENV = load_env


def _provider_key_name(provider: str) -> str:
    providers_fn = resolve_compat("load_providers", load_providers, _ORIG_LOAD_PROVIDERS)
    key_name = (providers_fn().get(provider) or {}).get("env_key")
    return key_name if isinstance(key_name, str) else ""


def _env_api_key(provider: str, env: dict[str, str]) -> str | None:
    if not provider:
        return None
    key_name = _provider_key_name(provider)
    return env.get(key_name) if key_name and env.get(key_name) else None


def get_api_key(provider: str, env: dict[str, str]) -> str:
    key = _env_api_key(provider, env)
    if not key:
        log_fn = resolve_compat("log", log, _ORIG_LOG)
        key_name = _provider_key_name(provider) or provider
        log_fn("ERROR", f"Error: {key_name} not found in environment or .env file.")
        log_fn("INFO", f"Set it in .env: {key_name}=your_key_here")
        sys.exit(1)
    return key


def load_prompt(filename: str, fallback: str) -> str:
    config_root_fn = resolve_compat("_config_root", _config_root, _ORIG_CONFIG_ROOT)
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    base = config_root_fn()
    for suffix in (".md", ".example.md"):
        path = os.path.join(base, filename + suffix)
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    content = f.read().strip()
                if content:
                    return content
                log_fn("WARNING", f"Prompt {filename}{suffix} is empty; using fallback")
            except OSError as error:
                log_fn("WARNING", f"Could not read prompt {filename}{suffix}: {type(error).__name__}")
    return fallback


_ORIG_LOAD_PROMPT = load_prompt


def _read_text_file(filepath: str) -> str:
    for enc in ("utf-8-sig", "utf-8", "gbk", "latin-1"):
        try:
            with open(filepath, encoding=enc) as f:
                return f.read()
        except (UnicodeDecodeError, UnicodeError):
            continue
    with open(filepath, encoding="utf-8", errors="replace") as f:
        return f.read()


def subprocess_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def resolve_provider_model(provider: str, configured_model: str = "") -> str:
    model = configured_model.strip()
    if model:
        return model
    providers_fn = resolve_compat("load_providers", load_providers, _ORIG_LOAD_PROVIDERS)
    provider_config = providers_fn().get(provider, {})
    return str(provider_config.get("default_model", "")).strip()


@dataclass
class LLMConfig:
    provider: str
    model: str = ""
    api_key: str | None = None
    batch_size: int = 20
    request_timeout: float | None = None
    api_max_retries: int | None = None
    _client_cache_key: tuple | None = field(default=None, init=False, repr=False, compare=False)
    _client_cache_instance: Any = field(default=None, init=False, repr=False, compare=False)

    def resolve_key(self) -> str:
        if self.api_key is None:
            config_root_fn = resolve_compat("_config_root", _config_root, _ORIG_CONFIG_ROOT)
            load_env_fn = resolve_compat("load_env", load_env, _ORIG_LOAD_ENV)
            self.api_key = get_api_key(self.provider, load_env_fn(config_root_fn()))
        return self.api_key

    def cfg(self) -> dict:
        providers_fn = resolve_compat("load_providers", load_providers, _ORIG_LOAD_PROVIDERS)
        providers = providers_fn()
        if self.provider not in providers:
            log_fn = resolve_compat("log", log, _ORIG_LOG)
            log_fn("ERROR", f"Error: unknown provider: {self.provider}")
            log_fn("INFO", f"Available: {', '.join(providers)}")
            sys.exit(1)
        return providers[self.provider]

    def model_name(self) -> str:
        model = self.model.strip()
        return model or str(self.cfg().get("default_model", "")).strip()

    def _client(self):
        provider_cfg = self.cfg()
        options = {}
        if self.request_timeout is not None:
            options["timeout"] = self.request_timeout
        if self.api_max_retries is not None:
            options["max_retries"] = self.api_max_retries
        openai_cls = resolve_compat("OpenAI", OpenAI, _ORIG_OPENAI)
        resolved_key = self.resolve_key()
        extra_headers = provider_cfg.get("extra_headers", {}) or {}
        cache_key = (
            openai_cls,
            provider_cfg["url"],
            resolved_key,
            tuple(sorted((str(k), str(v)) for k, v in extra_headers.items())),
            self.request_timeout,
            self.api_max_retries,
        )
        if self._client_cache_instance is not None and self._client_cache_key == cache_key:
            return self._client_cache_instance
        client = openai_cls(
            base_url=provider_cfg["url"],
            api_key=resolved_key,
            default_headers=extra_headers,
            **options,
        )
        self._client_cache_key = cache_key
        self._client_cache_instance = client
        return client

    def context_window(self):
        from subtitle_translation.model_context import window_for

        return window_for(self)

    def record_model_use(self, model: str) -> None:
        from subtitle_translation.model_context import cache_used_model

        config_root_fn = resolve_compat("_config_root", _config_root, _ORIG_CONFIG_ROOT)
        cache_used_model(
            Path(config_root_fn()) / "providers.json",
            self.provider,
            self.cfg(),
            _BUILTIN_PROVIDERS.get(self.provider),
            model,
        )


def translate_llm_from_env(env: dict[str, str], batch_size: int) -> LLMConfig:
    provider = env.get("TRANSLATE_PROVIDER", "").strip()
    return LLMConfig(
        provider=provider,
        model=env.get("TRANSLATE_MODEL", "").strip(),
        api_key=_env_api_key(provider, env),
        batch_size=batch_size,
    )


def proofread_llm_from_env(env: dict[str, str], translate_llm: LLMConfig | None, batch_size: int) -> LLMConfig:
    configured_provider = env.get("PROOFREAD_PROVIDER", "").strip()
    provider = configured_provider or (translate_llm.provider if translate_llm is not None else "")
    configured_model = env.get("PROOFREAD_MODEL", "").strip()
    if configured_model:
        model = configured_model
    elif configured_provider:
        model = ""
    else:
        model = translate_llm.model if translate_llm is not None else ""
    return LLMConfig(
        provider=provider,
        model=model,
        api_key=(
            translate_llm.api_key
            if translate_llm is not None and provider == translate_llm.provider and translate_llm.api_key
            else _env_api_key(provider, env)
        ),
        batch_size=env_int(env.get("PROOFREAD_BATCH_SIZE", ""), max(1, batch_size // 2)),
    )


def glossary_llm_from_env(
    env: dict[str, str],
    translate_llm: LLMConfig | None = None,
    batch_size: int = 20,
) -> LLMConfig:
    configured_provider = env.get("GLOSSARY_PROVIDER", "").strip()
    provider = configured_provider or (
        translate_llm.provider if translate_llm else env.get("TRANSLATE_PROVIDER", "").strip()
    )
    configured_model = env.get("GLOSSARY_MODEL", "").strip()
    if configured_model:
        model = configured_model
    elif configured_provider:
        model = ""
    else:
        model = translate_llm.model if translate_llm else env.get("TRANSLATE_MODEL", "").strip()
    return LLMConfig(
        provider=provider,
        model=model,
        api_key=(
            translate_llm.api_key
            if translate_llm is not None and provider == translate_llm.provider and translate_llm.api_key
            else _env_api_key(provider, env)
        ),
        batch_size=translate_llm.batch_size if translate_llm else batch_size,
    )


_ORIG_TRANSLATE_LLM_FROM_ENV = translate_llm_from_env
_ORIG_PROOFREAD_LLM_FROM_ENV = proofread_llm_from_env
_ORIG_GLOSSARY_LLM_FROM_ENV = glossary_llm_from_env


def required_glossary_provider(env: dict[str, str]) -> str:
    return env.get("GLOSSARY_PROVIDER", "").strip() or env.get("TRANSLATE_PROVIDER", "").strip()


def needs_translate_llm(args) -> bool:
    return not bool(getattr(args, "only_glossary", False))


def proofread_retrieval_top_k_from_env(env: dict[str, str]) -> int:
    return env_int(env.get("PROOFREAD_RETRIEVAL_TOP_K", ""), 1)


def make_language_item(
    item_id: int,
    ctx: TranscriptContext,
    source=None,
    target=None,
    extra: dict | None = None,
) -> LLMBatchItem:
    return LLMBatchItem(item_id, LanguageFields.from_ctx(ctx).build(source=source, target=target, extra=extra))


def make_source_item(
    item_id: int,
    ctx: TranscriptContext,
    source_text: str,
    retrieved_context: list[dict] | None = None,
) -> LLMBatchItem:
    return make_language_item(
        item_id,
        ctx,
        source=source_text,
        extra={"retrieved_context": retrieved_context or []},
    )


@dataclass
class LLMBatchRequest:
    items: list[LLMBatchItem]

    def to_json_value(self) -> dict:
        return {"items": [item.to_json_value() for item in self.items]}

    def to_json_text(self) -> str:
        return json.dumps(self.to_json_value(), ensure_ascii=False, indent=2)


@dataclass
class LLMObjectRequest:
    fields: dict

    def to_json_value(self) -> dict:
        return prune_empty_json(dict(self.fields)) or {}

    def to_json_text(self) -> str:
        return json.dumps(self.to_json_value(), ensure_ascii=False, indent=2)


@dataclass
class TavilyQueryOutput:
    queries: list[str]
    topic_hints: list[str] = field(default_factory=list)

    @staticmethod
    def from_json_value(data, max_queries: int = 8) -> TavilyQueryOutput:
        data = require_json_object(data, "Tavily query response")
        raw_queries = data.get("queries", [])
        if not isinstance(raw_queries, list):
            raise ValueError('Tavily query JSON object missing "queries" array')
        raw_topic_hints = data.get("topic_hints", data.get("topics", data.get("keywords", [])))
        return TavilyQueryOutput(
            queries=unique_non_empty_strings(raw_queries, max_queries),
            topic_hints=unique_non_empty_strings(
                json_string_list(raw_topic_hints) if isinstance(raw_topic_hints, str) else raw_topic_hints, 24
            ),
        )


@dataclass
class TavilySearchPlan:
    queries: list[str]
    topic_hints: list[str] = field(default_factory=list)


@dataclass
class GlossaryOutput:
    markdown: str

    @staticmethod
    def from_json_value(data) -> GlossaryOutput:
        data = require_json_object(data, "glossary response")
        return GlossaryOutput(require_non_empty_string(data, "markdown", "glossary"))

    @staticmethod
    def from_json_content(content: str) -> GlossaryOutput:
        parsed = _extract_json_value(content)
        return GlossaryOutput.from_json_value(parsed)

    @staticmethod
    def from_model_content(content: str) -> GlossaryOutput:
        try:
            return GlossaryOutput.from_json_content(content)
        except Exception as json_error:
            match = re.search(
                r"<GLOSSARY_MARKDOWN>\s*(.*?)\s*</GLOSSARY_MARKDOWN>",
                str(content or ""),
                flags=re.IGNORECASE | re.DOTALL,
            )
            if not match:
                raise json_error
            markdown = match.group(1).strip()
            if not markdown:
                raise ValueError("glossary tagged markdown is empty") from json_error
            return GlossaryOutput(markdown)


@dataclass
class CompletionRetryTemplate:
    attempts: int = 3
    base_delay: float = 0.0
    label: str = "LLM completion"

    def normalized_attempts(self) -> int:
        return max(1, int(self.attempts or 1))

    def wait_seconds(self, attempt_index: int) -> float:
        return max(0.0, float(self.base_delay or 0.0) * float(attempt_index + 1))


@dataclass
class ChatSession:
    llm: LLMConfig
    system_prompt: str
    temperature: float = 0.3
    disable_response_format: bool = False
    messages: list[dict] = field(default_factory=list)
    last_prompt_tokens: int | None = field(default=None, init=False)
    usage_messages: list | None = field(default=None, init=False)
    request_start: int | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        self.messages.append({"role": "system", "content": self.system_prompt})

    def create(self, retry_template: CompletionRetryTemplate | None = None, **extra_kwargs):
        template = retry_template or CompletionRetryTemplate(attempts=1)
        last_error: Exception | None = None
        for attempt in range(template.normalized_attempts()):
            try:
                return self._create_once(extra_kwargs)
            except Exception as e:
                last_error = e
                if (
                    attempt >= template.normalized_attempts() - 1
                    or is_context_length_error(e)
                    or is_non_retryable_api_error(e)
                ):
                    raise
                self._wait_before_retry(template, attempt, e)
        raise RuntimeError(f"LLM completion failed: {last_error}")

    def _create_once(self, extra_kwargs: dict):
        kwargs = {
            "model": self.llm.model_name(),
            "messages": self.messages,
            "temperature": self.temperature,
        }
        provider_cfg = self.llm.cfg()
        request_kwargs = provider_cfg.get("request_kwargs")
        if request_kwargs is not None:
            if not isinstance(request_kwargs, dict):
                raise ValueError("provider request_kwargs must be a JSON object")
            kwargs.update(request_kwargs)
        response_format = provider_cfg.get("response_format")
        if response_format and "response_format" not in kwargs:
            kwargs["response_format"] = response_format
        kwargs.update(extra_kwargs)
        if getattr(self.llm, "request_timeout", None) is not None:
            kwargs["timeout"] = self.llm.request_timeout
        if self.disable_response_format:
            kwargs.pop("response_format", None)
        from subtitle_translation.model_context import compact

        compact(self, kwargs)
        t0 = time.monotonic()
        try:
            response = self.llm._client().chat.completions.create(**kwargs)
        except Exception as error:
            if not is_context_length_error(error) or not compact(self, kwargs, force=True):
                raise
            response = self.llm._client().chat.completions.create(**kwargs)
        latency_ms = round((time.monotonic() - t0) * 1000.0, 1)
        record_model_use = getattr(self.llm, "record_model_use", None)
        if callable(record_model_use):
            record_model_use(kwargs["model"])
        usage = getattr(response, "usage", None)
        prompt_tokens = getattr(usage, "prompt_tokens", None)
        completion_tokens = getattr(usage, "completion_tokens", None)
        total_tokens = getattr(usage, "total_tokens", None)
        self.last_prompt_tokens = prompt_tokens if type(prompt_tokens) is int and prompt_tokens > 0 else None
        self.usage_messages = copy.deepcopy(self.messages) if self.last_prompt_tokens else None
        p_int = prompt_tokens if isinstance(prompt_tokens, int) and prompt_tokens >= 0 else 0
        c_int = completion_tokens if isinstance(completion_tokens, int) and completion_tokens >= 0 else 0
        t_int = total_tokens if isinstance(total_tokens, int) and total_tokens >= 0 else (p_int + c_int)
        cache_read, thinking_tokens = _extract_usage_extras(usage)
        metric_data: dict = {
            "provider": str(getattr(self.llm, "provider", "") or ""),
            "model": str(kwargs.get("model") or ""),
            "prompt_tokens": p_int,
            "completion_tokens": c_int,
            "total_tokens": t_int,
            "latency_ms": latency_ms,
        }
        if cache_read > 0:
            metric_data["cache_read_tokens"] = cache_read
        if thinking_tokens > 0:
            metric_data["thinking_tokens"] = thinking_tokens
        emit_metric("llm_usage", stage=current_stage(), data=metric_data)
        return response

    def ask(self, content: str, retry_template: CompletionRetryTemplate | None = None) -> str:
        answer, _ = self.ask_validated(content, retry_template=retry_template)
        return answer

    def ask_validated(
        self,
        content: str,
        validator=None,
        retry_template: CompletionRetryTemplate | None = None,
        retry_feedback=None,
    ):
        template = retry_template or CompletionRetryTemplate(attempts=1)
        self.request_start = len(self.messages)
        self.messages.append({"role": "user", "content": content})
        last_error: Exception | None = None
        for attempt in range(template.normalized_attempts()):
            answer: str | None = None
            try:
                resp = self._create_once({})
                answer = self._answer_from_response(resp)
                parsed = validator(answer) if validator is not None else answer
                self.messages.append({"role": "assistant", "content": answer})
                tokens = getattr(getattr(resp, "usage", None), "prompt_tokens", None)
                self.last_prompt_tokens = tokens if type(tokens) is int and tokens > 0 else None
                self.request_start = None
                return answer, parsed
            except Exception as e:
                last_error = e
                if (
                    attempt >= template.normalized_attempts() - 1
                    or is_context_length_error(e)
                    or is_non_retryable_api_error(e)
                ):
                    raise
                if retry_feedback is not None and answer is not None:
                    self.messages.append({"role": "assistant", "content": answer})
                    self.messages.append(
                        {
                            "role": "user",
                            "content": str(retry_feedback(answer, e, attempt)),
                        }
                    )
                self._wait_before_retry(template, attempt, e)
        raise RuntimeError(f"LLM completion failed: {last_error}")

    def _answer_from_response(self, resp) -> str:
        choice = resp.choices[0]
        message = choice.message
        answer = message.content or ""
        if not answer.strip():
            reasoning = getattr(message, "reasoning_content", None)
            refusal = getattr(message, "refusal", None)
            usage = getattr(resp, "usage", None)
            details = [
                f"provider={getattr(self.llm, 'provider', 'unknown')}",
                f"model={self.llm.model_name()}",
                f"finish_reason={getattr(choice, 'finish_reason', 'unknown')}",
            ]
            if refusal:
                details.append(f"refusal={refusal}")
            if reasoning:
                details.append(f"reasoning_chars={len(reasoning)}")
            if usage:
                for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    value = getattr(usage, key, None)
                    if value is not None:
                        details.append(f"{key}={value}")
                completion_details = getattr(usage, "completion_tokens_details", None)
                if completion_details:
                    reasoning_tokens = getattr(completion_details, "reasoning_tokens", None)
                    if reasoning_tokens is not None:
                        details.append(f"reasoning_tokens={reasoning_tokens}")
            raise RuntimeError(f"LLM returned empty message.content ({', '.join(details)})")
        return answer

    def _wait_before_retry(self, template: CompletionRetryTemplate, attempt_index: int, error: Exception) -> None:
        log_fn = resolve_compat("log", log, _ORIG_LOG)
        retry_after = _retry_after_seconds(error)
        wait = max(template.wait_seconds(attempt_index), retry_after) if retry_after is not None else template.wait_seconds(attempt_index)
        log_fn(
            "WARNING",
            f"  {template.label} retry {attempt_index + 1}/{template.normalized_attempts()} in {wait:g}s: {error}",
        )
        if wait > 0:
            time.sleep(wait)


_ORIG_CHAT_SESSION = ChatSession


def llm_json_once(
    llm: LLMConfig,
    system_prompt: str,
    request: LLMObjectRequest,
    temperature: float = 0.3,
    raw_label: str | None = None,
    disable_response_format: bool = False,
) -> dict:
    chat_session_cls = resolve_compat("ChatSession", ChatSession, _ORIG_CHAT_SESSION)
    log_fn = resolve_compat("log", log, _ORIG_LOG)
    session = chat_session_cls(
        llm,
        system_prompt,
        temperature=temperature,
        disable_response_format=disable_response_format,
    )
    content, response_obj = session.ask_validated(
        request.to_json_text(),
        lambda value: require_json_object(_extract_json_value(value), "response"),
        retry_template=CompletionRetryTemplate(
            attempts=3,
            label=raw_label or "LLM JSON",
        ),
    )
    log_fn("DEBUG", f"{raw_label or 'LLM JSON'} response received: chars={len(content)}")
    return require_json_object(response_obj, "response")


_ORIG_LLM_JSON_ONCE = llm_json_once


def _strip_json_fence(content: str) -> str:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _extract_usage_extras(usage) -> tuple[int, int]:
    """Extract ``(cache_read_tokens, thinking_tokens)`` across OpenAI/DeepSeek/Gemini/Anthropic SDK usage objects."""
    if usage is None:
        return 0, 0
    cached = 0
    prompt_details = getattr(usage, "prompt_tokens_details", None)
    for raw in (
        getattr(prompt_details, "cached_tokens", None) if prompt_details is not None else None,
        getattr(usage, "prompt_cache_hit_tokens", None),
        getattr(usage, "cache_read_input_tokens", None),
    ):
        if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
            cached = raw
            break
    thinking = 0
    completion_details = getattr(usage, "completion_tokens_details", None)
    raw_thinking = getattr(completion_details, "reasoning_tokens", None) if completion_details is not None else None
    if isinstance(raw_thinking, int) and not isinstance(raw_thinking, bool) and raw_thinking > 0:
        thinking = raw_thinking
    return cached, thinking


def is_non_retryable_api_error(error: Exception) -> bool:
    """Return True for permanent HTTP auth/billing/not-found errors that should fail fast."""
    if is_context_length_error(error):
        return False
    status = getattr(error, "status_code", None)
    return isinstance(status, int) and status in {401, 402, 403, 404}


def _retry_after_seconds(error: Exception) -> float | None:
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if not raw:
        return None
    try:
        val = float(str(raw).strip())
        return max(0.0, min(30.0, val))
    except ValueError:
        return None


def _repair_json_candidate(raw: str) -> str:
    """Zero-dependency repair for common LLM JSON quirks (trailing commas, bare newlines in strings, missing closer)."""
    out: list[str] = []
    in_string = False
    escaped = False
    stack: list[str] = []
    for ch in raw:
        if in_string:
            if escaped:
                out.append(ch)
                escaped = False
            elif ch == "\\":
                out.append(ch)
                escaped = True
            elif ch == '"':
                out.append(ch)
                in_string = False
            elif ch == "\n":
                out.append("\\n")
            elif ch == "\r":
                out.append("\\r")
            elif ch == "\t":
                out.append("\\t")
            else:
                out.append(ch)
        else:
            if ch == '"':
                in_string = True
            elif ch in "{[":
                stack.append("}" if ch == "{" else "]")
            elif ch in "}]" and stack and stack[-1] == ch:
                stack.pop()
            out.append(ch)
    repaired = "".join(out)
    repaired = re.sub(r",\s*([}\]])", r"\1", repaired)
    if not in_string and 0 < len(stack) <= 2:
        repaired += "".join(reversed(stack))
    return repaired


def _extract_json_value(content: str):
    text = _strip_json_fence(content)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    candidates: list[str] = []
    starts = [idx for idx in (text.find("["), text.find("{")) if idx != -1]
    if starts:
        first = min(starts)
        open_char = text[first]
        close_char = "]" if open_char == "[" else "}"
        end = text.rfind(close_char)
        if end > first:
            candidates.append(text[first : end + 1])
        obj_start = text.find("{")
        obj_end = text.rfind("}")
        if obj_start != -1 and obj_end > obj_start and (obj_start != first or obj_end != end):
            candidates.append(text[obj_start : obj_end + 1])
        elif first != -1 and end <= first:
            candidates.append(text[first:])

    for candidate in candidates:
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    for candidate in candidates:
        repaired = _repair_json_candidate(candidate)
        try:
            return json.loads(repaired)
        except json.JSONDecodeError:
            continue
    return None


def is_context_length_error(error: Exception | str) -> bool:
    message = str(error).lower()
    return any(
        marker in message
        for marker in (
            "maximum context length",
            "context length",
            "too many tokens",
            "reduce the length",
            "context_length_exceeded",
            "input token count",
        )
    )


def _strip_speaker_labels(text: str) -> str:
    value = text.strip()
    for _ in range(3):
        new_value = re.sub(r"^(?:EN|ZH|SRC|TGT)\s*:\s*", "", value, flags=re.IGNORECASE).strip()
        if new_value == value:
            break
        value = new_value
    return value
