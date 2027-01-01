#!/usr/bin/env python3
"""qa_sim_truth.py -- Lane C SIM TRUTH audit (2026-12-24).

Paired cross-engine distributions + coherence: bulk (lightweight),
quick (AdvancedGameSim), watched (GameSim high_fidelity). Same league
seed / matchup pairs / game seeds across engines (nested subsets).
Plus a sequential bulk season (streaks/autocorrelation, goalie starts,
injury episodes/recurrence) and a discipline perturbation arm.

Checkpointed JSONL per game so a killed run keeps finished work.
Usage:
  python3 qa_sim_truth.py paired [--workers 2] [--out qa_output/sim_truth_paired.jsonl]
  python3 qa_sim_truth.py season [--out qa_output/sim_truth_season.json]
  python3 qa_sim_truth.py discipline [--workers 2] [--out ...jsonl]
  python3 qa_sim_truth.py analyze   (reads the three outputs, prints JSON)
"""
import argparse, io, json, math, os, random, statistics as st, sys, time
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from multiprocessing import Pool
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT); os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qa_balance_proof as Q

SEED = 20261224
TS_KEYS = ["shots_on_goal", "shot_attempts", "goals_for", "goals_against",
           "saves", "shots_against", "power_play_opportunities",
           "power_play_goals", "penalty_kill_opportunities",
           "penalty_kill_goals_against", "short_handed_goals",
           "power_play_shots", "penalty_kill_shots_against", "hits",
           "hits_against", "blocked_shots", "shots_blocked",
           "blocked_shots_by_team", "faceoffs_won", "faceoffs_lost",
           "expected_goals_for", "expected_goals_against",
           "grade_a_shots", "grade_b_shots", "grade_c_shots",
           "grade_a_goals", "grade_b_goals", "grade_c_goals"]


def setup_gui(gui):
    from datetime import date
    gui.current_date = date(2026, 10, 1)
    gui.news_log = []; gui.open_windows = {}
    gui._goalie_tracker = {}; gui._lightweight_stats_by_game = {}
    gui.user_team = None
    tr = SimpleNamespace()
    gui._record_manager = SimpleNamespace(
        player_trackers={}, get_or_create_tracker=lambda *a, **k: tr,
        _check_for_records=lambda *a, **k: None,
        get_recent_records=lambda *a, **k: [])
    gui.game_manager = SimpleNamespace(record_manager=gui._record_manager)
    return gui


def pos(p):
    return getattr(getattr(p, "primary_position", None), "name", "?")


def snap(team):
    return {p.id: (bool(getattr(p, "is_injured", False)),
                   getattr(p, "injury_type", None),
                   getattr(p, "games_remaining_injured", None))
            for p in team.roster}


def new_injuries(team, before):
    out = []
    for p in team.roster:
        was = before.get(p.id, (False, None, None))[0]
        if getattr(p, "is_injured", False) and not was:
            out.append({"id": p.id, "pos": pos(p),
                        "type": getattr(p, "injury_type", None),
                        "games": getattr(p, "games_remaining_injured", None),
                        "days": getattr(p, "injury_days", None)})
    return out


def player_rows(team, toi_map, game_stats=None, quick_stats=None):
    rows = []
    for p in team.roster:
        s = p.stats
        gs = (game_stats or {}).get(p.id, {}) if game_stats else {}
        qs = (quick_stats or {}).get(p.id, {}) if quick_stats else {}
        toi = toi_map.get(p.id, qs.get("toi", gs.get("time_on_ice", 0))) or 0
        if not (s.games_played or toi or qs or gs.get("g") or gs.get("a")):
            continue
        rows.append({
            "id": p.id, "pos": pos(p), "ovr": round(p.overall_rating(), 1),
            "disc": getattr(p, "discipline", None),
            "aggr": getattr(p, "aggressiveness", None),
            "toi": round(float(toi), 1),
            # quick (AdvGS) never flushes player.stats: its per-game
            # stats dict is the ledger, so read effective values there.
            "g": qs.get("goals", s.goals) if quick_stats else s.goals,
            "a": qs.get("assists", s.assists) if quick_stats else s.assists,
            # quick 'shots' is attempts; shots_on_goal is the SOG ledger
            "shots": (qs.get("shots_on_goal", 0)
                      if quick_stats else s.shots),
            "att": qs.get("shots") if quick_stats else None,
            "pim": (2 * (qs.get("penalties", 0) or 0)) if quick_stats
                   else s.penalties_in_minutes,
            "pen": qs.get("penalties", s.penalties) if quick_stats else s.penalties,
            "hits": qs.get("hits", s.hits) if quick_stats else s.hits,
            "blocks": (qs.get("blocked_shots", s.blocked_shots)
                       if quick_stats else s.blocked_shots),
            "ppg": (qs.get("power_play_goals", s.power_play_goals)
                    if quick_stats else s.power_play_goals),
            "ppa": s.power_play_assists,
            "pm": qs.get("plus_minus", s.plus_minus) if quick_stats else s.plus_minus,
            "gp": s.games_played, "fights": s.fights,
            "saves": qs.get("saves", s.saves) if quick_stats else s.saves,
            "sa": (qs.get("shots_against", s.shots_against)
                   if quick_stats else s.shots_against),
            "ga": (qs.get("goals_against", s.goals_against)
                   if quick_stats else s.goals_against),
            "w": s.wins, "l": s.losses,
            # per-game engine ledger (watched game_stats / quick stats)
            "gs_g": gs.get("g", qs.get("goals")), "gs_a": gs.get("a", qs.get("assists")),
            "gs_shots": gs.get("shots_on_goal", qs.get("shots")),
            "gs_hits": gs.get("hits", qs.get("hits")),
            "gs_blocks_by": gs.get("blocked_shots_by", qs.get("blocked_shots")),
            "gs_ppg": gs.get("power_play_goals", qs.get("power_play_goals")),
            "gs_pm": gs.get("plus_minus", qs.get("plus_minus")),
            "gs_fo_w": gs.get("faceoffs_won", qs.get("faceoffs_won")),
            "gs_fo_l": gs.get("faceoffs_lost", qs.get("faceoffs_lost")),
            "gs_pen": qs.get("penalties"),
            "gs_saves": gs.get("saves", qs.get("saves")),
            "gs_sa": gs.get("shots_against", qs.get("shots_against")),
            "gs_ga": gs.get("goals_against", qs.get("goals_against")),
        })
    return rows


