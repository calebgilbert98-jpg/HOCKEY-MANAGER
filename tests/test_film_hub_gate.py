"""Film hub gate: fantasy-pending hub tiles must not lie.

Pre-draft the roster is empty or about to be redistributed, so the
hub must not show dressed lines / full-squad practice / roster
strength numbers.  Those tiles show the truthful pending state and
route to the fantasy draft; post-draft they restore (strength
cells gain a text colour bar).
"""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _player(name, pos, ovr, age=27, goalie=False):
    return NS(full_name=name, primary_position=pos, age=age,
              is_goalie=goalie, overall_rating=lambda o=ovr: o,
              potential_grade="B", stats=NS(goals=0, assists=0),
              injury=None, is_injured=False, morale=72)


def _game(pending=True, empty=False):
    roster = [] if empty else [
        _player("Star Wing", "RIGHT_WING", 91),
        _player("Top Centre", "CENTER", 88),
        _player("Top Defense", "RIGHT_DEFENSE", 90),
        _player("Starter Goalie", "GOALIE", 89, goalie=True),
    ]
    team = NS(team_name="Boston Bruins", division="Atlantic",
              roster=roster,
              lineup={str(i): p for i, p in enumerate(roster)},
              prospects=[_player("Kid Prospect", "CENTER", 72,
                                 age=20)],
              ahl_roster=[], goals_for=0, goals_against=0,
              salary_cap=95500000,
              inbox=NS(messages=[]))
    game = NS(
        user_team=team, current_date=date(2026, 9, 15),
        pending_fantasy_draft=pending,
        league=NS(schedule=[{
            "date": date(2026, 9, 22),
            "home_team": NS(team_name="Boston Bruins"),
            "away_team": NS(team_name="Washington Capitals"),
            "league": "NHL", "preseason": True}], teams=[team]),
        game_results=[], news_log=[])
    game.game_manager = game
    game.get_continue_state = lambda: ("Continue", [])
    return game


def _hub(game):
    _app()
    from PySide6.QtWidgets import QPushButton
    from native_ui.main_window import HubPage
    shown = []
    main = NS(game=game, _BLOCKER_SCREEN_MAP={})
    main.show_screen = shown.append
    main.on_continue = lambda: shown.append("continue")
    main.topbar = NS(inbox_btn=QPushButton("INBOX"))
    hub = HubPage(main)
    hub._panel_user_hidden = set()
    hub._has_career = True
    return hub, shown


def _refresh_tiles(hub, game):
    hub._refresh_strip_preseason(game, game, game.user_team,
                                 "Boston Bruins")
    hub._refresh_tile_subs(game, game, game.user_team)


def _left_click(widget):
    from PySide6.QtCore import Qt
    widget.mousePressEvent(NS(button=lambda: Qt.LeftButton))


def test_pending_gates_lines_practice_and_strength_tiles():
    game = _game(pending=True)  # populated roster: numbers would lie
    hub, shown = _hub(game)
    _refresh_tiles(hub, game)

    for key in ("lines", "practice"):
        sub = hub._nav_tiles[key]._sub.text()
        assert "Fantasy draft pending" in sub, (key, sub)
        assert "roster not drafted yet" in sub, (key, sub)
        assert "dressed" not in sub and "Full squad" not in sub
        assert "fantasy draft" in hub._nav_tiles[key].toolTip()

    # Roster-derived strip cells: no strength/unit/prospect/cap
    # numbers from the about-to-be-redistributed roster.
    for key in ("record", "points", "gf", "ga", "pp", "pk", "cap"):
        cell = hub._strip[key]
        assert cell._val.text() == "\u2014", (key, cell._val.text())
        assert ("Fantasy draft pending" in cell._sub.text()
                or "Roster not drafted yet" in cell._sub.text()), \
            (key, cell._sub.text())
        assert "\u2588" not in cell._sub.text()  # no strength bar
    assert hub._strip["record"]._lab.text() == "Roster strength"
    # Schedule truth stays live.
    assert hub._strip["streak"]._val.text() == "Sep 22"

    # Routing: lines/practice tiles and gated strip cells go to
    # the fantasy draft, not the empty screens.
    _left_click(hub._nav_tiles["lines"])
    _left_click(hub._nav_tiles["practice"])
    _left_click(hub._strip["record"])
    assert shown == ["fantasy_draft"] * 3, shown


def test_pending_empty_roster_still_truthful():
    game = _game(pending=True, empty=True)
    hub, _shown = _hub(game)
    _refresh_tiles(hub, game)
    assert "not drafted yet" in hub._nav_tiles["lines"]._sub.text()
    assert "not drafted yet" in hub._nav_tiles["practice"]._sub.text()
    assert hub._strip["record"]._val.text() == "\u2014"
    assert hub._strip["pp"]._val.text() == "\u2014"  # not "1" prospect


def test_post_draft_restores_tiles_with_strength_bars():
    game = _game(pending=True)
    hub, shown = _hub(game)
    _refresh_tiles(hub, game)
    assert "pending" in hub._nav_tiles["lines"]._sub.text()

    game.pending_fantasy_draft = False
    _refresh_tiles(hub, game)

    assert hub._nav_tiles["lines"]._sub.text() == \
        "4 dressed \u00b7 line combinations"
    assert hub._nav_tiles["lines"].toolTip() == "Open Lines"
    assert hub._nav_tiles["practice"]._sub.text() == \
        "Full squad available \u00b7 drills"
    assert hub._nav_tiles["practice"].toolTip() == "Open Practice"

    # Strength shown again, with a colour bar in the sub.
    from native_ui.palette import rating_color
    rec = hub._strip["record"]
    assert float(rec._val.text()) > 80
    assert "\u2588" in rec._sub.text()
    assert "best Wing 91" in rec._sub.text()
    assert rating_color(89) in rec._sub.styleSheet()  # ~89.5 avg tier
    for key in ("points", "gf", "ga"):
        assert "\u2588" in hub._strip[key]._sub.text(), key
        assert hub._strip[key]._val.text() != "\u2014", key
    assert hub._strip["pp"]._val.text() == "1"  # prospects back

    # Routing restored; strip cells no longer route anywhere.
    _left_click(hub._nav_tiles["lines"])
    _left_click(hub._nav_tiles["practice"])
    _left_click(hub._strip["record"])
    assert shown == ["lines", "practice_center"], shown


def test_strength_bar_scale_and_tiers():
    from native_ui.main_window import HubPage
    from native_ui.palette import rating_color
    low, low_c = HubPage._strength_bar(68)
    mid, mid_c = HubPage._strength_bar(81)
    high, high_c = HubPage._strength_bar(92)
    assert len(low) == len(mid) == len(high) == 10
    assert low.count("\u2588") < mid.count("\u2588") \
        < high.count("\u2588")
    assert (low_c, mid_c, high_c) == (
        rating_color(68), rating_color(81), rating_color(92))
