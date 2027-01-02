"""Lineup representations must agree; injured dress last, never first.

Boston desync (real save, 2026-12-29): stored lineup carried native
editor keys (LW2=Roman Steiner) + sim-flat keys, no nested. Scrub
rebuilt nested, coach upgrade swapped LW2/LW3, flatten synced sim-flat
only -- editor kept showing Steiner/Campbell while the sim dressed
Lachance/Titov. Invariant: nested == sim-flat == native, slot for
slot, after every scrub; second scrub changes nothing.

Injured fill: Edmonton dressed 1 goalie (injured Sean Caron dropped),
Detroit/Minnesota 11F. Healthy first; injured (not IR/suspended/
ineligible) dress only into slots no healthy body can fill.
"""
import os, sys, random
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from types import SimpleNamespace as NS
from game_classes import PlayerPosition as PP
from roster_limits import scrub_team_lineup, _lineup_available, _pos_group
from quick_sim import flatten_lineup, lineup_representations_agree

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

def snap(lu):
    def ids(v):
        if isinstance(v, dict):
            return {k: ids(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [ids(x) for x in v]
        return getattr(v, "id", None) if v is not None else None
    return ids(lu)

def assert_agree(lu):
    ok, bad = lineup_representations_agree(lu)
    assert ok, f"representations disagree at {bad}"

def boston_like():
    # 12F/6D/2G dressed via native+sim-flat only (no nested), plus two
    # healthy scratches who out-rate LW2/LW3 by >=2 (coach upgrade).
    ros, lu = [], {}
    slots = []
    for i in range(1, 5):
        for pos, key in ((PP.LEFT_WING, "LW"), (PP.CENTER, "C"),
                         (PP.RIGHT_WING, "RW")):
            ovr = 70 if (key, i) in (("LW", 2), ("LW", 3)) else 84 - i
            name = {("LW", 2): "Roman Steiner",
                    ("LW", 3): "Garrett Campbell"}.get((key, i),
                                                       f"{key}{i}")
            p = P(name, pos, ovr)
            ros.append(p)
            lu[f"{key}{i}"] = p
            lu[f"F{i}_{key}"] = p
            slots.append(p)
    for i in range(6):
        p = P(f"D{i + 1}", PP.LEFT_DEFENSE if i % 2 == 0
              else PP.RIGHT_DEFENSE, 80 - i)
        ros.append(p)
        lu[f"D{i + 1}"] = p
        lu[f"D{i // 2 + 1}_{'L' if i % 2 == 0 else 'R'}"] = p
    g1, g2 = P("Devon Morgan", PP.GOALIE, 85), P("Sean Wallace", PP.GOALIE, 78)
    ros += [g1, g2]
    lu["G1"], lu["G2"] = g1, g2
    # PP2 keeps Steiner by choice (native keys only, no nested unit).
    lu["PP2_LW"] = lu["LW2"]; lu["PP2_C"] = lu["C2"]; lu["PP2_RW"] = lu["RW2"]
    lu["PP2_D1"] = lu["D3"]; lu["PP2_D2"] = lu["D4"]
    ros.append(P("Braden Lachance", PP.LEFT_WING, 80))
    ros.append(P("Nikolai Titov", PP.LEFT_WING, 79))
    return NS(team_name="Boston Bruins", roster=ros, lineup=lu,
              line_control="coach")

def test_boston_desync_synced_and_idempotent():
    team = boston_like()
    lu, fixed = scrub_team_lineup(team)
    assert fixed > 0
    # The 80 on line 4 moves up past the 70s, then the two scratches take
    # the 70s' places, in every representation.
    for line, name in ((2, "LW4"), (3, "Braden Lachance"),
                       (4, "Nikolai Titov")):
        for key in (f"LW{line}", f"F{line}_LW"):
            assert lu[key].full_name == name, key
        assert lu["Forwards"][line - 1][0].full_name == name
    # PP2 unit choice survives, and agrees in all representations.
    assert lu["PP2_LW"].full_name == "Roman Steiner"
    assert lu["PP2"]["Forwards"][0].full_name == "Roman Steiner"
    assert lu["PP2_F_LW"].full_name == "Roman Steiner"
    assert_agree(lu)
    before = snap(lu)
    lu2, fixed2 = scrub_team_lineup(team)
    assert fixed2 == 0, fixed2
    assert snap(lu2) == before
    assert_agree(lu2)

def short_team(healthy_f=11, goalies=((67, False), (81, True)), **fkw):
    ros = []
    for i in range(healthy_f):
        ros.append(P(f"F{i}", [PP.LEFT_WING, PP.CENTER,
                               PP.RIGHT_WING][i % 3], 80 - i))
    fkw.setdefault("is_injured", True)
    ros.append(P("HurtF", PP.LEFT_WING, 82, **fkw))
    for i in range(6):
        ros.append(P(f"D{i}", PP.LEFT_DEFENSE if i % 2 == 0
                     else PP.RIGHT_DEFENSE, 78 - i))
    gs = [P(f"G{ovr}", PP.GOALIE, ovr, is_injured=inj)
          for ovr, inj in goalies]
    ros += gs
    lu = {"Forwards": [[ros[i * 3 + j] if i * 3 + j < healthy_f else None
                        for j in range(3)] for i in range(4)],
          "Defense": [[ros[healthy_f + 1 + i * 2 + j] for j in range(2)]
                      for i in range(3)],
          "Goalies": [gs[0], None]}
    return NS(team_name="Short", roster=ros, lineup=lu,
              line_control="coach"), gs

def test_injured_goalie_dresses_last_not_starter():
    team, gs = short_team()
    lu, _ = scrub_team_lineup(team)
    assert lu["Goalies"][0] is gs[0]          # healthy 67 starts
    assert lu["Goalies"][1] is gs[1]          # injured 81 backs up
    assert lu["G1"] is gs[0] and lu["G2"] is gs[1]
    assert_agree(lu)
    before = snap(lu)
    lu2, fixed2 = scrub_team_lineup(team)
    assert fixed2 == 0 and snap(lu2) == before

def test_injured_forward_fills_12th_slot():
    team, _ = short_team(goalies=((80, False), (75, False)))
    lu, _ = scrub_team_lineup(team)
    dressed = [p for row in lu["Forwards"] for p in row if p]
    assert len(dressed) == 12
    assert any(p.full_name == "HurtF" for p in dressed)
    assert_agree(lu)

def test_healthy_scratch_preferred_over_injured_star():
    team, _ = short_team(goalies=((80, False), (75, False)))
    team.roster.append(P("HealthyScratch", PP.RIGHT_WING, 65))
    lu, _ = scrub_team_lineup(team)
    dressed = [p.full_name for row in lu["Forwards"] for p in row if p]
    assert "HealthyScratch" in dressed and "HurtF" not in dressed

def test_hard_ineligible_never_dresses():
    for kw in ({"is_injured": True, "ir_status": "IR"},
               {"is_injured": True, "ir_status": "LTIR"},
               {"is_injured": True, "suspension_games_remaining": 3},
               {"is_injured": True, "season_ineligible": True}):
        team, _ = short_team(goalies=((80, False), (75, False)), **kw)
        lu, _ = scrub_team_lineup(team)
        dressed = [p for row in lu["Forwards"] for p in row if p]
        assert len(dressed) == 11, kw
        assert all(p.full_name != "HurtF" for p in dressed), kw
        assert_agree(lu)

def test_flatten_syncs_native_from_nested():
    team = boston_like()
    lu = team.lineup
    lu["Forwards"] = [[lu[f"{k}{i}"] for k in ("LW", "C", "RW")]
                      for i in range(1, 5)]
    lu["Defense"] = [[lu["D1"], lu["D2"]], [lu["D3"], lu["D4"]],
                     [lu["D5"], lu["D6"]]]
    lu["Goalies"] = [lu["G1"], lu["G2"]]
    scratch = team.roster[-1]
    lu["Forwards"][1][0] = scratch  # nested-only change
    flatten_lineup(lu)
    assert lu["LW2"] is scratch and lu["F2_LW"] is scratch
    assert_agree(lu)

def test_soak_invariant_and_idempotence():
    rng = random.Random(20261229)
    for trial in range(120):
        ros = []
        for i in range(rng.randint(18, 26)):
            pos = rng.choice([PP.LEFT_WING, PP.CENTER, PP.RIGHT_WING,
                              PP.LEFT_DEFENSE, PP.RIGHT_DEFENSE, PP.GOALIE])
            kw = {}
            r = rng.random()
            if r < 0.18:
                kw["is_injured"] = True
            elif r < 0.23:
                kw.update(is_injured=True, ir_status="IR")
            elif r < 0.27:
                kw["suspension_games_remaining"] = 2
            ros.append(P(f"T{trial}P{i}", pos, rng.randint(60, 95), **kw))
        # Stale stored lineup: random nested + deliberately wrong flat.
        fw = [p for p in ros if _pos_group(p) == "F"]
        df = [p for p in ros if _pos_group(p) == "D"]
        gl = [p for p in ros if _pos_group(p) == "G"]
        lu = {"Forwards": [[fw[i * 3 + j] if i * 3 + j < len(fw) else None
                            for j in range(3)] for i in range(4)],
              "Defense": [[df[i * 2 + j] if i * 2 + j < len(df) else None
                           for j in range(2)] for i in range(3)],
              "Goalies": [gl[0] if gl else None,
                          gl[1] if len(gl) > 1 else None],
              "LW2": ros[0], "F2_LW": ros[-1], "G1": ros[0]}
        team = NS(team_name=f"Soak{trial}", roster=ros, lineup=lu,
                  line_control=rng.choice(["coach", "gm"]))
        lu, _ = scrub_team_lineup(team)
        assert_agree(lu)
        dressed = [p for row in lu["Forwards"] + lu["Defense"]
                   for p in row if p] + [g for g in lu["Goalies"] if g]
        assert len({id(p) for p in dressed}) == len(dressed)
        for p in dressed:  # hard-ineligible never dresses
            assert not (getattr(p, "ir_status", "None") in ("IR", "LTIR")
                        or (getattr(p, "suspension_games_remaining", 0) or 0)
                        or getattr(p, "season_ineligible", False)), p.full_name
        # Healthy first: an injured dressed skater/goalie implies no
        # available undressed player in that broad group remains.
        undressed = [p for p in ros if p not in dressed]
        if any(getattr(p, "is_injured", False) and _pos_group(p) != "G"
               for p in dressed):
            assert not any(_lineup_available(p) and _pos_group(p) != "G"
                           for p in undressed), trial
        if any(getattr(p, "is_injured", False) and _pos_group(p) == "G"
               for p in dressed):
            assert not any(_lineup_available(p) and _pos_group(p) == "G"
                           for p in undressed), trial
        before = snap(lu)
        lu2, fixed2 = scrub_team_lineup(team)
        assert fixed2 == 0, (trial, fixed2)
        assert snap(lu2) == before, trial
        assert_agree(lu2)

if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn(); print(name, "OK")
