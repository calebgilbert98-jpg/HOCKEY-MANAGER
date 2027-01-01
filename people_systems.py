# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""people_systems.py -- original people/memory systems for Puck Dynasty.

Three connected ideas, all plain-data and headless-testable:

1. Recurring-injury memory. A player's body keeps a ledger by body part
   (``player.body_part_memory``: count / games / concussions per region).
   Repeat trouble in the same area raises a watch / recurring / chronic
   flag that other systems price in: trade/franchise value, contract
   term and money, rehab setback odds, return ramp and workload guidance.
   Legacy saves without the ledger derive it from ``injury_history``.

2. Scouting-gated role highlighting. Pick a hockey role for a player and
   see which attributes that role leans on -- but only as far as your
   scouts have actually covered him. No report: the role list is visible,
   the key attributes and fit stay locked (no true values leak). A thin
   report names the key areas with ranged reads and a fit band. Real
   coverage (or your own player, whom the club knows) shows perceived
   values and a fit score. Role names/weights here are this game's own.

3. Staff market + board/media pressure. A coach's style is scored
   against the roster and identity he would actually train; a staffer's
   reputation travels with him between clubs (portfolio stamped on
   departure, read back by the market even if his current-club standing
   resets); and board pressure is computed from confidence, media heat,
   warnings/refusals and the board's own patience memory (the ledger
   lives on manager_career.BoardSystem).

No UI imports, no RNG: every function is deterministic and never raises
on odd/legacy inputs -- it degrades to neutral.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# 1. Recurring-injury memory: body-part risk flags
# ---------------------------------------------------------------------------

REGION_LABELS = {
    "HEAD": "Head / concussion", "NECK": "Neck", "SHOULDER": "Shoulder",
    "UPPER_ARM": "Arm", "HAND": "Hand / wrist", "HIP_GROIN": "Hip / groin",
    "THIGH": "Thigh / hamstring", "KNEE": "Knee", "ANKLE": "Ankle",
    "FOOT": "Foot", "OTHER": "Undisclosed / other",
}

# Type-text hints for legacy history entries that recorded no region.
_TYPE_HINTS = (
    ("concussion", "HEAD"), ("head", "HEAD"), ("nose", "HEAD"),
    ("jaw", "HEAD"), ("neck", "NECK"), ("whiplash", "NECK"),
    ("shoulder", "SHOULDER"), ("hand", "HAND"), ("finger", "HAND"),
    ("wrist", "HAND"), ("groin", "HIP_GROIN"), ("hip", "HIP_GROIN"),
    ("hernia", "HIP_GROIN"), ("hamstring", "THIGH"), ("quad", "THIGH"),
    ("thigh", "THIGH"), ("knee", "KNEE"), ("meniscus", "KNEE"),
    ("mcl", "KNEE"), ("acl", "KNEE"), ("ankle", "ANKLE"),
    ("foot", "FOOT"), ("arm", "UPPER_ARM"), ("bicep", "UPPER_ARM"),
    ("forearm", "UPPER_ARM"),
)

FLAG_ORDER = ("none", "watch", "recurring", "chronic")


def normalize_region(region: Any = "", type_label: Any = "",
                     concussion: bool = False) -> str:
    """Canonical body-part key from a region code and/or injury type text."""
    if concussion:
        return "HEAD"
    r = str(region or "").strip().upper().replace(" ", "_").replace("/", "_")
    aliases = {"HIP": "HIP_GROIN", "GROIN": "HIP_GROIN", "WRIST": "HAND",
               "ARM": "UPPER_ARM", "HAMSTRING": "THIGH", "?": "OTHER",
               "": "OTHER", "UNDISCLOSED": "OTHER"}
    r = aliases.get(r, r)
    if r in REGION_LABELS and r != "OTHER":
        return r
    text = str(type_label or "").lower()
    for hint, key in _TYPE_HINTS:
        if hint in text:
            return key
    return "OTHER"


def _blank_entry() -> Dict[str, int]:
    return {"count": 0, "games": 0, "concussions": 0}


def _derived_memory(player: Any) -> Dict[str, Dict[str, int]]:
    """Ledger derived from legacy injury_history (+ career concussions)."""
    mem: Dict[str, Dict[str, int]] = {}
    try:
        hist = getattr(player, "injury_history", None) or []
    except Exception:
        hist = []
    for e in hist:
        if not isinstance(e, dict):
            continue
        conc = bool(e.get("concussion", False))
        region = normalize_region(e.get("region", ""), e.get("type", ""), conc)
        slot = mem.setdefault(region, _blank_entry())
        slot["count"] += 1
        try:
            slot["games"] += max(0, int(e.get("games", 0) or 0))
        except Exception:
            pass
        if conc:
            slot["concussions"] += 1
    # Career concussion total may exceed the capped history window.
    try:
        career_conc = int(getattr(player, "career_concussions", 0) or 0)
    except Exception:
        career_conc = 0
    if career_conc:
        slot = mem.setdefault("HEAD", _blank_entry())
        if career_conc > slot["concussions"]:
            extra = career_conc - slot["concussions"]
            slot["concussions"] = career_conc
            slot["count"] = max(slot["count"], career_conc)
            slot["games"] += extra * 8  # typical concussion absence
    return mem


