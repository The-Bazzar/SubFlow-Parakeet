"""Standalone JSON-lines stdio worker for isolated ASR provider environments.

This script is intentionally self-contained (stdlib + target ASR package only) so it
can execute inside an isolated managed venv with PYTHONNOUSERSITE=1 and scrubbed
PYTHONPATH without importing the main CLI's `transformers` or `whisperx` packages.
"""

from __future__ import annotations

import contextlib
import gc
import importlib
import importlib.metadata
import json
import os
import shutil
import sys
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _default_parakeet_model_dir(model_name: str, quantization: str | None) -> str:
    import platform
    import re
    from pathlib import Path

    if platform.system() == "Windows":
        root = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "subtitle-translation"
    else:
        root = Path.home() / ".local" / "share" / "subtitle-translation"
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{model_name}__{quantization or 'default'}").strip("._") or "parakeet"
    return str(root / "models" / "parakeet" / safe)


def _default_vad_model_dir() -> str:
    import platform
    from pathlib import Path

    if platform.system() == "Windows":
        root = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "subtitle-translation"
    else:
        root = Path.home() / ".local" / "share" / "subtitle-translation"
    return str(root / "models" / "vad" / "silero")


def _try_load_onnx_vad(allow_download: bool = False) -> Any | None:
    from pathlib import Path

    try:
        import onnx_asr
    except ImportError:
        return None
    if not hasattr(onnx_asr, "load_vad"):
        return None
    vad_dir = Path(_default_vad_model_dir())
    has_cached = vad_dir.is_dir() and any(vad_dir.glob("*.onnx"))
    if not has_cached and not allow_download:
        return None
    try:
        vad_dir.parent.mkdir(parents=True, exist_ok=True)
        return onnx_asr.load_vad("silero", path=vad_dir, providers=["CPUExecutionProvider"])
    except Exception:
        return None


def _detect_vad_regions(state: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    vad = state.get("vad")
    if vad is None:
        return {"regions": [], "vad_used": False}
    audio_path = str(request["audio_path"])
    sample_rate = int(request.get("sample_rate") or 16000)
    try:
        # Use a very large max_speech_duration_s so Silero VAD ONLY splits on genuine
        # silence/BGM (>= 500ms) and NEVER hard-slices continuous speech mid-word;
        # long speech islands are subsequently subdivided at 100ms RMS energy troughs.
        raw_segments = list(
            vad.segment(
                audio_path,
                sample_rate=sample_rate,
                threshold=0.5,
                min_speech_duration_ms=250,
                max_speech_duration_s=3600.0,
                min_silence_duration_ms=500,
                speech_pad_ms=250,
            )
        )
    except Exception:
        return {"regions": [], "vad_used": False}
    regions: list[list[int]] = []
    for start_s, end_s in raw_segments:
        s_idx = max(0, int(round(float(start_s) * sample_rate)))
        e_idx = max(s_idx, int(round(float(end_s) * sample_rate)))
        if e_idx > s_idx:
            regions.append([s_idx, e_idx])
    return {"regions": regions, "vad_used": True}


def _find_windows_cudnn9_dll_local() -> str | None:
    """Locate cudnn64_9.dll in the current Python environment, CUDA/CUDNN env vars, or PATH."""
    if os.name != "nt":
        return None
    candidates: list[Path] = []
    prefix = Path(sys.prefix)
    candidates.append(prefix / "Lib" / "site-packages" / "nvidia" / "cudnn" / "bin" / "cudnn64_9.dll")
    candidates.append(prefix / "Lib" / "site-packages" / "torch" / "lib" / "cudnn64_9.dll")
    for env_key in ("CUDNN_PATH", "CUDA_PATH"):
        val = os.environ.get(env_key, "").strip()
        if val:
            candidates.append(Path(val) / "bin" / "cudnn64_9.dll")
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    found = shutil.which("cudnn64_9.dll")
    return str(Path(found)) if found else None


def _probe_parakeet() -> dict[str, Any]:
    version = ""
    with contextlib.suppress(importlib.metadata.PackageNotFoundError):
        version = importlib.metadata.version("onnx-asr")
    ort_version = ""
    providers: list[str] = []
    cuda_ok = False
    try:
        import onnxruntime as ort

        if hasattr(ort, "preload_dlls"):
            with contextlib.suppress(OSError, RuntimeError, AttributeError, ValueError):
                ort.preload_dlls()
        ort_version = getattr(ort, "__version__", "") or ""
        providers = list(ort.get_available_providers())
        cuda_ok = "CUDAExecutionProvider" in providers
    except ImportError:
        pass

    def _has_model(name: str) -> list[str]:
        d = Path(_default_parakeet_model_dir(name, None))
        if d.is_dir() and any(d.glob("*.onnx")):
            return [d.name]
        return []

    vad_dir = Path(_default_vad_model_dir())
    vad_cached = vad_dir.is_dir() and any(vad_dir.glob("*.onnx"))
    return {
        "ok": bool(version),
        "onnx_asr": version,
        "onnxruntime": ort_version,
        "providers": providers,
        "cuda": cuda_ok,
        "cudnn9_dll": _find_windows_cudnn9_dll_local(),
        "silero_vad": vad_cached,
        "cached_models": {
            "v2": _has_model("nemo-parakeet-tdt-0.6b-v2"),
            "v3": _has_model("nemo-parakeet-tdt-0.6b-v3"),
        },
    }


_CUDA_ERROR_MARKERS = (
    "cuda",
    "cudnn",
    "cublas",
    "cufft",
    "curand",
    "nvrtc",
    "onnxruntime_providers_cuda",
    "cudnn64_9",
    "cublaslt64",
    "cudaexecutionprovider",
)


def _is_cuda_runtime_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _CUDA_ERROR_MARKERS)


