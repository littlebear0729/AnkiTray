"""Review popup window: GDI double-buffered, custom drawn, no GUI toolkit."""
from __future__ import annotations

import ctypes
import logging
import os
import re
import time
from typing import Any, Callable

from ..core.html_text import StyledLine
from ..core.messages import AppState
from ..win32 import api, window
from ..win32.api import RECT

logger = logging.getLogger(__name__)

POPUP_CLASS = "AnkiTrayPopup"
POPUP_WIDTH_DIP = 450
POPUP_HEIGHT_DIP = 390
MIN_WIDTH_DIP = 340
MIN_HEIGHT_DIP = 300
# Width (DIP) of the invisible grab border used for manual resizing.
RESIZE_EDGE_DIP = 5
# Extra vertical gap (DIP) inserted when the content switches between semantic
# blocks: word / phonetic / meaning / example / translation / memory hook.
# Long cards fall back to a tighter gap so they still fit on one screen.
BLOCK_GAP_DIP = 6
BLOCK_GAP_FALLBACK_DIP = 3

_KANA_RE = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_POS_RE = re.compile(r"^(n|v|vt|vi|a|adj|adv|prep|conj|pron|num|art|int|aux|abbr)\.\s*", re.I)
_MEMORY_RE = re.compile(r"^(记|例|词根|联想|记忆)\s*[：:]?")
# wrap-friendly atoms for plain text inside a ruby-annotated line
_RUBY_ATOM_RE = re.compile(
    r"\s+|[\u3000-\u9fff\u3040-\u30ff\uff00-\uffef]|"
    r"[^\s\u3000-\u9fff\u3040-\u30ff\uff00-\uffef]+"
)


def bottom_anchored_position(
    work_left: int,
    work_top: int,
    work_right: int,
    work_bottom: int,
    w: int,
    h: int,
) -> tuple[int, int]:
    """Place the popup flush in the bottom-right corner above the taskbar.

    Both the right edge and bottom edge touch the monitor work area edges.
    """
    x = max(work_left, work_right - w)
    y = max(work_top, work_bottom - h)
    return int(x), int(y)


def border_hit_test(x: int, y: int, w: int, h: int, edge: int) -> int | None:
    """Return the HT* resize code when (x, y) is inside the window edge zone."""
    if edge <= 0 or w <= 0 or h <= 0:
        return None
    if x < 0 or y < 0 or x >= w or y >= h:
        return None
    left = x < edge
    right = x >= w - edge
    top = y < edge
    bottom = y >= h - edge
    if top and left:
        return api.HTTOPLEFT
    if top and right:
        return api.HTTOPRIGHT
    if bottom and left:
        return api.HTBOTTOMLEFT
    if bottom and right:
        return api.HTBOTTOMRIGHT
    if left:
        return api.HTLEFT
    if right:
        return api.HTRIGHT
    if top:
        return api.HTTOP
    if bottom:
        return api.HTBOTTOM
    return None


def classify_line_block(role: str, text: str) -> str:
    """Classify a rendered line into a semantic block for inter-block spacing."""
    if role in ("word", "aux"):
        return role
    t = (text or "").strip()
    if not t:
        return "normal"
    if (t.startswith("[") and t.endswith("]")) or (t.startswith("/") and t.endswith("/")):
        return "phonetic"
    if _MEMORY_RE.match(t):
        return "memory"
    if _KANA_RE.search(t):
        return "japanese"
    if _CJK_RE.search(t):
        return "chinese"
    if _POS_RE.match(t):
        return "meaning"
    return "english"

# palette (light theme)
COL_BG = api.rgb(255, 255, 255)
COL_HEADER_BG = api.rgb(245, 247, 250)
COL_BORDER = api.rgb(217, 222, 231)
COL_TEXT = api.rgb(31, 41, 55)
COL_MUTED = api.rgb(99, 108, 122)
COL_SOFT = api.rgb(156, 163, 175)
COL_ACCENT = api.rgb(37, 99, 235)
COL_ACCENT_HOVER = api.rgb(29, 78, 216)
COL_ACCENT_SOFT = api.rgb(239, 246, 255)
COL_DIVIDER = api.rgb(226, 232, 240)

# colour of the underlined 新/学/复 badge in the header
KIND_COLORS = {
    "新": api.rgb(37, 99, 235),
    "学": api.rgb(217, 119, 6),
    "复": api.rgb(5, 150, 105),
}

BTN_COLORS = (
    # (bg, fg, hover_bg)
    (api.rgb(254, 226, 226), api.rgb(185, 28, 28), api.rgb(252, 202, 202)),  # Again
    (api.rgb(254, 243, 199), api.rgb(146, 64, 14), api.rgb(253, 230, 138)),  # Hard
    (api.rgb(209, 250, 229), api.rgb(6, 95, 70), api.rgb(167, 243, 208)),    # Good
    (api.rgb(219, 234, 254), api.rgb(30, 64, 175), api.rgb(191, 219, 254)),  # Easy
)

_RECT = lambda l, t, r, b: RECT(int(l), int(t), int(r), int(b))  # noqa: E731

_REGISTERED = False
_REGISTER_LOCK = False


