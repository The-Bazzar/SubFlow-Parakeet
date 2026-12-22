"""Unit, performance, and offscreen smoke tests for the Qt Quick 6.12 (Direct3D 11) desktop workbench."""

from __future__ import annotations

import os
import pathlib
import re
import tempfile
import time
import unittest
from unittest import mock

from subtitle_translation.desktop_app import settings as desktop_settings
from subtitle_translation.desktop_app.ass_style_parser import (
    ASS_STYLE_PRESETS,
    apply_preset_to_document,
    ass_color_to_rgba,
    parse_ass_template,
    rgba_to_ass_color,
    serialize_ass_template,
)
from subtitle_translation.desktop_app.theme import (
    ACCENT_PRESETS,
    generate_m3_tokens,
)


ROOT = pathlib.Path(__file__).resolve().parents[1]
HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class DesktopSettingsTests(unittest.TestCase):
    def test_resolve_default_workspace_prefers_explicit_then_saved_then_f_video(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            proj_dir = tmp_path / "proj"
            ws_default = tmp_path / "video_default"
            ws_saved = tmp_path / "video_saved"
            ws_explicit = tmp_path / "video_explicit"
            for d in (proj_dir, ws_default, ws_saved, ws_explicit):
                d.mkdir()

            cfg_file = tmp_path / "settings.json"
            with (
                mock.patch.object(desktop_settings, "desktop_settings_file", return_value=cfg_file),
                mock.patch.object(desktop_settings, "DEFAULT_WORKSPACE_PATH", ws_default),
            ):
                self.assertEqual(
                    desktop_settings.resolve_default_workspace(proj_dir, ws_explicit),
                    ws_explicit.resolve(),
                )
                self.assertEqual(
                    desktop_settings.resolve_default_workspace(proj_dir, None),
                    ws_default.resolve(),
                )
                desktop_settings.save_desktop_settings(
                    desktop_settings.DesktopSettings(
                        workspace_dir=str(ws_saved),
                        theme="dark",
                        accent_preset="teal",
                        ui_zoom=1.25,
                        minimize_to_tray=False,
                        window_maximized=True,
                        monitor_splitter=[300, 900],
                    )
                )
                loaded = desktop_settings.load_desktop_settings()
                self.assertEqual(loaded.theme, "dark")
                self.assertEqual(loaded.accent_preset, "teal")
                self.assertEqual(loaded.ui_zoom, 1.25)
                self.assertFalse(loaded.minimize_to_tray)
                self.assertTrue(loaded.window_maximized)
                self.assertEqual(loaded.monitor_splitter, [300, 900])

                # Clamping guard for out-of-range / invalid ui_zoom
                self.assertEqual(desktop_settings.clamp_ui_zoom(0.2), desktop_settings.MIN_UI_ZOOM)
                self.assertEqual(desktop_settings.clamp_ui_zoom(3.5), desktop_settings.MAX_UI_ZOOM)
                self.assertEqual(desktop_settings.clamp_ui_zoom("bad", 1.1), 1.1)
                self.assertEqual(desktop_settings.clamp_ui_zoom(float("nan"), 1.0), 1.0)

    def test_m3_tokens_generate_valid_hex_for_all_presets_and_modes(self):
        for preset in ACCENT_PRESETS:
            for is_dark in (False, True):
                tok = generate_m3_tokens(is_dark, preset)
                for hex_val in (
                    tok.surface,
                    tok.surface_container_low,
                    tok.surface_container,
                    tok.surface_container_high,
                    tok.surface_container_highest,
                    tok.primary,
                    tok.primary_container,
                    tok.on_primary_container,
                    tok.ok,
                    tok.ok_container,
                    tok.warn,
                    tok.danger,
                ):
                    self.assertRegex(hex_val, HEX_COLOR_RE)


class AssStyleParserTests(unittest.TestCase):
    def test_ass_color_rgba_roundtrip_handles_reversed_alpha(self):
        # ASS &H00CCF2FF => alpha=00 (opaque=255), B=CC, G=F2, R=FF
        self.assertEqual(ass_color_to_rgba("&H00CCF2FF"), (255, 242, 204, 255))
        self.assertEqual(rgba_to_ass_color(255, 242, 204, 255), "&H00CCF2FF")

        # Semi-transparent box &H37505050 => ass_alpha=0x37=55 => rgba_alpha=200
        self.assertEqual(ass_color_to_rgba("&H37505050"), (80, 80, 80, 200))
        self.assertEqual(rgba_to_ass_color(80, 80, 80, 200), "&H37505050")

    def test_real_template_ass_lossless_roundtrip_and_preset_application(self):
        tpl_path = ROOT / "template.ass"
        if not tpl_path.is_file():
            tpl_path = ROOT / "core" / "subtitle_translation" / "examples" / "template.ass.example"
        raw = tpl_path.read_text(encoding="utf-8")
        doc = parse_ass_template(raw)
        self.assertEqual(doc.play_res_x, 1920)
        self.assertEqual(doc.play_res_y, 1080)
        for style_name in ("en", "zh", "bi-en", "bi-zh", "bg-bi-en", "bg-bi-zh", "anno"):
            self.assertIn(style_name, doc.styles)

        # Unmodified round-trip matches original verbatim
        self.assertEqual(serialize_ass_template(doc), raw)

        # Apply frosted box preset and verify comments/[Events]/anno preserved
        apply_preset_to_document(doc, ASS_STYLE_PRESETS[1])
        out = serialize_ass_template(doc)
        self.assertIn("; This is an Advanced Sub Station Alpha v4+ script.", out)
        self.assertIn("[Events]", out)
        self.assertIn("Style: anno,", out)
        reparsed = parse_ass_template(out)
        self.assertEqual(reparsed.styles["bi-zh"].border_style, 4)
        self.assertEqual(reparsed.styles["bi-zh"].fontsize, 80.0)

    def test_malformed_template_raises_clean_value_error(self):
        with self.assertRaises(ValueError):
            parse_ass_template("[Script Info]\nTitle: Broken\n")


class ConcurrentProbeTests(unittest.TestCase):
    def test_inspect_environment_runs_concurrently_and_isolates_probe_errors(self):
        from subtitle_translation.gui import config_api

        partials: list[dict] = []
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            (tmp_path / ".env").write_text("ASR_ENGINE=parakeet\nMFA_ENABLED=1\n", encoding="utf-8")
            with (
                mock.patch.object(config_api, "_probe_binary_version", return_value={"ok": True, "path": "bin", "version": "1.0", "detail": None}),
                mock.patch("subtitle_translation.parakeet_asr.probe_parakeet_runtime", side_effect=RuntimeError("boom")),
            ):
                res = config_api.inspect_environment(tmp_path, tmp_path, on_partial=lambda d: partials.append(d))
                self.assertGreaterEqual(len(partials), 3)
                self.assertFalse(res["parakeet"]["ok"])
                self.assertIn("boom", str(res["parakeet"]["detail"]))
                self.assertTrue(res["tools"]["ffmpeg"]["ok"])


class DesktopQmlAndModelTests(unittest.TestCase):
    def _ensure_app(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            from PySide6.QtWidgets import QApplication
        except ImportError:
            self.skipTest("PySide6 optional desktop extra is not installed in this environment")

        return QApplication.instance() or QApplication([])

    def test_compute_window_placement_centers_first_launch_and_clamps(self) -> None:
        from subtitle_translation.desktop_app.settings import (
            choose_default_window_size,
            compute_window_placement,
            select_screen_rect,
        )

        # First launch (no saved x/y) strictly centers on available screen geometry
        x, y, w, h = compute_window_placement(0, 0, 1707, 1019, 1360, 860, None, None)
        self.assertEqual((w, h), (1360, 860))
        self.assertEqual(x, (1707 - 1360) // 2)
        self.assertEqual(y, (1019 - 860) // 2)

        # Oversized window clamps inside small monitor and stays centered
        x2, y2, w2, h2 = compute_window_placement(0, 0, 1280, 720, 1600, 1000, None, None)
        self.assertLessEqual(w2, 1280 - 32)
        self.assertLessEqual(h2, 720 - 32)
        self.assertEqual(x2, (1280 - w2) // 2)
        self.assertEqual(y2, (720 - h2) // 2)

        # Compact 1080p @ 150% DPI laptop (1280x672 available) fits without clipping below taskbar
        dw, dh = choose_default_window_size(1280, 672)
        x_sm, y_sm, w_sm, h_sm = compute_window_placement(0, 0, 1280, 672, dw, dh, None, None)
        self.assertLessEqual(w_sm, 1280 - 32)
        self.assertLessEqual(h_sm, 672 - 32)
        self.assertGreaterEqual(x_sm, 0)
        self.assertGreaterEqual(y_sm, 0)

        # 4K @ 150% (2560x1392 available) scales initial window comfortably larger
        dw4k, dh4k = choose_default_window_size(2560, 1392)
        self.assertGreater(dw4k, 1360)
        self.assertGreater(dh4k, 860)

        # Multi-monitor restoration preserves secondary screen (including negative-X left monitor)
        primary = (0, 0, 1707, 1019)
        right_mon = (1707, 0, 1920, 1040)
        left_mon = (-1920, 0, 1920, 1040)
        self.assertEqual(select_screen_rect([primary, right_mon, left_mon], primary, 1850, 80, 1360, 860), right_mon)
        self.assertEqual(select_screen_rect([primary, right_mon, left_mon], primary, -1600, 100, 1200, 760), left_mon)
        # Disconnected monitor falls back cleanly to primary
        self.assertEqual(select_screen_rect([primary], primary, 3200, 120, 1360, 860), primary)

        # Off-screen saved position gets clamped back into visible monitor bounds
        x3, y3, w3, h3 = compute_window_placement(0, 0, 1707, 1019, 1320, 840, 2200, 1500)
        self.assertLessEqual(x3 + w3, 1707)
        self.assertLessEqual(y3 + h3, 1019)
        self.assertGreaterEqual(x3, 0)
        self.assertGreaterEqual(y3, 0)

    def test_qml_models_filter_undo_redo_and_segments_patch(self) -> None:
        self._ensure_app()
        from subtitle_translation.desktop_app.qml_models import (
            QmlJobListModel,
            QmlProjectListModel,
            QmlSubtitleListModel,
        )

        # Job model
        jm = QmlJobListModel()
        jm.set_jobs([{"id": "j1", "status": "queued", "command": "pipeline", "stage": "queue", "summary": "a"}])
        self.assertEqual(jm.count, 1)
        jm.upsert_job({"id": "j1", "status": "running", "command": "pipeline", "stage": "asr", "summary": "a"})
        self.assertEqual(jm.count, 1)
        self.assertEqual(jm.data(jm.index(0), QmlJobListModel.StatusLabelRole), "运行中")

        # Project model
        pm = QmlProjectListModel()
        pm.set_projects([
            {"name": "Alpha Video", "path": "/ws/alpha", "modified_at": "2026-12-13T10:00:00", "badges": {"has_ass": True}},
            {"name": "Beta Clip", "path": "/ws/beta", "modified_at": "2026-12-12T10:00:00", "badges": {"has_video": True}},
        ])
        self.assertEqual(pm.totalCount, 2)
        pm.setFilter("beta")
        self.assertEqual(pm.count, 1)
        self.assertIsNotNone(pm.find_project("/ws/alpha"))

        # Subtitle model (2000 cues + edit / undo / redo / replaceAll / segments patch)
        sm = QmlSubtitleListModel()
        segments = [
            {
                "id": i,
                "split_status": "whole_fallback" if i == 0 else "ok",
                "split_events": [
                    {
                        "id": f"e{i}-1",
                        "start": float(i * 2),
                        "end": float(i * 2 + 1.5),
                        "en": f"Hello world number {i}",
                        "zh": f"你好世界 {i}",
                        "coarse": (i % 10 == 0),
                    }
                ],
            }
            for i in range(2000)
        ]
        sm.load_document({"editable": True, "segments": segments})
        self.assertEqual(sm.totalCount, 2000)
        self.assertEqual(sm.coarseCount, 200)

        t0 = time.perf_counter()
        sm.setFilter("all", "1999")
        elapsed_ms = (time.perf_counter() - t0) * 1000
        self.assertEqual(sm.count, 1)
        self.assertLess(elapsed_ms, 150.0)
        sm.setFilter("all", "")

        # Single edit + undo + redo + segments patch
        self.assertTrue(sm.editCue(1, "修改后的译文"))
        self.assertEqual(sm.dirtyCount, 1)
        self.assertTrue(sm.canUndo)
        patch = sm.build_segments_patch()
        self.assertEqual(patch, [{"id": 1, "split_events": [{"id": "e1-1", "zh": "修改后的译文"}]}])

        # Empty edit rejected
        rejected: list[bool] = []
        sm.emptyEditRejected.connect(lambda: rejected.append(True))
        self.assertFalse(sm.editCue(1, "   "))
        self.assertEqual(len(rejected), 1)

        sm.undo()
        self.assertEqual(sm.dirtyCount, 0)
        self.assertTrue(sm.canRedo)
        sm.redo()
        self.assertEqual(sm.dirtyCount, 1)

        # Batch replace + undo
        replaced = sm.replaceAll("你好世界", "哈喽世界")
        self.assertEqual(replaced, 1999)
        self.assertEqual(sm.dirtyCount, 2000)
        sm.undo()
        self.assertEqual(sm.dirtyCount, 1)

        # Revert all (undoable)
        sm.revertAll()
        self.assertEqual(sm.dirtyCount, 0)
        self.assertTrue(sm.canUndo)

    def test_qml_desktop_runtime_offscreen_smoke(self) -> None:
        app = self._ensure_app()
        from subtitle_translation.desktop_app.qml_launcher import create_qml_runtime
        from subtitle_translation.desktop_app.single_instance import SingleInstanceGuard
        from subtitle_translation.desktop_app.state import AppController

        guard = SingleInstanceGuard()
        self.assertTrue(guard.try_acquire())
        guard.close()

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            proj_dir = tmp_path / "project"
            ws_dir = tmp_path / "workspace"
            proj_dir.mkdir()
            ws_dir.mkdir()
            (proj_dir / ".env").write_text("ASR_ENGINE=parakeet\n", encoding="utf-8")
            tpl_src = ROOT / "template.ass"
            if not tpl_src.is_file():
                tpl_src = ROOT / "core" / "subtitle_translation" / "examples" / "template.ass.example"
            (proj_dir / "template.ass").write_text(tpl_src.read_text(encoding="utf-8"), encoding="utf-8")

            with (
                mock.patch.dict(os.environ, {}, clear=False),
                mock.patch.object(desktop_settings, "desktop_settings_file", return_value=tmp_path / "settings.json"),
                mock.patch.object(AppController, "refresh_health", lambda self: None),
                mock.patch.object(AppController, "refresh_projects", lambda self: None),
            ):
                controller = AppController(project_dir=proj_dir, workspace_dir=ws_dir)
                engine, win, theme_bridge, wb = create_qml_runtime(controller, app=app)
                warns: list[str] = []
                engine.warnings.connect(lambda ws: warns.extend(w.toString() for w in ws))
                try:
                    app.processEvents()
                    self.assertEqual(int(win.property("currentTab")), 0)

                    # Exercise lazy QML page loaders for all 4 destinations
                    for idx in (1, 2, 3, 0):
                        win.switchTab(idx)
                        app.processEvents()
                        self.assertEqual(int(win.property("currentTab")), idx)

                    # Exercise every redesigned Settings section including Tool Updater, Download & Burn, ASS Studio & Split Config Editor
                    for sec in ("env", "download", "common", "styles", "appearance", "advanced", "prompts"):
                        win.openSettingsSection(sec)
                        app.processEvents()

                    # Exercise download/burn env loader & tool updater channel prefs
                    dl_vals = wb.loadDownloadBurnEnv()
                    self.assertEqual(dl_vals.get("YTDLP_SPONSORBLOCK_MODE"), "remove")
                    wb.setYtdlpChannel("nightly")
                    self.assertEqual(wb.ytdlpChannel, "nightly")
                    wb.setCheckUpdatesOnStartup(True)
                    self.assertTrue(wb.checkUpdatesOnStartup)

                    # Exercise reactive M3 theme & accent switch
                    theme_bridge.applyAppearance("dark", "terracotta")
                    app.processEvents()
                    self.assertTrue(theme_bridge.isDark)
                    self.assertEqual(theme_bridge.accentPreset, "terracotta")

                    # Exercise in-app vector UI Zoom controls & clamping
                    self.assertEqual(theme_bridge.uiZoomPercent, 100)
                    self.assertEqual(theme_bridge.zoomIn(), 105)
                    self.assertEqual(theme_bridge.setUiZoomFromStr("1.25"), 125)
                    self.assertEqual(theme_bridge.zoomOut(), 120)
                    self.assertEqual(theme_bridge.resetZoom(), 100)
                    self.assertGreaterEqual(len(theme_bridge.uiZoomChoices), 8)
                    app.processEvents()

                    # Exercise ASS template parser + preset application
                    wb.loadAssTemplate()
                    wb.applyAssPreset("netflix_clean")
                    self.assertIn("[V4+ Styles]", wb.assRawText)

                    self.assertEqual(warns, [])
                finally:
                    win.setProperty("forceQuit", True)
                    win.close()
                    wb.shutdownAndQuit()
                    app.processEvents()
                    del engine
                    del win
                    del wb
                    del theme_bridge
                    del controller
                    app.processEvents()


class StageProgressTrackerTests(unittest.TestCase):
    def test_full_pipeline_log_progression_and_failure_states(self) -> None:
        from subtitle_translation.gui.jobs import parse_log_line
        from subtitle_translation.gui.progress_tracker import StageProgressTracker

        tr = StageProgressTracker(
            "pipeline",
            ["download", "prepare", "whisper", "harness", "mfa", "scene_detection"],
        )
        lines = [
            "2026-12-14 10:00:00.000 +08:00 | INFO | - | run | yt-dlp: starting yt-dlp.EXE",
            "[download] Destination: demo.f616.mp4",
            "[download]  50.0% of ~ 200.0MiB at 4.00MiB/s ETA 00:25 (frag 50/100)",
            "[Merger] Merging formats into demo.mkv",
            "2026-12-14 10:01:00.000 +08:00 | INFO | Demo | prepare_video | prepare_video: started",
            "2026-12-14 10:01:00.100 +08:00 | INFO | Demo | prepare_video | prepare-video: h264_nvenc",
            "  Duration: 00:10:00.00, start: 0.000000, bitrate: 3000 kb/s",
            "frame= 9000 fps=240 q=12.0 size= 50000kB time=00:05:00.00 bitrate=1300kbits/s speed=8.0x",
            "2026-12-14 10:01:38.000 +08:00 | INFO | Demo | prepare_video | prepare_video: finished in 38.00s",
            "2026-12-14 10:01:38.100 +08:00 | INFO | Demo | whisper | transcribe_video: started",
            "2026-12-14 10:01:45.000 +08:00 | INFO | - | run | Parakeet V2: Silero VAD detected 40 speech chunk(s)",
            "2026-12-14 10:02:00.000 +08:00 | INFO | - | run | Parakeet V2: transcribing chunk 20/40",
            "2026-12-14 10:02:20.000 +08:00 | INFO | Demo | whisper | transcribe_video: finished in 41.90s",
            "2026-12-14 10:02:21.000 +08:00 | INFO | Demo | harness | run_harness_semantic_workflow: started",
            "2026-12-14 10:02:25.000 +08:00 | INFO | Demo | harness | Launching harness provider=antigravity version=1.5.30 model=m units=120 job=abc",
            "2026-12-14 10:02:40.000 +08:00 | INFO | - | harness | [Plan] (4/6) Translate and split frozen sentences",
            "2026-12-14 10:03:20.000 +08:00 | INFO | - | harness | [Write] out/subtitles_part_001.json (0.8s)",
            "2026-12-14 10:04:00.000 +08:00 | INFO | Demo | harness | run_harness_semantic_workflow: finished in 99.00s",
            "2026-12-14 10:04:01.000 +08:00 | INFO | Demo | mfa | finish_timing: started",
            "INFO     Generating MFCCs...",
            "INFO     Done! Everything took 22.400 seconds",
            "2026-12-14 10:04:24.000 +08:00 | INFO | Demo | scene_detection | detect_project_scenes: started",
            "2026-12-14 10:04:40.000 +08:00 | INFO | Demo | scene_detection | detect_project_scenes: finished in 16.00s",
            "2026-12-14 10:04:40.050 +08:00 | INFO | Demo | mfa | finish_timing: finished in 39.00s",
            "2026-12-14 10:04:40.100 +08:00 | INFO | Demo | export | export_subtitles: started",
            "2026-12-14 10:04:40.200 +08:00 | INFO | Demo | export | export_subtitles: finished in 0.10s",
        ]

        seen_download_mid = None
        seen_prepare_mid = None
        seen_whisper_mid = None
        seen_harness_mid = None
        for idx, line in enumerate(lines):
            tr.feed_entry(parse_log_line(line, idx))
            snap = tr.snapshot(job_status="running")
            if "frag 50/100" in line:
                seen_download_mid = snap
            elif "time=00:05:00.00" in line:
                seen_prepare_mid = snap
            elif "chunk 20/40" in line:
                seen_whisper_mid = snap
            elif "subtitles_part_001" in line:
                seen_harness_mid = snap

        self.assertIsNotNone(seen_download_mid)
        self.assertEqual(seen_download_mid["current_stage"], "download")
        self.assertGreaterEqual(seen_download_mid["current_percent"], 40)
        self.assertIn("4.00MiB/s", seen_download_mid["current_detail"])

        self.assertIsNotNone(seen_prepare_mid)
        self.assertEqual(seen_prepare_mid["current_stage"], "prepare")
        self.assertEqual(seen_prepare_mid["current_percent"], 50)
        self.assertIn("8.0x", seen_prepare_mid["current_detail"])

        self.assertIsNotNone(seen_whisper_mid)
        self.assertEqual(seen_whisper_mid["current_stage"], "whisper")
        self.assertIn("20/40", seen_whisper_mid["current_detail"])
        self.assertGreater(seen_whisper_mid["overall_percent"], seen_prepare_mid["overall_percent"])

        self.assertIsNotNone(seen_harness_mid)
        self.assertEqual(seen_harness_mid["current_stage"], "harness")
        self.assertGreaterEqual(seen_harness_mid["current_percent"], 62)

        tr.finalize("succeeded")
        final = tr.snapshot(job_status="succeeded")
        self.assertEqual(final["overall_percent"], 100)
        self.assertEqual(final["completed_stages"], 7)
        by_key = {s["key"]: s for s in final["stages"]}
        self.assertEqual(by_key["prepare"]["elapsed_sec"], 38.0)
        self.assertEqual(by_key["whisper"]["elapsed_sec"], 41.9)
        self.assertEqual(by_key["mfa"]["status"], "done")
        self.assertEqual(by_key["mfa"]["elapsed_sec"], 22.4)
        self.assertEqual(by_key["scene_detection"]["elapsed_sec"], 16.0)
        self.assertEqual(by_key["export"]["status"], "done")

        # Failure marks currently active stage as failed
        tr2 = StageProgressTracker("pipeline", ["download", "prepare"])
        tr2.feed_entry(parse_log_line("2026-12-14 10:00:00.000 +08:00 | INFO | - | run | yt-dlp: starting yt-dlp.EXE", 0))
        tr2.finalize("failed")
        f2 = tr2.snapshot(job_status="failed")
        self.assertEqual(f2["stages"][0]["status"], "failed")
        self.assertEqual(f2["stages"][1]["status"], "pending")


class WinTaskbarAndWindowPolishTests(unittest.TestCase):
    def test_resolve_taskbar_state_mapping_and_offscreen_noop(self) -> None:
        from subtitle_translation.desktop_app.win_taskbar import WinTaskbarProgress, resolve_taskbar_state

        self.assertEqual(resolve_taskbar_state(has_active_job=False, overall_percent=0), ("none", 0))
        self.assertEqual(resolve_taskbar_state(has_active_job=True, overall_percent=0), ("indeterminate", 0))
        self.assertEqual(resolve_taskbar_state(has_active_job=True, overall_percent=42), ("normal", 42))
        self.assertEqual(resolve_taskbar_state(has_active_job=True, overall_percent=180), ("normal", 100))
        self.assertEqual(
            resolve_taskbar_state(has_active_job=False, overall_percent=0, last_failed_unseen=True),
            ("error", 100),
        )
        # Running a new job takes precedence over prior unseen error
        self.assertEqual(
            resolve_taskbar_state(has_active_job=True, overall_percent=12, last_failed_unseen=True),
            ("normal", 12),
        )

        with mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}):
            tb = WinTaskbarProgress(hwnd=12345)
            self.assertFalse(tb.available)
            tb.update("normal", 55)
            tb.close()

    def test_qml_runtime_zero_warnings_and_dynamic_window_title(self) -> None:
        try:
            from PySide6.QtWidgets import QApplication
            from subtitle_translation.desktop_app.qml_launcher import create_qml_runtime
            from subtitle_translation.desktop_app.state import AppController
        except ImportError:
            self.skipTest("PySide6 not installed")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            cfg_file = tmp_path / "settings.json"
            ws_dir = tmp_path / "ws"
            ws_dir.mkdir()
            with (
                mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}),
                mock.patch.object(desktop_settings, "desktop_settings_file", return_value=cfg_file),
            ):
                app = QApplication.instance() or QApplication([])
                controller = AppController(project_dir=ROOT, workspace_dir=ws_dir)
                qml_warnings: list[str] = []
                engine, win, theme_bridge, wb = create_qml_runtime(controller, app=app)
                engine.warnings.connect(lambda ws: qml_warnings.extend(w.toString() for w in ws))
                try:
                    self.assertIn("烤肉工作台", wb.windowTitle)
                    self.assertEqual(win.property("title"), wb.windowTitle)

                    # Simulate active running job -> live percentage reflected in window title
                    controller.jobs_by_id["job-demo"] = {
                        "id": "job-demo",
                        "command": "pipeline",
                        "status": "running",
                        "stage": "whisper",
                        "summary": "demo.mp4",
                        "started_at": "2026-12-18T10:00:00+08:00",
                    }
                    controller.job_order = ["job-demo"]
                    controller.active_job_id = "job-demo"
                    with mock.patch.object(
                        controller.job_manager,
                        "get_job_progress",
                        return_value={
                            "overall_percent": 58,
                            "current_stage": "whisper",
                            "current_label": "语音识别",
                            "current_percent": 75,
                            "current_detail": "chunk 15/20",
                            "completed_stages": 2,
                            "total_stages": 6,
                            "stages": [{"key": "whisper", "label": "语音识别", "status": "running", "percent": 75}],
                        },
                    ):
                        wb._update_active_job_label()
                        app.processEvents()
                        self.assertTrue(wb.windowTitle.startswith("[58% · 语音识别] "))
                        self.assertEqual(win.property("title"), wb.windowTitle)

                    # Returning to idle clears prefix cleanly
                    controller.active_job_id = None
                    wb._update_active_job_label()
                    app.processEvents()
                    self.assertFalse(wb.windowTitle.startswith("["))
                    self.assertEqual(qml_warnings, [])
                finally:
                    wb.shutdownAndQuit()
                    del engine
                    del win
                    del wb
                    del theme_bridge
                    del controller
                    app.processEvents()

    def test_switch_semantic_engine_and_api_provider_persists_env_and_updates_health(self):
        try:
            from PySide6.QtWidgets import QApplication
            from subtitle_translation.desktop_app.qml_launcher import create_qml_runtime
            from subtitle_translation.desktop_app.state import AppController
        except ImportError:
            self.skipTest("PySide6 not installed")

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            proj_dir = tmp_path / "proj"
            proj_dir.mkdir()
            ws_dir = tmp_path / "ws"
            ws_dir.mkdir()
            cfg_file = tmp_path / "settings.json"
            (proj_dir / ".env").write_text(
                "SEMANTIC_BACKEND=harness\nHARNESS_PROVIDER=antigravity\nTRANSLATE_PROVIDER=gemini\nTRANSLATE_MODEL=gemini-3.5-flash\n",
                encoding="utf-8",
            )
            (proj_dir / "providers.json").write_text(
                '{"gemini":{"url":"https://generativelanguage.googleapis.com/v1beta/openai","default_model":"gemini-3.5-flash","env_key":"GEMINI_API_KEY"},'
                '"deepseek":{"url":"https://api.deepseek.com","default_model":"deepseek-v4.1-flash","env_key":"DEEPSEEK_API_KEY"}}\n',
                encoding="utf-8",
            )
            with (
                mock.patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"}),
                mock.patch.object(desktop_settings, "desktop_settings_file", return_value=cfg_file),
            ):
                app = QApplication.instance() or QApplication([])
                controller = AppController(project_dir=proj_dir, workspace_dir=ws_dir)
                qml_warnings: list[str] = []
                engine, win, theme_bridge, wb = create_qml_runtime(controller, app=app)
                engine.warnings.connect(lambda ws: qml_warnings.extend(w.toString() for w in ws))
                try:
                    with mock.patch.object(controller, "refresh_health"):
                        self.assertFalse(wb.switchSemanticEngine("invalid:engine"))
                        self.assertTrue(wb.switchSemanticEngine("harness:codex"))
                        env_after_codex = (proj_dir / ".env").read_text(encoding="utf-8")
                        self.assertIn("SEMANTIC_BACKEND=harness", env_after_codex)
                        self.assertIn("HARNESS_PROVIDER=codex", env_after_codex)
                        self.assertEqual(wb.healthInfo["harness"]["engineKey"], "harness:codex")

                        self.assertTrue(wb.switchSemanticEngine("api"))
                        env_after_api = (proj_dir / ".env").read_text(encoding="utf-8")
                        self.assertIn("SEMANTIC_BACKEND=api", env_after_api)
                        self.assertEqual(wb.healthInfo["harness"]["engineKey"], "api")

                        self.assertTrue(wb.switchApiProvider("deepseek"))
                        env_after_prov = (proj_dir / ".env").read_text(encoding="utf-8")
                        self.assertIn("TRANSLATE_PROVIDER=deepseek", env_after_prov)
                        self.assertIn("TRANSLATE_MODEL=", env_after_prov)
                        self.assertNotIn("TRANSLATE_MODEL=gemini-3.5-flash", env_after_prov)
                        self.assertEqual(wb.healthInfo["harness"]["apiProvider"], "deepseek")

                        self.assertFalse(wb.switchApiModel("gemini", "   ", 0))
                        self.assertTrue(wb.switchApiModel("gemini", "gemini-3.8-flash", 1048576))
                        env_after_model = (proj_dir / ".env").read_text(encoding="utf-8")
                        self.assertIn("TRANSLATE_PROVIDER=gemini", env_after_model)
                        self.assertIn("TRANSLATE_MODEL=gemini-3.8-flash", env_after_model)
                        self.assertEqual(wb.healthInfo["harness"]["apiModel"], "gemini-3.8-flash")
                        provs_after = (proj_dir / "providers.json").read_text(encoding="utf-8")
                        self.assertIn("gemini-3.8-flash", provs_after)
                        self.assertIn("1048576", provs_after)

                    win.openSettingsSection("env")
                    app.processEvents()
                    self.assertEqual(qml_warnings, [])
                finally:
                    wb.shutdownAndQuit()
                    del engine
                    del win
                    del wb
                    del theme_bridge
                    del controller
                    app.processEvents()


class RichPreviewTests(unittest.TestCase):
    def test_artifact_preview_kind_and_safe_markdown_description_rendering(self):
        from subtitle_translation.desktop_app.rich_preview import (
            artifact_preview_kind,
            render_artifact_html,
            render_artifact_web_payload,
        )

        self.assertEqual(artifact_preview_kind("glossary.md"), "markdown")
        self.assertEqual(artifact_preview_kind("video.zh.description"), "description")
        self.assertEqual(artifact_preview_kind("video.tags.txt"), "tags")
        self.assertEqual(artifact_preview_kind("video.en-zh.ass"), "code")

        pal = {
            "isDark": False,
            "primary": "#1A73E8",
            "onSurface": "#111111",
            "surfaceLow": "#F5F7FA",
            "surfaceContainer": "#FFFFFF",
            "outlineVariant": "#D8E0EB",
        }
        md = (
            "## 视频元信息\n\n"
            "原视频: https://example.com/watch?v=1\n"
            "原标题: Demo Video\n"
            "标签: GPU, CUDA\n\n"
            "原简介:\nRaw English description line.\n\n"
            "# 术语表\n\n"
            "## 核心术语\n\n"
            "| Term | 译名 |\n| --- | --- |\n| Warp | 线程束 |\n\n"
            "> [!TIP]\n> 保持术语一致。\n\n"
            "- [x] 已审校\n- [ ] 待复查\n\n"
            "```python\nx = 42\n```\n\n"
            "[bad](javascript:alert(1)) <script>alert(1)</script> **加粗** `code`\n"
        )
        # 1) Fallback Qt RichText path
        md_html = render_artifact_html(md, "glossary.md", pal)
        self.assertIn("术语表", md_html)
        self.assertIn("线程束", md_html)
        self.assertIn("<b>加粗</b>", md_html)
        self.assertIn('href="https://example.com/watch?v=1"', md_html)
        self.assertNotIn("<script>", md_html)
        self.assertNotIn('href="javascript:', md_html)
        self.assertIn("&lt;script&gt;", md_html)

        # 2) Full HTML5 + CSS3 WebEngine editorial payload
        web = render_artifact_web_payload(md, "glossary.md", pal)
        self.assertEqual(web["kind"], "markdown")
        self.assertIn('class="meta-card"', web["body_html"])
        self.assertIn('class="orig-desc"', web["body_html"])
        self.assertIn('class="table-wrap"', web["body_html"])
        self.assertIn('class="callout callout-tip"', web["body_html"])
        self.assertIn('class="task-box checked"', web["body_html"])
        self.assertIn('class="code-card"', web["body_html"])
        self.assertIn("复制代码", web["body_html"])
        self.assertNotIn("<script>alert(1)</script>", web["body_html"])
        self.assertNotIn('href="javascript:', web["body_html"])
        self.assertGreaterEqual(len(web["toc"]), 2)
        self.assertIn("<!doctype html>", web["full_html"])

        desc = (
            "现代 GPU 架构解析\n\n"
            "原视频：https://example.com/v\n\n"
            "正文简介内容。\n\n"
            "章节：\n00:00 开场\n02:30 核心原理\n\n"
            "标签：GPU, CUDA\n"
        )
        desc_html = render_artifact_html(desc, "demo.zh.description", pal)
        self.assertIn("视频标题", desc_html)
        self.assertIn("现代 GPU 架构解析", desc_html)
        self.assertIn("02:30", desc_html)
        self.assertIn("CUDA", desc_html)

        desc_web = render_artifact_web_payload(desc, "demo.zh.description", pal)
        self.assertIn('class="hero-title-card"', desc_web["body_html"])
        self.assertIn("复制标题", desc_web["body_html"])
        self.assertIn('href="subflow://seek?sec=150"', desc_web["body_html"])
        self.assertIn("复制章节", desc_web["body_html"])
        self.assertIn("#CUDA", desc_web["body_html"])

        tags_html = render_artifact_html("GPU\nCUDA, ONNX", "demo.tags.txt", pal)
        self.assertIn("共 3 个视频标签", tags_html)
        self.assertIn("ONNX", tags_html)

        tags_web = render_artifact_web_payload("GPU\nCUDA, ONNX", "demo.tags.txt", pal)
        self.assertIn("逗号分隔复制", tags_web["body_html"])
        self.assertIn("#标签 复制", tags_web["body_html"])


if __name__ == "__main__":
    unittest.main()
