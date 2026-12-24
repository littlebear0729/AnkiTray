"""Module entry point: ``python -m anki_tray`` (GUI) or ``python -m anki_tray <cmd>`` (CLI/TUI)."""
from __future__ import annotations

import sys


def _main() -> int:
    if len(sys.argv) > 1:
        from .cli import main as cli_main

        return cli_main(sys.argv[1:])
    from .app import main as gui_main

    return gui_main()


if __name__ == "__main__":
    sys.exit(_main())
