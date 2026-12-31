from __future__ import annotations

import os
import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .secret_vault import resolve_env_secrets


def resolve_mfa_mode(cli_value: bool | None, values: Mapping[str, str]) -> Literal["on", "off", "auto"]:
    if cli_value is not None:
        return "on" if cli_value else "off"
    value = str(values.get("MFA_ENABLED", "0")).strip().lower()
    if value in {"", "0", "false", "no", "off"}:
        return "off"
    if value in {"1", "true", "yes", "on"}:
        return "on"
    if value == "auto":
        return "auto"
    raise ValueError("MFA_ENABLED must be 0/1, auto, or a boolean value")


def resolve_mfa_enabled(cli_value: bool | None, values: Mapping[str, str]) -> bool:
    return resolve_mfa_mode(cli_value, values) != "off"


def resolve_effective_mfa(
    mode: Literal["on", "off", "auto"],
    *,
    project_dir: Path,
    env: Mapping[str, str],
    source_lang_code: str = "",
    media_path: Path | None = None,
    fast: bool = False,
) -> tuple[bool, str]:
    if mode == "off":
        return False, "MFA_ENABLED=0"
    if mode == "on":
        return True, ""
    clean_lang = str(source_lang_code or "").strip()
    if clean_lang:
        from .language_utils import iso_639_suffix

        normalized = iso_639_suffix(clean_lang, "")
        if normalized and normalized != "en":
            return False, f"source language '{normalized}' is not English"
        if not normalized and clean_lang.lower() != "en":
            return False, f"source language '{clean_lang}' is not English"
    from .mfa import MfaRuntime

    try:
        MfaRuntime.for_project(Path(project_dir), env, fast=fast)
    except (OSError, ValueError) as error:
        return False, f"MFA runtime unavailable: {error}"
    if media_path is not None and not Path(media_path).is_file():
        return False, f"MFA media not found: {media_path}"
    return True, ""


def resolve_asr_engine(values: Mapping[str, str]) -> str:
    value = str(values.get("ASR_ENGINE", "") or values.get("ASR_PROVIDER", "") or "").strip().lower()
    if not value:
        return "whisperx"
    if value in {"qwen-asr", "qwen3-asr", "qwen3_asr", "qwen"}:
        return "qwen_asr"
    if value in {"parakeet-tdt", "parakeet_tdt", "onnx-asr", "onnx_asr"}:
        return "parakeet"
    if value == "whisper":
        return "whisperx"
    if value in {"parakeet", "whisperx", "auto", "qwen_asr"}:
        return value
    raise ValueError("ASR_ENGINE must be 'parakeet', 'whisperx', 'qwen_asr', or 'auto'")


def resolve_parakeet_backend(values: Mapping[str, str]) -> str:
    value = str(values.get("PARAKEET_BACKEND", "") or "").strip().lower()
    if not value:
        return "auto"
    if value in {"onnx-asr", "onnx_asr", "native"}:
        return "onnx"
    if value in {"wsl_nemo", "nemo"}:
        return "wsl"
    if value in {"onnx", "wsl", "auto"}:
        return value
    raise ValueError("PARAKEET_BACKEND must be 'onnx', 'wsl', or 'auto'")


def resolve_mfa_backend(values: Mapping[str, str]) -> str:
    value = str(values.get("MFA_BACKEND", "") or "").strip().lower()
    if not value:
        return "native"
    if value in {"wsl_hf", "native", "auto"}:
        return value
    raise ValueError("MFA_BACKEND must be 'wsl_hf', 'native', or 'auto'")


def resolve_semantic_backend(values: Mapping[str, str]) -> str:
    value = str(values.get("SEMANTIC_BACKEND", "api")).strip().lower()
    if value in {"", "api"}:
        return "api"
    if value == "harness":
        return "harness"
    raise ValueError("SEMANTIC_BACKEND must be 'api' or 'harness'")


def resolve_harness_provider(values: Mapping[str, str]) -> str:
    value = str(values.get("HARNESS_PROVIDER", "antigravity")).strip().lower()
    return value or "antigravity"


def canonical_harness_provider(provider: str | None) -> str:
    raw = str(provider or "").strip().lower()
    if raw in {"", "antigravity", "agy"}:
        return "antigravity"
    if raw in {"codex", "openai"}:
        return "codex"
    if raw in {"deepseek", "dsh"}:
        return "deepseek"
    return raw


_HARNESS_MODEL_ENV_KEYS: dict[str, str] = {
    "antigravity": "AGY_MODEL",
    "codex": "CODEX_MODEL",
    "deepseek": "DSH_MODEL",
}

