# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Potential bands: a career roll that is earned, not dealt at creation.

Design (Caleb, 2026-12-23): he likes the idea of a potential *band* with a
career roll inside it, built out so the roll is NOT fixed when the player
is created.  This is an original implementation of that idea on this
game's own scales -- no external game's values, tables or text.

The model
---------
Every player carries a plain-dict ``potential_band``::

    low / high   the range his peak overall could land in (band tier)
    center       where the band was anchored (the true-grade ceiling at
                 seeding time; see below)
    mu           mean of the roll distribution, as a quantile of the
                 band (0 = bottom of the band, 1 = top).  Starts at the
                 band centre: nobody is dealt a bust or a boom.
    sigma        uncertainty of the roll; shrinks each scored growth year
    years/trend/reasons/history   the transparent audit trail

The development ceiling (``Player._potential_cap``, read by both the
yearly ``age_one_year`` curve and the monthly development engine) is the
band's expected landing spot, ``low + mu * (high - low)``.  At seeding
that equals the old true-grade ceiling exactly, so day one changes
nothing; what changes is that the ceiling can now *move within the band*
as evidence arrives.

Each growth year (skaters to 26, goalies to 28 -- goalies resolve later
and wider) the just-finished season is scored in [-1, 1] against what a
player of his age, role, league and band centre should produce:

- skaters: production (NHLe-adjusted) vs age/role/band expectation,
  goal scoring, defensive record (heavier for defencemen), awards /
  honours, minutes earned, team success, org/coach environment, and
  time lost to injury;
- goalies: save percentage and goals-against vs league/age par,
  workload earned, shutouts, wins, awards, environment, injury.

The score shifts ``mu`` toward the top or bottom of the band, weighted
by how prime the growth year is (17-20 counts most) and by sample size,
plus a small annual luck term: identical seasons do not produce
identical careers, and a bust (mu collapsing toward the band floor) or a
boom (mu climbing toward the band ceiling) stays possible even for a
player doing most things right -- it just stops being the *likely*
outcome.  Sigma shrinks as years are scored: the roll resolves.

No double-counting
------------------
- The band ceiling *replaces* the grade ceiling in ``_potential_cap``.
  The existing breakout/bust evaluators still move the true/displayed
  grades (belief, development speed, peak age), but a grade move no
  longer moves the ceiling itself -- the performance score is the one
  channel that moves the ceiling, so the same season is never paid
  twice at the cap.  The band is seeded *before* the evaluator runs in
  ``League.end_of_season`` for the same reason.
- Org/coach/role/injury already multiply growth through
  ``development_environment_factor``; in the score they are deliberately
  small terms (the score is mostly *production vs expectation*), and
  minutes mostly adjust the expectation rather than paying out directly.
- Monthly development reads the same ``_potential_cap``; there is no
  second growth channel here.  This module moves the ceiling only,
  never attributes.

Persistence / multiplayer
-------------------------
State is a plain dict of JSON-safe values on the player, so pickle saves
and the data-only MP snapshot graph carry it with no format change.
Old saves have no band: seeding is deterministic (no RNG -- centre from
the true grade, width from age/position), so backfilling on load, on a
client, or on the host produces the identical band.  Until the first
scored year the band re-anchors if the hidden true grade is still being
dealt (draft-generation gem rolls); after that the band is frozen and
only performance moves the roll.  The annual update itself is
host-authoritative: it runs only from ``League.end_of_season`` (the
host sim path; clients receive the result in the snapshot), requires an
explicit ``authority=True``, and is idempotent per (season, age) so a
re-entered end-of-season cannot score a year twice.  Scout belief
(:func:`scout_belief`) is a read-only projection that must not leak the
sealed roll: it is built only from the *displayed* grade, age/position,
scout quality, and a parallel public-evidence track (``pub_*`` fields)
scored against the displayed centre with no luck term.  It never reads
``mu``/``sigma``/``center``/``low``/``high``/sealed trend or reasons --
mutating every sealed field leaves the belief byte-identical (unit
tested).  Correlation with the true roll therefore comes only through
the public performance record, which is exactly what scouts can see.

