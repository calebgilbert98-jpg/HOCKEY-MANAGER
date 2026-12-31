"""Puck Dynasty hub theme engine (Phase 1) -- pure Python, no Qt.

A theme is a plain dict::

    {
        "name": str,
        "roles": {                      # the 7 user-editable colours
            "background": "#rrggbb", "tiles": "#rrggbb",
            "panel": "#rrggbb", "headers": "#rrggbb",
            "strip": "#rrggbb", "accent": "#rrggbb",
            "header_text": "#rrggbb",
        },
        "extras": {                     # derived, not directly edited
            "surface": "#rrggbb", "surface_alt": "#rrggbb",
            "head_surface": "#rrggbb",
            "border": "rgba(r,g,b,a)" or "#rrggbb",
            "text": "#rrggbb", "text_strong": "#rrggbb",
            "muted": "#rrggbb", "faint": "#rrggbb",
        },
    }

The parent (main_window HubPage) owns all Qt/QSS wiring; this module
only does colour maths, presets, share codes and duck-typed
persistence against a QSettings-like object (``value`` / ``setValue``
/ ``sync`` / ``remove``), so it is testable without a QApplication.
"""
import base64
import binascii
import colorsys
import copy
import hashlib
import json
import re
from urllib.parse import quote

__all__ = [
    "ROLES", "ROLE_LABELS", "EXTRA_KEYS",
    "PRESET_ORDER", "PRESET_LABELS",
    "preset_theme", "default_theme", "clone_theme", "validate_theme",
    "normalize_hex", "mix", "shade", "rgba",
    "contrast_ratio", "best_text_on", "ensure_contrast", "harmonize",
    "encode_theme", "decode_theme",
    "save_current_theme", "load_current_theme",
    "save_named_theme", "load_named_theme",
    "list_named_themes", "delete_named_theme",
]

ROLES = ("background", "tiles", "panel", "headers", "strip",
         "accent", "header_text")
ROLE_LABELS = {
    "background": "Background",
    "tiles": "Tiles",
    "panel": "Panel",
    "headers": "Headers",
    "strip": "Strip",
    "accent": "Accent",
    "header_text": "Header Text",
}
EXTRA_KEYS = ("surface", "surface_alt", "head_surface", "border",
              "text", "text_strong", "muted", "faint")

PRESET_ORDER = ["dynasty_navy", "my_team", "ice_light", "midnight",
                "retro_rink", "high_contrast"]
PRESET_LABELS = {
    "dynasty_navy": "Dynasty Navy",
    "my_team": "My Team",
    "ice_light": "Ice Light",
    "midnight": "Midnight",
    "retro_rink": "Retro Rink",
    "high_contrast": "High Contrast",
}

_CODE_PREFIX = "PDTHEME1."
_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
_RGBA_RE = re.compile(
    r"^rgba\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,"
    r"\s*(0(?:\.\d+)?|1(?:\.0+)?)\s*\)$")


# ------------------------------------------------------------------
# Colour primitives
# ------------------------------------------------------------------

def normalize_hex(s):
    """``"#rrggbb"`` (lowercase) or None. Accepts #rgb, rrggbb, #rrggbb."""
    if not isinstance(s, str):
        return None
    m = _HEX_RE.match(s.strip())
    if not m:
        return None
    h = m.group(1).lower()
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h


def _rgb(hex_color):
    h = normalize_hex(hex_color)
    if h is None:
        raise ValueError("not a hex colour: %r" % (hex_color,))
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(
        max(0, min(255, round(c))) for c in rgb)


def _clamp01(v):
    return max(0.0, min(1.0, float(v)))


def mix(a, b, t):
    """Blend hex ``a`` toward hex ``b`` by ``t`` (0=a, 1=b, clamped)."""
    t = _clamp01(t)
    ra, rb = _rgb(a), _rgb(b)
    return _hex(tuple(ra[i] + (rb[i] - ra[i]) * t for i in range(3)))


