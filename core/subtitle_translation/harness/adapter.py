"""Vendor-neutral AI Harness adapter protocol and environment sanitization."""

from __future__ import annotations

import json
import os
import shutil
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from .. import secret_vault
from ..artifacts import atomic_write_json, read_json_object
from ..config import ProjectConfig, canonical_harness_provider

HARNESS_WHOLE_VERSION = "harness-whole-v1"
HARNESS_SPLIT_VERSION = "harness-split-v1"
HARNESS_REVIEW_POLICY = "harness-source-review-v1"
SESSION_STATE_RELPATH = Path("work") / "session_state.json"
DEFAULT_HARNESS_STALL_TIMEOUT = 360
DEFAULT_HARNESS_HEARTBEAT_SECONDS = 30.0

SENSITIVE_ENV_KEYS = frozenset(
    {
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
        "CODEX_ACCESS_TOKEN",
        "DEEPSEEK_API_KEY",
        "GEMINI_API_KEY",
        "OPENROUTER_API_KEY",
        "ANTHROPIC_API_KEY",
        "OLLAMA_API_KEY",
        "TAVILY_API_KEY",
        "EXA_API_KEY",
        "HF_TOKEN",
        "HUGGING_FACE_HUB_TOKEN",
    }
)

_PLACEHOLDER_SECRET_VALUES = frozenset(
    {
        "",
        "xxx",
        "sk-xxx",
        "sk-or-v1-xxx",
        "tvly-xxx",
        "ollama",
        "your_api_key_here",
        "changeme",
    }
)


def is_placeholder_api_key(value: str | None) -> bool:
    """Return True when an API key value is empty or an example template placeholder."""
    cleaned = (value or "").strip()
    if cleaned.lower() in _PLACEHOLDER_SECRET_VALUES:
        return True
    return cleaned.lower().endswith("-xxx")


def resolve_config_secret(config: ProjectConfig, key: str) -> str:
    """Read a credential key from ``config.values`` without raw ``os.environ`` fallback leaks."""
    source = config.values if key in config.values else os.environ
    raw = str(source.get(key, "") or "").strip()
    if not raw:
        return ""
    if secret_vault.is_keychain_ref(raw):
        resolved, _ = secret_vault.resolve_secret_value(raw)
        return resolved.strip()
    return raw


