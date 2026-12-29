# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Tactical why-feedback (Item 6): post-game report from real game data.

One report shape for every generator (spatial watched, GameSim full,
bulk lightweight, legacy AdvancedGameSim):

  * matchup losses -- per line-pair high-danger chances + goals, focus
    perspective, worst pair named;
  * zone entries for/against -- total, controlled vs dump, controlled
    share, entry differential;
  * shot quality -- xG for/against, xG per shot, grade A/B/C (or
    high/medium/low danger) mix, finishing vs xG, goaltending vs xG;
  * lever costs -- every one of the seven tactic levers with its
    effect (beneficial multiplier deviations) AND its cost (harmful
    deviations / demands), read from the real tactics catalogs;
  * why -- ranked explanations whose every number comes from the game
    just played, each with a concrete adjustment when one exists.

Nothing is allocated or invented: a generator that did not record a
channel (legacy AdvGS entries/matchups) reports it unavailable.
Reports are plain JSON-able dicts so they ride on game_results and
survive save/load.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# Multiplier direction: True = higher is better for the team running it.
_BENEFIT_HIGH = {
    "attack": "Attack", "shot_vol": "Shot volume",
    "shot_qual": "Shot quality", "pressure": "Pressure/turnovers",
    "blocks": "Shot blocks", "rush": "Rush chances",
    "discipline": "Discipline", "pp": "PP conversion",
    "pp_shots": "PP shot volume", "pk": "PK suppression",
    "sh_threat": "SH counter threat",
}
# defense < 1 suppresses opponent scoring: lower is better.
_BENEFIT_LOW = {"defense": "Opponent scoring"}
# Neutral tradeoffs: neither good nor bad alone -- shown as cost side
# context (pace = events both ways, physical = hits + penalty risk).
_NEUTRAL = {"pace": "Pace (events both ways)",
            "physical": "Physicality (hits + PIM risk)"}


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _i(v):
    return int(round(_f(v)))


def _name(team):
    return getattr(team, "team_name", None) or str(team or "?")


# ----------------------------------------------------------------------
# Lever effect + cost, straight from the catalogs the engine resolves.
# ----------------------------------------------------------------------

def lever_row(category: str, system_key: str,
              familiarity: Optional[float] = None,
              fit: Optional[float] = None) -> Dict[str, Any]:
    """One lever: chosen system, its effects and its costs.

    Every catalog system yields at least one effect and one cost: if a
    system has no harmful multiplier deviation, its cost is what it
    demands of the roster (wants) / what it gives up vs the best
    alternative in the category. Never raises.
    """
    import tactics as tx
    cat_label = dict((c, lbl) for c, lbl, _ in tx.ALL_CATEGORIES).get(
        category, category)
    catalog = tx.CATALOGS.get(category, {})
    system = catalog.get(system_key) or {}
    effects, costs = [], []
    for key, label in _BENEFIT_HIGH.items():
        if key in system:
            pct = (float(system[key]) - 1.0) * 100.0
            if pct >= 0.5:
                effects.append(f"{label} +{pct:.0f}%")
            elif pct <= -0.5:
                costs.append(f"{label} {pct:.0f}%")
    for key, label in _BENEFIT_LOW.items():
        if key in system:
            pct = (float(system[key]) - 1.0) * 100.0
            if pct <= -0.5:
                effects.append(f"{label} {pct:.0f}%")
            elif pct >= 0.5:
                costs.append(f"{label} +{pct:.0f}%")
    for key, label in _NEUTRAL.items():
        if key in system:
            pct = (float(system[key]) - 1.0) * 100.0
            if abs(pct) >= 1.5:
                costs.append(f"{label} {'+' if pct > 0 else ''}{pct:.0f}%")
    wants = system.get("wants") or {}
    demand = [k.replace("_", " ") for k, v in
              sorted(wants.items(), key=lambda kv: -float(kv[1]))
              if float(v) >= 1.2][:3]
    if not effects:
        # Balanced system: its effect is the absence of a weakness --
        # name that honestly instead of inventing a gain.
        effects.append("No weak axis (balanced profile)")
    if not costs:
        # Opportunity cost is real even for a clean profile: what the
        # best alternative in this category would have given you.
        best = None
        for metric in list(_BENEFIT_HIGH) + list(_BENEFIT_LOW):
            if metric not in system:
                continue
            alt = _best_alternative(category, system_key, metric)
            if alt and (best is None
                        or abs(alt["delta_pct"]) > abs(best["delta_pct"])):
                best = alt
        if best:
            label = (_BENEFIT_HIGH.get(best["metric"])
                     or _BENEFIT_LOW.get(best["metric"], best["metric"]))
            costs.append(f"Gives up {label} vs {best['to_name']} "
                         f"({best['delta_pct']:+d}%)")
        if demand:
            costs.append("Demands " + ", ".join(demand))
        if not costs:
            costs.append("No standout strength to lean on")
    elif demand:
        costs.append("Demands " + ", ".join(demand))
    if familiarity is not None and familiarity < 70:
        costs.append(f"Room still learning it ({familiarity:.0f}/100 "
                     "familiarity mutes every edge)")
    if fit is not None and fit < 0.99:
        costs.append(f"Roster fit {fit:.2f} dulls it")
    return {"category": category, "category_label": cat_label,
            "system_key": system_key,
            "system_name": system.get("name", system_key),
            "effects": effects, "costs": costs,
            "effect_text": " · ".join(effects),
            "cost_text": " · ".join(costs)}