def shade(hex_color, t):
    """Lighten toward white (t>0) or darken toward black (t<0).

    ``t`` is clamped to [-1, 1]; shade(c, 1) is white, shade(c, -1)
    is black, shade(c, 0) is the colour itself (normalized)."""
    t = max(-1.0, min(1.0, float(t)))
    if t >= 0:
        return mix(hex_color, "#ffffff", t)
    return mix(hex_color, "#000000", -t)


def rgba(hex_color, alpha):
    """``"rgba(r,g,b,a)"`` string for a hex colour, alpha clamped 0-1."""
    r, g, b = _rgb(hex_color)
    return "rgba(%d,%d,%d,%.2f)" % (r, g, b, _clamp01(alpha))


def _luminance(hex_color):
    def lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(hex_color)
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast_ratio(a, b):
    """WCAG 2.x contrast ratio between two hex colours (1.0 - 21.0)."""
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def best_text_on(bg):
    """``"#ffffff"`` or ``"#111111"``, whichever reads better on ``bg``."""
    if contrast_ratio("#ffffff", bg) >= contrast_ratio("#111111", bg):
        return "#ffffff"
    return "#111111"


# --- HSL helpers (colorsys HLS; lightness steps keep hue identity) ---

def _hls(hex_color):
    r, g, b = _rgb(hex_color)
    return colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)


def _from_hls(h, light, sat):
    r, g, b = colorsys.hls_to_rgb(h % 1.0, _clamp01(light),
                                  _clamp01(sat))
    return _hex((r * 255, g * 255, b * 255))


def _with_lightness(hex_color, light, sat=None):
    h, _l, s = _hls(hex_color)
    return _from_hls(h, light, s if sat is None else sat)


def _shift_lightness(hex_color, delta):
    h, light, s = _hls(hex_color)
    return _from_hls(h, light + delta, s)



def _text_family(bg, surface=None, hue=None, sat=0.10):
    """(text, text_strong, muted, faint) readable on bg (and surface).

    Polarity is whichever of white/black text wins against the worse
    of the two backgrounds; muted/faint step from the text colour
    toward the background so the hierarchy survives a polarity flip.
    """
    refs = [bg] + ([surface] if surface else [])
    white_score = min(contrast_ratio("#ffffff", r) for r in refs)
    black_score = min(contrast_ratio("#111111", r) for r in refs)
    if white_score >= black_score:
        strong = "#ffffff"
        if hue is not None:
            text = _from_hls(hue, 0.93, sat)
            muted = _from_hls(hue, 0.74, sat)
            faint = _from_hls(hue, 0.58, sat)
        else:
            text, muted, faint = "#eef2f8", "#b9c4d6", "#8d9bb3"
        # A mid-tone background can leave the tinted text under 4.5
        # even though pure white passes; fall back to the extreme.
        if min(contrast_ratio(text, r) for r in refs) < 4.5:
            text = "#ffffff"
    else:
        strong = "#111111"
        if hue is not None:
            text = _from_hls(hue, 0.10, min(sat, 0.35))
            muted = _from_hls(hue, 0.28, min(sat, 0.30))
            faint = _from_hls(hue, 0.42, min(sat, 0.25))
        else:
            text, muted, faint = "#182234", "#43536c", "#5f7189"
        if min(contrast_ratio(text, r) for r in refs) < 4.5:
            text = "#111111"
    return text, strong, muted, faint


def _surface_steps(background):
    """(surface, surface_alt, head_surface): stepped shades of the
    background, stepping lighter on a dark page, darker on a light
    one, hue preserved so the page keeps its tint."""
    _h, light, _s = _hls(background)
    step = 0.045 if light < 0.5 else -0.045
    return tuple(
        _with_lightness(background,
                        max(0.02, min(0.98, light + step * n)))
        for n in (1, 2, 3))


