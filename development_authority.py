# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Single development authority (Item 9).

Before this module, attribute growth had many independent writers, each
with its own ceiling (or none) and no shared accounting:

  * monthly engine (player_development_system) -- 1/12 texture, capped
  * pipeline weekly texture (pipeline_live) -- capped by potential_info
  * star nudge (star_development) -- +3 attrs/month, NO ceiling
  * practice sessions (enhanced_practice_system) -- fractional, NO
    ceiling, repeatable same-day (spam = growth)
  * weekly skills practice (dressing_room) -- +0.4, NO ceiling
  * season-goal reward (season_goals) -- +4 x2 attrs, NO ceiling
  * training programs (apply_training_effects) -- capped, unwired
  * EOS yearly curve (Player.age_one_year) -- the main engine

A young star on a practice-spamming club stacked all of them on top of
the yearly curve: the same season was paid three or four times and the
potential ceiling was advisory. This module is now the ONE gate every
in-season writer passes through, and the yearly curve settles against
the same ledger:

  * Ceiling: no positive delta may push an attribute above the player's
    potential cap (+ATTR_CAP_TOLERANCE for signature-attribute shape),
    and no positive delta lands at all once overall is at/above cap+1.
    Emergency fillers never develop (existing rule, enforced here too).
  * In-season texture budget: all in-season sources collectively may
    add at most texture_budget(age) positive attribute points per
    season. Sources compete for the same points -- practice choice and
    star form decide WHERE points land, not how many exist.
  * EOS settlement: age_one_year's rolled points are reduced by the
    in-season points already granted beyond EXPECTED_TEXTURE, so the
    season total is the yearly curve + normal texture regardless of
    how the texture was earned. Decline settles the same way.
  * Ledger: player.dev_ledger {season_age, pos, neg, by_source} for the
    live season; archived to player.dev_ledger_history at EOS settle
    (development screen renders both). Plain dicts, save-safe.

The yearly curve itself (gap closure, variance, grade/arc/env) is
unchanged -- this module only stops it being paid twice.
"""
from __future__ import annotations

from typing import Any, Dict

# Signature attributes may sit a little above the overall cap (a sniper's
# shot is not his overall); beyond this the ceiling is hard.
ATTR_CAP_TOLERANCE = 3
# Normal in-season texture the yearly curve was tuned alongside
# (monthly engine expectation ~2-4 pts/season). Points up to this are
# free; beyond it they come out of the EOS settlement.
EXPECTED_TEXTURE = 4.0

# Sources that draw on the in-season texture budget. "eos" settles
# against it instead of drawing.
TEXTURE_SOURCES = ("monthly", "pipeline", "star", "practice",
                   "weekly_skills", "season_goal", "training")


def texture_budget(age: Any) -> float:
    """Max positive in-season attribute points per season, by age."""
    try:
        a = int(age or 25)
    except (TypeError, ValueError):
        a = 25
    if a <= 20:
        return 14.0
    if a <= 23:
        return 12.0
    if a <= 27:
        return 8.0
    if a <= 31:
        return 5.0
    return 2.0


def _ledger(player: Any) -> Dict[str, Any]:
    led = getattr(player, "dev_ledger", None)
    age = getattr(player, "age", None)
    if not isinstance(led, dict) or led.get("season_age") != age:
        # A ledger from a previous age is stale (EOS settle normally
        # archives it; headless paths that only call age_one_year get a
        # fresh one here). Archive before replacing so history survives.
        if isinstance(led, dict) and (led.get("pos") or led.get("neg")):
            _archive(player, led)
        led = {"season_age": age, "pos": 0.0, "neg": 0.0,
               "by_source": {}}
        try:
            player.dev_ledger = led
        except Exception:
            pass
    return led


def _archive(player: Any, led: Dict[str, Any]) -> None:
    try:
        hist = getattr(player, "dev_ledger_history", None)
        if not isinstance(hist, list):
            hist = []
            player.dev_ledger_history = hist
        hist.append({"season_age": led.get("season_age"),
                     "pos": round(float(led.get("pos", 0) or 0), 2),
                     "neg": round(float(led.get("neg", 0) or 0), 2),
                     "by_source": dict(led.get("by_source") or {})})
        del hist[:-12]
    except Exception:
        pass


def ceiling(player: Any) -> float:
    """The one potential ceiling (band-aware via _potential_cap)."""
    try:
        return float(player._potential_cap())
    except Exception:
        pass
    try:
        return float(getattr(player, "potential", 76) or 76)
    except Exception:
        return 76.0


def overall(player: Any) -> float:
    try:
        return float(player.overall_rating())
    except Exception:
        return 0.0


def grant(player: Any, attr: str, delta: float, source: str) -> float:
    """Apply one attribute delta through the authority.

    Returns the delta actually applied (0.0 when refused/throttled).
    Positive deltas obey the ceiling + texture budget; negative deltas
    always land (decline is not rationed in-season) but are ledgered so
    EOS decline settles against them.
    """
    try:
        delta = float(delta or 0)
    except (TypeError, ValueError):
        return 0.0
    if delta == 0 or player is None or not hasattr(player, attr):
        return 0.0
    if bool(getattr(player, "emergency_filler", False)):
        return 0.0
    try:
        cur = float(getattr(player, attr) or 0)
    except Exception:
        return 0.0
    led = _ledger(player)
    if delta > 0:
        cap = ceiling(player)
        if overall(player) >= cap + 1:
            return 0.0
        room_attr = (cap + ATTR_CAP_TOLERANCE) - cur
        if room_attr <= 0:
            return 0.0
        budget_left = texture_budget(getattr(player, "age", 25)) \
            - float(led.get("pos", 0) or 0)
        if budget_left <= 0:
            return 0.0
        delta = min(delta, room_attr, budget_left, 100.0 - cur)
        if delta <= 0:
            return 0.0
    else:
        delta = max(delta, 1.0 - cur)
        if delta == 0:
            return 0.0
    new = cur + delta
    # Preserve int attributes as ints when the delta is whole.
    try:
        if isinstance(getattr(player, attr), int) \
                and float(delta).is_integer():
            setattr(player, attr, int(round(new)))
        else:
            setattr(player, attr, new)
    except Exception:
        return 0.0
    key = "pos" if delta > 0 else "neg"
    led[key] = float(led.get(key, 0) or 0) + abs(delta)
    by = led.setdefault("by_source", {})
    by[source] = round(float(by.get(source, 0) or 0) + delta, 3)
    return int(delta) if float(delta).is_integer() else delta


def grant_many(player: Any, deltas: Dict[str, float],
               source: str) -> Dict[str, float]:
    """Grant a {attr: delta} map; returns what actually landed."""
    out: Dict[str, float] = {}
    for attr, d in (deltas or {}).items():
        applied = grant(player, attr, d, source)
        if applied:
            out[attr] = applied
    return out


# Training decides which skills the yearly curve favours, never how much it
# gives. A full season's work (about 60 standard sessions) on a drill's main
# skill makes that skill three times as likely to be the one that grows, and a
# third as likely to be the one that slips once he is declining.
FULL_SEASON_WORK = 60.0
WORK_PULL = 2.0


def log_work(player: Any, skills: Dict[str, float], amount: float) -> None:
    """Note one training session's work, whether or not points landed."""
    work = _ledger(player).setdefault("work", {})
    for attr, weight in skills.items():
        if getattr(player, attr, None) is not None:
            work[attr] = round(float(work.get(attr, 0) or 0)
                               + weight * amount, 3)


