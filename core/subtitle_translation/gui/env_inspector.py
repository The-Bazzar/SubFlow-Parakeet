"""Runtime environment, GPU, ASR, MFA, and AI Harness diagnostics for the GUI."""

from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import shutil
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from ..artifacts import read_json_object
from ..config import (
    ProjectConfig,
    resolve_asr_engine,
    resolve_harness_effort,
    resolve_harness_model,
    resolve_harness_provider,
    resolve_mfa_backend,
    resolve_mfa_mode,
    resolve_positive_int,
    resolve_semantic_backend,
)
from ..facade_compat import resolve_module_compat
from ..process import capture_command
from ..secret_vault import is_keychain_ref, resolve_secret_value
from .config_files import list_config_files
from .env_schema import _read_example_text, is_placeholder_secret

_CONFIG_API_MODULE = "subtitle_translation.gui.config_api"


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


_ORIG_PROBE_BINARY_VERSION = _probe_binary_version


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
    probe_bin = resolve_module_compat(
        _CONFIG_API_MODULE,
        "_probe_binary_version",
        _probe_binary_version,
        _ORIG_PROBE_BINARY_VERSION,
    )

    ffmpeg_path = config.resolve_tool("FFMPEG_PATH_WIN" if is_win else "FFMPEG_PATH_LINUX", "ffmpeg")
    ffprobe_path = _resolve_ffprobe(ffmpeg_path)
    ytdlp_path = config.resolve_tool("YTDLP_PATH_WIN" if is_win else "YTDLP_PATH_LINUX", "yt-dlp")
    mpv_path = config.resolve_tool("MPV_PATH_WIN" if is_win else "MPV_PATH_LINUX", "mpv")

    whisperx_installed = importlib.util.find_spec("whisperx") is not None
    torch_installed = importlib.util.find_spec("torch") is not None

    mfa_mode = "off"
    mfa_enabled = False
    mfa_backend = "native"
    mfa_config_error = None
    try:
        mfa_mode = resolve_mfa_mode(None, config.values)
        mfa_enabled = mfa_mode != "off"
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

    cookies_mode = (config.get("YTDLP_COOKIES_MODE", "auto") or "auto").strip().lower()
    cookies_browser = (config.get("YTDLP_COOKIES_BROWSER", "chrome") or "chrome").strip()
    cookies_file_custom = config.get("YTDLP_COOKIES_FILE", "").strip()
    cookies_path = (
        Path(cookies_file_custom).expanduser()
        if cookies_mode == "file" and cookies_file_custom
        else workspace_root / "cookies.txt"
    )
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
        raw_url = str(pcfg.get("url") or "").strip().lower()
        is_local_provider = any(h in raw_url for h in ("localhost", "127.0.0.1", "[::1]", ".local"))
        raw_key = str(pcfg.get("api_key") or "").strip() or (config.get(env_key, "").strip() if env_key else "")
        if is_keychain_ref(raw_key):
            raw_key, _ = resolve_secret_value(raw_key)
        has_key = bool(raw_key) if is_local_provider else (bool(raw_key) and not is_placeholder_secret(raw_key))
        api_providers.append({
            "provider": str(pname),
            "env_key": env_key,
            "default_model": str(pcfg.get("default_model") or "").strip(),
            "configured": has_key,
            "is_local": is_local_provider,
        })

    translate_provider = (config.get("TRANSLATE_PROVIDER", "deepseek") or "deepseek").strip().lower()
    active_provider_entry = next(
        (item for item in api_providers if item["provider"].lower() == translate_provider),
        None,
    )
    active_api_env_key = str(active_provider_entry["env_key"]) if active_provider_entry else ""
    api_key_configured = bool(active_provider_entry and active_provider_entry["configured"])
    any_cloud_api_key_configured = any(
        bool(item["configured"]) and not bool(item["is_local"]) for item in api_providers
    )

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
            "mode": mfa_mode,
            "optional": mfa_mode == "auto",
            "backend": mfa_backend,
            "config_error": mfa_config_error,
            "manifest_path": str(mfa_manifest_path),
            "manifest_exists": mfa_manifest_path.is_file(),
            "ready": False,
            "detail": None,
            "runtime_mode": None,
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
            "model": resolve_harness_model(config.values, harness_provider),
            "effort": resolve_harness_effort(config.values, harness_provider),
            "timeout": harness_timeout,
            "max_concurrency": harness_max_concurrency,
            "agy": {"ok": False, "path": None, "version": None, "detail": "探测中…"},
            "active_cli": {"ok": False, "path": None, "version": None, "detail": "探测中…"},
            "config_error": harness_config_error,
            "probing": True,
        },
        "cookies": {
            "mode": cookies_mode,
            "browser": cookies_browser,
            "file": cookies_file_custom,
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
            "translate_provider": translate_provider,
            "active_api_env_key": active_api_env_key,
            "api_key_configured": api_key_configured,
            "any_cloud_api_key_configured": any_cloud_api_key_configured,
            "mfa_enabled": mfa_enabled,
            "mfa_mode": mfa_mode,
            "proofread": config.flag("PROOFREAD", True),
            "split_enabled": config.flag("SPLIT_ENABLED", True),
            "embedding_enabled": config.flag("EMBEDDING_ENABLED"),
            "skip_burn": config.flag("PIPELINE_SKIP_BURN", False),
            "dry_run": config.flag("DRY_RUN"),
            "force_rebuild": config.flag("FORCE_REBUILD"),
            "log_level": config.get("LOG_LEVEL", "INFO"),
        },
    }

    def _probe_tools() -> tuple[str, dict[str, Any]]:
        specs = (
            ("ffmpeg", ffmpeg_path, ["-version"]),
            ("ffprobe", ffprobe_path, ["-version"]),
            ("yt_dlp", ytdlp_path, ["--version"]),
            ("mpv", mpv_path, ["--version"]),
        )
        out: dict[str, Any] = {}
        with ThreadPoolExecutor(max_workers=4, thread_name_prefix="env-tool") as tpool:
            futs = {tpool.submit(probe_bin, p, args): name for name, p, args in specs}
            for fut in as_completed(futs):
                name = futs[fut]
                try:
                    out[name] = fut.result()
                except (OSError, ValueError, RuntimeError) as exc:
                    out[name] = {"ok": False, "path": None, "version": None, "detail": str(exc)}
        return "tools", out

    def _probe_gpu() -> tuple[str, dict[str, Any]]:
        nvidia_bin = shutil.which("nvidia-smi")
        nvenc_ok = False
        gpu_info = probe_bin(nvidia_bin, ["-L"]) if nvidia_bin else {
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
            "mode": mfa_mode,
            "optional": mfa_mode == "auto",
            "backend": mfa_backend,
            "config_error": mfa_config_error,
            "manifest_path": str(mfa_manifest_path),
            "manifest_exists": mfa_manifest_path.is_file(),
            "ready": False,
            "detail": None,
            "runtime_mode": None,
            "profile": None,
            "use_g2p": False,
            "num_jobs": 1,
            "version": None,
        }
        try:
            from ..mfa import MFA_WSL_HF_PROFILE, MfaRuntime

            runtime = MfaRuntime.for_project(project_root, config.values, fast=True)
            mfa_status["ready"] = True
            mfa_status["profile"] = getattr(runtime, "profile", None)
            mfa_status["version"] = getattr(runtime, "version", None)
            mfa_status["use_g2p"] = bool(getattr(runtime, "use_g2p", False))
            mfa_status["num_jobs"] = int(getattr(runtime, "num_jobs", 1))
            if getattr(runtime, "profile", "") == MFA_WSL_HF_PROFILE:
                mfa_status["runtime_mode"] = "wsl_hf (G2P)"
                mfa_status["distribution"] = getattr(runtime, "distribution", "Ubuntu")
            elif getattr(runtime, "transport", "native") == "wsl":
                mfa_status["runtime_mode"] = "wsl"
                mfa_status["distribution"] = getattr(runtime, "distribution", "")
            else:
                mfa_status["runtime_mode"] = "native"
        except Exception as error:
            if mfa_mode == "auto":
                mfa_status["detail"] = f"可选（auto 模式）：未检测到 MFA 运行时，将自动回退原生词级轴（{error}）"
            else:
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
            probe_bin(agy_path, ["--version"])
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
                probe_bin(codex_path, ["--version"])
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
                probe_bin(dsh_path, ["--version"])
                if dsh_path
                else {"ok": False, "path": None, "version": None, "detail": dsh_err or "未找到 dsh CLI"}
            )

        return "harness", {
            "enabled": semantic_backend == "harness",
            "backend": semantic_backend,
            "provider": harness_provider,
            "model": resolve_harness_model(config.values, harness_provider),
            "effort": resolve_harness_effort(config.values, harness_provider),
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
                with contextlib.suppress(Exception):
                    on_partial(dict(result))

    return result
