# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""A computer club's coach looks for lines that work, from what he has seen."""
import random
from types import SimpleNamespace as NS

import pair_chemistry as pc


def man(i, pos, ovr=80):
    return NS(id=i, full_name=f"Man {i}", team_name="", relationships={},
              linemates={}, family_ids=[], nationality="Canada",
              primary_position=pos, vision=70, hockey_iq=70,
              anticipation=70, off_the_puck=70, morale=70,
              stats=NS(games_played=20), overall_rating=lambda: ovr)


def club(ovrs=(80, 80, 80, 80), **kw):
    lines = [[man(l * 3 + j, pos, ovrs[l]) for j, pos in enumerate(
        ("LW", "C", "RW"))] for l in range(4)]
    return NS(team_name="Testers", staff=[], lineup={"Forwards": lines},
              roster=[p for row in lines for p in row], **kw)


def hate(a, b):
    a.relationships[b.id] = b.relationships[a.id] = -90
    a.linemates[str(b.id)] = b.linemates[str(a.id)] = 40


def changes(team, games=60):
    return sum(bool(pc.coach_tries(team)) for _ in range(games))


def test_he_breaks_up_a_line_that_cant_stand_each_other(monkeypatch):
    random.seed(1)
    monkeypatch.setattr(pc, "click", lambda a, b: 0.0)
    team = club()
    row = team.lineup["Forwards"][1]
    for a, b in ((0, 1), (1, 2), (0, 2)):
        hate(row[a], row[b])
    before = [p.id for p in row]
    assert changes(team)
    assert [p.id for p in row] != before
    everyone = [p.id for r in team.lineup["Forwards"] for p in r]
    assert sorted(everyone) == list(range(12))


def test_he_gives_a_line_time(monkeypatch):
    random.seed(2)
    monkeypatch.setattr(pc, "click", lambda a, b: -1.0)
    assert changes(club(), 80) <= 80 // pc.PATIENCE


def test_a_star_is_not_sent_down_for_chemistry():
    random.seed(3)
    team = club((92, 82, 74, 68))
    top = list(team.lineup["Forwards"][0])
    for a, b in ((0, 1), (1, 2), (0, 2)):
        hate(top[a], top[b])
    changes(team)
    assert team.lineup["Forwards"][0] == top


def test_a_persons_lines_are_his_own():
    random.seed(4)
    for who in ("is_user_team", "is_human_managed"):
        team = club(**{who: True})
        row = team.lineup["Forwards"][1]
        hate(row[0], row[1])
        before = [list(r) for r in team.lineup["Forwards"]]
        assert not changes(team)
        assert team.lineup["Forwards"] == before