def lever_rows(team) -> List[Dict[str, Any]]:
    """All seven levers for a team, in whiteboard order."""
    import tactics as tx
    try:
        tk = tx.team_tactics(team)
    except Exception:
        tk = {}
    fam = _f(getattr(team, "tactics_familiarity", 85), 85)
    try:
        fit = float(tx.team_system_fit(team))
    except Exception:
        fit = None
    return [lever_row(cat, tk.get(cat, ""), familiarity=fam, fit=fit)
            for cat, _lbl, _src in tx.ALL_CATEGORIES]


def _best_alternative(category: str, current_key: str,
                      metric: str) -> Optional[Dict[str, str]]:
    """Catalog system that most improves `metric` vs current, or None."""
    import tactics as tx
    catalog = tx.CATALOGS.get(category, {})
    cur = catalog.get(current_key) or {}
    if metric not in cur:
        return None
    low_good = metric in _BENEFIT_LOW
    best_key, best_val = None, float(cur[metric])
    for key, system in catalog.items():
        if key == current_key or metric not in system:
            continue
        val = float(system[metric])
        if (val < best_val - 0.005) if low_good else \
                (val > best_val + 0.005):
            best_key, best_val = key, val
    if best_key is None:
        return None
    return {"category": category, "from_key": current_key,
            "to_key": best_key,
            "to_name": catalog[best_key].get("name", best_key),
            "metric": metric,
            "delta_pct": round((best_val - float(cur[metric])) * 100)}


# ----------------------------------------------------------------------
# Normalizing per-generator team_stats into one shape.
# ----------------------------------------------------------------------

