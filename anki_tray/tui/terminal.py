"""Cross-platform terminal I/O, ANSI helpers, and CJK-aware text wrapping.

Uses only the Python standard library so anki-tray stays lightweight with no
extra third-party dependencies.
"""
from __future__ import annotations

import contextlib
import os
import re
import shutil
import sys
import time
import unicodedata
from typing import Iterator

from ..core.html_text import Segment, StyledLine

# ANSI SGR styling constants (theme-neutral so both light & dark terminals look crisp)
RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"
UNDERLINE = "\x1b[4m"
REVERSE = "\x1b[7m"

RED = "\x1b[31m"
GREEN = "\x1b[32m"
YELLOW = "\x1b[33m"
BLUE = "\x1b[34m"
MAGENTA = "\x1b[35m"
CYAN = "\x1b[36m"
GRAY = "\x1b[90m"

BRIGHT_RED = "\x1b[91m"
BRIGHT_GREEN = "\x1b[92m"
BRIGHT_YELLOW = "\x1b[93m"
BRIGHT_BLUE = "\x1b[94m"
BRIGHT_CYAN = "\x1b[96m"

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")

# Semantic block classification (mirrors ui/review_popup.py)
_KANA_RE = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
_CJK_RE = re.compile(r"[\u3400-\u9fff\uf900-\ufaff]")
_POS_RE = re.compile(
    r"^(n|v|vt|vi|a|adj|adv|prep|conj|pron|num|art|int|aux|abbr)\.\s*", re.I
)
_MEMORY_RE = re.compile(r"^(记|例|词根|联想|记忆)\s*[：:]?")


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


# ----------------------------------------------------------------- display width
def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def char_width(ch: str) -> int:
    """Return terminal cell width of a single Unicode character."""
    if not ch:
        return 0
    cp = ord(ch)
    if cp < 32 or (0x7F <= cp < 0xA0):
        return 0
    cat = unicodedata.category(ch)
    if cat in ("Mn", "Me", "Cf"):
        return 0
    eaw = unicodedata.east_asian_width(ch)
    if eaw in ("W", "F"):
        return 2
    return 1


def display_width(text: str) -> int:
    """Return terminal column width of ``text``, ignoring ANSI escape sequences."""
    plain = strip_ansi(text)
    return sum(char_width(ch) for ch in plain)


def truncate_display(text: str, max_width: int, ellipsis: str = "…") -> str:
    """Truncate plain text so its display width is at most ``max_width``."""
    if max_width <= 0:
        return ""
    if display_width(text) <= max_width:
        return text
    ell_w = display_width(ellipsis)
    if max_width <= ell_w:
        return ellipsis[:max_width]
    target = max_width - ell_w
    out: list[str] = []
    used = 0
    for ch in text:
        w = char_width(ch)
        if used + w > target:
            break
        out.append(ch)
        used += w
    return "".join(out) + ellipsis


def pad_right(text: str, width: int) -> str:
    """Pad ANSI-styled ``text`` with spaces on the right to ``width`` columns."""
    w = display_width(text)
    if w < width:
        return text + (" " * (width - w))
    return text


def _split_wide_token(token: str, max_width: int) -> list[str]:
    """Break a single long token that exceeds ``max_width`` into lines."""
    if max_width <= 0:
        return [token]
    parts: list[str] = []
    buf: list[str] = []
    used = 0
    for ch in token:
        w = char_width(ch)
        if used + w > max_width and buf:
            parts.append("".join(buf))
            buf = [ch]
            used = w
        else:
            buf.append(ch)
            used += w
    if buf:
        parts.append("".join(buf))
    return parts or [""]


_WRAP_TOKEN_RE = re.compile(
    r"\s+|[\u3000-\u9fff\u3040-\u30ff\uff00-\uffef]|"
    r"[^\s\u3000-\u9fff\u3040-\u30ff\uff00-\uffef]+"
)