def body_part_memory(player: Any) -> Dict[str, Dict[str, int]]:
    """The player's per-region ledger (stored, or derived for old saves)."""
    try:
        stored = getattr(player, "body_part_memory", None)
    except Exception:
        stored = None
    if isinstance(stored, dict) and stored:
        out = {}
        for region, slot in stored.items():
            if not isinstance(slot, dict):
                continue
            key = normalize_region(region)
            cur = out.setdefault(key, _blank_entry())
            for f in ("count", "games", "concussions"):
                try:
                    cur[f] += max(0, int(slot.get(f, 0) or 0))
                except Exception:
                    pass
        if out:
            return out
    return _derived_memory(player)


def record_injury_memory(player: Any, region: Any = "", type_label: Any = "",
                         games: int = 0, concussion: bool = False) -> str:
    """Stamp one injury into the persistent ledger. Returns the region key.

    Seeds from the derived legacy ledger first, so a veteran's history is
    not wiped the first time the new ledger is written. CALL BEFORE
    appending to injury_history / bumping career counters, or the seed
    would already contain this injury and double-count it. Plain dict
    of ints: rides the generic player save/load walk."""
    key = normalize_region(region, type_label, concussion)
    try:
        mem = body_part_memory(player)
        slot = mem.setdefault(key, _blank_entry())
        slot["count"] += 1
        slot["games"] += max(0, int(games or 0))
        if concussion:
            slot["concussions"] += 1
        player.body_part_memory = mem
    except Exception:
        pass
    return key


def _region_risk(region: str, slot: Dict[str, int]) -> Dict[str, Any]:
    count = int(slot.get("count", 0) or 0)
    games = int(slot.get("games", 0) or 0)
    conc = int(slot.get("concussions", 0) or 0)
    score = (18.0 * max(0, count - 1) + min(25.0, games * 0.5)
             + (20.0 if conc >= 2 else 8.0 if conc == 1 else 0.0)
             + (10.0 if count >= 3 else 0.0))
    score = max(0.0, min(100.0, score))
    if count >= 4 or conc >= 3 or score >= 75:
        flag = "chronic"
    elif count >= 3 or conc >= 2 or score >= 50:
        flag = "recurring"
    elif count >= 2 or score >= 28:
        flag = "watch"
    else:
        flag = "none"
    return {"region": region, "label": REGION_LABELS.get(region, region),
            "count": count, "games": games, "concussions": conc,
            "score": round(score, 1), "flag": flag}


def body_part_risks(player: Any) -> List[Dict[str, Any]]:
    """Per-region risk rows, worst first (only regions ever injured)."""
    rows = [_region_risk(r, s) for r, s in body_part_memory(player).items()
            if int(s.get("count", 0) or 0) > 0]
    rows.sort(key=lambda r: (FLAG_ORDER.index(r["flag"]), r["score"]),
              reverse=True)
    return rows


def injury_risk_summary(player: Any) -> Dict[str, Any]:
    """One summary: overall score/flag, worst area, flagged rows, label."""
    rows = body_part_risks(player)
    flagged = [r for r in rows if r["flag"] != "none"]
    if not rows:
        return {"score": 0.0, "flag": "none", "worst_region": "",
                "flags": [], "label": "No injury history on file"}
    score = rows[0]["score"] + sum(r["score"] for r in rows[1:3]) * 0.25
    score = round(max(0.0, min(100.0, score)), 1)
    flag = rows[0]["flag"]
    if flag == "none":
        label = "No recurring body-part concerns"
    else:
        w = rows[0]
        label = (f"{flag.capitalize()} {w['label'].lower()} risk "
                 f"({w['count']}x, {w['games']} games missed)")
    return {"score": score, "flag": flag,
            "worst_region": rows[0]["region"], "flags": flagged,
            "label": label}


def injury_value_multiplier(player: Any) -> float:
    """Trade/franchise value discount for recurrence risk (0.72..1.0)."""
    s = injury_risk_summary(player)
    if s["flag"] == "none":
        return 1.0
    return round(max(0.72, 1.0 - min(0.28, s["score"] / 100.0 * 0.30)), 3)


