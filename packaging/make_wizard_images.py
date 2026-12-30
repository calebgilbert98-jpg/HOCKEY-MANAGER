"""Generate Inno Setup wizard art from the Puck Dynasty logo.

Run in CI before ISCC (binary BMPs are generated, never committed):
    python packaging/make_wizard_images.py
Writes packaging/wizard_image.bmp (164x314 left banner) and
packaging/wizard_small.bmp (55x55 header badge), which installer.iss
picks up via #if FileExists.
"""
import os

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGO = os.path.join(ROOT, "PUCK DYNASTY LOGO.png")
BG = (10, 14, 23)  # matches splash #0a0e17


def _banner():
    logo = Image.open(LOGO).convert("RGBA")
    img = Image.new("RGB", (164, 314), BG)
    badge = logo.resize((148, 148), Image.LANCZOS)
    img.paste(badge, (8, 24), badge)
    img.save(os.path.join(ROOT, "packaging", "wizard_image.bmp"))


def _small():
    logo = Image.open(LOGO).convert("RGBA")
    img = Image.new("RGB", (55, 55), BG)
    badge = logo.resize((55, 55), Image.LANCZOS)
    img.paste(badge, (0, 0), badge)
    img.save(os.path.join(ROOT, "packaging", "wizard_small.bmp"))


if __name__ == "__main__":
    _banner()
    _small()
    print("wizard images written")
