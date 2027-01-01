"""Real players and clubs for the spatial engine's tests and harnesses.

F lines 82/80/78/76, D pairs 80/78/76, goalie 85. The stand-ins these
replace carried attributes the game does not have.
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from game_classes import Player, PlayerPosition  # noqa: E402

_POS = {"C": PlayerPosition.CENTER, "LW": PlayerPosition.LEFT_WING,
        "RW": PlayerPosition.RIGHT_WING, "LD": PlayerPosition.LEFT_DEFENSE,
        "RD": PlayerPosition.RIGHT_DEFENSE, "G": PlayerPosition.GOALIE}


def P(i, pos, ovr=78):
    """A real player whose skills all sit at ``ovr``; the same man each
    time, whatever the shared dice are doing."""
    state = random.getstate()
    random.seed(i)
    try:
        p = Player(first_name="P", last_name=str(i),
                   primary_position=_POS[pos], age=26)
    finally:
        random.setstate(state)
    p.id = i
    p.jersey_number = i % 90 + 1
    for a in p._ovr_attributes():
        setattr(p, a, ovr)
    p.discipline = ovr
    return p


class T:
    """A club with full lines; ``base`` is its first player's id."""

    def __init__(self, name, base, tactics=None):
        self.team_name = name
        self.roster = []
        self.lineup = {}
        self.tactics = tactics or {}
        i = base
        for ln in range(1, 5):
            for role in ("LW", "C", "RW"):
                p = P(i, role, 84 - ln * 2)
                i += 1
                self.roster.append(p)
                self.lineup[f"F{ln}_{role}"] = p
        for ln in range(1, 4):
            for role, key in (("LD", f"D{ln}_L"), ("RD", f"D{ln}_R")):
                p = P(i, role, 82 - ln * 2)
                i += 1
                self.roster.append(p)
                self.lineup[key] = p
        g = P(i, "G", 85)
        self.roster.append(g)
        self.lineup["G1"] = g