def contract_risk_terms(player: Any) -> Dict[str, Any]:
    """How recurrence risk bends a contract: money, term cap, medicals.

    Teams do not stop wanting the player; they shorten the commitment
    and price the missed games in. ``offer_mult`` applies to the club's
    money, ``max_term`` caps sensible years, ``medical_review`` asks for
    a full workup before term is discussed."""
    s = injury_risk_summary(player)
    flag = s["flag"]
    if flag == "none":
        return {"flag": flag, "offer_mult": 1.0, "max_term": 8,
                "medical_review": False, "label": "Clean medical file"}
    max_term = {"watch": 6, "recurring": 4, "chronic": 3}[flag]
    return {
        "flag": flag,
        "offer_mult": round(max(0.82, 1.0 - min(0.18, s["score"] / 100.0 * 0.20)), 3),
        "max_term": max_term,
        "medical_review": flag in ("recurring", "chronic"),
        "label": (f"{s['label']} — clubs will cap term near {max_term} "
                  f"years and price in missed time"),
    }


def medical_plan(player: Any, team: Any = None) -> Dict[str, Any]:
    """Medical-department read: setback odds, return ramp, workload cap.

    Elite medical staff (injury_data.medical_staff_quality) mitigates the
    setback multiplier; it cannot erase a chronic flag."""
    s = injury_risk_summary(player)
    score = s["score"]
    quality = 50.0
    if team is not None:
        try:
            from injury_data import medical_staff_quality
            quality = float(medical_staff_quality(team))
        except Exception:
            quality = 50.0
    mitigation = max(0.45, min(1.5, (100.0 - quality + 25.0) / 75.0))
    setback_mult = round(1.0 + (score / 100.0 * 0.9) * mitigation, 3) \
        if s["flag"] != "none" else 1.0
    ramp = {"none": 0, "watch": 1, "recurring": 3, "chronic": 5}[s["flag"]]
    workload = int(max(65, min(100, 100 - score * 0.35))) \
        if s["flag"] != "none" else 100
    notes = []
    if s["flag"] != "none":
        notes.append(s["label"] + ".")
        notes.append(f"Return ramp: ease back over ~{ramp} game(s); "
                     f"workload guidance {workload}% of normal.")
        if quality >= 75:
            notes.append("Elite medical staff softens the setback risk.")
        elif quality <= 30:
            notes.append("Thin medical staff makes the flag riskier.")
    return {"flag": s["flag"], "score": score, "setback_mult": setback_mult,
            "return_ramp_games": ramp, "workload_cap_pct": workload,
            "medical_quality": round(quality, 1), "notes": notes}


def recurrence_victim_weight(player: Any) -> float:
    """Victim-selection weight bump: flagged areas break down again."""
    s = injury_risk_summary(player)
    if s["flag"] in ("recurring", "chronic"):
        return round(1.0 + min(0.45, s["score"] / 100.0 * 0.5), 3)
    if s["flag"] == "watch":
        return round(1.0 + s["score"] / 100.0 * 0.15, 3)
    return 1.0


def same_region_severity_mult(player: Any, region: Any = "",
                              type_label: Any = "",
                              concussion: bool = False) -> float:
    """Absence multiplier when the SAME area goes again (prior count).

    Concussions are excluded: their repeat multiplier already lives in
    injury_data.concussion_games and must not double-count."""
    if concussion:
        return 1.0
    key = normalize_region(region, type_label, concussion)
    prior = int(body_part_memory(player).get(key, {}).get("count", 0) or 0)
    return {0: 1.0, 1: 1.08, 2: 1.16}.get(prior, 1.25)


def injury_risk_lines(player: Any, team: Any = None) -> List[str]:
    """UI-ready medical/value lines (Health tab, trade/contract cards)."""
    s = injury_risk_summary(player)
    if s["flag"] == "none":
        return []
    lines = [f"⚠ {s['label']} (risk {s['score']:.0f}/100)."]
    for r in s["flags"][1:3]:
        lines.append(f"• Also flagged: {r['label']} "
                     f"({r['flag']}, {r['count']}x).")
    terms = contract_risk_terms(player)
    lines.append(f"Market effect: value x{injury_value_multiplier(player):.2f}, "
                 f"contract money x{terms['offer_mult']:.2f}, "
                 f"sensible term cap ~{terms['max_term']} years"
                 + (", full medical review expected."
                    if terms["medical_review"] else "."))
    lines.extend(medical_plan(player, team)["notes"][1:])
    return lines


# ---------------------------------------------------------------------------
# 2. Scouting-gated role highlighting
# ---------------------------------------------------------------------------
# This game's own role taxonomy. Key attributes are the ones the role
# leans on every shift; secondary attributes round it out. Weights are
# for the fit score only -- highlighting never changes the player.

