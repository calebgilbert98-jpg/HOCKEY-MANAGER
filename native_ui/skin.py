# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Looks: one place that decides how the whole app is drawn.

Screens are written in the house palette (theme.TOKENS). On its way to
Qt every stylesheet, QColor and rich text passes through here and comes
out in the look being used: palette, accent, text size, corners,
spacing, badges, lettering and movement. So a new theme needs no change
to any screen, and no screen can drift from it.

A look is a plain dict, one choice per OPTIONS key. THEMES are ready-made
looks. The app has one; any page can have its own.

Never changed: club colours, and the red, green and gold that carry
meaning (they are only darkened or lightened until they can be read).
"""
import json
import re
from contextlib import contextmanager
from functools import lru_cache

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor as _QtColor
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QLabel, QTextEdit, QWidget

from native_ui.hub_theme import (_from_hls, _hls, _luminance, best_text_on,
                                 contrast_ratio, mix)

# --------------------------------------------------------------------------
# What can be chosen
# --------------------------------------------------------------------------

_SURFACES = ("bg", "panel", "panel_alt", "surface", "border",
             "border_strong")
_TEXTS = ("faint", "muted", "text_soft", "text", "text_strong")


def _palette(surfaces, texts, accent):
    return {**dict(zip(_SURFACES, surfaces.split())),
            **dict(zip(_TEXTS, texts.split())), "accent": accent}


PALETTES = {
    "rink": _palette(
        "#0f1216 #161a20 #1a1f26 #212731 #262d37 #39424f",
        "#717b88 #9aa3af #c4cad2 #e4e7eb #ffffff", "#4c8dff"),
    "navy": _palette(
        "#0a0e17 #0d1320 #111a2c #162032 #1e2a44 #2a3550",
        "#6b7488 #9aa4b8 #c7d0e0 #e8edf5 #ffffff", "#3b82f6"),
    "ice": _palette(
        "#e9eef3 #ffffff #f5f8fb #e6edf4 #d3dde7 #b3c2d1",
        "#5f6e7e #4a5a6a #33424f #1b2833 #0b151e", "#1260b8"),
    "programme": _palette(
        "#efe6d3 #faf4e6 #f4ecda #eadfc8 #d9ccb0 #bba985",
        "#75664d #5f513b #46392a #2d241a #17110b", "#9b2226"),
    "broadcast": _palette(
        "#08090b #101216 #14171c #1c2027 #252a33 #3c4451",
        "#7a828e #a3abb6 #ced3da #eef0f3 #ffffff", "#e5383b"),
    "film": _palette(
        "#1c1c1b #252524 #2a2a29 #333331 #3b3b39 #555552",
        "#8b8a85 #aeada7 #cfcec9 #e9e8e4 #ffffff", "#e0a030"),
    "retro": _palette(
        "#140f2b #1c1639 #221b44 #2c2356 #372c69 #524494",
        "#8d83b5 #b0a7d1 #d3cdea #eeebf9 #ffffff", "#17c3b2"),
    "blackout": _palette(
        "#000000 #050505 #0a0a0a #141414 #1c1c1c #333333",
        "#777777 #9c9c9c #c4c4c4 #ebebeb #ffffff", "#8ab4ff"),
    "contrast": _palette(
        "#000000 #000000 #0a0a0a #161616 #8a8a8a #ffffff",
        "#e6e6e6 #f0f0f0 #ffffff #ffffff #ffffff", "#ffe14d"),
}
PALETTE_LABELS = {
    "rink": "Graphite", "navy": "Navy", "ice": "Ice", "programme": "Paper",
    "broadcast": "Studio black", "film": "Charcoal", "retro": "Purple",
    "blackout": "True black", "contrast": "High contrast",
}
_ACCENTS = {"blue": "#4c8dff", "red": "#e5383b", "gold": "#e0a030",
            "teal": "#17b3a3", "green": "#35a35a", "purple": "#9a6bff",
            "orange": "#ef7d2d"}

# key -> (label, ((value, label), ...))
OPTIONS = {
    "palette": ("Colours", tuple(PALETTE_LABELS.items())),
    "accent": ("Accent", (("theme", "Theme's own"), ("club", "Club colour"),
                          ("blue", "Blue"), ("red", "Red"), ("gold", "Gold"),
                          ("teal", "Teal"), ("green", "Green"),
                          ("purple", "Purple"), ("orange", "Orange"))),
    "text": ("Text size", (("small", "Small"), ("normal", "Normal"),
                           ("large", "Large"), ("largest", "Largest"))),
    "corners": ("Corners", (("square", "Square"), ("soft", "Soft"),
                            ("round", "Round"))),
    "spacing": ("Spacing", (("tight", "Tight"), ("normal", "Normal"),
                            ("roomy", "Roomy"))),
    "badges": ("Badges", (("quiet", "Quiet"), ("colour", "Colourful"))),
    "lettering": ("Lettering", (("clean", "Clean"), ("heavy", "Heavy"),
                                ("narrow", "Narrow"), ("print", "Print"),
                                ("typewriter", "Typewriter"))),
    "motion": ("Movement", (("normal", "Normal"), ("slow", "Slow"),
                            ("off", "Off"))),
    "menu": ("Menu", (("left", "On the left"), ("right", "On the right"),
                      ("top", "Along the top"))),
    "home": ("Home layout", (("matchup", "Next game"), ("office", "Desk"),
                             ("scores", "Scoreboard"),
                             ("stories", "Front page"),
                             ("numbers", "Numbers"), ("simple", "Simple"))),
    "boxes": ("Boxes", (("filled", "Filled"), ("outlined", "Outlined"),
                        ("raised", "Raised"), ("open", "None"))),
    "headings": ("Headings", (("plain", "Plain"), ("ruled", "Underlined"),
                              ("marked", "Marked"), ("block", "Solid bar"))),
    "tables": ("Tables", (("quiet", "Quiet"), ("plain", "Plain"),
                          ("striped", "Striped"), ("lined", "Lined"))),
}
# The menu belongs to the whole window, the Home layout to Home.
APP_ONLY = ("menu",)
_TEXT_SCALE = {"small": 0.92, "normal": 1.0, "large": 1.12, "largest": 1.25}
_CORNERS = {"square": 0.0, "soft": 1.0, "round": 1.7}
_SPACING = {"tight": 0.7, "normal": 1.0, "roomy": 1.3}
_FAMILY = {
    "clean": '"Segoe UI", "Arial", sans-serif',
    "heavy": '"Segoe UI", "Arial", sans-serif',
    "narrow": '"Bahnschrift SemiCondensed", "Arial Narrow", "Segoe UI"',
    "print": '"Georgia", "Times New Roman", serif',
    "typewriter": '"Consolas", "Courier New", monospace'}


def _look(palette, **choices):
    return {"palette": palette, "accent": "theme", "text": "normal",
            "corners": "soft", "spacing": "normal", "badges": "quiet",
            "lettering": "clean", "motion": "normal", "menu": "left",
            "home": "matchup", "boxes": "filled", "headings": "plain",
            "tables": "quiet", **choices}


# key -> (name, one line about it, look)
THEMES = {
    "rink": ("Rink Night", "The house look: calm graphite, one accent.",
             _look("rink")),
    "navy": ("Dynasty Navy", "The original: navy, bold, with a launch pad "
             "of pages on Home.",
             _look("navy", badges="colour", lettering="heavy",
                   home="office")),
    "club": ("Club Colours", "Graphite, lit by your club's own colour.",
             _look("rink", accent="club", headings="marked",
                   boxes="raised")),
    "ice": ("Fresh Ice", "Bright and clean, for playing in daylight. "
            "The menu runs along the top.",
            _look("ice", menu="top", boxes="outlined", tables="plain")),
    "broadcast": ("Broadcast", "A TV scoreboard: studio black, solid bars, "
                  "scores from around the league.",
                  _look("broadcast", accent="club", corners="square",
                        lettering="narrow", menu="top", home="scores",
                        headings="block", tables="striped")),
    "programme": ("Game Programme", "A printed programme: cream paper, ruled "
                  "columns, headlines first.",
                  _look("programme", corners="square", lettering="print",
                        menu="top", home="stories", boxes="open",
                        headings="ruled", tables="lined")),
    "film": ("Film Room", "For numbers people: charcoal and amber, packed "
             "tight, team stats on Home.",
             _look("film", spacing="tight", corners="square", home="numbers",
                   boxes="outlined", headings="ruled", tables="lined")),
    "retro": ("Nineties", "Purple, teal and round corners. All of it.",
              _look("retro", corners="round", badges="colour",
                    lettering="heavy", menu="right", home="office",
                    boxes="raised", headings="block", tables="striped")),
    "blackout": ("Blackout", "True black and hardly a box, for late nights "
                 "and OLED screens.",
                 _look("blackout", motion="slow", boxes="open",
                       tables="plain")),
    "contrast": ("High Contrast", "Large text, strong lines, and a Home "
                 "with only what matters.",
                 _look("contrast", text="large", motion="off",
                       lettering="heavy", home="simple", boxes="outlined",
                       headings="marked", tables="lined")),
}
DEFAULT = "rink"


def clean(look):
    """A whole, valid look from whatever was stored."""
    out = dict(THEMES[DEFAULT][2])
    if isinstance(look, dict):
        if "menu" not in look:
            # Kept before themes had layouts: a ready-made one is still
            # that theme; one made by hand stays as it was.
            out.update(next((t for _n, _a, t in THEMES.values() if all(
                look.get(k) == t[k] for k in OPTIONS if k in look)
                and "palette" in look), {}))
        for key, (_label, choices) in OPTIONS.items():
            if look.get(key) in dict(choices):
                out[key] = look[key]
    return out


def theme_of(look):
    """The theme a look is, or None for one made by hand."""
    return next((k for k, t in THEMES.items() if t[2] == clean(look)), None)


# --------------------------------------------------------------------------
# Stored choices
# --------------------------------------------------------------------------

def _store():
    return QSettings("Puck Dynasty", "Looks")


def _read(key):
    try:
        value = json.loads(str(_store().value(key, "") or "{}"))
    except ValueError:
        value = {}
    return value if isinstance(value, dict) else {}


def _write(key, value):
    store = _store()
    store.setValue(key, json.dumps(value))
    store.sync()


class _State:
    app = None          # the app's look
    pages = None        # {page: look}
    page = None         # the page on screen
    club = None         # the club's primary colour
    painted = False     # that page has colours of its own
    forced = None       # look used inside app_look()


def load():
    _State.app = clean(_read("app"))
    _State.pages = {str(k): clean(v) for k, v in _read("pages").items()}


def app():
    if _State.app is None:
        load()
    return _State.app


def page_look(page):
    """The look this page was given, or None when it follows the app."""
    app()
    return _State.pages.get(page)


def set_app(look):
    app()
    _State.app = clean(look)
    _write("app", _State.app)


def set_page(page, look):
    """Give a page its own look; None makes it follow the app again."""
    app()
    if look is None:
        _State.pages.pop(page, None)
    else:
        _State.pages[page] = clean(look)
    _write("pages", _State.pages)


def saved():
    """{name: look} the player made and kept."""
    return {str(k): clean(v) for k, v in _read("saved").items()}


def save(name, look):
    name = str(name or "").strip()[:40]
    if name:
        _write("saved", {**saved(), name: clean(look)})
    return name


def forget(name):
    _write("saved", {k: v for k, v in saved().items() if k != name})


def set_club(primary):
    """The club colour changed. True when it changes what is drawn."""
    was, _State.club = _State.club, primary
    return was != primary and active()["accent"] == "club"


# --------------------------------------------------------------------------
# The look being drawn
# --------------------------------------------------------------------------

def active():
    if _State.forced is not None:
        return _State.forced
    look = page_look(_State.page) or app()
    if _State.painted:
        return {**look, "palette": "navy", "accent": "theme"}
    return look


def enter(page, own_colours=False):
    """This page is on screen: what is built from now on wears its look.
    `own_colours`: it was painted by hand (the Home hub), so only the
    app's text size, corners and the like apply."""
    _State.page = page
    _State.painted = own_colours


