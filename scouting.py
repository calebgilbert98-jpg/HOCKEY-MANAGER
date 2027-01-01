# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Scouting systems for Puck Dynasty: fog of war, regional assignments, draft board.

Pure logic, no GUI. Powers the Scouting Department window and the draft.
"""
from __future__ import annotations

import random
from typing import Dict, List, Optional


# Audit2 #6: D+ rung was missing (sorted/defaulted as C-ish).
from grade_ladder import LADDER as _GRADE_LADDER
GRADE_ORDER = list(_GRADE_LADDER)
GRADE_COLORS = {
    'A+': '#46c93a', 'A': '#46c93a', 'A-': '#7bd747',
    'B+': '#a3d84b', 'B': '#c9d44b', 'B-': '#e8d44b',
    'C+': '#e8b93c', 'C': '#e09a3c', 'C-': '#d97f3c',
    'D+': '#d97f3c', 'D': '#d96a4b', 'F': '#e74c3c',
}

SCOUT_REGIONS = ['CHL', 'USHL / NCAA', 'Europe', 'International', 'Top 50 Prospects']

# Pro beats (refinement #4): leagues a pro scout can be assigned to. Kept
# separate from SCOUT_REGIONS (the amateur draft beat) so each tick only
# processes its own region kind. ALL_SCOUT_REGIONS is what the region
# dropdown offers.
PRO_BEATS = ['AHL', 'SHL', 'Liiga', 'KHL', 'NL']
ALL_SCOUT_REGIONS = SCOUT_REGIONS + PRO_BEATS

# Default beat by role for scouts that have no assignment yet.
# EUROPEAN_SCOUT cycles the four European pro leagues; PROFESSIONAL_SCOUT
# and ADVANCE_SCOUT default to the AHL (trade targets + call-up watch).
# AMATEUR_SCOUT cycles the amateur regions and HEAD_SCOUT takes the
# Top 50 beat (lane A: amateur scouts had no default region, so the
# draft puzzle never turned on for anyone who didn't micromanage --
# 62-66 reports after 2 years, accuracy F on ~all of them).
_EURO_BEAT_CYCLE = ['SHL', 'Liiga', 'KHL', 'NL']
_AMATEUR_BEAT_CYCLE = ['CHL', 'USHL / NCAA', 'Europe', 'International']

# Deepening: a tick used to always pick from the 40 thinnest reports,
# so it filed on new players forever and viewings stayed at 1.
# Now a tick deepens an existing thin report with this probability
# (when one exists in the pool) and opens a new file otherwise.
DEEPEN_PROBABILITY = 0.55
# Reports at/above this many viewings are deep enough (accuracy B/A
# territory with skill bonus); ticks stop deepening them by default.
DEEPEN_VIEWINGS_CAP = 12

def scout_roles():
    """All StaffRole values that count as scouts."""
    from game_classes import StaffRole
    return {StaffRole.HEAD_SCOUT, StaffRole.PROFESSIONAL_SCOUT,
            StaffRole.AMATEUR_SCOUT, StaffRole.EUROPEAN_SCOUT,
            StaffRole.ADVANCE_SCOUT}


def is_scout(staff) -> bool:
    return getattr(staff, 'role', None) in scout_roles()

_NAT_TO_REGION = {
    'Canada': 'CHL',
    'USA': 'USHL / NCAA',
    'Sweden': 'Europe', 'Finland': 'Europe',
    'Czech': 'Europe', 'Czech Republic': 'Europe', 'Czechia': 'Europe',
    'Russia': 'Europe', 'Slovakia': 'Europe', 'Switzerland': 'Europe',
    'Germany': 'Europe', 'Latvia': 'Europe', 'Denmark': 'Europe',
    'Norway': 'Europe', 'Austria': 'Europe', 'Belarus': 'Europe',
}


def prospect_region(player) -> str:
    """Region a prospect plays in, derived from nationality."""
    return _NAT_TO_REGION.get(getattr(player, 'nationality', ''), 'International')


def grade_index(grade: str) -> int:
    g = (grade or 'C').strip()
    if g in GRADE_ORDER:
        return GRADE_ORDER.index(g)
    # Tolerate single-letter grades
    for i, full in enumerate(GRADE_ORDER):
        if full.startswith(g):
            return i
    return 4


def grade_at(index: int) -> str:
    return GRADE_ORDER[max(0, min(len(GRADE_ORDER) - 1, index))]


def grade_color(grade: str) -> str:
    return GRADE_COLORS.get((grade or '').strip(), '#e8ecf4')


def consensus_range(player) -> str:
    """Public (pre-scouting) potential estimate: true grade +/- noise, stable per player."""
    rng = random.Random(f"consensus-{getattr(player, 'id', '')}")
    true = grade_index(getattr(player, 'potential_grade', 'C'))
    lo = grade_at(true - rng.randint(1, 2))
    hi = grade_at(true + rng.randint(1, 2))
    if lo == hi:
        return lo
    return f"{lo} – {hi}"


def report_potential_display(report, player) -> str:
    """Fog-of-war potential string: narrows with report accuracy."""
    if report is None:
        return "?"
    true = grade_index(getattr(player, 'potential_grade', 'C'))
    # Report-accuracy spread (not potential grade): A/B exact,
    # C +-1, D +-2, F/unknown +-3.  First letter only, so an
    # accuracy of 'A-'/'D+' cannot fall through a bare table.
    _acc = str(getattr(report, 'accuracy', 'F') or 'F').strip().upper()[:1]
    spread = (0 if _acc in ('A', 'B') else 1 if _acc == 'C'
              else 2 if _acc == 'D' else 3)
    if spread == 0:
        return grade_at(true)
    # Scouted estimate may be off-center when accuracy is low
    center = true + random.Random(player.id).randint(-1, 1) if spread > 1 else true
    lo = grade_at(center - spread)
    hi = grade_at(center + spread)
    return lo if lo == hi else f"{lo} – {hi}"


def report_summary(report) -> Dict[str, str]:
    """Compact dict for the report card UI."""
    if report is None:
        return {}
    return {
        'accuracy': getattr(report, 'accuracy', '?'),
        'viewings': str(getattr(report, 'viewings', 0)),
        'scout': getattr(getattr(report, 'scout', None), 'full_name', '—'),
        'region': getattr(report, 'region_coverage', '—'),
        'strengths': list(getattr(report, 'strengths', []) or [])[:4],
        'weaknesses': list(getattr(report, 'weaknesses', []) or [])[:4],
        'comparable': ', '.join(getattr(report, 'comparable_players', []) or []) or '—',
        'projection': getattr(report, 'projected_nhl_arrival', '') or '—',
        'notes': getattr(report, 'notes', '') or '',
    }


# ---------------------------------------------------------------------------
# Regional scouting (passive, daily tick)
# ---------------------------------------------------------------------------

def get_scout_region(gm, scout) -> Optional[str]:
    regions = getattr(gm, 'scout_region_assignments', {})
    return regions.get(getattr(scout, 'id', None))


def set_scout_region(gm, scout, region: Optional[str]):
    if not hasattr(gm, 'scout_region_assignments'):
        gm.scout_region_assignments = {}
    if region:
        gm.scout_region_assignments[getattr(scout, 'id', None)] = region
    else:
        gm.scout_region_assignments.pop(getattr(scout, 'id', None), None)


def human_clubs(gm) -> list:
    """Every club a person runs: the local one first, then, on a
    multiplayer host, the remote managers'."""
    from game_classes import is_human_managed
    own = getattr(gm, 'user_team', None)
    others = [t for t in getattr(getattr(gm, 'league', None), 'teams',
                                 None) or []
              if t is not own and is_human_managed(t)]
    return ([own] if own is not None else []) + others


