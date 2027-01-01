"""OOP penalty + designated G1 guards (beta hunt, local lane).

Repeat classes guarded:
  * OOP penalty bypass -- position_training.performance_modifier
    existed but GameSim read it off dict-order-first native keys it
    could not parse (factor 1.0 for every Lines save), consumed it
    only at faceoffs, bulk ignored team.lineup entirely (best-12
    dressed, best goalie started), and spatial dressed best-natural
    cover for native/nested lineups with no factor at all.
  * Bulk ignores G1 -- _select_starting_goalie picked best/second-
    best by overall with random rotation; the designated starter
    never started unless he was already the best.
Every spelling (native / sim-flat / nested, ES + PP/PK + goalies)
must resolve to the same designated slot and the same factor, and
the factor must be consumed on bulk, GameSim and spatial paths.
"""
import os
import random
import statistics as st
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import bulk_event_model as bem
from position_training import (canonical_lineup_slots, designated_goalie,
                               get_familiarity, oop_factor,
                               performance_modifier, slot_position)

_VAL = {"LEFT_WING": "LW", "CENTER": "C", "RIGHT_WING": "RW",
        "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD", "GOALIE": "G"}


class _P:
    def __init__(self, pid, pos, ovr=85):
        self.id = pid
        self.primary_position = SimpleNamespace(name=pos, value=_VAL[pos])
        self._ovr = ovr
        self.shooting = self.passing = ovr - 5
        self.offensive_awareness = self.defensive_awareness = ovr - 5
        self.discipline = 73
        self.checking = 70
        self.faceoffs = 70
        self.injury_proneness = 50
        self.morale = 70
        self.condition = 100.0
        self.is_injured = False
        self.suspension_games_remaining = 0
        self.ir_status = "None"
        self.on_waivers = False
        self.season_ineligible = False
        self.position_familiarity = {}
        self.secondary_positions = []

    def overall_rating(self):
        return self._ovr


def _team(name, base=0):
    roster, pid = [], base
    for pos, n in (("LEFT_WING", 5), ("CENTER", 5), ("RIGHT_WING", 5),
                   ("LEFT_DEFENSE", 4), ("RIGHT_DEFENSE", 4),
                   ("GOALIE", 3)):
        for i in range(n):
            pid += 1
            roster.append(_P(pid, pos, 88 - i * 2))
    return SimpleNamespace(team_name=name, roster=roster, lineup={},
                           line_control="coach")


def _by_pos(team, pos):
    return [p for p in team.roster if p.primary_position.name == pos]


def _natural_lineup(team):
    lw, c, rw = (_by_pos(team, "LEFT_WING"), _by_pos(team, "CENTER"),
                 _by_pos(team, "RIGHT_WING"))
    ld, rd, g = (_by_pos(team, "LEFT_DEFENSE"),
                 _by_pos(team, "RIGHT_DEFENSE"), _by_pos(team, "GOALIE"))
    lineup = {}
    for i in range(4):
        lineup[f"LW{i+1}"], lineup[f"C{i+1}"], lineup[f"RW{i+1}"] = \
            lw[i], c[i], rw[i]
    for i in range(3):
        lineup[f"D{2*i+1}"], lineup[f"D{2*i+2}"] = ld[i], rd[i]
    lineup["G1"], lineup["G2"] = g[0], g[1]
    lineup["PP1_LW"], lineup["PP1_C"], lineup["PP1_RW"] = lw[0], c[0], rw[0]
    lineup["PP1_D1"], lineup["PP1_D2"] = ld[0], rd[0]
    lineup["PK1_F1"], lineup["PK1_F2"] = lw[2], rw[2]
    lineup["PK1_D1"], lineup["PK1_D2"] = ld[1], rd[1]
    return lineup


# --- canonical resolution -------------------------------------------------

def test_slot_position_all_spellings():
    assert slot_position("LW1") == slot_position("F1_LW") == "LW"
    assert slot_position("PP1_LW") == slot_position("PP1_F_LW") == "LW"
    assert slot_position("D3") == slot_position("D2_L") == "LD"
    assert slot_position("PP1_D2") == slot_position("PP1_D_R") == "RD"
    assert slot_position("PK1_F1") == "F"
    assert slot_position("G1") == "G"