def _derived_extras(roles):
    surface, surface_alt, head_surface = _surface_steps(
        roles["background"])
    text, strong, muted, faint = _text_family(roles["background"],
                                              surface)
    return {
        "surface": surface,
        "surface_alt": surface_alt,
        "head_surface": head_surface,
        "border": rgba(roles["accent"], 0.45),
        "text": text,
        "text_strong": strong,
        "muted": muted,
        "faint": faint,
    }


# ------------------------------------------------------------------
# Theme validation / cloning
# ------------------------------------------------------------------

def _valid_border(value):
    """Normalized border string or None (hex, or rgba(...) kept as-is
    so the exact current hub border survives a round-trip)."""
    if not isinstance(value, str):
        return None
    v = value.strip()
    hx = normalize_hex(v)
    if hx:
        return hx
    m = _RGBA_RE.match(v)
    if m and all(int(m.group(i)) <= 255 for i in (1, 2, 3)):
        return v
    return None


def validate_theme(obj):
    """Return a normalized theme dict, or raise ValueError.

    All 7 roles must be present and valid hex; missing extras are
    derived from the roles, present extras must be valid (border may
    be an rgba(...) string). Unknown keys are dropped, hex is
    lowercased to #rrggbb, a missing/blank name becomes "Custom".
    """
    if not isinstance(obj, dict):
        raise ValueError("theme must be an object")
    raw_roles = obj.get("roles")
    if not isinstance(raw_roles, dict):
        raise ValueError("theme is missing its roles")
    roles = {}
    for role in ROLES:
        if role not in raw_roles:
            raise ValueError("theme is missing the %s colour" % role)
        hx = normalize_hex(raw_roles[role])
        if hx is None:
            raise ValueError(
                "the %s colour is not a valid hex colour: %r"
                % (role, raw_roles[role]))
        roles[role] = hx
    extras = _derived_extras(roles)
    raw_extras = obj.get("extras")
    if raw_extras is not None:
        if not isinstance(raw_extras, dict):
            raise ValueError("theme extras must be an object")
        for key in EXTRA_KEYS:
            if key not in raw_extras:
                continue
            if key == "border":
                border = _valid_border(raw_extras[key])
                if border is None:
                    raise ValueError(
                        "the border colour is not valid: %r"
                        % (raw_extras[key],))
                extras[key] = border
            else:
                hx = normalize_hex(raw_extras[key])
                if hx is None:
                    raise ValueError(
                        "the %s colour is not a valid hex colour: %r"
                        % (key, raw_extras[key]))
                extras[key] = hx
    name = obj.get("name")
    name = name.strip() if isinstance(name, str) else ""
    return {"name": name or "Custom", "roles": roles, "extras": extras}


def clone_theme(theme):
    """Deep copy of a theme (validated/normalized on the way)."""
    return copy.deepcopy(validate_theme(theme))


# ------------------------------------------------------------------
# Presets
# ------------------------------------------------------------------

def default_theme():
    """Dynasty Navy: the exact current hub palette.

    Roles/extras from main_window HUB_SURFACE/HUB_POP/HUB_HEADER_TEXT;
    text family from native_ui.theme TOKENS (text #e8edf5,
    text_strong #ffffff, muted #9aa4b8, faint #6b7488)."""
    return {
        "name": PRESET_LABELS["dynasty_navy"],
        "roles": {
            "background": "#0c1018",
            "tiles": "#1d3f7d",
            "panel": "#3d7bff",
            "headers": "#1d3f7d",
            "strip": "#648fd1",
            "accent": "#7fb0ff",
            "header_text": "#b9d4fa",
        },
        "extras": {
            "surface": "#171d29",
            "surface_alt": "#1f2736",
            "head_surface": "#263144",
            "border": "rgba(190,205,230,0.40)",
            "text": "#e8edf5",
            "text_strong": "#ffffff",
            "muted": "#9aa4b8",
            "faint": "#6b7488",
        },
    }


