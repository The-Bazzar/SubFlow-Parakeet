"""FastAPI application factory, loopback auth guard, WebSocket hub, and uvicorn runner."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import secrets
import socket
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Sequence

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ... import __version__
from . import routes_config, routes_jobs, routes_media, routes_system, routes_workspace
from .state import ServerState

logger = logging.getLogger(__name__)

_ALLOWED_ORIGIN_PREFIXES = (
    "http://127.0.0.1:",
    "http://localhost:",
    "http://[::1]:",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://",
    "app://",
    "file://",
)
_ALLOWED_EXACT_ORIGINS = {
    "null",
    "http://127.0.0.1",
    "http://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://localhost",
}


def _is_origin_allowed(origin: str) -> bool:
    if not origin:
        return True
    cleaned = origin.strip().lower()
    if cleaned in _ALLOWED_EXACT_ORIGINS:
        return True
    return any(cleaned.startswith(prefix) for prefix in _ALLOWED_ORIGIN_PREFIXES)


def _token_valid(expected: str, supplied: str | None) -> bool:
    if not supplied:
        return False
    return secrets.compare_digest(expected, supplied.strip())


def create_app(state: ServerState) -> FastAPI:
    """Create the authenticated loopback FastAPI app wired to ``state``."""

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        state.attach_loop(asyncio.get_running_loop())
        try:
            yield
        finally:
            state.detach_and_shutdown()

    app = FastAPI(
        title="SubFlow Parakeet v4 Local Daemon",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=_lifespan,
    )
    app.state.server_state = state

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^(https?://(127\.0\.0\.1|localhost|\[::1\]|tauri\.localhost)(:\d+)?|tauri://.*|app://.*|file://.*|null)$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def _auth_and_origin_guard(request: Request, call_next):
        origin = request.headers.get("origin", "")
        if origin and not _is_origin_allowed(origin):
            return JSONResponse(status_code=403, content={"detail": "Forbidden origin"})
        if request.method == "OPTIONS" or request.url.path == "/api/health":
            return await call_next(request)
        supplied = request.headers.get("x-subflow-token") or request.query_params.get("token")
        if not _token_valid(state.token, supplied):
            return JSONResponse(status_code=401, content={"detail": "Invalid or missing X-SubFlow-Token"})
        return await call_next(request)

    @app.get("/api/health")
    def liveness() -> dict[str, Any]:
        return {"ok": True, "version": __version__, "pid": os.getpid()}

    @app.post("/api/lifecycle/shutdown")
    def lifecycle_shutdown() -> dict[str, Any]:
        threading.Timer(0.02, state.request_server_exit).start()
        return {"ok": True, "shutting_down": True}

    @app.websocket("/ws/events")
    async def events_websocket(ws: WebSocket) -> None:
        origin = ws.headers.get("origin", "")
        if origin and not _is_origin_allowed(origin):
            await ws.close(code=1008)
            return
        token = ws.query_params.get("token") or ws.headers.get("x-subflow-token")
        if not _token_valid(state.token, token):
            await ws.close(code=1008)
            return

        await ws.accept()
        client_q = state.register_ws_client()
        try:
            await ws.send_json({"type": "connected", "version": __version__})
            while not state._shutdown_requested.is_set():
                try:
                    event = await asyncio.wait_for(client_q.get(), timeout=20.0)
                    if isinstance(event, dict) and event.get("type") == "_shutdown":
                        await ws.close(code=1001)
                        break
                    await ws.send_json(event)
                except asyncio.TimeoutError:
                    if state._shutdown_requested.is_set():
                        await ws.close(code=1001)
                        break
                    await ws.send_json({"type": "ping"})
        except (WebSocketDisconnect, RuntimeError):
            logger.debug("v4 WebSocket client disconnected")
        finally:
            state.unregister_ws_client(client_q)

    app.include_router(routes_jobs.router)
    app.include_router(routes_workspace.router)
    app.include_router(routes_media.router)
    app.include_router(routes_config.router)
    app.include_router(routes_system.router)
    return app


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return True
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return code.value == STILL_ACTIVE
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _start_parent_watchdog(parent_pid: int, state: ServerState) -> None:
    if parent_pid <= 0:
        return

    def _watch() -> None:
        while not state._shutdown_requested.is_set():
            time.sleep(2.0)
            if not _is_pid_alive(parent_pid):
                logger.info("Parent PID %s exited; shutting down local daemon.", parent_pid)
                state.request_server_exit()
                return

    threading.Thread(target=_watch, name="v4-parent-watchdog", daemon=True).start()


def _bind_loopback_socket(host: str, port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.listen(128)
    return sock


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="subtitle_translation.gui.server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--token", default="")
    parser.add_argument("--project-dir", default="")
    parser.add_argument("--workspace", default="")
    parser.add_argument("--parent-pid", type=int, default=0)
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.host not in {"127.0.0.1", "localhost"}:
        parser.error("For security, v4 local daemon only binds to 127.0.0.1 / localhost.")

    project_dir = Path(
        args.project_dir or os.environ.get("SUBTITLE_TRANSLATION_PROJECT_DIR") or os.getcwd()
    ).expanduser().resolve()
    workspace_dir = Path(args.workspace).expanduser().resolve() if args.workspace else None
    token = args.token.strip() or secrets.token_urlsafe(32)

    state = ServerState(project_dir=project_dir, workspace_dir=workspace_dir, token=token)
    app = create_app(state)

    import uvicorn

    sock = _bind_loopback_socket(args.host, args.port)
    actual_port = sock.getsockname()[1]

    config = uvicorn.Config(
        app,
        host=args.host,
        port=actual_port,
        log_level="warning",
        timeout_graceful_shutdown=1,
    )
    server = uvicorn.Server(config)
    state._uvicorn_server = server

    _start_parent_watchdog(args.parent_pid, state)

    ready_line = json.dumps(
        {
            "event": "ready",
            "url": f"http://{args.host}:{actual_port}",
            "port": actual_port,
            "token": token,
            "pid": os.getpid(),
            "version": __version__,
        },
        ensure_ascii=False,
    )
    print(ready_line, flush=True)

    try:
        server.run(sockets=[sock])
    finally:
        sock.close()
    return 0