def test_oop_factor_every_spelling():
    t = _team("H")
    winger = _by_pos(t, "LEFT_WING")[0]
    dman = _by_pos(t, "LEFT_DEFENSE")[0]
    goalie = _by_pos(t, "GOALIE")[0]
    want_c = performance_modifier(winger, "C")
    assert want_c < 1.0
    for lineup in ({"F1_C": winger}, {"C1": winger},
                   {"C1": winger, "F1_C": winger},          # Lines save
                   {"Forwards": [[None, winger, None]]}):
        assert oop_factor(winger, lineup) == want_c, lineup
    # D at forward, goalie skating out, skater in net: all pay.
    assert oop_factor(dman, {"LW1": dman}) == \
        performance_modifier(dman, "LW") < 0.90
    assert oop_factor(goalie, {"LW1": goalie}) < 0.80
    assert oop_factor(winger, {"G1": winger}) < 0.80
    # PP/PK designations pay in their situation, not at ES.
    assert oop_factor(dman, {"PP1_LW": dman}, "PP") < 0.90
    assert oop_factor(dman, {"PP1_F_LW": dman}, "PP") < 0.90
    assert oop_factor(dman, {"PP1": {"Forwards": [dman],
                                      "Defense": []}}, "PP") < 0.90
    assert oop_factor(winger, {"PK1_D1": winger}, "PK") < 0.90
    # Natural and undesignated are exactly 1.0.
    assert oop_factor(winger, {"LW1": winger}) == 1.0
    assert oop_factor(winger, {}) == 1.0
    assert oop_factor(winger, {"LW1": _by_pos(t, "LEFT_WING")[1]}) == 1.0


def test_secondary_position_small_penalty():
    t = _team("H")
    winger = _by_pos(t, "LEFT_WING")[0]
    winger.secondary_positions = [SimpleNamespace(name="CENTER", value="C")]
    assert get_familiarity(winger, "C") >= 85
    assert performance_modifier(winger, "C") > 0.95


def test_gamesim_factor_and_lineup_player():
    from simulation import GameSim
    gs = object.__new__(GameSim)
    t = _team("H")
    winger = _by_pos(t, "LEFT_WING")[0]
    t.lineup = {"C1": winger, "F1_C": winger}   # merged Lines save
    assert gs._familiarity_factor(winger, t) < 1.0
    # Native-only designation dresses (was invisible to _lineup_player).
    t.lineup = {"C1": winger}
    assert gs._lineup_player(t, "F1_C") is winger
    # Hard gate: injured/IR/waiver designations never dress.
    for attr, val in (("is_injured", True), ("ir_status", "IR"),
                      ("on_waivers", True)):
        setattr(winger, attr, val)
        assert gs._lineup_player(t, "F1_C") is None, attr
        setattr(winger, attr, False if val is True else "None")


# --- bulk -----------------------------------------------------------------

def test_bulk_dresses_designated_lines_and_g1():
    t = _team("H")
    lineup = _natural_lineup(t)
    dman = _by_pos(t, "LEFT_DEFENSE")[0]
    weak_g = _by_pos(t, "GOALIE")[2]
    lineup["C1"] = dman                 # D designated at centre
    lineup["G1"] = weak_g               # weaker designated starter
    t.lineup = lineup
    side = bem._Side(t, 3.0)
    assert side.goalie is weak_g
    assert side.lines[0][1] is dman     # skates C1, not his D slot
    assert side.factor(dman, "ES") < 0.90
    assert side.goalie_conversion_mult > 1.0   # gap vs best goalie


def test_bulk_injured_designation_never_dresses():
    t = _team("H")
    lineup = _natural_lineup(t)
    hurt = lineup["LW1"]
    hurt.is_injured = True
    hurt_g = lineup["G1"]
    hurt_g.ir_status = "LTIR"
    t.lineup = lineup
    side = bem._Side(t, 3.0)
    dressed = {p.id for p in side.skaters}
    assert hurt.id not in dressed
    assert side.goalie is not hurt_g
    assert side.goalie is lineup["G2"]


