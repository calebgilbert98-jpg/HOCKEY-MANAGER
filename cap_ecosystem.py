# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""cap_ecosystem.py -- self-contained salary-cap ecosystem mechanics.

Pure functions plus one small state class covering the cap mechanisms that
sit *around* ordinary roster payroll:

  * retained salary in trades   (max 3 slots, <=50% of a contract each,
                                  aggregate retained <= 15% of the ceiling)
  * buyouts                     (2/3 of remaining salary over twice the
                                  remaining term; 1/3 if bought out before
                                  age 26 -- the real CBA fractions)
  * LTIR relief pool            (pool is fixed at placement time by how
                                  close the club already was to the ceiling;
                                  unused pool is not bankable)
  * offer sheets                (draft-pick compensation tiers by AAV --
                                  the same bands rfa_system already uses --
                                  5-year compensation divisor, 7-day match
                                  window, 20%-of-cap maximum AAV)
  * salary arbitration          (award estimate from comparable contracts,
                                  blended with the two filings; club
                                  walk-away only on a player-elected case
                                  above the walk-away threshold)
  * cap growth / era presets    (flat / growth / inflation eras, ceiling
                                  path, floor derivation)

Design rules (matching the rest of the codebase):
  * NO dependencies on game_classes / salary_cap_system / rfa_system --
    this module can be imported anywhere without circular-import risk.
    Constants are aligned with those modules ($104M 2026-27 ceiling,
    $78M floor = 75% of ceiling, existing offer-sheet bands, $4.85M
    arbitration walk-away threshold) but duplicated, not imported.
  * Pure functions first; ``CapEcosystem`` is a thin stateful wrapper
    (retained deals, buyout hits, LTIR placements, pending offer sheets)
    with ``to_dict`` / ``from_dict`` for save files.
  * NEVER RAISES. Every public entry point coerces garbage input to a
    safe default and reports failure as ``{"ok": False, "reason": ...}``
    (or an empty/zero result) instead of an exception. Money is integer
    dollars throughout.
