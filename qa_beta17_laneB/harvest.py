#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Beta17 laneB harvest: summarize soak_seed*.json (+ dress_drive.json).

Per seed: progress, error-days by code (dress/cap called out), distinct
dress findings (in-season Oct-Apr vs offseason trough), first cap_over
snapshot, monthly VmRSS slope (OLS MB/month within longest process
segment + overall), plateau test (last-6-census slope vs first-half),
container growth start->last, gc top-type growth, champions/scoring.
Writes harvest.json and prints a text summary. Safe to run mid-soak
(reads monthly-flushed JSONs only). The soak files are run output and
were never committed: with none beside this script it says so and exits 1.
"""
import glob, json, os, statistics, sys
from collections import Counter

SEASON_MONTHS = (10, 11, 12, 1, 2, 3, 4)
LANE = os.path.dirname(os.path.abspath(__file__))

def ols(xs, ys):
    if len(xs) < 3:
        return None
    mx, my = statistics.mean(xs), statistics.mean(ys)
    den = sum((x - mx) ** 2 for x in xs)
    if not den:
        return None
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
    resid = [y - (my + slope * (x - mx)) for x, y in zip(xs, ys)]
    return {"slope": round(slope, 2), "n": len(xs),
            "resid_sd": round(statistics.pstdev(resid), 1) if len(resid) > 1 else 0}

def plateau(xs, ys):
    """Has memory stopped climbing? The last six censuses against the
    first half of the run: a plateau climbs at most a third as fast, or
    under 1 MB a month. None when the run is too short to say."""
    if len(xs) < 12:
        return None
    early = ols(xs[:len(xs) // 2], ys[:len(ys) // 2])
    late = ols(xs[-6:], ys[-6:])
    if early is None or late is None:
        return None
    return late["slope"] <= max(1.0, early["slope"] / 3)

def month_index(date):
    y, m = int(date[:4]), int(date[5:7])
    return y * 12 + m

def summarize(path):
    d = json.load(open(path))
    out = {"file": os.path.basename(path), "seed": d.get("seed"),
           "team": d.get("team"), "snapshot": d.get("snapshot"),
           "started": d.get("started"), "finished": d.get("finished"),
           "final_date": d.get("final_date"),
           "final_season": d.get("final_season"),
           "days_simulated": d.get("days_simulated"),
           "seasons": d.get("seasons"),
           "seasons_completed": d.get("seasons_completed"),
           "errors": d.get("errors"), "blockers": d.get("blockers"),
           "blocker_unresolved": d.get("blocker_unresolved"),
           "stuck_events": d.get("stuck_events"),
           "invariant_hook_days": d.get("invariant_hook_days"),
           "invariant_hook_missing": d.get("invariant_hook_missing"),
           "error_days": d.get("error_days"),
           "dress_finding_team_days": d.get("dress_finding_days"),
           "first_cap_over": d.get("first_cap_over"),
           "process_segments": d.get("process_segments"),
           "champions": d.get("champions"),
           "season_agg": d.get("season_agg"),
           "harness_interventions": d.get("harness_interventions")}
    # error findings detail
    ef = d.get("error_findings") or []
    out["error_findings_n"] = len(ef)
    out["error_findings_by_code"] = dict(Counter(f["code"] for f in ef))
    out["cap_over_findings"] = [f for f in ef if f["code"] == "cap_over"][:20]
    out["dress_error_findings"] = [f for f in ef
                                   if f["code"].startswith("dress_short")][:20]
    # distinct dress findings: in-season (Oct-Apr) vs trough (May-Sep)
    dd = d.get("dress_findings_distinct") or []
    def inseason(f):
        return int(f["first_date"][5:7]) in SEASON_MONTHS
    out["dress_distinct_total"] = len(dd)
    out["dress_distinct_by_code"] = dict(Counter(f["code"] for f in dd))
    out["dress_distinct_inseason"] = [f for f in dd if inseason(f)]
    out["dress_distinct_offseason_n"] = sum(1 for f in dd if not inseason(f))
    # invariant daily cross-check of error-days
    daily = d.get("invariant_daily") or []
    out["invariant_daily_days"] = len(daily)
    out["invariant_daily_unique_dates"] = len({r[0] for r in daily})
    chk = Counter()
    warn_max = 0
    for r in daily:
        warn_max = max(warn_max, r[2] or 0)
        for code in (r[3] or {}):
            chk[code] += 1
    out["error_days_crosscheck"] = dict(chk)
    out["warning_max_day"] = warn_max
    # VmRSS monthly slope / plateau
    vm = [r for r in (d.get("vmrss_monthly") or []) if r.get("vmrss_mb")]
    out["vmrss_n"] = len(vm)
    if vm:
        out["vmrss_first"] = vm[0]; out["vmrss_last"] = vm[-1]
        out["rss_peak_max"] = max(r.get("rss_peak_mb") or 0 for r in vm)
        # dedupe same date+segment (resume census duplicates), keep last
        seen = {}
        for r in vm:
            seen[(r["date"], r.get("segment"))] = r
        pts = sorted(seen.values(), key=lambda r: (r["date"], r.get("segment") or 0))
        # longest segment
        segs = {}
        for r in pts:
            segs.setdefault(r.get("segment"), []).append(r)
        longest = max(segs.values(), key=len) if segs else []
        if len(longest) >= 3:
            x0 = month_index(longest[0]["date"])
            xs = [month_index(r["date"]) - x0 for r in longest]
            ys = [r["vmrss_mb"] for r in longest]
            out["vmrss_longest_segment"] = {
                "segment": longest[0].get("segment"), "n": len(longest),
                "from": longest[0]["date"], "to": longest[-1]["date"],
                "first_mb": ys[0], "last_mb": ys[-1],
                "slope_mb_per_month": ols(xs, ys),
                "last6_slope": ols(xs[-6:], ys[-6:]) if len(xs) >= 6 else None,
                "plateau": plateau(xs, ys),
                "series": [[r["date"], r["vmrss_mb"]] for r in longest]}
        out["vmrss_series_all"] = [[r["date"], r.get("segment"), r["vmrss_mb"]]
                                   for r in pts]
        out["vmrss_series_tagged"] = [[r["date"], r.get("tag"),
                                       r.get("segment"), r["vmrss_mb"]]
                                      for r in vm]
        # Rollover step: same-date month census -> rollover census.
        steps = []
        for a, b in zip(vm, vm[1:]):
            if a["date"] == b["date"] and str(a.get("tag", "")).startswith("rollover"):
                steps.append({"date": b["date"], "before_mb": a["vmrss_mb"],
                              "after_mb": b["vmrss_mb"],
                              "step_mb": b["vmrss_mb"] - a["vmrss_mb"]})
        out["vmrss_rollover_steps"] = steps
        # In-season slope: month censuses Oct-Apr only (the months the
        # dress findings count as in season), longest segment.
        ins = [r for r in longest
               if str(r.get("tag", "")).startswith("month-")
               and int(r["date"][5:7]) in SEASON_MONTHS]
        if ins:
            ins = [r for r in ins if r.get("season") == ins[0].get("season")]
        if len(ins) >= 3:
            x0 = month_index(ins[0]["date"])
            out["vmrss_inseason_slope"] = ols(
                [month_index(r["date"]) - x0 for r in ins],
                [r["vmrss_mb"] for r in ins])
    # containers + gc growth
    cen = d.get("census") or []
    if cen:
        out["census_n"] = len(cen)
        first, last = cen[0], cen[-1]
        cf, cl = first.get("containers") or {}, last.get("containers") or {}
        out["containers_first"] = cf; out["containers_last"] = cl
        out["containers_growth"] = {
            k: (cl.get(k) - cf.get(k))
            for k in cf if isinstance(cf.get(k), int)
            and isinstance(cl.get(k), int)}
        out["dup_ids_max"] = max((c.get("dup_ids") or 0) for c in cen)
        out["saves_ok"] = sum(1 for s in d.get("saves") or [] if s.get("ok"))
        out["saves_n"] = len(d.get("saves") or [])
        gcs = [c for c in cen if c.get("gc_top_types")]
        if len(gcs) >= 2:
            a = dict(gcs[0]["gc_top_types"]); b = dict(gcs[-1]["gc_top_types"])
            growth = sorted(((b.get(k, 0) - a.get(k, 0), k, a.get(k, 0),
                              b.get(k, 0)) for k in set(a) | set(b)),
                            reverse=True)
            out["gc_first"] = {"date": gcs[0]["date"],
                               "total": gcs[0].get("gc_objects_total")}
            out["gc_last"] = {"date": gcs[-1]["date"],
                              "total": gcs[-1].get("gc_objects_total")}
            out["gc_top_growth"] = growth[:15]
    return out

def main():
    paths = sorted(glob.glob(os.path.join(LANE, "soak_seed*.json")))
    paths = [p for p in paths if "first_cap_over" not in p]
    if not paths:
        sys.exit("no soak_seed*.json beside harvest.py: run a soak first")
    res = {"seeds": [summarize(p) for p in paths]}
    dd = os.path.join(LANE, "dress_drive.json")
    if os.path.exists(dd):
        res["dress_drive"] = json.load(open(dd))
    with open(os.path.join(LANE, "harvest.json"), "w") as f:
        json.dump(res, f, indent=1, default=str)
    for s in res["seeds"]:
        print(f"seed {s['seed']} {s['team']} date={s['final_date']} "
              f"seasons_done={s['seasons_completed']} days={s['days_simulated']} "
              f"errors={len(s['errors'] or [])} unresolved={s['blocker_unresolved']}")
        print(f"  error_days={s['error_days']} crosscheck={s['error_days_crosscheck']} "
              f"warn_max={s['warning_max_day']} hook={s['invariant_hook_days']}/"
              f"missing={s['invariant_hook_missing']}")
        print(f"  dress distinct={s['dress_distinct_total']} {s['dress_distinct_by_code']} "
              f"inseason={len(s['dress_distinct_inseason'])} "
              f"team_days={s['dress_finding_team_days']}")
        for f in s["dress_distinct_inseason"][:10]:
            print(f"    INSEASON {f['first_date']} {f['code']} {f['team']} {f['detail'][:110]}")
        print(f"  first_cap_over={s['first_cap_over']}")
        seg = s.get("vmrss_longest_segment")
        if seg:
            print(f"  VmRSS seg{seg['segment']} {seg['from']} {seg['first_mb']}MB -> "
                  f"{seg['to']} {seg['last_mb']}MB n={seg['n']} "
                  f"slope={seg['slope_mb_per_month']} last6={seg['last6_slope']} plateau={seg['plateau']} "
                  f"peak={s.get('rss_peak_max')}")
            print(f"  VmRSS inseason_slope={s.get('vmrss_inseason_slope')} "
                  f"rollover_steps={s.get('vmrss_rollover_steps')}")
        print(f"  containers_growth={s.get('containers_growth')}")
        if s.get("gc_top_growth"):
            print(f"  gc {s['gc_first']} -> {s['gc_last']} top_growth={s['gc_top_growth'][:8]}")
        print(f"  champions={s['champions']} saves={s.get('saves_ok')}/{s.get('saves_n')} "
              f"dup_max={s.get('dup_ids_max')}")
    if "dress_drive" in res:
        d = res["dress_drive"]
        print(f"dress_drive all_pass={d.get('all_pass')} wall={d.get('wall_s')} "
              f"inseason={d.get('inseason_date')}")
        for sc in d.get("scenarios", []):
            print(f"  {sc['name']} pass={sc.get('pass')} "
                  f"forced={sc.get('forced_state')} "
                  f"dress_blocker={sc.get('dress_blocker_present')} "
                  f"clicked={sc.get('clicked')} advance={sc.get('advance')}")

if __name__ == "__main__":
    main()
