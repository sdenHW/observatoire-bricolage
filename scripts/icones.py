"""Icônes de l'application (PWA) générées avec Pillow : un toit et trois barres de prix sur fond vert."""
from pathlib import Path

from PIL import Image, ImageDraw

VERT = (120, 190, 32)
FORET = (61, 122, 12)
BLANC = (255, 255, 255)


def icon(size, safe=1.0, radius=0.22):
    """safe : part de l'icône occupée par le motif (0,8 pour la zone sûre des icônes « maskable »)."""
    scale = 4
    big = size * scale
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    if radius:
        draw.rounded_rectangle((0, 0, big - 1, big - 1), radius=int(big * radius), fill=VERT)
    else:
        draw.rectangle((0, 0, big, big), fill=VERT)
    unit = big * safe / 100
    offset = (big - big * safe) / 2

    def p(x, y):
        return (offset + x * unit, offset + y * unit)
    # Toit
    draw.line([p(18, 46), p(50, 20), p(82, 46)], fill=BLANC, width=int(9 * unit), joint="curve")
    # Barres (graphique)
    for x, top in ((30, 58), (45, 48), (60, 38)):
        draw.rounded_rectangle((*p(x, top), *p(x + 10, 80)), radius=int(2.5 * unit), fill=FORET if x != 60 else BLANC)
    return image.resize((size, size), Image.LANCZOS)


def write_icons(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    icon(192).save(directory / "icone-192.png", optimize=True)
    icon(512).save(directory / "icone-512.png", optimize=True)
    icon(512, safe=0.72, radius=0).save(directory / "icone-maskable-512.png", optimize=True)
    icon(180, radius=0).convert("RGB").save(directory / "apple-touch-icon.png", optimize=True)