_PRESETS = {
    "ice_light": {
        "name": PRESET_LABELS["ice_light"],
        "roles": {
            "background": "#eef3f8", "tiles": "#d3e3f4",
            "panel": "#b9d2ee", "headers": "#1d4e89",
            "strip": "#7fa8d4", "accent": "#0b5cad",
            "header_text": "#ffffff",
        },
        "extras": {
            "surface": "#ffffff", "surface_alt": "#e2ebf5",
            "head_surface": "#cfe0f2",
            "border": "rgba(29,78,137,0.35)",
            "text": "#16233a", "text_strong": "#0a1526",
            "muted": "#42546e", "faint": "#5d708c",
        },
    },
    "midnight": {
        "name": PRESET_LABELS["midnight"],
        "roles": {
            "background": "#05070c", "tiles": "#161d33",
            "panel": "#263154", "headers": "#10162a",
            "strip": "#3d4a6e", "accent": "#8ea6d8",
            "header_text": "#dbe4f5",
        },
        "extras": {
            "surface": "#0b0f1a", "surface_alt": "#121828",
            "head_surface": "#1a2238",
            "border": "rgba(160,175,210,0.32)",
            "text": "#e6ebf5", "text_strong": "#ffffff",
            "muted": "#a8b2c6", "faint": "#7d8aa3",
        },
    },
    "retro_rink": {
        "name": PRESET_LABELS["retro_rink"],
        "roles": {
            "background": "#f3ead8", "tiles": "#146b6b",
            "panel": "#e0c491", "headers": "#0f5257",
            "strip": "#dd7434", "accent": "#a8430f",
            "header_text": "#fff7e6",
        },
        "extras": {
            "surface": "#fffaf0", "surface_alt": "#f7ecd7",
            "head_surface": "#ead9bc",
            "border": "rgba(90,64,40,0.35)",
            "text": "#2e2418", "text_strong": "#1c140c",
            "muted": "#5c4c38", "faint": "#6f5c44",
        },
    },
    "high_contrast": {
        "name": PRESET_LABELS["high_contrast"],
        "roles": {
            "background": "#000000", "tiles": "#111111",
            "panel": "#000000", "headers": "#000000",
            "strip": "#ffff00", "accent": "#00ffff",
            "header_text": "#ffff00",
        },
        "extras": {
            "surface": "#000000", "surface_alt": "#111111",
            "head_surface": "#000000",
            "border": "rgba(255,255,255,0.85)",
            "text": "#ffffff", "text_strong": "#ffffff",
            "muted": "#f2f2f2", "faint": "#e8e8e8",
        },
    },
}



