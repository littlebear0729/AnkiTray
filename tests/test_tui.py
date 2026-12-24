from __future__ import annotations

import collections
from pathlib import Path

from anki.collection import Collection

from anki_tray.config import Config
from anki_tray.core.html_text import Segment, StyledLine
from anki_tray.core.messages import AppState
from anki_tray.tui.app import PlainReviewApp, TuiReviewApp
from anki_tray.tui.renderer import render_frame
from anki_tray.tui.terminal import (
    Terminal,
    _decode_ansi_escape,
    _decode_windows_key,
    display_width,
    strip_ansi,
    truncate_display,
    wrap_plain,
    wrap_styled_line,
)


class FakeTerminal(Terminal):
    """In-memory Terminal double for testing TuiReviewApp without a real TTY."""

    def __init__(self, keys: list[str] | None = None, cols: int = 80, rows: int = 24) -> None:
        super().__init__()
        self._keys: collections.deque[str | None] = collections.deque(keys or [])
        self._cols = cols
        self._rows = rows
        self.frames: list[str] = []
        self.entered = False
        self.exited = False

    def is_tty(self) -> bool:
        return True

    def size(self) -> tuple[int, int]:
        return self._cols, self._rows

    def enter(self) -> None:
        self.entered = True
        self._active = True

    def exit(self) -> None:
        self.exited = True
        self._active = False

    def write(self, data: str) -> None:
        self.frames.append(data)

    def read_key(self, timeout: float = 0.05) -> str | None:
        if self._keys:
            return self._keys.popleft()
        return None


class FakeAudio:
    def __init__(self) -> None:
        self.played: list[list[str]] = []
        self.stopped = 0

    def play(self, files: list[str]) -> None:
        self.played.append(list(files))

    def stop(self) -> None:
        self.stopped += 1


def seed_collection(tmp_path: Path, decks: dict[str, list[tuple[str, str]]] | None = None) -> str:
    path = str(tmp_path / "collection.anki2")
    col = Collection(path)
    model = col.models.by_name("Basic")
    spec = decks if decks is not None else {"Default": [("apple [sound:a0.mp3]", "苹果")]}
    media_dir = Path(col.media.dir())
    for deck_name, cards in spec.items():
        did = col.decks.id(deck_name)
        for front, back in cards:
            note = col.new_note(model)
            note["Front"] = front
            note["Back"] = back
            col.add_note(note, did)
    (media_dir / "a0.mp3").write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00")
    col.close()
    return path


# ------------------------------------------------------------ text & key utils
def test_display_width_and_truncation():
    assert display_width("hello") == 5
    assert display_width("汉字") == 4
    assert display_width("\x1b[1;36m汉字A\x1b[0m") == 5
    assert truncate_display("你好世界测试", 7) == "你好世…"
    assert display_width(truncate_display("你好世界测试", 7)) <= 7
    assert truncate_display("abc", 10) == "abc"


def test_wrap_plain_and_ruby_styled_line():
    lines = wrap_plain("hello world this is a long sentence", 12)
    assert all(display_width(ln) <= 12 for ln in lines)
    assert " ".join(lines) == "hello world this is a long sentence"

    ruby_line = StyledLine(
        text="漢字（かんじ）の勉強（べんきょう）",
        role="word",
        segments=(
            Segment("漢字", "かんじ"),
            Segment("の", ""),
            Segment("勉強", "べんきょう"),
        ),
    )
    wrapped = wrap_styled_line(ruby_line, 20)
    joined_plain = "".join(strip_ansi(x) for x in wrapped)
    assert "漢字（かんじ）" in joined_plain
    assert "勉強（べんきょう）" in joined_plain
    assert all(display_width(ln) <= 20 for ln in wrapped)


def test_key_decoders():
    assert _decode_windows_key("\xe0", lambda: "H") == "up"
    assert _decode_windows_key("\xe0", lambda: "P") == "down"
    assert _decode_windows_key("\xe0", lambda: "I") == "pgup"
    assert _decode_windows_key("\xe0", lambda: "Q") == "pgdn"
    assert _decode_windows_key(" ", lambda: "") == "space"
    assert _decode_windows_key("\x03", lambda: "") == "ctrl_c"
    assert _decode_ansi_escape("[A") == "up"
    assert _decode_ansi_escape("[B") == "down"
    assert _decode_ansi_escape("[5~") == "pgup"
    assert _decode_ansi_escape("[6~") == "pgdn"


# --------------------------------------------------------------- pure renderer
def test_render_frame_all_phases_and_alignment():
    phases = [
        AppState(phase="loading", message="正在打开词库…"),
        AppState(
            phase="question",
            deck_name="英语核心词",
            kind="新",
            counts=(10, 2, 5),
            question="abandon",
            question_lines=(
                StyledLine("Word List 1", "aux"),
                StyledLine("abandon", "word"),
                StyledLine("[ə'bændən]", "normal"),
            ),
            status_line="已同步 15:30",
            logged_in=True,
        ),
        AppState(
            phase="answer",
            deck_name="JLPT N2",
            kind="复",
            counts=(0, 1, 8),
            labels=("1m", "6m", "1d", "4d"),
            question="勉強（べんきょう）",
            question_lines=(
                StyledLine(
                    "勉強（べんきょう）",
                    "word",
                    segments=(Segment("勉強", "べんきょう"),),
                ),
            ),
            answer="学习；用功",
            answer_lines=(StyledLine("学习；用功", "normal"),),
            status_line="已同步 15:31",
            logged_in=True,
        ),
        AppState(phase="finished", deck_name="Default", counts=(0, 0, 0)),
        AppState(phase="login", message="请先登录 AnkiWeb"),
        AppState(phase="fullsync", message="本地与云端不一致"),
        AppState(phase="error", message="无法打开词库"),
    ]
    for st in phases:
        frame, max_scroll = render_frame(
            st, 84, 24, username="user@example.com", muted=False
        )
        assert frame.startswith("\x1b[H")
        plain_lines = [strip_ansi(ln) for ln in frame[3:].split("\r\n")]
        # All box rows should have matching visual widths (top to bottom border).
        box_rows = [ln for ln in plain_lines if "╭" in ln or "│" in ln or "├" in ln or "╰" in ln]
        assert box_rows
        widths = {display_width(ln) for ln in box_rows}
        assert len(widths) == 1, f"misaligned box for phase={st.phase}: {widths}"
        assert max_scroll >= 0


