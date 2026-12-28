"""System font enumeration (Windows GDI + curated free-commercial metadata)."""

from __future__ import annotations

import os
import threading
from typing import Any

from fastapi import APIRouter, Query

from ..theme import read_windows_system_accent
from . import schemas

router = APIRouter(prefix="/api/system", tags=["system"])

_FONT_CACHE_LOCK = threading.Lock()
_FONT_CACHE: list[dict[str, Any]] | None = None

# Curated local free-commercial / high-craft font metadata keyed by lowercase family name.
_CURATED_UI_FONTS: dict[str, tuple[str, str]] = {
    "lxgw 975 gothic sc": ("霞鹜 975 黑体", "OFL 免费商用"),
    "lxgw wenkai": ("霞鹜文楷", "OFL 免费商用"),
    "lxgw wenkai screen": ("霞鹜文楷 屏幕阅读版", "OFL 免费商用"),
    "lxgw wenkai gb": ("霞鹜文楷 GB", "OFL 免费商用"),
    "harmonyos sans sc": ("鸿蒙黑体 HarmonyOS Sans", "免费商用"),
    "misans": ("小米 MiSans", "免费商用"),
    "alibaba puhuiti 3.0": ("阿里巴巴普惠体 3.0", "免费商用"),
    "alibaba puhuiti 2.0": ("阿里巴巴普惠体 2.0", "免费商用"),
    "source han sans sc": ("思源黑体 Source Han Sans", "OFL 免费商用"),
    "noto sans sc": ("思源黑体 Noto Sans SC", "OFL 免费商用"),
    "noto sans cjk sc": ("思源黑体 Noto Sans CJK", "OFL 免费商用"),
    "oppo sans": ("OPPO Sans", "免费商用"),
    "sarasa ui sc": ("更纱黑体 Sarasa UI", "OFL 免费商用"),
    "sarasa gothic sc": ("更纱黑体 Sarasa Gothic", "OFL 免费商用"),
    "pingfang sc": ("苹方 PingFang SC", "系统字体"),
    "microsoft yahei ui": ("微软雅黑 UI", "Windows 内置"),
    "microsoft yahei": ("微软雅黑", "Windows 内置"),
    "segoe ui": ("Segoe UI", "Windows 内置"),
    "segoe ui variable": ("Segoe UI Variable", "Windows 内置"),
}

_CURATED_MONO_FONTS: dict[str, tuple[str, str]] = {
    "maple mono nf cn": ("Maple Mono NF CN", "OFL 免费商用"),
    "maple mono cn": ("Maple Mono CN", "OFL 免费商用"),
    "maple mono": ("Maple Mono", "OFL 免费商用"),
    "jetbrains mono": ("JetBrains Mono", "OFL 免费商用"),
    "cascadia code": ("Cascadia Code", "OFL 免费商用"),
    "cascadia mono": ("Cascadia Mono", "OFL 免费商用"),
    "fira code": ("Fira Code", "OFL 免费商用"),
    "sarasa mono sc": ("更纱等宽 Sarasa Mono", "OFL 免费商用"),
    "ibm plex mono": ("IBM Plex Mono", "OFL 免费商用"),
    "iosevka": ("Iosevka", "OFL 免费商用"),
    "consolas": ("Consolas", "Windows 内置"),
}

_MONO_NAME_HINTS = ("mono", "code", "consolas", "courier", "iosevka", "menlo", "hack", "inconsolata", "terminal")


