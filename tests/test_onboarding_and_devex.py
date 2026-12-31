"""Unit tests for P0/P1 onboarding, provider connectivity test, failure hardening, and DevEx gates."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "core"))

from subtitle_translation.gui import config_api, model_discovery
from subtitle_translation.gui import settings as desktop_settings
from subtitle_translation.gui.server import ServerState, create_app


def _load_script(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class PlaceholderAndProviderTestSuite(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.proj = Path(self._tmp.name) / "proj"
        self.ws = Path(self._tmp.name) / "ws"
        self.proj.mkdir()
        self.ws.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_placeholder_secret_detection(self) -> None:
        for sample in ("", "   ", "xxx", "sk-xxx", "sk-or-v1-xxx", "tvly-xxx", "custom-xxx", "YOUR_API_KEY"):
            self.assertTrue(config_api.is_placeholder_secret(sample), sample)
        for real in ("demo-provider-token-12345", "valid-key-sample-001", "ollama"):
            self.assertFalse(config_api.is_placeholder_secret(real), real)

    def test_provider_connection_rejects_placeholder_key_without_network(self) -> None:
        (self.proj / ".env").write_text("TRANSLATE_PROVIDER=deepseek\nDEEPSEEK_API_KEY=sk-xxx\n", encoding="utf-8")
        called: list[str] = []

        def fake_fetcher(url: str, headers: dict[str, str], timeout: float, proxy: str):
            called.append(url)
            return {"data": []}

        res = model_discovery.test_provider_connection(self.proj, "deepseek", fetcher=fake_fetcher)
        self.assertFalse(res["ok"])
        self.assertEqual(res["error_code"], "missing_key")
        self.assertEqual(called, [])

    def test_provider_connection_success_auth_fail_unsupported_and_ollama(self) -> None:
        secret = "unit-test-token-do-not-echo-999"
        (self.proj / ".env").write_text("TRANSLATE_PROVIDER=deepseek\nDEEPSEEK_API_KEY=sk-xxx\n", encoding="utf-8")

        captured_headers: dict[str, str] = {}

        def ok_fetcher(url: str, headers: dict[str, str], timeout: float, proxy: str):
            captured_headers.update(headers)
            return {"data": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]}

        ok_res = model_discovery.test_provider_connection(
            self.proj, "deepseek", api_key_override=secret, fetcher=ok_fetcher
        )
        self.assertTrue(ok_res["ok"])
        self.assertEqual(ok_res["model_count"], 2)
        self.assertEqual(captured_headers.get("Authorization"), f"Bearer {secret}")
        self.assertNotIn(secret, json.dumps(ok_res, ensure_ascii=False))

        def unauth_fetcher(url: str, headers: dict[str, str], timeout: float, proxy: str):
            raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, io.BytesIO(b""))

        unauth_res = model_discovery.test_provider_connection(
            self.proj, "deepseek", api_key_override=secret, fetcher=unauth_fetcher
        )
        self.assertFalse(unauth_res["ok"])
        self.assertEqual(unauth_res["status"], 401)
        self.assertEqual(unauth_res["error_code"], "auth_failed")
        self.assertNotIn(secret, json.dumps(unauth_res, ensure_ascii=False))

        def unsupported_fetcher(url: str, headers: dict[str, str], timeout: float, proxy: str):
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))

        unsup_res = model_discovery.test_provider_connection(
            self.proj, "deepseek", api_key_override=secret, fetcher=unsupported_fetcher
        )
        self.assertFalse(unsup_res["ok"])
        self.assertTrue(unsup_res["unsupported_models_endpoint"])
        self.assertEqual(unsup_res["error_code"], "unsupported_endpoint")

        seen_ollama_urls: list[str] = []

        def ollama_fetcher(url: str, headers: dict[str, str], timeout: float, proxy: str):
            seen_ollama_urls.append(url)
            if url.endswith("/v1/models"):
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, io.BytesIO(b""))
            return {"models": [{"name": "llama4:latest"}]}

        ollama_res = model_discovery.test_provider_connection(self.proj, "llama", fetcher=ollama_fetcher)
        self.assertTrue(ollama_res["ok"])
        self.assertEqual(ollama_res["model_count"], 1)
        self.assertTrue(any(u.endswith("/api/tags") for u in seen_ollama_urls))

    def test_v4_server_provider_test_route_and_onboarding_setting(self) -> None:
        state_dir = Path(self._tmp.name) / "state"
        cfg_dir = Path(self._tmp.name) / "cfg"
        state_dir.mkdir()
        cfg_dir.mkdir()
        (self.proj / ".env").write_text("SEMANTIC_BACKEND=api\nTRANSLATE_PROVIDER=deepseek\nDEEPSEEK_API_KEY=sk-xxx\n", encoding="utf-8")

        with (
            mock.patch.object(desktop_settings, "desktop_config_dir", return_value=cfg_dir),
            mock.patch.object(desktop_settings, "desktop_settings_file", return_value=cfg_dir / "settings.json"),
        ):
            token = "tok-onboarding-test"
            state = ServerState(
                project_dir=self.proj,
                workspace_dir=self.ws,
                token=token,
                state_dir=state_dir,
                persist_settings=True,
            )
            app = create_app(state)
            headers = {"X-SubFlow-Token": token}
            try:
                with TestClient(app) as client:
                    s0 = client.get("/api/settings", headers=headers).json()
                    self.assertFalse(s0["onboarding_completed"])

                    s1 = client.put(
                        "/api/settings",
                        headers=headers,
                        json={"patch": {"onboarding_completed": True}},
                    ).json()
                    self.assertTrue(s1["onboarding_completed"])

                    reloaded = desktop_settings.load_desktop_settings()
                    self.assertTrue(reloaded.onboarding_completed)

                    # Placeholder key fails cleanly with 200 ok=False before hitting network
                    test_res = client.post(
                        "/api/config/providers/deepseek/test",
                        headers=headers,
                        json={"api_key": ""},
                    )
                    self.assertEqual(test_res.status_code, 200)
                    body = test_res.json()
                    self.assertFalse(body["ok"])
                    self.assertEqual(body["error_code"], "missing_key")
            finally:
                state.detach_and_shutdown()


class EnvTemplateAndDevExContractsTests(unittest.TestCase):
    def test_env_example_puts_quick_start_keys_first_with_zero_missing_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = config_api.load_env_schema_and_values(Path(tmp))
            groups = res["groups"]
            self.assertGreaterEqual(len(groups), 5)
            first_keys = {f["key"] for f in groups[0]["fields"]}
            for required in (
                "SEMANTIC_BACKEND",
                "TRANSLATE_PROVIDER",
                "DEEPSEEK_API_KEY",
                "GEMINI_API_KEY",
                "YTDLP_PROXY_ENABLED",
                "YTDLP_PROXY",
                "PIPELINE_SKIP_BURN",
            ):
                self.assertIn(required, first_keys)
            all_keys = [f["key"] for g in groups for f in g["fields"]]
            self.assertEqual(len(all_keys), len(set(all_keys)))
            self.assertIn("TRANSLATE_QA_REPAIR", all_keys)
            self.assertEqual(len(all_keys), 136)

    def test_install_scripts_architecture_doc_and_check_all(self) -> None:
        install_bat = (REPO_ROOT / "install.bat").read_text(encoding="utf-8")
        self.assertIn("winget install Microsoft.PowerShell", install_bat)
        self.assertNotIn("powershell -NoProfile", install_bat)

        setup_ps1 = (REPO_ROOT / "scripts" / "setup.ps1").read_text(encoding="utf-8")
        self.assertIn("GetFolderPath(\"Desktop\")", setup_ps1)

        self.assertTrue((REPO_ROOT / ".editorconfig").is_file())
        self.assertTrue((REPO_ROOT / "docs" / "ARCHITECTURE.md").is_file())
        self.assertTrue((REPO_ROOT / "scripts" / "dev_desktop.sh").is_file())

        check_all = _load_script("check_all", "scripts/check_all.py")
        steps = check_all.build_gate_steps(REPO_ROOT, fast=False)
        names = [s.name for s in steps]
        self.assertIn("AST code health ratchet", names)
        self.assertIn("Repository doc path check", names)
        self.assertIn("Ruff static lint", names)
        self.assertIn("Pyright static type check", names)
        self.assertIn("OpenAPI TypeScript contract check", names)
        self.assertIn("Python pytest suite", names)
        self.assertIn("Frontend TypeScript check", names)
        self.assertIn("Rust cargo clippy", names)

        exporter = _load_script("export_oss_release", "scripts/export_oss_release.py")
        self.assertNotIn("docs/ARCHITECTURE.md", exporter.PRUNE_FROM_PUBLIC_EXPORT)


if __name__ == "__main__":
    unittest.main()
