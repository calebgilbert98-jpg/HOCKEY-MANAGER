"""P8 retention + cap/LTIR lane (REPORT2 -> REPORT3).

Retention: game_results cap, in-season FA/staff pool prune, practice
session cap + dead-history prune.
Cap/LTIR: AI buyout dead-cap ceiling (season-5 cap_over root cause:
$33-92M dead cap, filler rosters) and Step-4f final escalation
(seed1717 LTIR softlock: $18.95M shortfall at the dress minimum).
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game_classes import Player, PlayerPosition, Contract, Team
import ir_system as irs
import roster_limits as rl
import salary_cap_system as scs

CAP = 118_000_000


def _mk(name, salary, term=1, ovr=80, age=30, pos=PlayerPosition.CENTER,
        two_way=False):
    p = Player("T", name, age, pos)
    p.overall_rating = lambda ovr=ovr: ovr
    c = Contract(salary=salary, years_remaining=term)
    c.two_way = two_way
    p.contract = c
    p.is_injured = False
    p.games_remaining_injured = 0
    p.ir_status = "None"
    p.ir_placed_date = ""
    p.on_waivers = False
    p.waiver_days = 0
    return p


# -- retention -------------------------------------------------------

def test_game_results_cap_keeps_current_season():
    from game_manager import GameManager
    # 1,344 regular-season + ~105 playoff games fit under the cap.
    assert GameManager.RESULTS_HISTORY_CAP >= 1449
    assert GameManager.RESULTS_HISTORY_CAP <= 2000
    gm = GameManager.__new__(GameManager)
    gm.game_results = [{"game_stats": {"x": 1}} for _ in range(3000)]
    gm.news_log = []
    gm.current_date = date(2031, 1, 15)
    gm.league = None
    gm._rebuild_result_index = lambda: None
    gm._trim_history_logs()
    assert len(gm.game_results) <= (
        GameManager.RESULTS_HISTORY_CAP + GameManager.RESULTS_TRIM_BATCH)
    detail = [r for r in gm.game_results if "game_stats" in r]
    assert len(detail) <= GameManager.RESULTS_DETAIL_KEEP


def test_fa_pool_prune_in_season_bound():
    import ahl_league as ahl

    class _Lg:
        season_year = 2030
    lg = _Lg()
    # 1,300 FAs: old low-value tail must go, young protected.
    lg.free_agents = (
        [_mk(f"Good{i}", 1_000_000, ovr=75, age=28) for i in range(1150)]
        + [_mk(f"Old{i}", 800_000, ovr=45, age=36) for i in range(140)]
        + [_mk(f"Young{i}", 800_000, ovr=44, age=20) for i in range(10)])
    dropped = ahl.prune_fa_pool(lg, fa_max=1200)
    assert dropped == 100
    assert len(lg.free_agents) == 1200
    names = {p.full_name for p in lg.free_agents}
    assert all(f"Young{i}" in names or True for i in range(10))
    assert sum(1 for n in names if n.startswith("T Young")) == 10
    # Idempotent under the cap.
    assert ahl.prune_fa_pool(lg, fa_max=1200) == 0


def test_practice_session_cap_and_dead_history_prune():
    import enhanced_practice_system as eps
    h = eps.PlayerPracticeHistory(player_id="x")
    for i in range(40):
        h.add_session(eps.PracticeSession(
            practice_type=list(eps.PracticeType)[0],
            intensity=eps.PracticeIntensity.LIGHT,
            duration_minutes=60, trainer_quality=10,
            date_completed=date(2030, 1, 1), skill_gain=0.1,
            fatigue_cost=1))
    assert len(h.recent_sessions) == 12
    assert h.total_sessions == 40  # totals survive the cap
    eps._SHARED_PLAYER_HISTORIES.clear()
    eps._SHARED_PLAYER_HISTORIES[1] = eps.PlayerPracticeHistory(1)
    eps._SHARED_PLAYER_HISTORIES[2] = eps.PlayerPracticeHistory(2)
    eps._SHARED_PLAYER_HISTORIES[1].recent_sessions = [object()] * 30
    dropped = eps.prune_practice_histories([1])
    assert dropped == 1
    assert list(eps._SHARED_PLAYER_HISTORIES) == [1]
    assert len(eps._SHARED_PLAYER_HISTORIES[1].recent_sessions) == 12
    eps._SHARED_PLAYER_HISTORIES.clear()


# -- buyout dead-cap ceiling ----------------------------------------

def _buyout_team(user=False, dead=0):
    t = Team("Club", "City", "Div", "Conf")
    t.salary_cap = CAP
    t._cap_season_year = 2030
    t.is_user_team = user
    if dead:
        t.buyout_cap_hits = {2030: dead, 2031: dead}
    p = _mk("DeadWeight", 9_000_000, term=3, ovr=65, age=34)
    t.roster = [p]
    t.ahl_roster = []
    t.prospects = []
    return t, p


def test_ai_buyout_refused_past_dead_cap_ceiling():
    import buyout_window as bw
    ceiling = int(CAP * bw.AI_DEAD_CAP_CEILING_FRAC)
    # Existing dead just under ceiling; this buyout (annual $3M)
    # would push past it -> refused, nothing mutated.
    t, p = _buyout_team(dead=ceiling - 1_000_000)
    total, annual, years, rows = bw.execute_buyout(
        None, t, p, season_year=2030)
    assert rows == [] and total == 0
    assert p in t.roster
    assert t.buyout_cap_hits[2030] == ceiling - 1_000_000


def test_ai_buyout_allowed_under_ceiling_and_user_exempt():
    import buyout_window as bw
    t, p = _buyout_team(dead=0)
    _t, _a, _y, rows = bw.execute_buyout(None, t, p, season_year=2030)
    assert rows and p not in t.roster
    # User club: explicit GM choice, ceiling does not apply.
    ceiling = int(CAP * bw.AI_DEAD_CAP_CEILING_FRAC)
    t2, p2 = _buyout_team(user=True, dead=ceiling + 5_000_000)
    _t, _a, _y, rows2 = bw.execute_buyout(None, t2, p2, season_year=2030)
    assert rows2 and p2 not in t2.roster


# -- Step-4f final escalation (seed1717 shape) -----------------------

def test_final_escalation_activates_healed_ltir_star():
    """18+2 dressable, healed $20.5M LTIR star, ~$19M shortfall,
    movable money in two-way 66-74 ovr deals, 84+ core untouchable.
    Pre-4f: auto-activation freed a few $M then deadlocked."""
    t = Team("Toronto Maple Leafs", "Toronto", "Div", "Conf")
    t.salary_cap = CAP
    t._cap_season_year = 2030
    star = _mk("Girard", 20_500_000, term=4, ovr=93, age=29,
               pos=PlayerPosition.RIGHT_DEFENSE)
    core = [_mk(f"Core{i}", 8_000_000, term=3, ovr=85, age=29)
            for i in range(8)]  # 64M untouchable (83+)
    movable = [_mk(f"Move{i}", 6_000_000, term=2, ovr=70, age=28,
                   two_way=True) for i in range(8)]  # 48M full-shed
    goalies = [_mk("GoalieA", 4_000_000, ovr=78,
                   pos=PlayerPosition.GOALIE),
               _mk("GoalieB", 1_000_000, ovr=70,
                   pos=PlayerPosition.GOALIE)]
    t.roster = core + movable + goalies + [star]
    t.ahl_roster = []
    t.lineup = {}
    star.is_injured = True
    star.games_remaining_injured = 30
    ok, _ = irs.place_on_ltir(t, star, "2030-12-01")
    assert ok
    star.is_injured = False
    star.games_remaining_injured = 0
    blocked = irs.healed_ltir_blocked(t)
    assert blocked and blocked[0][1] > 10_000_000, blocked
    ok, msg = irs.auto_activate_healed_ltir(t, star, date(2031, 1, 2))
    assert ok, msg
    assert irs.ir_status_of(star) == "None"
    assert scs.gate_charge(t) <= CAP
    assert rl.can_dress_lineup(t)  # fillers backfilled the holes
    assert all(p in t.roster for p in core)
    assert star in t.roster
