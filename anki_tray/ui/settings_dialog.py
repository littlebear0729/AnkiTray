"""Settings / login dialog built from native Win32 child controls."""
from __future__ import annotations

import ctypes
import logging
from typing import Any, Callable

from ..core.messages import AppState
from ..win32 import api, window
from ..win32.api import RECT
from ..win32.hotkeys import parse_hotkey

logger = logging.getLogger(__name__)

SETTINGS_CLASS = "AnkiTraySettings"

ID_SAVE = api.IDOK
ID_CLOSE = api.IDCANCEL
ID_USERNAME = 101
ID_PASSWORD = 102
ID_REMEMBER = 103
ID_DECK = 104
ID_HOTKEY = 105
ID_AUTOHIDE = 106
ID_SYNCINT = 107
ID_AUTOSTART = 108
ID_SYNC_NOW = 109
ID_STATUS = 110
ID_SHOWHEADER = 113

_CLIENT_W = 500
_CLIENT_H = 430
_BG_COLOR = api.rgb(250, 250, 252)

_REGISTERED = False
_BG_BRUSH = 0


class SettingsDialog:
    def __init__(
        self,
        callbacks: dict[str, Callable[..., Any]],
        result_callback: Callable[[int, RECT], None] | None = None,
    ) -> None:
        self.callbacks = dict(callbacks)
        self.hwnd = 0
        self._children: dict[int, int] = {}
        self._font = 0
        self._deck_items: list[str] = ["（使用集合当前牌组）"]
        self._decks: tuple[str, ...] = ()
        self._has_saved_password = False
        self._has_hkey = False
        self._initial_username = ""
        self._preferred_deck = ""
        self._visible = False
        self._create_window()

    # ------------------------------------------------------------- lifecycle
    def _create_window(self) -> None:
        global _REGISTERED, _BG_BRUSH
        if not _REGISTERED:
            if not _BG_BRUSH:
                _BG_BRUSH = int(api.CreateSolidBrush(_BG_COLOR) or 0)
            window.register_class(
                SETTINGS_CLASS,
                self._wndproc,
                style=api.CS_HREDRAW | api.CS_VREDRAW,
                background=_BG_BRUSH,
            )
            _REGISTERED = True

        s = window.window_scale(0)
        style = api.WS_OVERLAPPED | api.WS_CAPTION | api.WS_SYSMENU
        ex_style = api.WS_EX_CONTROLPARENT
        rc = RECT(0, 0, int(_CLIENT_W * s), int(_CLIENT_H * s))
        api.AdjustWindowRectEx(ctypes.byref(rc), style, False, ex_style)
        outer_w = rc.right - rc.left
        outer_h = rc.bottom - rc.top
        work = RECT()
        api.SystemParametersInfoW(api.SPI_GETWORKAREA, 0, ctypes.byref(work), 0)
        x = work.left + max(0, ((work.right - work.left) - outer_w) // 2)
        y = work.top + max(0, ((work.bottom - work.top) - outer_h) // 2)
        hwnd = api.CreateWindowExW(
            ex_style,
            SETTINGS_CLASS,
            "设置 - Anki 托盘复习",
            style,
            x,
            y,
            outer_w,
            outer_h,
            None,
            None,
            window.hinstance(),
            None,
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self.hwnd = int(hwnd)
        self._font = int(
            api.CreateFontW(
                -max(9, int(13 * s)), 0, 0, 0, api.FW_NORMAL, 0, 0, 0,
                api.DEFAULT_CHARSET, 0, 0, api.CLEARTYPE_QUALITY, 0,
                "Microsoft YaHei UI",
            )
            or 0
        )
        self._s = s
        self._create_controls()

    def _S(self, v: float) -> int:
        return max(1, int(v * self._s))

    def _add(
        self,
        cls: str,
        text: str,
        style: int,
        x: float,
        y: float,
        w: float,
        h: float,
        ctrl_id: int = 0,
        ex_style: int = 0,
    ) -> int:
        S = self._S
        hwnd = api.CreateWindowExW(
            ex_style,
            cls,
            text,
            api.WS_CHILD | api.WS_VISIBLE | style,
            S(x),
            S(y),
            S(w),
            S(h),
            self.hwnd,
            ctrl_id,
            window.hinstance(),
            None,
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        hwnd = int(hwnd)
        api.SendMessageW(hwnd, api.WM_SETFONT, self._font, 1)
        if ctrl_id:
            self._children[ctrl_id] = hwnd
        return hwnd

    def _label(self, text: str, x: float, y: float, w: float, h: float = 20) -> int:
        return self._add("STATIC", text, api.SS_NOPREFIX, x, y, w, h)

    def _create_controls(self) -> None:
        # Row: username
        self._label("AnkiWeb 邮箱", 16, 18, 104)
        self._add("EDIT", "", api.WS_BORDER | api.ES_AUTOHSCROLL, 124, 14, 360, 25, ID_USERNAME)
        # Row: password
        self._label("密码", 16, 50, 104)
        self._add(
            "EDIT", "", api.WS_BORDER | api.ES_AUTOHSCROLL | api.ES_PASSWORD,
            124, 46, 360, 25, ID_PASSWORD,
        )
        # Remember password
        self._add(
            "BUTTON", "记住密码（DPAPI 加密保存，仅当前用户可解密）",
            api.BS_AUTOCHECKBOX | api.WS_TABSTOP, 124, 78, 360, 22, ID_REMEMBER,
        )
        # Deck
        self._label("牌组", 16, 112, 104)
        self._add(
            "COMBOBOX", "",
            api.CBS_DROPDOWNLIST | api.WS_VSCROLL | api.WS_TABSTOP,
            124, 108, 360, 440, ID_DECK,
        )
        # Hotkey
        self._label("全局唤出热键", 16, 146, 104)
        self._add("EDIT", "", api.WS_BORDER | api.ES_AUTOHSCROLL, 124, 142, 360, 25, ID_HOTKEY)
        self._add(
            "STATIC",
            "例：Ctrl+Alt+Space，留空表示禁用。\n1–4 / 空格等复习快捷键仅在弹窗获得焦点时生效。",
            api.SS_NOPREFIX, 124, 170, 360, 34,
        )
        # Auto hide
        self._add(
            "BUTTON", "失焦时自动隐藏弹窗", api.BS_AUTOCHECKBOX | api.WS_TABSTOP,
            124, 208, 360, 22, ID_AUTOHIDE,
        )
        # Sync interval
        self._label("同步间隔（分钟）", 16, 242, 104)
        self._add(
            "EDIT", "", api.WS_BORDER | api.ES_AUTOHSCROLL | api.ES_NUMBER,
            124, 238, 90, 25, ID_SYNCINT,
        )
        self._add(
            "STATIC", "隐藏/结束时自动同步，断网时重试",
            api.SS_NOPREFIX, 224, 242, 260, 20,
        )
        # Autostart
        self._add(
            "BUTTON", "开机自动启动（当前用户）", api.BS_AUTOCHECKBOX | api.WS_TABSTOP,
            124, 272, 360, 22, ID_AUTOSTART,
        )
        # Optional header bar
        self._add(
            "BUTTON", "显示顶栏（牌组 / 计数 / 新学复标记）", api.BS_AUTOCHECKBOX | api.WS_TABSTOP,
            124, 298, 360, 22, ID_SHOWHEADER,
        )
        # Separator
        self._add("STATIC", "", api.SS_ETCHEDHORZ, 16, 328, 468, 2)
        # Status text
        self._add("STATIC", "", api.SS_NOPREFIX, 16, 336, 468, 42, ID_STATUS)
        # Buttons
        self._add(
            "BUTTON", "保存并登录", api.BS_DEFPUSHBUTTON | api.WS_TABSTOP,
            16, 386, 134, 30, ID_SAVE,
        )
        self._add(
            "BUTTON", "立即同步", api.BS_PUSHBUTTON | api.WS_TABSTOP,
            158, 386, 96, 30, ID_SYNC_NOW,
        )
        self._add(
            "BUTTON", "关闭", api.BS_PUSHBUTTON | api.WS_TABSTOP,
            388, 386, 96, 30, ID_CLOSE,
        )

    def destroy(self) -> None:
        if self._font:
            try:
                api.DeleteObject(self._font)
            except Exception:
                pass
            self._font = 0
        if self.hwnd:
            try:
                api.DestroyWindow(self.hwnd)
            except Exception:
                pass
            self.hwnd = 0
        self._visible = False

    # --------------------------------------------------------------- helpers
    def _get_text(self, ctrl_id: int) -> str:
        hwnd = self._children[ctrl_id]
        length = api.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(length + 1)
        api.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value

    def _set_text(self, ctrl_id: int, text: str) -> None:
        api.SetWindowTextW(self._children[ctrl_id], text)

    def _checked(self, ctrl_id: int) -> bool:
        return bool(api.SendMessageW(self._children[ctrl_id], api.BM_GETCHECK, 0, 0))

    def _set_checked(self, ctrl_id: int, value: bool) -> None:
        api.SendMessageW(
            self._children[ctrl_id], api.BM_SETCHECK,
            api.BST_CHECKED if value else 0, 0,
        )

    def _set_cue(self, ctrl_id: int, text: str) -> None:
        buf = ctypes.create_unicode_buffer(text)
        api.SendMessageW(
            self._children[ctrl_id], api.EM_SETCUEBANNER, 1,
            ctypes.cast(buf, ctypes.c_void_p).value,
        )

    def _error(self, message: str) -> None:
        api.MessageBoxW(self.hwnd, message, "设置", api.MB_OK | api.MB_ICONWARNING)

    def _populate_decks(self, decks: tuple[str, ...], selected_name: str) -> None:
        combo = self._children[ID_DECK]
        api.SendMessageW(combo, api.CB_RESETCONTENT, 0, 0)
        self._decks = tuple(decks or ())
        self._deck_items = ["（使用集合当前牌组）"] + list(self._decks)
        for item in self._deck_items:
            buf = ctypes.create_unicode_buffer(item)
            api.SendMessageW(
                combo, api.CB_ADDSTRING, 0,
                ctypes.cast(buf, ctypes.c_void_p).value,
            )
        idx = 0
        if selected_name and selected_name in self._deck_items:
            idx = self._deck_items.index(selected_name)
        api.SendMessageW(combo, api.CB_SETCURSEL, idx, 0)

    def _selected_deck_name(self) -> str:
        combo = self._children[ID_DECK]
        idx = int(api.SendMessageW(combo, api.CB_GETCURSEL, 0, 0))
        if idx <= 0 or idx >= len(self._deck_items):
            return ""
        return self._deck_items[idx]

    # ------------------------------------------------------------------ show
    def is_visible(self) -> bool:
        return self._visible

    def show(self, values: dict[str, Any], state: AppState) -> None:
        if not self.hwnd:
            return
        self._has_saved_password = bool(values.get("has_saved_password"))
        self._has_hkey = bool(values.get("has_hkey"))
        self._initial_username = str(values.get("username") or "")
        self._preferred_deck = str(values.get("deck_name") or "")
        self._set_text(ID_USERNAME, self._initial_username)
        self._set_text(ID_PASSWORD, "")
        self._set_cue(
            ID_PASSWORD,
            "留空保持现有登录" if (self._has_saved_password or self._has_hkey) else "请输入 AnkiWeb 密码",
        )
        self._set_checked(ID_REMEMBER, bool(values.get("remember_password")))
        self._populate_decks(state.decks, str(values.get("deck_name") or ""))
        self._set_text(ID_HOTKEY, str(values.get("hotkey") or ""))
        self._set_checked(ID_AUTOHIDE, bool(values.get("auto_hide")))
        self._set_text(ID_SYNCINT, str(values.get("sync_interval_min") or 10))
        self._set_checked(ID_AUTOSTART, bool(values.get("autostart")))
        self._set_checked(ID_SHOWHEADER, bool(values.get("show_header", True)))
        self.on_state(state)
        self._visible = True
        api.ShowWindow(self.hwnd, api.SW_SHOWNORMAL)
        api.SetForegroundWindow(self.hwnd)
        api.SetFocus(self._children[ID_USERNAME if not self._initial_username else ID_PASSWORD])

    def close(self) -> None:
        if not self.hwnd:
            return
        self._visible = False
        api.ShowWindow(self.hwnd, api.SW_HIDE)
        self._cb("closed")

    def on_state(self, state: AppState) -> None:
        if not self.hwnd:
            return
        if state.decks and tuple(state.decks) != self._decks:
            combo = self._children[ID_DECK]
            had_decks = bool(self._decks)
            idx = int(api.SendMessageW(combo, api.CB_GETCURSEL, 0, 0))
            if had_decks and 0 <= idx < len(self._deck_items):
                # Preserve whatever the user currently has selected.
                selected = self._deck_items[idx] if idx > 0 else ""
            else:
                selected = self._preferred_deck
            self._populate_decks(state.decks, selected)
        parts: list[str] = []
        if state.phase in ("login", "error") and state.message:
            parts.append(state.message)
        elif state.phase == "loading" and state.message:
            parts.append(state.message)
        elif state.phase == "fullsync" and state.message:
            parts.append(state.message)
        if state.status_line and state.status_line not in parts:
            parts.append(state.status_line)
        text = "\n".join(parts) or "未同步"
        self._set_text(ID_STATUS, text)

    # ------------------------------------------------------------- callbacks
    def _cb(self, name: str, *args: Any) -> Any:
        fn = self.callbacks.get(name)
        if fn is None:
            return None
        try:
            return fn(*args)
        except Exception:
            logger.exception("settings callback %s failed", name)
            return None

    def _on_save(self) -> None:
        username = self._get_text(ID_USERNAME).strip()
        password = self._get_text(ID_PASSWORD)
        remember = self._checked(ID_REMEMBER)
        deck_name = self._selected_deck_name()
        hotkey = self._get_text(ID_HOTKEY).strip()
        auto_hide = self._checked(ID_AUTOHIDE)
        autostart = self._checked(ID_AUTOSTART)
        show_header = self._checked(ID_SHOWHEADER)
        sync_text = self._get_text(ID_SYNCINT).strip()

        if not username:
            self._error("请输入 AnkiWeb 邮箱")
            return
        if hotkey and parse_hotkey(hotkey) is None:
            self._error("全局热键格式无效。例如：Ctrl+Alt+Space（留空表示禁用）")
            return
        try:
            sync_interval = int(sync_text)
            if not (1 <= sync_interval <= 1440):
                raise ValueError
        except ValueError:
            self._error("同步间隔必须是 1–1440 之间的整数")
            return
        if username != self._initial_username and not password:
            self._error("更改邮箱后请输入密码")
            return
        if not password and not (self._has_saved_password or self._has_hkey):
            self._error("请输入 AnkiWeb 密码")
            return

        self._preferred_deck = deck_name
        settings = {
            "username": username,
            "remember_password": remember,
            "deck_name": deck_name,
            "hotkey": hotkey,
            "auto_hide": auto_hide,
            "show_header": show_header,
            "sync_interval_min": sync_interval,
            "autostart": autostart,
        }
        self._cb("save", settings, password)
        self._set_text(ID_PASSWORD, "")

    # ------------------------------------------------------------- window proc
    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            return self._handle_message(hwnd, int(msg), int(wparam), int(lparam))
        except Exception:
            logger.exception("settings wndproc error msg=0x%x", msg)
            return api.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _handle_message(self, hwnd, msg, wparam, lparam):
        if msg == api.WM_CTLCOLORSTATIC:
            dc = int(wparam)
            api.SetBkColor(dc, _BG_COLOR)
            return _BG_BRUSH
        if msg == api.WM_COMMAND:
            ctrl_id = api.loword(wparam)
            code = api.hiword(wparam)
            if ctrl_id == ID_SAVE and code == api.BN_CLICKED:
                self._on_save()
                return 0
            if ctrl_id == ID_CLOSE and code == api.BN_CLICKED:
                self.close()
                return 0
            if ctrl_id == ID_SYNC_NOW and code == api.BN_CLICKED:
                self._cb("sync")
                return 0
            return 0
        if msg == api.WM_CLOSE:
            self.close()
            return 0
        if msg == api.WM_DESTROY:
            return 0
        return api.DefWindowProcW(hwnd, msg, wparam, lparam)
