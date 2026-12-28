"""Serial job queue, isolated subprocess runner, and SSE event hub."""

from __future__ import annotations

import contextlib
import os
import queue
import signal
import subprocess
import threading
import time
import uuid
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from ..artifacts import read_json_object
from ..events import EVENT_LOG_ENV_VAR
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
    apply_job_output,
    build_command_argv,
    build_worker_popen_kwargs,
    default_gui_state_dir,
    drain_event_file,
    parse_log_line,
    preview_stage_plan,
    read_log_file_entries,
    resolve_worker_python_executable,
    sanitize_env_overrides,
    strip_ansi,
    utc_now_iso,
)
from .job_store import JobStore
from .progress_tracker import (
    StageProgressTracker,
    reconstruct_progress_from_events,
    reconstruct_progress_from_log,
)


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
        self.db_file = self.state_dir / "jobs.sqlite3"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.store = JobStore(self.db_file)

        self.python_executable = resolve_worker_python_executable(python_executable)
        self.runner_module = runner_module

        self._lock = threading.RLock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._queue: list[str] = []
        self._secret_envs: dict[str, dict[str, str]] = {}
        self._log_buffers: dict[str, deque[dict[str, Any]]] = {}
        self._event_counts: dict[str, int] = {}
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
        if self.state_file.is_file() and self.store.job_count() == 0:
            self.store.migrate_from_legacy_json(self.state_file)
        rows = self.store.load_jobs(limit=MAX_HISTORY)
        for row in rows:
            item = dict(row)
            changed = False
            if item.get("status") in {"queued", "running", "stopping"}:
                item["status"] = "interrupted"
                item["finished_at"] = item.get("finished_at") or utc_now_iso()
                item["error"] = "GUI 服务重启前任务未完成"
                changed = True
            self._jobs[item["id"]] = item
            self._order.append(item["id"])
            if changed:
                self.store.upsert_job(item)

    def _persist_job(self, job_id: str, *, seq: int | None = None) -> None:
        with self._lock:
            if job_id not in self._jobs:
                return
            snap = self._public_job_unlocked(job_id)
        with contextlib.suppress(OSError):
            self.store.upsert_job(snap, seq=seq)

    def _persist_history(self) -> None:
        with self._lock:
            rows = [self._public_job_unlocked(job_id) for job_id in self._order[:MAX_HISTORY] if job_id in self._jobs]
        for row in rows:
            self.store.upsert_job(row)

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
                with contextlib.suppress(queue.Empty):
                    sub.get_nowait()
                with contextlib.suppress(queue.Full):
                    sub.put_nowait(message)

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

        stored_events = self.store.list_events(job_id, offset=0, limit=2000).get("events") or []
        reconstructed = (
            reconstruct_progress_from_events(stored_events, command, status)
            if stored_events
            else None
        ) or reconstruct_progress_from_log(log_file, command, status)
        if reconstructed is not None:
            with self._lock:
                if job_id in self._jobs and not self._jobs[job_id].get("progress"):
                    self._jobs[job_id]["progress"] = reconstructed
            return reconstructed
        return None

    def get_job_events(self, job_id: str, *, offset: int = 0, limit: int = 500) -> dict[str, Any]:
        with self._lock:
            if job_id not in self._jobs:
                raise KeyError(job_id)
        return self.store.list_events(job_id, offset=offset, limit=limit)

    def get_job_metrics(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            if job_id not in self._jobs:
                raise KeyError(job_id)
        return self.store.get_job_metrics(job_id)

    def get_telemetry_summary(self, *, limit_jobs: int = 100) -> dict[str, Any]:
        return self.store.get_telemetry_summary(limit_jobs=limit_jobs)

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
                return {"job_id": job_id, "total": len(mem_list), "offset": offset, "entries": mem_list[offset : offset + limit]}
        return read_log_file_entries(job_id, log_file, offset=offset, limit=limit, tail=tail)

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
        event_file = self.logs_dir / f"{job_id}.events.jsonl"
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
            "event_file": str(event_file),
            "log_count": 0,
            "stop_requests": 0,
            "batch_report_path": str(_expected_batch_report_path(params, work_root)) if command == "batch" else None,
        }

        pruned_ids: list[str] = []
        with self._lock:
            self._jobs[job_id] = job
            self._order.insert(0, job_id)
            self._queue.append(job_id)
            self._secret_envs[job_id] = raw_env
            self._log_buffers[job_id] = deque(maxlen=MAX_IN_MEMORY_LOGS)
            self._event_counts[job_id] = 0
            self._trackers[job_id] = tracker
            while len(self._order) > MAX_HISTORY:
                removed = self._order.pop()
                if removed != self._active_job_id and removed not in self._queue:
                    self._jobs.pop(removed, None)
                    self._log_buffers.pop(removed, None)
                    self._event_counts.pop(removed, None)
                    pruned_ids.append(removed)
            public_job = self._public_job_unlocked(job_id)
            queued_ids = list(self._queue)
        self.store.upsert_job(public_job, seq=self.store.next_seq())
        for removed in pruned_ids:
            self.store.delete_job(removed)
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
            self._event_counts.pop(job_id, None)
            self._trackers.pop(job_id, None)
            self._last_progress_emit.pop(job_id, None)
            log_path = Path(job["log_file"])
            event_path = Path(job.get("event_file") or (self.logs_dir / f"{job_id}.events.jsonl"))
            queued_ids = list(self._queue)
            active = self._active_job_id
        with contextlib.suppress(OSError):
            log_path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            event_path.unlink(missing_ok=True)
        self.store.delete_job(job_id)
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
                self._persist_job(job_id)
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
            event_file = Path(job.get("event_file") or (self.logs_dir / f"{job_id}.events.jsonl"))
            raw_overrides = dict(self._secret_envs.get(job_id) or {})
            public_job = self._public_job_unlocked(job_id)
            queued_ids = list(self._queue)

        self._persist_job(job_id)
        self._broadcast("job_updated", public_job)
        self._broadcast("queue_updated", {"active_job_id": job_id, "queued_ids": queued_ids})

        env = dict(os.environ)
        env["SUBTITLE_TRANSLATION_PROJECT_DIR"] = project_dir
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        env[EVENT_LOG_ENV_VAR] = str(event_file)
        env.update(raw_overrides)

        cmd = [
            self.python_executable,
            "-m",
            self.runner_module,
            "--project-dir",
            project_dir,
            *argv,
        ]
        popen_kwargs = build_worker_popen_kwargs(workspace_dir, env)

        error_text: str | None = None
        event_offset = [0]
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
                        self._drain_event_file(job_id, event_file, event_offset)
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
        self._drain_event_file(job_id, event_file, event_offset)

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

        self._persist_job(job_id)
        self._broadcast("job_updated", public_job)

    def _drain_event_file(self, job_id: str, event_file: Path, offset_box: list[int]) -> None:
        for event in drain_event_file(event_file, offset_box):
            self._record_structured_event(job_id, event)

    def _update_tracker_unlocked(
        self,
        job_id: str,
        job: dict[str, Any],
        tr_stage_chg: bool,
        tr_prog_chg: bool,
        throttle_sec: float,
    ) -> tuple[bool, bool]:
        if not (tr_stage_chg or tr_prog_chg):
            return False, False
        tracker = self._trackers.get(job_id)
        if tracker is None:
            return False, False
        snap = tracker.snapshot(job_status=job["status"])
        job["progress"] = snap
        cur_st = str(snap.get("current_stage") or "")
        stage_changed = bool(cur_st and job.get("stage") != cur_st)
        if stage_changed:
            job["stage"] = cur_st
        now = time.monotonic()
        progress_emit = tr_stage_chg or (now - self._last_progress_emit.get(job_id, 0.0)) >= throttle_sec
        if progress_emit:
            self._last_progress_emit[job_id] = now
        return stage_changed, progress_emit

    def _record_structured_event(self, job_id: str, event: Mapping[str, Any]) -> None:
        stage_changed = output_changed = progress_emit = False
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            seq = int(self._event_counts.get(job_id, 0))
            self._event_counts[job_id] = seq + 1
            tracker = self._trackers.get(job_id)
            if tracker is not None and job["status"] == "running":
                tr_st, tr_pr = tracker.feed_event(event)
                stage_changed, progress_emit = self._update_tracker_unlocked(job_id, job, tr_st, tr_pr, 0.25)
            if str(event.get("kind") or "") == "artifact":
                data = event.get("data")
                if isinstance(data, Mapping):
                    output_changed = apply_job_output(job, str(data.get("key") or ""), str(data.get("path") or ""))
            public_job = self._public_job_unlocked(job_id) if (stage_changed or output_changed or progress_emit) else None

        self.store.append_event(job_id, seq, event)
        self._broadcast("job_event", {"job_id": job_id, "event": {"seq": seq, **dict(event)}})
        if public_job is not None:
            self._broadcast("job_updated", public_job)

    def _record_log_line(self, job_id: str, raw_line: str) -> None:
        stage_changed = output_changed = progress_emit = False
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return
            idx = int(job.get("log_count", 0))
            entry = parse_log_line(raw_line, idx)
            job["log_count"] = idx + 1
            self._log_buffers.setdefault(job_id, deque(maxlen=MAX_IN_MEMORY_LOGS)).append(entry)
            stage = entry.get("stage") or ""
            if stage and stage not in {"run"} and job["status"] == "running" and job.get("stage") != stage:
                job["stage"] = stage
                stage_changed = True
            tracker = self._trackers.get(job_id)
            if tracker is not None and job["status"] == "running":
                tr_st, tr_pr = tracker.feed_entry(entry)
                st_chg, progress_emit = self._update_tracker_unlocked(job_id, job, tr_st, tr_pr, 0.35)
                stage_changed = stage_changed or st_chg
            marker = OUTPUT_MARKER_RE.match(entry["text"].strip())
            if marker:
                output_changed = apply_job_output(job, marker.group(1), marker.group(2))
            elif not job.get("output_dir"):
                run_log_match = RUN_LOG_PATH_RE.search(entry.get("message") or "")
                if run_log_match:
                    with contextlib.suppress(OSError):
                        log_target = Path(run_log_match.group(1).strip())
                        if log_target.name == "subtitle-translation.log":
                            job["output_dir"] = str(log_target.parent)
                            output_changed = True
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
        self.store.close()


__all__ = [
    "ALLOWED_COMMANDS",
    "ANSI_ESCAPE_RE",
    "CONTROL_CHAR_RE",
    "GRACEFUL_STOP_ESCALATION_SECONDS",
    "LOGURU_LINE_RE",
    "MAX_HISTORY",
    "MAX_IN_MEMORY_LOGS",
    "OUTPUT_MARKER_RE",
    "RUN_LOG_PATH_RE",
    "JobManager",
    "_bool_param",
    "_check_allowed_keys",
    "_expected_batch_report_path",
    "_iter_stream_lines",
    "_job_summary",
    "_str_param",
    "build_command_argv",
    "default_gui_state_dir",
    "parse_log_line",
    "preview_stage_plan",
    "resolve_worker_python_executable",
    "sanitize_env_overrides",
    "strip_ansi",
    "utc_now_iso",
]
