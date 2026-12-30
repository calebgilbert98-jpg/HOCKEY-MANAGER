"""Team-colour identity for the native UI (code-drawn, no assets).

Single source: team_identity_system.NHLTeamIdentity (authentic NHL
colours). Alias-normalises the name variants the engine uses
("New York Islanders" vs identity table's "NY Islanders", accents),
and falls back to a deterministic hue so expansion/renamed clubs
still get an identity instead of generic blue.
"""
import colorsys
import hashlib
import re
import unicodedata

_ALIASES = {
    "new york islanders": "NY Islanders",
    "new york rangers": "NY Rangers",
    "montreal canadiens": "Montreal Canadiens",
    "utah mammoth": "Utah Hockey Club",
    "arizona coyotes": "Utah Hockey Club",
    "st louis blues": "St. Louis Blues",
    "saint louis blues": "St. Louis Blues",
}
_ABBR = {
    "Anaheim Ducks": "ANA", "Boston Bruins": "BOS", "Buffalo Sabres": "BUF",
    "Calgary Flames": "CGY", "Carolina Hurricanes": "CAR",
    "Chicago Blackhawks": "CHI", "Colorado Avalanche": "COL",
    "Columbus Blue Jackets": "CBJ", "Dallas Stars": "DAL",
    "Detroit Red Wings": "DET", "Edmonton Oilers": "EDM",
    "Florida Panthers": "FLA", "Los Angeles Kings": "LAK",
    "Minnesota Wild": "MIN", "Montreal Canadiens": "MTL",
    "Nashville Predators": "NSH", "New Jersey Devils": "NJD",
    "New York Islanders": "NYI", "NY Islanders": "NYI",
    "New York Rangers": "NYR", "NY Rangers": "NYR",
    "Ottawa Senators": "OTT", "Philadelphia Flyers": "PHI",
    "Pittsburgh Penguins": "PIT", "San Jose Sharks": "SJS",
    "Seattle Kraken": "SEA", "St. Louis Blues": "STL",
    "Tampa Bay Lightning": "TBL", "Toronto Maple Leafs": "TOR",
    "Utah Hockey Club": "UTA", "Utah Mammoth": "UTA",
    "Vancouver Canucks": "VAN", "Vegas Golden Knights": "VGK",
    "Washington Capitals": "WSH", "Winnipeg Jets": "WPG",
}
_cache = {}
_ident = None


def _norm(name):
    s = unicodedata.normalize("NFKD", str(name or ""))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z ]", "", s.lower()).strip()


def _identity():
    global _ident
    if _ident is None:
        try:
            from team_identity_system import NHLTeamIdentity
            _ident = NHLTeamIdentity()
        except Exception as e:  # loud, not silent: identity degrades to hash hues
            print(f"[team_colors] identity table unavailable: {e}")
            _ident = False
    return _ident or None


def abbr(name):
    if not name:
        return "???"
    if name in _ABBR:
        return _ABBR[name]
    words = [w for w in re.split(r"\s+", str(name)) if w]
    return "".join(w[0] for w in words[:3]).upper() or "???"


def _rgb(hexstr):
    m = re.match(r"^#([0-9a-fA-F]{6})$", str(hexstr or "").strip())
    if not m:
        return None
    n = int(m.group(1), 16)
    return (n >> 16) & 255, (n >> 8) & 255, n & 255


def mix(a, b, t):
    ca, cb = _rgb(a), _rgb(b)
    if not ca or not cb:
        return a
    return "#%02x%02x%02x" % tuple(round(ca[i] + (cb[i] - ca[i]) * t)
                                   for i in range(3))


def rgba(hexstr, alpha):
    c = _rgb(hexstr)
    return f"rgba({c[0]},{c[1]},{c[2]},{alpha})" if c else hexstr


def _fallback_primary(name):
    h = int(hashlib.md5(_norm(name).encode()).hexdigest()[:6], 16)
    r, g, b = colorsys.hls_to_rgb((h % 360) / 360.0, 0.42, 0.65)
    return "#%02x%02x%02x" % (int(r * 255), int(g * 255), int(b * 255))


def colors(name):
    """dict(primary, secondary, accent, on_primary, deep, soft, wash, glow, abbr)"""
    key = str(name or "")
    if key in _cache:
        return _cache[key]
    primary = secondary = accent = on_primary = None
    ident = _identity()
    if ident is not None:
        tc = ident.get_team_colors(key) or ident.get_team_colors(
            _ALIASES.get(_norm(key), ""))
        if tc is not None:
            primary, secondary, accent = tc.primary, tc.secondary, tc.accent
            on_primary = tc.text_on_primary
    if not _rgb(primary or ""):
        primary = _fallback_primary(key or "puck dynasty")
    if not _rgb(secondary or "") or _norm(secondary) in ("ffffff",):
        secondary = mix(primary, "#ffffff", 0.55)
    if not _rgb(accent or ""):
        accent = secondary
    if not _rgb(on_primary or ""):
        r, g, b = _rgb(primary)
        on_primary = "#0a0e17" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 \
            else "#ffffff"
    out = {
        "primary": primary, "secondary": secondary, "accent": accent,
        "on_primary": on_primary,
        "deep": mix(primary, "#000000", 0.45),
        "soft": mix(primary, "#0e1626", 0.55),
        "wash": rgba(primary, 0.16), "glow": rgba(primary, 0.35),
        "abbr": abbr(key),
    }
    _cache[key] = out
    return out


def readable_on_dark(hexstr, floor=150):
    """Primary colours are picked for jerseys, not dark UI: navy/black
    clubs (VAN, TOR, WPG...) render near-invisible as text on the
    #111a2c chip.  Lighten toward white until luminance clears the
    floor; hue family is preserved."""
    c = _rgb(hexstr)
    if not c:
        return hexstr
    for t in (0.0, 0.25, 0.45, 0.62, 0.78):
        out = mix(hexstr, "#ffffff", t)
        r, g, b = _rgb(out)
        if 0.299 * r + 0.587 * g + 0.114 * b >= floor:
            return out
    return mix(hexstr, "#ffffff", 0.78)


def chip_text(name):
    """Rich-text team chip for QLabel HTML: coloured abbr block + name."""
    c = colors(name)
    return (f"<span style='background:#111a2c;"
            f"color:{readable_on_dark(c['primary'])};"
            f"font-weight:800;'>&nbsp;{c['abbr']}&nbsp;</span>&nbsp;{name}")


def make_chip(name, parent=None):
    """QLabel pill: team primary bg, abbr + name. Code-drawn identity."""
    from PySide6.QtWidgets import QLabel
    c = colors(name)
    lab = QLabel(f"{c['abbr']}  {name}", parent)
    lab.setStyleSheet(
        f"background:#111a2c; color:{readable_on_dark(c['primary'])};"
        "font-size:12px; font-weight:800; letter-spacing:1px;"
        f"border:1px solid {c['primary']}; border-radius:4px;"
        "padding:3px 10px;")
    return lab
