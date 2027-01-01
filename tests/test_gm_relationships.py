"""Stature, respect, feuds and game pressure have to reach the game
(checked by playing 110 days of v0.26.103). No Qt needed."""
import os
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import reputation_system as rs


def _team(name, rep=60, years=0):
    gm = NS(role=NS(name="GENERAL_MANAGER"), full_name=name + " GM",
            reputation=rep, career_reputation=0, reputation_history=[],
            controversy=10, base_controversy=10, controversy_history=[],
            years_with_team=years)
    return NS(team_name=name, gm_name=name + " GM", roster=[], staff=[gm])


@pytest.fixture
def clock():
    now = [date(2028, 1, 10)]
    rs.register_date_provider(lambda: now[0])
    yield now
    rs.register_date_provider(None)


# ------------------------------------------------------------- stature
def test_first_signing_moves_stature_a_little_not_to_the_floor():
    team = _team("A", rep=60)
    rs._nudge_gm_rep(team, -2, "overpay_signing")
    assert rs.gm_stature(team) == 58
    fresh = _team("B", rep=60)
    rs._nudge_gm_rep(fresh, 4, "team_friendly_signing")
    assert rs.gm_stature(fresh) == 64


def test_cup_adds_to_the_seeded_name():
    team = _team("A", rep=60)
    assert rs.award_championship(team.staff[0], 2027) == 68


def test_tenure_is_one_point_per_season_capped_at_five():
    team = _team("A", rep=60, years=3)
    assert rs.gm_stature(team) == 60          # hired today: no credit
    gm = team.staff[0]
    for season in range(1, 8):
        rs.update_staff_reputation(gm, team_win_pct=0.5)
        gm.years_with_team += 1
        assert rs.gm_tenure_years(team) == season
        assert rs.gm_stature(team) == 60 + min(season, 5)
    gm.years_with_team = 0                    # new club, new clock
    assert rs.gm_stature(team) == 60


def _signing(monkeypatch, salary, market):
    from game_manager import GameManager
    seen = []
    monkeypatch.setattr(rs, "evaluate_contract_decision",
                        lambda p, aav, expected, **k:
                        seen.append(rs.contract_verdict(aav, expected)) or {})
    team = NS(add_player=lambda *a: None, team_name="A")
    gm = NS(user_team=team, league=None, news_log=[], current_date=None,
            add_news=lambda *a, **k: None,
            _fa_asking_price=lambda p, team=None: market)
    GameManager._finalize_contract_signing(
        gm, NS(full_name="P", overall_rating=lambda: 80), salary, 3,
        salary, True)
    return seen[0]["verdict"]


def test_signings_are_judged_against_the_market(monkeypatch):
    assert _signing(monkeypatch, 4_000_000, 6_000_000) == "steal"
    assert _signing(monkeypatch, 6_000_000, 6_000_000) == "fair"
    assert _signing(monkeypatch, 9_000_000, 6_000_000) == "megadeal"


def test_free_agents_weigh_the_gms_name(monkeypatch):
    import player_decision
    import ufa_consideration as uc
    monkeypatch.setattr(player_decision, "contract_appeal",
                        lambda *a, **k: (0.5, []))
    star = NS(overall_rating=lambda: 95)
    respected, clown = _team("A", rep=85), _team("B", rep=22)
    good = uc._score_offer(star, {"team": respected, "aav": 1}, None, None)[0]
    bad = uc._score_offer(star, {"team": clown, "aav": 1}, None, None)[0]
    assert good == pytest.approx(0.55) and bad == pytest.approx(0.45)
    assert rs.gm_ask_premium(respected) == 1.0
    assert 1.0 < rs.gm_ask_premium(clown) <= 1.06


# ------------------------------------------------------------- respect
def test_fair_deals_build_respect_and_a_fleece_builds_heat(clock):
    a, b = _team("A"), _team("B")
    league = NS(rivalries=[], teams=[a, b])
    for _ in range(4):
        rs.record_trade_outcome(league, a, b, 1.0)
    assert rs.gm_gm_respect(league, a, b) > 55
    rs.record_trade_outcome(league, a, b, 1.6, upset_b=True)
    assert rs.gm_gm_heat(league, a, b) == 40
    assert rs.gm_trade_greed_mult(league, a, b)[0] > 1.0


# --------------------------------------------------------------- feuds
def test_grudges_carry_the_game_date_and_fade(clock):
    a, b = _team("A"), _team("B")
    rivalries = []
    calm = rs.game_tension(a, b, rivalries)
    rs.record_game_incident(rivalries, a, b, "star_injured", "x")
    assert rivalries[0]["incidents"][0]["date"] == "2028-01-10"
    hot = rs.game_tension(a, b, rivalries)
    assert hot > calm + 20
    assert rs.fresh_violent_incident(rivalries, a, b)
    clock[0] += timedelta(days=9)
    cooler = rs.game_tension(a, b, rivalries)
    clock[0] += timedelta(days=90)
    assert hot > cooler > rs.game_tension(a, b, rivalries)
    assert not rs.fresh_violent_incident(rivalries, a, b)


def test_one_fight_does_not_make_a_rivalry_for_life(clock):
    a, b = _team("A"), _team("B")
    rivalries = []
    rs.record_game_incident(rivalries, a, b, "fight", "x")
    for _ in range(3):
        rs.decay_rivalries(rivalries)
    assert rivalries == []


# ------------------------------------------------------- game pressure
def test_punishment_order_starts_a_coach_feud():
    from simulation import GameSim
    home, away = _team("H"), _team("V")
    sim = NS(home_team=home, away_team=away, home_score=0, away_score=0,
             period=1, is_playoff=False, _live_tension=lambda: 90)
    assert GameSim._game_state_for(sim, home)["opponent"] is away
    assert GameSim._game_state_for(sim, away)["opponent"] is home


def test_bad_blood_raises_the_controversy_rolls(monkeypatch):
    import random
    import controversy_system as cs
    stirred = []
    monkeypatch.setattr(cs, "_on_ice_skaters", lambda sim, team: [team])
    monkeypatch.setattr(cs, "pick_instigator", lambda men: NS(id=1))
    monkeypatch.setattr(cs, "instigation_tendency", lambda p: 0.3)
    monkeypatch.setattr(cs, "_resolve_stirring",
                        lambda *a: stirred.append(1))
    a, b = _team("A"), _team("B")

    def times(rivalries):
        random.seed(4)
        stirred.clear()
        for _ in range(1500):
            cs.maybe_pot_stirring(NS(home_team=a, away_team=b, home_score=0,
                             away_score=0, period=1, rivalries=rivalries))
        return len(stirred)

    feud = []
    rs.add_rivalry(feud, a, b, "team_team", 80, "playoff_series", "x")
    assert rs.get_rivalry_heat(feud, a, b)["heat"] >= 50
    assert times(feud) > times([]) * 1.15


def test_two_men_with_history_feud_on_the_ice():
    import attribute_composites as ac
    import composite_events as ce
    one, two, other = NS(id=1), NS(id=2), NS(id=3)
    rivalries = [{"kind": "player_player", "a": ("player", "1"),
                  "b": ("player", "2"), "intensity": 90}]
    sim = NS(rivalries=rivalries, home_team=NS(roster=[one, other]),
             away_team=NS(roster=[two]))
    assert ce.feud_between(sim, one, two)
    assert not ce.feud_between(sim, one, other)
    assert ac._personal_feud(one, sim) == 0.9
    assert ac._personal_feud(other, sim) == 0.0