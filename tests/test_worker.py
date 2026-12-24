from pathlib import Path

from anki.collection import Collection

from anki_tray.config import Config
from anki_tray.core.anki_adapter import SyncResponse
from anki_tray.core.worker import CoreWorker


class FakeClock:
    def __init__(self, start=1000.0):
        self.now = start

    def __call__(self):
        return self.now


def seed_collection(tmp_path: Path, count: int = 1) -> str:
    path = str(tmp_path / "collection.anki2")
    col = Collection(path)
    model = col.models.by_name("Basic")
    for i in range(count):
        note = col.new_note(model)
        note["Front"] = f"word{i} [sound:a{i}.mp3]"
        note["Back"] = f"meaning{i}"
        col.add_note(note, col.decks.id("Default"))
    media_dir = Path(col.media.dir())
    for i in range(count):
        (media_dir / f"a{i}.mp3").write_bytes(b"ID3\x03\x00\x00\x00\x00\x00\x00")
    col.close()
    return path


def make_worker(tmp_path, count=1, cfg=None, clock=None):
    states = []
    cfg = cfg or Config()
    cfg.idle_close_sec = 600
    worker = CoreWorker(cfg, seed_collection(tmp_path, count), states.append, clock or FakeClock())
    return worker, states, cfg


def test_offline_review_flow(tmp_path):
    worker, states, _ = make_worker(tmp_path, count=1)
    worker._cmd_show()
    assert states[-1].phase == "question"
    assert "word0" in states[-1].question
    assert states[-1].audio == ("a0.mp3",)

    # duplicate reveal is harmless; reveal twice should not crash
    worker._cmd_reveal()
    assert states[-1].phase == "answer"
    assert states[-1].answer == "meaning0"
    assert states[-1].audio == ()

    # Good -> learning card re-queued; then Easy -> finished
    worker._cmd_answer(3)
    assert states[-1].phase == "question"
    worker._cmd_reveal()
    worker._cmd_answer(4)
    assert states[-1].phase == "finished"

    # Hide and idle-close releases the collection; show reopens and finishes.
    clock = FakeClock(2000.0)
    worker._clock = clock
    worker._cmd_hide()
    assert worker.adapter.is_open
    clock.now += 601
    worker._on_tick()
    assert not worker.adapter.is_open

    worker._cmd_show()
    assert states[-1].phase == "finished"
    worker._cmd_hide()
    worker._handle_quit()
    assert states[-1].phase == "quit"


def test_empty_collection_requires_login(tmp_path):
    worker, states, _ = make_worker(tmp_path, count=0)
    worker._cmd_show()
    assert states[-1].phase == "login"
    assert not states[-1].logged_in
    worker._handle_quit()


def test_hidden_state_suppresses_audio(tmp_path):
    worker, states, _ = make_worker(tmp_path, count=1)
    worker._cmd_hide()
    worker._cmd_refresh_decks()
    assert states[-1].audio == ()
    worker._cmd_show()
    assert states[-1].phase == "question"
    assert states[-1].audio == ("a0.mp3",)
    worker._cmd_hide()
    worker._cmd_show()
    # still on the same card, audio re-emitted for the visible popup
    assert states[-1].phase == "question"
    assert states[-1].audio == ("a0.mp3",)
    worker._handle_quit()


def test_hotkey_deck_settings_saved(tmp_path):
    worker, states, cfg = make_worker(tmp_path, count=1)
    worker._cmd_show()
    worker._cmd_save_settings(
        settings={
            "username": "",
            "remember_password": False,
            "deck_name": "Default",
            "hotkey": "Ctrl+Shift+F12",
            "auto_hide": False,
            "show_header": False,
            "sync_interval_min": 15,
            "autostart": True,
        },
        password="",
    )
    assert cfg.hotkey == "Ctrl+Shift+F12"
    assert cfg.auto_hide is False
    assert cfg.show_header is False
    assert cfg.sync_interval_min == 15
    assert cfg.autostart is True
    assert cfg.deck_name == "Default"
    assert states[-1].question  # current card preserved
    worker._handle_quit()