def normalize_cli_command(executable: str) -> list[str]:
    """Wrap Windows .ps1 shims safely or prefer sibling .cmd/.exe wrappers for subprocess."""
    stem, suffix = os.path.splitext(executable)
    if os.name == "nt" and suffix.lower() == ".ps1":
        for ext in (".cmd", ".exe", ".bat"):
            sibling = f"{stem}{ext}"
            if os.path.isfile(sibling):
                return [os.path.realpath(sibling)]
        pwsh = shutil.which("pwsh") or shutil.which("powershell") or "pwsh"
        return [pwsh, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", executable]
    return [executable]


def sanitized_subprocess_env(
    base_env: Mapping[str, str] | None = None,
    *,
    preserve_keys: Sequence[str] = (),
) -> dict[str, str]:
    """Return a subprocess environment with unrelated or placeholder API keys stripped."""
    merged = dict(os.environ)
    if base_env is not None:
        merged.update(base_env)
    source = os.environ if base_env is None else merged
    preserved = {key.upper() for key in preserve_keys}
    cleaned: dict[str, str] = {}
    for key, value in source.items():
        upper = key.upper()
        is_secret = upper in SENSITIVE_ENV_KEYS or upper.endswith("_API_KEY")
        if is_secret and (upper not in preserved or is_placeholder_api_key(value)):
            continue
        cleaned[key] = value
    return cleaned


@dataclass(frozen=True)
class HarnessRuntimeInfo:
    provider: str
    executable: str
    version: str
    model: str = ""
    effort: str = ""


@dataclass(frozen=True)
class HarnessRunResult:
    exit_code: int
    conversation_id: str = ""
    final_response: str = ""
    denied_actions: list[dict[str, Any]] = field(default_factory=list)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    duration_seconds: float = 0.0
    stderr_tail: str = ""
    timed_out: bool = False
    stalled: bool = False


def resolve_harness_stall_timeout(config: ProjectConfig) -> float | None:
    """Resolve idle-stall watchdog threshold in seconds (0 disables the watchdog)."""
    raw = config.get("HARNESS_STALL_TIMEOUT", "").strip()
    if not raw:
        return float(DEFAULT_HARNESS_STALL_TIMEOUT)
    try:
        parsed = int(raw)
    except ValueError as error:
        raise ValueError("HARNESS_STALL_TIMEOUT must be a non-negative integer") from error
    if parsed < 0:
        raise ValueError("HARNESS_STALL_TIMEOUT must be a non-negative integer")
    return None if parsed == 0 else float(parsed)


def format_elapsed_brief(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return f"{sec}s"
    mins, rem = divmod(sec, 60)
    return f"{mins}m{rem:02d}s"


def save_harness_session_state(
    job_dir: Path,
    *,
    provider: str,
    conversation_id: str,
    model: str = "",
) -> None:
    """Persist the active CLI conversation/session ID so interrupted Phase 1 runs can resume."""
    clean_id = str(conversation_id or "").strip()
    if not clean_id or clean_id == "stateless-repair":
        return
    target = Path(job_dir) / SESSION_STATE_RELPATH
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(
            target,
            {
                "provider": canonical_harness_provider(provider),
                "conversation_id": clean_id,
                "model": str(model or "").strip(),
                "updated_at": round(time.time(), 3),
            },
        )
    except OSError:
        pass


def load_harness_session_state(job_dir: Path) -> dict[str, str] | None:
    """Load the persisted CLI session checkpoint (or recover it from stream JSONL logs)."""
    job_root = Path(job_dir)
    target = job_root / SESSION_STATE_RELPATH
    if target.is_file():
        try:
            payload = read_json_object(target)
            prov = canonical_harness_provider(str(payload.get("provider") or ""))
            cid = str(payload.get("conversation_id") or "").strip()
            if prov and cid and cid != "stateless-repair":
                return {
                    "provider": prov,
                    "conversation_id": cid,
                    "model": str(payload.get("model") or "").strip(),
                }
        except (OSError, ValueError):
            pass

    # Backward-compatible recovery for jobs interrupted before session_state.json existed
    stream_patterns = (
        ("antigravity", "agy_stream_*.jsonl", ("conversation_id",)),
        ("codex", "codex_stream_*.jsonl", ("thread_id",)),
        ("deepseek", "dsh_stream_*.jsonl", ("sessionId", "session_id")),
    )
    for prov, pattern, keys in stream_patterns:
        files = sorted(job_root.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
        for stream_file in files:
            try:
                with stream_file.open("r", encoding="utf-8", errors="replace") as handle:
                    for idx, raw_line in enumerate(handle):
                        if idx > 80:
                            break
                        line = raw_line.strip()
                        if not line.startswith("{"):
                            continue
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(obj, dict):
                            continue
                        sources = [obj]
                        for nested in ("step_update", "data", "result", "init"):
                            if isinstance(obj.get(nested), dict):
                                sources.append(obj[nested])
                        for src in sources:
                            for key in keys:
                                val = src.get(key)
                                if isinstance(val, str) and val.strip():
                                    return {"provider": prov, "conversation_id": val.strip(), "model": ""}
            except OSError:
                continue
    return None


class HarnessAdapter(Protocol):
    provider: str

    def preflight(self, config: ProjectConfig) -> HarnessRuntimeInfo:
        """Verify executable and authentication before starting semantic work."""
        ...

    def identity(self, config: ProjectConfig, runtime: HarnessRuntimeInfo | None = None) -> dict[str, Any]:
        """Return a stable, secret-free cache identity for this harness configuration."""
        ...

    def run_job(
        self,
        job_dir: Path,
        prompt: str,
        config: ProjectConfig,
        *,
        resume_conversation_id: str | None = None,
        timeout_seconds: float = 1800.0,
        admission_guard: Callable[[], None] | None = None,
    ) -> HarnessRunResult:
        """Execute a headless harness session inside job_dir."""
        ...
