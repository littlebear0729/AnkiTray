from pathlib import Path

from anki.collection import Collection

from anki_tray.core.anki_adapter import AnkiAdapter
from anki_tray.core.session import Session


def seed_collection(tmp_path: Path, front: str = "apple [sound:word.mp3]", back: str = "苹果<br>fruit") -> str:
    path = str(tmp_path / "collection.anki2")
    col = Collection(path)
    model = col.models.by_name("Basic")
    note = col.new_note(model)
    note["Front"] = front
    note["Back"] = back
    col.add_note(note, col.decks.id("Default"))
    media_dir = Path(col.media.dir())
    (media_dir / "word.mp3").write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00")
    col.close()
    return path


def test_full_review_cycle(tmp_path):
    path = seed_collection(tmp_path)
    adapter = AnkiAdapter(path)
    adapter.open()
    try:
        session = Session(adapter)

        st = session.check_next()
        assert st.phase == "question"
        assert "apple" in st.question
        assert "anki:play" not in st.question
        assert len(st.labels) == 4
        assert st.counts.new == 1 and st.counts.learning == 0 and st.counts.review == 0
        assert st.audio == ("word.mp3",)
        assert st.deck_name == "Default"
        assert st.kind == "新"

        # Answering before reveal is ignored.
        assert session.answer(3) is None
        assert session.state.phase == "question"
        # Invalid rating is ignored.
        assert session.reveal() is not None
        assert session.answer(0) is None
        assert session.answer(5) is None

        st = session.state
        assert st.phase == "answer"
        assert "苹果" in st.answer and "fruit" in st.answer
        assert st.answer.startswith("苹果")
        assert st.audio == ()

        # Good keeps the new card in learning (re-queued immediately).
        st = session.answer(3)
        assert st is not None
        assert st.phase == "question"
        assert st.audio == ("word.mp3",)
        assert st.kind == "学"  # card is now in the learning queue

        # Reveal again, then Easy graduates the card -> finished.
        assert session.reveal() is not None
        st = session.answer(4)
        assert st is not None
        assert st.phase == "finished"
        assert st.counts.new == 0 and st.counts.learning == 0 and st.counts.review == 0
        assert st.audio == ()

        # Review log recorded two answers.
        revlog_count = adapter.col.db.scalar("select count(*) from revlog")
        assert revlog_count == 2
    finally:
        adapter.close()


def test_no_cards_finished(tmp_path):
    path = str(tmp_path / "collection.anki2")
    col = Collection(path)
    col.close()
    adapter = AnkiAdapter(path)
    adapter.open()
    try:
        session = Session(adapter)
        st = session.check_next()
        assert st.phase == "finished"
        assert st.counts.new == 0 and st.counts.learning == 0 and st.counts.review == 0
        assert session.reveal() is None
        assert session.answer(1) is None
        assert adapter.card_count() == 0
    finally:
        adapter.close()


def test_deck_names_and_selection(tmp_path):
    path = seed_collection(tmp_path)
    adapter = AnkiAdapter(path)
    adapter.open()
    try:
        assert "Default" in adapter.deck_names()
        assert adapter.current_deck_name() == "Default"
        assert adapter.select_deck("No Such Deck") is False
        assert adapter.select_deck("Default") is True
    finally:
        adapter.close()