"""

from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------
# Constants (aligned with salary_cap_system / rfa_system, duplicated on
# purpose so this module stays dependency-free)
# ---------------------------------------------------------------------------

DEFAULT_CEILING = 104_000_000       # 2026-27 ceiling
FLOOR_RATIO = 0.75                  # $78M floor against the $104M ceiling
MAX_CONTRACT_PCT = 0.20             # no contract above 20% of the ceiling

# Retained salary (CBA Article 50.5(e)(iii) style limits)
MAX_RETAINED_SLOTS = 3              # at most 3 retained contracts at once
MAX_RETAINED_PCT = 0.50             # at most 50% of any one contract
MAX_RETAINED_AGGREGATE_PCT = 0.15   # aggregate retained <= 15% of ceiling

# Buyouts
BUYOUT_FRACTION_ADULT = 2.0 / 3.0   # age 26+ at buyout
BUYOUT_FRACTION_YOUNG = 1.0 / 3.0   # bought out before age 26
BUYOUT_YOUNG_AGE = 26

# Offer sheets
OFFER_SHEET_MATCH_DAYS = 7          # club has 7 days to match
OFFER_SHEET_COMP_DIVISOR_YEARS = 5  # comp AAV = total / min(term, 5)
OFFER_SHEET_MAX_TERM = 7
# (upper AAV bound inclusive, label, compensation picks by round) --
# identical bands to rfa_system.OFFER_SHEET_COMPENSATION.
OFFER_SHEET_TIERS: Tuple[Tuple[int, str, Tuple[int, ...]], ...] = (
    (1_544_424, "No compensation", ()),
    (2_340_037, "Third-round pick", (3,)),
    (4_680_076, "Second-round pick", (2,)),
    (7_020_113, "First- and third-round picks", (1, 3)),
    (9_360_153, "First-, second- and third-round picks", (1, 2, 3)),
    (11_700_192, "Two firsts, a second and a third", (1, 1, 2, 3)),
    (10 ** 12, "Four first-round picks", (1, 1, 1, 1)),
)

# Arbitration
ARB_WALK_AWAY_THRESHOLD = 4_850_000  # club may walk away above this award
ARB_WALK_AWAY_HOURS = 48             # ...within 48 hours of the award
ARB_PRIOR_SALARY_FLOOR_PCT = 0.85    # award >= 85% of prior salary

# Cap eras: name -> annual ceiling growth + floor ratio.
#   flat      -- escrow/dead-cap style era, ceiling frozen
#   growth    -- steady modern growth (inside the game's 2-4% band)
#   inflation -- revenue-boom era, ceiling runs away from old contracts
ERA_PRESETS: Dict[str, Dict[str, Any]] = {
    "flat": {"annual_growth": 0.0, "floor_ratio": FLOOR_RATIO,
             "label": "Flat cap era"},
    "growth": {"annual_growth": 0.03, "floor_ratio": FLOOR_RATIO,
               "label": "Steady growth era"},
    "inflation": {"annual_growth": 0.06, "floor_ratio": FLOOR_RATIO,
                  "label": "Inflation era"},
}
MIN_CEILING = 40_000_000            # sanity bounds for era projection
MAX_CEILING = 300_000_000
_CAP_ROUNDING = 100_000             # ceilings quoted to the nearest $100k


# ---------------------------------------------------------------------------
# Coercion helpers -- the never-raises plumbing
# ---------------------------------------------------------------------------

def _f(value: Any, default: float = 0.0) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return default
    if out != out or out in (float("inf"), float("-inf")):  # NaN / inf
        return default
    return out


def _i(value: Any, default: int = 0) -> int:
    return int(round(_f(value, float(default))))


def _money(value: Any) -> int:
    """Non-negative integer dollars."""
    return max(0, _i(value))


def _clamp(value: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, value))


def _round_cap(value: float) -> int:
    return int(round(value / _CAP_ROUNDING)) * _CAP_ROUNDING


# ---------------------------------------------------------------------------
# Retained salary
# ---------------------------------------------------------------------------

def retention_split(aav: Any, pct: Any) -> Dict[str, Any]:
    """Split a contract AAV into retained / acquiring shares.

    ``pct`` is clamped into [0, 50%] here (this is the arithmetic helper;
    use :func:`validate_retention` to *reject* an illegal percentage
    instead of clamping it)."""
    try:
        a = _money(aav)
        p = _clamp(_f(pct), 0.0, MAX_RETAINED_PCT)
        retained = int(round(a * p))
        return {"aav": a, "pct": p, "retained_aav": retained,
                "acquiring_aav": a - retained}
    except Exception:
        return {"aav": 0, "pct": 0.0, "retained_aav": 0, "acquiring_aav": 0}


def validate_retention(existing_retained: Any = (),
                       aav: Any = 0, pct: Any = 0.0,
                       ceiling: Any = DEFAULT_CEILING) -> Dict[str, Any]:
    """Check whether a club may retain ``pct`` of an ``aav`` contract.

    ``existing_retained`` is an iterable of already-retained AAVs (ints)
    or dicts carrying ``retained_aav``. Enforces all three CBA limits:
    <= 3 slots, <= 50% of the contract, aggregate retained <= 15% of the
    ceiling. Returns ok/reason plus the resulting split and slot usage.
    """
    try:
        cap = _money(ceiling) or DEFAULT_CEILING
        a = _money(aav)
        p = _f(pct)
        current: List[int] = []
        for item in (existing_retained or ()):
            if isinstance(item, dict):
                current.append(_money(item.get("retained_aav")))
            else:
                current.append(_money(item))
        split = retention_split(a, p)
        result = dict(split)
        result.update({
            "ok": False, "reason": "",
            "slots_used": len(current), "slots_max": MAX_RETAINED_SLOTS,
            "slots_free": max(0, MAX_RETAINED_SLOTS - len(current)),
            "aggregate_retained": sum(current),
            "aggregate_max": int(cap * MAX_RETAINED_AGGREGATE_PCT),
        })
        if a <= 0:
            result["reason"] = "contract AAV must be positive"
        elif p <= 0:
            result["reason"] = "retention percentage must be positive"
        elif p > MAX_RETAINED_PCT:
            result["reason"] = "cannot retain more than 50% of a contract"
        elif len(current) >= MAX_RETAINED_SLOTS:
            result["reason"] = "all 3 retained-salary slots are in use"
        elif sum(current) + split["retained_aav"] > result["aggregate_max"]:
            result["reason"] = ("aggregate retained salary would exceed "
                                "15% of the cap ceiling")
        else:
            result["ok"] = True
            result["slots_used"] = len(current) + 1
            result["slots_free"] = MAX_RETAINED_SLOTS - result["slots_used"]
            result["aggregate_retained"] = (sum(current)
                                            + split["retained_aav"])
        return result
    except Exception:
        return {"ok": False, "reason": "invalid retention input",
                "aav": 0, "pct": 0.0, "retained_aav": 0, "acquiring_aav": 0,
                "slots_used": 0, "slots_max": MAX_RETAINED_SLOTS,
                "slots_free": MAX_RETAINED_SLOTS,
                "aggregate_retained": 0, "aggregate_max": 0}


# ---------------------------------------------------------------------------
# Buyouts
# ---------------------------------------------------------------------------

def buyout_fraction(age: Any) -> float:
    """1/3 if bought out before age 26, else 2/3."""
    return (BUYOUT_FRACTION_YOUNG if _f(age, 99) < BUYOUT_YOUNG_AGE
            else BUYOUT_FRACTION_ADULT)


def _remaining_salaries(salaries: Any, aav: Any, years: Any) -> List[int]:
    """Normalise the two input shapes: explicit per-year salary list, or
    flat ``aav`` x ``years``."""
    if salaries is not None:
        try:
            out = [_money(s) for s in salaries]
            if out:
                return out
        except TypeError:
            pass
    n = max(0, _i(years))
    return [_money(aav)] * n


def buyout_schedule(age: Any = 30, salaries: Any = None, aav: Any = 0,
                    years: Any = 0, start_season: Any = 0) -> Dict[str, Any]:
    """Buyout cost / cap-hit schedule.

    Total cost = fraction (2/3, or 1/3 under 26) of all remaining salary,
    paid -- and charged against the cap -- evenly over twice the
    remaining term. (This is the game's established simplification, cf.
    windows.buyout_schedule: signing bonuses, which are paid in full and
    charged in the year due, are not modelled separately.)

    ``salaries`` (per-year list) wins over flat ``aav``/``years`` when
    given. Rows carry the cap hit and the cap *savings* vs. keeping the
    player (negative once the original term would have ended).
    """
    try:
        remaining = _remaining_salaries(salaries, aav, years)
        term = len(remaining)
        base = _i(start_season)
        if term <= 0 or sum(remaining) <= 0:
            return {"ok": False, "reason": "no remaining salary to buy out",
                    "fraction": buyout_fraction(age), "total_cost": 0,
                    "annual_hit": 0, "buyout_years": 0, "rows": [],
                    "hits_by_season": {}}
        fraction = buyout_fraction(age)
        total_cost = int(round(sum(remaining) * fraction))
        buyout_years = 2 * term
        annual = int(round(total_cost / buyout_years))
        rows, hits = [], {}
        for idx in range(buyout_years):
            # Last year absorbs rounding so hits sum exactly to total_cost.
            hit = (total_cost - annual * (buyout_years - 1)
                   if idx == buyout_years - 1 else annual)
            kept_salary = remaining[idx] if idx < term else 0
            season = base + idx if base else idx
            rows.append({"season": season, "cap_hit": hit,
                         "savings": kept_salary - hit})
            hits[season] = hit
        return {"ok": True, "reason": "", "fraction": fraction,
                "remaining_salary": sum(remaining),
                "total_cost": total_cost, "annual_hit": annual,
                "buyout_years": buyout_years, "rows": rows,
                "hits_by_season": hits}
    except Exception:
        return {"ok": False, "reason": "invalid buyout input",
                "fraction": BUYOUT_FRACTION_ADULT, "total_cost": 0,
                "annual_hit": 0, "buyout_years": 0, "rows": [],
                "hits_by_season": {}}


# ---------------------------------------------------------------------------
# LTIR relief pool
# ---------------------------------------------------------------------------

def ltir_relief_pool(charge_at_placement: Any, ceiling: Any,
                     ltir_aav: Any) -> int:
    """Relief pool created by one LTIR placement.

    The pool is NOT simply the player's AAV: it is the AAV minus whatever
    cap space the club already had when it made the placement. A club
    $1M under a $104M ceiling placing an $8M player creates a $7M pool
    (effective ceiling $111M); a club already at/over the ceiling
    creates the full $8M; a club with $14M of space creates nothing.
    This is why real clubs manoeuvre to be as close to the ceiling as
    possible on placement day.
    """
    try:
        cap = _money(ceiling) or DEFAULT_CEILING
        aav = _money(ltir_aav)
        space = max(0, cap - _money(charge_at_placement))
        return max(0, aav - space)
    except Exception:
        return 0


def ltir_status(charge: Any, ceiling: Any = DEFAULT_CEILING,
                placements: Any = ()) -> Dict[str, Any]:
    """Pool / effective-ceiling picture for a club.

    ``charge`` is the club's total cap charge *including* the LTIR
    players' hits (they still count; LTIR only raises the ceiling).
    ``placements`` is an iterable of dicts with ``pool`` (precomputed by
    :func:`ltir_relief_pool`) or ``ltir_aav`` + ``charge_at_placement``,
    or plain pool ints. Unused pool is reported but is NOT bankable --
    it vanishes when the player returns, it never accrues as space.
    """
    try:
        cap = _money(ceiling) or DEFAULT_CEILING
        total = _money(charge)
        pool = 0
        for item in (placements or ()):
            if isinstance(item, dict):
                if item.get("pool") is not None:
                    pool += _money(item.get("pool"))
                else:
                    pool += ltir_relief_pool(
                        item.get("charge_at_placement", total), cap,
                        item.get("ltir_aav", item.get("aav", 0)))
            else:
                pool += _money(item)
        effective = cap + pool
        relief_used = _clamp(total - cap, 0, pool)
        return {"ceiling": cap, "pool": pool, "effective_ceiling": effective,
                "charge": total, "space": effective - total,
                "over_ceiling": total > cap,
                "over_effective_ceiling": total > effective,
                "relief_used": int(relief_used),
                "pool_unused": pool - int(relief_used),
                "pool_bankable": False}
    except Exception:
        return {"ceiling": DEFAULT_CEILING, "pool": 0,
                "effective_ceiling": DEFAULT_CEILING, "charge": 0,
                "space": DEFAULT_CEILING, "over_ceiling": False,
                "over_effective_ceiling": False, "relief_used": 0,
                "pool_unused": 0, "pool_bankable": False}


def ltir_can_activate(charge: Any, ceiling: Any,
                      pool_after_removal: Any = 0) -> Dict[str, Any]:
    """May an LTIR player return? His hit already counts in ``charge``;
    activation removes his pool, so the club must fit under the ceiling
    plus whatever pool *other* LTIR players still provide."""
    try:
        cap = _money(ceiling) or DEFAULT_CEILING
        total = _money(charge)
        effective = cap + _money(pool_after_removal)
        return {"ok": total <= effective, "charge": total,
                "effective_ceiling": effective,
                "must_shed": max(0, total - effective)}
    except Exception:
        return {"ok": False, "charge": 0,
                "effective_ceiling": DEFAULT_CEILING, "must_shed": 0}


# ---------------------------------------------------------------------------
# Offer sheets
# ---------------------------------------------------------------------------

def offer_sheet_comp_aav(total_value: Any, term_years: Any) -> int:
    """AAV used for compensation: total / min(term, 5). A 7-year sheet is
    charged as if it were 5 years, which is what makes long sheets cost
    four firsts -- the poison-pill deterrent."""
    try:
        term = max(1, _i(term_years, 1))
        return int(round(_money(total_value)
                         / min(term, OFFER_SHEET_COMP_DIVISOR_YEARS)))
    except Exception:
        return 0


def offer_sheet_compensation(aav: Any, ceiling: Any = None,
                             scale_to_ceiling: bool = False
                             ) -> Dict[str, Any]:
    """Draft-pick compensation tier for an offer-sheet (comp) AAV.

    Bands are the game's existing rfa_system table. With
    ``scale_to_ceiling=True`` the band edges scale proportionally from
    the $104M reference ceiling, so tiers keep their meaning in a
    flat/inflation era; default is the unscaled table.
    """
    try:
        a = _money(aav)
        factor = 1.0
        if scale_to_ceiling and _money(ceiling):
            factor = _money(ceiling) / DEFAULT_CEILING
        for upper, label, picks in OFFER_SHEET_TIERS:
            if a <= upper * factor:
                return {"aav": a, "label": label, "picks": list(picks),
                        "tier_max_aav": (None if upper > 10 ** 11
                                         else int(round(upper * factor)))}
        label, picks = OFFER_SHEET_TIERS[-1][1], OFFER_SHEET_TIERS[-1][2]
        return {"aav": a, "label": label, "picks": list(picks),
                "tier_max_aav": None}
    except Exception:
        return {"aav": 0, "label": "No compensation", "picks": [],
                "tier_max_aav": OFFER_SHEET_TIERS[0][0]}


def validate_offer_sheet(total_value: Any, term_years: Any,
                         ceiling: Any = DEFAULT_CEILING,
                         own_picks: Any = None) -> Dict[str, Any]:
    """Legality + compensation for a proposed offer sheet.

    Checks term (1-7), the 20%-of-ceiling maximum AAV, and -- when
    ``own_picks`` (rounds the offering club owns in the compensation
    draft) is supplied -- that the club can actually furnish the
    compensation picks (a club cannot offer-sheet with picks it traded
    away)."""
    try:
        cap = _money(ceiling) or DEFAULT_CEILING
        total, term = _money(total_value), _i(term_years)
        aav = int(round(total / term)) if term > 0 else 0
        comp_aav = offer_sheet_comp_aav(total, term)
        comp = offer_sheet_compensation(comp_aav)
        result = {"ok": False, "reason": "", "aav": aav, "term_years": term,
                  "total_value": total, "comp_aav": comp_aav,
                  "compensation": comp, "max_aav": int(cap * MAX_CONTRACT_PCT),
                  "missing_picks": []}
        if term < 1 or term > OFFER_SHEET_MAX_TERM:
            result["reason"] = "offer-sheet term must be 1-7 years"
        elif total <= 0:
            result["reason"] = "offer-sheet value must be positive"
        elif aav > result["max_aav"]:
            result["reason"] = "AAV exceeds 20% of the cap ceiling"
        else:
            if own_picks is not None:
                owned = [_i(p) for p in own_picks]
                for pick in comp["picks"]:
                    if pick in owned:
                        owned.remove(pick)
                    else:
                        result["missing_picks"].append(pick)
            if result["missing_picks"]:
                result["reason"] = ("offering club does not own the "
                                    "compensation picks")
            else:
                result["ok"] = True
        return result
    except Exception:
        return {"ok": False, "reason": "invalid offer-sheet input",
                "aav": 0, "term_years": 0, "total_value": 0, "comp_aav": 0,
                "compensation": offer_sheet_compensation(0),
                "max_aav": 0, "missing_picks": []}


def offer_sheet_match_status(signed_day: Any, current_day: Any,
                             decision: Any = None) -> Dict[str, Any]:
    """Match-window state. ``signed_day``/``current_day`` are day counters
    in any consistent unit (season day, ordinal date...). The rights
    club may match through ``signed_day + 7`` inclusive; after that the
    sheet is deemed declined -- the player moves and compensation is
    due. ``decision`` is "matched" / "declined" / None."""
    try:
        signed, now = _i(signed_day), _i(current_day)
        deadline = signed + OFFER_SHEET_MATCH_DAYS
        d = str(decision or "").strip().lower()
        if d in ("matched", "match"):
            state = "matched"
        elif d in ("declined", "decline"):
            state = "declined"
        elif now > deadline:
            state = "expired_declined"
        else:
            state = "pending"
        return {"state": state, "signed_day": signed, "deadline_day": deadline,
                "days_remaining": max(0, deadline - now),
                "can_still_match": state == "pending",
                "player_moves": state in ("declined", "expired_declined"),
                "compensation_due": state in ("declined", "expired_declined")}
    except Exception:
        return {"state": "pending", "signed_day": 0,
                "deadline_day": OFFER_SHEET_MATCH_DAYS,
                "days_remaining": OFFER_SHEET_MATCH_DAYS,
                "can_still_match": True, "player_moves": False,
                "compensation_due": False}


# ---------------------------------------------------------------------------
# Arbitration
# ---------------------------------------------------------------------------

def _comp_entries(comparables: Any) -> List[Tuple[int, float]]:
    """Normalise comparables to (aav, weight). Accepts plain AAV numbers
    or dicts {aav, weight?, ovr_diff?, age_diff?}; when no explicit
    weight is given, similarity decays with OVR/age distance."""
    entries: List[Tuple[int, float]] = []
    try:
        for item in (comparables or ()):
            if isinstance(item, dict):
                aav = _money(item.get("aav", item.get("salary", 0)))
                if item.get("weight") is not None:
                    weight = max(0.0, _f(item.get("weight")))
                else:
                    weight = 1.0 / (1.0 + abs(_f(item.get("ovr_diff")))
                                    + 0.5 * abs(_f(item.get("age_diff"))))
            else:
                aav, weight = _money(item), 1.0
            if aav > 0 and weight > 0:
                entries.append((aav, weight))
    except TypeError:
        pass
    return entries


def _weighted_median(entries: Sequence[Tuple[int, float]]) -> int:
    if not entries:
        return 0
    ordered = sorted(entries)
    half = sum(w for _, w in ordered) / 2.0
    running = 0.0
    for aav, weight in ordered:
        running += weight
        if running >= half:
            return aav
    return ordered[-1][0]


def arbitration_estimate(comparables: Any = (), player_ask: Any = None,
                         team_offer: Any = None, prior_aav: Any = None,
                         elected_by: Any = "player",
                         walk_away_threshold: Any = ARB_WALK_AWAY_THRESHOLD
                         ) -> Dict[str, Any]:
    """Estimate an arbitration award from comparable contracts.

    Model (transparent on purpose): the comparable anchor is the
    *weighted median* comp AAV (robust to one outlier contract); when
    both sides filed, the award blends 70% comp anchor / 30% filing
    midpoint and is clamped inside the filings; with no comps it falls
    back to the filing midpoint, then to prior salary. The award never
    drops below 85% of prior salary.

    Walk-away: only on a *player-elected* case, only when the award
    exceeds the threshold ($4.85M), and the club then has 48 hours --
    walking away makes the player an unrestricted free agent.
    """
    try:
        entries = _comp_entries(comparables)
        comp_anchor = _weighted_median(entries)
        ask = _money(player_ask) if player_ask is not None else 0
        offer = _money(team_offer) if team_offer is not None else 0
        prior = _money(prior_aav) if prior_aav is not None else 0
        midpoint = int(round((ask + offer) / 2)) if ask and offer else 0

        if comp_anchor and midpoint:
            award = int(round(0.70 * comp_anchor + 0.30 * midpoint))
        elif comp_anchor:
            award = comp_anchor
        elif midpoint:
            award = midpoint
        else:
            award = prior
        if ask and offer:
            award = int(_clamp(award, min(ask, offer), max(ask, offer)))
        floor = int(round(prior * ARB_PRIOR_SALARY_FLOOR_PCT)) if prior else 0
        award = max(award, floor)

        threshold = _money(walk_away_threshold) or ARB_WALK_AWAY_THRESHOLD
        player_elected = str(elected_by or "player").strip().lower() != "club"
        walk_away = bool(player_elected and award > threshold)
        return {"ok": award > 0, "award_aav": award,
                "comp_anchor": comp_anchor, "comps_used": len(entries),
                "filing_midpoint": midpoint, "prior_salary_floor": floor,
                "elected_by": "player" if player_elected else "club",
                "walk_away_available": walk_away,
                "walk_away_threshold": threshold,
                "walk_away_deadline_hours": (ARB_WALK_AWAY_HOURS
                                             if walk_away else 0),
                "walk_away_result": ("player becomes UFA" if walk_away
                                     else "")}
    except Exception:
        return {"ok": False, "award_aav": 0, "comp_anchor": 0,
                "comps_used": 0, "filing_midpoint": 0,
                "prior_salary_floor": 0, "elected_by": "player",
                "walk_away_available": False,
                "walk_away_threshold": ARB_WALK_AWAY_THRESHOLD,
                "walk_away_deadline_hours": 0, "walk_away_result": ""}


# ---------------------------------------------------------------------------
# Cap growth / era presets
# ---------------------------------------------------------------------------

def era_preset(era: Any) -> Dict[str, Any]:
    """Preset dict for an era name; unknown names fall back to growth."""
    try:
        name = str(era or "growth").strip().lower()
        preset = ERA_PRESETS.get(name) or ERA_PRESETS["growth"]
        return {"name": name if name in ERA_PRESETS else "growth",
                "annual_growth": preset["annual_growth"],
                "floor_ratio": preset["floor_ratio"],
                "label": preset["label"]}
    except Exception:
        return {"name": "growth", "annual_growth": 0.03,
                "floor_ratio": FLOOR_RATIO, "label": "Steady growth era"}


def cap_ceiling_for_season(base_ceiling: Any = DEFAULT_CEILING,
                           base_season: Any = 2026, season: Any = 2026,
                           era: Any = "growth",
                           annual_growth: Any = None) -> int:
    """Ceiling in ``season`` given a base ceiling/season and an era.

    Compound growth, quoted to the nearest $100k, clamped to sanity
    bounds. Seasons before the base year deflate symmetrically.
    ``annual_growth`` overrides the era preset (custom eras)."""
    try:
        base = _money(base_ceiling) or DEFAULT_CEILING
        growth = (_f(annual_growth) if annual_growth is not None
                  else era_preset(era)["annual_growth"])
        growth = _clamp(growth, -0.10, 0.20)
        years = _i(season) - _i(base_season)
        ceiling = base * ((1.0 + growth) ** years)
        return int(_clamp(_round_cap(ceiling), MIN_CEILING, MAX_CEILING))
    except Exception:
        return DEFAULT_CEILING


def derive_floor_ceiling(ceiling: Any = DEFAULT_CEILING,
                         era: Any = "growth",
                         floor_ratio: Any = None) -> Dict[str, Any]:
    """Floor / midpoint / max-contract derivation from a ceiling.

    Floor = floor_ratio x ceiling (75% by default, the game's $78M
    against $104M); midpoint is their average; the single-contract
    maximum is 20% of the ceiling."""
    try:
        cap = _money(ceiling) or DEFAULT_CEILING
        ratio = (_clamp(_f(floor_ratio), 0.0, 1.0)
                 if floor_ratio is not None
                 else era_preset(era)["floor_ratio"])
        floor = _round_cap(cap * ratio)
        return {"ceiling": cap, "floor": floor,
                "midpoint": int(round((cap + floor) / 2)),
                "floor_ratio": ratio,
                "max_contract_aav": int(cap * MAX_CONTRACT_PCT),
                "ceiling_floor_gap": cap - floor}
    except Exception:
        return {"ceiling": DEFAULT_CEILING,
                "floor": int(DEFAULT_CEILING * FLOOR_RATIO),
                "midpoint": int(DEFAULT_CEILING * (1 + FLOOR_RATIO) / 2),
                "floor_ratio": FLOOR_RATIO,
                "max_contract_aav": int(DEFAULT_CEILING * MAX_CONTRACT_PCT),
                "ceiling_floor_gap": int(DEFAULT_CEILING * (1 - FLOOR_RATIO))}


def cap_path(base_ceiling: Any = DEFAULT_CEILING, base_season: Any = 2026,
             seasons: Any = 5, era: Any = "growth",
             annual_growth: Any = None) -> List[Dict[str, Any]]:
    """Season-by-season ceiling/floor path for ``seasons`` years from the
    base season (inclusive)."""
    try:
        count = int(_clamp(_i(seasons, 5), 0, 60))
        start = _i(base_season, 2026)
        path = []
        for offset in range(count):
            season = start + offset
            ceiling = cap_ceiling_for_season(base_ceiling, start, season,
                                             era, annual_growth)
            derived = derive_floor_ceiling(ceiling, era)
            path.append({"season": season, "ceiling": ceiling,
                         "floor": derived["floor"],
                         "midpoint": derived["midpoint"]})
        return path
    except Exception:
        return []


# ---------------------------------------------------------------------------
# Stateful wrapper: one club's dead cap / LTIR / pending sheets
# ---------------------------------------------------------------------------

class CapEcosystem:
    """One club's cap-ecosystem state for a save file.

    Tracks retained-salary deals, buyout cap hits, LTIR placements and
    pending offer sheets against an era-driven ceiling. All mutators
    validate through the pure functions above and return result dicts;
    nothing raises. Seasons are season-start calendar years (2026 =
    2026-27), matching team.buyout_cap_hits keying elsewhere.
    """

    def __init__(self, season: Any = 2026, era: Any = "growth",
                 base_ceiling: Any = DEFAULT_CEILING,
                 base_season: Any = None):
        self.season = _i(season, 2026) or 2026
        self.era = era_preset(era)["name"]
        self.base_ceiling = _money(base_ceiling) or DEFAULT_CEILING
        self.base_season = _i(base_season, self.season) or self.season
        self.retained: List[Dict[str, Any]] = []   # {player, retained_aav,
        #                                             acquiring_aav, pct,
        #                                             start_season, seasons}
        self.buyouts: List[Dict[str, Any]] = []    # {player, hits_by_season}
        self.ltir: List[Dict[str, Any]] = []       # {player, ltir_aav, pool}
        self.offer_sheets: List[Dict[str, Any]] = []

    # -- ceiling / floor ----------------------------------------------------
    def ceiling(self, season: Any = None) -> int:
        return cap_ceiling_for_season(
            self.base_ceiling, self.base_season,
            self.season if season is None else season, self.era)

    def floor(self, season: Any = None) -> int:
        return derive_floor_ceiling(self.ceiling(season), self.era)["floor"]

    # -- retained salary ------------------------------------------------------
    def _active_retained(self, season: int) -> List[Dict[str, Any]]:
        return [r for r in self.retained
                if r["start_season"] <= season
                < r["start_season"] + r["seasons"]]

    def add_retention(self, player: Any, aav: Any, pct: Any,
                      seasons: Any = 1, season: Any = None) -> Dict[str, Any]:
        """Retain salary on a traded contract; validates slots/50%/15%."""
        try:
            start = self.season if season is None else _i(season, self.season)
            active = self._active_retained(start)
            verdict = validate_retention(
                [r["retained_aav"] for r in active], aav, pct,
                self.ceiling(start))
            if verdict["ok"]:
                self.retained.append({
                    "player": str(player or "Unknown"),
                    "aav": verdict["aav"], "pct": verdict["pct"],
                    "retained_aav": verdict["retained_aav"],
                    "acquiring_aav": verdict["acquiring_aav"],
                    "start_season": start,
                    "seasons": max(1, _i(seasons, 1))})
            return verdict
        except Exception:
            return {"ok": False, "reason": "invalid retention input"}

    # -- buyouts --------------------------------------------------------------
    def add_buyout(self, player: Any, age: Any = 30, salaries: Any = None,
                   aav: Any = 0, years: Any = 0,
                   season: Any = None) -> Dict[str, Any]:
        """Buy a player out and record the dead-cap hits."""
        try:
            start = self.season if season is None else _i(season, self.season)
            schedule = buyout_schedule(age, salaries, aav, years, start)
            if schedule["ok"]:
                self.buyouts.append({
                    "player": str(player or "Unknown"),
                    "hits_by_season": dict(schedule["hits_by_season"]),
                    "total_cost": schedule["total_cost"]})
            return schedule
        except Exception:
            return {"ok": False, "reason": "invalid buyout input"}

    # -- LTIR -------------------------------------------------------------------
    def place_on_ltir(self, player: Any, ltir_aav: Any,
                      charge_at_placement: Any) -> Dict[str, Any]:
        """Place a player on LTIR; the pool is fixed at placement time."""
        try:
            pool = ltir_relief_pool(charge_at_placement, self.ceiling(),
                                    ltir_aav)
            record = {"player": str(player or "Unknown"),
                      "ltir_aav": _money(ltir_aav), "pool": pool}
            self.ltir.append(record)
            return {"ok": True, **record, "total_pool": self.ltir_pool()}
        except Exception:
            return {"ok": False, "reason": "invalid LTIR input", "pool": 0}

    def remove_from_ltir(self, player: Any, charge: Any) -> Dict[str, Any]:
        """Activate an LTIR player if the club fits without his pool."""
        try:
            name = str(player or "")
            record = next((r for r in self.ltir if r["player"] == name),
                          None)
            if record is None:
                return {"ok": False, "reason": "player is not on LTIR"}
            remaining_pool = self.ltir_pool() - record["pool"]
            verdict = ltir_can_activate(charge, self.ceiling(),
                                        remaining_pool)
            if verdict["ok"]:
                self.ltir.remove(record)
            return {"ok": verdict["ok"], "player": name,
                    "must_shed": verdict["must_shed"],
                    "total_pool": self.ltir_pool()}
        except Exception:
            return {"ok": False, "reason": "invalid LTIR input"}

    def ltir_pool(self) -> int:
        return sum(_money(r.get("pool")) for r in self.ltir)

    def ltir_status(self, charge: Any) -> Dict[str, Any]:
        return ltir_status(charge, self.ceiling(), self.ltir)

    # -- offer sheets -----------------------------------------------------------
    def record_offer_sheet(self, player: Any, total_value: Any,
                           term_years: Any, signed_day: Any,
                           own_picks: Any = None) -> Dict[str, Any]:
        """Validate and record a pending offer sheet."""
        try:
            verdict = validate_offer_sheet(total_value, term_years,
                                           self.ceiling(), own_picks)
            if verdict["ok"]:
                self.offer_sheets.append({
                    "player": str(player or "Unknown"),
                    "aav": verdict["aav"], "term_years": verdict["term_years"],
                    "comp_picks": verdict["compensation"]["picks"],
                    "signed_day": _i(signed_day), "decision": None})
            return verdict
        except Exception:
            return {"ok": False, "reason": "invalid offer-sheet input"}

    def resolve_offer_sheets(self, current_day: Any) -> List[Dict[str, Any]]:
        """Status of every recorded sheet; settled sheets are dropped."""
        try:
            out, pending = [], []
            for sheet in self.offer_sheets:
                status = offer_sheet_match_status(
                    sheet["signed_day"], current_day, sheet.get("decision"))
                out.append({**sheet, **status})
                if status["state"] == "pending":
                    pending.append(sheet)
            self.offer_sheets = pending
            return out
        except Exception:
            return []

    # -- dead cap -----------------------------------------------------------------
    def dead_cap(self, season: Any = None) -> Dict[str, Any]:
        """Dead-cap breakdown for a season: retained + buyout hits."""
        try:
            year = self.season if season is None else _i(season, self.season)
            retained = sum(r["retained_aav"]
                           for r in self._active_retained(year))
            buyout = sum(_money(b["hits_by_season"].get(year, 0))
                         for b in self.buyouts)
            return {"season": year, "retained": retained, "buyout": buyout,
                    "total": retained + buyout,
                    "retained_slots_used": len(self._active_retained(year))}
        except Exception:
            return {"season": self.season, "retained": 0, "buyout": 0,
                    "total": 0, "retained_slots_used": 0}

    def advance_season(self, seasons: Any = 1) -> Dict[str, Any]:
        """Roll forward: expired retentions/buyouts are pruned, LTIR
        placements clear (new season, new placements), ceiling follows
        the era path."""
        try:
            self.season += max(0, _i(seasons, 1))
            self.retained = [r for r in self.retained
                             if r["start_season"] + r["seasons"] > self.season]
            self.buyouts = [
                b for b in self.buyouts
                if any(_i(y) >= self.season for y in b["hits_by_season"])]
            self.ltir = []
            return {"season": self.season, "ceiling": self.ceiling(),
                    "floor": self.floor(), "dead_cap": self.dead_cap()}
        except Exception:
            return {"season": self.season, "ceiling": self.ceiling(),
                    "floor": self.floor(), "dead_cap": self.dead_cap()}

    # -- persistence ---------------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        try:
            return {"season": self.season, "era": self.era,
                    "base_ceiling": self.base_ceiling,
                    "base_season": self.base_season,
                    "retained": [dict(r) for r in self.retained],
                    "buyouts": [{"player": b["player"],
                                 "total_cost": b["total_cost"],
                                 # JSON object keys must be strings
                                 "hits_by_season": {
                                     str(y): h for y, h
                                     in b["hits_by_season"].items()}}
                                for b in self.buyouts],
                    "ltir": [dict(r) for r in self.ltir],
                    "offer_sheets": [dict(s) for s in self.offer_sheets]}
        except Exception:
            return {"season": 2026, "era": "growth",
                    "base_ceiling": DEFAULT_CEILING, "base_season": 2026,
                    "retained": [], "buyouts": [], "ltir": [],
                    "offer_sheets": []}

    @classmethod
    def from_dict(cls, data: Any) -> "CapEcosystem":
        """Rebuild from ``to_dict`` output; garbage in -> fresh default."""
        try:
            d = data if isinstance(data, dict) else {}
            obj = cls(season=d.get("season", 2026), era=d.get("era", "growth"),
                      base_ceiling=d.get("base_ceiling", DEFAULT_CEILING),
                      base_season=d.get("base_season"))
            for r in d.get("retained") or ():
                if isinstance(r, dict):
                    obj.retained.append({
                        "player": str(r.get("player") or "Unknown"),
                        "aav": _money(r.get("aav")),
                        "pct": _clamp(_f(r.get("pct")), 0.0, MAX_RETAINED_PCT),
                        "retained_aav": _money(r.get("retained_aav")),
                        "acquiring_aav": _money(r.get("acquiring_aav")),
                        "start_season": _i(r.get("start_season"), obj.season),
                        "seasons": max(1, _i(r.get("seasons"), 1))})
            for b in d.get("buyouts") or ():
                if isinstance(b, dict):
                    hits = {}
                    raw = b.get("hits_by_season")
                    if isinstance(raw, dict):
                        hits = {_i(y): _money(h) for y, h in raw.items()}
                    obj.buyouts.append({
                        "player": str(b.get("player") or "Unknown"),
                        "hits_by_season": hits,
                        "total_cost": _money(b.get("total_cost"))})
            for r in d.get("ltir") or ():
                if isinstance(r, dict):
                    obj.ltir.append({
                        "player": str(r.get("player") or "Unknown"),
                        "ltir_aav": _money(r.get("ltir_aav")),
                        "pool": _money(r.get("pool"))})
            for s in d.get("offer_sheets") or ():
                if isinstance(s, dict):
                    obj.offer_sheets.append({
                        "player": str(s.get("player") or "Unknown"),
                        "aav": _money(s.get("aav")),
                        "term_years": max(1, _i(s.get("term_years"), 1)),
                        "comp_picks": [_i(p) for p in
                                       (s.get("comp_picks") or ())],
                        "signed_day": _i(s.get("signed_day")),
                        "decision": s.get("decision")})
            return obj
        except Exception:
            return cls()


__all__ = [
    "DEFAULT_CEILING", "FLOOR_RATIO", "MAX_RETAINED_SLOTS",
    "MAX_RETAINED_PCT", "MAX_RETAINED_AGGREGATE_PCT", "OFFER_SHEET_TIERS",
    "ARB_WALK_AWAY_THRESHOLD", "ERA_PRESETS",
    "retention_split", "validate_retention",
    "buyout_fraction", "buyout_schedule",
    "ltir_relief_pool", "ltir_status", "ltir_can_activate",
    "offer_sheet_comp_aav", "offer_sheet_compensation",
    "validate_offer_sheet", "offer_sheet_match_status",
    "arbitration_estimate",
    "era_preset", "cap_ceiling_for_season", "derive_floor_ceiling",
    "cap_path", "CapEcosystem",
]
