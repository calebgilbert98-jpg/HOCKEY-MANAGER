# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Trade brain: GM personalities, asset classification, ratio bands,
counter-offers, grudges, cap-space value and retained-salary valuation.

Pure-logic module (no tkinter) so it can be unit-tested headless and
wired into any trade UI / AI loop by the integrator.  Object assets
(real players) are priced on the PERCEIVING club's belief registry
(scouting_profiles.belief_overall / perceived_potential_grade, lazily
imported -- structural pass 4 lane C); dict assets carry caller-supplied
perceived inputs.  No sealed/true overall or grade is ever read here.

Design contract
---------------
* Duck-typed inputs: every team / asset / offer may be a dict, an object
  with attributes (e.g. game_classes.Player / DraftPick / Team), or None.
  Missing fields fall back to sane defaults -- nothing here raises on
  missing/garbage fields.
* Values are in "pick points", matching trade_engine.player_trade_value:
  a mid 1st-round pick ~= 1000, an 83-OVR elite ~= 1050 before age/potential
  multipliers. If an asset carries an explicit ``value``/``trade_value``
  that number is trusted as its base value; otherwise a value is derived
  from overall/age/potential/contract on the same scale, and picks from
  round/slot/year.
* Deterministic given a seed: the only randomness is a tiny threshold
  jitter (+/-0.015) derived from a stable hash of seed+counterparty+asset
  names, plus personality generation. Same seed + same inputs = same call.
* Persistence: TradeBrain / GrudgeLedger / Personality all round-trip
  through JSON-safe ``to_dict`` / ``from_dict``.

Quick start
-----------
    brain = TradeBrain(personality="rebuilder",
                       team={"name": "BUF", "points_pct": 0.42,
                             "cap_space": 18_000_000, "needs": ["C", "RD"]},
                       seed=7)
    verdict = brain.evaluate(
        give=[{"kind": "player", "name": "Rental Winger", "overall": 82,
               "age": 31, "salary": 5_500_000, "years": 1, "position": "LW"}],
        get=[{"kind": "pick", "round": 1, "year": 2027},
             {"kind": "player", "name": "Kid", "overall": 74, "age": 20,
                   "salary": 925_000, "years": 2, "position": "C",
                   "potential_grade": "B"}],
        counterparty="TOR", season=2026)
    # verdict["decision"] in {"accept", "counter", "reject"}, with
    # verdict["ratio"], verdict["thresholds"], per-asset classifications,
    # cap impact, grudge effect, reasons, and a structured counter-offer
    # when the decision is "counter".
    brain.record_trade("TOR", ratio_received=0.72, season=2026)  # fleeced!
