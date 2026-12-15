"""Review state machine: idle -> question -> answer -> ... -> finished."""
from __future__ import annotations

from dataclasses import dataclass, field

from .anki_adapter import AnkiAdapter, Counts
from .html_text import StyledLine


@dataclass(frozen=True)
class SessionState:
    phase: str = "idle"  # idle|question|answer|finished
    question: str = ""
    answer: str = ""
    counts: Counts = field(default_factory=Counts)
    labels: tuple[str, ...] = ()
    audio: tuple[str, ...] = ()
    deck_name: str = ""
    kind: str = ""
    question_lines: tuple[StyledLine, ...] = ()
    answer_lines: tuple[StyledLine, ...] = ()


class Session:
    def __init__(self, adapter: AnkiAdapter) -> None:
        self.adapter = adapter
        self.state = SessionState()

    def reset(self) -> None:
        self.state = SessionState()

    def check_next(self) -> SessionState:
        result = self.adapter.fetch_next()
        deck_name = self.adapter.current_deck_name()
        if not result.has_card:
            self.state = SessionState(
                phase="finished", counts=result.counts, deck_name=deck_name
            )
        else:
            self.state = SessionState(
                phase="question",
                question=result.question,
                counts=result.counts,
                labels=result.labels,
                audio=result.sounds,
                deck_name=deck_name,
                kind=result.kind,
                question_lines=result.question_lines,
            )
        return self.state

    def reveal(self) -> SessionState | None:
        if self.state.phase != "question":
            return None
        result = self.adapter.reveal()
        self.state = SessionState(
            phase="answer",
            # Templates without <hr id=answer> render the whole card on the
            # back; showing the front again would duplicate the content.
            question=self.state.question if getattr(result, "has_marker", True) else "",
            answer=result.answer,
            counts=self.state.counts,
            labels=self.state.labels,
            audio=result.sounds,
            deck_name=self.state.deck_name,
            kind=self.state.kind,
            question_lines=(
                self.state.question_lines
                if getattr(result, "has_marker", True)
                else ()
            ),
            answer_lines=result.answer_lines,
        )
        return self.state

    def answer(self, rating: int) -> SessionState | None:
        if self.state.phase != "answer" or rating not in (1, 2, 3, 4):
            return None
        self.adapter.answer(rating)
        return self.check_next()
