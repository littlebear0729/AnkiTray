"""Application configuration with DPAPI-protected optional password storage."""
from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes as wt
import json
import logging
import os
import tempfile
import threading
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import paths

logger = logging.getLogger(__name__)

DEFAULT_ENDPOINT = "https://sync.ankiweb.net/"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", wt.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _in_blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buf = ctypes.create_string_buffer(data, len(data))
    blob = _DataBlob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def dpapi_protect(data: bytes) -> bytes:
    """Encrypt bytes for the current Windows user (DPAPI)."""
    if os.name != "nt":
        raise OSError("DPAPI is only available on Windows")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.c_wchar_p,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wt.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    blob_in, _buf = _in_blob(data)
    blob_out = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(blob_in),
        "AnkiTray",
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "CryptProtectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def dpapi_unprotect(data: bytes) -> bytes:
    """Decrypt bytes previously produced by :func:`dpapi_protect`."""
    if os.name != "nt":
        raise OSError("DPAPI is only available on Windows")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(ctypes.c_wchar_p),
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wt.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wt.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    blob_in, _buf = _in_blob(data)
    blob_out = _DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(blob_in),
        None,
        None,
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(blob_out),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "CryptUnprotectData failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


@dataclass
class Config:
    username: str = ""
    hkey: str = ""
    endpoint: str = ""
    remember_password: bool = False
    password_enc: str = ""
    deck_name: str = ""
    hotkey: str = "Ctrl+Alt+Space"
    auto_hide: bool = True
    show_header: bool = True
    autostart: bool = False
    sync_interval_min: int = 10
    idle_close_sec: int = 600
    window_x: int = -1
    window_y: int = -1
    window_w: int = -1
    window_h: int = -1

    def __post_init__(self) -> None:
        self._lock = threading.RLock()
        self._path: Path | None = None

    # ---- persistence -------------------------------------------------
    @classmethod
    def load(cls, path: str | Path | None = None) -> "Config":
        p = Path(path) if path is not None else paths.config_path()
        cfg = cls()
        cfg._path = p
        if p.exists():
            raw = json.loads(p.read_text(encoding="utf-8"))
            known = {f.name for f in fields(cls)}
            for key, value in raw.items():
                if key in known:
                    setattr(cfg, key, value)
        return cfg

    def save(self, path: str | Path | None = None) -> None:
        with self._lock:
            p = Path(path) if path is not None else (self._path or paths.config_path())
            self._path = p
            payload = json.dumps(asdict(self), ensure_ascii=False, indent=2)
            p.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix="config.", suffix=".tmp", dir=str(p.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(payload)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, p)
            finally:
                try:
                    if os.path.exists(tmp):
                        os.unlink(tmp)
                except OSError:
                    pass

    # ---- helpers -----------------------------------------------------
    @property
    def has_auth(self) -> bool:
        return bool(self.hkey)

    def resolved_endpoint(self) -> str:
        return (self.endpoint or "").strip() or DEFAULT_ENDPOINT

    def get_password(self) -> str:
        """Return decrypted password, or '' if unavailable."""
        with self._lock:
            enc = self.password_enc
        if not enc:
            return ""
        try:
            return dpapi_unprotect(base64.b64decode(enc.encode("ascii"))).decode("utf-8")
        except Exception:
            logger.warning("failed to decrypt saved password")
            return ""

    def set_password(self, password: str | None) -> None:
        with self._lock:
            if not password:
                self.password_enc = ""
                self.remember_password = False
                return
            enc = dpapi_protect(password.encode("utf-8"))
            self.password_enc = base64.b64encode(enc).decode("ascii")
            self.remember_password = True

    def update_window_position(self, x: int, y: int) -> None:
        with self._lock:
            if self.window_x == x and self.window_y == y:
                return
            self.window_x = int(x)
            self.window_y = int(y)
        try:
            self.save()
        except Exception:
            logger.exception("failed to save window position")

    def update_window_size(self, w: int, h: int) -> None:
        with self._lock:
            if self.window_w == w and self.window_h == h:
                return
            self.window_w = int(w)
            self.window_h = int(h)
        try:
            self.save()
        except Exception:
            logger.exception("failed to save window size")

    def set_autostart_flag(self, enabled: bool) -> None:
        with self._lock:
            self.autostart = bool(enabled)
        try:
            self.save()
        except Exception:
            logger.exception("failed to save autostart flag")