_HARNESS_EFFORT_ENV_KEYS: dict[str, str] = {
    "antigravity": "AGY_EFFORT",
    "codex": "CODEX_EFFORT",
    "deepseek": "DSH_EFFORT",
}

ALL_KNOWN_HARNESS_EFFORTS: frozenset[str] = frozenset(
    {"none", "minimal", "low", "medium", "high", "xhigh", "max"}
)

_COMPATIBLE_EFFORTS_BY_PROVIDER: dict[str, frozenset[str]] = {
    "antigravity": frozenset({"low", "medium", "high", "xhigh"}),
    "codex": frozenset({"none", "minimal", "low", "medium", "high", "xhigh"}),
    "deepseek": frozenset({"none", "low", "medium", "high", "xhigh", "max"}),
}

_INCOMPATIBLE_LEGACY_MODEL_PREFIXES: dict[str, tuple[str, ...]] = {
    "antigravity": ("deepseek-", "gpt-", "codex-", "o1", "o3", "o4"),
    "deepseek": ("gemini-", "claude-", "gpt-", "codex-", "o1", "o3", "o4"),
    "codex": ("deepseek-", "gemini-", "claude-"),
}


def harness_model_env_key(provider: str | None) -> str:
    """Return the provider-scoped .env model key (AGY_MODEL / CODEX_MODEL / DSH_MODEL)."""
    return _HARNESS_MODEL_ENV_KEYS.get(canonical_harness_provider(provider), "HARNESS_MODEL")


def harness_effort_env_key(provider: str | None) -> str:
    """Return the provider-scoped .env effort key (AGY_EFFORT / CODEX_EFFORT / DSH_EFFORT)."""
    return _HARNESS_EFFORT_ENV_KEYS.get(canonical_harness_provider(provider), "HARNESS_EFFORT")


def is_legacy_harness_model_compatible(model: str, provider: str | None) -> bool:
    """Return False when a shared legacy HARNESS_MODEL obviously belongs to a different CLI vendor."""
    clean = str(model or "").strip().lower()
    if not clean:
        return True
    canonical = canonical_harness_provider(provider)
    blocked = _INCOMPATIBLE_LEGACY_MODEL_PREFIXES.get(canonical, ())
    return not any(clean.startswith(prefix) for prefix in blocked)


def is_legacy_harness_effort_compatible(effort: str, provider: str | None) -> bool:
    """Return False when a shared legacy HARNESS_EFFORT belongs only to another CLI vendor."""
    clean = str(effort or "").strip().lower()
    if not clean:
        return True
    canonical = canonical_harness_provider(provider)
    allowed = _COMPATIBLE_EFFORTS_BY_PROVIDER.get(canonical)
    return True if allowed is None else (clean in allowed)


def resolve_harness_model(values: Mapping[str, str], provider: str | None = None) -> str:
    """Resolve the model slug for one Harness provider without cross-provider leakage.

    Lookup priority:
    1. Provider-scoped key (``AGY_MODEL`` / ``CODEX_MODEL`` / ``DSH_MODEL``)
    2. Shared legacy ``HARNESS_MODEL``, only if it does not clearly belong to another vendor.
    """
    canonical = canonical_harness_provider(provider or resolve_harness_provider(values))
    scoped_key = harness_model_env_key(canonical)
    scoped_value = str(values.get(scoped_key, "")).strip()
    if scoped_value:
        return scoped_value
    legacy_value = str(values.get("HARNESS_MODEL", "")).strip()
    if legacy_value and is_legacy_harness_model_compatible(legacy_value, canonical):
        return legacy_value
    return ""


def resolve_harness_effort(values: Mapping[str, str], provider: str | None = None) -> str:
    """Resolve the reasoning effort for one Harness provider without cross-provider leakage.

    Lookup priority:
    1. Provider-scoped key (``AGY_EFFORT`` / ``CODEX_EFFORT`` / ``DSH_EFFORT``)
    2. Shared legacy ``HARNESS_EFFORT``, only if compatible with this provider.
    """
    canonical = canonical_harness_provider(provider or resolve_harness_provider(values))
    scoped_key = harness_effort_env_key(canonical)
    scoped_value = str(values.get(scoped_key, "")).strip().lower()
    if scoped_value:
        return scoped_value
    legacy_value = str(values.get("HARNESS_EFFORT", "")).strip().lower()
    if legacy_value and is_legacy_harness_effort_compatible(legacy_value, canonical):
        return legacy_value
    return ""


def resolve_positive_int(values: Mapping[str, str], key: str, default: int) -> int:
    raw = str(values.get(key, "")).strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
    except ValueError as error:
        raise ValueError(f"{key} must be a positive integer") from error
    if parsed <= 0:
        raise ValueError(f"{key} must be a positive integer")
    return parsed