def _ort_load_error_types() -> tuple[type[BaseException], ...]:
    types: list[type[BaseException]] = [RuntimeError, OSError]
    try:
        ort_state = importlib.import_module("onnxruntime.capi.onnxruntime_pybind11_state")

        for name in ("Fail", "EPFail", "RuntimeException", "InvalidArgument", "EngineError", "DeviceReset"):
            cls = getattr(ort_state, name, None)
            if isinstance(cls, type) and issubclass(cls, BaseException):
                types.append(cls)
    except ImportError:
        pass
    try:
        from onnx_asr import utils as onnx_asr_utils

        cls = getattr(onnx_asr_utils, "ModelLoadingError", None)
        if isinstance(cls, type) and issubclass(cls, BaseException):
            types.append(cls)
    except ImportError:
        pass
    return tuple(types)


def collect_onnx_session_providers(model: Any) -> dict[str, list[str]]:
    """Reflectively inspect active ONNX Runtime providers on an onnx-asr model's sessions."""
    sessions: dict[str, list[str]] = {}
    seen_ids: set[int] = set()
    root = getattr(model, "asr", None)
    targets = [root, model] if root is not None else [model]

    def _record(name: str, obj: Any) -> None:
        if obj is None or id(obj) in seen_ids:
            return
        get_providers = getattr(obj, "get_providers", None)
        if not callable(get_providers):
            return
        try:
            raw = get_providers()
        except (RuntimeError, ValueError, TypeError, AttributeError, OSError):
            return
        if isinstance(raw, (list, tuple)):
            seen_ids.add(id(obj))
            sessions[name] = [str(p) for p in raw]

    known_attrs = ("_encoder", "_decoder_joint", "_decoder", "_joiner", "_model", "_session", "session")
    skip_attrs = {"resampler", "_resampler", "vad", "_vad", "_preprocessor", "preprocessor"}
    for target in targets:
        if target is None:
            continue
        _record("model", target)
        obj_dict = getattr(target, "__dict__", None)
        if isinstance(obj_dict, dict):
            for attr_name, attr_val in obj_dict.items():
                if attr_name in skip_attrs:
                    continue
                _record(attr_name, attr_val)
        for attr_name in known_attrs:
            if attr_name not in sessions:
                _record(attr_name, getattr(target, attr_name, None))
        if sessions:
            break
    return sessions


