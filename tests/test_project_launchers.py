import pathlib
import re
import shutil
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
BASH = shutil.which("bash")


class ProjectLauncherTests(unittest.TestCase):
    def test_bash_scripts_are_syntactically_valid(self):
        if not BASH or sys.platform == "win32":
            self.skipTest("requires bash")
        for path in sorted(SCRIPTS.glob("*.sh")):
            with self.subTest(path=path.name):
                result = subprocess.run([BASH, "-n", str(path)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_cli_help_has_no_manual_worker_count_options(self):
        result = subprocess.run(
            [sys.executable, "-m", "subtitle_translation", "batch", "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(re.search(r"(?:^|\s)(?:-j|--jobs|--io-jobs|-MaxJobs)(?:\s|$)", result.stdout))


if __name__ == "__main__":
    unittest.main()
