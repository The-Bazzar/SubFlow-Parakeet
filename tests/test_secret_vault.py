from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from subtitle_translation import hardware, llm_session, secret_vault
from subtitle_translation.batch import runtime as batch_runtime
from subtitle_translation.config import ProjectConfig
from subtitle_translation.gui import config_api, env_inspector, env_schema, model_discovery
from subtitle_translation.gui.server import ServerState, create_app


class InMemoryVault:
    """Hermetic in-memory fake OS keychain backend for unit tests."""

    def __init__(
        self,
        initial: dict[str, str] | None = None,
        *,
        error: Exception | None = None,
        available: bool = True,
        fail_keys: dict[str, Exception] | None = None,
    ) -> None:
        self.store: dict[str, str] = dict(initial or {})
        self.error = error
        self.available = available
        self.fail_keys: dict[str, Exception] = dict(fail_keys or {})
        self.calls: list[tuple[str, str]] = []

    def status(self) -> dict[str, Any]:
        self.calls.append(("status", ""))
        return {
            "available": self.available,
            "backend_label": "InMemory Fake Vault",
            "platform": "test",
        }

    def get_secret(self, key: str) -> str | None:
        self.calls.append(("get_secret", key))
        if key in self.fail_keys:
            raise self.fail_keys[key]
        if self.error is not None:
            raise self.error
        return self.store.get(key)

    def set_secret(self, key: str, value: str) -> None:
        self.calls.append(("set_secret", key))
        if key in self.fail_keys:
            raise self.fail_keys[key]
        if self.error is not None:
            raise self.error
        self.store[key] = value

    def delete_secret(self, key: str) -> bool:
        self.calls.append(("delete_secret", key))
        if key in self.fail_keys:
            raise self.fail_keys[key]
        if self.error is not None:
            raise self.error
        return self.store.pop(key, None) is not None


def _clear_disable_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SUBFLOW_DISABLE_KEYCHAIN", raising=False)


def test_validate_secret_key_accepts_env_keys_and_rejects_invalid() -> None:
    assert secret_vault.validate_secret_key("OPENAI_API_KEY") == "OPENAI_API_KEY"
    assert secret_vault.validate_secret_key("  DEEPSEEK_API_KEY_2  ") == "DEEPSEEK_API_KEY_2"
    assert secret_vault.validate_secret_key("AB") == "AB"
    assert secret_vault.validate_secret_key("A" + "B" * 63) == "A" + "B" * 63

    for bad in (
        "",
        "A",
        "A" * 65,
        "lowercase_key",
        "Mixed_Case",
        "1LEADING_DIGIT",
        "BAD/PATH",
        "BAD;CMD",
        "KEY-DASH",
        "KEY WITH SPACE",
        "BAD\nKEY",
    ):
        with pytest.raises(ValueError):
            secret_vault.validate_secret_key(bad)


def test_parse_and_format_keychain_ref() -> None:
    assert secret_vault.KEYCHAIN_REF_PREFIX == "keychain:"
    assert secret_vault.is_keychain_ref("keychain:DEEPSEEK_API_KEY") is True
    assert secret_vault.is_keychain_ref("  keychain:OPENAI_API_KEY  ") is True
    assert secret_vault.is_keychain_ref("sk-plaintext") is False
    assert secret_vault.is_keychain_ref("") is False
    assert secret_vault.is_keychain_ref(None) is False

    assert secret_vault.parse_keychain_ref("keychain:DEEPSEEK_API_KEY") == "DEEPSEEK_API_KEY"
    assert secret_vault.parse_keychain_ref("  keychain:OPENAI_API_KEY ") == "OPENAI_API_KEY"
    assert secret_vault.parse_keychain_ref("sk-plaintext") is None
    assert secret_vault.parse_keychain_ref("") is None
    assert secret_vault.parse_keychain_ref(None) is None

    for malformed in ("keychain:", "keychain:bad;key", "keychain:lowercase", "keychain:A/B"):
        with pytest.raises(ValueError):
            secret_vault.parse_keychain_ref(malformed)

    assert secret_vault.format_keychain_ref("OPENAI_API_KEY") == "keychain:OPENAI_API_KEY"
    with pytest.raises(ValueError):
        secret_vault.format_keychain_ref("bad-key")