Duck-typed and defensive throughout: plain numbers/dicts/objects with
the usual attribute names, never raises on odd input.
"""

import math
import random
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "BAND_VERSION", "grade_cap", "cap_to_grade", "band_half_width",
    "seed_band", "ensure_band", "get_band", "effective_ceiling",
    "performance_score", "annual_update", "scout_belief",
    "belief_line", "explain_line", "band_summary",
]

BAND_VERSION = 1

# Grade ceilings mirror Player._potential_cap (the live overall scale).
_GRADE_BASE = {"A": 87.0, "B": 82.0, "C": 76.0, "D": 69.0, "F": 62.0}
#: Steps between the letters, closer than half a letter so that every rung
#: is above the one below it (an A- used to cap under a B+).
_GRADE_STEP = {"A+": 90.0, "A-": 85.0, "B+": 84.0, "B-": 79.0,
               "C+": 78.0, "C-": 74.0, "D+": 71.0, "D-": 67.0}
_LADDER = ["F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+",
           "A-", "A", "A+"]

# NHLe translation factors, mirroring prospect_development's league table
# (imported live when available so the two never drift; this is the
# fallback for standalone use).
_NHLE_FALLBACK = {"OHL": 0.30, "WHL": 0.30, "QMJHL": 0.28, "USHL": 0.27,
                  "NCAA": 0.41, "SHL": 0.59, "Liiga": 0.54, "KHL": 0.83,
                  "AHL": 0.44, "NL": 0.50, "DEL": 0.50, "NHL": 1.0}
_LEAGUE_GAMES = {"OHL": 68, "WHL": 68, "QMJHL": 68, "USHL": 62,
                 "NCAA": 40, "SHL": 52, "Liiga": 60, "KHL": 68,
                 "AHL": 72, "NL": 52, "DEL": 52, "NHL": 82}

# Roll dynamics.  K is the mu shift for a perfect (+1) prime growth year
# at band centre; the 4*mu*(1-mu) factor makes the last stretch toward
# either edge progressively harder to earn (and to lose).
_K = 0.12
_LUCK_SD = 0.030          # annual unobserved-development luck (mu units)
_SIGMA0 = {"skater": 0.24, "goalie": 0.28}
_SIGMA_SHRINK = 0.80
_SIGMA_FLOOR = 0.04
_MU_MIN, _MU_MAX = 0.02, 0.98
_GROWTH_END = {"skater": 26, "goalie": 28}


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------
def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _f(v: Any, default: float = 0.0) -> float:
    try:
        if v is None:
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def _is_goalie(player: Any) -> bool:
    from position_utils import is_goalie as _shared_is_goalie
    return _shared_is_goalie(player)


def _is_defenceman(player: Any) -> bool:
    pos = getattr(getattr(player, "primary_position", None), "value", "")
    return str(pos or "").strip().upper() in ("D", "LD", "RD")


def _age(player: Any) -> int:
    return int(_f(getattr(player, "age", 25), 25) or 25)


def _overall(player: Any) -> float:
    try:
        return float(player.overall_rating())
    except Exception:
        return _f(getattr(player, "overall", 65), 65.0)


def grade_cap(grade: Any) -> float:
    """Overall ceiling a potential grade implies (live game scale)."""
    g = str(grade or "C").strip().upper() or "C"
    return _GRADE_STEP.get(g[:2], _GRADE_BASE.get(g[:1], 76.0))


def cap_to_grade(cap: float) -> str:
    """Nearest ladder grade for an overall ceiling (ties go higher)."""
    best, best_d = "C", 1e9
    for g in _LADDER:
        d = abs(grade_cap(g) - cap)
        if d <= best_d:
            best, best_d = g, d
    return best


def _true_grade(player: Any) -> str:
    return (str(getattr(player, "true_potential_grade", "") or "").strip()
            .upper()
            or str(getattr(player, "potential_grade", "C") or "C")
            .strip().upper() or "C")


def _displayed_grade(player: Any) -> str:
    return (str(getattr(player, "potential_grade", "C") or "C").strip()
            .upper() or "C")


def band_half_width(age: int, goalie: bool) -> float:
    """How far the peak could plausibly land from the band centre.

    Widest for teenagers (the roll is almost all unresolved), narrower
    as a player ages into his outcome; goalies wider at every age.
    """
    if age <= 18:
        w = 7.0
    elif age <= 20:
        w = 6.0
    elif age <= 23:
        w = 5.0
    elif age <= 26:
        w = 3.5
    else:
        w = 2.0
    return w + (1.5 if goalie else 0.0)


# ---------------------------------------------------------------------------
# Seeding / persistence
# ---------------------------------------------------------------------------
def _sanitize(band: Any) -> Optional[Dict[str, Any]]:
    """Validate a stored band dict; None if unusable (caller reseeds)."""
    if not isinstance(band, dict):
        return None
    try:
        low = _f(band.get("low"), float("nan"))
        high = _f(band.get("high"), float("nan"))
        mu = _f(band.get("mu"), float("nan"))
        if not (math.isfinite(low) and math.isfinite(high)
                and math.isfinite(mu)):
            return None
        if high - low < 2.0 or low < 40.0 or high > 99.0:
            return None
        band = dict(band)
        band["low"] = round(low, 2)
        band["high"] = round(high, 2)
        band["center"] = round(_f(band.get("center"), (low + high) / 2), 2)
        band["mu"] = round(_clamp(mu, _MU_MIN, _MU_MAX), 4)
        band["sigma"] = round(_clamp(_f(band.get("sigma"), 0.24),
                                     _SIGMA_FLOOR, 0.45), 4)
        band["years"] = max(0, int(_f(band.get("years"), 0)))
        band["trend"] = round(_f(band.get("trend"), 0.0), 4)
        band["score_ema"] = round(_clamp(_f(band.get("score_ema"), 0.0),
                                         -1.0, 1.0), 4)
        if not isinstance(band.get("reasons"), list):
            band["reasons"] = []
        # Public-evidence track (scout belief).  Old bands predate it:
        # defaults mean "no public evidence yet" -- belief must NOT
        # reconstruct it from sealed fields.
        band["pub_mu"] = round(_clamp(_f(band.get("pub_mu"), 0.5),
                                      _MU_MIN, _MU_MAX), 4)
        band["pub_trend"] = round(_f(band.get("pub_trend"), 0.0), 4)
        band["pub_score_ema"] = round(
            _clamp(_f(band.get("pub_score_ema"), 0.0), -1.0, 1.0), 4)
        band["pub_years"] = max(0, int(_f(band.get("pub_years"), 0)))
        if not isinstance(band.get("pub_reasons"), list):
            band["pub_reasons"] = []
        if not isinstance(band.get("history"), list):
            band["history"] = []
        band["v"] = BAND_VERSION
        return band
    except Exception:
        return None


from operator import itemgetter as _itemgetter

_BAND_SCALARS = _itemgetter(
    "v", "low", "high", "center", "mu", "sigma", "trend", "score_ema",
    "pub_mu", "pub_trend", "pub_score_ema", "years", "pub_years")
# Pass8 laneC perf: _is_sanitized was ~20us/call (10 round() + 10
# isfinite + table rebuild) on the per-player ensure/get path
# (~2.5% of advance CPU). Verdict cache keyed by id(band): a hit
# requires the identical scalar tuple (values AND types -- tuple
# equality alone conflates 1/1.0) and the identical three list
# objects (held by reference, so their ids cannot be reused; list
# contents are irrelevant, only list-ness is checked). The slow
# check below is a deterministic function of exactly those inputs,
# so a hit returns the identical verdict. Extra keys are ignored by
# both paths (sanitize copies them through). Bounded, cleared
# wholesale; a miss always recomputes exactly.
_SANITIZED_CACHE: Dict[int, Any] = {}
_SANITIZED_CACHE_MAX = 4096


def _is_sanitized(band: Any) -> bool:
    """True iff _sanitize(band) would return an equal dict (pass6 perf).

    Conservative: any doubt -> False, caller takes the full sanitize
    path.  Values are bit-identical either way; this only skips the
    copy + ~20 round/clamp calls on the hot ensure/get path
    (monthly development + reputation ensure call it per player).
    """
    if type(band) is dict:
        try:
            scalars = _BAND_SCALARS(band)
            lists = (band["reasons"], band["pub_reasons"],
                     band["history"])
        except Exception:
            return _is_sanitized_slow(band)
        hit = _SANITIZED_CACHE.get(id(band))
        if hit is not None and hit[0] == scalars \
                and hit[1] == tuple(map(type, scalars)) \
                and hit[2][0] is lists[0] and hit[2][1] is lists[1] \
                and hit[2][2] is lists[2]:
            return True
        result = _is_sanitized_slow(band)
        if result:
            if len(_SANITIZED_CACHE) >= _SANITIZED_CACHE_MAX:
                _SANITIZED_CACHE.clear()
            _SANITIZED_CACHE[id(band)] = (
                scalars, tuple(map(type, scalars)), lists)
        return result
    return _is_sanitized_slow(band)


def _is_sanitized_slow(band: Any) -> bool:
    if not isinstance(band, dict) or type(band.get("v")) is not int \
            or band.get("v") != BAND_VERSION:
        return False
    try:
        low, high, center = band["low"], band["high"], band["center"]
        if type(low) is not float or type(high) is not float \
                or type(center) is not float:
            return False
        if not (math.isfinite(low) and math.isfinite(high)
                and math.isfinite(center)):
            return False
        if high - low < 2.0 or low < 40.0 or high > 99.0:
            return False
        if round(low, 2) != low or round(high, 2) != high \
                or round(center, 2) != center:
            return False
        for key, lo, hi in (("mu", _MU_MIN, _MU_MAX),
                            ("sigma", _SIGMA_FLOOR, 0.45),
                            ("trend", None, None),
                            ("score_ema", -1.0, 1.0),
                            ("pub_mu", _MU_MIN, _MU_MAX),
                            ("pub_trend", None, None),
                            ("pub_score_ema", -1.0, 1.0)):
            v = band[key]
            if type(v) is not float or not math.isfinite(v):
                return False
            if round(v, 4) != v:
                return False
            if lo is not None and not (lo <= v <= hi):
                return False
        for key in ("years", "pub_years"):
            v = band[key]
            if type(v) is not int or v < 0:
                return False
        for key in ("reasons", "pub_reasons", "history"):
            if not isinstance(band[key], list):
                return False
        return True
    except Exception:
        return False

def get_band(player: Any) -> Optional[Dict[str, Any]]:
    """The stored band (sanitized copy) or None.  Never mutates."""
    try:
        stored = getattr(player, "potential_band", None)
        if _is_sanitized(stored):
            return dict(stored)
        return _sanitize(stored)
    except Exception:
        return None


#: Highest peak a band may hold. Every band used to stop at 94 and an A+
#: centred on 90, so nobody could ever be a 95 (Caleb, 2026-12-31:
#: generational players reach 95+, superstars can pass 91).
STAR_PEAK = 96.0
GENERATIONAL_PEAK = 99.0


def seed_band(player: Any, force: bool = False) -> Optional[Dict[str, Any]]:
    """Deal the band deterministically from the player's current state.

    Centre = true-grade ceiling (never below current overall -- a cap
    under the player he already is would be a lie), width by age and
    position, mu at centre so the effective ceiling equals the old
    grade ceiling on day one.  No RNG: host, client and old-save
    backfill all seed identically.
    """
    existing = get_band(player)
    if existing is not None and not force:
        return existing
    if not hasattr(player, "primary_position"):
        return None
    age = _age(player)
    goalie = _is_goalie(player)
    center = max(grade_cap(_true_grade(player)), _overall(player))
    peak = STAR_PEAK
    if getattr(player, "generational", False):
        peak = GENERATIONAL_PEAK
        center = max(center, _f(getattr(player, "potential", 0)))
    half = band_half_width(age, goalie)
    low = max(52.0, min(center, peak - 2.0) - half)
    # Never below the player he already is.
    high = max(min(peak, center + half), min(99.0, _overall(player)))
    if high - low < 2.0:                       # degenerate clamp guard
        high = min(peak, low + 2.0)
    mu = _clamp((center - low) / (high - low), _MU_MIN, _MU_MAX)
    band = {
        "v": BAND_VERSION,
        "low": round(low, 2), "high": round(high, 2),
        "center": round(center, 2),
        "mu": round(mu, 4),
        "sigma": _SIGMA0["goalie" if goalie else "skater"],
        "years": 0, "trend": 0.0, "score_ema": 0.0,
        "reasons": [], "history": [],
        "pub_mu": 0.5, "pub_trend": 0.0, "pub_score_ema": 0.0,
        "pub_years": 0, "pub_reasons": [],
        "seeded_age": age, "seeded_from": _true_grade(player),
        "last_key": "",
    }
    try:
        player.potential_band = band
    except Exception:
        return None
    return band


def _still_growing(player: Any) -> bool:
    """Past this age no year is ever scored, so a band set there stays."""
    kind = "goalie" if _is_goalie(player) else "skater"
    return _age(player) <= _GROWTH_END[kind]


def ensure_band(player: Any,
                reseed_if_truth_changed: bool = True
                ) -> Optional[Dict[str, Any]]:
    """Seed if missing/corrupt; re-anchor pre-first-year truth changes.

    Draft generation deals (and occasionally re-deals) the hidden true
    grade after generic field backfills run, so until the first scored
    growth year the band follows the truth it was seeded from.  Once a
    year is scored the band is frozen -- performance, not re-dealing,
    moves the roll from there.
    """
    stored = getattr(player, "potential_band", None)
    if _is_sanitized(stored):
        # Pass6 perf: already the sanitized state; previously this
        # copied the dict and stored the copy back on EVERY call
        # (identity churn + sanitize cost per player per ensure).
        # Returning the stored dict preserves mutation semantics:
        # the old code stored the very copy it returned.
        if (reseed_if_truth_changed and stored.get("years", 0) == 0
                and _still_growing(player)
                and str(stored.get("seeded_from", "")).upper()
                != _true_grade(player)):
            return seed_band(player, force=True)
        return stored
    band = get_band(player)
    if band is None:
        return seed_band(player, force=True)
    if (reseed_if_truth_changed and band.get("years", 0) == 0
            and _still_growing(player)
            and str(band.get("seeded_from", "")).upper() != _true_grade(player)):
        return seed_band(player, force=True)
    # Keep the sanitized copy as the stored state (self-healing saves).
    try:
        if getattr(player, "potential_band", None) is not band:
            player.potential_band = band
    except Exception:
        pass
    return band


def effective_ceiling(player: Any) -> Optional[float]:
    """Expected peak overall from the band, or None if no band yet.

    Read-only: an unseeded player (fresh draft class on a client, say)
    falls back to the grade ceiling in ``_potential_cap`` -- identical
    value, since seeding centres mu there.
    """
    # Pass8 laneC perf: read-only, so skip get_band's defensive copy
    # when the stored band is already sanitized (identical values;
    # _sanitize path unchanged for anything else).
    try:
        stored = getattr(player, "potential_band", None)
        band = stored if _is_sanitized(stored) else _sanitize(stored)
    except Exception:
        return None
    if band is None:
        return None
    eff = band["low"] + band["mu"] * (band["high"] - band["low"])
    # What he has done with his chances moves it too, past the band's own
    # edges if he keeps doing it (development_authority.review_player).
    if getattr(player, "moment", None):
        from development_authority import ceiling_lift, proven
        eff = min(STAR_PEAK if eff < STAR_PEAK else eff,
                  max(eff + ceiling_lift(player), proven(player)))
    return eff


# ---------------------------------------------------------------------------
# Season extraction
# ---------------------------------------------------------------------------
def _nhle(league: str) -> float:
    try:
        import prospect_development as _pd
        env = _pd.LEAGUE_ENVIRONMENTS.get(league)
        if env:
            return float(env["nhle"])
    except Exception:
        pass
    return _NHLE_FALLBACK.get(league, 0.44)


def _season(player: Any, context: Dict[str, Any]) -> Dict[str, Any]:
    """Normalize the just-finished season from whichever ledger holds it.

    ``context['source']`` ('farm' | 'nhl' | 'ahl') is the hook's word on
    which track the player was on -- farm_season/ahl_stats persist across
    years, so without the hint a stale ledger could be scored.  Without
    a hint, prefer a real NHL sample, then farm, then AHL.
    """
    farm = getattr(player, "farm_season", None)
    farm = farm if isinstance(farm, dict) else {}
    stats = getattr(player, "stats", None)
    ahl = getattr(player, "ahl_stats", None)
    source = str(context.get("source") or "").lower()

    def from_farm() -> Dict[str, Any]:
        league = str(farm.get("league")
                     or getattr(player, "farm_league", "") or "AHL").upper()
        return {"source": "farm", "league": league,
                "gp": int(_f(farm.get("gp"))),
                "g": _f(farm.get("g")), "a": _f(farm.get("a")),
                "pts": _f(farm.get("pts"),
                          _f(farm.get("g")) + _f(farm.get("a"))),
                "plus_minus": _f(farm.get("plus_minus")),
                "sv_pct": _f(farm.get("sv_pct")), "gaa": _f(farm.get("gaa")),
                "w": _f(farm.get("w")), "l": _f(farm.get("l")),
                "so": (_f(farm.get("so")) if farm.get("so") is not None
                       else None),
                "live": bool(farm.get("live")),
                "honours": list(farm.get("honours") or [])}

    def from_ledger(st: Any, src: str, league: str) -> Dict[str, Any]:
        gp = int(_f(getattr(st, "games_played", 0)))
        return {"source": src, "league": league, "gp": gp,
                "g": _f(getattr(st, "goals", 0)),
                "a": _f(getattr(st, "assists", 0)),
                "pts": _f(getattr(st, "goals", 0))
                       + _f(getattr(st, "assists", 0)),
                "plus_minus": _f(getattr(st, "plus_minus", 0)),
                "blocked": _f(getattr(st, "blocked_shots", 0)),
                "takeaways": _f(getattr(st, "takeaways", 0)),
                "sv_pct": _f(getattr(st, "save_percentage", 0)),
                "gaa": _f(getattr(st, "goals_against_avg", 0)),
                "w": _f(getattr(st, "wins", 0)),
                "l": _f(getattr(st, "losses", 0)),
                "so": _f(getattr(st, "shutouts", 0)),
                "live": True,
                "honours": []}

    if source == "farm":
        return from_farm()
    if source == "ahl":
        return from_ledger(ahl, "ahl", "AHL")
    if source == "nhl":
        return from_ledger(stats, "nhl", "NHL")
    if int(_f(getattr(stats, "games_played", 0))) >= 15:
        return from_ledger(stats, "nhl", "NHL")
    if int(_f(farm.get("gp"))) >= 10:
        return from_farm()
    if int(_f(getattr(ahl, "games_played", 0))) >= 15:
        return from_ledger(ahl, "ahl", "AHL")
    return from_farm() if farm else from_ledger(stats, "nhl", "NHL")


def _role_minutes(player: Any, context: Dict[str, Any]
                  ) -> Tuple[Optional[float], str]:
    """(minutes per game, role label) from pipeline state / context."""
    if context.get("minutes") is not None:
        return _f(context["minutes"]), str(context.get("role") or "")
    st = getattr(player, "pipeline_state", None)
    if isinstance(st, dict) and st.get("minutes"):
        return _f(st.get("minutes")), str(st.get("role") or "")
    toi = str(getattr(player, "avg_toi", "") or "")
    if ":" in toi:
        try:
            mm, ss = toi.split(":", 1)
            mins = int(mm) + int(ss) / 60.0
            if mins > 0:
                return mins, ""
        except Exception:
            pass
    return None, str(getattr(player, "squad_status", "") or "")


def _injury_share(player: Any, season: Dict[str, Any],
                  context: Dict[str, Any]) -> float:
    """Fraction of the season lost to injury, 0..1 (best available read)."""
    if context.get("injury_share") is not None:
        return _clamp(_f(context["injury_share"]), 0.0, 1.0)
    st = getattr(player, "pipeline_state", None)
    if isinstance(st, dict):
        live = st.get("live") if isinstance(st.get("live"), dict) else {}
        lost = _f(live.get("injury_days_lost")) or _f(st.get("injury_days"))
        if lost > 0:
            return _clamp(lost / max(60.0, lost + season["gp"] * 2.5),
                          0.0, 1.0)
    days = _f(getattr(player, "days_missed", 0))
    if days > 0:
        return _clamp(days / 200.0, 0.0, 1.0)
    return 0.0


def _awards(player: Any, season: Dict[str, Any],
            context: Dict[str, Any]) -> List[str]:
    out: List[str] = []
    for src in (context.get("awards"), context.get("honours"),
                season.get("honours")):
        if isinstance(src, (list, tuple)):
            out.extend(str(x) for x in src if x)
        elif src:
            out.append(str(src))
    st = getattr(player, "pipeline_state", None)
    if isinstance(st, dict) and isinstance(st.get("honours"), list):
        out.extend(str(x) for x in st["honours"] if x)
    year = context.get("season_year")
    if year:
        for acc in getattr(player, "career_accolades", None) or []:
            if isinstance(acc, dict) and str(acc.get("year")) in (
                    str(year), str(int(year) + 1) if str(year).isdigit()
                    else ""):
                out.append(str(acc.get("award") or "award"))
    # De-duplicate, keep order.
    seen, uniq = set(), []
    for a in out:
        if a.lower() not in seen:
            seen.add(a.lower())
            uniq.append(a)
    return uniq


def _team_success(player: Any, context: Dict[str, Any]) -> Optional[float]:
    """Team points/win share 0..1, or pipeline club context, if known."""
    if context.get("team_win_pct") is not None:
        return _clamp(_f(context["team_win_pct"]), 0.0, 1.0)
    team = context.get("team")
    if team is not None:
        w = _f(getattr(team, "wins", 0))
        l = _f(getattr(team, "losses", 0))
        ot = _f(getattr(team, "ot_losses", 0))
        if w + l + ot >= 10:
            return _clamp((w + 0.5 * ot) / (w + l + ot), 0.0, 1.0)
    st = getattr(player, "pipeline_state", None)
    if isinstance(st, dict) and st.get("context_factor"):
        # context_factor ~0.92..1.10 for club strength/form.
        return _clamp(0.5 + (_f(st["context_factor"], 1.0) - 1.0) * 2.5,
                      0.0, 1.0)
    return None


# ---------------------------------------------------------------------------
# Performance score
# ---------------------------------------------------------------------------
# Expected NHLe points/game for a forward tracking to his band centre,
# by age.  Original calibration against this game's farm/NHL production
# scales (a touted 18-year-old produces ~0.20 NHLe; a 24-year-old
# tracking to a top-six peak ~0.47).  Defencemen are scaled down, and
# the band centre scales the bar: an A-band kid must produce like one
# to climb, a C-band kid climbs on production a star would shrug at.
_EXP_NHLE = {17: 0.16, 18: 0.20, 19: 0.26, 20: 0.32, 21: 0.36, 22: 0.40,
             23: 0.44, 24: 0.47, 25: 0.50, 26: 0.52, 27: 0.53, 28: 0.53}


def _expected_nhle(age: int, center: float, is_d: bool,
                   minutes: Optional[float], role: str) -> float:
    exp = _EXP_NHLE.get(age, 0.53 if age > 28 else 0.16)
    exp *= 0.78 + 0.42 * _clamp((center - 62.0) / 28.0, 0.0, 1.0)
    if is_d:
        exp *= 0.55
    # Production vs role: heavy minutes raise the bar (and vice versa) --
    # minutes adjust the expectation instead of paying out directly, so
    # opportunity is not double-counted with the env growth factor.
    role_l = (role or "").lower()
    if role_l in ("star", "top", "top six", "top-six", "first line"):
        exp *= 1.15
    elif role_l in ("depth", "bottom", "fourth line", "scratch"):
        exp *= 0.80
    elif minutes is not None and not is_d:
        exp *= _clamp(0.82 + minutes / 55.0, 0.80, 1.18)
    elif minutes is not None and is_d:
        exp *= _clamp(0.85 + minutes / 80.0, 0.85, 1.15)
    return max(0.05, exp)


def performance_score(player: Any, context: Optional[Dict[str, Any]] = None
                      ) -> Tuple[float, List[Tuple[str, float]],
                                 Dict[str, Any]]:
    """Score the just-finished season in [-1, 1] with named components.

    Returns ``(score, [(label, contribution), ...], meta)``.  Pure read:
    mutates nothing.  ``meta`` carries gp/source/league/reliability for
    the caller (and for honest UI reasons).
    """
    context = dict(context or {})
    band = get_band(player)
    if context.get("center_override") is not None:
        # Public-evidence scoring: expectations anchored on the
        # displayed (believed) centre, so nothing sealed enters.
        center = _f(context["center_override"], 76.0)
    else:
        center = band["center"] if band else grade_cap(_true_grade(player))
    age = _age(player)
    goalie = _is_goalie(player)
    season = _season(player, context)
    gp = season["gp"]
    league = season["league"] or "AHL"
    comps: List[Tuple[str, float]] = []

    def add(label: str, value: float) -> None:
        if abs(value) >= 0.005:
            comps.append((label, round(value, 4)))

    if goalie:
        # Par save% rises with age/league: a raw junior goalie is judged
        # against junior par, not NHL par (same lesson as the farm
        # evaluator's goalie bars).
        par_sv = 0.905 if league == "NHL" else 0.900 if league in (
            "AHL", "KHL", "SHL", "Liiga", "NL") else 0.893
        par_sv -= max(0, 23 - age) * 0.0022
        par_gaa = 2.90 if league == "NHL" else 3.02 if league in (
            "AHL", "KHL", "SHL", "Liiga", "NL") else 3.15
        sv = season["sv_pct"]
        if sv > 0:
            add("save percentage vs par",
                0.48 * math.tanh((sv - par_sv) / 0.012))
        gaa = season["gaa"]
        if gaa > 0:
            add("goals-against vs par",
                0.18 * math.tanh((par_gaa - gaa) / 0.60))
        games = _LEAGUE_GAMES.get(league, 68)
        # Workload earned vs the share a starter normally takes.  The
        # statistical farm season deals near-full schedules (gp is
        # availability there, not earned starts), so its par share is
        # higher than a live ledger's.
        share = gp / max(1.0, float(games))
        par_share = 0.62 if season.get("live") else 0.86
        add("workload earned",
            0.14 * _clamp((share - par_share) / 0.25, -1.0, 1.0))
        if gp > 0 and season.get("so") is not None:
            add("shutouts", 0.10 * _clamp(
                (season["so"] / gp - 0.06) / 0.08, -1.0, 1.0))
        if season["w"] + season["l"] >= 10:
            add("wins", 0.05 * _clamp(
                (season["w"] / (season["w"] + season["l"]) - 0.50) * 3.0,
                -1.0, 1.0))
    else:
        is_d = _is_defenceman(player)
        minutes, role = _role_minutes(player, context)
        nhle_ppg = (season["pts"] / gp * _nhle(league)) if gp else 0.0
        exp = _expected_nhle(age, center, is_d, minutes, role)
        add("production vs age/role/league expectation",
            0.52 * math.tanh((nhle_ppg - exp) / 0.20))
        if gp:
            goal_nhle = season["g"] / gp * _nhle(league)
            add("goal scoring", 0.14 * math.tanh(
                (goal_nhle - exp * 0.40) / 0.09))
        if season["source"] == "nhl" and gp:
            def_rate = (season["blocked"] + season["takeaways"]) / gp
            add("defensive record", (0.14 if is_d else 0.05)
                * math.tanh((def_rate - (1.9 if is_d else 1.1)) / 0.8))
        elif gp:
            pm_rate = season["plus_minus"] / gp
            add("two-way record", (0.14 if is_d else 0.05)
                * math.tanh(pm_rate / 0.30))
        if minutes is not None:
            norm = 21.0 if is_d else 16.0
            add("minutes earned", 0.06 * _clamp(
                (minutes - norm) / 6.0, -1.0, 1.0))

    # Trajectory vs band: is his actual development keeping pace with
    # the path to his band centre?  Production alone cannot bust an
    # elite prospect in a bad organisation (he still out-produces
    # teenagers), and gap-driven growth would otherwise compensate for
    # a poor environment by chasing a ceiling that never falls.  Lagging
    # the trajectory is evidence the roll is landing low; running ahead
    # of it is evidence for the top of the band.  Typical peaks land a
    # few points under the centre for mid bands, near it for elite.
    # Fraction of the start-to-target gap a band-centre (B) player has
    # typically closed by each age, calibrated on this game's own
    # development paths (goalie overall rises faster and resolves
    # later).  Higher bands develop faster (grade development speed),
    # modelled as an exponent on the remaining gap.
    if goalie:
        _frac = {19: 0.16, 20: 0.37, 21: 0.58, 22: 0.72, 23: 0.79,
                 24: 0.86, 25: 0.92, 26: 0.95, 27: 0.97, 28: 0.98}
        _speed = _clamp(1.0 + (center - 82.0) / 7.0, 0.5, 2.0)
        _target = center - 1.5
        _start = 49.0
    else:
        _frac = {19: 0.25, 20: 0.44, 21: 0.56, 22: 0.66, 23: 0.75,
                 24: 0.82, 25: 0.88, 26: 0.93}
        _speed = _clamp(1.0 + (center - 82.0) / 16.0, 0.55, 1.6)
        _target = center - 0.35 * max(0.0, 90.0 - center)
        _start = 50.0
    if age >= 19 and age in _frac and not context.get("public"):
        _closed = 1.0 - (1.0 - _frac[age]) ** _speed
        _exp_ovr = _start + (_target - _start) * _closed
        add("development trajectory vs band",
            0.16 * math.tanh((_overall(player) - _exp_ovr) / 4.5))

    awards = _awards(player, season, context)
    if awards:
        add("awards/honours: " + ", ".join(awards[:2]),
            min(0.12, 0.07 * len(awards)))
    team_pct = _team_success(player, context)
    if team_pct is not None:
        add("team success", 0.07 * _clamp((team_pct - 0.50) * 2.4,
                                          -1.0, 1.0))
    # Org/coach environment: deliberately tiny -- it already multiplies
    # growth via development_environment_factor / coach factors.
    env = context.get("env_factor")
    coach = context.get("coach_factor")
    org = 0.0
    if env is not None:
        org += (_f(env, 1.0) - 1.0) * 0.25
    if coach is not None:
        org += (_f(coach, 1.0) - 1.0) * 0.25
    add("organisation/coach environment", _clamp(org, -0.10, 0.10))
    inj = _injury_share(player, season, context)
    if inj > 0.05:
        add("time lost to injury", -0.10 * _clamp(inj / 0.6, 0.0, 1.0))

    score = _clamp(sum(v for _, v in comps), -1.0, 1.0)
    # Sample reliability: a 12-game heater is a hint, not a verdict.
    r = gp / (gp + (12.0 if goalie else 18.0)) if gp else 0.0
    score *= 0.35 + 0.65 * r
    meta = {"gp": gp, "source": season["source"], "league": league,
            "reliability": round(r, 3), "injury_share": round(inj, 3),
            "awards": awards, "age": age, "goalie": goalie}
    return round(score, 4), comps, meta


def _age_weight(age: int, goalie: bool) -> float:
    """Prime growth years move the roll most (goalies shifted later)."""
    a = age - (2 if goalie else 0)
    if a <= 20:
        return 1.0
    if a <= 23:
        return 0.85
    if a <= 26:
        return 0.60
    return 0.40


# ---------------------------------------------------------------------------
# Annual update (host-authoritative)
# ---------------------------------------------------------------------------
def annual_update(player: Any, context: Optional[Dict[str, Any]] = None,
                  rng: Any = None, authority: bool = False
                  ) -> Optional[Dict[str, Any]]:
    """Score the season and shift the roll.  Host sim path only.

    ``authority`` must be explicitly True (``League.end_of_season`` is
    the one caller): clients never re-roll locally, they receive the
    band in the snapshot.  Idempotent per (season_year, age) unless
    ``context['force']``.  Returns a result dict, or None when there is
    nothing to score (past growth years, tiny sample, already scored).
    """
    if not authority:
        return None
    context = dict(context or {})
    age = _age(player)
    goalie = _is_goalie(player)
    if age > _GROWTH_END["goalie" if goalie else "skater"]:
        return None
    band = ensure_band(player, reseed_if_truth_changed=False)
    if band is None:
        return None
    key = "%s:%s" % (context.get("season_year") or "season", age)
    if band.get("last_key") == key and not context.get("force"):
        return None

    score, comps, meta = performance_score(player, context)
    # Public-evidence twin: same season scored against the displayed
    # centre.  This -- never the sealed score/mu/luck -- is what scout
    # belief is allowed to show.
    _pub_ctx = dict(context)
    _pub_ctx["public"] = True   # his true overall is not public evidence
    _pub_ctx["center_override"] = grade_cap(_displayed_grade(player))
    pub_score, pub_comps, _pub_meta = performance_score(player, _pub_ctx)
    gp = meta["gp"]
    if gp < 8:
        # A season mostly lost to injury is still evidence -- mild,
        # bounded, and labelled.  A tiny healthy farm sample is not.
        if meta["injury_share"] >= 0.5:
            score = -0.30
            comps = [("season lost to injury", score)]
            pub_score = -0.30
            pub_comps = [("season lost to injury", pub_score)]
        elif str(context.get("source") or "").lower() == "nhl" \
                and int(_f(getattr(getattr(player, "ahl_stats", None),
                                   "games_played", 0))) < 15:
            # Prompt-pack lane E (2026-12-27): a healthy growth-age
            # player carried on the NHL roster who barely played had
            # a stalled year, not a neutral one.  Returning None froze
            # mu at band centre with zero bust risk, so the press box
            # out-developed an NHL regular for B/C prospects in cohort
            # A/B (qa_promptpack_laneE).  Bounded stall score; the AHL
            # guard keeps a late call-up who actually played in the
            # minors from being scored on his NHL cameo alone.
            score = -0.40
            comps = [("season in the press box (healthy, barely played)",
                      score)]
            pub_score = -0.40
            pub_comps = list(comps)
        else:
            return None

    # Raw teenagers sit below par by construction; damp the downside
    # until a year or two of development is in the production (mirrors
    # the farm evaluator's draft-year exemption, softer: this is a
    # continuous score, not a grade drop).
    judge_from = 21 if goalie else 19
    _lost_season = gp < 8
    if score < 0 and age < judge_from and not _lost_season:
        score *= 0.35
    if pub_score < 0 and age < judge_from and not _lost_season:
        pub_score *= 0.35

    rng = rng if rng is not None else random
    w = _age_weight(age, goalie)
    mu = band["mu"]
    delta = _K * (0.8 if goalie else 1.0) * w * score \
        * 4.0 * mu * (1.0 - mu)
    try:
        delta += rng.gauss(0.0, _LUCK_SD) * w * (0.5 if _lost_season else 1.0)
    except Exception:
        pass
    new_mu = _clamp(mu + delta, _MU_MIN, _MU_MAX)
    delta = new_mu - mu

    band["mu"] = round(new_mu, 4)
    band["sigma"] = round(max(_SIGMA_FLOOR,
                              band["sigma"] * _SIGMA_SHRINK), 4)
    band["years"] = int(band.get("years", 0)) + 1
    band["trend"] = round(delta, 4)
    band["score_ema"] = round(0.6 * _f(band.get("score_ema"))
                              + 0.4 * score, 4)
    ranked = sorted(comps, key=lambda kv: -abs(kv[1]))
    band["reasons"] = ["%s (%s)" % (label, "up" if v > 0 else "down")
                       for label, v in ranked[:3]]
    # Public track update: same shift law, public score, NO luck term
    # (luck is sealed development noise scouts cannot observe).
    _pub_mu = _clamp(_f(band.get("pub_mu"), 0.5), _MU_MIN, _MU_MAX)
    _pub_delta = _K * (0.8 if goalie else 1.0) * w * pub_score \
        * 4.0 * _pub_mu * (1.0 - _pub_mu)
    _pub_new = _clamp(_pub_mu + _pub_delta, _MU_MIN, _MU_MAX)
    band["pub_mu"] = round(_pub_new, 4)
    band["pub_trend"] = round(_pub_new - _pub_mu, 4)
    band["pub_score_ema"] = round(
        0.6 * _f(band.get("pub_score_ema")) + 0.4 * pub_score, 4)
    band["pub_years"] = int(band.get("pub_years", 0)) + 1
    _pub_ranked = sorted(pub_comps, key=lambda kv: -abs(kv[1]))
    band["pub_reasons"] = ["%s (%s)" % (label, "up" if v > 0 else "down")
                           for label, v in _pub_ranked[:3]]
    eff = band["low"] + new_mu * (band["high"] - band["low"])
    hist = band.get("history") if isinstance(band.get("history"), list) \
        else []
    hist.append({"age": age, "score": round(score, 3),
                 "mu": round(new_mu, 3), "eff": round(eff, 1),
                 "gp": gp, "league": meta["league"]})
    band["history"] = hist[-12:]
    band["last_key"] = key
    try:
        player.potential_band = band
    except Exception:
        return None
    # A season on the farm that burst the band carries him past its edges.
    # NHL seasons do that stretch by stretch as they are played.
    if str(context.get("source") or "").lower() != "nhl":
        try:
            from development_authority import farm_lift
            farm_lift(player, score, gp, meta["league"])
        except Exception:
            pass
    return {"score": round(score, 4), "delta_mu": round(delta, 4),
            "mu": band["mu"], "sigma": band["sigma"],
            "effective_ceiling": round(eff, 2),
            "low": band["low"], "high": band["high"],
            "reasons": list(band["reasons"]), "meta": meta,
            "components": comps}


# ---------------------------------------------------------------------------
# Scout belief (transparent, read-only, no truth leak)
# ---------------------------------------------------------------------------
def _arrow(trend: float, ema: float) -> str:
    signal = trend * 2.0 + ema * 0.06
    if signal >= 0.055:
        return "▲▲"
    if signal >= 0.018:
        return "▲"
    if signal <= -0.055:
        return "▼▼"
    if signal <= -0.018:
        return "▼"
    return "►"


def _scout_quality(scout_quality: Any = None, scout: Any = None,
                   report: Any = None) -> float:
    """Resolve scout quality 0..100 (judging player potential).

    Explicit number wins; else the scout's judging_player_potential
    (live staff scale is 1-100); else report accuracy grade; else a
    neutral 50.  Quality only narrows/widens belief and scales how far
    the lean trusts the public signal -- it never touches sealed state.
    A better scout's centre accuracy arrives through the existing
    displayed-grade reveal channel, not through this projection.
    """
    if scout_quality is not None:
        return _clamp(_f(scout_quality, 50.0), 0.0, 100.0)
    if scout is not None:
        for attr in ("judging_player_potential", "judging_potential",
                     "judging_potential_accuracy"):
            v = getattr(scout, attr, None)
            if v is not None:
                return _clamp(_f(v, 50.0), 0.0, 100.0)
    if report is not None:
        acc = str(getattr(report, "accuracy", "") or "").strip().upper()
        grade_q = {"A": 88.0, "B": 72.0, "C": 55.0, "D": 38.0, "F": 22.0}
        if acc[:1] in grade_q:
            return grade_q[acc[:1]]
    return 50.0


def scout_belief(player: Any, scout_quality: Any = None,
                 scout: Any = None, report: Any = None) -> Dict[str, Any]:
    """What scouts can honestly say: band + lean + trend + why.

    LEAK CONTRACT: built only from the displayed grade, age/position,
    scout quality/viewings, and the public-evidence track (``pub_*``:
    seasons scored against the displayed centre, no luck term).  It
    never reads the sealed roll (mu/sigma/center/low/high/trend/
    score_ema/reasons/true grade) -- mutating all of those leaves the
    belief byte-identical.  Any correlation with the true roll comes
    through the public performance record alone.

    Scout quality narrows the band (elite judge ~0.6x width, poor judge
    ~1.3x) and scales lean confidence; report viewings narrow further
    (~1/sqrt law, bounded).  Read-only -- safe on MP clients/UI.
    """
    age = _age(player)
    goalie = _is_goalie(player)
    band = get_band(player)
    center, peak = grade_cap(_displayed_grade(player)), 94.0
    if getattr(player, "generational", False):
        # Everyone knows who he is; nobody knows his exact ceiling.
        center, peak = 97.0, GENERATIONAL_PEAK
    q = _scout_quality(scout_quality, scout, report)
    # Hub-footage lane C: the belief band was uselessly wide -- an A+
    # teenager read 85-94 (width ~10, a whole tier and a half) at a
    # typical scout quality, so the band said nothing the grade didn't.
    # Narrowed to ~0.55x the sealed roll width: A+ at 18 reads ~86-94
    # for an average judge, ~87-93 for an elite one, wider for a poor
    # one. Fog is preserved -- the centre still comes from the
    # displayed (noisy) grade, quality/viewings still scale the width,
    # and the sealed roll itself is untouched.
    half = (band_half_width(age, goalie) * 0.55 + 0.5) \
        * _clamp(1.45 - 0.009 * q, 0.52, 1.35)
    views = int(_f(getattr(report, "viewings", 0))) if report else 0
    if views > 0:
        half *= _clamp(1.0 / math.sqrt(1.0 + views / 8.0), 0.70, 1.0)
    low = max(52.0, center - half)
    high = min(peak, center + half)
    pub_years = int(band.get("pub_years", 0)) if band else 0
    if band is not None and pub_years > 0:
        # Lean: public roll position, expressed on the public band
        # width for his age, confidence-scaled by scout quality.
        pub_mu = _clamp(_f(band.get("pub_mu"), 0.5), _MU_MIN, _MU_MAX)
        lean = center + (pub_mu - 0.5) * (2.0 * band_half_width(age, goalie)) \
            * 0.75 * (0.55 + 0.45 * q / 100.0)
        trend = _f(band.get("pub_trend"))
        ema = _f(band.get("pub_score_ema"))
        reasons = list(band.get("pub_reasons") or [])
    else:
        lean, trend, ema, reasons = center, 0.0, 0.0, []
    lean = _clamp(lean, low, high)
    arrow = _arrow(trend, ema)
    trend_word = {"▲▲": "climbing fast", "▲": "trending up",
                  "►": "holding", "▼": "trending down",
                  "▼▼": "sliding fast"}[arrow]
    low_g, high_g, lean_g = (cap_to_grade(low), cap_to_grade(high),
                             cap_to_grade(lean))
    text = ("Potential band %s–%s, scouts lean %s %s (%s)"
            % (low_g, high_g, lean_g, arrow, trend_word))
    if reasons:
        text += " — " + "; ".join(reasons)
    elif pub_years == 0:
        text += " — no growth-year evidence yet; the roll is still open"
    return {"low": round(low, 1), "high": round(high, 1),
            "lean": round(lean, 1), "width": round(high - low, 2),
            "low_grade": low_g, "high_grade": high_g,
            "lean_grade": lean_g, "arrow": arrow, "trend": trend_word,
            "reasons": reasons, "scout_quality": round(q, 1),
            "pub_years": pub_years, "text": text}


def belief_line(player: Any, scout_quality: Any = None,
                scout: Any = None, report: Any = None) -> str:
    try:
        return scout_belief(player, scout_quality=scout_quality,
                            scout=scout, report=report)["text"]
    except Exception:
        return "Potential band unavailable"


def explain_line() -> str:
    return ("The band is the range his peak could land in -- it is not "
            "fixed at draft. Each growth year, production against his "
            "age/role/league, goals, awards, minutes, team success and "
            "health shift the odds toward the top or bottom of the band; "
            "the arrow and reasons show the latest shift. Busts and "
            "booms stay possible, they just get more or less likely.")


def band_summary(player: Any) -> Dict[str, Any]:
    """Debug/QA view including the hidden state (not for scout UI)."""
    band = get_band(player)
    if band is None:
        return {"seeded": False, "belief": scout_belief(player)}
    eff = band["low"] + band["mu"] * (band["high"] - band["low"])
    # Roll distribution read: P(land in top/bottom fifth of the band).
    def _phi(z: float) -> float:
        return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))
    sd = max(band["sigma"], 1e-6)
    return {"seeded": True, "low": band["low"], "high": band["high"],
            "center": band["center"], "mu": band["mu"],
            "sigma": band["sigma"], "effective_ceiling": round(eff, 2),
            "years": band["years"], "trend": band["trend"],
            "p_boom_top_fifth": round(1.0 - _phi((0.8 - band["mu"]) / sd), 3),
            "p_bust_bottom_fifth": round(_phi((0.2 - band["mu"]) / sd), 3),
            "reasons": list(band.get("reasons") or []),
            "belief": scout_belief(player)}
