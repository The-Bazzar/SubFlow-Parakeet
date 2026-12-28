"""Contract tests for v5 Phase 4 self-contained runtime staging and CI workflows."""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_stage_module():
    path = REPO_ROOT / "scripts" / "stage_bundled_runtime.py"
    spec = importlib.util.spec_from_file_location("stage_bundled_runtime", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["stage_bundled_runtime"] = mod
    spec.loader.exec_module(mod)
    return mod


class V5Phase4PackagingTests(unittest.TestCase):
    def test_stage_bundled_runtime_creates_clean_payload_and_manifest(self) -> None:
        mod = _load_stage_module()
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "stage"
            res = mod.stage_bundled_runtime(REPO_ROOT, out_dir, include_uv=False, create_venv=False)
            runtime_dir = Path(res["runtime_dir"])
            manifest_path = Path(res["manifest_path"])
            self.assertTrue((runtime_dir / "core" / "subtitle_translation" / "__init__.py").is_file())
            self.assertTrue((runtime_dir / "pyproject.toml").is_file())
            self.assertTrue((runtime_dir / "uv.lock").is_file())
            self.assertFalse(list(runtime_dir.rglob("__pycache__")))
            self.assertFalse(list(runtime_dir.rglob("*.pyc")))

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema_version"], 1)
            self.assertGreater(manifest["core_files_count"], 50)
            self.assertIn("pyproject.toml", manifest["checksums"])
            self.assertIn("uv.lock", manifest["checksums"])

    def test_ci_workflows_enforce_pytest_pyright_openapi_and_multiplatform_release(self) -> None:
        tests_wf = (REPO_ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
        self.assertIn("uv run pyright", tests_wf)
        self.assertIn("scripts/export_openapi.py --check", tests_wf)
        self.assertIn("uv run pytest", tests_wf)
        self.assertIn("cargo clippy", tests_wf)

        release_wf = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("pwsh -NoProfile -ExecutionPolicy Bypass -File scripts/build_v4_tauri.ps1", release_wf)
        self.assertNotIn("powershell -ExecutionPolicy", release_wf)
        self.assertIn("macos-latest", release_wf)
        self.assertIn("ubuntu-latest", release_wf)
        self.assertIn("windows-latest", release_wf)
        self.assertIn("scripts/build_v4_tauri.sh", release_wf)

        self.assertTrue((REPO_ROOT / "scripts" / "build_v4_tauri.sh").is_file())

    def test_tauri_bundles_runtime_resources_and_has_first_run_bootstrapper(self) -> None:
        tauri_conf = json.loads(
            (REPO_ROOT / "apps" / "desktop-v4" / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8")
        )
        resources = tauri_conf.get("bundle", {}).get("resources", [])
        self.assertIn("resources/runtime/**/*", resources)
        self.assertTrue((REPO_ROOT / "apps" / "desktop-v4" / "src-tauri" / "resources" / "runtime" / ".keep").is_file())
        self.assertTrue((REPO_ROOT / "apps" / "desktop-v4" / "src-tauri" / "src" / "bootstrap.rs").is_file())
        self.assertTrue(
            (REPO_ROOT / "apps" / "desktop-v4" / "src" / "components" / "shell" / "RuntimeBootstrapScreen.tsx").is_file()
        )


if __name__ == "__main__":
    unittest.main()