def wrap_plain(text: str, max_width: int) -> list[str]:
    """Wrap plain text (English + CJK/Japanese) to ``max_width`` terminal cells."""
    if max_width <= 1:
        return [text] if text else [""]
    result: list[str] = []
    for raw_line in (text or "").splitlines() or [""]:
        if not raw_line:
            result.append("")
            continue
        cur: list[str] = []
        used = 0
        for tok in _WRAP_TOKEN_RE.findall(raw_line):
            tok_w = display_width(tok)
            if tok.isspace():
                if not cur:
                    continue
                if used + tok_w <= max_width:
                    cur.append(tok)
                    used += tok_w
                else:
                    result.append("".join(cur).rstrip())
                    cur = []
                    used = 0
                continue
            if used + tok_w <= max_width:
                cur.append(tok)
                used += tok_w
                continue
            if cur:
                result.append("".join(cur).rstrip())
                cur = []
                used = 0
            if tok_w <= max_width:
                cur.append(tok)
                used = tok_w
            else:
                chunks = _split_wide_token(tok, max_width)
                result.extend(chunks[:-1])
                cur = [chunks[-1]]
                used = display_width(chunks[-1])
        if cur or not result:
            line = "".join(cur).rstrip()
            result.append(line)
    return result


def _role_style(role: str, text: str) -> str:
    if role == "word":
        return BOLD + BRIGHT_CYAN
    if role == "aux":
        return DIM + GRAY
    block = classify_line_block(role, text)
    if block == "phonetic":
        return YELLOW
    if block == "memory":
        return CYAN
    return ""


def _wrap_ruby_segments(
    segments: tuple[Segment, ...], base_style: str, max_width: int
) -> list[str]:
    """Wrap a ruby-annotated line keeping ``base（reading）`` pairs styled."""
    # Expand segments into atomic (styled_str, width, is_space) pieces.
    atoms: list[tuple[str, int, bool]] = []
    for seg in segments:
        if seg.reading:
            piece = f"{base_style}{seg.text}{RESET}{DIM}（{seg.reading}）{RESET}"
            width = display_width(seg.text) + display_width(f"（{seg.reading}）")
            atoms.append((piece, width, False))
        else:
            for tok in _WRAP_TOKEN_RE.findall(seg.text):
                w = display_width(tok)
                styled = f"{base_style}{tok}{RESET}" if base_style else tok
                atoms.append((styled, w, tok.isspace()))

    lines: list[str] = []
    cur: list[str] = []
    used = 0
    for styled, w, is_space in atoms:
        if is_space and not cur:
            continue
        if used + w <= max_width or not cur:
            cur.append(styled)
            used += w
        else:
            lines.append("".join(cur).rstrip())
            cur = [] if is_space else [styled]
            used = 0 if is_space else w
    if cur:
        lines.append("".join(cur).rstrip())
    return lines or [""]


def wrap_styled_line(line: StyledLine, max_width: int) -> list[str]:
    """Format and wrap a :class:`StyledLine` into ANSI-styled terminal lines."""
    style = _role_style(line.role, line.text)
    if line.segments and any(seg.reading for seg in line.segments):
        return _wrap_ruby_segments(line.segments, style, max_width)
    wrapped = wrap_plain(line.text, max_width)
    if not style:
        return wrapped
    return [f"{style}{part}{RESET}" if part else "" for part in wrapped]


# ------------------------------------------------------------------ Windows VT
def enable_windows_vt() -> bool:
    """Enable ANSI/VT100 escape processing on Windows consoles."""
    if os.name != "nt":
        return True
    try:
        import ctypes
        import ctypes.wintypes as wt

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        STD_OUTPUT_HANDLE = -11
        ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
        handle = kernel32.GetStdHandle(STD_OUTPUT_HANDLE)
        if not handle or handle == ctypes.c_void_p(-1).value:
            return False
        mode = wt.DWORD()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        if mode.value & ENABLE_VIRTUAL_TERMINAL_PROCESSING:
            return True
        return bool(
            kernel32.SetConsoleMode(
                handle, mode.value | ENABLE_VIRTUAL_TERMINAL_PROCESSING
            )
        )
    except Exception:
        return False


def ensure_utf8_stdio() -> None:
    """Reconfigure stdout/stderr to UTF-8 where supported (Windows cp936/cp1252)."""
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


