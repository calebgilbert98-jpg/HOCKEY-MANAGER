"""Hub palette (Caleb 2026-12-29): team colour is an accent only
(top bar, franchise eyebrow/rule, Continue hero); tiles, strip and
panels carry constant pop hues for every club, so a blue club no
longer renders as one lifeless blue wash."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from tests.test_hub_lane_b import _app, _game, _hub


def _hub_for(primary):
    game = _game()
    hub, main = _hub(game)
    hub._refresh_apply_theming(primary, "#000000", "#111111")
    return hub, main


def test_constant_pops_identical_for_blue_and_gold_clubs():
    from native_ui.main_window import HUB_POP
    tbl, _ = _hub_for("#002868")   # Lightning near-black blue
    bos, _ = _hub_for("#FFB81C")   # Bruins gold
    for key in tbl._nav_tiles:
        assert tbl._nav_tiles[key].styleSheet() == \
            bos._nav_tiles[key].styleSheet(), key
        assert tbl._nav_tiles[key]._hue in HUB_POP.values()
    for key in tbl._strip:
        assert tbl._strip[key].styleSheet() == \
            bos._strip[key].styleSheet(), key
        assert tbl._strip[key]._lab.styleSheet() == \
            bos._strip[key]._lab.styleSheet(), key
    # Tiles are deep navy, panels and strip blue (Caleb: not green, grey
    # or yellow), and what is written on them can be read.
    import re

    def rgb(hx):
        return [int(hx[i:i + 2], 16) for i in (1, 3, 5)]

    def light(hx):
        vals = [(c / 255 / 12.92) if c / 255 <= 0.03928
                else ((c / 255 + 0.055) / 1.055) ** 2.4 for c in rgb(hx)]
        return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]

    navy = {t._hue for t in tbl._nav_tiles.values()}
    assert len(navy) == 1
    panels = (tbl.panel_next, tbl.panel_stand, tbl.panel_lead,
              tbl.panel_form, tbl.panel_inj, tbl.panel_prosp,
              tbl.panel_mile, tbl.panel_inbox)
    hues = navy | {c._hue for c in tbl._strip.values()} \
        | {p._hue for p in panels}
    for hx in hues:
        red, green, blue = rgb(hx)
        assert blue == max(red, green, blue) and blue - red >= 90, hx
    for panel in panels:
        # Header boxes wear the tiles' navy, with text that stands out.
        assert {panel._head_hue} == navy
        ink = re.search(r"(?<![-\w])color: (#[0-9a-fA-F]{6})",
                        panel._head.styleSheet()).group(1)
        high, low = sorted((light(ink), light(panel._head_hue)),
                           reverse=True)
        assert (high + 0.05) / (low + 0.05) >= 4.5, (ink, panel._head_hue)


def test_team_colour_confined_to_eyebrow_rule_hero_topbar():
    from PySide6.QtWidgets import QPushButton
    game = _game()
    hub, main = _hub(game)

    class _Topbar:
        accent = None

        def set_team_accent(self, accent):
            self.accent = accent
    main.topbar = _Topbar()
    main.topbar.inbox_btn = QPushButton("INBOX")
    hub._refresh_apply_theming("#002868", "#001639", "#081e44")
    accent = hub._team_accent_hex
    assert accent != "#002868"          # lifted, reads on dark
    assert main.topbar.accent == accent
    assert accent in hub.eyebrow.styleSheet()
    assert accent in hub._hub_rule.styleSheet()
    # 2027-01: pressable things share one accent; the club is its crest.
    assert accent not in hub.hero.styleSheet()
    assert accent not in hub.hero_go.styleSheet()
    # No tile/strip widget carries the club colour in any form.
    for tile in hub._nav_tiles.values():
        assert accent not in tile.styleSheet()
        assert "#002868" not in tile.styleSheet()
        assert "#081e44" not in tile.styleSheet()  # old soft wash
    for cell in hub._strip.values():
        assert accent not in cell.styleSheet()
        assert "#081e44" not in cell.styleSheet()


def test_team_accent_lifts_dark_blue_keeps_bright_gold():
    from native_ui.main_window import HubPage
    for dark in ("#002868", "#003E7E"):
        lifted = HubPage._team_accent(dark)
        c = HubPage._hex_rgb(lifted)
        assert max(c) >= 180 and c[2] > c[0], (dark, lifted)
    grey = HubPage._hex_rgb(HubPage._team_accent("#000000"))
    assert grey[0] == grey[1] == grey[2] >= 90  # achromatic stays grey
    assert HubPage._team_accent("#FFB81C") == "#FFB81C"
    assert HubPage._team_accent("not-a-colour") == "#7fb0ff"


def test_standings_own_row_ice_not_club_wash():
    from tests.test_hub_lane_b import ATLANTIC
    from PySide6.QtWidgets import QLabel
    game = _game()
    hub, _main = _hub(game)
    rows = [{"name": n, "w": 20 - i, "l": 10, "otl": 2,
             "pts": 42 - 2 * i} for i, n in enumerate(ATLANTIC)]
    hub._fill_standings(rows, "Tampa Bay Lightning", "Atlantic",
                        "#002868", "rgba(0,40,104,0.16)")
    sheets = [l.styleSheet()
              for l in hub.panel_stand.findChildren(QLabel)]
    assert not any("rgba(0,40,104" in s for s in sheets)
    assert "#002868" not in hub.panel_stand._head.styleSheet()
    # Own row in the look's accent, never the club's colour. The house
    # accent is the ice blue #7fb0ff; a theme draws it in its own.
    from native_ui import skin
    assert any(skin.sheet("color: #7fb0ff;") in s for s in sheets)
    assert "#002868" not in "".join(sheets)


def test_hub_row_stat_never_wraps_name_elides():
    """Team Leaders '41 GP' wrap: stat side fixed + no-wrap, name
    side elides (other lane's _HubElideLabel fix, guarded here)."""
    game = _game()
    hub, _main = _hub(game)
    row = hub._hub_row("Felix Schulz-Wagenknecht  RW",
                       "38 PTS · 41 GP")
    name, stat = row.itemAt(0).widget(), row.itemAt(1).widget()
    assert stat.text() == "38 PTS · 41 GP"
    assert stat.wordWrap() is False
    # Stat width pinned (min == max): layout cannot squeeze it
    # onto a second line; freak-long stats elide instead.
    assert stat.minimumWidth() == stat.maximumWidth() > 0
    assert name.wordWrap() is False
    assert name.full_text().startswith("Felix Schulz")