"""

import hashlib
import logging
import math
import random
from dataclasses import dataclass, field, asdict

_logger = logging.getLogger(__name__)

__all__ = [
    "Personality", "PERSONALITIES", "get_personality", "personality_names",
    "generate_personality", "normalize_team", "contention_score",
    "normalize_asset", "asset_base_value", "classify_asset",
    "cap_room_value", "marginal_cap_value", "cap_relief_value",
    "retention_value", "GrudgeLedger", "TradeBrain", "evaluate_offer",
    "make_counter", "DEFAULT_CAP_CEILING", "PICK_ROUND_VALUE",
]

DEFAULT_CAP_CEILING = 104_000_000     # 2026-27 NHL cap (salary_cap_system)
DEFAULT_CAP_FLOOR = 78_000_000
LEAGUE_MINIMUM = 775_000

# Mid-round pick values in pick points (1st ~= 1000, trade_engine scale).
PICK_ROUND_VALUE = {1: 1000, 2: 450, 3: 220, 4: 120, 5: 70, 6: 45, 7: 30}

# All twelve ladder rungs, monotonic (D+ was missing: it priced below D).
_POTENTIAL_BONUS = {"A+": 420, "A": 350, "A-": 290, "B+": 230, "B": 180,
                    "B-": 130, "C+": 90, "C": 60, "C-": 35, "D+": 24,
                    "D": 15, "F": 0}


# ---------------------------------------------------------------------------
# Safe duck-typed accessors (never raise)
# ---------------------------------------------------------------------------

def _get(obj, *names, default=None):
    """First present field among `names` on a dict or object."""
    if obj is None:
        return default
    for name in names:
        try:
            if isinstance(obj, dict):
                if name in obj and obj[name] is not None:
                    return obj[name]
            else:
                v = getattr(obj, name, None)
                if v is not None:
                    return v
        except Exception:
            continue
    return default


def _num(v, default=0.0):
    try:
        if v is None or isinstance(v, bool):
            return float(default)
        f = float(v)
        return f if math.isfinite(f) else float(default)
    except (TypeError, ValueError):
        return float(default)


def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def _clamp01(x):
    return _clamp(_num(x, 0.0), 0.0, 1.0)


def _stable_unit(*parts):
    """Deterministic 0..1 from string parts (hashlib, not hash())."""
    h = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8"))
    return int.from_bytes(h.digest()[:8], "big") / float(1 << 64)


# ---------------------------------------------------------------------------
# GM personalities
# ---------------------------------------------------------------------------

@dataclass
class Personality:
    """One GM archetype. All weights are plain floats so saves/UI can tweak.

    accept_ratio     perceived get/give needed to say yes outright.
    counter_width    how far below accept_ratio he still counters instead
                     of rejecting (counter floor = accept - width).
    future_weight    0..1 love of picks/prospects/youth.
    present_weight   0..1 love of win-now NHL help.
    cap_sensitivity  multiplier on the cap-room value curve.
    dump_tolerance   0..1 willingness to absorb bad contracts for assets.
    retention_willingness 0..1 willingness to retain salary / ask for it.
    stubbornness     counter-ask markup + reluctance to move off his price.
    star_premium     extra ratio demanded when giving up a star (>=88 OVR
                     or >=1400 pts).
    grudge_sensitivity  how much a past fleecing raises his price.
    grudge_half_life    seasons for a grudge to halve.
    counter_pref     ordered ask types he reaches for first.
    """
    name: str = "pragmatist"
    label: str = "Pragmatist"
    accept_ratio: float = 1.00
    counter_width: float = 0.18
    future_weight: float = 0.5
    present_weight: float = 0.5
    cap_sensitivity: float = 1.0
    dump_tolerance: float = 0.4
    retention_willingness: float = 0.5
    stubbornness: float = 0.5
    star_premium: float = 0.06
    grudge_sensitivity: float = 1.0
    grudge_half_life: float = 2.0
    counter_pref: tuple = ("pick_upgrade", "add_pick", "prospect",
                           "retention", "drop_dump", "reduce_give")

    def to_dict(self):
        d = asdict(self)
        d["counter_pref"] = list(self.counter_pref)
        return d

    @classmethod
    def from_dict(cls, d):
        if isinstance(d, str):
            return get_personality(d)
        if not isinstance(d, dict):
            return cls()
        known = {f for f in cls.__dataclass_fields__}
        kw = {k: v for k, v in d.items() if k in known}
        if "counter_pref" in kw:
            try:
                kw["counter_pref"] = tuple(kw["counter_pref"])
            except TypeError:
                kw.pop("counter_pref")
        try:
            return cls(**kw)
        except Exception:
            return cls()


PERSONALITIES = {
    "pragmatist": Personality(
        name="pragmatist", label="Pragmatist"),
    "contender": Personality(
        name="contender", label="Contender", accept_ratio=0.95,
        counter_width=0.16, future_weight=0.30, present_weight=0.85,
        cap_sensitivity=1.25, dump_tolerance=0.20,
        retention_willingness=0.65, stubbornness=0.45, star_premium=0.08,
        counter_pref=("retention", "pick_upgrade", "prospect", "add_pick",
                      "drop_dump", "reduce_give")),
    "win_now": Personality(
        name="win_now", label="Win-Now / All-In", accept_ratio=0.88,
        counter_width=0.14, future_weight=0.12, present_weight=1.0,
        cap_sensitivity=1.40, dump_tolerance=0.10,
        retention_willingness=0.85, stubbornness=0.30, star_premium=0.03,
        grudge_sensitivity=0.6,
        counter_pref=("retention", "prospect", "pick_upgrade", "add_pick",
                      "drop_dump", "reduce_give")),
    "rebuilder": Personality(
        name="rebuilder", label="Rebuilder", accept_ratio=1.02,
        counter_width=0.20, future_weight=1.0, present_weight=0.20,
        cap_sensitivity=0.70, dump_tolerance=0.65,
        retention_willingness=0.45, stubbornness=0.55, star_premium=0.10,
        counter_pref=("add_pick", "pick_upgrade", "prospect", "retention",
                      "drop_dump", "reduce_give")),
    "hoarder": Personality(
        name="hoarder", label="Hoarder", accept_ratio=1.22,
        counter_width=0.12, future_weight=0.65, present_weight=0.45,
        cap_sensitivity=0.85, dump_tolerance=0.15,
        retention_willingness=0.25, stubbornness=0.95, star_premium=0.16,
        grudge_sensitivity=1.4, grudge_half_life=3.5,
        counter_pref=("add_pick", "prospect", "pick_upgrade", "retention",
                      "reduce_give", "drop_dump")),
    "panic": Personality(
        name="panic", label="Panic / Hot Seat", accept_ratio=0.80,
        counter_width=0.22, future_weight=0.20, present_weight=0.90,
        cap_sensitivity=1.10, dump_tolerance=0.35,
        retention_willingness=0.75, stubbornness=0.15, star_premium=0.02,
        grudge_sensitivity=0.4, grudge_half_life=1.0,
        counter_pref=("retention", "prospect", "add_pick", "pick_upgrade",
                      "drop_dump", "reduce_give")),
    "opportunist": Personality(
        name="opportunist", label="Opportunist / Value Hunter",
        accept_ratio=1.08, counter_width=0.26, future_weight=0.55,
        present_weight=0.55, cap_sensitivity=1.05, dump_tolerance=0.55,
        retention_willingness=0.60, stubbornness=0.70, star_premium=0.09,
        grudge_sensitivity=1.1,
        counter_pref=("pick_upgrade", "add_pick", "prospect", "retention",
                      "drop_dump", "reduce_give")),
    "cap_broker": Personality(
        name="cap_broker", label="Cap Broker", accept_ratio=1.05,
        counter_width=0.20, future_weight=0.80, present_weight=0.30,
        cap_sensitivity=0.55, dump_tolerance=1.0,
        retention_willingness=0.90, stubbornness=0.60, star_premium=0.08,
        counter_pref=("add_pick", "pick_upgrade", "prospect", "retention",
                      "drop_dump", "reduce_give")),
}

_ALIASES = {"all_in": "win_now", "all-in": "win_now", "win-now": "win_now",
            "rebuild": "rebuilder", "tank": "rebuilder", "seller": "rebuilder",
            "buyer": "contender", "balanced": "pragmatist",
            "hot_seat": "panic", "broker": "cap_broker",
            "value_hunter": "opportunist"}


def personality_names():
    return sorted(PERSONALITIES)


def get_personality(name_or_personality=None, overrides=None):
    """Resolve a name / Personality / dict into a fresh Personality copy."""
    if isinstance(name_or_personality, Personality):
        p = Personality.from_dict(name_or_personality.to_dict())
    elif isinstance(name_or_personality, dict):
        base = get_personality(name_or_personality.get("name"))
        merged = base.to_dict()
        merged.update(name_or_personality)
        p = Personality.from_dict(merged)
    else:
        key = str(name_or_personality or "pragmatist").strip().lower()
        key = _ALIASES.get(key, key)
        p = Personality.from_dict(PERSONALITIES.get(
            key, PERSONALITIES["pragmatist"]).to_dict())
    if isinstance(overrides, dict):
        merged = p.to_dict()
        merged.update(overrides)
        p = Personality.from_dict(merged)
    return p


def generate_personality(team=None, seed=0):
    """Pick a personality fitting a team's situation, deterministic by seed.

    A basement club usually rebuilds (or brokers cap); a top club contends
    or goes all-in; job insecurity (``job_security``/``board_confidence``
    0..1 low) can tip any of them into panic.
    """
    ctx = normalize_team(team)
    rng = random.Random(int(_num(seed, 0)) * 1000003
                        + int(_stable_unit(ctx["name"]) * 99991))
    c = ctx["contention"]
    if c >= 0.75:
        pool = ["contender", "contender", "win_now", "hoarder", "pragmatist"]
    elif c >= 0.55:
        pool = ["contender", "pragmatist", "opportunist", "win_now"]
    elif c >= 0.38:
        pool = ["pragmatist", "opportunist", "rebuilder", "hoarder"]
    else:
        pool = ["rebuilder", "rebuilder", "cap_broker", "opportunist",
                "hoarder"]
    if ctx["cap_space"] is not None and ctx["cap_space"] > 20_000_000 \
            and c < 0.5:
        pool += ["cap_broker", "cap_broker"]
    security = _get(team, "job_security", "board_confidence", "security")
    if security is not None and _num(security, 0.5) < 0.30 \
            and rng.random() < 0.65:
        return get_personality("panic")
    return get_personality(pool[rng.randrange(len(pool))])


# ---------------------------------------------------------------------------
# Team context
# ---------------------------------------------------------------------------

_PHASE_CONTENTION = {"rebuild": 0.15, "rebuilding": 0.15, "tank": 0.10,
                     "seller": 0.25, "bubble": 0.50, "playoffs": 0.60,
                     "contend": 0.78, "contender": 0.82, "win_cup": 0.92,
                     "cup": 0.92, "all_in": 0.90}


def contention_score(team=None):
    """0 (full rebuild) .. 1 (Cup favourite) from whatever fields exist."""
    if team is None:
        return 0.5
    direct = _get(team, "contention", "contention_score")
    if direct is not None:
        v = _num(direct, 0.5)
        return _clamp01(v / 100.0 if v > 1.0 else v)
    phase = _get(team, "phase", "expectation", "expectations", "mode")
    if isinstance(phase, str) and phase.strip().lower() in _PHASE_CONTENTION:
        return _PHASE_CONTENTION[phase.strip().lower()]
    pct = _get(team, "points_pct", "points_percentage", "point_pct",
               "win_pct")
    if pct is not None:
        # .400 pts% -> ~0.08, .550 -> 0.50, .700 -> ~0.92
        return _clamp01((_num(pct, 0.5) - 0.37) / 0.36)
    wins = _get(team, "wins")
    losses = _get(team, "losses")
    if wins is not None and losses is not None:
        w, l = _num(wins), _num(losses)
        if w + l > 0:
            return _clamp01((w / (w + l) - 0.32) / 0.40)
    rank = _get(team, "rank", "standing", "league_rank")
    if rank is not None and _num(rank) > 0:
        return _clamp01(1.0 - (_num(rank) - 1) / 31.0)
    return 0.5


def normalize_team(team=None):
    """Canonical team context dict; unknown cap space stays None."""
    if isinstance(team, dict) and team.get("_trade_brain_ctx"):
        return team
    ceiling = _num(_get(team, "salary_cap", "cap_ceiling", "cap",
                         "upper_limit"), DEFAULT_CAP_CEILING)
    if ceiling <= 0:
        ceiling = DEFAULT_CAP_CEILING
    space = _get(team, "cap_space", "cap_room", "space", "capspace")
    if space is None:
        used = _get(team, "cap_used", "payroll", "cap_charge",
                    "total_cap_charge", "spent")
        space = (ceiling - _num(used)) if used is not None else None
    needs_raw = _get(team, "needs", "team_needs", "weaknesses", default=[])
    needs = []
    if isinstance(needs_raw, dict):      # {position: severity} worst first
        needs = [str(k).upper() for k, _ in sorted(
            needs_raw.items(), key=lambda kv: -_num(kv[1]))]
    elif isinstance(needs_raw, (list, tuple)):
        needs = [str(n).upper() for n in needs_raw if n]
    surplus_raw = _get(team, "surplus", "strengths", default=[]) or []
    surplus = [str(s).upper() for s in surplus_raw] \
        if isinstance(surplus_raw, (list, tuple)) else []
    contention = contention_score(team)
    if contention >= 0.75:
        band = "contender"
    elif contention >= 0.55:
        band = "playoff"
    elif contention >= 0.38:
        band = "bubble"
    elif contention >= 0.22:
        band = "seller"
    else:
        band = "rebuilding"
    # The perceiving club itself (belief registry eye).  Dict teams
    # contribute only their name as the belief key; object teams keep
    # the live reference so scout staff / filed reports / own-roster
    # exactness resolve in scouting_profiles.  "_"-prefixed: stripped
    # from persistence (TradeBrain.to_dict).
    perceiver = None
    if team is not None and not isinstance(team, dict):
        perceiver = team
    elif isinstance(team, dict):
        perceiver = team.get("_perceiver_team")
    return {
        "_trade_brain_ctx": True,
        "_perceiver_team": perceiver,
        "name": str(_get(team, "name", "team_name", "abbr", "abbreviation",
                         default="") or ""),
        "contention": contention,
        "band": band,
        "cap_ceiling": ceiling,
        "cap_space": None if space is None else _num(space),
        "needs": needs,
        "surplus": surplus,
        "avg_age": _num(_get(team, "avg_age", "average_age"), 27.0) or 27.0,
        "season": int(_num(_get(team, "season", "season_year",
                                 "current_year"), 2026)) or 2026,
    }


# ---------------------------------------------------------------------------
# Assets
# ---------------------------------------------------------------------------

def _position_of(asset):
    pos = _get(asset, "position", "primary_position", "pos")
    if pos is None:
        return ""
    pos = str(getattr(pos, "value", pos)).upper().strip()
    return {"GOALIE": "G", "GOALTENDER": "G", "CENTER": "C",
            "CENTRE": "C", "LEFT WING": "LW", "RIGHT WING": "RW",
            "LEFT DEFENSE": "LD", "RIGHT DEFENSE": "RD",
            "DEFENSE": "D", "DEFENCEMAN": "D", "FORWARD": "F"}.get(pos, pos)


def _salary_of(asset):
    sal = _get(asset, "salary", "cap_hit", "aav", "cap_charge")
    if sal is None:
        contract = _get(asset, "contract")
        sal = _get(contract, "salary", "cap_hit", "aav")
    return max(0.0, _num(sal))


def _years_of(asset):
    yrs = _get(asset, "years", "years_remaining", "term", "contract_years")
    if yrs is None:
        yrs = _get(_get(asset, "contract"), "years_remaining", "years",
                   "term")
    return max(0.0, _num(yrs, 1.0))


def _perceiver_of(team):
    """Perceiving club for belief reads: live team object, name, or None.

    Accepts a raw team (object/dict/str), a normalize_team ctx, or None
    (league book).  A ctx carries the live team in _perceiver_team; a
    bare dict team contributes its name as the belief-grades key."""
    if team is None:
        return None
    if isinstance(team, dict):
        if team.get("_perceiver_team") is not None:
            return team["_perceiver_team"]
        name = str(team.get("name") or team.get("team_name") or "").strip()
        return name or None
    return team


def _explicit_overall_of(asset):
    """Caller-supplied perceived overall field, if any (never a method)."""
    ovr = _get(asset, "belief_overall", "perceived_overall", "overall",
               "ovr", "rating")
    if callable(ovr):
        return 0.0
    return _num(ovr, 0.0)


def _overall_of(asset, perceiver=None):
    """Overall the perceiver may price on.

    Dict assets: the caller's perceived ``overall`` input.  Object
    assets (real players): scouting_profiles.belief_overall through
    the perceiving club's eye (own roster exact by design; no
    perceiver = shared league book) -- never the sealed true overall.
    A non-player object (e.g. a pick reaching here) has no belief to
    read: explicit field or 0.0, logged, never priced as a player.
    """
    if asset is None or isinstance(asset, dict):
        return _explicit_overall_of(asset)
    team = perceiver if (perceiver is not None
                         and not isinstance(perceiver, str)) else None
    try:
        from scouting_profiles import belief_overall
        return float(belief_overall(asset, team=team))
    except Exception:
        explicit = _explicit_overall_of(asset)
        if explicit > 0:
            return explicit
        _logger.warning(
            "trade_brain: no belief overall for %r; treating as unknown",
            getattr(asset, "full_name", type(asset).__name__))
        return 0.0


def _grade_of(asset, perceiver=None):
    """Potential grade the perceiver may price on (belief registry).

    Object assets resolve through perceived_potential_grade (filed
    report / scout_belief_grades[perceiver] / public consensus, in
    that order); dict assets may carry scout_belief_grades too, else
    their caller-supplied grade.  Sealed truth is never read."""
    if asset is None:
        return ""
    if isinstance(asset, dict) and not asset.get("scout_belief_grades"):
        return str(_get(asset, "potential_grade", "potential",
                        default="") or "").upper()
    team = perceiver if (perceiver is not None
                         and not isinstance(perceiver, str)) else None
    key = perceiver if isinstance(perceiver, str) else None
    try:
        from scouting_profiles import perceived_potential_grade
        return str(perceived_potential_grade(
            asset, team=team, perceiver_key=key) or "").upper()
    except Exception:
        _logger.warning(
            "trade_brain: no belief grade for %r; unknown grade",
            _get(asset, "full_name", "name", default="?"))
        return ""


def _kind_of(asset):
    kind = str(_get(asset, "kind", "type", "asset_type", default="")
               or "").lower()
    if kind in ("pick", "draft_pick", "draftpick"):
        return "pick"
    if kind in ("prospect", "rights"):
        return "prospect"
    if kind in ("retention", "retained", "retained_salary"):
        return "retention"
    if kind in ("player", "goalie", "skater"):
        return "player"
    if _get(asset, "round", "draft_round") is not None and \
            _explicit_overall_of(asset) <= 0 and \
            _get(asset, "age") is None and \
            _get(asset, "full_name", "name", "player_name") is None:
        # A pick: round, no perceived overall, no player identity.
        # (Never belief-price a pick to decide it is one -- that was the
        # 1,043-error DraftPick-into-belief-pricing class.)
        return "pick"
    age = _num(_get(asset, "age"), 27.0)
    if age and age <= 21 and _salary_of(asset) <= 1_200_000:
        return "prospect"
    return "player"


def asset_base_value(asset, season=None, perceiver_team=None):
    """Base pick-points value before this GM's personal multipliers."""
    explicit = _get(asset, "value", "trade_value", "points", "base_value")
    # DraftPick.value in the game is already pick points; trust explicit.
    if explicit is not None and _num(explicit) > 0:
        return float(_num(explicit))
    kind = _kind_of(asset)
    if kind == "pick":
        rnd = int(_clamp(_num(_get(asset, "round", "draft_round"), 3), 1, 7))
        base = float(PICK_ROUND_VALUE[rnd])
        slot = _num(_get(asset, "projected_overall", "overall_pick",
                         "slot", "pick_number"))
        if slot > 0:
            # Slot within the round: early ~1.45x, late ~0.72x (round 1
            # uses the game's lottery curve, ~1.54x at #1).
            within = (slot - 1) % 32
            base *= _clamp(1.45 - within * 0.024, 0.70, 1.55)
        year = _num(_get(asset, "year", "draft_year"))
        if year and season:
            base *= 0.92 ** max(0.0, year - season)   # future-pick discount
        if _get(asset, "protection"):
            base *= 0.94
        return max(15.0, base)
    if kind == "retention":
        amount = _num(_get(asset, "amount", "retained_amount",
                           "retained_salary"))
        if amount <= 0:
            amount = _salary_of(asset) * _clamp01(
                _num(_get(asset, "pct", "percent", "retention_pct"), 0.5)
                if _num(_get(asset, "pct", "percent",
                             "retention_pct"), 0.5) <= 1
                else _num(_get(asset, "pct", "percent",
                               "retention_pct")) / 100.0)
        return retention_value(amount, _years_of(asset))["receiver_points"]
    perceiver = _perceiver_of(perceiver_team)
    ovr = _overall_of(asset, perceiver)
    if ovr <= 0:
        ovr = 72.0
    base = max(0.0, (ovr - 58.0) * 50.0)          # trade_engine scale (RE-ANCHOR 2026-12-24 centre)
    age = _num(_get(asset, "age"), 27.0) or 27.0
    grade = _grade_of(asset, perceiver)
    pot = _POTENTIAL_BONUS.get(grade, 0)
    if age <= 23:
        base += pot
    elif age <= 26:
        base += pot // 2
    if age <= 21:
        base *= 1.3
    elif 24 <= age <= 29:
        base *= 1.2
    elif age >= 35:
        base *= 0.5
    elif age >= 33:
        base *= 0.8
    salary = _salary_of(asset)
    expected = max(LEAGUE_MINIMUM, (ovr - 56.0) * 250_000)  # RE-ANCHOR centre
    if salary > expected * 1.5:
        base *= 0.85
    elif 0 < salary < expected * 0.6 and ovr >= 66:  # RE-ANCHOR -4
        base *= 1.1
    if _position_of(asset) == "G" and ovr >= 77:  # RE-ANCHOR goalie -3
        base *= 1.15
    return max(10.0, base)


