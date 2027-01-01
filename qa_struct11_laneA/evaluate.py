"""Pass11 laneA multivariate verdict (PREREG.md, written before outcomes).
Usage: evaluate.py [screen|confirm|heldout|all] [ARM] (default all; ARM default from selected.txt)
Screen: sarm_{baseline,FS45,FS70,FS100}_60000_24.json, prereg selection rule.
Confirm/heldout: sarm_{baseline,ARM}_{61000,62000}_64.json.
Ship iff pooled primaries + per-set dA/G>0 + every level/delta
guardrail in BOTH sets pass; else ship nothing, honest FAIL."""
import json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
SETS = (("confirm", 61000, 64), ("heldout", 62000, 64))
SCREEN_ARMS = ("FS45", "FS70", "FS100")
ARM = "FS100"  # set from argv/selected.txt in main
KEYS = [("GPG", "goals_per_team_game"), ("SOG", "shots_on_goal_per_team_game"),
        ("att", "shot_attempts_per_team_game"), ("ent", "entries_per_team_game"),
        ("ctrl", "controlled_entry_share"), ("NZ", "nz_dwell_share"),
        ("FO", "faceoffs_per_game"), ("off", "offsides_per_game"),
        ("AG", "assists_per_goal")]
# PREREG bars: levels (lo, hi) per set; paired |delta| caps per set.
LEVELS = {"GPG": (2.75, 3.30), "SOG": (27, 31), "att": (39.5, 44.5),
          "ent": (57, 65), "ctrl": (.44, .54), "NZ": (.20, .26),
          "FO": (42, 50), "PPpool": (.14, .28), "off": (None, 3.2),
          "icing": (None, 6.0), "SHg": (None, 0.75), "SHs": (None, 13.0)}
DELTAS = {"GPG": .45, "SOG": 2.0, "att": 3.0, "ent": 4.0, "ctrl": .03,
          "NZ": .012, "FO": 3.5, "PPpool": .07, "off": .9,
          "icing": 1.1, "SHg": .35, "SHs": 2.5}


def verdict(pooled_ag, pooled_dag, per_set):
    """Pure ship logic. per_set: list of dicts {dag, levels{}, deltas{}}.
    Returns (ship_bool, [(check_name, ok), ...])."""
    checks = [("pooled_AG>=1.28", pooled_ag >= 1.28),
              ("pooled_dAG>=+0.10", pooled_dag >= 0.10)]
    for i, s in enumerate(per_set):
        checks.append(("set%d_dAG>0" % i, s["dag"] > 0))
        for k, (lo, hi) in LEVELS.items():
            v = s["levels"][k]
            checks.append(("set%d_level_%s" % (i, k),
                           (lo is None or v >= lo) and (hi is None or v <= hi)))
        for k, cap in DELTAS.items():
            checks.append(("set%d_delta_%s" % (i, k),
                           abs(s["deltas"][k]) <= cap))
    return all(ok for _, ok in checks), checks


def load(arm, seed0, n):
    with open(os.path.join(HERE, "sarm_%s_%d_%d.json" % (arm, seed0, n))) as fh:
        return json.load(fh)


def levels(d):
    m = {k: d["distributions"][v]["mean"] for k, v in KEYS}
    rows = list(d["per_seed"].values()); n = len(rows)
    goals = sum(r["counts"]["goals_player_credited"] for r in rows)
    assists = sum(r["counts"]["assists"] for r in rows)
    ppg = sum(r["counts"]["pp_goals"] for r in rows)
    ppo = sum(r["counts"]["pp_opportunities"] for r in rows)
    m["AGpool"] = assists / goals if goals else 0.0
    m["PPpool"] = ppg / ppo if ppo else 0.0
    m["icing"] = sum(r["census"].get("icing", 0) for r in rows) / n
    m["SHg"] = sum(r["census"].get("goal_strength_sh", 0) for r in rows) / n
    m["SHs"] = sum(r["census"].get("shot_strength_sh", 0) for r in rows) / n
    m["_goals"], m["_assists"] = goals, assists
    return m


def paired(cand, base, metric=None, census=None):
    cs = sorted(cand["per_seed"], key=int); diffs = []
    for s in cs:
        if census:
            diffs.append(cand["per_seed"][s]["census"].get(census, 0)
                         - base["per_seed"][s]["census"].get(census, 0))
        else:
            x = cand["per_seed"][s]["metrics"].get(metric)
            y = base["per_seed"][s]["metrics"].get(metric)
            if x is not None and y is not None:
                diffs.append(x - y)
    mean = sum(diffs) / len(diffs)
    var = sum((x - mean) ** 2 for x in diffs) / max(1, len(diffs) - 1)
    return mean, (var / len(diffs)) ** 0.5, len(diffs)


