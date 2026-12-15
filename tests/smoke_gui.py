"""End-to-end GUI smoke test (run manually): python tests/smoke_gui.py

Seeds an isolated collection, launches the real app, drives it via window
messages (Space / 3 / 4), captures screenshots, checks the review log and
reports RSS. Uses ANKI_TRAY_HOME so the user's real data is never touched.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import shutil
import struct
import subprocess
import sys
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOME = Path(os.environ.get("ANKI_TRAY_SMOKE_HOME", r"C:\tmp\ankitray_smoke"))
SHOTS = HOME / "shots"

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
user32.FindWindowW.restype = wt.HWND
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.PostMessageW.restype = wt.BOOL
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.IsWindowVisible.restype = wt.BOOL
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowRect.restype = wt.BOOL

WM_KEYDOWN = 0x0100
WM_CLOSE = 0x0010
WM_APP_SHOW = 0x8003
VK_SPACE = 0x20
VK_3 = 0x33
VK_4 = 0x34


def make_wav(path: Path) -> None:
    rate = 8000
    seconds = 0.25
    frames = int(rate * seconds)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        data = b"".join(
            struct.pack("<h", int(3000 * math.sin(2 * math.pi * 440 * i / rate)))
            for i in range(frames)
        )
        w.writeframes(data)


def seed() -> None:
    shutil.rmtree(HOME, ignore_errors=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    col_dir = HOME / "local" / "collection"
    col_dir.mkdir(parents=True, exist_ok=True)
    from anki.collection import Collection

    col = Collection(str(col_dir / "collection.anki2"))
    model = col.models.by_name("Basic")
    note = col.new_note(model)
    note["Front"] = "apple [sound:beep.wav]"
    note["Back"] = "苹果<br>a common fruit"
    col.add_note(note, col.decks.id("Default"))
    note2 = col.new_note(model)
    note2["Front"] = "banana"
    note2["Back"] = "香蕉"
    col.add_note(note2, col.decks.id("Default"))
    media_dir = Path(col.media.dir())
    make_wav(media_dir / "beep.wav")
    col.close()
    (HOME / "config.json").write_text(
        json.dumps({"idle_close_sec": 30}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


class _BMIH(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
        ("biPlanes", ctypes.c_ushort), ("biBitCount", ctypes.c_ushort),
        ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", ctypes.c_long), ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
    ]


class _BMI(ctypes.Structure):
    _fields_ = [("bmiHeader", _BMIH), ("bmiColors", wt.DWORD * 3)]


user32.PrintWindow.argtypes = [wt.HWND, ctypes.c_void_p, wt.UINT]
user32.PrintWindow.restype = wt.BOOL
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = ctypes.c_void_p
user32.ReleaseDC.argtypes = [wt.HWND, ctypes.c_void_p]
user32.ReleaseDC.restype = ctypes.c_int
user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteObject.restype = ctypes.c_int
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.restype = ctypes.c_int
gdi32.GetDIBits.argtypes = [
    ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT, ctypes.c_void_p,
    ctypes.POINTER(_BMI), wt.UINT,
]
gdi32.GetDIBits.restype = ctypes.c_int


def shot(hwnd, name: str) -> None:
    """Capture window client area via PrintWindow (works without desktop focus)."""
    rc = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rc))
    w, h = rc.right, rc.bottom
    hdc = user32.GetDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    old = gdi32.SelectObject(mem, bmp)
    ok = user32.PrintWindow(hwnd, mem, 1)  # PW_CLIENTONLY
    bmi = _BMI()
    bmi.bmiHeader.biSize = ctypes.sizeof(_BMIH)
    bmi.bmiHeader.biWidth = w
    bmi.bmiHeader.biHeight = -h  # top-down
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bmi), 0)
    gdi32.SelectObject(mem, old)
    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(hwnd, hdc)
    from PIL import Image

    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    out = SHOTS / name
    img.save(out)
    print(f"screenshot {name}: {img.size} PrintWindow={int(bool(ok))}")


def wait_for(fn, timeout=15.0, interval=0.1):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = fn()
        if value:
            return value
        time.sleep(interval)
    return None


def make_driver_dpi_aware() -> None:
    """Match the app's DPI awareness so window rects/PrintWindow use physical pixels."""
    try:
        fn = user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]
        fn.restype = wt.BOOL
        if fn(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        sc = ctypes.WinDLL("shcore")
        sc.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        if sc.SetProcessDpiAwareness(2) == 0:
            return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def main() -> int:
    import psutil

    make_driver_dpi_aware()
    seed()
    env = os.environ.copy()
    env["ANKI_TRAY_HOME"] = str(HOME)
    env["ANKI_TRAY_CONSOLE"] = "1"
    log_path = HOME / "proc.log"
    log_file = open(log_path, "w", encoding="utf-8")
    exe = os.environ.get("ANKI_TRAY_APP_EXE", "").strip()
    cmd = [exe] if exe else [sys.executable, "-u", str(ROOT / "run.pyw")]
    proc = subprocess.Popen(cmd, env=env, stdout=log_file, stderr=subprocess.STDOUT)
    try:
        p = psutil.Process(proc.pid)
        hidden = wait_for(lambda: user32.FindWindowW("AnkiTrayHidden", None), 15)
        if not hidden:
            print("FAIL: hidden window not found")
            return 1
        popup = wait_for(lambda: user32.FindWindowW("AnkiTrayPopup", None), 5)
        if not popup:
            print("FAIL: popup window not found")
            return 1
        time.sleep(0.8)
        mi = p.memory_info()
        print(f"RSS idle (tray only): {mi.rss / 1048576:.1f} MB (private {getattr(mi, 'private', 0) / 1048576:.1f} MB)")

        user32.PostMessageW(hidden, WM_APP_SHOW, 0, 0)
        assert wait_for(lambda: user32.IsWindowVisible(popup), 5), "popup not visible"
        time.sleep(2.5)
        shot(popup, "01_question.png")
        mi = p.memory_info()
        print(f"RSS reviewing: {mi.rss / 1048576:.1f} MB (private {getattr(mi, 'private', 0) / 1048576:.1f} MB)")

        # reveal with Space
        user32.PostMessageW(popup, WM_KEYDOWN, VK_SPACE, 0)
        time.sleep(0.8)
        shot(popup, "02_answer.png")

        # answer Good with '3'
        user32.PostMessageW(popup, WM_KEYDOWN, VK_3, 0)
        time.sleep(1.0)
        shot(popup, "03_after_good.png")

        # finish remaining cards: Space then Easy until finished
        for i in range(6):
            user32.PostMessageW(popup, WM_KEYDOWN, VK_SPACE, 0)
            time.sleep(0.45)
            if i == 0:
                shot(popup, "04_second_answer.png")
            user32.PostMessageW(popup, WM_KEYDOWN, VK_4, 0)
            time.sleep(0.8)
        shot(popup, "05_finished.png")

        # Esc hides the popup
        user32.PostMessageW(popup, WM_KEYDOWN, 0x1B, 0)
        time.sleep(0.5)
        print("popup visible after Esc:", bool(user32.IsWindowVisible(popup)))
        time.sleep(0.3)
        rss_hidden = p.memory_info().rss / 1048576
        print(f"RSS hidden (collection still open): {rss_hidden:.1f} MB")

        # wait for idle close (configured 30s; worker enforces >=30)
        time.sleep(33)
        mi = p.memory_info()
        print(f"RSS after idle close: {mi.rss / 1048576:.1f} MB (private {getattr(mi, 'private', 0) / 1048576:.1f} MB)")

        user32.PostMessageW(hidden, WM_CLOSE, 0, 0)
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            print("FAIL: app did not exit")
            proc.kill()
            return 1
        print("exit code:", proc.returncode)
    finally:
        log_file.close()
        if proc.poll() is None:
            proc.kill()

    from anki.collection import Collection

    col = Collection(str(HOME / "local" / "collection" / "collection.anki2"))
    try:
        revlog = col.db.scalar("select count(*) from revlog")
        cards = col.db.scalar("select count(*) from cards")
        print(f"revlog rows: {revlog}, cards: {cards}")
        assert revlog == 3, f"expected 3 revlog rows, got {revlog}"
    finally:
        col.close()

    print("--- proc.log ---")
    print(log_path.read_text(encoding="utf-8", errors="replace")[-4000:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