def _my_team_theme(primary, secondary):
    primary = normalize_hex(primary) or "#1d3f7d"
    secondary = normalize_hex(secondary)
    h, light, sat = _hls(primary)
    chromatic = sat >= 0.08
    if not chromatic and secondary:
        # Achromatic primary (white/black club): borrow the
        # secondary's hue so the theme still carries club identity.
        sh, _sl, ssat = _hls(secondary)
        if ssat >= 0.08:
            h, sat, chromatic = sh, ssat, True
    # Saturation for the big colour blocks: vivid but not neon.
    block_sat = max(0.35, min(0.85, sat)) if chromatic else 0.0

    # Background: near-neutral very dark, only a slight club tint --
    # tiles/headers carry the hue so a blue club is not a blue wash.
    bg_sat = min(sat * 0.35, 0.28) if chromatic else 0.0
    background = _from_hls(h, 0.055, bg_sat)
    surface = _from_hls(h, 0.10, bg_sat)
    surface_alt = _from_hls(h, 0.14, bg_sat)
    head_surface = _from_hls(h, 0.19, min(bg_sat + 0.06, 0.34)
                             if chromatic else 0.0)

    # Lightness ladder keeps tiles/headers/panel/strip pairwise
    # distinguishable (>= 0.04 apart) for dark and bright primaries.
    # Tiles/accent use the same 0.42 lightness floor as
    # HubPage._team_accent so dark primaries read on the dark page.
    tiles_light = max(0.42, min(0.55, light))
    tiles = _from_hls(h, tiles_light, block_sat)
    headers = _from_hls(h, 0.20, block_sat)          # deep shade
    panel_light = (tiles_light - 0.16 if tiles_light >= 0.50
                   else tiles_light + 0.16)          # mid shade
    panel = _from_hls(h - 8.0 / 360.0, panel_light, block_sat)
    accent = _from_hls(h, min(0.68, tiles_light + 0.18),
                       max(block_sat, 0.55) if chromatic else 0.0)
    # Strip: secondary when usable (not near-black), toned to a
    # fixed lightness rung; white secondary becomes a pale club
    # tint, black/invalid falls back to a lighter primary.
    strip = None
    if secondary:
        sh, slight, ssat = _hls(secondary)
        if slight >= 0.10:
            if ssat >= 0.08:
                strip = _from_hls(sh, 0.74,
                                  max(0.25, min(0.75, ssat)))
            else:  # white / light grey secondary
                strip = _from_hls(h, 0.74, 0.28 if chromatic else 0.0)
    if strip is None:
        strip = _from_hls(h, 0.74, block_sat)

    header_text = mix("#ffffff", accent, 0.25)
    if contrast_ratio(header_text, headers) < 4.5:
        header_text = "#ffffff"
    text, strong, muted, faint = _text_family(
        background, surface, hue=h if chromatic else None, sat=0.16)
    return {
        "name": PRESET_LABELS["my_team"],
        "roles": {
            "background": background, "tiles": tiles, "panel": panel,
            "headers": headers, "strip": strip, "accent": accent,
            "header_text": header_text,
        },
        "extras": {
            "surface": surface, "surface_alt": surface_alt,
            "head_surface": head_surface,
            "border": rgba(accent, 0.45),
            "text": text, "text_strong": strong,
            "muted": muted, "faint": faint,
        },
    }


def preset_theme(key, primary=None, secondary=None):
    """Fresh theme dict for a preset key in PRESET_ORDER.

    ``my_team`` derives from the club ``primary``/``secondary`` hex
    (falling back to Dynasty Navy blue when primary is missing or
    invalid); every other preset ignores them. Unknown keys raise
    ValueError."""
    if key == "dynasty_navy":
        return default_theme()
    if key == "my_team":
        return _my_team_theme(primary, secondary)
    if key in _PRESETS:
        return copy.deepcopy(_PRESETS[key])
    raise ValueError("unknown hub theme preset: %r" % (key,))


# ------------------------------------------------------------------
# Contrast safety + harmonizing edits
# ------------------------------------------------------------------

def ensure_contrast(theme):
    """Return ``(theme_copy, warnings)`` with unreadable text fixed.

    - header_text vs headers < 4.5:1 -> header_text becomes
      best_text_on(headers), with a warning.
    - text vs background or vs surface < 4.5:1 -> the whole
      text/text_strong/muted/faint family is re-picked for the
      background polarity, with a warning.
    - accent vs background < 3:1 -> warning only (accent is
      decorative/borders, never body text), colour left alone.

    The input theme is never mutated."""
    fixed = validate_theme(theme)
    warnings = []
    roles, extras = fixed["roles"], fixed["extras"]
    ratio = contrast_ratio(roles["header_text"], roles["headers"])
    if ratio < 4.5:
        roles["header_text"] = best_text_on(roles["headers"])
        warnings.append(
            "Header text was hard to read on the headers "
            "(%.1f:1), so it was changed to %s."
            % (ratio, roles["header_text"]))
    bg_ratio = contrast_ratio(extras["text"], roles["background"])
    surface_ratio = contrast_ratio(extras["text"], extras["surface"])
    if bg_ratio < 4.5 or surface_ratio < 4.5:
        (extras["text"], extras["text_strong"],
         extras["muted"], extras["faint"]) = _text_family(
            roles["background"], extras["surface"])
        warnings.append(
            "Body text was hard to read on the background "
            "(%.1f:1), so the text colours were adjusted."
            % min(bg_ratio, surface_ratio))
    accent_ratio = contrast_ratio(roles["accent"], roles["background"])
    if accent_ratio < 3.0:
        warnings.append(
            "Accent is very close to the background (%.1f:1); "
            "borders and highlights may be hard to see." % accent_ratio)
    return fixed, warnings


