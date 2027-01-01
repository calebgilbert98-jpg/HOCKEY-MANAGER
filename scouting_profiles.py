# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Scouting profiles for Puck Dynasty: pre-built and custom player archetypes.

Pure logic, no GUI. Powers the Scouting Department window's profile filtering.

A profile is a named set of attribute minimums (e.g. Enforcer: strength 40,
aggressiveness 40). Applying a profile filters the player pool to skaters who
meet every minimum and sorts them by match score.

Fog of war: displayed ratings are the perceiving team's scout belief
(JPA-scaled shrinkage/bias/noise, narrowed by report viewings, exact only
for own players or fog-off) -- see belief_overall.
"""

from __future__ import annotations

import functools
import json
import logging
import os
import random
import sys
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple

_logger = logging.getLogger(__name__)

_MODULE_PROFILES = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "scouting_profiles.json")


def _profiles_path():
    """In the built game, next to the saves: an update replaces the
    program folder."""
    if getattr(sys, "frozen", False) or os.environ.get("PD_USER_DATA"):
        import user_paths
        return os.path.join(user_paths.user_data_dir(),
                            "scouting_profiles.json")
    return _MODULE_PROFILES

# ---------------------------------------------------------------------------
# Attribute catalog
# ---------------------------------------------------------------------------
# (key, label) pairs offered in the profile builder. 'toughness' is a
# composite (strength/durability/aggressiveness) since players don't carry a
# raw toughness field.

SKATER_ATTRIBUTES: List[Tuple[str, str]] = [
    ("skating", "Skating"),
    ("speed", "Speed"),
    ("shooting", "Shooting"),
    ("shooting_accuracy", "Shooting Accuracy"),
    ("passing", "Passing"),
    ("checking", "Checking"),
    ("strength", "Strength"),
    ("toughness", "Toughness"),
    ("aggressiveness", "Aggressiveness"),
    ("durability", "Durability"),
    ("balance", "Balance"),
    ("stamina", "Stamina"),
    ("hockey_iq", "Hockey IQ"),
    ("determination", "Determination"),
    ("discipline", "Discipline"),
    ("offensive_awareness", "Offensive Awareness"),
    ("defensive_awareness", "Defensive Awareness"),
    ("vision", "Vision"),
    ("shot_blocking", "Shot Blocking"),
    ("forechecking", "Forechecking"),
    ("puck_protection", "Puck Protection"),
]

GOALIE_ATTRIBUTES: List[Tuple[str, str]] = [
    ("goaltending", "Goaltending"),
    ("reflexes", "Reflexes"),
    ("positioning", "Positioning"),
    ("rebound_control", "Rebound Control"),
    ("puck_handling", "Puck Handling"),
    ("composure", "Composure"),
]

ALL_ATTRIBUTES: Dict[str, str] = dict(SKATER_ATTRIBUTES + GOALIE_ATTRIBUTES)

# Typical ranges (sampled from generation): core attributes run ~25-50 with a
# median near 36; awareness attributes run ~8-26 with a median near 14.
AWARENESS_KEYS = {"offensive_awareness", "defensive_awareness"}


def attribute_value(player, key: str) -> float:
    """Resolve an attribute key to a numeric value for a player."""
    try:
        if key == "toughness":
            parts = [getattr(player, k, 0) or 0
                     for k in ("strength", "durability", "aggressiveness")]
            return sum(parts) / len(parts)
        return float(getattr(player, key, 0) or 0)
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------------------
# Fog-of-war master switch + scout-belief model
# ---------------------------------------------------------------------------
# Set by the new-game setup wizard (see new_game_setup.py). When False, all
# scouting displays show true ratings (no fog). None/True = default behavior.
FOG_OF_WAR_OVERRIDE = None

# Displayed ratings are a SCOUT BELIEF, not truth plus a token wiggle.
# The old fog (true overall x U(0.94,1.06), exact once a report existed)
# ranked sealed true value at r=.954 regardless of scout quality -- a
# cheat sheet. Belief model, per perceiving team's head scout:
#   belief = MU + k(JPA,viewings) * (true - MU) + scout_bias + z * sigma
# Bad scouts shrink hard toward the league mean, carry a persistent
# optimistic/pessimistic bias, and read with wide noise; elite scouts
# barely shrink and read tight. A filed report (viewings) narrows the
# read but NEVER makes another club's player exact. Own-organization
# players stay exact (daily knowledge), as does fog-of-war-off.
# z and bias are seeded-stable: re-opening a card never re-rolls, and
# extra viewings converge the same read instead of flickering.
_BELIEF_MU = 75.0
# Prompt-pack lane C (2026-12-27): the prior centre is conditioned on
# card-visible fields only -- age and free-agent status (team_name).
# A single MU=75 centre biased every non-prime pool upward at JPA13
# (qa_beta17_laneC census, seed 20261224: draft prospects +6.16,
# young<=20 +6.06, free agents +4.47, NHL roster +1.37 of which ~1.4
# was that scout's own bias). Anchors are the generated pools' true
# means by age/status (qa_promptpack_laneC/probe_pools.py, seeds
# 20261224/9999): on-club = roster+AHL+org prospects, FA = unsigned
# pool incl. draft prospects. Prime-age on-club stays 75, so NHL
# roster reads are unchanged; young/FA reads shrink toward their own
# pool instead of toward a prime NHL regular. The market-consensus
# pricing eye passes prior_mu=75 explicitly (salary_cap_system):
# an agent's ask does not collapse because his client is unsigned.
# On-club is NHL-roster-weighted (roster true means by age: 21-22 ~65,
# 23 ~71, 24 ~73, 25+ ~75): most external reads are NHL roster cards,
# and an org-pool centre (AHL/prospects included) over-shrinks a young
# NHL regular whose roster spot is itself card-visible information.
_BELIEF_MU_ON_CLUB = (
    (16, 45.0), (17, 50.0), (18, 55.0), (19, 60.0), (20, 64.0),
    (21, 65.0), (22, 66.0), (23, 70.0), (24, 73.0), (25, 75.0),
    (34, 75.0), (36, 73.0), (38, 70.0), (40, 66.0),
)
_BELIEF_MU_FREE_AGENT = (
    (16, 38.0), (17, 39.0), (18, 40.0), (19, 43.0), (20, 46.0),
    (21, 48.0), (22, 49.0), (23, 51.0), (24, 53.0), (25, 55.0),
    (26, 56.0), (29, 56.0), (30, 53.0), (32, 51.0), (34, 49.0),
    (36, 47.0), (40, 45.0),
)


def _interp_mu(anchors, age):
    if age <= anchors[0][0]:
        return anchors[0][1]
    if age >= anchors[-1][0]:
        return anchors[-1][1]
    for (a0, m0), (a1, m1) in zip(anchors, anchors[1:]):
        if a0 <= age <= a1:
            f = (age - a0) / (a1 - a0) if a1 > a0 else 0.0
            return m0 + f * (m1 - m0)
    return _BELIEF_MU


@functools.lru_cache(maxsize=1024)
def _belief_prior_mu_cached(age, is_free_agent):
    # Pass7 laneC perf: pure function of (age, FA status); memo returns
    # the identical float _interp_mu computes.
    if is_free_agent:
        return _interp_mu(_BELIEF_MU_FREE_AGENT, age)
    return _interp_mu(_BELIEF_MU_ON_CLUB, age)


def belief_prior_mu(player) -> float:
    """Prior centre for a scout belief, from card-visible fields only
    (age, free-agent status). Never reads sealed attributes."""
    try:
        age = float(getattr(player, "age", 27) or 27)
    except (TypeError, ValueError):
        age = 27.0
    team_name = str(getattr(player, "team_name", "") or "").strip()
    return _belief_prior_mu_cached(
        age, team_name.lower() in ("free agent", "prospect world"))
# (JPA anchor, sigma, shrink k, bias sd) -- linearly interpolated.
_BELIEF_ANCHORS = (
    (1, 10.5, 0.55, 3.2),
    (5, 8.0, 0.68, 2.6),
    (10, 5.5, 0.80, 1.9),
    (15, 3.6, 0.90, 1.2),
    (20, 2.0, 0.96, 0.7),
)
_GENERIC_JPA = 9      # no perceiver: the shared league "book"
_NO_SCOUT_JPA = 7     # a club with no scout staff reads poorly


@functools.lru_cache(maxsize=4096)
def _belief_params(jpa, viewings=0):
    jpa = max(1.0, min(20.0, float(jpa or _GENERIC_JPA)))
    anchors = _BELIEF_ANCHORS
    if jpa <= anchors[0][0]:
        _, sigma, k, bias_sd = anchors[0]
    elif jpa >= anchors[-1][0]:
        _, sigma, k, bias_sd = anchors[-1]
    else:
        for (j0, s0, k0, b0), (j1, s1, k1, b1) in zip(anchors, anchors[1:]):
            if j0 <= jpa <= j1:
                f = (jpa - j0) / (j1 - j0)
                sigma = s0 + f * (s1 - s0)
                k = k0 + f * (k1 - k0)
                bias_sd = b0 + f * (b1 - b0)
                break
    v = max(0, int(viewings or 0))
    if v:
        shrink = (1.0 + 0.45 * v) ** 0.5
        sigma = max(1.0, sigma / shrink)
        k = 1.0 - (1.0 - k) / shrink
        bias_sd = bias_sd / (1.0 + 0.30 * v) ** 0.5
    return sigma, k, bias_sd


# Pass 4 RSS: was 131072 -- the underlying seeded memo outlived the
# pass-3 gauss-dict caps (65536) and retained ~131k string keys.
# Seeded-pure, so a lower cap is bit-identical on recompute.
@functools.lru_cache(maxsize=32768)
def _seeded_gauss(key):
    # Pure function of the key string (seeded-stable by design), so
    # memoizing returns bit-identical values. Lane5 profile (Jul 1-7,
    # year-3 save): 227k calls/7 days, each constructing+seeding a
    # fresh random.Random -- the single largest avoidable cost in
    # belief_overall. Bounded cache: ~131k short keys + floats.
    return random.Random(key).gauss(0.0, 1.0)


# Beta9 perf: belief_overall/fogged_value built two f-string keys and
# paid two lru_cache lookups (string hashing) per call (~103k calls in
# a 3-day advance). These dicts cache the SAME seeded values keyed by
# the tuple of key parts -- string hashes are cached by CPython, so a
# tuple key is cheaper than rebuilding+hashing the f-string. Misses
# compute through _seeded_gauss with the identical key string, so
# values are bit-identical. Bounded: cleared wholesale past the cap.
_BIAS_GAUSS = {}
_OVR_GAUSS = {}
_ATTR_GAUSS = {}
# Pass 3 RSS: was 262144/dict.  LaneD soak census: _OVR_GAUSS alone
# reached 230,100 entries by season 10 and was still filling
# (~30k/season late) -- three dicts at that cap are ~80-100MB of
# seeded-pure memo and a direct RSS-slope contributor.  Values are
# a pure function of the key, so a lower cap is bit-identical;
# eviction drops the oldest half (dict order) instead of clearing
# wholesale, keeping the hot working set.
_GAUSS_CACHE_MAX = 65536


def _gauss_put(cache, key, value):
    if len(cache) >= _GAUSS_CACHE_MAX:
        for old in list(cache)[:len(cache) // 2]:
            del cache[old]
    cache[key] = value


def _bias_gauss(sid):
    v = _BIAS_GAUSS.get(sid)
    if v is None:
        v = _seeded_gauss(f"belief-bias-{sid}")
        _gauss_put(_BIAS_GAUSS, sid, v)
    return v


def _ovr_gauss(sid, pid):
    key = (sid, pid)
    try:
        v = _OVR_GAUSS.get(key)
    except TypeError:  # unhashable pid (mock objects): original path
        return _seeded_gauss(f"belief-ovr-{sid}-{pid}")
    if v is None:
        v = _seeded_gauss(f"belief-ovr-{sid}-{pid}")
        _gauss_put(_OVR_GAUSS, key, v)
    return v


def _attr_gauss(sid, pid, attr_key):
    key = (sid, pid, attr_key)
    try:
        v = _ATTR_GAUSS.get(key)
    except TypeError:
        return _seeded_gauss(f"belief-attr-{sid}-{pid}-{attr_key}")
    if v is None:
        v = _seeded_gauss(f"belief-attr-{sid}-{pid}-{attr_key}")
        _gauss_put(_ATTR_GAUSS, key, v)
    return v


try:
    from rng_state import scout_key as _scout_key
except Exception:  # pragma: no cover - rng_state ships with the tree
    _scout_key = None


def _scout_key_fn(scout, club=""):
    if _scout_key is not None:
        return _scout_key(scout, club)
    from rng_state import scout_key
    return scout_key(scout, club)


from operator import attrgetter as _attrgetter
_JPA_GETTER = _attrgetter("judging_player_ability")
_EMPTY = ()


def team_scout(team):
    """(jpa_1_20, scout_id) for a team's pro-scouting eye.

    Head scout if staffed, else the best professional/regional scout,
    else a poor default. team=None is the generic league book every
    no-perceiver caller shares, so market/UI values stay consistent.
    """
    if team is None:
        return _GENERIC_JPA, "league-book"
    try:
        staff = getattr(team, "staff", None) or _EMPTY
    except Exception:
        staff = _EMPTY
    # Perf (Dec24): player_trade_value's day-cache key calls this per
    # valuation (269k calls/60 days, ~9% of sim CPU). The eye only
    # changes when staff identity/role/JPA changes -- cache on team.
    # C-speed key: staff identities + total JPA (role/JPA edits on a
    # staffer change the sum; identity changes change the id hash).
    # Beta9: no staff list copy, hoisted attrgetter (was rebuilt and
    # re-imported per call). Key formula unchanged.
    # Perf: O(1) list fingerprint (len + first/mid/last identity)
    # instead of hash(tuple(map(id, staff))) per call -- the identity
    # tuple build was the leaf cost at ~250k belief reads/14 days.
    # Staff hires/fires append/remove (len/endpoints move); JPA edits
    # move the sum. Old-format cached keys simply miss.
    try:
        _eye_key = (_list_fp(staff), sum(map(_JPA_GETTER, staff)))
    except Exception:
        _eye_key = (_list_fp(staff), None)
    _eye_hit = getattr(team, "_scout_eye_cache", None)
    if _eye_hit is not None and _eye_hit[0] == _eye_key:
        return _eye_hit[1]
    best = None  # (role_rank, jpa, id)
    for s in staff:
        try:
            role = str(getattr(getattr(s, "role", None), "name", "") or "")
            raw = float(getattr(s, "judging_player_ability", 0) or 0)
        except Exception:
            continue
        if raw <= 0:
            continue
        rank = {"HEAD_SCOUT": 3, "PROFESSIONAL_SCOUT": 2,
                "AMATEUR_SCOUT": 1, "EUROPEAN_SCOUT": 1,
                "ADVANCE_SCOUT": 1}.get(role, 0)
        if rank == 0:
            continue
        jpa = max(1, min(20, int(round(max(1.0, min(100.0, raw)) / 5.0))))
        sid = _scout_key_fn(s, getattr(team, "team_name", "") or "")
        cand = (rank, jpa, sid)
        if best is None or cand[:2] > best[:2]:
            best = cand
    if best is None:
        result = (_NO_SCOUT_JPA,
                  f"no-scout:{getattr(team, 'team_name', '?')}")
    else:
        result = (best[1], best[2])
    try:
        team._scout_eye_cache = (_eye_key, result)
    except Exception:
        pass
    return result


def _report_viewings(player, team):
    if team is None or player is None:
        return 0
    try:
        reports = getattr(team, "scouting_reports", None) or {}
        rep = reports.get(getattr(player, "id", None))
        if rep is None:
            return 0
        if isinstance(rep, dict):
            return int(rep.get("viewings", 1) or 1)
        return int(getattr(rep, "viewings", 1) or 1)
    except Exception:
        return 0


def _list_fp(lst):
    """O(1) membership fingerprint: length + first/mid/last identity.

    Every roster mutation path in the sim appends, removes, pops or
    slice-reassigns (length and/or an endpoint moves); a same-length
    swap preserving first, middle and last identity would need a
    targeted middle index assignment, which no roster path does
    (audited: only roster[:] = filtered/sorted, which moves an
    endpoint or the length whenever membership changes)."""
    n = len(lst)
    if n == 0:
        return (0, 0, 0, 0)
    return (n, id(lst[0]), id(lst[n // 2]), id(lst[-1]))


def is_own_player(player, team) -> bool:
    """True when the perceiving organization employs the player."""
    if team is None or player is None:
        return False
    pid = getattr(player, "id", None)
    # Perf: cache the org id set on the team, validated by O(1)
    # fingerprints of the three lists (see _list_fp). The previous
    # hash(tuple(map(id, ...))) validation rebuilt identity tuples
    # over ~90 org players on EVERY call (316k calls/14 days,
    # ~23us each) -- the validation cost more than the lookup.
    # Old-format cached keys simply miss.
    try:
        roster = getattr(team, "roster", None) or _EMPTY
        ahl = getattr(team, "ahl_roster", None) or _EMPTY
        prospects = getattr(team, "prospects", None) or _EMPTY
        own_key = (_list_fp(roster), _list_fp(ahl), _list_fp(prospects))
        own_hit = getattr(team, "_own_ids_cache", None)
        if own_hit is not None and own_hit[0] == own_key:
            return pid in own_hit[1]
        own_ids = {getattr(p, "id", None)
                   for lst in (roster, ahl, prospects) for p in lst}
        try:
            team._own_ids_cache = (own_key, own_ids)
        except Exception:
            pass
        return pid in own_ids
    except Exception:
        return False


def belief_overall(player, team=None, scout=None, prior_mu=None,
                   viewings=0, bias_free=False) -> float:
    """What the perceiver believes the overall is (1-100 display scale).

    scout= overrides the team eye (a specific scout's read, e.g. FA
    tiering). Own players / fog-off: exact. Everyone else: JPA-scaled
    shrinkage toward the card-visible age/status prior centre
    (belief_prior_mu) + persistent scout bias + seeded noise,
    narrowed (never eliminated) by filed-report viewings.
    prior_mu= overrides the centre (market-consensus pricing eye).
    viewings=/bias_free= are for consensus reads (hub-footage lane C):
    a market consensus is many eyes over years of viewings, so it
    carries no single scout's persistent bias and reads tighter than
    one scout's first look. Defaults preserve every existing read.
    """
    # PD-25 prototype: a fog-redacted MP row already carries the
    # viewer's materialized belief (multiplayer/fog_redact.py, flag
    # default off). Fogging it again would double-shrink/double-noise
    # the read the host already computed from truth.
    if getattr(player, "_fog_redacted", False):
        return float(getattr(player, "_fog_belief_overall", 70.0)
                     or 70.0)
    _ovr = player.overall_rating()
    if type(_ovr) is int and 1 <= _ovr <= 100:
        # to_100_scale is a clamp-only passthrough; for an in-range
        # int it is the identity. Other types keep the exact path.
        true_ovr = _ovr
    else:
        from game_classes import to_100_scale
        true_ovr = to_100_scale(_ovr)
    if FOG_OF_WAR_OVERRIDE is False or is_own_player(player, team):
        return true_ovr
    if scout is not None:
        try:
            raw = float(getattr(scout, "judging_player_ability", 50) or 50)
        except (TypeError, ValueError):
            raw = 50.0
        jpa = max(1, min(20, int(round(max(1.0, min(100.0, raw)) / 5.0))))
        sid = _scout_key_fn(scout, getattr(team, "team_name", "") or ""
                            if team is not None else "")
        viewings = max(0, int(viewings or 0))
    else:
        jpa, sid = team_scout(team)
        viewings = _report_viewings(player, team)
    sigma, k, bias_sd = _belief_params(jpa, viewings)
    pid = getattr(player, "id", "") or getattr(player, "full_name", "")
    bias = 0.0 if bias_free else _bias_gauss(sid) * bias_sd
    z = _ovr_gauss(sid, pid)
    mu = belief_prior_mu(player) if prior_mu is None else float(prior_mu)
    belief = mu + k * (true_ovr - mu) + bias + z * sigma
    return max(1.0, min(100.0, belief))


def belief_confidence(player, team=None) -> float:
    """Shrinkage k for this perceiver's read: 1.0 = exact knowledge
    (own player / fog off), lower = belief pulled toward the mean.
    Valuation uses it to shrink other sealed-ish inputs (potential
    premium) by the same confidence instead of pricing them true."""
    if getattr(player, "_fog_redacted", False):
        return float(getattr(player, "_fog_belief_confidence", 0.55)
                     or 0.55)
    if FOG_OF_WAR_OVERRIDE is False or is_own_player(player, team):
        return 1.0
    jpa, _sid = team_scout(team)
    return _belief_params(jpa, _report_viewings(player, team))[1]


def fogged_value(player, key: str, scouted: bool, team=None) -> float:
    """Attribute belief for display/profile matching.

    Single attributes read noisier than the overall (sigma x1.7, no
    shrinkage -- attribute spread is wider than overall spread).
    scouted=True without a team means "a report exists": a narrowed
    generic read, no longer exact truth.
    """
    val = attribute_value(player, key)
    if getattr(player, "_fog_redacted", False):
        # Already the viewer's belief value (PD-25 prototype).
        return max(1.0, min(97.0, val))
    if FOG_OF_WAR_OVERRIDE is False or is_own_player(player, team):
        return min(100.0, val)
    jpa, sid = team_scout(team)
    viewings = _report_viewings(player, team)
    if scouted and team is None:
        viewings = max(viewings, 3)
    sigma, _k, bias_sd = _belief_params(jpa, viewings)
    pid = getattr(player, "id", "") or getattr(player, "full_name", "")
    bias = _bias_gauss(sid) * bias_sd * 0.7
    z = _attr_gauss(sid, pid, key)
    return max(1.0, min(97.0, val + bias + z * sigma * 1.7))


def is_scouted(player, user_team) -> bool:
    """True when the user's organization knows this player well.

    Own-team players (roster/prospects) and anyone with a scouting report.
    NOTE: a report no longer makes displayed ratings exact -- it narrows
    the belief noise (see belief_overall). This stays a UI/report badge.
    """
    if FOG_OF_WAR_OVERRIDE is False:
        return True
    if user_team is None or player is None:
        return False
    if is_own_player(player, user_team):
        return True
    try:
        reports = getattr(user_team, "scouting_reports", None) or {}
        return getattr(player, "id", None) in reports
    except Exception:
        return False


def displayed_attribute(player, key: str, user_team=None) -> float:
    """Attribute value for display: the perceiver's scout belief."""
    return fogged_value(player, key, is_scouted(player, user_team),
                        team=user_team)


