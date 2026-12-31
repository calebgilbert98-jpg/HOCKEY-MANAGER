"""PD-18 balance guards (2026-12-30): D-goal share + PP composition
+ ST double-designation de-stack.

Frozen bands (stated before validation runs, never loosened):
Ross 95-132 (115-125 acceptable -- Caleb ruling 2026-12-30, McDavid
130-153 real life), Rocket <=70, top D goals <=34, D goal share
17-21%, D point share 25.5-30%, PP% 19.5-21.5, GPG 2.92-3.10,
SV .899-.905, OT 20-24%.

Diagnosis: v92 confirmation years PP 21.6/22.3% (NHL ~21), top D
41/42 goals (modern NHL max ~30), D goal share 21.4/19.9 (NHL ~19).
Held star-flatten patch fixed PP (20.7/20.7) and top-D (32/27) but
its Ross-down levers are NOT adopted: Ross 119 is not a problem.
What is adopted: PP conversion composition cut + D shot-share cut,
plus the deployment guard the star lane identified -- a player
designated PP1+PP2+PK1+PK2 is on ice for ~100% of PP episodes, so
no PP-share dial can touch his PP time. Bulk unit selection now
de-stacks: never both PP units, never both PK units, max two ST
units per player (PP1+PK1 two-way star stays legal), backfilled
from dressed skaters. D finishing slope widened for D shooters:
point-shot conversion is screen/tip driven, but elite-D shooting
attrs (88-95 in confirm rosters) converted like forward slot shots.
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import bulk_event_model as bem


class _P:
    def __init__(self, pid, pos, ovr):
        self.id = pid
        self.primary_position = SimpleNamespace(name=pos)
        self._ovr = ovr
        self.shooting = self.passing = ovr - 12
        self.offensive_awareness = self.defensive_awareness = ovr - 10
        self.discipline = 73
        self.checking = 60
        self.faceoffs = 60
        self.injury_proneness = 50
        self.morale = 70
        self.is_injured = False
        self.on_waivers = False
        self.suspension_games_remaining = 0
        self.ir_status = "None"
        self.season_ineligible = False

    def overall_rating(self):
        return self._ovr


def _stacked_team():
    """Roster + lineup with the star designated on all four ST units
    and the top D on PP1+PP2+PK1 (the Green pattern)."""
    roster, pid = [], 0
    groups = {}
    for pos, n in (("LEFT_WING", 4), ("CENTER", 4), ("RIGHT_WING", 4),
                   ("LEFT_DEFENSE", 3), ("RIGHT_DEFENSE", 3),
                   ("GOALIE", 2)):
        groups[pos] = []
        for i in range(n):
            pid += 1
            p = _P(pid, pos, 92 - i * 2 - (0 if pos != "GOALIE" else 4))
            roster.append(p)
            groups[pos].append(p)
    lw, c, rw = groups["LEFT_WING"], groups["CENTER"], groups["RIGHT_WING"]
    ld, rd = groups["LEFT_DEFENSE"], groups["RIGHT_DEFENSE"]
    star = c[0]           # best centre: PP1+PP2+PK1+PK2
    top_d = ld[0]         # PP1+PP2+PK1
    lineup = {}
    for i in range(4):
        lineup[f"LW{i+1}"], lineup[f"C{i+1}"], lineup[f"RW{i+1}"] = \
            lw[i], c[i], rw[i]
    for i, p in enumerate([ld[0], rd[0], ld[1], rd[1], ld[2], rd[2]]):
        lineup[f"D{i+1}"] = p
    lineup["G1"], lineup["G2"] = groups["GOALIE"]
    lineup.update({
        "PP1_LW": lw[0], "PP1_C": star, "PP1_RW": rw[0],
        "PP1_D1": top_d, "PP1_D2": rd[0],
        "PP2_LW": lw[1], "PP2_C": star, "PP2_RW": rw[1],
        "PP2_D1": top_d, "PP2_D2": rd[1],
        "PK1_F1": star, "PK1_F2": c[1],
        "PK1_D1": top_d, "PK1_D2": rd[0],
        "PK2_F1": star, "PK2_F2": c[2],
        "PK2_D1": ld[1], "PK2_D2": rd[1],
    })
    return SimpleNamespace(team_name="Stacked", roster=roster,
                           ahl_roster=[], lineup=lineup), star, top_d


def test_no_player_on_both_pp_or_both_pk_units():
    team, star, top_d = _stacked_team()
    side = bem._Side(team, 3.0)
    pp1 = {p.id for p in side.pp_units[0]}
    pp2 = {p.id for p in side.pp_units[1]}
    pk1 = {p.id for p in side.pk_units[0]}
    pk2 = {p.id for p in side.pk_units[1]}
    assert not (pp1 & pp2), "player on both PP units"
    assert not (pk1 & pk2), "player on both PK units"
    # Star keeps PP1+PK1 (legal two-way deployment), loses PP2/PK2.
    assert star.id in pp1 and star.id in pk1
    assert star.id not in pp2 and star.id not in pk2
    assert top_d.id in pp1 and top_d.id not in pp2


def test_max_two_st_units_and_units_backfilled():
    team, star, top_d = _stacked_team()
    side = bem._Side(team, 3.0)
    units = side.pp_units + side.pk_units
    assert [len(u) for u in side.pp_units] == [5, 5]
    assert [len(u) for u in side.pk_units] == [4, 4]
    for p in side.skaters:
        n = sum(p.id in {q.id for q in u} for u in units)
        assert n <= 2, f"{p.id} on {n} ST units"


def test_pp_conversion_and_d_dials():
    # PP ran 21.6/22.3 (NHL ~21): mult 2.24 -> 2.14 still centred
    # high on fresh seeds (PP 21.2/22.5), so final dial is 2.05.
    assert 1.98 <= bem.PP_CONVERSION_MULT <= 2.12
    # D goal share 21.4/19.9 vs NHL ~19, top D 41-42 goals; 0.70
    # moved fixture top-D goals only 41.8 -> 40.5, final dial 0.62.
    assert bem.D_GOAL_WEIGHT <= 0.66
    # GPG anchor: divisor 1.21 -> 1.24 after GPG 3.058-3.156.
    assert bem._COMPOSITION_DIVISOR >= 1.23
    # Point-shot finishing: D slope at least 1.6x the forward slope.
    assert bem.D_FINISHING_SLOPE >= 1.6 * bem.FINISHING_SLOPE