def test_bulk_no_lineup_legacy_best_dress():
    t = _team("H")
    side = bem._Side(t, 3.0)
    assert side.goalie is _by_pos(t, "GOALIE")[0]
    assert all(side.factor(p) == 1.0 for p in side.skaters)
    assert side.goalie_conversion_mult == 1.0


def _paired(home_lineup_fn, n=600, seed0=7000):
    """Same seeds/expectations; only home designation changes.

    600 games (was 140): at 140 the gap between two arms wanders by
    +/-0.3 goals, more than the 0.25 being tested. At 1,500 games the
    gap is 0.39, with and without composites in the engine."""
    goals_for, goals_against = [], []
    for i in range(n):
        home, away = _team("Home"), _team("Away", 100)
        home.lineup = home_lineup_fn(home)
        away.lineup = _natural_lineup(away)
        r = bem.simulate_bulk_game(home, away, 3.0, 3.0,
                                   rng=random.Random(seed0 + i))
        goals_for.append(r["score"][0])
        goals_against.append(r["score"][1])
    return st.mean(goals_for), st.mean(goals_against)


def test_bulk_oop_paired_trial():
    def oop(team):
        lineup = _natural_lineup(team)
        # Swap groups: defensemen designated at forward slots,
        # forwards designated on defense. Same dressed pool quality
        # band, every skater out of position.
        fwds = [lineup[f"{p}{i}"] for i in range(1, 5)
                for p in ("LW", "C", "RW")]
        defs = [lineup[f"D{i}"] for i in range(1, 7)]
        dpool = _by_pos(team, "LEFT_DEFENSE") + _by_pos(team, "RIGHT_DEFENSE")
        for slot, p in zip([f"{p}{i}" for i in range(1, 5)
                            for p in ("LW", "C", "RW")], dpool + fwds):
            lineup[slot] = p
        for slot, p in zip([f"D{i}" for i in range(1, 7)], fwds):
            lineup[slot] = p
        return lineup
    nat_gf, nat_ga = _paired(_natural_lineup)
    oop_gf, oop_ga = _paired(oop)
    # OOP club scores materially less and concedes more.
    assert oop_gf < nat_gf - 0.25, (nat_gf, oop_gf)
    assert oop_ga > nat_ga + 0.10, (nat_ga, oop_ga)


def test_bulk_weak_g1_paired_trial():
    def weak_g1(team):
        lineup = _natural_lineup(team)
        lineup["G1"] = _by_pos(team, "GOALIE")[2]   # 84 vs 88 best
        lineup["G2"] = _by_pos(team, "GOALIE")[0]
        return lineup
    _, nat_ga = _paired(_natural_lineup)
    _, weak_ga = _paired(weak_g1)
    assert weak_ga > nat_ga + 0.08, (nat_ga, weak_ga)


# --- goalie selection ------------------------------------------------------

def test_select_starting_goalie_respects_g1():
    from game_manager import GameManager
    gm = object.__new__(GameManager)
    t = _team("H")
    lineup = _natural_lineup(t)
    weak, strong = _by_pos(t, "GOALIE")[2], _by_pos(t, "GOALIE")[0]
    lineup["G1"], lineup["G2"] = weak, strong
    t.lineup = lineup
    # GM-held: G1 every night.
    t.line_control = "gm"
    assert all(gm._select_starting_goalie(t) is weak for _ in range(10))
    # Coach: G1 is the starter, G2 rotates in, scratch never starts.
    t.line_control = "coach"
    random.seed(3)
    picks = [gm._select_starting_goalie(t) for _ in range(60)]
    assert picks.count(weak) > picks.count(strong) > 0
    assert all(p in (weak, strong) for p in picks)
    # Injured G1: G2 covers, never the injured man.
    weak.is_injured = True
    assert gm._select_starting_goalie(t) is strong
    weak.is_injured = False
    # Nested-only designation resolves too.
    t.lineup = {"Goalies": [weak, strong]}
    t.line_control = "gm"
    assert gm._select_starting_goalie(t) is weak
    assert designated_goalie(t.lineup) is weak


