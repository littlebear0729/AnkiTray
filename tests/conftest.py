"""Global test fixtures: isolate every test from the real user profile."""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def isolated_app_home(tmp_path, monkeypatch):
    """Point ANKI_TRAY_HOME at a temp dir so nothing ever writes the real config/logs."""
    home = tmp_path / "app_home"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ANKI_TRAY_HOME", str(home))
    yield home
