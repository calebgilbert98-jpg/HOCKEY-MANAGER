"""Hub theme engine Phase 1 (native_ui/hub_theme.py): pure Python,
no Qt. Direct-run: python3 tests/test_hub_theme.py ; pytest works too."""
import colorsys
import copy
import itertools
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from native_ui import hub_theme as ht


class FakeSettings:
    """QSettings duck type: value/setValue/sync/remove over a dict."""

    def __init__(self):
        self.store = {}
        self.syncs = 0

    def value(self, key, default=None):
        return self.store.get(key, default)

    def setValue(self, key, value):
        self.store[key] = value

    def sync(self):
        self.syncs += 1

    def remove(self, key):
        self.store.pop(key, None)


def _hls(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) / 255.0 for i in (1, 3, 5))
    return colorsys.rgb_to_hls(r, g, b)


def _raises_value_error(fn):
    try:
        fn()
    except ValueError:
        return True
    return False


# ------------------------------------------------------------------

def test_default_exact_current_hub():
    t = ht.default_theme()
    assert t["name"] == "Dynasty Navy"
    assert t["roles"] == {
        "background": "#0c1018", "tiles": "#1d3f7d",
        "panel": "#3d7bff", "headers": "#1d3f7d",
        "strip": "#648fd1", "accent": "#7fb0ff",
        "header_text": "#b9d4fa",
    }
    assert t["extras"] == {
        "surface": "#171d29", "surface_alt": "#1f2736",
        "head_surface": "#263144",
        "border": "rgba(190,205,230,0.40)",
        # native_ui.theme TOKENS text family
        "text": "#e8edf5", "text_strong": "#ffffff",
        "muted": "#9aa4b8", "faint": "#6b7488",
    }
    assert ht.preset_theme("dynasty_navy") == t
    # Fresh dict each call: mutating one must not poison the next.
    t["roles"]["tiles"] = "#000000"
    assert ht.default_theme()["roles"]["tiles"] == "#1d3f7d"


def test_roles_and_preset_catalogue():
    assert ht.ROLES == ("background", "tiles", "panel", "headers",
                        "strip", "accent", "header_text")
    assert set(ht.ROLE_LABELS) == set(ht.ROLES)
    assert ht.PRESET_ORDER == ["dynasty_navy", "my_team", "ice_light",
                               "midnight", "retro_rink",
                               "high_contrast"]
    assert set(ht.PRESET_LABELS) == set(ht.PRESET_ORDER)
    assert _raises_value_error(lambda: ht.preset_theme("nope"))


def test_presets_valid_and_contrast_clean():
    for key in ht.PRESET_ORDER:
        t = ht.preset_theme(key, "#003E7E", "#ffffff")
        assert ht.validate_theme(t) == t, key
        fixed, warnings = ht.ensure_contrast(t)
        assert warnings == [], (key, warnings)
        assert fixed == t, key
        assert ht.contrast_ratio(
            t["roles"]["header_text"], t["roles"]["headers"]) >= 4.5
        assert ht.contrast_ratio(
            t["extras"]["text"], t["roles"]["background"]) >= 4.5
        assert ht.contrast_ratio(
            t["extras"]["text"], t["extras"]["surface"]) >= 4.5
        assert ht.contrast_ratio(
            t["roles"]["accent"], t["roles"]["background"]) >= 3.0
    # Non-my_team presets ignore club colours.
    assert ht.preset_theme("midnight", "#ff0000") == \
        ht.preset_theme("midnight")
    # Ice Light really is light with dark text; High Contrast text
    # family (incl. header/muted/faint) is >= 7:1 everywhere.
    ice = ht.preset_theme("ice_light")
    assert _hls(ice["roles"]["background"])[1] > 0.85
    assert _hls(ice["extras"]["text"])[1] < 0.25
    hc = ht.preset_theme("high_contrast")
    for fg in (hc["roles"]["header_text"], hc["extras"]["text"],
               hc["extras"]["text_strong"], hc["extras"]["muted"],
               hc["extras"]["faint"]):
        for bg in (hc["roles"]["background"], hc["extras"]["surface"],
                   hc["extras"]["surface_alt"], hc["roles"]["headers"]):
            assert ht.contrast_ratio(fg, bg) >= 7.0, (fg, bg)