@contextmanager
def app_look():
    """For the top bar, which keeps the app's look over every page."""
    was, _State.forced = _State.forced, app()
    try:
        yield
    finally:
        _State.forced = was


def _key(look=None):
    look = look or active()
    return (*(look[k] for k in OPTIONS),
            _State.club if look["accent"] == "club" else None)


def signature():
    """What a page drawn now would look like, to compare later."""
    return _key(), _State.painted


@lru_cache(maxsize=64)
def _tones(key):
    """Every colour of a look, from its palette and accent."""
    look = dict(zip(OPTIONS, key))
    tones = dict(PALETTES[look["palette"]])
    accent = {"theme": tones["accent"], "club": key[-1] or tones["accent"],
              }.get(look["accent"]) or _ACCENTS[look["accent"]]
    light = _luminance(tones["bg"]) > 0.4
    ink = "#000000" if light else "#ffffff"
    # An accent is read as text and seen as a thin line: it must show.
    for _ in range(20):
        if contrast_ratio(accent, tones["panel"]) >= 4.0:
            break
        accent = mix(accent, ink, 0.1)
    button = accent
    for _ in range(20):
        if contrast_ratio(button, "#ffffff") >= 4.5 or \
                look["palette"] == "contrast":
            break
        button = mix(button, "#000000", 0.08)
    tones.update(
        light=light, accent=accent, accent_dark=button,
        accent_light=mix(accent, ink, 0.25 if light else 0.4),
        accent_pale=mix(accent, ink, 0.45 if light else 0.75),
        selection=mix(tones["panel"], accent, 0.22 if light else 0.28))
    return tones