def ts_subset(sim_ts, hname, aname):
    out = {}
    for name in (hname, aname):
        d = (sim_ts or {}).get(name, {}) or {}
        out[name] = {k: d.get(k) for k in TS_KEYS}
        out[name]["goals_by_period"] = d.get("goals_by_period")
        out[name]["goals_by_strength"] = d.get("goals_by_strength")
        out[name]["shootout_win"] = d.get("shootout_win")
    return out


def play_one(job):
    engine, idx, hn, an, disc = job
    teams, gui, lg = Q.W["teams"], Q.W["gui"], Q.W["lg"]
    h, a = Q.copy_fast(teams[hn]), Q.copy_fast(teams[an])
    if disc is not None:
        for t in (h, a):
            for p in t.roster:
                if not Q.is_g(p):
                    p.discipline = disc
    before_h, before_a = snap(h), snap(a)
    random.seed(SEED + 424242 + idx)
    rec = {"engine": engine, "idx": idx, "home": h.team_name,
           "away": a.team_name, "disc_arm": disc}
    t0 = time.time()
    try:
        with redirect_stdout(io.StringIO()):
            if engine == "bulk":
                gui._strength_cache = {}
                _w, _l, scores, ot = Q.W["lw"](h, a)
                _bts = ts_subset(gui._last_lightweight_team_stats,
                                 h.team_name, a.team_name)
                rec.update(score=list(scores), ot=bool(ot),
                           so=bool(any(v.get("shootout_win")
                                       for v in _bts.values())),
                           ts=_bts,
                           toi={str(k): v for k, v in
                                (getattr(gui, "_lw_toi_accum", {}) or {}).items()})
                rec["players"] = {h.team_name: player_rows(
                    h, {int(k): v for k, v in rec["toi"].items()}),
                    a.team_name: player_rows(
                        a, {int(k): v for k, v in rec["toi"].items()})}
                rec["goal_seq"] = None
            elif engine == "quick":
                from quick_sim import AdvancedGameSim
                sim = AdvancedGameSim(h, a, league=lg)
                _w, _l, scores, _ev, _nt = sim.run()
                ev_types = Counter(e.get("event") for e in sim.events
                                   if isinstance(e, dict))
                rec.update(
                    score=list(scores), period=getattr(sim, "period", None),
                    ot=bool(getattr(sim, "went_to_overtime", False)),
                    so=bool(getattr(sim, "went_to_shootout", False)),
                    ts=ts_subset(sim.team_stats, h.team_name, a.team_name),
                    ev_types=dict(ev_types),
                    goal_seq=[{"t": e.get("time"), "p": e.get("period"),
                               "team": e.get("team"),
                               "ev": e.get("event")}
                              for e in sim.events if isinstance(e, dict)
                              and e.get("event") in ("Goal", "Penalty",
                                                     "Shootout Goal")],
                    shots=[{"xg": s.get("xg"), "grade": s.get("grade"),
                            "outcome": s.get("outcome"),
                            "team": s.get("team"), "p": s.get("period"),
                            "t": s.get("time", s.get("clock"))}
                           for s in (getattr(sim, "_analytics_shots", []) or [])],
                    players={h.team_name: player_rows(
                        h, {}, quick_stats=sim.stats.get(h.team_name, {})),
                        a.team_name: player_rows(
                            a, {}, quick_stats=sim.stats.get(a.team_name, {}))})
            else:  # watched
                import simulation
                sim = simulation.GameSim(h, a, league=lg, high_fidelity=True)
                pbp = []
                sim.pbp_listeners.append(
                    lambda e: pbp.append(e) if isinstance(e, dict) else None)
                _w, _l, scores, _log, _nt = sim.run()
                toi = {int(k): float(v) for k, v in
                       (sim.player_toi_seconds or {}).items()}
                rec.update(
                    score=list(scores), period=sim.period,
                    ot=bool(getattr(sim, "went_to_overtime", sim.period > 3)),
                    so=bool(sim.went_to_shootout),
                    fights=sim.fights_called,
                    pen_called=sim.penalties_called,
                    pim_home=getattr(sim, "home_pim_called", None),
                    pim_away=getattr(sim, "away_pim_called", None),
                    ts=ts_subset(sim.team_stats, h.team_name, a.team_name),
                    toi={str(k): v for k, v in toi.items()},
                    pbp_types=dict(Counter(e.get("type") for e in pbp)),
                    goal_seq=[{"p": e.get("period"), "team": e.get("scoring_team"),
                               "en": bool(e.get("empty_net")),
                               "hs": e.get("home_score"), "as": e.get("away_score")}
                              for e in pbp if e.get("type") == "goal"],
                    pulls=[{"p": e.get("period"), "team": e.get("team"),
                            "hs": e.get("home_score"), "as": e.get("away_score")}
                           for e in pbp if e.get("type") == "goalie_pulled"],
                    fight_seq=[{"p": e.get("period"), "team": e.get("team")}
                               for e in pbp if e.get("type") == "fight"],
                    shots=[{"xg": s.get("xg"), "grade": s.get("grade"),
                            "outcome": s.get("outcome"), "team": s.get("team"),
                            "p": s.get("period"), "clock": s.get("clock"),
                            "loc": s.get("location")}
                           for s in (sim.shot_log or [])],
                    players={h.team_name: player_rows(h, toi, sim.game_stats),
                             a.team_name: player_rows(a, toi, sim.game_stats)})
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {e}"
    rec["injuries"] = {h.team_name: new_injuries(h, before_h),
                       a.team_name: new_injuries(a, before_a)}
    rec["secs"] = round(time.time() - t0, 2)
    rec["build"] = _build()
    return rec


