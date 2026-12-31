"""Waiver lane C1/C2: AI demotions expose eligible veterans on the
wire; exempt players assign straight to the AHL; NMC never moves."""
import os, sys
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import roster_limits as rl
import waiver_system as ws
import rfa_system as rfa

class P:
    _n = 0
    def __init__(self, ovr, pos="C", age=24, nmc=False, salary=900_000):
        P._n += 1
        self.id = P._n; self.full_name = f"P{P._n}"; self._ovr = ovr
        self.primary_position = NS(value=pos); self.age = age
        self.contract = NS(salary=salary, years_remaining=2,
                           two_way=True, no_movement_clause=nmc)
        self.is_injured = False; self.ir_status = "None"
        self.on_waivers = False; self.waiver_days = 0
        self.emergency_filler = False; self.season_ineligible = False
        self.nhl_games_played = 0; self.first_contract_age = 0
        self.pro_seasons_accrued = 0; self.team_name = "T"
        self.pipeline_state = {}
    def overall_rating(self): return self._ovr

def team(roster):
    return NS(team_name="T", league_name="National Hockey League",
              roster=roster, ahl_roster=[], prospects=[],
              salary_cap=104_000_000)

def full(worst):
    ros = [P(75) for _ in range(14)] + [P(74, "D") for _ in range(7)]
    ros += [P(80, "G"), P(76, "G"), worst]
    return ros  # 24 active

def test_eligible_vet_goes_on_wire_not_ahl():
    vet = P(58, "LW", age=30); t = team(full(vet))
    league = NS(waiver_list=[], teams=[])
    rl.ai_roster_compliance(t, league=league)
    assert vet.on_waivers and vet.waiver_days == 2
    # On the wire, held on the farm list until he clears or is claimed
    # (waiver_system.place_on_waivers), and off the NHL roster.
    assert vet in league.waiver_list
    assert vet in t.ahl_roster and vet not in t.roster
    assert rl.active_roster_count(t) == 23

def test_exempt_kid_assigns_straight_to_ahl():
    kid = P(58, "LW", age=20); t = team(full(kid))
    league = NS(waiver_list=[], teams=[])
    rl.ai_roster_compliance(t, league=league)
    assert not kid.on_waivers and kid in t.ahl_roster
    assert kid not in league.waiver_list
    assert rl.active_roster_count(t) == 23

def test_nmc_never_waived_or_demoted():
    vet = P(58, "LW", age=30, nmc=True); t = team(full(vet))
    league = NS(waiver_list=[], teams=[])
    assert ws.place_on_waivers(t, vet, league=league) is False
    assert ws.demote_or_waive(t, vet, league=league) is False
    assert not vet.on_waivers and vet in t.roster
    assert vet not in league.waiver_list

def test_demote_or_waive_exempt_and_eligible():
    kid, vet = P(60, age=20), P(60, age=30)
    t = team([kid, vet]); league = NS(waiver_list=[], teams=[])
    assert ws.demote_or_waive(t, kid, league=league)
    assert kid in t.ahl_roster and not kid.on_waivers
    assert ws.demote_or_waive(t, vet, league=league)
    assert vet.on_waivers and vet in league.waiver_list


def _over_cap_team():
    vet = P(58, "LW", age=30, salary=5_000_000)
    t = team(full(vet)); t.salary_cap = 22_000_000
    return t, vet

def test_rfa_sweep_plumbs_league_wire():
    # Eligible demotee from the RFA cap sweep must land on the
    # canonical league wire, not the team-list fallback.
    t, vet = _over_cap_team()
    league = NS(waiver_list=[], teams=[t])
    moves = rfa._ai_cap_compliance_sweep(t, league=league)
    assert moves >= 1 and vet.on_waivers
    assert vet in league.waiver_list
    assert vet not in (getattr(t, "waiver_list", None) or [])

def test_rfa_sweep_no_league_fallback_bounded():
    # Engine-only callers without a league handle: bounded fallback
    # still flags the wire state on the team list, never orphans.
    t, vet = _over_cap_team()
    moves = rfa._ai_cap_compliance_sweep(t)
    assert moves >= 1 and vet.on_waivers and vet.waiver_days == 2
    assert vet in t.waiver_list
    assert vet in t.roster or vet in t.ahl_roster

def test_claimed_then_rewaived_same_pass_stays_on_wire():
    # Merit-claim chain: B claims x, then claims y and demotes x
    # (now B's worst) back to the wire in the same process_waivers
    # pass. The end-of-pass claimed-player removal must not strip
    # x off the wire -- that orphaned him (on_waivers=True, clock
    # never ticks, in no org list). Soak seed 1001: 10 stuck.
    import datetime
    from game_classes import PlayerPosition
    from game_manager import GameManager

    class Q(P):
        def __init__(self, ovr, team_name):
            super().__init__(ovr, age=30)
            self.primary_position = PlayerPosition.CENTER
            self.team_name = team_name
            self.nhl_games_played = 200
            self.pro_seasons_accrued = 5
            self.contract.signing_bonus = 0
            self.camp_avg = 0.0

    def mk(name, ros):
        t = NS(team_name=name, league_name="National Hockey League",
               roster=ros, ahl_roster=[], prospects=[],
               salary_cap=104_000_000, is_user_team=False,
               waiver_list=[], points=0, wins=0, losses=0)
        t.add_player = lambda p, attr='roster', t=t: \
            getattr(t, attr).append(p) \
            if p not in getattr(t, attr) else None
        return t

    b = mk("B", [Q(80, "B") for _ in range(22)] + [Q(60, "B")])
    x, y = Q(65, "A"), Q(90, "A")
    a = mk("A", [x, y] + [Q(80, "A") for _ in range(21)])
    for p in (x, y):
        p.on_waivers = True
        p.waiver_days = 0
    league = NS(teams=[a, b], waiver_list=[x, y], season_year=2026,
                user_team=None, free_agents=[])
    gm = GameManager.__new__(GameManager)
    gm.league = league
    gm.waiver_list = league.waiver_list
    gm.user_team = None
    gm.current_date = datetime.date(2026, 10, 8)
    gm.add_news = lambda *args, **kw: None
    gm.open_windows = {}
    _orig = rl.perceived_overall
    rl.perceived_overall = lambda p, team=None: float(p.overall_rating())
    try:
        gm.process_waivers()
    finally:
        rl.perceived_overall = _orig
    assert y.team_name == "B" and not y.on_waivers
    assert x.team_name == "B" and x.on_waivers and x.waiver_days == 2
    assert x in gm.waiver_list  # not orphaned by claimed-removal
