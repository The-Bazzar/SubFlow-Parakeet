"""Shared stage result model, tool lookup, and ffmpeg helper primitives."""

from __future__ import annotations

import argparse
import os
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from .config import ProjectConfig
from .facade_compat import resolve_module_compat
from .process import CommandResult, capture_command

_STAGES_MODULE = "subtitle_translation.stages"
_ORIG_CAPTURE_COMMAND = capture_command

VIDEO_EXTENSIONS = (".mp4", ".mkv", ".webm", ".flv", ".avi", ".mov", ".m4v")
_FASTSTART_EXTS = frozenset({".mp4", ".m4v", ".mov"})


@dataclass(frozen=True)
class StageResult:
    success: bool
    exit_code: int = 0
    outputs: Mapping[str, str] = field(default_factory=dict)
    diagnostics: tuple[str, ...] = ()
    command: tuple[str, ...] = ()

    @classmethod
    def ok(cls, **outputs: str) -> StageResult:
        return cls(True, 0, outputs)

    @classmethod
    def fail(cls, exit_code: int, detail: str, command: Sequence[str] = ()) -> StageResult:
        return cls(False, exit_code or 1, {}, (detail,), tuple(command))


def _config_from_args(args: argparse.Namespace) -> ProjectConfig:
    return ProjectConfig.load(getattr(args, "project_dir", None))


def _absolute(path: str | Path) -> Path:
    return Path(path).expanduser().resolve()


def _run_failed(result: CommandResult, label: str) -> StageResult | None:
    if result.returncode == 0:
        return None
    return StageResult.fail(result.returncode, f"{label} failed with exit code {result.returncode}", result.args)


def _resolve_optional_binary(config: ProjectConfig, env_key: str, binary_name: str) -> str | None:
    """Resolve an auxiliary binary (ffmpeg / deno / node) safely without breaking mocked resolve_tool tests."""
    from .config import resolve_standard_tool_candidates

    configured = config.get(env_key, "").strip()
    if configured:
        cand = Path(configured).expanduser()
        if cand.is_file():
            return str(cand.resolve())
        if cand.is_dir():
            exe = f"{binary_name}.exe" if os.name == "nt" else binary_name
            for sub in (cand / exe, cand / "bin" / exe):
                if sub.is_file():
                    return str(sub.resolve())
        found_cfg = shutil.which(configured)
        if found_cfg:
            return found_cfg
    found = shutil.which(binary_name)
    if found:
        return found
    for fallback in resolve_standard_tool_candidates(binary_name):
        if fallback.is_file():
            return str(fallback.resolve())
    return None


def _ffprobe_path(ffmpeg: str) -> str:
    candidate = Path(ffmpeg)
    if candidate.is_file():
        sibling = candidate.with_name("ffprobe" + candidate.suffix)
        if sibling.is_file():
            return str(sibling)
    return shutil.which("ffprobe") or "ffprobe"


def _has_nvidia() -> bool:
    nvidia = shutil.which("nvidia-smi")
    if not nvidia:
        return False
    capture_fn = resolve_module_compat(_STAGES_MODULE, "capture_command", capture_command, _ORIG_CAPTURE_COMMAND)
    return capture_fn([nvidia, "-L"]).returncode == 0


def _has_encoder(ffmpeg: str, encoder: str) -> bool:
    capture_fn = resolve_module_compat(_STAGES_MODULE, "capture_command", capture_command, _ORIG_CAPTURE_COMMAND)
    result = capture_fn([ffmpeg, "-hide_banner", "-encoders"])
    return result.returncode == 0 and encoder in result.stdout


def escape_ffmpeg_filter_path(path: str | Path) -> str:
    """Escape a local filesystem path for single-quoted FFmpeg filter options (e.g. ass='...')."""
    text = str(path).replace("\\", "/")
    text = text.replace(":", "\\:")
    text = text.replace("[", "\\[").replace("]", "\\]")
    text = text.replace("'", "'\\\\\\''")
    return text
