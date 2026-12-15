"""Logging setup: rotating file handler, never logs credentials or card content."""
from __future__ import annotations

import logging
import logging.handlers
import sys

from . import paths


def setup_logging(level: int = logging.INFO, console: bool = False) -> None:
    root = logging.getLogger()
    if getattr(root, "_anki_tray_configured", False):
        return
    root.setLevel(level)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        fh = logging.handlers.RotatingFileHandler(
            paths.log_path(), maxBytes=1_000_000, backupCount=2, encoding="utf-8"
        )
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except Exception:
        pass
    if console:
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(fmt)
        root.addHandler(sh)
    logging.getLogger("anki").setLevel(logging.WARNING)
    root._anki_tray_configured = True  # type: ignore[attr-defined]
