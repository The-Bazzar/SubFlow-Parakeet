"""Shared runtime state and WebSocket event fan-out hub for the v4 local daemon."""

from __future__ import annotations

import asyncio
import logging
import os
import queue
import secrets
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any

from ...config import ProjectConfig, resolve_harness_effort, resolve_harness_model
from .. import config_api, harness_account, probe_cache, tool_updater
from ..harness_account import HarnessAuthManager
from ..harness_installer import HarnessInstallManager
from ..jobs import JobManager, default_gui_state_dir
from ..settings import (
    DesktopSettings,
    clamp_ui_zoom,
    load_desktop_settings,
    resolve_default_workspace,
    save_desktop_settings,
)
from ..theme import normalize_theme_mode, read_windows_system_accent
from .path_guard import validate_local_directory

logger = logging.getLogger(__name__)


class ServerState:
    """Thread-safe container shared across FastAPI route modules."""

    def __init__(
        self,
        *,
        project_dir: Path,
        workspace_dir: Path | None = None,
        token: str | None = None,
        state_dir: Path | None = None,
        persist_settings: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        self.token = token or secrets.token_urlsafe(32)
        self.persist_settings = persist_settings
        self.settings: DesktopSettings = load_desktop_settings()

        resolved_project = Path(project_dir).expanduser().resolve()
        self.project_dir: Path = resolved_project
        self.workspace_dir: Path = resolve_default_workspace(resolved_project, workspace_dir)
        os.environ["SUBTITLE_TRANSLATION_PROJECT_DIR"] = str(self.project_dir)

        self.settings.project_dir = str(self.project_dir)
        self.settings.workspace_dir = str(self.workspace_dir)

        effective_state_dir = state_dir or default_gui_state_dir()
        self.job_manager = JobManager(state_dir=effective_state_dir)
        self.harness_auth = HarnessAuthManager()
        self.harness_installer = HarnessInstallManager()

        self.health_snapshot: dict[str, Any] = {}
        self.health_loading: bool = False
        self._health_thread: threading.Thread | None = None
        self._health_cache_age: float = float("inf")
        self._bg_harness_refreshing: set[str] = set()

        if self.persist_settings:
            fp = probe_cache.compute_env_fingerprint(self.project_dir, self.workspace_dir)
            cached_health, age = probe_cache.get_cached_probe("env_health", fp)
            if isinstance(cached_health, dict) and cached_health:
                self.health_snapshot = cached_health
                self._health_cache_age = age

        self._loop: asyncio.AbstractEventLoop | None = None
        self._ws_clients: set[asyncio.Queue[dict[str, Any]]] = set()
        self._job_sub: queue.Queue[dict[str, Any]] | None = None
        self._bridge_stop = threading.Event()
        self._bridge_thread: threading.Thread | None = None
        self._shutdown_requested = threading.Event()
        self._uvicorn_server: Any = None

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind the running asyncio loop and start forwarding JobManager events."""
        with self._lock:
            self._loop = loop
            if self._bridge_thread is not None and self._bridge_thread.is_alive():
                return
            self._bridge_stop.clear()
            self._job_sub = self.job_manager.subscribe()
            self._bridge_thread = threading.Thread(
                target=self._job_event_pump,
                name="v4-job-event-pump",
                daemon=True,
            )
            self._bridge_thread.start()

        # Pre-warm environment health probe on real desktop daemon startup (silent SWR when cache is warm)
        if self.persist_settings:
            if not self.health_snapshot:
                self.trigger_health_refresh(silent=False)
            elif self._health_cache_age > 300.0:
                self.trigger_health_refresh(silent=True)

    def detach_and_shutdown(self) -> None:
        """Stop background pump and gracefully shut down JobManager."""
        self._shutdown_requested.set()
        self._bridge_stop.set()
        with self._lock:
            sub = self._job_sub
            self._job_sub = None
        if sub is not None:
            try:
                sub.put_nowait({"type": "_stop"})
            except queue.Full:
                logger.debug("Job event stop sentinel queue full")
            self.job_manager.unsubscribe(sub)
        from . import routes_media

        routes_media.close_all_preview_streams()
        self.harness_auth.cancel_all()
        self.harness_installer.cancel_all()
        self.job_manager.shutdown()

    def request_server_exit(self) -> None:
        """Ask the running uvicorn server (if attached) to exit cleanly and drop open WS clients."""
        self._shutdown_requested.set()
        self.broadcast({"type": "_shutdown"})
        srv = self._uvicorn_server
        if srv is not None:
            srv.should_exit = True

    def register_ws_client(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=1024)
        with self._lock:
            self._ws_clients.add(q)
        return q

    def unregister_ws_client(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._ws_clients.discard(q)

    def broadcast(self, event: dict[str, Any]) -> None:
        """Thread-safe non-blocking push to every connected WebSocket subscriber."""
        with self._lock:
            loop = self._loop
            clients = list(self._ws_clients)
        if loop is None or loop.is_closed() or not clients:
            return
        is_log_event = isinstance(event, dict) and event.get("type") == "job_log"

        def _deliver() -> None:
            for client_q in clients:
                # Reserve headroom in each client queue so high-volume log bursts never evict job/health control events
                if is_log_event and client_q.qsize() >= 768:
                    continue
                try:
                    client_q.put_nowait(event)
                except asyncio.QueueFull:
                    try:
                        client_q.get_nowait()
                        client_q.put_nowait(event)
                    except (asyncio.QueueEmpty, asyncio.QueueFull):
                        logger.debug("Dropped overflow WS event for slow client")

        try:
            loop.call_soon_threadsafe(_deliver)
        except RuntimeError:
            logger.debug("Skipped WS broadcast after event loop closed")

    def _job_event_pump(self) -> None:
        sub = self._job_sub
        if sub is None:
            return
        while not self._bridge_stop.is_set():
            try:
                raw = sub.get(timeout=0.5)
            except queue.Empty:
                continue
            if not isinstance(raw, dict) or raw.get("type") == "_stop":
                break
            ev_type = str(raw.get("type") or raw.get("event") or "job_event")
            raw_inner = raw.get("data")
            inner: dict[str, Any] = raw_inner if isinstance(raw_inner, dict) else raw

            refresh_env_after = False
            if ev_type in {"log", "job_log"}:
                job_id = str(inner.get("job_id") or raw.get("job_id") or "")
                entry = inner.get("entry") or inner.get("line") or raw.get("entry") or raw.get("line")
                payload: dict[str, Any] = {
                    "type": "job_log",
                    "job_id": job_id,
                    "entry": entry,
                    "line": entry,
                }
            elif ev_type == "job_updated":
                job_dict = inner if "id" in inner else (raw.get("job") if isinstance(raw.get("job"), dict) else None)
                job_id = str((job_dict or {}).get("id") or inner.get("job_id") or raw.get("job_id") or "")
                payload = {
                    "type": "job_updated",
                    "job_id": job_id,
                    "job": job_dict,
                }
                if isinstance(job_dict, dict):
                    if isinstance(job_dict.get("progress"), dict):
                        payload["progress"] = job_dict["progress"]
                    if (
                        str(job_dict.get("status") or "") == "succeeded"
                        and str(job_dict.get("command") or "") in {"setup-asr", "setup-mfa", "init"}
                    ):
                        refresh_env_after = True
            elif ev_type == "job_event":
                job_id = str(inner.get("job_id") or raw.get("job_id") or "")
                payload = {
                    "type": "job_event",
                    "job_id": job_id,
                    "event": inner.get("event"),
                }
            elif ev_type == "queue_updated":
                payload = {
                    "type": "queue_updated",
                    "active_job_id": inner.get("active_job_id"),
                    "queued_ids": list(inner.get("queued_ids") or []),
                }
                job_id = ""
            else:
                payload = dict(raw)
                payload["type"] = ev_type
                job_id = str(payload.get("job_id") or inner.get("job_id") or "")

            if ev_type not in {"log", "job_log"} and job_id and "progress" not in payload:
                prog = self.job_manager.get_job_progress(job_id)
                if prog is not None:
                    payload["progress"] = prog
            self.broadcast(payload)
            if refresh_env_after and self.persist_settings:
                self.invalidate_caches("env_health", "local_tools")
                self.trigger_health_refresh(silent=False)

    def trigger_health_refresh(self, *, silent: bool = False) -> bool:
        """Run inspect_environment on a background thread and broadcast partial/final updates."""
        with self._lock:
            if self._health_thread and self._health_thread.is_alive():
                return False
            if not silent:
                self.health_loading = True
            proj = self.project_dir
            ws = self.workspace_dir
            persist = self.persist_settings

        if not silent:
            self.broadcast({"type": "health_loading", "loading": True})

        def _worker() -> None:
            def _on_partial(partial: dict[str, Any]) -> None:
                if silent:
                    return
                with self._lock:
                    self.health_snapshot = dict(partial)
                self.broadcast({"type": "health_updated", "loading": True, "data": partial})

            try:
                result = config_api.inspect_environment(proj, ws, on_partial=_on_partial)
                with self._lock:
                    self.health_snapshot = dict(result)
                    self.health_loading = False
                    self._health_cache_age = 0.0
                if persist:
                    fp = probe_cache.compute_env_fingerprint(proj, ws)
                    probe_cache.set_cached_probe("env_health", fp, result)
                self.broadcast({"type": "health_updated", "loading": False, "data": result})
            except (OSError, ValueError, RuntimeError) as exc:
                logger.warning("Environment health refresh failed: %s", exc)
                with self._lock:
                    self.health_loading = False
                if not silent:
                    self.broadcast({"type": "health_updated", "loading": False, "error": str(exc)})

        t = threading.Thread(target=_worker, name="v4-health-probe", daemon=True)
        with self._lock:
            self._health_thread = t
        t.start()
        return True

    def get_or_refresh_harness_account(
        self,
        canonical: str,
        *,
        include_models: bool = False,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Return harness account status using SWR disk/memory cache when persistent mode is active."""
        proj = self.project_dir
        ws = self.workspace_dir
        cache_key = f"harness_account:{canonical}"
        fp = probe_cache.compute_env_fingerprint(proj, ws) if self.persist_settings else ""

        if self.persist_settings and not force_refresh:
            cached, age = probe_cache.get_cached_probe(cache_key, fp, max_age_sec=900.0)
            if isinstance(cached, dict) and (not include_models or cached.get("_models_loaded")):
                # Always overlay live model/effort values from .env (< 1ms)
                try:
                    cfg = ProjectConfig.load(proj, ws)
                    cached["current_model"] = resolve_harness_model(cfg.values, canonical)
                    cached["current_effort"] = resolve_harness_effort(cfg.values, canonical)
                except OSError:
                    pass
                cached.pop("_models_loaded", None)
                if age > 120.0:
                    self._schedule_bg_harness_refresh(canonical, include_models=True)
                return cached

        info = harness_account.inspect_harness_account(
            proj,
            ws,
            canonical,
            include_models=include_models,
            force_refresh=force_refresh,
        )
        if self.persist_settings:
            to_store = dict(info)
            to_store["_models_loaded"] = bool(include_models or info.get("models"))
            probe_cache.set_cached_probe(cache_key, fp, to_store)
        return info

    def _schedule_bg_harness_refresh(self, canonical: str, *, include_models: bool = True) -> None:
        with self._lock:
            if canonical in self._bg_harness_refreshing:
                return
            self._bg_harness_refreshing.add(canonical)
            proj = self.project_dir
            ws = self.workspace_dir
            persist = self.persist_settings

        def _worker() -> None:
            try:
                info = harness_account.inspect_harness_account(
                    proj,
                    ws,
                    canonical,
                    include_models=include_models,
                    force_refresh=True,
                )
                if persist:
                    fp = probe_cache.compute_env_fingerprint(proj, ws)
                    to_store = dict(info)
                    to_store["_models_loaded"] = bool(include_models or info.get("models"))
                    probe_cache.set_cached_probe(f"harness_account:{canonical}", fp, to_store)
                info["auth_session"] = self.harness_auth.get_session(canonical)
                self.broadcast({"type": "harness_account_updated", "provider": canonical, "account": info})
            except (OSError, ValueError, RuntimeError) as exc:
                logger.debug("Background harness refresh failed for %s: %s", canonical, exc)
            finally:
                with self._lock:
                    self._bg_harness_refreshing.discard(canonical)

        threading.Thread(target=_worker, name=f"v4-harness-swr-{canonical}", daemon=True).start()

    def get_or_refresh_local_tools(self, *, force_refresh: bool = False) -> list[dict[str, Any]]:
        """Return local media tools list using SWR cache in persistent mode."""
        proj = self.project_dir
        ws = self.workspace_dir
        fp = probe_cache.compute_env_fingerprint(proj, ws) if self.persist_settings else ""
        if self.persist_settings and not force_refresh:
            cached, _age = probe_cache.get_cached_probe("local_tools", fp, max_age_sec=300.0)
            if isinstance(cached, list) and cached:
                return cached
        tools = tool_updater.inspect_local_tools(proj, ws)
        if self.persist_settings:
            probe_cache.set_cached_probe("local_tools", fp, tools)
        return tools

    def invalidate_caches(self, *prefixes: str) -> None:
        if self.persist_settings:
            probe_cache.invalidate_probe_cache(*prefixes)

    def settings_dict(self) -> dict[str, Any]:
        with self._lock:
            data = asdict(self.settings)
            data["project_dir"] = str(self.project_dir)
            data["workspace_dir"] = str(self.workspace_dir)
            data["windows_accent"] = read_windows_system_accent()
            return data

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        dir_changed = False
        with self._lock:
            if "workspace_dir" in patch and patch["workspace_dir"]:
                cand = validate_local_directory(str(patch["workspace_dir"]))
                if cand != self.workspace_dir:
                    dir_changed = True
                self.workspace_dir = cand
                self.settings.workspace_dir = str(cand)
            if "project_dir" in patch and patch["project_dir"]:
                cand = validate_local_directory(str(patch["project_dir"]))
                if cand != self.project_dir:
                    dir_changed = True
                self.project_dir = cand
                self.settings.project_dir = str(cand)
                os.environ["SUBTITLE_TRANSLATION_PROJECT_DIR"] = str(cand)
            if "theme" in patch:
                self.settings.theme = normalize_theme_mode(str(patch["theme"]))
            if "accent_preset" in patch:
                self.settings.accent_preset = str(patch["accent_preset"] or "google_blue")
            if "surface_material" in patch:
                mat = str(patch["surface_material"] or "liquid").strip().lower()
                if mat in {"liquid", "frosted", "solid"}:
                    self.settings.surface_material = mat
            if "ui_font" in patch:
                self.settings.ui_font = str(patch["ui_font"] or "auto")
            if "mono_font" in patch:
                self.settings.mono_font = str(patch["mono_font"] or "auto")
            if "ui_zoom" in patch:
                self.settings.ui_zoom = clamp_ui_zoom(patch["ui_zoom"], self.settings.ui_zoom)
            if "nav_expanded" in patch:
                self.settings.nav_expanded = bool(patch["nav_expanded"])
            if "minimize_to_tray" in patch:
                self.settings.minimize_to_tray = bool(patch["minimize_to_tray"])
            if "auto_scroll_logs" in patch:
                self.settings.auto_scroll_logs = bool(patch["auto_scroll_logs"])
            if "aegisub_path" in patch:
                self.settings.aegisub_path = str(patch["aegisub_path"] or "").strip()
            if "subtitle_edit_path" in patch:
                self.settings.subtitle_edit_path = str(patch["subtitle_edit_path"] or "").strip()
            if "external_player_path" in patch:
                self.settings.external_player_path = str(patch["external_player_path"] or "").strip()
            if "onboarding_completed" in patch:
                self.settings.onboarding_completed = bool(patch["onboarding_completed"])
            if "window_width" in patch and patch["window_width"]:
                self.settings.window_width = max(860, int(patch["window_width"]))
            if "window_height" in patch and patch["window_height"]:
                self.settings.window_height = max(580, int(patch["window_height"]))
            if "window_x" in patch:
                self.settings.window_x = None if patch["window_x"] is None else int(patch["window_x"])
            if "window_y" in patch:
                self.settings.window_y = None if patch["window_y"] is None else int(patch["window_y"])
            if "window_maximized" in patch:
                self.settings.window_maximized = bool(patch["window_maximized"])
            if self.persist_settings:
                save_desktop_settings(self.settings)
            snapshot = self.settings_dict()

        self.broadcast({"type": "settings_updated", "data": snapshot})
        if dir_changed and self.persist_settings:
            self.invalidate_caches("env_health", "local_tools", "harness_account:")
            self.trigger_health_refresh(silent=False)
        return snapshot
