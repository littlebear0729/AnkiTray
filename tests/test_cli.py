from __future__ import annotations

from pathlib import Path

from anki.collection import Collection

from anki_tray import cli
from anki_tray.config import Config


def seed_two_decks(tmp_path: Path) -> str:
    path = str(tmp_path / "collection.anki2")
    col = Collection(path)
    model = col.models.by_name("Basic")
    n1 = col.new_note(model)
    n1["Front"] = "hello"
    n1["Back"] = "你好"
    col.add_note(n1, col.decks.id("Default"))

    n2 = col.new_note(model)
    n2["Front"] = "konnichiwa"
    n2["Back"] = "こんにちは"
    col.add_note(n2, col.decks.id("Japanese"))
    col.close()
    return path


def test_parser_options_and_subcommands():
    parser = cli.build_parser()

    args = parser.parse_args([])
    assert args.command is None
    assert args.deck is None
    assert args.no_audio is False
    assert args.no_sync is False
    assert args.plain is False

    args = parser.parse_args(["-d", "Japanese", "--no-audio", "--no-sync", "--plain"])
    assert args.deck == "Japanese"
    assert args.no_audio is True
    assert args.no_sync is True
    assert args.plain is True

    # Parent flags before subcommand must not be clobbered by subcommand defaults.
    args = parser.parse_args(["-d", "Japanese", "--no-sync", "tui"])
    assert args.command == "tui"
    assert args.deck == "Japanese"
    assert args.no_sync is True

    args = parser.parse_args(["review", "-d", "Default", "-M"])
    assert args.command == "review"
    assert args.deck == "Default"
    assert args.no_audio is True

    args = parser.parse_args(["decks", "--select", "Japanese"])
    assert args.command == "decks"
    assert args.select == "Japanese"


def test_cmd_decks_list_and_select(tmp_path):
    col_path = seed_two_decks(tmp_path)
    cfg = Config.load(tmp_path / "config.json")
    lines: list[str] = []

    parser = cli.build_parser()
    rc = cli.cmd_decks(
        parser.parse_args(["decks"]),
        cfg=cfg,
        collection_path=col_path,
        print_fn=lines.append,
    )
    assert rc == 0
    out = "\n".join(lines)
    assert "Default" in out
    assert "Japanese" in out

    lines.clear()
    rc = cli.cmd_decks(
        parser.parse_args(["decks", "--select", "Japanese"]),
        cfg=cfg,
        collection_path=col_path,
        print_fn=lines.append,
    )
    assert rc == 0
    assert cfg.deck_name == "Japanese"
    reloaded = Config.load(tmp_path / "config.json")
    assert reloaded.deck_name == "Japanese"

    # Missing deck returns non-zero
    lines.clear()
    rc = cli.cmd_decks(
        parser.parse_args(["decks", "--select", "NoSuchDeck"]),
        cfg=cfg,
        collection_path=col_path,
        print_fn=lines.append,
    )
    assert rc == 1
    assert "未找到牌组" in "\n".join(lines)


def test_cmd_status_shows_shared_config_and_counts(tmp_path):
    col_path = seed_two_decks(tmp_path)
    cfg = Config.load(tmp_path / "config.json")
    cfg.username = "learner@example.com"
    cfg.hkey = "token123"
    cfg.deck_name = "Japanese"
    cfg.save()

    lines: list[str] = []
    rc = cli.cmd_status(cfg=cfg, collection_path=col_path, print_fn=lines.append)
    assert rc == 0
    out = "\n".join(lines)
    assert "learner@example.com" in out
    assert "已登录" in out
    assert "Japanese" in out
    assert "词库总卡数: 2" in out
    assert "今日待复习: 1" in out


def test_cmd_login_cancelled_returns_nonzero(tmp_path):
    col_path = seed_two_decks(tmp_path)
    cfg = Config.load(tmp_path / "config.json")
    parser = cli.build_parser()
    rc = cli.cmd_login(
        parser.parse_args(["login"]),
        cfg=cfg,
        collection_path=col_path,
        login_prompter=lambda **kw: None,
        print_fn=lambda *a: None,
    )
    assert rc == 1


def test_worker_auto_sync_false_skips_sync(tmp_path):
    from anki_tray.core.worker import CoreWorker

    col_path = seed_two_decks(tmp_path)
    cfg = Config(username="u@example.com", hkey="hk")
    states = []
    worker = CoreWorker(
        cfg,
        col_path,
        states.append,
        auto_sync=False,
        deck_override="Japanese",
    )
    sync_calls = []
    worker.adapter.sync_collection = lambda auth: sync_calls.append(auth)

    worker._cmd_show()
    assert sync_calls == []
    assert states[-1].phase == "question"
    assert states[-1].deck_name == "Japanese"
    assert "konnichiwa" in states[-1].question

    worker._cmd_reveal()
    worker._cmd_answer(4)
    assert states[-1].phase == "finished"
    assert sync_calls == []
    worker._handle_quit()
    assert sync_calls == []
