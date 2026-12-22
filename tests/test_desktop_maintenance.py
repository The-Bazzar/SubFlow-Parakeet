"""Unit tests for desktop maintenance, diagnostics sanitization, crash guard, and CLI flags."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from subtitle_translation.gui.maintenance import (
    APP_USER_MODEL_ID,
    collect_app_info,
    desktop_crash_log_file,
    export_diagnostics_bundle,
    record_crash,
    redact_secrets,
    reset_ui_settings,
    run_desktop_cli,
    run_self_check,
)
from subtitle_translation.gui.settings import (
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_WIDTH,
    DesktopSettings,
    desktop_log_file,
    load_desktop_settings,
    save_desktop_settings,
)


def _temp_app_env(base_dir: Path) -> dict[str, str]:
    return {
        "LOCALAPPDATA": str(base_dir / "localappdata"),
        "XDG_CONFIG_HOME": str(base_dir / "xdg_config"),
        "XDG_DATA_HOME": str(base_dir / "xdg_data"),
    }


class DesktopMaintenanceTests(unittest.TestCase):
    def test_redact_secrets_masks_tokens_and_keys(self) -> None:
        raw = (
            "OPENAI_API_KEY=sk-proj-abc1234567890xyz\n"
            "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9\n"
            "TAVILY_API_KEY=tvly-dev-secret999\n"
            "HF_TOKEN=hf_ABCDEFGHIJKLMN1234\n"
            "normal_line=D:\\SubFlow\\videos\\demo.mp4\n"
        )
        masked = redact_secrets(raw)
        self.assertNotIn("sk-proj-abc1234567890xyz", masked)
        self.assertNotIn("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9", masked)
        self.assertNotIn("tvly-dev-secret999", masked)
        self.assertNotIn("hf_ABCDEFGHIJKLMN1234", masked)
        self.assertIn("<REDACTED>", masked)
        self.assertIn("demo.mp4", masked)

    def test_reset_ui_settings_preserves_workspace_and_optional_appearance(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.dict(os.environ, _temp_app_env(base), clear=False):
                custom = DesktopSettings(
                    workspace_dir=str(base / "videos"),
                    project_dir=str(base / "project"),
                    theme="dark",
                    accent_preset="emerald",
                    ui_font="MiSans",
                    ui_zoom=1.35,
                    window_width=1600,
                    window_height=980,
                    window_x=200,
                    window_y=120,
                    window_maximized=True,
                )
                save_desktop_settings(custom)

                # In-app UI reset keeps workspace & appearance, resets geometry + zoom
                partial = reset_ui_settings(keep_workspace=True, reset_appearance=False)
                self.assertEqual(partial.workspace_dir, str(base / "videos"))
                self.assertEqual(partial.theme, "dark")
                self.assertEqual(partial.accent_preset, "emerald")
                self.assertEqual(partial.ui_zoom, 1.0)
                self.assertEqual(partial.window_width, DEFAULT_WINDOW_WIDTH)
                self.assertEqual(partial.window_height, DEFAULT_WINDOW_HEIGHT)
                self.assertIsNone(partial.window_x)
                self.assertIsNone(partial.window_y)
                self.assertFalse(partial.window_maximized)

                # Full CLI reset keeps workspace, also restores appearance defaults
                full = reset_ui_settings(keep_workspace=True, reset_appearance=True)
                reloaded = load_desktop_settings()
                self.assertEqual(reloaded.workspace_dir, str(base / "videos"))
                self.assertEqual(full.theme, "auto")
                self.assertEqual(reloaded.theme, "auto")
                self.assertEqual(reloaded.accent_preset, "google_blue")

    def test_record_crash_writes_redacted_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            with mock.patch.dict(os.environ, _temp_app_env(base), clear=False):
                try:
                    raise RuntimeError("boom with OPENAI_API_KEY=sk-testsecret1234567890")
                except RuntimeError as exc:
                    crash_path = record_crash(
                        type(exc),
                        exc,
                        exc.__traceback__,
                        thread_name="UnitTestThread",
                        show_dialog=False,
                    )
                self.assertEqual(crash_path, desktop_crash_log_file())
                content = crash_path.read_text(encoding="utf-8")
                self.assertIn("UnitTestThread", content)
                self.assertIn("RuntimeError", content)
                self.assertNotIn("sk-testsecret1234567890", content)
                self.assertIn("<REDACTED>", content)

    def test_export_diagnostics_bundle_excludes_secrets_and_redacts_logs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project_dir = base / "project"
            workspace_dir = base / "workspace"
            project_dir.mkdir(parents=True, exist_ok=True)
            workspace_dir.mkdir(parents=True, exist_ok=True)

            # Create local secret files that MUST NEVER enter the diagnostic bundle
            (project_dir / ".env").write_text("OPENAI_API_KEY=sk-verysecret9876543210\n", encoding="utf-8")
            (project_dir / "providers.json").write_text('{"api_key":"sk-provider9876543210"}', encoding="utf-8")
            (workspace_dir / "cookies.txt").write_text(".youtube.com\tTRUE\t/\tTRUE\t0\tSID\tSECRET_COOKIE\n", encoding="utf-8")

            with mock.patch.dict(os.environ, _temp_app_env(base), clear=False):
                desktop_log = desktop_log_file()
                desktop_log.write_text(
                    "INFO startup ok\nDEBUG header Bearer supersecrettoken99999\n",
                    encoding="utf-8",
                )
                out_zip = base / "diag.zip"
                bundle = export_diagnostics_bundle(project_dir, workspace_dir, output_path=out_zip)
                self.assertTrue(bundle.is_file())

                with zipfile.ZipFile(bundle, "r") as zf:
                    names = set(zf.namelist())
                    self.assertIn("app_info.json", names)
                    self.assertIn("desktop_settings.json", names)
                    self.assertIn("jobs/recent_jobs.json", names)
                    self.assertIn("logs/desktop.log", names)

                    for forbidden in (".env", "cookies.txt", "providers.json"):
                        self.assertFalse(any(forbidden in n for n in names), f"Forbidden file in zip: {names}")

                    info_data = json.loads(zf.read("app_info.json").decode("utf-8"))
                    self.assertEqual(info_data["app_user_model_id"], APP_USER_MODEL_ID)

                    log_data = zf.read("logs/desktop.log").decode("utf-8")
                    self.assertIn("INFO startup ok", log_data)
                    self.assertNotIn("supersecrettoken99999", log_data)
                    self.assertIn("<REDACTED>", log_data)

    def test_desktop_cli_info_reset_and_export_diag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            project_dir = Path(__file__).resolve().parent.parent
            with mock.patch.dict(os.environ, _temp_app_env(base), clear=False):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = run_desktop_cli(["--info", "--project-dir", str(project_dir)])
                self.assertEqual(rc, 0)
                payload = json.loads(buf.getvalue())
                self.assertEqual(payload["app_user_model_id"], APP_USER_MODEL_ID)
                self.assertIn("build_summary", payload)

                buf2 = io.StringIO()
                with contextlib.redirect_stdout(buf2):
                    rc2 = run_desktop_cli(["--reset-ui", "--project-dir", str(project_dir)])
                self.assertEqual(rc2, 0)
                reset_payload = json.loads(buf2.getvalue())
                self.assertTrue(reset_payload["ok"])
                self.assertEqual(reset_payload["ui_zoom"], 1.0)

                diag_target = base / "cli-diag.zip"
                buf3 = io.StringIO()
                with contextlib.redirect_stdout(buf3):
                    rc3 = run_desktop_cli(
                        ["--export-diag", str(diag_target), "--project-dir", str(project_dir)]
                    )
                self.assertEqual(rc3, 0)
                diag_payload = json.loads(buf3.getvalue())
                self.assertTrue(Path(diag_payload["diagnostics_zip"]).is_file())

    def test_collect_app_info_contains_expected_fields(self) -> None:
        project_dir = Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, _temp_app_env(Path(tmp)), clear=False):
                info = collect_app_info(project_dir, project_dir)
                self.assertEqual(info["project_dir"], str(project_dir.resolve()))
                self.assertTrue(bool(info["version"]))
                self.assertIn(info["version"], info["build_summary"])


if __name__ == "__main__":
    unittest.main()