def normalize_asset(asset, season=None, perceiver_team=None):
    """Canonical asset dict (keeps a reference to the original object).

    ``overall`` / ``potential_grade`` in the result are the PERCEIVER's
    belief reads, resolved here once; a previously-normalized asset
    re-resolves from its original object when a perceiver is given, so
    a league-book normalization cannot poison a club's pricing."""
    perceiver = _perceiver_of(perceiver_team)
    if isinstance(asset, dict) and asset.get("_trade_brain_asset"):
        original = asset.get("original")
        if perceiver is None or original is None or \
                isinstance(original, dict):
            return asset
        asset = original
    kind = _kind_of(asset)
    name = str(_get(asset, "name", "full_name", "player_name",
                    default="") or "")
    if not name and kind == "pick":
        rnd = int(_clamp(_num(_get(asset, "round", "draft_round"), 3), 1, 7))
        year = int(_num(_get(asset, "year", "draft_year")))
        name = f"{str(year) + ' ' if year else ''}round-{rnd} pick".strip()
    if not name:
        name = kind
    return {
        "_trade_brain_asset": True,
        "kind": kind,
        "name": name,
        "value": asset_base_value(asset, season=season,
                                  perceiver_team=perceiver),
        "overall": _overall_of(asset, perceiver),
        "age": _num(_get(asset, "age"), 27.0) or 27.0,
        "position": _position_of(asset),
        "salary": _salary_of(asset),
        "years": _years_of(asset),
        "round": int(_clamp(_num(_get(asset, "round", "draft_round"), 0),
                            0, 7)),
        "year": int(_num(_get(asset, "year", "draft_year"))),
        "potential_grade": _grade_of(asset, perceiver),
        "retention_pct": _clamp01(_num(_get(
            asset, "retained_pct", "retention_pct", "salary_retained_pct"))),
        "original": asset,
    }