def assignments_for(gm, team) -> dict:
    """{player: scout} for one club. The local club's is the dict the
    screens use; remote managers' are kept beside it."""
    if team is None or team is getattr(gm, 'user_team', None):
        if getattr(gm, 'scouting_assignments', None) is None:
            gm.scouting_assignments = {}
        return gm.scouting_assignments
    clubs = getattr(gm, 'club_scouting_assignments', None)
    if clubs is None:
        clubs = gm.club_scouting_assignments = {}
    return clubs.setdefault(team.team_name, {})


def pick_scout_target(pool, reports, rng=None, first=40):
    """Choose who a scout files on this tick: deepen or open new.

    Existing reports below DEEPEN_VIEWINGS_CAP are revisit
    candidates (thinnest first, so F reports climb toward D/C);
    unseen players are new files. With both available, deepen
    with DEEPEN_PROBABILITY. New files come from the ``first`` unseen of
    the pool, which is for pools in order of interest; None takes any.
    Returns None for an empty pool."""
    rng = rng or random
    if not pool:
        return None
    reports = reports or {}
    deepen = [p for p in pool
              if p.id in reports
              and getattr(reports[p.id], 'viewings', 0)
              < DEEPEN_VIEWINGS_CAP]
    unseen = [p for p in pool if p.id not in reports]
    if deepen and unseen and rng.random() < DEEPEN_PROBABILITY:
        deepen.sort(key=lambda p: getattr(reports[p.id], 'viewings', 0))
        return rng.choice(deepen[:40])
    if unseen:
        return rng.choice(unseen[:first])
    if deepen:
        deepen.sort(key=lambda p: getattr(reports[p.id], 'viewings', 0))
        return rng.choice(deepen[:40])
    # Every report in the pool is already deep: thinnest wins.
    pool = sorted(pool, key=lambda p: reports.get(p.id).viewings
                  if p.id in reports else -1)
    return rng.choice(pool[:40])


