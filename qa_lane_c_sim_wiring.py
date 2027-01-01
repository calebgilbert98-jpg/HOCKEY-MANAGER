"""Lane C regression: sim wiring / salary / +/-/PIM / history / cache.

Run: python3 qa_lane_c_sim_wiring.py   (headless, ~1 GameManager setup)
"""
import os, sys, gzip, json, pickle, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PUCK_DYNASTY_NO_MODAL", "1")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
PASS, FAIL = [], []
def check(n, c, x=""):
    (PASS if c else FAIL).append(n)
    print(("PASS" if c else "FAIL") + f": {n}" + (f" -- {x}" if x and not c else ""))

from types import SimpleNamespace
from game_classes import (Player, PlayerPosition, PlayerStats, League,
                          sync_player_stat_mirrors)

# --- salary property -------------------------------------------------
p = Player("A", "B", 25, PlayerPosition.CENTER)
p.contract.salary = 5_000_000
check("salary reads contract", p.salary == 5_000_000)
p.salary = 6_000_000
check("salary writes contract", p.contract.salary == 6_000_000)
p.salary = None
check("salary None-restore keeps contract", p.salary == 6_000_000)
q = pickle.loads(pickle.dumps(p))
check("salary survives pickle", q.salary == 6_000_000)
# old save with staged salary in __dict__ must not shadow contract
p.__dict__["salary"] = 999
check("staged __dict__ salary does not shadow contract",
      p.salary == 6_000_000, str(p.salary))
del p.__dict__["salary"]

# --- PlayerStats +/- / PIM alias --------------------------------------
st = PlayerStats()
st.penalty_minutes = 24
check("stats.penalty_minutes alias writes penalties_in_minutes",
      st.penalties_in_minutes == 24 and st.penalty_minutes == 24)
st.plus_minus = 7
sync_player_stat_mirrors(SimpleNamespace(stats=st))  # no flat fields: no crash
p.stats.plus_minus, p.stats.penalties_in_minutes = 7, 24
sync_player_stat_mirrors(p)
check("mirror sync plus_minus/PIM",
      (p.plus_minus, p.penalty_minutes) == (7, 24))

# --- waiver_system / email_generator ----------------------------------
import waiver_system
team = SimpleNamespace(team_name="X", roster=[], ahl_roster=[],
                       prospects=[])
team.add_player = lambda pl, r: team.ahl_roster.append(pl)
# PD-28 restore: ownership guard -- a club can only waive its own
# player (org list or matching team_name in-limbo demotee).
pl = SimpleNamespace(full_name="P", team_name="X",
                     on_waivers=False, waiver_days=0)
check("waiver fallback places + keeps in org",
      waiver_system.place_on_waivers(team, pl) and pl.on_waivers
      and pl.waiver_days == 2 and pl in team.ahl_roster)
# PD-28 restore (2026-12-31): email_generator shim was archived with
# legacy Tk (archive/legacy_tk_2026-12-29/); EmailGenerator lives in
# game_classes. Same assertion, current import path.
from game_classes import EmailGenerator
check("EmailGenerator (game_classes) works",
      EmailGenerator.create_league_announcement_email("T", "b").subject == "T")

# --- revolutionary wiring registry -------------------------------------
import revolutionary_systems as rev
ws = rev.wiring_status()
check("every feature wired or superseded with reason",
      all(s in ("wired", "superseded") and why for _n, s, why in ws),
      str(ws))
check("superseded set is exactly DU + player_agency",
      {n for n, s, _w in ws if s == "superseded"}
      == {"development_uncertainty", "player_agency"})
prof = rev.category_profile(p)
check("category_profile archetype/role", bool(prof.get("archetype"))
      and bool(prof.get("best_role")), str(prof)[:120])
# grudge/memory recording through hub
lg = SimpleNamespace(season_year=2026)
rev.record_trade_outcome(lg, "Alpha", "Beta", 0.6, season=2026,
                         fleecing_severity=0.4)
state = rev.ensure_state(lg)
check("trade outcome records grudge + memory",
      bool(state["grudges"].get("Alpha")) and bool(state["memory"]),
      str(state)[:160])

# --- schedule cache JSON, planted pickle rejected ----------------------
league = object.__new__(League)
league.teams = []
league.season_games_count = 84
from datetime import date
home = SimpleNamespace(team_name="Home")
away = SimpleNamespace(team_name="Away")
league.schedule = [{"date": date(2026, 10, 7), "home_team": home,
                    "away_team": away, "league": "NHL",
                    "preseason": False}]
with tempfile.TemporaryDirectory() as td:
    _real_cache_dir = League.SCHEDULE_CACHE_DIR
    League.SCHEDULE_CACHE_DIR = td
    league._save_schedule_template(2026, 1)
    tpl = league._load_schedule_template(2026, 1)
    check("schedule cache JSON roundtrip",
          tpl == [["G", "2026-10-07", "Home", "Away", "NHL", False]],
          str(tpl))
    # planted pickle payload at the cache path must not execute
    marker = os.path.join(td, "pwned")
    class Evil:
        def __reduce__(self):
            return (open, (marker, "w"))
    path = league._schedule_cache_path(2026, 1)
    with open(path, "wb") as fh:
        fh.write(gzip.compress(pickle.dumps(Evil())))
    check("planted pickle cache rejected, not executed",
          league._load_schedule_template(2026, 1) is None
          and not os.path.exists(marker))
    # malformed JSON shape rejected
    with open(path, "wb") as fh:
        fh.write(gzip.compress(json.dumps([["X", 1, 2, 3]]).encode()))
    check("malformed cache shape rejected",
          league._load_schedule_template(2026, 1) is None)
League.SCHEDULE_CACHE_DIR = _real_cache_dir

