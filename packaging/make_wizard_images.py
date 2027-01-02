"""Generate Inno Setup wizard art + What's New from the logo/changelog.

Run in CI before ISCC (binary BMPs are generated, never committed):
    python packaging/make_wizard_images.py
Writes packaging/wizard_image.bmp (164x314 left banner: the
official logo and name on black, version, tagline) and
packaging/wizard_small.bmp (55x55 header badge), which
installer.iss picks up via #if FileExists. Also regenerates
packaging/whats_new.txt (the installer's What's New page) from
CHANGELOG.md so the shipped notes always match the built version
without needing a CI workflow change.
"""
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLACK, WHITE, GOLD = (0, 0, 0), (232, 232, 232), (255, 199, 0)

_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:\\Windows\\Fonts\\arialbd.ttf",
    "C:\\Windows\\Fonts\\segoeuib.ttf",
]


def _font(size):
    for path in _FONT_CANDIDATES:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _version():
    try:
        with open(os.path.join(ROOT, "VERSION"),
                  encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return ""


def _art(name, width):
    art = Image.open(os.path.join(ROOT, "assets", "brand", name))
    return art.resize((width, round(art.height * width / art.width)),
                      Image.LANCZOS)


def _banner():
    img = Image.new("RGB", (164, 314), BLACK)
    logo, name = _art("pd_logo.png", 124), _art("pd_wordmark.png", 144)
    img.paste(logo, (18, 40), logo)
    img.paste(name, (10, 176), name)
    draw = ImageDraw.Draw(img)
    draw.rectangle([30, 200, 134, 201], fill=GOLD)
    for text, size, y in [
            (f"Version {_version()}" if _version() else "", 14, 222),
            ("Build a dynasty.", 12, 282)]:
        if not text:
            continue
        font = _font(size)
        w = draw.textlength(text, font=font)
        draw.text(((164 - w) / 2, y), text, font=font, fill=WHITE)
    img.save(os.path.join(ROOT, "packaging", "wizard_image.bmp"))


def _small():
    img = Image.new("RGB", (55, 55), BLACK)
    logo = _art("pd_logo.png", 47)
    img.paste(logo, (4, 8), logo)
    img.save(os.path.join(ROOT, "packaging", "wizard_small.bmp"))


if __name__ == "__main__":
    _banner()
    _small()
    print("wizard images written")
    import make_whats_new
    make_whats_new.main()