ROLES: Dict[str, Dict[str, Dict[str, Any]]] = {
    "FORWARD": {
        "play_driver": {"label": "Play-Driving Centre",
                        "key": {"passing": 3, "vision": 3, "hockey_iq": 2,
                                "puck_handling": 2, "skating": 2, "faceoffs": 1},
                        "blurb": "Runs the line through the middle."},
        "finisher": {"label": "Finishing Winger",
                     "key": {"shooting": 3, "off_the_puck": 3,
                             "shooting_accuracy": 2, "one_timer": 2,
                             "speed": 1},
                     "blurb": "Gets open and ends plays."},
        "two_way": {"label": "Two-Way Forward",
                    "key": {"defensive_awareness": 3, "hockey_iq": 2,
                            "skating": 2, "work_rate": 2, "passing": 1,
                            "faceoffs": 1},
                    "blurb": "Trusted at both ends, any matchup."},
        "checker": {"label": "Checking / Energy Forward",
                    "key": {"forechecking": 3, "checking": 2, "work_rate": 2,
                            "speed": 2, "strength": 1, "discipline": 1},
                    "blurb": "Makes shifts miserable for the other bench."},
        "net_front": {"label": "Net-Front Presence",
                      "key": {"screen_shots": 3, "strength": 3,
                              "deflections": 2, "balance": 2,
                              "puck_protection": 1},
                      "blurb": "Lives in the goalie's eyes."},
        "creator": {"label": "Creative Playmaker",
                    "key": {"passing_creativity": 3, "vision": 3,
                            "creativity": 2, "deking": 2, "passing": 2},
                    "blurb": "Sees passes other players do not."},
    },
    "DEFENSE": {
        "puck_mover": {"label": "Puck-Moving Defender",
                       "key": {"first_pass": 3, "breakout_passes": 3,
                               "skating": 2, "vision": 2, "passing": 2},
                       "blurb": "Turns retrievals into rushes."},
        "shutdown": {"label": "Shutdown Defender",
                     "key": {"defensive_awareness": 3, "defensive_positioning": 3,
                             "strength": 2, "shot_blocking": 2, "pokecheck": 1},
                     "blurb": "Eats the hardest minutes quietly."},
        "offensive_d": {"label": "Offensive Defender",
                        "key": {"shooting": 2, "passing": 3, "vision": 2,
                                "skating": 2, "offensive_positioning": 2},
                        "blurb": "A fourth forward from the point."},
        "physical_d": {"label": "Physical Defender",
                       "key": {"bodycheck": 3, "strength": 3, "checking": 2,
                               "aggressiveness": 1, "balance": 1},
                       "blurb": "Clears the crease by force."},
        "two_way_d": {"label": "Two-Way Defender",
                      "key": {"defensive_awareness": 2, "passing": 2,
                              "skating": 2, "hockey_iq": 2, "shot_blocking": 1},
                      "blurb": "No situation he cannot handle."},
    },
    "GOALIE": {
        "positional": {"label": "Positional Starter",
                       "key": {"positioning": 3, "goaltending": 3,
                               "rebound_control": 2, "anticipation": 2,
                               "focus": 1},
                       "blurb": "Square, patient, boring in the best way."},
        "athletic": {"label": "Athletic Goalie",
                     "key": {"reflexes": 3, "agility": 3, "breakaway_skill": 2,
                             "glove_hand": 2, "speed": 1},
                     "blurb": "Steals goals he has no business stopping."},
        "puck_handling_g": {"label": "Puck-Handling Goalie",
                            "key": {"puck_handling": 3, "passing": 2,
                                    "vision": 2, "positioning": 2,
                                    "decision_making": 1},
                            "blurb": "A third defenceman on dump-ins."},
    },
}


def position_group(player: Any) -> str:
    name = str(getattr(getattr(player, "primary_position", None),
                       "name", "") or "").upper()
    if "GOALIE" in name:
        return "GOALIE"
    if "DEFENSE" in name or name in ("LD", "RD", "D"):
        return "DEFENSE"
    return "FORWARD"


def role_options(player: Any) -> List[Dict[str, str]]:
    """[(key, label)]-style dicts for the role picker (always visible)."""
    return [{"key": k, "label": v["label"], "blurb": v["blurb"]}
            for k, v in ROLES[position_group(player)].items()]


