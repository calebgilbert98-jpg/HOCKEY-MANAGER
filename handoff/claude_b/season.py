"""Play most of a season (or several) in quick sim and report on it.

    python season.py REPO SEED [DAYS]     200 days reaches early April

About 12 minutes for 200 days. Careers go to a throwaway folder, never to
the real save folder.
"""
import collections
import contextlib
import io
import os
import random
import sys
import tempfile
import time
import traceback

repo, seed = os.path.abspath(sys.argv[1]), int(sys.argv[2])
days = int(sys.argv[3]) if len(sys.argv) > 3 else 200
home = tempfile.mkdtemp(prefix="pd_season_")
for name in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA"):
    os.environ[name] = home
os.chdir(repo)
sys.path.insert(0, repo)
random.seed(seed)
errors, start = [], time.time()
with contextlib.redirect_stdout(io.StringIO()):
    from game_manager import GameManager
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "fog_of_war": True, "user_league": "NHL", "gm_name": "A",
        "playoff_format": "divisional"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
    gm.sim_detail = {k: "quick" for k in (
        "NHL", "AHL", "National Hockey League", "American Hockey League")}
    for _ in range(days):
        try:
            gm.simulate_day()
        except Exception:
            errors.append(traceback.format_exc()[-600:])
nhl = [t for t in gm.league.teams
       if t.league_name == "National Hockey League"]
men = [p for t in nhl for p in t.roster]
played = sum(t.games_played for t in nhl) or 1
total = lambda key: sum(getattr(p.stats, key, 0) or 0 for p in men)
points = sorted(t.points for t in nhl)
print("to", gm.current_date, "team games", played, "in %ds"
      % (time.time() - start))
print("goals a team %.3f" % (sum(t.goals_for for t in nhl) / played),
      "PIM a team %.2f" % (total("penalties_in_minutes") / played),
      "fights a game %.3f" % (total("fights") / played))
print("points, bottom and top three", points[:3], points[-3:],
      "top goals", sorted((p.stats.goals for p in men), reverse=True)[:5])
print("bad blood", dict(collections.Counter(
    r["kind"] for r in gm.league.rivalries)), "payback still owed",
    sum(len(r.get("paybacks", ())) for r in gm.league.rivalries))
print("errors", len(errors), errors[:2])