def init_all(league_seed=SEED):
    Q.init_worker(league_seed)
    setup_gui(Q.W["gui"])


def _build():
    """The commit these games are played on; a record from another one is
    not resumed."""
    global _BUILD
    if _BUILD is None:
        import subprocess
        _BUILD = subprocess.run(
            ["git", "rev-parse", "HEAD"], text=True, capture_output=True,
            cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
    return _BUILD


_BUILD = None


def run_jobs(jobs, workers, out):
    done = set()
    if os.path.exists(out):
        for line in open(out):
            try:
                r = json.loads(line)
                if r.get("build") == _build():
                    done.add((r["engine"], r["idx"], r.get("disc_arm")))
            except Exception:
                pass
    todo = [j for j in jobs if (j[0], j[1], j[4]) not in done]
    print(f"jobs {len(jobs)} done {len(jobs)-len(todo)} todo {len(todo)}",
          flush=True)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "a") as f:
        if workers > 1 and len(todo) > 1:
            with Pool(workers, initializer=init_all) as pool:
                for rec in pool.imap_unordered(play_one, todo, chunksize=1):
                    f.write(json.dumps(rec) + "\n"); f.flush()
                    print(rec["engine"], rec["idx"], rec.get("score"),
                          rec.get("error", ""), rec["secs"], flush=True)
        else:
            init_all()
            for job in todo:
                rec = play_one(job)
                f.write(json.dumps(rec) + "\n"); f.flush()
                print(rec["engine"], rec["idx"], rec.get("score"),
                      rec.get("error", ""), rec["secs"], flush=True)


def paired_jobs():
    pairs = Q.pairs_for(256)
    jobs = []
    for i, (hn, an) in enumerate(pairs):
        jobs.append(("bulk", i, hn, an, None))
        if i < 128:
            jobs.append(("quick", i, hn, an, None))
        if i < 64:
            jobs.append(("watched", i, hn, an, None))
    return jobs


def discipline_jobs():
    pairs = Q.pairs_for(1120)[1000:]
    jobs = []
    for arm_i, disc in enumerate((20, 95)):
        for i, (hn, an) in enumerate(pairs[:128]):
            jobs.append(("bulk", 1000 + i, hn, an, disc))
        for i, (hn, an) in enumerate(pairs[:32]):
            jobs.append(("quick", 1000 + i, hn, an, disc))
        for i, (hn, an) in enumerate(pairs[:12]):
            jobs.append(("watched", 1000 + i, hn, an, disc))
    return jobs


