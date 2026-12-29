"""Depth Chart == Lines == ROLE, from the synced stored lineup only.

Boston footage 2026-12-29: stored lineup had native+sim-flat keys,
no nested. Lines/ROLE read native (injured Steiner LW2/Campbell
LW3); Depth regenerated best_lines() and dressed Carter/Fisher.
Depth must materialize nested via scrub/flatten sync and read it --
never regenerate. GM-cleared stays empty.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace as NS
from game_classes import PlayerPosition as PP
from native_ui.screens.roster import synced_lineup, _group_lineup
from quick_sim import lineup_representations_agree

_n = [0]
def P(name, pos, ovr, **kw):
    _n[0] += 1
    p = NS(id=_n[0], full_name=name, primary_position=pos, age=27,
           is_injured=False, ir_status="None",
           suspension_games_remaining=0, season_ineligible=False)
    p.overall_rating = lambda ovr=ovr: float(ovr)
    for k, v in kw.items():
        setattr(p, k, v)
    return p

def boston_like():
    ros, lu = [], {}
    for i in range(1, 5):
        for pos, key in ((PP.LEFT_WING, "LW"), (PP.CENTER, "C"),
                         (PP.RIGHT_WING, "RW")):
            hurt = (key, i) in (("LW", 2), ("LW", 3))
            name = {("LW", 2): "Roman Steiner",
                    ("LW", 3): "Garrett Campbell"}.get((key, i),
                                                       f"{key}{i}")
            p = P(name, pos, 70 if hurt else 84 - i, is_injured=hurt)
            ros.append(p); lu[f"{key}{i}"] = p; lu[f"F{i}_{key}"] = p
    for i in range(6):
        p = P(f"D{i + 1}", PP.LEFT_DEFENSE if i % 2 == 0
              else PP.RIGHT_DEFENSE, 80 - i)
        ros.append(p); lu[f"D{i + 1}"] = p
        lu[f"D{i // 2 + 1}_{'L' if i % 2 == 0 else 'R'}"] = p
    g1, g2 = P("Devon Morgan", PP.GOALIE, 85), P("Sean Wallace", PP.GOALIE, 78)
    ros += [g1, g2]; lu["G1"], lu["G2"] = g1, g2
    ros.append(P("Braden Lachance", PP.LEFT_WING, 80))
    ros.append(P("Nikolai Titov", PP.LEFT_WING, 79))
    return NS(team_name="Boston Bruins", roster=ros, lineup=lu,
              line_control="coach")

def depth_map(team):
    return {s["slot"]: s["player"]
            for u in _group_lineup(synced_lineup(team))
            for s in u["slots"]}

def test_depth_equals_lines_native_and_nested():
    team = boston_like()
    assert "Forwards" not in team.lineup  # nested absent, as in save
    depth = depth_map(team)
    lu = team.lineup
    assert "Forwards" in lu  # materialized, not regenerated
    # Scrub dressed healthy replacements; every rep + Depth agree.
    assert depth["LW2"].full_name == "Braden Lachance"
    assert depth["LW3"].full_name == "Nikolai Titov"
    for slot, player in depth.items():
        assert lu[slot] is player, slot  # Lines native key
    assert lu["Forwards"][1][0] is depth["LW2"]
    assert lu["F2_LW"] is depth["LW2"]  # sim-flat
    ok, bad = lineup_representations_agree(lu)
    assert ok, bad
    # Idempotent: second read changes nothing.
    assert depth_map(team) == depth

def test_gm_lines_not_regenerated():
    team = boston_like()
    team.line_control = "gm"
    for p in team.roster:
        p.is_injured = False
    depth = depth_map(team)
    # GM pen: healthy 70s stay; no coach upgrade, no regeneration.
    assert depth["LW2"].full_name == "Roman Steiner"
    assert depth["LW3"].full_name == "Garrett Campbell"

def test_gm_cleared_stays_empty():
    team = boston_like()
    team.lineup = {}
    team._lines_cleared_by_gm = True
    assert _group_lineup(synced_lineup(team)) == []
    assert team.lineup == {}

if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn(); print("PASS", name)
    print("ALL PASS")
