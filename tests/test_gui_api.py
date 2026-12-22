"""Direct backend unit & integration tests for config_api, workspace_api, and stage planning."""

from __future__ import annotations

import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import translate_srt as t
from subtitle_translation.gui import config_api, workspace_api
from subtitle_translation.gui.jobs import preview_stage_plan


def _make_completed_beautified_payload(path: pathlib.Path):
    segment = t.TranscriptSegment(
        1,
        0.5,
        3.5,
        "Hello world, welcome back.",
        translation="你好世界，欢迎回来。",
        event_plan_key="plan-key-1",
        translation_key="trans-key-1",
    )
    segment.split_events = [
        t.SplitEvent(0.5, 1.8, "Hello world,", "你好世界，", "1:0", (0, 13)),
        t.SplitEvent(2.0, 3.5, "welcome back.", "欢迎回来。", "1:1", (13, 26)),
    ]
    payload = t.Transcript(str(path), "en", [segment]).to_json()
    payload["subtitle_languages"] = {"source": "en", "target": "zh"}
    return payload


class DesktopBackendApiTests(unittest.TestCase):
    def test_env_providers_and_config_files_respect_invariants(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = pathlib.Path(tmp) / "cfg"
            work = pathlib.Path(tmp) / "work"
            proj.mkdir()
            work.mkdir()
            (proj / ".env").write_text("# My custom header\nTARGET_LANG=ja\nTRANSLATE_BATCH_SIZE=15\n", encoding="utf-8")

            # Load env schema & values
            data = config_api.load_env_schema_and_values(proj)
            self.assertEqual(data["values"]["TARGET_LANG"], "ja")
            self.assertIn("MFA_ENABLED", data["missing_keys"])

            # Invalid env rejected
            errs = config_api.validate_env_updates({"TRANSLATE_BATCH_SIZE": "0", "SCENE_THRESHOLD": "1.5"})
            self.assertGreaterEqual(len(errs), 2)

            # Valid update preserves comments and existing keys
            config_api.save_env_values(proj, updates={"TRANSLATE_BATCH_SIZE": "24"})
            env_text = (proj / ".env").read_text(encoding="utf-8")
            self.assertIn("# My custom header", env_text)
            self.assertIn("TARGET_LANG=ja", env_text)
            self.assertIn("TRANSLATE_BATCH_SIZE=24", env_text)

            # Sync missing appends missing keys without overwriting existing (D10)
            synced = config_api.sync_missing_env_keys(proj)
            self.assertEqual(synced["values"]["TARGET_LANG"], "ja")
            self.assertEqual(synced["values"]["TRANSLATE_BATCH_SIZE"], "24")
            self.assertIn("MFA_ENABLED", synced["added_keys"])
            self.assertEqual(synced["missing_keys"], [])

            # Providers validation & locked save
            with self.assertRaises(ValueError):
                config_api.validate_providers(
                    {
                        "custom": {
                            "url": "https://api.example.com/v1",
                            "default_model": "m1",
                            "model_info": [{"id": "m1", "context_length": 65536}, {"id": "m1", "context_length": 32768}],
                        }
                    }
                )

            saved_prov = config_api.save_providers(
                proj,
                {
                    "custom": {
                        "url": "https://api.example.com/v1",
                        "default_model": "m1",
                        "model_info": [{"id": "m1", "context_length": 65536}],
                    }
                },
            )
            self.assertEqual(saved_prov["providers"]["custom"]["default_model"], "m1")

            # Prompt file write & reset to example (never touches packaged example - D11)
            config_api.write_config_file(proj, work, "split_prompt", "custom local split prompt")
            self.assertEqual((proj / "split_prompt.md").read_text(encoding="utf-8"), "custom local split prompt")

            reset_resp = config_api.reset_config_file(proj, work, "split_prompt")
            self.assertEqual(reset_resp["content"], reset_resp["example_content"])
            self.assertNotEqual(reset_resp["content"], "custom local split prompt")

            # Cookies live in workspace_dir, not project_dir
            config_api.write_config_file(proj, work, "cookies", "# Netscape\n")
            self.assertTrue((work / "cookies.txt").is_file())
            self.assertFalse((proj / "cookies.txt").is_file())

    def test_studio_subtitles_atomic_save_reexport_conflict_and_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = pathlib.Path(tmp) / "cfg"
            work = pathlib.Path(tmp) / "work"
            vid_dir = work / "demo_video"
            proj.mkdir()
            vid_dir.mkdir(parents=True)

            beautified = vid_dir / "demo.beautified.json"
            beautified.write_text(json.dumps(_make_completed_beautified_payload(beautified), ensure_ascii=False), encoding="utf-8")
            (vid_dir / "glossary.md").write_text("# Glossary\n", encoding="utf-8")
            (vid_dir / "demo.scenes.json").write_text('{"scenes":[1.0]}', encoding="utf-8")
            (vid_dir / "demo.mp4").write_bytes(b"0123456789abcdefghijklmnopqrstuvwxyz")

            # Non-standard export/archive folders and stray workspace root files are excluded by default
            export_dir = work / "Clip_Video_Export"
            export_dir.mkdir()
            (export_dir / "final.mp4").write_bytes(b"video-only")
            archive_dir = work / "Archive_Ass_Only"
            archive_dir.mkdir()
            (archive_dir / "clip.mp4").write_bytes(b"video")
            (archive_dir / "clip.ass").write_text("[Script Info]\n", encoding="utf-8")
            (work / "stray.mp4").write_bytes(b"stray-root")
            (work / "stray.ass").write_text("[Script Info]\n", encoding="utf-8")

            # Scan projects (only standard pipeline projects listed by default)
            scan = workspace_api.scan_projects(work)
            self.assertEqual(len(scan["projects"]), 1)
            self.assertEqual(scan["projects"][0]["name"], "demo_video")
            self.assertTrue(scan["projects"][0]["badges"]["has_beautified"])
            self.assertTrue(scan["projects"][0]["is_standard"])

            # Load subtitles
            doc = workspace_api.load_subtitle_document(beautified, proj)
            self.assertTrue(doc["editable"])
            self.assertEqual(doc["source_lang"], "en")
            self.assertEqual(doc["target_lang"], "zh")
            self.assertIn("bi-zh", doc["ass_styles"]["styles"])
            original_sha = doc["sha256"]

            # Save edited target translation & atomic re-export all 5 files
            saved = workspace_api.save_subtitle_document(
                beautified,
                proj,
                original_sha,
                [
                    {
                        "id": 1,
                        "translation": "你好世界，欢迎再次回来。",
                        "split_events": [
                            {"id": "1:0", "zh": "你好世界，"},
                            {"id": "1:1", "zh": "欢迎再次回来。"},
                        ],
                    }
                ],
                reexport=True,
            )
            self.assertEqual(saved["changed_events"], 1)
            self.assertEqual(len(saved["exported_files"]), 5)
            for exported in saved["exported_files"]:
                self.assertTrue(pathlib.Path(exported).is_file(), f"missing exported {exported}")
            # Verify frozen source text untouched
            reloaded = json.loads(beautified.read_text(encoding="utf-8"))
            self.assertEqual(reloaded["segments"][0]["text"], "Hello world, welcome back.")
            self.assertEqual(reloaded["segments"][0]["split_events"][1]["en"], "welcome back.")
            self.assertEqual(reloaded["segments"][0]["split_events"][1]["zh"], "欢迎再次回来。")
            self.assertIn("欢迎再次回来。", (vid_dir / "demo.en-zh.ass").read_text(encoding="utf-8"))

            # Stale sha256 raises ConflictError
            with self.assertRaises(workspace_api.ConflictError):
                workspace_api.save_subtitle_document(
                    beautified,
                    proj,
                    original_sha,
                    [{"id": 1, "translation": "x"}],
                    reexport=False,
                )

            # Read-only artifact rejects write with PermissionError
            with self.assertRaises(PermissionError):
                workspace_api.write_artifact(vid_dir / "demo.scenes.json", "{}")

            # Writable glossary.md succeeds
            gl = workspace_api.write_artifact(vid_dir / "glossary.md", "# Updated Glossary\n")
            self.assertIn("Updated Glossary", gl["content"])

    def test_harness_health_stage_plan_and_trace_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = pathlib.Path(tmp) / "cfg"
            work = pathlib.Path(tmp) / "work"
            vid = work / "HarnessDemo"
            trace_dir = vid / ".asr_work" / "harness_jobs" / "job123" / "run456"
            proj.mkdir()
            trace_dir.mkdir(parents=True)
            (proj / ".env").write_text(
                "SEMANTIC_BACKEND=harness\nHARNESS_PROVIDER=antigravity\nPIPELINE_SKIP_BURN=1\n",
                encoding="utf-8",
            )
            (vid / "demo.json").write_text('{"segments": []}', encoding="utf-8")
            trace_file = trace_dir / "trace_initial.md"
            trace_file.write_text("# Harness Trace\n- [Search] ok\n", encoding="utf-8")

            health = config_api.inspect_environment(proj, work)
            self.assertTrue(health["harness"]["enabled"])
            self.assertEqual(health["harness"]["backend"], "harness")
            self.assertEqual(health["flags"]["semantic_backend"], "harness")

            plan = preview_stage_plan(proj, work, "pipeline", {"url": "https://example.com/watch?v=1"})
            self.assertEqual(plan["semantic_backend"], "harness")
            self.assertIn("harness", plan["stages"])
            self.assertNotIn("burn", plan["stages"])

            scanned = workspace_api.scan_projects(work)
            self.assertEqual(len(scanned["projects"]), 1)
            traces = scanned["projects"][0]["artifacts"]["harness_traces"]
            self.assertEqual(len(traces), 1)
            self.assertTrue(scanned["projects"][0]["badges"]["has_harness_trace"])

            art = workspace_api.read_artifact(pathlib.Path(traces[0]))
            self.assertFalse(art["writable"])
            self.assertIn("# Harness Trace", art["content"])

            with self.assertRaises(PermissionError):
                workspace_api.write_artifact(pathlib.Path(traces[0]), "hacked")

    def test_fetch_provider_models_live_catalog_and_offline_fallbacks(self):
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in {"GEMINI_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY", "OPENROUTER_API_KEY"}
        }
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.dict(os.environ, clean_env, clear=True),
        ):
            proj = pathlib.Path(tmp) / "cfg"
            work = pathlib.Path(tmp) / "work"
            proj.mkdir()
            work.mkdir()
            (proj / ".env").write_text(
                "TRANSLATE_PROVIDER=gemini\nTRANSLATE_MODEL=gemini-3.5-flash\nGEMINI_API_KEY=demo-key-123\n",
                encoding="utf-8",
            )
            (proj / "providers.json").write_text(
                json.dumps(
                    {
                        "gemini": {
                            "url": "https://generativelanguage.googleapis.com/v1beta/openai",
                            "default_model": "gemini-3.5-flash",
                            "env_key": "GEMINI_API_KEY",
                            "auth_header": "Bearer {api_key}",
                            "extra_headers": {},
                        },
                        "openai": {
                            "url": "https://api.openai.com/v1",
                            "default_model": "gpt-6.2-sol",
                            "env_key": "OPENAI_API_KEY",
                            "auth_header": "Bearer {api_key}",
                            "extra_headers": {},
                        },
                    }
                ),
                encoding="utf-8",
            )

            # 1) Live Gemini /v1beta/openai/models strips models/ prefix, filters non-chat, sorts newest first
            seen_urls: list[str] = []

            def fake_gemini_live(url: str, headers: dict[str, str], _timeout: float, _proxy: str):
                seen_urls.append(url)
                self.assertEqual(headers.get("Authorization"), "Bearer demo-key-123")
                return {
                    "data": [
                        {"id": "models/gemini-2.5-flash"},
                        {"id": "models/gemini-3.8-flash", "context_length": 1048576},
                        {"id": "models/gemini-4-neon", "context_length": 1048576},
                        {"id": "models/text-embedding-004"},
                        {"id": "models/imagen-4"},
                        {"id": "models/veo-3"},
                    ]
                }

            live_res = config_api.fetch_provider_models(proj, "gemini", fetcher=fake_gemini_live)
            self.assertTrue(live_res["ok"])
            self.assertEqual(live_res["source"], "live")
            self.assertEqual(live_res["source_label"], "提供商实时接口")
            self.assertEqual(seen_urls, ["https://generativelanguage.googleapis.com/v1beta/openai/models"])
            ids = [m["value"] for m in live_res["models"]]
            self.assertEqual(ids[:3], ["gemini-4-neon", "gemini-3.8-flash", "gemini-2.5-flash"])
            self.assertNotIn("text-embedding-004", ids)
            self.assertNotIn("imagen-4", ids)
            self.assertNotIn("veo-3", ids)
            # Active configured model missing from live list is preserved as selectable at the tail
            self.assertEqual(ids[-1], "gemini-3.5-flash")
            self.assertIn("1M", live_res["models"][0]["label"])

            # 2) No OPENAI_API_KEY -> skips live OpenAI endpoint, falls back to OpenRouter public catalog
            def fake_catalog(url: str, _headers: dict[str, str], _timeout: float, _proxy: str):
                self.assertIn("openrouter.ai", url)
                return {
                    "data": [
                        {"id": "openai/gpt-6.3-astra", "created": 1796000000, "context_length": 1050000, "architecture": {"output_modalities": ["text"]}},
                        {"id": "openai/gpt-6.2-sol", "created": 1795000000, "context_length": 1050000, "architecture": {"output_modalities": ["text"]}},
                        {"id": "openai/gpt-6.2-sol:free", "created": 1795000000, "context_length": 1050000},
                        {"id": "openai/gpt-image-1", "created": 1797000000, "architecture": {"output_modalities": ["image"]}},
                        {"id": "google/gemini-4-neon", "created": 1798000000, "context_length": 1048576},
                    ]
                }

            cat_res = config_api.fetch_provider_models(proj, "openai", fetcher=fake_catalog)
            self.assertTrue(cat_res["ok"])
            self.assertEqual(cat_res["source"], "catalog")
            self.assertEqual(cat_res["source_label"], "公开最新目录")
            self.assertEqual([m["value"] for m in cat_res["models"]], ["gpt-6.3-astra", "gpt-6.2-sol"])

            # 3) Network failure -> clean offline fallback to local providers.json
            def fake_offline(_url: str, _headers: dict[str, str], _timeout: float, _proxy: str):
                raise OSError("network offline")

            off_res = config_api.fetch_provider_models(proj, "openai", fetcher=fake_offline)
            self.assertFalse(off_res["ok"])
            self.assertEqual(off_res["source"], "local")
            self.assertEqual([m["value"] for m in off_res["models"]], ["gpt-6.2-sol"])

            # 4) providers.json is editable & validated via config_api.CONFIG_FILES["providers"]
            saved = config_api.write_config_file(
                proj,
                work,
                "providers",
                json.dumps({"gemini": {"url": "https://generativelanguage.googleapis.com/v1beta/openai", "default_model": "gemini-3.8-flash"}}),
            )
            self.assertEqual(saved["filename"], "providers.json")
            with self.assertRaises(ValueError):
                config_api.write_config_file(proj, work, "providers", json.dumps({"broken": {"default_model": "x"}}))


if __name__ == "__main__":
    unittest.main()