def test_full_sync_prompt_then_upload(tmp_path):
    cfg = Config(username="u@example.com", hkey="hk")
    worker, states, _ = make_worker(tmp_path, count=1, cfg=cfg)
    worker.adapter.sync_collection = lambda auth: SyncResponse("full_sync")
    full_calls = []

    def fake_full(auth, upload, server_usn=None):
        full_calls.append(upload)

    worker.adapter.full_sync = fake_full

    worker._cmd_show()
    assert states[-1].phase == "fullsync"
    assert states[-1].logged_in is True

    worker._cmd_full_sync(upload=True)
    assert full_calls == [True]
    assert states[-1].phase in ("question", "finished")
    assert states[-1].logged_in is True
    worker._handle_quit()


def test_sync_offline_keeps_local_review(tmp_path):
    cfg = Config(username="u@example.com", hkey="hk")
    worker, states, _ = make_worker(tmp_path, count=1, cfg=cfg)

    def offline(auth):
        raise Exception("error sending request")

    worker.adapter.sync_collection = offline
    worker._cmd_show()
    assert states[-1].phase == "question"
    assert "离线" in states[-1].status_line
    worker._cmd_reveal()
    worker._cmd_answer(4)
    assert states[-1].phase == "finished"
    worker._handle_quit()


def seed_two_decks(tmp_path):
    path = str(tmp_path / "collection.anki2")
    col = Collection(path)
    model = col.models.by_name("Basic")
    n1 = col.new_note(model)
    n1["Front"] = "first-deck-card"
    n1["Back"] = "one"
    col.add_note(n1, col.decks.id("Default"))
    other = col.decks.id("Second Deck")
    n2 = col.new_note(model)
    n2["Front"] = "second-deck-card"
    n2["Back"] = "two"
    col.add_note(n2, other)
    col.close()
    return path


def test_switch_deck_mid_review_takes_effect_immediately(tmp_path):
    states = []
    cfg = Config()
    worker = CoreWorker(cfg, seed_two_decks(tmp_path), states.append, FakeClock())
    worker._cmd_show()
    assert states[-1].phase == "question"
    assert states[-1].question == "first-deck-card"
    assert states[-1].deck_name == "Default"

    # Changing deck from settings while the popup is visible drops the old card
    # and loads the new deck's queue right away.
    worker._cmd_save_settings(settings={"username": "", "deck_name": "Second Deck"}, password="")
    assert cfg.deck_name == "Second Deck"
    assert states[-1].phase == "question"
    assert states[-1].question == "second-deck-card"
    assert states[-1].deck_name == "Second Deck"
    assert worker.adapter.current_deck_name() == "Second Deck"
    worker._handle_quit()


def test_switch_deck_while_hidden_resets_active_card(tmp_path):
    states = []
    cfg = Config()
    worker = CoreWorker(cfg, seed_two_decks(tmp_path), states.append, FakeClock())
    worker._cmd_show()
    assert states[-1].question == "first-deck-card"
    worker._cmd_hide()
    worker._cmd_save_settings(settings={"username": "", "deck_name": "Second Deck"}, password="")
    worker._cmd_show()
    assert states[-1].phase == "question"
    assert states[-1].question == "second-deck-card"
    worker._handle_quit()


def test_media_sync_polling_updates_status_without_replaying_audio(tmp_path):
    states = []
    cfg = Config()
    clock = FakeClock(1000.0)
    worker = CoreWorker(cfg, seed_collection(tmp_path, 1), states.append, clock)
    worker._cmd_show()
    assert states[-1].phase == "question"
    assert states[-1].audio == ("a0.mp3",)

    media = {"status": (True, "下载 5/10")}
    worker.adapter.media_sync_status = lambda: media["status"]
    worker._media_active = True
    clock.now += 1
    worker._on_tick()
    assert states[-1].status_line.startswith("正在同步媒体")
    assert "5/10" in states[-1].status_line
    assert states[-1].audio == ()  # status refresh must not replay audio

    media["status"] = (False, "")
    clock.now += 1
    worker._on_tick()
    assert states[-1].status_line.startswith("已同步")
    assert states[-1].audio == ()

    # Idle close must wait until media sync is no longer active.
    worker._cmd_hide()
    worker._media_active = True
    worker.adapter.media_sync_status = lambda: (True, "下载 6/10")
    clock.now += 700
    worker._on_tick()
    assert worker.adapter.is_open
    worker.adapter.media_sync_status = lambda: (False, "")
    clock.now += 1
    worker._on_tick()
    assert not worker.adapter.is_open
    worker._handle_quit()


