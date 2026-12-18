"""Parakeet TDT ASR router, native Windows `onnx-asr` runner, WSL NeMo fallback, and persistent servers."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .artifacts import atomic_write_json
from .parakeet_wsl_worker import PARAKEET_V2_MODEL, PARAKEET_V3_MODEL
from .process import capture_command, run_command, terminate_process_tree
from .project_logging import log


DEFAULT_WSL_DISTRO = "Ubuntu"
DEFAULT_PARAKEET_WSL_PYTHON = ""
DEFAULT_MAX_CHUNK_SECONDS = 42.0
DEFAULT_WINDOW_TARGET_SECONDS = 25.0

ONNX_PARAKEET_V2_MODEL = "nemo-parakeet-tdt-0.6b-v2"
ONNX_PARAKEET_V3_MODEL = "nemo-parakeet-tdt-0.6b-v3"

PARAKEET_V2_LANGUAGES = frozenset({"en"})
PARAKEET_V3_LANGUAGES = frozenset({
    "bg", "hr", "cs", "da", "nl", "en", "et", "fi", "fr", "de",
    "el", "hu", "it", "lv", "lt", "mt", "pl", "pt", "ro", "sk",
    "sl", "es", "sv", "ru", "uk",
})

_DRIVE_PATH_RE = re.compile(r"^([A-Za-z]):[\\/](.*)$")


@dataclass(frozen=True)
class ParakeetSettings:
    engine: str = "parakeet"  # parakeet | whisperx | auto | qwen_asr
    backend: str = "auto"  # onnx | wsl | auto
    model_selection: str = "auto"  # auto | v2 | v3
    fallback_whisperx: bool = True
    wsl_distro: str = DEFAULT_WSL_DISTRO
    wsl_python: str = DEFAULT_PARAKEET_WSL_PYTHON
    max_chunk_seconds: float = DEFAULT_MAX_CHUNK_SECONDS
    window_target_seconds: float = DEFAULT_WINDOW_TARGET_SECONDS
    quantization: str = ""
    offline: bool = False
    device: str = "auto"  # auto | cuda | cpu
    hf_token: str = ""


@dataclass(frozen=True)
class AsrPlan:
    engine: str  # "parakeet", "whisperx", or "qwen_asr"
    model: str  # e.g. "nvidia/parakeet-tdt-0.6b-v2", Qwen model, or Whisper model name
    language: str
    fallback_reason: str = ""


def _parse_bool(values: Mapping[str, str], key: str, default: bool) -> bool:
    raw = str(values.get(key, "") or "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"{key} must be 0/1 or a boolean value")


def onnx_parakeet_model_name(model_id: str) -> str:
    """Convert HuggingFace/short Parakeet model IDs to onnx-asr model names."""
    raw = str(model_id or "").strip()
    lowered = raw.lower()
    if lowered in {PARAKEET_V2_MODEL, "parakeet-tdt-0.6b-v2", "parakeet-v2", "v2", ONNX_PARAKEET_V2_MODEL}:
        return ONNX_PARAKEET_V2_MODEL
    if lowered in {PARAKEET_V3_MODEL, "parakeet-tdt-0.6b-v3", "parakeet-v3", "v3", ONNX_PARAKEET_V3_MODEL}:
        return ONNX_PARAKEET_V3_MODEL
    return raw or ONNX_PARAKEET_V2_MODEL


def parakeet_settings_from_env(values: Mapping[str, str] | None = None) -> ParakeetSettings:
    env = dict(os.environ if values is None else values)
    raw_engine = str(env.get("ASR_ENGINE", "") or env.get("ASR_PROVIDER", "") or "").strip().lower()
    if raw_engine in {"qwen-asr", "qwen3-asr", "qwen3_asr", "qwen"}:
        raw_engine = "qwen_asr"
    elif raw_engine in {"parakeet-tdt", "parakeet_tdt", "onnx-asr", "onnx_asr"}:
        raw_engine = "parakeet"
    elif raw_engine == "whisper":
        raw_engine = "whisperx"
    engine = raw_engine or "whisperx"
    if engine not in {"parakeet", "whisperx", "auto", "qwen_asr"}:
        raise ValueError("ASR_ENGINE must be 'parakeet', 'whisperx', 'qwen_asr', or 'auto'")

    raw_backend = str(env.get("PARAKEET_BACKEND", "") or "").strip().lower()
    if raw_backend in {"onnx-asr", "onnx_asr", "native"}:
        raw_backend = "onnx"
    elif raw_backend in {"wsl_nemo", "nemo"}:
        raw_backend = "wsl"
    backend = raw_backend or "auto"
    if backend not in {"onnx", "wsl", "auto"}:
        raise ValueError("PARAKEET_BACKEND must be 'onnx', 'wsl', or 'auto'")

    model_sel = str(env.get("PARAKEET_MODEL", "auto") or "auto").strip().lower()
    if model_sel in {PARAKEET_V2_MODEL, ONNX_PARAKEET_V2_MODEL, "parakeet-tdt-0.6b-v2", "parakeet-v2"}:
        model_sel = "v2"
    elif model_sel in {PARAKEET_V3_MODEL, ONNX_PARAKEET_V3_MODEL, "parakeet-tdt-0.6b-v3", "parakeet-v3"}:
        model_sel = "v3"
    if model_sel not in {"auto", "v2", "v3"}:
        raise ValueError("PARAKEET_MODEL must be 'auto', 'v2', or 'v3'")

    fallback = _parse_bool(env, "ASR_FALLBACK_WHISPERX", True)
    offline = _parse_bool(env, "PARAKEET_OFFLINE", False)
    distro = str(env.get("PARAKEET_WSL_DISTRO", DEFAULT_WSL_DISTRO) or DEFAULT_WSL_DISTRO).strip()
    wsl_python = str(
        env.get("PARAKEET_WSL_PYTHON", DEFAULT_PARAKEET_WSL_PYTHON) or DEFAULT_PARAKEET_WSL_PYTHON
    ).strip()

    raw_chunk = str(
        env.get("ASR_WINDOW_MAX_SECONDS", "")
        or env.get("PARAKEET_MAX_CHUNK_SECONDS", "")
        or str(DEFAULT_MAX_CHUNK_SECONDS)
    ).strip()
    try:
        max_chunk = float(raw_chunk) if raw_chunk else DEFAULT_MAX_CHUNK_SECONDS
    except ValueError as exc:
        raise ValueError("PARAKEET_MAX_CHUNK_SECONDS must be a number between 10 and 60") from exc
    if not 10.0 <= max_chunk <= 60.0:
        raise ValueError("PARAKEET_MAX_CHUNK_SECONDS must be between 10 and 60")

    raw_target = str(env.get("ASR_WINDOW_TARGET_SECONDS", "") or "").strip()
    if raw_target:
        try:
            target_seconds = float(raw_target)
        except ValueError as exc:
            raise ValueError("ASR_WINDOW_TARGET_SECONDS must be a positive number") from exc
        if not 5.0 <= target_seconds <= max_chunk:
            raise ValueError("ASR_WINDOW_TARGET_SECONDS must be between 5 and PARAKEET_MAX_CHUNK_SECONDS")
    else:
        target_seconds = min(DEFAULT_WINDOW_TARGET_SECONDS, max_chunk)

    quantization = str(env.get("PARAKEET_QUANTIZATION", "") or "").strip()
    raw_device = str(env.get("ASR_DEVICE", "") or env.get("WHISPER_DEVICE", "") or "").strip().lower()
    device = raw_device if raw_device in {"cuda", "cpu"} else "auto"
    hf_token = str(env.get("HF_TOKEN", "") or env.get("HUGGING_FACE_HUB_TOKEN", "") or "").strip()
    return ParakeetSettings(
        engine=engine,
        backend=backend,
        model_selection=model_sel,
        fallback_whisperx=fallback,
        wsl_distro=distro,
        wsl_python=wsl_python,
        max_chunk_seconds=max_chunk,
        window_target_seconds=target_seconds,
        quantization=quantization,
        offline=offline,
        device=device,
        hf_token=hf_token,
    )


def resolve_parakeet_model_for_language(model_selection: str, language: str) -> str | None:
    """Return the HuggingFace Parakeet model ID for ``language``, or None if unsupported."""
    lang = (language or "en").strip().lower().split("-")[0].split("_")[0] or "en"
    if model_selection == "v2":
        return PARAKEET_V2_MODEL if lang in PARAKEET_V2_LANGUAGES else None
    if model_selection == "v3":
        return PARAKEET_V3_MODEL if lang in PARAKEET_V3_LANGUAGES else None
    if model_selection == "auto":
        if lang in PARAKEET_V2_LANGUAGES:
            return PARAKEET_V2_MODEL
        if lang in PARAKEET_V3_LANGUAGES:
            return PARAKEET_V3_MODEL
        return None
    raise ValueError(f"unsupported PARAKEET_MODEL: {model_selection!r}")


def resolve_parakeet_backend(
    settings: ParakeetSettings,
    project_dir: Path | str | None = None,
) -> str:
    """Resolve effective Parakeet execution backend ('onnx' or 'wsl')."""
    if settings.backend == "onnx":
        return "onnx"
    if settings.backend == "wsl":
        return "wsl"
    # Auto: prefer lightweight native Windows onnx-asr when installed/registered.
    from .asr.runtime import default_runtime_root, in_process_package_available, load_managed_provider_runtime

    try:
        if load_managed_provider_runtime(project_dir, "parakeet") is not None:
            return "onnx"
    except ValueError:
        pass
    if in_process_package_available("parakeet"):
        return "onnx"
    default_python = default_runtime_root() / "asr-parakeet" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if default_python.is_file():
        return "onnx"
    return "wsl"


def resolve_asr_plan(
    values: Mapping[str, str],
    source_language: str,
    *,
    whisper_model: str = "",
    parakeet_available: bool | None = None,
) -> AsrPlan:
    """Decide whether to run Parakeet, Qwen3-ASR, or WhisperX (with optional auto-fallback)."""
    settings = parakeet_settings_from_env(values)
    lang = (source_language or "en").strip().lower().split("-")[0].split("_")[0] or "en"
    resolved_whisper = whisper_model or str(values.get("WHISPER_MODEL", "large-v3-turbo") or "large-v3-turbo").strip()

    if settings.engine == "whisperx":
        return AsrPlan(engine="whisperx", model=resolved_whisper, language=lang)

    if settings.engine == "qwen_asr":
        qwen_model = str(values.get("QWEN_ASR_MODEL", "") or values.get("ASR_MODEL", "") or "Qwen/Qwen3-ASR-1.7B").strip()
        return AsrPlan(engine="qwen_asr", model=qwen_model, language=lang)

    model_id = resolve_parakeet_model_for_language(settings.model_selection, lang)
    if model_id is None:
        reason = f"Parakeet ({settings.model_selection}) does not support language '{lang}'"
        if settings.engine == "auto" or settings.fallback_whisperx:
            return AsrPlan(
                engine="whisperx",
                model=resolved_whisper,
                language=lang,
                fallback_reason=reason,
            )
        raise ValueError(f"{reason}; set ASR_FALLBACK_WHISPERX=1 or ASR_ENGINE=whisperx")

    if parakeet_available is False:
        reason = "Parakeet runtime is unavailable"
        if settings.engine == "auto" or settings.fallback_whisperx:
            return AsrPlan(
                engine="whisperx",
                model=resolved_whisper,
                language=lang,
                fallback_reason=reason,
            )
        raise ValueError(f"{reason}; run 'subtitle-translation setup-asr parakeet' or check WSL '{settings.wsl_distro}'")

    return AsrPlan(engine="parakeet", model=model_id, language=lang)


def wsl_executable() -> str | None:
    if os.name != "nt":
        return None
    return shutil.which("wsl.exe") or shutil.which("wsl")


def windows_to_wsl_path(path: str | Path, *, distro: str = DEFAULT_WSL_DISTRO) -> str:
    """Translate a Windows path to a WSL Linux path (fast-path for drive letters)."""
    if os.name != "nt":
        return str(Path(path).resolve())
    resolved = str(Path(path).resolve())
    match = _DRIVE_PATH_RE.match(resolved)
    if match:
        drive = match.group(1).lower()
        rest = match.group(2).replace("\\", "/")
        return f"/mnt/{drive}/{rest}"
    wsl_bin = wsl_executable()
    if not wsl_bin:
        raise ValueError("wsl.exe not found; cannot map Windows path into WSL")
    result = capture_command([wsl_bin, "--distribution", distro, "--exec", "/usr/bin/wslpath", "-a", "-u", resolved], timeout=20)
    mapped = result.stdout.strip()
    if result.returncode != 0 or not mapped.startswith("/"):
        raise ValueError(f"failed to map path into WSL ({distro}): {resolved}")
    return mapped


def worker_script_path() -> Path:
    return Path(__file__).with_name("parakeet_wsl_worker.py").resolve()


def build_wsl_worker_command(
    settings: ParakeetSettings,
    worker_args: list[str],
) -> list[str]:
    worker = worker_script_path()
    if os.name != "nt":
        return [settings.wsl_python, str(worker), *worker_args]
    wsl_bin = wsl_executable()
    if not wsl_bin:
        raise FileNotFoundError("wsl.exe not found on PATH")
    env_args = [
        "/usr/bin/env",
        "-u", "PYTHONPATH",
        "-u", "PYTHONHOME",
        "PYTHONNOUSERSITE=1",
        "PYTHONUNBUFFERED=1",
    ]
    if settings.offline:
        env_args.extend(["HF_HUB_OFFLINE=1", "TRANSFORMERS_OFFLINE=1"])
    return [
        wsl_bin,
        "--distribution",
        settings.wsl_distro,
        "--exec",
        *env_args,
        settings.wsl_python,
        windows_to_wsl_path(worker, distro=settings.wsl_distro),
        *worker_args,
    ]


def _effective_onnx_device(settings: ParakeetSettings) -> str:
    if settings.device in {"cuda", "cpu"}:
        return settings.device
    if shutil.which("nvidia-smi"):
        res = capture_command(["nvidia-smi", "-L"], timeout=5)
        if res.returncode == 0:
            return "cuda"
    return "cpu"


def _build_onnx_asr_settings(
    settings: ParakeetSettings,
    model_id: str,
    language: str,
    project_dir: Path | str | None = None,
):
    from .asr.schema import AsrSettings, HARD_WINDOW_MAX_SECONDS

    device = _effective_onnx_device(settings)
    max_s = min(float(settings.max_chunk_seconds), HARD_WINDOW_MAX_SECONDS)
    target_s = min(float(settings.window_target_seconds), max_s)
    root = str(Path(project_dir).expanduser().resolve()) if project_dir else ""
    return AsrSettings(
        provider="parakeet",
        model=onnx_parakeet_model_name(model_id),
        device=device,
        compute_type="float16" if device.startswith("cuda") else "float32",
        source_language=language,
        project_dir=root,
        parakeet_quantization=settings.quantization,
        window_target_seconds=target_s,
        window_max_seconds=max_s,
        hf_token=settings.hf_token,
    )


def _resolve_onnx_python_command(project_dir: Path | str | None) -> tuple[str, ...] | None:
    from .asr.runtime import default_runtime_root, load_managed_provider_runtime

    try:
        managed = load_managed_provider_runtime(project_dir, "parakeet")
        if managed is not None:
            return managed.python_command
    except ValueError:
        pass
    default_python = default_runtime_root() / "asr-parakeet" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if default_python.is_file():
        return (str(default_python.resolve()),)
    return None


_PROBE_CACHE_TTL_SECONDS = 60.0
_probe_cache_lock = threading.Lock()
_probe_cache: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}


def probe_parakeet_onnx(
    project_dir: Path | str | None = None,
    values: Mapping[str, str] | None = None,
    *,
    timeout: float = 10.0,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fast probe for native Windows/cross-platform onnx-asr Parakeet runtime."""
    try:
        settings = parakeet_settings_from_env(values)
    except ValueError as exc:
        return {"ok": False, "detail": str(exc), "engine": "parakeet", "backend": "onnx"}

    root_str = str(Path(project_dir).expanduser().resolve()) if project_dir else ""
    cache_key = (
        "onnx",
        root_str,
        settings.engine,
        settings.backend,
        settings.model_selection,
        settings.fallback_whisperx,
        settings.max_chunk_seconds,
        settings.quantization,
    )
    if use_cache:
        with _probe_cache_lock:
            cached = _probe_cache.get(cache_key)
            if cached is not None and (time.monotonic() - cached[0]) < _PROBE_CACHE_TTL_SECONDS:
                return dict(cached[1])

    base: dict[str, Any] = {
        "ok": False,
        "engine": settings.engine,
        "backend": "onnx",
        "model_selection": settings.model_selection,
        "fallback_whisperx": settings.fallback_whisperx,
        "distro": "Windows Native (ONNX)" if os.name == "nt" else "Native (ONNX)",
        "max_chunk_seconds": settings.max_chunk_seconds,
        "window_target_seconds": settings.window_target_seconds,
        "detail": None,
    }

    py_cmd = _resolve_onnx_python_command(project_dir)
    if py_cmd is None:
        from .asr.runtime import in_process_package_available

        if in_process_package_available("parakeet"):
            import sys

            py_cmd = (sys.executable,)
        else:
            base["detail"] = "未安装 onnx-asr 隔离环境，请运行 subtitle-translation setup-asr parakeet"
            return base

    from .asr.backends import SubprocessAsrClient

    client = SubprocessAsrClient(py_cmd)
    try:
        client.start()
        response = client.request({"op": "probe"})
        data = response.get("data") or {}
    except Exception as exc:
        base["detail"] = f"onnx-asr 探针失败: {exc}"
        return base
    finally:
        client.close()

    onnx_ver = str(data.get("onnx_asr") or "")
    ort_ver = str(data.get("onnxruntime") or "")
    cuda_ok = bool(data.get("cuda"))
    gpu_name = None
    if cuda_ok and shutil.which("nvidia-smi"):
        gpu_res = capture_command(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], timeout=4)
        if gpu_res.returncode == 0:
            names = [line.strip() for line in gpu_res.stdout.splitlines() if line.strip()]
            gpu_name = names[0] if names else None

    base.update(
        {
            "ok": bool(data.get("ok")),
            "python": py_cmd[0],
            "onnx_asr": onnx_ver,
            "onnxruntime": ort_ver,
            "providers": data.get("providers") or [],
            "cuda": cuda_ok,
            "gpu": gpu_name,
            # Legacy GUI RackPage fields populated cleanly for zero-breakage display:
            "nemo": f"onnx-asr {onnx_ver}" if onnx_ver else None,
            "silero_vad": bool(data.get("silero_vad")),
            "cached_models": data.get("cached_models") or {"v2": [], "v3": []},
        }
    )
    if not base["ok"] and not base.get("detail"):
        base["detail"] = "onnx-asr 环境未就绪"
    if use_cache and base["ok"]:
        with _probe_cache_lock:
            _probe_cache[cache_key] = (time.monotonic(), dict(base))
    return base


