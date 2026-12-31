"""Generate Inno Setup wizard art + What's New from the logo/changelog.

Run in CI before ISCC (binary BMPs are generated, never committed):
    python packaging/make_wizard_images.py
Writes packaging/wizard_image.bmp (164x314 left banner: Dynasty
Navy gradient, logo, name, version, tagline) and
packaging/wizard_small.bmp (55x55 header badge), which
installer.iss picks up via #if FileExists. Also regenerates
packaging/whats_new.txt (the installer's What's New page) from
CHANGELOG.md so the shipped notes always match the built version
without needing a CI workflow change.
"""
import os

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGO = os.path.join(ROOT, "PUCK DYNASTY LOGO.png")
NAVY_TOP = (13, 24, 48)
NAVY_BOTTOM = (29, 63, 125)  # #1d3f7d approved hub navy
ROYAL = (61, 123, 255)       # #3d7bff accent rule
HEADER_TEXT = (185, 212, 250)  # #b9d4fa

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


def _banner():
    logo = Image.open(LOGO).convert("RGBA")
    img = Image.new("RGB", (164, 314), NAVY_TOP)
    draw = ImageDraw.Draw(img)
    for y in range(314):
        t = y / 313
        draw.line([(0, y), (164, y)], fill=tuple(
            int(NAVY_TOP[i] + (NAVY_BOTTOM[i] - NAVY_TOP[i]) * t)
            for i in range(3)))
    badge = logo.resize((132, 132), Image.LANCZOS)
    img.paste(badge, (16, 18), badge)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 162, 164, 165], fill=ROYAL)
    for text, size, y, fill in [
            ("PUCK", 28, 178, (255, 255, 255)),
            ("DYNASTY", 25, 212, (255, 255, 255)),
            (f"Version {_version()}" if _version() else "", 14, 252,
             HEADER_TEXT),
            ("Build a dynasty.", 12, 282, HEADER_TEXT)]:
        if not text:
            continue
        font = _font(size)
        w = draw.textlength(text, font=font)
        draw.text(((164 - w) / 2, y), text, font=font, fill=fill)
    img.save(os.path.join(ROOT, "packaging", "wizard_image.bmp"))


def _small():
    logo = Image.open(LOGO).convert("RGBA")
    img = Image.new("RGB", (55, 55), NAVY_TOP)
    badge = logo.resize((55, 55), Image.LANCZOS)
    img.paste(badge, (0, 0), badge)
    img.save(os.path.join(ROOT, "packaging", "wizard_small.bmp"))


if __name__ == "__main__":
    _banner()
    _small()
    print("wizard images written")
    import make_whats_new
    make_whats_new.main()