def displayed_overall(player, user_team=None) -> float:
    """Overall on the 1-100 display scale: the perceiver's scout belief."""
    return belief_overall(player, team=user_team)


# ---------------------------------------------------------------------------
# Per-perceiver potential-grade belief (fresh-audit fix pass 2, lane C)
# ---------------------------------------------------------------------------
# One adapter every consumer (trade / planner / extension / draft boards /
# UI) reads through, so private scouting can never leak via the global
# displayed grade again. Resolution order:
#   1. an explicit report's scouted_potential (that club's filed belief);
#   2. the perceiving team's own scouting_reports[player.id] belief;
#   3. player.scout_belief_grades[perceiver_key] (perceiver_key defaults
#      to the perceiving team's team_name -- the key convention
#      scout_reveal_step writers must use);
#   4. the public consensus grade (player.potential_grade) -- card-visible
#      media consensus, NOT sealed truth.
# true_potential_grade is never read here. Unknown/invalid grades at any
# step fall through to the next; no grade anywhere -> "" (unknown), never
# a guessed rung. Failures are logged and degrade to the consensus grade
# (public), never to truth.

def perceiver_key_for_team(team) -> str:
    """Stable scout_belief_grades key for a perceiving club."""
    if team is None:
        return ""
    if isinstance(team, str):
        return team.strip()
    return str(getattr(team, "team_name", "") or "").strip()