def scout_coverage(report: Any = None, known: bool = False) -> str:
    """'club' | 'covered' | 'thin' | 'none' -- how well scouts know him."""
    if known:
        return "club"
    if report is None:
        return "none"
    try:
        viewings = int(getattr(report, "viewings", 0) or 0)
    except Exception:
        viewings = 0
    accuracy = str(getattr(report, "accuracy", "F") or "F").upper()
    if viewings >= 3 or (viewings >= 2 and accuracy in ("A", "B")):
        return "covered"
    if viewings >= 1:
        return "thin"
    return "none"


def _attr_label(attr: str) -> str:
    try:
        from scout_perception import attr_label
        return attr_label(attr)
    except Exception:
        return attr.replace("_", " ").title()


def role_highlight(player: Any, role_key: str, scout: Any = None,
                   report: Any = None, known: bool = False) -> Dict[str, Any]:
    """Key attributes for a chosen role, gated by scout coverage.

    Returns {role, label, coverage, locked, key_attrs, fit, fit_band,
    message}. key_attrs entries: {attr, label, weight, display} where
    display is a perceived value/range -- never a true value for an
    external player. No coverage -> locked, empty key_attrs, fit None:
    the picker works, the answer does not leak."""
    group = position_group(player)
    spec = ROLES[group].get(role_key) or next(iter(ROLES[group].values()))
    role_key = role_key if role_key in ROLES[group] else \
        next(iter(ROLES[group]))
    coverage = scout_coverage(report, known=known)
    base = {"role": role_key, "label": spec["label"], "blurb": spec["blurb"],
            "coverage": coverage}
    if coverage == "none":
        return {**base, "locked": True, "key_attrs": [], "fit": None,
                "fit_band": "",
                "message": ("No scout coverage yet — assign a scout and "
                            "get viewings before role fit can be read.")}
    # Values: club-known players read true; everyone else reads through
    # the filing scout's perception (ranged when the report is thin).
    values: Dict[str, Any] = {}
    if coverage == "club":
        for attr in spec["key"]:
            try:
                v = getattr(player, attr, None)
                if v is not None:
                    values[attr] = int(round(float(v)))
            except Exception:
                continue
    else:
        reader = scout or getattr(report, "scout", None)
        if reader is None:
            from types import SimpleNamespace
            reader = SimpleNamespace(id="staff-read", tip_record={})
        try:
            from scout_perception import perceived_attributes
            perceived = perceived_attributes(player, reader, report)
            values = {a: perceived[a] for a in spec["key"] if a in perceived}
        except Exception:
            values = {}
    key_attrs, weighted, weights = [], 0.0, 0.0
    for attr, weight in sorted(spec["key"].items(),
                               key=lambda kv: -kv[1]):
        if attr not in values:
            # Unknown key attribute: named, displayed as unknown, and
            # scored as a weak 45 so sparse files cannot inflate fit.
            key_attrs.append({"attr": attr, "label": _attr_label(attr),
                              "weight": weight, "display": "—"})
            weighted += 45.0 * weight
            weights += weight
            continue
        v = values[attr]
        center = v if isinstance(v, (int, float)) else (v[0] + v[1]) / 2.0
        display = str(int(round(v))) if isinstance(v, (int, float)) \
            else f"{v[0]}–{v[1]}"
        key_attrs.append({"attr": attr, "label": _attr_label(attr),
                          "weight": weight, "display": display})
        weighted += center * weight
        weights += weight
    fit = round(weighted / weights, 1) if weights else None
    if coverage == "thin":
        # A thin file earns a band, not a number.
        band = ("Promising" if (fit or 0) >= 72 else
                "Plausible" if (fit or 0) >= 58 else "Long shot")
        return {**base, "locked": False, "key_attrs": key_attrs,
                "fit": None, "fit_band": band,
                "message": ("Thin scout file — key areas named, reads are "
                            "ranges. More viewings sharpen the fit.")}
    return {**base, "locked": False, "key_attrs": key_attrs, "fit": fit,
            "fit_band": "", "message": spec["blurb"]}


def best_role_fit(player: Any, scout: Any = None, report: Any = None,
                  known: bool = False) -> Optional[Dict[str, Any]]:
    """Highest-fit role under the same coverage gate (None if locked)."""
    best = None
    for opt in role_options(player):
        read = role_highlight(player, opt["key"], scout, report, known)
        if read["locked"]:
            return None
        score = read["fit"] if read["fit"] is not None else \
            {"Promising": 75, "Plausible": 62, "Long shot": 45}.get(
                read["fit_band"], 0)
        if best is None or score > best[0]:
            best = (score, read)
    return best[1] if best else None


# ---------------------------------------------------------------------------
# 3a. Staff market: coach style / training fit, reputation that travels
# ---------------------------------------------------------------------------

def _num(obj: Any, name: str, default: float = 50.0) -> float:
    try:
        v = getattr(obj, name, default)
        return float(default if v is None else v)
    except Exception:
        return float(default)


