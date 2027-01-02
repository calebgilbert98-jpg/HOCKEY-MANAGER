"""Tour2 lane2: camp battle board, practice preselect, waivers clause
blocks + priority chips, offer-sheet disabled terms + guide, trade
block context panels, playoffs projected path."""
import os
from datetime import date
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _player(pid, name, pos="CENTER", age=27, ovr=75, pot=None,
            injured=False, salary=2_000_000, years=2, nmc=False,
            ntc=False, mntc=0):
    return NS(
        id=pid, full_name=name, primary_position=pos, age=age,
        overall=ovr, overall_rating=lambda ovr=ovr: ovr,
        potential=pot if pot is not None else ovr,
        is_injured=injured, on_waivers=False, salary=salary,
        contract=NS(salary=salary, years_remaining=years,
                    no_movement_clause=nmc, no_trade_clause=ntc,
                    modified_ntc_teams=mntc,
                    modified_ntc_approved=False))


def _team(name="Boston Bruins", roster=None, ahl=None, prospects=None,
          conf="Eastern"):
    return NS(team_name=name, league_name="National Hockey League",
              conference=conf, division="Atlantic",
              roster=roster or [], ahl_roster=ahl or [],
              prospects=prospects or [], trade_block=[],
              wins=0, losses=0, ot_losses=0, points=0,
              cap_space=9_000_000, draft_picks={})


def _game(team, teams=None):
    return NS(user_team=team,
              league=NS(teams=teams or [team], season_year=2026,
                        preseason_stories=[]),
              current_date=date(2026, 9, 15), waiver_list=[],
              add_news=lambda *a: None)


def _mw():
    return NS(show_screen=lambda *a: None, show_player=lambda p: None,
              _navigating=False)


def _roster():
    roster = [_player(f"f{i}", f"Forward {i}", "CENTER", 25, 90 - i)
              for i in range(14)]
    roster += [_player(f"d{i}", f"Defence {i}", "LEFT_DEFENSE", 26, 85 - i)
               for i in range(7)]
    roster += [_player("g1", "Starter Goalie", "GOALIE", 28, 84),
               _player("g2", "Backup Goalie", "GOALIE", 23, 78, pot=86)]
    return roster


# 1. Camp ---------------------------------------------------------------

def test_camp_picture_locks_bubble_goalies_prospects():
    from native_ui.screens.camp import camp_picture
    ahl = [_player("a1", "Bubble Wing", "LEFT_WING", 22, 76, pot=84),
           _player("a2", "Third Goalie", "GOALIE", 21, 72, pot=83)]
    pic = camp_picture(_team(roster=_roster(), ahl=ahl))
    f = pic["groups"]["F"]
    assert len(f["locks"]) == 11 and f["bubble"]
    assert f["locks"][0][0].full_name == "Forward 0"
    assert pic["goalies"][0][0].full_name == "Starter Goalie"
    assert any(p.full_name == "Bubble Wing" for p, _ in pic["prospects"])
    assert pic["pool_size"] == 25


def test_camp_screen_battle_board_no_void(app):
    from native_ui.screens.camp import CampScreen
    from PySide6.QtWidgets import QLabel
    scr = CampScreen(_game(_team(roster=_roster())), _mw())
    scr.refresh()
    text = " | ".join(w.text() for w in scr.findChildren(QLabel))
    for needle in ("Camp battles — forwards", "Goalie battle",
                   "Prospects to watch", "Locks vs bubble",
                   "Dates & next steps", "Starter Goalie"):
        assert needle.lower() in text.lower(), needle
    assert "No camp report yet" not in text


# 2. Practice -----------------------------------------------------------

def test_practice_preselects_top_healthy(app):
    from native_ui.screens.practice_center import (
        PracticeCenterScreen, _top_player)
    roster = _roster()
    roster[0].is_injured = True  # best player hurt -> next healthy top
    assert _top_player(roster).full_name == "Forward 1"
    scr = PracticeCenterScreen(_game(_team(roster=roster)), _mw())
    scr.refresh()
    assert scr._selected_player is not None
    assert scr._selected_player.full_name == "Forward 1"
    from PySide6.QtWidgets import QLabel
    text = " | ".join(w.text() for w in scr.findChildren(QLabel))
    assert "Forward 1" in text
    assert "Select a player" not in text


# 3. Waivers ------------------------------------------------------------

def _waiver_roster():
    return [
        _player("nmc", "Nmc Star", ovr=88, nmc=True),
        _player("ntc", "Ntc Star", ovr=87, ntc=True),
        _player("mntc", "List Star", ovr=86, ntc=True, mntc=10),
        _player("hurt", "Hurt Star", ovr=85, injured=True),
        _player("free", "Free Star", ovr=84),
    ]


