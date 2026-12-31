"""Bracket-control playoff recovery regression (2026-12-24 ledger gate).

Sim Round / Sim All / headless call PlayoffBracket.simulate_playoff_game
directly and never pass through the scheduled-day loop, so injury
recovery + suspension service froze for the whole tournament on that
path. Fix: simulate_playoff_game ticks the two teams that played, once
per game; _simulate_playoff_day keeps only the true off-day tick so
the scheduled path cannot double-tick.

Pinned here (fake GameSim, real GameManager recovery):
  direct bracket sim   -> both playing teams tick once, idle team not
  scheduled try_play   -> ticks exactly once (no day-loop double)
  playoff day, entries today already played -> no extra tick
  playoff day, no entries today (true off-day) -> everyone ticks
  no manager anywhere  -> game still sims, no raise
  manager via league._game_manager (app absent) -> ticks
"""
import os
import sys
import types as _types
from datetime import date
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from _harness_guard import stub_missing_gui_modules
stub_missing_gui_modules()

# Fake the event engine + atmosphere + stars: this test is about the
# recovery tick wiring, not game outcomes.
_sim = _types.ModuleType("simulation")


class _FakeGameSim:
    def __init__(self, home, away, **kw):
        self.home, self.away = home, away
        self.game_stats = {}
        self.notable_events = []
        self.pending_headlines = []
        self.period = 3

    def simulate_game(self):
        return {"home_score": 3, "away_score": 1}

    def _selected_goalie(self, team):
        return None


_sim.GameSim = _FakeGameSim

_atm = _types.ModuleType("arena_atmosphere")
_atm.pregame_crowd = lambda *a, **k: {"energy": 50.0, "mood": 30.0}
_atm.crowd_hype_for_tension = lambda *a, **k: 0.0

_stars = _types.ModuleType("stars")
_stars.record_game_stars = lambda *a, **k: None

# Lane I: install fakes only while THIS module's tests run.
# Installing them at import time poisoned sys.modules for every
# later-collected test (simulation.SpecialSituation/Zone import
# errors in struct7/8/9/11) -- collection-order-dependent truth.
_FAKES = {"simulation": _sim, "arena_atmosphere": _atm, "stars": _stars}
_SAVED = {}


def setup_module():
    for _k, _v in _FAKES.items():
        _SAVED[_k] = sys.modules.get(_k)
        sys.modules[_k] = _v


def teardown_module():
    for _k in _FAKES:
        if _SAVED.get(_k) is not None:
            sys.modules[_k] = _SAVED[_k]
        else:
            sys.modules.pop(_k, None)

from game_manager import GameManager  # noqa: E402
from playoff_system import PlayoffBracket, PlayoffSeries  # noqa: E402


class _NS(SimpleNamespace):
    __hash__ = object.__hash__


# games=4: below injury_data.roll_setback's 5+ threshold, so the
# countdown is deterministic (5% setback roll would flake this test).
def _player(games=4, susp=3):
    return _NS(is_injured=True, injury_type="X",
               games_remaining_injured=games, injured_today=False,
               days_missed=0, career_games_missed=0, first_name="A",
               last_name="B", games_since_return=999,
               suspension_games_remaining=susp, suspended_today=False,
               suspension_reason="hit")


def _world(app_form="manager"):
    t1 = _NS(team_name="Alpha", roster=[_player()])
    t2 = _NS(team_name="Beta", roster=[_player()])
    t3 = _NS(team_name="Gamma", roster=[_player()])
    league = _NS(teams=[t1, t2, t3], schedule=[], rivalries=[])
    gm = object.__new__(GameManager)
    gm.league = league
    gm.user_team = None
    gm.news_log = []
    gm.current_date = date(2027, 4, 20)
    gm.game_manager = gm
    bracket = PlayoffBracket(league)
    if app_form == "manager":
        bracket.app = gm
    elif app_form == "league":
        league._game_manager = gm  # app absent (restored bracket)
    elif app_form == "none":
        pass
    series = PlayoffSeries("Division Semifinals", t1, t2)
    series.series_id = "PO-test-01"
    bracket.playoff_series["division_semifinals"] = [series]
    bracket.current_round = "division_semifinals"
    league.playoff_bracket = bracket
    return gm, league, bracket, series, t1, t2, t3


def _counters(*teams):
    return [(t.roster[0].games_remaining_injured,
             t.roster[0].suspension_games_remaining) for t in teams]


def test_direct_bracket_sim_ticks_playing_teams_once():
    _gm, _lg, bracket, series, t1, t2, t3 = _world()
    assert bracket.simulate_playoff_game(series) == (3, 1)
    assert _counters(t1, t2, t3) == [(3, 2), (3, 2), (4, 3)]


def test_scheduled_path_ticks_exactly_once():
    _gm, _lg, bracket, series, t1, t2, t3 = _world()
    assert bracket.try_play_scheduled_game("PO-test-01", 1) is True
    assert _counters(t1, t2, t3) == [(3, 2), (3, 2), (4, 3)]


def test_manager_resolved_via_league_when_app_absent():
    _gm, _lg, bracket, series, t1, t2, _t3 = _world(app_form="league")
    bracket.simulate_playoff_game(series)
    assert _counters(t1, t2) == [(3, 2), (3, 2)]


def test_no_manager_still_sims():
    _gm, _lg, bracket, series, t1, t2, _t3 = _world(app_form="none")
    assert bracket.simulate_playoff_game(series) == (3, 1)
    assert _counters(t1, t2) == [(4, 3), (4, 3)]


def test_playoff_day_with_todays_entries_does_not_retick():
    gm, league, bracket, series, t1, t2, t3 = _world()
    bracket.simulate_playoff_game(series)  # bracket control played it
    league.schedule = [{"playoff": True, "date": gm.current_date,
                        "series_id": "PO-test-01", "series_game": 1,
                        "home_team": t1, "away_team": t2}]
    gm._set_continue_feedback = lambda *a, **k: None
    gm._simulate_playoff_day()
    # No second tick for t1/t2, and idle t3 does not tick on a game day.
    assert _counters(t1, t2, t3) == [(3, 2), (3, 2), (4, 3)]


def test_playoff_off_day_ticks_everyone():
    gm, league, _bracket, _series, t1, t2, t3 = _world()
    league.schedule = []
    gm._set_continue_feedback = lambda *a, **k: None
    gm._simulate_playoff_day()
    assert _counters(t1, t2, t3) == [(3, 2), (3, 2), (3, 2)]


if __name__ == "__main__":
    fns = [(n, f) for n, f in sorted(globals().items())
           if n.startswith("test_")]
    for name, fn in fns:
        fn()
        print("PASS", name)
    print(f"{len(fns)}/{len(fns)} PASS")
