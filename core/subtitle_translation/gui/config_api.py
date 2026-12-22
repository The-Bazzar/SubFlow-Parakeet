"""Configuration management and environment diagnostics for the Web GUI."""

from __future__ import annotations

import importlib.resources
import importlib.util
import json
import math
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from filelock import FileLock

from ..artifacts import atomic_write_json, atomic_write_text, read_json_object
from ..config import (
    ProjectConfig,
    _read_env_file,
    resolve_asr_engine,
    resolve_harness_provider,
    resolve_mfa_backend,
    resolve_mfa_enabled,
    resolve_positive_int,
    resolve_semantic_backend,
)
from ..model_context import configured_limit
from ..process import capture_command
from ..project_logging import validate_log_level


BOOLEAN_KEYS = frozenset({
    "ASR_FALLBACK_WHISPERX",
    "PARAKEET_OFFLINE",
    "MFA_ENABLED",
    "SPLIT_ENABLED",
    "DRY_RUN",
    "FORCE_REBUILD",
    "GLOSSARY_REUSE",
    "EMBEDDING_ENABLED",
    "PIPELINE_SKIP_DOWNLOAD",
    "PIPELINE_SKIP_WHISPER",
    "PIPELINE_SKIP_SCENE_DETECTION",
    "PIPELINE_SKIP_KNOWLEDGE",
    "PIPELINE_SKIP_TRANSLATE",
    "PIPELINE_SKIP_BURN",
    "PROOFREAD",
    "SUBTITLE_RESPECT_SCENE_CUTS",
    "ZH_PUNCTUATION_NORMALIZE",
    "YTDLP_PROXY_ENABLED",
    "CHECK_TOOL_UPDATES_ON_STARTUP",
})

POSITIVE_INT_KEYS = frozenset({
    "MFA_NUM_JOBS",
    "TRANSLATE_BATCH_SIZE",
    "PROOFREAD_BATCH_SIZE",
    "EMBEDDING_TOP_K",
    "EMBEDDING_CHUNK_CHARS",
    "HARNESS_TIMEOUT",
    "HARNESS_SENTENCE_PART_SIZE",
    "HARNESS_MAX_CONCURRENCY",
    "YTDLP_CONCURRENT_FRAGMENTS",
})

NON_NEGATIVE_INT_KEYS = frozenset({
    "SCENE_MIN_INTERVAL_FRAMES",
    "PROOFREAD_RETRIEVAL_TOP_K",
    "TAVILY_MAX_RESULTS",
    "TAVILY_MAX_QUERIES",
    "PREPARE_VIDEO_CQ",
    "HARNESS_MAX_INSPECT_FRAMES",
})

