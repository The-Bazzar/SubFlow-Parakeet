"""Lightweight persistent Stale-While-Revalidate (SWR) cache for GUI environment/tool/harness probes.

Avoids multi-second cold WSL / CLI network roundtrips on every desktop startup and Settings open,
while automatically invalidating whenever .env, asr_runtime.json, providers.json, or cookies.txt changes.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Any

from .job_planner import default_gui_state_dir

logger = logging.getLogger(__name__)

_CACHE_VERSION = 1
_LOCK = threading.RLock()
_MEM_STORES: dict[Path, dict[str, dict[str, Any]]] = {}


def default_cache_path() -> Path:
    return default_gui_state_dir() / "probe_cache.json"


def reset_memory_cache(cache_path: Path | None = None) -> None:
    """Clear in-memory probe cache entries (useful for reloading from disk)."""
    with _LOCK:
        if cache_path is None:
            _MEM_STORES.clear()
        else:
            _MEM_STORES.pop(Path(cache_path).resolve(), None)


def _stat_sig(path: Path) -> str:
    try:
        st = path.stat()
        return f"{st.st_mtime_ns}:{st.st_size}"
    except OSError:
        return "missing"


def compute_env_fingerprint(project_dir: Path, workspace_dir: Path) -> str:
    proj = Path(project_dir).resolve()
    ws = Path(workspace_dir).resolve()
    parts = (
        str(proj),
        str(ws),
        _stat_sig(proj / ".env"),
        _stat_sig(proj / "asr_runtime.json"),
        _stat_sig(proj / "providers.json"),
        _stat_sig(ws / "cookies.txt"),
    )
    return "|".join(parts)


def _load_store_locked(path: Path) -> dict[str, dict[str, Any]]:
    resolved = path.resolve()
    cached = _MEM_STORES.get(resolved)
    if cached is not None:
        return cached
    loaded: dict[str, dict[str, Any]] = {}
    if resolved.is_file():
        try:
            raw = json.loads(resolved.read_text(encoding="utf-8", errors="replace"))
            if isinstance(raw, dict) and raw.get("version") == _CACHE_VERSION:
                entries = raw.get("entries")
                if isinstance(entries, dict):
                    for k, v in entries.items():
                        if isinstance(k, str) and isinstance(v, dict):
                            loaded[k] = v
        except (OSError, ValueError):
            loaded = {}
    _MEM_STORES[resolved] = loaded
    return loaded


def _persist_store_locked(path: Path, store: dict[str, dict[str, Any]]) -> None:
    resolved = path.resolve()
    try:
        resolved.parent.mkdir(parents=True, exist_ok=True)
        tmp = resolved.with_name(f".{resolved.name}.{os.getpid()}.tmp")
        payload = {"version": _CACHE_VERSION, "entries": store}
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, resolved)
    except OSError as exc:
        logger.debug("Probe cache write skipped: %s", exc)


def get_cached_probe(
    key: str,
    fingerprint: str,
    *,
    max_age_sec: float | None = None,
    cache_path: Path | None = None,
) -> tuple[Any | None, float]:
    """Return ``(deep_copied_data, age_seconds)`` if entry exists and matches fingerprint."""
    target = cache_path or default_cache_path()
    with _LOCK:
        store = _load_store_locked(target)
        entry = store.get(key)
        if not isinstance(entry, dict):
            return None, float("inf")
        if entry.get("fingerprint") != fingerprint:
            return None, float("inf")
        ts = float(entry.get("updated_at") or 0.0)
        age = max(0.0, time.time() - ts)
        if max_age_sec is not None and age > max_age_sec:
            return None, age
        return copy.deepcopy(entry.get("data")), age


def set_cached_probe(
    key: str,
    fingerprint: str,
    data: Any,
    *,
    persist: bool = True,
    cache_path: Path | None = None,
) -> None:
    target = cache_path or default_cache_path()
    with _LOCK:
        store = _load_store_locked(target)
        store[key] = {
            "fingerprint": fingerprint,
            "updated_at": time.time(),
            "data": copy.deepcopy(data),
        }
        if persist:
            _persist_store_locked(target, store)


def invalidate_probe_cache(*prefixes: str, cache_path: Path | None = None) -> None:
    target = cache_path or default_cache_path()
    with _LOCK:
        store = _load_store_locked(target)
        if not prefixes:
            store.clear()
        else:
            for k in list(store.keys()):
                if any(k == p or k.startswith(p) for p in prefixes):
                    store.pop(k, None)
        _persist_store_locked(target, store)
