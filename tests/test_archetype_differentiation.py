"""Archetype differentiation regression tests (2026-12-24 gate).

Players must play differently by archetype + stats in sim decisions
AND visualizer movement. These are fast unit checks; the paired
distribution proof lives in qa_archetype_differentiation.py.
"""
import random
from types import SimpleNamespace

from player_archetypes import (ARCHETYPE_TENDENCIES, get_tendency,
                               shot_location_tilt, style_profile,
                               goalie_style)


def _p(arch, pos="LW", **attrs):
    base = dict(archetype=arch, primary_position=pos, skating=80,
                strength=80, checking=75, defensive_awareness=75,
                pokecheck=70)
    base.update(attrs)
    return SimpleNamespace(**base)


def test_tendency_table_covers_decision_keys():
    keys = {"shoot", "hit", "shoot_bias", "block", "carry", "pass",
            "deke", "dump", "cycle", "net_front", "pinch", "gap",
            "breakout", "forecheck"}
    for arch, tend in ARCHETYPE_TENDENCIES.items():
        assert keys <= set(tend), arch


def test_forward_identities():
    assert get_tendency(_p("Sniper"), "shoot_bias") > \
        get_tendency(_p("Playmaker"), "shoot_bias") * 2
    assert get_tendency(_p("Playmaker"), "pass") > \
        get_tendency(_p("Sniper"), "pass")
    assert get_tendency(_p("Power Forward"), "net_front") > 1.5
    assert get_tendency(_p("Grinder"), "dump") > \
        get_tendency(_p("Playmaker"), "dump")
    assert get_tendency(_p("Grinder"), "forecheck") > \
        get_tendency(_p("Sniper"), "forecheck")
    assert get_tendency(_p("Two-Way Forward"), "gap") < 1.0
    assert get_tendency(_p("Enforcer"), "hit") > \
        get_tendency(_p("Sniper"), "hit") * 2


def test_defense_identities():
    assert get_tendency(_p("Offensive Defenseman", "LD"), "pinch") > \
        get_tendency(_p("Defensive Defenseman", "LD"), "pinch") * 2
    assert get_tendency(_p("Defensive Defenseman", "LD"), "gap") < \
        get_tendency(_p("Offensive Defenseman", "LD"), "gap")
    assert get_tendency(_p("Puck-Moving Defenseman", "LD"),
                        "breakout") > \
        get_tendency(_p("Defensive Defenseman", "LD"), "breakout")
    assert get_tendency(_p("Physical Defenseman", "LD"), "hit") > \
        get_tendency(_p("Offensive Defenseman", "LD"), "hit") * 2


def test_shot_maps_differ():
    assert shot_location_tilt(_p("Power Forward"), "crease") > \
        shot_location_tilt(_p("Sniper"), "crease") * 2
    assert shot_location_tilt(_p("Offensive Defenseman", "LD"),
                              "point") > \
        shot_location_tilt(_p("Power Forward"), "point") * 2
    assert shot_location_tilt(_p("Sniper"), "left_circle") > 1.3


def test_style_profile_attributes_and_archetype():
    fast = style_profile(_p("Grinder", skating=92))
    slow = style_profile(_p("Grinder", skating=58))
    assert fast["speed"] > slow["speed"]
    assert style_profile(_p("Power Forward"))["net_front"] > \
        style_profile(_p("Playmaker"))["net_front"] * 2


def test_goalie_styles_differ():
    assert goalie_style(_p("Athletic Goalie", "G"))["depth"] > \
        goalie_style(_p("Butterfly Goalie", "G"))["depth"]
    assert goalie_style(_p("Athletic Goalie", "G"))["rebound"] > \
        goalie_style(_p("Butterfly Goalie", "G"))["rebound"]
    assert goalie_style(_p("Puck-Handling Goalie", "G"))["puckplay"] > 1.5


def test_quick_event_mix_archetype_and_deke_alive():
    from quick_sim import AdvancedGameSim
    from collections import Counter
    team = SimpleNamespace(team_name="Home")
    qs = AdvancedGameSim.__new__(AdvancedGameSim)
    qs.pp_team = None; qs.pk_team = None; qs._systems_matchup = {}
    qs.period = 1; qs.time = 600
    qs.score = {"Home": 0, "Opp": 0}
    qs.home_team = team
    qs.away_team = SimpleNamespace(team_name="Opp")
    qs.goalie_pulled = set()
    qs._instruction_effect = lambda *a, **k: 1.0
    qs._ot_3v3 = False
    qs.on_ice = {"Home": {"Forwards": [], "Defense": []}}
    attrs = dict(creativity=85, decision_making=85, stickhandling=85,
                 passing=85)
    mixes = {}
    for arch in ("Sniper", "Playmaker", "Grinder"):
        p = _p(arch, **attrs)
        random.seed(42)
        mixes[arch] = Counter(qs._determine_event_type(
            p, [p, p], 1.0, team=team, opp_team_name="Opp")
            for _ in range(3000))
    assert mixes["Sniper"]["SHOT"] > mixes["Playmaker"]["SHOT"]
    assert mixes["Playmaker"]["PASS"] > mixes["Sniper"]["PASS"]
    # Renormalization revived the dead deke/battle/screen branches.
    assert mixes["Playmaker"]["DEKE"] > 50
    assert mixes["Grinder"]["PUCK_BATTLE"] > 0


def test_defensive_stat_roll_archetype():
    from game_classes import roll_defensive_game_stats
    totals = {}
    for arch in ("Power Forward", "Sniper"):
        rng = random.Random(7)
        p = _p(arch)
        hits = sum(roll_defensive_game_stats(p, rng=rng)[0]
                   for _ in range(400))
        totals[arch] = hits
    assert totals["Power Forward"] > totals["Sniper"] * 1.4


def test_visualizer_pp_net_front_and_registration():
    from visualizer_engine import (VisualizerEngine, assign_formation,
                                   formation_slots)
    slots = formation_slots("pp_131", "home", puck=(70, -20), count=5)
    unit = [(1, "C", 60, 0, "Playmaker"),
            (2, "LW", 58, 22, "Power Forward"),
            (3, "RW", 58, -22, "Sniper"),
            (4, "LD", 35, 10, "Offensive Defenseman"),
            (5, "RD", 62, -4, "Two-Way Defenseman")]
    assigned = assign_formation(unit, slots, side="home")
    assert assigned[2][0] == "net_front"
    eng = VisualizerEngine("Home HC", "Away HC")
    pl = SimpleNamespace(id=2, primary_position="LEFT_WING",
                         team_name="Home HC", full_name="PF",
                         jersey_number=9, archetype="Power Forward",
                         skating=78, strength=90)
    info = eng.register_player(pl, side="home")
    assert info.archetype == "Power Forward"
    assert info.style["net_front"] > 1.5
