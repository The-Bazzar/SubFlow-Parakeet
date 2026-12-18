"""Unit tests for #7 AST code-health ratchet and #8 repository doc path linter."""

from __future__ import annotations

import importlib.util
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_script_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CodeHealthRatchetTests(unittest.TestCase):
    def test_detects_broad_silent_except_and_private_test_calls_and_enforces_ratchet(self) -> None:
        health = _load_script_module("check_code_health", "scripts/check_code_health.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "core").mkdir()
            (root / "tests").mkdir()
            (root / "core" / "sample.py").write_text(
                "def ok():\n"
                "    try:\n"
                "        return 1\n"
                "    except Exception:\n"
                "        pass\n",
                encoding="utf-8",
            )
            (root / "tests" / "test_sample.py").write_text(
                "from unittest import mock\n"
                "def f(obj):\n"
                "    obj._internal()\n"
                "    mock.patch.object(obj, '_secret')\n",
                encoding="utf-8",
            )
            totals, _per_file, n_files = health.scan_repository(root)
            self.assertEqual(n_files, 2)
            self.assertEqual(totals["core_broad_except"], 1)
            self.assertEqual(totals["core_silent_except_pass"], 1)
            self.assertEqual(totals["tests_private_attr_calls"], 1)
            self.assertEqual(totals["tests_mock_private_patch"], 1)

            baseline_path = root / "scripts" / "code-health-baseline.json"
            self.assertEqual(health.main(["--root", str(root), "--baseline", str(baseline_path), "--update-baseline"]), 0)
            self.assertEqual(health.main(["--root", str(root), "--baseline", str(baseline_path)]), 0)

            # Adding one more silent except trips the ratchet (exit 1)
            (root / "core" / "sample.py").write_text(
                "def ok():\n"
                "    try:\n"
                "        return 1\n"
                "    except Exception:\n"
                "        pass\n"
                "def worse():\n"
                "    try:\n"
                "        return 2\n"
                "    except:\n"
                "        ...\n",
                encoding="utf-8",
            )
            self.assertEqual(health.main(["--root", str(root), "--baseline", str(baseline_path)]), 1)


class AgentsMdPathCheckTests(unittest.TestCase):
    def test_validates_existing_paths_catches_broken_or_wrong_case_and_ignores_urls(self) -> None:
        checker = _load_script_module("check_agents_md", "scripts/check_agents_md.py")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "docs").mkdir()
            (root / "docs" / "Guide.md").write_text("# Guide\n", encoding="utf-8")
            (root / "AGENTS.md").write_text(
                "See docs/Guide.md and https://example.com/a/b.md and C:\\Temp\\foo.py and /home/u/x.py\n",
                encoding="utf-8",
            )
            docs, refs, errors = checker.check_docs(root)
            self.assertEqual(docs, 1)
            self.assertEqual(refs, 1)
            self.assertEqual(errors, [])

            # Wrong case fails even on case-insensitive Windows NTFS
            (root / "AGENTS.md").write_text("Broken: docs/guide.md and docs/missing.md\n", encoding="utf-8")
            _docs2, refs2, errors2 = checker.check_docs(root)
            self.assertEqual(refs2, 2)
            self.assertEqual(len(errors2), 2)

    def test_real_repository_docs_pass_path_lint(self) -> None:
        checker = _load_script_module("check_agents_md", "scripts/check_agents_md.py")
        docs, refs, errors = checker.check_docs(ROOT)
        self.assertGreaterEqual(docs, 2)
        self.assertGreaterEqual(refs, 5)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