def test_my_team_leafs_and_bruins_distinguishable():
    for primary, secondary in (("#003E7E", "#ffffff"),   # Leafs
                               ("#FFB81C", "#000000")):  # Bruins
        t = ht.preset_theme("my_team", primary, secondary)
        assert ht.validate_theme(t) == t
        _fixed, warnings = ht.ensure_contrast(t)
        assert warnings == [], warnings
        # Background stays near-neutral dark (no one-colour wash);
        # tiles/headers carry the club hue.
        _h, bg_light, bg_sat = _hls(t["roles"]["background"])
        assert bg_light < 0.10 and bg_sat <= 0.30
        assert _hls(t["roles"]["tiles"])[2] > bg_sat
        # Tiles/headers/panel/strip pairwise distinguishable.
        for a, b in itertools.combinations(
                ("tiles", "headers", "panel", "strip"), 2):
            ha, la, _sa = _hls(t["roles"][a])
            hb, lb, _sb = _hls(t["roles"][b])
            hue_diff = min(abs(ha - hb), 1 - abs(ha - hb)) * 360
            assert abs(la - lb) >= 0.04 or hue_diff >= 25, \
                (primary, a, b, t["roles"][a], t["roles"][b])
        assert ht.contrast_ratio(
            t["roles"]["header_text"], t["roles"]["headers"]) >= 4.5
        assert ht.contrast_ratio(
            t["extras"]["text"], t["roles"]["background"]) >= 4.5
    # Missing/invalid primary falls back to a valid readable theme.
    for primary, secondary in ((None, None), ("junk", None),
                               ("#ffffff", "#ce1148"),
                               ("#000000", "#000000")):
        t = ht.preset_theme("my_team", primary, secondary)
        assert ht.validate_theme(t) == t
        assert ht.ensure_contrast(t)[1] == []


def test_normalize_mix_shade_rgba():
    assert ht.normalize_hex("#ABC") == "#aabbcc"
    assert ht.normalize_hex("a1B2c3") == "#a1b2c3"
    assert ht.normalize_hex(" #003E7E ") == "#003e7e"
    for bad in ("", "#ab", "#abcd", "#gggggg", "blue", None, 42,
                "#1234567"):
        assert ht.normalize_hex(bad) is None, bad
    assert ht.mix("#000000", "#ffffff", 0.5) == "#808080"
    assert ht.mix("#000000", "#ffffff", 0) == "#000000"
    assert ht.mix("#000000", "#ffffff", 5) == "#ffffff"  # clamped
    assert ht.shade("#808080", 1) == "#ffffff"
    assert ht.shade("#808080", -1) == "#000000"
    assert ht.shade("#3D7BFF", 0) == "#3d7bff"
    assert _hls(ht.shade("#1d3f7d", 0.4))[1] > _hls("#1d3f7d")[1]
    assert _hls(ht.shade("#1d3f7d", -0.4))[1] < _hls("#1d3f7d")[1]
    assert ht.rgba("#7fb0ff", 0.4) == "rgba(127,176,255,0.40)"
    assert ht.rgba("#000", 2) == "rgba(0,0,0,1.00)"  # clamped


def test_contrast_known_values():
    assert abs(ht.contrast_ratio("#000000", "#ffffff") - 21.0) < 0.01
    assert abs(ht.contrast_ratio("#ffffff", "#000000") - 21.0) < 0.01
    assert abs(ht.contrast_ratio("#3d7bff", "#3d7bff") - 1.0) < 1e-9
    assert ht.best_text_on("#0c1018") == "#ffffff"
    assert ht.best_text_on("#eef3f8") == "#111111"


