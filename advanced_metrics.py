# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Advanced hockey metrics model for Puck Dynasty.

Computes NHL-style advanced statistics (Corsi%, Fenwick%, xG%, PDO, zone
starts, GSAx, etc.) from player attributes (1-100 scale) and actual season
production. This is a *model* -- like Evolving-Hockey's RAPM or MoneyPuck's
xG, it estimates underlying performance from observable inputs rather than
tracking every shot attempt in the sim engine.

All functions are pure (no side effects) and safe to call from UI code.

Metric definitions follow the standard analytics glossary:
- CF% : share of shot attempts for while on ice (possession proxy)
- FF%  : share of unblocked attempts for (more repeatable than CF%)
- xGF% : expected-goal share while on ice (shot-quality-aware possession)
- PDO  : on-ice SH% + on-ice SV% (1.000 = league average; regresses to mean)
- OZ%  : share of shifts starting in the offensive zone (deployment context)
- ixG  : individual expected goals from the player's own shots
- GSAx : goals saved above expected (goalies)
- HDSV%: save % on high-danger shots (goalies)
"""

from __future__ import annotations

import functools
from dataclasses import dataclass, field
from typing import (Any, Dict, List)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _attr(player: Any, name: str, default: int = 50) -> int:
    try:
        return int(getattr(player, name, default) or default)
    except (TypeError, ValueError):
        return default


def _stat_val(src: Any, *names: str, default: Any = 0) -> Any:
    """Read a stat trying multiple attribute names (direct vs .stats)."""
    for n in names:
        v = getattr(src, n, None)
        if v:
            return v
    return default


def _stats(player: Any) -> Any:
    """Season stat source for a player.

    Season totals live in player.stats. Some fixtures and older objects
    carry them on the player himself; those are read first when he has
    games there.
    """
    direct_gp = getattr(player, "games_played", 0) or 0
    if direct_gp:
        return player
    s = getattr(player, "stats", None)
    if s is not None and (getattr(s, "games_played", 0) or 0):
        return s
    return getattr(player, "season_stats", None) or s or player


def _def_stat(player: Any, st: Any, *names: str, default: Any = 0) -> Any:
    """Defensive-trail read: hits / takeaways / blocked_shots.

    The sim writes scoring to direct Player attributes in the detailed
    paths but ALWAYS writes the defensive trail to player.stats, so
    read it there first; fall back to the primary stat source and the
    player itself (older saves/objects may carry "blocks").
    """
    seen = set()
    for src in (getattr(player, "stats", None), st, player):
        if src is None or id(src) in seen:
            continue
        seen.add(id(src))
        for n in names:
            v = getattr(src, n, None)
            if v:
                return v
    return default


def _parse_toi(toi_str: str) -> float:
    """Parse 'MM:SS' average TOI into minutes (float)."""
    try:
        parts = str(toi_str or "0:00").split(":")
        return int(parts[0]) + int(parts[1]) / 60.0
    except (ValueError, IndexError):
        return 0.0


def estimate_toi(player: Any) -> float:
    """Estimate average TOI (minutes) when the sim doesn't track it.

    The engine does not populate Player.avg_toi, so per-60 metrics would
    always read zero. Estimate from position + overall, mirroring real
    NHL deployment: elite forwards ~20 min, top-pair D ~24 min.
    """
    toi = _parse_toi(getattr(player, "avg_toi", "0:00"))
    if toi > 0:
        return toi
    ovr_fn = getattr(player, "overall_rating", None)
    try:
        ovr = float(ovr_fn()) if callable(ovr_fn) else float(ovr_fn or 78)
    except (TypeError, ValueError):
        ovr = 78.0
    if _is_goalie(player):
        return 58.0
    pos = getattr(getattr(player, "primary_position", None), "name",
                  str(getattr(player, "primary_position", ""))).upper()
    is_d = "DEFEN" in pos or pos.strip() == "D"
    if is_d:
        # 70 OVR -> ~18 min, 95 OVR -> ~25 min
        return 18.0 + max(0.0, min(1.0, (ovr - 70) / 25.0)) * 7.0
    # Forwards: 70 OVR -> ~12 min, 95 OVR -> ~21 min
    return 12.0 + max(0.0, min(1.0, (ovr - 70) / 25.0)) * 9.0


def _is_goalie(player: Any) -> bool:
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(player)


# ---------------------------------------------------------------------------
# Skater metrics
# ---------------------------------------------------------------------------

@dataclass
class SkaterAdvanced:
    """Advanced metrics for a skater. Percentages are 0-100 scale."""
    sh_pct: float = 0.0        # shooting % (actual)
    ixg: float = 0.0           # individual expected goals (model)
    ixg_per60: float = 0.0
    ixg_grade: float = 0.0     # individual expected goals from chance
                               # grades (ground truth: grade_a/b/c_shots
                               # x canonical per-grade xG). Analytics
                               # integration 2026-10-01.
    ixg_grade_per60: float = 0.0
    grade_a_shots: int = 0     # chance-grade shot counts (ground truth)
    grade_b_shots: int = 0
    grade_c_shots: int = 0
    grade_a_share: float = 0.0  # share of shots graded A (shot quality)
    cf_pct: float = 50.0       # Corsi For % estimate (model)
    ff_pct: float = 50.0       # Fenwick For % estimate (model)
    xgf_pct: float = 50.0      # expected-goal share estimate (model)
    pdo: float = 1.000         # on-ice SH% + SV% (model)
    oz_pct: float = 50.0       # offensive zone start % (model)
    p_per60: float = 0.0       # points per 60 (actual)
    g_per60: float = 0.0
    game_score: float = 0.0    # Dom Luszczyszyn Game Score (actual)
    hits: int = 0
    blocks: int = 0


def skater_advanced(player: Any, team_avg_sh_pct: float = 9.5,
                    team_avg_sv_pct: float = 0.905) -> SkaterAdvanced:
    """Compute advanced metrics for a skater.

    team_avg_sh_pct / team_avg_sv_pct anchor the PDO estimate; pass the
    player's team actuals when available.
    """
    m = SkaterAdvanced()
    st = _stats(player)
    goals = getattr(st, "goals", 0) or 0
    shots = getattr(st, "shots", 0) or 0
    assists = getattr(st, "assists", 0) or 0
    gp = getattr(st, "games_played", 0) or 0
    toi = estimate_toi(player)
    toi_hours = (toi * max(gp, 1)) / 60.0 if toi else 0.0

    # --- Actuals ---
    m.sh_pct = (goals / shots * 100.0) if shots else 0.0
    # Defensive trail: always written to player.stats by the sim (every
    # path), never to direct attributes -- read it there first.
    m.hits = int(_def_stat(player, st, "hits"))
    m.blocks = int(_def_stat(player, st, "blocked_shots", "blocks"))
    if toi_hours > 0:
        m.p_per60 = (goals + assists) / toi_hours
        m.g_per60 = goals / toi_hours

    # Individual expected goals: shot volume x modeled shot quality.
    # Modeled finish: 6% base + shooting attribute contribution (up to ~14%
    # for elite shooters), plus a small playmaking bump for shot selection.
    shooting = _attr(player, "shooting")
    playmaking = _attr(player, "playmaking", _attr(player, "passing", 50))
    exp_sh_pct = 6.0 + (shooting / 100.0) * 8.0 + (playmaking / 100.0) * 1.5
    m.ixg = shots * exp_sh_pct / 100.0
    if toi_hours > 0:
        m.ixg_per60 = m.ixg / toi_hours

    # Individual expected goals from chance grades (ground truth).
    # Analytics integration (2026-10-01): the engines record grade_a/b/c
    # shots on every attempt -- sum(shots_g * canonical_xg_g) is the
    # observed shot-quality ixG, no modeling. Additive; the modeled ixg
    # above is untouched.
    try:
        from mesh_system import grade_xg_value as _gxv_am
        _ga = int(_stat_val(st, "grade_a_shots") or 0)
        _gb = int(_stat_val(st, "grade_b_shots") or 0)
        _gc = int(_stat_val(st, "grade_c_shots") or 0)
    except Exception:
        _ga = _gb = _gc = 0
        _gxv_am = lambda g: 0.0
    m.grade_a_shots = _ga
    m.grade_b_shots = _gb
    m.grade_c_shots = _gc
    _gshots = _ga + _gb + _gc
    m.grade_a_share = round(_ga / _gshots, 3) if _gshots else 0.0
    try:
        m.ixg_grade = round(_ga * _gxv_am("A") + _gb * _gxv_am("B")
                            + _gc * _gxv_am("C"), 2)
    except Exception:
        m.ixg_grade = 0.0
    if toi_hours > 0:
        m.ixg_grade_per60 = round(m.ixg_grade / toi_hours, 3)

    # --- Possession proxies (model) ---
    # Skaters who move the puck (passing, puck handling, skating) drive
    # attempts for; defensively-aware skaters suppress attempts against.
    passing = _attr(player, "passing", playmaking)
    puck = _attr(player, "puck_handling", 50)
    skating = _attr(player, "skating", 50)
    def_aw = _attr(player, "defensive_awareness")
    off_drive = 0.45 * passing + 0.30 * puck + 0.25 * skating      # 1-100
    def_supp = 0.60 * def_aw + 0.25 * skating + 0.15 * _attr(player, "strength", 50)
    # Map to a share around 50%: each attribute point above/below 50 moves
    # the needle ~0.35pp (calibrated so elite two-way ~58%, replacement ~44%)
    m.cf_pct = round(50.0 + (off_drive - 50.0) * 0.22 + (def_supp - 50.0) * 0.13, 1)
    m.ff_pct = round(50.0 + (off_drive - 50.0) * 0.24 + (def_supp - 50.0) * 0.14, 1)
    m.cf_pct = max(35.0, min(65.0, m.cf_pct))
    m.ff_pct = max(35.0, min(65.0, m.ff_pct))

    # --- xGF% (model): expected goal share from two-way profile ---
    # Calibrated so 90/90 two-way -> ~60%, 75/75 -> ~53%, 60/60 -> ~47%.
    # (Baseline 68 ~= league-average NHL regular in the 1-100 system.)
    m.xgf_pct = round(50.0 + (off_drive - 68.0) * 0.25
                      + (def_supp - 68.0) * 0.18
                      + (m.ixg_per60 - 0.9) * 1.5, 1)
    m.xgf_pct = max(38.0, min(62.0, m.xgf_pct))

    # --- PDO: on-ice shooting + save % ---
    # On-ice SH% regresses toward team average; individual finishers nudge it.
    on_ice_sh = team_avg_sh_pct + (m.sh_pct - team_avg_sh_pct) * 0.35 if shots >= 20 else team_avg_sh_pct
    on_ice_sv = team_avg_sv_pct + (def_supp - 50.0) * 0.0004
    m.pdo = round((on_ice_sh / 100.0) + on_ice_sv, 3)

    # --- Zone starts (model): deployment follows role ---
    # Offensive instincts -> more OZ starts; defensive role -> more DZ.
    off_inst = _attr(player, "offensive_instincts", (shooting + playmaking) // 2)
    m.oz_pct = round(50.0 + (off_inst - def_aw) * 0.35, 1)
    m.oz_pct = max(30.0, min(70.0, m.oz_pct))

    # --- Game Score (Dom Luszczyszyn's formula, actuals) ---
    # G=0.75, A1=0.70, A2=0.55 (we only have total assists; split 60/40),
    # SOG=0.075, BLK=0.05, PIM=-0.15, plus on-ice proxies omitted.
    a1 = assists * 0.6
    a2 = assists * 0.4
    pim = _stat_val(st, "penalty_minutes", "penalties_in_minutes")
    m.game_score = round(goals * 0.75 + a1 * 0.70 + a2 * 0.55
                         + shots * 0.075 + m.blocks * 0.05 - pim * 0.15, 2)
    return m


# ---------------------------------------------------------------------------
# Goalie metrics
# ---------------------------------------------------------------------------

@dataclass
class GoalieAdvanced:
    """Advanced metrics for a goalie."""
    gsax: float = 0.0        # goals saved above expected (model)
    gsaa: float = 0.0        # goals saved above average (actual)
    hdsv_pct: float = 0.0    # high-danger save % estimate (model)
    qs_pct: float = 0.0       # quality-start % estimate (model)
    sv_pct: float = 0.0       # actual save % (0-1)
    gaa: float = 0.0
    sa_per60: float = 0.0


def goalie_advanced(player: Any, league_avg_sv_pct: float = 0.905) -> GoalieAdvanced:
    """Compute advanced metrics for a goalie."""
    m = GoalieAdvanced()
    st = _stats(player)
    sa = getattr(st, "shots_against", 0) or 0
    saves = getattr(st, "saves", 0) or 0
    ga = getattr(st, "goals_against", 0) or 0
    gp = getattr(st, "games_played", 0) or 0
    wins = getattr(st, "wins", 0) or 0

    m.sv_pct = (saves / sa) if sa else 0.0
    m.gaa = getattr(st, "goals_against_avg", 0.0) or 0.0
    toi = estimate_toi(player)
    if toi and gp:
        m.sa_per60 = sa / ((toi * gp) / 60.0)

    # GSAA: expected goals allowed at league-average SV% minus actual goals
    m.gsaa = round(sa * (1.0 - league_avg_sv_pct) - ga, 1)

    # GSAx (model): expected GA from shot quality faced.
    # Shot quality faced is proxied by team defense: weaker defensive teams
    # (low team def awareness) concede higher-danger chances.
    positioning = _attr(player, "positioning", 50)
    reflexes = _attr(player, "reflexes", _attr(player, "agility", 50))
    rebound = _attr(player, "rebound_control", 50)
    # Expected save % for an average goalie facing this workload, adjusted
    # by the goalie's own high-danger ability.
    hd_ability = (0.5 * positioning + 0.35 * reflexes + 0.15 * rebound)  # 1-100
    # High-danger SV% estimate: ~.780 league avg, +/- .004 per attribute point
    m.hdsv_pct = round(0.780 + (hd_ability - 50.0) * 0.004, 3)
    m.hdsv_pct = max(0.700, min(0.900, m.hdsv_pct))
    # xGA: assume ~28% of shots are high-danger at .780 avg, rest at .940 avg
    xga = sa * (0.28 * (1 - 0.780) + 0.72 * (1 - 0.940))
    # Credit the goalie's own HD ability vs the average assumption
    xga *= 1.0 + (0.780 - m.hdsv_pct) * 0.8
    m.gsax = round(xga - ga, 1)

    # Quality-start % estimate: modeled from consistency + overall ability
    consistency = _attr(player, "consistency", 50)
    ovr_fn = getattr(player, "overall_rating", None)
    try:
        overall = float(ovr_fn()) if callable(ovr_fn) else float(ovr_fn or 75)
    except (TypeError, ValueError):
        overall = 75.0
    m.qs_pct = round(max(0.0, min(1.0,
                        0.45 + (consistency - 50) * 0.006 + (overall - 75) * 0.008)), 3)
    return m


# ---------------------------------------------------------------------------
# Prospect metrics (farm / junior / college seasons)
# ---------------------------------------------------------------------------

@dataclass
class ProspectAdvanced:
    """Advanced read on a prospect's farm season.

    Prospects have no NHL sample, so the analytics are NHLe-translated
    production vs age/league expectations, plus two-way signal from
    plus/minus rate. Same idea as the pro metrics: separate the
    production from the context that produced it.
    """
    nhle_ppg: float = 0.0      # NHL-equivalent points per game (model)
    nhle_vs_expected: float = 0.0  # ratio: actual NHLe / age+overall-expected
    pm_per_gp: float = 0.0     # plus/minus per game (two-way signal)
    league: str = ""
    gp: int = 0


@functools.lru_cache(maxsize=64)
def _farm_nhle_factor(league: str) -> float:
    """NHLe translation factor for a farm league, guarded import."""
    try:
        from prospect_development import LEAGUE_ENVIRONMENTS as _env
        e = _env.get(league or "")
        if e:
            return float(e.get("nhle", 0.0) or 0.0)
    except Exception:
        pass
    # Fallback table mirrors prospect_development.LEAGUE_ENVIRONMENTS.
    return {"OHL": 0.30, "WHL": 0.30, "QMJHL": 0.28, "USHL": 0.27,
            "NCAA": 0.41, "SHL": 0.59, "AHL": 0.55}.get(league or "", 0.30)


@functools.lru_cache(maxsize=64)
def _farm_league_par(league: str) -> int:
    try:
        from prospect_development import LEAGUE_ENVIRONMENTS as _env
        e = _env.get(league or "")
        if e:
            return int(e.get("par", 64) or 64)
    except Exception:
        pass
    return 64


@functools.lru_cache(maxsize=8192)
def _prospect_advanced_cached(gp, league, ppg, plus_minus, ovr, age):
    """Pure core of prospect_advanced, memoized on its exact inputs.
    The monthly scout-tips dispatch rescans every prospect per scout
    (81k calls / 3 days on the Jul-2028 checkpoint, qa_beta8_perf);
    inputs change only when the farm season or overall moves."""
    nhle_ppg = round(ppg * _farm_nhle_factor(league), 3)
    pm_per_gp = round(plus_minus / gp, 3)
    par = _farm_league_par(league)
    exp_ppg = 1.0 + (ovr - par) * 0.055
    # Age scoring curve mirrors the sim: younger producers are rarer.
    if age <= 17:
        exp_ppg *= 0.75
    elif age == 18:
        exp_ppg *= 0.90
    elif age >= 21:
        exp_ppg *= 1.15
    exp_ppg = max(0.05, min(2.6, exp_ppg)) * _farm_nhle_factor(league)
    nhle_vs_expected = round(nhle_ppg / exp_ppg, 2) if exp_ppg > 0 else 0.0
    return nhle_ppg, nhle_vs_expected, pm_per_gp


def prospect_advanced(player: Any) -> ProspectAdvanced:
    """Compute advanced metrics for a prospect from his farm season.

    Pure function; returns zeros when there is no farm season yet.
    """
    m = ProspectAdvanced()
    season = getattr(player, "farm_season", None) or {}
    gp = int(season.get("gp", 0) or 0)
    if gp <= 0:
        return m
    league = str(season.get("league", "") or "")
    m.league = league
    m.gp = gp
    ppg = float(season.get("ppg", 0.0) or 0.0)
    plus_minus = float(season.get("plus_minus", 0) or 0)
    # Expected NHLe from overall + age: inverts the prospect sim's own
    # scoring model (prospect_development.simulate_prospect_season) so the
    # ratio measures over/under-performance, not raw talent.
    try:
        ovr_fn = getattr(player, "overall_rating", None)
        ovr = float(ovr_fn()) if callable(ovr_fn) else 70.0
    except Exception:
        ovr = 70.0
    age = int(getattr(player, "age", 19) or 19)
    (m.nhle_ppg, m.nhle_vs_expected,
     m.pm_per_gp) = _prospect_advanced_cached(
        gp, league, ppg, plus_minus, ovr, age)
    return m


# ---------------------------------------------------------------------------
# Team metrics
# ---------------------------------------------------------------------------

@dataclass
class TeamAdvanced:
    """Advanced metrics for a team. Percentages on 0-100 scale."""
    cf_pct: float = 50.0
    ff_pct: float = 50.0
    xgf_pct: float = 50.0
    gf_pct: float = 50.0
    pdo: float = 1.000
    hdcf_pct: float = 50.0
    gf_per60: float = 0.0
    ga_per60: float = 0.0
    pp_pct: float = 0.0
    pk_pct: float = 0.0
    # Audit2 #1: where pp_pct came from.  Team-attr aggregates have
    # unknown provenance (may mix drawn lightweight opportunities);
    # only definitions_ledger season aggregates are canonical.
    pp_provenance: str = "not_tracked"
    srs: float = 0.0          # simple rating: goal diff adjusted (schedule-naive)


def _team_attr_avg(team: Any, name: str, roster_attr: str = "roster") -> float:
    players = list(getattr(team, roster_attr, []) or [])
    if not players:
        return 50.0
    vals = [_attr(p, name) for p in players]
    return sum(vals) / len(vals)


def team_advanced(team: Any, league_avg_gf: float = 3.1) -> TeamAdvanced:
    """Compute team-level advanced metrics.

    league_avg_gf: league average goals-for per game (for SRS context).
    """
    m = TeamAdvanced()
    # Aggregate skater models across the NHL roster
    skaters = [p for p in getattr(team, "roster", []) or [] if not _is_goalie(p)]
    if skaters:
        rows = [skater_advanced(p) for p in skaters]
        cf = sum(r.cf_pct for r in rows) / len(rows)
        ff = sum(r.ff_pct for r in rows) / len(rows)
        xg = sum(r.xgf_pct for r in rows) / len(rows)
        m.cf_pct = round(cf, 1)
        m.ff_pct = round(ff, 1)
        m.xgf_pct = round(xg, 1)

    # PDO from team shooting + team save %
    gf = getattr(team, "goals_for", 0) or 0
    ga = getattr(team, "goals_against", 0) or 0
    gp = getattr(team, "games_played", 0) or max(getattr(team, "wins", 0) + getattr(team, "losses", 0), 1)
    shots_for = sum((_stats(p) and getattr(_stats(p), "shots", 0) or 0) for p in skaters)
    shots_against = sum((_stats(p) and getattr(_stats(p), "shots_against", 0) or 0)
                        for p in getattr(team, "roster", []) if _is_goalie(p))
    team_sh = (gf / shots_for) if shots_for else 0.095
    team_sv = 1 - (ga / shots_against) if shots_against else 0.905
    # Guard against partial/test rosters producing impossible percentages
    if not (0.03 <= team_sh <= 0.20):
        team_sh = 0.095
    if not (0.850 <= team_sv <= 0.950):
        team_sv = 0.905
    m.pdo = round(team_sh + team_sv, 3)

    if gf + ga:
        m.gf_pct = round(100.0 * gf / (gf + ga), 1)
    # High-danger share tracks xG share closely; add a touch of noise-free spread
    m.hdcf_pct = round(max(35.0, min(65.0, m.xgf_pct + (m.cf_pct - 50.0) * 0.2)), 1)

    # Per-60 rates (regulation 60-minute games)
    if gp:
        m.gf_per60 = round(gf / gp, 2)
        m.ga_per60 = round(ga / gp, 2)

    # Special teams: ACTUALS ONLY. The engines track PP/PK chances in
    # per-game sim state but do not aggregate them onto Team, so when
    # the aggregates are absent the honest value is 0.0 = "not tracked"
    # (same sentinel as gf_pct above). The old personnel model
    # fabricated ~21% PP / ~80% PK from attributes, masking the real
    # (mid-teens) PP conversion the engines produce.
    ppo = getattr(team, "power_play_opportunities", 0) or 0
    ppg = getattr(team, "power_play_goals", 0) or 0
    if ppo:
        m.pp_pct = round(100.0 * ppg / ppo, 1)
        m.pp_provenance = "unknown_aggregate"
    pko = getattr(team, "penalty_kill_opportunities", 0) or 0
    pkga = getattr(team, "penalty_kill_goals_against", 0) or 0
    if pko:
        m.pk_pct = round(100.0 * (pko - pkga) / pko, 1)

    # SRS: goal differential per game vs league average (schedule-naive)
    if gp:
        m.srs = round((gf - ga) / gp - 0.0, 2)  # league avg diff = 0
    return m


# ---------------------------------------------------------------------------
# League leaders in advanced categories
# ---------------------------------------------------------------------------

def league_leaders_advanced(players: List[Any], category: str,
                            limit: int = 10, minimum_gp: int = 10) -> List[Dict[str, Any]]:
    """Top players by an advanced metric.

    category: 'ixg' | 'xgf_pct' | 'cf_pct' | 'pdo' | 'p_per60' |
              'game_score' | 'gsax' | 'hdsv_pct' | 'sh_pct'
    """
    rows = []
    for p in players:
        st = _stats(p)
        gp = getattr(st, "games_played", 0) or 0
        if gp < minimum_gp:
            continue
        if _is_goalie(p):
            if category not in ("gsax", "hdsv_pct", "gsaa"):
                continue
            adv = goalie_advanced(p)
        else:
            if category in ("gsax", "hdsv_pct", "gsaa"):
                continue
            adv = skater_advanced(p)
        val = getattr(adv, category, None)
        if val is None:
            continue
        rows.append({"player": p, "value": val,
                     "name": getattr(p, "full_name", "?"),
                     "team": getattr(p, "team_name", "") or ""})
    return sorted(rows, key=lambda r: r["value"], reverse=True)[:limit]


# ---------------------------------------------------------------------------
# Metric glossary (for UI tooltips)
# ---------------------------------------------------------------------------
# HONESTY NOTE: every metric below is a MODEL-DERIVED ESTIMATE built from
# the player's attributes (shooting, awareness, positioning...) and his
# box-score production (goals, shots, ice time). This game does NOT track
# shot locations, optical data, or puck tracking -- there is no "real"
# xG here the way an NHL analytics department has it. Treat these numbers
# as the front office's best statistical guess, not measured truth: useful
# for comparing players and spotting trends, not for declaring exactly how
# many goals a shot "should" have been.

GLOSSARY: Dict[str, str] = {
    "_about": ("These are model-derived estimates from player attributes and "
               "box-score production -- not optical or puck-tracking data. "
               "Useful for comparing players and spotting trends; not measured truth."),
    "CF%": ("Modeled Corsi share: estimated share of shot attempts for the player's "
            "team while he's on ice. Useful: who tilts the ice. Not: real attempt counts."),
    "FF%": ("Modeled Fenwick share: like Corsi but unblocked attempts only. Useful: a "
            "slightly cleaner possession read. Not: tracked data."),
    "xGF%": ("Modeled expected-goal share while on ice. Useful: the best guess at "
             "who drives quality play. Not: real shot-location data -- quality is inferred "
             "from attributes and role, not measured."),
    "ixG": ("Modeled individual expected goals: what the player's shot volume and "
            "shooting attributes suggest he 'should' have scored. Useful: spotting finishing "
            "luck (ixG >> goals = snake-bitten). Not: a real shot chart."),
    "PDO": ("On-ice shooting % + on-ice save % (averages 1.000). Useful: high PDO "
            "usually means luck that regresses. Estimated from his own shooting % pulled "
            "toward the average and his defensive support, not from tracked shifts."),
    "OZ%": ("Modeled offensive-zone start share: deployment context. Useful: high OZ% "
            "means sheltered offensive minutes -- discount the raw scoring a little. "
            "Not: real faceoff-location tracking."),
    "P/60": ("Points per 60 minutes, TOI-normalized. Useful: fair scoring comparison "
             "across roles and ice time. Note: ice time itself is estimated from role "
             "and rating when the sim doesn't track it."),
    "Game Score": ("Single-number game rating weighting goals, assists, shots, blocks, "
                   "penalties. Useful: one-glance night-by-night form. Not: a scouting report."),
    "GSAx": ("Modeled goals saved above expected: estimated shot difficulty (from team "
             "defense and workload) minus goals allowed. Useful: separating the goalie from "
             "his defense. Not: real expected-goals-against from tracking."),
    "GSAA": ("Goals saved above average: league-average expectation minus actual. Useful: "
             "quick era-adjusted comparison. Rougher than GSAx."),
    "HDSV%": ("Modeled high-danger save %: estimated from save % and workload, not real "
              "danger tracking. Useful: directional read on clutch shot-stopping. "
              "Treat small gaps with skepticism."),
    "QS%": ("Quality-start share: starts with above-average save %. Mostly observed "
            "results, lightly modeled. Useful: consistency check."),
    "SH%": ("Shooting %: goals / shots on goal. Observed, not modeled. Useful: high SH% "
            "over small samples screams regression."),
    "GF%": ("Goal share at even strength: actual results vs the xGF% process. Useful: "
            "results-vs-process gap -- the heart of the analytics puzzle."),
    "PP%": ("Canonical: PP goals / advantage sequences "
            "(definitions_ledger pp_pct; lightweight drawn opportunities "
            "are incommensurable and reported separately as drawn-raw). "
            "Team-attr aggregates here are provenance-unknown. "
            "0.0 means not tracked for this team, not a real 0% unit."),
    "PK%": ("Penalty-kill success rate from tracked opportunities/goals against. "
            "0.0 means not tracked for this team, not a real 0% unit."),
    "SRS": ("Simple Rating System: goal differential per game, schedule-naive. "
            "Observed results. Useful: rough team strength."),
}


# ======================================================================
# ANALYTICS DEPARTMENT LENS (wave 1 -- information asymmetry)
#
# Department quality controls confidence intervals, data lag and noise
# in the numbers the user SEES -- never the actual player outcome and
# never the ground-truth analysis (scout tips, trade AI reads, award
# races all use the true functions above).
#
# Honest modeling: only MODELED metrics get noise + confidence
# intervals. Observed box-score facts (hits, save %, points/60) are
# exact -- a bad department can't miscount the scoresheet, it just
# models the unmeasured parts poorly. Data lag is real: weak
# departments rebuild their models every N days, and the snapshot
# carries its as-of date.
# ======================================================================

# Modeled (not directly measured) fields per dataclass.
SKATER_MODELED_FIELDS = ("ixg", "ixg_per60", "cf_pct", "ff_pct",
                         "xgf_pct", "pdo", "oz_pct")
GOALIE_MODELED_FIELDS = ("gsax", "hdsv_pct", "qs_pct")


@dataclass
class DisplayMetrics:
    """What one department's lens shows for one player."""
    values: Dict[str, float]      # displayed value per metric field
    ci: Dict[str, float]          # 90% CI half-width per modeled field
    modeled_fields: tuple         # which fields are modeled (noisy)
    as_of: str                    # snapshot date (ISO)
    quality: int                  # department quality 0-100
    tier: str                     # honest tier label
    lag_days: int                 # refresh cadence in days


