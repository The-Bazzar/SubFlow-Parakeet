import json
import os
import pathlib
import queue
import sys
import tempfile
import textwrap
import time
import unittest

from subtitle_translation.gui.jobs import (
    JobManager,
    build_command_argv,
    parse_log_line,
    preview_stage_plan,
    resolve_worker_python_executable,
    sanitize_env_overrides,
)


class GuiJobsUnitTests(unittest.TestCase):
    def test_build_command_argv_covers_all_public_commands_and_rejects_unknown_params(self):
        self.assertEqual(
            build_command_argv(
                "pipeline",
                {"url": "https://youtu.be/abc", "source_lang": "en", "target_lang": "zh"},
            ),
            ["pipeline", "https://youtu.be/abc", "--source-lang", "en", "--target-lang", "zh"],
        )
        self.assertEqual(
            build_command_argv("batch", {"urls": "https://a\n\nhttps://b", "report": "r.json"}),
            ["batch", "--report", "r.json", "https://a", "https://b"],
        )
        self.assertEqual(
            build_command_argv("translate", {"json": "v.json", "only_glossary": True, "video": "v.mkv"}),
            ["translate", "v.json", "--video", "v.mkv", "--only-glossary"],
        )
        self.assertEqual(
            build_command_argv("proofread", {"json": "v.beautified.json", "output_json": "out.json"}),
            ["proofread", "v.beautified.json", "--output-json", "out.json"],
        )
        self.assertEqual(
            build_command_argv("merge-ass", {"zh_ass": "a.zh.ass", "en_ass": "a.en.ass", "output": "bi.ass"}),
            ["merge-ass", "a.zh.ass", "a.en.ass", "--output", "bi.ass"],
        )
        self.assertEqual(build_command_argv("download", {"url": "https://a"}), ["download", "https://a"])
        self.assertEqual(build_command_argv("prepare-video", {"original_video": "a.mkv"}), ["prepare-video", "a.mkv"])
        self.assertEqual(build_command_argv("whisper", {"video": "a.mkv", "lang": "en"}), ["whisper", "a.mkv", "--lang", "en"])
        self.assertEqual(
            build_command_argv("burn", {"video": "a.mkv", "subtitle": "a.ass", "output": "out.mp4"}),
            ["burn", "a.mkv", "--sub-file", "a.ass", "--output", "out.mp4"],
        )
        self.assertEqual(build_command_argv("init", {"directory": "."}), ["init", "--directory", "."])
        self.assertEqual(build_command_argv("setup-mfa", {"distribution": "Debian"}), ["setup-mfa", "--distribution", "Debian"])
        self.assertEqual(
            build_command_argv("setup-asr", {"provider": "parakeet", "device": "cuda"}),
            ["setup-asr", "parakeet", "--device", "cuda"],
        )
        self.assertEqual(
            build_command_argv("transcribe", {"video": "a.mkv", "lang": "en"}),
            ["transcribe", "a.mkv", "--lang", "en"],
        )

        with self.assertRaises(ValueError):
            build_command_argv("pipeline", {"mfa": True})
        with self.assertRaises(ValueError):
            build_command_argv("unknown-cmd", {})
        with self.assertRaises(ValueError):
            build_command_argv("batch", {"urls": []})

    def test_resolve_worker_python_switches_pythonw_to_sibling_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            py = root / "python.exe"
            pyw = root / "pythonw.exe"
            py.write_bytes(b"")
            pyw.write_bytes(b"")
            resolved = resolve_worker_python_executable(str(pyw))
            if os.name == "nt":
                self.assertEqual(pathlib.Path(resolved).name.lower(), "python.exe")
            else:
                self.assertEqual(resolved, str(pyw))

    def test_sanitize_env_overrides_masks_secrets_and_validates_values(self):
        raw, masked = sanitize_env_overrides({
            "DRY_RUN": "1",
            "OPENAI_API_KEY": "sk-secret-123",
            "TRANSLATE_BATCH_SIZE": "16",
        })
        self.assertEqual(raw["OPENAI_API_KEY"], "sk-secret-123")
        self.assertEqual(masked["OPENAI_API_KEY"], "***")
        self.assertEqual(masked["DRY_RUN"], "1")

        with self.assertRaises(ValueError):
            sanitize_env_overrides({"TRANSLATE_BATCH_SIZE": "0"})

    def test_preview_stage_plan_matches_pipeline_and_batch_rules(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / ".env").write_text("MFA_ENABLED=1\nPIPELINE_SKIP_BURN=1\n", encoding="utf-8")

            mfa_plan = preview_stage_plan(root, root, "pipeline", {"url": "https://a"}, {})
            self.assertEqual(
                mfa_plan["stages"],
                ["download", "prepare", "whisper", "glossary/source_review", "translate", "mfa", "scene_detection"],
            )
            self.assertEqual(mfa_plan["errors"], [])

            asr_plan = preview_stage_plan(
                root,
                root,
                "pipeline",
                {"url": "https://a"},
                {"MFA_ENABLED": "0", "PIPELINE_SKIP_BURN": "0"},
            )
            self.assertEqual(
                asr_plan["stages"],
                ["download", "prepare", "whisper", "scene_detection", "glossary", "translate", "burn"],
            )

            bad_batch = preview_stage_plan(
                root,
                root,
                "batch",
                {"urls": ["https://a"]},
                {"PIPELINE_SKIP_DOWNLOAD": "1"},
            )
            self.assertTrue(len(bad_batch["errors"]) >= 1)

    def test_parse_log_line_extracts_loguru_fields_and_strips_ansi(self):
        raw = "\x1b[32m2026-12-09 20:30:00.123 +08:00\x1b[0m | WARNING | demo_vid | translate | retry sentence #1"
        parsed = parse_log_line(raw, 5)
        self.assertEqual(parsed["index"], 5)
        self.assertEqual(parsed["level"], "WARNING")
        self.assertEqual(parsed["project"], "demo_vid")
        self.assertEqual(parsed["stage"], "translate")
        self.assertEqual(parsed["message"], "retry sentence #1")
        self.assertIn("\x1b[32m", parsed["raw"])

        # Stray BEL (\x07) or OSC sequences at line start must be stripped so Loguru timestamps still parse cleanly
        bell_raw = "\x07\x07\x1b]9;4;0;0\x07\x1b[32m2026-12-24 13:43:31.996 +08:00\x1b[0m | INFO    | Demo | run | Run closed"
        bell_parsed = parse_log_line(bell_raw, 6)
        self.assertEqual(bell_parsed["timestamp"], "2026-12-24 13:43:31.996 +08:00")
        self.assertEqual(bell_parsed["level"], "INFO")
        self.assertEqual(bell_parsed["message"], "Run closed")
        self.assertNotIn("\x07", bell_parsed["text"])

    def test_harness_progress_tracker_uses_exact_parts_and_surfaces_heartbeat_and_output_dir(self):
        from subtitle_translation.gui.progress_tracker import StageProgressTracker

        tracker = StageProgressTracker("pipeline", ["download", "harness", "export"])
        tracker.feed_entry(parse_log_line("2026-12-24 14:00:00.000 +08:00 | INFO | Demo | harness | Launching harness provider=antigravity version=1.6.4 model=gemini-4-carbon-high units=205 job=abc", 0))
        tracker.feed_entry(parse_log_line("2026-12-24 14:01:00.000 +08:00 | WARNING | Demo | harness | [Network] 检测到代理/网络抖动，agy 正在自动重连（已等待 1m00s）", 1))
        snap_net = tracker.snapshot(job_status="running")
        self.assertIn("代理/网络抖动", snap_net["current_detail"])

        tracker.feed_entry(parse_log_line("2026-12-24 14:03:00.000 +08:00 | INFO | Demo | harness | [Gate] commit-review -> OK (sentences=205, parts=6, 2.0s)", 2))
        tracker.feed_entry(parse_log_line("2026-12-24 14:05:00.000 +08:00 | INFO | Demo | harness | [Write] out/subtitles_part_003.json (4.1s)", 3))
        snap_part = tracker.snapshot(job_status="running")
        self.assertEqual(snap_part["current_detail"], "已完成翻译分片 3/6")