def test_canonical_slots_agree_across_spellings():
    t = _team("H")
    native = _natural_lineup(t)
    nested = {
        "Forwards": [[native[f"LW{i}"], native[f"C{i}"], native[f"RW{i}"]]
                     for i in range(1, 5)],
        "Defense": [[native[f"D{2*i+1}"], native[f"D{2*i+2}"]]
                    for i in range(3)],
        "Goalies": [native["G1"], native["G2"]],
        "PP1": {"Forwards": [native["PP1_LW"], native["PP1_C"],
                             native["PP1_RW"]],
                "Defense": [native["PP1_D1"], native["PP1_D2"]]},
    }
    a, b = canonical_lineup_slots(native), canonical_lineup_slots(nested)
    for slot in ("LW1", "C2", "RW4", "D1", "D6", "G1", "G2",
                 "PP1_LW", "PP1_D2"):
        assert a[slot] is b[slot], slot


def test_spatial_native_oop_lineup_dresses_designated():
    from spatial_hockey_engine import SpatialHockeySim

    class SP:
        def __init__(self, i, pos, ovr=80):
            self.id = i
            self.primary_position = pos
            self.full_name = f"P{i}"
            self.overall = self.skating = self.shooting = ovr
            self.defense = self.puck_control = self.faceoffs = ovr
            self.goaltending = self.hockey_iq = self.discipline = ovr
            self.jersey_number = i % 90 + 1
            self.secondary_positions = []
            self.position_familiarity = {}

    def mk_team(name, base):
        team = SimpleNamespace(team_name=name, roster=[], lineup={},
                               tactics={})
        i = base
        # Native-only editor spelling; L1 centre is a defenseman,
        # G1 is the weaker of two goalies.
        d_at_c = None
        for ln in range(1, 5):
            for role in ("LW", "C", "RW"):
                pos = "LD" if (ln == 1 and role == "C") else role
                p = SP(i, pos, 84 - ln)
                i += 1
                team.roster.append(p)
                team.lineup[f"{role}{ln}"] = p
                if pos == "LD" and role == "C":
                    d_at_c = p
        for ln in range(1, 4):
            for j, role in enumerate(("LD", "RD")):
                p = SP(i, role, 82 - ln)
                i += 1
                team.roster.append(p)
                team.lineup[f"D{2 * ln - 1 + j}"] = p
        weak, strong = SP(i, "G", 78), SP(i + 1, "G", 90)
        team.roster += [weak, strong]
        team.lineup["G1"], team.lineup["G2"] = weak, strong
        return team, d_at_c, weak

    home, d_at_c, weak_g = mk_team("Home", 0)
    away, _, _ = mk_team("Away", 100)
    sim = SpatialHockeySim(home, away, seed=1, record_stats=False)
    centre = next(a for a in sim.units["home"]["F1"] if a.role == "C")
    assert centre.player is d_at_c          # designated, not cover
    assert centre.oop_factor < 0.90         # and pays the OOP rate
    assert sim.goalies["home"].player is weak_g
    assert sim.goalies["home"].oop_factor == 1.0   # natural in net


def test_resolve_game_lineup_preserves_native_designations():
    # A native-only Lines save must not be overwritten by the
    # best_lines nested fill in resolve_game_lineup.
    from quick_sim import resolve_game_lineup
    t = _team("H")
    t.line_control = "gm"
    dman = _by_pos(t, "LEFT_DEFENSE")[0]
    weak_g = _by_pos(t, "GOALIE")[2]
    t.lineup = {"LW1": _by_pos(t, "LEFT_WING")[0], "C1": dman,
                "RW1": _by_pos(t, "RIGHT_WING")[0],
                "G1": weak_g, "G2": _by_pos(t, "GOALIE")[0]}
    lu = resolve_game_lineup(t, {})
    assert lu["Forwards"][0][1] is dman
    assert lu["Goalies"][0] is weak_g
    assert canonical_lineup_slots(lu)["C1"] is dman
    assert canonical_lineup_slots(lu)["G1"] is weak_g