def test_ensure_contrast_fixes_and_never_mutates():
    t = ht.default_theme()
    t["roles"]["header_text"] = t["roles"]["headers"]  # invisible
    t["extras"]["text"] = t["roles"]["background"]     # invisible
    t["roles"]["accent"] = t["roles"]["background"]    # warn only
    original = copy.deepcopy(t)
    fixed, warnings = ht.ensure_contrast(t)
    assert t == original                       # no mutation
    assert len(warnings) == 3, warnings
    assert fixed["roles"]["header_text"] == "#ffffff"
    assert ht.contrast_ratio(fixed["roles"]["header_text"],
                             fixed["roles"]["headers"]) >= 4.5
    assert ht.contrast_ratio(fixed["extras"]["text"],
                             fixed["roles"]["background"]) >= 4.5
    assert ht.contrast_ratio(fixed["extras"]["text"],
                             fixed["extras"]["surface"]) >= 4.5
    # Accent is decorative: warned about, not changed.
    assert fixed["roles"]["accent"] == original["roles"]["accent"]
    assert any("Accent" in w for w in warnings)
    # Light background flips the text family dark.
    light = ht.preset_theme("ice_light")
    light["extras"]["text"] = "#ffffff"
    fixed, warnings = ht.ensure_contrast(light)
    assert warnings and _hls(fixed["extras"]["text"])[1] < 0.25
    assert ht.contrast_ratio(fixed["extras"]["text"],
                             fixed["roles"]["background"]) >= 4.5


def test_harmonize_background_and_tiles():
    t = ht.default_theme()
    t["roles"]["background"] = "#f3ead8"       # user goes light
    original = copy.deepcopy(t)
    out = ht.harmonize(t, "background")
    assert t == original                       # no mutation
    # Surfaces step darker than the light page, in order.
    lights = [_hls(out["extras"][k])[1]
              for k in ("surface", "surface_alt", "head_surface")]
    assert _hls("#f3ead8")[1] > lights[0] > lights[1] > lights[2]
    # Text family flipped dark and readable.
    assert _hls(out["extras"]["text"])[1] < 0.25
    assert ht.contrast_ratio(out["extras"]["text"],
                             out["roles"]["background"]) >= 4.5
    assert ht.contrast_ratio(out["extras"]["text"],
                             out["extras"]["surface"]) >= 4.5
    # Dark background: surfaces step lighter, text stays light.
    t2 = ht.default_theme()
    t2["roles"]["background"] = "#101418"
    out2 = ht.harmonize(t2, "background")
    lights2 = [_hls(out2["extras"][k])[1]
               for k in ("surface", "surface_alt", "head_surface")]
    assert lights2[0] < lights2[1] < lights2[2]
    assert _hls(out2["extras"]["text"])[1] > 0.8
    # Tiles change: paired headers follow; editing headers after
    # tiles is how a distinct header colour is set (and it does
    # not move tiles back).
    t3 = ht.default_theme()
    t3["roles"]["tiles"] = "#14532d"
    assert ht.harmonize(t3, "tiles")["roles"]["headers"] == "#14532d"
    t3["roles"]["headers"] = "#7f1d1d"
    out3 = ht.harmonize(t3, "headers")
    assert out3["roles"]["headers"] == "#7f1d1d"
    assert out3["roles"]["tiles"] == "#14532d"
    # Panel/strip/accent re-derive the border.
    for role in ("panel", "strip", "accent"):
        t4 = ht.default_theme()
        t4["roles"][role] = "#ff8800"
        border = ht.harmonize(t4, role)["extras"]["border"]
        assert border.startswith("rgba(255,136,0,"), (role, border)
    assert _raises_value_error(lambda: ht.harmonize(t, "nope"))


def test_encode_decode_round_trip_and_bad_codes():
    for key in ht.PRESET_ORDER:
        t = ht.preset_theme(key, "#003E7E", "#ffffff")
        code = ht.encode_theme(t)
        assert code.startswith("PDTHEME1.")
        assert ht.decode_theme(code) == t, key
    custom = ht.default_theme()
    custom["name"] = "Rink / Night"
    custom["roles"]["accent"] = "#FF8800"      # normalized on encode
    assert ht.decode_theme(ht.encode_theme(custom)) == \
        ht.validate_theme(custom)
    code = ht.encode_theme(ht.default_theme())
    # Bad prefix / garbage / empty.
    for bad in ("", "hello", code.replace("PDTHEME1.", "PDTHEME2."),
                "PDTHEME1.", "PDTHEME1.not-base64!!.abcd1234",
                None, 42):
        assert _raises_value_error(
            lambda bad=bad: ht.decode_theme(bad)), bad
    # Tampered checksum and tampered body both fail the checksum.
    body, checksum = code.rsplit(".", 1)
    flipped = "0" if checksum[0] != "0" else "1"
    assert _raises_value_error(
        lambda: ht.decode_theme(body + "." + flipped + checksum[1:]))
    tampered = code[:12] + ("A" if code[12] != "A" else "B") + code[13:]
    assert _raises_value_error(lambda: ht.decode_theme(tampered))
    # Valid checksum but missing roles / bad hex still rejected.
    import base64
    import hashlib
    import json
    for payload_obj in ({"name": "x", "roles": {"background": "#000"}},
                        {"roles": {r: "junk" for r in ht.ROLES}}):
        payload = json.dumps(payload_obj).encode()
        forged = "PDTHEME1.%s.%s" % (
            base64.urlsafe_b64encode(payload).decode().rstrip("="),
            hashlib.sha256(payload).hexdigest()[:8])
        assert _raises_value_error(
            lambda forged=forged: ht.decode_theme(forged))