def test_waivers_clause_and_injury_block_reasons():
    from native_ui.screens.waivers import _eligible, _place_on_waivers
    team = _team(roster=_waiver_roster())
    game = _game(team)
    rows = {d["player"].id: d for d in _eligible(game)}
    # A no-trade clause does not stop waivers; a no-move clause does.
    for pid in ("nmc", "hurt"):
        assert rows[pid]["block_reason"], pid
    for pid in ("ntc", "mntc"):
        assert rows[pid]["block_reason"] == "", pid
    assert rows["free"]["block_reason"] == ""
    for pid in ("nmc", "hurt"):
        ok, msg = _place_on_waivers(game, rows[pid]["player"])
        assert not ok and msg, pid
        assert not rows[pid]["player"].on_waivers


def test_waivers_screen_disabled_buttons_and_priority_chips(app):
    from native_ui.screens.waivers import WaiversScreen
    from PySide6.QtWidgets import QLabel, QPushButton
    team = _team(roster=_waiver_roster())
    others = [_team(f"Team {i}") for i in range(3)]
    scr = WaiversScreen(_game(team, [team] + others), _mw())
    scr.refresh()
    btns = [b for b in scr.findChildren(QPushButton)
            if b.text() in ("Waive", "Demote")]
    assert len(btns) == 5
    # Off: the no-move clause and the injured player. A no-trade clause
    # does not stop waivers.
    assert sum(1 for b in btns if not b.isEnabled()) == 2
    assert all(b.toolTip() for b in btns if not b.isEnabled())
    text = " | ".join(w.text() for w in scr.findChildren(QLabel))
    assert "#1" in text and "(you)" in text  # priority chips


def test_waivers_wire_row_renders(app):
    from native_ui.screens.waivers import WaiversScreen
    from PySide6.QtWidgets import QPushButton
    team = _team(roster=_waiver_roster())
    game = _game(team)
    wire_p = _player("w1", "Wire Player", ovr=70)
    wire_p.on_waivers = True
    wire_p.waiver_days = 1
    game.waiver_list = [wire_p]
    scr = WaiversScreen(game, _mw())
    scr.refresh()
    assert any(b.text() == "Claim"
               for b in scr.findChildren(QPushButton))


# 4. Offer sheets -------------------------------------------------------

def test_offer_sheets_terms_disabled_without_target_and_guide(app):
    from native_ui.screens.offer_sheets import (
        OfferSheetsScreen, _compensation_tiers)
    team = _team(roster=_roster())
    scr = OfferSheetsScreen(_game(team), _mw())
    scr.refresh()
    assert not scr._aav_slider.isEnabled()
    assert not scr._yrs_slider.isEnabled()
    assert not scr._present_btn.isEnabled()
    guide = scr._guide_lbl.text()
    assert "July 1" in guide and "December 1" in guide
    assert "Compensation by AAV" in guide
    assert "Your cap space" in guide and "own picks" in guide
    tiers = _compensation_tiers(104_000_000)
    assert tiers and tiers[0][1] == "No compensation"
    assert "Four 1st" in tiers[-1][1]
    # Selecting a target enables terms again.
    scr._items = [(_player("rfa", "Rfa Target", age=23), team, 4_000_000)]
    scr._on_select(0)
    assert scr._aav_slider.isEnabled() and scr._yrs_slider.isEnabled()
    scr._on_select(-1)
    assert not scr._aav_slider.isEnabled()


# 5. Trade block --------------------------------------------------------

def test_trade_block_context_panels(app):
    from native_ui.screens.trade_block import (
        TradeBlockScreen, _roster_context)
    roster = _roster()
    roster[0].contract.years_remaining = 1
    roster[0].contract.salary = 8_000_000
    team = _team(roster=roster)
    ctx = _roster_context(_game(team))
    assert ctx["expiring"] and ctx["expiring"][0].full_name == "Forward 0"
    assert ctx["depth"]["F"]["nhl"] == 14
    assert ctx["depth"]["G"]["spots"] == 2
    scr = TradeBlockScreen(_game(team), _mw())
    scr.refresh()
    assert "Forward 0" in scr._ctx_labels["expiring"].text()
    assert "Roster: 23/23" in scr._ctx_labels["cap"].text()
    assert "Forwards: 14/14" in scr._ctx_labels["depth"].text()
    assert scr._block_list.maximumHeight() <= 90  # empty: no void list


