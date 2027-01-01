"""Lane B global UI: no giant PLAYER column, enum positions, context
empty/preseason panels (no snapshot filler), depth-chart soul rows
synced to lineup_source, team-colour identity."""
import os
import sys
from enum import Enum
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


class Pos(Enum):
    CENTER = "C"
    LEFT_WING = "LW"
    RIGHT_WING = "RW"
    LEFT_DEFENSE = "LD"
    RIGHT_DEFENSE = "RD"
    GOALIE = "G"


def _player(pid, name, pos, ovr, **kw):
    return NS(id=pid, full_name=name, primary_position=pos,
              age=kw.get("age", 26), overall_rating=lambda o=ovr: o,
              overall=ovr / 100, potential_grade="B",
              morale=kw.get("morale", 72), jersey_number=kw.get("num", 9),
              games_played=0, goals=0, assists=0,
              last_season=kw.get("last"), prior_season_stats=None,
              season_history=[],
              contract=NS(salary=3_000_000, cap_hit=3_000_000,
                          years_remaining=kw.get("yrs", 3)),
              captaincy=kw.get("cap", ""), is_injured=kw.get("inj", False),
              ir_status="IR" if kw.get("inj") else "None",
              recent_game_grades=kw.get("grades", []), mesh_form=0.0)


def _game():
    roster = [
        _player("lw1", "Alpha Wing", Pos.LEFT_WING, 91, num=13, cap="C",
                last={"gp": 70, "g": 30, "a": 40}),
        _player("c1", "Beta Centre", Pos.CENTER, 88, num=37,
                last={"gp": 70, "g": 20, "a": 45}),
        _player("rw1", "Gamma Wing", Pos.RIGHT_WING, 85, num=71),
        _player("ld1", "Delta Defense", Pos.LEFT_DEFENSE, 87, num=4),
        _player("rd1", "Epsilon Defense", Pos.RIGHT_DEFENSE, 82, num=2),
        _player("g1", "Zeta Goalie", Pos.GOALIE, 89, num=30),
        _player("x1", "Scratch Forward", Pos.CENTER, 74, num=19, yrs=1),
    ]
    team = NS(team_name="Toronto Maple Leafs", roster=roster,
              division="Atlantic", conference="Eastern", wins=0,
              losses=0, ot_losses=0, cap_space=5_000_000,
              lineup={"LW1": roster[0], "C1": roster[1], "RW1": roster[2],
                      "D1": roster[3], "D2": roster[4], "G1": roster[5]})
    rival = NS(team_name="Boston Bruins", division="Atlantic",
               conference="Eastern", wins=0, losses=0, ot_losses=0,
               roster=[_player("r1", "Rival Star", Pos.CENTER, 90)])
    league = NS(teams=[team, rival])
    gm = NS(user_team=team, league=league, current_date="2026-09-01")
    return NS(game_manager=gm, user_team=team, league=league), team, roster


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


def test_pos_abbr_all_spellings():
    from native_ui.screens.base import pos_abbr, player_pos
    from native_ui.utils import _clean_position
    for raw, want in [(Pos.LEFT_WING, "LW"), (Pos.CENTER, "C"),
                      (Pos.RIGHT_WING, "RW"), (Pos.LEFT_DEFENSE, "LD"),
                      (Pos.RIGHT_DEFENSE, "RD"), (Pos.GOALIE, "G"),
                      ("LEFT_WING", "LW"), ("Left Wing", "LW"),
                      ("PlayerPosition.CENTER", "C"), ("RW", "RW")]:
        assert pos_abbr(raw) == want, raw
        assert _clean_position(raw) == want, raw
    assert player_pos(_player("a", "A B", Pos.LEFT_DEFENSE, 80)) == "LD"


def test_distribute_caps_name_column():
    from native_ui.screens.base import distribute_column_widths, NAME_COL_MAX
    widths = distribute_column_widths(
        [248, 56, 64, 180], ["PLAYER", "POS", "OVR", "LEADERSHIP"], 1500)
    assert widths[0] <= NAME_COL_MAX
    # Short-word columns cap out (~13% viewport) instead of inflating
    # to fill: footage POT/FORM at 330px. Slack stays unfilled.
    assert max(widths[1:]) <= 200
    assert sum(widths) > 500
    narrow = distribute_column_widths(
        [248, 56, 64, 180], ["PLAYER", "POS", "OVR", "LEADERSHIP"], 420)
    assert sum(narrow) <= 430 and narrow[0] >= 130


