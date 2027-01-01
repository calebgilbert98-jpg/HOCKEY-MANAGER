"""Paired-seed distribution harness, Prompt2 lane B.

Loads spatial_hockey_engine+positional_rules from a given dir in isolation
(no tactics.py -> default systems both sides, identical conditions before/
after). Stub teams identical to tests/test_beta17_spatial.py harness
(F 82/80/78/76, D 80/78/76, G 85).
Usage: harness.py <engine_dir> <out.json> [n] [conditions...]
Conditions: base fc16 fc05 trap swarm212 (home lever vs same-seed base)
"""
import importlib.util, json, math, os, statistics, sys
from multiprocessing import Pool

def load_engine(engine_dir):
    for name in ("positional_rules", "spatial_hockey_engine"):
        path = os.path.join(engine_dir, name + ".py")
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules["spatial_hockey_engine"]

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from game_classes import Player, PlayerPosition

_POS = {"C": PlayerPosition.CENTER, "LW": PlayerPosition.LEFT_WING,
        "RW": PlayerPosition.RIGHT_WING, "LD": PlayerPosition.LEFT_DEFENSE,
        "RD": PlayerPosition.RIGHT_DEFENSE, "G": PlayerPosition.GOALIE}


def P(i, pos, ovr=78):
    """A real player whose skills all sit at ``ovr``."""
    p = Player(first_name="P", last_name=str(i), primary_position=_POS[pos],
               age=26)
    p.id = i
    p.jersey_number = i % 90 + 1
    for a in p._ovr_attributes():
        setattr(p, a, ovr)
    p.discipline = ovr
    return p


class T:
    def __init__(self, name, base):
        self.team_name = name; self.roster = []; self.lineup = {}
        self.tactics = {}
        i = base
        for ln in range(1, 5):
            for role in ("LW", "C", "RW"):
                p = P(i, role, 84 - ln * 2); i += 1; self.roster.append(p)
                self.lineup[f"F{ln}_{role}"] = p
        for ln in range(1, 4):
            for role, key in (("LD", f"D{ln}_L"), ("RD", f"D{ln}_R")):
                p = P(i, role, 82 - ln * 2); i += 1; self.roster.append(p)
                self.lineup[key] = p
        g = P(i, "G", 85); self.roster.append(g); self.lineup["G1"] = g

CONDITIONS = {
    "base": {},
    "fc16": {"forecheck": 1.6},
    "fc05": {"forecheck": 0.5},
    "trap": {"systems": {"neutral_zone": "nz_trap_131"}},
    "swarm212": {"systems": {"forecheck": "forecheck_212_swarm"}},
}