def run_season(out):
    init_all(SEED + 555)
    teams, gui = Q.W["teams"], Q.W["gui"]
    rng = random.Random(SEED + 999)
    slots = list(range(len(teams))) * 82
    rng.shuffle(slots)
    pairs = []
    for i in range(0, len(slots), 2):
        h, a = slots[i], slots[i + 1]
        if h == a:
            ph, pa = pairs[-1]; pairs[-1] = (ph, a); a = pa
        pairs.append((h, a))
    team_games = Counter()
    seq = defaultdict(list)          # team -> [(gf, ga, pts, ot)]
    player_seq = defaultdict(list)   # pid -> points per GP
    player_meta = {}
    episodes = []                    # injury episodes
    open_ep = {}                     # pid -> episode dict
    goalie_starts = Counter()
    goalie_meta = {}
    disc_pim = {}
    inj_state = {p.id: bool(getattr(p, "is_injured", False))
                 for t in teams for p in t.roster}
    for t in teams:
        for p in t.roster:
            player_meta[p.id] = {"pos": pos(p), "disc": getattr(p, "discipline", None),
                                 "ovr": round(p.overall_rating(), 1),
                                 "team": t.team_name}
            if Q.is_g(p):
                goalie_meta[p.id] = {"ovr": round(p.overall_rating(), 1),
                                     "team": t.team_name}
    games = []
    for i, (hn, an) in enumerate(pairs):
        h, a = teams[hn], teams[an]
        pre = {p.id: (p.stats.goals + p.stats.assists, p.stats.games_played,
                      p.stats.penalties_in_minutes)
               for t in (h, a) for p in t.roster}
        random.seed(SEED + 777000 + i)
        gui._strength_cache = {}
        with redirect_stdout(io.StringIO()):
            _w, _l, (hs, ag), ot = Q.W["lw"](h, a)
            gui._process_injury_recovery({h, a})
            gui._process_suspension_service({h, a})
            if i % 82 == 81:
                gui._process_injury_recovery(None)
                gui._process_suspension_service(None)
        team_games[hn] += 1; team_games[an] += 1
        seq[h.team_name].append((hs, ag, 2 if hs > ag else 1 if ot else 0, bool(ot)))
        seq[a.team_name].append((ag, hs, 2 if ag > hs else 1 if ot else 0, bool(ot)))
        ts = gui._last_lightweight_team_stats or {}
        games.append({"i": i, "home": h.team_name, "away": a.team_name,
                      "score": [hs, ag], "ot": bool(ot),
                      "ts": {k: {kk: v.get(kk) for kk in
                                 ("shots_on_goal", "power_play_opportunities",
                                  "power_play_goals", "hits")}
                             for k, v in ts.items()}})
        for t in (h, a):
            for p in t.roster:
                pts0, gp0, pim0 = pre[p.id]
                if p.stats.games_played > gp0:
                    if Q.is_g(p):
                        goalie_starts[p.id] += 1
                    else:
                        player_seq[p.id].append(
                            p.stats.goals + p.stats.assists - pts0)
                d = disc_pim.setdefault(p.id, [0, 0])
                d[0] += p.stats.penalties_in_minutes - pim0
                d[1] += p.stats.games_played - gp0
                now_inj = bool(getattr(p, "is_injured", False))
                if now_inj and not inj_state.get(p.id):
                    ep = {"id": p.id, "team": t.team_name, "pos": pos(p),
                          "type": getattr(p, "injury_type", None),
                          "games": getattr(p, "games_remaining_injured", None),
                          "start_team_game": team_games[hn if t is h else an],
                          "return_team_game": None}
                    episodes.append(ep); open_ep[p.id] = ep
                elif not now_inj and inj_state.get(p.id) and p.id in open_ep:
                    open_ep[p.id]["return_team_game"] = \
                        team_games[hn if t is h else an]
                    del open_ep[p.id]
                inj_state[p.id] = now_inj
        if i % 164 == 0:
            print("season", i, flush=True)
    final = {}
    for t in teams:
        final[t.team_name] = [
            {"id": p.id, "pos": pos(p), "ovr": round(p.overall_rating(), 1),
             "disc": getattr(p, "discipline", None),
             "gp": p.stats.games_played, "g": p.stats.goals,
             "a": p.stats.assists, "shots": p.stats.shots,
             "pim": p.stats.penalties_in_minutes, "hits": p.stats.hits,
             "blocks": p.stats.blocked_shots, "ppg": p.stats.power_play_goals,
             "saves": p.stats.saves, "sa": p.stats.shots_against,
             "ga": p.stats.goals_against, "w": p.stats.wins,
             "l": p.stats.losses, "fights": p.stats.fights}
            for p in t.roster]
    payload = {"games": games, "seq": {k: v for k, v in seq.items()},
               "player_seq": {str(k): v for k, v in player_seq.items()},
               "player_meta": {str(k): v for k, v in player_meta.items()},
               "episodes": episodes, "goalie_starts": dict(goalie_starts),
               "goalie_meta": {str(k): v for k, v in goalie_meta.items()},
               "final": final}
    with open(out, "w") as f:
        json.dump(payload, f)
    print("season done", len(games), "episodes", len(episodes), flush=True)


# ---------------- analyze ----------------
def dist(vals):
    v = sorted(x for x in vals if x is not None)
    if not v:
        return {"n": 0}
    q = lambda p: v[min(len(v) - 1, int(p * len(v)))]
    return {"n": len(v), "mean": round(st.mean(v), 3),
            "sd": round(st.pstdev(v), 3) if len(v) > 1 else 0,
            "p10": q(.1), "p50": q(.5), "p90": q(.9),
            "min": v[0], "max": v[-1]}


def corr(xs, ys):
    pairs = [(x, y) for x, y in zip(xs, ys) if x is not None and y is not None]
    if len(pairs) < 3:
        return None
    xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
    mx, my = st.mean(xs), st.mean(ys)
    den = math.sqrt(sum((x - mx) ** 2 for x in xs) *
                    sum((y - my) ** 2 for y in ys))
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den, 3) \
        if den else None


def load_jsonl(path):
    if not os.path.exists(path):
        return []
    return [json.loads(l) for l in open(path) if l.strip()]


