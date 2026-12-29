"""Persisted user preferences and default paths for the SubFlow Parakeet v4 desktop workbench."""

from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_WORKSPACE_PATH = Path.home() / "Videos"
DEFAULT_PROJECT_PATH = Path(__file__).resolve().parents[3]

MIN_WINDOW_WIDTH = 860
MIN_WINDOW_HEIGHT = 580
DEFAULT_WINDOW_WIDTH = 1360
DEFAULT_WINDOW_HEIGHT = 860

MIN_UI_ZOOM = 0.75
MAX_UI_ZOOM = 1.50
UI_ZOOM_STEPS: tuple[float, ...] = (
    0.80, 0.90, 1.00, 1.10, 1.25, 1.50,
)


def clamp_ui_zoom(value: Any, default: float = 1.0) -> float:
    """Parse and clamp in-app UI zoom factor into [0.75, 1.50] rounded to 2 decimal places."""
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        parsed = float(default)
    if math.isnan(parsed) or math.isinf(parsed):
        parsed = float(default)
    clamped = max(MIN_UI_ZOOM, min(MAX_UI_ZOOM, parsed))
    return round(clamped, 2)


def _app_config_root() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData/Local")))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    return (base / "subtitle-translation-parakeet").resolve()


def desktop_config_dir() -> Path:
    path = (_app_config_root() / "desktop").resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _legacy_v3_settings_file() -> Path:
    return (_app_config_root() / "qt-desktop" / "settings.json").resolve()


def desktop_settings_file() -> Path:
    return desktop_config_dir() / "settings.json"


def desktop_log_file() -> Path:
    return desktop_config_dir() / "desktop.log"


def resolve_default_workspace(project_dir: Path, explicit_workspace: Path | None = None) -> Path:
    """Resolve startup workspace directory, preferring explicit arg -> saved pref -> ~/Videos -> project_dir."""
    if explicit_workspace is not None:
        candidate = Path(explicit_workspace).expanduser().resolve()
        if candidate.is_dir():
            return candidate

    prefs = load_desktop_settings()
    if prefs.workspace_dir:
        saved = Path(prefs.workspace_dir).expanduser()
        if saved.is_dir():
            return saved.resolve()

    if DEFAULT_WORKSPACE_PATH.is_dir():
        return DEFAULT_WORKSPACE_PATH.resolve()

    return Path(project_dir).expanduser().resolve()


@dataclass
class DesktopSettings:
    workspace_dir: str = ""
    project_dir: str = ""
    theme: str = "auto"  # "auto" | "light" | "dark"
    accent_preset: str = "google_blue"
    surface_material: str = "liquid"  # "liquid" | "frosted" | "solid"
    ui_font: str = "auto"  # "auto" or explicit font family name
    mono_font: str = "auto"  # "auto" or explicit monospace family name
    ui_zoom: float = 1.0  # In-app vector zoom factor [0.75, 1.50]
    nav_expanded: bool = True
    minimize_to_tray: bool = False
    window_width: int = DEFAULT_WINDOW_WIDTH
    window_height: int = DEFAULT_WINDOW_HEIGHT
    window_x: int | None = None
    window_y: int | None = None
    window_maximized: bool = False
    auto_scroll_logs: bool = True
    aegisub_path: str = ""
    subtitle_edit_path: str = ""
    external_player_path: str = ""
    onboarding_completed: bool = False
    monitor_splitter: list[int] = field(default_factory=lambda: [275, 920])
    rack_splitter: list[int] = field(default_factory=lambda: [255, 860])


def _parse_int_pair(raw: Any, default: list[int]) -> list[int]:
    if isinstance(raw, list) and len(raw) == 2:
        try:
            a, b = int(raw[0]), int(raw[1])
            if a >= 140 and b >= 240:
                return [a, b]
        except (TypeError, ValueError):
            pass
    return list(default)


def load_desktop_settings() -> DesktopSettings:
    path = desktop_settings_file()
    if not path.is_file():
        # Seamless one-time read fallback from v3 settings location if present
        legacy = _legacy_v3_settings_file()
        if legacy.is_file():
            path = legacy
        else:
            return DesktopSettings()
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return DesktopSettings()
    except (OSError, ValueError):
        return DesktopSettings()

    defaults = DesktopSettings()
    theme = str(raw.get("theme") or defaults.theme).strip().lower()
    if theme not in {"auto", "dark", "light", "aluminum", "rack"}:
        theme = defaults.theme
    accent_preset = str(raw.get("accent_preset") or defaults.accent_preset).strip().lower()
    if not accent_preset:
        accent_preset = defaults.accent_preset
    surface_material = str(raw.get("surface_material") or defaults.surface_material).strip().lower()
    if surface_material not in {"liquid", "frosted", "solid"}:
        surface_material = defaults.surface_material
    try:
        width = max(MIN_WINDOW_WIDTH, int(raw.get("window_width", defaults.window_width)))
        height = max(MIN_WINDOW_HEIGHT, int(raw.get("window_height", defaults.window_height)))
    except (TypeError, ValueError):
        width, height = defaults.window_width, defaults.window_height

    wx = raw.get("window_x")
    wy = raw.get("window_y")
    try:
        window_x = int(wx) if wx is not None else None
        window_y = int(wy) if wy is not None else None
    except (TypeError, ValueError):
        window_x, window_y = None, None

    return DesktopSettings(
        workspace_dir=str(raw.get("workspace_dir") or ""),
        project_dir=str(raw.get("project_dir") or ""),
        theme=theme,
        accent_preset=accent_preset,
        surface_material=surface_material,
        ui_font=str(raw.get("ui_font") or defaults.ui_font).strip() or "auto",
        mono_font=str(raw.get("mono_font") or defaults.mono_font).strip() or "auto",
        ui_zoom=clamp_ui_zoom(raw.get("ui_zoom", defaults.ui_zoom), defaults.ui_zoom),
        nav_expanded=bool(raw.get("nav_expanded", defaults.nav_expanded)),
        minimize_to_tray=bool(raw.get("minimize_to_tray", defaults.minimize_to_tray)),
        window_width=width,
        window_height=height,
        window_x=window_x,
        window_y=window_y,
        window_maximized=bool(raw.get("window_maximized", defaults.window_maximized)),
        auto_scroll_logs=bool(raw.get("auto_scroll_logs", defaults.auto_scroll_logs)),
        aegisub_path=str(raw.get("aegisub_path") or "").strip(),
        subtitle_edit_path=str(raw.get("subtitle_edit_path") or "").strip(),
        external_player_path=str(raw.get("external_player_path") or "").strip(),
        onboarding_completed=bool(raw.get("onboarding_completed", defaults.onboarding_completed)),
        monitor_splitter=_parse_int_pair(raw.get("monitor_splitter"), defaults.monitor_splitter),
        rack_splitter=_parse_int_pair(raw.get("rack_splitter"), defaults.rack_splitter),
    )


