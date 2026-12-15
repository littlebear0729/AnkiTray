"""Filesystem locations used by the app (overridable for tests via ANKI_TRAY_HOME)."""
from __future__ import annotations

import os
from pathlib import Path

APP_DIR_NAME = "AnkiTray"


def _override_root() -> Path | None:
    raw = os.environ.get("ANKI_TRAY_HOME", "").strip()
    return Path(raw) if raw else None


def appdata_dir() -> Path:
    root = _override_root()
    if root is not None:
        base = root
    else:
        roaming = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        base = Path(roaming) / APP_DIR_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def local_dir() -> Path:
    root = _override_root()
    if root is not None:
        base = root / "local"
    else:
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        base = Path(local) / APP_DIR_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def config_path() -> Path:
    return appdata_dir() / "config.json"


def collection_dir() -> Path:
    base = local_dir() / "collection"
    base.mkdir(parents=True, exist_ok=True)
    return base


def collection_path() -> Path:
    return collection_dir() / "collection.anki2"


def log_path() -> Path:
    base = local_dir() / "logs"
    base.mkdir(parents=True, exist_ok=True)
    return base / "app.log"