def _norm_grade(g) -> str:
    try:
        from grade_ladder import normalize_grade
        return normalize_grade(g) or ""
    except Exception:
        g = str(g or "").strip().upper().replace(" ", "")
        return g if g in ("A+", "A", "A-", "B+", "B", "B-", "C+", "C",
                          "C-", "D+", "D", "F") else ""


def _report_grade(report) -> str:
    if report is None:
        return ""
    if isinstance(report, dict):
        return _norm_grade(report.get("scouted_potential"))
    return _norm_grade(getattr(report, "scouted_potential", None))


# ---------------------------------------------------------------------------
# Age-aware veteran potential (fantasy-pool film, 2026-12-29)
# ---------------------------------------------------------------------------
# A 27+ player's remaining ceiling is roughly the player he already
# is, declining with age -- not the prospect upside his dealt grade
# may still carry. Generation dealt veterans a low rolled grade then
# truthful-bumped it to cover current overall, and rarity
# normalization later scaled 90+ stars down to 84-89 without
# re-dealing the grade, so the top of the fantasy board read A+ for
# most veterans (85+ OVR veterans: ~half to two-thirds A+). The band
# below maps a remaining-ceiling overall to a grade monotonically
# (the grade_cap table is not monotonic in ladder order: B+ caps at
# 85, A- at 84), and the headroom over current overall shrinks with
# age. Prospects (<27) keep their upside untouched.
#
# Fog safety: the cap is computed from the perceiver's belief
# overall (belief_overall -- own players exact, everyone else the
# JPA-shrunk read already shown as his OVR estimate), never from
# sealed truth directly, and it only ever caps a grade DOWN: a
# scout who believes less than the band keeps his lower read.

