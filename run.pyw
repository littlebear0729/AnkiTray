"""Dev/autostart entry point (run with pythonw for no console)."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from anki_tray.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