def tones(look):
    """Every colour of `look`."""
    return _tones(_key(clean(look)))


def families(look):
    """Typefaces of `look`, best first."""
    return [f.strip(' "') for f in _FAMILY[look["lettering"]].split(",")]


def text_scale(look):
    return _TEXT_SCALE[look["text"]]


def tone(name):
    """One named colour of the look being drawn, ready for a painter."""
    return _tones(_key())[name]


# --------------------------------------------------------------------------
# House palette -> look
# --------------------------------------------------------------------------

_HOUSE = PALETTES["navy"]
_SURFACE_STEPS = tuple((_luminance(_HOUSE[n]), n) for n in _SURFACES)
_TEXT_STEPS = tuple((_luminance(_HOUSE[n]), n) for n in _TEXTS)
_BLUES = {
    "#3b82f6": "accent", "#2563eb": "accent_dark", "#1d4ed8": "accent_dark",
    "#1e40af": "accent_dark", "#3d7bff": "accent", "#60a5fa": "accent",
    "#7fb0ff": "accent", "#648fd1": "accent", "#6db3f2": "accent",
    "#93c5fd": "accent_light", "#a9c8ff": "accent_light",
    "#b9d4fa": "accent_light", "#dbe4ff": "accent_pale",
    "#5b6b8c": "faint", "#1e3a5f": "selection", "#1d3f7d": "selection", "#24365a": "selection",
}