def analyze():
    records = {
        name: load_jsonl(os.environ.get(var, f"qa_output/{path}"))
        for name, var, path in (
            ("paired", "SIM_TRUTH_PAIRED", "sim_truth_paired.jsonl"),
            ("disc", "SIM_TRUTH_DISC", "sim_truth_discipline.jsonl"))}
    played = [r for rows in records.values() for r in rows]
    broken = [r for r in played if r.get("error")]
    print(f"{len(played)} games, {len(broken)} ended in an error")
    for r in broken[:5]:
        print(" ", r["engine"], r["idx"], r["error"])
    if len(broken) > max(2, 0.01 * len(played)):
        raise SystemExit("Too many games failed to trust the rest.")
    paired = [r for r in records["paired"]
              if not r.get("error") and r.get("disc_arm") is None]
    disc = [r for r in records["disc"] if not r.get("error")]
    out = {}
    for eng in ("bulk", "quick", "watched"):
        rs = [r for r in paired if r["engine"] == eng]
        if not rs:
            continue
        goals = [g for r in rs for g in r["score"]]
        # OT/SO from engine flags (quick period>3 was always true
        # pre-fix; baseline quick OT is therefore unrecoverable from
        # the ot field and was re-derived from goal_seq periods).
        sog, ppg, ppo, pkga, pko, hits, fo, blk = [], [], [], [], [], [], [], []
        sv_num = sv_den = 0
        coh = Counter(); coh_n = Counter()
        toi_f, toi_d, toi_g = [], [], []
        line_toi = defaultdict(list)
        pen_pim, pen_cnt = [], []
        inj = []
        for r in rs:
            for side, name in enumerate((r["home"], r["away"])):
                opp = r["away"] if side == 0 else r["home"]
                ts, ots = r["ts"][name], r["ts"][opp]
                if ts.get("shots_on_goal"):
                    sog.append(ts["shots_on_goal"])
                elif eng == "quick":
                    sog.append(sum(x["shots"] for x in r["players"][name]
                                   if x["pos"] != "GOALIE"))
                ppg.append(ts.get("power_play_goals") or 0)
                ppo.append(ts.get("power_play_opportunities") or 0)
                pkga.append(ts.get("penalty_kill_goals_against") or 0)
                pko.append(ts.get("penalty_kill_opportunities") or 0)
                if ts.get("hits"):
                    hits.append(ts["hits"])
                elif eng == "quick":
                    hits.append(sum(x["hits"] for x in r["players"][name]
                                    if x["pos"] != "GOALIE"))
                if ts.get("faceoffs_won") is not None:
                    fo.append((ts["faceoffs_won"] or 0) +
                              (ts["faceoffs_lost"] or 0))
                rows = r["players"][name]
                sk = [x for x in rows if x["pos"] != "GOALIE"]
                gl = [x for x in rows if x["pos"] == "GOALIE"]
                # coherence checks (team-game level)
                def chk(key, cond):
                    coh_n[key] += 1
                    coh[key] += bool(cond)
                chk("ppg_eq_opp_pkga",
                    (ts.get("power_play_goals") or 0) ==
                    (ots.get("penalty_kill_goals_against") or 0))
                chk("ppo_eq_opp_pko",
                    (ts.get("power_play_opportunities") or 0) ==
                    (ots.get("penalty_kill_opportunities") or 0))
                chk("gbp_sum_eq_score",
                    sum((ts.get("goals_by_period") or {}).values())
                    == r["score"][side])
                _gbs = sum((ts.get("goals_by_strength") or {}).values())
                chk("gbs_sum_eq_counted_goals",
                    _gbs == r["score"][side] - (1 if (
                        r.get("so") and r["score"][side]
                        > r["score"][1 - side]) else 0))
                if ts.get("faceoffs_won") is not None:
                    chk("fo_mirror",
                        ts["faceoffs_won"] == (ots.get("faceoffs_lost") or 0)
                        and ts["faceoffs_lost"]
                        == (ots.get("faceoffs_won") or 0))
                _blk = ts.get("blocked_shots_by_team")
                if _blk is not None:
                    chk("player_blocks_eq_team_blocks",
                        sum(x["blocks"] for x in sk) == _blk)
                if ts.get("goals_for") is not None:
                    chk("ts_gf_eq_score", ts["goals_for"] == r["score"][side])
                if ts.get("goals_against") is not None:
                    chk("ts_ga_eq_opp_score",
                        ts["goals_against"] == r["score"][1 - side])
                if ts.get("shots_on_goal"):
                    chk("player_shots_eq_team_sog",
                        sum(x["shots"] for x in sk) == ts["shots_on_goal"])
                    # EN goals: shot on goal, no goalie to charge
                    chk("opp_goalie_sa_eq_sog_minus_en",
                        sum((x["gs_sa"] if x.get("gs_sa") is not None
                             else x["sa"]) or 0
                            for x in r["players"][opp]
                            if x["pos"] == "GOALIE")
                        == ts["shots_on_goal"]
                        - (ts.get("goals_by_strength") or {}).get("en", 0))
                chk("player_goals_eq_score",
                    sum(x["g"] for x in sk) == r["score"][side] or
                    (r.get("so") and sum(x["g"] for x in sk) ==
                     r["score"][side] - (1 if r["score"][side] >
                                         r["score"][1 - side] else 0)))
                chk("player_ppg_eq_team_ppg",
                    sum(x["ppg"] for x in sk) ==
                    (ts.get("power_play_goals") or 0))
                if ts.get("hits"):
                    chk("player_hits_eq_team_hits",
                        sum(x["hits"] for x in sk) == ts["hits"])
                blk_team = ts.get("blocked_shots_by_team")
                if blk_team:
                    chk("player_blocks_eq_team_blocks_by",
                        sum(x["blocks"] for x in sk) == blk_team)
                gsa = sum(x["sa"] for x in gl)
                gsv = sum(x["saves"] for x in gl)
                gga = sum(x["ga"] for x in gl)
                if eng == "quick" and not gsa:
                    gga = r["score"][1 - side] - (1 if r.get("so") and
                          r["score"][1 - side] > r["score"][side] else 0)
                    gsa = gsv + gga
                sv_num += gsv; sv_den += gsa
                chk("goalie_saves_plus_ga_eq_sa", gsv + gga == gsa)
                pen_pim.append(sum(x["pim"] for x in rows))
                pen_cnt.append(sum(x["pen"] for x in rows))
                # TOI by position rank
                fs = sorted((x for x in sk if x["toi"] > 0),
                            key=lambda x: -x["toi"])
                fwd = [x for x in fs if x["pos"] in
                       ("CENTER", "LEFT_WING", "RIGHT_WING")]
                dfn = [x for x in fs if x["pos"] not in
                       ("CENTER", "LEFT_WING", "RIGHT_WING")]
                toi_f += [x["toi"] / 60 for x in fwd]
                toi_d += [x["toi"] / 60 for x in dfn]
                toi_g += [x["toi"] / 60 for x in gl if x["toi"] > 0]
                for li in range(4):
                    line_toi[f"F{li+1}"].append(
                        st.mean([x["toi"] / 60 for x in fwd[li*3:li*3+3]])
                        if len(fwd) >= li * 3 + 3 else None)
                for li in range(3):
                    line_toi[f"D{li+1}"].append(
                        st.mean([x["toi"] / 60 for x in dfn[li*2:li*2+2]])
                        if len(dfn) >= li * 2 + 2 else None)
            inj += [e for v in r["injuries"].values() for e in v]
        # goal sequence derived: comeback / EN / next-goal
        seq_stats = {}
        if eng in ("quick", "watched"):
            nxt_same = nxt_n = 0
            after2 = Counter(); after2_n = Counter()
            en_goals = 0
            for r in rs:
                gs = [g for g in (r.get("goal_seq") or [])
                      if g.get("ev", "Goal") == "Goal" or "hs" in g]
                teams_seq = [g["team"] for g in gs]
                for x, y in zip(teams_seq, teams_seq[1:]):
                    nxt_n += 1; nxt_same += x == y
                en_goals += sum(
                    (r["ts"][n].get("goals_by_strength") or {}).get("en", 0)
                    for n in (r["home"], r["away"]))
                # score after 2 from goal sequence (period <= 2)
                h2 = sum(1 for g in gs if g["team"] == r["home"]
                         and (g.get("p") or 9) <= 2)
                a2 = sum(1 for g in gs if g["team"] == r["away"]
                         and (g.get("p") or 9) <= 2)
                for diff, gf, ga in ((h2 - a2, r["score"][0], r["score"][1]),
                                     (a2 - h2, r["score"][1], r["score"][0])):
                    if diff < 0:
                        key = f"trail{abs(diff)}_after2"
                        after2_n[key] += 1
                        after2[key + "_win"] += gf > ga
                        after2[key + "_pts"] += gf > ga or r.get("ot")
            seq_stats = {"next_goal_same_team": [nxt_same, nxt_n],
                         "en_goals_per_game": round(en_goals / len(rs), 3),
                         "comeback": {k: [after2[k + "_win"], after2[k + "_pts"],
                                          after2_n[k]]
                                      for k in after2_n}}
        else:
            after2 = Counter(); after2_n = Counter()
            for r in rs:
                bp_h = (r["ts"][r["home"]].get("goals_by_period") or {})
                bp_a = (r["ts"][r["away"]].get("goals_by_period") or {})
                h2 = sum(bp_h.get(str(p), 0) for p in (1, 2))
                a2 = sum(bp_a.get(str(p), 0) for p in (1, 2))
                for diff, gf, ga in ((h2 - a2, r["score"][0], r["score"][1]),
                                     (a2 - h2, r["score"][1], r["score"][0])):
                    if diff < 0:
                        key = f"trail{abs(diff)}_after2"
                        after2_n[key] += 1
                        after2[key + "_win"] += gf > ga
                        after2[key + "_pts"] += gf > ga or r.get("ot")
            seq_stats = {"comeback": {k: [after2[k + "_win"], after2[k + "_pts"],
                                          after2_n[k]] for k in after2_n},
                         "en_strength_total": sum(
                             (r["ts"][n].get("goals_by_strength") or {}).get("en", 0)
                             for r in rs for n in (r["home"], r["away"])),
                         "pk_strength_total": sum(
                             (r["ts"][n].get("goals_by_strength") or {}).get("pk", 0)
                             for r in rs for n in (r["home"], r["away"]))}
        # xG calibration
        xg_buckets = {}
        shots = [s for r in rs for s in (r.get("shots") or [])]
        if shots:
            edges = [0, .02, .05, .10, .20, .35, 1.01]
            for lo, hi in zip(edges, edges[1:]):
                b = [s for s in shots if s.get("xg") is not None
                     and lo <= s["xg"] < hi]
                if b:
                    xg_buckets[f"{lo}-{hi}"] = {
                        "n": len(b), "mean_xg": round(st.mean(
                            [s["xg"] for s in b]), 4),
                        "goal_rate": round(st.mean(
                            [s.get("outcome") == "goal" for s in b]), 4),
                        "outcomes": dict(Counter(s.get("outcome") for s in b))}
            by_grade = {}
            for gr in ("A", "B", "C"):
                b = [s for s in shots if s.get("grade") == gr]
                if b:
                    by_grade[gr] = {"n": len(b), "mean_xg": round(st.mean(
                        [s["xg"] for s in b if s.get("xg") is not None]), 4),
                        "goal_rate": round(st.mean(
                            [s.get("outcome") == "goal" for s in b]), 4)}
            xg_buckets["by_grade"] = by_grade
            xg_buckets["xg_per_team_game"] = round(
                sum(s["xg"] or 0 for s in shots) / (2 * len(rs)), 3)
            xg_buckets["shots_logged_per_team_game"] = round(
                len(shots) / (2 * len(rs)), 2)
        out[eng] = {
            "n_games": len(rs), "gpg_team": dist(goals),
            "total_dist": dict(sorted(Counter(
                r["score"][0] + r["score"][1] for r in rs).items())),
            "margin_dist": dict(sorted(Counter(
                abs(r["score"][0] - r["score"][1]) for r in rs).items())),
            "home_gpg": round(st.mean([r["score"][0] for r in rs]), 3),
            "away_gpg": round(st.mean([r["score"][1] for r in rs]), 3),
            "ot_rate": round(st.mean([bool(r.get("ot")) for r in rs]), 4),
            "so_rate": round(st.mean([bool(r.get("so")) for r in rs]), 4),
            "sog_team": dist(sog), "pp_pct": round(
                100 * sum(ppg) / sum(ppo), 2) if sum(ppo) else None,
            "ppo_team": dist(ppo), "pk_pct": round(
                100 * (1 - sum(pkga) / sum(pko)), 2) if sum(pko) else None,
            "sv_pct": round(sv_num / sv_den, 4) if sv_den else None,
            "hits_team": dist(hits), "faceoffs_game": dist(fo),
            "pim_team": dist(pen_pim), "pen_cnt_team": dist(pen_cnt),
            "coherence": {k: [coh[k], coh_n[k]] for k in sorted(coh_n)},
            "toi_f": dist(toi_f), "toi_d": dist(toi_d), "toi_g": dist(toi_g),
            "line_toi": {k: dist(v) for k, v in sorted(line_toi.items())},
            "injuries_per_team_game": round(len(inj) / (2 * len(rs)), 3),
            "injury_types": dict(Counter(e["type"] for e in inj).most_common()),
            "injury_games": dist([e["games"] for e in inj
                                  if isinstance(e.get("games"), (int, float))]),
            "fights_per_game": round(st.mean(
                [r.get("fights", 0) or 0 for r in rs]), 3)
                if eng == "watched" else None,
            "seq": seq_stats, "xg": xg_buckets,
        }
        # discipline observational: player PIM vs discipline (pooled rows)
        rows = [x for r in rs for v in r["players"].values() for x in v
                if x["pos"] != "GOALIE" and x["toi"] > 0]
        out[eng]["disc_corr_pim"] = corr([x["disc"] for x in rows],
                                         [x["pim"] for x in rows])
        out[eng]["disc_corr_pen"] = corr(
            [x["disc"] for x in rows],
            [(x["gs_pen"] if x.get("gs_pen") is not None else x["pen"])
             for x in rows])
        by_disc = defaultdict(list)
        for x in rows:
            if x["disc"] is not None:
                by_disc[min(90, int(x["disc"]) // 10 * 10)].append(x["pim"])
        out[eng]["pim_by_disc_decile"] = {
            str(k): [len(v), round(st.mean(v), 3)]
            for k, v in sorted(by_disc.items())}
    # discipline arms
    arms = {}
    for eng in ("bulk", "quick", "watched"):
        arms[eng] = {}
        for darm in (20, 95):
            rs = [r for r in disc if r["engine"] == eng
                  and r.get("disc_arm") == darm]
            if rs:
                arms[eng][str(darm)] = {
                    "n": len(rs),
                    "ppo_team": round(st.mean([
                        r["ts"][n].get("power_play_opportunities") or 0
                        for r in rs for n in (r["home"], r["away"])]), 3),
                    "pim_team": round(st.mean([
                        sum(x["pim"] for x in r["players"][n])
                        for r in rs for n in (r["home"], r["away"])]), 3),
                    "gpg_team": round(st.mean(
                        [g for r in rs for g in r["score"]]), 3)}
    out["discipline_arms"] = arms
    # season
    _season_path = os.environ.get("SIM_TRUTH_SEASON",
                                  "qa_output/sim_truth_season.json")
    if os.path.exists(_season_path):
        S = json.load(open(_season_path))
        # autocorrelation: team GF/GA/pts demeaned by team, lag1 pooled
        def lag1(series_list):
            xs, ys = [], []
            for s in series_list:
                if len(s) < 10:
                    continue
                m = st.mean(s)
                xs += [x - m for x in s[:-1]]
                ys += [y - m for y in s[1:]]
            return {"n_pairs": len(xs), "r": corr(xs, ys)}
        seq = S["seq"]
        out["season"] = {
            "n_games": len(S["games"]),
            "gpg_team": dist([g for gm in S["games"] for g in gm["score"]]),
            "ot_rate": round(st.mean([gm["ot"] for gm in S["games"]]), 4),
            "lag1_gf": lag1([[x[0] for x in v] for v in seq.values()]),
            "lag1_ga": lag1([[x[1] for x in v] for v in seq.values()]),
            "lag1_pts": lag1([[x[2] for x in v] for v in seq.values()]),
            "lag1_player_pts": lag1(
                [v for v in S["player_seq"].values() if len(v) >= 40]),
            "win_streaks": _streak_dist(seq),
            "episodes": len(S["episodes"]),
            "episodes_per_team_season": round(len(S["episodes"]) / 32, 2),
            "episode_types": dict(Counter(
                e["type"] for e in S["episodes"]).most_common()),
            "episode_games": dist([e["games"] for e in S["episodes"]
                                   if isinstance(e.get("games"), (int, float))]),
            "episode_pos": dict(Counter(e["pos"] for e in S["episodes"])),
            "repeat_episode_players": _repeat_eps(S["episodes"]),
            "goalie_starts": _goalie_starts(S),
            "disc_corr_season_pim_per_gp": _season_disc(S),
        }
    print(json.dumps(out, indent=1))
    with open("qa_output/sim_truth_analysis.json", "w") as f:
        json.dump(out, f, indent=1)


def _streak_dist(seq):
    distc = Counter()
    for v in seq.values():
        run = 0
        for x in v:
            if x[2] == 2:
                run += 1
            elif run:
                distc[run] += 1; run = 0
        if run:
            distc[run] += 1
    return dict(sorted(distc.items()))


def _repeat_eps(eps):
    by = defaultdict(list)
    for e in eps:
        by[e["id"]].append(e)
    reps = [v for v in by.values() if len(v) > 1]
    same_type = sum(1 for v in reps
                    if len({e["type"] for e in v}) < len(v))
    gaps = []
    for v in reps:
        v = sorted(v, key=lambda e: e["start_team_game"])
        for x, y in zip(v, v[1:]):
            if x.get("return_team_game"):
                gaps.append(y["start_team_game"] - x["return_team_game"])
    return {"players_with_2plus": len(reps), "players_total": len(by),
            "same_type_repeat_players": same_type,
            "gap_return_to_next": dist(gaps),
            "episode_count_dist": dict(sorted(Counter(
                len(v) for v in by.values()).items()))}


def _goalie_starts(S):
    starts = {int(k): v for k, v in S["goalie_starts"].items()}
    meta = {int(k): v for k, v in S["goalie_meta"].items()}
    by_team = defaultdict(list)
    for gid, m in meta.items():
        by_team[m["team"]].append((m["ovr"], starts.get(gid, 0)))
    top_share, n_goalies_used = [], []
    for team, gs in by_team.items():
        tot = sum(s for _, s in gs)
        if tot:
            top_share.append(max(s for _, s in gs) / tot)
            n_goalies_used.append(sum(1 for _, s in gs if s > 0))
    all_starts = sorted(starts.values(), reverse=True)
    return {"top_goalie_share": dist(top_share),
            "goalies_used_per_team": dist(n_goalies_used),
            "max_starts": all_starts[:5],
            "goalies_50plus_starts": sum(1 for s in all_starts if s >= 50),
            "goalies_30plus_starts": sum(1 for s in all_starts if s >= 30)}


def _season_disc(S):
    xs, ys = [], []
    for rows in S["final"].values():
        for x in rows:
            if x["pos"] != "GOALIE" and x["gp"] >= 20 and x["disc"] is not None:
                xs.append(x["disc"]); ys.append(x["pim"] / x["gp"])
    return {"n": len(xs), "r": corr(xs, ys)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["paired", "season", "discipline",
                                     "analyze", "smoke", "regress"])
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    if args.mode == "paired":
        run_jobs(paired_jobs(), args.workers,
                 args.out or "qa_output/sim_truth_paired.jsonl")
    elif args.mode == "discipline":
        run_jobs(discipline_jobs(), args.workers,
                 args.out or "qa_output/sim_truth_discipline.jsonl")
    elif args.mode == "season":
        run_season(args.out or "qa_output/sim_truth_season.json")
    elif args.mode == "regress":
        pairs = Q.pairs_for(128)
        jobs = []
        for i, (hn, an) in enumerate(pairs):
            jobs.append(("bulk", i, hn, an, None))
            if i < 64:
                jobs.append(("quick", i, hn, an, None))
            if i < 32:
                jobs.append(("watched", i, hn, an, None))
        # discipline arms, smaller
        dpairs = Q.pairs_for(1120)[1000:]
        for arm_i, disc in enumerate((20, 95)):
            for i, (hn, an) in enumerate(dpairs[:64]):
                jobs.append(("bulk", 1000 + i, hn, an, disc))
            for i, (hn, an) in enumerate(dpairs[:24]):
                jobs.append(("quick", 1000 + i, hn, an, disc))
            for i, (hn, an) in enumerate(dpairs[:12]):
                jobs.append(("watched", 1000 + i, hn, an, disc))
        run_jobs(jobs, args.workers,
                 args.out or "qa_output/sim_truth_regress.jsonl")
    elif args.mode == "smoke":
        run_jobs([("bulk", 0, 0, 1, None), ("quick", 0, 0, 1, None),
                  ("watched", 0, 0, 1, None)], 1,
                 args.out or "/tmp/sim_truth_smoke.jsonl")
    else:
        analyze()


if __name__ == "__main__":
    main()
