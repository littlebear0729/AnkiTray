"""Immutable UI-facing state snapshot emitted by the core worker thread."""
from __future__ import annotations

from dataclasses import dataclass

from .html_text import StyledLine


@dataclass(frozen=True)
class AppState:
    phase: str = "idle"  # idle|loading|question|answer|finished|login|fullsync|error|quit
    question: str = ""
    answer: str = ""
    counts: tuple[int, int, int] = (0, 0, 0)  # new, learning, review
    labels: tuple[str, ...] = ()              # 4 interval labels for rating buttons
    kind: str = ""                            # 新 / 学 / 复 for the current card
    question_lines: tuple[StyledLine, ...] = ()
    answer_lines: tuple[StyledLine, ...] = ()
    audio: tuple[str, ...] = ()               # media filenames to play on this transition
    media_dir: str = ""
    deck_name: str = ""
    message: str = ""
    status_line: str = ""
    sync_busy: bool = False
    logged_in: bool = False
    decks: tuple[str, ...] = ()

    @property
    def remaining(self) -> int:
        return int(self.counts[0] + self.counts[1] + self.counts[2])
