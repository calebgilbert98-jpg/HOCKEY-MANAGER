# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Live pipeline world: the day/week farm loop (2026-12-23, Slice 1).

``pipeline_world.py`` is the season-granularity route/rights model.
This module is what makes that world *live* inside the main game:
every simmed day (and once a week for the heavier decisions) it drives

- assignments: juniors / college / Europe / AHL / NHL, synced from the
  roster lists the rest of the game owns (``team.roster`` /
  ``team.ahl_roster`` / ``team.prospects``) plus ``playing_where`` /
  ``junior_league``, with an eligibility rulebook for explicit moves
  (CHL under-20s, signed players lose NCAA eligibility, the new-CBA
  paper-transaction recall gate, 23-man roster, cap room, waivers);
- role / minutes: earned from overall-vs-league-par (external routes)
  or farm-roster rank (AHL), nudged weekly by production form;
- daily games + stats for the non-AHL routes (juniors/college/Europe)
  into ``player.pipeline_state["live"]``. AHL stat lines stay owned by
  ``ahl_system``/``ahl_league`` -- this module never double-logs them;
  it reads ``ahl_stats`` for form and rolls AHL injuries off dressed
  games. At season end ``prospect_development`` consumes the live
  season (or the AHL ledger) instead of re-simulating one;
- injuries on every farm route (the NHL game sim only injures NHL
  players): per-dressed-game risk by proneness/minutes/route, days-
  based recovery, ``is_injured`` synced so every existing screen and
  recall gate sees it, injured farm players log no AHL lines
  (``ahl_system`` skips them);
- development: the weekly attribute texture for non-NHL players
  (route/age/role/injury/morale scaled, same magnitude the old flat
  Sunday pass produced -- that pass now skips farm players so nothing
  double-counts), plus the live role/injury/form feed into
  ``development_environment_factor`` for the yearly ``age_one_year``
  curve, which remains the main growth engine;
- callups / send-downs / promotions / loans for AI clubs (human clubs
  get inbox recommendations, never auto-moves): injury-hole recalls,
  merit recalls, waiver-exempt merit swaps, buried-prospect Europe
  loans with expiry/return, prospect->AHL promotions. Cooldowns stop
  yo-yo moves. Potential is read from displayed grades only, never the
  hidden true grade; current ability is the real overall_rating(), as
  a club knows the players it already employs;
