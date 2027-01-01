#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""qa_balance_proof.py -- native balance proof lane (2026-12-24).

Paired, distribution-reporting measurements in THIS tree:
  factor  lightweight (game_manager) vs AdvancedGameSim, one-factor
          perturbations incl weak goalie, CRN seeds, n per cell.
  ot      AdvancedGameSim vs GameSim regulation-tie (OT) rate, paired
          matchups, margin/total distributions.
  slider  GameSim scoring_rate sweep, paired seeds/pairs across rates.
  season  lightweight 84-game seasons: standings spread + Art Ross /
          100-pt / leader distributions across seasons.
  leakage scout displayed-vs-true by JPA band + AI value and salary
          partial correlations with true given displayed (age).

Usage: python3 qa_balance_proof.py <mode> [--n N] [--seasons S]
       [--workers W] [--out file.json]
Bands: balance_validate.BANDS (s3 GPG 2.58) + qa_factor_parity tols
+ qa_ot_parity OT 22%+-4pp, engine gap <=3pp.
"""
import argparse, copy, io, json, math, os, random, statistics as st, sys, types
from collections import Counter
from contextlib import redirect_stdout
from multiprocessing import Pool

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT); os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

def _stub(name):
    if name in sys.modules:
        return
    m = types.ModuleType(name)
    m.__getattr__ = lambda n: type(n, (), {"__init__": lambda s, *a, **k: None})
    sys.modules[name] = m
for _n in ("customtkinter", "tkinter", "tkinter.messagebox",
           "tkinter.filedialog", "tkinter.ttk", "tkinter.font"):
    _stub(_n)

SEED = 20261224
SKATER_ATTRS = ["skating","shooting","shooting_accuracy","shooting_power",
 "wristshot","slapshot","one_timer","backhand","passing","passing_accuracy",
 "passing_creativity","deking","stickhandling","vision","hockey_iq",
 "offensive_awareness","defensive_awareness","off_the_puck","composure",
 "endurance","determination","faceoffs","faceoff_wins","loose_puck",
 "screen_shots","strength","checking","bodycheck","shot_blocking",
 "pokecheck","anticipation","aggressiveness","balance","pressure_player"]
GOALIE_ATTRS = ["goaltending","reflexes","positioning","rebound_control",
 "puck_handling","glove_hand","stick_side","breakaway_skill","confidence",
 "focus","composure"]

def dist(vals):
    v = sorted(vals)
    if not v: return {}
    q = lambda p: v[min(len(v)-1, int(p*len(v)))]
    return {"n": len(v), "mean": round(st.mean(v), 3),
            "sd": round(st.pstdev(v), 3) if len(v) > 1 else 0,
            "p10": q(.1), "p50": q(.5), "p90": q(.9),
            "min": v[0], "max": v[-1]}

def corr(xs, ys):
    if len(xs) < 3: return None
    mx, my = st.mean(xs), st.mean(ys)
    den = math.sqrt(sum((x-mx)**2 for x in xs) * sum((y-my)**2 for y in ys))
    return round(sum((x-mx)*(y-my) for x, y in zip(xs, ys))/den, 4) if den else None

def resid_multi(ys, X):
    cols = [[1.0]*len(ys)] + X; k = len(cols)
    A = [[sum(cols[i][r]*cols[j][r] for r in range(len(ys))) for j in range(k)] for i in range(k)]
    b = [sum(cols[i][r]*ys[r] for r in range(len(ys))) for i in range(k)]
    for i in range(k):
        piv = max(range(i, k), key=lambda r: abs(A[r][i]))
        A[i], A[piv] = A[piv], A[i]; b[i], b[piv] = b[piv], b[i]
        d = A[i][i] or 1e-9
        A[i] = [v/d for v in A[i]]; b[i] /= d
        for r in range(k):
            if r != i and A[r][i]:
                f = A[r][i]; A[r] = [v-f*w for v, w in zip(A[r], A[i])]; b[r] -= f*b[i]
    return [ys[r]-sum(b[j]*cols[j][r] for j in range(k)) for r in range(len(ys))]

# ---- worker state -------------------------------------------------------
W = {}
def init_worker(league_seed=SEED):
    random.seed(league_seed)
    from database_generator import generate_database
    with redirect_stdout(io.StringIO()):
        lg = generate_database("Small")
    W["lg"] = lg
    W["teams"] = [t for t in lg.teams
                  if getattr(t, "league_name", "") == "National Hockey League"]
    from game_manager import GameManager as GM
    gui = GM.__new__(GM)
    gui.league = lg; gui.notable_events = []; gui._strength_cache = {}
    gui.add_news = None; gui.app = None; gui.user_team = None
    W["gui"] = gui
    W["lw"] = GM._simulate_game_lightweight.__get__(gui)

def copy_fast(team):
    t = copy.copy(team); t.roster = copy.deepcopy(team.roster)
    by_id = {p.id: p for p in t.roster}
    # Beta10 laneB: nested PP/PK unit dicts used to pass through by
    # reference, so GameSim dressed ORIGINAL player objects on special
    # teams and mutated shared league state across harness games
    # (order-dependent contamination). Remap player refs recursively.
    def _remap(v):
        if isinstance(v, dict):
            return {k: _remap(x) for k, x in v.items()}
        if isinstance(v, (list, tuple)):
            return [_remap(x) for x in v]
        pid = getattr(v, "id", None)
        return by_id.get(pid, v) if pid is not None else v
    lu = getattr(team, "lineup", None)
    if isinstance(lu, dict):
        t.lineup = _remap(lu)
    t.ahl_roster = []; t.prospects = []
    return t

def is_g(p):
    return getattr(getattr(p, "primary_position", None), "name", "") == "GOALIE"

def bump(p, attrs, delta=None, set_to=None):
    for a in attrs:
        v = getattr(p, a, None)
        if isinstance(v, (int, float)):
            nv = set_to if set_to is not None else v + delta
            setattr(p, a, max(1, min(100, int(round(nv)))))

def pairs_for(n, nteams=32):
    rng = random.Random(SEED + 777); out = []
    while len(out) < n:
        h, a = rng.randrange(nteams), rng.randrange(nteams)
        if h != a: out.append((h, a))
    return out

VARIANTS = ["baseline", "talent+8", "weak_goalie", "elite_goalie",
            "toxic", "trap", "rush"]
def apply_variant(name, h, a):
    if name == "talent+8":
        for p in h.roster:
            if not is_g(p): bump(p, SKATER_ATTRS, delta=8)
    elif name == "weak_goalie":
        for p in a.roster:
            if is_g(p): bump(p, GOALIE_ATTRS, set_to=30)
    elif name == "elite_goalie":
        for p in h.roster:
            if is_g(p): bump(p, GOALIE_ATTRS, set_to=95)
    elif name == "toxic":
        for p in h.roster: p.morale = 15
    elif name == "trap":
        h.tactic_even_strength = a.tactic_even_strength = "Very Defensive"
    elif name == "rush":
        h.tactic_even_strength = a.tactic_even_strength = "Very Offensive"

def play(engine, h, a, seed, rate=None):
    random.seed(seed)
    if engine == "light":
        W["gui"]._strength_cache = {}
        _w, _l, (hs, ag), ot = W["lw"](h, a, preseason=True)
        return hs, ag, bool(ot), {}
    if engine == "adv":
        from quick_sim import AdvancedGameSim
        with redirect_stdout(io.StringIO()):
            sim = AdvancedGameSim(h, a, league=W["lg"])
            _w, _l, (hs, ag), _ev, _nt = sim.run()
        ot = bool(getattr(sim, "went_to_overtime", sim.time > 3600))
        return hs, ag, ot, {"ot": ot}
    # gamesim: capture regulation score via OT hook
    import simulation
    reg = {}
    orig = simulation.GameSim._handle_overtime
    def patched(self):
        reg["h"], reg["a"] = self.home_score, self.away_score
        return orig(self)
    simulation.GameSim._handle_overtime = patched
    try:
        sim = simulation.GameSim(h, a, league=W["lg"], scoring_rate=rate)
        _w, _l, scores, _log, _n = sim.run()
    finally:
        simulation.GameSim._handle_overtime = orig
    rh, ra = reg.get("h", scores[0]), reg.get("a", scores[1])
    extra = {"reg_h": rh, "reg_a": ra,
             "sog": sum(d.get("shots_on_goal", 0) for d in sim.team_stats.values()),
             "ppg": sum(d.get("power_play_goals", 0) for d in sim.team_stats.values()),
             "ppo": sum(d.get("power_play_opportunities", 0) for d in sim.team_stats.values())}
    return scores[0], scores[1], rh == ra, extra

def chunks(idx, w):
    per = math.ceil(len(idx)/w)
    return [idx[i:i+per] for i in range(0, len(idx), per)]

# ---- factor -------------------------------------------------------------
def factor_task(task):
    engine, variant, idxs, pairs = task
    e_off = 0 if engine == "light" else 1_000_000
    out = []
    for i in idxs:
        hn, an = pairs[i]
        h, a = copy_fast(W["teams"][hn]), copy_fast(W["teams"][an])
        apply_variant(variant, h, a)
        hs, ag, _ot, _x = play(engine, h, a, SEED + e_off + i)
        out.append((i, hs, ag))
    return engine, variant, out

def run_factor(n, workers):
    pairs = pairs_for(n)
    tasks = [(e, v, c, pairs) for e in ("light", "adv")
             for v in VARIANTS for c in chunks(list(range(n)), workers)]
    raw = {}
    with Pool(workers, initializer=init_worker) as pool:
        for e, v, out in pool.imap_unordered(factor_task, tasks):
            raw.setdefault((e, v), {}).update({i: (h, a) for i, h, a in out})
    tols = {"talent+8": .25, "weak_goalie": .10, "elite_goalie": .10,
            "toxic": .10, "trap": .25, "rush": .25}
    res = {"mode": "factor", "n_per_cell": n, "seed": SEED, "cells": {},
           "baseline": {}, "checks": []}
    for e in ("light", "adv"):
        bh = [raw[(e, "baseline")][i][0] for i in range(n)]
        ba = [raw[(e, "baseline")][i][1] for i in range(n)]
        res["baseline"][e] = {"home": dist(bh), "away": dist(ba),
            "home_edge": round(st.mean(bh)-st.mean(ba), 3),
            "total_dist": dict(Counter(h+a for h, a in zip(bh, ba)))}
    for v in VARIANTS[1:]:
        cell = {}
        for e in ("light", "adv"):
            dh = [raw[(e, v)][i][0]-raw[(e, "baseline")][i][0] for i in range(n)]
            da = [raw[(e, v)][i][1]-raw[(e, "baseline")][i][1] for i in range(n)]
            cell[e] = {"d_home": dist(dh), "d_away": dist(da),
                       "se_home": round(st.pstdev(dh)/math.sqrt(n), 3),
                       "se_away": round(st.pstdev(da)/math.sqrt(n), 3),
                       "pct_d_home_pos": round(100*sum(x > 0 for x in dh)/n, 1)}
        gap_h = abs(cell["light"]["d_home"]["mean"]-cell["adv"]["d_home"]["mean"])
        gap_a = abs(cell["light"]["d_away"]["mean"]-cell["adv"]["d_away"]["mean"])
        cell["gap_home"], cell["gap_away"], cell["tol"] = round(gap_h,3), round(gap_a,3), tols[v]
        cell["pass"] = gap_h <= tols[v] and gap_a <= tols[v]
        res["cells"][v] = cell
        res["checks"].append(f"{v}: {'PASS' if cell['pass'] else 'FAIL'} "
            f"gap_h={gap_h:.3f} gap_a={gap_a:.3f} tol={tols[v]} "
            f"adv={cell['adv']['d_home']['mean']:+.3f}/{cell['adv']['d_away']['mean']:+.3f} "
            f"light={cell['light']['d_home']['mean']:+.3f}/{cell['light']['d_away']['mean']:+.3f}")
    return res

# ---- OT -----------------------------------------------------------------
def ot_task(task):
    engine, idxs, pairs = task
    out = []
    for i in idxs:
        hn, an = pairs[i]
        h, a = copy_fast(W["teams"][hn]), copy_fast(W["teams"][an])
        if engine == "adv":
            hs, ag, _ot, x = play("adv", h, a, SEED + 5000 + i)
            # A game that needed overtime was level after regulation.
            low = min(hs, ag)
            out.append((i, *((low, low) if x["ot"] else (hs, ag))))
        else:
            _hs, _ag, _ot, x = play("gamesim", h, a, SEED + 5000 + i)
            out.append((i, x["reg_h"], x["reg_a"]))
    return engine, out

def run_ot(n, workers):
    pairs = pairs_for(n)
    tasks = [(e, c, pairs) for e in ("adv", "gamesim")
             for c in chunks(list(range(n)), workers)]
    raw = {}
    with Pool(workers, initializer=init_worker) as pool:
        for e, out in pool.imap_unordered(ot_task, tasks):
            raw.setdefault(e, {}).update({i: (h, a) for i, h, a in out})
    res = {"mode": "ot", "n_per_engine": n, "seed": SEED, "engines": {}}
    for e in ("adv", "gamesim"):
        hs = [raw[e][i][0] for i in range(n)]; ag = [raw[e][i][1] for i in range(n)]
        ot = [h == a for h, a in zip(hs, ag)]
        res["engines"][e] = {
            "ot_rate": round(st.mean(ot), 4), "ot_n": sum(ot),
            "se_pp": round(100*math.sqrt(st.mean(ot)*(1-st.mean(ot))/n), 2),
            "gpg_team": dist([x for pair in zip(hs, ag) for x in pair]),
            "margin_abs_dist": dict(sorted(Counter(abs(h-a) for h, a in zip(hs, ag)).items())),
            "total_dist": dict(sorted(Counter(h+a for h, a in zip(hs, ag)).items())),
            "home_reg_win_pct": round(100*sum(h > a for h, a in zip(hs, ag))/n, 1),
            "shutout_team_pct": round(100*sum(x == 0 for x in hs+ag)/(2*n), 2)}
    both = sum(1 for i in range(n)
               if (raw["adv"][i][0] == raw["adv"][i][1]) ==
                  (raw["gamesim"][i][0] == raw["gamesim"][i][1]))
    gap = abs(res["engines"]["adv"]["ot_rate"]-res["engines"]["gamesim"]["ot_rate"])
    res["gap_pp"] = round(100*gap, 2)
    res["paired_ot_agree_pct"] = round(100*both/n, 1)
    res["pass"] = (gap <= .03 and
                   all(abs(res["engines"][e]["ot_rate"]-.22) <= .04
                       for e in res["engines"]))
    return res

# ---- slider -------------------------------------------------------------
def slider_task(task):
    rate, idxs, pairs = task
    out = []
    for i in idxs:
        hn, an = pairs[i]
        h, a = copy_fast(W["teams"][hn]), copy_fast(W["teams"][an])
        hs, ag, ot, x = play("gamesim", h, a, SEED + 9000 + i, rate=rate)
        out.append((i, hs, ag, bool(ot), x["sog"], x["ppg"], x["ppo"]))
    return rate, out

def run_slider(n, workers):
    rates = [0.70, 0.85, 1.00, 1.15, 1.30, 1.40]
    pairs = pairs_for(n)
    tasks = [(r, c, pairs) for r in rates
             for c in chunks(list(range(n)), workers)]
    raw = {}
    with Pool(workers, initializer=init_worker) as pool:
        for r, out in pool.imap_unordered(slider_task, tasks):
            raw.setdefault(r, {}).update({o[0]: o[1:] for o in out})
    res = {"mode": "slider", "n_per_rate": n, "seed": SEED, "rates": {}}
    for r in rates:
        rows = [raw[r][i] for i in range(n)]
        goals = [x for hs, ag, *_ in rows for x in (hs, ag)]
        ppg = sum(x[4] for x in rows); ppo = sum(x[5] for x in rows)
        res["rates"][str(r)] = {
            "gpg_team": dist(goals),
            "sog_team": round(sum(x[3] for x in rows)/(2*n), 2),
            "pp_pct": round(100*ppg/ppo, 1) if ppo else None,
            "ppo_team": round(ppo/(2*n), 2),
            "ot_rate": round(st.mean([x[2] for x in rows]), 4),
            "total_dist": dict(sorted(Counter(hs+ag for hs, ag, *_ in rows).items()))}
    gpgs = [res["rates"][str(r)]["gpg_team"]["mean"] for r in rates]
    res["monotonic"] = all(b >= a for a, b in zip(gpgs, gpgs[1:]))
    res["ratio_140_70"] = round(gpgs[-1]/gpgs[0], 3) if gpgs[0] else None
    from balance_validate import BANDS
    lo, hi = BANDS["team_goals_per_game"][0]
    res["pass_100_band"] = lo <= gpgs[2] <= hi
    return res

# ---- season -------------------------------------------------------------
GAMES = 84      # a club's season in the game

def season_task(s):
    init_worker(SEED + s * 101)
    from datetime import date
    from types import SimpleNamespace
    from game_manager import GameManager as GM
    teams, gui = W["teams"], W["gui"]
    gui._goalie_tracker = {}; gui._lightweight_stats_by_game = {}
    gui.current_date = date(2026, 10, 1)
    gui.news_log = []; gui.open_windows = {}
    _tr = SimpleNamespace()
    gui._record_manager = SimpleNamespace(
        player_trackers={}, get_or_create_tracker=lambda *a, **k: _tr,
        _check_for_records=lambda *a, **k: None,
        get_recent_records=lambda *a, **k: [])
    gui.game_manager = SimpleNamespace(record_manager=SimpleNamespace(
        player_trackers={}, get_or_create_tracker=lambda *a, **k: _tr,
        _check_for_records=lambda *a, **k: None,
        get_recent_records=lambda *a, **k: []))
    rng = random.Random(SEED + s * 7919)
    slots = list(range(len(teams))) * GAMES; rng.shuffle(slots)
    pairs = []
    for i in range(0, len(slots), 2):
        h, a = slots[i], slots[i+1]
        if h == a:  # swap away slots with an earlier pair (counts preserved)
            k = next((k for k in range(len(pairs) - 1, -1, -1)
                      if h not in pairs[k]), None)
            if k is None:
                continue  # nobody to swap with yet: drop this one game
            prev_h, prev_a = pairs[k]
            pairs[k] = (prev_h, a); a = prev_a
        pairs.append((h, a))
    pts = Counter(); wins = Counter(); goals = []; ots = 0
    ppg = ppo = 0; inj_samples = []
    for i, (hn, an) in enumerate(pairs):
        h, a = teams[hn], teams[an]
        random.seed(SEED + s * 1_000_000 + i)
        gui._strength_cache = {}
        with redirect_stdout(io.StringIO()):
            _w, _l, (hs, ag), ot = W["lw"](h, a)
            # Production form (2026-12-24 P0 fix): day loop passes Team
            # OBJECTS; league off-days pass None (teams_played or None)
            # and every team ticks. ~16 league off-days/season.
            gui._process_injury_recovery({h, a})
            gui._process_suspension_service({h, a})
            if i % GAMES == GAMES - 1:
                gui._process_injury_recovery(None)
                gui._process_suspension_service(None)
        goals += [hs, ag]; ots += bool(ot)
        if i % 64 == 0:
            inj_samples.append(sum(1 for t in teams for p in t.roster
                                   if getattr(p, "is_injured", False))
                               / len(teams))
        for ts in (getattr(gui, "_last_lightweight_team_stats", None) or {}).values():
            ppg += ts.get("power_play_goals", 0)
            ppo += ts.get("power_play_opportunities", 0)
        if hs > ag:
            pts[hn] += 2; wins[hn] += 1
            if ot: pts[an] += 1
        elif ag > hs:
            pts[an] += 2; wins[an] += 1
            if ot: pts[hn] += 1
        else:
            pts[hn] += 1; pts[an] += 1
    table = sorted((pts[i] for i in range(len(teams))), reverse=True)
    skaters = [p for t in teams for p in t.roster if not is_g(p)]
    leaders = sorted(((p.stats.goals + p.stats.assists, p.stats.goals)
                      for p in skaters), reverse=True)
    goalies = [p for t in teams for p in t.roster if is_g(p)
               and getattr(p.stats, "shots_against", 0) >= 500]
    sa = sum(p.stats.shots_against for p in goalies)
    tops = [st.mean(p.overall_rating() for p in
            sorted((x for x in t.roster if not is_g(x)),
                   key=lambda x: x.overall_rating(), reverse=True)[:15])
            for t in teams]
    return {"season": s, "games": len(pairs), "gpg_team": dist(goals),
            "top15_league_mean": round(st.mean(tops), 2),
            "ot_rate": round(ots/len(pairs), 4),
            "pp_pct": round(100*ppg/ppo, 1) if ppo else None,
            "sv_pct": round(sum(p.stats.saves for p in goalies)/sa, 4) if sa else None,
            "standings_pts_sorted": table,
            "first_pts": table[0], "last_pts": table[-1],
            "spread": table[0]-table[-1], "cutoff16_pts": table[15],
            "pts_sd": round(st.pstdev(table), 2),
            "art_ross": leaders[0][0], "leader_goals": leaders[0][1],
            "top5_pts": [x[0] for x in leaders[:5]],
            "total_player_pts": sum(x[0] for x in leaders),
            "total_goals": sum(goals),
            "leader_gp": max((getattr(p.stats, "games_played", 0)
                              for p in skaters), default=0),
            "pts_100plus": sum(1 for x in leaders if x[0] >= 100),
            "goals_50plus": sum(1 for x in leaders if x[1] >= 50),
            "injured_per_team": dist(inj_samples),
            "injured_per_team_final": round(
                sum(1 for t in teams for p in t.roster
                    if getattr(p, "is_injured", False)) / len(teams), 2),
            "top10_pts": [x[0] for x in leaders[:10]]}

def run_season(seasons, workers):
    with Pool(workers) as pool:
        rows = pool.map(season_task, list(range(seasons)))
    agg = {}
    for k in ("first_pts", "last_pts", "spread", "cutoff16_pts", "pts_sd",
              "art_ross", "leader_goals", "pts_100plus", "goals_50plus",
              "ot_rate", "pp_pct", "sv_pct"):
        agg[k] = dist([r[k] for r in rows if r[k] is not None])
    agg["gpg_team_mean"] = dist([r["gpg_team"]["mean"] for r in rows])
    return {"mode": "season", "seasons": seasons, "games_per_season": GAMES * 16,
            "seed": SEED, "agg": agg, "rows": rows}

# ---- leakage ------------------------------------------------------------
def run_leakage():
    init_worker(SEED)
    teams = W["teams"]; pool_p = [p for t in teams for p in t.roster]
    others = [p for p in pool_p if p not in teams[0].roster]
    from scouting_profiles import displayed_overall, team_scout
    from game_classes import to_100_scale
    from trade_engine import player_trade_value, scout_adjusted_value
    class Role: name = "HEAD_SCOUT"
    class Scout:
        def __init__(self, jpa):
            self.judging_player_ability = jpa*5
            self.id = f"measure-scout-{jpa}"; self.full_name = self.id
            self.role = Role()
    class Team:
        def __init__(self, jpa):
            self.roster = []; self.ahl_roster = []; self.prospects = []
            self.scouting_reports = {}; self.staff = [Scout(jpa)]
            self.team_name = f"MeasureJPA{jpa}"; self.analytics_philosophy = 30.0
            self.scout_buy_tips = {}; self.scout_sell_tips = {}
    true = {id(p): to_100_scale(p.overall_rating()) for p in others}
    out = {"mode": "leakage", "seed": SEED, "pool_n": len(pool_p),
           "others_n": len(others),
           "real_head_scout_jpa": dist([team_scout(t)[0] for t in teams]),
           "true_dist": dist(list(true.values())), "bands": {}}
    for band, jpa in (("1-5", 3), ("6-10", 8), ("11-15", 13), ("16-20", 18)):
        team = Team(jpa); rows = []
        for p in others:
            rows.append({"true": true[id(p)], "disp": displayed_overall(p, team),
                         "value": player_trade_value(p, perceiver_team=team),
                         "salary": float(getattr(getattr(p, "contract", None),
                                                  "salary", 0) or 0),
                         "age": float(getattr(p, "age", 27) or 27)})
        disp = [r["disp"] for r in rows]; tru = [r["true"] for r in rows]
        err = [d-t for d, t in zip(disp, tru)]
        sal = [r["salary"]/1e6 for r in rows]; age = [r["age"] for r in rows]
        val = [r["value"] for r in rows]
        paid = [r for r in rows if r["salary"] > 0]
        out["bands"][band] = {
            "jpa": jpa, "n": len(rows),
            "r_disp_true": corr(tru, disp), "err": dist(err),
            "mae": round(st.mean(abs(x) for x in err), 2),
            "partial_r_value_true_given_disp":
                corr(resid_multi(val, [disp]), resid_multi(tru, [disp])),
            "partial_r_value_true_given_disp_salary_age":
                corr(resid_multi(val, [disp, sal, age]),
                     resid_multi(tru, [disp, sal, age])),
            "partial_r_salary_true_given_disp_age":
                corr(resid_multi(sal, [disp, age]), resid_multi(tru, [disp, age])),
            "r_salary_true_raw": corr(tru, sal),
            "r_salary_disp_raw": corr(disp, sal),
            "salary_dist_m": dist(sal), "paid_n": len(paid),
            "partial_r_salary_true_paid_only":
                corr(resid_multi([r["salary"]/1e6 for r in paid],
                                 [[r["disp"] for r in paid], [r["age"] for r in paid]]),
                     resid_multi([r["true"] for r in paid],
                                 [[r["disp"] for r in paid], [r["age"] for r in paid]]))
                if len(paid) > 10 else None}
    return out

def failed_flags(res, path=""):
    """Every pass flag in the report that is off, by its path."""
    out = []
    for key, value in res.items() if isinstance(res, dict) else ():
        if isinstance(value, dict):
            out += failed_flags(value, f"{path}{key}.")
        elif value is False and (key.startswith("pass") or key == "monotonic"):
            out.append(path + str(key))
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["factor", "ot", "slider", "season", "leakage"])
    ap.add_argument("--n", type=int, default=384)
    ap.add_argument("--seasons", type=int, default=8)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    fn = {"factor": lambda: run_factor(a.n, a.workers),
          "ot": lambda: run_ot(a.n, a.workers),
          "slider": lambda: run_slider(a.n, a.workers),
          "season": lambda: run_season(a.seasons, a.workers),
          "leakage": run_leakage}[a.mode]
    res = fn()
    txt = json.dumps(res, indent=1, default=str)
    print(txt)
    if a.out:
        with open(a.out, "w") as f: f.write(txt)
    failed = failed_flags(res)
    for name in failed:
        print("FAILED", name)
    return 1 if failed else 0

if __name__ == "__main__":
    sys.exit(main())