_POT_LADDER = ("F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+",
               "A-", "A", "A+")
# (remaining-ceiling floor, grade), best first.
_VETERAN_CEILING_BANDS = (
    (89.0, "A+"), (87.0, "A"), (85.0, "A-"), (83.0, "B+"),
    (81.0, "B"), (79.0, "B-"), (77.0, "C+"), (74.0, "C"),
    (71.0, "C-"), (68.0, "D+"), (64.0, "D"),
)
VETERAN_POT_AGE = 27


def _veteran_headroom(age, goalie=False) -> float:
    """Ceiling headroom over current overall, declining with age.

    Goalies resolve two years later (potential_bands growth end
    28 vs 26), so their clock runs two years behind."""
    a = int(age) - (2 if goalie else 0)
    if a <= 27:
        return 1.0
    if a <= 29:
        return 0.0
    if a <= 31:
        return -1.0
    if a <= 33:
        return -2.0
    if a <= 34:
        return -3.0
    return -4.0


def _is_goalie_player(player) -> bool:
    from position_utils import is_goalie
    return is_goalie(player)


def veteran_ceiling_grade(age, overall, goalie=False) -> str:
    """Grade for a veteran's remaining ceiling at ``overall``.

    The one band table generation assignment and perceived-grade
    capping share, so source and display can never disagree."""
    ceiling = float(overall) + _veteran_headroom(age, goalie)
    for floor, grade in _VETERAN_CEILING_BANDS:
        if ceiling >= floor:
            return grade
    return "F"


