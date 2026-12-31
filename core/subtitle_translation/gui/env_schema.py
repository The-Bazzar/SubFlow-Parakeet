"""Environment variable schema parsing, validation, and atomic .env I/O for the GUI."""

from __future__ import annotations

import importlib.resources
import json
import logging
import math
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .. import secret_vault
from ..artifacts import atomic_write_text
from ..config import _read_env_file, _unquote_env_value
from ..project_logging import validate_log_level

logger = logging.getLogger(__name__)

BOOLEAN_KEYS = frozenset({
    "ASR_FALLBACK_WHISPERX",
    "PARAKEET_OFFLINE",
    "SPLIT_ENABLED",
    "TRANSLATE_QA_REPAIR",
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
    "HARNESS_SESSION_BATCH_PARTS",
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
    "HARNESS_STALL_TIMEOUT",
})

SELECT_OPTIONS: dict[str, list[str]] = {
    "ASR_ENGINE": ["parakeet", "whisperx", "qwen_asr", "auto"],
    "PARAKEET_BACKEND": ["onnx", "wsl", "auto"],
    "PARAKEET_MODEL": ["auto", "v2", "v3"],
    "PARAKEET_QUANTIZATION": ["", "int8"],
    "MFA_ENABLED": ["auto", "1", "0"],
    "MFA_BACKEND": ["wsl_hf", "native", "auto"],
    "LOG_LEVEL": ["TRACE", "DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
    "TORCH_BACKEND": ["auto", "cuda128", "cuda124", "cuda121", "mps", "cpu"],
    "WHISPER_DEVICE": ["", "cuda", "cpu"],
    "BURN_BACKEND": ["ffmpeg", "mpv"],
    "BURN_OVC": ["hevc_nvenc", "h264_nvenc", "libx265", "libx264"],
    "BURN_OAC": ["aac", "copy", "flac"],
    "PREPARE_VIDEO_ENCODER": ["auto", "h264_nvenc", "hevc_nvenc", "libx264", "libx265"],
    "PREPARE_AUDIO_CODEC": ["aac", "copy", "flac"],
    "YTDLP_UPDATE_CHANNEL": ["stable", "nightly", "master"],
    "YTDLP_COOKIES_MODE": ["auto", "file", "browser", "none"],
    "YTDLP_COOKIES_BROWSER": ["chrome", "edge", "firefox", "brave", "opera", "vivaldi", "chromium", "safari"],
    "YTDLP_MAX_RESOLUTION": ["", "2160", "1440", "1080", "720"],
    "YTDLP_PREFERRED_VCODEC": ["", "av1", "vp9", "h264"],
    "YTDLP_JS_RUNTIME": ["auto", "deno", "node", "none"],
    "YTDLP_SPONSORBLOCK_MODE": ["remove", "mark", "off"],
    "EMBEDDING_STORE": ["chroma"],
    "SEMANTIC_BACKEND": ["api", "harness"],
    "HARNESS_PROVIDER": ["antigravity", "codex", "deepseek"],
    "HARNESS_STAGED_SESSIONS": ["auto", "1", "0"],
    "AGY_EFFORT": ["", "low", "medium", "high", "xhigh"],
    "CODEX_EFFORT": ["", "none", "minimal", "low", "medium", "high", "xhigh"],
    "DSH_EFFORT": ["", "none", "low", "high", "max"],
    "HARNESS_EFFORT": ["", "none", "minimal", "low", "medium", "high", "xhigh", "max"],
    "CODEX_SANDBOX_MODE": ["workspace-write", "danger-full-access"],
    "DSH_PERMISSION_MODE": ["workspace-write", "danger-full-access"],
}

SECRET_MARKERS = ("API_KEY", "HF_TOKEN", "SECRET", "PASSWORD", "TOKEN")
SECTION_HEADER_RE = re.compile(r"^#\s*──\s*(.+?)\s*──\s*$")
ENV_LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")

_PLACEHOLDER_SECRET_EXACT = frozenset({
    "xxx",
    "sk-xxx",
    "sk-or-v1-xxx",
    "tvly-xxx",
    "your-api-key",
    "your_api_key",
    "changeme",
    "replace-me",
    "replace_me",
    "<api_key>",
    "<api-key>",
})


def is_secret_key(key: str) -> bool:
    upper = key.upper()
    return any(marker in upper for marker in SECRET_MARKERS)


def is_placeholder_secret(value: str) -> bool:
    """Return True when a secret value is empty or an unmodified template placeholder."""
    clean = (value or "").strip()
    if not clean:
        return True
    lower = clean.lower()
    if lower in _PLACEHOLDER_SECRET_EXACT:
        return True
    return lower.endswith(("-xxx", "_xxx"))


def _is_non_secret_placeholder(key: str, value: str) -> bool:
    """Exclude template placeholders and local non-secret defaults such as OLLAMA_API_KEY=ollama."""
    if is_placeholder_secret(value):
        return True
    return key.upper() == "OLLAMA_API_KEY" and (value or "").strip().lower() == "ollama"


def _is_valid_keychain_ref(raw_value: str) -> bool:
    """Return True only when ``raw_value`` matches a strictly valid ``keychain:<KEY>`` ref."""
    if not secret_vault.is_keychain_ref(raw_value):
        return False
    try:
        return secret_vault.parse_keychain_ref(raw_value) is not None
    except ValueError:
        return False


def _read_example_text(filename: str) -> str:
    resource = importlib.resources.files("subtitle_translation").joinpath("examples").joinpath(filename)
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
    secret_sources: dict[str, str] = {}
    plaintext_secret_keys: list[str] = []
    for key in (*defaults.keys(), *custom_keys):
        if not is_secret_key(key):
            continue
        raw_file_val = file_values.get(key, "")
        if _is_valid_keychain_ref(raw_file_val):
            secret_sources[key] = "keychain"
        elif _is_non_secret_placeholder(key, raw_file_val):
            secret_sources[key] = "empty"
        else:
            secret_sources[key] = "plaintext"
            plaintext_secret_keys.append(key)

    vstatus = secret_vault.vault_status()
    return {
        "path": str(env_path),
        "exists": exists,
        "groups": groups,
        "values": values,
        "file_values": file_values,
        "missing_keys": missing_keys,
        "raw_text": raw_text,
        "secret_sources": secret_sources,
        "plaintext_secret_keys": plaintext_secret_keys,
        "keychain_available": bool(vstatus.get("available")),
        "keychain_backend": str(vstatus.get("backend_label") or ""),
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

        if trimmed.lower().startswith(secret_vault.KEYCHAIN_REF_PREFIX):
            if not is_secret_key(key):
                errors.append({"key": key, "message": "keychain: 引用只能用于密钥类环境变量"})
                continue
            if not trimmed.startswith(secret_vault.KEYCHAIN_REF_PREFIX):
                errors.append({"key": key, "message": "keychain: 前缀必须为小写"})
                continue
            try:
                parsed_ref = secret_vault.parse_keychain_ref(trimmed)
                if parsed_ref is None:
                    raise ValueError("empty keychain ref")
            except ValueError:
                errors.append(
                    {
                        "key": key,
                        "message": "keychain: 引用格式无效，必须为 keychain:<KEY>（2-64 位大写字母、数字或下划线）",
                    }
                )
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
        elif key == "MFA_ENABLED":
            if trimmed.lower() not in {"auto", "0", "1", "true", "false", "yes", "no", "on", "off"}:
                errors.append({"key": key, "message": "必须是 auto / 0 / 1 或布尔值"})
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
        elif key == "AGY_EFFORT":
            if trimmed.lower() not in {"low", "medium", "high", "xhigh"}:
                errors.append({"key": key, "message": "必须留空或为 low / medium / high / xhigh"})
        elif key == "CODEX_EFFORT":
            if trimmed.lower() not in {"none", "minimal", "low", "medium", "high", "xhigh"}:
                errors.append({"key": key, "message": "必须留空或为 none / minimal / low / medium / high / xhigh"})
        elif key == "DSH_EFFORT":
            if trimmed.lower() not in {"none", "low", "medium", "high", "xhigh", "max"}:
                errors.append({"key": key, "message": "必须留空或为 none / low / high / max"})
        elif key == "HARNESS_EFFORT" and trimmed.lower() not in {"none", "minimal", "low", "medium", "high", "xhigh", "max"}:
            errors.append({"key": key, "message": "必须留空或为 none / minimal / low / medium / high / xhigh / max"})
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
    store_secrets_in_keychain: bool = False,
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
                parsed[key] = _unquote_env_value(val)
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
        existing_values = _read_env_file(env_path) if env_path.is_file() else {}
        final_updates = dict(str_updates)
        keys_to_delete: list[str] = []
        if store_secrets_in_keychain:
            has_plaintext_secret_to_store = any(
                is_secret_key(key)
                and not secret_vault.is_keychain_ref(raw_val.strip())
                and not _is_non_secret_placeholder(key, raw_val.strip())
                for key, raw_val in str_updates.items()
            )
            if not secret_vault.vault_status().get("available"):
                if has_plaintext_secret_to_store:
                    raise RuntimeError("当前环境不支持系统密钥库")
            else:
                for key, raw_val in str_updates.items():
                    if not is_secret_key(key):
                        continue
                    trimmed = raw_val.strip()
                    if secret_vault.is_keychain_ref(trimmed):
                        final_updates[key] = trimmed
                        continue
                    if not trimmed:
                        prev_val = existing_values.get(key, "")
                        if secret_vault.is_keychain_ref(prev_val):
                            try:
                                prev_ref_key = secret_vault.parse_keychain_ref(prev_val)
                            except ValueError:
                                prev_ref_key = None
                            if prev_ref_key:
                                keys_to_delete.append(prev_ref_key)
                        final_updates[key] = ""
                        continue
                    if _is_non_secret_placeholder(key, trimmed):
                        final_updates[key] = trimmed
                        continue
                    valid_key = secret_vault.validate_secret_key(key)
                    try:
                        secret_vault.set_secret(valid_key, trimmed)
                    except (OSError, subprocess.SubprocessError, RuntimeError) as exc:
                        raise RuntimeError(f"写入系统密钥库失败 ({type(exc).__name__})") from None
                    final_updates[key] = secret_vault.format_keychain_ref(valid_key)

        base_text = (
            env_path.read_text(encoding="utf-8", errors="replace")
            if env_path.is_file()
            else _read_example_text(".env.example")
        )
        merged = _merge_env_text(base_text, final_updates)
        atomic_write_text(env_path, merged)
        for ref_key in keys_to_delete:
            try:
                secret_vault.delete_secret(ref_key)
            except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as exc:
                logger.warning("Failed to delete keychain entry '%s' (%s)", ref_key, type(exc).__name__)
    else:
        raise ValueError("either updates or raw_text must be provided")
    return load_env_schema_and_values(project_dir)


def migrate_plaintext_secrets_to_keychain(project_dir: Path) -> dict[str, Any]:
    """Migrate all non-placeholder plaintext secrets in .env into the OS keychain atomically."""
    if not secret_vault.vault_status().get("available"):
        raise RuntimeError("当前环境不支持系统密钥库")

    env_path = Path(project_dir).resolve() / ".env"
    file_values = _read_env_file(env_path) if env_path.is_file() else {}
    plaintext_keys = [
        key
        for key, raw_val in file_values.items()
        if is_secret_key(key)
        and not secret_vault.is_keychain_ref(raw_val)
        and not _is_non_secret_placeholder(key, raw_val)
    ]
    if not plaintext_keys:
        return {
            "ok": True,
            "migrated_keys": [],
            "failed": {},
            "env": load_env_schema_and_values(project_dir),
        }

    migrated_keys: list[str] = []
    failed: dict[str, str] = {}
    replacements: dict[str, str] = {}
    for key in plaintext_keys:
        raw_value = file_values[key].strip()
        try:
            valid_key = secret_vault.validate_secret_key(key)
            secret_vault.set_secret(valid_key, raw_value)
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as exc:
            failed[key] = f"写入系统密钥库失败 ({type(exc).__name__})"
            continue
        migrated_keys.append(key)
        replacements[key] = secret_vault.format_keychain_ref(valid_key)

    if replacements:
        base_text = env_path.read_text(encoding="utf-8", errors="replace")
        merged = _merge_env_text(base_text, replacements)
        atomic_write_text(env_path, merged)

    return {
        "ok": len(failed) == 0,
        "migrated_keys": migrated_keys,
        "failed": failed,
        "env": load_env_schema_and_values(project_dir),
    }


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