def _coach_style_key(coach: Any) -> str:
    philosophy = str(getattr(coach, "coaching_philosophy", "") or "").lower()
    if philosophy:
        return {"developmental": "developer", "disciplinarian": "drill_sergeant",
                "player_coach": "players_coach", "offensive": "tactician",
                "defensive": "tactician", "balanced": "balanced"}.get(
                    philosophy, philosophy)
    try:
        from reputation_system import coach_style
        return str(coach_style(coach).get("key", "balanced"))
    except Exception:
        return "balanced"


def coach_training_fit(coach: Any, team: Any = None,
                       roster: Optional[List[Any]] = None,
                       practice_type: str = "") -> Dict[str, Any]:
    """Score a coach's style against the roster/identity he would train.

    {score 0-100, mult 0.92-1.08, label, style, reasons[]}. A developer
    behind a young bench is gold; the same coach preaching patience to a
    win-now veteran room is friction. Neutral (50 / x1.0) with no coach
    or no roster to judge against."""
    if coach is None:
        return {"score": 50.0, "mult": 1.0, "label": "No coach",
                "style": "balanced", "reasons": []}
    style = _coach_style_key(coach)
    players = list(roster if roster is not None
                   else (getattr(team, "roster", None) or []))
    score, reasons = 50.0, []
    if players:
        ages = [_num(p, "age", 27) for p in players]
        avg_age = sum(ages) / len(ages)
        young = sum(1 for a in ages if a <= 23) / len(ages)
        veteran = sum(1 for a in ages if a >= 31) / len(ages)
        morale = sum(_num(p, "morale", 65) for p in players) / len(players)
        discipline = sum(_num(p, "discipline", 60) for p in players) \
            / len(players)
        if style == "developer":
            delta = (young - 0.25) * 40 - max(0.0, veteran - 0.3) * 25
            score += delta
            reasons.append("Developer with a young roster to grow."
                           if delta > 3 else
                           "Developer preaching patience to a veteran room."
                           if delta < -3 else
                           "Development coach, mixed-age roster.")
        elif style == "drill_sergeant":
            delta = (62 - discipline) * 0.35 + (young - 0.25) * 15
            score += delta
            reasons.append("Hard hand for a loose/young room."
                           if delta > 3 else
                           "Hard hand may grate on this room."
                           if delta < -3 else "Discipline coach, steady room.")
        elif style == "players_coach":
            delta = (veteran - 0.2) * 30 + max(0.0, 60 - morale) * 0.25
            score += delta
            reasons.append("Players' coach for veterans / a fragile room."
                           if delta > 3 else "Players' coach, settled room.")
        elif style == "motivator":
            delta = max(0.0, 65 - morale) * 0.45
            score += delta
            if delta > 3:
                reasons.append("Motivator arrives when belief is low.")
        elif style == "tactician":
            tactic = str(getattr(team, "tactic_even_strength", "Balanced")
                         or "Balanced") if team is not None else "Balanced"
            if tactic != "Balanced":
                score += 6
                reasons.append(f"Tactician with a defined {tactic.lower()} "
                               "identity to drill.")
        if avg_age <= 25 and style in ("drill_sergeant", "developer"):
            score += 3
    philosophy = str(getattr(coach, "coaching_philosophy", "") or "").lower()
    tactic = str(getattr(team, "tactic_even_strength", "") or "").lower() \
        if team is not None else ""
    if philosophy and tactic:
        if (philosophy == "offensive" and "offensive" in tactic) or \
                (philosophy == "defensive" and "defensive" in tactic):
            score += 6
            reasons.append("Philosophy matches the club identity.")
        elif (philosophy == "offensive" and "defensive" in tactic) or \
                (philosophy == "defensive" and "offensive" in tactic):
            score -= 6
            reasons.append("Philosophy fights the club identity.")
    ptype = str(practice_type or "").lower()
    if ptype:
        aligned = {"developer": {"hockey_iq", "skating", "passing"},
                   "drill_sergeant": {"conditioning", "checking", "defense"},
                   "tactician": {"hockey_iq", "defense", "passing"},
                   "motivator": {"conditioning", "checking"},
                   "players_coach": {"shooting", "passing"}}.get(style, set())
        if ptype in aligned:
            score += 3
            reasons.append(f"{ptype.capitalize()} work suits his style.")
    score = max(5.0, min(95.0, score))
    mult = round(max(0.92, min(1.08, 1.0 + (score - 50.0) / 500.0)), 3)
    label = ("Excellent fit" if score >= 68 else "Good fit" if score >= 57
             else "Workable fit" if score >= 44 else "Poor fit")
    return {"score": round(score, 1), "mult": mult, "label": label,
            "style": style, "reasons": reasons}


