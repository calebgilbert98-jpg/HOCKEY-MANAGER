"""Semantic colours with a colourblind-safe mode (ops/feel/a11y lane).

Before this, good/bad was red-vs-green hardcoded in ~70 places
(#22c55e/#ef4444 family) -- the exact pair deuteranopia/protanopia
(~8% of men) cannot separate, and there was no setting at all.

Two palettes, same semantic keys:
- standard: the existing red/green look (unchanged default).
- colourblind: Okabe-Ito-derived -- good = bluish green #009E73,
  bad = vermillion #D55E00, warn = yellow #F0E442, info = sky blue
  #56B4E9. Good/bad differ in lightness as well as hue, so they stay
  separable under deuteranopia, protanopia and tritanopia simulation
  (asserted in qa_ops_feel_a11y.py) and in greyscale.

Colour is never the only channel where this palette is wired:
attribute bars and ratings print the number, W/L chips print the
letter, tone labels print their word. The palette makes the colour
channel agree with the text channel for colourblind players too.

Mode lives in settings.json ui_preferences.colour_vision
("Standard" / "Colourblind-safe"), Settings > Interface. Reads are
mtime-cached: screens call semantic() per widget, not per file read.
"""
import json
import os

STANDARD = {
    "good": "#22c55e",
    "bad": "#ef4444",
    "warn": "#eab308",
    "info": "#3B82F6",
    "neutral": "#8b95ab",
    "elite": "#4ade80",
    "strong": "#a3e635",
}

COLOURBLIND = {
    "good": "#009E73",    # Okabe-Ito bluish green
    "bad": "#D55E00",     # Okabe-Ito vermillion
    "warn": "#F0E442",    # Okabe-Ito yellow
    "info": "#56B4E9",    # Okabe-Ito sky blue
    "neutral": "#8b95ab",
    "elite": "#56B4E9",   # sky blue: top tier reads by lightness+hue
    "strong": "#009E73",
}

_cache = {"mtime": None, "mode": "Standard"}


def _settings_path():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), "settings.json")


def colour_vision_mode():
    """'Standard' or 'Colourblind-safe' from settings.json (cached)."""
    path = _settings_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return "Standard"
    if _cache["mtime"] == mtime:
        return _cache["mode"]
    mode = "Standard"
    try:
        with open(path) as f:
            raw = json.load(f)
        v = ((raw or {}).get("ui_preferences") or {}).get("colour_vision")
        if str(v).lower().startswith("colourblind") or \
                str(v).lower().startswith("colorblind"):
            mode = "Colourblind-safe"
    except Exception:
        pass
    _cache["mtime"] = mtime
    _cache["mode"] = mode
    return mode


def palette(mode=None):
    if mode is None:
        mode = colour_vision_mode()
    return COLOURBLIND if str(mode).lower().startswith(
        ("colourblind", "colorblind")) else STANDARD


def semantic(name, mode=None):
    """Hex for a semantic key: good/bad/warn/info/neutral/elite/strong."""
    return palette(mode).get(name, STANDARD["neutral"])


def rating_color(value, mode=None):
    """Attribute-bar colour: bad <60, warn 60-79, good 80+."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0
    return semantic("good" if v >= 80 else "warn" if v >= 60 else "bad",
                    mode)
