import io
import pathlib
import signal
import tomllib
import unittest
from unittest import mock

from subtitle_translation import cli, gui
from subtitle_translation.gui import _runner


ROOT = pathlib.Path(__file__).resolve().parents[1]


class GuiCliTests(unittest.TestCase):
    def test_gui_help_matches_public_cli_contract(self):
        output = io.StringIO()
        with mock.patch("sys.stdout", output), self.assertRaises(SystemExit) as caught:
            cli.main(["gui", "--help"])
        self.assertEqual(caught.exception.code, 0)
        text = output.getvalue()
        self.assertIn("usage: subtitle-translation gui", text)
        self.assertIn("--desktop", text)
        self.assertIn("--width", text)
        self.assertIn("--height", text)
        self.assertIn("--workspace", text)
        self.assertIn("--project-dir", text)

    def test_gui_dispatches_directly_to_native_desktop_app(self):
        serve_desktop = mock.MagicMock(return_value=0)
        fake_desktop = mock.MagicMock()
        fake_desktop.serve_desktop_gui = serve_desktop
        with mock.patch.dict("sys.modules", {"subtitle_translation.gui.desktop": fake_desktop}):
            self.assertEqual(gui.main(["--width", "1280", "--height", "800"]), 0)
        kwargs = serve_desktop.call_args.kwargs
        self.assertEqual(kwargs["width"], 1280)
        self.assertEqual(kwargs["height"], 800)
        self.assertIsNone(kwargs["workspace_dir"])

    def test_cli_dispatches_gui_lazily_without_touching_other_commands(self):
        with mock.patch.object(gui, "main", return_value=0) as gui_main:
            result = cli.main(["gui", "--width", "1400"])
        self.assertEqual(result, 0)
        gui_main.assert_called_once_with(["--width", "1400"])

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

    def test_desktop_launch_scripts_follow_launcher_contract(self):
        ps1 = (ROOT / "scripts" / "desktop.ps1").read_text(encoding="utf-8")
        self.assertIn("desktop.pyw", ps1)
        self.assertIn("-m subtitle_translation", ps1)
        pyw = (ROOT / "scripts" / "desktop.pyw").read_text(encoding="utf-8")
        self.assertIn("launch_desktop_app", pyw)
        self.assertNotIn("translate_srt.py", pyw)
        self.assertNotIn("batch_runtime.py", pyw)

    def test_pyproject_declares_qml_package_data_without_extra_core_deps(self):
        data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn("subtitle-translation-gui", data["project"]["scripts"])
        self.assertIn("subtitle_translation.gui", data["tool"]["setuptools"]["packages"])
        self.assertIn("subtitle_translation.desktop_app", data["tool"]["setuptools"]["packages"])
        pkg_data = data["tool"]["setuptools"]["package-data"]["subtitle_translation"]
        self.assertIn("desktop_app/qml/*.qml", pkg_data)
        self.assertIn("desktop_app/qml/components/*", pkg_data)
        self.assertIn("desktop_app/qml/pages/*", pkg_data)
        desktop_extra = " ".join(data["project"]["optional-dependencies"]["desktop"]).lower()
        self.assertIn("pyside6", desktop_extra)
        self.assertNotIn("fluent", desktop_extra)
        deps = " ".join(data["project"]["dependencies"]).lower()
        for forbidden in ("fastapi", "uvicorn", "flask", "pyside", "pyqt", "gradio", "streamlit"):
            self.assertNotIn(forbidden, deps)


if __name__ == "__main__":
    unittest.main()
