"""System tray icon (Shell_NotifyIconW) and context menu."""
from __future__ import annotations

import ctypes
import logging
import os
from typing import Callable, Iterable

from . import api

logger = logging.getLogger(__name__)

TRAY_ICON_ID = 1


class TrayIcon:
    def __init__(
        self, hwnd: int, callback_msg: int, icon_path: str, tooltip: str = "Anki 托盘复习"
    ) -> None:
        self.hwnd = hwnd
        self.callback_msg = callback_msg
        self.tooltip = (tooltip or "")[:127]
        self._owns_icon = False
        self._icon = self._load_icon(icon_path)
        self._added = False

    def _load_icon(self, path: str) -> int:
        handle = 0
        try:
            if path and os.path.isfile(path):
                cx = int(api.GetSystemMetrics(49) or 0)  # SM_CXSMICON
                cy = int(api.GetSystemMetrics(50) or 0)  # SM_CYSMICON
                handle = int(
                    api.LoadImageW(
                        None,
                        path,
                        api.IMAGE_ICON,
                        cx,
                        cy,
                        api.LR_LOADFROMFILE,
                    )
                    or 0
                )
                if handle:
                    self._owns_icon = True
        except Exception:
            logger.exception("loading tray icon failed")
        if not handle:
            handle = int(api.LoadIconW(None, ctypes.c_void_p(api.IDI_APPLICATION)) or 0)
            self._owns_icon = False
        return handle

    def _data(self, flags: int) -> api.NOTIFYICONDATAW:
        data = api.NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(api.NOTIFYICONDATAW)
        data.hWnd = self.hwnd
        data.uID = TRAY_ICON_ID
        data.uFlags = flags
        data.uCallbackMessage = self.callback_msg
        data.hIcon = self._icon
        data.szTip = self.tooltip
        return data

    def add(self) -> bool:
        data = self._data(api.NIF_MESSAGE | api.NIF_ICON | api.NIF_TIP)
        ok = bool(api.Shell_NotifyIconW(api.NIM_ADD, ctypes.byref(data)))
        self._added = ok
        if not ok:
            logger.warning(
                "Shell_NotifyIcon(NIM_ADD) failed: %s", ctypes.get_last_error()
            )
        return ok

    def update_tip(self, text: str) -> None:
        if not self._added:
            return
        text = (text or "")[:127]
        if text == self.tooltip:
            return
        self.tooltip = text
        data = self._data(api.NIF_TIP)
        api.Shell_NotifyIconW(api.NIM_MODIFY, ctypes.byref(data))

    def remove(self) -> None:
        if self._added:
            data = self._data(0)
            api.Shell_NotifyIconW(api.NIM_DELETE, ctypes.byref(data))
            self._added = False
        if self._icon and self._owns_icon:
            api.DestroyIcon(self._icon)
        self._icon = 0

    def show_menu(self, items: Iterable[tuple[int, str, bool]]) -> int:
        """items: (command_id, label, checked); command_id 0 draws a separator."""
        menu = api.CreatePopupMenu()
        try:
            for cmd_id, label, checked in items:
                if cmd_id == 0:
                    api.AppendMenuW(menu, api.MF_SEPARATOR, 0, None)
                    continue
                flags = api.MF_STRING | (api.MF_CHECKED if checked else 0)
                api.AppendMenuW(menu, flags, cmd_id, label)
            pt = api.POINT()
            api.GetCursorPos(ctypes.byref(pt))
            result = api.TrackPopupMenuEx(
                menu,
                api.TPM_RIGHTBUTTON | api.TPM_RETURNCMD,
                pt.x,
                pt.y,
                self.hwnd,
                None,
            )
            api.PostMessageW(self.hwnd, api.WM_NULL, 0, 0)
            return int(result) if result else 0
        finally:
            api.DestroyMenu(menu)