def set_result(label, seed0, n):
    base, cand = load("baseline", seed0, n), load(ARM, seed0, n)
    bm, m = levels(base), levels(cand)
    deltas, ses = {}, {}
    for k, metric in KEYS:
        deltas[k], ses[k], _ = paired(cand, base, metric)
    deltas["icing"], ses["icing"], _ = paired(cand, base, census="icing")
    deltas["SHg"], ses["SHg"], _ = paired(cand, base, census="goal_strength_sh")
    deltas["SHs"], ses["SHs"], _ = paired(cand, base, census="shot_strength_sh")
    deltas["PPpool"] = m["PPpool"] - bm["PPpool"]; ses["PPpool"] = 0.0
    print("== %s n=%d seeds %d-%d ==" % (label, n, seed0, seed0 + n - 1))
    for lab, mm in (("baseline", bm), (ARM, m)):
        print("%-9s GPG=%.3f SOG=%.2f att=%.2f ent=%.2f ctrl=%.3f NZ=%.3f "
              "FO=%.2f PPpool=%.3f off=%.2f icing=%.2f SHg=%.3f SHs=%.2f "
              "AGpool=%.3f goals=%d" % (
                  lab, mm["GPG"], mm["SOG"], mm["att"], mm["ent"], mm["ctrl"],
                  mm["NZ"], mm["FO"], mm["PPpool"], mm["off"], mm["icing"],
                  mm["SHg"], mm["SHs"], mm["AGpool"], mm["_goals"]))
    print("paired d: " + " ".join(
        "d%s=%+.3f+-%.3f" % (k, deltas[k], ses[k])
        for k in ("AG", "GPG", "SOG", "att", "ent", "ctrl", "NZ", "FO",
                  "PPpool", "off", "icing", "SHg", "SHs")))
    c = cand["census_per_game"]; g = c.get("goals", 0)
    if g:
        print("%s census" % ARM + " assist0/1/2 %.0f/%.0f/%.0f%% chain0 %.0f%% "
              "pass-before %.0f%% first-touch-loose %.0f%%" % (
                  100 * c.get("assist0", 0) / g, 100 * c.get("assist1", 0) / g,
                  100 * c.get("assist2", 0) / g, 100 * c.get("goal_chain0", 0) / g,
                  100 * c.get("goal_pass_before", 0) / g,
                  100 * c.get("goal_first_touch_loose", 0) / g))
    return {"label": label, "dag": deltas["AG"], "levels": m,
            "base_levels": bm, "deltas": deltas, "ses": ses}


def screen():
    base = load("baseline", 60000, 24); bm = levels(base)
    print("== screen n=24 seeds 60000-60023 baseline AGpool=%.3f "
          "GPG=%.3f SOG=%.2f att=%.2f NZ=%.3f PPpool=%.3f off=%.2f =="
          % (bm["AGpool"], bm["GPG"], bm["SOG"], bm["att"], bm["NZ"],
             bm["PPpool"], bm["off"]))
    rows = []
    for arm in SCREEN_ARMS:
        cand = load(arm, 60000, 24); m = levels(cand); d = {}
        for k, metric in KEYS:
            d[k], _, _ = paired(cand, base, metric)
        d["PPpool"] = m["PPpool"] - bm["PPpool"]
        score = d["AG"] + 0.03 * d["att"]
        elig = (d["AG"] >= 0.10 and d["att"] >= -3.0 and d["SOG"] >= -2.0
                and abs(d["NZ"]) <= .012 and abs(d["PPpool"]) <= .07
                and abs(d["off"]) <= .9)
        rows.append((arm, score, elig, d, m))
        print("%-6s AGpool=%.3f dAG=%+.3f dGPG=%+.3f dSOG=%+.2f datt=%+.2f "
              "dent=%+.2f dctrl=%+.3f dNZ=%+.3f dFO=%+.2f dPP=%+.3f "
              "doff=%+.2f S=%+.3f eligible=%s levels GPG=%.3f SOG=%.2f "
              "att=%.2f NZ=%.3f PP=%.3f off=%.2f" % (
                  arm, m["AGpool"], d["AG"], d["GPG"], d["SOG"], d["att"],
                  d["ent"], d["ctrl"], d["NZ"], d["FO"], d["PPpool"],
                  d["off"], score, elig, m["GPG"], m["SOG"], m["att"],
                  m["NZ"], m["PPpool"], m["off"]))
    pool = [r for r in rows if r[2]]
    if not pool:
        print("SELECTED nothing: no arm is eligible")
        sys.exit(1)
    best = max(r[1] for r in pool)
    sel = next(r[0] for r in pool if r[1] >= best - 0.005)
    print("SELECTED %s (prereg rule; eligible=%s)" % (
        sel, [r[0] for r in rows if r[2]]))
    with open(os.path.join(HERE, "selected.txt"), "w") as fh:
        fh.write(sel + "\n")
    return sel


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if len(sys.argv) > 2:
        ARM = sys.argv[2]
    elif os.path.exists(os.path.join(HERE, "selected.txt")):
        ARM = open(os.path.join(HERE, "selected.txt")).read().strip()
    if mode == "screen":
        screen(); sys.exit(0)
    chosen = [s for s in SETS if mode == "all" or s[0] == mode]
    results = [set_result(*s) for s in chosen]
    if mode == "all":
        goals = sum(r["levels"]["_goals"] for r in results)
        assists = sum(r["levels"]["_assists"] for r in results)
        pooled_ag = assists / goals
        # pooled paired dA/G + dSOG across sets (equal n: mean of set means,
        # SE from per-seed diffs via set SEs)
        pooled_dag = sum(r["dag"] for r in results) / len(results)
        pooled_dsog = sum(r["deltas"]["SOG"] for r in results) / len(results)
        ship, checks = verdict(pooled_ag, pooled_dag, results)
        pooled_se = (sum(r["ses"]["AG"] ** 2 for r in results)) ** 0.5 / len(results)
        print("POOLED %s AGpool" % ARM + "=%.3f (%d goals) paired dAG=%+.3f+-%.3f "
              "pooled dSOG=%+.3f" % (pooled_ag, goals, pooled_dag,
                                     pooled_se, pooled_dsog))
        print("design target (not bar): dAG>=+.15 %s, dSOG>=-1.0 %s" % (
            pooled_dag >= .15, pooled_dsog >= -1.0))
        for name, ok in checks:
            print("  %-24s %s" % (name, "OK" if ok else "BREACH"))
        print("VERDICT: %s" % ("SHIP %s default-on" % ARM if ship else
                                "FAIL ship nothing, flags off"))
        sys.exit(0 if ship else 1)
