"""Tests for v5 Phase 2: structured JSONL event bus, SQLite job store, and OpenAPI TS codegen."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[1]
CORE_DIR = REPO_ROOT / "core"
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))

from subtitle_translation import events, project_logging
from subtitle_translation.gui import settings as desktop_settings
from subtitle_translation.gui.job_store import JobStore
from subtitle_translation.gui.jobs import JobManager
from subtitle_translation.gui.progress_tracker import (
    StageProgressTracker,
    reconstruct_progress_from_events,
)
from subtitle_translation.gui.server import ServerState, create_app


class StructuredEventsTests(unittest.TestCase):
    def test_emit_is_noop_when_env_unset_and_writes_jsonl_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ev_path = Path(tmp) / "run.events.jsonl"
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop(events.EVENT_LOG_ENV_VAR, None)
                self.assertFalse(events.emit_stage_start("translate"))
                self.assertFalse(ev_path.exists())

            with mock.patch.dict(os.environ, {events.EVENT_LOG_ENV_VAR: str(ev_path)}, clear=False):
                self.assertTrue(events.emit_stage_start("translate", "starting"))
                self.assertTrue(events.emit_stage_progress("translate", 50, "halfway"))
                self.assertTrue(
                    events.emit_metric(
                        "llm_usage",
                        stage="translate",
                        data={
                            "provider": "openai",
                            "model": "gpt-4.1-mini",
                            "prompt_tokens": 1200,
                            "completion_tokens": 350,
                            "total_tokens": 1550,
                            "latency_ms": 842.5,
                        },
                    )
                )
                self.assertTrue(events.emit_artifact("OUTPUT_ASS", str(Path(tmp) / "demo.en-zh.ass"), stage="export"))
                self.assertTrue(events.emit_stage_finish("translate", status="done", elapsed_sec=4.2))

            rows = events.read_event_log(ev_path)
            self.assertEqual([r["kind"] for r in rows], [
                "stage_start",
                "stage_progress",
                "metric",
                "artifact",
                "stage_finish",
            ])
            self.assertEqual(rows[1]["percent"], 50)
            self.assertEqual(rows[2]["data"]["total_tokens"], 1550)
            self.assertEqual(rows[3]["data"]["key"], "OUTPUT_ASS")
            self.assertEqual(rows[4]["elapsed_sec"], 4.2)

    def test_logged_stage_decorator_emits_start_and_finish_events(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ev_path = Path(tmp) / "stage.events.jsonl"

            @project_logging.logged_stage("prepare_video")
            def sample_stage() -> str:
                return "ok"

            with mock.patch.dict(os.environ, {events.EVENT_LOG_ENV_VAR: str(ev_path)}, clear=False):
                self.assertEqual(sample_stage(), "ok")

            rows = events.read_event_log(ev_path)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["kind"], "stage_start")
            self.assertEqual(rows[0]["stage"], "prepare_video")
            self.assertEqual(rows[1]["kind"], "stage_finish")
            self.assertEqual(rows[1]["status"], "done")
            self.assertIsNotNone(rows[1]["elapsed_sec"])

    def test_progress_tracker_consumes_structured_events_authoritatively(self) -> None:
        tracker = StageProgressTracker("pipeline", ["download", "translate", "export"])
        st_chg, _ = tracker.feed_event({"kind": "stage_start", "stage": "translate", "detail": "翻译中"})
        self.assertTrue(st_chg)
        _, p_chg = tracker.feed_event({"kind": "stage_progress", "stage": "translate", "percent": 65, "detail": "第 13/20 批"})
        self.assertTrue(p_chg)
        snap = tracker.snapshot(job_status="running")
        self.assertEqual(snap["current_stage"], "translate")
        self.assertEqual(snap["current_percent"], 65)
        self.assertEqual(snap["current_detail"], "第 13/20 批")

        tracker.feed_event({"kind": "stage_finish", "stage": "translate", "status": "done", "elapsed_sec": 18.4})
        rebuilt = reconstruct_progress_from_events(
            [
                {"kind": "stage_start", "stage": "translate"},
                {"kind": "stage_finish", "stage": "translate", "status": "done", "elapsed_sec": 18.4},
            ],
            "pipeline",
            "succeeded",
            ["download", "translate", "export"],
        )
        assert rebuilt is not None
        self.assertEqual(rebuilt["overall_percent"], 100)
        tr_stage = next(s for s in rebuilt["stages"] if s["key"] == "translate")
        self.assertEqual(tr_stage["elapsed_sec"], 18.4)


class SqliteJobStoreAndApiTests(unittest.TestCase):
    def test_legacy_jobs_json_migration_and_metrics_aggregation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            legacy = root / "jobs.json"
            legacy.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "jobs": [
                            {"id": "newest1", "command": "pipeline", "status": "succeeded", "stage": "done", "created_at": "2026-12-28T10:00:00+08:00"},
                            {"id": "older2", "command": "translate", "status": "failed", "stage": "translate", "created_at": "2026-12-27T10:00:00+08:00"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            store = JobStore(root / "jobs.sqlite3")
            try:
                migrated = store.migrate_from_legacy_json(legacy)
                self.assertEqual(migrated, 2)
                loaded = store.load_jobs()
                self.assertEqual([j["id"] for j in loaded], ["newest1", "older2"])

                # Second migration call is idempotent
                self.assertEqual(store.migrate_from_legacy_json(legacy), 0)

                store.append_event(
                    "newest1",
                    0,
                    {"ts": "2026-12-28T10:00:01+08:00", "kind": "stage_finish", "stage": "translate", "status": "done", "elapsed_sec": 12.5},
                )
                store.append_event(
                    "newest1",
                    1,
                    {
                        "ts": "2026-12-28T10:00:02+08:00",
                        "kind": "metric",
                        "stage": "translate",
                        "data": {
                            "metric": "llm_usage",
                            "provider": "deepseek",
                            "model": "deepseek-chat",
                            "prompt_tokens": 2000,
                            "completion_tokens": 600,
                            "total_tokens": 2600,
                            "latency_ms": 950.0,
                        },
                    },
                )
                metrics = store.get_job_metrics("newest1")
                self.assertEqual(metrics["llm_calls"], 1)
                self.assertEqual(metrics["total_tokens"], 2600)
                self.assertEqual(metrics["stage_durations_sec"]["translate"], 12.5)
                self.assertEqual(metrics["models"], ["deepseek-chat"])

                summary = store.get_telemetry_summary()
                self.assertEqual(summary["total_jobs"], 2)
                self.assertEqual(summary["success_rate"], 50.0)
                self.assertEqual(summary["total_tokens"], 2600)
                self.assertEqual(summary["avg_stage_durations_sec"]["translate"], 12.5)

                # Cascade delete removes events and metrics
                self.assertTrue(store.delete_job("newest1"))
                self.assertEqual(store.list_events("newest1")["total"], 0)
            finally:
                store.close()

    def test_job_manager_and_fastapi_expose_live_structured_events_and_telemetry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "proj"
            ws = root / "ws"
            state_dir = root / "state"
            cfg_dir = root / "cfg"
            mod_dir = root / "fake_runner_mod"
            for d in (proj, ws, state_dir, cfg_dir, mod_dir):
                d.mkdir()
            (proj / ".env").write_text("MFA_ENABLED=0\n", encoding="utf-8")
            (mod_dir / "structured_fake_runner.py").write_text(
                textwrap.dedent(
                    """
                    import sys
                    from subtitle_translation import events
                    events.emit_stage_start("translate", "开始翻译")
                    events.emit_stage_progress("translate", 60, "翻译进度 60%")
                    events.emit_metric(
                        "llm_usage",
                        stage="translate",
                        data={
                            "provider": "openai",
                            "model": "gpt-4.1",
                            "prompt_tokens": 1000,
                            "completion_tokens": 400,
                            "total_tokens": 1400,
                            "latency_ms": 512.0,
                        },
                    )
                    events.emit_artifact("OUTPUT_ASS", "demo.en-zh.ass", stage="export")
                    events.emit_stage_finish("translate", status="done", elapsed_sec=3.5)
                    print("structured run finished", flush=True)
                    sys.exit(0)
                    """
                ).strip()
                + "\n",
                encoding="utf-8",
            )

            old_pypath = os.environ.get("PYTHONPATH")
            os.environ["PYTHONPATH"] = str(mod_dir) + (os.pathsep + old_pypath if old_pypath else "")
            token = "phase2-token-12345"
            headers = {"X-SubFlow-Token": token}
            with (
                mock.patch.object(desktop_settings, "desktop_config_dir", return_value=cfg_dir),
                mock.patch.object(desktop_settings, "desktop_settings_file", return_value=cfg_dir / "settings.json"),
            ):
                state = ServerState(
                    project_dir=proj,
                    workspace_dir=ws,
                    token=token,
                    state_dir=state_dir,
                    persist_settings=False,
                )
                state.job_manager.shutdown()
                state.job_manager = JobManager(state_dir=state_dir, runner_module="structured_fake_runner")
                app = create_app(state)
                try:
                    with TestClient(app) as client:
                        sub_res = client.post(
                            "/api/jobs",
                            json={"command": "init", "params": {"directory": str(ws)}},
                            headers=headers,
                        )
                        self.assertEqual(sub_res.status_code, 200)
                        job_id = sub_res.json()["job"]["id"]

                        deadline = time.monotonic() + 10.0
                        done_job = None
                        while time.monotonic() < deadline:
                            r = client.get(f"/api/jobs/{job_id}/progress", headers=headers)
                            if r.status_code == 200 and r.json()["job"]["status"] in {"succeeded", "failed"}:
                                done_job = r.json()["job"]
                                break
                            time.sleep(0.05)
                        self.assertIsNotNone(done_job)
                        assert done_job is not None
                        self.assertEqual(done_job["status"], "succeeded")
                        self.assertEqual(done_job["outputs"].get("OUTPUT_ASS"), "demo.en-zh.ass")

                        ev_res = client.get(f"/api/jobs/{job_id}/events", headers=headers)
                        self.assertEqual(ev_res.status_code, 200)
                        ev_body = ev_res.json()
                        self.assertEqual(ev_body["total"], 5)
                        self.assertEqual(ev_body["events"][0]["kind"], "stage_start")

                        met_res = client.get(f"/api/jobs/{job_id}/metrics", headers=headers)
                        self.assertEqual(met_res.status_code, 200)
                        met_body = met_res.json()
                        self.assertEqual(met_body["llm_calls"], 1)
                        self.assertEqual(met_body["total_tokens"], 1400)
                        self.assertEqual(met_body["stage_durations_sec"]["translate"], 3.5)

                        tel_res = client.get("/api/jobs/telemetry", headers=headers)
                        self.assertEqual(tel_res.status_code, 200)
                        tel_body = tel_res.json()
                        self.assertEqual(tel_body["total_jobs"], 1)
                        self.assertEqual(tel_body["total_tokens"], 1400)
                finally:
                    state.detach_and_shutdown()
                    if old_pypath is None:
                        os.environ.pop("PYTHONPATH", None)
                    else:
                        os.environ["PYTHONPATH"] = old_pypath

    def test_openapi_typescript_contract_is_generated_and_in_sync(self) -> None:
        generated_ts = REPO_ROOT / "apps" / "desktop-v4" / "src" / "lib" / "api.generated.ts"
        self.assertTrue(generated_ts.is_file())
        content = generated_ts.read_text(encoding="utf-8")
        for expected in (
            "export interface JobEventsResponse",
            "export interface JobMetricsResponse",
            "export interface TelemetrySummaryResponse",
            "export interface MediaPeaksResponse",
            '"/api/jobs/telemetry"',
            '"/api/jobs/{job_id}/events"',
            '"/api/jobs/{job_id}/metrics"',
            "current_elapsed_label?: string;",
        ):
            self.assertIn(expected, content)

    def test_heartbeat_monitor_drains_events_and_ticks_while_stdout_is_silent(self) -> None:
        import threading

        from subtitle_translation.events import EVENT_LOG_ENV_VAR, emit_stage_progress, emit_stage_start
        from subtitle_translation.gui.job_planner import drain_event_file, start_job_heartbeat_monitor
        from subtitle_translation.gui.progress_tracker import StageProgressTracker

        with tempfile.TemporaryDirectory() as tmp:
            ev_file = Path(tmp) / "silent.events.jsonl"
            offset_box = [0]
            lock = threading.Lock()
            seen_events: list[dict] = []
            heartbeats = [0]
            stop = threading.Event()

            tracker = StageProgressTracker("pipeline", ["download", "prepare"])
            snap0 = tracker.snapshot(job_status="running")
            self.assertEqual(snap0["current_label"], "启动中")
            self.assertTrue(snap0["current_elapsed_label"])

            def _drain() -> None:
                for ev in drain_event_file(ev_file, offset_box, lock):
                    seen_events.append(ev)
                    tracker.feed_event(ev)

            def _hb() -> None:
                heartbeats[0] += 1

            mon = start_job_heartbeat_monitor(
                stop,
                on_drain=_drain,
                on_heartbeat=_hb,
                poll_interval=0.05,
                heartbeat_interval=0.12,
            )
            try:
                old_env = os.environ.get(EVENT_LOG_ENV_VAR)
                os.environ[EVENT_LOG_ENV_VAR] = str(ev_file)
                try:
                    emit_stage_start("download", detail="解析视频标题…")
                    emit_stage_progress("download", 2, detail="解析视频标题…")
                finally:
                    if old_env is None:
                        os.environ.pop(EVENT_LOG_ENV_VAR, None)
                    else:
                        os.environ[EVENT_LOG_ENV_VAR] = old_env

                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline and (len(seen_events) < 2 or heartbeats[0] < 1):
                    time.sleep(0.03)
            finally:
                stop.set()
                mon.join(timeout=1.5)

            self.assertGreaterEqual(len(seen_events), 2)
            self.assertGreaterEqual(heartbeats[0], 1)
            snap1 = tracker.snapshot(job_status="running")
            self.assertEqual(snap1["current_stage"], "download")
            self.assertEqual(snap1["current_percent"], 2)
            self.assertTrue(snap1["current_elapsed_label"])

    def test_harness_display_emits_live_llm_usage_and_avoids_double_counting(self) -> None:
        from subtitle_translation.harness.antigravity import AntigravityStreamConsumer
        from subtitle_translation.harness.display import HarnessStreamDisplay

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ev_file = root / "harness.events.jsonl"
            job_dir = root / "job"
            job_dir.mkdir()

            with mock.patch.dict(os.environ, {events.EVENT_LOG_ENV_VAR: str(ev_file)}, clear=False):
                display = HarnessStreamDisplay("antigravity", job_dir, model="gemini-4-carbon-high")
                consumer = AntigravityStreamConsumer(display=display)
                consumer.feed_line(
                    json.dumps(
                        {
                            "event": "init",
                            "init": {"conversation_id": "abc12345", "model": "gemini-4-carbon-high"},
                        }
                    )
                )
                consumer.feed_line(
                    json.dumps(
                        {
                            "event": "step_update",
                            "step_update": {
                                "step_index": 1,
                                "step_type": "agent_response",
                                "state": "DONE",
                                "duration_seconds": 12.5,
                                "text_delta": "done",
                                "usage": {
                                    "input_tokens": 1200,
                                    "output_tokens": 450,
                                    "thinking_tokens": 200,
                                    "cache_read_tokens": 8000,
                                    "total_tokens": 1650,
                                },
                            },
                        }
                    )
                )
                consumer.feed_line(
                    json.dumps(
                        {
                            "event": "result",
                            "result": {
                                "conversation_id": "abc12345",
                                "duration_seconds": 14.0,
                                "usage": {
                                    "input_tokens": 1200,
                                    "output_tokens": 450,
                                    "thinking_tokens": 200,
                                    "cache_read_tokens": 8000,
                                    "total_tokens": 1650,
                                },
                            },
                        }
                    )
                )
                # Calling on_finish after per-step emission must not double-count
                display.on_finish(
                    exit_code=0,
                    duration_seconds=14.0,
                    tool_count=2,
                    denied_actions=[],
                    usage=consumer.usage,
                )

                # Fallback path when no per-step usage arrived
                fallback_display = HarnessStreamDisplay("codex", job_dir, trace_filename="trace2.md", model="gpt-5")
                fallback_display.on_finish(
                    exit_code=0,
                    duration_seconds=30.0,
                    tool_count=1,
                    denied_actions=[],
                    usage={"input_tokens": 500, "output_tokens": 300, "cache_read_tokens": 1000, "total_tokens": 800},
                )

            rows = events.read_event_log(ev_file)
            metric_rows = [r for r in rows if r["kind"] == "metric"]
            self.assertEqual(len(metric_rows), 2)
            first = metric_rows[0]["data"]
            self.assertEqual(first["provider"], "antigravity")
            self.assertEqual(first["model"], "gemini-4-carbon-high")
            self.assertEqual(first["prompt_tokens"], 1200)
            self.assertEqual(first["completion_tokens"], 450)
            self.assertEqual(first["total_tokens"], 1650)
            self.assertEqual(first["cache_read_tokens"], 8000)
            self.assertEqual(first["thinking_tokens"], 200)
            self.assertEqual(first["latency_ms"], 12500.0)
            second = metric_rows[1]["data"]
            self.assertEqual(second["provider"], "codex")
            self.assertEqual(second["total_tokens"], 800)
            self.assertEqual(second["cache_read_tokens"], 1000)

    def test_job_store_backfills_historical_harness_metrics_from_logs_idempotently(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log_file = root / "hist01.log"
            log_file.write_text(
                "\n".join(
                    [
                        "2026-12-28 22:05:36.433 +08:00 | INFO | - | harness | [Start] provider=antigravity model=gemini-4-carbon-high session=483ec9f8",
                        "2026-12-28 22:05:54.121 +08:00 | INFO | - | harness | [Think] (10.0s, thinking_tokens=500) reasoning",
                        "2026-12-28 22:06:14.121 +08:00 | INFO | - | harness | [Think] (20.0s, thinking_tokens=700) reasoning",
                        "2026-12-28 22:16:04.005 +08:00 | INFO | demo | harness | [Done] exit=0 duration=625.3s tools=20 denied=0 tokens=168425 cache_read=496919",
                        "2026-12-28 22:16:10.728 +08:00 | INFO | - | harness | [Start] provider=antigravity model=gemini-4-carbon-high session=9e1a3fa6",
                        "2026-12-28 22:16:40.728 +08:00 | INFO | - | harness | [Think] (30.0s, thinking_tokens=1000) reasoning",
                        "2026-12-28 22:25:36.112 +08:00 | INFO | demo | harness | [Done] exit=0 duration=562.9s tools=20 denied=0 tokens=171722 cache_read=492879",
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            store = JobStore(root / "jobs.sqlite3")
            try:
                job = {
                    "id": "hist01",
                    "command": "pipeline",
                    "status": "succeeded",
                    "stage": "done",
                    "created_at": "2026-12-28T21:56:10+08:00",
                    "finished_at": "2026-12-28T22:27:05+08:00",
                    "log_file": str(log_file),
                }
                store.upsert_job(job, seq=1)
                self.assertEqual(store.backfill_harness_metrics_from_logs([job]), 2)
                # Second call must be strictly idempotent
                self.assertEqual(store.backfill_harness_metrics_from_logs([job]), 0)

                metrics = store.get_job_metrics("hist01")
                self.assertEqual(metrics["llm_calls"], 2)
                self.assertEqual(metrics["total_tokens"], 340147)
                self.assertEqual(metrics["cache_read_tokens"], 989798)
                self.assertEqual(metrics["thinking_tokens"], 2200)
                self.assertEqual(metrics["avg_latency_ms"], 22500.0)
                self.assertEqual(metrics["models"], ["gemini-4-carbon-high"])

                summary = store.get_telemetry_summary()
                self.assertEqual(summary["total_tokens"], 340147)
                self.assertEqual(summary["cache_read_tokens"], 989798)
                self.assertEqual(summary["avg_latency_ms"], 22500.0)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
