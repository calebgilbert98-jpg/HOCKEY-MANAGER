# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Prospect world: the living league pyramid that produces prospects.

Lane E v102 (Caleb: "Prospect depth isnt even close. Need bunch other
leagues like EHM does produce prospects" + EHM detail levels).

Before this module the draft pool was dealt from thin air each summer:
336 kids (224 picks + 112 undrafted) with a junior-league label, no
club, no season, no stats, no development until an NHL club owned
their rights; the only other inflow was 4-8 Euro free agents a year.
The pipeline leagues (OHL..DEL) existed but only NHL-owned prospects
played in them, on fictional clubs with no other roster.

This module is the missing population:

- Cohorts: every year an age-16 intake enters the world -- a CORE
  cohort (336, the existing draft-quality grade distribution, so the
  NHL-calibre inflow the steady-state stock was tuned around does not
  move) plus a DEPTH cohort (~560, overwhelmingly C-/D/F ceilings:
  the junior/Euro/minor-league rank and file EHM tracks and this game
  did not). Depth kids are real players with clubs, stats and
  development; a few carry hidden-gem true grades, most wash out.
- Leagues: assignment by nationality/age/quality across the full
  pyramid in pipeline_leagues (CHL, CJHL, USHL, NAHL, NCAA, Euro
  junior J20/U20FIN/MHL/CZE-U20, Euro pro SHL..ICEHL + second
  divisions Allsvenskan/Mestis/VHL, ECHL). Core kids land in top
  leagues, depth kids mostly a tier down -- league quality is earned
  by the pool, not dealt.
- Living seasons: unowned pool players accrue stats/development
  exactly like owned prospects. Detail level decides the cost
  (sim_detail_levels): enhanced leagues play game-by-game on club
  fixture days; view-only/background leagues accrue in one weekly
  aggregate batch. Default view-only everywhere.
- Draft: build_draft_pool() promotes the top 336 draft-eligible
  world players (ranked on displayed grade + current ability, the
  existing calculate_draft_ranking) into league.draft_prospects.
  Non-promoted eligible kids stay in the world and re-enter next
  year; aged-out kids become free agents (existing AI signing path)
  or are released to the background. Old saves with no world pool
  fall back to the old fresh generate_draft_class and seed future
  cohorts, so nothing breaks mid-career.
- Aging: offseason() runs the farm evaluator + age_one_year for the
  world pool (League.end_of_season already does draft/undrafted
  pools; a per-player season stamp prevents double-aging when a kid
  migrates between lists), then deals the new intake.

Guardrails honoured: no attribute editing (generation/development go
through create_prospect / pipeline_live weekly texture /
age_one_year only), no composite ratings in any sim decision
(ranking uses displayed grade + overall, as the draft board already
did), hidden true grade is never read for assignment/ranking/signing
decisions -- only displayed grade and current overall.

Persistence: players live in league.prospect_world_pool (serialized
by save_load_system like draft_prospects); module state (intake
stamps, club counters, weekly cadence) is plain JSON in
revolutionary_state['prospect_world'].
"""

from __future__ import annotations

import math
import random
import zlib
from collections import Counter
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from world_leagues import codes_on

__all__ = [
    "CORE_COHORT", "DEPTH_COHORT", "DEPTH_DISTRIBUTION", "POOL_CAP",
    "ensure_state", "pool", "seed_initial", "generate_cohort",
    "league_for", "stamp_player", "tick_day", "weekly_batch",
    "offseason", "build_draft_pool", "summary",
    "ai_signing_candidates", "catalogue",
]

VERSION = 1
CORE_COHORT = 336          # = old fresh class size; inflow unchanged
DEPTH_COHORT = 560         # rank-and-file per intake year
POOL_CAP = 4400            # hard cap; lowest depth released past it
INTAKE_AGE = 16

# Depth ceilings: mostly not NHL players. B- or better ~1.5% (a few
# late bloomers per cohort, before hidden-gem bumps at promotion);
# the core cohort carries the tuned NHL-calibre inflow on its own.
DEPTH_DISTRIBUTION = {
    "B-": 0.015, "C+": 0.085, "C": 0.24, "C-": 0.28,
    "D": 0.24, "F": 0.14,
}

_GRADE_IDX = {g: i for i, g in enumerate(
    ["F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+", "A-", "A", "A+"])}

# League assignment weights by nationality group. (league, weight) at
# core quality; depth kids shift one tier down via _DEPTH_SHIFT.
_ROUTES: Dict[str, List[Tuple[str, float]]] = {
    "Canada": [("OHL", 3), ("WHL", 3), ("QMJHL", 3), ("CJHL", 2),
               ("USHL", 0.5), ("NCAA", 0.5)],
    "USA": [("USHL", 4), ("NAHL", 2), ("NCAA", 2), ("OHL", 1),
            ("WHL", 0.5)],
    "Sweden": [("J20", 4), ("SHL", 2), ("Allsvenskan", 2)],
    "Finland": [("U20FIN", 4), ("Liiga", 2), ("Mestis", 2)],
    "Russia": [("MHL", 5), ("KHL", 1.5), ("VHL", 1.5)],
    "Czechia": [("CZE-U20", 4), ("CZE", 3)],
    "Slovakia": [("SVK-U20", 3), ("SVK", 2), ("CZE", 1), ("ICEHL", 1)],
    "Switzerland": [("U20-Elit", 3), ("NL", 3)],
    "Germany": [("DNL", 3), ("DEL", 3)],
    "Latvia": [("LAT", 3), ("MHL", 2), ("KHL", 1)],
    "Austria": [("ICEHL", 5)],
    "Slovenia": [("ICEHL", 5)],
    "Hungary": [("Erste", 3), ("ICEHL", 2)],
    "Norway": [("NOR", 3), ("J20", 2), ("Allsvenskan", 1)],
    "Denmark": [("DEN", 3), ("J20", 2), ("Allsvenskan", 1)],
    "France": [("Magnus", 3), ("NL", 2)],
    "Belarus": [("BLR", 3), ("MHL", 2), ("KHL", 1)],
    "Kazakhstan": [("KAZ", 3), ("MHL", 2), ("KHL", 1)],
    "Ukraine": [("UKR", 3), ("SVK", 1), ("ICEHL", 1)],
    "Italy": [("AlpsHL", 3), ("ICEHL", 2)],
    "Great Britain": [("EIHL", 5)],
    "Japan": [("ALIH", 5)],
    "Netherlands": [("BeNe", 4), ("DEL2", 1)],
    "Lithuania": [("LAT", 4), ("MHL", 1)],
    "Poland": [("PHL", 4), ("CZE-U20", 1)],
}
_DEFAULT_ROUTE = [("OHL", 2), ("WHL", 2), ("QMJHL", 2), ("USHL", 1),
                  ("ICEHL", 1)]

# Where a depth (or young) kid plays instead of the top league.
_DEPTH_SHIFT = {
    "OHL": "CJHL", "WHL": "CJHL", "QMJHL": "CJHL", "USHL": "NAHL",
    "NCAA": "NAHL", "SHL": "Allsvenskan", "Liiga": "Mestis",
    "KHL": "VHL", "CZE": "CZE-U20", "NL": "U20-Elit", "DEL": "DNL",
    "SVK": "SVK-U20",
}
_JUNIOR_LEAGUES = {"OHL", "WHL", "QMJHL", "USHL", "CJHL", "NAHL",
                   "J20", "U20FIN", "MHL", "CZE-U20", *codes_on("juniors")}
# The junior leagues that are their nation's development tier.
_EURO_JUNIOR = {"J20", "U20FIN", "MHL", "CZE-U20", "DNL", "U20-Elit",
                "SVK-U20"}
# Where a depth player of 21 or more plays instead of the top league.
_PRO_DEPTH_SHIFT = {
    "SHL": "Allsvenskan", "Allsvenskan": "HockeyEttan", "Liiga": "Mestis",
    "KHL": "VHL", "CZE": "CZE2", "NL": "SL", "DEL": "DEL2",
    "SVK": "AlpsHL", "ICEHL": "AlpsHL",
}
_PRO_LEAGUES = {"SHL", "Liiga", "KHL", "NL", "DEL", "CZE", "SVK",
                "ICEHL", "Allsvenskan", "Mestis", "VHL", "ECHL",
                *codes_on("europe"), *codes_on("minor")}


def catalogue() -> List[Dict[str, Any]]:
    """League catalogue for UI/report: code, name, route, clubs, par,
    games, detail default. Derived from pipeline_leagues.LEAGUES."""
    import pipeline_leagues as plg
    out = []
    for code, spec in plg.LEAGUES.items():
        out.append({
            "code": code, "name": spec["name"], "route": spec["route"],
            "clubs": len(spec["clubs"]), "games": spec["games"],
            "par": spec["par"], "trophy": spec["trophy"],
            "detail_default": "view_only",
        })
    return out


# ---------------------------------------------------------------------------
# State / pool access
# ---------------------------------------------------------------------------

def ensure_state(league) -> Dict[str, Any]:
    try:
        import revolutionary_systems as _rs
        root = _rs.ensure_state(league)
    except Exception:
        root = getattr(league, "revolutionary_state", None)
        if not isinstance(root, dict):
            root = {}
            try:
                league.revolutionary_state = root
            except Exception:
                pass
    st = root.get("prospect_world")
    if not isinstance(st, dict) or st.get("version") != VERSION:
        st = {"version": VERSION, "seeded": False,
              "last_weekly": None, "last_offseason": None,
              "club_counter": {}, "metrics": {
                  "intake_core": 0, "intake_depth": 0, "promoted": 0,
                  "released": 0, "to_free_agency": 0,
                  "weekly_batches": 0, "enhanced_games": 0}}
        root["prospect_world"] = st
    st.setdefault("metrics", {})
    st.setdefault("club_counter", {})
    return st


def pool(league) -> List[Any]:
    """The world pool list (created on the league if absent)."""
    p = getattr(league, "prospect_world_pool", None)
    if not isinstance(p, list):
        p = []
        try:
            league.prospect_world_pool = p
        except Exception:
            pass
    return p


def _owned_players(league) -> List[Any]:
    """Everybody under a club's roof, and the free agents."""
    out = list(getattr(league, "free_agents", None) or [])
    for club in getattr(league, "teams", None) or []:
        for shelf in ("roster", "ahl_roster", "prospects"):
            out.extend(getattr(club, shelf, None) or [])
    return out


def _everyone(league) -> List[Any]:
    """Anybody a new kid could be mistaken for."""
    return _unowned_players(league) + _owned_players(league)


def _unowned_players(league) -> List[Any]:
    """World + draft + undrafted pools, deduped by identity."""
    seen, out = set(), []
    for attr in ("prospect_world_pool", "draft_prospects",
                 "undrafted_pool"):
        for p in list(getattr(league, attr, None) or []):
            if id(p) not in seen:
                seen.add(id(p))
                out.append(p)
    return out


# ---------------------------------------------------------------------------
# League assignment + stamping
# ---------------------------------------------------------------------------

def league_for(player, rng: random.Random = random) -> str:
    """Age/nationality/quality-appropriate league for a pool player.

    Reads displayed grade + age + nationality only (never the hidden
    true grade). Core-quality kids (B- or better displayed, or core
    track) play up; depth kids and 16-year-olds play a tier down;
    21+ turn pro (ECHL/Euro pro); junior leagues age out at 21.
    """
    age = int(getattr(player, "age", 18) or 18)
    nat = str(getattr(player, "nationality", "") or "")
    grade = str(getattr(player, "potential_grade", "C") or "C").strip()
    track = str(getattr(player, "world_track", "") or "")
    core_quality = track == "core" or _GRADE_IDX.get(grade, 4) >= 6
    options = _ROUTES.get(nat, _DEFAULT_ROUTE)
    leagues = [lg for lg, _w in options]
    weights = [w for _lg, w in options]
    code = rng.choices(leagues, weights=weights, k=1)[0]
    if age >= 21:
        # Turn pro: NA kids to the ECHL (AHL is org-owned), Euros to
        # their men's league (depth tier if not core quality).
        if nat in ("Canada", "USA"):
            if core_quality:
                return "ECHL"
            return rng.choices(("ECHL", "SPHL", "FPHL"),
                               weights=(5, 3, 2), k=1)[0]
        if code in _JUNIOR_LEAGUES:
            code = {"J20": "Allsvenskan", "U20FIN": "Mestis",
                    "MHL": "VHL", "CZE-U20": "CZE", "DNL": "DEL",
                    "U20-Elit": "NL", "SVK-U20": "SVK"}.get(code, "ICEHL")
        if not core_quality:
            code = _PRO_DEPTH_SHIFT.get(code, code)
        return code
    if age == 20 and code == "USHL":
        code = "NCAA"
    if age >= 19 and nat == "USA" and code in ("USHL", "NAHL") \
            and core_quality:
        code = "NCAA"
    if not core_quality:
        # Depth: split between the top league's bottom lines and a
        # tier down (real CHL rosters are mostly depth kids; CJHL/
        # NAHL/Allsvenskan carry the rest). Euro junior leagues ARE
        # the development tier for their nations -- no shift.
        if code not in _EURO_JUNIOR and rng.random() < 0.55:
            code = _DEPTH_SHIFT.get(code, code)
            if code == "NAHL" and rng.random() < 0.35:
                code = "NCDC"
    elif age <= 16 and code in ("SHL", "Liiga", "KHL", "CZE", "NCAA",
                                 "DEL", "NL", "SVK"):
        # 16-year-old core kids start in junior, not men's/college.
        code = {"SHL": "J20", "Liiga": "U20FIN", "KHL": "MHL",
                "CZE": "CZE-U20", "NCAA": "USHL", "DEL": "DNL",
                "NL": "U20-Elit", "SVK": "SVK-U20"}[code]
    return code


def _route_of(code: str) -> str:
    import pipeline_leagues as plg
    spec = plg.LEAGUES.get(code) or {}
    return spec.get("route", "juniors")


def stamp_player(league, player, code: Optional[str] = None,
                 rng: random.Random = random) -> Dict[str, Any]:
    """Stamp pipeline_state (route/league/club/role) on a pool player.

    Club assignment is balanced round-robin per league via a counter
    in module state (assign_club's load scan is O(pool) per player --
    fine for org prospects, quadratic at world scale). An existing
    club in the same league is kept (continuity).
    """
    import pipeline_leagues as plg
    import pipeline_live as pl
    if code is None or code not in plg.LEAGUES:
        code = league_for(player, rng)
    st = pl.player_state(player)
    route = _route_of(code)
    changed = st.get("league") != code
    st["route"], st["league"] = route, code
    try:
        player.playing_where = code
        player.junior_league = code
        player.farm_league = code
    except Exception:
        pass
    by_league = st.get("club_by_league")
    if not isinstance(by_league, dict):
        by_league = {}
        st["club_by_league"] = by_league
    club = by_league.get(code)
    if club not in {c["id"] for c in plg.LEAGUES[code]["clubs"]}:
        clubs = plg._season_clubs(plg._league_state(league, code)[2], code)
        state = ensure_state(league)
        counter = state["club_counter"]
        n = int(counter.get(code, 0))
        club = clubs[n % len(clubs)]["id"]
        counter[code] = n + 1
        by_league[code] = club
    st["club"] = club
    st["club_name"] = plg._club(league, code, club)["full"]
    if changed or not st.get("minutes"):
        # Role from displayed grade + age vs league par (the same
        # current-ability target create_prospect deals to), avoiding
        # an overall_rating() per stamp at world scale. Weekly batch
        # refreshes core roles from real overall/form.
        grade = str(getattr(player, "potential_grade", "C") or "C")
        approx = {"A+": 68, "A": 65, "A-": 62, "B+": 60, "B": 57,
                  "B-": 54, "C+": 51, "C": 48, "C-": 45, "D": 40,
                  "F": 36}.get(grade, 48)
        approx += max(0, int(getattr(player, "age", 18) or 18) - 18) * 2
        par = float(pl._env(code).get("par", 58))
        edge = approx - par
        role = ("star" if edge >= 7 else "top" if edge >= 3 else
                "middle" if edge >= -3 else "depth" if edge >= -8
                else "scratch")
        pl._stamp_role(player, st, role)
    return st


# ---------------------------------------------------------------------------
# Cohort generation
# ---------------------------------------------------------------------------

def _unique_names(players, existing):
    """No two pool players share a full name (draft-class rule, world
    scale). Bounded re-rolls, then Jr./II suffixes."""
    from draft_generator import get_random_name
    used = {(getattr(p, "first_name", ""), getattr(p, "last_name", ""))
            for p in existing}
    for p in players:
        key = (p.first_name, p.last_name)
        for _ in range(8):
            if key not in used:
                break
            p.first_name, p.last_name = get_random_name(p.nationality)
            key = (p.first_name, p.last_name)
        if key in used:
            for sfx in ("Jr.", "II", "III", "IV"):
                cand = (key[0], f"{key[1]} {sfx}")
                if cand not in used:
                    p.last_name = cand[1]
                    key = cand
                    break
            else:
                n = 2
                while (key[0], f"{key[1]} {n}") in used:
                    n += 1
                p.last_name = f"{key[1]} {n}"
                key = (key[0], p.last_name)
        used.add(key)


def generate_cohort(league, age: int, anchor_year: int,
                    core_n: int = 0, depth_n: int = 0,
                    quality: str = "Normal",
                    rng: random.Random = random) -> List[Any]:
    """Deal one cohort into the world pool (stamped, club-assigned).

    anchor_year is the year the cohort is `age` on Sept 15 (the
    create_prospect birthdate anchor); first draft eligibility is
    anchor_year + (18 - age). Getting this backwards deals
    13-year-olds labelled 16 -- pinned by the steady-state test.
    """
    from draft_generator import (DRAFT_QUALITY_DISTRIBUTIONS,
                                 POTENTIAL_DISTRIBUTION, create_prospect)
    core_dist = DRAFT_QUALITY_DISTRIBUTIONS.get(
        quality, POTENTIAL_DISTRIBUTION)
    out = []
    for track, n, dist in (("core", core_n, core_dist),
                           ("depth", depth_n, DEPTH_DISTRIBUTION)):
        for _ in range(max(0, int(n))):
            # 21+ in a draft window is European-only (NA age-out at
            # 20); create_prospect rightly raises otherwise.
            nat = None
            if age >= 21:
                nat = rng.choices(
                    ["Sweden", "Finland", "Russia", "Czechia",
                     "Slovakia", "Switzerland", "Germany", "Latvia"],
                    weights=[8, 6, 6, 3, 2, 2, 2, 1.5], k=1)[0]
            p = create_prospect(age=age, nationality=nat,
                                potential_distribution=dist,
                                draft_year=anchor_year)
            p.world_track = track
            p.world_cohort_year = anchor_year + max(0, 18 - age)
            p.team_name = "Free Agent"     # unowned, like any draft prospect
            out.append(p)
    _unique_names(out, _everyone(league))
    for p in out:
        stamp_player(league, p, rng=rng)
    pool(league).extend(out)
    state = ensure_state(league)
    state["metrics"]["intake_core"] = int(
        state["metrics"].get("intake_core", 0)) + core_n
    state["metrics"]["intake_depth"] = int(
        state["metrics"].get("intake_depth", 0)) + depth_n
    return out


def seed_initial(league, season_year: int = 2026,
                 quality: str = "Normal") -> Dict[str, Any]:
    """Bootstrap the pyramid at career start (idempotent).

    The initial draft_prospects pool already carries core kids aged
    16-20; seed depth cohorts at every age plus core top-ups so the
    16- and 17-year-old classes reach a full core cohort, and stamp
    the existing draft pool into leagues/clubs so they play a real
    season before their draft. First eligible draft is season+1.
    """
    state = ensure_state(league)
    if state.get("seeded") and pool(league):
        return {"seeded": False, "pool": len(pool(league))}
    draft_pool = list(getattr(league, "draft_prospects", None) or [])
    # Integrator fix v102: the pre-existing draft pool can itself
    # carry duplicate full names (create_prospect does not dedupe);
    # rename later duplicates so the world-wide uniqueness rule
    # holds from day one (seeded proof: 23 dups in the initial pool).
    _unique_names(draft_pool, _owned_players(league))
    for p in draft_pool:
        if not getattr(p, "world_track", ""):
            p.world_track = "core"
        stamp_player(league, p)
    ages = Counter(int(getattr(p, "age", 18) or 18) for p in draft_pool)
    summary = {}
    # (age, depth_n): older depth cohorts thinner (attrition already
    # happened off-screen); 21-22 are Euro/minor-pro depth.
    for age, depth_n in ((16, DEPTH_COHORT), (17, DEPTH_COHORT),
                         (18, DEPTH_COHORT), (19, 420), (20, 300),
                         (21, 180), (22, 120)):
        core_n = 0
        if age in (16, 17):
            core_n = max(0, CORE_COHORT - ages.get(age, 0))
        cohort = generate_cohort(league, age, season_year,
                                 core_n=core_n, depth_n=depth_n,
                                 quality=quality)
        summary[age] = len(cohort)
    state["seeded"] = True
    return {"seeded": True, "cohorts": summary,
            "pool": len(pool(league))}


# ---------------------------------------------------------------------------
# Living seasons: weekly aggregate (view-only/background) + enhanced daily
# ---------------------------------------------------------------------------

def _window(code: str, season: int) -> Tuple[date, date, int]:
    import pipeline_leagues as plg
    start, end = plg._window_dates(code, season)
    return start, end, int(plg.LEAGUES[code]["games"])


def weekly_batch_player(rng, player, st, on_date: date) -> int:
    """One week of stats for a view-only/background player.

    Same production model as pipeline_live._play_game (overall vs
    league par, age curve, role minutes), aggregated over the week's
    expected games instead of rolled game-by-game. Returns GP added.
    Development texture is the caller's job (_weekly_development).
    """
    import pipeline_live as pl
    code = st.get("league") or "OHL"
    season = pl._season_of(on_date)
    start, end, games = _window(code, season)
    if not (start <= on_date <= end):
        return 0
    if int(st.get("injury_days", 0) or 0) > 0:
        return 0
    weeks = max(1.0, (end - start).days / 7.0)
    role = st.get("role", "middle")
    if pl._is_goalie(player):
        start_p = {"star": 0.92, "top": 0.80, "middle": 0.49,
                   "depth": 0.26, "scratch": 0.10}.get(role, 0.49)
        exp_gp = games / weeks * start_p
    else:
        dress_p = 0.35 if role == "scratch" else 0.97
        exp_gp = games / weeks * dress_p
    gp = int(exp_gp) + (1 if rng.random() < exp_gp % 1 else 0)
    if gp <= 0:
        return 0
    env = pl._env(code)
    live = st["live"]
    if live.get("season") != season:
        st["live"] = live = pl._fresh_live(season)
    live["league"] = code
    ovr = pl._overall(player)
    age = int(getattr(player, "age", 19) or 19)
    minutes = pl._ROLE_MINUTES.get(role, 0.9)
    live["gp"] += gp
    if pl._is_goalie(player):
        base_sv = 0.890 + (ovr - float(env["par"])) * 0.0016
        sa = int(round(gp * rng.uniform(24, 34)))
        svp = max(0.820, min(0.960, rng.gauss(base_sv, 0.012)))
        ga = max(0, int(round(sa * (1.0 - svp))))
        live["sa"] += sa
        live["sv"] += sa - ga
        live["ga"] += ga
        win_p = max(0.15, min(0.85, 0.5 + (svp - 0.900) * 6.0))
        wins = sum(1 for _ in range(gp) if rng.random() < win_p)
        live["w"] += wins
        live["l"] += gp - wins
        if ga == 0 and gp:
            live["so"] += 1
        live["last10"] = (live["last10"] + [round(svp, 3)])[-10:]
    else:
        try:
            from prospect_development import _age_scoring_mult
            age_mult = _age_scoring_mult(age)
        except Exception:
            age_mult = 1.0
        exp_ppg = (1.0 + (ovr - float(env["par"])) * 0.055) * age_mult
        exp_ppg = max(0.03, min(2.6, exp_ppg)) * minutes
        pts = pl._poisson(rng, exp_ppg * gp)
        shoot = float(getattr(player, "shooting", 50) or 50)
        pas = float(getattr(player, "passing", 50) or 50)
        goal_share = max(0.25, min(0.60, 0.42 + (shoot - pas) / 400.0))
        goals = sum(1 for _ in range(pts) if rng.random() < goal_share)
        live["g"] += goals
        live["a"] += pts - goals
        live["pts"] += pts
        def_avg = (float(getattr(player, "defensive_awareness", 50) or 50)
                   + float(getattr(player, "checking", 50) or 50)) / 2.0
        pm_exp = (def_avg - (float(env["par"]) - 12)) * 0.016 * gp
        live["plus_minus"] += int(round(rng.gauss(pm_exp, 1.1 * gp ** 0.5)))
        live["pim"] += 2 * sum(1 for _ in range(gp)
                               if rng.random() < 0.14)
        live["last10"] = (live["last10"] + [pts])[-10:]
    # Injury: per-game risk rolled over the week's games (first hit).
    for _ in range(gp):
        days = pl._injury_roll(rng, player, st, st.get("route"),
                               minutes)
        if days:
            st["injury_days"] = int(days)
            st["injury_total"] = int(days)
            try:
                player.is_injured = True
                player.injury_type = ("Upper-body injury" if days < 29
                                      else "Long-term injury")
                player.games_remaining_injured = max(
                    1, math.ceil(days / 3))
            except Exception:
                pass
            break
    return gp


def weekly_batch(league, on_date: date, app=None,
                 rng: Optional[random.Random] = None) -> Dict[str, Any]:
    """Weekly stats+development for every unowned pool player whose
    league is not enhanced (enhanced players already played daily),
    plus development texture for enhanced pool players."""
    import pipeline_leagues as plg
    import pipeline_live as pl
    state = ensure_state(league)
    if rng is None:
        rng = random.Random(f"prospect-world-week-{on_date}")
    report = {"players": 0, "gp": 0, "dev_bumps": 0}
    detail_cache: Dict[str, str] = {}
    fake_state = {"metrics": {}}
    for p in _unowned_players(league):
        try:
            st = getattr(p, "pipeline_state", None)
            if not isinstance(st, dict) or not st.get("league"):
                st = stamp_player(league, p, rng=rng)
            code = st["league"]
            if code not in detail_cache:
                detail_cache[code] = plg.detail_for(league, code, app)
            if detail_cache[code] != "enhanced":
                report["gp"] += weekly_batch_player(rng, p, st, on_date)
            # Role refresh + development texture, same as org
            # prospects. Perf at world scale: core roles refresh
            # monthly, depth development texture runs alternate
            # weeks (their main growth engine is offseason
            # age_one_year, same as org prospects).
            epoch = on_date.toordinal() // 7
            track = getattr(p, "world_track", "") or "core"
            if not st.get("manual") and track == "core" \
                    and epoch % 4 == 0:
                pl._stamp_role(p, st, pl._role_for(p, st["route"], code))
            # crc32, never hash(): str hashes are salted per launch, so
            # the same seed developed different kids every time.
            if track == "core" or (epoch + (zlib.crc32(str(
                    getattr(p, "id", "")).encode()) & 1)) % 2 == 0:
                before = int(st.get("dev_bumps", 0))
                pl._weekly_development(rng, p, st, fake_state,
                                       {"dev_bumps": 0})
                report["dev_bumps"] += int(st.get("dev_bumps", 0)) \
                    - before
            report["players"] += 1
        except Exception:
            continue
    state["last_weekly"] = on_date.isoformat()
    state["metrics"]["weekly_batches"] = int(
        state["metrics"].get("weekly_batches", 0)) + 1
    return report


def tick_day(league, on_date: date, app=None) -> Dict[str, Any]:
    """Daily entry from pipeline_live.daily_tick.

    Enhanced leagues: pool players play on their club's fixture days
    (game-by-game, club context). All leagues: injury recovery.
    Weekly: aggregate batch + development (7-day cadence, catch-up
    safe like pipeline_live's weekly tick).
    """
    import pipeline_leagues as plg
    import pipeline_live as pl
    report = {"enhanced_games": 0, "weekly": None}
    try:
        state = ensure_state(league)
        players = _unowned_players(league)
        if not players:
            return report
        detail_cache: Dict[str, str] = {}
        rng = random.Random(f"prospect-world-day-{on_date}")
        fake_state = pl.ensure_state(league)
        fake_report = {"injuries": [], "moves": [], "signings": [],
                       "expiries": [], "loan_returns": [],
                       "dev_bumps": 0}
        for p in players:
            try:
                st = getattr(p, "pipeline_state", None)
                if not isinstance(st, dict) or not st.get("league"):
                    continue
                if int(st.get("injury_days", 0) or 0) > 0:
                    st["injury_days"] = int(st["injury_days"]) - 1
                    st["live"]["injury_days_lost"] = int(
                        st["live"].get("injury_days_lost", 0)) + 1
                    if st["injury_days"] <= 0:
                        st["injury_days"] = 0
                        p.is_injured = False
                        p.injury_type = "None"
                        p.games_remaining_injured = 0
                    continue
                code = st["league"]
                if code not in detail_cache:
                    detail_cache[code] = plg.detail_for(league, code, app)
                if detail_cache[code] != "enhanced":
                    continue
                ctx = plg.player_game_context(
                    league, p, st, on_date, app=app)
                if ctx is None:
                    continue
                role = st.get("role", "middle")
                if pl._is_goalie(p):
                    start_p = {"star": 0.92, "top": 0.80, "middle": 0.49,
                               "depth": 0.26, "scratch": 0.10}.get(
                                   role, 0.49)
                    if rng.random() >= start_p:
                        continue
                elif role == "scratch" and rng.random() >= 0.35:
                    continue
                pl._play_game(rng, p, st, on_date, fake_report,
                              fake_state, app, None, ctx=ctx)
                report["enhanced_games"] += 1
            except Exception:
                continue
        state["metrics"]["enhanced_games"] = int(
            state["metrics"].get("enhanced_games", 0)) \
            + report["enhanced_games"]
        last = state.get("last_weekly")
        due = True
        if last:
            try:
                due = (on_date - date.fromisoformat(str(last))).days >= 7
            except Exception:
                due = True
        if due:
            report["weekly"] = weekly_batch(league, on_date, app=app)
        return report
    except Exception as exc:
        report["error"] = str(exc)
        return report


# ---------------------------------------------------------------------------
# Offseason: aging, intake, aged-out / cuts
# ---------------------------------------------------------------------------

def _release_or_fa(league, player, summary) -> None:
    """Aged-out pool player: decent ones become free agents (existing
    AI signing path), the rest leave the tracked world."""
    ovr = 0
    try:
        ovr = float(player.overall_rating())
    except Exception:
        pass
    # Threshold + volume: ~600 pool players age out a year; only
    # genuinely signable ones (AHL/ECHL calibre) enter free agency,
    # the rest continue off-screen in Euro/minor leagues. Without
    # this the FA pool floods with 400+ depth kids a year.
    if ovr >= 66 and summary.get("to_free_agency", 0) < 50:
        player.team_name = "Free Agent"
        player.rights_team = ""
        fa = getattr(league, "free_agents", None)
        if isinstance(fa, list) and player not in fa:
            fa.append(player)
        summary["to_free_agency"] += 1
    else:
        summary["released"] += 1


def offseason(league, season_year: int, quality: str = "Normal",
              rng: random.Random = random) -> Dict[str, Any]:
    """Age the world pool, deal the intake, route aged-out players.

    Idempotent per season_year. season_year is the season just ended
    (2026 = 2026-27); the intake's first draft is season_year+3
    (age 16 now, 18 at that draft). Draft/undrafted pools are aged
    by League.end_of_season -- the world_aged_season stamp stops a
    migrated player aging twice in one summer.
    """
    state = ensure_state(league)
    summary = {"aged": 0, "intake": 0, "released": 0,
               "to_free_agency": 0, "skipped": None}
    if state.get("last_offseason") == int(season_year):
        summary["skipped"] = "already_done"
        return summary
    try:
        import prospect_development as pd
    except Exception:
        pd = None
    keep = []
    for p in pool(league):
        try:
            if getattr(p, "world_aged_season", None) != int(season_year):
                if pd is not None and int(getattr(p, "age", 99) or 99) < 27:
                    st = getattr(p, "pipeline_state", None) or {}
                    pd.process_prospect_offseason(
                        p, league=st.get("league"), rng=rng)
                p.age_one_year()
                p.world_aged_season = int(season_year)
                summary["aged"] += 1
            age = int(getattr(p, "age", 99) or 99)
            nat = str(getattr(p, "nationality", "") or "")
            # Aged out of draft eligibility and not promoted: NA at
            # 21, Euro at 23. Depth kids who are clearly not turning
            # pro leave at 21 to keep the pool honest-sized.
            # NA kids age out of the draft at 21 but the ECHL is
            # full of 21-22-year-old undrafted depth: keep decent
            # ones in the world (minor-pro track, AI-signable),
            # release/FA the rest. Everyone routes out at 23.
            aged_out = age >= 23 or (
                age >= 21 and nat in ("Canada", "USA")
                and float(p.overall_rating()) < 52)
            depth_done = age >= 21 and getattr(p, "world_track", "") \
                == "depth" and float(p.overall_rating()) < 55 \
                and nat not in ("Canada", "USA")
            if aged_out or depth_done:
                _release_or_fa(league, p, summary)
                continue
            # League can change with age (junior -> pro, USHL -> NCAA).
            stamp_player(league, p, code=league_for(p, rng), rng=rng)
            keep.append(p)
        except Exception:
            keep.append(p)
    league.prospect_world_pool = keep
    # Intake is 16 in the fall after this offseason (anchor
    # season_year+1), first draft-eligible at 18 in season_year+3.
    intake = generate_cohort(league, INTAKE_AGE, int(season_year) + 1,
                             core_n=CORE_COHORT, depth_n=DEPTH_COHORT,
                             quality=quality, rng=rng)
    summary["intake"] = len(intake)
    # Pool cap: release lowest-overall depth players past the cap.
    current = pool(league)
    if len(current) > POOL_CAP:
        depth = sorted(
            (p for p in current
             if getattr(p, "world_track", "") == "depth"),
            key=lambda p: float(p.overall_rating()))
        excess = len(current) - POOL_CAP
        drop = {id(p) for p in depth[:excess]}
        league.prospect_world_pool = [p for p in current
                                      if id(p) not in drop]
        summary["released"] += len(drop)
    state["last_offseason"] = int(season_year)
    for k in ("released", "to_free_agency"):
        state["metrics"][k] = int(state["metrics"].get(k, 0)) \
            + summary[k]
    summary["pool"] = len(pool(league))
    return summary


# ---------------------------------------------------------------------------
# Draft pool promotion
# ---------------------------------------------------------------------------

def build_draft_pool(league, draft_year: int, quality: str = "Normal",
                     reentries: Optional[List[Any]] = None,
                     target: int = CORE_COHORT,
                     rng: random.Random = random) -> List[Any]:
    """Promote the top `target` eligible world players to the draft.

    Candidates: world pool + current draft pool + undrafted pool
    (eligible for draft_year), ranked by calculate_draft_ranking
    (displayed grade + current ability). Re-entries (rights-lapsed
    org prospects) fold in first, as the old generator did.
    Non-promoted candidates return to the world pool; aged-out
    candidates route to free agency/release. Shortfall (old save,
    first years) is filled with fresh generate_draft_class prospects
    and future cohorts are seeded so the world exists next year.
    """
    from draft_generator import (calculate_draft_ranking,
                                 generate_draft_class, is_draft_eligible)
    state = ensure_state(league)
    reentries = [p for p in (reentries or [])
                 if is_draft_eligible(getattr(p, "birth_date", ""),
                                      getattr(p, "nationality", ""),
                                      draft_year)]
    reentry_ids = {id(p) for p in reentries}
    candidates, rest = [], []
    for p in _unowned_players(league):
        if id(p) in reentry_ids:
            continue
        if is_draft_eligible(getattr(p, "birth_date", ""),
                             getattr(p, "nationality", ""), draft_year):
            candidates.append(p)
        else:
            rest.append(p)
    for p in candidates:
        # Overager discount: scouts pay for projection, not for being
        # two years older than the class. Without it the first
        # world-produced class (three eligible core cohorts at once)
        # promotes a surplus of 19/20-year-olds and inflates the
        # NHL-calibre inflow above the tuned band.
        p.draft_ranking = calculate_draft_ranking(p) - max(
            0, int(getattr(p, "age", 18) or 18) - 18) * 3.5
    candidates.sort(key=lambda p: p.draft_ranking, reverse=True)
    take = max(0, int(target) - len(reentries))
    # Cohort quotas reproduce the old class age mix (72% first-year
    # eligible / 18% second / 7% third / 3% Euro overage) and stop
    # stacked eligible cohorts -- notably the initial pool, which
    # deals several core cohorts at once -- from inflating the
    # NHL-calibre inflow in a single class. Within each cohort the
    # ranking decides; shortfalls fill from the remaining board.
    from draft_generator import age_on_sept15
    groups: Dict[int, List[Any]] = {}
    for p in candidates:
        age15 = age_on_sept15(getattr(p, "birth_date", ""), draft_year)
        years_eligible = max(0, (age15 or 18) - 18)
        groups.setdefault(min(years_eligible, 3), []).append(p)
    quotas = {0: 0.72, 1: 0.18, 2: 0.07, 3: 0.03}
    promoted, promoted_ids = [], set()
    for years_eligible, share in quotas.items():
        group = groups.get(years_eligible, [])
        for p in group[:int(round(take * share))]:
            promoted.append(p)
            promoted_ids.add(id(p))
    if len(promoted) < take:
        for p in candidates:
            if len(promoted) >= take:
                break
            if id(p) not in promoted_ids:
                promoted.append(p)
                promoted_ids.add(id(p))
    leftover = [p for p in candidates if id(p) not in promoted_ids]
    # Leftover eligible kids stay in the world (re-enter next year);
    # rest includes future cohorts. Aged-out rest routes out.
    summary = {"released": 0, "to_free_agency": 0}
    world = []
    for p in leftover + rest:
        age = int(getattr(p, "age", 18) or 18)
        nat = str(getattr(p, "nationality", "") or "")
        if age >= 23 or (age >= 21 and nat in ("Canada", "USA")
                         and float(p.overall_rating()) < 52):
            _release_or_fa(league, p, summary)
        else:
            world.append(p)
    league.prospect_world_pool = world
    out = list(reentries) + promoted
    if len(out) < int(target):
        # Old save / thin world: fresh fill (old behaviour) + seed
        # future cohorts so next year's class comes from the world.
        fill = generate_draft_class(int(target) - len(out),
                                    quality=quality,
                                    draft_year=draft_year)
        for p in fill:
            p.world_track = "core"
            stamp_player(league, p, rng=rng)
        out.extend(fill)
        if not state.get("seeded"):
            seed_initial(league, season_year=int(draft_year) - 1,
                         quality=quality)
    # Stamp promoted like generate_draft_class stamps a fresh class:
    # rank order, hype decay, hidden true grade by round (gem table).
    out.sort(key=lambda p: getattr(p, "draft_ranking", 0) or 0,
             reverse=True)
    try:
        import prospect_development as pd
    except Exception:
        pd = None
    for i, p in enumerate(out):
        p.draft_year = int(draft_year)
        if not getattr(p, "draft_ranking", 0):
            p.draft_ranking = calculate_draft_ranking(p)
        p.draft_hype = max(2, min(100, int(
            100 * math.exp(-i / 45.0) + rng.uniform(-4, 4))))
        press = p.draft_hype * 0.6
        if int(getattr(p, "age", 18) or 18) == 18:
            press += rng.uniform(15, 30)
        p.draft_pressure = max(0, min(100, int(press)))
        p.draft_round = i // 32 + 1
        if pd is not None and not getattr(p, "true_potential_grade", ""):
            pd.seed_true_potential(p, draft_round=i // 32 + 1, rng=rng)
        stamp_player(league, p, rng=rng)
    # The world pool replaced generate_draft_class, which used to do this.
    from draft_generator import crown_generational
    crown_generational(out, rng=rng)
    state["metrics"]["promoted"] = int(
        state["metrics"].get("promoted", 0)) + len(promoted)
    for k in ("released", "to_free_agency"):
        state["metrics"][k] = int(state["metrics"].get(k, 0)) \
            + summary[k]
    return out


# ---------------------------------------------------------------------------
# Summaries / AI signing surface
# ---------------------------------------------------------------------------

def summary(league, app=None) -> Dict[str, Any]:
    """Pool depth by league/age/track + detail levels (UI/report).

    Displayed grades only -- hidden true grade never surfaces here.
    """
    import pipeline_leagues as plg
    players = _unowned_players(league)
    by_league: Dict[str, Dict[str, Any]] = {}
    for p in players:
        st = getattr(p, "pipeline_state", None) or {}
        code = st.get("league") or getattr(p, "junior_league", "") \
            or "?"
        row = by_league.setdefault(code, {
            "code": code, "players": 0, "core": 0, "depth": 0,
            "detail": plg.detail_for(league, code, app)
            if code in plg.LEAGUES else "view_only",
            "top": []})
        row["players"] += 1
        track = getattr(p, "world_track", "") or "core"
        row[track if track in ("core", "depth") else "core"] += 1
        live = st.get("live") or {}
        row["top"].append({
            "player": getattr(p, "full_name", "") or
            f"{getattr(p, 'first_name', '')} {getattr(p, 'last_name', '')}",
            "age": int(getattr(p, "age", 0) or 0),
            "grade": getattr(p, "potential_grade", ""),
            "overall": round(float(p.overall_rating()), 1),
            "club": st.get("club_name", ""),
            "gp": int(live.get("gp", 0) or 0),
            "pts": int(live.get("pts", 0) or 0),
        })
    for row in by_league.values():
        row["top"].sort(key=lambda r: -r["overall"])
        row["top"] = row["top"][:5]
    return {
        "pool": len(pool(league)),
        "unowned": len(players),
        "by_age": dict(sorted(Counter(
            int(getattr(p, "age", 0) or 0) for p in players).items())),
        "by_track": dict(Counter(
            getattr(p, "world_track", "") or "core" for p in players)),
        "by_league": by_league,
        "metrics": dict(ensure_state(league).get("metrics") or {}),
    }


def ai_signing_candidates(league, n: int = 20) -> List[Dict[str, Any]]:
    """Best aged-out/undrafted world players an AI club could sign.

    Ranked on current overall + displayed grade (what a scout sees).
    Actual signing goes through the free-agent pool: offseason()
    routes aged-out players there and existing AI FA logic decides.
    This is the visibility surface for that pipeline.
    """
    rows = []
    for p in pool(league):
        age = int(getattr(p, "age", 18) or 18)
        if age < 20:
            continue
        st = getattr(p, "pipeline_state", None) or {}
        rows.append({
            "player": getattr(p, "full_name", "") or
            f"{getattr(p, 'first_name', '')} {getattr(p, 'last_name', '')}",
            "age": age, "nationality": getattr(p, "nationality", ""),
            "league": st.get("league", ""),
            "grade": getattr(p, "potential_grade", ""),
            "overall": round(float(p.overall_rating()), 1),
        })
    rows.sort(key=lambda r: -r["overall"])
    return rows[:n]