def department_refresh_days(quality: int) -> int:
    """How often the department rebuilds its models (data lag)."""
    try:
        q = int(quality)
    except Exception:
        q = 35
    if q >= 75:
        return 1
    if q >= 50:
        return 3
    if q >= 25:
        return 7
    return 14


def _department_tier(quality: int) -> str:
    try:
        import analytics_scouting as _as
        return _as.department_tier_label(quality)
    except Exception:
        return "Analytics department"


def _lens_noise(quality: int) -> float:
    """Relative noise sigma for modeled metrics. 0 at quality 100."""
    try:
        q = max(0, min(100, int(quality)))
    except Exception:
        q = 35
    return 0.15 * (100 - q) / 100.0


def _season_of_day(date_str: str) -> str:
    """Hockey year of an ISO date: July starts the next one."""
    try:
        year, month = int(date_str[:4]), int(date_str[5:7])
    except (TypeError, ValueError):
        return str(date_str)
    return str(year if month >= 7 else year - 1)


def _lens_entry(player: Any, quality: int, date_str: str) -> Dict[str, Any]:
    """Department-lens entry for ONE player, computed on demand.

    Noise is seeded per (player, season, field) so numbers are stable:
    a department misreads a man the same way all year. The same
    entry is used for roster players (cached in the snapshot) and for
    any other player viewed through this club's department (e.g. an
    opponent on the player card): the user club's department is the
    lens, whoever the player plays for.
    """
    import random as _r
    import dataclasses as _dc
    sigma = _lens_noise(quality)
    pid = getattr(player, "id", id(player))
    try:
        if _is_goalie(player):
            true_m = goalie_advanced(player)
            modeled = GOALIE_MODELED_FIELDS
        else:
            true_m = skater_advanced(player)
            modeled = SKATER_MODELED_FIELDS
    except Exception:
        return {"values": {}, "ci": {}, "modeled": (),
                "is_goalie": False}
    values: Dict[str, float] = {}
    ci: Dict[str, float] = {}
    for f in _dc.fields(true_m):
        v = getattr(true_m, f.name)
        if f.name in modeled and isinstance(v, (int, float)):
            # One misreading per man and season: a fresh draw each refresh
            # could be averaged away.
            rng = _r.Random(f"{pid}|{_season_of_day(date_str)}|{f.name}")
            noisy = float(v) * (1.0 + rng.gauss(0, sigma))
            values[f.name] = noisy
            # Around the number shown: built on the true one, the width
            # gave the true value away.
            ci[f.name] = 1.64 * abs(noisy) * sigma
        else:
            values[f.name] = v
    return {"values": values, "ci": ci, "modeled": modeled,
            "is_goalie": bool(_is_goalie(player))}


