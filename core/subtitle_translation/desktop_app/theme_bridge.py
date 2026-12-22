"""Reactive Material Design 3 theme, font, UI zoom & Win11 DWM caption bridge."""

from __future__ import annotations

import ctypes
import logging
import os
from typing import Any

from PySide6.QtCore import Property, QObject, Signal, Slot
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
from PySide6.QtWidgets import QApplication

from .settings import MAX_UI_ZOOM, MIN_UI_ZOOM, UI_ZOOM_STEPS, clamp_ui_zoom
from .state import AppController
from .theme import (
    ACCENT_PRESETS,
    ThemePalette,
    generate_m3_tokens,
    normalize_theme_mode,
    normalize_theme_name,
    resolve_seed_color,
)

logger = logging.getLogger(__name__)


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
            new_dpr, new_summary = 1.0, "未检测到显示器信息"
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