def age_aware_potential_grade(player, grade, team=None,
                              belief_ovr=None) -> str:
    """Cap ``grade`` at the veteran ceiling band for age 27+.

    ``belief_ovr`` lets a caller that already holds the perceiver's
    belief overall (or generation, which knows the dealt overall)
    pass it in; otherwise the perceiver's belief_overall is read.
    Under-27 and unknown grades pass through unchanged."""
    g = _norm_grade(grade)
    if not g or player is None:
        return g
    try:
        age = int(getattr(player, "age", 0) or 0)
    except (TypeError, ValueError):
        return g
    if age < VETERAN_POT_AGE:
        return g
    if belief_ovr is None:
        try:
            belief_ovr = float(belief_overall(player, team=team))
        except Exception:
            _logger.exception(
                "age_aware_potential_grade: belief failed for %s; "
                "using prior centre", getattr(player, "full_name", "?"))
            try:
                belief_ovr = float(belief_prior_mu(player))
            except Exception:
                return g
    cap_grade = veteran_ceiling_grade(
        age, belief_ovr, goalie=_is_goalie_player(player))
    if _POT_LADDER.index(g) <= _POT_LADDER.index(cap_grade):
        return g
    return cap_grade


def perceived_potential_grade(player, team=None, report=None,
                              perceiver_key=None) -> str:
    """The perceiving club's potential-grade belief for ``player``.

    ``team`` is the perceiving club (its filed report / belief entry
    wins); ``perceiver_key`` overrides the scout_belief_grades key (e.g.
    a GM identity's team_name when no team object is at hand). With no
    perceiver at all this is the public consensus grade. Never the
    sealed true grade; "" when no grade is known anywhere.

    Whichever source wins, a 27+ player's grade is capped at his
    age-aware remaining-ceiling band (age_aware_potential_grade):
    veterans do not carry prospect upside, whatever grade an old
    save or another generation path dealt them.
    """
    g = ""
    try:
        g = _report_grade(report)
        if not g and team is not None and not isinstance(team, str):
            try:
                reports = getattr(team, "scouting_reports", None) or {}
                g = _report_grade(reports.get(getattr(player, "id", None)))
            except Exception:
                _logger.exception(
                    "perceived_potential_grade: report lookup failed for %s",
                    getattr(player, "full_name", "?"))
        if not g:
            key = (str(perceiver_key).strip() if perceiver_key
                   else perceiver_key_for_team(team))
            if key:
                beliefs = getattr(player, "scout_belief_grades",
                                  None) or {}
                if isinstance(beliefs, dict):
                    g = _norm_grade(beliefs.get(key))
    except Exception:
        _logger.exception(
            "perceived_potential_grade: belief lookup failed for %s; "
            "using public consensus", getattr(player, "full_name", "?"))
        g = ""
    if not g:
        g = _norm_grade(getattr(player, "potential_grade", ""))
    return age_aware_potential_grade(player, g, team=team)


