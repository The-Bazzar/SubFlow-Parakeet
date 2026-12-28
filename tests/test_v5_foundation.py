"""Contract tests for v5 Phase 1 Python foundation modernization."""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE_DIR = REPO_ROOT / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))


CANONICAL_MODULES: tuple[Path, ...] = (
    CORE_DIR / "subtitle_translation" / "batch" / "__init__.py",
    CORE_DIR / "subtitle_translation" / "batch" / "cache.py",
    CORE_DIR / "subtitle_translation" / "batch" / "scheduler.py",
    CORE_DIR / "subtitle_translation" / "batch" / "runtime.py",
    CORE_DIR / "subtitle_translation" / "merge_ass.py",
    CORE_DIR / "subtitle_translation" / "translate_cli.py",
    CORE_DIR / "subtitle_translation" / "whisper_worker.py",
)

SHIM_PAIRS: tuple[tuple[str, str, str], ...] = (
    ("batch_cache.py", "batch_cache", "subtitle_translation.batch.cache"),
    ("batch_scheduler.py", "batch_scheduler", "subtitle_translation.batch.scheduler"),
    ("batch_runtime.py", "batch_runtime", "subtitle_translation.batch.runtime"),
    ("merge_ass.py", "merge_ass", "subtitle_translation.merge_ass"),
    ("translate_srt.py", "translate_srt", "subtitle_translation.translate_cli"),
    ("whisper_worker.py", "whisper_worker", "subtitle_translation.whisper_worker"),
)

RETIRED_SCRIPTS: tuple[str, ...] = (
    "batch.ps1",
    "batch.sh",
    "download.ps1",
    "download.sh",
    "ffmpeg-burn.ps1",
    "ffmpeg-burn.sh",
    "mpv-burn.ps1",
    "mpv-burn.sh",
    "merge_ass.ps1",
    "merge_ass.sh",
    "pipeline.ps1",
    "pipeline.sh",
    "prepare-video.ps1",
    "prepare-video.sh",
    "translate_srt.ps1",
    "translate_srt.sh",
    "whisper.ps1",
    "whisper.sh",
    "py_launcher.ps1",
    "py_launcher.sh",
)


class V5FoundationContractTests(unittest.TestCase):
    def test_canonical_package_modules_exist(self) -> None:
        for path in CANONICAL_MODULES:
            self.assertTrue(path.is_file(), f"Missing canonical module: {path}")
        self.assertFalse(
            (CORE_DIR / "batch.py").exists(),
            "Deprecated core/batch.py wrapper must remain deleted",
        )

    def test_top_level_shims_are_thin_identity_aliases(self) -> None:
        for filename, legacy_name, canonical_name in SHIM_PAIRS:
            shim_path = CORE_DIR / filename
            self.assertTrue(shim_path.is_file(), f"Missing compatibility shim: {shim_path}")
            line_count = len(shim_path.read_text(encoding="utf-8").splitlines())
            self.assertLessEqual(
                line_count,
                15,
                f"Shim {filename} should stay <= 15 lines (got {line_count})",
            )
            legacy_mod = importlib.import_module(legacy_name)
            canonical_mod = importlib.import_module(canonical_name)
            self.assertIs(
                legacy_mod,
                canonical_mod,
                f"Shim {legacy_name} must alias exact module object {canonical_name}",
            )

    def test_legacy_per_command_shell_wrappers_are_retired(self) -> None:
        scripts_dir = REPO_ROOT / "scripts"
        for filename in RETIRED_SCRIPTS:
            self.assertFalse(
                (scripts_dir / filename).exists(),
                f"Legacy wrapper script should be retired: scripts/{filename}",
            )

    def test_typer_cli_entrypoint_and_doctor_json_contract(self) -> None:
        import typer
        from subtitle_translation import __version__, cli

        self.assertIsInstance(cli.app, typer.Typer)

        help_buf = io.StringIO()
        with contextlib.redirect_stdout(help_buf):
            rc_help = cli.main(["--help"])
        self.assertEqual(rc_help, 0)
        self.assertIn("pipeline", help_buf.getvalue())
        self.assertIn("doctor", help_buf.getvalue())

        ver_buf = io.StringIO()
        with contextlib.redirect_stdout(ver_buf):
            rc_ver = cli.main(["--version"])
        self.assertEqual(rc_ver, 0)
        self.assertEqual(ver_buf.getvalue().strip(), __version__)

        empty_buf = io.StringIO()
        with contextlib.redirect_stdout(empty_buf):
            rc_empty = cli.main([])
        self.assertEqual(rc_empty, 2)

        json_buf = io.StringIO()
        with contextlib.redirect_stdout(json_buf):
            rc_doc = cli.main(["doctor", "--json"])
        self.assertIn(rc_doc, (0, 1))
        payload = json.loads(json_buf.getvalue())
        self.assertIsInstance(payload, dict)
        self.assertIn("checks", payload)
        self.assertIn("ok", payload)
        self.assertIn("version", payload)

    def test_rich_doctor_renderer_outputs_report_table(self) -> None:
        from rich.console import Console
        from subtitle_translation.hardware import render_doctor_rich

        sample_report = {
            "version": "4.2.2",
            "ok": True,
            "project_dir": str(REPO_ROOT),
            "disk_free_gb": 128.5,
            "hardware": {
                "os_name": "windows",
                "arch": "x86_64",
                "summary": "NVIDIA RTX 4090 (24 GB) · CUDA 12.6",
                "torch_backend": "cuda",
                "onnx_accelerator": "cuda",
                "recommended_profile": "recommended",
            },
            "checks": [
                {"name": "python", "status": "ok", "detail": "Python 3.13.0"},
                {"name": "ffmpeg", "status": "warn", "detail": "FFmpeg 7.0 (no nvenc probe)"},
                {"name": "mfa", "status": "optional_missing", "detail": "Not installed"},
            ],
        }
        console = Console(record=True, width=100, force_terminal=False)
        render_doctor_rich(sample_report, console=console)
        rendered = console.export_text()
        self.assertIn("SubFlow Parakeet Doctor", rendered)
        self.assertIn("NVIDIA RTX 4090", rendered)
        self.assertIn("python", rendered)
        self.assertIn("ffmpeg", rendered)
        self.assertIn("mfa", rendered)


if __name__ == "__main__":
    unittest.main()