# --- live GameManager: pipeline tick, lightweight stats, history -------
from game_manager import GameManager
g = GameManager()
try:
    g.set_user_team("Toronto Maple Leafs")
except Exception:
    g.user_team = g.league.teams[0]
g.setup_new_game()
from qa_common import advance_days
advance_days(g)
pipe = rev.pipeline_state(g.league)
check("pipeline daily tick actually ran (last_tick == current_date)",
      pipe.get("last_tick") == g.current_date.isoformat(),
      f"{pipe.get('last_tick')} vs {g.current_date}")
check("pipeline metrics days >= 1",
      int((pipe.get("metrics") or {}).get("days", 0)) >= 1, str(pipe)[:160])
rep = rev.pipeline_advance_day(g.league, g.current_date, app=g)
check("pipeline tick idempotent per date",
      rep.get("skipped") == "already_ticked", str(rep)[:120])

# lightweight team_stats: saves + PP/PK mirror
t1, t2 = g.league.teams[0], g.league.teams[1]
pp = g._lightweight_team_stats(t1, t2, 3, 2, fill_shots=True)
check("lightweight saves/shots_against derived",
      pp[t1.team_name]["saves"] == max(
          0, pp[t2.team_name]["shots_on_goal"] - 2)
      and pp[t1.team_name]["shots_against"]
      == pp[t2.team_name]["shots_on_goal"], str(pp)[:200])
check("lightweight PP/PK mirror",
      pp[t1.team_name]["penalty_kill_opportunities"]
      == pp[t2.team_name]["power_play_opportunities"]
      and pp[t1.team_name]["penalty_kill_goals_against"]
      == pp[t2.team_name]["power_play_goals"])

# lightweight player stats: +/- team sum, PIM mirror, goalie saves
for t in (t1, t2):
    for pl2 in t.roster:
        pl2.stats.plus_minus = 0
        pl2.stats.penalties_in_minutes = 0
g._generate_player_stats(t1, t2, 4, 1)
pp2 = g._last_lightweight_team_stats
def _pm_goals(name):
    # PD-28 restore: +/- counts EV+SH+EN (empty-net is EV for
    # plus/minus, NHL rule; game_manager._pm_goals same formula).
    bs = pp2[name]["goals_by_strength"]
    return bs["ev"] + bs["pk"] + bs.get("en", 0)
for t, opp in ((t1, t2), (t2, t1)):
    total_pm = sum(int(getattr(pl2.stats, "plus_minus", 0) or 0)
                   for pl2 in t.roster)
    expect = 5 * (_pm_goals(t.team_name) - _pm_goals(opp.team_name))
    check(f"lightweight +/- team sum {t.team_name}",
          total_pm == expect, f"{total_pm} vs {expect}")
check("lightweight PIM mirror synced",
      all(pl2.penalty_minutes == pl2.stats.penalties_in_minutes
          for t in (t1, t2) for pl2 in t.roster))
check("lightweight team saves recorded",
      pp2[t1.team_name]["saves"] > 0
      and pp2[t1.team_name]["shots_against"]
      == pp2[t2.team_name]["shots_on_goal"], str(pp2[t1.team_name]))

# team PP/PK aggregate via _record_game_result
before = int(getattr(t1, "power_play_goals", 0) or 0)
g._record_game_result({
    "date": g.current_date, "home_team": t1, "away_team": t2,
    "winner": t1, "preseason": False,
    "team_stats": {t1.team_name: {"power_play_goals": 2,
                                  "power_play_opportunities": 5,
                                  "penalty_kill_opportunities": 4,
                                  "penalty_kill_goals_against": 1},
                   t2.team_name: {"power_play_goals": 1,
                                  "power_play_opportunities": 4,
                                  "penalty_kill_opportunities": 5,
                                  "penalty_kill_goals_against": 2}}})
check("team PP aggregate accumulates",
      int(getattr(t1, "power_play_goals", 0) or 0) == before + 2)
import advanced_metrics as am
tm = am.team_advanced(t1)
check("advanced_metrics PP% now reads real aggregate",
      tm.pp_pct > 0, str(tm.pp_pct))

# a real trade: both clubs remember it, offers carry the AGM's view
import trade_engine as te
asked = max(t1.roster, key=lambda p: p.overall_rating())
offers = te.shop_player(asked, t1, league=g.league)
check("shop offers carry the assistant GM's score and reason",
      bool(offers) and all(o.agm_score > 0 and o.agm_why for o in offers),
      str([(o.agm_score, o.agm_why) for o in offers[:3]]))
calls = []
_real_record = rev.record_trade_outcome
rev.record_trade_outcome = lambda lg, a, b, *x, **k: (
    calls.append((getattr(a, "team_name", a), getattr(b, "team_name", b))),
    _real_record(lg, a, b, *x, **k))[1]
try:
    done = te.execute_trade(t1, t2, [t1.roster[3]], [t2.roster[3]],
                            league=g.league)
finally:
    rev.record_trade_outcome = _real_record
check("a trade is remembered by both clubs",
      calls == [(t1.team_name, t2.team_name), (t2.team_name, t1.team_name)],
      f"{calls} {done}")
points = te.trade_talking_points(t1, [t2.roster[0]], [t1.roster[0]],
                                 partner=t2)
check("a trade has talking points", bool(points), str(points)[:160])

# history engine recording at season record
star = t1.roster[0]
star.career_goals = 500
star.stats.goals = 50
g._record_season_to_history()
hist = getattr(g.league, "history_engine", None) or {}
check("history_engine recorded (not load-only)",
      bool(hist.get("records")), str(hist)[:160])
check("league history season recorded",
      getattr(g, "league_history", None) is not None)

print(f"\n{len(PASS)}/{len(PASS)+len(FAIL)} PASS")
sys.exit(1 if FAIL else 0)