_DOUBLE_QUOTED_UNESCAPE_RE = re.compile(r'\\(["\\])')


def _unquote_env_value(raw_value: str) -> str:
    trimmed = raw_value.strip()
    if len(trimmed) >= 2 and trimmed[0] == '"' and trimmed[-1] == '"':
        return _DOUBLE_QUOTED_UNESCAPE_RE.sub(r"\1", trimmed[1:-1])
    if len(trimmed) >= 2 and trimmed[0] == "'" and trimmed[-1] == "'":
        return trimmed[1:-1]
    return trimmed


def _read_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = _unquote_env_value(value)
        if key and key not in values:
            values[key] = value
    return values


def resolve_standard_tool_candidates(tool_name: str) -> list[Path]:
    """Return official/standard user install locations & app fallback dir when a tool is not on PATH."""
    clean = (tool_name or "").strip().lower().removesuffix(".exe")
    exe = f"{clean}.exe" if os.name == "nt" else clean
    out: list[Path] = []
    home = Path.home()
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        if clean == "deno":
            out.append(home / ".deno" / "bin" / exe)
        out.append(local_app / "Microsoft" / "WinGet" / "Links" / exe)
        out.append(home / "scoop" / "shims" / exe)
        if clean in {"ffmpeg", "ffprobe"}:
            winget_pkgs = local_app / "Microsoft" / "WinGet" / "Packages"
            if winget_pkgs.is_dir():
                for match in sorted(winget_pkgs.glob(f"Gyan.FFmpeg*/*/bin/{exe}"), reverse=True):
                    out.append(match)
        elif clean == "mpv":
            winget_pkgs = local_app / "Microsoft" / "WinGet" / "Packages"
            if winget_pkgs.is_dir():
                for match in sorted(winget_pkgs.glob(f"shinchiro.mpv*/{exe}"), reverse=True):
                    out.append(match)
            out.append(Path("C:/Program Files/mpv/mpv.exe"))
        managed = local_app / "subtitle-translation-parakeet" / "tools"
        out.append(managed / exe)
        if clean in {"ffmpeg", "ffprobe"}:
            out.append(managed / "ffmpeg" / "bin" / exe)
    else:
        if clean == "deno":
            out.append(home / ".deno" / "bin" / exe)
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        managed = (Path(xdg) if xdg else (home / ".local" / "share")) / "subtitle-translation-parakeet" / "tools"
        out.append(managed / exe)
    return out


@dataclass(frozen=True)
class ProjectConfig:
    project_dir: Path
    values: dict[str, str]
    invocation_dir: Path | None = None

    @classmethod
    def load(
        cls,
        project_dir: str | Path | None = None,
        invocation_dir: str | Path | None = None,
    ) -> ProjectConfig:
        invocation_root = Path(invocation_dir or os.getcwd()).expanduser().resolve()
        configured_root = os.environ.get("SUBTITLE_TRANSLATION_PROJECT_DIR", "").strip()
        root = Path(project_dir or configured_root or invocation_root).expanduser().resolve()
        values = _read_env_file(root / ".env")
        values.update({key: value for key, value in os.environ.items()})
        values = resolve_env_secrets(values)
        return cls(root, values, invocation_root)

    @property
    def output_dir(self) -> Path:
        return self.invocation_dir or self.project_dir

    def get(self, key: str, default: str = "") -> str:
        return self.values.get(key, default)

    def flag(self, key: str, default: bool = False) -> bool:
        value = self.get(key, "").strip().lower()
        if not value:
            return default
        if value in {"1", "true", "yes", "on"}:
            return True
        if value in {"0", "false", "no", "off"}:
            return False
        return default

    def path(self, key: str, default: str = "") -> Path | None:
        value = self.get(key, default).strip()
        if not value:
            return None
        return Path(value).expanduser()

    def resolve_tool(self, env_key: str, default: str) -> str | None:
        configured = self.get(env_key, "").strip()
        candidate = configured or default
        cand_path = Path(candidate).expanduser()
        if cand_path.is_file():
            return str(cand_path.resolve())
        if configured and cand_path.is_dir():
            exe_name = f"{default}.exe" if os.name == "nt" and not default.lower().endswith(".exe") else default
            for sub in (cand_path / exe_name, cand_path / "bin" / exe_name):
                if sub.is_file():
                    return str(sub.resolve())
        found = shutil.which(candidate)
        if found:
            return found
        if not configured:
            for fallback in resolve_standard_tool_candidates(default):
                if fallback.is_file():
                    return str(fallback.resolve())
        return None