def focus_weights(work: Any, growing: bool = True) -> Dict[str, float]:
    """{skill: how likely it is to be picked, next to 1.0 for the rest}."""
    out = {}
    for attr, done in (work or {}).items():
        pull = 1.0 + WORK_PULL * min(1.0, float(done) / FULL_SEASON_WORK)
        out[attr] = pull if growing else 1.0 / pull
    return out


def room_to_grow(player: Any) -> tuple:
    """(can training add points now, one sentence saying why or why not)."""
    if bool(getattr(player, "emergency_filler", False)):
        return False, "Emergency call-up: he does not develop."
    if overall(player) >= ceiling(player) + 1:
        if int(getattr(player, "age", 25) or 25) >= 28:
            return False, ("At his ceiling: no gains, but the skills he "
                           "trains hold up better as he ages.")
        return False, "At his ceiling: training won't raise him further."
    led = getattr(player, "dev_ledger", None)
    used = (float(led.get("pos", 0) or 0) if isinstance(led, dict)
            and led.get("season_age") == getattr(player, "age", None) else 0.0)
    budget = texture_budget(getattr(player, "age", 25))
    if used >= budget:
        return False, ("This season's training gains are used up. More work "
                       "still steers which skills grow in the summer.")
    return True, f"{budget - used:.1f} training points left this season."


def eos_settlement(player: Any) -> Dict[str, float]:
    """Points the EOS yearly curve must give back for texture already
    granted this season, then archive + clear the ledger.

    Called by Player.age_one_year BEFORE it rolls its own points (age
    has already incremented there, so read the ledger raw rather than
    through _ledger's age check).
    """
    led = getattr(player, "dev_ledger", None)
    pos = neg = 0.0
    work: Dict[str, float] = {}
    if isinstance(led, dict):
        work = dict(led.get("work") or {})
        pos = float(led.get("pos", 0) or 0)
        neg = float(led.get("neg", 0) or 0)
        if pos or neg:
            _archive(player, led)
    try:
        player.dev_ledger = {"season_age": getattr(player, "age", None),
                             "pos": 0.0, "neg": 0.0, "by_source": {}}
    except Exception:
        pass
    return {
        "pos_offset": max(0.0, pos - EXPECTED_TEXTURE),
        "neg_offset": max(0.0, neg - EXPECTED_TEXTURE),
        "texture_pos": pos,
        "texture_neg": neg,
        "work": work,
    }


def ledger_summary(player: Any) -> Dict[str, Any]:
    """Display-ready ledger state for the development screen."""
    led = getattr(player, "dev_ledger", None)
    if not isinstance(led, dict):
        led = {"season_age": getattr(player, "age", None), "pos": 0.0,
               "neg": 0.0, "by_source": {}}
    hist = getattr(player, "dev_ledger_history", None) or []
    return {
        "season_age": led.get("season_age"),
        "pos": round(float(led.get("pos", 0) or 0), 1),
        "neg": round(float(led.get("neg", 0) or 0), 1),
        "budget": texture_budget(getattr(player, "age", 25)),
        "ceiling": ceiling(player),
        "overall": overall(player),
        "by_source": dict(led.get("by_source") or {}),
        "history": list(hist)[-5:],
    }
