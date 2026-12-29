"""GM->coach role requests: compliance, lineup application, AI GM."""
import os
import random
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coach_role_requests import (ai_gm_role_requests, apply_role_requests,
                                 clear_role_request, compliance_probability,
                                 request_role)


def player(name, ovr, pos="LW", age=26, pot="C"):
    return NS(full_name=name, id=name, happiness=70, age=age,
              potential_grade=pot, is_injured=False, ir_status="None",
              primary_position=NS(value=pos),
              overall_rating=lambda o=ovr: o)


def coach(adapt=80, mm=80, controversy=20, trust=80):
    return NS(full_name="Coach", adaptability=adapt, man_management=mm,
              controversy=controversy, gm_trust=trust)


def team(roster):
    return NS(roster=roster, staff=[], line_control="coach",
              is_user_team=True)


def lineup(fw):
    return {"Forwards": [fw[i:i + 3] for i in range(0, 12, 3)],
            "Defense": [[player(f"D{i}", 70, "LD"),
                         player(f"D{i}b", 70, "RD")] for i in range(3)],
            "PP1": {"Forwards": fw[:3], "Defense": []},
            "PP2": {"Forwards": fw[3:6], "Defense": []},
            "PK1": {"Forwards": fw[6:8], "Defense": []},
            "PK2": {"Forwards": fw[8:10], "Defense": []}}


def test_compliance_personality_and_reasonableness():
    star = player("Star", 85)
    plug = player("Plug", 55)
    assert compliance_probability(coach(), star, "pp1") > \
        compliance_probability(coach(adapt=20, mm=20, controversy=90,
                                    trust=30), star, "pp1")
    assert compliance_probability(coach(), star, "top6") > \
        compliance_probability(coach(), plug, "top6")


def test_accept_and_refuse_tension():
    c, p = coach(), player("Kid", 78, age=21)
    out = request_role(c, team([p]), p, "top6", random.Random(1))
    # seed 1 first draw 0.134 < p (~0.95) -> accepted
    assert out["listened"] and p.coach_role_request["status"] == "accepted"
    assert c.gm_trust > 80 and p.happiness > 70
    c2, p2 = coach(adapt=0, mm=0, controversy=100, trust=0), player("X", 50)
    out2 = request_role(c2, team([p2]), p2, "pp1", random.Random(1))
    assert not out2["listened"]
    assert p2.coach_role_request["status"] == "refused"
    assert c2.gm_trust == 0  # floored, tension applied
    clear_role_request(p)
    assert p.coach_role_request is None


def test_apply_top6_pp1_scratch_shelter():
    fw = [player(f"F{i}", 80 - i) for i in range(12)]
    kid = fw[10]
    kid.coach_role_request = {"role": "top6", "status": "accepted"}
    lu = apply_role_requests(team(fw), lineup(fw))
    assert kid in lu["Forwards"][0] + lu["Forwards"][1]
    assert len({id(q) for l in lu["Forwards"] for q in l}) == 12

    fw = [player(f"F{i}", 80 - i) for i in range(12)]
    fw[9].coach_role_request = {"role": "pp1", "status": "accepted"}
    lu = apply_role_requests(team(fw), lineup(fw))
    assert fw[9] in lu["PP1"]["Forwards"]

    fw = [player(f"F{i}", 80 - i) for i in range(13)]
    fw[2].coach_role_request = {"role": "scratch", "status": "accepted"}
    lu = apply_role_requests(team(fw), lineup(fw[:12]))
    dressed = [q for l in lu["Forwards"] for q in l]
    assert fw[2] not in dressed and fw[12] in dressed
    assert fw[2] not in lu["PP1"]["Forwards"]

    fw = [player(f"F{i}", 80 - i) for i in range(12)]
    fw[0].coach_role_request = {"role": "shelter", "status": "accepted"}
    lu = apply_role_requests(team(fw), lineup(fw))
    assert fw[0] in lu["Forwards"][3]
    assert fw[0] not in lu["PK1"]["Forwards"] + lu["PK2"]["Forwards"]


def test_ai_gm_asks_for_buried_kid():
    kid = player("Kid", 74, age=20, pot="A")
    t = team([kid] + [player(f"V{i}", 75) for i in range(11)])
    t.is_user_team = False
    made = ai_gm_role_requests(t, coach(), random.Random(3))
    assert made == 1 and kid.coach_role_request is not None
    # cadence: next call is not a request day
    assert ai_gm_role_requests(t, coach(), random.Random(3)) == 0


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