def harmonize(theme, changed_role):
    """Return a copy with derived colours following an edited role.

    Rules (only the changed role's dependents move; everything else
    the user picked stays put):

    - ``background``: surface/surface_alt/head_surface become
      stepped shades of the new background (lighter steps on a dark
      page, darker on a light one), the text family is re-picked
      for contrast, and the border follows the new text colour.
    - ``tiles``: headers follow tiles (they are paired in the
      default hub). harmonize() sees only the post-edit theme, so a
      stale paired header is indistinguishable from an explicitly
      different one; a distinct headers colour should be picked
      after tiles, and harmonize(..., "headers") never moves tiles.
      Header text is re-checked for contrast.
    - ``headers``: head_surface steps from the new headers toward
      the background; header text is re-checked for contrast.
    - ``panel`` / ``strip`` / ``accent``: the border is re-derived
      from the changed colour (panel also tints surface_alt).
    - ``header_text``: nothing derived; the user's pick stands
      (run ensure_contrast separately if a safety fix is wanted).

    The input theme is never mutated. Unknown roles raise
    ValueError."""
    if changed_role not in ROLES:
        raise ValueError("unknown hub theme role: %r" % (changed_role,))
    out = validate_theme(theme)
    roles, extras = out["roles"], out["extras"]
    if changed_role == "background":
        (extras["surface"], extras["surface_alt"],
         extras["head_surface"]) = _surface_steps(roles["background"])
        (extras["text"], extras["text_strong"],
         extras["muted"], extras["faint"]) = _text_family(
            roles["background"], extras["surface"])
        extras["border"] = rgba(extras["text"], 0.40)
    elif changed_role == "tiles":
        roles["headers"] = roles["tiles"]
        extras["head_surface"] = _shift_lightness(
            roles["headers"],
            0.06 if _hls(roles["background"])[1] < 0.5 else -0.06)
        out, _warnings = ensure_contrast(out)
    elif changed_role == "headers":
        extras["head_surface"] = mix(roles["headers"],
                                     extras["surface"], 0.35)
        out, _warnings = ensure_contrast(out)
    elif changed_role == "panel":
        extras["border"] = rgba(roles["panel"], 0.55)
        extras["surface_alt"] = mix(extras["surface"],
                                    roles["panel"], 0.18)
    elif changed_role == "strip":
        extras["border"] = rgba(roles["strip"], 0.50)
    elif changed_role == "accent":
        extras["border"] = rgba(roles["accent"], 0.55)
    # header_text: deliberate pick, no derived colours.
    return out


# ------------------------------------------------------------------
# Share codes
# ------------------------------------------------------------------

def encode_theme(theme):
    """Compact share code: ``PDTHEME1.<base64url json>.<checksum>``."""
    payload = json.dumps(validate_theme(theme), sort_keys=True,
                         separators=(",", ":")).encode("utf-8")
    body = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    checksum = hashlib.sha256(payload).hexdigest()[:8]
    return "%s%s.%s" % (_CODE_PREFIX, body, checksum)


