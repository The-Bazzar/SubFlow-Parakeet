"""Central Qt application controller connecting JobManager, config_api, and workspace_api."""

from __future__ import annotations

import os
import queue
import threading
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Signal

from ..gui import config_api, workspace_api
from ..gui.jobs import JobManager
from .settings import DesktopSettings, load_desktop_settings, resolve_default_workspace, save_desktop_settings
from .widgets import run_in_background


class AppController(QObject):
    """In-process Qt state bridge — zero HTTP, zero SSE, direct Python calls + thread-safe signals."""

    directories_changed = Signal(str, str)  # project_dir, workspace_dir
    health_partial_updated = Signal(dict)
    health_updated = Signal(dict)
    health_loading = Signal(bool)
    projects_updated = Signal(dict)
    projects_loading = Signal(bool)

    jobs_snapshot_received = Signal(dict)
    job_updated = Signal(dict)
    queue_updated = Signal(dict)
    job_log_received = Signal(str, dict)

    toast_requested = Signal(str, str)  # message, tone ("ok"|"warn"|"danger"|"info")
    open_monitor_requested = Signal(str)  # project_dir path
    switch_tab_requested = Signal(int)  # 0=deck, 1=monitor, 2=modules, 3=rack
    theme_changed = Signal(str)  # resolved "dark" | "light"
    appearance_changed = Signal(str, str)  # resolved_theme, accent_preset
    dirty_count_changed = Signal(int)  # unsaved subtitle count in MonitorTab
    queue_badge_changed = Signal(int)  # active + queued count in DeckTab

    def __init__(
        self,
        *,
        project_dir: Path,
        workspace_dir: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        os.environ["SUBTITLE_GUI_DESKTOP"] = "1"
        self.settings: DesktopSettings = load_desktop_settings()
        self.project_dir = Path(project_dir).expanduser().resolve()
        self.workspace_dir = resolve_default_workspace(self.project_dir, workspace_dir)
        self.settings.project_dir = str(self.project_dir)
        self.settings.workspace_dir = str(self.workspace_dir)

        self.health: dict[str, Any] | None = None
        self.scan_result: dict[str, Any] | None = None
        self.jobs_by_id: dict[str, dict[str, Any]] = {}
        self.job_order: list[str] = []
        self.active_job_id: str | None = None
        self.queued_ids: list[str] = []
        self._health_seq = 0
        self._dirty_subtitle_count = 0

        self.job_manager = JobManager()
        self._event_stop = threading.Event()
        self._subscriber_queue = self.job_manager.subscribe()
        self._apply_snapshot(self.job_manager.snapshot())

        self._event_thread = threading.Thread(
            target=self._pump_job_events,
            name="subtitle-qt-job-events",
            daemon=True,
        )
        self._event_thread.start()

    @property
    def accent_preset(self) -> str:
        return self.settings.accent_preset

    def _emit_queue_badge(self) -> None:
        count = (1 if self.active_job_id else 0) + len(self.queued_ids)
        self.queue_badge_changed.emit(count)

    def _apply_snapshot(self, snap: dict[str, Any]) -> None:
        self.jobs_by_id.clear()
        self.job_order.clear()
        for job in snap.get("jobs") or []:
            jid = str(job["id"])
            self.jobs_by_id[jid] = job
            self.job_order.append(jid)
        self.active_job_id = snap.get("active_job_id")
        self.queued_ids = list(snap.get("queued_ids") or [])

    def _pump_job_events(self) -> None:
        while not self._event_stop.is_set():
            try:
                item = self._subscriber_queue.get(timeout=0.25)
            except queue.Empty:
                continue
            event_type = item.get("event")
            data = item.get("data")
            if event_type == "job_updated" and isinstance(data, dict):
                jid = str(data["id"])
                self.jobs_by_id[jid] = data
                if jid not in self.job_order:
                    self.job_order.insert(0, jid)
                self.job_updated.emit(data)
            elif event_type == "queue_updated" and isinstance(data, dict):
                self.active_job_id = data.get("active_job_id")
                self.queued_ids = list(data.get("queued_ids") or [])
                self.queue_updated.emit(data)
                self._emit_queue_badge()
            elif event_type == "job_log" and isinstance(data, dict):
                job_id = str(data.get("job_id") or "")
                entry = data.get("entry")
                if job_id and isinstance(entry, dict):
                    self.job_log_received.emit(job_id, entry)

    def notify(self, message: str, tone: str = "info") -> None:
        self.toast_requested.emit(message, tone)

    def set_dirty_subtitle_count(self, count: int) -> None:
        clamped = max(0, int(count))
        if clamped != self._dirty_subtitle_count:
            self._dirty_subtitle_count = clamped
            self.dirty_count_changed.emit(clamped)

    def set_directories(self, *, project_dir: Path | None = None, workspace_dir: Path | None = None) -> None:
        changed = False
        if project_dir is not None:
            resolved = Path(project_dir).expanduser().resolve()
            if not resolved.is_dir():
                raise ValueError(f"配置根目录不存在: {resolved}")
            if resolved != self.project_dir:
                self.project_dir = resolved
                self.settings.project_dir = str(resolved)
                os.environ["SUBTITLE_TRANSLATION_PROJECT_DIR"] = str(resolved)
                changed = True
        if workspace_dir is not None:
            resolved = Path(workspace_dir).expanduser().resolve()
            if not resolved.is_dir():
                raise ValueError(f"工作区目录不存在: {resolved}")
            if resolved != self.workspace_dir:
                self.workspace_dir = resolved
                self.settings.workspace_dir = str(resolved)
                changed = True
        if changed:
            save_desktop_settings(self.settings)
            self.directories_changed.emit(str(self.project_dir), str(self.workspace_dir))
            self.refresh_health()
            self.refresh_projects()

    def refresh_health(self) -> None:
        self._health_seq += 1
        req_seq = self._health_seq
        self.health_loading.emit(True)
        project_dir = self.project_dir
        workspace_dir = self.workspace_dir

        def _on_partial(partial: dict[str, Any]) -> None:
            if req_seq != self._health_seq:
                return
            self.health = partial
            self.health_partial_updated.emit(partial)

        def _done(data: dict[str, Any]) -> None:
            if req_seq != self._health_seq:
                return
            self.health = data
            self.health_loading.emit(False)
            self.health_updated.emit(data)

        def _err(msg: str) -> None:
            if req_seq != self._health_seq:
                return
            self.health_loading.emit(False)
            self.notify(f"环境探测失败: {msg}", "danger")

        run_in_background(
            self,
            lambda: config_api.inspect_environment(project_dir, workspace_dir, on_partial=_on_partial),
            on_success=_done,
            on_error=_err,
        )

    def refresh_projects(self) -> None:
        self.projects_loading.emit(True)
        workspace_dir = self.workspace_dir

        def _done(data: dict[str, Any]) -> None:
            self.scan_result = data
            self.projects_loading.emit(False)
            self.projects_updated.emit(data)

        def _err(msg: str) -> None:
            self.projects_loading.emit(False)
            self.notify(f"扫描工作区失败: {msg}", "danger")

        run_in_background(
            self,
            lambda: workspace_api.scan_projects(workspace_dir),
            on_success=_done,
            on_error=_err,
        )

    def submit_job(
        self,
        command: str,
        params: dict[str, Any],
        *,
        env_overrides: dict[str, Any] | None = None,
        workspace_override: Path | None = None,
        switch_to_deck: bool = True,
    ) -> dict[str, Any]:
        job = self.job_manager.submit(
            command,
            params,
            project_dir=self.project_dir,
            workspace_dir=workspace_override or self.workspace_dir,
            env_overrides=env_overrides,
        )
        jid = str(job["id"])
        self.jobs_by_id[jid] = job
        if jid not in self.job_order:
            self.job_order.insert(0, jid)
        self.notify(f"已提交任务：{command} ({jid})", "ok")
        self._emit_queue_badge()
        if switch_to_deck:
            self.switch_tab_requested.emit(0)
        return job

    def stop_job(self, job_id: str, mode: str = "graceful") -> dict[str, Any]:
        res = self.job_manager.stop(job_id, mode=mode)
        self.notify("已强杀任务进程树" if mode == "force" else "已发送停止信号", "warn")
        return res

    def retry_job(self, job_id: str) -> dict[str, Any]:
        res = self.job_manager.retry(job_id)
        self.notify(f"已重新入队：{res['command']} ({res['id']})", "ok")
        return res

    def delete_job(self, job_id: str) -> bool:
        deleted = self.job_manager.delete(job_id)
        if deleted:
            self.jobs_by_id.pop(job_id, None)
            if job_id in self.job_order:
                self.job_order.remove(job_id)
            self.jobs_snapshot_received.emit(self.job_manager.snapshot())
            self._emit_queue_badge()
            self.notify("已删除任务记录", "info")
        return deleted

    def reorder_queue(self, queued_ids: list[str]) -> None:
        self.job_manager.reorder(queued_ids)
        self.jobs_snapshot_received.emit(self.job_manager.snapshot())

    def get_job_logs(self, job_id: str) -> list[dict[str, Any]]:
        data = self.job_manager.get_logs(job_id, offset=0, limit=4000)
        return list(data.get("entries") or [])

    def has_running_job(self) -> bool:
        return self.active_job_id is not None

    def save_prefs(self) -> None:
        save_desktop_settings(self.settings)

    def shutdown(self) -> None:
        if self._event_stop.is_set():
            return
        self._event_stop.set()
        self.job_manager.unsubscribe(self._subscriber_queue)
        self.job_manager.shutdown()
        self._event_thread.join(timeout=2.0)