def _expected_salary(overall):
    return max(LEAGUE_MINIMUM, (overall - 56.0) * 250_000)  # RE-ANCHOR centre


def classify_asset(asset, team=None, personality=None, season=None):
    """Classify an offered asset for this team/GM: wanted/neutral/dump.

    Returns {classification, score (-1..1), multiplier, base_value,
    perceived_value, reasons}. Perceived value is what the asset counts
    for in this GM's ratio; a true cap dump can go negative (he must be
    paid to take it), softened by dump_tolerance (cap brokers).
    """
    ctx = normalize_team(team)
    pers = get_personality(personality)
    a = normalize_asset(asset, season=season or ctx["season"],
                        perceiver_team=ctx)
    c = ctx["contention"]
    reasons = []
    score = 0.0

    if a["kind"] == "pick":
        rnd = a["round"] or 3
        future_pull = 0.25 + 0.75 * pers.future_weight
        if rnd == 1:
            score += 0.45 * future_pull - 0.10 * pers.present_weight
            reasons.append("1st-round pick: premium future asset")
        elif rnd == 2:
            score += 0.30 * future_pull - 0.05
            reasons.append("2nd-round pick: real currency")
        elif rnd == 3:
            score += 0.12 * future_pull
        else:
            score += 0.05 * future_pull - 0.12 * pers.present_weight
            reasons.append(f"round-{rnd} pick: throw-in territory")
        if c >= 0.75 and rnd >= 3:
            score -= 0.10
            reasons.append("contender has little use for late picks")
        if c <= 0.35 and rnd <= 2:
            score += 0.15
            reasons.append("rebuilding club stockpiles early picks")
    elif a["kind"] == "retention":
        score += 0.20 + 0.30 * pers.cap_sensitivity * (0.4 + c)
        reasons.append("retained salary is pure cap relief")
    else:
        age, ovr, sal, yrs = a["age"], a["overall"], a["salary"], a["years"]
        # Positional need (needs list is weakest-first).
        pos = a["position"]
        if pos and pos in ctx["needs"]:
            idx = ctx["needs"].index(pos)
            bump = (0.35, 0.25, 0.15)[idx] if idx < 3 else 0.05
            score += bump
            reasons.append(f"fills a need at {pos}")
        elif pos and pos in ctx["surplus"]:
            score -= 0.25
            reasons.append(f"already deep at {pos}")
        # Age vs contention curve: ideal centre slides young->prime.
        ideal = 23.0 + 5.0 * c + 2.0 * pers.present_weight \
            - 2.0 * pers.future_weight
        score += _clamp((7.0 - abs(age - ideal)) / 7.0, -1.0, 1.0) * 0.28
        if age >= 33:
            penalty = (age - 32) * 0.09
            if yrs <= 1 and c >= 0.65:
                penalty *= 0.45        # expiring rental on a contender
                reasons.append("older, but an expiring rental fits a run")
            else:
                reasons.append(f"age {age:.0f}: decline/term risk")
            score -= penalty * (1.15 - 0.5 * pers.present_weight)
        if age <= 23 and a["potential_grade"] in ("A+", "A", "A-", "B+",
                                                 "B"):
            score += 0.22 * (0.4 + 0.6 * pers.future_weight)
            reasons.append(f"young with {a['potential_grade']} potential")
        # Quality (RE-ANCHOR 2026-12-24: 85/80/70 -> 81/76/66, rank-
        # preserving on the deflated curve).
        if ovr >= 81:
            score += 0.20
            reasons.append(f"{ovr:.0f} perceived OVR: difference-maker")
        elif ovr >= 76:
            score += 0.10
        elif 0 < ovr < 66 and age > 23:
            score -= 0.15
            reasons.append(f"{ovr:.0f} perceived OVR: replacement level")
        # Contract efficiency.
        if ovr > 0 and sal > 0:
            eff = sal / _expected_salary(ovr)
            if eff > 1.5:
                score -= 0.35
                reasons.append("paid well above his level: cap dump")
            elif eff > 1.25:
                score -= 0.20
                reasons.append("overpaid for his level")
            elif eff < 0.6 and ovr >= 68:
                score += 0.20
                reasons.append("bargain contract")
        # Term / control.
        if yrs >= 4 and age >= 30:
            score -= 0.25
            reasons.append(f"{yrs:.0f} years of term into his 30s")
        elif yrs >= 3 and age <= 26:
            score += 0.15
            reasons.append("cost-controlled prime years")
        if yrs <= 1 and age >= 28:
            if c >= 0.65:
                score += 0.10
                reasons.append("rental fits the window")
            elif c <= 0.35:
                score -= 0.12
                reasons.append("rental does a rebuilding club no good")
        # Cap fit.
        if ctx["cap_space"] is not None and sal > 0:
            if sal > ctx["cap_space"]:
                score -= 0.40
                reasons.append("does not fit under the cap as-is")
            elif ctx["cap_space"] < 6_000_000 and \
                    sal > 0.7 * ctx["cap_space"]:
                score -= 0.15
                reasons.append("eats most of the remaining cap room")
        # Personality tilt: future vs present.
        if a["kind"] == "prospect" or age <= 22:
            score += 0.18 * (pers.future_weight - 0.5)
        elif ovr >= 80 and 24 <= age <= 32:
            score += 0.18 * (pers.present_weight - 0.5)

    score = _clamp(score, -1.0, 1.0)
    if score >= 0.25:
        classification = "wanted"
    elif score <= -0.25:
        classification = "dump"
    else:
        classification = "neutral"
    if score >= 0:
        multiplier = 1.0 + 0.30 * score
    else:
        # Dumps discounted hard; a cap broker shrugs some of it off.
        multiplier = 1.0 + 0.80 * score * (1.0 - 0.45 * pers.dump_tolerance)
    perceived = a["value"] * multiplier
    if classification == "dump" and a["salary"] > 0:
        # Burden beyond the discount: excess cap hit he must swallow.
        excess_m = max(0.0, a["salary"] - _expected_salary(a["overall"])) \
            / 1_000_000.0
        burden = (abs(score) - 0.20) * excess_m * 55.0 \
            * (1.0 - 0.60 * pers.dump_tolerance) \
            * (0.6 + 0.6 * c) * pers.cap_sensitivity
        perceived -= burden
        if burden > 5:
            reasons.append(f"cap burden costs ~{burden:.0f} pts to absorb")
    return {"name": a["name"], "kind": a["kind"],
            "classification": classification, "score": round(score, 4),
            "multiplier": round(multiplier, 4),
            "base_value": round(a["value"], 1),
            "perceived_value": round(perceived, 1),
            "salary": a["salary"], "age": a["age"],
            "overall": a["overall"], "position": a["position"],
            "reasons": reasons, "asset": a}