def normalize_stats(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Canonical per-team line from any generator's team_stats dict.

    Missing channels stay None (unavailable), never zero-filled lies:
    a 0 the engine recorded is real, an absent key is not.
    """
    s = raw or {}
    def has(*keys):
        return any(k in s and s[k] is not None for k in keys)
    def pick(*keys):
        for k in keys:
            if k in s and s[k] is not None:
                return s[k]
        return None
    controlled = pick("canonical_entries_controlled", "controlled_entries")
    dump = pick("canonical_entries_dump", "dump_entries", "dump_ins")
    entries = pick("entries", "zone_entries")
    if controlled is not None and dump is not None:
        # Canonical controlled+dump is the truth; legacy zone_entries
        # is a raw audit counter on a different definition (GameSim
        # reported 32 entries beside 32 controlled + 37 dump).
        entries = _i(controlled) + _i(dump)
    elif entries is None and controlled is not None:
        entries = _i(controlled) + _i(dump)
    if dump is None and entries is not None and controlled is not None:
        dump = max(0, _i(entries) - _i(controlled))
    grade_a = pick("grade_a_shots")
    grade_b = pick("grade_b_shots")
    grade_c = pick("grade_c_shots")
    if grade_a is None and has("high_danger_chances"):
        grade_a = s.get("high_danger_chances")
    shots = pick("shots_on_goal", "shots")
    xg = pick("expected_goals_for", "xg_for", "expected_goals")
    if xg is None and grade_a is not None:
        # Grade mix is real recorded data; canonical grade xG values
        # are the shared conversion (mesh_system.CHANCE_GRADE_XG_VALUE).
        try:
            from mesh_system import grade_xg_value
            xg = (_i(grade_a) * grade_xg_value("A")
                  + _i(grade_b) * grade_xg_value("B")
                  + _i(grade_c) * grade_xg_value("C"))
        except Exception:
            xg = None
    return {
        "goals": _i(pick("goals_for", "goals")) if has("goals_for", "goals") else None,
        "shots": _i(shots) if shots is not None else None,
        "attempts": _i(s["shot_attempts"]) if has("shot_attempts") else None,
        "entries": _i(entries) if entries is not None else None,
        "controlled_entries": _i(controlled) if controlled is not None else None,
        "dump_entries": _i(dump) if dump is not None else None,
        "failed_entries": _i(s["entry_attempts_failed_controlled"])
        if has("entry_attempts_failed_controlled") else None,
        "xg": round(_f(xg), 2) if xg is not None else None,
        "grade_a": _i(grade_a) if grade_a is not None else None,
        "grade_b": _i(grade_b) if grade_b is not None else None,
        "grade_c": _i(grade_c) if grade_c is not None else None,
        "pp_opp": _i(s["power_play_opportunities"])
        if has("power_play_opportunities") else None,
        "pp_goals": _i(s["power_play_goals"]) if has("power_play_goals") else None,
        "pk_opp": _i(s["penalty_kill_opportunities"])
        if has("penalty_kill_opportunities") else None,
        "pk_goals_against": _i(s["penalty_kill_goals_against"])
        if has("penalty_kill_goals_against") else None,
        "faceoffs_won": _i(pick("faceoffs_won", "faceoff_wins"))
        if has("faceoffs_won", "faceoff_wins") else None,
        "faceoffs_lost": _i(pick("faceoffs_lost", "faceoff_losses"))
        if has("faceoffs_lost", "faceoff_losses") else None,
        "hits": _i(s["hits"]) if has("hits") else None,
        "saves": _i(s["saves"]) if has("saves") else None,
        "shots_against": _i(s["shots_against"]) if has("shots_against") else None,
        "goals_by_strength": dict(s.get("goals_by_strength") or {}),
    }


def normalize_matchups(rows) -> List[Dict[str, Any]]:
    """Home-perspective matchup rows from any generator's table."""
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        out.append({
            "home_line": _i(r.get("home_line")), "away_line": _i(r.get("away_line")),
            "hd_for": _i(r.get("hd_for")), "hd_against": _i(r.get("hd_against")),
            "md_for": _i(r.get("md_for")), "md_against": _i(r.get("md_against")),
            "goals_for": _i(r.get("goals_for")),
            "goals_against": _i(r.get("goals_against"))})
    out = [r for r in out if r["home_line"] and r["away_line"] and
           (r["hd_for"] + r["hd_against"] + r["goals_for"]
            + r["goals_against"]) > 0]
    out.sort(key=lambda r: -(r["hd_for"] + r["hd_against"]
                             + r["goals_for"] + r["goals_against"]))
    return out


def matchups_from_table(table) -> List[Dict[str, Any]]:
    """matchups.py _matchup_chances {(hf, af): row} -> normalized rows."""
    rows = []
    for (hf, af), row in (table or {}).items():
        rows.append({"home_line": hf, "away_line": af,
                     "hd_for": row.get("hd", 0), "hd_against": row.get("hd_a", 0),
                     "md_for": row.get("md", 0), "md_against": row.get("md_a", 0),
                     "goals_for": row.get("gf", 0),
                     "goals_against": row.get("ga", 0)})
    return normalize_matchups(rows)


# ----------------------------------------------------------------------
# The report.
# ----------------------------------------------------------------------

def _commentary_block(raw) -> Dict[str, Any]:
    """Normalized Item 8 commentary block (counts + highlights).

    A generator that recorded no event-grain commentary reports it
    unavailable instead of inventing lines."""
    if not isinstance(raw, dict) or not raw.get("total_lines"):
        return {"available": False, "total_lines": 0,
                "by_category": {}, "by_type": {}, "highlights": []}
    return {"available": True,
            "total_lines": _i(raw.get("total_lines")),
            "by_category": dict(raw.get("by_category") or {}),
            "by_type": dict(raw.get("by_type") or {}),
            "highlights": [dict(h) for h in
                           (raw.get("highlights") or [])
                           if isinstance(h, dict)][:14]}


def build_report(home_team, away_team, home_score, away_score,
                 home_stats=None, away_stats=None, matchup_rows=None,
                 generator="recorded", focus_name=None,
                 date=None, commentary=None) -> Dict[str, Any]:
    """Post-game why-report. Focus defaults to the home team."""
    hn, an = _name(home_team), _name(away_team)
    hs, aws = _i(home_score), _i(away_score)
    focus_home = (focus_name is None or focus_name == hn)
    focus_team = home_team if focus_home else away_team
    opp_team = away_team if focus_home else home_team
    f = normalize_stats(home_stats if focus_home else away_stats)
    o = normalize_stats(away_stats if focus_home else home_stats)
    gf, ga = (hs, aws) if focus_home else (aws, hs)
    if f["goals"] is None:
        f["goals"] = gf
    if o["goals"] is None:
        o["goals"] = ga

    # Matchups in focus perspective.
    mu = []
    for r in normalize_matchups(matchup_rows):
        if focus_home:
            mu.append({"my_line": r["home_line"], "their_line": r["away_line"],
                       "hd_for": r["hd_for"], "hd_against": r["hd_against"],
                       "md_for": r["md_for"], "md_against": r["md_against"],
                       "goals_for": r["goals_for"],
                       "goals_against": r["goals_against"]})
        else:
            mu.append({"my_line": r["away_line"], "their_line": r["home_line"],
                       "hd_for": r["hd_against"], "hd_against": r["hd_for"],
                       "md_for": r["md_against"], "md_against": r["md_for"],
                       "goals_for": r["goals_against"],
                       "goals_against": r["goals_for"]})
    for r in mu:
        r["hd_diff"] = r["hd_for"] - r["hd_against"]
        r["goal_diff"] = r["goals_for"] - r["goals_against"]
        r["verdict"] = _matchup_verdict(r)
    mu.sort(key=lambda r: (r["hd_diff"] + 2 * r["goal_diff"]))
    matchup_losses = [r for r in mu if r["hd_diff"] <= -2
                      or r["goal_diff"] <= -1]
    matchup_wins = [r for r in reversed(mu) if r["hd_diff"] >= 2
                    or r["goal_diff"] >= 1]

    entries = _entries_block(f, o)
    quality = _quality_block(f, o, gf, ga)
    levers = lever_rows(focus_team)
    opp_levers = lever_rows(opp_team)
    why = _why(f, o, gf, ga, entries, quality, mu, matchup_losses,
               focus_team, opp_team, levers)

    result = "W" if gf > ga else "L" if gf < ga else "T"
    headline = (f"{_name(focus_team)} {gf}–{ga} {_name(opp_team)} "
                f"({result})")
    return {
        "version": 1, "generator": generator, "date": str(date or ""),
        "home_name": hn, "away_name": an,
        "home_score": hs, "away_score": aws,
        "focus_name": _name(focus_team), "opp_name": _name(opp_team),
        "focus_home": focus_home, "result": result, "headline": headline,
        "focus": f, "opp": o,
        "entries": entries, "shot_quality": quality,
        "matchups": mu, "matchup_losses": matchup_losses,
        "matchup_wins": matchup_wins,
        "levers": levers, "opp_levers": opp_levers,
        "why": why,
        "commentary": _commentary_block(commentary),
        "unavailable": _unavailable(f, o, mu),
    }


def _matchup_verdict(r):
    if r["hd_diff"] <= -3:
        return (f"Their {r['their_line']} ate your {r['my_line']} alive "
                f"({r['hd_against']}–{r['hd_for']} HD) — change it")
    if r["goal_diff"] <= -2:
        return (f"Their {r['their_line']} outscored your {r['my_line']} "
                f"{r['goals_against']}–{r['goals_for']}")
    if r["hd_diff"] >= 3:
        return (f"Your {r['my_line']} owned their {r['their_line']} "
                f"({r['hd_for']}–{r['hd_against']} HD)")
    if r["goal_diff"] >= 2:
        return (f"Your {r['my_line']} outscored their {r['their_line']} "
                f"{r['goals_for']}–{r['goals_against']}")
    return ""


def _share(a, b):
    if a is None or b is None or (a + b) == 0:
        return None
    return round(a / (a + b), 3)


def _entries_block(f, o):
    def ctrl_pct(s):
        if s["entries"] and s["controlled_entries"] is not None:
            return round(s["controlled_entries"] / s["entries"], 3)
        return None
    return {
        "for": f["entries"], "against": o["entries"],
        "controlled_for": f["controlled_entries"],
        "controlled_against": o["controlled_entries"],
        "dump_for": f["dump_entries"], "dump_against": o["dump_entries"],
        "failed_for": f["failed_entries"],
        "share": _share(f["entries"], o["entries"]),
        "controlled_share": _share(f["controlled_entries"],
                                   o["controlled_entries"]),
        "controlled_pct_for": ctrl_pct(f),
        "controlled_pct_against": ctrl_pct(o),
        "diff": (f["entries"] - o["entries"])
        if f["entries"] is not None and o["entries"] is not None else None,
    }


def _quality_block(f, o, gf, ga):
    def per_shot(s):
        if s["xg"] is not None and s["shots"]:
            return round(s["xg"] / s["shots"], 3)
        return None
    def grade_share(s):
        tot = sum(_i(s[k]) for k in ("grade_a", "grade_b", "grade_c")
                  if s[k] is not None)
        if tot and s["grade_a"] is not None:
            return round(s["grade_a"] / tot, 3)
        return None
    return {
        "xg_for": f["xg"], "xg_against": o["xg"],
        "xg_diff": round(f["xg"] - o["xg"], 2)
        if f["xg"] is not None and o["xg"] is not None else None,
        "xg_share": _share(f["xg"], o["xg"]),
        "shots_for": f["shots"], "shots_against": o["shots"],
        "xg_per_shot_for": per_shot(f), "xg_per_shot_against": per_shot(o),
        "grade_a_for": f["grade_a"], "grade_a_against": o["grade_a"],
        "grade_b_for": f["grade_b"], "grade_c_for": f["grade_c"],
        "grade_b_against": o["grade_b"], "grade_c_against": o["grade_c"],
        "grade_a_share_for": grade_share(f),
        "grade_a_share_against": grade_share(o),
        "finishing": round(gf - f["xg"], 2) if f["xg"] is not None else None,
        "goaltending": round(o["xg"] - ga, 2) if o["xg"] is not None else None,
    }


def _unavailable(f, o, mu):
    out = []
    if f["entries"] is None or o["entries"] is None:
        out.append("zone entries (generator did not record them)")
    if f["xg"] is None or o["xg"] is None:
        out.append("shot quality/xG (generator did not record it)")
    if not mu:
        out.append("line-matchup attribution (no dangerous chances "
                   "tagged to a line pair)")
    return out


def _why(f, o, gf, ga, entries, quality, mu, losses,
         focus_team, opp_team, levers):
    """Ranked explanations; every number is from this game."""
    import tactics as tx
    won = gf > ga
    items = []  # (weight, kind, text, adjustment)

    def add(weight, kind, text, adjustment=""):
        items.append({"weight": round(float(weight), 2), "kind": kind,
                      "text": text, "adjustment": adjustment})

    tk = {}
    try:
        tk = tx.team_tactics(focus_team)
    except Exception:
        pass

    # 1. Matchup losses -- the most actionable line-match signal.
    for r in losses[:2]:
        adj = (f"Shadow their {r['their_line']} with your checking line "
               f"or top pair (last change), or shelter your "
               f"{r['my_line']} away from that pair.")
        add(3.0 + abs(r["hd_diff"]) * 0.4 + abs(r["goal_diff"]),
            "matchup",
            f"Matchup loss: your line {r['my_line']} vs their "
            f"{r['their_line']} went {r['hd_for']}–{r['hd_against']} in "
            f"high-danger chances and {r['goals_for']}–"
            f"{r['goals_against']} in goals.", adj)

    # 2. Zone entries.
    if entries["diff"] is not None:
        d = entries["diff"]
        if d <= -6:
            alt = _best_alternative("neutral_zone",
                                    tk.get("neutral_zone", ""), "pressure")
            adj = (f"Consider {alt['to_name']} in the neutral zone "
                   f"(pressure {alt['delta_pct']:+d}%) or a controlled "
                   "breakout to carry in instead of dumping."
                   if alt else "Carry in more: controlled breakout / "
                   "regroup instead of chip-and-chase.")
            add(2.0 + abs(d) * 0.08, "entries",
                f"You lost the entry battle {entries['for']}–"
                f"{entries['against']}"
                + (f", and only {entries['controlled_pct_for']:.0%} of "
                   f"yours were controlled vs "
                   f"{entries['controlled_pct_against']:.0%} of theirs."
                   if entries["controlled_pct_for"] is not None
                   and entries["controlled_pct_against"] is not None
                   else "."), adj)
        elif d >= 6:
            add(2.0 + d * 0.08, "entries",
                f"You won entries {entries['for']}–{entries['against']}"
                + (f" with {entries['controlled_pct_for']:.0%} controlled."
                   if entries["controlled_pct_for"] is not None else "."))
        elif (entries["controlled_pct_for"] is not None
              and entries["controlled_pct_against"] is not None
              and entries["controlled_pct_against"]
              - entries["controlled_pct_for"] >= 0.15):
            add(1.6, "entries",
                f"Entries were even ({entries['for']}–"
                f"{entries['against']}) but theirs came with control "
                f"({entries['controlled_pct_against']:.0%} vs your "
                f"{entries['controlled_pct_for']:.0%}) — dump-ins gave "
                "the puck back.",
                "Controlled breakout / regroup; dump only with a "
                "forecheck that can retrieve it.")

    # 3. Shot quality vs volume.
    if quality["xg_diff"] is not None:
        xd = quality["xg_diff"]
        if xd <= -0.6:
            alt = _best_alternative("dzone", tk.get("dzone", ""), "defense")
            adj = (f"Consider {alt['to_name']} coverage (opponent "
                   f"scoring {alt['delta_pct']:+d}%) — or protect the "
                   "slot and concede the point." if alt else
                   "Protect the slot; concede low-danger point shots.")
            add(2.5 + abs(xd), "shot_quality",
                f"Chance quality went against you: xG "
                f"{quality['xg_for']:.2f}–{quality['xg_against']:.2f}"
                + (f", grade-A looks {quality['grade_a_for']}–"
                   f"{quality['grade_a_against']}."
                   if quality["grade_a_for"] is not None else "."),
                adj)
        elif xd >= 0.6:
            add(2.5 + xd, "shot_quality",
                f"You created the better chances: xG "
                f"{quality['xg_for']:.2f}–{quality['xg_against']:.2f}"
                + (f", grade-A {quality['grade_a_for']}–"
                   f"{quality['grade_a_against']}."
                   if quality["grade_a_for"] is not None else "."))
        # Finishing / goaltending luck, only when it swung the result.
        fin, gt = quality["finishing"], quality["goaltending"]
        if fin is not None and fin <= -1.0:
            add(1.8 + abs(fin) * 0.5, "finishing",
                f"Finishing cost you: {gf} goals on "
                f"{quality['xg_for']:.2f} xG ({fin:+.2f}). That is "
                "partly variance — don't tear up a system that "
                "created the looks.",
                "Net-front saturation / point volume if it repeats; "
                "one night is noise.")
        if gt is not None and gt <= -1.0:
            add(1.8 + abs(gt) * 0.5, "goaltending",
                f"Goaltending leaked: {ga} against on "
                f"{quality['xg_against']:.2f} xG against ({gt:+.2f} "
                "saved above expected).")
        if won and gt is not None and gt >= 1.0:
            add(1.8 + gt * 0.5, "goaltending",
                f"Your goalie stole margin: {ga} against on "
                f"{quality['xg_against']:.2f} xG ({gt:+.2f} GSAx). "
                "The skaters' process was closer than the score.")
        if (quality["xg_per_shot_for"] is not None
                and quality["xg_per_shot_against"] is not None
                and quality["shots_for"] and quality["shots_against"]
                and quality["shots_for"] >= quality["shots_against"]
                and quality["xg_per_shot_against"]
                - quality["xg_per_shot_for"] >= 0.025):
            alt = _best_alternative("ozone", tk.get("ozone", ""),
                                    "shot_qual")
            add(1.7, "shot_quality",
                f"Volume without quality: {quality['shots_for']} shots "
                f"at {quality['xg_per_shot_for']:.3f} xG/shot vs their "
                f"{quality['shots_against']} at "
                f"{quality['xg_per_shot_against']:.3f}. Perimeter "
                "shots flattered the count.",
                (f"Consider {alt['to_name']} (shot quality "
                 f"{alt['delta_pct']:+d}%)." if alt else
                 "Work pucks to the slot instead of settling outside."))

    # 4. Special teams.
    if f["pp_opp"] and f["pp_goals"] is not None:
        if f["pp_opp"] >= 3 and f["pp_goals"] == 0:
            alt = _best_alternative("pp", tk.get("pp", ""), "pp")
            add(2.2, "special_teams",
                f"Power play went 0-for-{f['pp_opp']}.",
                (f"Consider {alt['to_name']} (PP conversion "
                 f"{alt['delta_pct']:+d}%) or change the bumper/net-front "
                 "personnel." if alt else
                 "Change PP personnel or entries."))
        elif f["pp_goals"] >= 2:
            add(2.0, "special_teams",
                f"Power play delivered: {f['pp_goals']}-for-{f['pp_opp']}.")
    if o["pp_opp"] and o["pp_goals"] is not None and o["pp_goals"] >= 2:
        alt = _best_alternative("pk", tk.get("pk", ""), "pk")
        add(2.2, "special_teams",
            f"Penalty kill bled: they went {o['pp_goals']}-for-"
            f"{o['pp_opp']} with the man advantage.",
            (f"Consider {alt['to_name']} (PK suppression "
             f"{alt['delta_pct']:+d}%) and stay out of the box."
             if alt else "Stay out of the box; tighten the kill."))
    if o["pp_opp"] is not None and f["pp_opp"] is not None \
            and o["pp_opp"] - f["pp_opp"] >= 3:
        alt = _best_alternative("forecheck", tk.get("forecheck", ""),
                                "discipline")
        add(1.6, "discipline",
            f"Discipline tilted the ice: {o['pp_opp']} power plays "
            f"against vs {f['pp_opp']} for.",
            (f"Your forecheck's discipline is the lever — "
             f"{alt['to_name']} is {alt['delta_pct']:+d}% there."
             if alt else "Fewer stick fouls chasing the game."))

    # 5. Faceoffs.
    if f["faceoffs_won"] is not None and f["faceoffs_lost"] is not None:
        tot = f["faceoffs_won"] + f["faceoffs_lost"]
        if tot >= 30:
            pct = f["faceoffs_won"] / tot
            if pct <= 0.42:
                add(1.2, "faceoffs",
                    f"Faceoffs {f['faceoffs_won']}–{f['faceoffs_lost']} "
                    f"({pct:.0%}) — you started most shifts chasing.")
            elif pct >= 0.58:
                add(1.2, "faceoffs",
                    f"Faceoffs {f['faceoffs_won']}–{f['faceoffs_lost']} "
                    f"({pct:.0%}) — possession started with you.")

    # 6. Lever mismatch vs opponent systems (resolved multipliers).
    try:
        # Resolved profiles keep this perspective-correct for either
        # home or away focus (matchup_modifiers is home/away ordered).
        rf = tx.resolve_team_tactics(focus_team)
        ro = tx.resolve_team_tactics(opp_team)
        my_edge = rf["attack"] * ro["defense"]
        their_edge = ro["attack"] * rf["defense"]
        if their_edge - my_edge >= 0.04:
            add(1.4, "levers",
                f"System-on-system, their structure taxed you: your "
                f"attack edge resolved to {my_edge:.2f} vs their "
                f"{their_edge:.2f} (attack x opponent defense, "
                "familiarity/fit included).",
                "See lever costs below — the categories paying the "
                "most for the least are the change candidates.")
        fam = _f(getattr(focus_team, "tactics_familiarity", 85), 85)
        if fam < 55:
            add(1.3, "levers",
                f"Familiarity is only {fam:.0f}/100 — every system "
                "edge is muted while the room learns it. Judging the "
                "system now judges the transition, not the system.")
    except Exception:
        pass

    if not items:
        items.append({"weight": 0.5, "kind": "even",
                      "text": ("Nothing structural separated the teams "
                               "in the recorded data — entries, chance "
                               "quality and matchups were all within "
                               "noise. The score was the story."),
                      "adjustment": ""})
    items.sort(key=lambda x: -x["weight"])
    # Losing: lead with causes. Winning: lead with what worked, but
    # keep the warnings (matchup losses etc.) visible after.
    return items[:6]


# ----------------------------------------------------------------------
# Extractors per generator.
# ----------------------------------------------------------------------

def report_from_sim(sim, home_team, away_team, generator=None,
                    focus_name=None, date=None):
    """Build from a finished sim object of any generator."""
    hn, an = _name(home_team), _name(away_team)
    cls = type(sim).__name__
    gen = generator or {"SpatialHockeySim": "spatial",
                        "GameSim": "full",
                        "AdvancedGameSim": "quick"}.get(cls, cls)
    home_stats = dict((getattr(sim, "team_stats", None) or {}).get(hn) or {})
    away_stats = dict((getattr(sim, "team_stats", None) or {}).get(an) or {})
    if gen == "spatial":
        for side, stats in (("home", home_stats), ("away", away_stats)):
            stats.setdefault("entries",
                             (getattr(sim, "entries", {}) or {}).get(side))
            stats.setdefault("controlled_entries",
                             (getattr(sim, "controlled_entries", {}) or {})
                             .get(side))
            stats.setdefault("dump_entries",
                             (getattr(sim, "dump_entries", {}) or {}).get(side))
            stats.setdefault("xg_for",
                             (getattr(sim, "xg_for", {}) or {}).get(side))
            stats.setdefault("shots_on_goal",
                             (getattr(sim, "shots", {}) or {}).get(side))
            # Grade mix from per-shot xg bands recorded on the sim.
            grades = (getattr(sim, "_shot_grades", {}) or {}).get(side)
            if grades:
                for g in ("a", "b", "c"):
                    stats.setdefault(f"grade_{g}_shots", grades.get(g, 0))
    if gen == "quick":
        # Aggregate the recorded shot log (grade/xg per attempt).
        for name, stats in ((hn, home_stats), (an, away_stats)):
            shots = [s for s in (getattr(sim, "_analytics_shots", None)
                                 or []) if s.get("team") == name]
            if shots:
                stats.setdefault("xg_for",
                                 round(sum(_f(s.get("xg")) for s in shots), 2))
                for g in ("A", "B", "C"):
                    stats.setdefault(
                        f"grade_{g.lower()}_shots",
                        sum(1 for s in shots if s.get("grade") == g))
    rows = matchups_from_table(getattr(sim, "_matchup_chances", None))
    # Item 8: commentary counts/highlights from the sim's ledger
    # (spatial/GameSim), else its enriched event log; legacy quick
    # records neither and reports commentary unavailable.
    commentary = None
    try:
        import commentary_micro_events as _cme_rep
        _led = getattr(sim, "micro_event_ledger", None)
        if _led is not None:
            commentary = _cme_rep.ledger_summary(_led)
        elif getattr(sim, "event_log", None):
            commentary = _cme_rep.feed_summary(sim.event_log)
    except Exception:
        commentary = None
    return build_report(
        home_team, away_team,
        getattr(sim, "home_score", home_stats.get("goals_for", 0)),
        getattr(sim, "away_score", away_stats.get("goals_for", 0)),
        home_stats, away_stats, rows, generator=gen,
        focus_name=focus_name, date=date, commentary=commentary)


def report_from_bulk(result, home_team, away_team, focus_name=None,
                     date=None):
    sides = (result or {}).get("sides") or {}
    hn, an = _name(home_team), _name(away_team)
    def stats(name):
        side = sides.get(name)
        return dict(getattr(side, "team_stats", {}) or {})
    score = (result or {}).get("score") or (0, 0)
    commentary = (result or {}).get("commentary")
    if not commentary and (result or {}).get("events"):
        try:
            import commentary_micro_events as _cme_bulk_rep
            commentary = _cme_bulk_rep.feed_summary(result["events"])
        except Exception:
            commentary = None
    return build_report(home_team, away_team, score[0], score[1],
                        stats(hn), stats(an),
                        (result or {}).get("matchups") or [],
                        generator="bulk", focus_name=focus_name, date=date,
                        commentary=commentary)


def report_from_game_result(result, focus_name=None):
    """Stored report if present; else rebuild from recorded team_stats."""
    stored = (result or {}).get("tactical_report")
    if isinstance(stored, dict) and stored.get("version") == 1:
        if not (stored.get("commentary") or {}).get("available") \
                and (result or {}).get("commentary"):
            stored["commentary"] = _commentary_block(
                result["commentary"])
        if focus_name is None or stored.get("focus_name") == focus_name:
            return stored
        # Rebuild in the requested perspective from the stored lines.
        return build_report(
            stored["home_name"], stored["away_name"],
            stored["home_score"], stored["away_score"],
            _denormalize(stored, stored["focus_home"]),
            _denormalize(stored, not stored["focus_home"]),
            _stored_matchup_rows(stored),
            generator=stored.get("generator", "recorded"),
            focus_name=focus_name, date=stored.get("date"),
            commentary=stored.get("commentary"))
    home = (result or {}).get("home_team")
    away = (result or {}).get("away_team")
    ts = (result or {}).get("team_stats") or {}
    return build_report(
        home, away, (result or {}).get("home_score", 0),
        (result or {}).get("away_score", 0),
        ts.get(_name(home)) or {}, ts.get(_name(away)) or {},
        (result or {}).get("matchup_rows") or [],
        generator=(result or {}).get("generator", "recorded"),
        focus_name=focus_name, date=(result or {}).get("date"),
        commentary=(result or {}).get("commentary"))


def _denormalize(stored, want_home):
    """Stored focus/opp line -> raw-ish stats for the requested side."""
    s = stored["focus"] if (stored["focus_home"] == want_home) \
        else stored["opp"]
    return {"goals_for": s.get("goals"), "shots_on_goal": s.get("shots"),
            "shot_attempts": s.get("attempts"), "entries": s.get("entries"),
            "controlled_entries": s.get("controlled_entries"),
            "dump_entries": s.get("dump_entries"),
            "expected_goals_for": s.get("xg"),
            "grade_a_shots": s.get("grade_a"),
            "grade_b_shots": s.get("grade_b"),
            "grade_c_shots": s.get("grade_c"),
            "power_play_opportunities": s.get("pp_opp"),
            "power_play_goals": s.get("pp_goals"),
            "penalty_kill_opportunities": s.get("pk_opp"),
            "penalty_kill_goals_against": s.get("pk_goals_against"),
            "faceoffs_won": s.get("faceoffs_won"),
            "faceoffs_lost": s.get("faceoffs_lost"),
            "hits": s.get("hits"), "saves": s.get("saves"),
            "shots_against": s.get("shots_against"),
            "goals_by_strength": s.get("goals_by_strength") or {}}


def _stored_matchup_rows(stored):
    rows = []
    for r in stored.get("matchups") or []:
        if stored["focus_home"]:
            rows.append({"home_line": r["my_line"],
                         "away_line": r["their_line"],
                         "hd_for": r["hd_for"],
                         "hd_against": r["hd_against"],
                         "md_for": r["md_for"],
                         "md_against": r["md_against"],
                         "goals_for": r["goals_for"],
                         "goals_against": r["goals_against"]})
        else:
            rows.append({"home_line": r["their_line"],
                         "away_line": r["my_line"],
                         "hd_for": r["hd_against"],
                         "hd_against": r["hd_for"],
                         "md_for": r["md_against"],
                         "md_against": r["md_for"],
                         "goals_for": r["goals_against"],
                         "goals_against": r["goals_for"]})
    return rows


def attach_to_result(result, focus_name=None):
    """Stamp a report onto a game_result dict (idempotent, never raises)."""
    try:
        if not isinstance(result, dict):
            return None
        if isinstance(result.get("tactical_report"), dict):
            return result["tactical_report"]
        rep = report_from_game_result(result, focus_name=focus_name)
        result["tactical_report"] = rep
        return rep
    except Exception:
        return None