def test_render_frame_scrolling_and_overlays():
    long_lines = tuple(StyledLine(f"Example sentence line {i}", "normal") for i in range(40))
    st = AppState(
        phase="answer",
        deck_name="LongDeck",
        kind="学",
        counts=(1, 1, 1),
        labels=("1m", "6m", "10m", "4d"),
        question="headword",
        question_lines=(StyledLine("headword", "word"),),
        answer="\n".join(l.text for l in long_lines),
        answer_lines=long_lines,
        decks=("Default", "LongDeck", "JLPT"),
    )
    frame, max_scroll = render_frame(st, 72, 18, scroll=5)
    assert max_scroll > 0
    assert "↑↓滚动" in strip_ansi(frame)

    deck_frame, _ = render_frame(st, 72, 18, overlay="decks", deck_idx=1, decks=st.decks)
    deck_plain = strip_ansi(deck_frame)
    assert "选择牌组" in deck_plain
    assert "LongDeck" in deck_plain

    help_frame, _ = render_frame(st, 72, 18, overlay="help")
    assert "快捷键说明" in strip_ansi(help_frame)


# ----------------------------------------------------------- TuiReviewApp flow
def test_tui_review_full_cycle_and_deck_switch(tmp_path):
    col_path = seed_collection(
        tmp_path,
        decks={
            "Default": [("apple [sound:a0.mp3]", "苹果")],
            "Second": [("banana", "香蕉")],
        },
    )
    cfg = Config.load(tmp_path / "config.json")
    audio = FakeAudio()
    # We drive the app step-by-step via scripted keys:
    # wait for question -> replay(r) -> mute(m) -> reveal(space) -> Easy(4) -> finished -> switch deck(d, down, enter) -> reveal -> Easy(4) -> quit(q)
    term = FakeTerminal(cols=80, rows=24)
    app = TuiReviewApp(
        cfg=cfg,
        collection_path=col_path,
        auto_sync=False,
        terminal=term,
        audio_player=audio,
    )

    # Inject a small helper to drive keys reactively once states settle.
    app._start_worker()
    try:
        def wait_phase(expected: set[str]) -> AppState:
            import time

            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                app._drain_states()
                if app.state.phase in expected:
                    return app.state
                time.sleep(0.02)
            raise AssertionError(f"timed out waiting for {expected}, got {app.state.phase}")

        st = wait_phase({"question"})
        assert "apple" in st.question
        assert len(audio.played) == 1
        assert audio.played[0][0].endswith("a0.mp3")

        # Replay audio
        app._handle_key("r")
        assert len(audio.played) == 2

        # Toggle mute -> replay does not play
        app._handle_key("m")
        assert app.muted is True
        app._handle_key("r")
        assert len(audio.played) == 2

        # Reveal answer
        app._handle_key("space")
        st = wait_phase({"answer"})
        assert "苹果" in st.answer

        # Rate Easy (4) -> finishes Default deck
        app._handle_key("4")
        st = wait_phase({"finished"})
        assert st.remaining == 0

        # Open deck picker and switch to "Second"
        app._handle_key("d")
        assert app._overlay == "decks"
        # Wait briefly for refresh_decks
        import time

        time.sleep(0.1)
        app._drain_states()
        assert "Second" in app.state.decks
        app._deck_idx = app.state.decks.index("Second")
        app._handle_key("enter")
        assert app._overlay is None
        st = wait_phase({"question"})
        assert st.deck_name == "Second"
        assert "banana" in st.question
        assert cfg.deck_name == "Second"

        # Reveal and Space (= Good=3)
        app._handle_key("space")
        st = wait_phase({"answer"})
        assert "香蕉" in st.answer
        app._handle_key("4")
        wait_phase({"finished"})

        # Quit cleanly
        app._request_quit()
        wait_phase({"quit"})
    finally:
        if app._worker is not None:
            app._worker.join(timeout=5.0)


def test_plain_review_app_offline_cycle(tmp_path):
    col_path = seed_collection(tmp_path)
    cfg = Config.load(tmp_path / "config.json")
    inputs = iter(["", "4", "q"])  # Enter=reveal, 4=Easy, q=quit on finished
    outputs: list[str] = []
    app = PlainReviewApp(
        cfg=cfg,
        collection_path=col_path,
        muted=True,
        auto_sync=False,
        input_fn=lambda prompt: next(inputs),
        print_fn=lambda *a: outputs.append(" ".join(str(x) for x in a)),
    )
    rc = app.run()
    assert rc == 0
    full = "\n".join(outputs)
    assert "apple" in full
    assert "苹果" in full
    assert "今日复习已完成" in full