def _enum_windows_gdi_fonts() -> list[tuple[str, bool]]:
    """Use Win32 GDI EnumFontFamiliesExW to enumerate true installed font family names + monospace flag."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes

    LF_FACESIZE = 32
    DEFAULT_CHARSET = 1
    FIXED_PITCH = 1

    class LOGFONTW(ctypes.Structure):
        _fields_ = [
            ("lfHeight", wintypes.LONG),
            ("lfWidth", wintypes.LONG),
            ("lfEscapement", wintypes.LONG),
            ("lfOrientation", wintypes.LONG),
            ("lfWeight", wintypes.LONG),
            ("lfItalic", wintypes.BYTE),
            ("lfUnderline", wintypes.BYTE),
            ("lfStrikeOut", wintypes.BYTE),
            ("lfCharSet", wintypes.BYTE),
            ("lfOutPrecision", wintypes.BYTE),
            ("lfClipPrecision", wintypes.BYTE),
            ("lfQuality", wintypes.BYTE),
            ("lfPitchAndFamily", wintypes.BYTE),
            ("lfFaceName", wintypes.WCHAR * LF_FACESIZE),
        ]

    FONTENUMPROC = ctypes.WINFUNCTYPE(
        ctypes.c_int,
        ctypes.POINTER(LOGFONTW),
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.LPARAM,
    )

    seen: dict[str, bool] = {}

    def _callback(lpelfe, _lpntme, _font_type, _lparam) -> int:
        lf = lpelfe.contents
        name = str(lf.lfFaceName or "").strip()
        if not name or name.startswith("@"):
            return 1
        is_fixed = bool((int(lf.lfPitchAndFamily) & 0x03) == FIXED_PITCH)
        low = name.lower()
        if any(h in low for h in _MONO_NAME_HINTS):
            is_fixed = True
        prev = seen.get(name)
        if prev is None or (is_fixed and not prev):
            seen[name] = is_fixed
        return 1

    gdi32 = ctypes.windll.gdi32
    user32 = ctypes.windll.user32
    hdc = user32.GetDC(None)
    if not hdc:
        return []
    try:
        lf = LOGFONTW()
        lf.lfCharSet = DEFAULT_CHARSET
        cb = FONTENUMPROC(_callback)
        gdi32.EnumFontFamiliesExW(hdc, ctypes.byref(lf), cb, 0, 0)
    finally:
        user32.ReleaseDC(None, hdc)

    return sorted(seen.items(), key=lambda item: item[0].lower())


def enumerate_local_fonts(*, force_refresh: bool = False) -> list[dict[str, Any]]:
    """Return installed local OS fonts annotated with friendly labels and mono flags."""
    global _FONT_CACHE
    with _FONT_CACHE_LOCK:
        if _FONT_CACHE is not None and not force_refresh:
            return list(_FONT_CACHE)

    raw_fonts = _enum_windows_gdi_fonts()
    entries: list[dict[str, Any]] = []
    for family, is_mono in raw_fonts:
        low = family.lower()
        curated_ui = _CURATED_UI_FONTS.get(low)
        curated_mono = _CURATED_MONO_FONTS.get(low)
        if curated_mono:
            label, badge = curated_mono
            is_mono = True
            recommended = True
        elif curated_ui:
            label, badge = curated_ui
            recommended = True
        else:
            label, badge = family, ""
            recommended = False
        entries.append(
            {
                "family": family,
                "label": label if label == family else f"{label} ({family})",
                "short_label": label,
                "badge": badge,
                "is_mono": is_mono,
                "recommended": recommended,
            }
        )

    with _FONT_CACHE_LOCK:
        _FONT_CACHE = entries
    return list(entries)


@router.get("/fonts", response_model=schemas.SystemFontsResponseModel)
def get_system_fonts(refresh: bool = Query(default=False)) -> dict[str, Any]:
    """Enumerate installed OS fonts alongside Windows accent metadata."""
    fonts = enumerate_local_fonts(force_refresh=refresh)
    rec_ui = [f for f in fonts if f["recommended"] and not f["is_mono"]]
    rec_mono = [f for f in fonts if f["recommended"] and f["is_mono"]]
    return {
        "installed": fonts,
        "recommended_ui": rec_ui,
        "recommended_mono": rec_mono,
        "count": len(fonts),
        "windows_accent": read_windows_system_accent(),
    }
