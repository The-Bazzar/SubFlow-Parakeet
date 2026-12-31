"""Per-project ASS export baseline sidecar and external-overwrite conflict guard."""

from __future__ import annotations

import logging
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .artifacts import atomic_write_json, file_sha256, json_sha256, read_json_object

logger = logging.getLogger(__name__)

BASELINE_VERSION = 1
BASELINE_REL_PATH = Path(".asr_work") / "export_state" / "ass_baseline.json"
MTIME_DRIFT_TOLERANCE_NS = 1_500_000_000


class AssConflictError(RuntimeError):
    """Raised when exporting would overwrite an externally modified or untracked ASS file."""

    def __init__(
        self,
        *,
        ass_path: str,
        ass_sha256: str,
        reason: str,
        detail: str,
        conflicting_paths: Sequence[str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.ass_path = ass_path
        self.ass_sha256 = ass_sha256
        self.reason = reason
        self.detail = detail
        self.conflicting_paths = (
            list(conflicting_paths) if conflicting_paths else ([ass_path] if ass_path else [])
        )


def _baseline_file(project_dir: Path) -> Path:
    return Path(project_dir).resolve() / BASELINE_REL_PATH


def _normalize_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def _load_baseline(project_dir: Path) -> dict[str, Any]:
    path = _baseline_file(project_dir)
    if not path.is_file():
        return {"version": BASELINE_VERSION, "files": {}}
    try:
        data = read_json_object(path)
    except (OSError, ValueError, TypeError) as exc:
        logger.debug("Ignoring unreadable ASS baseline %s: %s", path, exc)
        return {"version": BASELINE_VERSION, "files": {}}
    files = data.get("files")
    if data.get("version") != BASELINE_VERSION or not isinstance(files, dict):
        logger.debug("Ignoring incompatible ASS baseline schema in %s", path)
        return {"version": BASELINE_VERSION, "files": {}}
    return {"version": BASELINE_VERSION, "files": dict(files)}


def record_exported_ass_files(project_dir: Path, paths: Sequence[str | Path]) -> None:
    """Record digest/mtime/size baselines for exported ASS files (never call on JSON-only saves)."""
    resolved_dir = Path(project_dir).resolve()
    baseline = _load_baseline(resolved_dir)
    files: dict[str, Any] = baseline["files"]
    updated = False
    for raw in paths:
        target = Path(raw).resolve()
        if target.suffix.lower() != ".ass" or not target.is_file():
            continue
        st = target.stat()
        files[_normalize_key(target)] = {
            "path": str(target),
            "sha256": file_sha256(target),
            "mtime_ns": int(st.st_mtime_ns),
            "size": int(st.st_size),
        }
        updated = True
    if not updated:
        return
    baseline_path = _baseline_file(resolved_dir)
    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(baseline_path, baseline)


def inspect_ass_overwrite_status(
    ass_path: Path | None,
    *,
    project_dir: Path | None = None,
) -> dict[str, Any]:
    """Compare an existing ASS file against the recorded export baseline."""
    if ass_path is None:
        return {
            "modified": False,
            "reason": None,
            "current_sha256": None,
            "baseline_sha256": None,
        }
    resolved = Path(ass_path).resolve()
    if not resolved.is_file():
        return {
            "modified": False,
            "reason": None,
            "current_sha256": None,
            "baseline_sha256": None,
        }
    current_sha256 = file_sha256(resolved)
    st = resolved.stat()
    base_dir = Path(project_dir).resolve() if project_dir is not None else resolved.parent
    baseline = _load_baseline(base_dir)
    entry = baseline["files"].get(_normalize_key(resolved))
    if not isinstance(entry, dict) or not isinstance(entry.get("sha256"), str):
        return {
            "modified": True,
            "reason": "missing_baseline",
            "current_sha256": current_sha256,
            "baseline_sha256": None,
        }
    baseline_sha256 = entry["sha256"]
    if baseline_sha256 != current_sha256:
        return {
            "modified": True,
            "reason": "content_changed",
            "current_sha256": current_sha256,
            "baseline_sha256": baseline_sha256,
        }
    try:
        baseline_mtime_ns = int(entry.get("mtime_ns", 0) or 0)
    except (TypeError, ValueError):
        baseline_mtime_ns = 0
    if baseline_mtime_ns > 0 and st.st_mtime_ns > baseline_mtime_ns + MTIME_DRIFT_TOLERANCE_NS:
        return {
            "modified": True,
            "reason": "mtime_changed",
            "current_sha256": current_sha256,
            "baseline_sha256": baseline_sha256,
        }
    return {
        "modified": False,
        "reason": None,
        "current_sha256": current_sha256,
        "baseline_sha256": baseline_sha256,
    }


def inspect_ass_targets_overwrite(
    targets: Sequence[str | Path | None],
    *,
    project_dir: Path,
    primary_path: str | Path | None = None,
    missing_baseline_paths: Sequence[str | Path] | set[Path] | None = None,
) -> dict[str, Any]:
    """Inspect multiple target ASS files and return a composite conflict snapshot token.

    ``missing_baseline``, ``content_changed``, and ``mtime_changed`` are enforced for every
    target ASS file by default; pass ``missing_baseline_paths`` only to narrow
    ``missing_baseline`` checks to an explicit subset.
    """
    base_dir = Path(project_dir).resolve()
    primary_resolved = Path(primary_path).resolve() if primary_path is not None else None
    primary_key = _normalize_key(primary_resolved) if primary_resolved is not None else None
    missing_baseline_keys = (
        None
        if missing_baseline_paths is None
        else {_normalize_key(Path(p)) for p in missing_baseline_paths}
    )

    seen_keys: set[str] = set()
    conflicts: list[tuple[Path, dict[str, Any]]] = []
    for raw in targets:
        if raw is None:
            continue
        candidate = Path(raw).resolve()
        key = _normalize_key(candidate)
        if key in seen_keys or candidate.suffix.lower() != ".ass":
            continue
        seen_keys.add(key)
        status = inspect_ass_overwrite_status(candidate, project_dir=base_dir)
        if not status["modified"]:
            continue
        if (
            status["reason"] == "missing_baseline"
            and missing_baseline_keys is not None
            and key not in missing_baseline_keys
        ):
            continue
        conflicts.append((candidate, status))

    if not conflicts:
        return {
            "modified": False,
            "ass_path": None,
            "ass_sha256": None,
            "reason": None,
            "conflicting_paths": [],
        }

    conflicts_sorted = sorted(conflicts, key=lambda item: _normalize_key(item[0]))
    if len(conflicts_sorted) == 1:
        token = str(conflicts_sorted[0][1]["current_sha256"] or "")
    else:
        token = json_sha256(
            [[_normalize_key(p), str(st["current_sha256"] or "")] for p, st in conflicts_sorted]
        )

    ordered = [item for item in conflicts_sorted if _normalize_key(item[0]) == primary_key] + [
        item for item in conflicts_sorted if _normalize_key(item[0]) != primary_key
    ]
    lead_path, lead_status = ordered[0]
    return {
        "modified": True,
        "ass_path": str(lead_path),
        "ass_sha256": token,
        "reason": str(lead_status["reason"] or "modified"),
        "conflicting_paths": [str(p) for p, _ in ordered],
    }


def allocate_versioned_ass_path(ass_path: Path) -> Path:
    """Return a non-colliding sibling `<stem>.edited[-N].ass` path."""
    resolved = Path(ass_path).resolve()
    stem = resolved.stem
    suffix = resolved.suffix or ".ass"
    candidate = resolved.with_name(f"{stem}.edited{suffix}")
    if not candidate.exists():
        return candidate
    index = 2
    while True:
        candidate = resolved.with_name(f"{stem}.edited-{index}{suffix}")
        if not candidate.exists():
            return candidate
        index += 1
