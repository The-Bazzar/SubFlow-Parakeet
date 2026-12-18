"""Material Design 3 (M3) Tonal Design Token engine driving the Qt Quick 165Hz desktop UI."""

from __future__ import annotations

import colorsys
import os
from dataclasses import dataclass


ACCENT_PRESETS: dict[str, tuple[str, str]] = {
    "google_blue": ("谷歌钴蓝", "#1A73E8"),
    "teal": ("森林青绿", "#006A60"),
    "terracotta": ("暖陶土橙", "#C85A17"),
    "sage": ("鼠尾草绿", "#386A20"),
    "slate": ("冷静石板", "#455A64"),
    "system": ("跟随 Win11 系统色", "#1A73E8"),
}

DEFAULT_ACCENT_PRESET = "google_blue"


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, v))


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    clean = hex_color.strip().lstrip("#")
    if len(clean) == 3:
        clean = "".join(ch * 2 for ch in clean)
    if len(clean) != 6:
        return (26, 115, 232)
    try:
        return (int(clean[0:2], 16), int(clean[2:4], 16), int(clean[4:6], 16))
    except ValueError:
        return (26, 115, 232)


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{max(0, min(255, int(round(r)))):02x}{max(0, min(255, int(round(g)))):02x}{max(0, min(255, int(round(b)))):02x}"


def _blend_hex(base_hex: str, tint_hex: str, ratio: float) -> str:
    br, bg, bb = _hex_to_rgb(base_hex)
    tr, tg, tb = _hex_to_rgb(tint_hex)
    t = _clamp01(ratio)
    return _rgb_to_hex(br + (tr - br) * t, bg + (tg - bg) * t, bb + (tb - bb) * t)


def _hsl_tone(hue: float, sat: float, light: float) -> str:
    r, g, b = colorsys.hls_to_rgb(hue % 1.0, _clamp01(light), _clamp01(sat))
    return _rgb_to_hex(r * 255.0, g * 255.0, b * 255.0)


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
    except Exception:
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
    except Exception:
        pass
    return "light"


def normalize_theme_name(theme: str) -> str:
    lower = (theme or "").strip().lower()
    if lower in {"dark", "rack"}:
        return "dark"
    if lower == "auto":
        return detect_system_theme()
    return "light"


def normalize_theme_mode(mode: str) -> str:
    lower = (mode or "").strip().lower()
    if lower in {"dark", "rack"}:
        return "dark"
    if lower in {"light", "aluminum"}:
        return "light"
    return "auto"


@dataclass(frozen=True)
class ThemePalette:
    """Material Design 3 Tonal Token set (with backwards-compatible legacy field aliases)."""

    name: str
    is_dark: bool
    seed: str

    # M3 5-step Tonal Surfaces
    surface: str
    surface_container_low: str
    surface_container: str
    surface_container_high: str
    surface_container_highest: str

    # M3 Semantic Brand & Container Roles
    primary: str
    on_primary: str
    primary_container: str
    on_primary_container: str
    secondary_container: str
    on_secondary_container: str

    # M3 Text & Borders
    on_surface: str
    on_surface_variant: str
    outline: str
    outline_variant: str

    # Status Pairs (Foreground + M3 Tonal Container)
    ok: str
    ok_container: str
    warn: str
    warn_container: str
    danger: str
    danger_container: str

    # Code / Console Surfaces
    console_bg: str
    console_fg: str
    code_gutter_bg: str
    code_gutter_fg: str
    code_line_hl: str

    # Backwards-compatible aliases
    accent: str
    muted: str
    secondary: str