def load_parakeet_onnx_model(
    model_name: str,
    *,
    device: str = "auto",
    quantization: str | None = None,
    model_dir: str | Path | None = None,
    warn_callback: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Load an `onnx-asr` Parakeet model and verify active ONNX Runtime execution providers.

    Distinguishes explicit `cuda` (raises RuntimeError if CUDA/cuDNN is unavailable or if
    ONNX Runtime silently falls back to CPUExecutionProvider) from `auto` (logs a warning,
    retries CPU on CUDA init failure, and reports `effective_device="cpu"` + `fallback_reason`).
    """
    import inspect

    try:
        import onnx_asr
    except ImportError as exc:
        raise RuntimeError(
            "Parakeet requires `onnx-asr`. Run `subtitle-translation setup-asr parakeet` "
            "or install `onnx-asr[hub,cpu]` / `onnx-asr[hub,gpu]`."
        ) from exc

    requested_device = str(device or "auto").strip().lower() or "auto"
    explicit_cuda = requested_device.startswith("cuda")
    is_cpu = requested_device == "cpu"

    ort_imported = False
    available_providers: list[str] = []
    try:
        import onnxruntime as ort

        ort_imported = True
        if not is_cpu and hasattr(ort, "preload_dlls"):
            with contextlib.suppress(OSError, RuntimeError, AttributeError, ValueError):
                ort.preload_dlls()
        available_providers = [str(p) for p in ort.get_available_providers()]
    except ImportError:
        ort_imported = False

    providers: list[str] | None
    attempted_cuda = False
    if is_cpu:
        providers = ["CPUExecutionProvider"]
    elif explicit_cuda:
        if not ort_imported or "CUDAExecutionProvider" not in available_providers:
            avail_str = ", ".join(available_providers) if available_providers else "none"
            raise RuntimeError(
                f"Parakeet CUDA execution was explicitly requested (device={requested_device!r}), "
                f"but ONNX Runtime does not expose CUDAExecutionProvider (available: {avail_str}). "
                "Install CUDA 12 / cuDNN 9 runtime libraries (`onnxruntime-gpu[cuda,cudnn]` or "
                "cudnn64_9.dll on Windows), or set ASR_DEVICE=cpu."
            )
        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        attempted_cuda = True
    elif ort_imported and "CUDAExecutionProvider" in available_providers:
        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        attempted_cuda = True
    else:
        providers = ["CPUExecutionProvider"] if ort_imported else None

    def _do_load(target_providers: list[str] | None) -> Any:
        kwargs: dict[str, Any] = {}
        if quantization:
            kwargs["quantization"] = quantization
        if target_providers:
            kwargs["providers"] = target_providers

        accepts_path = "path" in inspect.signature(onnx_asr.load_model).parameters
        is_local_path = model_name.startswith("./") or Path(model_name).is_dir()
        if accepts_path and is_local_path and not model_name.startswith("./"):
            return onnx_asr.load_model(None, path=model_name, **kwargs).with_timestamps()
        if accepts_path and not is_local_path:
            # Materialize HF files into a real local directory so ONNX Runtime >=1.24 does not
            # reject Hugging Face Hub symlinked external .onnx.data weight files.
            local_dir = (
                Path(model_dir)
                if model_dir is not None
                else Path(_default_parakeet_model_dir(model_name, quantization))
            )
            local_dir.parent.mkdir(parents=True, exist_ok=True)
            try:
                return onnx_asr.load_model(model_name, path=local_dir, **kwargs).with_timestamps()
            except FileNotFoundError:
                if local_dir.exists():
                    shutil.rmtree(local_dir, ignore_errors=True)
                    return onnx_asr.load_model(model_name, path=local_dir, **kwargs).with_timestamps()
                raise
        return onnx_asr.load_model(model_name, **kwargs).with_timestamps()

    fallback_reason = ""
    ort_errors = _ort_load_error_types()
    try:
        model = _do_load(providers)
    except ort_errors as exc:
        if not attempted_cuda or not _is_cuda_runtime_error(exc):
            raise
        if explicit_cuda:
            raise RuntimeError(
                f"Parakeet CUDA initialization failed ({exc}). "
                "Verify CUDA 12 / cuDNN 9 runtime libraries (e.g. cudnn64_9.dll on Windows) are installed, "
                "or switch to CPU with ASR_DEVICE=cpu."
            ) from exc
        fallback_reason = (
            f"CUDA initialization failed ({exc}); falling back to CPUExecutionProvider "
            "(verify CUDA 12 / cuDNN 9 runtime libraries such as cudnn64_9.dll)"
        )
        model = _do_load(["CPUExecutionProvider"])
        attempted_cuda = False

    session_providers = collect_onnx_session_providers(model)
    if attempted_cuda:
        non_cuda_sessions = {
            name: provs
            for name, provs in session_providers.items()
            if "CUDAExecutionProvider" not in provs
        }
        if session_providers and non_cuda_sessions:
            detail = ", ".join(
                f"{name}={provs}" for name, provs in sorted(non_cuda_sessions.items())
            )
            if explicit_cuda:
                del model
                gc.collect()
                raise RuntimeError(
                    "Parakeet CUDA execution was explicitly requested, but ONNX Runtime silently fell back to CPU "
                    f"for session(s): {detail}. Missing or incompatible CUDA 12 / cuDNN 9 runtime libraries "
                    "(e.g. cudnn64_9.dll on Windows). Install `onnxruntime-gpu[cuda,cudnn]` or set ASR_DEVICE=cpu."
                )
            effective_device = "cpu"
            fallback_reason = (
                "ONNX Runtime silently fell back to CPUExecutionProvider instead of CUDAExecutionProvider "
                f"for session(s): {detail}. Check CUDA 12 / cuDNN 9 runtime libraries (e.g. cudnn64_9.dll on Windows) "
                "or set ASR_DEVICE=cpu to silence this warning."
            )
        else:
            effective_device = "cuda"
    else:
        effective_device = "cpu"

    if fallback_reason and warn_callback is not None:
        warn_callback(fallback_reason)

    return {
        "model": model,
        "requested_device": requested_device,
        "effective_device": effective_device,
        "fallback_reason": fallback_reason,
        "session_providers": session_providers,
    }


def load_parakeet(config: dict[str, Any]) -> dict[str, Any]:
    model_name = str(config["model"])
    quantization = str(config.get("quantization") or "").strip() or None
    device = str(config.get("device") or "cpu").strip().lower()
    loaded = load_parakeet_onnx_model(
        model_name,
        device=device,
        quantization=quantization,
        warn_callback=lambda msg: print(f"WARNING: Parakeet ONNX: {msg}", file=sys.stderr, flush=True),
    )
    version = ""
    with contextlib.suppress(importlib.metadata.PackageNotFoundError):
        version = importlib.metadata.version("onnx-asr")
    vad = _try_load_onnx_vad(allow_download=bool(config.get("allow_vad_download", False)))
    return {
        "provider": "parakeet",
        "model": loaded["model"],
        "vad": vad,
        "device": loaded["effective_device"],
        "requested_device": loaded["requested_device"],
        "effective_device": loaded["effective_device"],
        "fallback_reason": loaded["fallback_reason"],
        "session_providers": loaded["session_providers"],
        "runtime_version": version,
    }


_load_parakeet = load_parakeet


def _transcribe_parakeet(state: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    raw = state["model"].recognize(request["audio_path"])
    if isinstance(raw, str):
        return {
            "text": raw,
            "tokens": [],
            "timestamps": [],
            "end_timestamps": [],
            "native_language": "",
            "runtime_version": state["runtime_version"],
        }
    if hasattr(raw, "text"):
        text = raw.text
        if not isinstance(text, str):
            raise TypeError(f"onnx-asr returned non-string text: {type(text).__name__}")
        tokens = list(getattr(raw, "tokens", None) or [])
        timestamps = [float(t) for t in (getattr(raw, "timestamps", None) or [])]
        raw_ends = getattr(raw, "end_timestamps", None)
        end_timestamps = [float(t) for t in raw_ends] if raw_ends is not None else []
        return {
            "text": text,
            "tokens": tokens,
            "timestamps": timestamps,
            "end_timestamps": end_timestamps,
            "native_language": "",
            "runtime_version": state["runtime_version"],
        }
    if isinstance(raw, dict) and isinstance(raw.get("text"), str):
        raw_ends = raw.get("end_timestamps")
        return {
            "text": raw["text"],
            "tokens": list(raw.get("tokens") or []),
            "timestamps": [float(t) for t in (raw.get("timestamps") or [])],
            "end_timestamps": [float(t) for t in raw_ends] if raw_ends is not None else [],
            "native_language": "",
            "runtime_version": state["runtime_version"],
        }
    raise TypeError(f"unsupported onnx-asr recognize() return type: {type(raw).__name__}")


def _load_qwen(config: dict[str, Any]) -> dict[str, Any]:
    import torch
    from qwen_asr import Qwen3ASRModel

    model_name = str(config["model"])
    device = str(config.get("device") or "cpu").strip().lower()
    aligner_model = str(config.get("aligner_model") or "").strip()

    if device.startswith("cuda") and torch.cuda.is_available():
        dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        device_map = device if ":" in device else "cuda:0"
    else:
        dtype = torch.float32
        device_map = "cpu"

    kwargs: dict[str, Any] = {
        "dtype": dtype,
        "device_map": device_map,
    }
    if aligner_model:
        kwargs["forced_aligner"] = aligner_model
        kwargs["forced_aligner_kwargs"] = {
            "dtype": dtype,
            "device_map": device_map,
        }
    model = Qwen3ASRModel.from_pretrained(model_name, **kwargs)
    version = ""
    with contextlib.suppress(importlib.metadata.PackageNotFoundError):
        version = importlib.metadata.version("qwen-asr")
    return {
        "provider": "qwen_asr",
        "model": model,
        "device": device_map,
        "has_aligner": bool(aligner_model),
        "runtime_version": version,
    }


def _extract_qwen_timestamps(raw_stamps: Any) -> list[dict[str, Any]]:
    if raw_stamps is None:
        return []
    items = getattr(raw_stamps, "items", raw_stamps)
    if callable(items):
        items = raw_stamps
    words: list[dict[str, Any]] = []
    for entry in items:
        if isinstance(entry, dict):
            word = entry.get("text", entry.get("word"))
            start = entry.get("start_time", entry.get("start"))
            end = entry.get("end_time", entry.get("end"))
        else:
            word = getattr(entry, "text", None)
            start = getattr(entry, "start_time", None)
            end = getattr(entry, "end_time", None)
        if not isinstance(word, str) or start is None or end is None:
            raise TypeError(f"invalid Qwen ForcedAligner timestamp item: {type(entry).__name__}")
        words.append({"word": word, "start": float(start), "end": float(end)})
    return words


def _transcribe_qwen(state: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    qwen_language = request.get("qwen_language") or None
    return_time_stamps = bool(state.get("has_aligner", False))
    results = state["model"].transcribe(
        audio=request["audio_path"],
        context="",
        language=qwen_language,
        return_time_stamps=return_time_stamps,
    )
    if not isinstance(results, list) or len(results) != 1:
        raise ValueError(
            f"expected 1 ASRTranscription from qwen_asr, got {type(results).__name__} "
            f"(len={len(results) if isinstance(results, list) else 'n/a'})"
        )
    item = results[0]
    if not hasattr(item, "text") or not isinstance(item.text, str):
        raise TypeError(f"invalid ASRTranscription object: {type(item).__name__}")
    native_language = getattr(item, "language", "") or ""
    if not isinstance(native_language, str):
        raise TypeError(f"invalid ASRTranscription.language: {type(native_language).__name__}")
    words = _extract_qwen_timestamps(getattr(item, "time_stamps", None)) if return_time_stamps else []
    return {
        "text": item.text,
        "native_language": native_language,
        "words": words,
        "runtime_version": state["runtime_version"],
    }


def _unload(state: dict[str, Any] | None) -> None:
    if not state:
        return
    device = str(state.get("device") or "")
    state["model"] = None
    state["vad"] = None
    gc.collect()
    if device.startswith("cuda"):
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except ImportError:
            pass


def main() -> int:
    state: dict[str, Any] | None = None
    stdin_reconfigure = getattr(sys.stdin, "reconfigure", None)
    if callable(stdin_reconfigure):
        stdin_reconfigure(encoding="utf-8", errors="replace")
    stdout_reconfigure = getattr(sys.stdout, "reconfigure", None)
    if callable(stdout_reconfigure):
        stdout_reconfigure(encoding="utf-8", errors="replace")
    # Redirect stray print/progress output from ML libraries to stderr so stdout stays JSON-lines only.
    real_stdout = sys.stdout
    sys.stdout = sys.stderr

    def emit(payload: dict[str, Any]) -> None:
        real_stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        real_stdout.flush()

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                raise ValueError("worker request must be a JSON object")
            op = request.get("op")
            if op == "load":
                if state is not None:
                    raise RuntimeError("ASR model is already loaded in worker")
                provider = request.get("provider")
                config = request.get("config") or {}
                hf_token = str(config.get("hf_token") or "").strip()
                if hf_token:
                    os.environ["HF_TOKEN"] = hf_token
                    os.environ["HUGGING_FACE_HUB_TOKEN"] = hf_token
                if provider == "parakeet":
                    state = _load_parakeet(config)
                elif provider == "qwen_asr":
                    state = _load_qwen(config)
                else:
                    raise ValueError(f"unsupported worker provider: {provider!r}")
                emit(
                    {
                        "ok": True,
                        "runtime_version": state["runtime_version"],
                        "effective_device": state.get("effective_device") or state.get("device") or "",
                        "fallback_reason": state.get("fallback_reason") or "",
                        "session_providers": state.get("session_providers") or {},
                    }
                )
            elif op == "probe":
                emit({"ok": True, "data": _probe_parakeet()})
            elif op == "detect_vad":
                if state is None:
                    raise RuntimeError("ASR model is not loaded")
                emit({"ok": True, "data": _detect_vad_regions(state, request)})
            elif op == "transcribe_window":
                if state is None:
                    raise RuntimeError("ASR model is not loaded")
                data = _transcribe_parakeet(state, request) if state["provider"] == "parakeet" else _transcribe_qwen(state, request)
                emit({"ok": True, "data": data})
            elif op == "unload":
                _unload(state)
                state = None
                emit({"ok": True})
            elif op == "shutdown":
                _unload(state)
                state = None
                emit({"ok": True})
                return 0
            else:
                raise ValueError(f"unknown worker op: {op!r}")
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            emit({"ok": False, "error_type": type(exc).__name__, "error": str(exc)})
    _unload(state)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