# ---------------------------------------------------------------------------
# Cap-space value curve
# ---------------------------------------------------------------------------

def _cap_curve_params(ctx, pers):
    """(asymptote points, scale dollars) for V(space)=A*(1-exp(-space/S)).

    A contender's room is precious and saturates fast; a rebuilding club
    swimming in space values the next dollar far less. Cap brokers
    (low cap_sensitivity) price room cheaply because they have plenty.
    """
    c = ctx["contention"]
    asymptote = (300.0 + 520.0 * c) * pers.cap_sensitivity
    scale = (6_500_000.0 + 9_000_000.0 * (1.0 - c)) \
        * (2.0 - pers.cap_sensitivity)
    return asymptote, max(2_000_000.0, scale)


def cap_room_value(space, team=None, personality=None):
    """Total pick-points value of holding `space` dollars of cap room.

    Concave and monotonic: the first dollars (room to fit a real player)
    are worth far more than the 25th million. Negative space (over the
    cap) is penalised steeply and convexly -- being over is a crisis,
    not a linear inconvenience.
    """
    ctx = normalize_team(team)
    pers = get_personality(personality)
    s = _num(space)
    asymptote, scale = _cap_curve_params(ctx, pers)
    if s >= 0:
        return asymptote * (1.0 - math.exp(-s / scale))
    over_m = -s / 1_000_000.0
    return -(over_m * (120.0 + 90.0 * ctx["contention"])
             + over_m * over_m * 18.0) * pers.cap_sensitivity


def marginal_cap_value(space, team=None, personality=None):
    """Pick points per additional $1M of cap room at `space` (decreasing)."""
    ctx = normalize_team(team)
    pers = get_personality(personality)
    s = _num(space)
    asymptote, scale = _cap_curve_params(ctx, pers)
    if s >= 0:
        return asymptote / scale * 1_000_000.0 * math.exp(-s / scale)
    over_m = -s / 1_000_000.0
    return ((120.0 + 90.0 * ctx["contention"]) + 36.0 * over_m) \
        * pers.cap_sensitivity


def cap_relief_value(amount, team=None, personality=None, current_space=None):
    """Points value of gaining `amount` dollars of room from current space.

    This is the trade-relevant number: shedding a $5M contract is worth
    much more to a contender with $1M of room than to a rebuilder with
    $25M. Unknown current space assumes a fairly tight $4M.
    """
    ctx = normalize_team(team)
    pers = get_personality(personality)
    start = current_space
    if start is None:
        start = ctx["cap_space"] if ctx["cap_space"] is not None \
            else 4_000_000.0
    start = _num(start)
    return cap_room_value(start + _num(amount), ctx, pers) \
        - cap_room_value(start, ctx, pers)


# ---------------------------------------------------------------------------
# Retained-salary valuation
# ---------------------------------------------------------------------------

def retention_value(amount_per_year, years=1, receiver_team=None,
                    receiver_personality=None, retainer_team=None,
                    retainer_personality=None, discount=0.92):
    """Value a retained-salary slice from both chairs, in pick points.

    receiver_points: cap relief the acquiring club banks each year
        (marginal curve at its current space, discounted).
    retainer_cost:   room the retaining club gives up, plus a scarcity
        charge for burning one of its (typically 3) retention slots.
    fair_price:      where a deal should clear -- weighted toward the
        receiver when he is desperate (tight contender), toward the
        retainer when he is the one squeezed.
    All three rise monotonically in amount and years.
    """
    amount = max(0.0, _num(amount_per_year))
    yrs = _clamp(_num(years, 1.0), 0.0, 8.0)
    rctx = normalize_team(receiver_team)
    rpers = get_personality(receiver_personality)
    tctx = normalize_team(retainer_team)
    tpers = get_personality(retainer_personality)
    # Defaults when a side is unspecified: receiver fairly tight (that's
    # why he wants retention), retainer fairly flush (that's why he can).
    r_space = rctx["cap_space"] if rctx["cap_space"] is not None \
        else 3_000_000.0
    t_space = tctx["cap_space"] if tctx["cap_space"] is not None \
        else 14_000_000.0
    receiver_points = 0.0
    retainer_cost = 0.0
    whole = int(math.ceil(yrs)) if yrs > 0 else 0
    for i in range(whole):
        frac = min(1.0, yrs - i)
        if frac <= 0:
            break
        w = (discount ** i) * frac
        receiver_points += w * cap_relief_value(
            amount, rctx, rpers, current_space=r_space)
        retainer_cost += w * (-cap_relief_value(
            -amount, tctx, tpers, current_space=t_space)
            + 30.0 * (1.2 - 0.7 * tpers.retention_willingness))
    # Bargaining weight: desperate receiver pays closer to his full value.
    desperation = _clamp01(marginal_cap_value(r_space, rctx, rpers) / 140.0)
    fair = retainer_cost + (receiver_points - retainer_cost) \
        * (0.35 + 0.45 * desperation)
    fair = max(fair, 0.55 * retainer_cost)
    return {"amount_per_year": amount, "years": yrs,
            "receiver_points": round(receiver_points, 1),
            "retainer_cost": round(retainer_cost, 1),
            "fair_price": round(fair, 1),
            "receiver_marginal_per_m": round(
                marginal_cap_value(r_space, rctx, rpers), 1),
            "retainer_marginal_per_m": round(
                marginal_cap_value(t_space, tctx, tpers), 1)}