def stamp_staff_departure(staff: Any, from_team: Any = "",
                          reason: str = "") -> Dict[str, Any]:
    """Stamp a staffer's travelling portfolio as he leaves a club.

    Reputation is a career asset: the market remembers his peak standing,
    where he has worked and any controversy, even if the next club's
    internal standing starts cold. Plain data; generic save walk."""
    try:
        portfolio = getattr(staff, "reputation_portfolio", None)
        if not isinstance(portfolio, dict):
            portfolio = {}
        rep = max(_num(staff, "reputation", 0),
                  _num(staff, "career_reputation", 0))
        portfolio["peak_reputation"] = int(max(
            rep, float(portfolio.get("peak_reputation", 0) or 0)))
        portfolio["controversy_peak"] = int(max(
            _num(staff, "controversy", 0),
            float(portfolio.get("controversy_peak", 0) or 0)))
        club = str(getattr(from_team, "team_name", from_team) or "")
        clubs = list(portfolio.get("clubs", []) or [])
        if club and club not in clubs:
            clubs.append(club)
        portfolio["clubs"] = clubs[-8:]
        departures = list(portfolio.get("departures", []) or [])
        departures.append({"from": club, "reason": str(reason or ""),
                           "reputation": int(rep)})
        portfolio["departures"] = departures[-8:]
        staff.reputation_portfolio = portfolio
        return portfolio
    except Exception:
        return {}


def travelling_reputation(staff: Any) -> float:
    """Market reputation that follows a staffer between clubs (0-100)."""
    current = max(_num(staff, "reputation", 0),
                  _num(staff, "career_reputation", 0))
    portfolio = getattr(staff, "reputation_portfolio", None) or {}
    peak = 0.0
    if isinstance(portfolio, dict):
        try:
            peak = float(portfolio.get("peak_reputation", 0) or 0)
        except Exception:
            peak = 0.0
    # Yesterday's peak still prices today, slightly faded.
    rep = max(current, peak * 0.92)
    # A winning record travels too.
    try:
        record = getattr(staff, "career_record", None) or []
        wins = sum(int(r.get("w", 0) or 0) for r in record
                   if isinstance(r, dict))
        games = sum(int(r.get("w", 0) or 0) + int(r.get("l", 0) or 0)
                    + int(r.get("otl", 0) or 0)
                    for r in record if isinstance(r, dict))
        if games >= 82:
            rep = max(rep, min(95.0, 50.0 + (wins / games - 0.5) * 150.0))
    except Exception:
        pass
    controversy = _num(staff, "controversy", 0)
    if isinstance(portfolio, dict):
        try:
            controversy = max(controversy,
                              float(portfolio.get("controversy_peak", 0) or 0)
                              * 0.6)
        except Exception:
            pass
    return round(max(0.0, min(100.0, rep - controversy * 0.15)), 1)


def staff_market_profile(staff: Any, team: Any = None,
                         base_ask: Optional[float] = None) -> Dict[str, Any]:
    """Market read on a staffer: travelling rep, demand, ask, term, fit.

    ``ask_mult`` bends whatever base ask the market already computes;
    with ``base_ask`` supplied, ``adjusted_ask`` is rounded to $25k like
    the rest of the staff market. Fit premium only when a destination
    team is supplied -- the same coach is worth more to the right room."""
    rep = travelling_reputation(staff)
    fit = coach_training_fit(staff, team=team) if team is not None else None
    ask_mult = 0.85 + (rep / 100.0) * 0.45
    if fit is not None:
        ask_mult *= 1.0 + max(-0.06, min(0.10, (fit["score"] - 50.0) / 300.0))
    ask_mult = round(max(0.80, min(1.40, ask_mult)), 3)
    demand = ("High demand" if rep >= 75 else "In demand" if rep >= 60
              else "Available" if rep >= 40 else "Quiet market")
    term = 4 if rep >= 75 else 3 if rep >= 55 else 2
    portfolio = getattr(staff, "reputation_portfolio", None) or {}
    clubs = list(portfolio.get("clubs", []) or []) \
        if isinstance(portfolio, dict) else []
    out: Dict[str, Any] = {
        "travelling_reputation": rep, "demand": demand,
        "ask_mult": ask_mult, "recommended_term": term,
        "fit": fit, "prior_clubs": clubs,
        "label": (f"{demand}: travelling reputation {rep:.0f}/100"
                  + (f", ex-{clubs[-1]}" if clubs else "")
                  + (f"; {fit['label'].lower()} for this roster "
                     f"({fit['score']:.0f}/100)" if fit else "")),
    }
    if base_ask:
        raw = float(base_ask) * ask_mult
        out["adjusted_ask"] = int(round(raw / 25_000.0) * 25_000)
    return out


