"""Pure-Python OS theme and Windows accent helpers for the SubFlow Parakeet v4 backend."""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

ACCENT_PRESETS: dict[str, tuple[str, str]] = {
    "google_blue": ("冰川钴蓝", "#1D6FE8"),
    "teal": ("松石青绿", "#0C8577"),
    "terracotta": ("琥珀赤陶", "#C95B1E"),
    "sage": ("翡翠苔绿", "#2E7D45"),
    "violet": ("暮光靛紫", "#635BFF"),
    "slate": ("石墨铂银", "#475569"),
    "system": ("跟随 Win11 系统色", "#1D6FE8"),
}

DEFAULT_ACCENT_PRESET = "google_blue"


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, int(round(r)))):02x}{max(0, min(255, int(round(g)))):02x}{max(0, min(255, int(round(b)))):02x}"


def read_windows_system_accent() -> str | None:
    """Read Windows 10/11 DWM AccentColor registry value safely; return #RRGGBB or None."""
    if os.name != "nt":
        return None
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\DWM") as key:
            raw, _ = winreg.QueryValueEx(key, "AccentColor")
            val = int(raw) & 0xFFFFFFFF
            # DWM AccentColor is stored as 0xAABBGGRR
            r = val & 0xFF
            g = (val >> 8) & 0xFF
            b = (val >> 16) & 0xFF
            if (r, g, b) == (0, 0, 0):
                return None
            return _rgb_to_hex(r, g, b)
    except (OSError, ValueError, TypeError) as exc:
        logger.debug("Windows DWM AccentColor lookup skipped: %s", exc)
        return None


def resolve_seed_color(accent_preset: str) -> str:
    key = (accent_preset or DEFAULT_ACCENT_PRESET).strip().lower()
    if key == "system":
        return read_windows_system_accent() or ACCENT_PRESETS[DEFAULT_ACCENT_PRESET][1]
    if key.startswith("#") and len(key) in (4, 7):
        return key
    return ACCENT_PRESETS.get(key, ACCENT_PRESETS[DEFAULT_ACCENT_PRESET])[1]


def detect_system_theme() -> str:
    """Return 'dark' or 'light' matching current OS appearance."""
    try:
        import darkdetect

        detected = darkdetect.theme()
        if isinstance(detected, str) and detected.lower() == "dark":
            return "dark"
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        logger.debug("System dark mode detection skipped: %s", exc)
    return "light"


def normalize_theme_mode(mode: str) -> str:
    lower = (mode or "").strip().lower()
    if lower in {"dark", "rack"}:
        return "dark"
    if lower in {"light", "aluminum"}:
        return "light"
    return "auto"