def _team_snapshot(team: Any, date_str: str) -> Dict[str, Any]:
    """Per-team cached department snapshot; rebuilds when stale."""
    import random as _r
    from datetime import date as _date
    try:
        quality = int(getattr(team, "analytics_quality", 35) or 35)
    except Exception:
        quality = 35
    snap = getattr(team, "_analytics_snapshot", None) or {}
    refresh = department_refresh_days(quality)
    stale = True
    if isinstance(snap, dict) and snap.get("date") and snap.get("quality") == quality:
        try:
            age = (_date.fromisoformat(date_str)
                   - _date.fromisoformat(str(snap["date"]))).days
            stale = age >= refresh or age < 0
        except Exception:
            stale = True
    if not stale and isinstance(snap.get("players"), dict):
        return snap
    # Rebuild: one lens entry per roster player via the shared helper.
    players: Dict[Any, Dict[str, Any]] = {}
    for p in list(getattr(team, "roster", []) or []):
        try:
            pid = getattr(p, "id", id(p))
            players[pid] = _lens_entry(p, quality, date_str)
        except Exception:
            pass
    snap = {"date": date_str, "quality": quality, "players": players}
    try:
        team._analytics_snapshot = snap
    except Exception:
        pass
    return snap


def _snapshot_entry(player: Any, team: Any, date_str: str,
                    quality: int) -> Dict[str, Any]:
    """Lens entry for any player through this team's department.

    Roster players come from the cached snapshot; everyone else
    (opponents, free agents) is computed on the fly with the same
    seeded noise, so the numbers stay stable for the refresh window.
    """
    snap = _team_snapshot(team, date_str)
    pid = getattr(player, "id", id(player))
    entry = (snap.get("players") or {}).get(pid)
    if entry:
        return entry
    return _lens_entry(player, quality, date_str)


