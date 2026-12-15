"""Global hotkey parsing and registration (only used to summon/hide the popup)."""
from __future__ import annotations

import logging
from typing import Optional

from . import api

logger = logging.getLogger(__name__)

HOTKEY_ID = 1

_MODIFIERS = {
    "ctrl": api.MOD_CONTROL,
    "control": api.MOD_CONTROL,
    "alt": api.MOD_ALT,
    "shift": api.MOD_SHIFT,
    "win": api.MOD_WIN,
    "meta": api.MOD_WIN,
    "super": api.MOD_WIN,
}

_KEYS = {
    "space": api.VK_SPACE,
    "tab": api.VK_TAB,
    "enter": api.VK_RETURN,
    "return": api.VK_RETURN,
    "esc": api.VK_ESCAPE,
    "escape": api.VK_ESCAPE,
    "insert": 0x2D,
    "delete": 0x2E,
    "del": 0x2E,
    "home": api.VK_HOME,
    "end": api.VK_END,
    "pageup": api.VK_PRIOR,
    "pagedown": api.VK_NEXT,
    "up": api.VK_UP,
    "down": api.VK_DOWN,
    "left": api.VK_LEFT,
    "right": api.VK_RIGHT,
    "`": 0xC0,
    "-": 0xBD,
    "=": 0xBB,
    "[" : 0xDB,
    "]": 0xDD,
    ";": 0xBA,
    "'": 0xDE,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    "\\": 0xDC,
}
for _i in range(1, 13):
    _KEYS[f"f{_i}"] = api.VK_F1 + (_i - 1)


def parse_hotkey(text: str | None) -> Optional[tuple[int, int]]:
    """Parse e.g. 'Ctrl+Alt+Space' into (modifiers, virtual_key). None if invalid/empty."""
    raw = (text or "").strip().replace("＋", "+")
    if not raw:
        return None
    parts = [p.strip() for p in raw.split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    vk = None
    for part in parts:
        low = part.lower()
        if low in _MODIFIERS:
            mods |= _MODIFIERS[low]
            continue
        if vk is not None:
            return None
        if low in _KEYS:
            vk = _KEYS[low]
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        else:
            return None
    if vk is None or mods == 0:
        return None
    return mods, vk


class HotkeyManager:
    def __init__(self, hwnd: int) -> None:
        self.hwnd = hwnd
        self._registered: Optional[tuple[int, int]] = None

    def apply(self, text: str | None) -> bool:
        """(Re)register the hotkey. Empty text disables it and returns True."""
        self.clear()
        raw = (text or "").strip()
        if not raw:
            return True
        parsed = parse_hotkey(raw)
        if parsed is None:
            logger.warning("invalid hotkey: %r", raw)
            return False
        mods, vk = parsed
        ok = bool(api.RegisterHotKey(self.hwnd, HOTKEY_ID, mods | api.MOD_NOREPEAT, vk))
        if not ok:
            logger.warning("RegisterHotKey failed for %r (error %s)", raw, __import__("ctypes").get_last_error())
            return False
        self._registered = (mods, vk)
        return True

    def clear(self) -> None:
        if self._registered is not None:
            try:
                api.UnregisterHotKey(self.hwnd, HOTKEY_ID)
            except Exception:
                pass
            self._registered = None