def retention_for_player(player, pct, receiver_team=None,
                         receiver_personality=None, retainer_team=None,
                         retainer_personality=None):
    """retention_value() for retaining `pct` (0..1) of a player's salary."""
    a = normalize_asset(player, perceiver_team=receiver_team)
    p = _clamp01(_num(pct) / 100.0 if _num(pct) > 1 else _num(pct))
    out = retention_value(a["salary"] * p, a["years"] or 1,
                          receiver_team, receiver_personality,
                          retainer_team, retainer_personality)
    out["pct"] = p
    out["player"] = a["name"]
    return out


# ---------------------------------------------------------------------------
# Grudges: memory of being fleeced
# ---------------------------------------------------------------------------

@dataclass
class GrudgeLedger:
    """Per-counterparty memory. Being fleeced raises future prices;
    fair/generous deals and time decay it away.

    Entries: {counterparty: [{season, amount, note}]}. The live grudge
    is the decayed sum, squashed to 0..1 by 1-exp(-raw) so repeat
    offences matter but saturate.
    """
    entries: dict = field(default_factory=dict)
    half_life: float = 2.0          # seasons
    goodwill: dict = field(default_factory=dict)

    def _key(self, counterparty):
        return str(counterparty or "unknown").strip() or "unknown"

    def record_fleecing(self, counterparty, severity=0.5, season=2026,
                        note=""):
        """severity 0..1 (1 = franchise-altering robbery)."""
        sev = _clamp01(severity)
        if sev <= 0:
            return 0.0
        key = self._key(counterparty)
        amount = 0.25 + 1.15 * sev
        self.entries.setdefault(key, []).append(
            {"season": _num(season, 2026), "amount": amount,
             "note": str(note or "")})
        return self.grudge(counterparty, season)

    def record_trade(self, counterparty, ratio_received, season=2026,
                     note=""):
        """Log a completed deal from this GM's chair.

        ratio_received = perceived get / perceived give. Below 0.85 he
        was fleeced (grudge grows with the shortfall); above 1.10 the
        other GM did him a favour (goodwill, which eats grudges).
        Returns the resulting grudge level.
        """
        ratio = _num(ratio_received, 1.0)
        key = self._key(counterparty)
        if ratio < 0.85:
            severity = _clamp01((0.85 - ratio) / 0.55)
            return self.record_fleecing(counterparty, severity, season,
                                        note or f"ratio {ratio:.2f}")
        if ratio > 1.10:
            gain = min(0.6, (ratio - 1.10) * 1.2)
            self.goodwill[key] = _clamp01(
                _num(self.goodwill.get(key)) + gain)
            # Goodwill directly forgives the oldest grudges.
            forgive = gain * 1.5
            for e in self.entries.get(key, []):
                take = min(e["amount"], forgive)
                e["amount"] -= take
                forgive -= take
                if forgive <= 0:
                    break
        return self.grudge(counterparty, season)

    def grudge_raw(self, counterparty, season=2026):
        key = self._key(counterparty)
        hl = max(0.25, _num(self.half_life, 2.0))
        total = 0.0
        for e in self.entries.get(key, []):
            age = max(0.0, _num(season, 2026) - _num(e.get("season"), 2026))
            total += _num(e.get("amount")) * (0.5 ** (age / hl))
        return total

    def grudge(self, counterparty, season=2026):
        """Live grudge 0..1 at `season` (decays with time)."""
        return 1.0 - math.exp(-self.grudge_raw(counterparty, season))

    def threshold_bump(self, counterparty, season=2026, sensitivity=1.0):
        """How much this grudge raises the accept ratio (0..~0.30)."""
        return 0.30 * _num(sensitivity, 1.0) * self.grudge(counterparty,
                                                           season)

    def prune(self, season=2026, floor=0.01):
        """Drop entries decayed to nothing (keeps saves small)."""
        for key in list(self.entries):
            kept = [e for e in self.entries[key]
                    if _num(e.get("amount")) * (0.5 ** (
                        max(0.0, _num(season, 2026)
                            - _num(e.get("season"), 2026))
                        / max(0.25, _num(self.half_life, 2.0)))) >= floor]
            if kept:
                self.entries[key] = kept
            else:
                del self.entries[key]
        return self

    def to_dict(self):
        return {"entries": {k: [dict(e) for e in v]
                            for k, v in self.entries.items()},
                "half_life": self.half_life,
                "goodwill": dict(self.goodwill)}

    @classmethod
    def from_dict(cls, d):
        if not isinstance(d, dict):
            return cls()
        entries = {}
        raw = d.get("entries") if isinstance(d.get("entries"), dict) else {}
        for k, v in raw.items():
            if isinstance(v, (list, tuple)):
                entries[str(k)] = [
                    {"season": _num(_get(e, "season"), 2026),
                     "amount": _num(_get(e, "amount")),
                     "note": str(_get(e, "note", default="") or "")}
                    for e in v]
        goodwill = {str(k): _clamp01(v) for k, v in
                    (d.get("goodwill") or {}).items()} \
            if isinstance(d.get("goodwill"), dict) else {}
        return cls(entries=entries,
                   half_life=_num(d.get("half_life"), 2.0) or 2.0,
                   goodwill=goodwill)


# ---------------------------------------------------------------------------
# Counter-offer generation
# ---------------------------------------------------------------------------

def _pick_round_for_value(points):
    """Smallest (latest) round whose mid value covers `points`."""
    for rnd in (7, 6, 5, 4, 3, 2, 1):
        if PICK_ROUND_VALUE[rnd] >= points:
            return rnd
    return 1


