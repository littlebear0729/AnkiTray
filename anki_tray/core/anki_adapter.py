"""Thin wrapper around the official ``anki`` Python package (Rust backend).

This is the only module that talks to Anki's backend directly. All methods are
called from the single Core worker thread.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any

from . import html_text
from .html_text import StyledLine

logger = logging.getLogger(__name__)

_BIDI_ISOLATES = dict.fromkeys(map(ord, "\u2066\u2067\u2068\u2069"), None)
_BIDI_RE = re.compile(r"[\u2066-\u2069]")


def format_media_progress(checked: str = "", added: str = "", removed: str = "") -> str:
    """Turn the backend's localized progress strings into a compact Chinese summary.

    The backend sends values like "Checked: 19500" and "Added: 0↑ 725↓" with
    Unicode bidi isolates; we surface the downloaded count only.
    """
    def clean(value: str) -> str:
        return _BIDI_RE.sub("", str(value or "")).strip()

    parts: list[str] = []
    added_clean = clean(added)
    down = re.search(r"(\d+)\s*↓", added_clean)
    up = re.search(r"(\d+)\s*↑", added_clean)
    if down:
        if int(down.group(1)) > 0:
            parts.append(f"已下载 {down.group(1)}")
    elif added_clean:
        numbers = re.findall(r"\d+", added_clean)
        if numbers:
            parts.append(f"下载 {numbers[-1]}")
    if up and int(up.group(1)) > 0:
        parts.append(f"已上传 {up.group(1)}")
    if not parts:
        numbers = re.findall(r"\d+", clean(checked))
        if numbers:
            parts.append(f"检查 {numbers[-1]}")
    return "，".join(parts)


@dataclass(frozen=True)
class Counts:
    new: int = 0
    learning: int = 0
    review: int = 0


@dataclass(frozen=True)
class FetchResult:
    counts: Counts
    has_card: bool
    question: str = ""
    labels: tuple[str, ...] = ()
    sounds: tuple[str, ...] = ()
    kind: str = ""
    question_lines: tuple[StyledLine, ...] = ()


@dataclass(frozen=True)
class RevealResult:
    answer: str = ""
    sounds: tuple[str, ...] = ()
    has_marker: bool = True
    answer_lines: tuple[StyledLine, ...] = ()


@dataclass(frozen=True)
class SyncResponse:
    required: str  # no_changes|normal_sync|full_sync|full_download|full_upload
    new_endpoint: str = ""
    server_media_usn: int = 0


def _clean_label(label: Any) -> str:
    return str(label).translate(_BIDI_ISOLATES).strip()


def _sounds_from_tags(tags: Any) -> tuple[str, ...]:
    out: list[str] = []
    for tag in tags or []:
        filename = getattr(tag, "filename", None)
        if filename:
            out.append(str(filename))
    return tuple(out)


class AnkiAdapter:
    def __init__(self, collection_path: str) -> None:
        self.path = collection_path
        self.col: Any = None
        self.media_dir: str = ""
        self._card: Any = None
        self._states: Any = None

    # ---- lifecycle ---------------------------------------------------
    @property
    def is_open(self) -> bool:
        return self.col is not None

    @property
    def has_active_card(self) -> bool:
        return self._card is not None and self._states is not None

    def _clear_current(self) -> None:
        self._card = None
        self._states = None

    def open(self) -> None:
        if self.col is not None:
            return
        from anki.collection import Collection

        self.col = Collection(self.path)
        self.media_dir = self.col.media.dir()
        self._clear_current()
        logger.info("collection opened")

    def close(self) -> None:
        self._clear_current()
        if self.col is not None:
            try:
                self.col.close()
            except Exception:
                logger.exception("error closing collection")
            self.col = None
        self.media_dir = ""

    def reopen(self) -> None:
        """Force a fresh close/open (fallback after a failed full sync)."""
        self._clear_current()
        if self.col is not None:
            try:
                self.col.close()
            except Exception:
                pass
            self.col = None
        self.open()

    def _require_col(self) -> Any:
        if self.col is None:
            raise RuntimeError("collection is not open")
        return self.col

    # ---- decks -------------------------------------------------------
    def deck_names(self) -> list[str]:
        col = self._require_col()
        return [deck.name for deck in col.decks.all_names_and_ids()]

    def current_deck_name(self) -> str:
        if self.col is None:
            return ""
        try:
            did = self.col.decks.selected()
            deck = self.col.decks.get(did)
            return str(deck["name"]) if deck else ""
        except Exception:
            return ""

    def select_deck(self, name: str) -> bool:
        if not name or self.col is None:
            return False
        for deck in self.col.decks.all_names_and_ids():
            if deck.name == name:
                self.col.decks.select(deck.id)
                return True
        return False

    def card_count(self) -> int:
        if self.col is None:
            return 0
        try:
            value = self.col.db.scalar("select count(*) from cards")
            return int(value or 0)
        except Exception:
            return 0

    # ---- reviewing ---------------------------------------------------
    def fetch_next(self) -> FetchResult:
        col = self._require_col()
        queue = col.sched.get_queued_cards(fetch_limit=1)
        counts = Counts(
            new=int(queue.new_count),
            learning=int(queue.learning_count),
            review=int(queue.review_count),
        )
        if not queue.cards:
            self._clear_current()
            return FetchResult(counts=counts, has_card=False)

        queued = queue.cards[0]
        card = col.get_card(queued.card.id)
        card.start_timer()
        q_html = card.question()
        q_lines = html_text.render_styled_lines(q_html)
        question = "\n".join(line.text for line in q_lines)
        sounds = _sounds_from_tags(card.question_av_tags())
        labels = tuple(
            _clean_label(label)
            for label in col._backend.describe_next_states(queued.states)
        )
        # QueuedCards.NEW=0, LEARNING=1, REVIEW=2
        kind = {0: "新", 1: "学", 2: "复"}.get(int(getattr(queued, "queue", 0)), "")
        self._card = card
        self._states = queued.states
        return FetchResult(
            counts=counts,
            has_card=True,
            question=question,
            labels=labels,
            sounds=sounds,
            kind=kind,
            question_lines=q_lines,
        )

    def reveal(self) -> RevealResult:
        if self._card is None:
            raise RuntimeError("no active card")
        a_html = self._card.answer()
        a_lines, has_marker = html_text.answer_styled_lines(a_html)
        text = "\n".join(line.text for line in a_lines)
        sounds = _sounds_from_tags(self._card.answer_av_tags())
        return RevealResult(
            answer=text, sounds=sounds, has_marker=has_marker, answer_lines=a_lines
        )

    def answer(self, rating: int) -> None:
        if self._card is None or self._states is None:
            raise RuntimeError("no active card")
        if rating not in (1, 2, 3, 4):
            raise ValueError(f"invalid rating: {rating!r}")
        from anki.scheduler_pb2 import CardAnswer

        ratings = {
            1: CardAnswer.AGAIN,
            2: CardAnswer.HARD,
            3: CardAnswer.GOOD,
            4: CardAnswer.EASY,
        }
        col = self._require_col()
        answer = col.sched.build_answer(
            card=self._card, states=self._states, rating=ratings[rating]
        )
        col.sched.answer_card(answer)
        self._clear_current()

    # ---- sync primitives --------------------------------------------
    def make_auth(
        self, hkey: str, endpoint: str, io_timeout_secs: int | None = None
    ) -> Any:
        from anki.sync_pb2 import SyncAuth

        if io_timeout_secs is not None:
            return SyncAuth(
                hkey=hkey, endpoint=endpoint, io_timeout_secs=io_timeout_secs
            )
        return SyncAuth(hkey=hkey, endpoint=endpoint)

    def sync_login(self, username: str, password: str, endpoint: str) -> tuple[str, str]:
        col = self._require_col()
        auth = col.sync_login(username=username, password=password, endpoint=endpoint)
        return str(auth.hkey), str(auth.endpoint or endpoint)

    def sync_collection(self, auth: Any) -> SyncResponse:
        from anki import sync_pb2

        col = self._require_col()
        resp = col.sync_collection(auth=auth, sync_media=True)
        R = sync_pb2.SyncCollectionResponse
        names = {
            R.NO_CHANGES: "no_changes",
            R.NORMAL_SYNC: "normal_sync",
            R.FULL_SYNC: "full_sync",
            R.FULL_DOWNLOAD: "full_download",
            R.FULL_UPLOAD: "full_upload",
        }
        return SyncResponse(
            required=names.get(resp.required, str(resp.required)),
            new_endpoint=str(getattr(resp, "new_endpoint", "") or ""),
            server_media_usn=int(getattr(resp, "server_media_usn", 0) or 0),
        )

    def full_sync(
        self, auth: Any, upload: bool, server_usn: int | None = None
    ) -> None:
        """Full upload/download.

        ``server_usn`` is the server media USN from the collection sync response;
        passing it lets the backend sync media as part of the full sync (in the
        background). Without it the backend skips media syncing, so we start it
        explicitly with ``sync_media`` (which also returns while running in the
        background - callers must poll :meth:`media_sync_status`).
        """
        col = self._require_col()
        self._clear_current()
        col.close_for_full_sync()
        try:
            col.full_upload_or_download(
                auth=auth, server_usn=server_usn, upload=upload
            )
        finally:
            try:
                col.reopen(after_full_sync=True)
            except Exception:
                logger.exception("reopen after full sync failed; reopening collection")
                try:
                    col.close()
                except Exception:
                    pass
                self.col = None
                self.open()
        if server_usn is None:
            try:
                self._require_col().sync_media(auth)
            except Exception:
                logger.exception("media sync after full sync failed")

    # ---- background media sync ------------------------------------------
    def media_sync_status(self) -> tuple[bool, str]:
        """Return (active, human readable progress). Raises if sync aborted with error."""
        col = self._require_col()
        status = col.media_sync_status()
        if not status.active:
            return False, ""
        progress = ""
        try:
            if status.HasField("progress"):
                p = status.progress
                progress = format_media_progress(
                    getattr(p, "checked", ""),
                    getattr(p, "added", ""),
                    getattr(p, "removed", ""),
                )
        except Exception:
            progress = ""
        return True, progress

    def abort_media_sync(self) -> None:
        if self.col is None:
            return
        try:
            self.col.abort_media_sync()
        except Exception:
            logger.debug("abort_media_sync failed", exc_info=True)