def test_validate_and_clone():
    t = ht.validate_theme({"roles": {r: "#ABC" for r in ht.ROLES}})
    assert t["name"] == "Custom"
    assert set(t["roles"].values()) == {"#aabbcc"}
    assert set(t["extras"]) == set(ht.EXTRA_KEYS)  # extras derived
    assert _raises_value_error(lambda: ht.validate_theme(None))
    assert _raises_value_error(lambda: ht.validate_theme({}))
    missing = ht.default_theme()
    del missing["roles"]["strip"]
    assert _raises_value_error(lambda: ht.validate_theme(missing))
    bad = ht.default_theme()
    bad["extras"]["border"] = "rgba(999,0,0,0.5)"
    assert _raises_value_error(lambda: ht.validate_theme(bad))
    clone = ht.clone_theme(ht.default_theme())
    assert clone == ht.default_theme()
    clone["roles"]["tiles"] = "#000000"
    assert ht.default_theme()["roles"]["tiles"] == "#1d3f7d"


def test_named_and_current_persistence():
    settings = FakeSettings()
    # Empty settings: current falls back to Dynasty Navy.
    assert ht.load_current_theme(settings) == ht.default_theme()
    assert ht.list_named_themes(settings) == []
    assert ht.load_named_theme(settings, "Missing") is None
    assert ht.delete_named_theme(settings, "Missing") is False

    retro = ht.preset_theme("retro_rink")
    ht.save_current_theme(settings, retro)
    assert ht.load_current_theme(settings) == retro
    assert all(k.startswith("hub_theme/") for k in settings.store)

    ht.save_named_theme(settings, "Rink Night", retro)
    ht.save_named_theme(settings, "Ice / Light",
                        ht.preset_theme("ice_light"))
    assert ht.list_named_themes(settings) == ["Rink Night",
                                              "Ice / Light"]
    loaded = ht.load_named_theme(settings, "Rink Night")
    assert loaded["name"] == "Rink Night"
    assert loaded["roles"] == retro["roles"]
    # Re-saving the same name updates in place, no duplicate listing.
    ht.save_named_theme(settings, "Rink Night",
                        ht.preset_theme("midnight"))
    assert ht.list_named_themes(settings) == ["Rink Night",
                                              "Ice / Light"]
    assert ht.load_named_theme(settings, "Rink Night")["roles"] == \
        ht.preset_theme("midnight")["roles"]
    assert ht.delete_named_theme(settings, "Rink Night") is True
    assert ht.list_named_themes(settings) == ["Ice / Light"]
    assert ht.load_named_theme(settings, "Rink Night") is None

    # Corrupt stored values fall back instead of raising.
    settings.store["hub_theme/current"] = "{not json"
    assert ht.load_current_theme(settings) == ht.default_theme()
    settings.store["hub_theme/current"] = '{"roles": {}}'
    assert ht.load_current_theme(settings) == ht.default_theme()
    settings.store["hub_theme/named_index"] = "junk"
    assert ht.list_named_themes(settings) == []


if __name__ == "__main__":
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith("test_") and callable(fn)]
    for name, fn in tests:
        fn()
        print("PASS", name)
    print("%d/%d tests passed" % (len(tests), len(tests)))