def staff_market_lines(staff: Any, team: Any = None) -> List[str]:
    """UI-ready market/fit lines for the staff card."""
    profile = staff_market_profile(staff, team=team)
    lines = [f"Market: {profile['label']}.",
             f"Ask pressure x{profile['ask_mult']:.2f}; "
             f"sensible term ~{profile['recommended_term']} years."]
    if profile["fit"]:
        lines.extend(profile["fit"]["reasons"][:2])
    return lines


# ---------------------------------------------------------------------------
# 3b. Board / media pressure (memory ledger lives on BoardSystem)
# ---------------------------------------------------------------------------

def board_pressure(board: Any) -> Dict[str, Any]:
    """Pressure index from confidence, media heat and board memory.

    {index 0-100, label, drivers[]}. The board remembers: warnings,
    refused patience asks and a run of negative memory entries all keep
    pressure up even after one good week."""
    if board is None:
        return {"index": 0.0, "label": "Secure", "drivers": []}
    confidence = _num(board, "confidence", 60)
    heat = _num(board, "media_heat", 0)
    warnings = int(_num(board, "warnings_given", 0))
    refusals = int(_num(board, "patience_refusals", 0))
    memory = getattr(board, "patience_memory", None) or []
    recent = [m for m in memory[-6:] if isinstance(m, dict)]
    trend = sum(float(m.get("delta", 0) or 0) for m in recent)
    index = ((100.0 - confidence) * 0.55 + heat * 0.30
             + min(12.0, warnings * 4.0) + min(9.0, refusals * 3.0)
             + max(0.0, -trend) * 0.35)
    index = round(max(0.0, min(100.0, index)), 1)
    label = ("Crisis" if index >= 70 else "Pressured" if index >= 50
             else "Watched" if index >= 32 else "Secure")
    drivers = []
    if confidence < 40:
        drivers.append(f"Board confidence {confidence:.0f}/100")
    if heat >= 55:
        drivers.append(f"Media heat {heat:.0f}/100")
    if warnings:
        drivers.append(f"{warnings} formal warning(s) this season")
    if refusals:
        drivers.append(f"{refusals} patience request(s) refused")
    if trend <= -8:
        drivers.append("Recent board memory is negative")
    return {"index": index, "label": label, "drivers": drivers,
            "media_heat": round(heat, 1)}


# ---------------------------------------------------------------------------
# 3c. Staff chairs: one HC / one GM per assignment
# ---------------------------------------------------------------------------

_UNIQUE_CHAIRS = ("Head Coach", "General Manager")


def _chair_key(staff: Any):
    role = getattr(staff, "role", None)
    role_value = str(getattr(role, "value", role) or "")
    if role_value not in _UNIQUE_CHAIRS:
        return None
    assignment = str(getattr(staff, "assignment", "") or "nhl").lower()
    return (role_value, assignment)


def _chair_rank(staff: Any):
    """Who keeps the chair: longest contract, then experience, then
    salary -- deterministic, no RNG. The incumbent with the real
    deal stays; the duplicate hire leaves."""
    return (float(_num(staff, "contract_years", 0)
                  or _num(staff, "years_remaining", 0)),
            float(_num(staff, "experience", 0)),
            float(_num(staff, "salary", 0)))


def dedupe_staff_chairs(team: Any) -> List[Any]:
    """Remove duplicate Head Coach / General Manager chairs.

    One chair per (role, assignment): an NHL head coach plus an
    AHL-assignment head coach on the same staff list is by design
    and is kept; two NHL head coaches is accumulation damage
    (lane A: 14 clubs carried 2-3 NHL HCs after two seasons of AI
    clean-house hires). Returns the removed staffers so the caller
    can park them in the free-agent staff pool -- nobody is
    deleted. Idempotent; never raises."""
    removed: List[Any] = []
    try:
        staff = getattr(team, "staff", None)
        if not isinstance(staff, list) or not staff:
            return removed
        keepers: Dict[Any, Any] = {}
        for member in staff:
            key = _chair_key(member)
            if key is None:
                continue
            current = keepers.get(key)
            if current is None or _chair_rank(member) > _chair_rank(current):
                if current is not None:
                    removed.append(current)
                keepers[key] = member
            else:
                removed.append(member)
        if removed:
            removed_ids = {id(m) for m in removed}
            team.staff = [m for m in staff if id(m) not in removed_ids]
            for member in removed:
                stamp_staff_departure(
                    member, from_team=team,
                    reason="duplicate chair deduped")
    except Exception:
        return removed
    return removed
