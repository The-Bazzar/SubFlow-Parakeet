"""Unit tests for SubFlow Parakeet v4 desktop settings, ASS style parser, theme helpers, and concurrent probes."""

from __future__ import annotations

import os
import pathlib
import tempfile
import unittest
from unittest import mock

from subtitle_translation.gui import settings as desktop_settings
from subtitle_translation.gui.ass_style_parser import (
    ASS_STYLE_PRESETS,
    apply_preset_to_document,
    ass_color_to_rgba,
    parse_ass_template,
    rgba_to_ass_color,
    serialize_ass_template,
)
from subtitle_translation.gui.theme import (
    ACCENT_PRESETS,
    normalize_theme_mode,
    resolve_seed_color,
)

ROOT = pathlib.Path(__file__).resolve().parents[1]


class DesktopSettingsTests(unittest.TestCase):
    def test_resolve_default_workspace_and_settings_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            proj_dir = tmp_path / "proj"
            ws_default = tmp_path / "video_default"
            ws_saved = tmp_path / "video_saved"
            ws_explicit = tmp_path / "video_explicit"
            for d in (proj_dir, ws_default, ws_saved, ws_explicit):
                d.mkdir()

            fake_env = {
                "LOCALAPPDATA": str(tmp_path / "localappdata"),
                "XDG_CONFIG_HOME": str(tmp_path / "xdg_config"),
            }
            with (
                mock.patch.dict(os.environ, fake_env, clear=False),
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
                        surface_material="frosted",
                        ui_zoom=1.25,
                        nav_expanded=False,
                        minimize_to_tray=False,
                        window_maximized=True,
                        monitor_splitter=[300, 900],
                    )
                )
                loaded = desktop_settings.load_desktop_settings()
                self.assertEqual(loaded.theme, "dark")
                self.assertEqual(loaded.accent_preset, "teal")
                self.assertEqual(loaded.surface_material, "frosted")
                self.assertEqual(loaded.ui_zoom, 1.25)
                self.assertFalse(loaded.nav_expanded)
                self.assertFalse(loaded.minimize_to_tray)
                self.assertTrue(loaded.window_maximized)
                self.assertEqual(loaded.monitor_splitter, [300, 900])

                # Clamping guard for out-of-range / invalid ui_zoom
                self.assertEqual(desktop_settings.clamp_ui_zoom(0.2), desktop_settings.MIN_UI_ZOOM)
                self.assertEqual(desktop_settings.clamp_ui_zoom(3.5), desktop_settings.MAX_UI_ZOOM)
                self.assertEqual(desktop_settings.clamp_ui_zoom("bad", 1.1), 1.1)
                self.assertEqual(desktop_settings.clamp_ui_zoom(float("nan"), 1.0), 1.0)

    def test_load_settings_falls_back_to_legacy_v3_settings_file_when_new_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            fake_env = {
                "LOCALAPPDATA": str(tmp_path / "localappdata"),
                "XDG_CONFIG_HOME": str(tmp_path / "xdg_config"),
            }
            with mock.patch.dict(os.environ, fake_env, clear=False):
                legacy_root = (
                    (tmp_path / "localappdata") if os.name == "nt" else (tmp_path / "xdg_config")
                ) / "subtitle-translation-parakeet" / "qt-desktop"
                legacy_root.mkdir(parents=True)
                (legacy_root / "settings.json").write_text('{"theme": "dark", "ui_zoom": 1.15}\n', encoding="utf-8")

                loaded = desktop_settings.load_desktop_settings()
                self.assertEqual(loaded.theme, "dark")
                self.assertEqual(loaded.ui_zoom, 1.15)

    def test_theme_helpers_normalize_modes_and_presets(self) -> None:
        self.assertEqual(normalize_theme_mode("dark"), "dark")
        self.assertEqual(normalize_theme_mode("rack"), "dark")
        self.assertEqual(normalize_theme_mode("light"), "light")
        self.assertEqual(normalize_theme_mode("aluminum"), "light")
        self.assertEqual(normalize_theme_mode("auto"), "auto")
        for key in ACCENT_PRESETS:
            color = resolve_seed_color(key)
            self.assertRegex(color, r"^#[0-9a-fA-F]{6}$")

    def test_compute_window_placement_centers_first_launch_and_clamps(self) -> None:
        x, y, w, h = desktop_settings.compute_window_placement(0, 0, 1707, 1019, 1360, 860, None, None)
        self.assertEqual((w, h), (1360, 860))
        self.assertEqual(x, (1707 - 1360) // 2)
        self.assertEqual(y, (1019 - 860) // 2)

        x2, y2, w2, h2 = desktop_settings.compute_window_placement(0, 0, 1280, 720, 1600, 1000, None, None)
        self.assertLessEqual(w2, 1280 - 32)
        self.assertLessEqual(h2, 720 - 32)
        self.assertEqual(x2, (1280 - w2) // 2)
        self.assertEqual(y2, (720 - h2) // 2)

        dw, dh = desktop_settings.choose_default_window_size(1280, 672)
        x_sm, y_sm, w_sm, h_sm = desktop_settings.compute_window_placement(0, 0, 1280, 672, dw, dh, None, None)
        self.assertLessEqual(w_sm, 1280 - 32)
        self.assertLessEqual(h_sm, 672 - 32)
        self.assertGreaterEqual(x_sm, 0)
        self.assertGreaterEqual(y_sm, 0)

        dw4k, dh4k = desktop_settings.choose_default_window_size(2560, 1392)
        self.assertGreater(dw4k, 1360)
        self.assertGreater(dh4k, 860)

        primary = (0, 0, 1707, 1019)
        right_mon = (1707, 0, 1920, 1040)
        left_mon = (-1920, 0, 1920, 1040)
        self.assertEqual(
            desktop_settings.select_screen_rect([primary, right_mon, left_mon], primary, 1850, 80, 1360, 860),
            right_mon,
        )
        self.assertEqual(
            desktop_settings.select_screen_rect([primary, right_mon, left_mon], primary, -1600, 100, 1200, 760),
            left_mon,
        )
        self.assertEqual(
            desktop_settings.select_screen_rect([primary], primary, 3200, 120, 1360, 860),
            primary,
        )

        x3, y3, w3, h3 = desktop_settings.compute_window_placement(0, 0, 1707, 1019, 1320, 840, 2200, 1500)
        self.assertLessEqual(x3 + w3, 1707)
        self.assertLessEqual(y3 + h3, 1019)
        self.assertGreaterEqual(x3, 0)
        self.assertGreaterEqual(y3, 0)


class AssStyleParserTests(unittest.TestCase):
    def test_ass_color_rgba_roundtrip_handles_reversed_alpha(self) -> None:
        self.assertEqual(ass_color_to_rgba("&H00CCF2FF"), (255, 242, 204, 255))
        self.assertEqual(rgba_to_ass_color(255, 242, 204, 255), "&H00CCF2FF")

        self.assertEqual(ass_color_to_rgba("&H37505050"), (80, 80, 80, 200))
        self.assertEqual(rgba_to_ass_color(80, 80, 80, 200), "&H37505050")

    def test_real_template_ass_lossless_roundtrip_and_preset_application(self) -> None:
        tpl_path = ROOT / "template.ass"
        if not tpl_path.is_file():
            tpl_path = ROOT / "core" / "subtitle_translation" / "examples" / "template.ass.example"
        raw = tpl_path.read_text(encoding="utf-8")
        doc = parse_ass_template(raw)
        self.assertEqual(doc.play_res_x, 1920)
        self.assertEqual(doc.play_res_y, 1080)
        for style_name in ("en", "zh", "bi-en", "bi-zh", "bg-bi-en", "bg-bi-zh", "anno"):
            self.assertIn(style_name, doc.styles)

        self.assertEqual(serialize_ass_template(doc), raw)

        apply_preset_to_document(doc, ASS_STYLE_PRESETS[1])
        out = serialize_ass_template(doc)
        self.assertIn("; This is an Advanced Sub Station Alpha v4+ script.", out)
        self.assertIn("[Events]", out)
        self.assertIn("Style: anno,", out)
        reparsed = parse_ass_template(out)
        self.assertEqual(reparsed.styles["bi-zh"].border_style, 4)
        self.assertEqual(reparsed.styles["bi-zh"].fontsize, 80.0)

    def test_malformed_template_raises_clean_value_error(self) -> None:
        with self.assertRaises(ValueError):
            parse_ass_template("[Script Info]\nTitle: Broken\n")


class ConcurrentProbeTests(unittest.TestCase):
    def test_inspect_environment_runs_concurrently_and_isolates_probe_errors(self) -> None:
        from subtitle_translation.gui import config_api

        partials: list[dict] = []
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            (tmp_path / ".env").write_text("ASR_ENGINE=parakeet\nMFA_ENABLED=1\n", encoding="utf-8")
            with (
                mock.patch.object(
                    config_api,
                    "_probe_binary_version",
                    return_value={"ok": True, "path": "bin", "version": "1.0", "detail": None},
                ),
                mock.patch("subtitle_translation.parakeet_asr.probe_parakeet_runtime", side_effect=RuntimeError("boom")),
            ):
                res = config_api.inspect_environment(tmp_path, tmp_path, on_partial=lambda d: partials.append(d))
                self.assertGreaterEqual(len(partials), 3)
                self.assertFalse(res["parakeet"]["ok"])
                self.assertIn("boom", str(res["parakeet"]["detail"]))
                self.assertTrue(res["tools"]["ffmpeg"]["ok"])


if __name__ == "__main__":
    unittest.main()
