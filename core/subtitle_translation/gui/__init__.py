"""SubFlow Parakeet v4 desktop workbench CLI entrypoint & local backend package."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from .maintenance import build_desktop_arg_parser as build_parser
from .maintenance import run_desktop_cli


def main(argv: Sequence[str] | None = None) -> int:
    invocation_dir = Path(os.getcwd()).expanduser().resolve()
    configured_project = os.environ.get("SUBTITLE_TRANSLATION_PROJECT_DIR", "").strip()
    default_project = Path(configured_project or invocation_dir).expanduser().resolve()
    return run_desktop_cli(argv, default_project_dir=default_project)


__all__ = ["build_parser", "main"]