def make_counter(gap_points, give=None, get=None, team=None,
                 personality=None, season=None, max_asks=3,
                 perceiver_team=None):
    """Build a structured counter that closes `gap_points` of value.

    Ask menu (ranked by the personality's counter_pref):
      pick_upgrade  bump a pick already in the offer up a round
      add_pick      add a pick sized to the gap
      prospect      add a prospect of a tier sized to the gap
      retention     retain 25%/50% on an expensive incoming player
      drop_dump     take the cap dump out of the offer
      reduce_give   pull the smallest piece back from our side
    Asks are stacked (max `max_asks`) until their estimated value covers
    gap * (1 + 0.35*stubbornness) -- hoarders ask for the moon, panic
    GMs ask for a token. Deterministic: no RNG involved.
    """
    ctx = normalize_team(team)
    pers = get_personality(personality)
    season = int(_num(season, ctx["season"])) or ctx["season"]
    gap = max(0.0, _num(gap_points))
    perceiver = perceiver_team if perceiver_team is not None else ctx
    give = [normalize_asset(a, season=season, perceiver_team=perceiver)
            for a in (give or [])]
    get = [normalize_asset(a, season=season, perceiver_team=perceiver)
           for a in (get or [])]
    classified_get = [classify_asset(a, ctx, pers, season=season)
                      for a in get]
    target = gap * (1.0 + 0.35 * pers.stubbornness)
    menu = {}

    picks_in = [a for a in get if a["kind"] == "pick" and a["round"] > 1]
    if picks_in:
        best = min(picks_in, key=lambda a: a["round"])
        delta = PICK_ROUND_VALUE[best["round"] - 1] \
            - PICK_ROUND_VALUE[best["round"]]
        menu["pick_upgrade"] = {
            "type": "pick_upgrade",
            "detail": f"upgrade the round-{best['round']} pick to a "
                      f"round-{best['round'] - 1}",
            "from_round": best["round"], "to_round": best["round"] - 1,
            "est_value": round(delta * (0.8 + 0.4 * pers.future_weight), 1)}
    rnd = _pick_round_for_value(max(30.0, target))
    menu["add_pick"] = {
        "type": "add_pick",
        "detail": f"add a {season + 1} round-{rnd} pick",
        "round": rnd, "year": season + 1,
        "est_value": round(PICK_ROUND_VALUE[rnd]
                           * (0.8 + 0.4 * pers.future_weight), 1)}
    if target >= 650:
        tier, val = "A", 750
    elif target >= 380:
        tier, val = "B+", 500
    elif target >= 200:
        tier, val = "B", 320
    elif target >= 110:
        tier, val = "C+", 180
    else:
        tier, val = "C", 100
    menu["prospect"] = {
        "type": "prospect",
        "detail": f"add a {tier}-potential prospect",
        "tier": tier,
        "est_value": round(val * (0.7 + 0.6 * pers.future_weight), 1)}
    dump_names = {c["name"] for c in classified_get
                  if c["classification"] == "dump"}
    pricey = [a for a in get if a["kind"] in ("player", "prospect")
              and a["salary"] >= 2_500_000 and a["name"] not in dump_names]
    if pricey and pers.retention_willingness >= 0.2:
        target_player = max(pricey, key=lambda a: a["salary"])
        pct = 0.5 if target >= 220 else 0.25
        rv = retention_value(target_player["salary"] * pct,
                             target_player["years"] or 1, ctx, pers)
        menu["retention"] = {
            "type": "retention",
            "detail": f"retain {int(pct * 100)}% on {target_player['name']}",
            "player": target_player["name"], "pct": pct,
            "amount_per_year": target_player["salary"] * pct,
            "est_value": rv["receiver_points"]}
    dumps = [c for c in classified_get if c["classification"] == "dump"]
    if dumps:
        worst = min(dumps, key=lambda c: c["perceived_value"])
        menu["drop_dump"] = {
            "type": "drop_dump",
            "detail": f"take {worst['name']} out of the deal",
            "player": worst["name"],
            "est_value": round(max(40.0, -worst["perceived_value"]
                                   + 0.35 * worst["base_value"]), 1)}
    if len(give) >= 2:
        smallest = min(give, key=lambda a: a["value"])
        menu["reduce_give"] = {
            "type": "reduce_give",
            "detail": f"pull {smallest['name']} back from our side",
            "player": smallest["name"],
            "est_value": round(smallest["value"], 1)}

    pref_order = list(pers.counter_pref)
    if dumps and pers.dump_tolerance < 0.35 and "drop_dump" in pref_order:
        # A dump-averse GM's first words are "take that contract out".
        pref_order.remove("drop_dump")
        pref_order.insert(0, "drop_dump")
    asks, covered = [], 0.0
    for pref in pref_order:
        if covered >= target or len(asks) >= max(1, int(max_asks)):
            break
        ask = menu.get(pref)
        if ask is None:
            continue
        # Don't demand a sledgehammer for a small gap when a smaller
        # preferred-later ask would do -- unless it's his first choice.
        if asks and ask["est_value"] > 2.2 * max(1.0, target - covered):
            continue
        asks.append(ask)
        covered += ask["est_value"]
    if not asks and menu:      # gap already ~0: token ask
        first = next((menu[p] for p in pref_order if p in menu),
                     next(iter(menu.values())))
        asks, covered = [first], first["est_value"]
    return {"asks": asks, "total_ask_value": round(covered, 1),
            "gap_points": round(gap, 1), "target_points": round(target, 1),
            "message": "; ".join(a["detail"] for a in asks)}


# ---------------------------------------------------------------------------
# The brain
# ---------------------------------------------------------------------------