def belief_overall_fail_closed(player, team=None, scout=None,
                               prior_mu=None) -> float:
    """belief_overall, but an injected/real failure degrades to the
    card-visible age/status prior centre (or neutral 70) -- never to
    the sealed true overall. The one fallback shape every fog consumer
    should use instead of ``except: return player.overall_rating()``.
    """
    try:
        return float(belief_overall(player, team=team, scout=scout,
                                    prior_mu=prior_mu))
    except Exception:
        _logger.exception(
            "belief_overall failed for %s; using prior centre",
            getattr(player, "full_name", "?"))
        try:
            return float(belief_prior_mu(player))
        except Exception:
            return 70.0


# ---------------------------------------------------------------------------
# AI belief PRODUCTION (structural pass 3, lane B)
# ---------------------------------------------------------------------------
# Pass 2 wired per-perceiver consumption everywhere, but AI clubs filed
# ZERO beliefs, so every AI decision priced the public consensus (+ board
# noise) -- wired-but-inert.  Chris guard: no AI decision without belief.
# This is the production half: bounded scouting assignments file a private
# potential-grade belief per AI club into scout_belief_grades[team_name]
# (the adapter's key convention), consumed by draft boards, trade pricing,
# planner/extension/RFA wherever they already read the adapter.
#
# Modelled perception, same class as belief_overall and the user club's
# ScoutingReport._scout_potential_and_projections: the filed grade centres
# between the public consensus and the sealed true grade, pulled toward
# truth by staff quality (judging_player_potential) with seeded noise that
# narrows as staff quality rises.  PRODUCTION reads truth by construction
# (a scout watching the player); CONSUMPTION never does -- label-swap /
# sealed-flip invariance is a consumption property, tested with filed
# beliefs held fixed.  Coverage is the honest constraint the old board
# true-read lacked: a club only learns about players its staff actually
# covered (budget below), never the whole class/league for free.
#
# Determinism: seeded per (kind, season, scout, player); no global RNG is
# consumed, so filing beliefs is stream-neutral for the sim.  Idempotent
# within a season (rebuilding boards / re-running a market day files
# nothing new and never re-rolls); a new season refreshes the read.
# The user club is never filed for -- its beliefs come from its own
# assignments (agency), and a pre-existing private belief/report from any
# other writer is never overwritten.

_AI_BELIEF_LADDER = ("F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+",
                     "A-", "A", "A+")
# Amateur coverage: every club covers the consensus top-48 (elite
# awareness), then a per-club seeded rotation of the rest (regional
# assignments differ, so a late gem is found by some clubs, not all).
AI_AMATEUR_SHARED_TOP = 48
AI_AMATEUR_BASE_BUDGET = 48
AI_AMATEUR_PER_SCOUT = 14
AI_AMATEUR_MAX_BUDGET = 128
AI_NO_SCOUT_BUDGET = 32
# Pro coverage is bounded by the caller (market listings / offer assets);
# this caps a single ensure call so a caller bug can't file the league.
AI_PRO_MAX_PER_CALL = 64


def _is_human_club(team) -> bool:
    """Human-run club (local user or MP-claimed): never filed for.
    Mirrors game_classes.is_human_managed incl. the bulk-sim transient
    (bulk day AI-runs the user club, so filing is correct then)."""
    try:
        if bool(getattr(team, "_bulk_ai_run", False)):
            return False
        return bool(getattr(team, "is_user_team", False)
                    or getattr(team, "is_human_managed", False))
    except Exception:
        return False


