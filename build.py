"""Build a standalone Windows app with PyInstaller (onedir).

Usage:
    python build.py

Output: dist/AnkiTray/AnkiTray.exe
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main() -> int:
    try:
        import PyInstaller.__main__ as pyi
    except ImportError:
        print("PyInstaller is not installed. Run: pip install pyinstaller")
        return 1

    icon = ROOT / "anki_tray" / "assets" / "tray.ico"
    assets = ROOT / "anki_tray" / "assets"
    args = [
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        "AnkiTray",
        "--icon",
        str(icon),
        "--add-data",
        f"{assets}{os.pathsep}anki_tray/assets",
        "--collect-all",
        "anki",
        "--hidden-import",
        "anki._rsbridge",
        "--paths",
        str(ROOT),
        str(ROOT / "run.pyw"),
    ]
    print("PyInstaller", " ".join(args))
    pyi.run(args)
    out = ROOT / "dist" / "AnkiTray" / "AnkiTray.exe"
    print("built:", out, "exists:", out.exists())
    return 0 if out.exists() else 1


if __name__ == "__main__":
    sys.exit(main())
