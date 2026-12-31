"""P0 regression (2026-12-24): injury recovery / suspension service must
tick when teams_played carries Team OBJECTS (the production day-loop
form -- schedule entries hold home_team/away_team objects), not only
team-name strings.

Pre-fix, ``team.team_name not in teams_played`` never matched an object
set, so recovery never ticked in production: dressed pool collapsed
over a season (GPG 2.047, SV .931, Art Ross 167 vs name-form
2.358/.921/70.9, qa_balance_proof 8 seasons).

Semantics pinned here:
  game day      {Team} or {"Name"} -> only those teams tick
  nobody played set()               -> nothing ticks
  league off-day None               -> every team ticks (offseason
                                       healing path, day loop passes
                                       ``teams_played or None``)
"""
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# game_manager imports GUI-adjacent modules; stub like qa_balance_proof.
import types as _types
from _harness_guard import stub_missing_gui_modules
stub_missing_gui_modules()

from game_manager import GameManager


@pytest.fixture(autouse=True)
def _no_setbacks(monkeypatch):
    """Rehab setbacks (~2% a day) are a feature, but not this one."""
    import injury_data
    monkeypatch.setattr(injury_data, "roll_setback", lambda *a, **k: 0)


class _NS(SimpleNamespace):
    __hash__ = object.__hash__  # real Team objects are hashable


def _player(games=5, susp=3):
    return _NS(
        is_injured=True, injury_type="X", games_remaining_injured=games,
        injured_today=False, days_missed=0, career_games_missed=0,
        first_name="A", last_name="B", games_since_return=999,
        suspension_games_remaining=susp, suspended_today=False,
        suspension_reason="hit")


def _gm():
    gm = object.__new__(GameManager)
    t1 = _NS(team_name="Alpha", roster=[_player()],
                         ahl_roster=[], prospects=[])
    t2 = _NS(team_name="Beta", roster=[_player()],
                         ahl_roster=[], prospects=[])
    gm.league = _NS(teams=[t1, t2])
    gm.user_team = None
    gm.news_log = []
    gm.current_date = None
    return gm, t1, t2


def test_recovery_ticks_team_object_form():
    gm, t1, t2 = _gm()
    gm._process_injury_recovery({t1})
    assert t1.roster[0].games_remaining_injured == 4
    assert t2.roster[0].games_remaining_injured == 5


def test_recovery_ticks_name_form():
    gm, t1, t2 = _gm()
    gm._process_injury_recovery({"Alpha"})
    assert t1.roster[0].games_remaining_injured == 4
    assert t2.roster[0].games_remaining_injured == 5


def test_recovery_mixed_form_and_garbage():
    gm, t1, t2 = _gm()
    gm._process_injury_recovery([t2, "Alpha", None, 42])
    assert t1.roster[0].games_remaining_injured == 4
    assert t2.roster[0].games_remaining_injured == 4


def test_recovery_empty_set_ticks_nobody():
    gm, t1, t2 = _gm()
    gm._process_injury_recovery(set())
    assert t1.roster[0].games_remaining_injured == 5
    assert t2.roster[0].games_remaining_injured == 5


def test_recovery_none_ticks_everyone_off_day():
    gm, t1, t2 = _gm()
    gm._process_injury_recovery(None)
    assert t1.roster[0].games_remaining_injured == 4
    assert t2.roster[0].games_remaining_injured == 4


def test_recovery_heals_at_zero_object_form():
    gm, t1, _t2 = _gm()
    t1.roster[0].games_remaining_injured = 1
    gm._process_injury_recovery({t1})
    assert not t1.roster[0].is_injured


def test_suspension_ticks_team_object_form():
    gm, t1, t2 = _gm()
    gm._process_suspension_service({t1})
    assert t1.roster[0].suspension_games_remaining == 2
    assert t2.roster[0].suspension_games_remaining == 3


def test_suspension_none_and_empty():
    gm, t1, t2 = _gm()
    gm._process_suspension_service(set())
    assert t1.roster[0].suspension_games_remaining == 3
    gm._process_suspension_service(None)
    assert t1.roster[0].suspension_games_remaining == 2
    assert t2.roster[0].suspension_games_remaining == 2


def test_played_team_names_normalization():
    gm, t1, _t2 = _gm()
    assert gm._played_team_names(None) is None
    assert gm._played_team_names([t1, "Beta", None]) == {"Alpha", "Beta"}
    assert gm._played_team_names(set()) == set()


def test_salary_moves_ai_talent_value_only_bounded_prior():
    """Beta11 lane A: asks price off public perceived value, so salary
    is a legitimate market signal -- but only as a bounded prior
    (<=15% weight, decaying). Perturbing only contract.salary from
    $0.8M to $12M may move player_trade_value by at most the prior
    bound (3.6 ovr x 50 pick-points, before multipliers), never the
    old unbounded contract-efficiency swing. The separated cap-cost
    readout still moves freely."""
    from game_classes import Player, PlayerPosition, Contract
    from trade_engine import player_trade_value, contract_cap_cost_points

    p = Player("Test", "Player", 27, PlayerPosition.CENTER)
    p.overall_rating = lambda: 80
    values = []
    costs = []
    for salary in (800_000, 4_000_000, 12_000_000):
        p.contract = Contract(salary=salary, years_remaining=3)
        values.append(player_trade_value(p))
        costs.append(contract_cap_cost_points(p))
    # 3.6 ovr prior bound x 50 pts x 1.2 prime x 1.30 term ~= 281
    assert max(values) - min(values) <= 300, values
    assert values[-1] >= values[0], values
    assert costs[0] < costs[-1], costs
