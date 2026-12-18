"""Native Qt Quick 6.12 (Direct3D 11) desktop workbench CLI entrypoint & backend API package."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Sequence


DEFAULT_WIDTH = 1360
DEFAULT_HEIGHT = 860


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="subtitle-translation gui",
        description="Launch the native Qt Quick desktop workbench for subtitle-translation",
    )
    parser.add_argument(
        "--desktop",
        action="store_true",
        default=True,
        help="Launch the native PySide6 Qt Quick desktop app (default behavior, retained for compatibility)",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=DEFAULT_WIDTH,
        help=f"Desktop app window initial width (default: {DEFAULT_WIDTH})",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=DEFAULT_HEIGHT,
        help=f"Desktop app window initial height (default: {DEFAULT_HEIGHT})",
    )
    parser.add_argument(
        "--workspace",
        default=None,
        help="Default output/project workspace directory (defaults to saved preference or ~/Videos)",
    )
    parser.add_argument(
        "--project-dir",
        default=None,
        help="Project configuration directory (.env, providers.json, prompts, template.ass)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)

    invocation_dir = Path(os.getcwd()).expanduser().resolve()
    configured_project = os.environ.get("SUBTITLE_TRANSLATION_PROJECT_DIR", "").strip()
    project_dir = Path(args.project_dir or configured_project or invocation_dir).expanduser().resolve()

    if not project_dir.is_dir():
        parser.error(f"--project-dir does not exist or is not a directory: {project_dir}")

    explicit_ws: Path | None = None
    if args.workspace:
        explicit_ws = Path(args.workspace).expanduser().resolve()
        if not explicit_ws.is_dir():
            parser.error(f"--workspace does not exist or is not a directory: {explicit_ws}")

    from .desktop import serve_desktop_gui

    return serve_desktop_gui(
        project_dir=project_dir,
        workspace_dir=explicit_ws,
        width=max(1060, int(args.width)),
        height=max(680, int(args.height)),
    )
