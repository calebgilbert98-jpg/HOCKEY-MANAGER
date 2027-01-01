"""One engine's averages over many independent games. Works on Windows.

    python measure.py REPO ENGINE GAMES SEED [CONSTANT=value ...]

ENGINE: full, quick or watch. CONSTANTs override SpatialHockeySim class
values, e.g. BLOCK_P=0.6. Every game starts from the same clean league
(both clubs are copied), because a league that has already played drifts
and makes two versions impossible to compare. For more speed, start
several copies with different seeds and average them.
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

for pair in sys.argv[5:]:
    key, value = pair.split("=")
    setattr(SpatialHockeySim, key, float(value))
nhl = [t for t in gm.league.teams
       if t.league_name == "National Hockey League"]
for team in nhl:
    for man in team.roster:
        man.condition = 97.0
last = {}
real = bem.simulate_bulk_game


def keep(*args, **kw):
    last["r"] = real(*args, **kw)
    return last["r"]


bem.simulate_bulk_game = keep
rows, start = [], time.time()
for i in range(games):
    random.seed(seed0 + i)
    home, away = copy.deepcopy(tuple(random.sample(nhl, 2)))
    random.seed(seed0 + i)
    extra = {}
    with quiet():
        if engine == "full":
            sim = GameSim(home, away, rivalries=[])
            sim.simulate_game()
            score, ot = (sim.home_score, sim.away_score), sim.period > 3
            fights, sides = sim.fights_called, list(sim.team_stats.values())
        elif engine == "watch":
            sim = SpatialHockeySim(home, away, seed=seed0 + i, rivalries=[])
            score, ot = sim.run()[2], sim.period > 3
            night = getattr(sim, "fight_night", None)
            fights = len(night.fights) if night else 0
            sides = list(sim.team_stats.values())
            men = sim.game_stats.values()
            extra = {k: sum(m.get(k, 0) for m in men) / 2 for k in (
                "shot_attempts", "missed_shots", "blocked_shots_by",
                "hits", "assists")}
        else:
            out = gm._simulate_game_lightweight(home, away)
            score, ot = out[2], out[3]
            night = last["r"].get("night")
            fights = len(getattr(night, "fights", ()))
            sides = [s.team_stats for s in last["r"]["sides"].values()]
    pick = lambda *names: sum(next((s[n] for n in names if n in s), 0)
                              for s in sides)
    rows.append({"goals": sum(score) / 2, "ot": bool(ot), "fights": fights,
                 "sog": pick("shots_on_goal", "shots") / 2,
                 "ppg": pick("power_play_goals") / 2,
                 "ppo": pick("power_play_opportunities") / 2, **extra})
mean = {k: st.mean(float(r[k]) for r in rows) for k in rows[0]}
error = st.pstdev([r["goals"] for r in rows]) / games ** 0.5
print(engine, games, "games, per team:",
      {k: round(v, 3) for k, v in mean.items()},
      "goals +/- %.3f  save %% %.3f  power play %.3f  %.1fs a game" % (
          error, 1 - mean["goals"] / mean["sog"],
          mean["ppg"] / max(0.001, mean["ppo"]),
          (time.time() - start) / games))