def decode_theme(code):
    """Theme dict from a share code; ValueError (plain message) on a
    bad prefix, checksum, payload, hex colour or missing role."""
    if not isinstance(code, str) or not code.strip().startswith(
            _CODE_PREFIX):
        raise ValueError(
            "That theme code doesn't start with PDTHEME1.")
    rest = code.strip()[len(_CODE_PREFIX):]
    body, dot, checksum = rest.rpartition(".")
    if not dot or not body or not checksum:
        raise ValueError("That theme code is incomplete.")
    try:
        payload = base64.urlsafe_b64decode(
            body + "=" * (-len(body) % 4))
    except (binascii.Error, ValueError):
        raise ValueError("That theme code is damaged.")
    if hashlib.sha256(payload).hexdigest()[:8] != checksum.lower():
        raise ValueError(
            "That theme code failed its checksum -- it may have "
            "been copied incorrectly.")
    try:
        obj = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError("That theme code doesn't contain a theme.")
    try:
        return validate_theme(obj)
    except ValueError as exc:
        raise ValueError("That theme code is invalid: %s" % exc)


# ------------------------------------------------------------------
# Persistence (QSettings-duck-typed; parent passes
# QSettings("Puck Dynasty", "Hub")). Values are JSON strings under
# "hub_theme/..." keys.
# ------------------------------------------------------------------

_CURRENT_KEY = "hub_theme/current"
_NAMED_INDEX_KEY = "hub_theme/named_index"


def _named_key(name):
    return "hub_theme/named/" + quote(name, safe="")


def _sync(settings):
    sync = getattr(settings, "sync", None)
    if callable(sync):
        sync()


def _store(settings, key, theme):
    settings.setValue(key, json.dumps(validate_theme(theme),
                                      sort_keys=True))
    _sync(settings)


def _load(settings, key):
    """Validated theme stored at key, or None if missing/corrupt."""
    try:
        raw = settings.value(key)
    except Exception:
        return None
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        return validate_theme(json.loads(raw))
    except ValueError:
        return None


def save_current_theme(settings, theme):
    _store(settings, _CURRENT_KEY, theme)


def load_current_theme(settings):
    """Stored current theme, or Dynasty Navy when unset/corrupt."""
    return _load(settings, _CURRENT_KEY) or default_theme()


def _named_index(settings):
    try:
        raw = settings.value(_NAMED_INDEX_KEY)
    except Exception:
        return []
    if not isinstance(raw, str):
        return []
    try:
        names = json.loads(raw)
    except ValueError:
        return []
    if not isinstance(names, list):
        return []
    return [n for n in names if isinstance(n, str) and n.strip()]


def _save_named_index(settings, names):
    settings.setValue(_NAMED_INDEX_KEY, json.dumps(names))
    _sync(settings)


def _clean_name(name):
    name = name.strip() if isinstance(name, str) else ""
    if not name:
        raise ValueError("a theme name is required")
    return name


def save_named_theme(settings, name, theme):
    """Save under ``name`` (the stored theme's name is set to it)."""
    name = _clean_name(name)
    stored = validate_theme(theme)
    stored["name"] = name
    _store(settings, _named_key(name), stored)
    names = _named_index(settings)
    if name not in names:
        names.append(name)
        _save_named_index(settings, names)


def load_named_theme(settings, name):
    """Theme saved under ``name``, or None if missing/corrupt."""
    try:
        name = _clean_name(name)
    except ValueError:
        return None
    return _load(settings, _named_key(name))


def list_named_themes(settings):
    """Saved theme names, in the order they were first saved."""
    return _named_index(settings)


def delete_named_theme(settings, name):
    """Remove a saved theme; True if it existed."""
    try:
        name = _clean_name(name)
    except ValueError:
        return False
    existed = name in _named_index(settings) or \
        _load(settings, _named_key(name)) is not None
    settings.remove(_named_key(name))
    names = [n for n in _named_index(settings) if n != name]
    _save_named_index(settings, names)
    _sync(settings)
    return existed