def test_player_table_no_giant_player_and_pills(app):
    from native_ui.widgets.player_table import PlayerTable
    from PySide6.QtCore import Qt
    game, team, roster = _game()
    tbl = PlayerTable()
    tbl.resize(1400, 500)
    tbl.set_players(roster)
    assert tbl.horizontalHeader().sectionResizeMode(0) != 2  # not Stretch
    assert tbl.columnWidth(0) <= 280
    assert tbl.item(0, 1).text() == "LW"
    assert tbl.item(0, 1).data(Qt.UserRole + 2)  # pos pill colour
    ovr = [k for k, _l, _w in tbl.COLUMNS].index("overall")
    assert tbl.item(0, ovr).data(Qt.UserRole + 2)  # OVR tier pill
    assert "#13" in tbl.item(0, 0).text()
    assert not tbl.item(0, 0).icon().isNull()  # face chip


def test_context_panels_own_content_no_filler(app):
    from native_ui.screens.base import context_panels, empty_state_panels
    from PySide6.QtWidgets import QLabel
    game, team, roster = _game()
    for ctx in ("draft", "history", "records", "analytics", "journal",
                "discipline", "stats", "standings", "playoffs", "ahl",
                "news", "camp", "offer_sheets", "trade_block",
                "shortlist", "draft_central", "lottery", "compare",
                "fantasy", "multiplayer", "gm_options", "inbox"):
        titles = [t for t, _ in context_panels(game, context=ctx)]
        assert titles, ctx
        assert not any("snapshot" in t.lower() or "league best" in t.lower()
                       or t == "Top players" for t in titles), (ctx, titles)
    # Last-season / projected labelling is honest.
    stats = dict(context_panels(game, context="stats"))
    assert any("Last season" in t for t in stats)
    assert any("70" in str(r) for rows in stats.values() for r in rows)
    standings = dict(context_panels(game, context="standings"))
    assert all("Projected" in t for t in standings)
    w = empty_state_panels(game, "No draft yet", context="draft")
    texts = [lab.text() for lab in w.findChildren(QLabel)]
    assert not any("Club snapshot" in t for t in texts)


def test_depth_chart_soul_and_synced_source(app):
    from native_ui.screens.roster import RosterScreen
    from PySide6.QtWidgets import QLabel
    game, team, roster = _game()
    mw = NS(show_screen=lambda *a: None, show_player=lambda p: None,
            _navigating=False)
    scr = RosterScreen(game, mw)
    scr.resize(1500, 900)
    scr._load_depth()
    texts = [lab.text() for lab in scr._depth_inner.findChildren(QLabel)]
    joined = " | ".join(texts)
    for name in ("Alpha Wing", "Beta Centre", "Zeta Goalie",
                 "Scratch Forward"):
        assert name in joined, name
    assert "FORWARDS" in joined and "DEFENCE" in joined
    assert "LW" in texts and "LD" in texts and "G" in texts
    assert not any("LEFT_WING" in t or "PlayerPosition" in t for t in texts)
    assert "Synced with Edit Lines" in joined


def test_identity_band_team_colours_and_narrow(app):
    from native_ui.screens.captains import CaptainsScreen
    game, team, roster = _game()
    mw = NS(show_screen=lambda *a: None, _navigating=False)
    scr = CaptainsScreen(game, mw)
    scr.resize(1400, 800)
    scr._refresh_identity()
    assert "Toronto Maple Leafs" in scr._identity_chip.text()
    from native_ui.team_colors import colors
    assert colors("Toronto Maple Leafs")["primary"].lower() in \
        scr._identity_band.styleSheet().lower()
    scr.resize(700, 800)
    scr._refresh_identity()
    assert scr._identity_chip.text() == "TOR"  # no overlap/clip
    # Captains table: shared layout, enum pos, pills
    scr.refresh()
    assert scr._cand_table.columnWidth(0) <= 280
    poss = {scr._cand_table.item(r, 1).text()
            for r in range(scr._cand_table.rowCount())}
    assert poss <= {"LW", "C", "RW", "LD", "RD", "G"}, poss