SELECT_OPTIONS: dict[str, list[str]] = {
    "ASR_ENGINE": ["parakeet", "whisperx", "qwen_asr", "auto"],
    "PARAKEET_BACKEND": ["onnx", "wsl", "auto"],
    "PARAKEET_MODEL": ["auto", "v2", "v3"],
    "PARAKEET_QUANTIZATION": ["", "int8"],
    "MFA_BACKEND": ["wsl_hf", "native", "auto"],
    "LOG_LEVEL": ["TRACE", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
    "TORCH_BACKEND": ["auto", "cuda128", "cuda124", "cuda121", "mps", "cpu"],
    "WHISPER_DEVICE": ["", "cuda", "cpu"],
    "BURN_BACKEND": ["ffmpeg", "mpv"],
    "BURN_OVC": ["hevc_nvenc", "h264_nvenc", "libx265", "libx264"],
    "BURN_OAC": ["aac", "copy", "flac"],
    "PREPARE_VIDEO_ENCODER": ["auto", "h264_nvenc", "hevc_nvenc", "libx264", "libx265"],
    "PREPARE_AUDIO_CODEC": ["flac", "aac", "copy"],
    "YTDLP_UPDATE_CHANNEL": ["stable", "nightly", "master"],
    "YTDLP_COOKIES_MODE": ["auto", "file", "browser", "none"],
    "YTDLP_COOKIES_BROWSER": ["chrome", "edge", "firefox", "brave", "opera", "vivaldi"],
    "YTDLP_MAX_RESOLUTION": ["", "2160", "1440", "1080", "720"],
    "YTDLP_PREFERRED_VCODEC": ["", "av1", "vp9", "h264"],
    "YTDLP_JS_RUNTIME": ["auto", "deno", "node", "none"],
    "YTDLP_SPONSORBLOCK_MODE": ["remove", "mark", "off"],
    "EMBEDDING_STORE": ["chroma"],
    "SEMANTIC_BACKEND": ["api", "harness"],
    "HARNESS_PROVIDER": ["antigravity", "codex", "deepseek"],
    "HARNESS_EFFORT": ["", "none", "low", "medium", "high", "xhigh", "max"],
    "CODEX_SANDBOX_MODE": ["workspace-write", "danger-full-access"],
    "DSH_PERMISSION_MODE": ["workspace-write", "danger-full-access"],
}

SECRET_MARKERS = ("API_KEY", "HF_TOKEN", "SECRET", "PASSWORD", "TOKEN")
SECTION_HEADER_RE = re.compile(r"^#\s*──\s*(.+?)\s*──\s*$")
ENV_LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")

CONFIG_FILES: dict[str, dict[str, Any]] = {
    "providers": {
        "filename": "providers.json",
        "example": "providers.example.json",
        "scope": "project",
        "format": "json",
        "label": "LLM API 提供商配置",
        "description": "配置各直连 API 厂商的接口地址、认证方式、默认模型与上下文上限。",
    },
    "tavily_domains": {
        "filename": "tavily_domains.json",
        "example": "tavily_domains.example.json",
        "scope": "project",
        "format": "json",
        "label": "Tavily 搜索域名规则",
        "description": "配置术语联网搜索的全局域名和主题域名映射。",
    },
    "glossary_prompt": {
        "filename": "glossary_prompt.md",
        "example": "glossary_prompt.example.md",
        "scope": "project",
        "format": "markdown",
        "label": "Glossary 提示词",
        "description": "本地术语知识库构建提示词（仅修改本地副本，不触及包内 example）。",
    },
    "translate_prompt": {
        "filename": "translate_prompt.md",
        "example": "translate_prompt.example.md",
        "scope": "project",
        "format": "markdown",
        "label": "Translate 提示词",
        "description": "本地整句翻译风格与术语提示词。",
    },
    "split_prompt": {
        "filename": "split_prompt.md",
        "example": "split_prompt.example.md",
        "scope": "project",
        "format": "markdown",
        "label": "Split 断句提示词",
        "description": "本地字幕语义断句提示词。",
    },
    "proofread_prompt": {
        "filename": "proofread_prompt.md",
        "example": "proofread_prompt.example.md",
        "scope": "project",
        "format": "markdown",
        "label": "Proofread 校对提示词",
        "description": "本地纯译文校对提示词。",
    },
    "template_ass": {
        "filename": "template.ass",
        "example": "template.ass.example",
        "scope": "project",
        "format": "ass",
        "label": "ASS 字幕样式模板",
        "description": "定义导出源文/译文/双语 ASS 的分辨率与 [V4+ Styles] 样式。",
    },
    "cookies": {
        "filename": "cookies.txt",
        "example": None,
        "scope": "workspace",
        "format": "text",
        "label": "YouTube Cookies（工作区）",
        "description": "位于当前输出工作区根目录，供 yt-dlp 读取。",
    },
}


def is_secret_key(key: str) -> bool:
    upper = key.upper()
    return any(marker in upper for marker in SECRET_MARKERS)


def _read_example_text(filename: str) -> str:
    resource = importlib.resources.files("subtitle_translation").joinpath("examples", filename)
    return resource.read_text(encoding="utf-8")


def _field_type(key: str) -> str:
    if key in BOOLEAN_KEYS:
        return "boolean"
    if key in SELECT_OPTIONS:
        return "select"
    if key in ("BURN_EXTRA_ARGS_JSON", "YTDLP_EXTRA_ARGS_JSON"):
        return "json_array"
    if key in POSITIVE_INT_KEYS or key in NON_NEGATIVE_INT_KEYS:
        return "integer"
    if key in (
        "SCENE_THRESHOLD",
        "PARAKEET_MAX_CHUNK_SECONDS",
        "ASR_WINDOW_TARGET_SECONDS",
        "ASR_WINDOW_MAX_SECONDS",
        "QWEN_ASR_TIMEOUT",
        "MFA_WINDOW_PADDING",
        "SUBTITLE_GAP_BRIDGE_SECONDS",
        "SUBTITLE_TAIL_HOLD_SECONDS",
        "SUBTITLE_MIN_DURATION_SECONDS",
        "SUBTITLE_MIN_GAP_SECONDS",
    ):
        return "float"
    if is_secret_key(key):
        return "secret"
    if key.endswith(("_PATH_WIN", "_PATH_LINUX", "_DIR", "_FILE")) or key in {"CODEX_PATH", "DSH_PATH", "AGY_PATH"}:
        return "path"
    return "text"


def _parse_env_example() -> tuple[list[dict[str, Any]], dict[str, str]]:
    text = _read_example_text(".env.example")
    groups: list[dict[str, Any]] = []
    current_group: dict[str, Any] | None = None
    pending_comments: list[str] = []
    defaults: dict[str, str] = {}

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped:
            pending_comments = []
            continue
        header_match = SECTION_HEADER_RE.match(stripped)
        if header_match:
            current_group = {
                "id": f"group_{len(groups) + 1}",
                "title": header_match.group(1).strip(),
                "fields": [],
            }
            groups.append(current_group)
            pending_comments = []
            continue
        if stripped.startswith("#"):
            comment_body = stripped.lstrip("#").strip()
            if comment_body:
                pending_comments.append(comment_body)
            continue
        match = ENV_LINE_RE.match(stripped)
        if not match:
            continue
        key, raw_value = match.group(1), match.group(2).strip().strip('"').strip("'")
        defaults[key] = raw_value
        if current_group is None:
            current_group = {"id": "group_general", "title": "通用设置", "fields": []}
            groups.append(current_group)
        current_group["fields"].append({
            "key": key,
            "default": raw_value,
            "type": _field_type(key),
            "secret": is_secret_key(key),
            "options": SELECT_OPTIONS.get(key),
            "description": " ".join(pending_comments),
        })
        pending_comments = []
    return groups, defaults


def load_env_schema_and_values(project_dir: Path) -> dict[str, Any]:
    env_path = Path(project_dir).resolve() / ".env"
    groups, defaults = _parse_env_example()
    exists = env_path.is_file()
    raw_text = env_path.read_text(encoding="utf-8", errors="replace") if exists else ""
    file_values = _read_env_file(env_path) if exists else {}

    known_keys = set(defaults.keys())
    custom_keys = [key for key in file_values if key not in known_keys]
    if custom_keys:
        groups.append({
            "id": "group_custom",
            "title": "自定义环境变量",
            "fields": [
                {
                    "key": key,
                    "default": "",
                    "type": "secret" if is_secret_key(key) else "text",
                    "secret": is_secret_key(key),
                    "options": None,
                    "description": "用户自定义键值",
                }
                for key in custom_keys
            ],
        })

    values: dict[str, str] = {}
    for key, default_val in defaults.items():
        values[key] = file_values.get(key, default_val if not exists else "")
    for key in custom_keys:
        values[key] = file_values[key]

    missing_keys = [key for key in defaults if key not in file_values] if exists else list(defaults.keys())
    return {
        "path": str(env_path),
        "exists": exists,
        "groups": groups,
        "values": values,
        "file_values": file_values,
        "missing_keys": missing_keys,
        "raw_text": raw_text,
    }


def validate_env_updates(updates: Mapping[str, str]) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    for key, raw_value in updates.items():
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", str(key)):
            errors.append({"key": str(key), "message": "无效的环境变量名称"})
            continue
        value = "" if raw_value is None else str(raw_value)
        if "\n" in value or "\r" in value:
            errors.append({"key": key, "message": "环境变量值不能包含换行符"})
            continue
        trimmed = value.strip()
        if not trimmed:
            continue

        if key in BOOLEAN_KEYS:
            if trimmed.lower() not in {"0", "1", "true", "false", "yes", "no", "on", "off"}:
                errors.append({"key": key, "message": "必须是 0/1 或布尔值"})
        elif key in POSITIVE_INT_KEYS:
            try:
                parsed = int(trimmed)
                if parsed <= 0:
                    raise ValueError
            except ValueError:
                errors.append({"key": key, "message": "必须是大于 0 的整数"})
            else:
                if key == "YTDLP_CONCURRENT_FRAGMENTS" and parsed > 32:
                    errors.append({"key": key, "message": "并发分片数建议在 1 到 32 之间"})
        elif key in NON_NEGATIVE_INT_KEYS:
            try:
                parsed = int(trimmed)
                if parsed < 0:
                    raise ValueError
            except ValueError:
                errors.append({"key": key, "message": "必须是非负整数"})
            else:
                if key == "PREPARE_VIDEO_CQ" and parsed > 51:
                    errors.append({"key": key, "message": "转码画质 CQ/CRF 必须在 0 到 51 之间"})
        elif key == "SCENE_THRESHOLD":
            try:
                parsed_float = float(trimmed)
                if not math.isfinite(parsed_float) or not (0.0 <= parsed_float <= 1.0):
                    raise ValueError
            except ValueError:
                errors.append({"key": key, "message": "必须是 0 到 1 之间的有限小数"})
        elif key == "PARAKEET_MAX_CHUNK_SECONDS":
            try:
                parsed_float = float(trimmed)
                if not math.isfinite(parsed_float) or not (10.0 <= parsed_float <= 60.0):
                    raise ValueError
            except ValueError:
                errors.append({"key": key, "message": "必须是 10 到 60 之间的有限数值"})
        elif key == "MFA_WINDOW_PADDING":
            try:
                parsed_float = float(trimmed)
                if not math.isfinite(parsed_float) or not (0.0 <= parsed_float <= 1.0):
                    raise ValueError
            except ValueError:
                errors.append({"key": key, "message": "必须是 0 到 1 之间的有限小数"})
        elif key == "SUBTITLE_GAP_BRIDGE_SECONDS":
            try:
                parsed_float = float(trimmed)
                if not math.isfinite(parsed_float) or not (0.0 <= parsed_float <= 5.0):
                    raise ValueError
            except ValueError:
                errors.append({"key": key, "message": "必须是 0 到 5 之间的有限小数（0 表示关闭短间隔桥接）"})
        elif key in ("SUBTITLE_TAIL_HOLD_SECONDS", "SUBTITLE_MIN_DURATION_SECONDS"):
            try:
                parsed_float = float(trimmed)
                if not math.isfinite(parsed_float) or not (0.0 <= parsed_float <= 3.0):
                    raise ValueError
            except ValueError:
                errors.append({"key": key, "message": "必须是 0 到 3 之间的有限小数"})
        elif key == "SUBTITLE_MIN_GAP_SECONDS":
            try:
                parsed_float = float(trimmed)
                if not math.isfinite(parsed_float) or not (0.0 <= parsed_float <= 1.0):
                    raise ValueError
            except ValueError:
                errors.append({"key": key, "message": "必须是 0 到 1 之间的有限小数"})
        elif key == "ASR_ENGINE":
            if trimmed.lower() not in {"parakeet", "whisperx", "qwen_asr", "auto"}:
                errors.append({"key": key, "message": "必须是 parakeet / whisperx / qwen_asr / auto"})
        elif key == "PARAKEET_BACKEND":
            if trimmed.lower() not in {"onnx", "wsl", "auto"}:
                errors.append({"key": key, "message": "必须是 onnx / wsl / auto"})
        elif key == "PARAKEET_MODEL":
            if trimmed.lower() not in {"auto", "v2", "v3"}:
                errors.append({"key": key, "message": "必须是 auto / v2 / v3"})
        elif key in ("ASR_WINDOW_TARGET_SECONDS", "ASR_WINDOW_MAX_SECONDS"):
            try:
                parsed_float = float(trimmed)
                if not math.isfinite(parsed_float) or not (5.0 <= parsed_float <= 55.0):
                    raise ValueError
            except ValueError:
                errors.append({"key": key, "message": "必须是 5 到 55 之间的有限数值"})
        elif key == "QWEN_ASR_TIMEOUT":
            try:
                parsed_float = float(trimmed)
                if not math.isfinite(parsed_float) or parsed_float <= 0:
                    raise ValueError
            except ValueError:
                errors.append({"key": key, "message": "必须是大于 0 的有限数值"})
        elif key == "MFA_BACKEND":
            if trimmed.lower() not in {"wsl_hf", "native", "auto"}:
                errors.append({"key": key, "message": "必须是 wsl_hf / native / auto"})
        elif key == "LOG_LEVEL":
            try:
                validate_log_level(trimmed)
            except ValueError:
                errors.append({"key": key, "message": "必须是 TRACE/DEBUG/INFO/WARNING/ERROR/CRITICAL"})
        elif key == "BURN_BACKEND":
            if trimmed.lower() not in {"ffmpeg", "mpv"}:
                errors.append({"key": key, "message": "必须是 ffmpeg 或 mpv"})
        elif key in ("BURN_EXTRA_ARGS_JSON", "YTDLP_EXTRA_ARGS_JSON"):
            try:
                parsed_json = json.loads(trimmed)
                if not isinstance(parsed_json, list) or not all(isinstance(item, str) for item in parsed_json):
                    raise ValueError
            except ValueError:
                errors.append({"key": key, "message": "必须是合法的 JSON 字符串数组，例如 []"})
        elif key == "YTDLP_UPDATE_CHANNEL":
            if trimmed.lower() not in {"stable", "nightly", "master"}:
                errors.append({"key": key, "message": "必须是 stable / nightly / master"})
        elif key == "YTDLP_COOKIES_MODE":
            if trimmed.lower() not in {"auto", "file", "browser", "none"}:
                errors.append({"key": key, "message": "必须是 auto / file / browser / none"})
        elif key == "YTDLP_JS_RUNTIME":
            if trimmed.lower() not in {"auto", "deno", "node", "none"}:
                errors.append({"key": key, "message": "必须是 auto / deno / node / none"})
        elif key == "YTDLP_SPONSORBLOCK_MODE":
            if trimmed.lower() not in {"remove", "mark", "off"}:
                errors.append({"key": key, "message": "必须是 remove / mark / off"})
        elif key == "YTDLP_PROXY":
            if "://" not in trimmed:
                errors.append({"key": key, "message": "代理地址需包含协议，例如 http://127.0.0.1:7890"})
        elif key == "PREPARE_VIDEO_ENCODER":
            if trimmed.lower() not in {"auto", "h264_nvenc", "hevc_nvenc", "libx264", "libx265"}:
                errors.append({"key": key, "message": "必须是 auto / h264_nvenc / hevc_nvenc / libx264 / libx265"})
        elif key == "PREPARE_AUDIO_CODEC":
            if trimmed.lower() not in {"flac", "aac", "copy"}:
                errors.append({"key": key, "message": "必须是 flac / aac / copy"})
        elif key == "EMBEDDING_STORE":
            if trimmed.lower() != "chroma":
                errors.append({"key": key, "message": "当前仅支持 chroma"})
        elif key == "TORCH_BACKEND":
            if trimmed.lower() not in {"auto", "cuda128", "cuda124", "cuda121", "mps", "cpu"}:
                errors.append({"key": key, "message": "必须是 auto / cuda128 / cuda124 / cuda121 / mps / cpu"})
        elif key == "WHISPER_DEVICE":
            if trimmed.lower() not in {"cuda", "cpu"}:
                errors.append({"key": key, "message": "必须留空或为 cuda / cpu"})
        elif key == "SEMANTIC_BACKEND":
            if trimmed.lower() not in {"api", "harness"}:
                errors.append({"key": key, "message": "必须是 api 或 harness"})
        elif key == "HARNESS_PROVIDER":
            if trimmed.lower() not in {"antigravity", "codex", "deepseek", "dsh", "openai"}:
                errors.append({"key": key, "message": "必须是 antigravity / codex / deepseek"})
        elif key in ("CODEX_SANDBOX_MODE", "DSH_PERMISSION_MODE"):
            if trimmed.lower() not in {"workspace-write", "danger-full-access"}:
                errors.append({"key": key, "message": "必须是 workspace-write 或 danger-full-access"})
        elif key == "HARNESS_EFFORT":
            if trimmed.lower() not in {"none", "low", "medium", "high", "xhigh", "max"}:
                errors.append({"key": key, "message": "必须留空或为 none / low / medium / high / xhigh / max"})
    return errors


def _format_env_value(value: str) -> str:
    if any(ch in value for ch in (" ", "\t", "#")) and not (
        (value.startswith('"') and value.endswith('"'))
        or (value.startswith("'") and value.endswith("'"))
    ):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def _merge_env_text(base_text: str, updates: Mapping[str, str]) -> str:
    seen: set[str] = set()
    output_lines: list[str] = []
    for raw_line in base_text.splitlines():
        stripped = raw_line.strip()
        if stripped and not stripped.startswith("#"):
            match = ENV_LINE_RE.match(stripped)
            if match:
                key = match.group(1)
                if key in updates and key not in seen:
                    output_lines.append(f"{key}={_format_env_value(str(updates[key]))}")
                    seen.add(key)
                    continue
                seen.add(key)
        output_lines.append(raw_line)

    new_keys = [key for key in updates if key not in seen]
    if new_keys:
        if output_lines and output_lines[-1].strip():
            output_lines.append("")
        for key in new_keys:
            output_lines.append(f"{key}={_format_env_value(str(updates[key]))}")
    return "\n".join(output_lines).rstrip("\n") + "\n"


def save_env_values(
    project_dir: Path,
    *,
    updates: Mapping[str, str] | None = None,
    raw_text: str | None = None,
) -> dict[str, Any]:
    env_path = Path(project_dir).resolve() / ".env"
    if raw_text is not None:
        parsed: dict[str, str] = {}
        for line in raw_text.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, val = stripped.split("=", 1)
            key = key.strip()
            if key and key not in parsed:
                parsed[key] = val.strip().strip('"').strip("'")
        errors = validate_env_updates(parsed)
        if errors:
            raise ValueError(json.dumps(errors, ensure_ascii=False))
        normalized = raw_text.replace("\r\n", "\n")
        if normalized and not normalized.endswith("\n"):
            normalized += "\n"
        atomic_write_text(env_path, normalized)
    elif updates is not None:
        str_updates = {str(k): ("" if v is None else str(v)) for k, v in updates.items()}
        errors = validate_env_updates(str_updates)
        if errors:
            raise ValueError(json.dumps(errors, ensure_ascii=False))
        base_text = (
            env_path.read_text(encoding="utf-8", errors="replace")
            if env_path.is_file()
            else _read_example_text(".env.example")
        )
        merged = _merge_env_text(base_text, str_updates)
        atomic_write_text(env_path, merged)
    else:
        raise ValueError("either updates or raw_text must be provided")
    return load_env_schema_and_values(project_dir)


def sync_missing_env_keys(project_dir: Path) -> dict[str, Any]:
    """Append missing keys from packaged .env.example without overwriting existing values (D10)."""
    env_path = Path(project_dir).resolve() / ".env"
    example_text = _read_example_text(".env.example")
    if not env_path.is_file():
        atomic_write_text(env_path, example_text.replace("\r\n", "\n"))
        _, defaults = _parse_env_example()
        result = load_env_schema_and_values(project_dir)
        result["added_keys"] = list(defaults.keys())
        return result

    existing_values = _read_env_file(env_path)
    existing_text = env_path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    added_keys: list[str] = []
    append_lines: list[str] = []
    for raw_line in example_text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        match = ENV_LINE_RE.match(stripped)
        if not match:
            continue
        key = match.group(1)
        if key not in existing_values:
            added_keys.append(key)
            append_lines.append(stripped)

    if append_lines:
        base = existing_text.rstrip("\n")
        suffix = "\n\n# ── 自动补齐缺失配置项 ──\n" + "\n".join(append_lines) + "\n"
        atomic_write_text(env_path, (base + suffix) if base else ("\n".join(append_lines) + "\n"))

    result = load_env_schema_and_values(project_dir)
    result["added_keys"] = added_keys
    return result


def load_providers(project_dir: Path) -> dict[str, Any]:
    path = Path(project_dir).resolve() / "providers.json"
    example = json.loads(_read_example_text("providers.example.json"))
    exists = path.is_file()
    providers = read_json_object(path) if exists else {}
    return {
        "path": str(path),
        "exists": exists,
        "providers": providers,
        "example": example,
    }


def validate_providers(providers: Any) -> None:
    if not isinstance(providers, dict):
        raise ValueError("providers.json 顶层必须是 JSON 对象")
    for name, entry in providers.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError("provider 名称不能为空")
        if not isinstance(entry, dict):
            raise ValueError(f"provider '{name}' 必须是 JSON 对象")
        url = entry.get("url")
        if not isinstance(url, str) or not url.strip():
            raise ValueError(f"provider '{name}' 必须包含非空 url")
        if "extra_headers" in entry and not isinstance(entry["extra_headers"], dict):
            raise ValueError(f"provider '{name}' 的 extra_headers 必须是对象")
        if "request_kwargs" in entry and not isinstance(entry["request_kwargs"], dict):
            raise ValueError(f"provider '{name}' 的 request_kwargs 必须是对象")
        if "model_info" in entry and entry["model_info"] is not None:
            configured_limit(entry, "__validation_probe__")


def save_providers(project_dir: Path, providers: dict[str, Any]) -> dict[str, Any]:
    validate_providers(providers)
    path = Path(project_dir).resolve() / "providers.json"
    with FileLock(str(path) + ".lock", timeout=5):
        atomic_write_json(path, providers)
    return load_providers(project_dir)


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
    if not clean:
        return False
    return _NON_CHAT_MODEL_RE.search(clean) is None


def _version_sort_key(model_id: str) -> tuple[int, int]:
    best = (0, 0)
    for match in _VERSION_TOKEN_RE.finditer(model_id or ""):
        tail = (model_id or "")[match.start(1):]
        if _PARAM_SIZE_SUFFIX_RE.match(tail):
            continue
        major = int(match.group(1))
        minor = int(match.group(2) or 0)
        if (major, minor) > best:
            best = (major, minor)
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
        created_raw = row.get("created")
        created = int(created_raw) if isinstance(created_raw, (int, float)) and not isinstance(created_raw, bool) and created_raw > 0 else 0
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
            raw_id = row.strip()
            ctx = 0
            created = 0
        elif isinstance(row, dict):
            # Native Gemini /v1beta/models filter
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

    has_created = any(item["created"] > 0 for item in out)
    if has_created:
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
    urls: list[str] = []
    if clean.endswith(("/v1", "/v1beta/openai", "/api/v1")):
        urls.append(f"{clean}/models")
        if _is_local_url(clean) or (provider_name or "").strip().lower() in {"llama", "ollama"}:
            root = clean[:-3] if clean.endswith("/v1") else clean
            urls.append(f"{root}/api/tags")
    else:
        urls.append(f"{clean}/models")
        urls.append(f"{clean}/v1/models")
    return urls


def fetch_provider_models(
    project_dir: Path,
    provider_name: str,
    *,
    force_refresh: bool = False,
    timeout: float = 10.0,
    fetcher: Callable[[str, dict[str, str], float, str], Any] | None = None,
) -> dict[str, Any]:
    """Discover latest available chat models for a configured API provider.

    Tier 1: Live provider `/models` endpoint (or Ollama `/api/tags`).
    Tier 2: Anonymous OpenRouter public catalog filtered by vendor prefix.
    Tier 3: Offline fallback to `providers.json` `default_model` + `model_info`.
    """
    project_root = Path(project_dir).resolve()
    config = ProjectConfig.load(project_root, project_root)
    prov_bundle = load_providers(project_root)
    user_providers = prov_bundle.get("providers") if isinstance(prov_bundle.get("providers"), dict) else {}
    example_providers = prov_bundle.get("example") if isinstance(prov_bundle.get("example"), dict) else {}
    pname = (provider_name or config.get("TRANSLATE_PROVIDER", "") or "").strip()

    pcfg: dict[str, Any] = {}
    if pname and isinstance(user_providers.get(pname), dict):
        pcfg = dict(user_providers[pname])
    elif pname and isinstance(example_providers.get(pname), dict):
        pcfg = dict(example_providers[pname])

    base_url = str(pcfg.get("url") or "").strip()
    env_key = str(pcfg.get("env_key") or "").strip()
    api_key = str(pcfg.get("api_key") or "").strip() or (config.get(env_key, "").strip() if env_key else "")
    default_model = str(pcfg.get("default_model") or "").strip()
    active_env_provider = config.get("TRANSLATE_PROVIDER", "").strip()
    active_env_model = config.get("TRANSLATE_MODEL", "").strip()
    current_model = active_env_model if (active_env_model and (not active_env_provider or active_env_provider == pname)) else default_model

    local_ctx_map: dict[str, int] = {}
    local_ids: list[str] = []
    if default_model:
        local_ids.append(default_model)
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

    # Read cached OpenRouter context lengths without forcing a network request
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

    source = "local"
    source_label = "本地配置"
    detail = ""
    ok = False
    formatted: list[dict[str, Any]] = []

    if live_items:
        cap = 120 if is_openrouter else 80
        for row in live_items[:cap]:
            mid = row["id"]
            ctx = row["context_length"] or known_ctx_map.get(mid, 0)
            formatted.append(_format_model_entry(mid, ctx))
        source = "live"
        source_label = "提供商实时接口"
        detail = f"已从 {pname} 实时接口读取 {len(formatted)} 个可用模型"
        ok = True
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
                for row in filtered[:cap]:
                    formatted.append(_format_model_entry(row["id"], row["context_length"]))
                if formatted:
                    source = "catalog"
                    source_label = "公开最新目录"
                    if not api_key and env_key:
                        detail = f"未配置 {env_key}，已加载 {len(formatted)} 个公开最新模型"
                    elif live_error:
                        detail = f"实时接口不可达（{live_error}），已加载 {len(formatted)} 个公开最新模型"
                    else:
                        detail = f"已加载 {len(formatted)} 个公开最新模型"
                    ok = True
            except (urllib.error.URLError, OSError, ValueError, TimeoutError) as err:
                if not live_error:
                    live_error = type(err).__name__

    if not formatted:
        for mid in local_ids:
            formatted.append(_format_model_entry(mid, known_ctx_map.get(mid, 0)))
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


def _resolve_config_file_path(project_dir: Path, workspace_dir: Path, key: str) -> tuple[dict[str, Any], Path]:
    spec = CONFIG_FILES.get(key)
    if spec is None:
        raise KeyError(f"unsupported config file key: {key}")
    root = Path(workspace_dir if spec["scope"] == "workspace" else project_dir).resolve()
    return spec, root / spec["filename"]


def list_config_files(project_dir: Path, workspace_dir: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for key, spec in CONFIG_FILES.items():
        _, path = _resolve_config_file_path(project_dir, workspace_dir, key)
        stat_info = path.stat() if path.is_file() else None
        items.append({
            "key": key,
            "filename": spec["filename"],
            "label": spec["label"],
            "description": spec["description"],
            "format": spec["format"],
            "scope": spec["scope"],
            "can_reset": spec["example"] is not None,
            "path": str(path),
            "exists": stat_info is not None,
            "size": stat_info.st_size if stat_info else 0,
        })
    return items


def read_config_file(project_dir: Path, workspace_dir: Path, key: str) -> dict[str, Any]:
    spec, path = _resolve_config_file_path(project_dir, workspace_dir, key)
    exists = path.is_file()
    content = path.read_text(encoding="utf-8", errors="replace") if exists else ""
    example_content = _read_example_text(spec["example"]) if spec["example"] else None
    return {
        "key": key,
        "filename": spec["filename"],
        "label": spec["label"],
        "description": spec["description"],
        "format": spec["format"],
        "scope": spec["scope"],
        "can_reset": spec["example"] is not None,
        "path": str(path),
        "exists": exists,
        "content": content,
        "example_content": example_content,
    }


def write_config_file(project_dir: Path, workspace_dir: Path, key: str, content: str) -> dict[str, Any]:
    spec, path = _resolve_config_file_path(project_dir, workspace_dir, key)
    if not isinstance(content, str):
        raise ValueError("content must be a string")
    if spec["format"] == "json":
        parsed = json.loads(content)
        if not isinstance(parsed, dict):
            raise ValueError(f"{spec['filename']} 顶层必须是 JSON 对象")
        if key == "providers":
            validate_providers(parsed)
        normalized = json.dumps(parsed, ensure_ascii=False, indent=2) + "\n"
    else:
        normalized = content.replace("\r\n", "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, normalized)
    return read_config_file(project_dir, workspace_dir, key)


def reset_config_file(project_dir: Path, workspace_dir: Path, key: str) -> dict[str, Any]:
    spec, path = _resolve_config_file_path(project_dir, workspace_dir, key)
    if not spec["example"]:
        raise ValueError(f"{spec['filename']} 没有内置示例模板")
    example_content = _read_example_text(spec["example"]).replace("\r\n", "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(path, example_content)
    return read_config_file(project_dir, workspace_dir, key)


def _probe_binary_version(executable: str | None, args: list[str]) -> dict[str, Any]:
    if not executable:
        return {"ok": False, "path": None, "version": None, "detail": "未找到可执行文件"}
    result = capture_command([executable, *args], timeout=4)
    first_line = ""
    for stream in (result.stdout, result.stderr):
        for line in stream.splitlines():
            stripped = line.strip()
            if stripped:
                first_line = stripped
                break
        if first_line:
            break
    return {
        "ok": result.returncode == 0,
        "path": executable,
        "version": first_line or None,
        "detail": None if result.returncode == 0 else (first_line or f"退出码 {result.returncode}"),
    }


def _resolve_ffprobe(ffmpeg_path: str | None) -> str | None:
    if ffmpeg_path:
        ffmpeg_file = Path(ffmpeg_path)
        sibling_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
        sibling = ffmpeg_file.with_name(sibling_name)
        if sibling.is_file():
            return str(sibling)
    return shutil.which("ffprobe")


def _resolve_active_model_summary(config: ProjectConfig, providers: dict[str, Any]) -> dict[str, dict[str, str]]:
    def _pick(stage_provider_key: str, stage_model_key: str, fallback_provider: str = "", fallback_model: str = ""):
        raw_provider = config.get(stage_provider_key, "").strip()
        raw_model = config.get(stage_model_key, "").strip()
        if not raw_provider and fallback_provider:
            provider = fallback_provider
            model = raw_model or fallback_model
        else:
            provider = raw_provider
            default_model = ""
            if provider in providers and isinstance(providers[provider], dict):
                default_model = str(providers[provider].get("default_model", "") or "")
            model = raw_model or default_model
        return {"provider": provider, "model": model}

    translate = _pick("TRANSLATE_PROVIDER", "TRANSLATE_MODEL")
    glossary = _pick("GLOSSARY_PROVIDER", "GLOSSARY_MODEL", translate["provider"], translate["model"])
    proofread = _pick("PROOFREAD_PROVIDER", "PROOFREAD_MODEL", translate["provider"], translate["model"])
    embedding = _pick("EMBEDDING_PROVIDER", "EMBEDDING_MODEL")
    return {
        "translate": translate,
        "glossary": glossary,
        "proofread": proofread,
        "embedding": embedding,
    }


def inspect_environment(
    project_dir: Path,
    workspace_dir: Path,
    *,
    on_partial: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    project_root = Path(project_dir).resolve()
    workspace_root = Path(workspace_dir).resolve()
    config = ProjectConfig.load(project_root, workspace_root)
    is_win = os.name == "nt"

    ffmpeg_path = config.resolve_tool("FFMPEG_PATH_WIN" if is_win else "FFMPEG_PATH_LINUX", "ffmpeg")
    ffprobe_path = _resolve_ffprobe(ffmpeg_path)
    ytdlp_path = config.resolve_tool("YTDLP_PATH_WIN" if is_win else "YTDLP_PATH_LINUX", "yt-dlp")
    mpv_path = config.resolve_tool("MPV_PATH_WIN" if is_win else "MPV_PATH_LINUX", "mpv")

    whisperx_installed = importlib.util.find_spec("whisperx") is not None
    torch_installed = importlib.util.find_spec("torch") is not None

    mfa_enabled = False
    mfa_backend = "native"
    mfa_config_error = None
    try:
        mfa_enabled = resolve_mfa_enabled(None, config.values)
        mfa_backend = resolve_mfa_backend(config.values)
    except ValueError as error:
        mfa_config_error = str(error)

    asr_engine = "whisperx"
    try:
        asr_engine = resolve_asr_engine(config.values)
    except ValueError:
        asr_engine = "whisperx"

    semantic_backend = "api"
    harness_provider = "antigravity"
    harness_timeout = 1800
    harness_max_concurrency = 1
    harness_config_error = None
    try:
        semantic_backend = resolve_semantic_backend(config.values)
        harness_provider = resolve_harness_provider(config.values)
        harness_timeout = resolve_positive_int(config.values, "HARNESS_TIMEOUT", 1800)
        harness_max_concurrency = resolve_positive_int(config.values, "HARNESS_MAX_CONCURRENCY", 1)
    except ValueError as error:
        harness_config_error = str(error)

    cookies_path = workspace_root / "cookies.txt"
    cookies_exists = cookies_path.is_file()
    cookies_lines = 0
    if cookies_exists:
        try:
            cookies_lines = sum(
                1 for line in cookies_path.read_text(encoding="utf-8", errors="replace").splitlines()
                if line.strip() and not line.strip().startswith("#")
            )
        except OSError:
            cookies_lines = 0

    providers_data: dict[str, Any] = {}
    providers_path = project_root / "providers.json"
    if providers_path.is_file():
        try:
            providers_data = read_json_object(providers_path)
        except (OSError, ValueError):
            providers_data = {}
    if not providers_data:
        try:
            example_providers = json.loads(_read_example_text("providers.example.json"))
            if isinstance(example_providers, dict):
                providers_data = example_providers
        except (OSError, ValueError):
            providers_data = {}

    api_providers: list[dict[str, Any]] = []
    for pname, pcfg in providers_data.items():
        if not isinstance(pcfg, dict):
            continue
        env_key = str(pcfg.get("env_key") or "").strip()
        has_key = bool(env_key and config.get(env_key, "").strip()) or bool(str(pcfg.get("api_key") or "").strip())
        api_providers.append({
            "provider": str(pname),
            "default_model": str(pcfg.get("default_model") or "").strip(),
            "configured": has_key,
        })

    mfa_manifest_path = project_root / "asr_runtime.json"

    result: dict[str, Any] = {
        "python": {
            "version": sys.version.split()[0],
            "executable": sys.executable,
            "whisperx_installed": whisperx_installed,
            "torch_installed": torch_installed,
        },
        "tools": {
            "ffmpeg": {"ok": False, "path": ffmpeg_path, "version": None, "detail": "探测中…"},
            "ffprobe": {"ok": False, "path": ffprobe_path, "version": None, "detail": "探测中…"},
            "yt_dlp": {"ok": False, "path": ytdlp_path, "version": None, "detail": "探测中…"},
            "mpv": {"ok": False, "path": mpv_path, "version": None, "detail": "探测中…"},
        },
        "gpu": {"ok": False, "path": None, "version": None, "detail": "探测中…", "hevc_nvenc": False},
        "parakeet": {"ok": False, "engine": asr_engine, "backend": config.get("PARAKEET_BACKEND", "auto"), "detail": "探测中…", "probing": True},
        "mfa": {
            "enabled": mfa_enabled,
            "backend": mfa_backend,
            "config_error": mfa_config_error,
            "manifest_path": str(mfa_manifest_path),
            "manifest_exists": mfa_manifest_path.is_file(),
            "ready": False,
            "detail": None,
            "mode": None,
            "profile": None,
            "use_g2p": False,
            "num_jobs": 1,
            "version": None,
            "probing": True,
        },
        "harness": {
            "enabled": semantic_backend == "harness",
            "backend": semantic_backend,
            "provider": harness_provider,
            "model": config.get("HARNESS_MODEL", "").strip(),
            "effort": config.get("HARNESS_EFFORT", "").strip().lower(),
            "timeout": harness_timeout,
            "max_concurrency": harness_max_concurrency,
            "agy": {"ok": False, "path": None, "version": None, "detail": "探测中…"},
            "active_cli": {"ok": False, "path": None, "version": None, "detail": "探测中…"},
            "config_error": harness_config_error,
            "probing": True,
        },
        "cookies": {
            "path": str(cookies_path),
            "exists": cookies_exists,
            "entries": cookies_lines,
        },
        "config_files": list_config_files(project_root, workspace_root),
        "env_exists": (project_root / ".env").is_file(),
        "providers_exists": providers_path.is_file(),
        "api_providers": api_providers,
        "active_models": _resolve_active_model_summary(config, providers_data),
        "flags": {
            "asr_engine": asr_engine,
            "parakeet_backend": config.get("PARAKEET_BACKEND", "auto").strip() or "auto",
            "parakeet_model": config.get("PARAKEET_MODEL", "auto").strip() or "auto",
            "mfa_backend": mfa_backend,
            "semantic_backend": semantic_backend,
            "mfa_enabled": mfa_enabled,
            "proofread": config.flag("PROOFREAD"),
            "split_enabled": config.flag("SPLIT_ENABLED", True),
            "embedding_enabled": config.flag("EMBEDDING_ENABLED"),
            "skip_burn": config.flag("PIPELINE_SKIP_BURN", False),
            "dry_run": config.flag("DRY_RUN"),
            "force_rebuild": config.flag("FORCE_REBUILD"),
            "log_level": config.get("LOG_LEVEL", "INFO"),
        },
    }

    def _probe_tools() -> tuple[str, dict[str, Any]]:
        return "tools", {
            "ffmpeg": _probe_binary_version(ffmpeg_path, ["-version"]),
            "ffprobe": _probe_binary_version(ffprobe_path, ["-version"]),
            "yt_dlp": _probe_binary_version(ytdlp_path, ["--version"]),
            "mpv": _probe_binary_version(mpv_path, ["--version"]),
        }

    def _probe_gpu() -> tuple[str, dict[str, Any]]:
        nvidia_bin = shutil.which("nvidia-smi")
        nvenc_ok = False
        gpu_info = _probe_binary_version(nvidia_bin, ["-L"]) if nvidia_bin else {
            "ok": False,
            "path": None,
            "version": None,
            "detail": "未检测到 nvidia-smi",
        }
        if ffmpeg_path:
            try:
                enc_result = capture_command([ffmpeg_path, "-hide_banner", "-encoders"], timeout=4)
                nvenc_ok = enc_result.returncode == 0 and "hevc_nvenc" in enc_result.stdout
            except Exception:
                nvenc_ok = False
        return "gpu", {**gpu_info, "hevc_nvenc": nvenc_ok}

    def _probe_parakeet() -> tuple[str, dict[str, Any]]:
        from ..parakeet_asr import parakeet_settings_from_env, probe_parakeet_runtime

        if asr_engine == "whisperx":
            try:
                pk_settings = parakeet_settings_from_env(config.values)
                return "parakeet", {
                    "ok": False,
                    "engine": pk_settings.engine,
                    "backend": pk_settings.backend,
                    "model_selection": pk_settings.model_selection,
                    "fallback_whisperx": pk_settings.fallback_whisperx,
                    "distro": pk_settings.wsl_distro,
                    "max_chunk_seconds": pk_settings.max_chunk_seconds,
                    "detail": "当前使用 WhisperX，未主动探测 Parakeet",
                }
            except ValueError as error:
                return "parakeet", {"ok": False, "engine": "whisperx", "detail": str(error)}
        if asr_engine == "qwen_asr":
            return "parakeet", {
                "ok": True,
                "engine": "qwen_asr",
                "backend": "qwen_asr",
                "distro": "Qwen3-ASR",
                "detail": config.get("QWEN_ASR_BASE_URL", "").strip() or config.get("QWEN_ASR_MODEL", "Qwen/Qwen3-ASR-1.7B"),
            }
        return "parakeet", probe_parakeet_runtime(project_root, config.values, timeout=12.0)

    def _probe_mfa() -> tuple[str, dict[str, Any]]:
        mfa_status: dict[str, Any] = {
            "enabled": mfa_enabled,
            "backend": mfa_backend,
            "config_error": mfa_config_error,
            "manifest_path": str(mfa_manifest_path),
            "manifest_exists": mfa_manifest_path.is_file(),
            "ready": False,
            "detail": None,
            "mode": None,
            "profile": None,
            "use_g2p": False,
            "num_jobs": 1,
            "version": None,
        }
        try:
            from ..mfa import MFA_WSL_HF_PROFILE, MfaRuntime

            runtime = MfaRuntime.for_project(project_root, config.values)
            mfa_status["ready"] = True
            mfa_status["profile"] = getattr(runtime, "profile", None)
            mfa_status["version"] = getattr(runtime, "version", None)
            mfa_status["use_g2p"] = bool(getattr(runtime, "use_g2p", False))
            mfa_status["num_jobs"] = int(getattr(runtime, "num_jobs", 1))
            if getattr(runtime, "profile", "") == MFA_WSL_HF_PROFILE:
                mfa_status["mode"] = "wsl_hf (G2P)"
                mfa_status["distribution"] = getattr(runtime, "distribution", "Ubuntu")
            elif getattr(runtime, "transport", "native") == "wsl":
                mfa_status["mode"] = "wsl"
                mfa_status["distribution"] = getattr(runtime, "distribution", "")
            else:
                mfa_status["mode"] = "native"
        except Exception as error:
            mfa_status["detail"] = str(error)
        return "mfa", mfa_status

    def _probe_harness() -> tuple[str, dict[str, Any]]:
        agy_path: str | None = None
        agy_resolve_error: str | None = None
        try:
            from ..harness.antigravity import resolve_agy_executable

            agy_path = resolve_agy_executable(config)
        except Exception as error:
            agy_resolve_error = str(error)
        agy_probe = (
            _probe_binary_version(agy_path, ["--version"])
            if agy_path
            else {"ok": False, "path": None, "version": None, "detail": agy_resolve_error or "未找到 agy CLI"}
        )

        active_cli_probe = agy_probe
        if harness_provider in {"codex", "openai"}:
            codex_path: str | None = None
            codex_err: str | None = None
            try:
                from ..harness.codex import resolve_codex_executable

                codex_path = resolve_codex_executable(config)
            except Exception as error:
                codex_err = str(error)
            active_cli_probe = (
                _probe_binary_version(codex_path, ["--version"])
                if codex_path
                else {"ok": False, "path": None, "version": None, "detail": codex_err or "未找到 codex CLI"}
            )
        elif harness_provider in {"deepseek", "dsh"}:
            dsh_path: str | None = None
            dsh_err: str | None = None
            try:
                from ..harness.deepseek import resolve_dsh_executable

                dsh_path = resolve_dsh_executable(config)
            except Exception as error:
                dsh_err = str(error)
            active_cli_probe = (
                _probe_binary_version(dsh_path, ["--version"])
                if dsh_path
                else {"ok": False, "path": None, "version": None, "detail": dsh_err or "未找到 dsh CLI"}
            )

        return "harness", {
            "enabled": semantic_backend == "harness",
            "backend": semantic_backend,
            "provider": harness_provider,
            "model": config.get("HARNESS_MODEL", "").strip(),
            "effort": config.get("HARNESS_EFFORT", "").strip().lower(),
            "timeout": harness_timeout,
            "max_concurrency": harness_max_concurrency,
            "agy": agy_probe,
            "active_cli": active_cli_probe,
            "config_error": harness_config_error,
        }

    probe_fns = (_probe_tools, _probe_gpu, _probe_mfa, _probe_harness, _probe_parakeet)
    with ThreadPoolExecutor(max_workers=len(probe_fns), thread_name_prefix="env-probe") as pool:
        future_map = {pool.submit(fn): fn.__name__ for fn in probe_fns}
        for future in as_completed(future_map):
            try:
                section_key, section_val = future.result()
                result[section_key] = section_val
            except Exception as exc:
                fname = future_map[future]
                if "parakeet" in fname:
                    result["parakeet"] = {"ok": False, "engine": asr_engine, "detail": str(exc)}
                elif "mfa" in fname:
                    result["mfa"] = {**result["mfa"], "ready": False, "detail": str(exc), "probing": False}
                elif "harness" in fname:
                    result["harness"] = {**result["harness"], "config_error": str(exc), "probing": False}
                elif "gpu" in fname:
                    result["gpu"] = {"ok": False, "path": None, "version": None, "detail": str(exc), "hevc_nvenc": False}
            if on_partial is not None:
                try:
                    on_partial(dict(result))
                except Exception:
                    pass

    return result