# -------------------------------------------------------------------- Terminal
class Terminal:
    """Lightweight raw/alternate-screen terminal wrapper (Windows + POSIX)."""

    def __init__(self) -> None:
        self._active = False
        self._posix_fd: int | None = None
        self._posix_orig = None

    def is_tty(self) -> bool:
        try:
            return bool(sys.stdin.isatty() and sys.stdout.isatty())
        except Exception:
            return False

    def size(self) -> tuple[int, int]:
        ts = shutil.get_terminal_size(fallback=(80, 24))
        return max(36, int(ts.columns)), max(12, int(ts.lines))

    def enter(self) -> None:
        if self._active:
            return
        ensure_utf8_stdio()
        enable_windows_vt()
        if os.name != "nt":
            try:
                import termios
                import tty

                fd = sys.stdin.fileno()
                self._posix_orig = termios.tcgetattr(fd)
                self._posix_fd = fd
                tty.setcbreak(fd)
            except Exception:
                self._posix_fd = None
                self._posix_orig = None
        # Switch to alternate screen buffer, hide cursor, clear screen.
        self.write("\x1b[?1049h\x1b[?25l\x1b[2J\x1b[H")
        self._active = True

    def exit(self) -> None:
        if not self._active:
            return
        self._active = False
        try:
            # Show cursor, reset SGR, leave alternate screen.
            self.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        except Exception:
            pass
        if os.name != "nt" and self._posix_fd is not None and self._posix_orig is not None:
            try:
                import termios

                termios.tcsetattr(
                    self._posix_fd, termios.TCSADRAIN, self._posix_orig
                )
            except Exception:
                pass
            self._posix_fd = None
            self._posix_orig = None

    @contextlib.contextmanager
    def suspend(self) -> Iterator[None]:
        """Temporarily leave alternate/raw mode for cooked input (e.g. login)."""
        was_active = self._active
        if was_active:
            self.exit()
        try:
            yield
        finally:
            if was_active:
                self.enter()

    def __enter__(self) -> "Terminal":
        self.enter()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.exit()

    def write(self, data: str) -> None:
        sys.stdout.write(data)
        sys.stdout.flush()

    def read_key(self, timeout: float = 0.05) -> str | None:
        """Read one logical key press within ``timeout`` seconds, or None."""
        if os.name == "nt":
            return self._read_key_windows(timeout)
        return self._read_key_posix(timeout)

    def _read_key_windows(self, timeout: float) -> str | None:
        import msvcrt

        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                return _decode_windows_key(ch, msvcrt.getwch)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            time.sleep(min(0.015, remaining))

    def _read_key_posix(self, timeout: float) -> str | None:
        import select

        fd = sys.stdin.fileno()
        ready, _, _ = select.select([fd], [], [], max(0.0, timeout))
        if not ready:
            return None
        ch = os.read(fd, 1).decode("utf-8", errors="ignore")
        if not ch:
            return None
        if ch == "\x1b":
            # Check for ANSI CSI sequence (arrow keys, PgUp/PgDn, Home/End)
            r2, _, _ = select.select([fd], [], [], 0.015)
            if not r2:
                return "esc"
            seq = os.read(fd, 8).decode("utf-8", errors="ignore")
            return _decode_ansi_escape(seq)
        return _decode_common_char(ch)


def _decode_common_char(ch: str) -> str:
    if ch == "\x03":
        return "ctrl_c"
    if ch == "\x1b":
        return "esc"
    if ch in ("\r", "\n"):
        return "enter"
    if ch == "\t":
        return "tab"
    if ch in ("\x08", "\x7f"):
        return "backspace"
    if ch == " ":
        return "space"
    return ch


def _decode_windows_key(ch: str, read_next) -> str | None:
    if ch in ("\x00", "\xe0"):
        code = read_next()
        return {
            "H": "up",
            "P": "down",
            "K": "left",
            "M": "right",
            "I": "pgup",
            "Q": "pgdn",
            "G": "home",
            "O": "end",
            "S": "delete",
        }.get(code)
    return _decode_common_char(ch)


def _decode_ansi_escape(seq: str) -> str:
    mapping = {
        "[A": "up",
        "[B": "down",
        "[C": "right",
        "[D": "left",
        "[5~": "pgup",
        "[6~": "pgdn",
        "[H": "home",
        "[F": "end",
        "[1~": "home",
        "[4~": "end",
        "OH": "home",
        "OF": "end",
    }
    return mapping.get(seq, "esc")
