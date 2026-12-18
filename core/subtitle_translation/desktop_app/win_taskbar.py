"""Native Windows 11 taskbar progress indicator via ITaskbarList3 COM interface (zero dependencies)."""

from __future__ import annotations

import ctypes
import logging
import os
from ctypes import wintypes
from typing import Any

logger = logging.getLogger(__name__)

# TBPFLAG values from ShObjIdl_core.h
TBPF_NOPROGRESS = 0x0
TBPF_INDETERMINATE = 0x1
TBPF_NORMAL = 0x2
TBPF_ERROR = 0x4
TBPF_PAUSED = 0x8

TASKBAR_STATE_MAP: dict[str, int] = {
    "none": TBPF_NOPROGRESS,
    "indeterminate": TBPF_INDETERMINATE,
    "normal": TBPF_NORMAL,
    "error": TBPF_ERROR,
    "paused": TBPF_PAUSED,
}

CLSCTX_INPROC_SERVER = 0x1
COINIT_APARTMENTTHREADED = 0x2


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_hex(cls, d1: int, d2: int, d3: int, d4_bytes: tuple[int, ...]) -> _GUID:
        return cls(d1, d2, d3, (ctypes.c_ubyte * 8)(*d4_bytes))


# {56FDF344-FD6D-11D0-958A-006097C9A090}
_CLSID_TASKBAR_LIST = _GUID.from_hex(
    0x56FDF344, 0xFD6D, 0x11D0, (0x95, 0x8A, 0x00, 0x60, 0x97, 0xC9, 0xA0, 0x90)
)
# {EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}
_IID_ITASKBAR_LIST3 = _GUID.from_hex(
    0xEA1AFB91, 0x9E28, 0x4B86, (0x90, 0xE9, 0x9E, 0x9F, 0x8A, 0x5E, 0xEF, 0xAF)
)

# ITaskbarList3 vtable slot indices (inherits IUnknown[0..2], ITaskbarList[3..7], ITaskbarList2[8]):
#  2: Release()
#  3: HrInit()
#  9: SetProgressValue(HWND, ULONGLONG completed, ULONGLONG total)
# 10: SetProgressState(HWND, TBPFLAG flags)
_VTBL_RELEASE = 2
_VTBL_HR_INIT = 3
_VTBL_SET_PROGRESS_VALUE = 9
_VTBL_SET_PROGRESS_STATE = 10


def resolve_taskbar_state(
    *,
    has_active_job: bool,
    overall_percent: int,
    last_failed_unseen: bool = False,
) -> tuple[str, int]:
    """Compute canonical (state_name, clamped_percent) for OS taskbar progress."""
    pct = max(0, min(100, int(overall_percent or 0)))
    if has_active_job:
        if pct > 0:
            return "normal", pct
        return "indeterminate", 0
    if last_failed_unseen:
        return "error", 100
    return "none", 0


class WinTaskbarProgress:
    """Best-effort Windows 7/10/11 taskbar progress bar controller for a top-level HWND."""

    def __init__(self, hwnd: int = 0) -> None:
        self._hwnd: int = int(hwnd or 0)
        self._iface: ctypes.c_void_p | None = None
        self._vtbl: Any = None
        self._disabled: bool = (
            os.name != "nt" or os.environ.get("QT_QPA_PLATFORM", "").strip().lower() == "offscreen"
        )
        self._last_state: str = ""
        self._last_pct: int = -1

    @property
    def available(self) -> bool:
        return not self._disabled and self._hwnd > 0

    def attach(self, hwnd: int) -> None:
        self._hwnd = int(hwnd or 0)
        self._last_state = ""
        self._last_pct = -1

    def _ensure_com(self) -> bool:
        if self._disabled or self._hwnd <= 0:
            return False
        if self._iface is not None:
            return True
        try:
            ole32 = ctypes.windll.ole32
            ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
            iface = ctypes.c_void_p()
            hr = ole32.CoCreateInstance(
                ctypes.byref(_CLSID_TASKBAR_LIST),
                None,
                CLSCTX_INPROC_SERVER,
                ctypes.byref(_IID_ITASKBAR_LIST3),
                ctypes.byref(iface),
            )
            if hr != 0 or not iface.value:
                self._disabled = True
                logger.debug("ITaskbarList3 CoCreateInstance failed with hr=0x%08x", hr & 0xFFFFFFFF)
                return False
            vtbl_ptr = ctypes.cast(iface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            hr_init = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(vtbl_ptr[_VTBL_HR_INIT])
            if hr_init(iface) != 0:
                release_fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl_ptr[_VTBL_RELEASE])
                release_fn(iface)
                self._disabled = True
                return False
            self._iface = iface
            self._vtbl = vtbl_ptr
            return True
        except (OSError, AttributeError, ValueError, TypeError) as exc:
            self._disabled = True
            logger.debug("Taskbar progress COM init unavailable: %s", exc)
            return False

    def update(self, state: str, percent: int = 0) -> None:
        """Apply taskbar progress state ('none' | 'indeterminate' | 'normal' | 'error' | 'paused')."""
        norm_state = state if state in TASKBAR_STATE_MAP else "none"
        clamped_pct = max(0, min(100, int(percent or 0)))
        if norm_state == self._last_state and (norm_state != "normal" or clamped_pct == self._last_pct):
            return
        if not self._ensure_com():
            return
        assert self._iface is not None and self._vtbl is not None
        try:
            hwnd = wintypes.HWND(self._hwnd)
            set_state = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, wintypes.HWND, ctypes.c_uint
            )(self._vtbl[_VTBL_SET_PROGRESS_STATE])
            set_value = ctypes.WINFUNCTYPE(
                ctypes.c_long, ctypes.c_void_p, wintypes.HWND, ctypes.c_uint64, ctypes.c_uint64
            )(self._vtbl[_VTBL_SET_PROGRESS_VALUE])
            flag = TASKBAR_STATE_MAP[norm_state]
            if norm_state in {"normal", "error", "paused"}:
                set_value(self._iface, hwnd, clamped_pct, 100)
            set_state(self._iface, hwnd, flag)
            self._last_state = norm_state
            self._last_pct = clamped_pct
        except (OSError, ValueError, TypeError) as exc:
            logger.debug("Taskbar progress update skipped: %s", exc)

    def close(self) -> None:
        if self._iface is not None and self._vtbl is not None:
            try:
                if self._hwnd > 0:
                    self.update("none", 0)
                release_fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(self._vtbl[_VTBL_RELEASE])
                release_fn(self._iface)
            except (OSError, ValueError, TypeError) as exc:
                logger.debug("Taskbar progress COM release skipped: %s", exc)
        self._iface = None
        self._vtbl = None
