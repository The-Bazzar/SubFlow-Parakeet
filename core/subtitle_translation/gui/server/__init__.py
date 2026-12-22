"""Local loopback FastAPI + WebSocket daemon for the SubFlow Parakeet v4 desktop workbench."""

from __future__ import annotations

from .app import create_app, main
from .state import ServerState

__all__ = ["ServerState", "create_app", "main"]