class GuiJobManagerIntegrationTests(unittest.TestCase):
    def _wait_for_status(self, manager: JobManager, job_id: str, targets: set[str], timeout: float = 10.0) -> dict:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = manager.get_job(job_id)
            if job and job["status"] in targets:
                return job
            time.sleep(0.05)
        self.fail(f"job {job_id} did not reach {targets}; last={manager.get_job(job_id)}")

    def test_serial_execution_streaming_outputs_secret_masking_and_queue_ops(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            state_dir = root / "state"
            work_dir = root / "work"
            work_dir.mkdir()
            (root / ".env").write_text("DRY_RUN=1\nMFA_ENABLED=0\nPIPELINE_SKIP_BURN=1\n", encoding="utf-8")

            manager = JobManager(state_dir=state_dir)
            sub = manager.subscribe()
            try:
                job = manager.submit(
                    "pipeline",
                    {"url": "https://example.com/watch?v=1"},
                    project_dir=root,
                    workspace_dir=work_dir,
                    env_overrides={"DRY_RUN": "1", "DEEPSEEK_API_KEY": "sk-never-persist"},
                )
                done = self._wait_for_status(manager, job["id"], {"succeeded", "failed"})
                self.assertEqual(done["status"], "succeeded")
                self.assertEqual(done["exit_code"], 0)
                self.assertEqual(done["env_overrides"]["DEEPSEEK_API_KEY"], "***")

                # Verify persisted jobs.json never stores raw secrets
                persisted = (state_dir / "jobs.json").read_text(encoding="utf-8")
                self.assertNotIn("sk-never-persist", persisted)

                logs = manager.get_logs(job["id"])
                self.assertTrue(any("[DRY RUN]" in item["text"] for item in logs["entries"]))

                # Verify SSE received updates
                events = []
                while True:
                    try:
                        events.append(sub.get_nowait()["event"])
                    except queue.Empty:
                        break
                self.assertIn("job_updated", events)
                self.assertIn("job_log", events)

                # Retry & delete
                retried = manager.retry(job["id"])
                retried_done = self._wait_for_status(manager, retried["id"], {"succeeded", "failed"})
                self.assertEqual(retried_done["status"], "succeeded")
                self.assertTrue(manager.delete(job["id"]))
                self.assertIsNone(manager.get_job(job["id"]))
            finally:
                manager.unsubscribe(sub)
                manager.shutdown()

    def test_two_stage_stop_and_queued_cancel(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            state_dir = root / "state"
            mod_dir = root / "fake_mod"
            mod_dir.mkdir()
            # Fake runner module that traps SIGINT cleanly on first interrupt and exits 130
            (mod_dir / "fake_runner.py").write_text(
                textwrap.dedent(
                    """
                    import os, signal, sys, time
                    from subtitle_translation.gui._runner import install_windows_break_bridge
                    stopped = False
                    def on_int(_sig, _frame):
                        global stopped
                        stopped = True
                        print("2026-12-09 20:30:01.000 +08:00 | WARNING | demo | translate | graceful stop received", flush=True)
                    signal.signal(signal.SIGINT, on_int)
                    install_windows_break_bridge()
                    print("2026-12-09 20:30:00.000 +08:00 | INFO | demo | translate | started", flush=True)
                    print("OUTPUT_ASS=/tmp/demo.en-zh.ass", flush=True)
                    for _ in range(200):
                        if stopped:
                            sys.exit(130)
                        time.sleep(0.05)
                    sys.exit(0)
                    """
                ).strip()
                + "\n",
                encoding="utf-8",
            )

            old_pythonpath = os.environ.get("PYTHONPATH")
            os.environ["PYTHONPATH"] = str(mod_dir) + (os.pathsep + old_pythonpath if old_pythonpath else "")
            manager = JobManager(state_dir=state_dir, runner_module="fake_runner")
            try:
                j1 = manager.submit("pipeline", {"url": "https://a"}, project_dir=root, workspace_dir=root)
                j2 = manager.submit("pipeline", {"url": "https://b"}, project_dir=root, workspace_dir=root)
                j3 = manager.submit("pipeline", {"url": "https://c"}, project_dir=root, workspace_dir=root)

                self._wait_for_status(manager, j1["id"], {"running"})
                # Reorder queued jobs j2, j3 -> j3, j2
                manager.reorder([j3["id"], j2["id"]])
                self.assertEqual(manager.snapshot()["queued_ids"], [j3["id"], j2["id"]])

                # Cancel queued jobs before stopping j1
                c2 = manager.stop(j2["id"], mode="graceful")
                c3 = manager.stop(j3["id"], mode="graceful")
                self.assertEqual(c2["status"], "cancelled")
                self.assertEqual(c3["status"], "cancelled")

                # Wait until startup line arrives
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    job_state = manager.get_job(j1["id"])
                    if job_state and job_state["outputs"].get("OUTPUT_ASS"):
                        break
                    time.sleep(0.05)
                self.assertEqual(manager.get_job(j1["id"])["outputs"].get("OUTPUT_ASS"), "/tmp/demo.en-zh.ass")

                # Send graceful stop to running job
                stopping = manager.stop(j1["id"], mode="graceful")
                self.assertEqual(stopping["status"], "stopping")
                finished = self._wait_for_status(manager, j1["id"], {"cancelled", "failed", "succeeded"})
                self.assertEqual(finished["status"], "cancelled")
                self.assertEqual(finished["exit_code"], 130)
            finally:
                manager.shutdown()
                if old_pythonpath is None:
                    os.environ.pop("PYTHONPATH", None)
                else:
                    os.environ["PYTHONPATH"] = old_pythonpath


if __name__ == "__main__":
    unittest.main()
