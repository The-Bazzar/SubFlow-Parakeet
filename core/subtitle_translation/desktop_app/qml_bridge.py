"""Python <-> Qt Quick (QML Direct3D 11) reactive bridge, Win11 DWM caption tinting & native dialogs."""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import shutil
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QFontDatabase, QGuiApplication
from PySide6.QtWidgets import QApplication, QColorDialog, QFileDialog

from .. import __version__
from ..gui import config_api, tool_updater, workspace_api
from ..gui.jobs import preview_stage_plan
from ..gui.progress_tracker import format_duration_short, stage_label
from ..hardware import detect_hardware_profile
from ..model_context import persist_limit
from .ass_style_parser import (
    ASS_STYLE_PRESETS,
    AssTemplateDocument,
    apply_preset_to_document,
    ass_color_to_rgba,
    parse_ass_template,
    rgba_to_ass_color,
    serialize_ass_template,
)
from .maintenance import (
    collect_app_info,
    export_diagnostics_bundle,
    reset_ui_settings,
)
from .qml_models import QmlJobListModel, QmlProjectListModel, QmlSubtitleListModel
from .rich_preview import artifact_preview_kind, render_artifact_html
from .settings import (
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_WIDTH,
    MAX_UI_ZOOM,
    MIN_UI_ZOOM,
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_WIDTH,
    UI_ZOOM_STEPS,
    choose_default_window_size,
    clamp_ui_zoom,
    compute_window_placement,
    desktop_config_dir,
    select_screen_rect,
)
from .state import AppController
from .theme import (
    ACCENT_PRESETS,
    ThemePalette,
    generate_m3_tokens,
    normalize_theme_mode,
    normalize_theme_name,
    resolve_seed_color,
)
from .widgets import format_seconds, launch_mpv_preview, run_in_background
from .win_taskbar import WinTaskbarProgress, resolve_taskbar_state

logger = logging.getLogger(__name__)


LOG_LEVEL_ORDER = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}

STAGE_LABELS: dict[str, str] = {
    "download": "下载",
    "prepare": "稳轴转码",
    "whisper": "语音识别",
    "transcribe": "语音识别",
    "scene_detection": "场景检测",
    "glossary": "词表",
    "glossary/source_review": "词表+审阅",
    "translate": "翻译断句",
    "harness": "AI Harness",
    "mfa": "MFA 对轴",
    "existing_ass": "已有字幕",
    "postprocess": "导出",
    "burn": "字幕硬压",
}


def _hex_to_colorref(hex_color: str) -> int:
    clean = hex_color.strip().lstrip("#")
    if len(clean) != 6:
        return 0x00161311
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    return (b << 16) | (g << 8) | r


