"""Write ui/pixa.ico and ui/logo_p.png from the pictures in "Bilder Logo". Run: python tools/make_icon.py"""
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SRC, UI = ROOT / "Bilder Logo", ROOT / "ui"


def load(name: str, box=None) -> Image.Image:
    """The picture without the faint specks around the drawing, cut to its edges."""
    img = Image.open(SRC / name).convert("RGBA")
    img = img.crop(box) if box else img
    img.putalpha(img.getchannel("A").point(lambda a: 0 if a < 60 else a))
    return img.crop(img.getchannel("A").point(lambda a: 255 if a > 200 else 0).getbbox())


def square(img: Image.Image, size: int, margin: float) -> Image.Image:
    inner = round(size * (1 - 2 * margin))
    scale = inner / max(img.size)
    small = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    out = Image.new("RGBA", (size, size))
    out.paste(small, ((size - small.width) // 2, (size - small.height) // 2))
    return out


framed = load("PIXA-Symbol im blau-violetten Rahmen-6.png")
letter = load("PIXA-Logo mit blau-violettem Bandsymbol-4.png", (300, 160, 960, 890))  # without the word PIXA
icons = [square(framed, s, 0 if s < 48 else 0.03) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)]
icons[-1].save(UI / "pixa.ico", sizes=[i.size for i in icons], append_images=icons[:-1])
letter.resize((round(letter.width * 44 / letter.height), 44), Image.LANCZOS).save(UI / "logo_p.png")
