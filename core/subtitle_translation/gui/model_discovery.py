"""Live LLM API provider model discovery with public catalog & offline fallbacks.

Tier 1: Live provider ``/models`` endpoint (OpenAI-compatible, Gemini
``/v1beta/openai/models``, DeepSeek, OpenRouter, local Ollama ``/api/tags``).
Tier 2: Anonymous OpenRouter public catalog filtered by vendor prefix.
Tier 3: Offline local fallback to ``providers.json`` ``default_model`` + ``model_info``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..config import ProjectConfig
from ..secret_vault import is_keychain_ref, resolve_secret_value

logger = logging.getLogger(__name__)

_MODEL_CATALOG_LOCK = threading.RLock()
_OPENROUTER_PUBLIC_MODELS_URL = "https://openrouter.ai/api/v1/models"
_OPENROUTER_CATALOG_CACHE: tuple[float, list[dict[str, Any]]] = (0.0, [])
_PROVIDER_MODELS_CACHE: dict[tuple[str, str, str, bool], tuple[float, dict[str, Any]]] = {}
_PROVIDER_MODELS_TTL_SECONDS = 300.0
_OPENROUTER_CATALOG_TTL_SECONDS = 600.0
_MAX_MODELS_JSON_BYTES = 16 * 1024 * 1024

_NON_CHAT_MODEL_RE = re.compile(
    r"(?:^|[-/_:])("
    r"embedding|embed|bge|rerank|whisper|tts|transcribe|realtime|speech|lyria|"
    r"dall-e|imagen|veo|sora|flux|stable-diffusion|sdxl|midjourney|seedream|nano-banana|"
    r"moderation|davinci-002|babbage-002|aqa|shieldgemma|safeguard|image-gen|image-preview|image-generation|gpt-image"
    r")(?:$|[-/_:.0-9])"
    r"|-image(?:$|[-_])|-tts(?:$|[-_])|-audio(?:$|[-_])|-transcribe(?:$|[-_])|-realtime(?:$|[-_])",
    re.IGNORECASE,
)
_OPENROUTER_CLUTTER_SUFFIXES = (":batch", ":tee", ":nitro", ":extended", ":exacto", ":floor")
_VERSION_TOKEN_RE = re.compile(r"(?:^|[-/_vV])(\d{1,2})(?:\.(\d{1,2}))?(?=$|[-/_a-zA-Z])")
_PARAM_SIZE_SUFFIX_RE = re.compile(r"^\d+(?:\.\d+)?[bBmMkK]\b")

_VENDOR_CATALOG_PREFIXES: dict[str, str] = {
    "openrouter": "",
    "openai": "openai/",
    "gemini": "google/",
    "google": "google/",
    "deepseek": "deepseek/",
    "anthropic": "anthropic/",
    "claude": "anthropic/",
    "qwen": "qwen/",
    "dashscope": "qwen/",
    "xai": "x-ai/",
    "grok": "x-ai/",
    "mistral": "mistralai/",
    "moonshot": "moonshotai/",
    "kimi": "moonshotai/",
    "zhipu": "z-ai/",
    "glm": "z-ai/",
    "minimax": "minimax/",
    "meta": "meta-llama/",
}
_HOST_CATALOG_PREFIXES: tuple[tuple[str, str], ...] = (
    ("openrouter.ai", ""),
    ("api.openai.com", "openai/"),
    ("generativelanguage.googleapis.com", "google/"),
    ("api.deepseek.com", "deepseek/"),
    ("api.anthropic.com", "anthropic/"),
    ("dashscope.aliyuncs.com", "qwen/"),
    ("api.x.ai", "x-ai/"),
    ("api.mistral.ai", "mistralai/"),
    ("api.moonshot.cn", "moonshotai/"),
    ("open.bigmodel.cn", "z-ai/"),
    ("api.minimax.chat", "minimax/"),
)


def _is_local_url(url: str) -> bool:
    host = (urllib.parse.urlparse(url).hostname or "").strip().lower()
    return host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local")


def _infer_vendor_catalog_prefix(provider_name: str, url: str) -> str | None:
    if url and _is_local_url(url):
        return None
    host = (urllib.parse.urlparse(url).hostname or "").strip().lower() if url else ""
    for needle, prefix in _HOST_CATALOG_PREFIXES:
        if host == needle or host.endswith("." + needle):
            return prefix
    pname = (provider_name or "").strip().lower()
    if pname in _VENDOR_CATALOG_PREFIXES:
        return _VENDOR_CATALOG_PREFIXES[pname]
    for key, prefix in _VENDOR_CATALOG_PREFIXES.items():
        if key and key in pname:
            return prefix
    return None


def _is_chat_translation_model(model_id: str) -> bool:
    clean = (model_id or "").strip()
    return bool(clean) and _NON_CHAT_MODEL_RE.search(clean) is None


def _version_sort_key(model_id: str) -> tuple[int, int]:
    best = (0, 0)
    for match in _VERSION_TOKEN_RE.finditer(model_id or ""):
        tail = (model_id or "")[match.start(1):]
        if _PARAM_SIZE_SUFFIX_RE.match(tail):
            continue
        candidate = (int(match.group(1)), int(match.group(2) or 0))
        if candidate > best:
            best = candidate
    return best


def _format_context_badge(context_length: int) -> str:
    if context_length >= 1_000_000:
        nearest_m = round(context_length / 1_000_000)
        if abs(context_length - nearest_m * 1_000_000) <= 60_000:
            return f"{nearest_m}M"
        return f"{context_length / 1_000_000:.1f}M"
    if context_length >= 1_000:
        return f"{round(context_length / 1_000)}K"
    return ""


def _format_model_entry(model_id: str, context_length: int = 0, *, tag: str = "") -> dict[str, Any]:
    badge = _format_context_badge(context_length)
    parts = [model_id]
    if badge:
        parts.append(badge)
    if tag:
        parts.append(tag)
    return {
        "id": model_id,
        "value": model_id,
        "label": " · ".join(parts),
        "context_length": int(context_length) if context_length > 0 else 0,
    }


def _http_get_json(url: str, headers: dict[str, str], timeout: float, proxy_url: str = "") -> Any:
    req = urllib.request.Request(url, headers=headers, method="GET")
    if _is_local_url(url):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        cm = opener.open(req, timeout=timeout)
    elif proxy_url:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
        cm = opener.open(req, timeout=timeout)
    else:
        cm = urllib.request.urlopen(req, timeout=timeout)
    with cm as resp:
        raw = resp.read(_MAX_MODELS_JSON_BYTES + 1)
    if len(raw) > _MAX_MODELS_JSON_BYTES:
        raise ValueError("models response exceeds size limit")
    return json.loads(raw.decode("utf-8", errors="replace"))


def _fetch_openrouter_public_catalog(
    *,
    force_refresh: bool = False,
    timeout: float = 8.0,
    proxy_url: str = "",
    fetcher: Callable[[str, dict[str, str], float, str], Any] | None = None,
) -> list[dict[str, Any]]:
    global _OPENROUTER_CATALOG_CACHE
    use_cache = fetcher is None
    if use_cache:
        with _MODEL_CATALOG_LOCK:
            now = time.monotonic()
            expires, cached = _OPENROUTER_CATALOG_CACHE
            if not force_refresh and cached and now < expires:
                return cached
    get_json = fetcher or _http_get_json
    payload = get_json(
        _OPENROUTER_PUBLIC_MODELS_URL,
        {"Accept": "application/json", "User-Agent": "SubFlow-Parakeet/3"},
        timeout,
        proxy_url,
    )
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("invalid OpenRouter catalog payload")
    parsed: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_id = str(row.get("id") or "").strip()
        if not raw_id:
            continue
        arch = row.get("architecture")
        if isinstance(arch, dict):
            out_mods = arch.get("output_modalities")
            if isinstance(out_mods, list) and out_mods and "text" not in out_mods:
                continue
        ctx_raw = row.get("context_length")
        ctx = int(ctx_raw) if isinstance(ctx_raw, int) and not isinstance(ctx_raw, bool) and ctx_raw > 0 else 0
        cr_raw = row.get("created")
        created = int(cr_raw) if isinstance(cr_raw, (int, float)) and not isinstance(cr_raw, bool) and cr_raw > 0 else 0
        parsed.append({"id": raw_id, "context_length": ctx, "created": created})
    if use_cache:
        with _MODEL_CATALOG_LOCK:
            _OPENROUTER_CATALOG_CACHE = (time.monotonic() + _OPENROUTER_CATALOG_TTL_SECONDS, parsed)
    return parsed


def _parse_provider_models_payload(payload: Any, *, is_openrouter: bool = False) -> list[dict[str, Any]]:
    rows: list[Any] = []
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            rows = payload["data"]
        elif isinstance(payload.get("models"), list):
            rows = payload["models"]
    elif isinstance(payload, list):
        rows = payload

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        if isinstance(row, str):
            raw_id, ctx, created = row.strip(), 0, 0
        elif isinstance(row, dict):
            methods = row.get("supportedGenerationMethods")
            if isinstance(methods, list) and methods and "generateContent" not in methods:
                continue
            arch = row.get("architecture")
            if isinstance(arch, dict):
                out_mods = arch.get("output_modalities")
                if isinstance(out_mods, list) and out_mods and "text" not in out_mods:
                    continue
            raw_id = str(row.get("id") or row.get("name") or "").strip()
            ctx_val = row.get("context_length") or row.get("inputTokenLimit") or row.get("context_window")
            ctx = int(ctx_val) if isinstance(ctx_val, int) and not isinstance(ctx_val, bool) and ctx_val > 0 else 0
            cr_val = row.get("created")
            created = int(cr_val) if isinstance(cr_val, (int, float)) and not isinstance(cr_val, bool) and cr_val > 0 else 0
        else:
            continue

        if raw_id.startswith("models/"):
            raw_id = raw_id[len("models/"):]
        if not raw_id or raw_id in seen:
            continue
        if is_openrouter and any(raw_id.endswith(sfx) for sfx in _OPENROUTER_CLUTTER_SUFFIXES):
            continue
        if not _is_chat_translation_model(raw_id):
            continue
        seen.add(raw_id)
        out.append({"id": raw_id, "context_length": ctx, "created": created})

    if any(item["created"] > 0 for item in out):
        out.sort(key=lambda item: (item["created"], _version_sort_key(item["id"]), item["id"]), reverse=True)
    else:
        out.sort(key=lambda item: (_version_sort_key(item["id"]), item["id"]), reverse=True)
    return out


def _candidate_model_endpoints(provider_name: str, base_url: str) -> list[str]:
    clean = (base_url or "").strip().rstrip("/")
    if not clean:
        return []
    if clean.endswith(("/models", "/api/tags")):
        return [clean]
    if clean.endswith(("/v1", "/v1beta/openai", "/api/v1")):
        urls = [f"{clean}/models"]
        if _is_local_url(clean) or (provider_name or "").strip().lower() in {"llama", "ollama"}:
            root = clean[:-3] if clean.endswith("/v1") else clean
            urls.append(f"{root}/api/tags")
        return urls
    return [f"{clean}/models", f"{clean}/v1/models"]


def fetch_provider_models(
    project_dir: Path,
    provider_name: str,
    *,
    force_refresh: bool = False,
    timeout: float = 10.0,
    fetcher: Callable[[str, dict[str, str], float, str], Any] | None = None,
) -> dict[str, Any]:
    """Discover latest available chat models for a configured API provider."""
    from .config_api import load_providers

    project_root = Path(project_dir).resolve()
    config = ProjectConfig.load(project_root, project_root)
    prov_bundle = load_providers(project_root)
    raw_user = prov_bundle.get("providers")
    user_providers: dict[str, Any] = raw_user if isinstance(raw_user, dict) else {}
    raw_example = prov_bundle.get("example")
    example_providers: dict[str, Any] = raw_example if isinstance(raw_example, dict) else {}
    pname = (provider_name or config.get("TRANSLATE_PROVIDER", "") or "").strip()

    pcfg: dict[str, Any] = {}
    if pname and isinstance(user_providers.get(pname), dict):
        pcfg = dict(user_providers[pname])
    elif pname and isinstance(example_providers.get(pname), dict):
        pcfg = dict(example_providers[pname])

    base_url = str(pcfg.get("url") or "").strip()
    env_key = str(pcfg.get("env_key") or "").strip()
    api_key = str(pcfg.get("api_key") or "").strip() or (config.get(env_key, "").strip() if env_key else "")
    if is_keychain_ref(api_key):
        api_key, _ = resolve_secret_value(api_key)
    default_model = str(pcfg.get("default_model") or "").strip()
    active_env_provider = config.get("TRANSLATE_PROVIDER", "").strip()
    active_env_model = config.get("TRANSLATE_MODEL", "").strip()
    current_model = active_env_model if (active_env_model and (not active_env_provider or active_env_provider == pname)) else default_model

    local_ctx_map: dict[str, int] = {}
    local_ids: list[str] = [default_model] if default_model else []
    for info in pcfg.get("model_info") or []:
        if isinstance(info, dict) and isinstance(info.get("id"), str) and info["id"].strip():
            mid = info["id"].strip()
            if mid not in local_ids:
                local_ids.append(mid)
            ctx_v = info.get("context_length")
            if isinstance(ctx_v, int) and not isinstance(ctx_v, bool) and ctx_v > 0:
                local_ctx_map[mid] = ctx_v

    cache_key = (str(project_root), pname, base_url, bool(api_key))
    use_cache = fetcher is None
    if use_cache and not force_refresh:
        with _MODEL_CATALOG_LOCK:
            cached_entry = _PROVIDER_MODELS_CACHE.get(cache_key)
            if cached_entry and time.monotonic() < cached_entry[0]:
                cached_res = dict(cached_entry[1])
                cached_res["models"] = list(cached_entry[1].get("models") or [])
                if current_model and all(m["value"] != current_model for m in cached_res["models"]):
                    cached_res["models"].append(
                        _format_model_entry(current_model, local_ctx_map.get(current_model, 0), tag="当前配置")
                    )
                cached_res["current_model"] = current_model
                return cached_res

    proxy_url = (
        config.get("HTTPS_PROXY", "").strip()
        or config.get("HTTP_PROXY", "").strip()
        or os.environ.get("HTTPS_PROXY", "").strip()
        or os.environ.get("HTTP_PROXY", "").strip()
    )

    with _MODEL_CATALOG_LOCK:
        cached_catalog = list(_OPENROUTER_CATALOG_CACHE[1])
    known_ctx_map: dict[str, int] = dict(local_ctx_map)
    for crow in cached_catalog:
        if crow["context_length"] > 0:
            known_ctx_map.setdefault(crow["id"], crow["context_length"])
            known_ctx_map.setdefault(crow["id"].rsplit("/", 1)[-1], crow["context_length"])

    live_error = ""
    live_items: list[dict[str, Any]] = []
    is_local = bool(base_url and _is_local_url(base_url))
    is_openrouter = pname.lower() == "openrouter" or "openrouter.ai" in base_url.lower()
    can_try_live = bool(base_url) and (bool(api_key) or is_local or is_openrouter)

    if can_try_live:
        headers: dict[str, str] = {"Accept": "application/json", "User-Agent": "SubFlow-Parakeet/3"}
        extra_headers = pcfg.get("extra_headers")
        if isinstance(extra_headers, dict):
            for hk, hv in extra_headers.items():
                if isinstance(hk, str) and isinstance(hv, str) and hk.strip():
                    headers[hk.strip()] = hv
        if api_key:
            auth_tpl = str(pcfg.get("auth_header") or "Bearer {api_key}").strip()
            headers["Authorization"] = auth_tpl.replace("{api_key}", api_key) if "{api_key}" in auth_tpl else f"Bearer {api_key}"

        get_json = fetcher or _http_get_json
        for endpoint in _candidate_model_endpoints(pname, base_url):
            try:
                payload = get_json(endpoint, headers, timeout, proxy_url)
                parsed = _parse_provider_models_payload(payload, is_openrouter=is_openrouter)
                if parsed:
                    live_items = parsed
                    break
                live_error = "接口返回空模型列表"
            except urllib.error.HTTPError as err:
                live_error = f"HTTP {err.code}"
                if err.code in {401, 403}:
                    break
            except (urllib.error.URLError, OSError, ValueError, TimeoutError) as err:
                live_error = type(err).__name__

    source, source_label, detail, ok = "local", "本地配置", "", False
    formatted: list[dict[str, Any]] = []

    if live_items:
        cap = 120 if is_openrouter else 80
        for row in live_items[:cap]:
            mid = row["id"]
            formatted.append(_format_model_entry(mid, row["context_length"] or known_ctx_map.get(mid, 0)))
        source, source_label, ok = "live", "提供商实时接口", True
        detail = f"已从 {pname} 实时接口读取 {len(formatted)} 个可用模型"
    else:
        vendor_prefix = _infer_vendor_catalog_prefix(pname, base_url)
        if vendor_prefix is not None:
            try:
                catalog_rows = _fetch_openrouter_public_catalog(
                    force_refresh=force_refresh,
                    timeout=min(timeout, 8.0),
                    proxy_url=proxy_url,
                    fetcher=fetcher,
                )
                filtered: list[dict[str, Any]] = []
                seen_ids: set[str] = set()
                for crow in catalog_rows:
                    cid = crow["id"]
                    if vendor_prefix:
                        if not cid.startswith(vendor_prefix):
                            continue
                        short_id = cid[len(vendor_prefix):]
                        if ":" in short_id:
                            continue
                    else:
                        short_id = cid
                        if any(short_id.endswith(sfx) for sfx in _OPENROUTER_CLUTTER_SUFFIXES):
                            continue
                    if not _is_chat_translation_model(short_id) or short_id in seen_ids:
                        continue
                    seen_ids.add(short_id)
                    filtered.append({"id": short_id, "context_length": crow["context_length"], "created": crow["created"]})
                filtered.sort(key=lambda item: (item["created"], _version_sort_key(item["id"]), item["id"]), reverse=True)
                cap = 120 if not vendor_prefix else 60
                formatted = [_format_model_entry(row["id"], row["context_length"]) for row in filtered[:cap]]
                if formatted:
                    source, source_label, ok = "catalog", "公开最新目录", True
                    if not api_key and env_key:
                        detail = f"未配置 {env_key}，已加载 {len(formatted)} 个公开最新模型"
                    elif live_error:
                        detail = f"实时接口不可达（{live_error}），已加载 {len(formatted)} 个公开最新模型"
                    else:
                        detail = f"已加载 {len(formatted)} 个公开最新模型"
            except (urllib.error.URLError, OSError, ValueError, TimeoutError) as err:
                if not live_error:
                    live_error = type(err).__name__

    if not formatted:
        formatted = [_format_model_entry(mid, known_ctx_map.get(mid, 0)) for mid in local_ids]
        if is_local:
            detail = f"未连接到本地服务（{base_url}），仅显示本地配置"
        elif live_error:
            detail = f"拉取失败（{live_error}），仅显示本地配置"
        else:
            detail = "仅显示 providers.json 本地配置"

    base_models = list(formatted)
    if current_model and all(m["value"] != current_model for m in formatted):
        formatted.append(_format_model_entry(current_model, known_ctx_map.get(current_model, 0), tag="当前配置"))

    result = {
        "ok": ok,
        "provider": pname,
        "current_model": current_model,
        "default_model": default_model,
        "source": source,
        "source_label": source_label,
        "detail": detail,
        "models": formatted,
    }
    if ok and use_cache:
        with _MODEL_CATALOG_LOCK:
            _PROVIDER_MODELS_CACHE[cache_key] = (
                time.monotonic() + _PROVIDER_MODELS_TTL_SECONDS,
                {**result, "models": base_models},
            )
    return result


def test_provider_connection(
    project_dir: Path,
    provider_name: str,
    *,
    api_key_override: str = "",
    timeout: float = 10.0,
    fetcher: Callable[[str, dict[str, str], float, str], Any] | None = None,
) -> dict[str, Any]:
    """Verify API provider auth & reachability via /models (or /api/tags for Ollama) with zero token spend."""
    from .config_api import is_placeholder_secret, load_providers

    project_root = Path(project_dir).resolve()
    config = ProjectConfig.load(project_root, project_root)
    prov_bundle = load_providers(project_root)
    raw_user = prov_bundle.get("providers")
    user_providers: dict[str, Any] = raw_user if isinstance(raw_user, dict) else {}
    raw_example = prov_bundle.get("example")
    example_providers: dict[str, Any] = raw_example if isinstance(raw_example, dict) else {}
    pname = (provider_name or config.get("TRANSLATE_PROVIDER", "") or "").strip()

    pcfg: dict[str, Any] = {}
    if pname and isinstance(user_providers.get(pname), dict):
        pcfg = dict(user_providers[pname])
    elif pname and isinstance(example_providers.get(pname), dict):
        pcfg = dict(example_providers[pname])

    base_url = str(pcfg.get("url") or "").strip()
    env_key = str(pcfg.get("env_key") or "").strip()
    is_local = bool(base_url and _is_local_url(base_url))
    is_openrouter = pname.lower() == "openrouter" or "openrouter.ai" in base_url.lower()

    if not base_url:
        return {
            "ok": False,
            "provider": pname,
            "status": 0,
            "error_code": "missing_url",
            "latency_ms": 0,
            "model_count": 0,
            "unsupported_models_endpoint": False,
            "message": f"未在 providers.json 中找到 {pname or '当前提供商'} 的接口地址。",
        }

    saved_key = str(pcfg.get("api_key") or "").strip() or (config.get(env_key, "").strip() if env_key else "")
    api_key = api_key_override.strip() or saved_key
    if is_keychain_ref(api_key):
        api_key, _ = resolve_secret_value(api_key)

    if not is_local and is_placeholder_secret(api_key):
        return {
            "ok": False,
            "provider": pname,
            "status": 0,
            "error_code": "missing_key",
            "latency_ms": 0,
            "model_count": 0,
            "unsupported_models_endpoint": False,
            "message": f"尚未填写有效的 {env_key or 'API Key'}（请替换示例占位符后重试）。",
        }

    proxy_url = (
        config.get("HTTPS_PROXY", "").strip()
        or config.get("HTTP_PROXY", "").strip()
        or os.environ.get("HTTPS_PROXY", "").strip()
        or os.environ.get("HTTP_PROXY", "").strip()
    )
    if not proxy_url and config.flag("YTDLP_PROXY_ENABLED", False):
        proxy_url = config.get("YTDLP_PROXY", "").strip()

    headers: dict[str, str] = {"Accept": "application/json", "User-Agent": "SubFlow-Parakeet/4"}
    extra_headers = pcfg.get("extra_headers")
    if isinstance(extra_headers, dict):
        for hk, hv in extra_headers.items():
            if isinstance(hk, str) and isinstance(hv, str) and hk.strip():
                headers[hk.strip()] = hv
    if api_key:
        auth_tpl = str(pcfg.get("auth_header") or "Bearer {api_key}").strip()
        headers["Authorization"] = (
            auth_tpl.replace("{api_key}", api_key) if "{api_key}" in auth_tpl else f"Bearer {api_key}"
        )

    get_json = fetcher or _http_get_json
    endpoints = _candidate_model_endpoints(pname, base_url)
    unsupported_status = 0
    last_status = 0
    last_error = ""
    last_error_code = "network_error"
    last_latency_ms = 0

    for endpoint in endpoints:
        started = time.monotonic()
        try:
            payload = get_json(endpoint, headers, timeout, proxy_url)
            latency_ms = max(1, int(round((time.monotonic() - started) * 1000)))
            parsed = _parse_provider_models_payload(payload, is_openrouter=is_openrouter)
            raw_count = len(parsed)
            if raw_count == 0 and isinstance(payload, dict):
                rows = payload.get("data") or payload.get("models")
                if isinstance(rows, list):
                    raw_count = len(rows)
            elif raw_count == 0 and isinstance(payload, list):
                raw_count = len(payload)
            msg = (
                f"连接成功（{latency_ms} ms，发现 {raw_count} 个可用模型）"
                if raw_count > 0
                else f"连接成功（{latency_ms} ms，接口认证通过）"
            )
            return {
                "ok": True,
                "provider": pname,
                "status": 200,
                "error_code": "",
                "latency_ms": latency_ms,
                "model_count": raw_count,
                "unsupported_models_endpoint": False,
                "message": msg,
            }
        except urllib.error.HTTPError as err:
            last_latency_ms = max(1, int(round((time.monotonic() - started) * 1000)))
            code = int(err.code)
            if code in {401, 403}:
                return {
                    "ok": False,
                    "provider": pname,
                    "status": code,
                    "error_code": "auth_failed",
                    "latency_ms": last_latency_ms,
                    "model_count": 0,
                    "unsupported_models_endpoint": False,
                    "message": f"认证失败（HTTP {code}），请核对 {env_key or 'API Key'} 是否正确、有效或未过期。",
                }
            if code in {404, 405, 501}:
                unsupported_status = code
                continue
            last_status = code
            last_error_code = "http_error"
            last_error = f"接口返回 HTTP {code}"
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            last_latency_ms = max(1, int(round((time.monotonic() - started) * 1000)))
            last_error_code = "network_error"
            logger.warning("Provider connection probe failed (%s)", type(err).__name__)
            if isinstance(err, TimeoutError):
                last_error = "连接超时，请检查网络或代理设置。"
            elif is_local:
                last_error = f"无法连接本地服务（{base_url}），请确认服务已启动。"
            else:
                last_error = "网络或代理不可达，请检查网络、DNS 或代理设置。"
        except ValueError:
            last_latency_ms = max(1, int(round((time.monotonic() - started) * 1000)))
            last_error_code = "invalid_response"
            last_error = "接口返回了非 JSON 响应，请检查 providers.json 中的 url 配置。"

    if unsupported_status:
        return {
            "ok": False,
            "provider": pname,
            "status": unsupported_status,
            "error_code": "unsupported_endpoint",
            "latency_ms": last_latency_ms,
            "model_count": 0,
            "unsupported_models_endpoint": True,
            "message": f"该端点不支持 /models 列表探测（HTTP {unsupported_status}），但 Key 仍可保存使用。",
        }

    return {
        "ok": False,
        "provider": pname,
        "status": last_status,
        "error_code": last_error_code,
        "latency_ms": last_latency_ms,
        "model_count": 0,
        "unsupported_models_endpoint": False,
        "message": last_error or "连接测试失败，请稍后重试。",
    }