def probe_parakeet_wsl(
    values: Mapping[str, str] | None = None,
    *,
    timeout: float = 15.0,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Probe the configured WSL Parakeet runtime without loading model weights."""
    try:
        settings = parakeet_settings_from_env(values)
    except ValueError as exc:
        return {"ok": False, "detail": str(exc), "engine": "parakeet", "backend": "wsl"}

    cache_key = (
        "wsl",
        settings.engine,
        settings.model_selection,
        settings.wsl_distro,
        settings.wsl_python,
        settings.fallback_whisperx,
        settings.max_chunk_seconds,
    )
    if use_cache:
        with _probe_cache_lock:
            cached = _probe_cache.get(cache_key)
            if cached is not None and (time.monotonic() - cached[0]) < _PROBE_CACHE_TTL_SECONDS:
                return dict(cached[1])

    if os.name == "nt" and not wsl_executable():
        return {
            "ok": False,
            "engine": settings.engine,
            "backend": "wsl",
            "model_selection": settings.model_selection,
            "fallback_whisperx": settings.fallback_whisperx,
            "distro": settings.wsl_distro,
            "python": settings.wsl_python,
            "detail": "未找到 wsl.exe",
        }
    if not settings.wsl_python:
        return {
            "ok": False,
            "engine": settings.engine,
            "backend": "wsl",
            "model_selection": settings.model_selection,
            "fallback_whisperx": settings.fallback_whisperx,
            "distro": settings.wsl_distro,
            "python": "",
            "detail": "未配置 PARAKEET_WSL_PYTHON（默认使用原生 onnx 后端）",
        }
    try:
        cmd = build_wsl_worker_command(settings, ["--probe"])
    except Exception as exc:
        return {
            "ok": False,
            "engine": settings.engine,
            "backend": "wsl",
            "model_selection": settings.model_selection,
            "fallback_whisperx": settings.fallback_whisperx,
            "distro": settings.wsl_distro,
            "python": settings.wsl_python,
            "detail": str(exc),
        }
    result = capture_command(cmd, timeout=timeout)
    base: dict[str, Any] = {
        "ok": False,
        "engine": settings.engine,
        "backend": "wsl",
        "model_selection": settings.model_selection,
        "fallback_whisperx": settings.fallback_whisperx,
        "distro": settings.wsl_distro,
        "python": settings.wsl_python,
        "max_chunk_seconds": settings.max_chunk_seconds,
        "detail": None,
    }
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        base["detail"] = detail[-1] if detail else f"probe 退出码 {result.returncode}"
        return base
    try:
        parsed = json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as exc:
        base["detail"] = f"probe 返回无效 JSON: {exc}"
        return base
    base.update(parsed)
    if not base.get("ok") and not base.get("detail"):
        base["detail"] = parsed.get("error") or "WSL subflow-asr 缺少 NeMo/VAD 或本地模型缓存"
    if use_cache and base.get("ok"):
        with _probe_cache_lock:
            _probe_cache[cache_key] = (time.monotonic(), dict(base))
    return base


def probe_parakeet_runtime(
    project_dir: Path | str | None = None,
    values: Mapping[str, str] | None = None,
    *,
    timeout: float = 12.0,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Probe the effective Parakeet backend (native ONNX first under auto, or WSL)."""
    try:
        settings = parakeet_settings_from_env(values)
    except ValueError as exc:
        return {"ok": False, "detail": str(exc), "engine": "parakeet"}

    resolved = resolve_parakeet_backend(settings, project_dir)
    if resolved == "onnx":
        onnx_info = probe_parakeet_onnx(project_dir, values, timeout=timeout, use_cache=use_cache)
        if onnx_info.get("ok") or settings.backend == "onnx":
            return onnx_info
        wsl_info = probe_parakeet_wsl(values, timeout=timeout, use_cache=use_cache)
        return wsl_info if wsl_info.get("ok") else onnx_info
    return probe_parakeet_wsl(values, timeout=timeout, use_cache=use_cache)


def _handle_progress_stderr(line: str, label: str) -> None:
    stripped = line.strip()
    if not stripped:
        return
    if stripped.startswith("{") and '"parakeet_progress"' in stripped:
        try:
            event = json.loads(stripped)
            stage = event.get("stage")
            if stage == "vad":
                log("INFO", f"{label}: Silero VAD + RMS windowing produced {event.get('chunks', 0)} chunk(s)")
            elif stage == "asr":
                done = int(event.get("completed", 0))
                total = int(event.get("total", 0))
                if total <= 10 or done == 1 or done == total or done % 5 == 0:
                    log("INFO", f"{label}: transcribing chunk {done}/{total}")
            return
        except (ValueError, TypeError):
            pass
    log("DEBUG", f"{label}: {stripped}")


def _transcribe_wav_with_parakeet_onnx(
    wav_path: Path,
    output_json_path: Path,
    *,
    model: str,
    language: str,
    settings: ParakeetSettings,
    project_dir: Path | str | None = None,
) -> tuple[bool, str]:
    from .asr.backends.parakeet import ParakeetBackend

    asr_settings = _build_onnx_asr_settings(settings, model, language, project_dir)
    short_model = "Parakeet V2" if asr_settings.model == ONNX_PARAKEET_V2_MODEL else "Parakeet V3"
    log(
        "INFO",
        f"ASR: {short_model} ({asr_settings.model}) via native onnx-asr "
        f"[device={asr_settings.device}, window={asr_settings.window_target_seconds:g}-{asr_settings.window_max_seconds:g}s] lang={language}",
    )
    backend = None
    try:
        backend = ParakeetBackend(asr_settings)
        transcript = backend.transcribe(str(wav_path), language)
        if not transcript.get("segments"):
            return False, f"{short_model} onnx-asr produced no speech segments"
        atomic_write_json(output_json_path, transcript)
        return True, ""
    except Exception as exc:
        return False, f"{short_model} onnx-asr failed: {exc}"
    finally:
        if backend is not None:
            backend.unload()


def _transcribe_wav_with_parakeet_wsl(
    wav_path: Path,
    output_json_path: Path,
    *,
    model: str,
    language: str,
    settings: ParakeetSettings,
) -> tuple[bool, str]:
    """Run single-shot WSL Parakeet transcription via managed process execution."""
    wsl_wav = windows_to_wsl_path(wav_path, distro=settings.wsl_distro)
    wsl_out = windows_to_wsl_path(output_json_path, distro=settings.wsl_distro)
    args = [
        "--wav", wsl_wav,
        "--output", wsl_out,
        "--model", model,
        "--language", language,
        "--device", settings.device,
        "--max-chunk-seconds", str(settings.max_chunk_seconds),
    ]
    cmd = build_wsl_worker_command(settings, args)
    short_model = "Parakeet V2" if model == PARAKEET_V2_MODEL else "Parakeet V3"
    stderr_tail: list[str] = []

    def on_stderr(line: str) -> None:
        _handle_progress_stderr(line, short_model)
        if line.strip() and not line.strip().startswith('{"type":"parakeet_progress"'):
            stderr_tail.append(line.strip())
            if len(stderr_tail) > 20:
                stderr_tail.pop(0)

    log("INFO", f"ASR: {short_model} ({model}) via WSL [{settings.wsl_distro}] lang={language}")
    result = run_command(
        cmd,
        cwd=wav_path.parent,
        label=short_model,
        on_stderr_line=on_stderr,
    )
    if result.returncode != 0:
        detail = stderr_tail[-1] if stderr_tail else f"exit code {result.returncode}"
        return False, f"{short_model} WSL worker failed: {detail}"
    if not output_json_path.is_file():
        return False, f"{short_model} WSL worker did not create {output_json_path}"
    return True, ""


def transcribe_wav_with_parakeet(
    wav_path: Path,
    output_json_path: Path,
    *,
    model: str,
    language: str,
    settings: ParakeetSettings,
    project_dir: Path | str | None = None,
) -> tuple[bool, str]:
    """Run single-shot Parakeet transcription using native onnx-asr (preferred) or WSL NeMo."""
    effective_backend = resolve_parakeet_backend(settings, project_dir)
    if effective_backend == "onnx":
        ok, detail = _transcribe_wav_with_parakeet_onnx(
            wav_path,
            output_json_path,
            model=model,
            language=language,
            settings=settings,
            project_dir=project_dir,
        )
        if ok or settings.backend == "onnx":
            return ok, detail
        log("WARNING", f"Warning: {detail}; retrying Parakeet via WSL [{settings.wsl_distro}]")
    return _transcribe_wav_with_parakeet_wsl(
        wav_path,
        output_json_path,
        model=model,
        language=language,
        settings=settings,
    )


class ParakeetOnnxServer:
    """Persistent native onnx-asr Parakeet backend for batch ASR waves (loads model once)."""

    def __init__(
        self,
        settings: ParakeetSettings,
        model: str,
        *,
        project_dir: Path | str | None = None,
    ) -> None:
        self.settings = settings
        self.model = model
        self.project_dir = project_dir
        self._backend: Any = None
        self._lock = threading.Lock()

    def start(self) -> None:
        from .asr.backends.parakeet import ParakeetBackend

        asr_settings = _build_onnx_asr_settings(
            self.settings,
            self.model,
            "en" if self.model == PARAKEET_V2_MODEL else "",
            self.project_dir,
        )
        self._backend = ParakeetBackend(asr_settings)

    def transcribe(self, wav_path: str | Path, language: str) -> dict[str, Any]:
        with self._lock:
            if self._backend is None:
                raise RuntimeError("Parakeet onnx-asr server is not running")
            result = self._backend.transcribe(str(wav_path), language)
            if not result.get("segments"):
                raise RuntimeError("Parakeet onnx-asr transcription produced no speech segments")
            return result

    def close(self) -> None:
        backend = self._backend
        self._backend = None
        if backend is not None:
            backend.unload()


class ParakeetWslServer:
    """Persistent WSL Parakeet process for batch ASR waves (loads model once)."""

    def __init__(self, settings: ParakeetSettings, model: str) -> None:
        self.settings = settings
        self.model = model
        self._process: subprocess.Popen[str] | None = None
        self._stderr_lines: list[str] = []
        self._stderr_thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        cmd = build_wsl_worker_command(
            self.settings,
            [
                "--server",
                "--model", self.model,
                "--device", self.settings.device,
                "--max-chunk-seconds", str(self.settings.max_chunk_seconds),
            ],
        )
        kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if os.name == "nt":
            flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
            if os.environ.get("SUBTITLE_GUI_DESKTOP") == "1" or Path(sys.executable).name.lower() == "pythonw.exe":
                flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            kwargs["creationflags"] = flags
        self._process = subprocess.Popen(cmd, **kwargs)
        short_model = "Parakeet V2" if self.model == PARAKEET_V2_MODEL else "Parakeet V3"

        def _drain_stderr() -> None:
            assert self._process is not None and self._process.stderr is not None
            for raw_line in self._process.stderr:
                line = raw_line.rstrip("\r\n")
                _handle_progress_stderr(line, short_model)
                if line.strip() and not line.strip().startswith('{"type":"parakeet_progress"'):
                    self._stderr_lines.append(line.strip())
                    if len(self._stderr_lines) > 30:
                        self._stderr_lines.pop(0)

        self._stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
        self._stderr_thread.start()

        assert self._process.stdout is not None
        ready_line = self._process.stdout.readline()
        if not ready_line:
            rc = self._process.poll()
            tail = " | ".join(self._stderr_lines[-5:])
            self.close()
            raise RuntimeError(f"WSL Parakeet server exited during startup (rc={rc}): {tail}")
        ready = json.loads(ready_line)
        if not ready.get("ok"):
            self.close()
            raise RuntimeError(f"WSL Parakeet server failed startup: {ready}")

    def transcribe(self, wav_path: str | Path, language: str) -> dict[str, Any]:
        with self._lock:
            if self._process is None or self._process.poll() is not None:
                raise RuntimeError("WSL Parakeet server is not running")
            wsl_wav = windows_to_wsl_path(wav_path, distro=self.settings.wsl_distro)
            payload = {
                "op": "transcribe",
                "wav": wsl_wav,
                "language": language,
                "max_chunk_seconds": self.settings.max_chunk_seconds,
            }
            assert self._process.stdin is not None and self._process.stdout is not None
            self._process.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self._process.stdin.flush()
            response_line = self._process.stdout.readline()
            if not response_line:
                rc = self._process.poll()
                tail = " | ".join(self._stderr_lines[-5:])
                raise RuntimeError(f"WSL Parakeet server exited during transcribe (rc={rc}): {tail}")
            response = json.loads(response_line)
            if not response.get("ok"):
                raise RuntimeError(
                    f"WSL Parakeet error ({response.get('error_type', 'Error')}): {response.get('error', 'unknown')}"
                )
            result = response.get("result")
            if not isinstance(result, dict):
                raise RuntimeError("WSL Parakeet server returned non-object transcript")
            return result

    def close(self) -> None:
        proc = self._process
        self._process = None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin is not None:
                proc.stdin.write(json.dumps({"op": "shutdown"}) + "\n")
                proc.stdin.flush()
                proc.wait(timeout=10)
        except Exception:
            pass
        if proc.poll() is None:
            terminate_process_tree(proc)
            try:
                proc.wait(timeout=5)
            except Exception:
                pass
        if self._stderr_thread is not None:
            self._stderr_thread.join(timeout=2)
            self._stderr_thread = None
