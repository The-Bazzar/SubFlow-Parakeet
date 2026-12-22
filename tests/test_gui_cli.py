import io
import pathlib
import signal
import tomllib
import unittest
from unittest import mock

from subtitle_translation import cli, gui
from subtitle_translation.gui import _runner, maintenance


ROOT = pathlib.Path(__file__).resolve().parents[1]


class GuiCliTests(unittest.TestCase):
    def test_gui_help_matches_public_cli_contract(self):
        output = io.StringIO()
        with mock.patch("sys.stdout", output), self.assertRaises(SystemExit) as caught:
            cli.main(["gui", "--help"])
        self.assertEqual(caught.exception.code, 0)
        text = output.getvalue()
        self.assertIn("usage: subtitle-translation gui", text)
        self.assertIn("--server", text)
        self.assertIn("--host", text)
        self.assertIn("--port", text)
        self.assertIn("--workspace", text)
        self.assertIn("--project-dir", text)
        self.assertIn("--info", text)
        self.assertIn("--export-diag", text)

    def test_gui_dispatches_to_v4_launcher_or_server_mode(self):
        fake_launcher = mock.MagicMock(return_value=0)
        rc = maintenance.run_desktop_cli(
            ["--server", "--host", "127.0.0.1", "--port", "8765"],
            default_project_dir=ROOT,
            launcher=fake_launcher,
        )
        self.assertEqual(rc, 0)
        kwargs = fake_launcher.call_args.kwargs
        self.assertTrue(kwargs["server_mode"])
        self.assertEqual(kwargs["host"], "127.0.0.1")
        self.assertEqual(kwargs["port"], 8765)
        self.assertIsNone(kwargs["workspace_dir"])

    def test_cli_dispatches_gui_lazily_without_touching_other_commands(self):
        with mock.patch.object(gui, "main", return_value=0) as gui_main:
            result = cli.main(["gui", "--info"])
        self.assertEqual(result, 0)
        gui_main.assert_called_once_with(["--info"])

    def test_runner_forwards_args_and_handles_sigbreak_bridge(self):
        with mock.patch.object(cli, "main", return_value=4) as cli_main:
            self.assertEqual(_runner.main(["pipeline", "https://example.com"]), 4)
        cli_main.assert_called_once_with(["pipeline", "https://example.com"])

        received = []
        with mock.patch.object(signal, "getsignal", return_value=lambda sig, _frame: received.append(sig)):
            _runner._forward_break_to_sigint(0, None)
        self.assertEqual(received, [signal.SIGINT])

        with mock.patch.object(signal, "getsignal", return_value=signal.SIG_DFL):
            with self.assertRaises(KeyboardInterrupt):
                _runner._forward_break_to_sigint(0, None)

    def test_pyproject_declares_pure_v4_desktop_extra_without_qt_or_core_bloat(self):
        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn("subtitle-translation-gui", data["project"]["scripts"])
        packages = data["tool"]["setuptools"]["packages"]
        self.assertIn("subtitle_translation.gui", packages)
        self.assertIn("subtitle_translation.gui.server", packages)
        self.assertNotIn("subtitle_translation.desktop_app", packages)

        desktop_extra = " ".join(data["project"]["optional-dependencies"]["desktop"]).lower()
        self.assertIn("fastapi", desktop_extra)
        self.assertIn("uvicorn", desktop_extra)
        self.assertNotIn("pyside", desktop_extra)
        self.assertNotIn("fluent", desktop_extra)

        deps = " ".join(data["project"]["dependencies"]).lower()
        for forbidden in ("fastapi", "uvicorn", "flask", "pyside", "pyqt", "gradio", "streamlit"):
            self.assertNotIn(forbidden, deps)


if __name__ == "__main__":
    unittest.main()
