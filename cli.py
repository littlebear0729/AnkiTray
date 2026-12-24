"""Terminal CLI/TUI entry point (shares login, config, and collection with GUI)."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from anki_tray.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