class ReviewPopup:
    def __init__(
        self,
        callbacks: dict[str, Callable[..., Any]],
        preferred_position: tuple[int, int] = (-1, -1),
        preferred_size: tuple[int, int] = (-1, -1),
    ) -> None:
        self.callbacks = dict(callbacks)
        self.state = AppState()
        self.hwnd = 0
        self._visible = False
        self._fonts: dict[tuple[int, bool], int] = {}
        self._scroll = 0
        self._max_scroll = 0
        self._layout_cache: dict[str, Any] | None = None
        self._hover: str | None = None
        self._tracking_leave = False
        self._current_audio: list[str] = []
        self._content_key: tuple[Any, ...] | None = None
        self._last_phase: str | None = None
        self._deactivated_at = 0.0
        self._preferred = preferred_position
        self._preferred_size = (int(preferred_size[0]), int(preferred_size[1]))
        self._register_class()
        self._create_window()

    # ------------------------------------------------------------- lifecycle
    def _register_class(self) -> None:
        global _REGISTERED
        if _REGISTERED:
            return
        window.register_class(
            POPUP_CLASS,
            self._wndproc,
            style=api.CS_DROPSHADOW | api.CS_HREDRAW | api.CS_VREDRAW,
        )
        _REGISTERED = True

    def _create_window(self) -> None:
        scale = window.window_scale(0)
        pw, ph = self._preferred_size
        if pw > 0 and ph > 0:
            w, h = pw, ph
        else:
            w = int(POPUP_WIDTH_DIP * scale)
            h = int(POPUP_HEIGHT_DIP * scale)
        hwnd = api.CreateWindowExW(
            api.WS_EX_TOOLWINDOW | api.WS_EX_TOPMOST,
            POPUP_CLASS,
            "Anki 托盘复习",
            api.WS_POPUP | api.WS_THICKFRAME,
            0,
            0,
            w,
            h,
            None,
            None,
            window.hinstance(),
            None,
        )
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        self.hwnd = int(hwnd)

    def destroy(self) -> None:
        self._visible = False
        for font in self._fonts.values():
            try:
                api.DeleteObject(font)
            except Exception:
                pass
        self._fonts.clear()
        if self.hwnd:
            try:
                api.DestroyWindow(self.hwnd)
            except Exception:
                pass
            self.hwnd = 0

    def is_visible(self) -> bool:
        return self._visible

    def seconds_since_deactivated(self) -> float:
        if not self._deactivated_at:
            return 999.0
        return time.monotonic() - self._deactivated_at

    def set_preferred_position(self, x: int, y: int) -> None:
        self._preferred = (int(x), int(y))

    def set_preferred_size(self, w: int, h: int) -> None:
        self._preferred_size = (int(w), int(h))

    def _want_header(self) -> bool:
        fn = self.callbacks.get("should_show_header")
        if fn is None:
            return True
        try:
            return bool(fn())
        except Exception:
            return True

    def refresh_preferences(self) -> None:
        """Re-read config callbacks (e.g. show_header) and repaint."""
        self._layout_cache = None
        if self._visible:
            self._invalidate()

    def _place_window(self) -> None:
        s = window.window_scale(self.hwnd)
        min_w = int(MIN_WIDTH_DIP * s)
        min_h = int(MIN_HEIGHT_DIP * s)
        pw, ph = self._preferred_size
        if pw > 0 and ph > 0:
            w, h = pw, ph
        else:
            w = int(POPUP_WIDTH_DIP * s)
            h = int(POPUP_HEIGHT_DIP * s)
        w = max(min_w, w)
        h = max(min_h, h)
        px, py = self._preferred
        has_pos = px is not None and px >= 0 and py is not None and py >= 0
        if has_pos:
            work = window.get_work_area(int(px) + w // 2, int(py) + h // 2)
        else:
            work = window.get_work_area(w // 2, h // 2)
        work_w = work.right - work.left
        work_h = work.bottom - work.top
        w = min(w, work_w) if work_w > 0 else w
        h = min(h, work_h) if work_h > 0 else h
        x, y = bottom_anchored_position(
            work.left, work.top, work.right, work.bottom, w, h
        )
        api.MoveWindow(self.hwnd, x, y, w, h, False)

    def show_window(self) -> None:
        if not self.hwnd:
            return
        if not self._visible:
            self._layout_cache = None
            self._place_window()
            self._visible = True
            api.ShowWindow(self.hwnd, api.SW_SHOWNORMAL)
            api.InvalidateRect(self.hwnd, None, False)
        else:
            api.ShowWindow(self.hwnd, api.SW_SHOW)
        api.SetForegroundWindow(self.hwnd)
        api.SetFocus(self.hwnd)

    def hide_window(self) -> None:
        if not self.hwnd:
            return
        was_visible = self._visible
        self._visible = False
        if was_visible or api.IsWindowVisible(self.hwnd):
            api.ShowWindow(self.hwnd, api.SW_HIDE)

    # ----------------------------------------------------------------- state
    def set_state(self, state: AppState) -> None:
        self.state = state
        key = (state.phase, state.question, state.answer)
        if key != self._content_key:
            self._content_key = key
            self._scroll = 0
            self._max_scroll = 0
        if state.audio:
            self._current_audio = [
                os.path.join(state.media_dir, fn) for fn in state.audio
            ]
            if self._visible:
                self._cb("audio", list(self._current_audio))
        elif state.phase == "question" or state.phase not in ("question", "answer"):
            self._current_audio = []
        if state.phase != self._last_phase:
            self._hover = None
            self._layout_cache = None
            self._last_phase = state.phase
        if self._visible:
            self._invalidate()

    def _cb(self, name: str, *args: Any) -> Any:
        fn = self.callbacks.get(name)
        if fn is None:
            return None
        try:
            return fn(*args)
        except Exception:
            logger.exception("popup callback %s failed", name)
            return None

    def _invalidate(self) -> None:
        if self.hwnd:
            api.InvalidateRect(self.hwnd, None, False)

    # ------------------------------------------------------------- window proc
    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            return self._handle_message(hwnd, int(msg), int(wparam), int(lparam))
        except Exception:
            logger.exception("popup wndproc error msg=0x%x", msg)
            return api.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _handle_message(self, hwnd, msg, wparam, lparam):
        if msg == api.WM_NCCALCSIZE:
            # Remove the standard non-client frame even though WS_THICKFRAME is
            # set, so the custom borderless look is unchanged while the OS
            # still provides its native resize loop.
            return 0
        if msg == api.WM_NCHITTEST:
            sx = api.signed16(lparam & 0xFFFF)
            sy = api.signed16((lparam >> 16) & 0xFFFF)
            rc = window.get_window_rect(hwnd)
            bw = max(0, int(rc.right - rc.left))
            bh = max(0, int(rc.bottom - rc.top))
            edge = max(4, int(RESIZE_EDGE_DIP * window.window_scale(hwnd)))
            hit = border_hit_test(sx - rc.left, sy - rc.top, bw, bh, edge)
            return hit if hit is not None else api.HTCLIENT
        if msg == api.WM_NCLBUTTONDBLCLK:
            return 0  # never maximize on double-click
        if msg == api.WM_GETMINMAXINFO:
            try:
                mmi = ctypes.cast(
                    lparam, ctypes.POINTER(api.MINMAXINFO)
                ).contents
                s = window.window_scale(hwnd)
                mmi.ptMinTrackSize.x = int(MIN_WIDTH_DIP * s)
                mmi.ptMinTrackSize.y = int(MIN_HEIGHT_DIP * s)
            except Exception:
                pass
            return 0
        if msg == api.WM_EXITSIZEMOVE:
            try:
                rc = window.get_window_rect(hwnd)
                w = int(rc.right - rc.left)
                h = int(rc.bottom - rc.top)
                if w > 0 and h > 0:
                    self._preferred_size = (w, h)
                    self._cb("resized", w, h)
            except Exception:
                logger.exception("failed to persist popup size")
            self._layout_cache = None
            self._invalidate()
            return 0
        if msg == api.WM_ERASEBKGND:
            return 1
        if msg == api.WM_PAINT:
            self._on_paint(hwnd)
            return 0
        if msg == api.WM_SIZE:
            self._layout_cache = None
            self._invalidate()
            return 0
        if msg == api.WM_DPICHANGED:
            try:
                rc = ctypes.cast(lparam, ctypes.POINTER(RECT)).contents
                api.SetWindowPos(
                    hwnd,
                    None,
                    rc.left,
                    rc.top,
                    rc.right - rc.left,
                    rc.bottom - rc.top,
                    api.SWP_NOZORDER | api.SWP_NOACTIVATE,
                )
            except Exception:
                pass
            self._layout_cache = None
            self._invalidate()
            return 0
        if msg == api.WM_ACTIVATE:
            if api.loword(wparam) == api.WA_INACTIVE:
                self._on_deactivate()
            return 0
        if msg == api.WM_KEYDOWN:
            self._on_key(wparam, lparam)
            return 0
        if msg == api.WM_MOUSEMOVE:
            self._on_mouse_move(lparam)
            return 0
        if msg == api.WM_MOUSELEAVE:
            self._tracking_leave = False
            self._set_hover(None)
            return 0
        if msg == api.WM_LBUTTONDOWN:
            self._on_lbutton_down(lparam)
            return 0
        if msg == api.WM_MOUSEWHEEL:
            delta = ctypes.c_short((wparam >> 16) & 0xFFFF).value
            lines = delta / 120.0
            scale = window.window_scale(hwnd)
            self._scroll_by(int(-lines * 52 * scale))
            return 0
        if msg == api.WM_SETCURSOR:
            hit = api.loword(lparam)
            resize_cursors = {
                api.HTLEFT: api.IDC_SIZEWE,
                api.HTRIGHT: api.IDC_SIZEWE,
                api.HTTOP: api.IDC_SIZENS,
                api.HTBOTTOM: api.IDC_SIZENS,
                api.HTTOPLEFT: api.IDC_SIZENWSE,
                api.HTBOTTOMRIGHT: api.IDC_SIZENWSE,
                api.HTTOPRIGHT: api.IDC_SIZENESW,
                api.HTBOTTOMLEFT: api.IDC_SIZENESW,
            }
            if hit in resize_cursors:
                api.SetCursor(
                    api.LoadCursorW(None, ctypes.c_void_p(resize_cursors[hit]))
                )
                return 1
            if hit == api.HTCLIENT:
                self._apply_cursor()
                return 1
            return api.DefWindowProcW(hwnd, msg, wparam, lparam)
        if msg == api.WM_CLOSE:
            self._cb("hide")
            return 0
        if msg == api.WM_DESTROY:
            return 0
        return api.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ----------------------------------------------------------------- input
    def _apply_cursor(self) -> None:
        if self._hover in ("close", "reveal", "settings", "download", "upload", "retry") or (
            self._hover or ""
        ).startswith("btn"):
            api.SetCursor(api.LoadCursorW(None, ctypes.c_void_p(api.IDC_HAND)))
        else:
            api.SetCursor(api.LoadCursorW(None, ctypes.c_void_p(api.IDC_ARROW)))

    def _set_hover(self, key: str | None) -> None:
        if key != self._hover:
            self._hover = key
            self._invalidate()

    def _on_mouse_move(self, lparam: int) -> None:
        if not self._visible:
            return
        x = api.signed16(lparam & 0xFFFF)
        y = api.signed16((lparam >> 16) & 0xFFFF)
        self._set_hover(self._hit_test(x, y))
        if not self._tracking_leave:
            tme = api.TRACKMOUSEEVENT()
            tme.cbSize = ctypes.sizeof(api.TRACKMOUSEEVENT)
            tme.dwFlags = api.TME_LEAVE
            tme.hwndTrack = self.hwnd
            if api.TrackMouseEvent(ctypes.byref(tme)):
                self._tracking_leave = True

    def _on_lbutton_down(self, lparam: int) -> None:
        x = api.signed16(lparam & 0xFFFF)
        y = api.signed16((lparam >> 16) & 0xFFFF)
        key = self._hit_test(x, y)
        if key is None:
            if not self._ensure_layout()["show_header"]:
                # No header bar: dragging from any non-button area moves the popup.
                api.ReleaseCapture()
                api.SendMessageW(self.hwnd, api.WM_NCLBUTTONDOWN, api.HTCAPTION, 0)
            return
        if key == "header":
            api.ReleaseCapture()
            api.SendMessageW(self.hwnd, api.WM_NCLBUTTONDOWN, api.HTCAPTION, 0)
            return
        if key == "close":
            self._cb("hide")
        elif key == "reveal":
            self._cb("reveal")
        elif key.startswith("btn"):
            self._cb("answer", int(key[3:]) + 1)
        elif key == "settings":
            self._cb("open_settings")
        elif key == "download":
            self._cb("full_sync", False)
        elif key == "upload":
            self._cb("full_sync", True)
        elif key == "retry":
            self._cb("retry")

    def _on_deactivate(self) -> None:
        if not self._visible:
            return
        fn = self.callbacks.get("should_auto_hide")
        auto_hide = True
        if fn is not None:
            try:
                auto_hide = bool(fn())
            except Exception:
                auto_hide = True
        if auto_hide:
            self._deactivated_at = time.monotonic()
            self._cb("hide")

    def _on_key(self, vk: int, lparam: int) -> None:
        if lparam & 0x40000000:  # ignore auto-repeat
            return
        phase = self.state.phase
        if vk == api.VK_ESCAPE:
            self._cb("hide")
            return
        if vk in (api.VK_UP, api.VK_DOWN, api.VK_PRIOR, api.VK_NEXT):
            step = int(60 * window.window_scale(self.hwnd))
            if vk == api.VK_UP:
                self._scroll_by(-step)
            elif vk == api.VK_DOWN:
                self._scroll_by(step)
            elif vk == api.VK_PRIOR:
                self._scroll_by(-step * 4)
            else:
                self._scroll_by(step * 4)
            return
        if phase == "question":
            if vk in (api.VK_SPACE, api.VK_RETURN):
                self._cb("reveal")
            elif vk == api.VK_R:
                self._replay()
        elif phase == "answer":
            rating = None
            if api.VK_1 <= vk <= api.VK_4:
                rating = vk - api.VK_0
            elif api.VK_NUMPAD1 <= vk <= api.VK_NUMPAD4:
                rating = vk - api.VK_NUMPAD1 + 1
            elif vk == api.VK_SPACE:
                # Space defaults to Good (3) so tapping Space repeatedly
                # reveals and answers without moving off the space bar.
                rating = 3
            if rating is not None:
                self._cb("answer", rating)
            elif vk == api.VK_R:
                self._replay()
        elif phase == "finished":
            if vk in (api.VK_RETURN, api.VK_SPACE):
                self._cb("refresh")
            elif vk == api.VK_R:
                self._replay()
        elif phase == "login":
            if vk == api.VK_RETURN:
                self._cb("open_settings")
        elif phase == "error":
            if vk == api.VK_RETURN:
                self._cb("retry")
        elif phase == "fullsync":
            if vk == api.VK_D:
                self._cb("full_sync", False)
            elif vk == api.VK_U:
                self._cb("full_sync", True)

    def _replay(self) -> None:
        if self._current_audio:
            self._cb("audio", list(self._current_audio))

    def _scroll_by(self, delta: int) -> None:
        new = max(0, min(self._max_scroll, self._scroll + int(delta)))
        if new != self._scroll:
            self._scroll = new
            self._invalidate()

    # ----------------------------------------------------------------- layout
    def _ensure_layout(self) -> dict[str, Any]:
        if self._layout_cache is not None:
            return self._layout_cache
        if self.hwnd:
            rc = window.client_rect(self.hwnd)
            w, h = int(rc.right), int(rc.bottom)
        else:
            w, h = POPUP_WIDTH_DIP, POPUP_HEIGHT_DIP
        w = max(w, 10)
        h = max(h, 10)
        s = window.window_scale(self.hwnd)
        pad = int(10 * s)
        show_header = self._want_header()
        header_h = int(30 * s) if show_header else 0
        hint_h = int(16 * s)
        btn_h = int(32 * s)
        gap = int(5 * s)
        footer_h = int(6 * s) + btn_h + int(4 * s) + hint_h + int(4 * s)
        footer_top = h - footer_h
        body_top = (header_h + int(4 * s)) if show_header else int(6 * s)
        body = _RECT(pad, body_top, w - pad, footer_top - int(4 * s))
        close = (
            _RECT(w - int(26 * s), int(3 * s), w - int(4 * s), int(26 * s))
            if show_header
            else _RECT(0, 0, 0, 0)
        )
        hint = _RECT(pad, h - hint_h - int(3 * s), w - pad, h - int(3 * s))
        btn_top = footer_top + int(6 * s)
        hit: dict[str, RECT] = {}
        phase = self.state.phase
        if phase == "question":
            hit["reveal"] = _RECT(pad, btn_top, w - pad, btn_top + btn_h)
        elif phase == "answer":
            total = w - 2 * pad
            bw = (total - 3 * gap) // 4
            for i in range(4):
                left = pad + i * (bw + gap)
                hit[f"btn{i}"] = _RECT(left, btn_top, left + bw, btn_top + btn_h)
        elif phase == "fullsync":
            bw = (w - 2 * pad - gap) // 2
            hit["download"] = _RECT(pad, btn_top, pad + bw, btn_top + btn_h)
            hit["upload"] = _RECT(pad + bw + gap, btn_top, w - pad, btn_top + btn_h)
        elif phase == "login":
            hit["settings"] = _RECT(pad, btn_top, w - pad, btn_top + btn_h)
        elif phase == "error":
            hit["retry"] = _RECT(pad, btn_top, w - pad, btn_top + btn_h)
        if show_header:
            hit["close"] = close
            hit["header"] = _RECT(0, 0, max(0, close.left), header_h)
        lay = dict(
            show_header=show_header,
            w=w,
            h=h,
            s=s,
            pad=pad,
            header_h=header_h,
            footer_top=footer_top,
            btn_top=btn_top,
            btn_h=btn_h,
            gap=gap,
            body=body,
            close=close,
            hint=hint,
            hit=hit,
            phase=phase,
        )
        self._layout_cache = lay
        return lay

    def _hit_test(self, x: int, y: int) -> str | None:
        lay = self._ensure_layout()
        for key, r in lay["hit"].items():
            if r.left <= x < r.right and r.top <= y < r.bottom:
                return key
        return None

    # ------------------------------------------------------------------ GDI
    def _font(self, px: int, bold: bool = False) -> int:
        key = (max(8, int(px)), bool(bold))
        font = self._fonts.get(key)
        if font:
            return font
        weight = api.FW_BOLD if bold else api.FW_NORMAL
        font = int(
            api.CreateFontW(
                -key[0], 0, 0, 0, weight, 0, 0, 0, api.DEFAULT_CHARSET, 0, 0,
                api.CLEARTYPE_QUALITY, 0, "Microsoft YaHei UI",
            )
            or 0
        )
        if not font:
            font = int(
                api.CreateFontW(
                    -key[0], 0, 0, 0, weight, 0, 0, 0, api.DEFAULT_CHARSET, 0, 0,
                    api.CLEARTYPE_QUALITY, 0, "Segoe UI",
                )
                or 0
            )
        self._fonts[key] = font
        return font

    def _fill(self, dc: int, l: int, t: int, r: int, b: int, color: int) -> None:
        rc = RECT(int(l), int(t), int(r), int(b))
        brush = api.CreateSolidBrush(color)
        api.FillRect(dc, ctypes.byref(rc), brush)
        api.DeleteObject(brush)

    def _fill_rect(self, dc: int, rect: RECT, color: int) -> None:
        brush = api.CreateSolidBrush(color)
        api.FillRect(dc, ctypes.byref(rect), brush)
        api.DeleteObject(brush)

    def _round_rect(
        self,
        dc: int,
        rect: RECT,
        radius: int,
        fill: int,
        border: int,
        border_w: int = 1,
    ) -> None:
        brush = api.CreateSolidBrush(fill)
        pen = api.CreatePen(api.PS_SOLID, max(1, int(border_w)), border)
        old_brush = api.SelectObject(dc, brush)
        old_pen = api.SelectObject(dc, pen)
        try:
            api.RoundRect(
                dc, rect.left, rect.top, rect.right, rect.bottom, radius * 2, radius * 2
            )
        finally:
            api.SelectObject(dc, old_brush)
            api.SelectObject(dc, old_pen)
            api.DeleteObject(brush)
            api.DeleteObject(pen)

    def _draw_text(
        self, dc: int, text: str, rect: RECT, flags: int, color: int, font: int
    ) -> RECT:
        old = api.SelectObject(dc, font)
        api.SetBkMode(dc, api.TRANSPARENT)
        api.SetTextColor(dc, color)
        r = RECT(rect.left, rect.top, rect.right, rect.bottom)
        api.DrawTextW(dc, text, -1, ctypes.byref(r), flags)
        api.SelectObject(dc, old)
        return r

    def _text_height(
        self, dc: int, text: str, width: int, font: int, flags: int
    ) -> int:
        old = api.SelectObject(dc, font)
        r = RECT(0, 0, max(1, int(width)), 0)
        api.DrawTextW(dc, text, -1, ctypes.byref(r), flags | api.DT_CALCRECT)
        api.SelectObject(dc, old)
        return max(1, int(r.bottom - r.top))

    def _text_width(self, dc: int, text: str, font: int) -> int:
        if not text:
            return 0
        old = api.SelectObject(dc, font)
        size = api.SIZE()
        api.GetTextExtentPoint32W(dc, text, len(text), ctypes.byref(size))
        api.SelectObject(dc, old)
        return int(size.cx)

    # ----------------------------------------------------------------- paint
    def _on_paint(self, hwnd: int) -> None:
        ps = api.PAINTSTRUCT()
        dc = api.BeginPaint(hwnd, ctypes.byref(ps))
        try:
            rc = window.client_rect(hwnd)
            w, h = int(rc.right), int(rc.bottom)
            if w <= 0 or h <= 0:
                return
            mem = api.CreateCompatibleDC(dc)
            bmp = api.CreateCompatibleBitmap(dc, w, h)
            old = api.SelectObject(mem, bmp)
            try:
                self._paint(mem, w, h)
            finally:
                api.BitBlt(dc, 0, 0, w, h, mem, 0, 0, api.SRCCOPY)
                api.SelectObject(mem, old)
                api.DeleteObject(bmp)
                api.DeleteDC(mem)
        finally:
            api.EndPaint(hwnd, ctypes.byref(ps))

    def _paint(self, dc: int, w: int, h: int) -> None:
        lay = self._ensure_layout()
        s = lay["s"]
        pad = lay["pad"]
        st = self.state
        phase = st.phase

        self._fill(dc, 0, 0, w, h, COL_BG)
        self._fill(dc, 0, 0, w, 1, COL_BORDER)
        self._fill(dc, 0, h - 1, w, h, COL_BORDER)
        self._fill(dc, 0, 0, 1, h, COL_BORDER)
        self._fill(dc, w - 1, 0, w, h, COL_BORDER)

        header_h = lay["header_h"]
        if not lay["show_header"]:
            self._paint_body_and_footer(dc, lay, st, w, h, s, pad)
            return
        self._fill(dc, 1, 1, w - 1, header_h - 1, COL_HEADER_BG)
        self._fill(dc, 1, header_h - 1, w - 1, header_h, COL_BORDER)

        close = lay["close"]
        title_font = self._font(int(12 * s), True)
        small_font = self._font(int(11 * s), False)
        counts = (
            f"新 {st.counts[0]} · 学 {st.counts[1]} · 复 {st.counts[2]}"
            if phase in ("question", "answer", "finished")
            else ""
        )
        counts_w = self._text_width(dc, counts, small_font) if counts else 0
        header_text_bottom = header_h - int(5 * s)
        counts_rect = _RECT(
            max(pad, close.left - counts_w - int(8 * s)) if counts else close.left,
            int(1 * s),
            close.left - int(4 * s),
            header_text_bottom,
        )
        if counts:
            self._draw_text(
                dc,
                counts,
                counts_rect,
                api.DT_SINGLELINE | api.DT_VCENTER | api.DT_RIGHT | api.DT_NOPREFIX,
                COL_MUTED,
                small_font,
            )
        kind = st.kind if phase in ("question", "answer") else ""
        badge_font = self._font(int(11 * s), True)
        badge_w = self._text_width(dc, kind, badge_font) if kind else 0
        title = st.deck_name or "Anki 托盘复习"
        title_max_right = max(
            pad + 10,
            counts_rect.left
            - (badge_w + int(14 * s) if badge_w else int(6 * s)),
        )
        title_rect = _RECT(pad, int(1 * s), title_max_right, header_text_bottom)
        self._draw_text(
            dc,
            title,
            title_rect,
            api.DT_SINGLELINE
            | api.DT_VCENTER
            | api.DT_LEFT
            | api.DT_END_ELLIPSIS
            | api.DT_NOPREFIX,
            COL_TEXT,
            title_font,
        )
        if kind:
            color = KIND_COLORS.get(kind, COL_TEXT)
            title_w = self._text_width(dc, title, title_font)
            avail = max(0, (counts_rect.left - pad) - badge_w - int(14 * s))
            badge_x = pad + min(title_w, avail) + int(6 * s)
            badge_rect = _RECT(
                badge_x, int(1 * s), badge_x + badge_w, header_text_bottom
            )
            self._draw_text(
                dc,
                kind,
                badge_rect,
                api.DT_SINGLELINE
                | api.DT_VCENTER
                | api.DT_LEFT
                | api.DT_NOPREFIX,
                color,
                badge_font,
            )
            uy = header_h - int(8 * s)
            self._fill(
                dc,
                badge_x,
                uy,
                badge_x + badge_w,
                uy + max(1, int(1.5 * s)),
                color,
            )
        if self._hover == "close":
            self._fill_rect(dc, close, COL_DIVIDER)
        self._draw_text(
            dc,
            "×",
            close,
            api.DT_SINGLELINE
            | api.DT_VCENTER
            | api.DT_CENTER
            | api.DT_NOPREFIX,
            COL_MUTED,
            self._font(int(13 * s), False),
        )

        self._paint_body_and_footer(dc, lay, st, w, h, s, pad)

    def _paint_body_and_footer(self, dc, lay, st, w, h, s, pad) -> None:
        phase = st.phase
        body = lay["body"]
        flags = api.DT_WORDBREAK | api.DT_NOPREFIX | api.DT_EDITCONTROL
        if phase == "question":
            self._paint_question(dc, st, body, s, flags)
        elif phase == "answer":
            self._paint_answer(dc, st, body, s, flags)
        else:
            self._max_scroll = 0
            self._paint_status_phase(dc, st, body, s, flags)

        self._paint_footer_buttons(dc, lay, st)
        self._paint_hint(dc, lay, st)

    @staticmethod
    def _plain_styled(text: str) -> tuple[StyledLine, ...]:
        return tuple(
            StyledLine(line, "normal")
            for line in (text or "").splitlines()
            if line.strip()
        )

    def _styled_spec(self, role: str, answer_phase: bool, s: float) -> tuple[int, int, int]:
        if role == "word":
            # headword: larger and bold
            px = int(22 * s)
            return self._font(px, True), COL_TEXT, px
        if role == "aux":
            # metadata such as "Word List 12", "Eudic", deck level labels
            px = int(10 * s)
            return self._font(px, False), COL_SOFT, px
        size = 14 if answer_phase else 15
        px = int(size * s)
        return self._font(px, False), COL_TEXT, px

    def _layout_ruby_line(
        self,
        dc,
        segments,
        width: int,
        base_font: int,
        reading_font: int,
        color: int,
        reading_color: int,
        flags: int,
        s: float,
    ):
        """Lay out a ruby-annotated line with readings drawn above their base."""
        base_h = max(
            1, self._text_height(dc, "漢Ag", max(width, 1), base_font, flags)
        )
        reading_h = max(
            1, self._text_height(dc, "か", max(width, 1), reading_font, flags)
        )
        atoms: list[tuple[str, str, bool, int]] = []
        for seg in segments:
            text = getattr(seg, "text", "") or ""
            reading = getattr(seg, "reading", "") or ""
            if not text and not reading:
                continue
            if reading:
                bw = self._text_width(dc, text, base_font)
                rw = self._text_width(dc, reading, reading_font)
                atoms.append((text, reading, True, max(bw, rw)))
            else:
                for piece in _RUBY_ATOM_RE.findall(text):
                    atoms.append(
                        (piece, "", False, self._text_width(dc, piece, base_font))
                    )
        rows: list[dict[str, Any]] = []
        cur_atoms: list[tuple[int, str, str, bool, int]] = []
        cur_x = 0
        cur_has_ruby = False

        def flush_row() -> None:
            nonlocal cur_atoms, cur_x, cur_has_ruby
            if not cur_atoms:
                return
            rows.append(
                {
                    "atoms": cur_atoms,
                    "has_ruby": cur_has_ruby,
                    "height": base_h + (reading_h if cur_has_ruby else 0),
                }
            )
            cur_atoms = []
            cur_x = 0
            cur_has_ruby = False

        for text, reading, is_ruby, w in atoms:
            if not is_ruby and not text.strip() and not cur_atoms:
                continue  # no leading space on a wrapped row
            if cur_atoms and cur_x + w > width:
                flush_row()
                if not is_ruby and not text.strip():
                    continue
            cur_atoms.append((cur_x, text, reading, is_ruby, w))
            cur_x += w
            if is_ruby:
                cur_has_ruby = True
        flush_row()
        row_gap = max(1, int(2 * s))
        height = sum(row["height"] for row in rows) + row_gap * max(0, len(rows) - 1)
        return {
            "rows": rows,
            "base_h": base_h,
            "reading_h": reading_h,
            "row_gap": row_gap,
            "base_font": base_font,
            "reading_font": reading_font,
            "color": color,
            "reading_color": reading_color,
            "height": max(1, height),
        }

    def _draw_ruby_layout(self, dc, layout, left: int, top: int) -> None:
        y = top
        base_h = layout["base_h"]
        reading_h = layout["reading_h"]
        base_flags = api.DT_SINGLELINE | api.DT_NOPREFIX
        rows = layout["rows"]
        for idx, row in enumerate(rows):
            has_ruby = row["has_ruby"]
            base_top = y + (reading_h if has_ruby else 0)
            for x, text, reading, is_ruby, w in row["atoms"]:
                if is_ruby and reading:
                    rect_r = _RECT(left + x, y, left + x + w, y + reading_h + 1)
                    self._draw_text(
                        dc, reading, rect_r, base_flags | api.DT_CENTER,
                        layout["reading_color"], layout["reading_font"],
                    )
                rect_b = _RECT(
                    left + x, base_top, left + x + w + 2, base_top + base_h + 1
                )
                flags = base_flags | (api.DT_CENTER if is_ruby else api.DT_LEFT)
                self._draw_text(
                    dc, text, rect_b, flags, layout["color"], layout["base_font"]
                )
            y += row["height"]
            if idx < len(rows) - 1:
                y += layout["row_gap"]

    def _measure_styled(
        self,
        dc,
        lines,
        width: int,
        s: float,
        flags: int,
        answer_phase: bool,
        muted: bool = False,
        gap_dip: float = BLOCK_GAP_DIP,
    ):
        items: list[tuple[str, int, int, int, int, Any]] = []
        total = 0
        prev_block = ""
        for line in lines:
            segments = ()
            if isinstance(line, str):
                text, role = line, "normal"
            elif isinstance(line, (tuple, list)):
                text = line[0] if line else ""
                role = line[1] if len(line) > 1 else "normal"
            else:
                text = getattr(line, "text", "")
                role = getattr(line, "role", "normal")
                segments = getattr(line, "segments", ()) or ()
            if not text:
                continue
            if muted:
                # answer-phase front summary: keep the headword recognisable
                if role == "word":
                    px = int(15 * s)
                    font = self._font(px, True)
                    color = COL_MUTED
                elif role == "aux":
                    px = int(10 * s)
                    font = self._font(px, False)
                    color = COL_SOFT
                else:
                    px = int(11 * s)
                    font = self._font(px, False)
                    color = COL_MUTED
            else:
                font, color, px = self._styled_spec(role, answer_phase, s)
            ruby_layout = None
            if any(getattr(seg, "reading", "") for seg in segments):
                reading_px = max(8, int(round(px * 0.62)))
                reading_font = self._font(reading_px, False)
                reading_color = COL_SOFT if muted else COL_MUTED
                ruby_layout = self._layout_ruby_line(
                    dc, segments, width, font, reading_font, color,
                    reading_color, flags, s,
                )
                height = ruby_layout["height"]
            else:
                height = self._text_height(dc, text, width, font, flags)
            block = classify_line_block(role, text)
            gap = int(gap_dip * s) if prev_block and block != prev_block else 0
            prev_block = block
            items.append((text, font, color, height, gap, ruby_layout))
            total += gap + height
        return items, total

    def _draw_styled(self, dc, items, body, top_y: int, flags: int) -> None:
        saved = api.SaveDC(dc)
        api.IntersectClipRect(dc, body.left, body.top, body.right, body.bottom)
        y = top_y
        for text, font, color, height, gap, ruby_layout in items:
            y += gap
            if ruby_layout is not None:
                self._draw_ruby_layout(dc, ruby_layout, body.left, int(y))
            else:
                rect = _RECT(body.left, y, body.right, y + height + 4)
                self._draw_text(dc, text, rect, flags, color, font)
            y += height
        api.RestoreDC(dc, saved)

    def _paint_question(self, dc, st, body, s, flags) -> None:
        lines = st.question_lines or self._plain_styled(st.question)
        if not lines:
            lines = (StyledLine("（此卡片没有可显示的文本）", "normal"),)
        width = body.right - body.left
        body_h = body.bottom - body.top
        items, total = self._measure_styled(
            dc, lines, width, s, flags, answer_phase=False
        )
        if total > body_h:
            items, total = self._measure_styled(
                dc, lines, width, s, flags, answer_phase=False,
                gap_dip=BLOCK_GAP_FALLBACK_DIP,
            )
        if total > body_h:
            items, total = self._measure_styled(
                dc, lines, width, s, flags, answer_phase=False, gap_dip=0
            )
        self._max_scroll = max(0, total - body_h)
        self._scroll = max(0, min(self._scroll, self._max_scroll))
        self._draw_styled(dc, items, body, body.top - self._scroll, flags)

    def _paint_answer(self, dc, st, body, s, flags) -> None:
        width = body.right - body.left
        q_lines = st.question_lines if st.question else ()
        if not q_lines and st.question:
            q_lines = self._plain_styled(st.question)
        a_lines = st.answer_lines or self._plain_styled(st.answer)
        if not a_lines:
            a_lines = (StyledLine("（此卡片没有可显示的文本）", "normal"),)
        q_items, q_total = (
            self._measure_styled(
                dc, q_lines, width, s, flags, answer_phase=True, muted=True
            )
            if q_lines
            else ([], 0)
        )
        a_items, a_total = self._measure_styled(
            dc, a_lines, width, s, flags, answer_phase=True
        )
        sep = int(8 * s)
        div_h = 1
        total = q_total + ((sep * 2 + div_h) if q_items else 0) + a_total
        body_h = body.bottom - body.top
        if total > body_h:
            # Tighter block gaps first, so long cards stay on one screen.
            q_items, q_total = (
                self._measure_styled(
                    dc, q_lines, width, s, flags, answer_phase=True,
                    muted=True, gap_dip=BLOCK_GAP_FALLBACK_DIP,
                )
                if q_lines
                else ([], 0)
            )
            a_items, a_total = self._measure_styled(
                dc, a_lines, width, s, flags, answer_phase=True,
                gap_dip=BLOCK_GAP_FALLBACK_DIP,
            )
            total = q_total + ((sep * 2 + div_h) if q_items else 0) + a_total
        if total > body_h:
            # Last resort: no extra block gaps, matching the original density.
            q_items, q_total = (
                self._measure_styled(
                    dc, q_lines, width, s, flags, answer_phase=True,
                    muted=True, gap_dip=0,
                )
                if q_lines
                else ([], 0)
            )
            a_items, a_total = self._measure_styled(
                dc, a_lines, width, s, flags, answer_phase=True, gap_dip=0
            )
            total = q_total + ((sep * 2 + div_h) if q_items else 0) + a_total
        self._max_scroll = max(0, total - body_h)
        self._scroll = max(0, min(self._scroll, self._max_scroll))
        y = body.top - self._scroll
        if q_items:
            self._draw_styled(dc, q_items, body, y, flags)
            y += q_total
            saved = api.SaveDC(dc)
            api.IntersectClipRect(dc, body.left, body.top, body.right, body.bottom)
            self._fill(
                dc,
                body.left,
                int(y + sep),
                body.right,
                int(y + sep + div_h),
                COL_DIVIDER,
            )
            api.RestoreDC(dc, saved)
            y += sep * 2 + div_h
        self._draw_styled(dc, a_items, body, y, flags)

    def _paint_status_phase(self, dc, st, body, s, flags) -> None:
        phase = st.phase
        if phase == "finished":
            title = "今日复习完成"
            detail = st.message or "当前牌组没有到期卡片。\n按 Enter 重新检查 · Esc 隐藏"
        elif phase == "loading":
            title = "请稍候…"
            detail = st.message or "正在处理…"
        elif phase == "login":
            title = "需要登录 AnkiWeb"
            detail = st.message or "请在设置中填写 AnkiWeb 账号并登录。"
        elif phase == "fullsync":
            title = "需要全量同步"
            detail = (
                (st.message or "本地与云端数据不一致。")
                + "\n请选择从云端下载，或用本地数据覆盖云端。"
            )
        elif phase == "error":
            title = "出错了"
            detail = st.message or "未知错误"
        else:
            title = "Anki 托盘复习"
            detail = "点击托盘图标或按全局热键开始复习"
        tfont = self._font(int(15 * s), True)
        dfont = self._font(int(12 * s), False)
        width = body.right - body.left
        t_h = self._text_height(dc, title, width, tfont, flags)
        d_h = self._text_height(dc, detail, width, dfont, flags)
        gap = int(8 * s)
        total = t_h + gap + d_h
        top = body.top + max(0, (body.bottom - body.top - total) // 2 - int(8 * s))
        self._draw_text(
            dc,
            title,
            _RECT(body.left, top, body.right, top + t_h + 4),
            flags | api.DT_CENTER,
            COL_TEXT,
            tfont,
        )
        self._draw_text(
            dc,
            detail,
            _RECT(body.left, top + t_h + gap, body.right, top + t_h + gap + d_h + 4),
            flags | api.DT_CENTER,
            COL_MUTED,
            dfont,
        )

    def _paint_footer_buttons(self, dc, lay, st) -> None:
        hit = lay["hit"]
        s = lay["s"]
        phase = st.phase
        if phase == "question":
            self._paint_button(
                dc,
                hit["reveal"],
                "显示答案    空格",
                "primary",
                self._hover == "reveal",
                s,
            )
        elif phase == "answer":
            names = ("重来", "困难", "良好", "简单")
            for i in range(4):
                interval = st.labels[i] if i < len(st.labels) else ""
                self._paint_answer_button(
                    dc,
                    hit[f"btn{i}"],
                    str(i + 1),
                    names[i],
                    interval,
                    i,
                    self._hover == f"btn{i}",
                    s,
                )
        elif phase == "fullsync":
            self._paint_button(
                dc,
                hit["download"],
                "从云端下载（D）",
                "primary",
                self._hover == "download",
                s,
            )
            self._paint_button(
                dc,
                hit["upload"],
                "上传本地（U）",
                "secondary",
                self._hover == "upload",
                s,
            )
        elif phase == "login":
            self._paint_button(
                dc,
                hit["settings"],
                "打开设置（Enter）",
                "primary",
                self._hover == "settings",
                s,
            )
        elif phase == "error":
            self._paint_button(
                dc,
                hit["retry"],
                "重试（Enter）",
                "secondary",
                self._hover == "retry",
                s,
            )

    def _paint_button(self, dc, rect, title, kind, hover, s) -> None:
        radius = int(5 * s)
        if kind == "primary":
            bg = COL_ACCENT_HOVER if hover else COL_ACCENT
            self._round_rect(dc, rect, radius, bg, bg, 1)
            fg = api.rgb(255, 255, 255)
        else:
            bg = COL_ACCENT_SOFT if hover else COL_BG
            border = COL_ACCENT if hover else COL_BORDER
            self._round_rect(dc, rect, radius, bg, border, int(max(1, round(s))))
            fg = COL_TEXT
        font = self._font(int(12 * s), True)
        self._draw_text(
            dc,
            title,
            rect,
            api.DT_SINGLELINE
            | api.DT_VCENTER
            | api.DT_CENTER
            | api.DT_NOPREFIX,
            fg,
            font,
        )

    def _paint_answer_button(
        self, dc, rect, num, name, interval, idx, hover, s
    ) -> None:
        # flat single-line pill: "1 重来" left, interval right
        bg, fg, hover_bg = BTN_COLORS[idx]
        fill = hover_bg if hover else bg
        self._round_rect(dc, rect, int(4 * s), fill, fill, 1)
        pad_x = int(7 * s)
        tfont = self._font(int(12 * s), True)
        sfont = self._font(int(10 * s), False)
        text = f"{num} {name}"
        if interval:
            iw = self._text_width(dc, interval, sfont)
            title_rect = _RECT(
                rect.left + pad_x,
                rect.top,
                max(rect.left + pad_x + 10, rect.right - pad_x - iw - int(4 * s)),
                rect.bottom,
            )
            interval_rect = _RECT(
                rect.right - pad_x - iw, rect.top, rect.right - pad_x, rect.bottom
            )
            self._draw_text(
                dc,
                text,
                title_rect,
                api.DT_SINGLELINE
                | api.DT_VCENTER
                | api.DT_LEFT
                | api.DT_NOPREFIX,
                fg,
                tfont,
            )
            self._draw_text(
                dc,
                interval,
                interval_rect,
                api.DT_SINGLELINE
                | api.DT_VCENTER
                | api.DT_RIGHT
                | api.DT_NOPREFIX,
                fg,
                sfont,
            )
        else:
            self._draw_text(
                dc,
                text,
                rect,
                api.DT_SINGLELINE
                | api.DT_VCENTER
                | api.DT_CENTER
                | api.DT_NOPREFIX,
                fg,
                tfont,
            )

    def _paint_hint(self, dc, lay, st) -> None:
        s = lay["s"]
        hint_rect = lay["hint"]
        font = self._font(int(10 * s), False)
        hints = {
            "question": "空格 显示答案 · R 重播 · Esc 隐藏",
            "answer": "空格/3 良好 · 1-4 作答 · R 重播 · Esc 隐藏",
            "finished": "Enter 重新检查 · Esc 隐藏",
            "login": "Enter 打开设置 · Esc 隐藏",
            "error": "Enter 重试 · Esc 隐藏",
            "fullsync": "D 下载 · U 上传 · Esc 隐藏",
            "loading": "",
            "idle": "Esc 隐藏",
        }
        hint = hints.get(st.phase, "")
        hint_w = self._text_width(dc, hint, font)
        if hint:
            hr = _RECT(
                hint_rect.right - hint_w - int(2 * s),
                hint_rect.top,
                hint_rect.right,
                hint_rect.bottom,
            )
            self._draw_text(
                dc,
                hint,
                hr,
                api.DT_SINGLELINE
                | api.DT_VCENTER
                | api.DT_RIGHT
                | api.DT_NOPREFIX,
                COL_SOFT,
                font,
            )
        status = st.status_line or ""
        if status:
            sr = _RECT(
                hint_rect.left,
                hint_rect.top,
                max(
                    hint_rect.left + 20,
                    hint_rect.right - (hint_w + int(12 * s) if hint else 0),
                ),
                hint_rect.bottom,
            )
            self._draw_text(
                dc,
                status,
                sr,
                api.DT_SINGLELINE
                | api.DT_VCENTER
                | api.DT_LEFT
                | api.DT_END_ELLIPSIS
                | api.DT_NOPREFIX,
                COL_MUTED,
                font,
            )