def apply_win11_dwm_caption(window_id: int, is_dark: bool, caption_hex: str, text_hex: str) -> None:
    """Tint native Windows 11 title bar to seamlessly match M3 surface (zero frameless drag/resize bugs)."""
    if os.name != "nt" or not window_id:
        return
    try:
        dwm = ctypes.windll.dwmapi
        dark_val = ctypes.c_int(1 if is_dark else 0)
        dwm.DwmSetWindowAttribute(int(window_id), 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
        cap_val = ctypes.c_uint32(_hex_to_colorref(caption_hex))
        dwm.DwmSetWindowAttribute(int(window_id), 35, ctypes.byref(cap_val), ctypes.sizeof(cap_val))
        txt_val = ctypes.c_uint32(_hex_to_colorref(text_hex))
        dwm.DwmSetWindowAttribute(int(window_id), 36, ctypes.byref(txt_val), ctypes.sizeof(txt_val))
    except (OSError, AttributeError, ValueError, TypeError) as exc:
        logger.debug("Win11 DWM caption tint skipped: %s", exc)


_API_PROVIDER_LABELS: dict[str, str] = {
    "gemini": "Google Gemini",
    "deepseek": "DeepSeek",
    "openai": "OpenAI",
    "openrouter": "OpenRouter",
    "llama": "Ollama (本地)",
}


def _harness_help_meta(engine_key: str, *, cli_path: str = "") -> dict[str, Any]:
    """Return install / login / docs guidance metadata for the selected translation engine."""
    key = (engine_key or "harness:antigravity").strip().lower()
    if key == "harness:codex":
        return {
            "provider": "codex",
            "title": "OpenAI Codex CLI (codex)",
            "installCmd": "npm install -g @openai/codex",
            "loginCmd": "codex login",
            "docsUrl": "https://github.com/openai/codex",
            "docsLabel": "GitHub 官方页",
            "canOneClickInstall": True,
            "envKey": "CODEX_PATH",
            "cliPath": cli_path,
            "hint": "基于 Node.js (npm) 全局安装；装完后在终端执行 codex login 登录，或在 .env 填写 OPENAI_API_KEY。",
        }
    if key == "harness:deepseek":
        return {
            "provider": "deepseek",
            "title": "DeepSeek Harness CLI (dsh)",
            "installCmd": "npm install -g @deepseek-ai/dsh",
            "loginCmd": "",
            "docsUrl": "https://www.npmjs.com/package/@deepseek-ai/dsh",
            "docsLabel": "npm 官网页",
            "canOneClickInstall": True,
            "envKey": "DSH_PATH",
            "cliPath": cli_path,
            "hint": "基于 Node.js (npm) 全局安装；装完后在「高级配置 → 全部 .env」中配置 DEEPSEEK_API_KEY 即可使用。",
        }
    if key == "api":
        return {
            "provider": "api",
            "title": "LLM API 直连（Gemini / DeepSeek / OpenAI 兼容）",
            "installCmd": "",
            "loginCmd": "",
            "docsUrl": "",
            "docsLabel": "",
            "canOneClickInstall": False,
            "envKey": "TRANSLATE_PROVIDER",
            "cliPath": "",
            "hint": "无需安装任何外部 CLI。在 providers.json 配置接口地址与默认模型，并在 .env 填入对应 *_API_KEY 即可直接翻译。",
        }
    return {
        "provider": "antigravity",
        "title": "Google Antigravity CLI (agy)",
        "installCmd": "",
        "loginCmd": "agy login",
        "docsUrl": "https://antigravity.google",
        "docsLabel": "打开官网下载",
        "canOneClickInstall": False,
        "envKey": "AGY_PATH",
        "cliPath": cli_path,
        "hint": "安装 Antigravity 客户端后会自动提供 agy 命令并共享登录态；若未加入 PATH，可在 .env 中手动设置 AGY_PATH。",
    }


def _clean_gpu_name(raw: str | None) -> str:
    if not raw:
        return "未检测到 NVIDIA GPU"
    text = re.sub(r"^GPU\s+\d+:\s*", "", raw.strip())
    text = re.sub(r"\s*\(UUID:[^)]*\)", "", text).strip()
    return text or raw.strip()


def _clean_ffmpeg_ver(raw: str | None) -> str:
    if not raw:
        return "未找到"
    m = re.search(r"ffmpeg version\s+([^\s]+)", raw)
    return f"v{m.group(1).split('-')[0]}" if m else raw.strip()[:28]


def _rgba_to_hex(r: int, g: int, b: int) -> str:
    return f"#{r:02x}{g:02x}{b:02x}"


# Curated locally-installed free-for-commercial-use (免费可商用) UI & Monospace font candidates
FREE_COMMERCIAL_UI_FONTS: list[tuple[str, str]] = [
    ("MiSans", "MiSans（小米官方 · 免费商用 · 推荐）"),
    ("WenYuan Sans SC C", "文源黑体（OFL 开源 · 免费商用）"),
    ("Alibaba PuHuiTi 2.0", "阿里巴巴普惠体 2.0（阿里官方 · 免费商用）"),
    ("Noto Sans SC", "思源黑体 Noto Sans SC（OFL 开源 · 免费商用）"),
    ("LXGW 975 Gothic SC", "霞鹜 975 黑体（OFL 开源 · 免费商用）"),
    ("Sarasa Ji Gothic SC", "更纱圆纪黑体（OFL 开源 · 免费商用）"),
    ("Resource Han Rounded SC", "资源圆体（OFL 开源 · 免费商用）"),
    ("LXGW WenKai", "霞鹜文楷（OFL 开源 · 免费商用）"),
]

FREE_COMMERCIAL_MONO_FONTS: list[tuple[str, str]] = [
    ("JetBrains Maple Mono", "JetBrains Maple Mono（中英等宽 · OFL 免费商用 · 推荐）"),
    ("JetBrains Mono", "JetBrains Mono（OFL 开源 · 免费商用）"),
    ("Cascadia Mono", "Cascadia Mono（微软开源 · OFL 免费商用）"),
    ("LXGW WenKai Mono", "霞鹜文楷等宽（OFL 开源 · 免费商用）"),
    ("DejaVu Sans Mono", "DejaVu Sans Mono（开源 · 免费商用）"),
]


_INSTALLED_FONT_SET_CACHE: set[str] | None = None


def _installed_font_set() -> set[str]:
    global _INSTALLED_FONT_SET_CACHE
    if _INSTALLED_FONT_SET_CACHE is not None:
        return _INSTALLED_FONT_SET_CACHE
    try:
        _INSTALLED_FONT_SET_CACHE = set(QFontDatabase.families())
    except (RuntimeError, OSError) as exc:
        logger.debug("Font family enumeration fallback: %s", exc)
        _INSTALLED_FONT_SET_CACHE = set()
    return _INSTALLED_FONT_SET_CACHE


def resolve_app_font(setting: str, candidates: list[tuple[str, str]], fallback: str) -> str:
    installed = _installed_font_set()
    wanted = (setting or "auto").strip()
    if wanted and wanted.lower() != "auto" and (not installed or wanted in installed):
        return wanted
    for fam, _label in candidates:
        if fam in installed:
            return fam
    return fallback


UI_ZOOM_LABELS: dict[float, str] = {
    0.75: "75% · 超紧凑",
    0.80: "80% · 紧凑",
    0.85: "85% · 稍紧凑",
    0.90: "90% · 稍小",
    0.95: "95% · 微缩",
    1.00: "100% · 标准默认",
    1.05: "105% · 微放大",
    1.10: "110% · 舒适放大",
    1.15: "115% · 清晰放大",
    1.20: "120% · 较大",
    1.25: "125% · 大字护眼",
    1.35: "135% · 超大护眼",
    1.50: "150% · 最大缩放",
}


class ThemeBridge(QObject):
    """Reactive Material Design 3 Tonal Token bridge driving 165Hz GPU ColorAnimations in QML."""

    paletteChanged = Signal()
    fontsChanged = Signal()
    zoomChanged = Signal()
    displayInfoChanged = Signal()

    def __init__(self, controller: AppController, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._controller = controller
        self._mode = normalize_theme_mode(controller.settings.theme)
        self._accent = controller.accent_preset or "google_blue"
        self._resolved = normalize_theme_name(self._mode)
        self._palette: ThemePalette = generate_m3_tokens(self._resolved == "dark", self._accent)
        self._hwnd: int = 0
        self._window: Any = None
        self._ui_font_setting: str = str(getattr(controller.settings, "ui_font", "auto") or "auto")
        self._mono_font_setting: str = str(getattr(controller.settings, "mono_font", "auto") or "auto")
        self._ui_font: str = resolve_app_font(self._ui_font_setting, FREE_COMMERCIAL_UI_FONTS, "Microsoft YaHei UI")
        self._mono_font: str = resolve_app_font(self._mono_font_setting, FREE_COMMERCIAL_MONO_FONTS, "Cascadia Mono")
        self._ui_zoom: float = clamp_ui_zoom(getattr(controller.settings, "ui_zoom", 1.0), 1.0)
        self._screen_dpr: float = 1.0
        self._display_summary: str = ""
        self._refresh_display_info()

    def attach_hwnd(self, hwnd: int) -> None:
        self._hwnd = int(hwnd)
        self._sync_dwm()

    def attach_window(self, window: Any) -> None:
        self._window = window
        try:
            self.attach_hwnd(int(window.winId()))
        except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
            logger.debug("Window HWND attach skipped: %s", exc)
        self._refresh_display_info()

    def _refresh_display_info(self) -> None:
        screen = None
        if self._window is not None and hasattr(self._window, "screen"):
            try:
                screen = self._window.screen()
            except (AttributeError, RuntimeError) as exc:
                logger.debug("Screen lookup fallback: %s", exc)
                screen = None
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            new_dpr = 1.0
            new_summary = "未检测到显示器信息"
        else:
            dpr = max(0.5, float(screen.devicePixelRatio() or 1.0))
            geo = screen.geometry()
            avail = screen.availableGeometry()
            phys_w = int(round(geo.width() * dpr))
            phys_h = int(round(geo.height() * dpr))
            hz = int(round(float(screen.refreshRate() or 0.0)))
            dpi_pct = int(round(dpr * 100))
            hz_part = f" · {hz} Hz" if hz > 0 else ""
            new_dpr = round(dpr, 3)
            new_summary = f"{phys_w}×{phys_h} · 系统缩放 {dpi_pct}% · 可用逻辑 {avail.width()}×{avail.height()}{hz_part}"
        if new_dpr != self._screen_dpr or new_summary != self._display_summary:
            self._screen_dpr = new_dpr
            self._display_summary = new_summary
            self.displayInfoChanged.emit()

    @Slot()
    def syncWindowDisplay(self) -> None:  # noqa: N802
        """Re-sync Win11 DWM caption and live monitor DPI telemetry after moving between screens."""
        self._sync_dwm()
        self._refresh_display_info()

    def _sync_dwm(self) -> None:
        if self._hwnd:
            apply_win11_dwm_caption(self._hwnd, self._palette.is_dark, self._palette.surface, self._palette.on_surface)

    def _apply_zoom(self, value: float, *, announce: bool = False) -> int:
        target = clamp_ui_zoom(value, self._ui_zoom)
        changed = abs(target - self._ui_zoom) > 1e-4
        self._ui_zoom = target
        self._controller.settings.ui_zoom = target
        if changed:
            self._controller.save_prefs()
            self.zoomChanged.emit()
        pct = int(round(self._ui_zoom * 100))
        if announce and changed:
            self._controller.toast_requested.emit(f"界面缩放已设为 {pct}%", "ok")
        return pct

    @Slot(float, result=int)
    def setUiZoom(self, val: float) -> int:  # noqa: N802
        return self._apply_zoom(val, announce=False)

    @Slot(str, result=int)
    def setUiZoomFromStr(self, raw: str) -> int:  # noqa: N802
        return self._apply_zoom(clamp_ui_zoom(raw, self._ui_zoom), announce=True)

    @Slot(result=int)
    def zoomIn(self) -> int:  # noqa: N802
        for step in UI_ZOOM_STEPS:
            if step > self._ui_zoom + 1e-4:
                return self._apply_zoom(step, announce=False)
        return int(round(self._ui_zoom * 100))

    @Slot(result=int)
    def zoomOut(self) -> int:  # noqa: N802
        for step in reversed(UI_ZOOM_STEPS):
            if step < self._ui_zoom - 1e-4:
                return self._apply_zoom(step, announce=False)
        return int(round(self._ui_zoom * 100))

    @Slot(result=int)
    def resetZoom(self) -> int:  # noqa: N802
        return self._apply_zoom(1.0, announce=False)

    @Property(float, notify=zoomChanged)
    def uiZoom(self) -> float:  # noqa: N802
        return self._ui_zoom

    @Property(int, notify=zoomChanged)
    def uiZoomPercent(self) -> int:  # noqa: N802
        return int(round(self._ui_zoom * 100))

    @Property(str, notify=zoomChanged)
    def uiZoomSetting(self) -> str:  # noqa: N802
        return f"{self._ui_zoom:.2f}"

    @Property(bool, notify=zoomChanged)
    def canZoomIn(self) -> bool:  # noqa: N802
        return self._ui_zoom < MAX_UI_ZOOM - 1e-4

    @Property(bool, notify=zoomChanged)
    def canZoomOut(self) -> bool:  # noqa: N802
        return self._ui_zoom > MIN_UI_ZOOM + 1e-4

    @Property("QVariantList", constant=True)
    def uiZoomChoices(self) -> list[dict[str, str]]:  # noqa: N802
        return [
            {"value": f"{step:.2f}", "label": UI_ZOOM_LABELS.get(step, f"{int(round(step * 100))}%")}
            for step in UI_ZOOM_STEPS
        ]

    @Property(float, notify=displayInfoChanged)
    def screenDpr(self) -> float:  # noqa: N802
        return self._screen_dpr

    @Property(str, notify=displayInfoChanged)
    def displaySummary(self) -> str:  # noqa: N802
        return self._display_summary

    @Slot(str, str)
    def applyAppearance(self, mode: str, accent: str) -> None:  # noqa: N802
        self._mode = normalize_theme_mode(mode)
        self._accent = accent or "google_blue"
        self._resolved = normalize_theme_name(self._mode)
        self._palette = generate_m3_tokens(self._resolved == "dark", self._accent)
        self._controller.settings.theme = self._mode
        self._controller.settings.accent_preset = self._accent
        self._controller.save_prefs()
        self._sync_dwm()
        self.paletteChanged.emit()

    @Slot()
    def cycleTheme(self) -> None:  # noqa: N802
        nxt = {"auto": "light", "light": "dark", "dark": "auto"}.get(self._mode, "auto")
        self.applyAppearance(nxt, self._accent)

    def refresh_system_theme(self) -> None:
        if self._mode == "auto":
            new_resolved = normalize_theme_name("auto")
            if new_resolved != self._resolved:
                self._resolved = new_resolved
                self._palette = generate_m3_tokens(self._resolved == "dark", self._accent)
                self._sync_dwm()
                self.paletteChanged.emit()

    @Slot(str, str)
    def applyFonts(self, ui_font: str, mono_font: str) -> None:  # noqa: N802
        self._ui_font_setting = (ui_font or "auto").strip() or "auto"
        self._mono_font_setting = (mono_font or "auto").strip() or "auto"
        self._ui_font = resolve_app_font(self._ui_font_setting, FREE_COMMERCIAL_UI_FONTS, "Microsoft YaHei UI")
        self._mono_font = resolve_app_font(self._mono_font_setting, FREE_COMMERCIAL_MONO_FONTS, "Cascadia Mono")
        self._controller.settings.ui_font = self._ui_font_setting
        self._controller.settings.mono_font = self._mono_font_setting
        self._controller.save_prefs()
        app = QApplication.instance()
        if app is not None:
            from PySide6.QtGui import QFont

            app.setFont(QFont(self._ui_font, 10))
        self.fontsChanged.emit()
        self._controller.toast_requested.emit(f"字体已切换：{self._ui_font} / {self._mono_font}", "ok")

    @Property(str, notify=fontsChanged)
    def uiFont(self) -> str:  # noqa: N802
        return self._ui_font

    @Property(str, notify=fontsChanged)
    def monoFont(self) -> str:  # noqa: N802
        return self._mono_font

    @Property(str, notify=fontsChanged)
    def uiFontSetting(self) -> str:  # noqa: N802
        return self._ui_font_setting

    @Property(str, notify=fontsChanged)
    def monoFontSetting(self) -> str:  # noqa: N802
        return self._mono_font_setting

    @Property(bool, constant=True)
    def useFluentIcons(self) -> bool:  # noqa: N802
        if os.name != "nt":
            return False
        installed = _installed_font_set()
        return (not installed) or ("Segoe Fluent Icons" in installed)

    @Property("QVariantList", constant=True)
    def uiFontChoices(self) -> list[dict[str, str]]:  # noqa: N802
        installed = _installed_font_set()
        auto_resolved = resolve_app_font("auto", FREE_COMMERCIAL_UI_FONTS, "Microsoft YaHei UI")
        out: list[dict[str, str]] = [{"value": "auto", "label": f"自动优选（{auto_resolved}）"}]
        for fam, label in FREE_COMMERCIAL_UI_FONTS:
            if not installed or fam in installed:
                out.append({"value": fam, "label": label})
        return out

    @Property("QVariantList", constant=True)
    def monoFontChoices(self) -> list[dict[str, str]]:  # noqa: N802
        installed = _installed_font_set()
        auto_resolved = resolve_app_font("auto", FREE_COMMERCIAL_MONO_FONTS, "Cascadia Mono")
        out: list[dict[str, str]] = [{"value": "auto", "label": f"自动优选（{auto_resolved}）"}]
        for fam, label in FREE_COMMERCIAL_MONO_FONTS:
            if not installed or fam in installed:
                out.append({"value": fam, "label": label})
        return out

    @Property(bool, notify=paletteChanged)
    def isDark(self) -> bool:  # noqa: N802
        return self._palette.is_dark

    @Property(str, notify=paletteChanged)
    def themeMode(self) -> str:  # noqa: N802
        return self._mode

    @Property(str, notify=paletteChanged)
    def themeNavLabel(self) -> str:  # noqa: N802
        if self._mode == "auto":
            return "跟随系统"
        return "浅色外观" if not self._palette.is_dark else "深色外观"

    @Property(str, notify=paletteChanged)
    def accentPreset(self) -> str:  # noqa: N802
        return self._accent

    @Property("QVariantList", constant=True)
    def accentPresets(self) -> list[dict[str, str]]:  # noqa: N802
        return [
            {"key": k, "label": lbl, "hex": resolve_seed_color(k) if k == "system" else hx}
            for k, (lbl, hx) in ACCENT_PRESETS.items()
        ]

    @Property(str, notify=paletteChanged)
    def surface(self) -> str:
        return self._palette.surface

    @Property(str, notify=paletteChanged)
    def surfaceLow(self) -> str:  # noqa: N802
        return self._palette.surface_container_low

    @Property(str, notify=paletteChanged)
    def surfaceContainer(self) -> str:  # noqa: N802
        return self._palette.surface_container

    @Property(str, notify=paletteChanged)
    def surfaceHigh(self) -> str:  # noqa: N802
        return self._palette.surface_container_high

    @Property(str, notify=paletteChanged)
    def surfaceHighest(self) -> str:  # noqa: N802
        return self._palette.surface_container_highest

    @Property(str, notify=paletteChanged)
    def primary(self) -> str:
        return self._palette.primary

    @Property(str, notify=paletteChanged)
    def onPrimary(self) -> str:  # noqa: N802
        return self._palette.on_primary

    @Property(str, notify=paletteChanged)
    def primaryContainer(self) -> str:  # noqa: N802
        return self._palette.primary_container

    @Property(str, notify=paletteChanged)
    def onPrimaryContainer(self) -> str:  # noqa: N802
        return self._palette.on_primary_container

    @Property(str, notify=paletteChanged)
    def secondaryContainer(self) -> str:  # noqa: N802
        return self._palette.secondary_container

    @Property(str, notify=paletteChanged)
    def onSecondaryContainer(self) -> str:  # noqa: N802
        return self._palette.on_secondary_container

    @Property(str, notify=paletteChanged)
    def onSurface(self) -> str:  # noqa: N802
        return self._palette.on_surface

    @Property(str, notify=paletteChanged)
    def onSurfaceVariant(self) -> str:  # noqa: N802
        return self._palette.on_surface_variant

    @Property(str, notify=paletteChanged)
    def outline(self) -> str:
        return self._palette.outline

    @Property(str, notify=paletteChanged)
    def outlineVariant(self) -> str:  # noqa: N802
        return self._palette.outline_variant

    @Property(str, notify=paletteChanged)
    def ok(self) -> str:
        return self._palette.ok

    @Property(str, notify=paletteChanged)
    def okContainer(self) -> str:  # noqa: N802
        return self._palette.ok_container

    @Property(str, notify=paletteChanged)
    def warn(self) -> str:
        return self._palette.warn

    @Property(str, notify=paletteChanged)
    def warnContainer(self) -> str:  # noqa: N802
        return self._palette.warn_container

    @Property(str, notify=paletteChanged)
    def danger(self) -> str:
        return self._palette.danger

    @Property(str, notify=paletteChanged)
    def dangerContainer(self) -> str:  # noqa: N802
        return self._palette.danger_container

    @Property(str, notify=paletteChanged)
    def consoleBg(self) -> str:  # noqa: N802
        return self._palette.console_bg

    @Property(str, notify=paletteChanged)
    def consoleFg(self) -> str:  # noqa: N802
        return self._palette.console_fg


class _ToolWorkerSignals(QObject):
    progress = Signal(int, str)
    log_line = Signal(str)
    finished = Signal(dict)
    failed = Signal(str)


class WorkbenchBridge(QObject):
    """Unified ViewModel connecting AppController, models, and all 4 QML pages."""

    toastEmitted = Signal(str, str)  # message, tone
    navigateRequested = Signal(int)  # tab index 0..3
    navigateSettingsSection = Signal(str)  # env | download | appearance | common | styles | advanced
    quitRequested = Signal()
    dropHandled = Signal(str, str)  # targetKind (primary|batch|json|ass), textValue
    windowResetRequested = Signal("QVariantMap")  # initialWindowRect payload after UI reset

    dirsChanged = Signal()
    prefsChanged = Signal()
    queueStateChanged = Signal()
    jobProgressChanged = Signal()
    healthChanged = Signal()
    stagePreviewChanged = Signal()
    logsChanged = Signal()
    monitorStateChanged = Signal()
    artifactStateChanged = Signal()
    assStateChanged = Signal()
    toolsStateChanged = Signal()
    proxyTestChanged = Signal()
    buildInfoChanged = Signal()
    cliInstallChanged = Signal()
    apiModelsChanged = Signal()

    def __init__(self, controller: AppController, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.job_model = QmlJobListModel(self)
        self.project_model = QmlProjectListModel(self)
        self.subtitle_model = QmlSubtitleListModel(self)
        self.subtitle_model.emptyEditRejected.connect(lambda: self.toastEmitted.emit("目标译文不能为空，已还原", "warn"))
        self.subtitle_model.statsChanged.connect(self._on_subtitle_stats_changed)

        self._preview_seq = 0
        self._stage_pills: list[dict[str, Any]] = []
        self._stage_error = ""
        self._engine_summary = "正在探测引擎状态…"
        self._health_loading = False
        self._projects_loading = False
        self._health_info: dict[str, Any] = self._default_health_info()

        self._selected_log_job_id = ""
        self._log_min_level = "ALL"
        self._log_keyword = ""
        self._log_entries_by_job: dict[str, list[dict[str, Any]]] = {}
        self._pending_log_batch: list[dict[str, Any]] = []
        self._log_text = ""

        self._current_project: dict[str, Any] | None = None
        self._current_doc: dict[str, Any] | None = None
        self._subtitle_doc_cache: dict[str, tuple[int, int, dict[str, Any]]] = {}
        self._current_sub_file = ""
        self._sub_files: list[dict[str, str]] = []
        self._artifacts: list[dict[str, Any]] = []
        self._artifact_view_active: bool = False
        self._current_artifact_name = ""
        self._current_artifact_content = ""
        self._current_artifact_sha: str | None = None
        self._current_artifact_path: Path | None = None
        self._current_artifact_writable: bool = True
        self._pending_monitor_path: str | None = None

        self._ass_doc: AssTemplateDocument | None = None
        self._ass_edit_target = "__bilingual__"
        self._ass_revision = 0
        self._ass_fonts: list[str] = []

        self._managed_tools: list[dict[str, Any]] = []
        self._tools_checking = False
        self._app_build_info: dict[str, Any] | None = None
        self._hardware_summary: str | None = None
        self._build_info_loading = False
        self._cli_installing = False
        self._cli_install_status = ""
        self._api_models_loading = False
        self._api_models_provider = ""
        self._api_models_list: list[dict[str, Any]] = []
        self._api_models_source = ""
        self._api_models_source_label = ""
        self._api_models_detail = ""
        self._api_models_seq = 0
        self._onboarding_status: dict[str, Any] = {
            "needsSetup": False,
            "missingAsr": False,
            "missingSemantic": False,
            "missingTools": False,
            "summary": "",
        }
        self._tool_updating_id = ""
        self._tool_update_progress = 0
        self._tool_update_status = ""
        self._tool_update_log = ""
        self._ytdlp_channel = "stable"
        self._check_updates_on_startup = False
        self._github_token_set = False
        self._proxy_testing = False
        self._proxy_test_result: dict[str, Any] = {}
        self._sync_tool_prefs_from_env()

        self._active_job_summary = "空闲就绪"
        self._active_title_prefix = ""
        self._active_overall_percent = 0
        self._window_active = True
        self._last_failed_unseen = False
        self._taskbar = WinTaskbarProgress()
        self._selected_job_progress: dict[str, Any] = self._empty_job_progress()
        self._progress_req_seq = 0
        self._active_timer = QTimer(self)
        self._active_timer.setInterval(1000)
        self._active_timer.timeout.connect(self._tick_active_job)

        self._log_flush_timer = QTimer(self)
        self._log_flush_timer.setInterval(50)
        self._log_flush_timer.timeout.connect(self._flush_logs)

        self._connect_controller()
        ordered = self._ordered_jobs()
        self.job_model.set_jobs(ordered)
        if ordered:
            self._selected_log_job_id = str(ordered[0].get("id") or "")
            self._load_logs_for_job(self._selected_log_job_id)
            self._refresh_selected_job_progress(self._selected_log_job_id)

        QTimer.singleShot(50, lambda: self.previewStages("single", "", "", "", "", "", "", "{}"))
        QTimer.singleShot(80, self.controller.refresh_health)
        QTimer.singleShot(140, self.controller.refresh_projects)
        if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen":
            QTimer.singleShot(260, self.refreshLocalTools)
            QTimer.singleShot(520, self._ensure_build_info_loaded)
            if self._check_updates_on_startup:
                QTimer.singleShot(1800, lambda: self._run_check_tool_updates(silent=True))

    def _connect_controller(self) -> None:
        c = self.controller
        c.directories_changed.connect(lambda _p, _w: self.dirsChanged.emit())
        c.toast_requested.connect(self.toastEmitted.emit)
        c.health_loading.connect(self._on_health_loading)
        c.health_partial_updated.connect(self._on_health_data)
        c.health_updated.connect(self._on_health_data)
        c.projects_loading.connect(self._on_projects_loading)
        c.projects_updated.connect(self._on_projects_updated)
        c.jobs_snapshot_received.connect(self._on_jobs_snapshot)
        c.queue_updated.connect(self._on_queue_updated)
        c.job_updated.connect(self._on_job_updated)
        c.job_log_received.connect(self._on_job_log)

    def _default_health_info(self) -> dict[str, Any]:
        return {
            "parakeet": {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "Parakeet …", "detail": "正在探测 ASR 运行时…"},
            "mfa": {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "MFA …", "detail": "正在检测 MFA 运行时…"},
            "harness": {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "Harness …", "detail": "正在检查翻译引擎…"},
            "gpu": {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "GPU …", "detail": "正在检测 NVIDIA GPU 与 NVENC…"},
            "tools": {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "工具链 …", "detail": "正在检测 ffmpeg / yt-dlp / mpv…"},
        }

    # ── Reactive Properties ──
    @Property(str, constant=True)
    def appVersion(self) -> str:  # noqa: N802
        return __version__

    def _ensure_build_info_loaded(self) -> None:
        if self._app_build_info is not None or self._build_info_loading:
            return
        self._build_info_loading = True
        pdir = self.controller.project_dir
        wdir = self.controller.workspace_dir

        def _done(info: dict[str, Any]) -> None:
            self._build_info_loading = False
            self._app_build_info = dict(info)
            hw = info.get("hardware") if isinstance(info.get("hardware"), dict) else {}
            self._hardware_summary = str(hw.get("summary") or "未知设备")
            self.buildInfoChanged.emit()

        def _err(_msg: str) -> None:
            self._build_info_loading = False

        run_in_background(
            self,
            lambda: collect_app_info(pdir, wdir),
            on_success=_done,
            on_error=_err,
        )

    @Property("QVariantMap", notify=buildInfoChanged)
    def appBuildInfo(self) -> dict[str, Any]:  # noqa: N802
        if self._app_build_info is None:
            self._ensure_build_info_loaded()
            return {"version": __version__, "build_summary": f"v{__version__}"}
        return dict(self._app_build_info)

    @Property(str, notify=buildInfoChanged)
    def hardwareSummary(self) -> str:  # noqa: N802
        if self._hardware_summary is None:
            self._ensure_build_info_loaded()
            return "正在识别硬件加速与设备画像…"
        return self._hardware_summary

    @Property(bool, notify=cliInstallChanged)
    def cliInstalling(self) -> bool:  # noqa: N802
        return self._cli_installing

    @Property(str, notify=cliInstallChanged)
    def cliInstallStatus(self) -> str:  # noqa: N802
        return self._cli_install_status

    @Property(bool, notify=apiModelsChanged)
    def apiModelsLoading(self) -> bool:  # noqa: N802
        return self._api_models_loading

    @Property("QVariantList", notify=apiModelsChanged)
    def apiModelsList(self) -> list[dict[str, Any]]:  # noqa: N802
        return self._api_models_list

    @Property(str, notify=apiModelsChanged)
    def apiModelsSource(self) -> str:  # noqa: N802
        return self._api_models_source

    @Property(str, notify=apiModelsChanged)
    def apiModelsSourceLabel(self) -> str:  # noqa: N802
        return self._api_models_source_label

    @Property(str, notify=apiModelsChanged)
    def apiModelsDetail(self) -> str:  # noqa: N802
        return self._api_models_detail

    @Property("QVariantMap", notify=healthChanged)
    def onboardingStatus(self) -> dict[str, Any]:  # noqa: N802
        return dict(self._onboarding_status)

    @Slot(str)
    def openSettingsSection(self, sec: str) -> None:  # noqa: N802
        self.navigateSettingsSection.emit(str(sec or "env"))

    @Property(str, notify=queueStateChanged)
    def windowTitle(self) -> str:  # noqa: N802
        return f"{self._active_title_prefix}烤肉工作台  ·  SubFlow Parakeet v{__version__}"

    def attach_window(self, window: Any) -> None:
        try:
            self._taskbar.attach(int(window.winId()))
            self._sync_taskbar()
        except (AttributeError, RuntimeError, TypeError, ValueError) as exc:
            logger.debug("Taskbar HWND attach skipped: %s", exc)

    @Slot(bool)
    def setWindowActive(self, active: bool) -> None:  # noqa: N802
        self._window_active = bool(active)
        if self._window_active and self._last_failed_unseen:
            self._last_failed_unseen = False
            self._sync_taskbar()

    def _sync_taskbar(self) -> None:
        state, pct = resolve_taskbar_state(
            has_active_job=bool(self.controller.active_job_id),
            overall_percent=self._active_overall_percent,
            last_failed_unseen=self._last_failed_unseen,
        )
        self._taskbar.update(state, pct)

    @Property(str, notify=dirsChanged)
    def workspaceDir(self) -> str:  # noqa: N802
        return str(self.controller.workspace_dir)

    @Property(str, notify=dirsChanged)
    def workspaceShortName(self) -> str:  # noqa: N802
        w = str(self.controller.workspace_dir)
        return w if len(w) <= 14 else Path(w).name

    @Property(str, notify=dirsChanged)
    def projectDir(self) -> str:  # noqa: N802
        return str(self.controller.project_dir)

    @Property(bool, notify=prefsChanged)
    def minimizeToTray(self) -> bool:  # noqa: N802
        return bool(self.controller.settings.minimize_to_tray)

    @Property(bool, notify=prefsChanged)
    def autoScrollLogs(self) -> bool:  # noqa: N802
        return bool(self.controller.settings.auto_scroll_logs)

    @Property(int, notify=queueStateChanged)
    def queueBadgeCount(self) -> int:  # noqa: N802
        return (1 if self.controller.active_job_id else 0) + len(self.controller.queued_ids)

    @Property(bool, notify=queueStateChanged)
    def hasActiveJob(self) -> bool:  # noqa: N802
        return bool(self.controller.active_job_id)

    @Property(str, notify=queueStateChanged)
    def activeJobSummary(self) -> str:  # noqa: N802
        return self._active_job_summary

    @Property("QVariantMap", notify=jobProgressChanged)
    def selectedJobProgress(self) -> dict[str, Any]:  # noqa: N802
        return self._selected_job_progress

    @Property(int, notify=monitorStateChanged)
    def dirtyBadgeCount(self) -> int:  # noqa: N802
        return self.subtitle_model.dirtyCount

    @Property(bool, notify=healthChanged)
    def healthLoading(self) -> bool:  # noqa: N802
        return self._health_loading

    @Property(bool, notify=monitorStateChanged)
    def projectsLoading(self) -> bool:  # noqa: N802
        return self._projects_loading

    @Property("QVariantMap", notify=healthChanged)
    def healthInfo(self) -> dict[str, Any]:  # noqa: N802
        return self._health_info

    @Property(str, notify=healthChanged)
    def engineSummary(self) -> str:  # noqa: N802
        return self._engine_summary

    @Property("QVariantList", notify=stagePreviewChanged)
    def stagePills(self) -> list[dict[str, Any]]:  # noqa: N802
        return self._stage_pills

    @Property(str, notify=stagePreviewChanged)
    def stageError(self) -> str:  # noqa: N802
        return self._stage_error

    @Property(str, notify=logsChanged)
    def selectedLogJobId(self) -> str:  # noqa: N802
        return self._selected_log_job_id

    @Property(str, notify=logsChanged)
    def logText(self) -> str:  # noqa: N802
        return self._log_text

    @Property(str, notify=monitorStateChanged)
    def currentProjectTitle(self) -> str:  # noqa: N802
        return str((self._current_project or {}).get("name") or "从左侧选择一个视频项目")

    @Property(str, notify=monitorStateChanged)
    def currentProjectPath(self) -> str:  # noqa: N802
        return str((self._current_project or {}).get("path") or "")

    @Property(str, notify=monitorStateChanged)
    def currentDocStatus(self) -> str:  # noqa: N802
        if not self._current_project:
            return "选择后即可编辑双语字幕、预览视频或查看词表与日志"
        if not self._current_doc:
            return "正在加载字幕或该项目暂无字幕文件"
        mode = "可编辑" if self._current_doc.get("editable") else "只读预览"
        src_l = self._current_doc.get("source_lang") or "en"
        tgt_l = self._current_doc.get("target_lang") or "zh"
        fname = Path(self._current_sub_file).name if self._current_sub_file else ""
        return f"{mode} · {src_l} → {tgt_l} · {fname}"

    @Property(bool, notify=monitorStateChanged)
    def hasCurrentProject(self) -> bool:  # noqa: N802
        return self._current_project is not None

    @Property(bool, notify=monitorStateChanged)
    def currentProjectHasVideo(self) -> bool:  # noqa: N802
        return bool((self._current_project or {}).get("primary_video"))

    @Property(bool, notify=monitorStateChanged)
    def currentProjectHasAss(self) -> bool:  # noqa: N802
        return bool(((self._current_project or {}).get("artifacts") or {}).get("ass_files"))

    @Property(bool, notify=monitorStateChanged)
    def currentProjectHasBeautified(self) -> bool:  # noqa: N802
        return bool((self._current_project or {}).get("primary_beautified"))

    @Property("QVariantList", notify=monitorStateChanged)
    def subFilesList(self) -> list[dict[str, str]]:  # noqa: N802
        return self._sub_files

    @Property(str, notify=monitorStateChanged)
    def currentSubFile(self) -> str:  # noqa: N802
        return self._current_sub_file

    @Property("QVariantList", notify=artifactStateChanged)
    def artifactsList(self) -> list[dict[str, Any]]:  # noqa: N802
        return self._artifacts

    @Property(str, notify=artifactStateChanged)
    def currentArtifactName(self) -> str:  # noqa: N802
        return self._current_artifact_name

    @Property(str, notify=artifactStateChanged)
    def currentArtifactPath(self) -> str:  # noqa: N802
        return str(self._current_artifact_path) if self._current_artifact_path else ""

    @Property(bool, notify=artifactStateChanged)
    def currentArtifactWritable(self) -> bool:  # noqa: N802
        return self._current_artifact_writable

    @Property(str, notify=artifactStateChanged)
    def currentArtifactContent(self) -> str:  # noqa: N802
        return self._current_artifact_content

    @Property(str, notify=artifactStateChanged)
    def currentArtifactKind(self) -> str:  # noqa: N802
        return artifact_preview_kind(self._current_artifact_name)

    @Slot(str, str, "QVariantMap", result=str)
    def renderArtifactPreview(self, text: str, filename: str, palette: dict[str, Any]) -> str:  # noqa: N802
        return render_artifact_html(text or "", filename or self._current_artifact_name, palette or {})

    @Property(int, notify=assStateChanged)
    def assRevision(self) -> int:  # noqa: N802
        return self._ass_revision

    @Property("QVariantMap", notify=assStateChanged)
    def assState(self) -> dict[str, Any]:  # noqa: N802
        return self._build_ass_state_dict()

    @Property(str, notify=assStateChanged)
    def assRawText(self) -> str:  # noqa: N802
        if self._ass_doc is None:
            return ""
        try:
            return serialize_ass_template(self._ass_doc)
        except Exception:
            return ""

    @Property("QVariantList", constant=True)
    def assPresets(self) -> list[dict[str, str]]:  # noqa: N802
        return [{"id": p["id"], "name": p["name"], "desc": p["desc"]} for p in ASS_STYLE_PRESETS]

    @Property("QVariantList", notify=assStateChanged)
    def assFonts(self) -> list[str]:  # noqa: N802
        if not self._ass_fonts:
            preferred = [
                "MiSans",
                "Alibaba PuHuiTi 2.0",
                "Noto Sans SC",
                "WenYuan Sans SC C",
                "WenYuan Serif SC C",
                "Resource Han Rounded SC",
                "LXGW WenKai",
                "LXGW 975 Gothic SC",
                "Sarasa Ji Gothic SC",
                "江城圆体",
                "Noto Serif CJK SC",
                "Noto Sans CJK SC",
                "Source Han Sans SC",
                "Source Han Serif SC",
                "Microsoft YaHei UI",
                "Microsoft YaHei",
                "SimHei",
                "Arial",
                "Segoe UI",
            ]
            installed = _installed_font_set()
            ordered = [f for f in preferred if f in installed]
            rest = sorted(f for f in installed if f not in set(ordered) and not f.startswith("@"))[:120]
            self._ass_fonts = ordered + rest
        return self._ass_fonts

    @Property("QVariantList", notify=toolsStateChanged)
    def managedTools(self) -> list[dict[str, Any]]:  # noqa: N802
        return self._managed_tools

    @Property(bool, notify=toolsStateChanged)
    def toolsChecking(self) -> bool:  # noqa: N802
        return self._tools_checking

    @Property(str, notify=toolsStateChanged)
    def toolUpdatingId(self) -> str:  # noqa: N802
        return self._tool_updating_id

    @Property(int, notify=toolsStateChanged)
    def toolUpdateProgress(self) -> int:  # noqa: N802
        return self._tool_update_progress

    @Property(str, notify=toolsStateChanged)
    def toolUpdateStatus(self) -> str:  # noqa: N802
        return self._tool_update_status

    @Property(str, notify=toolsStateChanged)
    def toolUpdateLog(self) -> str:  # noqa: N802
        return self._tool_update_log

    @Property(int, notify=toolsStateChanged)
    def toolUpdatesCount(self) -> int:  # noqa: N802
        return sum(1 for t in self._managed_tools if t.get("updateAvailable"))

    @Property(str, notify=toolsStateChanged)
    def ytdlpChannel(self) -> str:  # noqa: N802
        return self._ytdlp_channel

    @Property(bool, notify=toolsStateChanged)
    def checkUpdatesOnStartup(self) -> bool:  # noqa: N802
        return self._check_updates_on_startup

    @Property(bool, notify=toolsStateChanged)
    def githubTokenSet(self) -> bool:  # noqa: N802
        return self._github_token_set

    @Property(bool, notify=proxyTestChanged)
    def proxyTesting(self) -> bool:  # noqa: N802
        return self._proxy_testing

    @Property("QVariantMap", notify=proxyTestChanged)
    def proxyTestResult(self) -> dict[str, Any]:  # noqa: N802
        return self._proxy_test_result

    def current_ass_document(self) -> AssTemplateDocument | None:
        return self._ass_doc

    # ── Controller Event Handlers ──
    def _on_subtitle_stats_changed(self) -> None:
        self.monitorStateChanged.emit()

    def _on_health_loading(self, loading: bool) -> None:
        self._health_loading = bool(loading)
        self.healthChanged.emit()

    def _on_health_data(self, health: dict[str, Any]) -> None:
        pk = health.get("parakeet") or {}
        mfa = health.get("mfa") or {}
        harness = health.get("harness") or {}
        gpu = health.get("gpu") or {}
        tools = health.get("tools") or {}
        cookies = health.get("cookies") or {}
        flags = health.get("flags") or {}
        models = health.get("active_models") or {}

        engine = str(flags.get("asr_engine") or pk.get("engine") or "parakeet")
        backend = str(pk.get("backend") or flags.get("parakeet_backend") or "onnx")
        if pk.get("probing"):
            pk_info = {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "Parakeet …", "detail": f"引擎 {engine} ({backend.upper()}) 正在后台探测…"}
        else:
            ok = bool(pk.get("ok"))
            pk_info = {
                "status": "就绪" if ok else "未就绪",
                "tone": "ok" if ok else "warn",
                "dot": "ok" if ok else "warn",
                "short": "Parakeet 就绪" if ok else "Parakeet 未就绪",
                "detail": f"引擎 {engine} ({backend.upper()}) · 模型路由 {pk.get('model_selection') or flags.get('parakeet_model', 'auto')} · 最大切窗 {pk.get('max_chunk_seconds', '-')}s",
            }

        if mfa.get("probing"):
            mfa_info = {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "MFA …", "detail": "正在检测 MFA 运行时…"}
        elif mfa.get("ready"):
            ver = str(mfa.get("version") or "OK")
            mfa_info = {
                "status": f"v{ver}",
                "tone": "ok",
                "dot": "ok",
                "short": f"MFA {ver}",
                "detail": f"模式 {mfa.get('mode') or mfa.get('backend')} · G2P {'已启用' if mfa.get('use_g2p') else '关闭'} · {mfa.get('num_jobs', 1)} 核并行",
            }
        elif not mfa.get("enabled"):
            mfa_info = {"status": "已关闭", "tone": "neutral", "dot": "neutral", "short": "MFA 关", "detail": "当前 MFA_ENABLED=0，使用 ASR 原生词轴"}
        else:
            mfa_info = {"status": "未就绪", "tone": "warn", "dot": "warn", "short": "MFA 未就绪", "detail": str(mfa.get("detail") or "未找到 MFA 运行时")}

        sem = str(harness.get("backend") or "api")
        prov = str(harness.get("provider") or "antigravity")
        if prov == "openai":
            prov = "codex"
        elif prov == "dsh":
            prov = "deepseek"
        cli = harness.get("active_cli") or {}
        tr_m = models.get("translate") or {}
        api_prov = str(tr_m.get("provider") or "")
        api_model = str(tr_m.get("model") or "")
        raw_api_providers = health.get("api_providers") if isinstance(health.get("api_providers"), list) else []
        api_provider_choices: list[dict[str, str]] = []
        active_api_configured = True
        for item in raw_api_providers:
            if not isinstance(item, dict):
                continue
            pname = str(item.get("provider") or "").strip()
            if not pname:
                continue
            pconf = bool(item.get("configured"))
            if pname == api_prov:
                active_api_configured = pconf
            lbl = _API_PROVIDER_LABELS.get(pname.lower(), pname)
            api_provider_choices.append({"value": pname, "label": lbl})
        if api_prov and all(c["value"] != api_prov for c in api_provider_choices):
            api_provider_choices.insert(0, {"value": api_prov, "label": _API_PROVIDER_LABELS.get(api_prov.lower(), api_prov)})
        engine_key = f"harness:{prov}" if sem == "harness" else "api"
        help_meta = _harness_help_meta(engine_key, cli_path=str(cli.get("path") or ""))

        if harness.get("probing"):
            h_info = {
                "status": "探测中",
                "tone": "neutral",
                "dot": "neutral",
                "short": "Harness …",
                "detail": f"模式：{sem} ({prov}) 正在检查 CLI…",
                "backend": sem,
                "provider": prov,
                "engineKey": engine_key,
                "cliOk": False,
                "needsHelp": False,
                "apiProvider": api_prov,
                "apiModel": api_model,
                "apiProviders": api_provider_choices,
                "help": help_meta,
            }
        else:
            cli_ok = bool(cli.get("ok"))
            if sem == "harness":
                h_status = f"{prov.upper()} OK" if cli_ok else "CLI 异常"
                h_tone = "ok" if cli_ok else "danger"
                h_short = f"{prov.upper()} 就绪" if cli_ok else f"{prov.upper()} 异常"
                h_detail = f"模式：harness ({prov}) · CLI {str(cli.get('version') or '可用') if cli_ok else '未安装或不可用'} · API 备选 {api_prov or '-'}/{api_model or '-'}"
                needs_help = not cli_ok
            else:
                h_status = f"{api_prov.upper()} API" if api_prov else "API 模式"
                h_tone = "ok" if (api_prov and active_api_configured) else "warn"
                h_short = f"API · {api_prov}" if api_prov else "API 模式"
                key_hint = "" if (not raw_api_providers or active_api_configured) else "（未检测到 API Key）"
                h_detail = f"模式：LLM API 直连 · 当前 {api_prov or '-'}/{api_model or '-'}{key_hint} · Harness 备选 {prov}"
                needs_help = bool(raw_api_providers and not active_api_configured)
            h_info = {
                "status": h_status,
                "tone": h_tone,
                "dot": h_tone,
                "short": h_short,
                "detail": h_detail,
                "backend": sem,
                "provider": prov,
                "engineKey": engine_key,
                "cliOk": cli_ok,
                "needsHelp": needs_help,
                "apiProvider": api_prov,
                "apiModel": api_model,
                "apiProviders": api_provider_choices,
                "help": help_meta,
            }

        gpu_name = _clean_gpu_name(gpu.get("version"))
        nvenc = "支持 HEVC NVENC" if gpu.get("hevc_nvenc") else "CPU 编码回退"
        if gpu.get("detail") == "探测中…":
            g_info = {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "GPU …", "detail": "正在检测 NVIDIA GPU 与 NVENC…"}
        else:
            g_info = {
                "status": "NVENC" if gpu.get("hevc_nvenc") else ("GPU OK" if gpu.get("ok") else "CPU"),
                "tone": "ok" if gpu.get("ok") else "warn",
                "dot": "ok" if gpu.get("ok") else "warn",
                "short": "NVENC" if gpu.get("hevc_nvenc") else ("GPU OK" if gpu.get("ok") else "CPU"),
                "detail": f"{gpu_name} · {nvenc}",
            }

        ff_info = tools.get("ffmpeg") or {}
        if ff_info.get("detail") == "探测中…":
            t_info = {"status": "探测中", "tone": "neutral", "dot": "neutral", "short": "工具 …", "detail": "正在检测外部命令行工具…"}
        else:
            ff = _clean_ffmpeg_ver(ff_info.get("version"))
            yt = str((tools.get("yt_dlp") or {}).get("version") or "未找到")
            mpv = "已安装" if (tools.get("mpv") or {}).get("ok") else "未安装"
            ck = f"cookies.txt ({cookies.get('entries', 0)} 条)" if cookies.get("exists") else "无 cookies"
            all_core = bool(ff_info.get("ok") and (tools.get("yt_dlp") or {}).get("ok"))
            t_info = {
                "status": "就绪" if all_core else "缺工具",
                "tone": "ok" if all_core else "warn",
                "dot": "ok" if all_core else "warn",
                "short": "工具就绪" if all_core else "缺工具",
                "detail": f"ffmpeg {ff} · yt-dlp {yt} · mpv {mpv} · {ck}",
            }

        self._health_info = {"parakeet": pk_info, "mfa": mfa_info, "harness": h_info, "gpu": g_info, "tools": t_info}
        burn_txt = "仅出字幕" if flags.get("skip_burn") else "自动硬压"
        sem_txt = prov.upper() if sem == "harness" else "API"
        self._engine_summary = f"引擎：{engine.upper()} {backend.upper()}  ·  {sem_txt}  ·  {mfa_info['short']}  ·  {burn_txt}"

        # Compute first-run onboarding guard only after probing completes
        still_probing = bool(pk.get("probing") or harness.get("probing") or ff_info.get("detail") == "探测中…")
        if not still_probing:
            missing_asr = (engine in {"parakeet", "auto"}) and not bool(pk.get("ok"))
            missing_tools = not bool(ff_info.get("ok"))
            missing_sem = (sem == "harness" and not bool(cli.get("ok"))) or (
                sem != "harness" and not bool(tr_m.get("configured", True))
            )
            missing_items: list[str] = []
            if missing_tools:
                missing_items.append("FFmpeg")
            if missing_asr:
                missing_items.append("语音识别引擎 (Parakeet)")
            if missing_sem:
                missing_items.append("翻译引擎" if sem != "harness" else f"AI Harness ({prov})")
            self._onboarding_status = {
                "needsSetup": len(missing_items) > 0,
                "missingAsr": missing_asr,
                "missingSemantic": missing_sem,
                "missingTools": missing_tools,
                "summary": "尚未完成初始化：" + " · ".join(missing_items) if missing_items else "",
            }
        self.healthChanged.emit()
        if (
            sem == "api"
            and api_prov
            and not harness.get("probing")
            and os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen"
            and self._api_models_provider != api_prov
            and not self._api_models_loading
        ):
            self.refreshProviderModels(api_prov, False)

    def _on_projects_loading(self, loading: bool) -> None:
        self._projects_loading = bool(loading)
        self.monitorStateChanged.emit()

    def _on_projects_updated(self, result: dict[str, Any]) -> None:
        projects = list(result.get("projects") or [])
        self.project_model.set_projects(projects)
        self.monitorStateChanged.emit()
        if self._pending_monitor_path:
            target = self._pending_monitor_path
            self._pending_monitor_path = None
            self.selectProject(target)
        elif self._current_project is None and projects:
            self.selectProject(str(projects[0].get("path") or ""))

    def _ordered_jobs(self) -> list[dict[str, Any]]:
        return [
            self.controller.jobs_by_id[jid]
            for jid in self.controller.job_order
            if jid in self.controller.jobs_by_id
        ]

    def _empty_job_progress(self) -> dict[str, Any]:
        return {
            "hasData": False,
            "jobId": "",
            "jobStatus": "",
            "jobSummary": "",
            "overallPercent": 0,
            "currentStage": "",
            "currentLabel": "",
            "currentPercent": 0,
            "currentDetail": "",
            "elapsedLabel": "",
            "completedStages": 0,
            "totalStages": 0,
            "stages": [],
        }

    def _job_elapsed_mmss(self, job: dict[str, Any]) -> str:
        started = str(job.get("started_at") or "")
        if not started:
            return ""
        try:
            t0 = datetime.fromisoformat(started)
            finished = str(job.get("finished_at") or "")
            t1 = datetime.fromisoformat(finished) if finished else datetime.now(t0.tzinfo)
            sec = max(0, int((t1 - t0).total_seconds()))
            h, rem = divmod(sec, 3600)
            m, s = divmod(rem, 60)
            return f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"
        except ValueError:
            return ""

    def _build_progress_view(self, job: dict[str, Any], prog: dict[str, Any]) -> dict[str, Any]:
        status = str(job.get("status") or "")
        stages_view: list[dict[str, Any]] = []
        for s in prog.get("stages") or []:
            el = s.get("elapsed_sec")
            stages_view.append({
                "key": str(s.get("key") or ""),
                "label": str(s.get("label") or stage_label(str(s.get("key") or ""))),
                "status": str(s.get("status") or "pending"),
                "percent": int(s.get("percent") or 0),
                "detail": str(s.get("detail") or ""),
                "elapsedLabel": str(s.get("elapsed_label") or format_duration_short(el)),
            })
        return {
            "hasData": len(stages_view) > 0,
            "jobId": str(job.get("id") or ""),
            "jobStatus": status,
            "jobSummary": str(job.get("summary") or job.get("id") or ""),
            "overallPercent": int(prog.get("overall_percent") or (100 if status == "succeeded" else 0)),
            "currentStage": str(prog.get("current_stage") or ""),
            "currentLabel": str(prog.get("current_label") or stage_label(str(job.get("stage") or status))),
            "currentPercent": int(prog.get("current_percent") or 0),
            "currentDetail": str(prog.get("current_detail") or ""),
            "elapsedLabel": self._job_elapsed_mmss(job),
            "completedStages": int(prog.get("completed_stages") or 0),
            "totalStages": int(prog.get("total_stages") or len(stages_view)),
            "stages": stages_view,
        }

    def _refresh_selected_job_progress(self, job_id: str | None = None) -> None:
        target_id = job_id or self._selected_log_job_id or self.controller.active_job_id or ""
        if not target_id or target_id not in self.controller.jobs_by_id:
            if self._selected_job_progress.get("hasData"):
                self._selected_job_progress = self._empty_job_progress()
                self.jobProgressChanged.emit()
            return
        job = self.controller.jobs_by_id[target_id]
        prog = job.get("progress")
        if isinstance(prog, dict) and prog.get("stages"):
            self._selected_job_progress = self._build_progress_view(job, prog)
            self.jobProgressChanged.emit()
            return

        # Reconstruct historical job progress from disk log in background without stalling UI
        self._progress_req_seq += 1
        seq = self._progress_req_seq

        def _done(rebuilt: dict[str, Any] | None) -> None:
            if seq != self._progress_req_seq or target_id != (self._selected_log_job_id or self.controller.active_job_id):
                return
            cur_job = self.controller.jobs_by_id.get(target_id)
            if rebuilt and cur_job is not None:
                cur_job["progress"] = rebuilt
                self._selected_job_progress = self._build_progress_view(cur_job, rebuilt)
            else:
                self._selected_job_progress = self._empty_job_progress()
            self.jobProgressChanged.emit()

        run_in_background(
            self,
            lambda: self.controller.job_manager.get_job_progress(target_id),
            on_success=_done,
            on_error=lambda _err: None,
        )

    def _on_jobs_snapshot(self, _snap: dict[str, Any]) -> None:
        self.job_model.set_jobs(self._ordered_jobs())
        self._update_active_job_label()
        self._refresh_selected_job_progress()
        self.queueStateChanged.emit()

    def _on_queue_updated(self, _payload: dict[str, Any]) -> None:
        self.job_model.set_jobs(self._ordered_jobs())
        if self.controller.active_job_id and not self._selected_log_job_id:
            self._selected_log_job_id = self.controller.active_job_id
        self._update_active_job_label()
        self._refresh_selected_job_progress()
        self.queueStateChanged.emit()

    def _on_job_updated(self, job: dict[str, Any]) -> None:
        self.job_model.upsert_job(job)
        st = str(job.get("status") or "")
        if st == "succeeded":
            self.controller.refresh_projects()
        elif st == "failed" and not self._window_active:
            self._last_failed_unseen = True
        jid = str(job.get("id") or "")
        if jid and (jid == self._selected_log_job_id or jid == self.controller.active_job_id):
            if jid == self.controller.active_job_id and not self._selected_log_job_id:
                self._selected_log_job_id = jid
            self._refresh_selected_job_progress(jid)
        self._update_active_job_label()
        self.queueStateChanged.emit()

    def _on_job_log(self, job_id: str, entry: dict[str, Any]) -> None:
        buf = self._log_entries_by_job.setdefault(job_id, [])
        buf.append(entry)
        if len(buf) > 4000:
            del buf[:-3500]
        if job_id == self._selected_log_job_id:
            self._pending_log_batch.append(entry)
            if not self._log_flush_timer.isActive():
                self._log_flush_timer.start()

    def _update_active_job_label(self) -> None:
        aid = self.controller.active_job_id
        if aid and aid in self.controller.jobs_by_id:
            self._last_failed_unseen = False
            if not self._active_timer.isActive():
                self._active_timer.start()
            self._tick_active_job()
        else:
            if self._active_timer.isActive():
                self._active_timer.stop()
            qlen = len(self.controller.queued_ids)
            self._active_job_summary = f"排队 {qlen} 个任务" if qlen else "空闲就绪"
            self._active_title_prefix = ""
            self._active_overall_percent = 0
            self._sync_taskbar()
            self.queueStateChanged.emit()

    def _tick_active_job(self) -> None:
        aid = self.controller.active_job_id
        job = self.controller.jobs_by_id.get(aid) if aid else None
        if not job:
            return
        mmss = self._job_elapsed_mmss(job)
        elapsed = f" · {mmss}" if mmss else ""
        live_prog = self.controller.job_manager.get_job_progress(aid)
        if isinstance(live_prog, dict) and live_prog.get("stages"):
            job["progress"] = live_prog
            cur_lbl = str(live_prog.get("current_label") or stage_label(str(job.get("stage") or "running")))
            cur_pct = int(live_prog.get("current_percent") or 0)
            overall = int(live_prog.get("overall_percent") or 0)
            pct_part = f" {cur_pct}%" if cur_pct > 0 else ""
            self._active_job_summary = f"运行中：{cur_lbl}{pct_part}（总 {overall}%）{elapsed}"
            self._active_overall_percent = overall
            self._active_title_prefix = f"[{overall}% · {cur_lbl}] " if overall > 0 else f"[{cur_lbl}] "
            if self._selected_log_job_id == aid:
                self._selected_job_progress = self._build_progress_view(job, live_prog)
                self.jobProgressChanged.emit()
        else:
            stage_lbl = stage_label(str(job.get("stage") or "running"))
            self._active_job_summary = f"运行中：{stage_lbl}{elapsed}"
            self._active_overall_percent = 0
            self._active_title_prefix = f"[{stage_lbl}] "
        self._sync_taskbar()
        self.queueStateChanged.emit()

    # ── Deck Slots ──
    def _build_deck_payload(
        self,
        mode: str,
        primary_input: str,
        batch_urls: str,
        batch_report: str,
        json_path: str,
        ass_path: str,
        src_lang: str,
        tgt_lang: str,
        overrides_json: str,
    ) -> tuple[str, dict[str, Any], dict[str, str]]:
        try:
            raw_ov = json.loads(overrides_json or "{}")
            overrides = {str(k): str(v) for k, v in raw_ov.items() if str(v).strip()}
        except ValueError:
            overrides = {}

        if mode == "batch":
            params: dict[str, Any] = {"urls": batch_urls.strip()}
            if batch_report.strip():
                params["report"] = batch_report.strip()
            if src_lang.strip():
                params["source_lang"] = src_lang.strip()
            if tgt_lang.strip():
                params["target_lang"] = tgt_lang.strip()
            return "batch", params, overrides

        params = {}
        raw = primary_input.strip().strip('"')
        if raw:
            if raw.lower().startswith(("http://", "https://")):
                params["url"] = raw
            else:
                p = Path(raw)
                ext = p.suffix.lower()
                if ext == ".json":
                    params["json"] = raw
                elif ext == ".ass":
                    params["existing_ass"] = raw
                elif ext in workspace_api.VIDEO_EXTS or p.exists():
                    params["video"] = raw
                else:
                    params["url"] = raw
        if json_path.strip():
            params["json"] = json_path.strip()
        if ass_path.strip():
            params["existing_ass"] = ass_path.strip()
        if src_lang.strip():
            params["source_lang"] = src_lang.strip()
        if tgt_lang.strip():
            params["target_lang"] = tgt_lang.strip()
        return "pipeline", params, overrides

    @Slot(str, str, str, str, str, str, str, str)
    def previewStages(
        self,
        mode: str,
        primary_input: str,
        batch_urls: str,
        json_path: str,
        ass_path: str,
        src_lang: str,
        tgt_lang: str,
        overrides_json: str,
    ) -> None:  # noqa: N802
        cmd, params, overrides = self._build_deck_payload(
            mode, primary_input, batch_urls, "", json_path, ass_path, src_lang, tgt_lang, overrides_json
        )
        if cmd == "batch" and not str(params.get("urls") or "").strip():
            params["urls"] = "https://example.com/demo"

        self._preview_seq += 1
        seq = self._preview_seq
        pdir = self.controller.project_dir
        wdir = self.controller.workspace_dir

        def _done(plan: dict[str, Any]) -> None:
            if seq != self._preview_seq:
                return
            stages = list(plan.get("stages") or [cmd])
            self._stage_pills = [
                {"key": st, "label": STAGE_LABELS.get(st, st), "primary": st in {"harness", "mfa", "burn"}}
                for st in stages
            ]
            errs = list(plan.get("errors") or [])
            self._stage_error = ("配置冲突：" + "；".join(errs)) if errs else ""
            self.stagePreviewChanged.emit()

        def _err(msg: str) -> None:
            if seq != self._preview_seq:
                return
            self._stage_error = msg
            self.stagePreviewChanged.emit()

        run_in_background(
            self,
            lambda: preview_stage_plan(pdir, wdir, cmd, params, overrides),
            on_success=_done,
            on_error=_err,
        )

    @Slot(str, str, str, str, str, str, str, str, str, result=bool)
    def submitDeckJob(
        self,
        mode: str,
        primary_input: str,
        batch_urls: str,
        batch_report: str,
        json_path: str,
        ass_path: str,
        src_lang: str,
        tgt_lang: str,
        overrides_json: str,
    ) -> bool:  # noqa: N802
        cmd, params, overrides = self._build_deck_payload(
            mode, primary_input, batch_urls, batch_report, json_path, ass_path, src_lang, tgt_lang, overrides_json
        )
        if cmd == "pipeline" and not any(params.get(k) for k in ("url", "video", "json", "existing_ass")):
            self.toastEmitted.emit("请先粘贴视频链接，或选择本地视频 / JSON / ASS 文件", "warn")
            return False
        if cmd == "batch" and not str(params.get("urls") or "").strip():
            self.toastEmitted.emit("请至少粘贴一行视频链接或文件路径", "warn")
            return False
        try:
            job = self.controller.submit_job(cmd, params, env_overrides=overrides, switch_to_deck=False)
            self.selectLogJob(str(job["id"]))
            return True
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"提交任务失败：{exc}", "danger")
            return False

    @Slot("QVariantList")
    def handleDroppedPaths(self, raw_paths: list[Any]) -> None:  # noqa: N802
        files = []
        for item in raw_paths:
            s = str(item or "").strip()
            if s.startswith("file:///"):
                s = s[8:]
            elif s.startswith("file://"):
                s = s[7:]
            from urllib.parse import unquote

            p = Path(unquote(s))
            if p.is_file():
                files.append(p)
        if not files:
            return
        if len(files) > 1:
            media = [str(f) for f in files if f.suffix.lower() in workspace_api.VIDEO_EXTS]
            if len(media) > 1:
                self.dropHandled.emit("batch", "\n".join(media))
                self.toastEmitted.emit(f"已拖入 {len(media)} 个视频至批量队列", "ok")
                return
        f0 = files[0]
        ext = f0.suffix.lower()
        if ext == ".json":
            self.dropHandled.emit("json", str(f0))
            self.toastEmitted.emit(f"已填入听录 JSON：{f0.name}", "info")
        elif ext == ".ass":
            self.dropHandled.emit("ass", str(f0))
            self.toastEmitted.emit(f"已填入双语 ASS：{f0.name}", "info")
        else:
            self.dropHandled.emit("primary", str(f0))
            self.toastEmitted.emit(f"已拖入本地文件：{f0.name}", "info")

    @Slot(str)
    def selectLogJob(self, job_id: str) -> None:  # noqa: N802
        if not job_id:
            return
        self._selected_log_job_id = job_id
        self._load_logs_for_job(job_id)
        self._refresh_selected_job_progress(job_id)

    def _load_logs_for_job(self, job_id: str) -> None:
        self._pending_log_batch.clear()
        if job_id not in self._log_entries_by_job:
            try:
                data = self.controller.get_job_logs(job_id, offset=0, limit=2000)
                self._log_entries_by_job[job_id] = list(data.get("entries") or [])
            except Exception:
                self._log_entries_by_job[job_id] = []
        self._rebuild_log_text()

    @Slot(str, str)
    def setLogFilter(self, min_level: str, keyword: str) -> None:  # noqa: N802
        self._log_min_level = min_level or "ALL"
        self._log_keyword = (keyword or "").strip().lower()
        self._rebuild_log_text()

    def _entry_passes_filter(self, entry: dict[str, Any]) -> bool:
        if self._log_min_level != "ALL":
            min_ord = LOG_LEVEL_ORDER.get(self._log_min_level, 0)
            lv_ord = LOG_LEVEL_ORDER.get(str(entry.get("level") or "INFO").upper(), 20)
            if lv_ord < min_ord:
                return False
        if self._log_keyword:
            raw = str(entry.get("text") or entry.get("raw") or "").lower()
            if self._log_keyword not in raw:
                return False
        return True

    def _format_log_line(self, entry: dict[str, Any]) -> str:
        ts = str(entry.get("timestamp") or "")[-12:]
        lv = str(entry.get("level") or "INFO").upper()[:5]
        st = str(entry.get("stage") or "")
        txt = str(entry.get("text") or entry.get("raw") or "")
        prefix = f"[{ts}] {lv:<5s}" if ts else f"{lv:<5s}"
        if st:
            prefix += f" [{st}]"
        return f"{prefix} {txt}"

    def _rebuild_log_text(self) -> None:
        entries = self._log_entries_by_job.get(self._selected_log_job_id, [])
        lines = [self._format_log_line(e) for e in entries[-1500:] if self._entry_passes_filter(e)]
        self._log_text = "\n".join(lines)
        self.logsChanged.emit()

    def _flush_logs(self) -> None:
        if not self._pending_log_batch:
            self._log_flush_timer.stop()
            return
        batch = self._pending_log_batch[:]
        self._pending_log_batch.clear()
        added = [self._format_log_line(e) for e in batch if self._entry_passes_filter(e)]
        if added:
            self._log_text = (self._log_text + "\n" + "\n".join(added)) if self._log_text else "\n".join(added)
            if len(self._log_text) > 160_000:
                self._log_text = self._log_text[-120_000:]
            self.logsChanged.emit()

    @Slot(str, str)
    def stopJob(self, job_id: str, mode: str) -> None:  # noqa: N802
        if job_id:
            self.controller.stop_job(job_id, mode)

    @Slot(str)
    def retryJob(self, job_id: str) -> None:  # noqa: N802
        if job_id:
            job = self.controller.retry_job(job_id)
            if job:
                self.selectLogJob(str(job["id"]))

    @Slot(str)
    def deleteJob(self, job_id: str) -> None:  # noqa: N802
        if job_id:
            self.controller.delete_job(job_id)

    @Slot(str, int)
    def moveJob(self, job_id: str, delta: int) -> None:  # noqa: N802
        q = list(self.controller.queued_ids)
        if job_id not in q:
            return
        idx = q.index(job_id)
        nxt = max(0, min(len(q) - 1, idx + delta))
        if nxt != idx:
            q.pop(idx)
            q.insert(nxt, job_id)
            self.controller.reorder_queue(q)

    @Slot(str)
    def openJobDir(self, job_id: str) -> None:  # noqa: N802
        job = self.controller.jobs_by_id.get(job_id)
        if not job:
            return
        target = self._resolve_job_project_dir(job) or Path(str(job.get("workspace_dir") or self.controller.workspace_dir))
        try:
            workspace_api.open_in_file_manager(target)
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"打开目录失败：{exc}", "danger")

    @Slot(str)
    def openJobInMonitor(self, job_id: str) -> None:  # noqa: N802
        job = self.controller.jobs_by_id.get(job_id)
        if not job:
            self.navigateRequested.emit(1)
            return
        target = self._resolve_job_project_dir(job)
        if target:
            self._pending_monitor_path = str(target)
            self.selectProject(str(target))
        self.navigateRequested.emit(1)

    def _resolve_job_project_dir(self, job: dict[str, Any]) -> Path | None:
        outputs = job.get("outputs") or {}
        for k in ("OUTPUT_JSON", "OUTPUT_ASS", "OUTPUT_VIDEO", "OUTPUT_GLOSSARY"):
            val = outputs.get(k)
            if val:
                p = Path(str(val))
                return p if p.is_dir() else p.parent
        return None

    # ── Monitor Slots ──
    def _pick_preferred_ass(self, proj: dict[str, Any] | None) -> Path | None:
        ass_files = list(((proj or {}).get("artifacts") or {}).get("ass_files") or [])
        if not ass_files:
            return None
        for p in ass_files:
            nm = Path(p).name.lower()
            if ".en-zh." in nm or "-zh." in nm or "bilingual" in nm:
                return Path(p)
        return Path(ass_files[0])

    @Slot()
    def refreshProjects(self) -> None:  # noqa: N802
        self.controller.refresh_projects()

    @Slot(str)
    def selectProject(self, path: str) -> None:  # noqa: N802
        proj = self.project_model.find_project(path)
        if proj is None:
            return
        self._current_project = proj
        self._current_doc = None
        self._sub_files = []
        self._current_sub_file = ""

        artifacts = proj.get("artifacts") or {}
        if isinstance(artifacts, dict):
            for p_str in artifacts.get("beautified_jsons") or []:
                nm = Path(str(p_str)).name
                self._sub_files.append({"path": str(p_str), "name": nm, "label": f"[成品] {nm}"})
            for p_str in artifacts.get("asr_jsons") or []:
                nm = Path(str(p_str)).name
                if not any(s["path"] == str(p_str) for s in self._sub_files):
                    self._sub_files.append({"path": str(p_str), "name": nm, "label": f"[原始ASR] {nm}"})

        arts: list[dict[str, Any]] = []
        if isinstance(artifacts, dict):
            def _add_art(tag: str, p_val: str | None) -> None:
                if p_val:
                    nm = Path(str(p_val)).name
                    arts.append({"path": str(p_val), "name": nm, "label": f"[{tag}] {nm}"})

            _add_art("词表", artifacts.get("glossary"))
            _add_art("源文审校", artifacts.get("source_review"))
            for desc in artifacts.get("descriptions") or []:
                _add_art("简介", desc)
            _add_art("场景切点", artifacts.get("scenes"))
            _add_art("联网查证", artifacts.get("web_evidence"))
            _add_art("运行日志", artifacts.get("log"))
            for tr in artifacts.get("harness_traces") or []:
                _add_art("Harness Trace", tr)
            for ass in artifacts.get("ass_files") or []:
                _add_art("ASS", ass)
            for srt in artifacts.get("srt_files") or []:
                _add_art("SRT", srt)

        self._artifacts = arts
        self._current_artifact_name = ""
        self._current_artifact_content = ""
        self._current_artifact_sha = None
        self._current_artifact_path = None
        self._current_artifact_writable = True
        self.artifactStateChanged.emit()

        if self._sub_files:
            self._current_sub_file = self._sub_files[0]["path"]
            self.monitorStateChanged.emit()
            self._load_subtitle_doc_async(Path(self._current_sub_file))
        else:
            self.subtitle_model.load_document(None)
            self.monitorStateChanged.emit()

        # Lazy-load artifact text only when user is actively viewing the Artifacts tab
        if self._artifact_view_active and self._artifacts:
            self.loadArtifact(str(self._artifacts[0]["path"]))

    @Slot(bool)
    def setArtifactViewActive(self, active: bool) -> None:  # noqa: N802
        self._artifact_view_active = bool(active)
        if self._artifact_view_active and self._artifacts and self._current_artifact_path is None:
            self.loadArtifact(str(self._artifacts[0]["path"]))

    @Slot(str)
    def switchSubFile(self, sub_path: str) -> None:  # noqa: N802
        if not self._current_project or not sub_path or sub_path == self._current_sub_file:
            return
        self._current_sub_file = sub_path
        self.monitorStateChanged.emit()
        self._load_subtitle_doc_async(Path(sub_path))

    def _load_subtitle_doc_async(self, sub_path: Path) -> None:
        pdir = self.controller.project_dir
        target_str = str(sub_path)

        # Fast-path in-memory cache (validated against file mtime_ns & size)
        try:
            st = sub_path.stat()
            cache_hit = self._subtitle_doc_cache.get(target_str)
            if cache_hit is not None and cache_hit[0] == st.st_mtime_ns and cache_hit[1] == st.st_size:
                self._current_doc = cache_hit[2]
                self.subtitle_model.load_document(cache_hit[2])
                self.monitorStateChanged.emit()
                return
        except OSError:
            pass

        def _worker() -> tuple[int, int, dict[str, Any]]:
            st_now = sub_path.stat()
            doc = workspace_api.load_subtitle_document(sub_path, pdir)
            return st_now.st_mtime_ns, st_now.st_size, doc

        def _done(result: tuple[int, int, dict[str, Any]]) -> None:
            mtime_ns, size, doc = result
            if len(self._subtitle_doc_cache) >= 16:
                oldest_key = next(iter(self._subtitle_doc_cache))
                self._subtitle_doc_cache.pop(oldest_key, None)
            self._subtitle_doc_cache[target_str] = (mtime_ns, size, doc)
            if self._current_sub_file != target_str:
                return
            self._current_doc = doc
            self.subtitle_model.load_document(doc)
            self.monitorStateChanged.emit()

        run_in_background(
            self,
            _worker,
            on_success=_done,
            on_error=lambda err: self.toastEmitted.emit(f"加载字幕失败：{err}", "danger"),
        )

    @Slot(float)
    def previewInMpv(self, start_sec: float = 0.0) -> None:  # noqa: N802
        if not self._current_project:
            return
        video_raw = self._current_project.get("primary_video")
        if not video_raw:
            self.toastEmitted.emit("该项目目录内未找到可播放视频", "warn")
            return
        ass_path = self._pick_preferred_ass(self._current_project)
        sec = float(start_sec) if start_sec and float(start_sec) > 0.0 else None
        try:
            launch_mpv_preview(
                project_dir=self.controller.project_dir,
                workspace_dir=self.controller.workspace_dir,
                video_path=Path(str(video_raw)),
                subtitle_path=ass_path,
                start_seconds=sec,
            )
            at_str = f"（定位到 {format_seconds(sec)}）" if sec is not None else ""
            self.toastEmitted.emit(f"已唤起视频预览{at_str}", "ok")
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"启动预览失败：{exc}", "danger")

    @Slot(bool)
    def saveSubtitles(self, reexport: bool = True) -> None:  # noqa: N802
        if not self._current_project or not self._current_doc or not self._current_doc.get("editable"):
            self.toastEmitted.emit("当前字幕不可编辑", "warn")
            return
        segments_patch = self.subtitle_model.build_segments_patch()
        dirty_n = self.subtitle_model.dirtyCount
        if not segments_patch and not reexport:
            self.toastEmitted.emit("没有待保存的修改", "info")
            return
        pdir = self.controller.project_dir
        target_path = Path(str(self._current_doc["path"]))
        expected_sha = str(self._current_doc.get("sha256") or "")

        def _done(_res: dict[str, Any]) -> None:
            self._subtitle_doc_cache.pop(str(target_path), None)
            self.subtitle_model.clear_dirty()
            msg = f"已保存 {dirty_n} 处修改并原子重导 ASS/SRT" if reexport else f"已保存 {dirty_n} 处修改到 JSON"
            self.toastEmitted.emit(msg, "ok")
            self._load_subtitle_doc_async(target_path)

        run_in_background(
            self,
            lambda: workspace_api.save_subtitle_document(
                target_path, pdir, expected_sha, segments_patch, reexport=reexport
            ),
            on_success=_done,
            on_error=lambda err: self.toastEmitted.emit(f"保存字幕失败：{err}", "danger"),
        )

    @Slot()
    def runProjectProofread(self) -> None:  # noqa: N802
        if not self._current_project or not self._current_project.get("primary_beautified"):
            self.toastEmitted.emit("当前项目没有 .beautified.json，无法校对", "warn")
            return
        try:
            self.controller.submit_job(
                "proofread",
                {"json": str(self._current_project["primary_beautified"])},
                workspace_override=Path(str(self._current_project["path"])),
                switch_to_deck=False,
            )
            self.navigateRequested.emit(0)
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"提交校对任务失败：{exc}", "danger")

    @Slot()
    def runProjectBurn(self) -> None:  # noqa: N802
        if not self._current_project or not self._current_project.get("primary_video"):
            self.toastEmitted.emit("未找到可硬压的视频文件", "warn")
            return
        ass_path = self._pick_preferred_ass(self._current_project)
        params: dict[str, Any] = {"video": str(self._current_project["primary_video"])}
        if ass_path:
            params["subtitle"] = str(ass_path)
        try:
            self.controller.submit_job(
                "burn",
                params,
                workspace_override=Path(str(self._current_project["path"])),
                switch_to_deck=False,
            )
            self.navigateRequested.emit(0)
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"提交硬压任务失败：{exc}", "danger")

    @Slot()
    def openCurrentProjectDir(self) -> None:  # noqa: N802
        if self._current_project:
            try:
                workspace_api.open_in_file_manager(Path(str(self._current_project["path"])))
            except Exception as exc:  # noqa: BLE001
                self.toastEmitted.emit(f"打开目录失败：{exc}", "danger")

    @Slot(str)
    def loadArtifact(self, path_or_name: str) -> None:  # noqa: N802
        if not self._current_project or not path_or_name:
            return
        target = Path(path_or_name)
        if not target.is_file():
            for a in self._artifacts:
                if a.get("name") == path_or_name or a.get("path") == path_or_name:
                    target = Path(str(a["path"]))
                    break
        target_str = str(target)

        def _done(data: dict[str, Any]) -> None:
            self._current_artifact_path = target
            self._current_artifact_name = target.name
            self._current_artifact_content = str(data.get("content") or "")
            self._current_artifact_sha = str(data.get("sha256") or "")
            self._current_artifact_writable = bool(data.get("writable", True))
            self.artifactStateChanged.emit()

        def _err(err: str) -> None:
            if str(target) == target_str:
                self._current_artifact_path = target
                self._current_artifact_name = target.name
                self._current_artifact_content = f"无法读取文件：{err}"
                self._current_artifact_writable = False
                self.artifactStateChanged.emit()

        run_in_background(
            self,
            lambda: workspace_api.read_artifact(target),
            on_success=_done,
            on_error=_err,
        )

    @Slot(str)
    def saveArtifact(self, content: str) -> None:  # noqa: N802
        if not self._current_artifact_path or not self._current_artifact_writable:
            return
        path = self._current_artifact_path
        expected = self._current_artifact_sha

        def _done(res: dict[str, Any]) -> None:
            self._current_artifact_sha = str(res.get("sha256") or "")
            self._current_artifact_content = content
            self.artifactStateChanged.emit()
            self.toastEmitted.emit(f"已保存 {path.name}", "ok")

        run_in_background(
            self,
            lambda: workspace_api.write_artifact(path, content, expected_sha256=expected),
            on_success=_done,
            on_error=lambda err: self.toastEmitted.emit(f"保存失败：{err}", "danger"),
        )

    # ── Modules Slots ──
    @Slot(str, str, str)
    def submitToolJob(self, command: str, params_json: str, overrides_json: str) -> None:  # noqa: N802
        try:
            params = {k: v for k, v in json.loads(params_json or "{}").items() if str(v).strip()}
            overrides = {str(k): str(v) for k, v in json.loads(overrides_json or "{}").items() if str(v).strip()}
            job = self.controller.submit_job(command, params, env_overrides=overrides, switch_to_deck=False)
            self.selectLogJob(str(job["id"]))
            self.navigateRequested.emit(0)
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"提交失败：{exc}", "danger")

    # ── Settings Slots ──
    def _sync_tool_prefs_from_env(self) -> None:
        try:
            vals = config_api.load_env_schema_and_values(self.controller.project_dir).get("values") or {}
        except Exception:
            vals = {}
        ch = (str(vals.get("YTDLP_UPDATE_CHANNEL") or "stable")).strip().lower()
        self._ytdlp_channel = ch if ch in tool_updater.YTDLP_CHANNELS else "stable"
        self._check_updates_on_startup = str(vals.get("CHECK_TOOL_UPDATES_ON_STARTUP") or "0").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        self._github_token_set = bool(str(vals.get("GITHUB_TOKEN") or "").strip())

    @Slot()
    def refreshLocalTools(self) -> None:  # noqa: N802
        self._sync_tool_prefs_from_env()
        pdir = self.controller.project_dir
        wdir = self.controller.workspace_dir

        def _done(items: list[dict[str, Any]]) -> None:
            # Preserve previously fetched remote latest info if versions still match
            prev_by_id = {it["id"]: it for it in self._managed_tools}
            merged: list[dict[str, Any]] = []
            for it in items:
                prev = prev_by_id.get(it["id"])
                if prev and prev.get("latestVersion") and prev.get("channel") == it.get("channel"):
                    it["latestVersion"] = prev["latestVersion"]
                    it["downloadUrl"] = prev.get("downloadUrl", "")
                    it["releaseUrl"] = prev.get("releaseUrl", "")
                    it["updateAvailable"] = bool(
                        it["installed"] and tool_updater.is_update_available(it["id"], it["currentVersion"], it["latestVersion"])
                    )
                merged.append(it)
            self._managed_tools = merged
            self.toolsStateChanged.emit()

        run_in_background(
            self,
            lambda: tool_updater.inspect_local_tools(pdir, wdir),
            on_success=_done,
            on_error=lambda err: self.toastEmitted.emit(f"探测媒体工具失败：{err}", "warn"),
        )

    @Slot()
    def checkToolUpdates(self) -> None:  # noqa: N802
        self._run_check_tool_updates(silent=False)

    def _run_check_tool_updates(self, *, silent: bool) -> None:
        if self._tools_checking:
            return
        self._sync_tool_prefs_from_env()
        self._tools_checking = True
        self.toolsStateChanged.emit()
        pdir = self.controller.project_dir
        wdir = self.controller.workspace_dir

        def _done(items: list[dict[str, Any]]) -> None:
            self._tools_checking = False
            self._managed_tools = items
            self.toolsStateChanged.emit()
            avail = [it["name"] for it in items if it.get("updateAvailable")]
            errs = [it for it in items if it.get("checkError")]
            if avail:
                self.toastEmitted.emit(f"发现 {len(avail)} 个工具可更新：" + "、".join(avail), "info")
            elif not silent:
                if errs:
                    self.toastEmitted.emit(f"部分工具网络检查失败（如直连 GitHub 超时，请先在「下载与压制」开启代理）", "warn")
                else:
                    self.toastEmitted.emit("所有已安装媒体工具均为最新版本", "ok")

        def _err(msg: str) -> None:
            self._tools_checking = False
            self.toolsStateChanged.emit()
            if not silent:
                self.toastEmitted.emit(f"检查工具更新失败：{msg}", "danger")

        run_in_background(
            self,
            lambda: tool_updater.check_all_tool_updates(pdir, wdir),
            on_success=_done,
            on_error=_err,
        )

    @Slot(str, bool)
    def updateTool(self, tool_id: str, force_standalone: bool = False) -> None:  # noqa: N802
        if self._tool_updating_id:
            self.toastEmitted.emit("当前已有工具正在安装或更新，请稍候…", "warn")
            return
        self._tool_updating_id = tool_id
        self._tool_update_progress = 2
        self._tool_update_status = "正在准备…"
        self._tool_update_log = ""
        self.toolsStateChanged.emit()

        pdir = self.controller.project_dir
        wdir = self.controller.workspace_dir
        sig = _ToolWorkerSignals(self)

        def _on_prog(pct: int, msg: str) -> None:
            self._tool_update_progress = pct
            self._tool_update_status = msg
            self.toolsStateChanged.emit()

        def _on_log(line: str) -> None:
            self._tool_update_log = (self._tool_update_log + "\n" + line) if self._tool_update_log else line
            if len(self._tool_update_log) > 40_000:
                self._tool_update_log = self._tool_update_log[-30_000:]
            self.toolsStateChanged.emit()

        def _on_done(res: dict[str, Any]) -> None:
            self._tool_updating_id = ""
            self._tool_update_progress = 100
            self._tool_update_status = str(res.get("message") or "已完成")
            if res.get("switchedStandalone") and res.get("envKey") and res.get("path"):
                try:
                    config_api.save_env_values(pdir, updates={str(res["envKey"]): str(res["path"])})
                except Exception:
                    pass
            self.toolsStateChanged.emit()
            self.toastEmitted.emit(self._tool_update_status, "ok")
            self.refreshLocalTools()
            self.controller.refresh_health()
            sig.deleteLater()

        def _on_fail(err: str) -> None:
            self._tool_updating_id = ""
            self._tool_update_progress = 0
            self._tool_update_status = f"失败：{err}"
            self._tool_update_log = (self._tool_update_log + "\nERROR: " + err) if self._tool_update_log else ("ERROR: " + err)
            self.toolsStateChanged.emit()
            self.toastEmitted.emit(f"工具更新失败：{err}", "danger")
            sig.deleteLater()

        sig.progress.connect(_on_prog)
        sig.log_line.connect(_on_log)
        sig.finished.connect(_on_done)
        sig.failed.connect(_on_fail)

        def _worker() -> None:
            try:
                res = tool_updater.update_or_install_tool(
                    tool_id,
                    pdir,
                    wdir,
                    force_standalone=bool(force_standalone),
                    on_progress=lambda p, m: sig.progress.emit(p, m),
                    on_log=lambda ln: sig.log_line.emit(ln),
                )
                sig.finished.emit(res)
            except Exception as exc:  # noqa: BLE001
                sig.failed.emit(str(exc).strip() or type(exc).__name__)

        threading.Thread(target=_worker, daemon=True, name=f"tool-update-{tool_id}").start()

    @Slot(str, str)
    def setToolCustomPath(self, tool_id: str, path_str: str) -> None:  # noqa: N802
        if tool_id not in tool_updater.TOOL_SPECS:
            return
        env_key = tool_updater.env_key_for_tool(tool_id)
        try:
            config_api.save_env_values(self.controller.project_dir, updates={env_key: (path_str or "").strip()})
            msg = f"已更新 {tool_updater.TOOL_SPECS[tool_id]['name']} 路径" if path_str.strip() else f"已恢复 {tool_updater.TOOL_SPECS[tool_id]['name']} 自动探测（跟随系统 PATH）"
            self.toastEmitted.emit(msg, "ok")
            self.refreshLocalTools()
            self.controller.refresh_health()
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"保存路径失败：{exc}", "danger")

    @Slot(str)
    def setYtdlpChannel(self, channel: str) -> None:  # noqa: N802
        clean = (channel or "stable").strip().lower()
        if clean not in tool_updater.YTDLP_CHANNELS or clean == self._ytdlp_channel:
            return
        try:
            config_api.save_env_values(self.controller.project_dir, updates={"YTDLP_UPDATE_CHANNEL": clean})
            self._ytdlp_channel = clean
            for it in self._managed_tools:
                if it.get("id") == "ytdlp":
                    it["channel"] = clean
                    it["latestVersion"] = ""
                    it["updateAvailable"] = False
            self.toolsStateChanged.emit()
            self.toastEmitted.emit(f"已切换 yt-dlp 更新通道为 {clean}（点击「检查更新」获取该通道最新版）", "info")
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"保存更新通道失败：{exc}", "danger")

    @Slot(bool)
    def setCheckUpdatesOnStartup(self, enabled: bool) -> None:  # noqa: N802
        try:
            config_api.save_env_values(
                self.controller.project_dir,
                updates={"CHECK_TOOL_UPDATES_ON_STARTUP": "1" if enabled else "0"},
            )
            self._check_updates_on_startup = bool(enabled)
            self.toolsStateChanged.emit()
            self.toastEmitted.emit("已开启启动时静默检查更新" if enabled else "已关闭启动时自动检查更新", "info")
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"保存失败：{exc}", "danger")

    @Slot(str)
    def setGithubToken(self, token: str) -> None:  # noqa: N802
        clean = (token or "").strip()
        try:
            config_api.save_env_values(self.controller.project_dir, updates={"GITHUB_TOKEN": clean})
            self._github_token_set = bool(clean)
            self.toolsStateChanged.emit()
            self.toastEmitted.emit("已保存 GitHub Token" if clean else "已清除 GitHub Token", "ok")
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"保存 GitHub Token 失败：{exc}", "danger")

    @Slot()
    def clearToolUpdateLog(self) -> None:  # noqa: N802
        self._tool_update_log = ""
        self._tool_update_status = ""
        self._tool_update_progress = 0
        self.toolsStateChanged.emit()

    @Slot(str, bool)
    def testProxy(self, proxy_url: str, enabled: bool) -> None:  # noqa: N802
        if self._proxy_testing:
            return
        self._proxy_testing = True
        self._proxy_test_result = {"ok": False, "partial": False, "summary": "正在测试 YouTube 与 GitHub 连通性…", "targets": []}
        self.proxyTestChanged.emit()

        def _done(res: dict[str, Any]) -> None:
            self._proxy_testing = False
            self._proxy_test_result = res
            self.proxyTestChanged.emit()
            tone = "ok" if res.get("ok") else ("warn" if res.get("partial") else "danger")
            self.toastEmitted.emit(str(res.get("summary") or "测通完成"), tone)

        def _err(msg: str) -> None:
            self._proxy_testing = False
            self._proxy_test_result = {"ok": False, "partial": False, "summary": f"测试出错：{msg}", "targets": []}
            self.proxyTestChanged.emit()
            self.toastEmitted.emit(f"测通失败：{msg}", "danger")

        run_in_background(
            self,
            lambda: tool_updater.test_proxy_connectivity(proxy_url, enabled=bool(enabled)),
            on_success=_done,
            on_error=_err,
        )

    @Slot(result="QVariantMap")
    def loadDownloadBurnEnv(self) -> dict[str, Any]:  # noqa: N802
        try:
            data = config_api.load_env_schema_and_values(self.controller.project_dir)
            vals = dict(data.get("values") or {})
            defaults = {
                "YTDLP_PROXY_ENABLED": "0",
                "YTDLP_PROXY": "",
                "YTDLP_COOKIES_MODE": "auto",
                "YTDLP_COOKIES_FILE": "",
                "YTDLP_COOKIES_BROWSER": "chrome",
                "YTDLP_CONCURRENT_FRAGMENTS": "",
                "YTDLP_MAX_RESOLUTION": "",
                "YTDLP_PREFERRED_VCODEC": "",
                "YTDLP_JS_RUNTIME": "auto",
                "YTDLP_SPONSORBLOCK_MODE": "remove",
                "YTDLP_SPONSORBLOCK_CATEGORIES": "sponsor,selfpromo",
                "YTDLP_RATE_LIMIT": "",
                "YTDLP_EXTRA_ARGS_JSON": "[]",
                "BURN_BACKEND": "ffmpeg",
                "BURN_OVC": "hevc_nvenc",
                "BURN_OVCOPTS": "source-bitrate",
                "BURN_OAC": "aac",
                "BURN_RES": "",
                "BURN_EXTRA_ARGS_JSON": "[]",
                "PREPARE_VIDEO_ENCODER": "auto",
                "PREPARE_VIDEO_CQ": "12",
                "PREPARE_AUDIO_CODEC": "flac",
            }
            for k, d in defaults.items():
                if not str(vals.get(k) or "").strip():
                    vals[k] = d
            return vals
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"加载下载与压制配置失败：{exc}", "danger")
            return {}

    @Slot(str, result=bool)
    def saveDownloadBurnEnv(self, updates_json: str) -> bool:  # noqa: N802
        try:
            updates = {str(k): str(v) for k, v in json.loads(updates_json or "{}").items()}
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("校验失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:4]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
            self._sync_tool_prefs_from_env()
            self.toolsStateChanged.emit()
            self.toastEmitted.emit("已保存下载与压制设置", "ok")
            self.controller.refresh_health()
            return True
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"保存失败：{exc}", "danger")
            return False

    @Slot()
    def refreshHealth(self) -> None:  # noqa: N802
        self.controller.refresh_health()
        self.refreshLocalTools()

    @Slot(bool)
    def setMinimizeToTray(self, enabled: bool) -> None:  # noqa: N802
        self.controller.settings.minimize_to_tray = bool(enabled)
        self.controller.save_prefs()
        self.prefsChanged.emit()
        self.toastEmitted.emit("已更新系统托盘最小化偏好", "info")

    @Slot(bool)
    def setAutoScrollLogs(self, enabled: bool) -> None:  # noqa: N802
        self.controller.settings.auto_scroll_logs = bool(enabled)
        self.controller.save_prefs()
        self.prefsChanged.emit()

    @Slot()
    def pickWorkspaceDir(self) -> None:  # noqa: N802
        chosen = QFileDialog.getExistingDirectory(None, "选择输出工作区目录", str(self.controller.workspace_dir))
        if chosen:
            try:
                self.controller.set_directories(workspace_dir=Path(chosen))
                self.toastEmitted.emit(f"已切换工作区：{chosen}", "ok")
            except ValueError as err:
                self.toastEmitted.emit(str(err), "danger")

    @Slot()
    def pickProjectDir(self) -> None:  # noqa: N802
        chosen = QFileDialog.getExistingDirectory(None, "选择配置根目录 (--project-dir)", str(self.controller.project_dir))
        if chosen:
            try:
                self.controller.set_directories(project_dir=Path(chosen))
                self.toastEmitted.emit(f"已切换配置目录：{chosen}", "ok")
            except ValueError as err:
                self.toastEmitted.emit(str(err), "danger")

    @Slot(str, result=bool)
    def switchSemanticEngine(self, engine_key: str) -> bool:  # noqa: N802
        key = (engine_key or "").strip().lower()
        labels = {
            "harness:antigravity": "Antigravity (agy)",
            "harness:codex": "OpenAI Codex",
            "harness:deepseek": "DeepSeek (dsh)",
            "api": "LLM API 直连",
        }
        if key not in labels:
            self.toastEmitted.emit(f"未知翻译引擎选项：{engine_key}", "danger")
            return False
        if key == "api":
            updates = {"SEMANTIC_BACKEND": "api"}
            next_backend = "api"
            next_provider = str((self._health_info.get("harness") or {}).get("provider") or "antigravity")
        else:
            next_backend = "harness"
            next_provider = key.split(":", 1)[1]
            updates = {"SEMANTIC_BACKEND": "harness", "HARNESS_PROVIDER": next_provider}
        try:
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("切换失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:3]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"切换翻译引擎失败：{exc}", "danger")
            return False

        cur_h = dict(self._health_info.get("harness") or {})
        cur_h.update({
            "backend": next_backend,
            "provider": next_provider,
            "engineKey": key,
            "status": "探测中",
            "tone": "neutral",
            "dot": "neutral",
            "detail": f"已切换到 {labels[key]}，正在重新探测环境…",
            "help": _harness_help_meta(key),
        })
        self._health_info = {**self._health_info, "harness": cur_h}
        self.healthChanged.emit()
        self.toastEmitted.emit(f"已切换翻译引擎：{labels[key]}", "ok")
        if next_backend == "api":
            self._api_models_provider = ""
            target_prov = str(cur_h.get("apiProvider") or "").strip()
            if target_prov and os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen":
                self.refreshProviderModels(target_prov, False)
        self.controller.refresh_health()
        return True

    @Slot(str)
    def openExternalUrl(self, url: str) -> None:  # noqa: N802
        clean = (url or "").strip()
        if not clean.startswith(("https://", "http://")):
            return
        QDesktopServices.openUrl(QUrl(clean))

    @Slot(str)
    def installHarnessCli(self, provider: str) -> None:  # noqa: N802
        prov = (provider or "").strip().lower()
        pkg_map = {
            "codex": ("@openai/codex", "OpenAI Codex CLI"),
            "deepseek": ("@deepseek-ai/dsh", "DeepSeek Harness CLI"),
        }
        if prov not in pkg_map:
            self.toastEmitted.emit("该 CLI 需从官方页面下载安装，请点击「打开官网下载」", "info")
            return
        if self._cli_installing:
            self.toastEmitted.emit("正在安装 CLI，请稍候…", "info")
            return
        npm_bin = shutil.which("npm.cmd" if os.name == "nt" else "npm") or shutil.which("npm")
        if not npm_bin:
            self.toastEmitted.emit("未检测到 npm（Node.js），请先安装 Node.js 或点击「打开官网」查看步骤", "warn")
            return
        pkg, label = pkg_map[prov]
        self._cli_installing = True
        self._cli_install_status = f"正在通过 npm 安装 {pkg}…"
        self.cliInstallChanged.emit()
        self.toastEmitted.emit(f"开始安装 {label}（{pkg}）…", "info")

        def _install_worker() -> tuple[bool, str]:
            kwargs: dict[str, Any] = {}
            if os.name == "nt":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            res = subprocess.run(
                [npm_bin, "install", "-g", pkg],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=240.0,
                check=False,
                **kwargs,
            )
            if res.returncode == 0:
                return True, f"{label} 安装成功"
            tail = (res.stderr or res.stdout or "").strip().splitlines()
            err_line = tail[-1][:140] if tail else f"退出码 {res.returncode}"
            return False, f"安装失败：{err_line}"

        def _done(result: tuple[bool, str]) -> None:
            ok, msg = result
            self._cli_installing = False
            self._cli_install_status = msg
            self.cliInstallChanged.emit()
            self.toastEmitted.emit(msg, "ok" if ok else "danger")
            if ok:
                self.controller.refresh_health()

        def _err(err_msg: str) -> None:
            self._cli_installing = False
            self._cli_install_status = f"安装异常：{err_msg}"
            self.cliInstallChanged.emit()
            self.toastEmitted.emit(f"安装异常：{err_msg}", "danger")

        run_in_background(self, _install_worker, on_success=_done, on_error=_err)

    @Slot(str, result=bool)
    def switchApiProvider(self, provider_name: str) -> bool:  # noqa: N802
        provider = (provider_name or "").strip()
        if not provider:
            self.toastEmitted.emit("请选择有效的 API 厂商", "danger")
            return False
        updates = {"TRANSLATE_PROVIDER": provider, "TRANSLATE_MODEL": ""}
        try:
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("切换失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:3]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"切换 API 厂商失败：{exc}", "danger")
            return False

        cur_h = dict(self._health_info.get("harness") or {})
        cur_h.update({
            "apiProvider": provider,
            "status": "探测中",
            "tone": "neutral",
            "dot": "neutral",
        })
        self._health_info = {**self._health_info, "harness": cur_h}
        self.healthChanged.emit()
        self._api_models_provider = ""
        self._api_models_list = []
        self._api_models_source = ""
        self._api_models_source_label = ""
        self._api_models_detail = f"正在从 {provider} 读取最新模型列表…"
        self.apiModelsChanged.emit()
        self.toastEmitted.emit(f"已切换直连 API 厂商：{provider}", "ok")
        if os.environ.get("QT_QPA_PLATFORM", "").strip().lower() != "offscreen":
            self.refreshProviderModels(provider, False)
        self.controller.refresh_health()
        return True

    @Slot(str, bool)
    def refreshProviderModels(self, provider_name: str = "", force_refresh: bool = False) -> None:  # noqa: N802
        target = (provider_name or str((self._health_info.get("harness") or {}).get("apiProvider") or "")).strip()
        if not target:
            return
        self._api_models_seq += 1
        seq = self._api_models_seq
        self._api_models_loading = True
        self._api_models_provider = target
        self._api_models_detail = f"正在从 {target} 读取最新模型列表…"
        self.apiModelsChanged.emit()
        pdir = self.controller.project_dir

        def _done(res: dict[str, Any]) -> None:
            if seq != self._api_models_seq:
                return
            self._api_models_loading = False
            self._api_models_provider = str(res.get("provider") or target)
            self._api_models_list = list(res.get("models") or [])
            self._api_models_source = str(res.get("source") or "local")
            self._api_models_source_label = str(res.get("source_label") or "本地配置")
            self._api_models_detail = str(res.get("detail") or "")
            self.apiModelsChanged.emit()
            if force_refresh:
                tone = "ok" if res.get("ok") else "warn"
                self.toastEmitted.emit(
                    f"{self._api_models_provider} 已更新 {len(self._api_models_list)} 个模型（{self._api_models_source_label}）",
                    tone,
                )

        def _err(err_msg: str) -> None:
            if seq != self._api_models_seq:
                return
            self._api_models_loading = False
            self._api_models_source = "local"
            self._api_models_source_label = "本地配置"
            self._api_models_detail = f"模型列表拉取失败：{err_msg}"
            self.apiModelsChanged.emit()
            if force_refresh:
                self.toastEmitted.emit(f"刷新模型列表失败：{err_msg}", "warn")

        run_in_background(
            self,
            lambda: config_api.fetch_provider_models(pdir, target, force_refresh=bool(force_refresh)),
            on_success=_done,
            on_error=_err,
        )

    @Slot(str, str, int, result=bool)
    def switchApiModel(self, provider_name: str, model_id: str, context_length: int = 0) -> bool:  # noqa: N802
        model = (model_id or "").strip()
        if not model:
            self.toastEmitted.emit("请输入或选择有效的模型名称", "danger")
            return False
        provider = (provider_name or str((self._health_info.get("harness") or {}).get("apiProvider") or "")).strip()
        updates: dict[str, str] = {"TRANSLATE_MODEL": model}
        if provider:
            updates["TRANSLATE_PROVIDER"] = provider
        try:
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("切换失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:3]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
        except (OSError, ValueError, KeyError) as exc:
            self.toastEmitted.emit(f"切换模型失败：{exc}", "danger")
            return False

        if context_length > 0 and provider:
            providers_path = self.controller.project_dir / "providers.json"
            if providers_path.is_file():
                try:
                    bundle = config_api.load_providers(self.controller.project_dir)
                    user_provs = bundle.get("providers") if isinstance(bundle.get("providers"), dict) else {}
                    example_provs = bundle.get("example") if isinstance(bundle.get("example"), dict) else {}
                    pcfg = user_provs.get(provider)
                    if isinstance(pcfg, dict):
                        persist_limit(providers_path, provider, pcfg, example_provs.get(provider), model, int(context_length))
                except (OSError, ValueError, KeyError, TimeoutError) as exc:
                    logger.debug("Skipping context length cache for %s/%s: %s", provider, model, exc)

        if all(str(item.get("value") or "") != model for item in self._api_models_list):
            self._api_models_list = [
                *self._api_models_list,
                {"id": model, "value": model, "label": f"{model} · 自定义", "context_length": int(context_length) if context_length > 0 else 0},
            ]
            self.apiModelsChanged.emit()

        cur_h = dict(self._health_info.get("harness") or {})
        cur_h["apiModel"] = model
        if provider:
            cur_h["apiProvider"] = provider
        prov_label = f"{provider}/{model}" if provider else model
        cur_h["detail"] = f"模式：LLM API 直连 · 当前 {prov_label} · Harness 备选 {cur_h.get('provider') or 'antigravity'}"
        self._health_info = {**self._health_info, "harness": cur_h}
        self.healthChanged.emit()
        self.toastEmitted.emit(f"已切换翻译模型：{prov_label}", "ok")
        self.controller.refresh_health()
        return True

    @Slot(result="QVariantMap")
    def loadCommonEnv(self) -> dict[str, Any]:  # noqa: N802
        try:
            data = config_api.load_env_schema_and_values(self.controller.project_dir)
            return dict(data.get("values") or {})
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"加载 .env 失败：{exc}", "danger")
            return {}

    @Slot(str, result=bool)
    def saveCommonEnv(self, updates_json: str) -> bool:  # noqa: N802
        try:
            updates = {str(k): str(v) for k, v in json.loads(updates_json or "{}").items()}
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("校验失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:4]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
            self.toastEmitted.emit("已保存常用设置并刷新引擎状态", "ok")
            self.controller.refresh_health()
            return True
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"保存失败：{exc}", "danger")
            return False

    @Slot(result="QVariantMap")
    def loadFullEnv(self) -> dict[str, Any]:  # noqa: N802
        try:
            data = config_api.load_env_schema_and_values(self.controller.project_dir)
            return {
                "groups": data.get("groups") or [],
                "values": data.get("values") or {},
                "raw_text": str(data.get("raw_text") or ""),
            }
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"加载 .env 失败：{exc}", "danger")
            return {"groups": [], "values": {}, "raw_text": ""}

    @Slot(str, result=bool)
    def saveFullEnv(self, updates_json: str) -> bool:  # noqa: N802
        try:
            updates = {str(k): str(v) for k, v in json.loads(updates_json or "{}").items()}
            errs = config_api.validate_env_updates(updates)
            if errs:
                self.toastEmitted.emit("校验失败：" + "；".join(f"{e['key']}: {e['message']}" for e in errs[:4]), "danger")
                return False
            config_api.save_env_values(self.controller.project_dir, updates=updates)
            self._api_models_provider = ""
            self.toastEmitted.emit("已保存 .env 并刷新环境探测", "ok")
            self.controller.refresh_health()
            return True
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"保存 .env 失败：{exc}", "danger")
            return False

    @Slot(str, result=bool)
    def saveRawEnv(self, raw_text: str) -> bool:  # noqa: N802
        try:
            config_api.save_env_values(self.controller.project_dir, raw_text=raw_text)
            self._api_models_provider = ""
            self.toastEmitted.emit("已保存原始 .env 并刷新环境探测", "ok")
            self.controller.refresh_health()
            return True
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"保存失败：{exc}", "danger")
            return False

    @Slot(result=bool)
    def syncMissingEnv(self) -> bool:  # noqa: N802
        try:
            config_api.sync_missing_env_keys(self.controller.project_dir)
            self.toastEmitted.emit("已补齐缺失的默认 .env 键", "ok")
            return True
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"补齐失败：{exc}", "danger")
            return False

    # ── ASS Style Studio Slots ──
    def _build_ass_state_dict(self) -> dict[str, Any]:
        if self._ass_doc is None:
            return {"loaded": False, "target": self._ass_edit_target, "targets": []}
        styles = self._ass_doc.styles
        targets = [{"key": "__bilingual__", "label": "双语主样式联动 (bi-zh + bi-en)"}]
        for name in styles:
            targets.append({"key": name, "label": f"单独样式：{name}"})
        zh_st = styles.get("bi-zh") or styles.get("zh") or next(iter(styles.values()))
        en_st = styles.get("bi-en") or styles.get("en") or zh_st
        cur = zh_st if self._ass_edit_target == "__bilingual__" else styles.get(self._ass_edit_target, zh_st)

        pr, pg, pb, _pa = ass_color_to_rgba(cur.primary_colour)
        epr, epg, epb, _epa = ass_color_to_rgba(en_st.primary_colour)
        or_, og, ob, _oa = ass_color_to_rgba(cur.outline_colour)
        br, bg, bb, ba = ass_color_to_rgba(cur.back_colour)

        gap = max(0, int(zh_st.margin_v - en_st.margin_v)) if self._ass_edit_target == "__bilingual__" else 0
        bottom_v = int(en_st.margin_v) if self._ass_edit_target == "__bilingual__" else int(cur.margin_v)

        return {
            "loaded": True,
            "target": self._ass_edit_target,
            "targets": targets,
            "bilingual": self._ass_edit_target == "__bilingual__",
            "fontname": cur.fontname,
            "zhSize": int(round(zh_st.fontsize if self._ass_edit_target == "__bilingual__" else cur.fontsize)),
            "enSize": int(round(en_st.fontsize)),
            "bold": bool(cur.bold),
            "italic": bool(cur.italic),
            "outline": round(float(cur.outline), 1),
            "shadow": round(float(cur.shadow), 1),
            "borderStyle": int(cur.border_style),
            "alignment": int(cur.alignment),
            "marginV": bottom_v,
            "lineGap": gap,
            "primaryHex": _rgba_to_hex(pr, pg, pb),
            "enPrimaryHex": _rgba_to_hex(epr, epg, epb),
            "outlineHex": _rgba_to_hex(or_, og, ob),
            "backHex": _rgba_to_hex(br, bg, bb),
            "backAlpha": int(ba),
            "dirty": bool(self._ass_doc.dirty_styles),
        }

    @Slot()
    def loadAssTemplate(self) -> None:  # noqa: N802
        try:
            data = config_api.read_config_file(self.controller.project_dir, self.controller.workspace_dir, "template_ass")
            self._ass_doc = parse_ass_template(str(data.get("content") or ""))
            self._ass_revision += 1
            self.assStateChanged.emit()
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"解析 template.ass 失败：{exc}", "danger")

    @Slot(str)
    def setAssEditTarget(self, target: str) -> None:  # noqa: N802
        self._ass_edit_target = target or "__bilingual__"
        self._ass_revision += 1
        self.assStateChanged.emit()

    @Slot(str)
    def applyAssPreset(self, preset_id: str) -> None:  # noqa: N802
        if self._ass_doc is None:
            self.loadAssTemplate()
        if self._ass_doc is None:
            return
        preset = next((p for p in ASS_STYLE_PRESETS if p["id"] == preset_id), None)
        if not preset:
            return
        apply_preset_to_document(self._ass_doc, preset)
        self._ass_revision += 1
        self.assStateChanged.emit()
        self.toastEmitted.emit(f"已应用预设「{preset['name']}」（点击保存写入 template.ass）", "info")

    @Slot(str)
    def updateAssProps(self, changes_json: str) -> None:  # noqa: N802
        if self._ass_doc is None:
            return
        try:
            chg = json.loads(changes_json or "{}")
        except ValueError:
            return
        styles = self._ass_doc.styles
        if self._ass_edit_target == "__bilingual__":
            zh_targets = [styles[k] for k in ("bi-zh", "zh") if k in styles]
            en_targets = [styles[k] for k in ("bi-en", "en") if k in styles]
            all_targets = zh_targets + en_targets
        else:
            st = styles.get(self._ass_edit_target)
            all_targets = [st] if st else []
            zh_targets = all_targets
            en_targets = []

        if not all_targets:
            return

        for st in all_targets:
            self._ass_doc.mark_dirty(st.name)
            if "fontname" in chg:
                st.fontname = str(chg["fontname"])
            if "bold" in chg:
                st.bold = bool(chg["bold"])
            if "italic" in chg:
                st.italic = bool(chg["italic"])
            if "outline" in chg:
                st.outline = float(chg["outline"])
            if "shadow" in chg:
                st.shadow = float(chg["shadow"])
            if "borderStyle" in chg:
                st.border_style = int(chg["borderStyle"])
            if "alignment" in chg:
                st.alignment = int(chg["alignment"])
            if "outlineHex" in chg:
                c = QColor(str(chg["outlineHex"]))
                st.outline_colour = rgba_to_ass_color(c.red(), c.green(), c.blue(), 255)
            if "backHex" in chg or "backAlpha" in chg:
                br, bg, bb, ba = ass_color_to_rgba(st.back_colour)
                if "backHex" in chg:
                    c = QColor(str(chg["backHex"]))
                    br, bg, bb = c.red(), c.green(), c.blue()
                if "backAlpha" in chg:
                    ba = max(0, min(255, int(chg["backAlpha"])))
                st.back_colour = rgba_to_ass_color(br, bg, bb, ba)

        for st in zh_targets:
            if "zhSize" in chg:
                st.fontsize = float(chg["zhSize"])
            if "primaryHex" in chg:
                c = QColor(str(chg["primaryHex"]))
                st.primary_colour = rgba_to_ass_color(c.red(), c.green(), c.blue(), 255)

        for st in en_targets:
            if "enSize" in chg:
                st.fontsize = float(chg["enSize"])
            if "enPrimaryHex" in chg:
                c = QColor(str(chg["enPrimaryHex"]))
                st.primary_colour = rgba_to_ass_color(c.red(), c.green(), c.blue(), 255)

        if "marginV" in chg or "lineGap" in chg:
            if self._ass_edit_target == "__bilingual__":
                base_v = int(chg.get("marginV", styles.get("bi-en", all_targets[0]).margin_v))
                gap = int(chg.get("lineGap", max(0, styles.get("bi-zh", all_targets[0]).margin_v - base_v)))
                for st in en_targets:
                    st.margin_v = base_v
                for st in zh_targets:
                    st.margin_v = base_v + gap
            else:
                for st in all_targets:
                    st.margin_v = int(chg.get("marginV", st.margin_v))

        self._ass_revision += 1
        self.assStateChanged.emit()

    @Slot(result=bool)
    def saveAssTemplate(self) -> bool:  # noqa: N802
        if self._ass_doc is None:
            return False
        try:
            text = serialize_ass_template(self._ass_doc)
            config_api.write_config_file(self.controller.project_dir, self.controller.workspace_dir, "template_ass", text)
            self._ass_doc.dirty_styles.clear()
            self._ass_revision += 1
            self.assStateChanged.emit()
            self.toastEmitted.emit("已原子保存 template.ass 字幕样式", "ok")
            return True
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"保存 template.ass 失败：{exc}", "danger")
            return False

    @Slot()
    def resetAssTemplate(self) -> None:  # noqa: N802
        try:
            res = config_api.reset_config_file(self.controller.project_dir, self.controller.workspace_dir, "template_ass")
            self._ass_doc = parse_ass_template(str(res.get("content") or ""))
            self._ass_revision += 1
            self.assStateChanged.emit()
            self.toastEmitted.emit("已恢复内置默认 template.ass", "info")
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"重置失败：{exc}", "danger")

    # ── Config / Prompt Files Slots ──
    @Slot(result="QVariantList")
    def listConfigFiles(self) -> list[dict[str, Any]]:  # noqa: N802
        return config_api.list_config_files(self.controller.project_dir, self.controller.workspace_dir)

    @Slot(str, result="QVariantMap")
    def readConfigFile(self, key: str) -> dict[str, Any]:  # noqa: N802
        try:
            return config_api.read_config_file(self.controller.project_dir, self.controller.workspace_dir, key)
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"读取失败：{exc}", "danger")
            return {}

    @Slot(str, str, result=bool)
    def saveConfigFile(self, key: str, content: str) -> bool:  # noqa: N802
        try:
            res = config_api.write_config_file(self.controller.project_dir, self.controller.workspace_dir, key, content)
            self.toastEmitted.emit(f"已保存 {res['filename']}", "ok")
            if key == "template_ass":
                self.loadAssTemplate()
            if key in {"providers", "cookies"}:
                if key == "providers":
                    self._api_models_provider = ""
                self.controller.refresh_health()
            return True
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"保存失败：{exc}", "danger")
            return False

    @Slot(str, result="QVariantMap")
    def resetConfigFile(self, key: str) -> dict[str, Any]:  # noqa: N802
        try:
            res = config_api.reset_config_file(self.controller.project_dir, self.controller.workspace_dir, key)
            self.toastEmitted.emit(f"已恢复 {res['filename']} 默认模板", "info")
            if key == "template_ass":
                self.loadAssTemplate()
            return res
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"重置失败：{exc}", "danger")
            return {}

    @Slot(str)
    def openPathInExplorer(self, raw_path: str) -> None:  # noqa: N802
        if not raw_path:
            return
        p = Path(raw_path)
        target = p if p.is_dir() else p.parent
        try:
            workspace_api.open_in_file_manager(target)
        except Exception as exc:  # noqa: BLE001
            self.toastEmitted.emit(f"打开目录失败：{exc}", "danger")

    # ── Native Pickers, Clipboard & Centered Window Placement ──
    @Slot(str, str, str, result=str)
    def pickFile(self, title: str, file_filter: str, start_dir: str) -> str:  # noqa: N802
        base = start_dir or str(self.controller.workspace_dir)
        chosen, _ = QFileDialog.getOpenFileName(None, title or "选择文件", base, file_filter or "所有文件 (*.*)")
        return chosen or ""

    @Slot(str, str, str, result=str)
    def pickSaveFile(self, title: str, file_filter: str, start_dir: str) -> str:  # noqa: N802
        base = start_dir or str(self.controller.workspace_dir)
        chosen, _ = QFileDialog.getSaveFileName(None, title or "保存路径", base, file_filter or "所有文件 (*.*)")
        return chosen or ""

    @Slot(str, str, result=str)
    def pickDirectory(self, title: str, start_dir: str) -> str:  # noqa: N802
        base = start_dir or str(self.controller.workspace_dir)
        chosen = QFileDialog.getExistingDirectory(None, title or "选择目录", base)
        return chosen or ""

    @Slot(str, result=str)
    def pickColorHex(self, initial_hex: str) -> str:  # noqa: N802
        init = QColor(initial_hex or "#ffffff")
        chosen = QColorDialog.getColor(init, None, "选择字幕颜色")
        return chosen.name() if chosen.isValid() else ""

    @Slot(str)
    def copyText(self, text: str) -> None:  # noqa: N802
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(text or "")
            self.toastEmitted.emit("已复制到剪贴板", "info")

    @Slot(result="QVariantMap")
    def initialWindowRect(self) -> dict[str, Any]:  # noqa: N802
        primary_screen = QGuiApplication.primaryScreen()
        if primary_screen is not None:
            pg = primary_screen.availableGeometry()
            primary_rect = (pg.x(), pg.y(), pg.width(), pg.height())
        else:
            primary_rect = (0, 0, 1440, 900)

        all_rects: list[tuple[int, int, int, int]] = []
        for scr in QGuiApplication.screens():
            ag = scr.availableGeometry()
            all_rects.append((ag.x(), ag.y(), ag.width(), ag.height()))
        if not all_rects:
            all_rects = [primary_rect]

        s = self.controller.settings
        target_rect = select_screen_rect(
            all_rects,
            primary_rect,
            s.window_x,
            s.window_y,
            s.window_width,
            s.window_height,
        )
        ax, ay, aw, ah = target_rect

        desired_w, desired_h = s.window_width, s.window_height
        # On true first launch with stock default size, adapt cleanly to compact / 4K monitors
        if (
            s.window_x is None
            and s.window_y is None
            and desired_w == DEFAULT_WINDOW_WIDTH
            and desired_h == DEFAULT_WINDOW_HEIGHT
        ):
            desired_w, desired_h = choose_default_window_size(aw, ah)

        x, y, w, h = compute_window_placement(ax, ay, aw, ah, desired_w, desired_h, s.window_x, s.window_y)
        return {"x": x, "y": y, "width": w, "height": h, "maximized": bool(s.window_maximized)}

    @Slot(int, int, int, int, bool)
    def saveWindowState(self, x: int, y: int, width: int, height: int, maximized: bool) -> None:  # noqa: N802
        s = self.controller.settings
        s.window_maximized = bool(maximized)
        if not maximized and width >= MIN_WINDOW_WIDTH and height >= MIN_WINDOW_HEIGHT:
            s.window_x = int(x)
            s.window_y = int(y)
            s.window_width = int(width)
            s.window_height = int(height)
        self.controller.save_prefs()

    @Slot()
    def openDesktopDataDir(self) -> None:  # noqa: N802
        target = desktop_config_dir()
        try:
            workspace_api.open_in_file_manager(target)
        except (OSError, ValueError, RuntimeError) as exc:
            self.toastEmitted.emit(f"打开桌面数据目录失败：{exc}", "danger")

    @Slot()
    def exportDiagnostics(self) -> None:  # noqa: N802
        project_dir = self.controller.project_dir
        workspace_dir = self.controller.workspace_dir

        def _done(bundle_path: Path) -> None:
            self.toastEmitted.emit(f"已导出脱敏诊断包：{bundle_path.name}", "ok")
            try:
                workspace_api.open_in_file_manager(bundle_path.parent)
            except (OSError, ValueError, RuntimeError) as exc:
                logger.debug("Open diagnostics directory skipped: %s", exc)

        def _err(msg: str) -> None:
            self.toastEmitted.emit(f"导出诊断包失败：{msg}", "danger")

        run_in_background(
            self,
            lambda: export_diagnostics_bundle(project_dir, workspace_dir),
            on_success=_done,
            on_error=_err,
        )

    @Slot()
    def resetWindowUi(self) -> None:  # noqa: N802
        try:
            fresh = reset_ui_settings(keep_workspace=True, reset_appearance=False)
        except OSError as exc:
            self.toastEmitted.emit(f"重置界面配置失败：{exc}", "danger")
            return
        cur = self.controller.settings
        cur.window_width = fresh.window_width
        cur.window_height = fresh.window_height
        cur.window_x = fresh.window_x
        cur.window_y = fresh.window_y
        cur.window_maximized = fresh.window_maximized
        cur.ui_zoom = fresh.ui_zoom
        cur.monitor_splitter = list(fresh.monitor_splitter)
        cur.rack_splitter = list(fresh.rack_splitter)
        self.prefsChanged.emit()
        self.windowResetRequested.emit(self.initialWindowRect())
        self.toastEmitted.emit("已重置窗口尺寸、位置与缩放比例 (100%)", "ok")

    @Slot()
    def reloadAllConfig(self) -> None:  # noqa: N802
        self.controller.refresh_health()
        self.controller.refresh_projects()
        self.refreshLocalTools()
        self.toastEmitted.emit("已触发环境、工作区与工具链全量刷新", "info")

    @Slot(result=bool)
    def hasRunningJob(self) -> bool:  # noqa: N802
        return self.controller.has_running_job()

    @Slot()
    def shutdownAndQuit(self) -> None:  # noqa: N802
        self._active_timer.stop()
        self._log_flush_timer.stop()
        self._taskbar.close()
        self.quitRequested.emit()
        self.controller.shutdown()
        app = QApplication.instance()
        if app is not None:
            app.quit()
