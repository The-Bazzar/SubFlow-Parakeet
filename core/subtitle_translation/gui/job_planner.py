"""CLI argument builder, stage plan preview, and log parsing helpers for GUI jobs."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import deque
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import ProjectConfig, resolve_harness_provider, resolve_mfa_enabled, resolve_semantic_backend
from ..events import parse_event_line
from .env_schema import is_secret_key, validate_env_updates

ALLOWED_COMMANDS = frozenset({
    "pipeline",
    "batch",
    "translate",
    "proofread",
    "merge-ass",
    "download",
    "prepare-video",
    "transcribe",
    "whisper",
    "burn",
    "init",
    "setup-mfa",
    "setup-asr",
})

ANSI_ESCAPE_RE = re.compile(r"\x1b(?:\[[0-9;?]*[A-Za-z]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
LOGURU_LINE_RE = re.compile(
    r"^(?P<time>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d+\s+[+-]\d{2}:\d{2})\s+\|\s+"
    r"(?P<level>[A-Z]+)\s*\|\s+(?P<project>[^|]+?)\s+\|\s+(?P<stage>[^|]+?)\s+\|\s+(?P<message>.*)$"
)
OUTPUT_MARKER_RE = re.compile(r"^(OUTPUT_[A-Z0-9_]+)=(.+)$")
RUN_LOG_PATH_RE = re.compile(r"Run started;\s+log=(.+)$")
GRACEFUL_STOP_ESCALATION_SECONDS = 5.0
MAX_HISTORY = 200
MAX_IN_MEMORY_LOGS = 4000


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def resolve_worker_python_executable(python_executable: str | None = None) -> str:
    """Resolve CLI worker interpreter, switching pythonw.exe to sibling python.exe on Windows."""
    candidate = str(python_executable or sys.executable)
    if os.name == "nt":
        exe_path = Path(candidate)
        if exe_path.name.lower() == "pythonw.exe":
            sibling = exe_path.with_name("python.exe")
            if sibling.is_file():
                return str(sibling)
    return candidate


def default_gui_state_dir() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local")))
    else:
        base = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
    return (base / "subtitle-translation-parakeet" / "gui").resolve()


def strip_ansi(text: str) -> str:
    return CONTROL_CHAR_RE.sub("", ANSI_ESCAPE_RE.sub("", text))


def parse_log_line(raw: str, index: int) -> dict[str, Any]:
    clean = strip_ansi(raw)
    match = LOGURU_LINE_RE.match(clean)
    if match:
        return {
            "index": index,
            "raw": raw,
            "text": clean,
            "timestamp": match.group("time"),
            "level": match.group("level").strip(),
            "project": match.group("project").strip(),
            "stage": match.group("stage").strip(),
            "message": match.group("message"),
        }
    return {
        "index": index,
        "raw": raw,
        "text": clean,
        "timestamp": "",
        "level": "INFO",
        "project": "",
        "stage": "",
        "message": clean,
    }


def _str_param(params: Mapping[str, Any], key: str) -> str:
    value = params.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"parameter '{key}' must be a string")
    return value.strip()


def _bool_param(params: Mapping[str, Any], key: str) -> bool:
    value = params.get(key)
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    raise ValueError(f"parameter '{key}' must be a boolean")


def _check_allowed_keys(params: Mapping[str, Any], allowed: set[str], command: str) -> None:
    unknown = sorted(set(params.keys()) - allowed)
    if unknown:
        raise ValueError(f"unsupported parameters for '{command}': {', '.join(unknown)}")


def build_command_argv(command: str, params: Mapping[str, Any]) -> list[str]:
    """Translate structured GUI parameters into exact public CLI argv."""
    if command not in ALLOWED_COMMANDS:
        raise ValueError(f"unsupported command: {command}")
    if not isinstance(params, Mapping):
        raise ValueError("params must be an object")

    argv: list[str] = [command]
    if command == "pipeline":
        _check_allowed_keys(
            params,
            {"url", "video", "json", "existing_ass", "output", "source_lang", "target_lang"},
            command,
        )
        url = _str_param(params, "url")
        if url:
            argv.append(url)
        for key, flag in (
            ("video", "--video"),
            ("json", "--json"),
            ("existing_ass", "--existing-ass"),
            ("output", "--output"),
            ("source_lang", "--source-lang"),
            ("target_lang", "--target-lang"),
        ):
            val = _str_param(params, key)
            if val:
                argv.extend([flag, val])
        return argv

    if command == "batch":
        _check_allowed_keys(params, {"urls", "report", "source_lang", "target_lang"}, command)
        raw_urls = params.get("urls")
        if isinstance(raw_urls, str):
            urls = [line.strip() for line in raw_urls.splitlines() if line.strip()]
        elif isinstance(raw_urls, list) and all(isinstance(item, str) for item in raw_urls):
            urls = [item.strip() for item in raw_urls if item.strip()]
        else:
            raise ValueError("batch requires a non-empty list of URLs")
        if not urls:
            raise ValueError("batch requires at least one URL")
        for key, flag in (
            ("report", "--report"),
            ("source_lang", "--source-lang"),
            ("target_lang", "--target-lang"),
        ):
            val = _str_param(params, key)
            if val:
                argv.extend([flag, val])
        argv.extend(urls)
        return argv

    if command == "translate":
        _check_allowed_keys(
            params,
            {
                "json",
                "video",
                "template",
                "output",
                "glossary",
                "source_lang",
                "target_lang",
                "only_scenes",
                "only_glossary",
                "only_output_path",
            },
            command,
        )
        json_path = _str_param(params, "json")
        if not json_path:
            raise ValueError("translate requires 'json' path")
        argv.append(json_path)
        for key, flag in (
            ("video", "--video"),
            ("template", "--template"),
            ("output", "--output"),
            ("glossary", "--glossary"),
            ("source_lang", "--source-lang"),
            ("target_lang", "--target-lang"),
        ):
            val = _str_param(params, key)
            if val:
                argv.extend([flag, val])
        for key, flag in (
            ("only_scenes", "--only-scenes"),
            ("only_glossary", "--only-glossary"),
            ("only_output_path", "--only-output-path"),
        ):
            if _bool_param(params, key):
                argv.append(flag)
        return argv

    if command == "proofread":
        _check_allowed_keys(
            params,
            {"json", "output_json", "output", "template", "glossary", "source_lang", "target_lang"},
            command,
        )
        json_path = _str_param(params, "json")
        if not json_path:
            raise ValueError("proofread requires 'json' path")
        argv.append(json_path)
        for key, flag in (
            ("output_json", "--output-json"),
            ("output", "--output"),
            ("template", "--template"),
            ("glossary", "--glossary"),
            ("source_lang", "--source-lang"),
            ("target_lang", "--target-lang"),
        ):
            val = _str_param(params, key)
            if val:
                argv.extend([flag, val])
        return argv

    if command == "merge-ass":
        _check_allowed_keys(params, {"zh_ass", "en_ass", "output"}, command)
        zh_ass = _str_param(params, "zh_ass")
        en_ass = _str_param(params, "en_ass")
        if not zh_ass or not en_ass:
            raise ValueError("merge-ass requires both 'zh_ass' and 'en_ass'")
        argv.extend([zh_ass, en_ass])
        out = _str_param(params, "output")
        if out:
            argv.extend(["--output", out])
        return argv

    if command == "download":
        _check_allowed_keys(params, {"url"}, command)
        url = _str_param(params, "url")
        if not url:
            raise ValueError("download requires 'url'")
        argv.append(url)
        return argv

    if command == "prepare-video":
        _check_allowed_keys(params, {"original_video"}, command)
        video = _str_param(params, "original_video")
        if not video:
            raise ValueError("prepare-video requires 'original_video'")
        argv.append(video)
        return argv

    if command in {"whisper", "transcribe"}:
        _check_allowed_keys(params, {"video", "lang"}, command)
        video = _str_param(params, "video")
        if not video:
            raise ValueError(f"{command} requires 'video'")
        argv.append(video)
        lang = _str_param(params, "lang")
        if lang:
            argv.extend(["--lang", lang])
        return argv

    if command == "burn":
        _check_allowed_keys(params, {"video", "subtitle", "output"}, command)
        video = _str_param(params, "video")
        if not video:
            raise ValueError("burn requires 'video'")
        argv.append(video)
        subtitle = _str_param(params, "subtitle")
        if subtitle:
            argv.extend(["--sub-file", subtitle])
        out = _str_param(params, "output")
        if out:
            argv.extend(["--output", out])
        return argv

    if command == "init":
        _check_allowed_keys(params, {"directory"}, command)
        directory = _str_param(params, "directory")
        if directory:
            argv.extend(["--directory", directory])
        return argv

    if command == "setup-mfa":
        _check_allowed_keys(params, {"distribution"}, command)
        distribution = _str_param(params, "distribution")
        if distribution:
            argv.extend(["--distribution", distribution])
        return argv

    if command == "setup-asr":
        _check_allowed_keys(params, {"provider", "device"}, command)
        provider = _str_param(params, "provider")
        if provider not in {"parakeet", "qwen_asr", "qwen-asr"}:
            raise ValueError("setup-asr requires provider='parakeet' or 'qwen_asr'")
        argv.append(provider)
        device = _str_param(params, "device")
        if device:
            argv.extend(["--device", device])
        return argv

    raise ValueError(f"unsupported command: {command}")


def sanitize_env_overrides(overrides: Mapping[str, Any] | None) -> tuple[dict[str, str], dict[str, str]]:
    if not overrides:
        return {}, {}
    if not isinstance(overrides, Mapping):
        raise ValueError("env_overrides must be an object")
    raw: dict[str, str] = {}
    for key, value in overrides.items():
        if value is None:
            continue
        raw[str(key)] = str(value)
    errors = validate_env_updates(raw)
    if errors:
        raise ValueError(json.dumps(errors, ensure_ascii=False))
    display = {key: ("***" if is_secret_key(key) else value) for key, value in raw.items()}
    return raw, display


def preview_stage_plan(
    project_dir: Path,
    workspace_dir: Path,
    command: str,
    params: Mapping[str, Any] | None = None,
    env_overrides: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    raw_overrides, _ = sanitize_env_overrides(env_overrides)
    config = ProjectConfig.load(project_dir, workspace_dir)
    merged = {**config.values, **raw_overrides}
    effective = ProjectConfig(config.project_dir, merged, config.invocation_dir)

    errors: list[str] = []
    warnings: list[str] = []
    try:
        mfa_enabled = resolve_mfa_enabled(None, merged)
    except ValueError:
        mfa_enabled = False
        errors.append("MFA_ENABLED 配置值无效（请使用 0 或 1）")

    try:
        semantic_backend = resolve_semantic_backend(merged)
    except ValueError:
        semantic_backend = "api"
        errors.append("SEMANTIC_BACKEND 配置值无效（请使用 api 或 harness）")
    harness_provider = resolve_harness_provider(merged)

    stages: list[str] = []
    limits_info: dict[str, Any] | None = None
    if command == "pipeline":
        from ..pipeline import pipeline_stage_plan

        ns = argparse.Namespace(
            mfa=mfa_enabled,
            skip_download=effective.flag("PIPELINE_SKIP_DOWNLOAD"),
            skip_whisper=effective.flag("PIPELINE_SKIP_WHISPER"),
            skip_scene_detection=effective.flag("PIPELINE_SKIP_SCENE_DETECTION"),
            skip_knowledge=effective.flag("PIPELINE_SKIP_KNOWLEDGE"),
            skip_translate=effective.flag("PIPELINE_SKIP_TRANSLATE"),
            skip_burn=effective.flag("PIPELINE_SKIP_BURN"),
        )
        stages = pipeline_stage_plan(ns)
        if semantic_backend == "harness" and not ns.skip_translate:
            collapsed: list[str] = []
            inserted_harness = False
            for st in stages:
                if st in {"glossary", "glossary/source_review", "translate"}:
                    if not inserted_harness:
                        collapsed.append("harness")
                        inserted_harness = True
                else:
                    collapsed.append(st)
            stages = collapsed
        p = params or {}
        if ns.skip_download and not str(p.get("video") or "").strip():
            warnings.append("已配置跳过下载（PIPELINE_SKIP_DOWNLOAD=1），运行前需要提供 --video 路径")
        if ns.skip_whisper and not str(p.get("json") or "").strip():
            warnings.append("已配置跳过识别（PIPELINE_SKIP_WHISPER=1），运行前需要提供 --json 路径")
        if ns.skip_translate and not str(p.get("existing_ass") or "").strip():
            warnings.append("已配置跳过翻译（PIPELINE_SKIP_TRANSLATE=1），运行前需要提供 --existing-ass 路径")
    elif command == "batch":
        from ..batch import runtime as batch_runtime
        from ..batch.scheduler import ResourceLimits

        try:
            batch_runtime.validate_batch_stage_environment(merged)
        except ValueError:
            errors.append("批量模式不支持跳过下载或跳过语音识别，请关闭相关开关")
        burn = batch_runtime.resolve_batch_burn(None, merged)
        stages = batch_runtime.batch_stage_plan(burn, merged, use_mfa=mfa_enabled)
        limits = ResourceLimits.detect()
        limits_info = {
            "cpu_io": limits.cpu_io,
            "nvenc": limits.nvenc,
            "whisper": 1,
        }
    else:
        stages = [command]

    return {
        "command": command,
        "stages": stages,
        "semantic_backend": semantic_backend,
        "harness_provider": harness_provider,
        "mfa_enabled": mfa_enabled,
        "dry_run": effective.flag("DRY_RUN"),
        "proofread": effective.flag("PROOFREAD"),
        "split_enabled": effective.flag("SPLIT_ENABLED", True),
        "skip_burn": effective.flag("PIPELINE_SKIP_BURN"),
        "limits": limits_info,
        "errors": errors,
        "warnings": warnings,
    }


def _job_summary(command: str, params: Mapping[str, Any]) -> str:
    if command == "pipeline":
        return str(params.get("url") or params.get("video") or params.get("json") or "pipeline")
    if command == "batch":
        raw_urls = params.get("urls") or []
        urls = [line.strip() for line in raw_urls.splitlines() if line.strip()] if isinstance(raw_urls, str) else list(raw_urls)
        return f"{len(urls)} 个视频批量任务"
    for key in ("json", "video", "original_video", "url", "zh_ass", "directory", "distribution"):
        val = str(params.get(key) or "").strip()
        if val:
            return Path(val).name if (os.sep in val or "/" in val) and not val.startswith("http") else val
    return command


def _expected_batch_report_path(params: Mapping[str, Any], workspace_dir: Path) -> Path:
    explicit = str(params.get("report") or "").strip()
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute():
            path = workspace_dir / path
        return path.with_suffix(".json") if path.suffix.lower() != ".json" else path
    return workspace_dir / "batch-result.json"


def _iter_stream_lines(pipe) -> Any:
    """Stream lines splitting immediately on \\r or \\n so yt-dlp/ffmpeg progress ticks arrive live."""
    buf = bytearray()
    fd = pipe.fileno()
    while True:
        chunk = os.read(fd, 4096)
        if not chunk:
            break
        buf.extend(chunk)
        while True:
            idx_n = buf.find(b"\n")
            idx_r = buf.find(b"\r")
            if idx_n < 0 and idx_r < 0:
                break
            if idx_n >= 0 and (idx_r < 0 or idx_n < idx_r):
                raw_bytes = bytes(buf[:idx_n])
                del buf[: idx_n + 1]
            else:
                raw_bytes = bytes(buf[:idx_r])
                if idx_r + 1 < len(buf) and buf[idx_r + 1 : idx_r + 2] == b"\n":
                    del buf[: idx_r + 2]
                else:
                    del buf[: idx_r + 1]
            yield raw_bytes.decode("utf-8", errors="replace")
    if buf:
        yield bytes(buf).decode("utf-8", errors="replace")


_OUTPUT_DIR_KEYS = frozenset({
    "OUTPUT_ASS",
    "OUTPUT_JSON",
    "OUTPUT_VIDEO",
    "OUTPUT_BURNED",
    "OUTPUT_GLOSSARY",
    "OUTPUT_SUBTITLE",
})


def apply_job_output(job: dict[str, Any], out_key: str, out_val: str) -> bool:
    """Record an output artifact on ``job`` and derive ``output_dir`` when applicable."""
    key = out_key.strip()
    val = out_val.strip()
    if not key or not val:
        return False
    job["outputs"][key] = val
    if key in _OUTPUT_DIR_KEYS:
        try:
            out_path = Path(val)
            derived = str(out_path if out_path.is_dir() else out_path.parent)
            if derived and job.get("output_dir") != derived:
                job["output_dir"] = derived
        except OSError:
            return True
    return True


def drain_event_file(event_file: Path, offset_box: list[int]) -> list[dict[str, Any]]:
    """Read complete newly-appended JSONL events from ``event_file`` advancing ``offset_box``."""
    if not event_file.is_file():
        return []
    try:
        with event_file.open("rb") as handle:
            handle.seek(offset_box[0])
            chunk = handle.read()
    except OSError:
        return []
    if not chunk:
        return []
    last_nl = chunk.rfind(b"\n")
    if last_nl < 0:
        return []
    complete = chunk[: last_nl + 1]
    offset_box[0] += len(complete)
    parsed: list[dict[str, Any]] = []
    for raw_line in complete.decode("utf-8", errors="replace").splitlines():
        ev = parse_event_line(raw_line)
        if ev is not None:
            parsed.append(ev)
    return parsed


def build_worker_popen_kwargs(workspace_dir: str, env: dict[str, str]) -> dict[str, Any]:
    import subprocess

    popen_kwargs: dict[str, Any] = {
        "cwd": workspace_dir,
        "env": env,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "bufsize": 0,
    }
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        if os.environ.get("SUBTITLE_GUI_DESKTOP") == "1" or Path(sys.executable).name.lower() == "pythonw.exe":
            flags |= getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            env["SUBTITLE_GUI_DESKTOP"] = "1"
        popen_kwargs["creationflags"] = flags
    else:
        popen_kwargs["start_new_session"] = True
    return popen_kwargs


def read_log_file_entries(
    job_id: str,
    log_file: Path,
    *,
    offset: int,
    limit: int,
    tail: bool,
) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    total = 0
    if log_file.is_file():
        if tail:
            ring: deque[tuple[int, str]] = deque(maxlen=limit)
            with log_file.open("r", encoding="utf-8", errors="replace") as handle:
                for idx, raw_line in enumerate(handle):
                    total = idx + 1
                    ring.append((idx, raw_line.rstrip("\r\n")))
            entries = [parse_log_line(raw, idx) for idx, raw in ring]
            start_offset = entries[0]["index"] if entries else 0
            return {"job_id": job_id, "total": total, "offset": start_offset, "entries": entries}

        with log_file.open("r", encoding="utf-8", errors="replace") as handle:
            for idx, raw_line in enumerate(handle):
                total = idx + 1
                if idx < offset:
                    continue
                if len(entries) < limit:
                    entries.append(parse_log_line(raw_line.rstrip("\r\n"), idx))
    return {"job_id": job_id, "total": total, "offset": offset, "entries": entries}