def test_login_failure_shows_login_phase(tmp_path):
    worker, states, _ = make_worker(tmp_path, count=0)

    def bad_login(username, password, endpoint):
        raise Exception("invalid password")

    worker.adapter.sync_login = bad_login
    worker._cmd_login(username="u@example.com", password="wrong")
    assert states[-1].phase == "login"
    assert "邮箱或密码错误" in states[-1].message
    worker._handle_quit()


def test_auto_relogin_when_hkey_expired(tmp_path):
    cfg = Config.load(tmp_path / "config.json")
    cfg.username = "u@example.com"
    cfg.hkey = "old-hkey"
    cfg.set_password("secret-password")
    cfg.save()
    states = []
    worker = CoreWorker(cfg, seed_collection(tmp_path, 1), states.append, FakeClock())
    calls = {"login": 0, "sync": 0}

    def fake_login(username, password, endpoint):
        assert username == "u@example.com" and password == "secret-password"
        calls["login"] += 1
        return "new-hkey", endpoint

    def fake_sync_collection(auth):
        calls["sync"] += 1
        if auth.hkey == "old-hkey":
            # AnkiWeb returns HTTP 400 for an expired hkey, surfaced as this text.
            raise Exception(
                "Please use the Check Database function, then sync again. "
                "If problems persist, please force a one-way sync in the preferences screen."
            )
        return SyncResponse("normal_sync")

    worker.adapter.sync_login = fake_login
    worker.adapter.sync_collection = fake_sync_collection
    worker._cmd_show()
    assert calls == {"login": 1, "sync": 2}
    assert cfg.hkey == "new-hkey"
    assert states[-1].phase == "question"
    assert states[-1].logged_in is True
    worker._handle_quit()


def test_auto_relogin_not_possible_without_saved_password(tmp_path):
    cfg = Config.load(tmp_path / "config.json")
    cfg.username = "u@example.com"
    cfg.hkey = "old-hkey"
    cfg.save()
    states = []
    worker = CoreWorker(cfg, seed_collection(tmp_path, 1), states.append, FakeClock())
    calls = {"sync": 0}

    def fake_sync_collection(auth):
        calls["sync"] += 1
        raise Exception("Please use the Check Database function, then sync again.")

    worker.adapter.sync_login = lambda *a: (_ for _ in ()).throw(AssertionError("must not login"))
    worker.adapter.sync_collection = fake_sync_collection
    worker._cmd_show()
    # Still shows local cards offline-style, with a hint in the status line.
    assert states[-1].phase == "question"
    assert calls["sync"] == 1
    worker._handle_quit()


def test_release_collection_frees_lock_for_cli_retry(tmp_path):
    from anki_tray.core.anki_adapter import AnkiAdapter

    col_path = seed_collection(tmp_path, count=1)
    states1 = []
    worker1 = CoreWorker(Config(), col_path, states1.append, FakeClock())
    worker1._cmd_show()
    assert worker1.adapter.is_open

    # A second worker trying to open the same collection succeeds once its
    # request_tray_release callback triggers worker1._cmd_release_collection().
    released = []

    def fake_release():
        released.append(True)
        worker1._cmd_release_collection()
        return True

    states2 = []
    worker2 = CoreWorker(
        Config(),
        col_path,
        states2.append,
        FakeClock(),
        auto_sync=False,
        request_tray_release=fake_release,
    )
    worker2._cmd_show()
    assert released == [True]
    assert not worker1.adapter.is_open
    assert worker2.adapter.is_open
    assert states2[-1].phase == "question"

    worker2._handle_quit()
    worker1._handle_quit()


def test_taskbar_created_message_readds_tray_icon():
    from anki_tray.app import AnkiTrayApp, WM_APP_RELEASE

    class DummyTray:
        def __init__(self):
            self.add_calls = 0

        def add(self):
            self.add_calls += 1
            return True

    app = AnkiTrayApp.__new__(AnkiTrayApp)
    app._quitting = False
    app._tray = DummyTray()
    app._popup = None
    app._worker = None
    app._wm_taskbar_created = 0xC123

    res = app._hidden_message(0, 0xC123, 0, 0)
    assert res == 0
    assert app._tray.add_calls == 1

    # WM_APP_RELEASE submits release_collection without crashing
    submitted = []

    class DummyWorker:
        def submit(self, name, **kw):
            submitted.append((name, kw))

    app._worker = DummyWorker()
    res = app._hidden_message(0, WM_APP_RELEASE, 0, 0)
    assert res == 0
    assert submitted == [("release_collection", {})]