def process_regional_scouting(gm):
    """Each region-assigned scout files viewings on prospects from that region."""
    prospects = getattr(getattr(gm, 'league', None), 'draft_prospects', [])
    if not prospects:
        return
    ensure_default_pro_beats(gm)
    regions: Dict[str, list] = getattr(gm, 'scout_region_assignments', {})
    if not regions:
        return
    for team in human_clubs(gm):
        _regional_tick(team, regions, prospects)


def _regional_tick(team, regions, prospects):
    from game_classes import ScoutingReport
    reports = team.scouting_reports
    scouts = [s for s in getattr(team, 'staff', []) if is_scout(s)]
    by_id = {getattr(s, 'id', None): s for s in scouts}

    for scout_id, region in regions.items():
        scout = by_id.get(scout_id)
        if scout is None:
            continue
        # Efficiency scales with scout skill. Staff attrs are native
        # 1-100, so normalize to the 0-1 range the old 1-20 math had.
        eff = (getattr(scout, 'judging_player_ability', 50) +
               getattr(scout, 'judging_player_potential', 50)) / 200
        if random.random() > 0.35 * eff + 0.1:
            continue
        if region == 'Top 50 Prospects':
            pool = sorted(prospects,
                          key=lambda p: getattr(p, 'draft_ranking', 0),
                          reverse=True)[:50]
        else:
            pool = [p for p in prospects if prospect_region(p) == region]
        if not pool:
            continue
        player = pick_scout_target(pool, reports)
        if player is None:
            continue
        if player.id not in reports:
            reports[player.id] = ScoutingReport(player=player, scout=scout)
        reports[player.id].update_report(player, scout)


# ---------------------------------------------------------------------------
# Pro scouting (passive, daily tick): pro scouts file viewings on pro
# players in their beat. Same tick shape as process_regional_scouting.
#
# Beat pools (pools that actually persist in the sim):
#   AHL            -- every farm roster in the league (team.ahl_roster).
#                      Trade targets and call-up watch, ~800 players.
#   SHL / Liiga / KHL / NL -- undrafted European free agents currently in
#                      the FA pool (euro_free_agents tags them with
#                      source_league); the Panarin-pipeline watch.
#
# Ownership: ONE report per player, same as the amateur beat and the
# user-assignment flow. The first scout to file owns the report
# (report.scout never changes); later ticks from other scouts only add
# viewings to the existing report. This keeps the Scout Report tab's
# "which scout" resolution stable.
# ---------------------------------------------------------------------------

def pro_beat_pool(league, region):
    """Player pool for a pro beat region. Empty list for unknown regions."""
    if league is None:
        return []
    if region == 'AHL':
        pool = []
        for t in getattr(league, 'teams', None) or []:
            pool.extend(getattr(t, 'ahl_roster', None) or [])
        return pool
    if region in ('SHL', 'Liiga', 'KHL', 'NL'):
        fa = getattr(league, 'free_agents', None) or []
        return [p for p in fa
                if getattr(p, 'source_league', '') == region]
    return []


