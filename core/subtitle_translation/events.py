"""Structured JSONL event bus for SubFlow Parakeet pipeline stages and telemetry.

Opt-in via ``SUBFLOW_EVENT_LOG`` (pointing to a ``.events.jsonl`` path). When the
environment variable is unset, every emitter is a zero-cost no-op so standalone
CLI stdout/stderr contracts remain completely untouched.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EVENT_SCHEMA_VERSION = 1
EVENT_LOG_ENV_VAR = "SUBFLOW_EVENT_LOG"

_WRITE_LOCK = threading.Lock()


def event_log_path() -> Path | None:
    """Return the configured JSONL event log path, or None when disabled."""
    raw = os.environ.get(EVENT_LOG_ENV_VAR, "").strip()
    if not raw:
        return None
    return Path(raw)


def _utc_iso_ms() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


def emit_event(
    kind: str,
    *,
    stage: str = "",
    percent: int | None = None,
    detail: str = "",
    elapsed_sec: float | None = None,
    status: str = "",
    data: Mapping[str, Any] | None = None,
) -> bool:
    """Append one compact JSONL event record when ``SUBFLOW_EVENT_LOG`` is active."""
    target = event_log_path()
    if target is None:
        return False

    record: dict[str, Any] = {
        "schema_version": EVENT_SCHEMA_VERSION,
        "ts": _utc_iso_ms(),
        "kind": str(kind or "event"),
        "stage": str(stage or ""),
    }
    if percent is not None:
        record["percent"] = max(0, min(100, int(percent)))
    if detail:
        record["detail"] = str(detail)
    if elapsed_sec is not None:
        record["elapsed_sec"] = round(max(0.0, float(elapsed_sec)), 3)
    if status:
        record["status"] = str(status)
    if data:
        record["data"] = dict(data)

    line = json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
    with _WRITE_LOCK, contextlib.suppress(OSError):
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as handle:
            handle.write(line)
            handle.flush()
        return True
    return False


def emit_stage_start(
    stage: str,
    detail: str = "",
    *,
    data: Mapping[str, Any] | None = None,
) -> bool:
    return emit_event("stage_start", stage=stage, detail=detail, status="running", data=data)


def emit_stage_progress(
    stage: str,
    percent: int | None = None,
    detail: str = "",
    *,
    data: Mapping[str, Any] | None = None,
) -> bool:
    return emit_event("stage_progress", stage=stage, percent=percent, detail=detail, status="running", data=data)


def emit_stage_finish(
    stage: str,
    *,
    status: str = "done",
    elapsed_sec: float | None = None,
    detail: str = "",
    data: Mapping[str, Any] | None = None,
) -> bool:
    pct = 100 if status in {"done", "skipped"} else None
    return emit_event(
        "stage_finish",
        stage=stage,
        percent=pct,
        detail=detail,
        elapsed_sec=elapsed_sec,
        status=status,
        data=data,
    )


def emit_artifact(
    key: str,
    path: str | os.PathLike[str],
    *,
    stage: str = "",
) -> bool:
    return emit_event(
        "artifact",
        stage=stage,
        data={"key": str(key), "path": str(path)},
    )


def emit_metric(
    name: str,
    *,
    stage: str = "",
    data: Mapping[str, Any] | None = None,
) -> bool:
    payload = dict(data or {})
    payload["metric"] = str(name)
    return emit_event("metric", stage=stage, data=payload)


def emit_warning(
    message: str,
    *,
    stage: str = "",
    data: Mapping[str, Any] | None = None,
) -> bool:
    return emit_event("warning", stage=stage, detail=message, data=data)


def parse_event_line(raw: str) -> dict[str, Any] | None:
    """Parse a single JSONL line into a validated event dictionary, or None on invalid input."""
    text = raw.strip()
    if not text or not text.startswith("{"):
        return None
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    if not isinstance(parsed, dict) or not isinstance(parsed.get("kind"), str):
        return None
    return parsed


def read_event_log(path: Path) -> list[dict[str, Any]]:
    """Read all valid structured events from a JSONL event file."""
    if not path.is_file():
        return []
    events: list[dict[str, Any]] = []
    with contextlib.suppress(OSError), path.open("r", encoding="utf-8", errors="replace") as handle:
        for raw_line in handle:
            parsed = parse_event_line(raw_line)
            if parsed is not None:
                events.append(parsed)
    return events


__all__ = [
    "EVENT_LOG_ENV_VAR",
    "EVENT_SCHEMA_VERSION",
    "emit_artifact",
    "emit_event",
    "emit_metric",
    "emit_stage_finish",
    "emit_stage_progress",
    "emit_stage_start",
    "emit_warning",
    "event_log_path",
    "parse_event_line",
    "read_event_log",
]