def _ai_staff_eye(team, kind="amateur"):
    """(jpp_1_100, scout_key, relevant_scout_count) for a club's eye.

    Amateur assignments are led by the head/amateur scouts, pro
    assignments by head/professional scouts.  No scout staff -> a poor
    default eye (the club still files, badly), never truth."""
    staff = getattr(team, "staff", None) or []
    best = None  # (role_rank, jpp, scout_key)
    count = 0
    for s in staff:
        try:
            role = str(getattr(getattr(s, "role", None), "name", "")
                       or getattr(s, "role", "") or "").upper()
            jpp = float(getattr(s, "judging_player_potential", 0) or 0)
            jpa = float(getattr(s, "judging_player_ability", 0) or 0)
        except Exception:
            continue
        if "SCOUT" not in role:
            continue
        if kind == "amateur":
            rank = (3 if "HEAD" in role else
                    2 if "AMATEUR" in role else 1)
            relevant = rank >= 2
            quality = jpp or jpa
        else:
            rank = (3 if "HEAD" in role else
                    2 if "PROFESSIONAL" in role else 1)
            relevant = rank >= 2
            quality = (jpp + jpa) / 2.0 if (jpp and jpa) else (jpp or jpa)
        if relevant:
            count += 1
        if quality <= 0:
            continue
        cand = (rank, max(1.0, min(100.0, quality)),
                _scout_key_fn(s, getattr(team, "team_name", "") or ""))
        if best is None or cand[:2] > best[:2]:
            best = cand
    if best is None:
        return 35.0, f"no-scout:{getattr(team, 'team_name', '?')}", 0
    return best[1], best[2], count


def ai_belief_budget(team, kind="amateur") -> int:
    """How many players this club's staff can cover for ``kind``."""
    if kind != "amateur":
        return AI_PRO_MAX_PER_CALL
    _jpp, _sid, count = _ai_staff_eye(team, kind)
    if count <= 0:
        return AI_NO_SCOUT_BUDGET
    return min(AI_AMATEUR_MAX_BUDGET,
               AI_AMATEUR_BASE_BUDGET + AI_AMATEUR_PER_SCOUT * count)


def has_private_belief(player, team) -> bool:
    """True when ``team`` has its own filed belief/report for player
    (as opposed to falling back to the public consensus)."""
    try:
        if team is not None and not isinstance(team, str):
            reports = getattr(team, "scouting_reports", None) or {}
            if _report_grade(reports.get(getattr(player, "id", None))):
                return True
        key = perceiver_key_for_team(team)
        beliefs = getattr(player, "scout_belief_grades", None) or {}
        return bool(key and isinstance(beliefs, dict)
                    and _norm_grade(beliefs.get(key)))
    except Exception:
        return False


def ai_belief_coverage(teams, players) -> dict:
    """Census: {team_name: (private_beliefs, total)} -- the consumer
    registry for belief production; zero coverage is visible, not silent."""
    players = list(players or [])
    out = {}
    for team in teams or []:
        name = perceiver_key_for_team(team)
        out[name] = (sum(1 for p in players
                         if has_private_belief(p, team)), len(players))
    return out


def file_ai_belief(player, team, kind="amateur", season=None,
                   allow_user=False) -> bool:
    """File one club's private potential-grade belief for one player.

    Returns True when a belief was written/refreshed.  Skips (False):
    the user club, own-organization players (exact by design), and
    players the club already has a non-AI-production belief/report for.
    Same-season AI beliefs are kept as filed (no re-roll)."""
    try:
        name = perceiver_key_for_team(team)
        if not name or player is None:
            return False
        if not allow_user and _is_human_club(team):
            return False
        if is_own_player(player, team):
            return False
        meta_all = getattr(player, "ai_belief_meta", None)
        if not isinstance(meta_all, dict):
            meta_all = {}
        meta = meta_all.get(name) if isinstance(
            meta_all.get(name), dict) else None
        if has_private_belief(player, team):
            # Refresh only our own stale-season filing; never overwrite
            # a belief another writer (user assignments, reveal step)
            # produced, and never re-roll within the season.
            if meta is None or meta.get("kind") != kind:
                return False
            if season is None or meta.get("season") == season:
                return False
        consensus = _norm_grade(getattr(player, "potential_grade", ""))
        if consensus not in _AI_BELIEF_LADDER:
            return False  # no public grade to centre on: unknown stays so
        true_g = _norm_grade(getattr(player, "true_potential_grade", ""))
        c_idx = _AI_BELIEF_LADDER.index(consensus)
        t_idx = (_AI_BELIEF_LADDER.index(true_g)
                 if true_g in _AI_BELIEF_LADDER else c_idx)
        jpp, sid, _count = _ai_staff_eye(team, kind)
        q = max(0.0, min(1.0, (jpp - 25.0) / 70.0))
        pull = 0.20 + 0.65 * q          # elite staff centre near truth
        sigma = 1.70 - 1.15 * q         # ...and read it tighter
        pid = getattr(player, "id", "") or getattr(player, "full_name", "")
        z = _seeded_gauss(f"ai-belief|{kind}|{season}|{sid}|{pid}")
        idx = int(round(c_idx + pull * (t_idx - c_idx) + z * sigma))
        idx = max(0, min(len(_AI_BELIEF_LADDER) - 1, idx))
        beliefs = getattr(player, "scout_belief_grades", None)
        if not isinstance(beliefs, dict):
            beliefs = {}
            player.scout_belief_grades = beliefs
        beliefs[name] = _AI_BELIEF_LADDER[idx]
        meta_all[name] = {"kind": kind, "season": season,
                          "jpp": int(round(jpp))}
        player.ai_belief_meta = meta_all
        return True
    except Exception:
        _logger.exception("file_ai_belief failed for %s / %s",
                          getattr(player, "full_name", "?"),
                          perceiver_key_for_team(team))
        return False