- rights clocks: days-to-expiry from the game's own stamped fields
  (``rights_expiry_year``; CHL 4/3/2y by draft age, NCAA/Europe 4y --
  the live rulebook, not pipeline_world's simplified 2/4/4), human
  inbox warnings at 180/90/30/7 days, AI sign-or-lose before expiry,
  and expiry execution on/after June 1 of the expiry year through
  ``League._rollover_one_prospect_rights`` so re-entry/UFA/retirement
  outcomes are the existing ones, just on the right date;
- news/inbox: notable injuries, loans, callups, signings, expiries and
  a weekly human pipeline digest, deduped and capped.

Persistence / MP: league state lives in
``league.revolutionary_state["pipeline"]`` and per-player state in the
plain dict ``player.pipeline_state`` -- both already ride
``save_load_system`` (generic player ``__dict__`` walk +
``revolutionary_state`` key) and therefore the MP host snapshot, which
is built from the same save data. The tick is host-authority: an MP
client app (``mp_client`` without ``mp_host``) is a no-op; clients see
results through STATE_SYNC and act through the existing MP action
handlers. No async/transport code lives here.

Determinism / idempotency: ``daily_tick`` for a date already ticked is
a no-op; each day's RNG is derived from (base_seed, date) so a
save/reload or a catch-up jump replays identically to day-by-day.
Catch-up after a date jump (playoffs, the Cup->June 15->July 1
offseason jump) processes each missed day up to a cap, with weekly
decisions on the same 7-day cadence as day-by-day play, and rights
sign-or-lose checked daily so a jump over June 1 cannot strand a
signable prospect.

External leagues are real leagues via ``pipeline_leagues.py``:
clubs, deterministic schedules, standings, playoffs, champions and
awards for juniors/college/Europe, with club strength fed by the
tracked prospect pool. A prospect plays on his club's game days
(playoffs included), his production leans with club-vs-opponent
strength, a goalie's W/L is his club's result, and club form/honours
feed a bounded context factor into weekly development and the
offseason environment factor. If that module is unavailable the
tick degrades to the old statistical game probability.

Honest scope: pipeline clubs are fictional stand-ins with no rosters
beyond tracked prospects (base strength covers the rest); role is
still org-relative, not junior-club-relative; unowned draft-class
prospects are not ticked (no rights holder); ELC slide /
50-contract limit / compensation picks remain whatever the existing
systems do -- this module signs through
``League.sign_drafted_prospect`` and inherits its rulebook.
"""

from __future__ import annotations

import math
import random
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from roster_limits import active_roster_count
from world_leagues import MORE_LEAGUES, codes_on

__all__ = [
    "ensure_state", "player_state", "sync_assignment",
    "validate_assignment", "assign_player", "loan_player",
    "recall_from_loan", "rights_clock", "daily_tick", "weekly_tick",
    "assignment_summary", "live_season_for_offseason",
    "normalized_role_quality", "ROUTE_LEAGUES",
]

VERSION = 1
CATCHUP_CAP_DAYS = 200
#: Floor of the AHL bottom six (attribute_composites tier table).
AHL_JOB_OVERALL = 56
MOVE_COOLDOWN_DAYS = 14
LOAN_MIN_DAYS = 30

ROUTE_LEAGUES = {
    # Lane E v102: full prospect pyramid (prospect_world population).
    "juniors": ("OHL", "WHL", "QMJHL", "USHL", "CJHL", "NAHL",
                "J20", "U20FIN", "MHL", "CZE-U20") + codes_on("juniors"),
    "college": ("NCAA",),
    "europe": ("SHL", "Liiga", "KHL", "NL", "DEL", "CZE", "SVK",
               "ICEHL", "Allsvenskan", "Mestis", "VHL")
              + codes_on("europe"),
    "minor": ("ECHL",) + codes_on("minor"),
    "ahl": ("AHL",),
    "nhl": ("NHL",),
}
_LEAGUE_ROUTE = {lg: route for route, lgs in ROUTE_LEAGUES.items()
                 for lg in lgs}
# DEL has no prospect_development environment; price it like NL.
# DEL/ECHL have their own prospect_development environments now.
_ENV_ALIAS = {}
# (window start (m,d), window end (m,d), scheduled games) per league.
_LEAGUE_WINDOW = {
    "OHL": ((9, 25), (3, 25), 68), "WHL": ((9, 25), (3, 25), 68),
    "QMJHL": ((9, 25), (3, 25), 68), "USHL": ((9, 25), (4, 5), 62),
    "NCAA": ((10, 10), (3, 15), 40), "SHL": ((9, 15), (3, 15), 52),
    "Liiga": ((9, 10), (3, 15), 60), "KHL": ((9, 1), (3, 20), 68),
    "NL": ((9, 15), (3, 5), 52), "DEL": ((9, 15), (3, 10), 52),
    "CJHL": ((9, 15), (3, 10), 58), "NAHL": ((9, 15), (4, 1), 60),
    "J20": ((9, 15), (3, 10), 45), "U20FIN": ((9, 10), (3, 10), 50),
    "MHL": ((9, 5), (3, 10), 54), "CZE-U20": ((9, 10), (3, 10), 52),
    "CZE": ((9, 15), (3, 5), 52), "SVK": ((9, 15), (3, 5), 50),
    "ICEHL": ((9, 15), (3, 5), 48),
    "Allsvenskan": ((9, 20), (3, 10), 52),
    "Mestis": ((9, 15), (3, 10), 52), "VHL": ((9, 5), (3, 15), 56),
    "ECHL": ((10, 15), (4, 15), 72),
    "AHL": ((10, 1), (4, 20), 72),
    **{code: (*row["window"], row["games"])
       for code, row in MORE_LEAGUES.items()},
}
_ROLE_LADDER = ["scratch", "depth", "middle", "top", "star"]
_ROLE_MINUTES = {"star": 1.25, "top": 1.10, "middle": 0.90,
                 "depth": 0.60, "scratch": 0.15}
_GRADE_LADDER = ["F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+",
                 "A-", "A", "A+"]


# ---------------------------------------------------------------------------
# Small helpers (duck-typed, never raise)
# ---------------------------------------------------------------------------

def _overall(player) -> float:
    try:
        return float(player.overall_rating())
    except Exception:
        try:
            return float(getattr(player, "overall", 60) or 60)
        except Exception:
            return 60.0


def _name(player) -> str:
    n = getattr(player, "full_name", "") or ""
    if n:
        return str(n)
    return (f"{getattr(player, 'first_name', '')} "
            f"{getattr(player, 'last_name', '')}").strip() or "Prospect"


def _is_goalie(player) -> bool:
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(player)


def _pos_group(player) -> str:
    pos = str(getattr(getattr(player, "primary_position", None),
                      "value", "") or "").upper()
    if pos == "G":
        return "G"
    if pos in ("D", "LD", "RD"):
        return "D"
    return "F"


def _signed(player) -> bool:
    c = getattr(player, "contract", None)
    try:
        return bool(c is not None and int(
            getattr(c, "years_remaining", 0) or 0) > 0)
    except Exception:
        return False


def _grade_idx(player) -> int:
    """Displayed (scouted) grade index -- the only grade AI may read."""
    g = str(getattr(player, "potential_grade", "C") or "C").strip().upper()
    if g in _GRADE_LADDER:
        return _GRADE_LADDER.index(g)
    return _GRADE_LADDER.index(g[:1]) if g[:1] in _GRADE_LADDER else 4


def _human(team) -> bool:
    try:
        from game_classes import is_human_managed
        return bool(is_human_managed(team))
    except Exception:
        return bool(getattr(team, "is_user_team", False)
                    or getattr(team, "is_human_managed", False))


def _nhl_teams(league) -> List[Any]:
    out = []
    for t in getattr(league, "teams", None) or []:
        if str(getattr(t, "league_name", "National Hockey League")
               ) == "American Hockey League":
            continue
        try:
            if int(getattr(t, "league_level", 1) or 1) == 2:
                continue
        except Exception:
            pass
        out.append(t)
    return out


def _season_of(d: date) -> int:
    return d.year if d.month >= 7 else d.year - 1


def _env(league_name: str) -> Dict[str, float]:
    try:
        from prospect_development import LEAGUE_ENVIRONMENTS
        return LEAGUE_ENVIRONMENTS.get(
            _ENV_ALIAS.get(league_name, league_name),
            {"nhle": 0.4, "par": 68, "games": 60,
             "dev_junior": 1.0, "dev_pro": 1.0})
    except Exception:
        return {"nhle": 0.4, "par": 68, "games": 60,
                "dev_junior": 1.0, "dev_pro": 1.0}


def _poisson(rng: random.Random, lam: float) -> int:
    if lam <= 0:
        return 0
    limit = math.exp(-min(lam, 12.0))
    k, p = 0, 1.0
    while p > limit:
        k += 1
        p *= rng.random()
    return k - 1


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

def ensure_state(league) -> Dict[str, Any]:
    """Pipeline league state inside revolutionary_state (persisted)."""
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
    st = root.get("pipeline")
    if not isinstance(st, dict) or st.get("version") != VERSION:
        st = {"version": VERSION, "base_seed": 20261223,
              "last_tick": None, "last_weekly": None, "season": None,
              "dedupe": {}, "news_queue": [],
              "metrics": {"days": 0, "games": 0, "injuries": 0,
                          "callups": 0, "senddowns": 0, "promotions": 0,
                          "loans": 0, "loan_returns": 0, "signings": 0,
                          "expiries": 0, "dev_bumps": 0, "inbox": 0}}
        root["pipeline"] = st
    st.setdefault("metrics", {})
    st.setdefault("dedupe", {})
    st.setdefault("news_queue", [])
    for _k in ("league_games", "league_playoff_games", "champions"):
        st["metrics"].setdefault(_k, 0)
    return st


def _leagues_module():
    """pipeline_leagues (standings/playoffs), or None if unavailable.

    Lazy + guarded: the farm loop must keep working (statistical
    external games) even if the league layer fails to import.
    """
    try:
        import pipeline_leagues as _plg
        return _plg
    except Exception:
        return None


def _fresh_live(season: int) -> Dict[str, Any]:
    return {"season": season, "league": "", "gp": 0, "g": 0, "a": 0,
            "pts": 0, "plus_minus": 0, "pim": 0, "w": 0, "l": 0,
            "sv": 0, "sa": 0, "ga": 0, "so": 0, "last10": [],
            "playoff_gp": 0, "playoff_pts": 0,
            "injury_days_lost": 0, "consumed": False}


def player_state(player, season: Optional[int] = None) -> Dict[str, Any]:
    """Per-player pipeline dict (plain data; rides the player save)."""
    st = getattr(player, "pipeline_state", None)
    if not isinstance(st, dict):
        st = {}
        try:
            player.pipeline_state = st
        except Exception:
            pass
    st.setdefault("route", "")
    st.setdefault("league", "")
    st.setdefault("role", "middle")
    st.setdefault("minutes", 0.0)
    st.setdefault("manual", False)
    st.setdefault("loan", None)          # {route,league,until,from}
    st.setdefault("injury_days", 0)
    st.setdefault("injury_total", 0)
    st.setdefault("last_move", None)     # ISO date
    st.setdefault("last_ahl_gp", 0)
    st.setdefault("dev_bumps", 0)
    st.setdefault("rights_warned", [])
    # pipeline_leagues layer: club identity, form context, honours.
    st.setdefault("club", None)
    st.setdefault("club_name", "")
    st.setdefault("club_by_league", {})
    st.setdefault("club_form", None)
    st.setdefault("club_record", "")
    st.setdefault("context_factor", 1.0)
    st.setdefault("honours", [])
    st.setdefault("honour_boost_until", None)
    live = st.get("live")
    if not isinstance(live, dict):
        live = _fresh_live(season or 0)
        st["live"] = live
    if season is not None and live.get("season") != season:
        # New season: last year's live line was consumed (or not) by
        # the offseason evaluator; start clean.
        st["live"] = _fresh_live(season)
    return st


def normalized_role_quality(route: str, role: Optional[str],
                            minutes: Optional[float] = None) -> float:
    """Role quality relative to the route's default role, 0.70..1.18.

    The route's character (Europe buries teens, juniors play them) is
    already priced by the league development multiplier, so the live
    role term only prices *this player's* usage vs his route norm --
    a scratch is penalized, a star rewarded, a default-role prospect
    is neutral. Used by the offseason environment factor.
    """
    try:
        from pipeline_world import ROUTES, role_quality
        profile = ROUTES.get(route)
        if profile is None:
            return 1.0
        rq = role_quality(route, role, minutes)
        if minutes is not None:
            # Like-for-like: minutes quality vs the minutes a
            # default-role player on this route would play. (Role-name
            # quality and minutes quality are different scales;
            # comparing across them buries/rewards by construction.)
            base_minutes = profile.reference_minutes * _ROLE_MINUTES.get(
                profile.default_role, 0.9)
            base = role_quality(route, None, base_minutes)
        else:
            base = role_quality(route, profile.default_role, None)
        return max(0.70, min(1.18, rq / base)) if base else 1.0
    except Exception:
        return 1.0


# ---------------------------------------------------------------------------
# Assignment derivation + eligibility
# ---------------------------------------------------------------------------

def _derive_league(player, route: str, rng: random.Random) -> str:
    where = str(getattr(player, "playing_where", "") or "").strip()
    for lg in ROUTE_LEAGUES.get(route, ()):
        if where.upper() == lg.upper():
            return lg
    jl = str(getattr(player, "junior_league", "") or "").strip().upper()
    if jl in ROUTE_LEAGUES.get(route, ()):
        return jl
    farm = str(getattr(player, "farm_league", "") or "").strip()
    if farm.upper() in [x.upper() for x in ROUTE_LEAGUES.get(route, ())]:
        return farm if farm in ROUTE_LEAGUES[route] else farm.upper()
    try:
        from prospect_development import assign_prospect_league
        lg = assign_prospect_league(player, None, rng)
        if _LEAGUE_ROUTE.get(lg) == route:
            return lg
    except Exception:
        pass
    nat = str(getattr(player, "nationality", "") or "").lower()
    if route == "europe":
        for key, lg in (("swed", "SHL"), ("finn", "Liiga"),
                        ("russia", "KHL"), ("czech", "NL"),
                        ("german", "DEL"), ("switz", "NL")):
            if key in nat:
                return lg
        return "SHL"
    return ROUTE_LEAGUES[route][0]


def _prospect_route(player, rng: random.Random) -> Tuple[str, str]:
    """Route/league for a player on team.prospects."""
    where = str(getattr(player, "playing_where", "") or "").strip()
    route = _LEAGUE_ROUTE.get(where) or _LEAGUE_ROUTE.get(where.upper())
    age = int(getattr(player, "age", 19) or 19)
    if route in ("ahl", "minor") and not _signed(player):
        route = None  # unsigned "AHL"/"ECHL" label is aspirational
    if route is None:
        try:
            from prospect_development import assign_prospect_league
            lg = assign_prospect_league(player, None, rng)
            route = _LEAGUE_ROUTE.get(lg, "juniors")
            return route, lg
        except Exception:
            route = "juniors" if age <= 20 else "europe"
    # Age-out / eligibility transitions the label may have missed.
    if route == "juniors" and age >= 21:
        route = "ahl" if _signed(player) else "europe"
    if route == "college" and (_signed(player) or age >= 25):
        route = "ahl" if _signed(player) else "europe"
    if route == "juniors" and where.upper() == "USHL" and age >= 19 \
            and not _signed(player):
        return "college", "NCAA"
    return route, _derive_league(player, route, rng)


def sync_assignment(league, team, player, list_name: str,
                    current_date: date) -> Dict[str, Any]:
    """Adopt the assignment the roster lists imply; stamp role/minutes.

    External moves (UI, MP host handlers, trades, waivers, signing)
    change lists / ``playing_where``; the next tick adopts them. A
    manual assignment made through :func:`assign_player` is respected
    while it stays eligible and list-compatible.
    """
    season = _season_of(current_date)
    st = player_state(player, season)
    # Fast path (32 clubs x ~68 players x every day): assignment is
    # already stamped and nothing external changed. External moves
    # change the list or playing_where, which breaks this check and
    # falls through to full derivation; age-out transitions are
    # re-derived weekly and at season change (live season mismatch
    # resets in player_state, route re-derives below when the label
    # no longer matches).
    _route = st.get("route")
    if _route and st.get("league") and st.get("minutes") is not None:
        _where = str(getattr(player, "playing_where", "") or "")
        _consistent = (
            (list_name == "roster" and _route == "nhl")
            or (list_name == "ahl_roster"
                and _route in ("ahl", "europe")
                and _where == st.get("league"))
            or (list_name == "prospects" and _route != "nhl"
                and _where == st.get("league")))
        _age = int(getattr(player, "age", 19) or 19)
        if _route == "juniors" and _age >= 21:
            _consistent = False
        if _route == "college" and (_age >= 25 or _signed(player)):
            _consistent = False
        if _consistent:
            return st
    rng = random.Random(f"pipeline-derive-{getattr(player, 'id', 0)}")
    loan = st.get("loan") if isinstance(st.get("loan"), dict) else None

    if list_name == "roster":
        route, lg = "nhl", "NHL"
        st["loan"] = None
    elif list_name == "ahl_roster":
        if loan and loan.get("route") == "europe":
            route, lg = "europe", loan.get("league") or "SHL"
        else:
            where = str(getattr(player, "playing_where", "") or "")
            if _LEAGUE_ROUTE.get(where) == "europe" and _signed(player):
                route, lg = "europe", where
            else:
                route, lg = "ahl", "AHL"
    else:  # prospects
        if loan and loan.get("route") in ("europe", "ahl"):
            route = loan["route"]
            lg = loan.get("league") or _derive_league(player, route, rng)
        else:
            route, lg = _prospect_route(player, rng)

    if st.get("manual") and st.get("route") and list_name != "roster":
        ok, _ = validate_assignment(player, st["route"])
        compatible = not (st["route"] == "ahl"
                          and list_name == "prospects"
                          and not _signed(player))
        if ok and compatible and st["route"] != "nhl":
            route = st["route"]
            lg = st.get("league") or _derive_league(player, route, rng)

    changed = (st.get("route") != route or st.get("league") != lg)
    st["route"], st["league"] = route, lg
    if route != "nhl":
        try:
            player.playing_where = lg
        except Exception:
            pass
    # Rights holder follows the asset: a traded prospect's rights move
    # with the object in this game.
    if getattr(player, "rights_team", "") and team is not None:
        try:
            player.rights_team = getattr(team, "team_name",
                                         player.rights_team)
        except Exception:
            pass
    if changed or not st.get("minutes"):
        _stamp_role(player, st)
    return st


def _role_for(player, route: str, league_name: str) -> str:
    ovr = _overall(player)
    par = float(_env(league_name).get("par", 68))
    edge = ovr - par
    if _is_goalie(player):
        return "star" if edge >= 4 else "top" if edge >= -2 \
            else "middle" if edge >= -7 else "depth"
    if edge >= 7:
        return "star"
    if edge >= 3:
        return "top"
    if edge >= -3:
        return "middle"
    if edge >= -8:
        return "depth"
    return "scratch"


def _stamp_role(player, st: Dict[str, Any], role: Optional[str] = None):
    route, lg = st.get("route") or "ahl", st.get("league") or "AHL"
    if role is None:
        role = _role_for(player, route, lg)
    st["role"] = role
    try:
        from pipeline_world import ROUTES
        ref = ROUTES[route].reference_minutes if route in ROUTES else 19.0
    except Exception:
        ref = 19.0
    if _is_goalie(player):
        st["minutes"] = 60.0 if role in ("star", "top") else 0.0
    else:
        st["minutes"] = round(ref * _ROLE_MINUTES.get(role, 0.9), 1)


def validate_assignment(player, route: str) -> Tuple[bool, str]:
    """Eligibility rulebook for an explicit pipeline assignment."""
    route = str(route or "").strip().lower()
    age = int(getattr(player, "age", 20) or 20)
    signed = _signed(player)
    try:
        from game_classes import junior_track_of, prospect_ahl_eligible
        track = junior_track_of(player)
        ahl_ok = prospect_ahl_eligible(player)
    except Exception:
        track, ahl_ok = "EUROPE", True
    if route == "nhl":
        if not signed:
            return False, "unsigned prospects cannot play in the NHL"
        if getattr(player, "is_injured", False):
            return False, "he is injured"
        return True, ""
    if route == "ahl":
        if not signed:
            return False, "the AHL requires a signed contract"
        if not ahl_ok:
            return False, ("under-20 CHL prospects go back to junior "
                           "(19-year-old first-rounders excepted)")
        return True, ""
    if route == "juniors":
        if track != "CHL" and str(getattr(player, "junior_league", "")
                                  ).upper() not in ROUTE_LEAGUES["juniors"]:
            return False, "he is not on a junior track"
        if age >= 21:
            return False, "he has aged out of junior"
        return True, ""
    if route == "college":
        if signed:
            return False, ("signing an NHL contract ended his NCAA "
                           "eligibility")
        if track != "NCAA" and str(getattr(player, "junior_league", "")
                                   ).upper() not in ("NCAA", "USHL"):
            return False, "he is not on a college track"
        if age >= 25:
            return False, "he has aged out of college hockey"
        return True, ""
    if route == "europe":
        return True, ""
    if route == "minor":
        if not signed:
            return False, "the ECHL requires a signed contract"
        return True, ""
    return False, f"unknown pipeline route {route!r}"


def _needs_waivers(player) -> bool:
    try:
        from waiver_logic import is_waiver_eligible
        return bool(is_waiver_eligible(player))
    except Exception:
        return bool(int(getattr(player, "age", 0) or 0) >= 25
                    or int(getattr(player, "nhl_games_played", 0) or 0)
                    >= 160)


def _cap_room(team) -> Optional[int]:
    """Day-gate headroom (buried/dead spent, LTIR relief honored).

    Team.cap_space is cap - total charge: no LTIR pool, filler charge
    included -- it blocked legal LTIR recalls and, paired with the
    salary-only price below, let bonus-heavy promotions through."""
    try:
        from salary_cap_system import cap_headroom
        return int(cap_headroom(team))
    except Exception:
        return None


def _move_lists(team, player, dest_list: str):
    for attr in ("roster", "ahl_roster", "prospects"):
        lst = getattr(team, attr, None)
        if isinstance(lst, list):
            while player in lst:  # all copies, not one (dup root)
                lst.remove(player)
    lst = getattr(team, dest_list, None)
    if not isinstance(lst, list):
        lst = []
        try:
            setattr(team, dest_list, lst)
        except Exception:
            return
    if player not in lst:
        lst.append(player)
    try:
        player.team_name = getattr(team, "team_name", player.team_name)
    except Exception:
        pass


def assign_player(league, team, player, route: str, current_date: date,
                  role: Optional[str] = None,
                  loan_days: Optional[int] = None,
                  actor: str = "ai") -> Tuple[bool, str]:
    """Move a player to a pipeline route, enforcing the rulebook.

    This is the one mutation path AI decisions and (future) UI/MP host
    handlers share. ``loan_days`` makes a Europe/AHL assignment a loan
    with an expiry; without it the assignment is open-ended.
    """
    route = str(route or "").strip().lower()
    ok, why = validate_assignment(player, route)
    if not ok:
        return False, why
    st = player_state(player, _season_of(current_date))
    rng = random.Random(f"pipeline-derive-{getattr(player, 'id', 0)}")
    lg = _derive_league(player, route, rng) if route != "nhl" else "NHL"

    if route == "nhl":
        if active_roster_count(team) >= 23 \
                and player not in (getattr(team, "roster", []) or []):
            return False, "the NHL roster is full (23)"
        try:
            import ahl_system as _ahl
            block = _ahl.ahl_recall_block_reason(player)
        except Exception:
            block = None
        if block and player in (getattr(team, "ahl_roster", []) or []):
            return False, block
        room = _cap_room(team)
        # Incremental gate cost at AAV (bonus included): a farm player
        # already counts his buried charge, a prospect counts nothing,
        # a roster player counts in full already.
        try:
            from salary_cap_system import (player_aav,
                                           minor_league_cap_charge)
            _aav = int(player_aav(player) or 0)
            if player in (getattr(team, "ahl_roster", None) or []):
                _cost = _aav - int(minor_league_cap_charge(player) or 0)
            elif player in (getattr(team, "roster", None) or []):
                _cost = 0
            else:
                _cost = _aav
        except Exception:
            _cost = int(getattr(getattr(player, "contract", None),
                                "salary", 0) or 0)
        if room is None or _cost > room:
            return False, "not enough cap space to recall him"
        _move_lists(team, player, "roster")
        st["loan"] = None
        try:
            player.nhl_audition = {
                "goals": getattr(player, "goals", 0) or 0,
                "assists": getattr(player, "assists", 0) or 0,
                "games_played": getattr(player, "games_played", 0) or 0}
        except Exception:
            pass
        try:
            from roster_limits import _stamp_recall_effects
            _stamp_recall_effects(team, player)
        except Exception:
            pass
    elif route == "ahl":
        was_nhl = player in (getattr(team, "roster", []) or [])
        # No actor carve-out: a user/manual assignment of a
        # waiver-eligible NHL player to the AHL must clear the wire
        # exactly like an AI one (the actor=="ai" condition was a
        # quiet-demotion bypass for any non-AI caller).
        if was_nhl and _needs_waivers(player):
            return False, "he must clear waivers to be assigned"
        # PD-21 claim-and-bury: even a waiver-exempt claimed player
        # needs re-waivers for an AHL bury within 30 days of claim.
        if was_nhl:
            try:
                import exploit_rulings_pd21 as _pd21_pipe
                _bury_why = _pd21_pipe.claim_bury_block_reason(
                    player, getattr(team, "team_name", ""), current_date)
            except Exception:
                _bury_why = ""
            if _bury_why:
                return False, _bury_why
        _move_lists(team, player, "ahl_roster")
        if was_nhl:
            try:
                import ahl_system as _ahl
                _ahl.stamp_ahl_assignment(player)
            except Exception:
                pass
            try:
                player.nhl_audition = None
            except Exception:
                pass
        st["loan"] = ({"route": "ahl", "league": "AHL",
                       "until": (current_date
                                 + timedelta(days=int(loan_days))
                                 ).isoformat(), "from": st.get("route")}
                      if loan_days else None)
    elif route == "europe" and _signed(player) and (
            player in (getattr(team, "ahl_roster", []) or [])
            or loan_days):
        # A signed player in Europe is on loan from the pro club; he
        # stays on the farm list (rights/contract home) but plays --
        # and logs stats -- in Europe. ahl_system skips him.
        if player not in (getattr(team, "ahl_roster", []) or []):
            _move_lists(team, player, "ahl_roster")
        days = int(loan_days or 120)
        st["loan"] = {"route": "europe", "league": lg,
                      "until": (current_date
                                + timedelta(days=days)).isoformat(),
                      "from": "ahl"}
    else:  # juniors / college / unsigned europe: the prospects list
        _move_lists(team, player, "prospects")
        st["loan"] = None

    st["route"], st["league"] = route, lg
    st["manual"] = actor in ("user", "manual")
    st["last_move"] = current_date.isoformat()
    try:
        player.playing_where = lg
    except Exception:
        pass
    _stamp_role(player, st, role)
    return True, f"{_name(player)} assigned to {lg}."


def loan_player(league, team, player, route: str, current_date: date,
                days: int = 120, role: Optional[str] = None,
                actor: str = "ai") -> Tuple[bool, str]:
    if str(route).lower() not in ("europe", "ahl"):
        return False, "loans go to Europe or the AHL"
    if int(days) < LOAN_MIN_DAYS:
        return False, f"loans run at least {LOAN_MIN_DAYS} days"
    st = player_state(player, _season_of(current_date))
    if isinstance(st.get("loan"), dict):
        return False, "he is already on loan"
    return assign_player(league, team, player, route, current_date,
                         role=role, loan_days=int(days), actor=actor)


def recall_from_loan(league, team, player, current_date: date,
                     to_route: str = "ahl",
                     actor: str = "ai") -> Tuple[bool, str]:
    st = player_state(player, _season_of(current_date))
    if not isinstance(st.get("loan"), dict):
        return False, "he is not on loan"
    st["loan"] = None
    return assign_player(league, team, player, to_route, current_date,
                         actor=actor)


# ---------------------------------------------------------------------------
# Rights clock
# ---------------------------------------------------------------------------

def rights_clock(player, current_date: date) -> Optional[Dict[str, Any]]:
    """Days-to-expiry for an unsigned rights-held prospect, or None."""
    if _signed(player) or not getattr(player, "rights_team", ""):
        return None
    expiry_year = int(getattr(player, "rights_expiry_year", 0) or 0)
    if not expiry_year:
        return None
    expiry = date(expiry_year, 6, 1)
    days = (expiry - current_date).days
    state = ("expired" if days <= 0 else "final_month" if days <= 30
             else "closing" if days <= 180 else "open")
    return {"expiry": expiry.isoformat(), "days_left": days,
            "state": state,
            "rights_team": getattr(player, "rights_team", ""),
            "rights_type": getattr(player, "rights_type", "")}


def _sign_worthy(player) -> bool:
    """AI sign-or-lose bar, displayed information only."""
    return (_grade_idx(player) >= _GRADE_LADDER.index("C")
            or _overall(player) >= 64
            or int(getattr(player, "draft_round", 0) or 0) == 1)


# ---------------------------------------------------------------------------
# News / inbox
# ---------------------------------------------------------------------------

def _dedupe(state, key: str, current_date: date) -> bool:
    """True if this key is new (and record it)."""
    dd = state.setdefault("dedupe", {})
    if key in dd:
        return False
    dd[key] = current_date.isoformat()
    if len(dd) > 2000:
        for k in sorted(dd, key=lambda k: dd[k])[:500]:
            dd.pop(k, None)
    return True


def _news(state, app, current_date: date, story: str):
    if app is not None:
        try:
            app.add_news(story)
            return
        except Exception:
            pass
        try:
            app.news_log.append({"date": current_date, "story": story})
            return
        except Exception:
            pass
    q = state.setdefault("news_queue", [])
    q.append({"date": current_date.isoformat(), "story": story})
    del q[:-100]


def _inbox(state, team, current_date: date, subject: str, body: str,
           category: str = "Development", player=None,
           urgent: bool = False):
    inbox = getattr(team, "inbox", None)
    if inbox is None or not hasattr(inbox, "add_message"):
        return
    try:
        from game_classes import EmailMessage
        msg = EmailMessage(
            sender="Player Development", sender_type="Staff",
            subject=subject, content=body, date_sent=current_date,
            game_date_sent=current_date, category=category,
            is_important=urgent, is_urgent=urgent,
            priority=3 if urgent else 2,
            related_player_id=(str(getattr(player, "id", ""))
                               if player is not None else None),
            related_team=getattr(team, "team_name", None))
        inbox.add_message(msg)
        state["metrics"]["inbox"] = \
            int(state["metrics"].get("inbox", 0)) + 1
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Daily games / injuries (non-AHL routes; AHL lines belong to ahl_system)
# ---------------------------------------------------------------------------

def _in_window(league_name: str, d: date) -> Tuple[bool, float]:
    win = _LEAGUE_WINDOW.get(league_name)
    if not win:
        return False, 0.0
    (sm, sd), (em, ed), games = win
    season = _season_of(d)
    start = date(season, sm, sd) if sm >= 7 else date(season + 1, sm, sd)
    end = date(season + 1, em, ed) if em < 7 else date(season, em, ed)
    if not (start <= d <= end):
        return False, 0.0
    span = max(1, (end - start).days + 1)
    return True, min(0.85, games / span)


def _injury_roll(rng, player, st, route, minutes_factor) -> int:
    """Per-dressed-game injury risk; returns days (0 = healthy)."""
    from injury_data import injuries_on
    if not injuries_on():
        return 0
    proneness = float(getattr(player, "injury_proneness", 45) or 45)
    base = 0.006 if _is_goalie(player) else 0.009
    route_mult = {"ahl": 1.10, "juniors": 1.10, "college": 0.90,
                  "europe": 0.95}.get(route, 1.0)
    p = base * (0.5 + proneness / 100.0) * route_mult \
        * max(0.4, min(1.3, minutes_factor))
    if rng.random() >= p:
        return 0
    r = rng.random()
    if r < 0.55:
        return rng.randint(3, 10)
    if r < 0.85:
        return rng.randint(11, 28)
    if r < 0.97:
        return rng.randint(29, 60)
    return rng.randint(61, 120)


def _apply_injury(state, app, team, player, st, days, current_date,
                  report):
    st["injury_days"] = int(days)
    st["injury_total"] = int(days)
    try:
        player.is_injured = True
        player.injury_type = ("Upper-body injury" if days < 29
                              else "Long-term injury")
        player.games_remaining_injured = max(1, math.ceil(days / 3))
    except Exception:
        pass
    state["metrics"]["injuries"] = \
        int(state["metrics"].get("injuries", 0)) + 1
    report["injuries"].append({"player": _name(player),
                               "team": getattr(team, "team_name", ""),
                               "days": days, "route": st.get("route")})
    if days >= 29:
        try:
            player.morale = max(1, int(getattr(player, "morale", 70) or 70)
                                - 3)
        except Exception:
            pass
    if _human(team):
        _inbox(state, team, current_date,
               f"Injury: {_name(player)} out ~{days} days",
               f"{_name(player)} was injured playing for his "
               f"{st.get('league')} club and is expected to miss "
               f"about {days} days. His development pauses while he "
               f"recovers; no games will be logged for him.",
               category="Injuries", player=player, urgent=days >= 45)
    elif days >= 45 or _grade_idx(player) >= _GRADE_LADDER.index("A-"):
        _news(state, app, current_date,
              f"🏥 {_name(player)} ({getattr(team, 'team_name', '')} "
              f"prospect, {st.get('league')}) is out ~{days} days.")


def _play_game(rng, player, st, current_date, report, state, app, team,
               ctx=None):
    """One external-route game. ``ctx`` is the pipeline_leagues club
    game (opponent/result/playoff) when the league layer is live:
    production leans with club-vs-opponent strength, a goalie's W/L
    is his club's result, plus/minus leans with the real margin, and
    playoff games are counted separately in the live line."""
    lg = st["league"]
    env = _env(lg)
    live = st["live"]
    live.setdefault("playoff_gp", 0)
    live.setdefault("playoff_pts", 0)
    prod_mult = float((ctx or {}).get("prod_mult", 1.0) or 1.0)
    if live.get("league") and live["league"] != lg and live.get("gp"):
        pass  # mid-season league change: totals carry, label updates
    live["league"] = lg
    ovr = _overall(player)
    age = int(getattr(player, "age", 19) or 19)
    role = st.get("role", "middle")
    minutes_factor = _ROLE_MINUTES.get(role, 0.9)
    live["gp"] += 1
    if ctx and ctx.get("playoff"):
        live["playoff_gp"] += 1
    state["metrics"]["games"] = int(state["metrics"].get("games", 0)) + 1
    if _is_goalie(player):
        base_sv = 0.890 + (ovr - float(env["par"])) * 0.0016
        # A stronger club in front of him suppresses quality against.
        base_sv += (prod_mult - 1.0) * 0.03
        svp = max(0.820, min(0.960, rng.gauss(base_sv, 0.020)))
        sa = rng.randint(22, 38)
        ga = max(0, int(round(sa * (1.0 - svp))))
        sv = sa - ga
        if ctx is not None:
            win = bool(ctx.get("won"))
        else:
            win = rng.random() < max(0.15, min(0.85,
                                               0.5 + (0.90 - ga / max(sa, 1))
                                               * 2.0))
        live["sa"] += sa
        live["sv"] += sv
        live["ga"] += ga
        live["w" if win else "l"] += 1
        if ga == 0:
            live["so"] += 1
            if _human(team) and _dedupe(
                    state, f"so:{player.id}:{current_date}", current_date):
                _news(state, app, current_date,
                      f"🧱 {_name(player)} posted a shutout in the {lg}.")
        live["last10"] = (live["last10"] + [round(sv / max(sa, 1), 3)])[-10:]
    else:
        try:
            from prospect_development import _age_scoring_mult
            age_mult = _age_scoring_mult(age)
        except Exception:
            age_mult = 1.0
        exp_ppg = (1.0 + (ovr - float(env["par"])) * 0.055) * age_mult
        exp_ppg = max(0.03, min(2.6, exp_ppg)) * minutes_factor \
            * prod_mult
        pts = _poisson(rng, exp_ppg)
        if ctx and ctx.get("playoff"):
            live["playoff_pts"] += pts
        shoot = float(getattr(player, "shooting", 50) or 50)
        pas = float(getattr(player, "passing", 50) or 50)
        goal_share = max(0.25, min(0.60, 0.42 + (shoot - pas) / 400.0))
        goals = sum(1 for _ in range(pts) if rng.random() < goal_share)
        live["g"] += goals
        live["a"] += pts - goals
        live["pts"] += pts
        def_avg = (float(getattr(player, "defensive_awareness", 50) or 50)
                   + float(getattr(player, "checking", 50) or 50)) / 2.0
        pm_exp = (def_avg - (float(env["par"]) - 12)) * 0.016
        if ctx is not None:
            # Lean with the real club margin (bounded: he was on the
            # ice for part of it, not all of it).
            pm_exp += max(-1.2, min(1.2,
                                    float(ctx.get("margin", 0)) * 0.22))
        live["plus_minus"] += int(round(rng.gauss(pm_exp, 1.1)))
        if rng.random() < 0.14:
            live["pim"] += 2 if rng.random() < 0.85 else 5
        live["last10"] = (live["last10"] + [pts])[-10:]
        if pts >= 4 and _dedupe(
                state, f"big:{player.id}:{current_date}", current_date):
            _news(state, app, current_date,
                  f"🔥 {_name(player)} had a {pts}-point game in the "
                  f"{lg} ({getattr(team, 'team_name', '')} prospect).")
    days = _injury_roll(rng, player, st, st["route"], minutes_factor)
    if days:
        _apply_injury(state, app, team, player, st, days, current_date,
                      report)


# ---------------------------------------------------------------------------
# Weekly: roles, development texture, AI moves, human digest
# ---------------------------------------------------------------------------

_DEV_ATTRS = {
    "G": ["goaltending", "reflexes", "rebound_control", "composure",
          "positioning", "puck_handling"],
    "D": ["skating", "checking", "defensive_awareness", "hockey_iq",
          "stick_checking", "strength", "passing", "shot_blocking"],
    "F": ["skating", "shooting", "passing", "hockey_iq", "vision",
          "puck_protection", "offensive_awareness", "speed"],
}


def _weekly_development(rng, player, st, state, report):
    """Attribute texture at the old Sunday-pass magnitude, route-aware.

    Old pass: per attr/week p = base_rate * flat_modifier / 52 * 0.15
    (prospects 1.25, AHL 1.15), ceiling = potential_info. This keeps
    that budget and spends it by route age curve x normalized role x
    availability (injured weeks develop at 15%) x morale. The yearly
    age_one_year curve remains the main growth engine.
    """
    if bool(getattr(player, "emergency_filler", False)):
        return
    age = int(getattr(player, "age", 25) or 25)
    if age > 27:
        return
    info = getattr(player, "potential_info", None)
    if info is None:
        # Startup initializes potential_info for existing players;
        # later draftees/signings may lack it. Initialize lazily the
        # same way instead of silently skipping their development.
        try:
            from player_development_system import (
                initialize_player_potential)
            info = initialize_player_potential(player)
            player.potential_info = info
        except Exception:
            return
    try:
        from player_development_system import PlayerDevelopmentEngine
        base = PlayerDevelopmentEngine().calculate_base_development_rate(
            player)
    except Exception:
        base = 0.8 if age <= 19 else 0.6 if age <= 23 else 0.3
    if base <= 0:
        return
    route = st.get("route") or "ahl"
    try:
        from pipeline_world import ROUTES
        profile = ROUTES.get(route)
        age_factor = profile.age_factor(age) if profile else 0.8
    except Exception:
        age_factor = 0.8
    # Normalize so a default-role prospect at peak route age spends
    # roughly the old flat budget (1.15-1.25).
    route_mult = max(0.25, min(1.45, 1.20 * age_factor))
    role_mult = normalized_role_quality(route, st.get("role"),
                                        st.get("minutes")
                                        if not _is_goalie(player) else None)
    avail = 0.15 if int(st.get("injury_days", 0) or 0) > 0 else 1.0
    morale = float(getattr(player, "morale", 70) or 70)
    morale_mult = max(0.85, min(1.15, 1.0 + (morale - 70) * 0.003))
    # Club context (pipeline_leagues): form/strength/honours, bounded.
    # External routes only -- AHL context is the farm system itself.
    context_mult = 1.0
    if route in ("juniors", "college", "europe", "minor"):
        try:
            context_mult = max(0.92, min(1.10, float(
                st.get("context_factor", 1.0) or 1.0)))
        except Exception:
            context_mult = 1.0
    weekly = base * route_mult * role_mult * avail * morale_mult \
        * context_mult / 52.0
    p_bump = weekly * 0.15
    for attr in _DEV_ATTRS[_pos_group(player)]:
        if not hasattr(player, attr):
            continue
        try:
            ceiling = int(info.get_potential_for_attribute(attr))
            current = int(getattr(player, attr))
        except Exception:
            continue
        if current < ceiling and current < 100 \
                and rng.random() < p_bump:
            # Item 9: authority gate (shared texture budget with the
            # monthly engine -- prospects were drawing both).
            try:
                import development_authority as _da
                if not _da.grant(player, attr, 1, "pipeline"):
                    continue
            except Exception:
                setattr(player, attr, min(current + 1, ceiling, 100))
            st["dev_bumps"] = int(st.get("dev_bumps", 0)) + 1
            state["metrics"]["dev_bumps"] = \
                int(state["metrics"].get("dev_bumps", 0)) + 1
            report["dev_bumps"] += 1


def _form_ratio(player, st) -> Optional[float]:
    """Production vs expectation (skaters) / sv% edge (goalies)."""
    live = st.get("live") or {}
    if st.get("route") == "ahl":
        ledger = getattr(player, "ahl_stats", None)
        gp = int(getattr(ledger, "games_played", 0) or 0)
        if gp < 8:
            return None
        if _is_goalie(player):
            sv = float(getattr(ledger, "save_percentage", 0) or 0)
            return (sv - 0.885) * 20.0 if sv else None
        pts = int(getattr(ledger, "goals", 0) or 0) \
            + int(getattr(ledger, "assists", 0) or 0)
        exp = max(0.05, (_overall(player) - 54) * 0.04)
        return (pts / gp) / exp
    gp = int(live.get("gp", 0) or 0)
    if gp < 8:
        return None
    if _is_goalie(player):
        sa = int(live.get("sa", 0) or 0)
        if not sa:
            return None
        return (live["sv"] / sa - 0.885) * 20.0
    env = _env(st.get("league") or "OHL")
    exp = max(0.05, (1.0 + (_overall(player) - float(env["par"]))
                     * 0.055) * _ROLE_MINUTES.get(st.get("role"), 0.9))
    return (live["pts"] / gp) / exp


def _readiness(player, st) -> float:
    try:
        from prospect_development import callup_readiness
        score = float(callup_readiness(player))
    except Exception:
        score = max(0.0, min(100.0, (_overall(player) - 68) * 5))
    ratio = _form_ratio(player, st)
    if ratio is not None:
        score += max(-8.0, min(12.0, (ratio - 1.0) * 18.0))
    if int(st.get("injury_days", 0) or 0) > 0 \
            or getattr(player, "is_injured", False):
        score = -1.0
    return round(score, 1)


def _cooldown_ok(st, current_date: date) -> bool:
    last = st.get("last_move")
    if not last:
        return True
    try:
        return (current_date - date.fromisoformat(str(last))).days \
            >= MOVE_COOLDOWN_DAYS
    except Exception:
        return True


def _ai_weekly_team(league, team, current_date, state, app, report):
    """AI farm management for one club. Human clubs never reach here."""
    tname = getattr(team, "team_name", "")
    roster = list(getattr(team, "roster", []) or [])
    farm = list(getattr(team, "ahl_roster", []) or [])
    prospects = list(getattr(team, "prospects", []) or [])

    # 1) Promotions: signed, AHL-eligible, ready prospects turn pro.
    promoted = 0
    for p in sorted(prospects, key=lambda x: -_overall(x)):
        if promoted >= 2 or len(farm) >= 32:
            break
        st = player_state(p, _season_of(current_date))
        # At 20 a signed prospect turns pro once he can hold an AHL job.
        # Everyone used to need the NHL call-up bar (68, above the AHL
        # median of 64): two years on, 2 of 224 draftees were in the AHL.
        turning_pro = (int(getattr(p, "age", 0) or 0) >= 20
                       and _overall(p) >= AHL_JOB_OVERALL)
        if not _signed(p) or (st.get("route") == "juniors"
                              and not turning_pro):
            continue
        ok, _ = validate_assignment(p, "ahl")
        if not ok or not _cooldown_ok(st, current_date):
            continue
        if not turning_pro and _readiness(p, st) < 40 and _overall(p) < 68:
            continue
        done, _msg = assign_player(league, team, p, "ahl",
                                   current_date, actor="ai")
        if done:
            promoted += 1
            farm.append(p)
            state["metrics"]["promotions"] += 1
            report["moves"].append({"type": "promotion", "team": tname,
                                    "player": _name(p), "to": "AHL"})

    # 2) Loans: a young signed prospect buried in the AHL plays top
    #    minutes in Europe instead of watching. At most two active
    #    loans per club -- an org does not ship its whole farm out.
    active_loans = sum(
        1 for p in farm
        if isinstance(player_state(p, _season_of(current_date))
                      .get("loan"), dict))
    loaned = 0
    for p in sorted(farm, key=lambda x: -_grade_idx(x)):
        if loaned >= 1 or active_loans >= 2:
            break
        st = player_state(p, _season_of(current_date))
        if st.get("route") != "ahl" or isinstance(st.get("loan"), dict):
            continue
        if int(getattr(p, "age", 25) or 25) > 23 \
                or _grade_idx(p) < _GRADE_LADDER.index("C+"):
            continue
        if st.get("role") not in ("scratch", "depth"):
            continue
        if not _cooldown_ok(st, current_date) \
                or int(st.get("injury_days", 0) or 0) > 0:
            continue
        # Loan to the end of the European season (mid-April).
        season = _season_of(current_date)
        until = date(season + 1, 4, 15)
        days = (until - current_date).days
        if days < LOAN_MIN_DAYS:
            continue
        done, _msg = loan_player(league, team, p, "europe",
                                 current_date, days=days, role="top",
                                 actor="ai")
        if done:
            loaned += 1
            state["metrics"]["loans"] += 1
            report["moves"].append({"type": "loan", "team": tname,
                                    "player": _name(p),
                                    "to": st.get("league")})
            _news(state, app, current_date,
                  f"✈️ {tname} loan {_name(p)} to "
                  f"{st.get('league')} for top-line minutes.")

    # 3) Callups: injury holes first, then merit with an open spot.
    healthy = [p for p in roster
               if not getattr(p, "is_injured", False)
               and int(getattr(p, "games_remaining_injured", 0) or 0) <= 0]
    need_g = max(0, 2 - sum(1 for p in healthy if _is_goalie(p)))
    need_sk = max(0, 18 - sum(1 for p in healthy if not _is_goalie(p)))
    emergency = need_g + need_sk > 0
    candidates = []
    for p in farm:
        st = player_state(p, _season_of(current_date))
        if not _signed(p) or int(st.get("injury_days", 0) or 0) > 0 \
                or getattr(p, "is_injured", False):
            continue
        candidates.append((_readiness(p, st), p, st))
    candidates.sort(key=lambda x: -x[0])
    called = 0
    for score, p, st in candidates:
        if called >= 2 or active_roster_count(team) >= 23:
            break
        is_g = _is_goalie(p)
        if emergency:
            if is_g and need_g <= 0:
                continue
            if not is_g and need_sk <= 0:
                continue
        elif score < 50 and _overall(p) < 68:
            # Pool lane: readiness>=50 is ~78 ovr -- an absolute bar
            # far above a diluted NHL lineup's worst dressed skater.
            # Merit is relative: 68 (replacement level) or readiness
            # 50 surfaces; the daily merit swap handles full rosters.
            continue
        if not emergency and not _cooldown_ok(st, current_date):
            continue
        # A loaned player can be recalled for a real hole; a merit
        # callup waits for the loan to end.
        if isinstance(st.get("loan"), dict) and not emergency:
            continue
        done, _msg = assign_player(league, team, p, "nhl",
                                   current_date, actor="ai")
        if done:
            called += 1
            roster.append(p)
            if is_g:
                need_g = max(0, need_g - 1)
            else:
                need_sk = max(0, need_sk - 1)
            state["metrics"]["callups"] += 1
            report["moves"].append({"type": "callup", "team": tname,
                                    "player": _name(p), "to": "NHL",
                                    "readiness": score})
            _news(state, app, current_date,
                  f"⬆️ {tname} recall {_name(p)} from "
                  f"{st.get('league') or 'the farm'}.")

    # 4) Merit swap: full roster, farm player clearly better than the
    #    weakest waiver-exempt NHLer at his position group. Pool lane:
    #    was candidates[0] only, readiness>=65 (~81 ovr), weakest
    #    age<=26, +4 -- near-never fired. Now best-by-overall farm
    #    names, relative +3 gap, any age (waiver-eligible weakest is
    #    the daily merit pass's wire route; assign_player blocks it
    #    here). Up to 3 swaps/week.
    _swaps_done = 0
    for score, p, st in sorted(candidates, key=lambda x: -_overall(x[1])):
        if _swaps_done >= 3 or active_roster_count(team) < 23:
            break
        if _cooldown_ok(st, current_date) \
                and not isinstance(st.get("loan"), dict) \
                and p in (getattr(team, "ahl_roster", []) or []):
            group = _pos_group(p)
            weakest = None
            for q in roster:
                if _pos_group(q) != group or _needs_waivers(q):
                    continue
                if getattr(q, "is_injured", False):
                    continue
                if weakest is None or _overall(q) < _overall(weakest):
                    weakest = q
            if weakest is not None \
                    and _overall(p) >= _overall(weakest) + 3:
                qst = player_state(weakest, _season_of(current_date))
                if _cooldown_ok(qst, current_date):
                    down, _ = assign_player(league, team, weakest,
                                            "ahl", current_date,
                                            actor="ai")
                    up, _ = (assign_player(league, team, p, "nhl",
                                           current_date, actor="ai")
                             if down else (False, ""))
                    if down and up:
                        _swaps_done += 1
                        if weakest in roster:
                            roster.remove(weakest)
                        roster.append(p)
                        state["metrics"]["senddowns"] += 1
                        state["metrics"]["callups"] += 1
                        report["moves"].append(
                            {"type": "swap", "team": tname,
                             "player": _name(p), "to": "NHL",
                             "down": _name(weakest)})
                        _news(state, app, current_date,
                              f"⬆️ {tname} recall {_name(p)}; "
                              f"{_name(weakest)} assigned to the AHL.")


def _human_digest(league, team, current_date, state, report):
    """One weekly inbox digest per human club: decisions, not spam."""
    # Fortnightly digest: decisions, not a weekly spam channel.
    if not _dedupe(state, f"digest:{getattr(team, 'team_name', '')}:"
                   f"{current_date.toordinal() // 14}", current_date):
        return
    lines = []
    farm = list(getattr(team, "ahl_roster", []) or [])
    prospects = list(getattr(team, "prospects", []) or [])
    # Rights urgency.
    for p in prospects:
        clock = rights_clock(p, current_date)
        if clock and clock["days_left"] <= 180:
            lines.append(f"• Rights: {_name(p)} ({clock['rights_type']}) "
                         f"expire {clock['expiry']} "
                         f"({clock['days_left']} days) -- sign him or "
                         f"lose him.")
    # Callup candidate.
    cands = []
    for p in farm:
        st = player_state(p, _season_of(current_date))
        if _signed(p):
            cands.append((_readiness(p, st), p, st))
    cands.sort(key=lambda x: -x[0])
    if cands and cands[0][0] >= 40:
        score, p, st = cands[0]
        lines.append(f"• Callup watch: {_name(p)} ({st.get('league')}, "
                     f"{st.get('role')} role) readiness {score:.0f}.")
    # Buried prospect / loan candidate.
    for p in farm:
        st = player_state(p, _season_of(current_date))
        if st.get("route") == "ahl" and st.get("role") in ("scratch",
                                                           "depth") \
                and int(getattr(p, "age", 25) or 25) <= 23 \
                and _grade_idx(p) >= _GRADE_LADDER.index("C+"):
            lines.append(f"• Buried: {_name(p)} is a {st.get('role')} "
                         f"in the AHL -- a Europe loan would get him "
                         f"top-line minutes.")
            break
    # Top live performer.
    best = None
    for p in farm + prospects:
        st = player_state(p, _season_of(current_date))
        live = st.get("live") or {}
        gp = int(live.get("gp", 0) or 0)
        if gp >= 8 and not _is_goalie(p):
            ppg = live["pts"] / gp
            if best is None or ppg > best[0]:
                best = (ppg, p, st, live)
    if best:
        ppg, p, st, live = best
        club_bit = (f" for {st['club_name']}"
                    + (f" ({st['club_record']})"
                       if st.get("club_record") else "")
                    ) if st.get("club_name") else ""
        lines.append(f"• Cooking: {_name(p)} has {live['pts']} pts in "
                     f"{live['gp']} {st.get('league')} games{club_bit} "
                     f"({ppg:.2f}/game, {st.get('role')} role).")
    if lines:
        _inbox(state, team, current_date, "Pipeline report",
               "Your farm system this week:\n\n" + "\n".join(lines[:6]),
               category="Development")


def weekly_tick(league, current_date: date, app=None,
                rng: Optional[random.Random] = None) -> Dict[str, Any]:
    """Roles, development texture, AI moves, human digests."""
    state = ensure_state(league)
    if rng is None:
        rng = random.Random(
            f"pipeline-week-{state.get('base_seed')}-{current_date}")
    report: Dict[str, Any] = {"date": current_date.isoformat(),
                              "moves": [], "dev_bumps": 0}
    season = _season_of(current_date)
    for team in _nhl_teams(league):
        for list_name in ("ahl_roster", "prospects"):
            for p in list(getattr(team, list_name, []) or []):
                try:
                    st = sync_assignment(league, team, p, list_name,
                                         current_date)
                    # Role: talent base, form nudge one step.
                    if not st.get("manual"):
                        base_role = _role_for(p, st["route"], st["league"])
                        ratio = _form_ratio(p, st)
                        idx = _ROLE_LADDER.index(base_role)
                        if ratio is not None and ratio >= 1.35:
                            idx = min(len(_ROLE_LADDER) - 1, idx + 1)
                        elif ratio is not None and ratio <= 0.55:
                            idx = max(0, idx - 1)
                        _stamp_role(p, st, _ROLE_LADDER[idx])
                    # Detail levels: view-only/background leagues
                    # accrue stats in the weekly aggregate batch
                    # (same production model, no daily fixtures);
                    # enhanced leagues already played game-by-game.
                    if st["route"] in ("juniors", "college", "europe",
                                       "minor"):
                        try:
                            import pipeline_leagues as _plg_w
                            if _plg_w.detail_for(
                                    league, st["league"], app) \
                                    != "enhanced":
                                import prospect_world as _pw_w
                                _pw_w.weekly_batch_player(
                                    rng, p, st, current_date)
                        except Exception:
                            pass
                    _weekly_development(rng, p, st, state, report)
                    # Morale texture for external routes only (AHL
                    # morale is weekly_farm_confidence's job).
                    if st["route"] in ("juniors", "college", "europe") \
                            and int(st.get("injury_days", 0) or 0) <= 0:
                        try:
                            m = int(getattr(p, "morale", 70) or 70)
                            if st["role"] == "scratch" and m > 45:
                                p.morale = m - 1
                            elif st["role"] in ("top", "star") and m < 85:
                                p.morale = m + 1
                        except Exception:
                            pass
                except Exception:
                    continue
    for team in _nhl_teams(league):
        try:
            if _human(team):
                _human_digest(league, team, current_date, state, report)
            else:
                _ai_weekly_team(league, team, current_date, state, app,
                                report)
        except Exception:
            continue
    state["last_weekly"] = current_date.isoformat()
    return report


# ---------------------------------------------------------------------------
# Daily tick
# ---------------------------------------------------------------------------

def _rights_over(league, start, end, state, app, report):
    """The draft-rights clocks a long jump passed: clubs still get their
    say on each man before his rights run out."""
    day = start + timedelta(days=30)
    while day < end:
        for team in _nhl_teams(league):
            for player in list(getattr(team, "prospects", []) or []):
                try:
                    _rights_daily(league, team, player, player_state(
                        player, _season_of(day)), day, state, app, report)
                except Exception as e:
                    print(f"[pipeline] rights of {_name(player)}: {e!r}")
        day += timedelta(days=30)


def _rights_daily(league, team, player, st, current_date, state, app,
                  report):
    clock = rights_clock(player, current_date)
    if not clock:
        return
    days = clock["days_left"]
    human = _human(team)
    if days > 0:
        # AI sign-or-lose, checked daily so a date jump over the
        # deadline cannot strand a signable asset. College flight
        # risk: a B-or-better NCAA prospect aged 21+ gets signed
        # before his senior-year leverage peaks.
        if not human and _sign_worthy(player):
            college_risk = (
                clock["rights_type"] == "NCAA"
                and int(getattr(player, "age", 0) or 0) >= 21
                and _grade_idx(player) >= _GRADE_LADDER.index("B-"))
            if days <= 75 or college_risk:
                try:
                    done = bool(league.sign_drafted_prospect(team,
                                                             player))
                except Exception:
                    done = False
                if done:
                    state["metrics"]["signings"] += 1
                    report["signings"].append(
                        {"player": _name(player),
                         "team": getattr(team, "team_name", "")})
                    _news(state, app, current_date,
                          f"✍️ {getattr(team, 'team_name', '')} sign "
                          f"{_name(player)} to an entry-level contract "
                          f"before his rights expire.")
                    sync_assignment(league, team, player, "prospects",
                                    current_date)
                    return
        if human:
            for threshold in (180, 90, 30, 7):
                if days <= threshold and threshold not in \
                        st.get("rights_warned", []):
                    st.setdefault("rights_warned", []).append(threshold)
                    _inbox(state, team, current_date,
                           f"Rights clock: {_name(player)} "
                           f"({days} days)",
                           f"{_name(player)}'s draft rights "
                           f"({clock['rights_type']}) expire on "
                           f"{clock['expiry']} -- {days} days from "
                           f"now. Sign him before then or he walks "
                           f"for nothing.",
                           category="Contracts", player=player,
                           urgent=threshold <= 30)
                    break
        return
    # Expired: execute through the existing rollover outcome logic
    # (CHL re-entry / UFA / five-year retirement), on the right date.
    key = f"expiry:{getattr(player, 'id', '')}:{clock['expiry']}"
    if not _dedupe(state, key, current_date):
        return
    expiry_year = int(clock["expiry"][:4])
    news_before = len(getattr(league, "rights_news", []) or [])
    done = False
    try:
        reentries = getattr(league, "draft_reentries", None)
        if not isinstance(reentries, list):
            reentries = []
            league.draft_reentries = reentries
        news = getattr(league, "rights_news", None)
        if not isinstance(news, list):
            news = []
            league.rights_news = news
        league._rollover_one_prospect_rights(
            player, team, getattr(team, "team_name", "Team"),
            expiry_year, expiry_year, news, reentries)
        done = player not in (getattr(team, "prospects", []) or [])
    except Exception:
        done = False
    if not done:
        # Fallback: never leave an expired-rights player signable by
        # his old club past the deadline.
        try:
            if player in (getattr(team, "prospects", []) or []):
                team.prospects.remove(player)
            player.rights_team = ""
            player.rights_expiry_year = 0
            player.rights_type = ""
            player.team_name = "Free Agent"
            fa = getattr(league, "free_agents", None)
            if isinstance(fa, list) and player not in fa:
                fa.append(player)
        except Exception:
            pass
    state["metrics"]["expiries"] += 1
    report["expiries"].append({"player": _name(player),
                               "team": getattr(team, "team_name", "")})
    fresh = list(getattr(league, "rights_news", []) or [])[news_before:]
    for story in fresh:
        _news(state, app, current_date, f"📋 {story}")
    if human:
        _inbox(state, team, current_date,
               f"Rights expired: {_name(player)}",
               f"{_name(player)}'s draft rights expired unsigned on "
               f"{clock['expiry']}. He is no longer your asset.",
               category="Contracts", player=player, urgent=True)


def _one_day(league, current_date, state, app, report):
    rng = random.Random(
        f"pipeline-day-{state.get('base_seed')}-{current_date}")
    season = _season_of(current_date)
    # Free-agent injury recovery (pool lane): unsigned injured players
    # had no healing path at all (NHL countdown = roster only, pipeline
    # = org only), so 197/833 FAs sat injured forever and signing paths
    # filtered them out. Games-remaining ticks ~1 per 3 days.
    try:
        _ord = current_date.toordinal()
        for _p in list(getattr(league, "free_agents", None) or []):
            try:
                if not getattr(_p, "is_injured", False):
                    if str(getattr(_p, "ir_status", "None") or "None") \
                            in ("IR", "LTIR"):
                        _p.ir_status = "None"
                        _p.ir_placed_date = ""
                    continue
                _gr = int(getattr(_p, "games_remaining_injured", 0) or 0)
                _pid = getattr(_p, "id", None)
                _pid_n = _pid if isinstance(_pid, int) else __import__(
                    'rng_state').stable_seed(str(_pid or _p.full_name))
                if _gr <= 0 or (_ord + _pid_n % 3) % 3 == 0:
                    _gr -= 1
                if _gr <= 0:
                    _p.is_injured = False
                    _p.injury_type = "None"
                    _p.games_remaining_injured = 0
                    if str(getattr(_p, "ir_status", "None") or "None") \
                            in ("IR", "LTIR"):
                        _p.ir_status = "None"
                        _p.ir_placed_date = ""
                else:
                    _p.games_remaining_injured = _gr
            except Exception:
                continue
    except Exception:
        pass
    # Pipeline leagues first: sync assignments so club assignment /
    # strength snapshots see today's pool, advance club schedules /
    # standings / playoffs to today, then player stat lines below
    # play on their club's actual game days with the real result as
    # context. Host-authority already enforced by daily_tick; a
    # failure here degrades to statistical external games.
    plg = _leagues_module()
    leagues_live = False
    synced = set()
    if plg is not None:
        try:
            for team in _nhl_teams(league):
                for list_name in ("ahl_roster", "prospects"):
                    for player in list(getattr(team, list_name, [])
                                       or []):
                        try:
                            sync_assignment(league, team, player,
                                            list_name, current_date)
                            synced.add(id(player))
                        except Exception:
                            continue
            lg_report = plg.advance_day(league, current_date, app=app)
            leagues_live = not lg_report.get("error") \
                and lg_report.get("skipped") in (None,
                                                 "already_advanced")
            if leagues_live:
                state["metrics"]["league_games"] = int(
                    state["metrics"].get("league_games", 0)) \
                    + int(lg_report.get("games", 0) or 0)
                state["metrics"]["league_playoff_games"] = int(
                    state["metrics"].get("league_playoff_games", 0)) \
                    + int(lg_report.get("playoff_games", 0) or 0)
                state["metrics"]["champions"] = int(
                    state["metrics"].get("champions", 0)) \
                    + len(lg_report.get("champions") or [])
                report.setdefault("league_champions", []).extend(
                    lg_report.get("champions") or [])
        except Exception:
            leagues_live = False
    for team in _nhl_teams(league):
        for list_name in ("roster", "ahl_roster", "prospects"):
            for player in list(getattr(team, list_name, []) or []):
                try:
                    # The farm and the prospects were synced above.
                    st = player_state(player, _season_of(current_date)) \
                        if id(player) in synced else sync_assignment(
                            league, team, player, list_name, current_date)
                except Exception:
                    continue
                try:
                    # Loan expiry / return.
                    loan = st.get("loan")
                    if isinstance(loan, dict) and loan.get("until"):
                        try:
                            until = date.fromisoformat(str(loan["until"]))
                        except Exception:
                            until = None
                        if until is not None and current_date >= until:
                            st["loan"] = None
                            state["metrics"]["loan_returns"] += 1
                            report["loan_returns"].append(
                                {"player": _name(player),
                                 "team": getattr(team, "team_name", "")})
                            back = "ahl" if _signed(player) else "europe"
                            assign_player(league, team, player, back,
                                          current_date, actor="ai")
                            if _human(team):
                                _inbox(state, team, current_date,
                                       f"Loan ended: {_name(player)}",
                                       f"{_name(player)}'s loan has "
                                       f"ended and he has returned "
                                       f"to the organization.",
                                       player=player)
                            continue
                    # Stranded-injury rescue (pool lane): a player hurt
                    # on the NHL roster then demoted/traded down carried
                    # is_injured + games_remaining with injury_days=0 --
                    # the NHL countdown only ticks team.roster and this
                    # branch required injury_days>0, so he never healed
                    # (soak 2032: 312/597 AHL skaters stranded injured,
                    # incl. 58 of 90 AHL 80+ ovr). Seed the days clock
                    # from games remaining and let the branch below heal
                    # him. Healed-but-IR/LTIR farm players likewise park
                    # forever (ai_manage_ir scans roster only): assignment
                    # to the farm ends IR.
                    if list_name != "roster":
                        try:
                            if not getattr(player, "is_injured", False) \
                                    and str(getattr(
                                        player, "ir_status", "None")
                                        or "None") in ("IR", "LTIR"):
                                player.ir_status = "None"
                                player.ir_placed_date = ""
                            if getattr(player, "is_injured", False) \
                                    and int(st.get("injury_days", 0)
                                            or 0) <= 0:
                                _gr = int(getattr(
                                    player, "games_remaining_injured", 0)
                                    or 0)
                                if _gr <= 0:
                                    player.is_injured = False
                                    player.injury_type = "None"
                                    player.games_remaining_injured = 0
                                else:
                                    st["injury_days"] = _gr * 3
                                    st["injury_total"] = _gr * 3
                        except Exception:
                            pass
                    # Injury recovery (days-based; NHL roster players
                    # recover through the NHL games-missed system).
                    if list_name != "roster" \
                            and int(st.get("injury_days", 0) or 0) > 0:
                        st["injury_days"] = int(st["injury_days"]) - 1
                        st["live"]["injury_days_lost"] = int(
                            st["live"].get("injury_days_lost", 0)) + 1
                        if st["injury_days"] <= 0:
                            st["injury_days"] = 0
                            try:
                                player.is_injured = False
                                player.injury_type = "None"
                                player.games_remaining_injured = 0
                                if str(getattr(player, "ir_status",
                                               "None") or "None") \
                                        in ("IR", "LTIR"):
                                    player.ir_status = "None"
                                    player.ir_placed_date = ""
                            except Exception:
                                pass
                            if _human(team):
                                _inbox(state, team, current_date,
                                       f"Healthy: {_name(player)}",
                                       f"{_name(player)} has recovered "
                                       f"and is available for his "
                                       f"{st.get('league')} club.",
                                       category="Injuries",
                                       player=player)
                        else:
                            try:
                                player.games_remaining_injured = max(
                                    1, math.ceil(st["injury_days"] / 3))
                            except Exception:
                                pass
                        continue
                    if list_name == "prospects":
                        _rights_daily(league, team, player, st,
                                      current_date, state, app, report)
                        if player not in (getattr(team, "prospects", [])
                                          or []):
                            continue  # expired/signed-and-moved
                    if list_name == "roster":
                        continue  # NHL systems own NHL players
                    route, lg = st.get("route"), st.get("league")
                    if route == "ahl" and list_name == "ahl_roster":
                        # ahl_system owns the stat line; roll injury
                        # off dressed games (GP delta in the ledger).
                        ledger = getattr(player, "ahl_stats", None)
                        gp = int(getattr(ledger, "games_played", 0)
                                 or 0)
                        dressed = gp - int(st.get("last_ahl_gp", 0) or 0)
                        st["last_ahl_gp"] = gp
                        if dressed > 0 and not getattr(
                                player, "is_injured", False):
                            for _ in range(min(dressed, 3)):
                                days = _injury_roll(
                                    rng, player, st, "ahl",
                                    _ROLE_MINUTES.get(st.get("role"),
                                                      0.9))
                                if days:
                                    _apply_injury(state, app, team,
                                                  player, st, days,
                                                  current_date, report)
                                    break
                        continue
                    # External routes (+ AHL-route prospects not yet
                    # promoted). With pipeline_leagues live he plays
                    # on his club's actual game days -- regular
                    # season and playoffs -- with the club result as
                    # context; without it, the old statistical window
                    # probability stands.
                    if getattr(player, "is_injured", False):
                        continue
                    role = st.get("role", "middle")
                    ctx = None
                    # Detail levels (lane E): only enhanced leagues
                    # play game-by-game. View-only/background stats
                    # accrue in weekly_tick's aggregate batch.
                    if leagues_live and route in (
                            "juniors", "college", "europe", "minor") \
                            and plg.detail_for(league, lg, app) \
                            != "enhanced":
                        continue
                    if leagues_live and route in ("juniors", "college",
                                                  "europe", "minor"):
                        ctx = plg.player_game_context(
                            league, player, st, current_date, app=app)
                        if ctx is None:
                            continue  # his club is idle today
                        if _is_goalie(player):
                            start_p = {"star": 0.92, "top": 0.80,
                                       "middle": 0.49, "depth": 0.26,
                                       "scratch": 0.10}.get(role, 0.49)
                            if rng.random() >= start_p:
                                continue
                        else:
                            dress_p = 0.35 if role == "scratch" else 0.97
                            if rng.random() >= dress_p:
                                continue
                    else:
                        in_win, game_p = _in_window(lg or "",
                                                    current_date)
                        if not in_win:
                            continue
                        if _is_goalie(player):
                            start_p = {"star": 0.78, "top": 0.68,
                                       "middle": 0.42, "depth": 0.22,
                                       "scratch": 0.08}.get(role, 0.42)
                            if rng.random() >= game_p * start_p / 0.55:
                                continue
                        else:
                            dress_p = 0.35 if role == "scratch" else 0.97
                            if rng.random() >= game_p * dress_p:
                                continue
                    _play_game(rng, player, st, current_date, report,
                               state, app, team, ctx=ctx)
                except Exception:
                    continue


def daily_tick(league, current_date: date, app=None,
               host_authority: bool = True) -> Dict[str, Any]:
    """Advance the pipeline world to ``current_date``. Never raises.

    Idempotent per date; catch-up over date jumps; weekly decisions
    run when a week has elapsed. MP clients are a no-op (host owns
    the world; results arrive via STATE_SYNC).
    """
    report: Dict[str, Any] = {"date": str(current_date), "skipped": None,
                              "days_processed": 0, "injuries": [],
                              "moves": [], "signings": [],
                              "expiries": [], "loan_returns": [],
                              "dev_bumps": 0}
    try:
        if league is None or current_date is None:
            report["skipped"] = "no_league"
            return report
        if isinstance(current_date, str):
            current_date = date.fromisoformat(current_date[:10])
        if hasattr(current_date, "date") and not isinstance(
                current_date, date):
            current_date = current_date.date()
        if not host_authority or (
                app is not None
                and getattr(app, "mp_client", None) is not None
                and getattr(app, "mp_host", None) is None):
            report["skipped"] = "mp_client"
            return report
        # Dated world events (arena/affiliation/transfer/ban/
        # retirement/rule/expansion): idempotent, catch-up safe, and
        # applied even if the farm tick itself already ran today.
        try:
            import ehm_world as _ew
            report["world_events"] = _ew.advance_world(
                league, current_date)
        except Exception:
            report["world_events"] = []
        state = ensure_state(league)
        last = state.get("last_tick")
        last_date = None
        if last:
            try:
                last_date = date.fromisoformat(str(last))
            except Exception:
                last_date = None
        if last_date is not None and current_date <= last_date:
            report["skipped"] = "already_ticked"
            return report
        if last_date is None:
            days = [current_date]
        else:
            span = (current_date - last_date).days
            if span > CATCHUP_CAP_DAYS:
                # Long jump (new career / restored old save): evaluate
                # clocks at the final date, don't replay a year of
                # farm games nobody watched.
                days = [current_date]
                report["catchup_capped"] = span
                _rights_over(league, last_date, current_date, state, app,
                             report)
            else:
                days = [last_date + timedelta(days=i)
                        for i in range(1, span + 1)]
        for d in days:
            _one_day(league, d, state, app, report)
            state["metrics"]["days"] = \
                int(state["metrics"].get("days", 0)) + 1
            report["days_processed"] += 1
            # Weekly decisions on the same cadence whether the days
            # arrive one at a time or as a catch-up jump -- otherwise
            # role/dev/AI-move timing (and therefore stats) would
            # depend on how the GM pressed Continue.
            last_weekly = state.get("last_weekly")
            due = True
            if last_weekly:
                try:
                    due = (d - date.fromisoformat(
                        str(last_weekly))).days >= 7
                except Exception:
                    due = True
            if due:
                weekly = weekly_tick(league, d, app=app)
                report["moves"].extend(weekly.get("moves", []))
                report["dev_bumps"] += weekly.get("dev_bumps", 0)
                report["weekly"] = True
            # Prospect world (lane E): unowned junior/Euro/minor pool
            # lives on the same cadence -- enhanced leagues daily,
            # view-only/background weekly aggregate.
            try:
                import prospect_world as _pw
                _pwr = _pw.tick_day(league, d, app=app)
                report["prospect_world"] = _pwr
                if isinstance(_pwr.get("weekly"), dict):
                    report["dev_bumps"] += int(
                        _pwr["weekly"].get("dev_bumps", 0))
            except Exception:
                pass
        state["last_tick"] = current_date.isoformat()
        state["season"] = _season_of(current_date)
        report["metrics"] = dict(state.get("metrics") or {})
        return report
    except Exception as exc:  # a farm tick must never break the day
        report["error"] = str(exc)
        return report


# ---------------------------------------------------------------------------
# Offseason consumption + summaries
# ---------------------------------------------------------------------------

def live_season_for_offseason(player) -> Optional[Dict[str, Any]]:
    """The live farm season as a farm_season dict, if it is real.

    Returns None when there is no meaningful live sample (the caller
    then falls back to the statistical season simulation). AHL
    players read their ``ahl_stats`` ledger -- the same numbers the
    AHL screens showed all year.
    """
    st = getattr(player, "pipeline_state", None)
    live = st.get("live") if isinstance(st, dict) else None
    ledger = getattr(player, "ahl_stats", None)
    ahl_gp = int(getattr(ledger, "games_played", 0) or 0) \
        if ledger is not None else 0
    if ahl_gp >= 15:
        if _is_goalie(player):
            return {"league": "AHL", "gp": ahl_gp,
                    "w": int(getattr(ledger, "wins", 0) or 0),
                    "l": int(getattr(ledger, "losses", 0) or 0),
                    "sv_pct": round(float(
                        getattr(ledger, "save_percentage", 0) or 0), 3),
                    "gaa": round(float(
                        getattr(ledger, "goals_against_avg", 0) or 0), 2),
                    "live": True}
        pts = int(getattr(ledger, "goals", 0) or 0) \
            + int(getattr(ledger, "assists", 0) or 0)
        return {"league": "AHL", "gp": ahl_gp,
                "g": int(getattr(ledger, "goals", 0) or 0),
                "a": int(getattr(ledger, "assists", 0) or 0),
                "pts": pts, "ppg": round(pts / ahl_gp, 3),
                "plus_minus": int(getattr(ledger, "plus_minus", 0) or 0),
                "live": True}
    if isinstance(live, dict) and int(live.get("gp", 0) or 0) >= 15 \
            and not live.get("consumed"):
        gp = int(live["gp"])
        lg = live.get("league") or "OHL"
        if _is_goalie(player):
            sa = int(live.get("sa", 0) or 0)
            return {"league": lg, "gp": gp, "w": int(live.get("w", 0)),
                    "l": int(live.get("l", 0)),
                    "sv_pct": round(live["sv"] / sa, 3) if sa else 0.0,
                    "gaa": round(live["ga"] / gp, 2) if gp else 0.0,
                    "live": True}
        return {"league": lg, "gp": gp, "g": int(live.get("g", 0)),
                "a": int(live.get("a", 0)), "pts": int(live.get("pts", 0)),
                "ppg": round(live["pts"] / gp, 3),
                "plus_minus": int(live.get("plus_minus", 0)),
                "playoff_gp": int(live.get("playoff_gp", 0) or 0),
                "playoff_pts": int(live.get("playoff_pts", 0) or 0),
                "club": st.get("club_name", ""),
                "honours": list(st.get("honours") or []),
                "live": True}
    return None


def assignment_summary(league, team=None) -> Dict[str, Any]:
    """Counts by route + urgent rights, for hub/UI display."""
    state = ensure_state(league)
    counts: Dict[str, int] = {}
    urgent = []
    teams = [team] if team is not None else _nhl_teams(league)
    today = None
    if state.get("last_tick"):
        try:
            today = date.fromisoformat(str(state["last_tick"]))
        except Exception:
            today = None
    for t in teams:
        for list_name in ("ahl_roster", "prospects"):
            for p in getattr(t, list_name, []) or []:
                st = getattr(p, "pipeline_state", None) or {}
                route = st.get("route") or "unassigned"
                counts[route] = counts.get(route, 0) + 1
                if today is not None:
                    clock = rights_clock(p, today)
                    if clock and clock["days_left"] <= 180:
                        urgent.append(
                            {"player": _name(p),
                             "team": getattr(t, "team_name", ""),
                             "days_left": clock["days_left"],
                             "expiry": clock["expiry"]})
    urgent.sort(key=lambda x: x["days_left"])
    leagues = {}
    plg = _leagues_module()
    if plg is not None:
        try:
            leagues = plg.summary(league)
        except Exception:
            leagues = {}
    return {"counts": counts, "urgent_rights": urgent[:20],
            "metrics": dict(state.get("metrics") or {}),
            "last_tick": state.get("last_tick"), "leagues": leagues}
