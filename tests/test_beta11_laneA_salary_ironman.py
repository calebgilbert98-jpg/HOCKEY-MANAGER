"""Beta11 lane A regression: perceived-value salary pricing, bounded
salary prior in AI valuation, ironman durability trait, dress swap.

Caleb delegated the salary/ironman taste calls (2026-12-26); constants
live in salary_cap_system (MARKET_*) and injury_data (IRONMAN_*).
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import injury_data
import salary_cap_system as scs


def make_player(pid="p1", age=27, ovr=82, pos="C", gp=0, pts=0,
                salary=4_000_000, prone=27, dur=70):
    p = SimpleNamespace()
    p.id = pid
    p.full_name = f"Player {pid}"
    p.age = age
    p.overall_rating = lambda: ovr
    p.primary_position = SimpleNamespace(value=pos, name=pos)
    p.games_played = gp
    p.points = pts
    p.stats = SimpleNamespace(games_played=gp, points=pts,
                              save_percentage=0.0, saves=0,
                              shots_against=0)
    p.contract = SimpleNamespace(salary=salary, years_remaining=3,
                                 entry_level=False)
    p.injury_proneness = prone
    p.durability = dur
    p.potential_grade = "C"
    p.recent_game_grades = []
    return p


# --- perceived-value pricing -------------------------------------------------

def test_pricing_deterministic_and_stable():
    p = make_player()
    assert scs.market_pricing_overall(p) == scs.market_pricing_overall(p)
    assert scs.perceived_value_overall(p) == scs.perceived_value_overall(p)


def test_pricing_not_truth_curve():
    # A sealed 95 and a sealed 75 with the same public identity must not
    # price 20 ovr apart: belief shrinkage + noise compress the spread.
    star = make_player(pid="same", ovr=95)
    depth = make_player(pid="same", ovr=75)
    spread = (scs.market_pricing_overall(star)
              - scs.market_pricing_overall(depth))
    assert 0 < spread < 16, spread


def test_performance_adj_bounded_and_public():
    hot = make_player(gp=60, pts=90)      # 1.5 ppg
    cold = make_player(gp=60, pts=10)
    assert 0 < scs._performance_adj(hot) <= scs.MARKET_PERF_MAX
    assert -scs.MARKET_PERF_MAX <= scs._performance_adj(cold) < 0
    assert scs._performance_adj(make_player(gp=5, pts=10)) == 0.0


def test_player_ask_ignores_passed_truth():
    from ai_team_management import AITeamManager
    mgr = AITeamManager.__new__(AITeamManager)
    mgr._cap_system = None
    mgr._league_ref = None
    p = make_player()
    assert mgr._player_ask(p, overall=99) == mgr._player_ask(p, overall=50)
    assert mgr._player_ask(p) >= 750_000


def test_estimate_salary_perceived():
    from ai_team_management import AITeamManager
    mgr = AITeamManager.__new__(AITeamManager)
    mgr._cap_system = None
    mgr._league_ref = None
    p = make_player()
    assert (mgr._estimate_player_salary(p, overall=99)
            == mgr._estimate_player_salary(p, overall=50))


# --- bounded salary prior -----------------------------------------------------

def test_salary_prior_bounds_and_decay():
    p = make_player(gp=0)
    w0 = scs.salary_prior_weight(p, None)
    assert 0 < w0 <= 0.15
    p.games_played = 82
    p.stats.games_played = 82
    assert scs.salary_prior_weight(p, None) < w0
    team = SimpleNamespace(roster=[p], ahl_roster=[], prospects=[],
                           staff=[], team_name="Own", scouting_reports={})
    assert scs.salary_prior_weight(p, team) == 0.0  # own player: exact
    scout_team = SimpleNamespace(
        roster=[], ahl_roster=[], prospects=[], staff=[],
        team_name="Other", scouting_reports={p.id: {"viewings": 9}})
    p.games_played = 0
    p.stats.games_played = 0
    assert scs.salary_prior_weight(p, scout_team) < w0


def test_trade_valuation_prior_bounded():
    import trade_engine
    cheap = make_player(pid="tv1", salary=850_000)
    pricey = make_player(pid="tv1", salary=14_000_000)
    v_cheap = trade_engine._valuation_ovr(cheap, None)
    v_pricey = trade_engine._valuation_ovr(pricey, None)
    # 15% weight x +/-12 clamp: salary alone moves valuation <=1.8 ovr
    # each way from belief.
    assert 0 <= v_pricey - v_cheap <= 3.6 + 1e-9


def test_fa_valuation_ovr_bounded():
    from ai_team_management import AITeamManager
    mgr = AITeamManager.__new__(AITeamManager)
    team = SimpleNamespace(roster=[], ahl_roster=[], prospects=[],
                           staff=[], team_name="Other",
                           scouting_reports={})
    cheap = make_player(pid="fa1", salary=850_000)
    pricey = make_player(pid="fa1", salary=14_000_000)
    diff = (mgr._fa_valuation_ovr(pricey, team)
            - mgr._fa_valuation_ovr(cheap, team))
    assert 0 <= diff <= 3.6 + 1e-9


# --- ironman trait -------------------------------------------------------------

def test_ironman_weight_monotonic_bounded_floor():
    iron = make_player(prone=5, dur=90)
    avg = make_player(prone=27, dur=70)
    fragile = make_player(prone=50, dur=50)
    w_iron = injury_data.ironman_weight(iron)
    w_avg = injury_data.ironman_weight(avg)
    w_frag = injury_data.ironman_weight(fragile)
    assert 0.15 < w_iron < w_avg < w_frag
    # Catastrophic floor: even the most durable player keeps real risk.
    assert w_iron >= injury_data.IRONMAN_PRONE_FLOOR * \
        injury_data.IRONMAN_DUR_FLOOR - 1e-9
    # Caps: legacy/imported extremes cannot explode the weight.
    extreme = make_player(prone=100, dur=10)
    assert injury_data.ironman_weight(extreme) <= \
        injury_data.IRONMAN_PRONE_CAP * injury_data.IRONMAN_DUR_CAP + 1e-9


def test_proneness_alignment_differentiates_generated_range():
    lo = injury_data._proneness_mult(make_player(prone=5))
    mid = injury_data._proneness_mult(make_player(prone=27))
    hi = injury_data._proneness_mult(make_player(prone=50))
    # Old compressed range was 0.56-1.06 (ratio 1.9); aligned ratio > 4.
    assert hi / lo > 4.0
    assert lo < mid < hi


def test_severity_distribution_not_flattened():
    import random
    rng_state = random.getstate()
    random.seed(1234)
    try:
        specs = [injury_data.roll_severity(make_player())
                 for _ in range(4000)]
    finally:
        random.setstate(rng_state)
    games = [s["games"] for s in specs]
    mean = sum(games) / len(games)
    tail = sum(1 for g in games if g >= 31) / len(games)
    assert 6.5 < mean < 10.5, mean          # grounded ~8.5
    assert tail > 0.015, tail               # catastrophic tier survives
    assert max(games) >= 31


def test_roll_general_injury_victim_concentration():
    import random
    iron = make_player(pid="iron", prone=5, dur=90)
    fragile = make_player(pid="frag", prone=50, dur=50)
    for p in (iron, fragile):
        p.is_injured = False
        p.age = 27
    team = SimpleNamespace(roster=[iron, fragile])
    rng_state = random.getstate()
    random.seed(99)
    counts = {"iron": 0, "frag": 0}
    try:
        for _ in range(2000):
            victim, spec = injury_data.roll_general_injury(
                team, base_prob=1.0)
            counts[victim.id] += 1
    finally:
        random.setstate(rng_state)
    # Fragile takes the large majority, ironman still gets hurt.
    assert counts["frag"] > 3 * counts["iron"]
    assert counts["iron"] > 20


# --- dress stability -----------------------------------------------------------

def _dress_team(scratch_ovr, worst_ovr=70):
    from game_classes import PlayerPosition
    roster = []
    forwards = []
    for i in range(12):
        ovr = worst_ovr if i == 11 else 78
        p = make_player(pid=f"f{i}", ovr=ovr)
        p.primary_position = PlayerPosition.CENTER
        roster.append(p)
        forwards.append(p)
    pairs = []
    for i in range(6):
        p = make_player(pid=f"d{i}", ovr=78)
        p.primary_position = PlayerPosition.LEFT_DEFENSE
        roster.append(p)
        pairs.append(p)
    scratch = make_player(pid="scratch", ovr=scratch_ovr)
    scratch.primary_position = PlayerPosition.CENTER
    roster.append(scratch)
    lineup = {
        "Forwards": [forwards[i:i + 3] for i in range(0, 12, 3)],
        "Defense": [pairs[i:i + 2] for i in range(0, 6, 2)],
        "Goalies": [None, None],
    }
    team = SimpleNamespace(roster=roster, lineup=lineup,
                           line_control="coach", team_name="Test")
    return team, scratch


def test_dress_swap_restores_core_at_plus_two():
    import roster_limits
    team, scratch = _dress_team(scratch_ovr=72.5)   # +2.5 over worst
    lineup, _ = roster_limits.scrub_team_lineup(team)
    dressed = [p for row in lineup["Forwards"] for p in row if p]
    assert scratch in dressed


def test_dress_swap_no_churn_below_plus_two():
    import roster_limits
    team, scratch = _dress_team(scratch_ovr=71.5)   # +1.5: cover keeps it
    lineup, _ = roster_limits.scrub_team_lineup(team)
    dressed = [p for row in lineup["Forwards"] for p in row if p]
    assert scratch not in dressed
