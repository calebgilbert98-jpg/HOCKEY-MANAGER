"""93 OVR goalie scratched behind pre-populated 82 starter (lines dressing).

Coach-held lines: healthy scratch goalie out-rating worst dressed by
>=2 draws in and starts. GM lines are law; injured/+1 do not swap.
Plain-string positions ("GOALIE") must read as goalies everywhere.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from types import SimpleNamespace as NS
from game_classes import PlayerPosition
from roster_limits import scrub_team_lineup, _pos_group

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

def roster(phillips_ovr=93, **pkw):
    ros = [P("Everett Phillips", PlayerPosition.GOALIE, phillips_ovr, **pkw),
           P("Starter82", PlayerPosition.GOALIE, 82),
           P("Third70", PlayerPosition.GOALIE, 70)]
    for i in range(12):
        ros.append(P(f"F{i}", [PlayerPosition.LEFT_WING,
                               PlayerPosition.CENTER,
                               PlayerPosition.RIGHT_WING][i % 3], 80 - i))
    for i in range(6):
        ros.append(P(f"D{i}", [PlayerPosition.LEFT_DEFENSE,
                               PlayerPosition.RIGHT_DEFENSE][i % 2], 80 - i))
    return ros

def scrub(ros, control="coach"):
    team = NS(roster=ros, team_name="T", line_control=control,
              lineup={"Goalies": [ros[1], ros[2]], "G1": ros[1], "G2": ros[2]})
    lu, _ = scrub_team_lineup(team)
    return [getattr(g, "full_name", None) for g in lu["Goalies"]]

def test_coach_93_scratch_draws_in_and_starts():
    assert scrub(roster()) == ["Everett Phillips", "Starter82"]

def test_gm_lines_are_law():
    assert scrub(roster(), control="gm") == ["Starter82", "Third70"]

def test_injured_93_does_not_swap():
    assert scrub(roster(is_injured=True)) == ["Starter82", "Third70"]

def test_plus_one_gap_does_not_swap():
    # 83 vs worst dressed 70 swaps in as backup, but does not start
    # over the 82 (gap to starter is +1, below the >=2 bound).
    assert scrub(roster(phillips_ovr=83)) == ["Starter82", "Everett Phillips"]

def test_string_position_is_goalie():
    assert _pos_group(P("X", "GOALIE", 93)) == "G"
    assert _pos_group(P("X", "G", 93)) == "G"
    assert _pos_group(P("X", "LEFT_DEFENSE", 80)) == "D"
