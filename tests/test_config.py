import base64

import pytest

from anki_tray import paths
from anki_tray.config import Config, DEFAULT_ENDPOINT


def test_defaults_and_roundtrip(tmp_path):
    p = tmp_path / "config.json"
    cfg = Config.load(p)
    assert cfg.hotkey == "Ctrl+Alt+Space"
    assert cfg.auto_hide is True
    assert cfg.show_header is True
    assert cfg.sync_interval_min == 10
    assert cfg.resolved_endpoint() == DEFAULT_ENDPOINT

    cfg.username = "user@example.com"
    cfg.hkey = "secret-hkey"
    cfg.deck_name = "Japanese::Core"
    cfg.auto_hide = False
    cfg.show_header = False
    cfg.window_x = 120
    cfg.window_w = 600
    cfg.window_h = 500
    cfg.window_y = 340
    cfg.save()

    again = Config.load(p)
    assert again.username == "user@example.com"
    assert again.hkey == "secret-hkey"
    assert again.deck_name == "Japanese::Core"
    assert again.auto_hide is False
    assert again.show_header is False
    assert (again.window_x, again.window_y) == (120, 340)
    assert (again.window_w, again.window_h) == (600, 500)
    assert again.resolved_endpoint() == DEFAULT_ENDPOINT


def test_unknown_keys_ignored(tmp_path):
    p = tmp_path / "config.json"
    p.write_text('{"username": "u", "unknown_future": 1}', encoding="utf-8")
    cfg = Config.load(p)
    assert cfg.username == "u"


def test_password_dpapi_roundtrip(tmp_path):
    pytest.importorskip("ctypes")
    cfg = Config.load(tmp_path / "c.json")
    cfg.set_password("p@ssw0rd-秘密")
    assert cfg.remember_password is True
    raw = base64.b64decode(cfg.password_enc)
    assert b"p@ssw0rd" not in raw
    assert cfg.get_password() == "p@ssw0rd-秘密"

    cfg.save()
    reloaded = Config.load(tmp_path / "c.json")
    assert reloaded.get_password() == "p@ssw0rd-秘密"

    reloaded.set_password(None)
    assert reloaded.password_enc == ""
    assert reloaded.remember_password is False
    assert reloaded.get_password() == ""


def test_corrupt_ciphertext_returns_empty(tmp_path):
    cfg = Config.load(tmp_path / "c.json")
    cfg.password_enc = base64.b64encode(b"not-a-dpapi-blob").decode()
    assert cfg.get_password() == ""


def test_paths_override(tmp_path, monkeypatch):
    monkeypatch.setenv("ANKI_TRAY_HOME", str(tmp_path))
    assert paths.config_path() == tmp_path / "config.json"
    assert paths.collection_path() == tmp_path / "local" / "collection" / "collection.anki2"
    assert paths.log_path() == tmp_path / "local" / "logs" / "app.log"


def test_update_window_size_persists(tmp_path):
    from anki_tray.config import Config

    cfg = Config.load(tmp_path / "cfg.json")
    cfg.update_window_size(600, 480)
    again = Config.load(tmp_path / "cfg.json")
    assert (again.window_w, again.window_h) == (600, 480)
    assert cfg.window_w == 600 and cfg.window_h == 480
    # unchanged values do not rewrite the file
    mtime = (tmp_path / "cfg.json").stat().st_mtime_ns
    cfg.update_window_size(600, 480)
    assert (tmp_path / "cfg.json").stat().st_mtime_ns == mtime