def _default_beat_for_role(role, euro_slot, amateur_slot=0):
    """Sensible default beat for a scout with no assignment."""
    from game_classes import StaffRole
    if role == StaffRole.EUROPEAN_SCOUT:
        return _EURO_BEAT_CYCLE[euro_slot % len(_EURO_BEAT_CYCLE)]
    if role in (StaffRole.PROFESSIONAL_SCOUT, StaffRole.ADVANCE_SCOUT):
        return 'AHL'
    if role == StaffRole.AMATEUR_SCOUT:
        return _AMATEUR_BEAT_CYCLE[amateur_slot % len(_AMATEUR_BEAT_CYCLE)]
    if role == StaffRole.HEAD_SCOUT:
        return 'Top 50 Prospects'
    return None


def ensure_default_pro_beats(gm):
    """Default beats for the scouts of every club a person runs."""
    for team in human_clubs(gm):
        _ensure_club_beats(gm, team)


def _ensure_club_beats(gm, team):
    """Idempotent: every scout with no region assignment gets a
    sensible default beat (pro, amateur and head scout alike).
    Covers new games, old saves, and hired scouts without touching
    the hiring flows -- the default is in place from the scout's
    first day on staff, i.e. from hire. A user assignment always
    wins: only unassigned scouts are touched."""
    from game_classes import StaffRole
    regions = getattr(gm, 'scout_region_assignments', None)
    if regions is None:
        gm.scout_region_assignments = regions = {}
    euro_slot = 0
    amateur_slot = 0
    for s in getattr(team, 'staff', None) or []:
        try:
            if not is_scout(s):
                continue
            role = getattr(s, 'role', None)
            # Slots advance over every scout of the role (assigned or
            # not) so defaults stay spread across regions.
            beat = _default_beat_for_role(role, euro_slot, amateur_slot)
            if role == StaffRole.EUROPEAN_SCOUT:
                euro_slot += 1
            elif role == StaffRole.AMATEUR_SCOUT:
                amateur_slot += 1
            if getattr(s, 'id', None) in regions:
                continue
            if beat:
                regions[getattr(s, 'id')] = beat
        except Exception:
            continue


def process_pro_scouting(gm):
    """Each pro-beat-assigned scout files viewings on pro players from
    that beat. Mirrors process_regional_scouting's tick shape:
    efficiency-scaled daily chance, prefers thin reports, writes into
    the club's scouting_reports via ScoutingReport.update_report."""
    league = getattr(gm, 'league', None)
    if league is None:
        return
    ensure_default_pro_beats(gm)
    regions: Dict[str, list] = getattr(gm, 'scout_region_assignments', {}) or {}
    for team in human_clubs(gm):
        _pro_tick(team, regions, league)


def _pro_tick(team, regions, league):
    from game_classes import ScoutingReport
    reports = getattr(team, 'scouting_reports', None)
    if reports is None:
        team.scouting_reports = reports = {}
    scouts = [s for s in getattr(team, 'staff', []) if is_scout(s)]
    by_id = {getattr(s, 'id', None): s for s in scouts}

    for scout_id, region in regions.items():
        if region not in PRO_BEATS:
            continue  # amateur regions belong to process_regional_scouting
        scout = by_id.get(scout_id)
        if scout is None:
            continue
        # Same efficiency shape as the amateur tick. Staff attrs are
        # native 1-100, normalized to 0-1.
        eff = (getattr(scout, 'judging_player_ability', 50) +
               getattr(scout, 'judging_player_potential', 50)) / 200
        if random.random() > 0.35 * eff + 0.1:
            continue
        pool = pro_beat_pool(league, region)
        if not pool:
            continue
        # Deepen thin reports or open new files (pick_scout_target);
        # one report per player, first scout to file owns it. The pool is
        # in club order, so anyone in it may be next.
        player = pick_scout_target(pool, reports, first=None)
        if player is None:
            continue
        if player.id not in reports:
            reports[player.id] = ScoutingReport(player=player, scout=scout)
        reports[player.id].update_report(player, scout)


# ---------------------------------------------------------------------------
# Draft board
# ---------------------------------------------------------------------------

def get_draft_board(user_team) -> List[str]:
    """Player ids in user-ranked order."""
    return list(getattr(user_team, 'draft_board', []) or [])


def set_draft_board(user_team, ids: List[str]):
    user_team.draft_board = list(ids)


def board_rank_map(user_team) -> Dict[str, int]:
    return {pid: i for i, pid in enumerate(get_draft_board(user_team))}