def test_crud_and_nested_override_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_disable_flag(monkeypatch)
    outer = InMemoryVault({"OPENAI_API_KEY": "sk-outer"})
    inner = InMemoryVault()

    with secret_vault.override_vault_backend(outer):
        assert secret_vault.vault_status()["available"] is True
        assert secret_vault.get_secret("OPENAI_API_KEY") == "sk-outer"

        with pytest.raises(RuntimeError, match="boom"):
            with secret_vault.override_vault_backend(inner):
                assert secret_vault.get_secret("OPENAI_API_KEY") is None
                secret_vault.set_secret("OPENAI_API_KEY", "sk-inner")
                assert secret_vault.get_secret("OPENAI_API_KEY") == "sk-inner"
                assert secret_vault.delete_secret("OPENAI_API_KEY") is True
                assert secret_vault.delete_secret("OPENAI_API_KEY") is False
                raise RuntimeError("boom")

        assert secret_vault.get_secret("OPENAI_API_KEY") == "sk-outer"
        with pytest.raises(ValueError):
            secret_vault.get_secret("bad;key")
        with pytest.raises(ValueError):
            secret_vault.set_secret("bad;key", "val")
        with pytest.raises(ValueError):
            secret_vault.delete_secret("bad;key")


def test_resolve_env_secrets_and_never_logs_secret_value(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _clear_disable_flag(monkeypatch)
    secret_val = "sk-super-sensitive-token-value-12345"
    vault = InMemoryVault({"DEEPSEEK_API_KEY": secret_val})
    source = {
        "DEEPSEEK_API_KEY": "keychain:DEEPSEEK_API_KEY",
        "MISSING_API_KEY": "keychain:MISSING_API_KEY",
        "MALFORMED_API_KEY": "keychain:bad;key",
        "PLAIN_KEY": "sk-plain-value",
        "OTHER_VAR": "hello",
    }

    with caplog.at_level(logging.DEBUG, logger="subtitle_translation.secret_vault"):
        with secret_vault.override_vault_backend(vault):
            resolved = secret_vault.resolve_env_secrets(source)

    assert resolved == {
        "DEEPSEEK_API_KEY": secret_val,
        "MISSING_API_KEY": "",
        "MALFORMED_API_KEY": "",
        "PLAIN_KEY": "sk-plain-value",
        "OTHER_VAR": "hello",
    }
    assert source["DEEPSEEK_API_KEY"] == "keychain:DEEPSEEK_API_KEY"
    log_text = caplog.text
    assert secret_val not in log_text
    assert "MISSING_API_KEY" in log_text
    assert "bad;key" not in log_text


def test_resolve_secret_value_handles_backend_error_without_leaking(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _clear_disable_flag(monkeypatch)
    leaked_msg = "sk-should-never-appear-in-logs"
    vault = InMemoryVault(error=OSError(leaked_msg))

    with caplog.at_level(logging.WARNING, logger="subtitle_translation.secret_vault"):
        with secret_vault.override_vault_backend(vault):
            value, was_ref = secret_vault.resolve_secret_value("keychain:OPENAI_API_KEY")

    assert (value, was_ref) == ("", True)
    assert "OPENAI_API_KEY" in caplog.text
    assert leaked_msg not in caplog.text


def test_project_config_load_resolves_keychain_with_env_precedence(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_disable_flag(monkeypatch)
    (tmp_path / ".env").write_text(
        "\n".join(
            [
                "DEEPSEEK_API_KEY=keychain:DEEPSEEK_API_KEY",
                'OPENAI_API_KEY="keychain:OPENAI_API_KEY"',
                "GEMINI_API_KEY=keychain:GEMINI_API_KEY",
                "PLAIN_SETTING=abc",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env-override")
    monkeypatch.setenv("GEMINI_API_KEY", "keychain:GEMINI_API_KEY")

    vault = InMemoryVault(
        {
            "DEEPSEEK_API_KEY": "sk-from-vault-ds",
            "OPENAI_API_KEY": "sk-from-vault-openai",
            "GEMINI_API_KEY": "sk-from-vault-gemini",
        }
    )
    with secret_vault.override_vault_backend(vault):
        cfg = ProjectConfig.load(tmp_path, tmp_path)

    assert cfg.get("DEEPSEEK_API_KEY") == "sk-from-vault-ds"
    assert cfg.get("OPENAI_API_KEY") == "sk-env-override"
    assert cfg.get("GEMINI_API_KEY") == "sk-from-vault-gemini"
    assert cfg.get("PLAIN_SETTING") == "abc"


def test_llm_session_load_env_and_batch_load_project_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_disable_flag(monkeypatch)
    (tmp_path / ".env").write_text(
        "DEEPSEEK_API_KEY=keychain:DEEPSEEK_API_KEY\nOPENAI_API_KEY=keychain:OPENAI_API_KEY\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-live-override")

    vault = InMemoryVault(
        {
            "DEEPSEEK_API_KEY": "sk-vault-ds",
            "OPENAI_API_KEY": "sk-vault-oa",
        }
    )
    with secret_vault.override_vault_backend(vault):
        session_env = llm_session.load_env(str(tmp_path))
        batch_env = batch_runtime.load_project_environment(
            tmp_path,
            environ={"OPENAI_API_KEY": "sk-batch-override"},
        )

    assert session_env["DEEPSEEK_API_KEY"] == "sk-vault-ds"
    assert session_env["OPENAI_API_KEY"] == "sk-live-override"
    assert batch_env["DEEPSEEK_API_KEY"] == "sk-vault-ds"
    assert batch_env["OPENAI_API_KEY"] == "sk-batch-override"


def test_model_discovery_test_provider_connection_resolves_keychain_ref(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_disable_flag(monkeypatch)
    (tmp_path / "providers.json").write_text(
        json.dumps(
            {
                "deepseek": {
                    "url": "https://api.deepseek.com/v1",
                    "env_key": "DEEPSEEK_API_KEY",
                    "default_model": "deepseek-chat",
                },
                "custom": {
                    "url": "https://example.invalid/v1",
                    "api_key": "keychain:CUSTOM_API_KEY",
                    "default_model": "custom-chat",
                },
            }
        ),
        encoding="utf-8",
    )
    seen_headers: list[dict[str, str]] = []

    def fake_fetcher(url: str, headers: dict[str, str], timeout: float, proxy_url: str) -> Any:
        seen_headers.append(dict(headers))
        return {"data": [{"id": "deepseek-chat"}]}

    vault = InMemoryVault({"DEEPSEEK_API_KEY": "sk-vault-ds-ok", "CUSTOM_API_KEY": "sk-vault-custom"})
    with secret_vault.override_vault_backend(vault):
        ok_res = model_discovery.test_provider_connection(
            tmp_path,
            "deepseek",
            api_key_override="keychain:DEEPSEEK_API_KEY",
            fetcher=fake_fetcher,
        )
        custom_res = model_discovery.test_provider_connection(
            tmp_path,
            "custom",
            fetcher=fake_fetcher,
        )
        missing_res = model_discovery.test_provider_connection(
            tmp_path,
            "deepseek",
            api_key_override="keychain:MISSING_KEY",
            fetcher=fake_fetcher,
        )

    assert ok_res["ok"] is True
    assert seen_headers[0]["Authorization"] == "Bearer sk-vault-ds-ok"
    assert custom_res["ok"] is True
    assert seen_headers[1]["Authorization"] == "Bearer sk-vault-custom"
    assert missing_res["ok"] is False
    assert missing_res["error_code"] == "missing_key"
    assert len(seen_headers) == 2


def test_disable_keychain_env_reports_unavailable_and_skips_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUBFLOW_DISABLE_KEYCHAIN", "1")
    spy = InMemoryVault({"OPENAI_API_KEY": "sk-should-not-be-read"})

    with secret_vault.override_vault_backend(spy):
        status = secret_vault.vault_status()
        assert status["available"] is False
        assert secret_vault.get_secret("OPENAI_API_KEY") is None
        with pytest.raises(RuntimeError):
            secret_vault.set_secret("OPENAI_API_KEY", "sk-new")
        assert secret_vault.delete_secret("OPENAI_API_KEY") is False
        resolved = secret_vault.resolve_env_secrets({"OPENAI_API_KEY": "keychain:OPENAI_API_KEY"})

    assert resolved == {"OPENAI_API_KEY": ""}
    assert spy.calls == []


def test_quoted_keychain_refs_resolve_across_all_env_loaders(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_disable_flag(monkeypatch)
    (tmp_path / ".env").write_text(
        "\n".join(
            [
                'OPENAI_API_KEY="keychain:OPENAI_API_KEY"',
                "DEEPSEEK_API_KEY='keychain:DEEPSEEK_API_KEY'",
                'PLAIN_QUOTED="hello"',
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    vault = InMemoryVault(
        {
            "OPENAI_API_KEY": "sk-quoted-oa",
            "DEEPSEEK_API_KEY": "sk-quoted-ds",
        }
    )
    with secret_vault.override_vault_backend(vault):
        cfg = ProjectConfig.load(tmp_path, tmp_path)
        session_env = llm_session.load_env(str(tmp_path))
        batch_env = batch_runtime.load_project_environment(tmp_path, environ={})

    assert cfg.get("OPENAI_API_KEY") == "sk-quoted-oa"
    assert cfg.get("DEEPSEEK_API_KEY") == "sk-quoted-ds"
    assert cfg.get("PLAIN_QUOTED") == "hello"

    assert session_env["OPENAI_API_KEY"] == "sk-quoted-oa"
    assert session_env["DEEPSEEK_API_KEY"] == "sk-quoted-ds"
    assert session_env["PLAIN_QUOTED"] == '"hello"'

    assert batch_env["OPENAI_API_KEY"] == "sk-quoted-oa"
    assert batch_env["DEEPSEEK_API_KEY"] == "sk-quoted-ds"
    assert batch_env["PLAIN_QUOTED"] == '"hello"'


def test_adjacent_providers_json_api_key_readers_resolve_keychain_ref(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_disable_flag(monkeypatch)
    monkeypatch.setenv("TRANSLATE_PROVIDER", "custom")
    monkeypatch.setattr(ProjectConfig, "resolve_tool", lambda self, env_key, default: None)
    monkeypatch.setattr(
        hardware,
        "detect_hardware_profile",
        lambda: hardware.HardwareProfile(
            os_name="linux",
            arch="x86_64",
            cpu_count=4,
            ram_gb=16.0,
            gpu_vendor="none",
            gpu_name="none",
            vram_mb=0,
            cuda_driver_version="",
            nvidia_driver_version="",
            torch_backend="cpu",
            onnx_accelerator="cpu",
            nvenc_available=False,
            videotoolbox_available=False,
            recommended_quantization="int8",
            recommended_profile="cpu",
            summary="CPU",
        ),
    )

    (tmp_path / "providers.json").write_text(
        json.dumps(
            {
                "custom": {
                    "url": "https://example.invalid/v1",
                    "api_key": "keychain:CUSTOM_API_KEY",
                    "default_model": "custom-chat",
                }
            }
        ),
        encoding="utf-8",
    )

    seen_headers: list[dict[str, str]] = []

    def fake_fetcher(url: str, headers: dict[str, str], timeout: float, proxy_url: str) -> Any:
        seen_headers.append(dict(headers))
        return {"data": [{"id": "custom-chat"}]}

    with secret_vault.override_vault_backend(InMemoryVault({"CUSTOM_API_KEY": "sk-vault-custom"})):
        models_ok = model_discovery.fetch_provider_models(
            tmp_path,
            "custom",
            force_refresh=True,
            fetcher=fake_fetcher,
        )
        health_ok = env_inspector.inspect_environment(tmp_path, tmp_path)
        doc_ok = hardware.run_doctor(tmp_path, tmp_path)

    assert models_ok["ok"] is True
    assert seen_headers[0]["Authorization"] == "Bearer sk-vault-custom"
    custom_ok = next(p for p in health_ok["api_providers"] if p["provider"] == "custom")
    assert custom_ok["configured"] is True
    assert health_ok["flags"]["api_key_configured"] is True
    sem_ok = next(c for c in doc_ok["checks"] if c["name"] == "semantic")
    assert sem_ok["ok"] is True

    with secret_vault.override_vault_backend(InMemoryVault()):
        models_missing = model_discovery.fetch_provider_models(
            tmp_path,
            "custom",
            force_refresh=True,
            fetcher=fake_fetcher,
        )
        health_missing = env_inspector.inspect_environment(tmp_path, tmp_path)
        doc_missing = hardware.run_doctor(tmp_path, tmp_path)

    assert models_missing["ok"] is False
    assert len(seen_headers) == 1
    custom_missing = next(p for p in health_missing["api_providers"] if p["provider"] == "custom")
    assert custom_missing["configured"] is False
    assert health_missing["flags"]["api_key_configured"] is False
    sem_missing = next(c for c in doc_missing["checks"] if c["name"] == "semantic")
    assert sem_missing["ok"] is False


def _make_test_app(tmp_path: Path) -> tuple[ServerState, Any, dict[str, str]]:
    proj = tmp_path / "proj"
    ws = tmp_path / "ws"
    state_dir = tmp_path / "state"
    proj.mkdir(exist_ok=True)
    ws.mkdir(exist_ok=True)
    state_dir.mkdir(exist_ok=True)
    token = "test-secret-vault-token-123"
    state = ServerState(
        project_dir=proj,
        workspace_dir=ws,
        token=token,
        state_dir=state_dir,
        persist_settings=False,
    )
    app = create_app(state)
    return state, app, {"X-SubFlow-Token": token}


def test_validate_env_updates_keychain_refs() -> None:
    assert env_schema.validate_env_updates({"DEEPSEEK_API_KEY": "keychain:DEEPSEEK_API_KEY"}) == []

    bad_cases = [
        {"DEEPSEEK_API_KEY": "keychain:bad;key"},
        {"DEEPSEEK_API_KEY": "keychain:"},
        {"DEEPSEEK_API_KEY": "KEYCHAIN:DEEPSEEK_API_KEY"},
        {"DEEPSEEK_API_KEY": "keychain:lowercase_key"},
        {"LOG_LEVEL": "keychain:DEEPSEEK_API_KEY"},
    ]
    for case in bad_cases:
        errs = env_schema.validate_env_updates(case)
        assert len(errs) == 1, f"expected 1 error for {case}, got {errs}"
        assert errs[0]["key"] in case


def test_load_env_schema_reports_secret_sources_without_decrypting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_disable_flag(monkeypatch)
    (tmp_path / ".env").write_text(
        "\n".join(
            [
                "DEEPSEEK_API_KEY=keychain:DEEPSEEK_API_KEY",
                "OPENAI_API_KEY=sk-plaintext-live",
                "GEMINI_API_KEY=sk-xxx",
                "OLLAMA_API_KEY=ollama",
                "MY_CUSTOM_API_KEY=custom-plain-secret",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    vault = InMemoryVault({"DEEPSEEK_API_KEY": "sk-never-exposed-in-env-api"})
    with secret_vault.override_vault_backend(vault):
        data = env_schema.load_env_schema_and_values(tmp_path)

    assert data["keychain_available"] is True
    assert data["keychain_backend"] == "InMemory Fake Vault"
    assert data["values"]["DEEPSEEK_API_KEY"] == "keychain:DEEPSEEK_API_KEY"
    assert "sk-never-exposed-in-env-api" not in json.dumps(data)
    assert data["secret_sources"]["DEEPSEEK_API_KEY"] == "keychain"
    assert data["secret_sources"]["OPENAI_API_KEY"] == "plaintext"
    assert data["secret_sources"]["GEMINI_API_KEY"] == "empty"
    assert data["secret_sources"]["OLLAMA_API_KEY"] == "empty"
    assert data["secret_sources"]["MY_CUSTOM_API_KEY"] == "plaintext"
    assert data["plaintext_secret_keys"] == ["OPENAI_API_KEY", "MY_CUSTOM_API_KEY"]


def test_save_env_values_keychain_store_preserve_clear_and_abort(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_disable_flag(monkeypatch)
    vault = InMemoryVault()
    with secret_vault.override_vault_backend(vault):
        saved = env_schema.save_env_values(
            tmp_path,
            updates={
                "DEEPSEEK_API_KEY": "sk-ds-real-1",
                "GEMINI_API_KEY": "sk-xxx",
                "OLLAMA_API_KEY": "ollama",
                "LOG_LEVEL": "INFO",
            },
            store_secrets_in_keychain=True,
        )
        assert vault.store == {"DEEPSEEK_API_KEY": "sk-ds-real-1"}
        assert saved["values"]["DEEPSEEK_API_KEY"] == "keychain:DEEPSEEK_API_KEY"
        assert saved["values"]["GEMINI_API_KEY"] == "sk-xxx"
        assert saved["values"]["OLLAMA_API_KEY"] == "ollama"
        env_text = (tmp_path / ".env").read_text(encoding="utf-8")
        assert "DEEPSEEK_API_KEY=keychain:DEEPSEEK_API_KEY" in env_text
        assert "sk-ds-real-1" not in env_text

        # Passing existing keychain ref must preserve vault value without overwriting
        vault.calls.clear()
        env_schema.save_env_values(
            tmp_path,
            updates={"DEEPSEEK_API_KEY": "keychain:DEEPSEEK_API_KEY", "LOG_LEVEL": "DEBUG"},
            store_secrets_in_keychain=True,
        )
        assert vault.store == {"DEEPSEEK_API_KEY": "sk-ds-real-1"}
        assert ("set_secret", "DEEPSEEK_API_KEY") not in vault.calls

        # Saving raw_text must not silently rewrite plaintext into keychain:
        env_schema.save_env_values(
            tmp_path,
            raw_text="DEEPSEEK_API_KEY=keychain:DEEPSEEK_API_KEY\nOPENAI_API_KEY=sk-raw-plain\n",
            store_secrets_in_keychain=True,
        )
        assert "OPENAI_API_KEY=sk-raw-plain" in (tmp_path / ".env").read_text(encoding="utf-8")
        assert "OPENAI_API_KEY" not in vault.store

        # Clearing a keychain-backed key to "" clears .env and deletes the vault entry
        cleared = env_schema.save_env_values(
            tmp_path,
            updates={"DEEPSEEK_API_KEY": ""},
            store_secrets_in_keychain=True,
        )
        assert cleared["values"]["DEEPSEEK_API_KEY"] == ""
        assert "DEEPSEEK_API_KEY" not in vault.store

    # Vault write failure aborts without overwriting existing .env value or leaking raw error
    (tmp_path / ".env").write_text("OPENAI_API_KEY=sk-existing-keep\n", encoding="utf-8")
    failing_vault = InMemoryVault(error=OSError("sk-do-not-leak"))
    with secret_vault.override_vault_backend(failing_vault):
        with pytest.raises(RuntimeError) as exc_info:
            env_schema.save_env_values(
                tmp_path,
                updates={"OPENAI_API_KEY": "sk-new-secret"},
                store_secrets_in_keychain=True,
            )
    assert "sk-do-not-leak" not in str(exc_info.value)
    assert "OSError" in str(exc_info.value)
    assert exc_info.value.__cause__ is None
    assert "OPENAI_API_KEY=sk-existing-keep" in (tmp_path / ".env").read_text(encoding="utf-8")

    # Unavailable vault refuses to silently downgrade plaintext secrets when keychain is requested
    unavailable_vault = InMemoryVault(available=False)
    with secret_vault.override_vault_backend(unavailable_vault):
        with pytest.raises(RuntimeError, match="不支持系统密钥库"):
            env_schema.save_env_values(
                tmp_path,
                updates={"GEMINI_API_KEY": "sk-never-write-plaintext"},
                store_secrets_in_keychain=True,
            )
        # Non-secret updates and existing keychain refs still proceed safely
        non_secret_res = env_schema.save_env_values(
            tmp_path,
            updates={"LOG_LEVEL": "WARNING", "DEEPSEEK_API_KEY": "keychain:DEEPSEEK_API_KEY"},
            store_secrets_in_keychain=True,
        )
    env_after_unavail = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "sk-never-write-plaintext" not in env_after_unavail
    assert non_secret_res["values"]["LOG_LEVEL"] == "WARNING"


def test_save_env_values_default_preserves_plaintext_behavior(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_disable_flag(monkeypatch)
    vault = InMemoryVault()
    with secret_vault.override_vault_backend(vault):
        res = env_schema.save_env_values(
            tmp_path,
            updates={"DEEPSEEK_API_KEY": "sk-plain-default"},
        )
    assert res["values"]["DEEPSEEK_API_KEY"] == "sk-plain-default"
    assert "DEEPSEEK_API_KEY=sk-plain-default" in (tmp_path / ".env").read_text(encoding="utf-8")
    assert vault.store == {}
    assert vault.calls == [("status", "")]


def test_api_env_keychain_and_migrate_endpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_disable_flag(monkeypatch)
    state, app, headers = _make_test_app(tmp_path)
    try:
        (state.project_dir / ".env").write_text(
            "\n".join(
                [
                    "DEEPSEEK_API_KEY=sk-ds-migrate",
                    "OPENAI_API_KEY=sk-oa-migrate",
                    "GEMINI_API_KEY=sk-xxx",
                    "OLLAMA_API_KEY=ollama",
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        vault = InMemoryVault()
        assert config_api.migrate_plaintext_secrets_to_keychain is env_schema.migrate_plaintext_secrets_to_keychain

        with TestClient(app) as client:
            with secret_vault.override_vault_backend(vault):
                bad = client.put(
                    "/api/config/env",
                    headers=headers,
                    json={"updates": {"LOG_LEVEL": "keychain:DEEPSEEK_API_KEY"}},
                )
                assert bad.status_code == 422

                saved = client.put(
                    "/api/config/env",
                    headers=headers,
                    json={
                        "updates": {"OPENROUTER_API_KEY": "sk-or-from-api"},
                        "store_secrets_in_keychain": True,
                    },
                )
                assert saved.status_code == 200
                saved_body = saved.json()
                assert saved_body["values"]["OPENROUTER_API_KEY"] == "keychain:OPENROUTER_API_KEY"
                assert saved_body["secret_sources"]["OPENROUTER_API_KEY"] == "keychain"
                assert vault.store["OPENROUTER_API_KEY"] == "sk-or-from-api"

                mig = client.post("/api/config/secrets/migrate", headers=headers)
                assert mig.status_code == 200
                body = mig.json()
                assert body["ok"] is True
                assert body["migrated_keys"] == ["DEEPSEEK_API_KEY", "OPENAI_API_KEY"]
                assert body["failed"] == {}
                assert body["env"]["plaintext_secret_keys"] == []
                assert body["env"]["values"]["DEEPSEEK_API_KEY"] == "keychain:DEEPSEEK_API_KEY"
                assert body["env"]["values"]["OPENAI_API_KEY"] == "keychain:OPENAI_API_KEY"
                assert body["env"]["values"]["GEMINI_API_KEY"] == "sk-xxx"
                assert body["env"]["values"]["OLLAMA_API_KEY"] == "ollama"
                assert vault.store["DEEPSEEK_API_KEY"] == "sk-ds-migrate"
                assert vault.store["OPENAI_API_KEY"] == "sk-oa-migrate"

            # Partial failure: only keys that succeeded are replaced in .env; secret is never leaked
            (state.project_dir / ".env").write_text(
                "DEEPSEEK_API_KEY=sk-ok-key\nOPENAI_API_KEY=sk-fail-secret-value\n",
                encoding="utf-8",
            )
            partial_vault = InMemoryVault(
                fail_keys={"OPENAI_API_KEY": OSError("denied sk-fail-secret-value")}
            )
            with secret_vault.override_vault_backend(partial_vault):
                partial = client.post("/api/config/secrets/migrate", headers=headers)
            assert partial.status_code == 200
            pbody = partial.json()
            assert pbody["ok"] is False
            assert pbody["migrated_keys"] == ["DEEPSEEK_API_KEY"]
            assert "OPENAI_API_KEY" in pbody["failed"]
            assert "sk-fail-secret-value" not in json.dumps(pbody["failed"])
            env_after = (state.project_dir / ".env").read_text(encoding="utf-8")
            assert "DEEPSEEK_API_KEY=keychain:DEEPSEEK_API_KEY" in env_after
            assert "OPENAI_API_KEY=sk-fail-secret-value" in env_after
            assert partial_vault.store == {"DEEPSEEK_API_KEY": "sk-ok-key"}

            # Unavailable backend returns 503 cleanly on migrate and refuses silent downgrade on PUT
            unavailable_vault = InMemoryVault(available=False)
            with secret_vault.override_vault_backend(unavailable_vault):
                unavail = client.post("/api/config/secrets/migrate", headers=headers)
                downgrade = client.put(
                    "/api/config/env",
                    headers=headers,
                    json={
                        "updates": {"GEMINI_API_KEY": "sk-no-downgrade-secret"},
                        "store_secrets_in_keychain": True,
                    },
                )
            assert unavail.status_code == 503
            assert downgrade.status_code == 503
            assert "sk-no-downgrade-secret" not in downgrade.text
            assert "sk-no-downgrade-secret" not in (state.project_dir / ".env").read_text(encoding="utf-8")

            # Secret-bearing OSError from set_secret() is sanitized in PUT /api/config/env response
            secret_err_vault = InMemoryVault(
                error=OSError("CredWriteW failed for sk-top-secret-leak-999")
            )
            with secret_vault.override_vault_backend(secret_err_vault):
                put_err = client.put(
                    "/api/config/env",
                    headers=headers,
                    json={
                        "updates": {"OPENAI_API_KEY": "sk-top-secret-leak-999"},
                        "store_secrets_in_keychain": True,
                    },
                )
            assert put_err.status_code == 500
            assert "OSError" in put_err.text
            assert "sk-top-secret-leak-999" not in put_err.text
    finally:
        state.detach_and_shutdown()


def test_load_env_schema_rejects_malformed_keychain_refs_from_keychain_source(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _clear_disable_flag(monkeypatch)
    (tmp_path / ".env").write_text(
        "\n".join(
            [
                "DEEPSEEK_API_KEY=keychain:DEEPSEEK_API_KEY",
                "OPENAI_API_KEY=keychain:bad_lowercase",
                "GEMINI_API_KEY=keychain:",
                "OPENROUTER_API_KEY=keychain:BAD;KEY",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    with secret_vault.override_vault_backend(InMemoryVault()):
        data = env_schema.load_env_schema_and_values(tmp_path)

    assert data["secret_sources"]["DEEPSEEK_API_KEY"] == "keychain"
    assert data["secret_sources"]["OPENAI_API_KEY"] == "plaintext"
    assert data["secret_sources"]["GEMINI_API_KEY"] == "plaintext"
    assert data["secret_sources"]["OPENROUTER_API_KEY"] == "plaintext"
    assert "DEEPSEEK_API_KEY" not in data["plaintext_secret_keys"]
    for key in ("OPENAI_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"):
        assert key in data["plaintext_secret_keys"]


def test_harness_credential_checks_do_not_leak_raw_os_environ_keychain_ref(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os
    import sys

    from subtitle_translation.gui import harness_account
    from subtitle_translation.harness.adapter import resolve_config_secret
    from subtitle_translation.harness.codex import CodexAdapter
    from subtitle_translation.harness.deepseek import DeepSeekHarnessAdapter

    _clear_disable_flag(monkeypatch)
    proj = tmp_path / "proj"
    ws = tmp_path / "ws"
    empty_dsh_home = tmp_path / "empty_dsh"
    proj.mkdir()
    ws.mkdir()
    empty_dsh_home.mkdir()

    # Fake CLI executables that print a version and report unauthenticated for codex login status.
    if sys.platform == "win32":
        fake_codex = tmp_path / "fake_codex.cmd"
        fake_codex.write_text(
            "@echo off\r\n"
            "if \"%1\"==\"--version\" (echo codex 1.0.0 & exit /b 0)\r\n"
            "echo Not logged in\r\n"
            "exit /b 1\r\n",
            encoding="utf-8",
        )
        fake_dsh = tmp_path / "fake_dsh.cmd"
        fake_dsh.write_text("@echo off\r\necho dsh 1.0.0\r\nexit /b 0\r\n", encoding="utf-8")
    else:
        fake_codex = tmp_path / "fake_codex.sh"
        fake_codex.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--version\" ]; then echo 'codex 1.0.0'; exit 0; fi\n"
            "echo 'Not logged in'\n"
            "exit 1\n",
            encoding="utf-8",
        )
        fake_dsh = tmp_path / "fake_dsh.sh"
        fake_dsh.write_text("#!/bin/sh\necho 'dsh 1.0.0'\nexit 0\n", encoding="utf-8")
        os.chmod(fake_codex, 0o755)
        os.chmod(fake_dsh, 0o755)

    (proj / ".env").write_text(
        "\n".join(
            [
                f"CODEX_PATH={fake_codex}",
                f"DSH_PATH={fake_dsh}",
                f"DSH_HOME={empty_dsh_home}",
                "OPENAI_API_KEY=keychain:OPENAI_API_KEY",
                "CODEX_API_KEY=keychain:CODEX_API_KEY",
                "DEEPSEEK_API_KEY=keychain:DEEPSEEK_API_KEY",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("OPENAI_API_KEY", "keychain:OPENAI_API_KEY")
    monkeypatch.setenv("CODEX_API_KEY", "keychain:CODEX_API_KEY")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "keychain:DEEPSEEK_API_KEY")
    monkeypatch.delenv("CODEX_ACCESS_TOKEN", raising=False)

    # 1. Missing vault entries: ProjectConfig.load() resolves to "", and harness checks must NOT
    # fall back to raw os.environ literals ("keychain:...").
    with secret_vault.override_vault_backend(InMemoryVault()):
        cfg = ProjectConfig.load(proj, ws)
        assert cfg.get("DEEPSEEK_API_KEY") == ""
        assert resolve_config_secret(cfg, "DEEPSEEK_API_KEY") == ""
        assert resolve_config_secret(ProjectConfig(proj, {}), "DEEPSEEK_API_KEY") == ""

        # Even if os.environ holds a plaintext key, an explicit empty entry in config.values wins.
        monkeypatch.setenv("OPENAI_API_KEY", "sk-env-should-not-bypass")
        assert resolve_config_secret(cfg, "OPENAI_API_KEY") == ""
        monkeypatch.setenv("OPENAI_API_KEY", "keychain:OPENAI_API_KEY")

        with pytest.raises(ValueError, match="not configured"):
            DeepSeekHarnessAdapter().preflight(cfg)
        with pytest.raises(ValueError, match="not authenticated"):
            CodexAdapter().preflight(cfg)

        ds_status = harness_account.inspect_harness_account(proj, ws, "deepseek")
        codex_status = harness_account.inspect_harness_account(proj, ws, "codex")
        assert ds_status["authenticated"] is False
        assert codex_status["authenticated"] is False

    # 2. Direct os.environ keychain ref without config key still resolves through secret_vault.
    with secret_vault.override_vault_backend(InMemoryVault({"DEEPSEEK_API_KEY": "sk-vault-live"})):
        assert resolve_config_secret(ProjectConfig(proj, {}), "DEEPSEEK_API_KEY") == "sk-vault-live"
        ds_ok = harness_account.inspect_harness_account(proj, ws, "deepseek")
        assert ds_ok["authenticated"] is True