def ensure_ai_beliefs(teams, players, kind="amateur", season=None,
                      exclude_team_names=()) -> dict:
    """File bounded AI scouting beliefs for a priority-ordered pool.

    ``players`` is caller-ordered by public priority (consensus ranking
    for amateurs; listing/asset order for pros).  Amateur: each club
    covers the shared top-``AI_AMATEUR_SHARED_TOP`` plus its own seeded
    rotation of the remainder, up to its staff budget.  Pro: the whole
    (caller-bounded) pool, capped per call.  User/excluded clubs are
    skipped.  Returns {team_name: newly_filed, "_total": n} so callers
    and tests can prove production happened -- zero is a visible result,
    not a silent fallback."""
    import hashlib as _hashlib
    players = [p for p in (players or []) if p is not None]
    excluded = {str(n) for n in (exclude_team_names or ()) if n}
    stats = {"_total": 0}
    for team in teams or []:
        name = perceiver_key_for_team(team)
        if not name or name in excluded:
            continue
        if _is_human_club(team):
            continue
        if kind == "amateur":
            budget = ai_belief_budget(team, kind)
            shared = players[:AI_AMATEUR_SHARED_TOP]
            rest = players[AI_AMATEUR_SHARED_TOP:]
            rest = sorted(
                rest,
                key=lambda p: _hashlib.sha256(
                    f"{name}|{season}|{getattr(p, 'id', '')}"
                    .encode("utf-8")).hexdigest())
            covered = (shared + rest)[:budget]
        else:
            covered = players[:AI_PRO_MAX_PER_CALL]
        filed = sum(1 for p in covered
                    if file_ai_belief(p, team, kind=kind, season=season))
        stats[name] = filed
        stats["_total"] += filed
    if stats["_total"]:
        _logger.info("ensure_ai_beliefs kind=%s season=%s filed=%d "
                     "clubs=%d pool=%d", kind, season, stats["_total"],
                     len(stats) - 1, len(players))
    return stats


# ---------------------------------------------------------------------------
# Profile model
# ---------------------------------------------------------------------------

@dataclass
class ScoutingProfile:
    name: str
    description: str = ""
    attributes: Dict[str, int] = field(default_factory=dict)  # key -> minimum
    positions: List[str] = field(default_factory=list)  # e.g. ["C","LW","RW"]; empty = any
    builtin: bool = False

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("builtin", None)
        return d

    @classmethod
    def from_dict(cls, d: dict, builtin: bool = False) -> "ScoutingProfile":
        return cls(
            name=d.get("name", "Unnamed"),
            description=d.get("description", ""),
            attributes={k: int(v) for k, v in d.get("attributes", {}).items()
                        if k in ALL_ATTRIBUTES},
            positions=list(d.get("positions", [])),
            builtin=builtin,
        )


def _builtin_profiles() -> List[ScoutingProfile]:
    """Pre-built profiles are exactly the player archetypes.

    Defined once in player_archetypes; the same attribute minimums drive
    classification, chemistry and the sim engine, so what you scout for is
    what you get on the ice.
    """
    from player_archetypes import ARCHETYPE_FIT
    out = []
    for name, fit in ARCHETYPE_FIT.items():
        out.append(ScoutingProfile(
            name=name,
            description=fit.get("description", ""),
            attributes=dict(fit.get("attributes", {})),
            positions=list(fit.get("positions", [])),
            builtin=True,
        ))
    return out


def _load_custom_profiles() -> List[ScoutingProfile]:
    path = _profiles_path()
    if not os.path.exists(path):
        path = _MODULE_PROFILES
    try:
        with open(path, "r") as f:
            data = json.load(f)
        return [ScoutingProfile.from_dict(d) for d in data
                if isinstance(d, dict) and d.get("name")]
    except (OSError, ValueError):
        return []


def list_profiles() -> List[ScoutingProfile]:
    """All profiles: built-ins first, then user-saved customs."""
    return _builtin_profiles() + _load_custom_profiles()


def get_profile(name: str) -> Optional[ScoutingProfile]:
    for p in list_profiles():
        if p.name == name:
            return p
    return None


def save_custom_profile(profile: ScoutingProfile) -> None:
    """Save (or overwrite by name) a user profile."""
    customs = [p for p in _load_custom_profiles() if p.name != profile.name]
    profile.builtin = False
    customs.append(profile)
    try:
        with open(_profiles_path(), "w") as f:
            json.dump([p.to_dict() for p in customs], f, indent=2)
    except OSError as e:
        _logger.warning("scouting profile not saved: %s", e)


def delete_custom_profile(name: str) -> bool:
    customs = [p for p in _load_custom_profiles() if p.name != name]
    if len(customs) == len(_load_custom_profiles()):
        return False
    try:
        with open(_profiles_path(), "w") as f:
            json.dump([p.to_dict() for p in customs], f, indent=2)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

def _pos_code(player) -> str:
    try:
        pp = getattr(player, "primary_position", None)
        _v = getattr(pp, "value", None)
        return _v if _v is not None else str(pp)
    except Exception:
        return ""


def meets_profile(player, profile: ScoutingProfile, scouted: bool,
                  team=None) -> bool:
    """True if the player meets every attribute minimum, as ``team``'s
    scouts see him."""
    if profile.positions and _pos_code(player) not in profile.positions:
        return False
    for key, minimum in profile.attributes.items():
        if fogged_value(player, key, scouted, team) < minimum:
            return False
    return True


def match_score(player, profile: ScoutingProfile, scouted: bool,
                team=None) -> float:
    """0-100 fit score: average fulfillment of each attribute minimum."""
    if not profile.attributes:
        return 0.0
    total = 0.0
    for key, minimum in profile.attributes.items():
        if minimum <= 0:
            continue
        total += min(1.0, fogged_value(player, key, scouted, team)
                     / minimum)
    n = sum(1 for m in profile.attributes.values() if m > 0)
    return round(100.0 * total / n, 1) if n else 0.0


def filter_by_profile(players, profile: ScoutingProfile,
                      is_scouted_fn, team=None) -> List[tuple]:
    """Return [(player, score)] for players meeting the profile, best first."""
    out = []
    for p in players:
        try:
            scouted = bool(is_scouted_fn(p))
            if meets_profile(p, profile, scouted, team):
                out.append((p, match_score(p, profile, scouted, team)))
        except Exception:
            continue
    out.sort(key=lambda t: t[1], reverse=True)
    return out