def display_skater_metrics(player: Any, team: Any,
                           date_str: str) -> DisplayMetrics:
    """Department-lens view of a skater's advanced metrics."""
    snap = _team_snapshot(team, date_str)
    quality = int(snap.get("quality", 35) or 35)
    entry = _snapshot_entry(player, team, date_str, quality)
    return DisplayMetrics(
        values=dict(entry.get("values") or {}),
        ci=dict(entry.get("ci") or {}),
        modeled_fields=tuple(entry.get("modeled") or SKATER_MODELED_FIELDS),
        as_of=str(snap.get("date") or date_str),
        quality=quality,
        tier=_department_tier(quality),
        lag_days=department_refresh_days(quality),
    )


def display_goalie_metrics(player: Any, team: Any,
                           date_str: str) -> DisplayMetrics:
    """Department-lens view of a goalie's advanced metrics."""
    snap = _team_snapshot(team, date_str)
    quality = int(snap.get("quality", 35) or 35)
    entry = _snapshot_entry(player, team, date_str, quality)
    return DisplayMetrics(
        values=dict(entry.get("values") or {}),
        ci=dict(entry.get("ci") or {}),
        modeled_fields=tuple(entry.get("modeled") or GOALIE_MODELED_FIELDS),
        as_of=str(snap.get("date") or date_str),
        quality=quality,
        tier=_department_tier(quality),
        lag_days=department_refresh_days(quality),
    )
