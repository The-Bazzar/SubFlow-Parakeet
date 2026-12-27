"""Serial job queue, isolated subprocess runner, and SSE event hub."""

from __future__ import annotations

import json
import os
import queue
import signal
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..artifacts import atomic_write_json, read_json_object
from ..process import terminate_process_tree
from .env_schema import is_secret_key
from .job_planner import (
    ALLOWED_COMMANDS,
    ANSI_ESCAPE_RE,
    CONTROL_CHAR_RE,
    GRACEFUL_STOP_ESCALATION_SECONDS,
    LOGURU_LINE_RE,
    MAX_HISTORY,
    MAX_IN_MEMORY_LOGS,
    OUTPUT_MARKER_RE,
    RUN_LOG_PATH_RE,
    _bool_param,
    _check_allowed_keys,
    _expected_batch_report_path,
    _iter_stream_lines,
    _job_summary,
    _str_param,
    build_command_argv,
    default_gui_state_dir,
    parse_log_line,
    preview_stage_plan,
    resolve_worker_python_executable,
    sanitize_env_overrides,
    strip_ansi,
    utc_now_iso,
)
from .progress_tracker import StageProgressTracker, reconstruct_progress_from_log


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
