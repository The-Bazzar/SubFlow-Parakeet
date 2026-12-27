"""Directory browsing and workspace project discovery for the GUI."""

from __future__ import annotations

import os
import string
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..artifacts import read_json_object


VIDEO_EXTS = frozenset({".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv", ".m4v"})
MEDIA_EXTS = VIDEO_EXTS | frozenset({".wav", ".mp3", ".m4a", ".png", ".jpg", ".jpeg", ".webp"})
SKIP_SCAN_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", ".asr_work", "chroma_db"})

MIME_OVERRIDES = {
    ".mkv": "video/x-matroska",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".flv": "video/x-flv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


class ConflictError(Exception):
    """Raised when optimistic concurrency (SHA-256) check fails."""


def _iso_mtime(stat_result: os.stat_result) -> str:
    return datetime.fromtimestamp(stat_result.st_mtime, tz=timezone.utc).astimezone().isoformat(timespec="seconds")


def _windows_drives() -> list[dict[str, Any]]:
    drives: list[dict[str, Any]] = []
    for letter in string.ascii_uppercase:
        root = Path(f"{letter}:\\")
        if root.exists():
            drives.append({
                "name": f"{letter}:\\",
                "path": str(root),
                "is_dir": True,
                "size": 0,
                "modified": None,
                "ext": "",
            })
    return drives


def list_directory(path: str | None = None, *, mode: str = "all") -> dict[str, Any]:
    if mode not in {"all", "dir", "file"}:
        raise ValueError("mode must be 'all', 'dir', or 'file'")
    if not path or not str(path).strip():
        if os.name == "nt":
            return {
                "path": "",
                "parent": None,
                "roots": _windows_drives(),
                "entries": _windows_drives(),
            }
        target = Path("/")
    else:
        target = Path(path).expanduser().resolve()
        if not target.exists():
            raise FileNotFoundError(f"path does not exist: {target}")
        if not target.is_dir():
            target = target.parent

    entries: list[dict[str, Any]] = []
    try:
        with os.scandir(target) as iterator:
            for item in iterator:
                try:
                    is_dir = item.is_dir()
                    if mode == "dir" and not is_dir:
                        continue
                    stat_res = item.stat()
                except OSError:
                    continue
                entries.append({
                    "name": item.name,
                    "path": str(Path(item.path).resolve()),
                    "is_dir": is_dir,
                    "size": 0 if is_dir else stat_res.st_size,
                    "modified": _iso_mtime(stat_res),
                    "ext": "" if is_dir else Path(item.name).suffix.lower(),
                })
    except PermissionError as error:
        raise PermissionError(f"无法读取目录: {target}") from error

    entries.sort(key=lambda entry: (not entry["is_dir"], entry["name"].lower()))
    parent_path = str(target.parent) if target.parent != target else ("" if os.name == "nt" else None)
    roots = _windows_drives() if os.name == "nt" else [{"name": "/", "path": "/", "is_dir": True}]
    return {
        "path": str(target),
        "parent": parent_path,
        "roots": roots,
        "entries": entries,
    }


def _classify_project_dir(
    directory: Path,
    *,
    is_workspace_root: bool = False,
    only_standard: bool = True,
) -> dict[str, Any] | None:
    if not directory.is_dir():
        return None
    dir_resolved = str(directory.resolve())
    beautified_jsons: list[str] = []
    asr_jsons: list[str] = []
    videos: list[dict[str, Any]] = []
    ass_files: list[str] = []
    srt_files: list[str] = []
    descriptions: list[str] = []
    glossary: str | None = None
    source_review: str | None = None
    scenes: str | None = None
    web_evidence: str | None = None
    log_file: str | None = None
    thumbnail: str | None = None
    has_info_json = False
    has_stage_cache_json = False
    has_asr_work = False
    latest_mtime = 0.0

    try:
        with os.scandir(dir_resolved) as it:
            entries = sorted(it, key=lambda e: e.name.lower())
    except OSError:
        return None

    for entry in entries:
        name = entry.name
        if name == ".asr_work":
            try:
                has_asr_work = entry.is_dir()
            except OSError:
                has_asr_work = False
            continue
        try:
            if not entry.is_file():
                continue
            st = entry.stat()
            latest_mtime = max(latest_mtime, st.st_mtime)
        except OSError:
            continue

        lower = name.lower()
        resolved = os.path.join(dir_resolved, name)
        if lower == "glossary.md":
            glossary = resolved
        elif lower == "subtitle-translation.log":
            log_file = resolved
        elif lower.endswith(".beautified.json"):
            beautified_jsons.append(resolved)
        elif lower.endswith(".source_review.json"):
            source_review = resolved
        elif lower.endswith(".scenes.json"):
            scenes = resolved
        elif lower.endswith(".web_evidence.json"):
            web_evidence = resolved
        elif lower.endswith(".info.json"):
            has_info_json = True
        elif lower.endswith((".prepare.json", ".asr.json")):
            has_stage_cache_json = True
        elif lower.endswith(".json"):
            if lower not in {
                "providers.json",
                "tavily_domains.json",
                "asr_runtime.json",
                "batch-result.json",
                "package.json",
                "package-lock.json",
                "tsconfig.json",
            }:
                asr_jsons.append(resolved)
        elif lower.endswith(".ass"):
            if lower != "template.ass":
                ass_files.append(resolved)
        elif lower.endswith(".srt"):
            srt_files.append(resolved)
        elif lower.endswith(".description"):
            descriptions.append(resolved)
        else:
            _, ext = os.path.splitext(lower)
            if ext in VIDEO_EXTS:
                role = "original" if ".original." in lower else ("burned" if "burned" in lower else "edit")
                videos.append({
                    "name": name,
                    "path": resolved,
                    "ext": ext,
                    "size": st.st_size,
                    "role": role,
                })
            elif ext in {".png", ".jpg", ".jpeg", ".webp"} and thumbnail is None:
                thumbnail = resolved

    harness_traces: list[str] = []
    if has_asr_work:
        harness_jobs_path = os.path.join(dir_resolved, ".asr_work", "harness_jobs")
        if os.path.isdir(harness_jobs_path):
            trace_hits: list[tuple[float, str]] = []
            try:
                with os.scandir(harness_jobs_path) as job_it:
                    for job_entry in job_it:
                        if not job_entry.is_dir():
                            continue
                        try:
                            with os.scandir(job_entry.path) as run_it:
                                for run_entry in run_it:
                                    if not run_entry.is_dir():
                                        continue
                                    try:
                                        with os.scandir(run_entry.path) as f_it:
                                            for f_entry in f_it:
                                                fn = f_entry.name
                                                if fn.startswith("trace_") and fn.endswith(".md") and f_entry.is_file():
                                                    trace_hits.append((f_entry.stat().st_mtime, f_entry.path))
                                    except OSError:
                                        continue
                        except OSError:
                            continue
                trace_hits.sort(key=lambda item: item[0], reverse=True)
                harness_traces = [path for _, path in trace_hits[:10]]
            except OSError:
                harness_traces = []

    has_core_pipeline_artifact = any((
        beautified_jsons,
        asr_jsons,
        glossary,
        source_review,
        scenes,
        web_evidence,
        log_file,
        harness_traces,
        has_asr_work,
        has_stage_cache_json,
    ))
    has_downloaded_project = (not is_workspace_root) and bool(videos) and (has_info_json or bool(descriptions))
    is_standard = has_core_pipeline_artifact or has_downloaded_project

    if only_standard:
        if not is_standard:
            return None
    elif not any((beautified_jsons, asr_jsons, videos, ass_files, glossary, descriptions)):
        return None

    def _video_priority(item: dict[str, Any]) -> tuple[int, str]:
        ext_score = 0 if item["ext"] in {".mp4", ".webm"} else 1
        role_score = {"edit": 0, "original": 1, "burned": 2}.get(item["role"], 3)
        return (role_score * 2 + ext_score, item["name"].lower())

    videos.sort(key=_video_priority)
    return {
        "name": directory.name,
        "path": str(directory.resolve()),
        "modified_at": datetime.fromtimestamp(latest_mtime, tz=timezone.utc).astimezone().isoformat(timespec="seconds")
        if latest_mtime
        else None,
        "thumbnail": thumbnail,
        "is_standard": is_standard,
        "primary_beautified": beautified_jsons[0] if beautified_jsons else None,
        "primary_video": videos[0]["path"] if videos else None,
        "artifacts": {
            "beautified_jsons": beautified_jsons,
            "asr_jsons": asr_jsons,
            "videos": videos,
            "ass_files": ass_files,
            "srt_files": srt_files,
            "descriptions": descriptions,
            "glossary": glossary,
            "source_review": source_review,
            "scenes": scenes,
            "web_evidence": web_evidence,
            "log": log_file,
            "harness_traces": harness_traces,
        },
        "badges": {
            "has_video": bool(videos),
            "has_asr": bool(asr_jsons),
            "has_glossary": glossary is not None,
            "has_beautified": bool(beautified_jsons),
            "has_ass": bool(ass_files),
            "has_scenes": scenes is not None,
            "has_harness_trace": bool(harness_traces),
        },
    }


def scan_projects(workspace_dir: Path, *, only_standard: bool = True) -> dict[str, Any]:
    root = Path(workspace_dir).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"workspace directory does not exist: {root}")

    projects: list[dict[str, Any]] = []
    root_project = _classify_project_dir(root, is_workspace_root=True, only_standard=only_standard)
    if root_project is not None:
        projects.append(root_project)

    try:
        subdirs = sorted(
            (item for item in root.iterdir() if item.is_dir() and not item.name.startswith(".") and item.name not in SKIP_SCAN_DIRS),
            key=lambda p: p.name.lower(),
        )
    except OSError:
        subdirs = []

    for sub in subdirs:
        info = _classify_project_dir(sub, is_workspace_root=False, only_standard=only_standard)
        if info is not None:
            projects.append(info)

    projects.sort(key=lambda item: item.get("modified_at") or "", reverse=True)

    batch_report_path = root / "batch-result.json"
    batch_log_path = root / "batch-result.log"
    batch_report = None
    if batch_report_path.is_file():
        try:
            batch_report = read_json_object(batch_report_path)
        except (OSError, ValueError):
            batch_report = None

    return {
        "workspace_dir": str(root),
        "projects": projects,
        "batch_report_path": str(batch_report_path) if batch_report_path.is_file() else None,
        "batch_report": batch_report,
        "batch_log_path": str(batch_log_path) if batch_log_path.is_file() else None,
    }
