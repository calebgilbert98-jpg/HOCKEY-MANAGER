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
    # Deep navy tiles; blue panels/strip carry colour,
    # royal-blue panels (Caleb: green looks weird, go blue),
    # no yellow/brass warm accent (Caleb).
    assert {t._hue for t in tbl._nav_tiles.values()} == {"#1d3f7d"}
    assert {c._hue for c in tbl._strip.values()} == {"#648fd1"}
    assert tbl.panel_next._hue == "#3d7bff"
    assert "2px solid rgba(29,63,125,0.95)" in \
        tbl._nav_tiles["roster"].styleSheet()
    for hx in ("#648fd1", "#3d7bff"):  # blue carries colour; tiles deep navy
        rgb = [int(hx[i:i+2], 16) for i in (1, 3, 5)]
        assert max(rgb) - min(rgb) >= 90, hx  # not grey (Caleb)
    assert "qlineargradient" in tbl._nav_tiles["roster"].styleSheet()
    assert "rgba(29,63,125,0.88)" in tbl._nav_tiles["roster"].styleSheet()
    for panel in (tbl.panel_next, tbl.panel_stand, tbl.panel_lead,
                  tbl.panel_form, tbl.panel_inj, tbl.panel_prosp,
                  tbl.panel_mile, tbl.panel_inbox):
        assert panel._hue == "#3d7bff"  # blue panel body kept
        # Header boxes: exact Points / Goals-per-game strip colour.
        assert panel._head_hue == "#648fd1"
        assert panel._head_hue == tbl._strip["points"]._hue
        assert panel._head_hue == tbl._strip["gf"]._hue
        assert panel._head_hue in panel._head.styleSheet() or \
            "rgba(100,143,209" in panel._head.styleSheet()
        # Header text bright slate tint, not muted slate-on-slate.
        assert "color: #b9d4fa" in panel._head.styleSheet()
        assert "color: #648fd1" not in panel._head.styleSheet()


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
    assert accent in hub.hero.styleSheet()
    assert accent in hub.hero_arrow.styleSheet()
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
    assert any("#7fb0ff" in s for s in sheets)  # own row ice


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
