"""Win32 helpers: window class registration, DPI, work area, message loop."""
from __future__ import annotations

import ctypes
import logging
from typing import Callable

from . import api
from .api import (
    BOOL,
    MONITORINFO,
    POINT,
    RECT,
    WNDCLASSEXW,
    HWND,
    WNDPROC,
)

logger = logging.getLogger(__name__)

# Keep references to WNDPROC callbacks so they are never garbage collected.
_KEEPALIVE: dict[str, object] = {}


def hinstance():
    return api.GetModuleHandleW(None)


def enable_dpi_awareness() -> None:
    try:
        fn = api.user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = api.BOOL
        if fn(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return
    except Exception:
        pass
    try:
        shcore = ctypes.WinDLL("shcore")
        fn = shcore.SetProcessDpiAwareness
        fn.argtypes = [ctypes.c_int]
        fn.restype = ctypes.c_long
        if fn(2) == 0:
            return
    except Exception:
        pass
    try:
        api.SetProcessDPIAware()
    except Exception:
        pass


def register_class(
    name: str,
    wndproc: Callable,
    *,
    style: int = 0,
    icon: int = 0,
    cursor: int = 0,
    background: int = 0,
) -> None:
    proc = WNDPROC(wndproc)
    _KEEPALIVE[name] = proc
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.style = style
    wc.lpfnWndProc = proc
    wc.cbClsExtra = 0
    wc.cbWndExtra = 0
    wc.hInstance = hinstance()
    wc.hIcon = icon or 0
    wc.hCursor = cursor or api.LoadCursorW(None, ctypes.c_void_p(api.IDC_ARROW))
    wc.hbrBackground = background or 0
    wc.lpszMenuName = None
    wc.lpszClassName = name
    wc.hIconSm = icon or 0
    atom = api.RegisterClassExW(ctypes.byref(wc))
    if not atom:
        err = ctypes.get_last_error()
        # ERROR_CLASS_ALREADY_EXISTS = 1410
        if err != 1410:
            raise ctypes.WinError(err)


def window_scale(hwnd: int) -> float:
    dpi = 0
    try:
        if hwnd:
            dpi = api.GetDpiForWindow(hwnd)
        else:
            dpi = api.GetDpiForSystem()
    except Exception:
        dpi = 0
    if not dpi:
        dpi = 96
    return max(1.0, dpi / 96.0)


def get_work_area(x: int, y: int) -> RECT:
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    hmon = api.MonitorFromPoint(POINT(int(x), int(y)), api.MONITOR_DEFAULTTONEAREST)
    if hmon and api.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return mi.rcWork
    rc = RECT()
    api.SystemParametersInfoW(api.SPI_GETWORKAREA, 0, ctypes.byref(rc), 0)
    return rc


def clamp_to_work_area(x: int, y: int, w: int, h: int) -> tuple[int, int]:
    """Ensure the window rectangle intersects the monitor work area."""
    work = get_work_area(x + w // 2, y + h // 2)
    work_w = work.right - work.left
    work_h = work.bottom - work.top
    if w >= work_w:
        x = work.left
    else:
        x = max(work.left, min(x, work.right - w))
    if h >= work_h:
        y = work.top
    else:
        y = max(work.top, min(y, work.bottom - h))
    return int(x), int(y)


def bottom_right_position(w: int, h: int, margin: int = 12) -> tuple[int, int]:
    rc = RECT()
    api.SystemParametersInfoW(api.SPI_GETWORKAREA, 0, ctypes.byref(rc), 0)
    return int(rc.right - w - margin), int(rc.bottom - h - margin)


def client_rect(hwnd: int) -> RECT:
    rc = RECT()
    api.GetClientRect(hwnd, ctypes.byref(rc))
    return rc


def get_window_rect(hwnd: int) -> RECT:
    rc = RECT()
    api.GetWindowRect(hwnd, ctypes.byref(rc))
    return rc
