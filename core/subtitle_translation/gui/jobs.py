"""Serial job queue, isolated subprocess runner, and SSE event hub."""

from __future__ import annotations

import argparse
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..artifacts import atomic_write_json, read_json_object
from ..config import ProjectConfig, resolve_harness_provider, resolve_mfa_enabled, resolve_semantic_backend
from ..process import terminate_process_tree
from .config_api import is_secret_key, validate_env_updates
from .progress_tracker import StageProgressTracker, reconstruct_progress_from_log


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
        import batch_runtime
        from batch_scheduler import ResourceLimits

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


class JobManager:
    """Thread-safe serial job queue with isolated CLI execution and SSE broadcasting."""

    def __init__(
        self,
        *,
        state_dir: Path | None = None,
        python_executable: str | None = None,
        runner_module: str = "subtitle_translation.gui._runner",
    ) -> None:
        self.state_dir = Path(state_dir or default_gui_state_dir()).resolve()
        self.logs_dir = self.state_dir / "logs"
        self.state_file = self.state_dir / "jobs.json"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)

        self.python_executable = resolve_worker_python_executable(python_executable)
        self.runner_module = runner_module

        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._queue: list[str] = []
        self._secret_envs: dict[str, dict[str, str]] = {}
        self._log_buffers: dict[str, deque[dict[str, Any]]] = {}
        self._trackers: dict[str, StageProgressTracker] = {}
        self._last_progress_emit: dict[str, float] = {}
        self._active_job_id: str | None = None
        self._active_process: subprocess.Popen | None = None

        self._subscribers: set[queue.Queue[dict[str, Any]]] = set()
        self._wake = threading.Event()
        self._shutdown = threading.Event()

        self._load_history()
        self._worker = threading.Thread(target=self._worker_loop, name="subtitle-gui-job-worker", daemon=True)
        self._worker.start()

    def _load_history(self) -> None:
        if not self.state_file.is_file():
            return
        try:
            payload = read_json_object(self.state_file)
        except (OSError, ValueError):
            return
        rows = payload.get("jobs")
        if not isinstance(rows, list):
            return
        changed = False
        for row in rows[:MAX_HISTORY]:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                continue
            item = dict(row)
            if item.get("status") in {"queued", "running", "stopping"}:
                item["status"] = "interrupted"
                item["finished_at"] = item.get("finished_at") or utc_now_iso()
                item["error"] = "GUI 服务重启前任务未完成"
                changed = True
            self._jobs[item["id"]] = item
            self._order.append(item["id"])
        if changed:
            self._persist_history()

    def _persist_history(self) -> None:
        with self._lock:
            rows = [self._public_job_unlocked(job_id) for job_id in self._order[:MAX_HISTORY] if job_id in self._jobs]
        try:
            atomic_write_json(self.state_file, {"schema_version": 1, "jobs": rows})
        except OSError:
            pass

    def _public_job_unlocked(self, job_id: str) -> dict[str, Any]:
        job = dict(self._jobs[job_id])
        job["outputs"] = dict(job.get("outputs") or {})
        job["env_overrides"] = dict(job.get("env_overrides") or {})
        job["params"] = dict(job.get("params") or {})
        prog = job.get("progress")
        if isinstance(prog, dict):
            job["progress"] = {
                **prog,
                "stages": [dict(s) for s in (prog.get("stages") or [])],
            }
        return job

    def _broadcast(self, event_type: str, data: dict[str, Any]) -> None:
        message = {"event": event_type, "data": data}
        with self._lock:
            subscribers = tuple(self._subscribers)
        for sub in subscribers:
            try:
                sub.put_nowait(message)
            except queue.Full:
                try:
                    sub.get_nowait()
                except queue.Empty:
                    pass
                try:
                    sub.put_nowait(message)
                except queue.Full:
                    pass

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        sub: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=1000)
        with self._lock:
            self._subscribers.add(sub)
        return sub

    def unsubscribe(self, sub: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers.discard(sub)

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._public_job_unlocked(job_id) for job_id in self._order if job_id in self._jobs]

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "active_job_id": self._active_job_id,
                "queued_ids": list(self._queue),
                "jobs": [self._public_job_unlocked(job_id) for job_id in self._order if job_id in self._jobs],
            }

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            if job_id not in self._jobs:
                return None
            job = self._public_job_unlocked(job_id)
        if job.get("command") == "batch" and job.get("batch_report_path"):
            report_path = Path(job["batch_report_path"])
            if report_path.is_file():
                try:
                    job["batch_report"] = read_json_object(report_path)
                except (OSError, ValueError):
                    job["batch_report"] = None
        return job

    def get_job_progress(self, job_id: str) -> dict[str, Any] | None:
        """Return live or reconstructed per-stage progress for any current or historical job."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            tracker = self._trackers.get(job_id)
            if tracker is not None and job.get("status") in {"running", "stopping", "queued"}:
                snap = tracker.snapshot(job_status=str(job.get("status") or "running"))
                job["progress"] = snap
                return {**snap, "stages": [dict(s) for s in snap.get("stages") or []]}
            existing = job.get("progress")
            if isinstance(existing, dict) and existing.get("stages"):
                return {**existing, "stages": [dict(s) for s in existing.get("stages") or []]}
            log_file = Path(str(job.get("log_file") or ""))
            command = str(job.get("command") or "pipeline")
            status = str(job.get("status") or "succeeded")

        reconstructed = reconstruct_progress_from_log(log_file, command, status)
        if reconstructed is not None:
            with self._lock:
                if job_id in self._jobs and not self._jobs[job_id].get("progress"):
                    self._jobs[job_id]["progress"] = reconstructed
            return reconstructed
        return None

    def get_logs(self, job_id: str, *, offset: int = 0, limit: int = 500, tail: bool = False) -> dict[str, Any]:
        offset = max(0, int(offset))
        limit = max(1, min(2000, int(limit)))
        with self._lock:
            if job_id not in self._jobs:
                raise KeyError(job_id)
            log_file = Path(self._jobs[job_id]["log_file"])
            in_mem = self._log_buffers.get(job_id)
            mem_list = list(in_mem) if in_mem is not None else None
            known_total = int(self._jobs[job_id].get("log_count") or 0)

        if mem_list is not None:
            if tail:
                sliced = mem_list[-limit:]
                total = max(known_total, len(mem_list))
                start_offset = int(sliced[0]["index"]) if sliced else max(0, total - len(sliced))
                return {"job_id": job_id, "total": total, "offset": start_offset, "entries": sliced}
            if offset == 0 and len(mem_list) < MAX_IN_MEMORY_LOGS:
                total = len(mem_list)
                return {"job_id": job_id, "total": total, "offset": offset, "entries": mem_list[offset : offset + limit]}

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

    def submit(
        self,
        command: str,
        params: Mapping[str, Any],
        *,
        project_dir: Path,
        workspace_dir: Path,
        env_overrides: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        argv = build_command_argv(command, params)
        raw_env, masked_env = sanitize_env_overrides(env_overrides)
        proj_root = Path(project_dir).resolve()
        work_root = Path(workspace_dir).resolve()
        if not proj_root.is_dir():
            raise ValueError(f"project_dir does not exist: {proj_root}")
        if not work_root.is_dir():
            raise ValueError(f"workspace_dir does not exist: {work_root}")

        job_id = uuid.uuid4().hex[:12]
        log_file = self.logs_dir / f"{job_id}.log"
        cli_preview = ["subtitle-translation", "--project-dir", str(proj_root), *argv]
        planned_stages: list[str] | None = None
        try:
            plan = preview_stage_plan(proj_root, work_root, command, params, raw_env)
            planned_stages = list(plan.get("stages") or [])
        except Exception:  # noqa: BLE001
            planned_stages = [command]
        tracker = StageProgressTracker(command, planned_stages)
        job: dict[str, Any] = {
            "id": job_id,
            "command": command,
            "summary": _job_summary(command, params),
            "params": dict(params),
            "argv": argv,
            "cli_preview": cli_preview,
            "project_dir": str(proj_root),
            "workspace_dir": str(work_root),
            "env_overrides": masked_env,
            "status": "queued",
            "stage": "queued",
            "progress": tracker.snapshot(job_status="queued"),
            "created_at": utc_now_iso(),
            "started_at": None,
            "finished_at": None,
            "exit_code": None,
            "error": None,
            "outputs": {},
            "output_dir": None,
            "log_file": str(log_file),
            "log_count": 0,
            "stop_requests": 0,
            "batch_report_path": str(_expected_batch_report_path(params, work_root)) if command == "batch" else None,
        }

        with self._lock:
            self._jobs[job_id] = job
            self._order.insert(0, job_id)
            self._queue.append(job_id)
            self._secret_envs[job_id] = raw_env
            self._log_buffers[job_id] = deque(maxlen=MAX_IN_MEMORY_LOGS)
            self._trackers[job_id] = tracker
            while len(self._order) > MAX_HISTORY:
                removed = self._order.pop()
                if removed != self._active_job_id and removed not in self._queue:
                    self._jobs.pop(removed, None)
                    self._log_buffers.pop(removed, None)
            public_job = self._public_job_unlocked(job_id)
            queued_ids = list(self._queue)
        self._persist_history()
        self._broadcast("job_updated", public_job)
        self._broadcast("queue_updated", {"active_job_id": self._active_job_id, "queued_ids": queued_ids})
        self._wake.set()
        return public_job

    def retry(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            old = self._jobs.get(job_id)
            if old is None:
                raise KeyError(job_id)
            command = old["command"]
            params = dict(old["params"])
            project_dir = Path(old["project_dir"])
            workspace_dir = Path(old["workspace_dir"])
            safe_overrides = {k: v for k, v in (old.get("env_overrides") or {}).items() if not is_secret_key(k)}
        return self.submit(
            command,
            params,
            project_dir=project_dir,
            workspace_dir=workspace_dir,
            env_overrides=safe_overrides,
        )

    def reorder(self, queued_ids: Sequence[str]) -> list[dict[str, Any]]:
        with self._lock:
            current = list(self._queue)
            if sorted(queued_ids) != sorted(current):
                raise ValueError("queued_ids must match the exact set of currently queued jobs")
            self._queue = list(queued_ids)
            updated_queue = list(self._queue)
            active = self._active_job_id
            jobs = [self._public_job_unlocked(jid) for jid in self._order if jid in self._jobs]
        self._broadcast("queue_updated", {"active_job_id": active, "queued_ids": updated_queue})
        return jobs

    def delete(self, job_id: str) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return False
            if job["status"] in {"running", "stopping"}:
                raise ValueError("cannot delete a currently running job; stop it first")
            if job_id in self._queue:
                self._queue.remove(job_id)
            self._order = [jid for jid in self._order if jid != job_id]
            self._jobs.pop(job_id, None)
            self._secret_envs.pop(job_id, None)
            self._log_buffers.pop(job_id, None)
            self._trackers.pop(job_id, None)
            self._last_progress_emit.pop(job_id, None)
            log_path = Path(job["log_file"])
            queued_ids = list(self._queue)
            active = self._active_job_id
        try:
            log_path.unlink(missing_ok=True)
        except OSError:
            pass
        self._persist_history()
        self._broadcast("queue_updated", {"active_job_id": active, "queued_ids": queued_ids})
        return True

    def stop(self, job_id: str, mode: str = "graceful") -> dict[str, Any]:
        if mode not in {"graceful", "force"}:
            raise ValueError("stop mode must be 'graceful' or 'force'")
        process_to_signal: subprocess.Popen | None = None
        do_force = False

        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(job_id)
            status = job["status"]
            if status == "queued":
                if job_id in self._queue:
                    self._queue.remove(job_id)
                self._secret_envs.pop(job_id, None)
                job["status"] = "cancelled"
                job["stage"] = "cancelled"
                job["finished_at"] = utc_now_iso()
                tracker = self._trackers.pop(job_id, None)
                self._last_progress_emit.pop(job_id, None)
                if tracker is not None:
                    tracker.finalize("cancelled")
                    job["progress"] = tracker.snapshot(job_status="cancelled")
                public_job = self._public_job_unlocked(job_id)
                queued_ids = list(self._queue)
                active = self._active_job_id
                self._persist_history()
                self._broadcast("job_updated", public_job)
                self._broadcast("queue_updated", {"active_job_id": active, "queued_ids": queued_ids})
                return public_job

            if status not in {"running", "stopping"} or self._active_job_id != job_id:
                return self._public_job_unlocked(job_id)

            job["stop_requests"] = int(job.get("stop_requests", 0)) + 1
            do_force = mode == "force" or status == "stopping"
            job["status"] = "stopping"
            job["stage"] = "force-stopping" if do_force else "stopping"
            process_to_signal = self._active_process
            public_job = self._public_job_unlocked(job_id)

        self._broadcast("job_updated", public_job)
        if process_to_signal is not None and process_to_signal.poll() is None:
            if do_force:
                terminate_process_tree(process_to_signal)
            else:
                self._send_graceful_interrupt(process_to_signal)
                self._schedule_stop_escalation(job_id, process_to_signal)
        return public_job

    def _schedule_stop_escalation(self, job_id: str, process: subprocess.Popen) -> None:
        """Escalate a stuck graceful stop to full process-tree termination after a short grace period."""
        def _watch() -> None:
            deadline = time.monotonic() + GRACEFUL_STOP_ESCALATION_SECONDS
            while time.monotonic() < deadline:
                if process.poll() is not None or self._shutdown.is_set():
                    return
                time.sleep(0.2)
            if process.poll() is not None:
                return
            with self._lock:
                still_same = self._active_job_id == job_id and self._active_process is process
            if still_same:
                terminate_process_tree(process)

        threading.Thread(target=_watch, name=f"job-stop-escalate-{job_id}", daemon=True).start()

    @staticmethod
    def _send_graceful_interrupt(process: subprocess.Popen) -> None:
        try:
            if os.name == "nt":
                process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                os.killpg(process.pid, signal.SIGINT)
        except (OSError, ProcessLookupError, ValueError):
            terminate_process_tree(process)

    def _worker_loop(self) -> None:
        while not self._shutdown.is_set():
            next_job_id: str | None = None
            with self._lock:
                if self._queue:
                    next_job_id = self._queue.pop(0)
                    self._active_job_id = next_job_id
            if next_job_id is None:
                self._wake.wait(timeout=0.5)
                self._wake.clear()
                continue
            try:
                self._execute_job(next_job_id)
            finally:
                with self._lock:
                    self._active_job_id = None
                    self._active_process = None
                    self._secret_envs.pop(next_job_id, None)
                    queued_ids = list(self._queue)
                self._broadcast("queue_updated", {"active_job_id": None, "queued_ids": queued_ids})

    def _execute_job(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job["status"] == "cancelled":
                return
            job["status"] = "running"
            job["stage"] = job["command"]
            job["started_at"] = utc_now_iso()
            argv = list(job["argv"])
            project_dir = job["project_dir"]
            workspace_dir = job["workspace_dir"]
            log_file = Path(job["log_file"])
            raw_overrides = dict(self._secret_envs.get(job_id) or {})
            public_job = self._public_job_unlocked(job_id)
            queued_ids = list(self._queue)

        self._persist_history()
        self._broadcast("job_updated", public_job)
        self._broadcast("queue_updated", {"active_job_id": job_id, "queued_ids": queued_ids})

        env = dict(os.environ)
        env["SUBTITLE_TRANSLATION_PROJECT_DIR"] = project_dir
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env.update(raw_overrides)

        cmd = [
            self.python_executable,
            "-m",
            self.runner_module,
            "--project-dir",
            project_dir,
            *argv,
        ]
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

        error_text: str | None = None
        try:
            process = subprocess.Popen(cmd, **popen_kwargs)
            with self._lock:
                self._active_process = process
            with log_file.open("w", encoding="utf-8", errors="replace") as log_handle:
                assert process.stdout is not None
                try:
                    for line in _iter_stream_lines(process.stdout):
                        log_handle.write(line + "\n")
                        log_handle.flush()
                        self._record_log_line(job_id, line)
                finally:
                    process.stdout.close()
            returncode = int(process.wait())
        except OSError as error:
            error_text = f"无法启动子进程: {error}"
            self._record_log_line(job_id, error_text)
            returncode = 1
        except Exception as error:
            error_text = f"任务执行异常: {type(error).__name__}: {error}"
            self._record_log_line(job_id, error_text)
            returncode = 1

        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            was_stopping = job["status"] == "stopping" or int(job.get("stop_requests", 0)) > 0
            job["exit_code"] = returncode
            job["finished_at"] = utc_now_iso()
            if was_stopping and returncode != 0:
                job["status"] = "cancelled"
                job["stage"] = "cancelled"
            elif returncode == 0:
                job["status"] = "succeeded"
                job["stage"] = "done"
            else:
                job["status"] = "failed"
                job["error"] = error_text or f"退出码 {returncode}"
            tracker = self._trackers.pop(job_id, None)
            self._last_progress_emit.pop(job_id, None)
            if tracker is not None:
                tracker.finalize(job["status"])
                job["progress"] = tracker.snapshot(job_status=job["status"])
            public_job = self._public_job_unlocked(job_id)

        self._persist_history()
        self._broadcast("job_updated", public_job)

    def _record_log_line(self, job_id: str, raw_line: str) -> None:
        stage_changed = False
        output_changed = False
        progress_emit = False
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            idx = int(job.get("log_count", 0))
            entry = parse_log_line(raw_line, idx)
            job["log_count"] = idx + 1
            buf = self._log_buffers.setdefault(job_id, deque(maxlen=MAX_IN_MEMORY_LOGS))
            buf.append(entry)

            stage = entry.get("stage") or ""
            if stage and stage not in {"run"} and job["status"] == "running" and job.get("stage") != stage:
                job["stage"] = stage
                stage_changed = True

            tracker = self._trackers.get(job_id)
            if tracker is not None and job["status"] == "running":
                tr_stage_chg, tr_prog_chg = tracker.feed_entry(entry)
                if tr_stage_chg or tr_prog_chg:
                    snap = tracker.snapshot(job_status=job["status"])
                    job["progress"] = snap
                    cur_st = str(snap.get("current_stage") or "")
                    if cur_st and job.get("stage") != cur_st:
                        job["stage"] = cur_st
                        stage_changed = True
                    now = time.monotonic()
                    last_emit = self._last_progress_emit.get(job_id, 0.0)
                    if tr_stage_chg or (now - last_emit) >= 0.35:
                        self._last_progress_emit[job_id] = now
                        progress_emit = True

            marker = OUTPUT_MARKER_RE.match(entry["text"].strip())
            if marker:
                out_key = marker.group(1)
                out_val = marker.group(2).strip()
                job["outputs"][out_key] = out_val
                if out_val and out_key in {
                    "OUTPUT_ASS",
                    "OUTPUT_JSON",
                    "OUTPUT_VIDEO",
                    "OUTPUT_BURNED",
                    "OUTPUT_GLOSSARY",
                    "OUTPUT_SUBTITLE",
                }:
                    try:
                        out_path = Path(out_val)
                        derived_dir = str(out_path if out_path.is_dir() else out_path.parent)
                        if derived_dir and job.get("output_dir") != derived_dir:
                            job["output_dir"] = derived_dir
                    except OSError:
                        pass
                output_changed = True
            elif not job.get("output_dir"):
                run_log_match = RUN_LOG_PATH_RE.search(entry.get("message") or "")
                if run_log_match:
                    try:
                        log_target = Path(run_log_match.group(1).strip())
                        if log_target.name == "subtitle-translation.log":
                            job["output_dir"] = str(log_target.parent)
                            output_changed = True
                    except OSError:
                        pass
            public_job = self._public_job_unlocked(job_id) if (stage_changed or output_changed or progress_emit) else None

        self._broadcast("job_log", {"job_id": job_id, "entry": entry})
        if public_job is not None:
            self._broadcast("job_updated", public_job)

    def shutdown(self) -> None:
        self._shutdown.set()
        self._wake.set()
        with self._lock:
            proc = self._active_process
        if proc is not None and proc.poll() is None:
            terminate_process_tree(proc)
        self._worker.join(timeout=3.0)