_kept = set()       # clubs' colours, and ones the player painted


_washes = {}        # {the wash screens use: the club colour it is of}


def wash(house, primary):
    _washes[house.lower()] = primary


def keep(*colours):
    """These colours belong to someone: no look may change them."""
    own = set(_HOUSE.values()) | set(_BLUES) | {"#000000", "#ffffff"}
    new = {str(c).lower() for c in colours if c} - own - _kept
    if new:
        _kept.update(new)
        _colour.cache_clear()
        _sheet.cache_clear()


def _along(steps, level, tones):
    """The colour as far along the look's steps as `level` is along the
    house's."""
    if level <= steps[0][0]:
        return tones[steps[0][1]]
    for (low, a), (high, b) in zip(steps, steps[1:]):
        if level <= high:
            return mix(tones[a], tones[b],
                       (level - low) / max(high - low, 1e-9))
    return tones[steps[-1][1]]


@lru_cache(maxsize=8192)
def _colour(hex_colour, key, ink=False):
    """A house colour in the look `key`. `ink`: it draws text."""
    tones = _tones(key)
    c = hex_colour.lower()
    if c in _kept or (key[0], key[1]) == ("navy", "theme"):
        return hex_colour           # navy is the palette screens are in
    if c in _BLUES:
        return tones[_BLUES[c]]
    level = _luminance(c)
    hue, light, sat = _hls(c)
    bluish = sat < 0.18 or 0.55 <= hue <= 0.72
    if c in _washes:                # a club's colour, faint behind a row
        return mix(_washes[c], tones["panel"], 0.78 if tones["light"]
                   else 0.6)
    if bluish and level <= 0.06 and sat < 0.62:
        return _along(_SURFACE_STEPS, level, tones)
    if level > 0.15 and (sat < 0.16 or (bluish and sat < 0.5)
                         or (light > 0.93 and bluish)):
        return _along(_TEXT_STEPS, level, tones)
    if ink and tones["light"]:      # a meaning: the same hue, readable
        for _ in range(12):
            if contrast_ratio(c, tones["panel"]) >= 4.5:
                break
            c = mix(c, "#000000", 0.12)
        return c
    if tones["light"] and not ink and sat > 0.3 and level < 0.1:
        # Dark red, green or amber behind light text: paler on paper.
        return mix(tones["panel"], _from_hls(hue, 0.5, 0.7), 0.2)
    return hex_colour


