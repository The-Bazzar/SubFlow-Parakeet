"""Contract tests verifying Tier 1 modularization of arbiter, GUI backend, and stages."""

from __future__ import annotations

import importlib
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE_DIR = REPO_ROOT / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from subtitle_translation import facade_compat, stage_burn, stage_common, stage_download, stage_media, stages
from subtitle_translation.gui import (
    artifact_media,
    config_api,
    config_files,
    env_inspector,
    env_schema,
    job_planner,
    jobs,
    project_scanner,
    subtitle_studio,
    workspace_api,
)
from subtitle_translation.harness import (
    arbiter,
    bundle_import,
    bundle_verify,
    inspect_frame,
    lint,
    review_gate,
)

TIER1_SUBMODULES: tuple[str, ...] = (
    "subtitle_translation.harness.lint",
    "subtitle_translation.harness.inspect_frame",
    "subtitle_translation.harness.review_gate",
    "subtitle_translation.harness.bundle_verify",
    "subtitle_translation.harness.bundle_import",
    "subtitle_translation.gui.env_schema",
    "subtitle_translation.gui.config_files",
    "subtitle_translation.gui.env_inspector",
    "subtitle_translation.gui.project_scanner",
    "subtitle_translation.gui.subtitle_studio",
    "subtitle_translation.gui.artifact_media",
    "subtitle_translation.gui.job_planner",
    "subtitle_translation.stage_common",
    "subtitle_translation.stage_download",
    "subtitle_translation.stage_media",
    "subtitle_translation.stage_burn",
)

TIER1_FACADES: tuple[str, ...] = (
    "subtitle_translation.harness.arbiter",
    "subtitle_translation.gui.config_api",
    "subtitle_translation.gui.workspace_api",
    "subtitle_translation.gui.jobs",
    "subtitle_translation.stages",
)


class Tier1ModularizationTests(unittest.TestCase):
    def test_refactored_facades_stay_slim(self) -> None:
        limits = [
            ("subtitle_translation/harness/arbiter.py", 150),
            ("subtitle_translation/gui/config_api.py", 120),
            ("subtitle_translation/gui/workspace_api.py", 120),
            ("subtitle_translation/gui/jobs.py", 720),
            ("subtitle_translation/stages.py", 220),
        ]
        for rel_path, max_lines in limits:
            line_count = len((CORE_DIR / rel_path).read_text(encoding="utf-8-sig").splitlines())
            self.assertLess(line_count, max_lines, f"core/{rel_path} regrew to {line_count} lines (limit {max_lines})")

    def test_extracted_submodules_import_standalone_without_loading_facades(self) -> None:
        code = (
            "import importlib, sys\n"
            f"sys.path.insert(0, {str(CORE_DIR)!r})\n"
            f"modules = {list(TIER1_SUBMODULES)!r}\n"
            f"facades = {list(TIER1_FACADES)!r}\n"
            "for name in modules:\n"
            "    importlib.import_module(name)\n"
            "loaded = [f for f in facades if f in sys.modules]\n"
            "assert not loaded, f'circular/eager facade import detected: {loaded}'\n"
            "print('OK', len(modules))\n"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")
        self.assertIn(f"OK {len(TIER1_SUBMODULES)}", proc.stdout)

    def test_facades_reexport_exact_submodule_objects(self) -> None:
        checks = [
            (arbiter, lint, ("lint_bundle_deliverables", "lint_english_source", "MAX_REPORTED_ERRORS")),
            (arbiter, inspect_frame, ("build_inspect_frame_filter", "run_inspect_frame")),
            (arbiter, review_gate, ("prepare_skipped_knowledge_sentences", "run_commit_review")),
            (arbiter, bundle_verify, ("extract_part_tail_context", "inspect_partial_bundle", "run_verify_bundle")),
            (arbiter, bundle_import, ("ImportedHarnessBundle", "import_verified_bundle", "write_translated_metadata")),
            (config_api, env_schema, ("is_secret_key", "is_placeholder_secret", "load_env_schema_and_values", "validate_env_updates", "save_env_values", "sync_missing_env_keys")),
            (config_api, config_files, ("CONFIG_FILES", "load_providers", "validate_providers", "save_providers", "list_config_files", "read_config_file", "write_config_file", "reset_config_file")),
            (config_api, env_inspector, ("inspect_environment",)),
            (workspace_api, project_scanner, ("ConflictError", "list_directory", "scan_projects")),
            (workspace_api, subtitle_studio, ("parse_ass_styles", "load_subtitle_document", "validate_subtitle_patches", "save_subtitle_document")),
            (workspace_api, artifact_media, ("read_artifact", "write_artifact", "resolve_media_path", "ffmpeg_preview_command", "native_dialog_available", "open_native_dialog", "open_in_file_manager")),
            (jobs, job_planner, ("ALLOWED_COMMANDS", "utc_now_iso", "resolve_worker_python_executable", "default_gui_state_dir", "strip_ansi", "parse_log_line", "build_command_argv", "sanitize_env_overrides", "preview_stage_plan")),
            (stages, stage_common, ("StageResult", "VIDEO_EXTENSIONS", "escape_ffmpeg_filter_path")),
            (stages, stage_download, ("trim_letterbox_thumbnail", "download_video")),
            (stages, stage_media, ("prepare_video", "extract_audio", "transcribe_video")),
            (stages, stage_burn, ("burn_video",)),
        ]
        for facade_mod, sub_mod, symbols in checks:
            for symbol in symbols:
                self.assertIs(
                    getattr(facade_mod, symbol),
                    getattr(sub_mod, symbol),
                    f"{facade_mod.__name__}.{symbol} != {sub_mod.__name__}.{symbol}",
                )

    def test_resolve_module_compat_honors_facade_and_submodule_patches(self) -> None:
        orig = stages.capture_command
        facade_fake = object()
        sub_fake = object()

        # Patch on facade (`stages.capture_command`) propagates when submodule binding is unpatched
        with mock.patch.object(stages, "capture_command", facade_fake):
            resolved = facade_compat.resolve_module_compat(
                "subtitle_translation.stages", "capture_command", orig, orig
            )
            self.assertIs(resolved, facade_fake)

            # Direct submodule patch takes precedence over facade patch
            resolved_sub = facade_compat.resolve_module_compat(
                "subtitle_translation.stages", "capture_command", sub_fake, orig
            )
            self.assertIs(resolved_sub, sub_fake)

        # Patch on `arbiter.capture_command` resolves identically
        with mock.patch.object(arbiter, "capture_command", facade_fake):
            resolved_arb = facade_compat.resolve_module_compat(
                "subtitle_translation.harness.arbiter", "capture_command", orig, orig
            )
            self.assertIs(resolved_arb, facade_fake)

    def test_every_tier1_submodule_is_importable(self) -> None:
        for name in TIER1_SUBMODULES:
            self.assertIsNotNone(importlib.import_module(name))


if __name__ == "__main__":
    unittest.main()