# 6. Playoffs -----------------------------------------------------------

def _playoff_game():
    teams, series = [], []
    names = [("Boston Bruins", "BOS", "Eastern", 88),
             ("Montreal Canadiens", "MTL", "Eastern", 80),
             ("Buffalo Sabres", "BUF", "Eastern", 84),
             ("Detroit Red Wings", "DET", "Eastern", 82),
             ("Carolina Hurricanes", "CAR", "Eastern", 86),
             ("Florida Panthers", "FLA", "Eastern", 87),
             ("Columbus Blue Jackets", "CBJ", "Eastern", 79),
             ("New Jersey Devils", "NJD", "Eastern", 83),
             ("Utah Hockey Club", "UTA", "Western", 81),
             ("Minnesota Wild", "MIN", "Western", 85),
             ("Chicago Blackhawks", "CHI", "Western", 78),
             ("Colorado Avalanche", "COL", "Western", 89),
             ("Calgary Flames", "CGY", "Western", 80),
             ("Edmonton Oilers", "EDM", "Western", 88),
             ("Anaheim Ducks", "ANA", "Western", 77),
             ("Dallas Stars", "DAL", "Western", 86)]
    for name, abbr, conf, ovr in names:
        roster = [_player(f"{abbr}{i}", f"{abbr} P{i}",
                          "GOALIE" if i == 0 else "CENTER", 27, ovr)
                  for i in range(19)]
        teams.append(_team(name, roster=roster, conf=conf))
    for i in range(0, 16, 2):
        (n1, a1, _, _), (n2, a2, _, _) = names[i], names[i + 1]
        series.append({"id": str(i), "team1": a1, "team1_name": n1,
                       "team2": a2, "team2_name": n2, "team1_wins": 0,
                       "team2_wins": 0, "complete": False,
                       "winner": None, "leader": None})
    rounds = [{"key": "wild_card", "label": "Round 1", "series": series},
              {"key": "division_semifinals", "label": "Round 2",
               "series": []},
              {"key": "division_finals", "label": "Division Finals",
               "series": []},
              {"key": "conference_finals", "label": "Conference Finals",
               "series": []},
              {"key": "stanley_cup_final", "label": "Stanley Cup Final",
               "series": []}]
    return _game(teams[0], teams), rounds


def test_playoffs_projected_path_placeholders_and_cup_pick():
    from native_ui.screens.playoffs import projected_path
    game, rounds = _playoff_game()
    placeholders, finalists, cup = projected_path(game, rounds, True)
    assert [p["key"] for p in placeholders] == [
        "division_semifinals", "division_finals", "stanley_cup_final"]
    assert [len(p["cards"]) for p in placeholders] == [4, 2, 1]
    assert all(c["pick"] for p in placeholders for c in p["cards"])
    assert len(finalists) == 4
    # Strongest roster (COL 89) wins the projection.
    assert cup == "Colorado Avalanche"


def test_playoffs_screen_shows_projected_columns(app):
    from native_ui.screens.playoffs import PlayoffsScreen
    from PySide6.QtWidgets import QLabel
    game, rounds = _playoff_game()
    scr = PlayoffsScreen(game, _mw())
    scr._render({"started": False, "champion": None,
                 "current_round": None, "rounds": rounds,
                 "is_projection": True})
    # _render re-derives projection from standings when not started;
    # render placeholders directly via a started payload instead.
    scr._render({"started": True, "champion": None,
                 "current_round": "Round 1", "rounds": rounds,
                 "is_projection": True})
    text = " | ".join(w.text() for w in scr.findChildren(QLabel))
    assert "round 2" in text.lower() and "west final" in text.lower()
    assert "should win it" in text
    assert "Colorado Avalanche" in text


def test_the_bracket_is_one_picture_and_follows_the_winners(app):
    """West left, East right: every series feeds the one it leads to."""
    from PySide6.QtWidgets import QLabel

    from native_ui.screens.playoff_tree import BracketTree
    from native_ui.screens.playoffs import PlayoffsScreen
    game, rounds = _playoff_game()
    scr = PlayoffsScreen(game, _mw())
    scr._render({"started": True, "champion": None,
                 "current_round": "Round 1", "rounds": rounds,
                 "is_projection": False})
    tree = scr.findChildren(BracketTree)[0]
    # 8 into 4, 4 into 2, both conference champions into the final.
    assert len(tree._links) == 8 + 4 + 2
    words = [w.text() for w in tree.findChildren(QLabel)]
    assert words.count("Still to come") == 7
    assert words[0] == "Round 1" and "MTL" in words