_HEX = re.compile(r"#[0-9a-fA-F]{6}\b")
_COMMENT = re.compile(r"/\*.*?\*/", re.S)
_BLOCK = re.compile(r"([^{}]*)\{([^{}]*)\}")
_RGBA = re.compile(r"rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,")
_PX = re.compile(r"(\d+(?:\.\d+)?)px")
_WEIGHT = {"900": "700", "800": "700", "700": "600", "bold": "600"}


def _veil(m, key):
    """See-through colours. Greys keep to their job, which on paper means
    the other way round; the rest follow the look."""
    v = [int(m.group(i)) for i in (1, 2, 3)]
    if max(v) - min(v) < 45 and (min(v) > 180 or max(v) < 60):
        if _tones(key)["light"]:
            v = [255 - x for x in v]
    else:
        c = _colour("#%02x%02x%02x" % tuple(v), key)
        v = [int(c[i:i + 2], 16) for i in (1, 3, 5)]
    return "rgba(%d,%d,%d," % tuple(v)


def _declarations(text, key):
    """One run of `property: value;` pairs in the look `key`."""
    look, tones = dict(zip(OPTIONS, key)), _tones(key)
    size, round_, space = (_TEXT_SCALE[look["text"]],
                           _CORNERS[look["corners"]],
                           _SPACING[look["spacing"]])
    out, behind, ink_at, white = [], None, None, False
    for part in text.split(";"):
        name, colon, value = part.partition(":")
        prop = name.strip().lower()
        if not colon:
            out.append(part)
            continue
        if "#" in value:
            ink = prop == "color"
            white = white or (ink and "#ffffff" in value.lower())
            value = _HEX.sub(
                lambda m: _colour(m.group(0), key, ink), value)
            if prop in ("background", "background-color"):
                found = _HEX.findall(value)
                behind = found[0] if found else None
            elif ink:
                ink_at = len(out)
        if "rgba" in value:
            value = _RGBA.sub(lambda m: _veil(m, key), value)
        if prop == "font-size" and size != 1.0:
            value = _PX.sub(
                lambda m: "%gpx" % round(float(m.group(1)) * size, 1), value)
        elif "radius" in prop and round_ != 1.0:
            # Qt squares off a radius over half the height, so pills
            # (already round) stay as they are.
            value = _PX.sub(lambda m: "%dpx" % (
                0 if not round_ else max(float(m.group(1)), min(
                    10, round(float(m.group(1)) * round_)))), value)
        elif prop == "padding" and space != 1.0:
            value = _PX.sub(
                lambda m: "%dpx" % round(float(m.group(1)) * space), value)
        elif prop == "font-weight" and look["lettering"] != "heavy":
            value = value.replace(
                value.strip(), _WEIGHT.get(value.strip(), value.strip()))
        elif prop == "letter-spacing" and look["lettering"] == "clean":
            value = " 0px"
        elif prop == "font-family":
            value = " " + _FAMILY[look["lettering"]]
        out.append(f"{name}:{value}")
    if behind and ink_at is not None:
        # Whatever the swap did, text on its own background stays legible.
        name, _c, value = out[ink_at].partition(":")
        ink = _HEX.search(value)
        if white and _hls(behind)[2] > 0.35 \
                and contrast_ratio("#ffffff", behind) >= 3.5:
            out[ink_at] = f"{name}: #ffffff"    # white on a colour stays
        elif ink and contrast_ratio(ink.group(0), behind) < 3.6:
            out[ink_at] = f"{name}: {best_text_on(behind)}"
    return ";".join(out)


# A coloured bar on every card made every page look like a list of
# warnings. Only looks with colourful badges keep them on plain panels
# and tiles; a red, amber or green edge says something and stays.
_CARD = re.compile(r"#(?:panel|tile|draft-people-row|draft-light-row|draft-hero-card"
                   r"|draft-grid-card|line-unit|rail-row)\b[^{}]*\{[^}]*\}")
_EDGE = re.compile(
    r"border-(?:top|left):\s*[3-9]px solid\s*(#[0-9a-fA-F]{6})\s*;")


_CLUB = re.compile(r"people|#draft-|#line-unit|#rail-row")