def generate_m3_tokens(is_dark: bool, accent_preset: str = DEFAULT_ACCENT_PRESET) -> ThemePalette:
    """Derive a balanced Material Design 3 light or dark palette from a seed color."""
    seed = resolve_seed_color(accent_preset)
    r, g, b = _hex_to_rgb(seed)
    hue, _light, sat = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
    brand_sat = max(0.32, min(0.84, sat))
    neutral_tint = _hsl_tone(hue, min(0.35, brand_sat * 0.5), 0.50)

    if is_dark:
        surface = _blend_hex("#111316", neutral_tint, 0.03)
        surface_low = _blend_hex("#16191e", neutral_tint, 0.05)
        surface_std = _blend_hex("#1c2026", neutral_tint, 0.07)
        surface_high = _blend_hex("#232830", neutral_tint, 0.09)
        surface_highest = _blend_hex("#2b313b", neutral_tint, 0.11)

        primary = _hsl_tone(hue, min(0.82, brand_sat * 0.92), 0.72)
        on_primary = _hsl_tone(hue, brand_sat * 0.5, 0.14)
        primary_container = _hsl_tone(hue, min(0.62, brand_sat * 0.72), 0.25)
        on_primary_container = _hsl_tone(hue, min(0.85, brand_sat * 0.90), 0.88)

        secondary_container = _blend_hex("#262b33", neutral_tint, 0.14)
        on_secondary_container = "#dce2eb"

        on_surface = "#e6e8ec"
        on_surface_variant = "#aeb4be"
        outline = "#5e6572"
        outline_variant = "#2f3540"

        ok = "#7cd982"
        ok_container = "#183622"
        warn = "#f7c85c"
        warn_container = "#3b2f13"
        danger = "#ffb4ab"
        danger_container = "#4a1c1e"

        console_bg = _blend_hex("#0e1014", neutral_tint, 0.03)
        console_fg = "#e3e7ee"
        gutter_bg = _blend_hex("#14171c", neutral_tint, 0.04)
        gutter_fg = "#737b89"
        line_hl = _blend_hex("#1b2029", primary, 0.07)
    else:
        surface = _blend_hex("#f8f9fb", neutral_tint, 0.025)
        surface_low = _blend_hex("#f3f5f8", neutral_tint, 0.045)
        surface_std = _blend_hex("#ffffff", neutral_tint, 0.015)
        surface_high = _blend_hex("#ebeef3", neutral_tint, 0.065)
        surface_highest = _blend_hex("#e2e6ee", neutral_tint, 0.085)

        primary = _hsl_tone(hue, brand_sat, 0.43)
        on_primary = "#ffffff"
        primary_container = _hsl_tone(hue, min(0.75, brand_sat * 0.80), 0.90)
        on_primary_container = _hsl_tone(hue, brand_sat, 0.20)

        secondary_container = _blend_hex("#e7ebf2", neutral_tint, 0.10)
        on_secondary_container = "#2c3440"

        on_surface = "#1a1c20"
        on_surface_variant = "#525864"
        outline = "#7c8391"
        outline_variant = "#dce0e8"

        ok = "#146c2e"
        ok_container = "#ddf3e4"
        warn = "#8a5300"
        warn_container = "#fef0cf"
        danger = "#b3261e"
        danger_container = "#fde2e0"

        console_bg = _blend_hex("#f4f6f9", neutral_tint, 0.03)
        console_fg = "#1d2229"
        gutter_bg = _blend_hex("#eceff4", neutral_tint, 0.04)
        gutter_fg = "#7a8290"
        line_hl = _blend_hex("#e8eef7", primary, 0.08)

    return ThemePalette(
        name="dark" if is_dark else "light",
        is_dark=is_dark,
        seed=seed,
        surface=surface,
        surface_container_low=surface_low,
        surface_container=surface_std,
        surface_container_high=surface_high,
        surface_container_highest=surface_highest,
        primary=primary,
        on_primary=on_primary,
        primary_container=primary_container,
        on_primary_container=on_primary_container,
        secondary_container=secondary_container,
        on_secondary_container=on_secondary_container,
        on_surface=on_surface,
        on_surface_variant=on_surface_variant,
        outline=outline,
        outline_variant=outline_variant,
        ok=ok,
        ok_container=ok_container,
        warn=warn,
        warn_container=warn_container,
        danger=danger,
        danger_container=danger_container,
        console_bg=console_bg,
        console_fg=console_fg,
        code_gutter_bg=gutter_bg,
        code_gutter_fg=gutter_fg,
        code_line_hl=line_hl,
        accent=primary,
        muted=on_surface_variant,
        secondary=on_surface_variant,
    )


LIGHT_PALETTE = generate_m3_tokens(False, DEFAULT_ACCENT_PRESET)
DARK_PALETTE = generate_m3_tokens(True, DEFAULT_ACCENT_PRESET)


def get_palette(theme: str | None = None, accent_preset: str = DEFAULT_ACCENT_PRESET) -> ThemePalette:
    if theme is None:
        return generate_m3_tokens(detect_system_theme() == "dark", accent_preset)
    return generate_m3_tokens(normalize_theme_name(theme) == "dark", accent_preset)
