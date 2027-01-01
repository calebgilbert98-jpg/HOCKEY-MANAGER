"""P3/P4/P5 sweep at beta37: preseason honesty, filler panels,
empty screens.

- Standings preseason is projected order, not an alphabetical
  0-0-0 table.
- Projected strength differentiates (one decimal, not all 78).
- Lottery odds order is weakest-first numbered from #1.
- Context panels carry enough real rows to fill their screens.
- No Club snapshot filler panel remains in recall.
"""
import os
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _player(ovr, pos="C", age=27):
    return SimpleNamespace(full_name=f"P{ovr}", overall=ovr,
                           primary_position=pos, age=age, morale=70,
                           captaincy="", contract=None)


def _team(name, ovr, division="Atlantic", conf="Eastern"):
    return SimpleNamespace(
        team_name=name, division=division, conference=conf,
        roster=[_player(ovr - i % 5) for i in range(23)],
        ahl_roster=[], prospects=[], wins=0, losses=0, ot_losses=0)


def _game():
    teams = [_team("Boston Bruins", 82), _team("Buffalo Sabres", 74),
             _team("Toronto Maple Leafs", 80),
             _team("Florida Panthers", 79), _team("Ottawa Senators", 75),
             _team("Detroit Red Wings", 76),
             _team("Montreal Canadiens", 73),
             _team("Chicago Blackhawks", 70, "Central", "Western")]
    league = SimpleNamespace(teams=teams)
    gm = SimpleNamespace(league=league, user_team=teams[0])
    return SimpleNamespace(game_manager=gm, league=league,
                           user_team=teams[0])


def test_team_strength_differentiates():
    from native_ui.screens.base import _team_strength
    strong = _team_strength(_team("A", 82))
    weak = _team_strength(_team("B", 81))
    assert strong != weak
    assert strong == round(strong, 1)


def test_lottery_rows_weakest_first_numbered_from_one():
    from native_ui.screens.base import _lottery_rows
    rows = _lottery_rows(_game())
    assert rows[0][0].startswith("1. ")
    assert "Chicago" in rows[0][0]          # weakest holds best odds
    assert rows[-1][0].startswith("8. ")
    assert "Boston" in rows[-1][0]
    assert "◀ you" in rows[-1][0]


def test_standings_preseason_projected_order():
    from native_ui.screens.standings import (
        _apply_standings_sort, _standings_view_teams)
    rows = [
        {"name": "Anaheim Ducks", "gp": 0, "pts": 0, "w": 0,
         "proj": 74.2, "conf": "Western", "division": "Pacific"},
        {"name": "Boston Bruins", "gp": 0, "pts": 0, "w": 0,
         "proj": 80.6, "conf": "Eastern", "division": "Atlantic"},
        {"name": "Buffalo Sabres", "gp": 0, "pts": 0, "w": 0,
         "proj": 76.1, "conf": "Eastern", "division": "Atlantic"},
    ]
    ordered = _standings_view_teams(rows, "League Overview")
    assert [r["name"] for r in ordered][0] == "Boston Bruins"
    assert _apply_standings_sort(rows, "Points")[0]["name"] == \
        "Boston Bruins"
    # In-season: points order returns.
    for r in rows:
        r.update(gp=10, pts=5, w=2, rw=2, row=2, diff=0, gf=20)
    rows[0].update(pts=18, w=9)
    ordered = _standings_view_teams(rows, "League Overview")
    assert ordered[0]["name"] == "Anaheim Ducks"


def test_context_panels_dense_and_own(app):
    from native_ui.screens.base import context_panels
    game = _game()
    for ctx in ("history", "lottery", "playoffs", "standings",
                "gm_options", "offer_sheets", "inbox", "discipline",
                "journal", "news", "analytics"):
        panels = context_panels(game, context=ctx)
        assert panels, ctx
        titles = [t for t, _ in panels]
        assert not any("snapshot" in t.lower() for t in titles), ctx
        total_rows = sum(len(rows) for _, rows in panels)
        assert total_rows >= 8, (ctx, total_rows)


def test_history_panel_includes_user_club_projected():
    from native_ui.screens.base import context_panels
    panels = dict(context_panels(_game(), context="history"))
    div_rows = panels["Projected division order"]
    # rows are (label, value, click target) since panel names link out
    assert any("Boston" in str(row[0]) for row in div_rows)
    assert not any(row[1] == "0-0-0" for row in div_rows)


def test_no_club_snapshot_filler_in_recall():
    src = open(os.path.join(
        REPO, "native_ui/screens/recall_picker.py")).read()
    assert "Club snapshot" not in src
    assert "club_snapshot_rows" not in src


def test_position_rows_are_counts_not_averages():
    # v0.26.92 dropped position averages here (no category averages).
    from native_ui.screens.base import _position_rows
    rows = _position_rows(_game())
    assert rows and rows[0][1].isdigit()


def test_team_roster_weights_match_columns():
    # 9 weights for 10 columns made fit_table_weights bail -> void.
    import re
    src = open(os.path.join(REPO, "native_ui/screens/team.py")).read()
    m = re.search(r"fit_table_weights\(pt, \[([0-9.,\s]+)\]\)", src)
    assert m and len(m.group(1).split(",")) == 10


def test_jersey_offseason_fill_width():
    for name in ("jersey_numbers.py", "offseason_programs.py"):
        src = open(os.path.join(
            REPO, "native_ui/screens", name)).read()
        assert "fit_table_weights(self._table" in src, name


def test_shortlist_prospect_bars_scaled_not_grey_heat():
    src = open(os.path.join(
        REPO, "native_ui/screens/shortlist.py")).read()
    assert '"value": max(0, _ovr(p) - 40), "max": 60' in src
    import re
    assert not re.search(r"heatmap_panel\(\s*['\"]Draft prospects", src)


def test_offer_empty_list_capped_media_table_capped():
    offer = open(os.path.join(
        REPO, "native_ui/screens/offer_sheets.py")).read()
    assert "setMaximumHeight(185 if not targets" in offer
    media = open(os.path.join(
        REPO, "native_ui/screens/media_center.py")).read()
    assert "_jour_bottom_lay" in media
    assert "setFixedHeight" in media
