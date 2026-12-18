"""Windowless Windows launcher and maintenance CLI for the native PySide6 SubFlow Parakeet Workbench."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    project_root = Path(__file__).resolve().parent.parent
    core_dir = project_root / "core"
    if str(core_dir) not in sys.path:
        sys.path.insert(0, str(core_dir))

    os.environ["SUBTITLE_TRANSLATION_PROJECT_DIR"] = str(project_root)

    from subtitle_translation.desktop_app import launch_desktop_app
    from subtitle_translation.desktop_app.maintenance import run_desktop_cli

    return run_desktop_cli(
        sys.argv[1:] if argv is None else argv,
        default_project_dir=project_root,
        launcher=launch_desktop_app,
    )


if __name__ == "__main__":
    raise SystemExit(main())
