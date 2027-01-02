"""Which factors really move which engine (PD-60). Works on Windows.

    python factors.py REPO ENGINE GAMES SEED [factor ...]

Every game is played twice with the same clubs and the same dice, once with
the factor good for the home club and once with it bad. Prints the change in
goal difference, in goals a game, with its error. Two errors or more: real.
"""
import contextlib
import copy
import io
import os
import random
import statistics as st
import sys
import time

repo, engine, games, seed0 = (os.path.abspath(sys.argv[1]), sys.argv[2],
                              int(sys.argv[3]), int(sys.argv[4]))
os.chdir(repo)
sys.path.insert(0, repo)
quiet = lambda: contextlib.redirect_stdout(io.StringIO())
random.seed(11)
with quiet():
    from game_manager import GameManager
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A",
        "playoff_format": "divisional"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
import bulk_event_model as bem  # noqa: E402
from simulation import GameSim  # noqa: E402
from spatial_hockey_engine import SpatialHockeySim  # noqa: E402

nhl = [t for t in gm.league.teams
       if t.league_name == "National Hockey League"]
for team in nhl:
    for man in team.roster:
        man.condition = 97.0


def one_goalie(team):
    """The coach remembers who started last; both games need the same man."""
    men = sorted((p for p in team.roster if "GOAL" in str(
        p.primary_position).upper()), key=lambda p: -p.overall_rating())
    team.roster = [p for p in team.roster if p not in men[1:]]
    if isinstance(team.lineup, dict) and team.lineup.get("Goalies"):
        team.lineup["Goalies"] = [men[0], None]


def every(team, **values):
    for man in team.roster:
        for key, value in values.items():
            setattr(man, key, value)


def plus(team, keys, by, goalies=False):
    for man in team.roster:
        if ("GOAL" in str(man.primary_position).upper()) == goalies:
            for key in keys.split():
                setattr(man, key, max(20, min(99, getattr(man, key) + by)))


def bonds(team, value):
    for man in team.roster:
        man.relationships = {m.id: value for m in team.roster if m is not man}


def swap(team, bad):
    """Forwards on defence and defencemen up front in the lineup card."""
    if not bad:
        return
    d = [k for k in team.lineup if k.startswith("D")]
    f = [k for k in team.lineup if k.startswith(("LW", "RW", "C", "F", "L"))]
    for a, b in zip(d, f):
        team.lineup[a], team.lineup[b] = team.lineup[b], team.lineup[a]


def system(team, bad):
    for key, value in (("tactic_forecheck", "2-1-2"),
                       ("tactic_power_play", "Offensive")):
        setattr(team, key, value)
    if bad:
        team.tactic_even_strength = "Very Defensive"
        team.tactic_power_play = "Conservative"
    else:
        team.tactic_even_strength = "Balanced"


SKILL = ("shooting shooting_accuracy shooting_power wristshot slapshot "
         "one_timer backhand deflections")
PASS = "passing passing_accuracy passing_creativity vision first_pass " \
       "creativity"
SKATE = "skating speed acceleration agility balance"
DEF = ("defensive_awareness defensive_positioning checking pokecheck "
       "shot_blocking anticipation positioning")
MIND = ("composure confidence consistency focus pressure_player "
        "important_matches")
NET = ("goaltending reflexes positioning rebound_control glove_hand "
       "stick_side breakaway_skill")
#: factor -> what to do to the club, good first.
FACTORS = {
    "nothing": (lambda t: None, lambda t: None),
    "shooting": [lambda t, b=b: plus(t, SKILL, b) for b in (8, -8)],
    "passing": [lambda t, b=b: plus(t, PASS, b) for b in (8, -8)],
    "skating": [lambda t, b=b: plus(t, SKATE, b) for b in (8, -8)],
    "defending": [lambda t, b=b: plus(t, DEF, b) for b in (8, -8)],
    "faceoffs": [lambda t, b=b: plus(t, "faceoffs faceoff_wins", b)
                 for b in (15, -15)],
    "nerve": [lambda t, b=b: plus(t, MIND, b) for b in (15, -15)],
    "goalie": [lambda t, b=b: plus(t, NET, b, True) for b in (8, -8)],
    "morale": [lambda t, b=b: every(t, morale=b) for b in (90, 40)],
    "condition": [lambda t, b=b: every(t, condition=b) for b in (98., 70.)],
    "bonds": [lambda t, b=b: bonds(t, b) for b in (80, -60)],
    "form": [lambda t, b=b: every(t, mesh_form=b) for b in (1.0, -1.0)],
    "out of position": [lambda t, b=b: swap(t, b) for b in (False, True)],
    "system": [lambda t, b=b: system(t, b) for b in (False, True)],
}


def play(home, away, seed):
    random.seed(seed)
    with quiet():
        if engine == "full":
            sim = GameSim(home, away, rivalries=[])
            sim.simulate_game()
            return sim.home_score - sim.away_score
        if engine == "watch":
            score = SpatialHockeySim(home, away, seed=seed,
                                     rivalries=[]).run()[2]
        else:
            score = gm._simulate_game_lightweight(home, away)[2]
    return score[0] - score[1]


for name in sys.argv[5:] or FACTORS:
    found = []
    for i in range(games):
        random.seed(seed0 + i)
        pair = random.sample(nhl, 2)
        got = []
        for change in FACTORS[name]:
            home, away = copy.deepcopy(tuple(pair))
            one_goalie(home)
            one_goalie(away)
            change(home)
            got.append(play(home, away, seed0 + i))
        found.append(got[0] - got[1])
    print(f"{engine} {name}: {st.mean(found):+.2f} "
          f"+/- {st.pstdev(found) / games ** 0.5:.2f} over {games}",
          flush=True)