# What a look does to whole parts of a page, whatever page it is.
_BOX = re.compile(r"(?:#(?:hub-)?panel|#tile|#hub-strip-cell)\s*$")
_HEAD = re.compile(r"(?:#panel-title|#hub-panel-head)\s*$")
_TABLE = re.compile(r"QTableWidget\s*$")
_BACK = re.compile(r"(background(?:-color)?:)\s*([^;]+);")


def _parts(selector, body, key):
    """More declarations for a box, a heading or a table."""
    look, tones = dict(zip(OPTIONS, key)), _tones(key)
    selector = selector.strip()
    back = _BACK.search(body)
    back = back.group(2).strip().lower() if back else ""
    if _BOX.search(selector):
        boxes = look["boxes"]
        edge = tones["border_strong"]
        inset = " padding-left: 8px;" if selector.endswith("#tile") else ""
        if boxes == "outlined":
            return f" border: 1px solid {edge};{inset}"
        if boxes == "raised":
            return (f"{inset} border: 1px solid {tones['border']};"
                    f" border-bottom: 3px solid {edge};")
        if boxes == "open":
            rule = "none" if selector.endswith("-cell") else (
                f"1px solid {edge}")
            # A box painted by hand keeps its paint.
            bare = back in ("", tones["panel"].lower(),
                            tones["panel_alt"].lower())
            return (" border: none; border-radius: 0px;"
                    f" border-top: {rule};"
                    + (" background: transparent;" if bare else ""))
    elif _HEAD.search(selector):
        painted = back not in ("", "transparent")
        headings = look["headings"]
        if headings == "ruled":
            return f" border-bottom: 2px solid {tones['accent']};"
        if headings == "marked":
            return (f" border-left: 4px solid {tones['accent']};"
                    " padding-left: 9px;")
        if headings == "block" and not painted:
            return (f" background: {tones['accent_dark']};"
                    f" color: {best_text_on(tones['accent_dark'])};"
                    " padding: %s 10px;" % (
                        "5px" if "hub" in selector else "0px"))
    elif _TABLE.search(selector):
        row = {"plain": tones["panel"],
               "lined": tones["panel"],
               "striped": tones["surface"]}.get(look["tables"])
        if row:
            return f" alternate-background-color: {row};"
    elif selector.endswith("QTableWidget::item") \
            and look["tables"] == "lined":
        return f" border-bottom: 1px solid {tones['border']};"
    return ""


def _plain_edges(text):
    def keep_signals(m):
        if _CLUB.search(m.group(0)):
            return ""       # a club's colour, whatever shade it is
        from native_ui.theme import TOKENS
        signals = {TOKENS[t].lower() for t in (
            "danger", "danger2", "warn", "warn2", "gold", "good")}
        return m.group(0) if m.group(1).lower() in signals else ""
    return _CARD.sub(lambda m: _EDGE.sub(keep_signals, m.group(0)), text)


@lru_cache(maxsize=8192)
def _sheet(text, key):
    text = _COMMENT.sub("", text)
    if dict(zip(OPTIONS, key))["badges"] == "quiet":
        text = _plain_edges(text)
    if "{" not in text:
        return _declarations(text, key)


    def block(m):
        body = _declarations(m.group(2), key)
        more = _parts(m.group(1), body, key)
        return "%s{%s%s}" % (m.group(1), body.rstrip().rstrip(";")
                             + ";" if more else body, more)
    return _BLOCK.sub(block, text)


def sheet(text, look=None):
    """A house stylesheet in the look being drawn (or in `look`)."""
    return _sheet(text, _key(look)) if text else text


_HTML_COLOUR = re.compile(
    r"((?:color|background)\s*[:=]\s*['\"]?)(#[0-9a-fA-F]{6})")


def html(text):
    """Rich text in the look being drawn."""
    if "<" not in text or "#" not in text:
        return text
    key = _key()
    return _HTML_COLOUR.sub(
        lambda m: m.group(1) + _colour(
            m.group(2), key, m.group(1).startswith("color")), text)


class QColor(_QtColor):
    """QColor for native_ui: a house colour given as text is drawn in
    the current look. Anything else is an ordinary QColor."""

    def __init__(self, *args):
        if len(args) == 1 and isinstance(args[0], str) \
                and len(args[0]) == 7 and args[0][0] == "#":
            args = (_colour(args[0], _key(), True),)
        super().__init__(*args)


plain = _QtColor        # a colour no look changes: the ice, a rink line