class TradeBrain:
    """One GM's trade evaluator. Stateful only in its grudge ledger."""

    def __init__(self, personality=None, team=None, seed=0, grudges=None):
        self.personality = get_personality(personality)
        self.team = normalize_team(team)
        self.seed = int(_num(seed, 0))
        if isinstance(grudges, GrudgeLedger):
            self.grudges = grudges
        elif isinstance(grudges, dict):
            self.grudges = GrudgeLedger.from_dict(grudges)
        else:
            self.grudges = GrudgeLedger(
                half_life=self.personality.grudge_half_life)

    # -- thresholds -----------------------------------------------------
    def thresholds(self, give=None, get=None, counterparty=None,
                   season=None, classified_get=None):
        """Accept/counter ratio bands for this offer, with the workings."""
        pers, ctx = self.personality, self.team
        season = int(_num(season, ctx["season"])) or ctx["season"]
        accept = pers.accept_ratio
        notes = [f"{pers.label} base accept ratio {accept:.2f}"]
        c = ctx["contention"]
        get_assets = [normalize_asset(a, season=season,
                                      perceiver_team=ctx)
                      for a in (get or [])]
        give_assets = [normalize_asset(a, season=season,
                                       perceiver_team=ctx)
                       for a in (give or [])]
        if classified_get is None:
            classified_get = [classify_asset(a, ctx, pers, season=season)
                              for a in get_assets]
        wanted_now = any(cl["classification"] == "wanted"
                         and cl["kind"] == "player" and cl["age"] >= 23
                         for cl in classified_get)
        future_heavy = bool(get_assets) and sum(
            1 for a in get_assets
            if a["kind"] == "pick" or a["age"] <= 22) \
            >= max(1, len(get_assets) // 2)
        rental_heavy = bool(get_assets) and all(
            a["kind"] != "pick" and a["age"] >= 28
            for a in get_assets if a["kind"] == "player") \
            and any(a["kind"] == "player" for a in get_assets)
        if c >= 0.70 and wanted_now:
            accept -= 0.04
            notes.append("contender paying up for a wanted piece (-0.04)")
        if c <= 0.35 and rental_heavy:
            accept += 0.06
            notes.append("rebuilder won't pay for rentals (+0.06)")
        if c <= 0.35 and future_heavy:
            accept -= 0.03
            notes.append("future-heavy return fits the rebuild (-0.03)")
        # RE-ANCHOR 2026-12-24: star line 88 -> 84 (Elite tier floor).
        # a["overall"] is this club's belief read (pass 4), not truth.
        star_give = any(a["overall"] >= 84 or a["value"] >= 1400
                        for a in give_assets)
        if star_give and pers.star_premium:
            accept += pers.star_premium
            notes.append(f"star leaving town (+{pers.star_premium:.2f})")
        bump = self.grudges.threshold_bump(
            counterparty, season, pers.grudge_sensitivity) \
            if counterparty else 0.0
        if bump > 0.005:
            accept += bump
            notes.append(f"grudge against {counterparty} (+{bump:.2f})")
        # Seeded jitter: same GM doesn't price every call identically,
        # but the same seed + same offer always lands the same way.
        names = ",".join(sorted(a["name"] for a in give_assets + get_assets))
        jitter = (_stable_unit(self.seed, counterparty, names) - 0.5) * 0.03
        accept += jitter
        counter_floor = accept - pers.counter_width
        return {"accept": round(accept, 4),
                "counter_floor": round(counter_floor, 4),
                "grudge_bump": round(bump, 4),
                "jitter": round(jitter, 4), "notes": notes}

    # -- evaluation -----------------------------------------------------
    def evaluate(self, give=None, get=None, counterparty=None,
                 season=None, offer=None):
        """Judge an offer from this GM's chair. Never raises.

        give/get: lists of assets (dicts or objects). Or pass
        offer={"give": [...], "get": [...], "counterparty": ..., ...}.
        Decision: ratio >= accept -> accept; >= counter_floor ->
        counter (with a structured counter-offer); else reject.
        """
        try:
            return self._evaluate(give, get, counterparty, season, offer)
        except Exception as exc:            # contract: never raise
            return {"decision": "reject", "ratio": 0.0,
                    "reasons": [f"could not evaluate offer ({exc!r})"],
                    "counter": None, "give": [], "get": [],
                    "thresholds": {"accept": 1.0, "counter_floor": 0.85}}

    def _evaluate(self, give, get, counterparty, season, offer):
        if offer is not None:
            give = give if give is not None else _get(
                offer, "give", "giving", "send", "outgoing", default=[])
            get = get if get is not None else _get(
                offer, "get", "getting", "receive", "incoming", default=[])
            counterparty = counterparty or _get(
                offer, "counterparty", "from_team", "partner", "team")
            season = season if season is not None else _get(offer, "season")
        ctx, pers = self.team, self.personality
        season = int(_num(season, ctx["season"])) or ctx["season"]
        give_assets = [normalize_asset(a, season=season,
                                       perceiver_team=ctx)
                       for a in (give or [])]
        get_assets = [normalize_asset(a, season=season,
                                      perceiver_team=ctx)
                      for a in (get or [])]
        give_cls = [classify_asset(a, ctx, pers, season=season)
                    for a in give_assets]
        get_cls = [classify_asset(a, ctx, pers, season=season)
                   for a in get_assets]
        # What we give up costs its perceived value to us (a wanted core
        # piece hurts more than his sticker; dumping our own bad contract
        # is a relief, hence the floor near zero rather than negative).
        give_value = sum(max(0.15 * cl["base_value"], cl["perceived_value"])
                         for cl in give_cls)
        get_value = sum(cl["perceived_value"] for cl in get_cls)
        # Cap impact: net salary in eats room (valued on the curve),
        # net salary out buys room. Only when we know the room.
        salary_in = sum(a["salary"] * (1.0 - a["retention_pct"])
                        for a in get_assets if a["kind"] != "pick")
        salary_out = sum(a["salary"] * (1.0 - a["retention_pct"])
                         for a in give_assets if a["kind"] != "pick")
        net_salary = salary_in - salary_out
        cap_delta_points = 0.0
        cap_legal = True
        if ctx["cap_space"] is not None:
            cap_delta_points = cap_relief_value(-net_salary, ctx, pers)
            cap_legal = (ctx["cap_space"] - net_salary) >= -1
        get_value_total = get_value + cap_delta_points
        ratio = (get_value_total / give_value) if give_value > 0 else \
            (9.99 if get_value_total > 0 else 0.0)
        th = self.thresholds(give_assets, get_assets, counterparty,
                             season, classified_get=get_cls)
        reasons = list(th["notes"])
        for cl in get_cls:
            if cl["classification"] != "neutral":
                reasons.append(f"{cl['name']}: {cl['classification']} "
                               f"({cl['perceived_value']:.0f} pts perceived"
                               f" vs {cl['base_value']:.0f} sticker)")
        if abs(cap_delta_points) >= 20:
            reasons.append(
                f"cap impact {net_salary:+,.0f} salary = "
                f"{cap_delta_points:+.0f} pts of room value")
        if not cap_legal:
            reasons.append("does not fit under the cap as structured")
        counter = None
        if not get_assets and not give_assets:
            decision = "reject"
            reasons.append("empty offer")
        elif ratio >= th["accept"] and cap_legal:
            decision = "accept"
            reasons.append(f"ratio {ratio:.2f} clears accept "
                           f"{th['accept']:.2f}")
        elif ratio >= th["counter_floor"] or not cap_legal:
            decision = "counter"
            gap = max(0.0, th["accept"] * give_value - get_value_total)
            if not cap_legal:
                gap = max(gap, 120.0)
            counter = make_counter(gap, give_assets, get_assets, ctx, pers,
                                   season=season)
            reasons.append(f"ratio {ratio:.2f} is in the counter band "
                           f"[{th['counter_floor']:.2f}, {th['accept']:.2f})"
                           f"; short ~{gap:.0f} pts")
        else:
            decision = "reject"
            reasons.append(f"ratio {ratio:.2f} below counter floor "
                           f"{th['counter_floor']:.2f}: not close")
        strip = lambda cls: [{k: v for k, v in cl.items() if k != "asset"}
                             for cl in cls]
        return {
            "decision": decision,
            "ratio": round(ratio, 4),
            "give_value": round(give_value, 1),
            "get_value": round(get_value, 1),
            "cap_delta_points": round(cap_delta_points, 1),
            "get_value_total": round(get_value_total, 1),
            "net_salary": net_salary,
            "cap_legal": cap_legal,
            "thresholds": th,
            "give": strip(give_cls),
            "get": strip(get_cls),
            "counter": counter,
            "counterparty": counterparty,
            "grudge": round(self.grudges.grudge(counterparty, season), 4)
                      if counterparty else 0.0,
            "personality": pers.name,
            "contention": round(ctx["contention"], 4),
            "band": ctx["band"],
            "reasons": reasons,
        }

    # -- memory / persistence -------------------------------------------
    def record_trade(self, counterparty, ratio_received, season=None,
                     note=""):
        season = int(_num(season, self.team["season"])) \
            or self.team["season"]
        return self.grudges.record_trade(counterparty, ratio_received,
                                         season, note)

    def record_fleecing(self, counterparty, severity=0.5, season=None,
                        note=""):
        season = int(_num(season, self.team["season"])) \
            or self.team["season"]
        return self.grudges.record_fleecing(counterparty, severity,
                                            season, note)

    def classify(self, asset, season=None):
        return classify_asset(asset, self.team, self.personality,
                              season=season)

    def counter_for(self, verdict_or_gap, give=None, get=None, season=None):
        gap = _num(_get(verdict_or_gap, "gap_points")) \
            if not isinstance(verdict_or_gap, (int, float)) \
            else _num(verdict_or_gap)
        if isinstance(verdict_or_gap, dict) and \
                isinstance(verdict_or_gap.get("counter"), dict):
            return verdict_or_gap["counter"]
        return make_counter(gap, give, get, self.team, self.personality,
                            season=season)

    def to_dict(self):
        team = {k: v for k, v in self.team.items()
                if not k.startswith("_")}
        return {"personality": self.personality.to_dict(), "team": team,
                "seed": self.seed, "grudges": self.grudges.to_dict()}

    @classmethod
    def from_dict(cls, d):
        if not isinstance(d, dict):
            return cls()
        team = d.get("team") if isinstance(d.get("team"), dict) else None
        if team is not None:
            # Rebuild a raw team the normalizer understands.
            team = {"name": team.get("name"),
                    "contention": team.get("contention"),
                    "cap_space": team.get("cap_space"),
                    "salary_cap": team.get("cap_ceiling"),
                    "needs": team.get("needs"), "surplus": team.get("surplus"),
                    "avg_age": team.get("avg_age"),
                    "season": team.get("season")}
        return cls(personality=d.get("personality"), team=team,
                   seed=d.get("seed", 0), grudges=d.get("grudges"))


def evaluate_offer(give=None, get=None, team=None, personality=None,
                   counterparty=None, season=None, seed=0, grudges=None):
    """One-shot convenience wrapper around TradeBrain.evaluate."""
    return TradeBrain(personality, team, seed=seed,
                      grudges=grudges).evaluate(give, get, counterparty,
                                                season)