def choose_default_window_size(avail_w: int, avail_h: int) -> tuple[int, int]:
    """Choose a comfortable initial window size adapted to the display's logical resolution and DPI."""
    aw = max(640, int(avail_w))
    ah = max(480, int(avail_h))
    if aw >= 2100 and ah >= 1120:
        return min(1560, aw - 64), min(940, ah - 64)
    if aw >= 1520 and ah >= 900:
        return DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT
    margin_x = 40 if aw >= MIN_WINDOW_WIDTH + 40 else max(0, aw - MIN_WINDOW_WIDTH)
    margin_y = 36 if ah >= MIN_WINDOW_HEIGHT + 36 else max(0, ah - MIN_WINDOW_HEIGHT)
    w = min(DEFAULT_WINDOW_WIDTH, max(MIN_WINDOW_WIDTH, aw - margin_x), aw)
    h = min(DEFAULT_WINDOW_HEIGHT, max(MIN_WINDOW_HEIGHT, ah - margin_y), ah)
    return w, h


def select_screen_rect(
    screens: list[tuple[int, int, int, int]],
    primary: tuple[int, int, int, int],
    saved_x: int | None,
    saved_y: int | None,
    desired_w: int,
    desired_h: int,
) -> tuple[int, int, int, int]:
    """Select which monitor's available geometry should host a restored window across multi-monitor setups."""
    if saved_x is None or saved_y is None or not screens:
        return primary

    cx = saved_x + max(1, desired_w) // 2
    cy = saved_y + max(1, desired_h) // 2
    for rect in screens:
        sx, sy, sw, sh = rect
        if sx <= cx < sx + sw and sy <= cy < sy + sh:
            return rect

    tx = saved_x + min(140, max(40, desired_w // 2))
    ty = saved_y + 24
    for rect in screens:
        sx, sy, sw, sh = rect
        if sx <= tx < sx + sw and sy <= ty < sy + sh:
            return rect

    win_area = max(1, desired_w * desired_h)
    best_rect = primary
    best_area = 0
    for rect in screens:
        sx, sy, sw, sh = rect
        ix = max(0, min(saved_x + desired_w, sx + sw) - max(saved_x, sx))
        iy = max(0, min(saved_y + desired_h, sy + sh) - max(saved_y, sy))
        area = ix * iy
        if area > best_area:
            best_area = area
            best_rect = rect
    if best_area >= win_area * 0.20:
        return best_rect
    return primary


def compute_window_placement(
    avail_x: int,
    avail_y: int,
    avail_w: int,
    avail_h: int,
    desired_w: int,
    desired_h: int,
    saved_x: int | None = None,
    saved_y: int | None = None,
) -> tuple[int, int, int, int]:
    """Clamp window size to screen and center cleanly on first open or if saved coords fall out of bounds."""
    margin = 32
    max_w = avail_w - margin if avail_w >= MIN_WINDOW_WIDTH + margin else avail_w
    max_h = avail_h - margin if avail_h >= MIN_WINDOW_HEIGHT + margin else avail_h
    w = max(MIN_WINDOW_WIDTH, min(int(desired_w), max_w))
    h = max(MIN_WINDOW_HEIGHT, min(int(desired_h), max_h))
    w = min(w, avail_w)
    h = min(h, avail_h)

    center_x = avail_x + max(0, (avail_w - w) // 2)
    center_y = avail_y + max(0, (avail_h - h) // 2)

    if saved_x is None or saved_y is None:
        return center_x, center_y, w, h

    if (
        saved_x < avail_x - 40
        or saved_y < avail_y
        or saved_x + 240 > avail_x + avail_w
        or saved_y + 160 > avail_y + avail_h
    ):
        return center_x, center_y, w, h

    clamped_x = max(avail_x, min(saved_x, avail_x + avail_w - w))
    clamped_y = max(avail_y, min(saved_y, avail_y + avail_h - h))
    return clamped_x, clamped_y, w, h


def save_desktop_settings(settings: DesktopSettings) -> None:
    path = desktop_settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(settings), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