def badge(bg, fg, neutral=False, look=None):
    """(background, text) of a pill. Quiet looks keep the colour in the
    lettering, and drop it where it means nothing (positions)."""
    look = look or active()
    name = bg if isinstance(bg, str) else bg.name()
    if look["badges"] == "colour" or name.lower() in _kept:
        return bg, fg
    tones = _tones(_key(look))
    if neutral:
        return tones["surface"], tones["text_soft"]
    hue, _light, sat = _hls(name)
    if sat < 0.3:
        return tones["surface"], tones["text_soft"]
    import colorsys
    ink = "#%02x%02x%02x" % tuple(
        round(v * 255) for v in colorsys.hls_to_rgb(hue, 0.62, 0.7))
    ground = mix(tones["panel"], ink, 0.16)
    toward = "#000000" if tones["light"] else "#ffffff"
    for _ in range(14):
        if contrast_ratio(ink, ground) >= 4.5:
            break
        ink = mix(ink, toward, 0.12)
    return ground, ink


def on_button():
    """What to write in on the look's own button colour."""
    button = tone("accent_dark")
    return ("#ffffff" if contrast_ratio("#ffffff", button) >= 3.5
            else best_text_on(button))


def drawn(colour):
    """A stylesheet colour the look leaves alone (it reads rgb() as
    already decided)."""
    return "rgb(%d,%d,%d)" % plain(colour).getRgb()[:3]


def paint_badge(painter, rect, text, bg, fg, font, neutral=False):
    """One table pill. Quiet looks write a neutral one as plain text."""
    quiet = active()["badges"] == "quiet"
    bg, fg = badge(bg, fg, neutral)
    if not (neutral and quiet):
        painter.setBrush(plain(bg))
        painter.setPen(Qt.NoPen)
        r = rect.height() / 2 * min(1.0, _CORNERS[active()["corners"]])
        painter.drawRoundedRect(rect, max(r, 1), max(r, 1))
    painter.setPen(plain(fg))
    font = QFont(font)
    font.setBold(not quiet)
    painter.setFont(font)
    painter.drawText(rect, Qt.AlignCenter, text)


# --------------------------------------------------------------------------
# The way in to Qt
# --------------------------------------------------------------------------

_qt_set_sheet = QWidget.setStyleSheet
_qt_set_text = QLabel.setText
_qt_set_html = QTextEdit.setHtml


def on_dark(*widgets):
    """These sit on a picture that is dark in every look."""
    for widget in widgets:
        widget._on_dark = True


def _set_sheet(widget, text):
    widget._house_sheet = text
    look = active()
    if getattr(widget, "_on_dark", False):
        look = {**look, "palette": "navy", "accent": "theme"}
    drawn = sheet(text, look)
    if widget.styleSheet() != drawn:
        _qt_set_sheet(widget, drawn)


def _set_text(label, text):
    _qt_set_text(label, html(text) if "<" in text else text)


_qt_new_label = QLabel.__init__


def _new_label(label, *args, **kwargs):
    if args and isinstance(args[0], str) and "<" in args[0]:
        args = (html(args[0]), *args[1:])
    _qt_new_label(label, *args, **kwargs)


def _set_html(edit, text):
    _qt_set_html(edit, html(text))


def install():
    """Send every stylesheet and label through the look. Once, before
    the first window."""
    if QWidget.setStyleSheet is not _set_sheet:
        QWidget.setStyleSheet = _set_sheet
        QLabel.setText = _set_text
        QLabel.__init__ = _new_label
        QTextEdit.setHtml = _set_html


def dress_dialog(dialog, house):
    """A window opened from a page with a look of its own wears that
    look. `house` is the app's stylesheet before any look."""
    wears = None if _State.painted or _key() == _key(app()) else _key()
    if getattr(dialog, "_wears", None) == wears:
        return
    if not hasattr(dialog, "_own_sheet"):
        dialog._own_sheet = house_sheet(dialog)
    dialog.setStyleSheet((house if wears else "") + dialog._own_sheet)
    dialog._wears = wears


def house_sheet(widget):
    """The stylesheet a screen gave a widget, before the look."""
    return getattr(widget, "_house_sheet", None) or ""


def redraw(root, itself=True):
    """Put the look being drawn on widgets that already exist."""
    for widget in [*([root] if itself else ()), *root.findChildren(QWidget)]:
        text = getattr(widget, "_house_sheet", None)
        if text:
            _set_sheet(widget, text)
