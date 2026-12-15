import pytest

from anki_tray.win32.hotkeys import parse_hotkey


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Ctrl+Alt+Space", (0x0002 | 0x0001, 0x20)),
        ("ctrl+shift+a", (0x0002 | 0x0004, 0x41)),
        ("Win+F12", (0x0008, 0x7B)),
        ("Ctrl + Alt + F5", (0x0003, 0x74)),
        ("Alt+`", (0x0001, 0xC0)),
    ],
)
def test_parse_hotkey_valid(text, expected):
    assert parse_hotkey(text) == expected


@pytest.mark.parametrize(
    "text",
    ["", "   ", None, "Space", "Ctrl+", "Ctrl+Alt", "Ctrl+A+B", "Ctrl+Unknown", "Shift+11"],
)
def test_parse_hotkey_invalid_or_empty(text):
    assert parse_hotkey(text) is None
