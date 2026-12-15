"""Generate anki_tray/assets/tray.ico (run once; requires Pillow)."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
ICON_PATH = ROOT / "anki_tray" / "assets" / "tray.ico"


def make_icon(size: int = 256) -> Image.Image:
    scale = 4
    big = size * scale
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    margin = int(big * 0.06)
    radius = int(big * 0.22)
    # blue rounded square background
    draw.rounded_rectangle(
        [margin, margin, big - margin, big - margin],
        radius=radius,
        fill=(37, 99, 235, 255),
    )
    # stacked white cards
    card_w = int(big * 0.52)
    card_h = int(big * 0.34)
    x0 = (big - card_w) // 2
    back_y = int(big * 0.28)
    front_y = int(big * 0.42)
    draw.rounded_rectangle(
        [x0 + int(big * 0.05), back_y, x0 + card_w + int(big * 0.05), back_y + card_h],
        radius=int(big * 0.06),
        fill=(191, 219, 254, 255),
    )
    draw.rounded_rectangle(
        [x0, front_y, x0 + card_w, front_y + card_h],
        radius=int(big * 0.06),
        fill=(255, 255, 255, 255),
    )
    # accent bar on the front card
    bar_x0 = x0 + int(card_w * 0.14)
    bar_x1 = x0 + int(card_w * 0.86)
    bar_h = int(card_h * 0.10)
    for i, width_factor in enumerate((1.0, 0.7, 0.85)):
        by = front_y + int(card_h * (0.24 + i * 0.22))
        draw.rounded_rectangle(
            [bar_x0, by, bar_x0 + int((bar_x1 - bar_x0) * width_factor), by + bar_h],
            radius=bar_h // 2,
            fill=(37, 99, 235, 255),
        )
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    base = make_icon(256)
    ICON_PATH.parent.mkdir(parents=True, exist_ok=True)
    base.save(
        ICON_PATH,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)],
    )
    print(f"wrote {ICON_PATH}")


if __name__ == "__main__":
    main()
