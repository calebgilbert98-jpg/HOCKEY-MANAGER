"""Prompt-pack lane E (2026-12-27): press-box development + AI signing.

- A healthy NHL press-box season stalls the potential band (was: no
  score, mu frozen, zero bust risk -- press box out-developed an NHL
  regular for B/C prospects in cohort A/B).
- NHL usage quality prices into development_environment_factor
  (was: press box env identical to a regular's).
- _evaluate_prospect_signings no longer NameErrors (swallowed) on
  prospects at a position of need.
"""
import datetime
import random
from types import SimpleNamespace

import potential_bands as pb
import prospect_development as pd
from draft_generator import create_prospect
from game_classes import PlayerPosition


def _prospect(grade="B", age=21):
    random.seed(7)
    p = create_prospect(age=18, position=PlayerPosition.CENTER,
                        potential=grade, nationality="Canada")
    p.age = age
    p.true_potential_grade = grade
    p.potential_grade = grade
    pb.ensure_band(p)
    return p


def test_press_box_season_stalls_band():
    p = _prospect()
    p.stats.games_played = 3
    p.avg_toi = "6:00"
    r = pb.annual_update(p, {"source": "nhl", "season_year": 2027},
                         rng=random.Random(1), authority=True)
    assert r is not None and r["score"] < 0
    assert pb.get_band(p)["years"] == 1


def test_tiny_healthy_farm_sample_still_unscored():
    p = _prospect()
    p.farm_season = {"league": "OHL", "gp": 5, "g": 4, "a": 4, "pts": 8,
                     "ppg": 1.6, "plus_minus": 6}
    assert pb.annual_update(p, {"source": "farm", "season_year": 2027},
                            rng=random.Random(1), authority=True) is None


def test_late_callup_with_ahl_season_not_press_box_scored():
    p = _prospect()
    p.stats.games_played = 3
    from game_classes import PlayerStats
    p.ahl_stats = p.ahl_stats or PlayerStats()
    p.ahl_stats.games_played = 60
    assert pb.annual_update(
        p, {"source": "nhl", "season_year": 2027},
        rng=random.Random(1), authority=True) is None


def test_nhl_usage_prices_into_env_factor():
    press = _prospect()
    press.stats.games_played = 3
    press.avg_toi = "6:00"
    reg = _prospect()
    reg.stats.games_played = 76
    reg.avg_toi = "16:00"
    fourth = _prospect()
    fourth.stats.games_played = 72
    fourth.avg_toi = "9:00"
    e_press = pd.development_environment_factor(press, league="NHL")
    e_fourth = pd.development_environment_factor(fourth, league="NHL")
    e_reg = pd.development_environment_factor(reg, league="NHL")
    assert e_press < e_fourth < e_reg


def test_prospect_at_position_of_need_can_be_signed():
    from ai_gm_identity import GMIdentity, GMJobSecurity
    from ai_team_management import AITeamManager
    random.seed(2)
    mgr = AITeamManager()
    mgr._league_ref = SimpleNamespace(season_year=2027)
    pros = create_prospect(age=18, position=PlayerPosition.CENTER,
                           potential="A", nationality="Canada")
    pros.age = 20
    pros.rights_team = "Test"
    pros.rights_expiry_year = 2030
    if getattr(pros, "contract", None):
        pros.contract.years_remaining = 0
    team = SimpleNamespace(team_name="Test", prospects=[pros], roster=[])
    strat = SimpleNamespace(position_needs=[PlayerPosition.CENTER])
    out = mgr._evaluate_prospect_signings(
        team, strat, GMIdentity(team_name="Test", gm_name="GM"),
        GMJobSecurity(team_name="Test"), datetime.date(2027, 7, 1))
    assert len(out) == 1 and out[0].decision_type == "sign_prospect"