def run_one(args):
    engine_dir, seed, cond = args
    eng = load_engine(engine_dir)
    kw = {}
    c = CONDITIONS[cond]
    if "systems" in c:
        kw["home_systems"] = c["systems"]
    sim = eng.SpatialHockeySim(T("Home", 0), T("Away", 100), seed=seed,
                               record_stats=False, **kw)
    if "forecheck" in c:
        sim.set_forecheck("home", c["forecheck"])
    # width sampling: step manually, sample skater y-span/|y| every 1 game-s
    sim._headless = True
    spans, absy, hulls = [], [], []
    steps = 0
    real_step = sim.step

    def step(dt):
        nonlocal steps
        real_step(dt)
        steps += 1
        if steps % 10 == 0:
            men = [a for a in sim.agents if a.on_ice and a.role != "G"]
            if len(men) >= 6:
                ys = [a.y for a in men]; xs = [a.x for a in men]
                spans.append(max(ys) - min(ys))
                absy.append(sum(abs(y) for y in ys) / len(ys))
                hulls.append((max(xs) - min(xs)) * (max(ys) - min(ys)))
    sim.step = step
    sim.run_game()
    went_ot = sim.period >= 4
    r = sim.result()
    ts = sim.team_stats
    att = sum(g["shot_attempts"] for g in sim.game_stats.values())
    missed = sum(g["missed_shots"] for g in sim.game_stats.values())
    blocked = sum(g["blocked_shots_by"] for g in sim.game_stats.values())
    fo = ts["Home"]["faceoff_wins"] + ts["Home"]["faceoff_losses"]
    pp_opp = ts["Home"]["power_play_opportunities"] + ts["Away"]["power_play_opportunities"]
    pp_g = ts["Home"]["power_play_goals"] + ts["Away"]["power_play_goals"]
    pens = sum(g["penalties"] for g in sim.game_stats.values())
    hits = sum(g["hits"] for g in sim.game_stats.values())
    shots_tot = sim.shots["home"] + sim.shots["away"]
    saves_tot = sim.saves["home"] + sim.saves["away"]
    goals_tot = sim.home_score + sim.away_score  # incl SO +1
    # A shootout win counts one goal nobody scored in play.
    reg_goals = goals_tot - (1 if getattr(sim, "_so_winner", None) else 0)
    ent = sim.entries["home"] + sim.entries["away"]
    cent = sim.controlled_entries["home"] + sim.controlled_entries["away"]
    return {
        "seed": seed, "cond": cond,
        "goals_team": reg_goals / 2, "home_goals": sim.home_score,
        "away_goals": sim.away_score,
        "shots_team": shots_tot / 2, "home_shots": sim.shots["home"],
        "away_shots": sim.shots["away"],
        "attempts_team": att / 2, "missed_team": missed / 2,
        "blocked_team": blocked / 2,
        "sv_pct": saves_tot / shots_tot if shots_tot else 0,
        "xg_team": (sim.xg_for["home"] + sim.xg_for["away"]) / 2,
        "home_xg": sim.xg_for["home"], "away_xg": sim.xg_for["away"],
        "nz_pct": r["zone_time"]["neutral"] * 100,
        "home_end_pct": r["zone_time"]["home"] * 100,
        "entries_team": ent / 2, "controlled_team": cent / 2,
        "dump_team": (ent - cent) / 2,
        "controlled_share": cent / ent if ent else 0,
        "home_controlled_share": (sim.controlled_entries["home"] / sim.entries["home"]
                                  if sim.entries["home"] else 0),
        "away_controlled_share": (sim.controlled_entries["away"] / sim.entries["away"]
                                  if sim.entries["away"] else 0),
        "pp_pct": pp_g / pp_opp if pp_opp else 0, "pp_opp": pp_opp,
        "home_pp_goals": ts["Home"]["power_play_goals"],
        "penalties": pens, "faceoffs": fo,
        "offside": sim.stoppages["offside"], "icing": sim.stoppages["icing"],
        "ot": 1 if went_ot else 0, "hits": hits,
        "forced_to": sim.forced_turnovers["home"] + sim.forced_turnovers["away"],
        "home_forced_to": sim.forced_turnovers["home"],
        "poss_home_s": sim.poss_time["home"],
        "width_span_y": statistics.mean(spans) if spans else 0,
        "width_span_y_med": statistics.median(spans) if spans else 0,
        "mean_abs_y": statistics.mean(absy) if absy else 0,
        "nn_ft": r["spacing"]["nn_ft"], "spread_y_ft": r["spacing"]["spread_y_ft"],
        "spread_x_ft": r["spacing"]["spread_x_ft"],
        "cluster_lt9": r["spacing"]["cluster_lt9"],
        "shot_kinds": sim.shot_kinds, "t": sim.t,
        "home_win": 1 if sim.home_score > sim.away_score else 0,
    }

def main():
    engine_dir, out = sys.argv[1], sys.argv[2]
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 24
    conds = sys.argv[4:] or ["base"]
    jobs = [(engine_dir, s, c) for c in conds for s in range(1, n + 1)]
    with Pool(min(4, len(jobs))) as pool:
        rows = pool.map(run_one, jobs)
    with open(out, "w") as f:
        json.dump(rows, f, indent=1)
    # summary
    keys = ["goals_team","shots_team","attempts_team","sv_pct","xg_team",
            "nz_pct","entries_team","controlled_share","pp_pct","pp_opp",
            "penalties","faceoffs","offside","icing","ot","hits","forced_to",
            "width_span_y","width_span_y_med","mean_abs_y","nn_ft",
            "spread_y_ft","home_win"]
    for c in conds:
        rs = [r for r in rows if r["cond"] == c]
        print(f"== {c} n={len(rs)}")
        for k in keys:
            vals = [r[k] for r in rs]
            print(f"  {k:22s} {statistics.mean(vals):8.3f}  sd {statistics.pstdev(vals):.3f}")
    print("wrote", out)

if __name__ == "__main__":
    main()
