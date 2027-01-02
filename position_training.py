"""Positional familiarity and position training.

Players have familiarity (0-100) with each position. Playing out of
position applies a scaled performance modifier -- a RW filling in at LW
(80 familiarity) is barely affected, while a D-man at LW (35 familiarity)
takes a real hit.

Base familiarity by positional relationship:
  Same position:              100
  LW <-> RW (wings):           80
  LD <-> RD:                   75
  D (generic) <-> LD/RD:       85
  C <-> LW/RW (wing to center): 65  (faceoffs are specialized)
  F <-> D (forward to defense): 35
  Any skater <-> G:              5  (essentially cannot play)

Players can train new positions via practice. Familiarity gains:
  - Faster when young, high hockey IQ, good coaching
  - Diminishing returns as familiarity approaches 100
  - Cannot exceed 100; primary position is always 100

The modifier curve: performance_mult = 0.70 + 0.30 * (fam/100)^0.7
  fam=100 -> 1.00x (no penalty)
  fam= 80 -> 0.96x (wing swap, barely noticeable)
  fam= 65 -> 0.92x (wing to center, moderate)
  fam= 35 -> 0.84x (forward to D, significant)
  fam=  5 -> 0.74x (skater in net, disaster -- but won't happen)
"""

import math
import re
from enum import Enum


# Base familiarity for each (from_pos, to_pos) pair.
# Keys are position value strings: 'C', 'LW', 'RW', 'LD', 'RD', 'D', 'G'.
_BASE_FAMILIARITY = {
    # Same position
    ('C', 'C'): 100, ('LW', 'LW'): 100, ('RW', 'RW'): 100,
    ('LD', 'LD'): 100, ('RD', 'RD'): 100, ('D', 'D'): 100,
    ('G', 'G'): 100,
    # Wing swaps (easiest)
    ('LW', 'RW'): 80, ('RW', 'LW'): 80,
    # Defense side swaps
    ('LD', 'RD'): 75, ('RD', 'LD'): 75,
    # Generic D to specific side
    ('D', 'LD'): 85, ('D', 'RD'): 85,
    ('LD', 'D'): 85, ('RD', 'D'): 85,
    # Center <-> Wing (faceoff specialization makes this harder)
    ('C', 'LW'): 65, ('C', 'RW'): 65,
    ('LW', 'C'): 65, ('RW', 'C'): 65,
    # Forward <-> Defense (biggest skater jump)
    ('C', 'LD'): 35, ('C', 'RD'): 35, ('C', 'D'): 35,
    ('LW', 'LD'): 35, ('LW', 'RD'): 35, ('LW', 'D'): 35,
    ('RW', 'LD'): 35, ('RW', 'RD'): 35, ('RW', 'D'): 35,
    ('LD', 'C'): 35, ('LD', 'LW'): 35, ('LD', 'RW'): 35,
    ('RD', 'C'): 35, ('RD', 'LW'): 35, ('RD', 'RW'): 35,
    ('D', 'C'): 35, ('D', 'LW'): 35, ('D', 'RW'): 35,
}


_POS_ALIASES = {
    "CENTER": "C", "CENTRE": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
    "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD", "DEFENSE": "D",
    "DEFENCE": "D", "GOALIE": "G", "GOALTENDER": "G", "FORWARD": "F",
}


_POS_KEYS = {}


def _pos_key(pos):
    """Normalize a position to its string key ('C', 'LW', ..., 'G').

    Accepts the PlayerPosition enum (value 'LW'), enum-like stubs
    carrying only .name ('LEFT_WING'), plain strings in either
    spelling, and None (-> '').  The old version str()'d a name-only
    stub into its repr, so every familiarity lookup for such a player
    fell through to the unknown-pair default."""
    if pos is None:
        return ""
    # Strings and enum members always normalize the same way.
    fixed = type(pos) is str or isinstance(pos, Enum)
    if fixed and pos in _POS_KEYS:
        return _POS_KEYS[pos]
    v = getattr(pos, "value", None)
    if v is None:
        v = getattr(pos, "name", None)
    if v is None:
        v = pos
    v = str(v).strip().upper()
    key = _POS_ALIASES.get(v, v)
    if fixed:
        _POS_KEYS[pos] = key
    return key


def base_familiarity(from_pos, to_pos):
    """Base familiarity when playing to_pos with from_pos as primary."""
    fk = _pos_key(from_pos)
    tk = _pos_key(to_pos)
    if fk == tk:
        return 100
    # Goalie <-> skater: essentially zero
    if 'G' in (fk, tk):
        return 5
    return _BASE_FAMILIARITY.get((fk, tk), 30)


def get_familiarity(player, position):
    """Player's familiarity (0-100) with a position.
    Checks trained familiarity first, falls back to base."""
    tk = _pos_key(position)
    try:
        primary = _pos_key(getattr(player, 'primary_position', None))
    except Exception:
        primary = None
    if tk == primary:
        return 100
    # Generic group slots (PK forward, PP/PK defense): any member of
    # the group is natural there; the other group pays the F<->D rate.
    if tk == "F" and primary in ("LW", "C", "RW", "F"):
        return 100
    if tk == "D" and primary in ("LD", "RD", "D"):
        return 100
    # Trained familiarity dict (populated by position training)
    fam = None
    try:
        trained = getattr(player, 'position_familiarity', None) or {}
        if tk in trained:
            fam = max(0, min(100, float(trained[tk])))
    except Exception:
        pass
    if fam is None:
        # Generic slot for the other group: representative position.
        fam = base_familiarity(primary, {"F": "LW", "D": "LD"}.get(tk, tk))
    # A listed secondary position is a real, playable second home
    # (NHL14-style C/LW): small penalty, never the full OOP rate.
    # It only ever raises familiarity, and never for goalie swaps.
    try:
        for sec in getattr(player, "secondary_positions", None) or []:
            if _pos_key(sec) == tk and "G" not in (primary, tk):
                fam = max(fam, 85.0)
                break
    except Exception:
        pass
    return fam


def performance_modifier(player, position):
    """Scaled performance multiplier for playing a position.
    1.0 = no penalty. Scales smoothly with familiarity."""
    fam = get_familiarity(player, position)
    # Curve: 0.70 + 0.30 * (fam/100)^0.7
    # fam=100 -> 1.00, fam=80 -> 0.96, fam=65 -> 0.92,
    # fam=35 -> 0.84, fam=5 -> 0.74
    return 0.70 + 0.30 * math.pow(max(0, fam) / 100.0, 0.7)


def trained_today(player, on_date=None):
    """True when he already had his one position session this game day."""
    return (on_date is not None
            and getattr(player, "last_position_training", "")
            == str(on_date)[:10])


def train_position(player, target_pos, coaching_quality=50, on_date=None):
    """One training session toward a new position.

    With on_date (the game date), one session per player per day.
    Returns (new_familiarity, gained_this_session).
    Gains scale with age (young faster), hockey IQ, coaching,
    and diminish as familiarity approaches 100."""
    tk = _pos_key(target_pos)
    try:
        primary = _pos_key(getattr(player, 'primary_position', None))
    except Exception:
        primary = None
    if tk == primary:
        return 100, 0.0  # Already native

    current = get_familiarity(player, tk)
    if "G" in (tk, primary):
        return current, 0.0  # nobody learns to be a goalie, or stops
    if current >= 99.5:
        return 100.0, 0.0
    if trained_today(player, on_date):
        return current, 0.0
    try:
        age = int(getattr(player, 'age', 25) or 25)
    except Exception:
        age = 25
    try:
        iq = float(getattr(player, 'hockey_iq',
                           getattr(player, 'offensive_awareness', 50)) or 50)
    except Exception:
        iq = 50.0
    try:
        coach_q = float(coaching_quality or 50)
    except Exception:
        coach_q = 50.0

    # Base gain: 2-6 points per session
    base = 2.0 + (coach_q / 100.0) * 2.0 + (iq / 100.0) * 2.0
    # Young players learn faster
    if age <= 22:
        base *= 1.5
    elif age <= 25:
        base *= 1.25
    elif age >= 32:
        base *= 0.6
    elif age >= 29:
        base *= 0.8
    # Diminishing returns: harder to go from 80->90 than 30->40
    headroom = (100.0 - current) / 100.0
    gain = base * (0.3 + 0.7 * headroom)

    new_fam = min(100.0, current + gain)
    # Persist trained familiarity
    try:
        if not hasattr(player, 'position_familiarity') or \
                player.position_familiarity is None:
            player.position_familiarity = {}
        player.position_familiarity[tk] = new_fam
        if on_date is not None:
            player.last_position_training = str(on_date)[:10]
    except Exception:
        pass
    return new_fam, new_fam - current


def start_position_training(player, target_pos):
    """He works on this position once a week until he knows it or is told
    to stop."""
    player.position_training_target = _pos_key(target_pos)
    # The daily practice tick only runs once somebody has a history.
    import importlib
    importlib.import_module("enhanced_practice_system").PracticeEngine(
        ).get_player_history(getattr(player, "id", None))


def stop_position_training(player):
    player.position_training_target = ""


def run_weekly_position_training(players_and_teams, today):
    """One session for every (player, team) with a target whose last one was
    a week or more ago. Returns how many ran."""
    from datetime import date
    if today is None:
        return 0
    ran = 0
    for player, team in players_and_teams:
        target = getattr(player, "position_training_target", "")
        if not target or getattr(player, "is_injured", False):
            continue
        if target not in eligible_training_positions(player):
            stop_position_training(player)
            continue
        last = str(getattr(player, "last_position_training", "") or "")[:10]
        if last and (date.fromisoformat(str(today)[:10])
                     - date.fromisoformat(last)).days < 7:
            continue
        from coach_practice import position_teaching
        known, _gain = train_position(player, target,
                                      position_teaching(team), on_date=today)
        ran += 1
        if known >= 99.5:
            stop_position_training(player)
    return ran


def eligible_training_positions(player):
    """Positions a player can realistically train (not goalie swaps)."""
    try:
        primary = _pos_key(getattr(player, 'primary_position', None))
    except Exception:
        return []
    if primary == 'G':
        return []  # Goalies don't train skater positions
    # Skaters can train any skater position
    return ['C', 'LW', 'RW', 'LD', 'RD']


# ---------------------------------------------------------------------------
# Canonical lineup slots: ONE spelling every sim path reads.
#
# team.lineup exists in three spellings (native editor LW1/C1/D1/G1/
# PP1_LW, sim-flat F1_LW/D1_L/PP1_F_LW, nested Forwards/Defense/
# Goalies/PP1{...}) and usually carries several at once.  The OOP
# penalty used to be read off whichever key came first in dict order
# and only understood sim-flat ES keys, so a Lines-editor save
# (native keys first) returned factor 1.0 for every player -- the
# penalty existed on paper and was consumed almost nowhere.
# canonical_lineup_slots() resolves every spelling to one slot map:
#   ES  LW1 C1 RW1 .. LW4 C4 RW4, D1..D6, G1 G2
#   PP  PP1_LW PP1_C PP1_RW PP1_D1 PP1_D2 (x2)
#   PK  PK1_F1 PK1_F2 PK1_D1 PK1_D2 (x2)
# When representations disagree (stale save), the spelling the
# engines historically dressed wins: sim-flat for ES, nested for
# PP/PK; native fills only still-empty slots.  Pure, never raises.
# ---------------------------------------------------------------------------

ES_SLOTS = tuple(
    [f"{pos}{n}" for n in range(1, 5) for pos in ("LW", "C", "RW")]
    + [f"D{n}" for n in range(1, 7)] + ["G1", "G2"])
PP_SLOTS = tuple(
    [f"PP{u}_{pos}" for u in (1, 2) for pos in ("LW", "C", "RW", "D1", "D2")])
PK_SLOTS = tuple(
    [f"PK{u}_{pos}" for u in (1, 2) for pos in ("F1", "F2", "D1", "D2")])
ALL_SLOTS = ES_SLOTS + PP_SLOTS + PK_SLOTS


# Precompiled slot-spelling patterns (lane7 perf): slot_position /
# _nested_slot / _sim_flat_key ran re.match with a literal pattern on
# every call -- 95.5M re.match calls in a 10-day regular-season
# profile, ~50% of day-advance CPU via canonical_lineup_slots.
_RE_SLOT_ST_F = re.compile(r"^(?:PP|PK)\d+_(?:F_)?(LW|C|RW)$")
_RE_SLOT_ST_GENERIC_F = re.compile(r"^(?:PP|PK)\d+_F\d+$")
_RE_SLOT_ST_D = re.compile(r"^(?:PP|PK)\d+_D(?:(\d+)|_([LR]))$")
_RE_SLOT_FLAT_F = re.compile(r"^F\d+_(LW|C|RW)$")
_RE_SLOT_FLAT_D = re.compile(r"^D\d+_([LR])$")
_RE_SLOT_ES_F = re.compile(r"^(LW|C|RW)\d+$")
_RE_SLOT_ES_D = re.compile(r"^D(\d+)$")
_RE_SLOT_G = re.compile(r"^G\d+$")
_RE_NESTED_F = re.compile(r"^(LW|C|RW)(\d)$")
_RE_NESTED_D = re.compile(r"^D(\d)$")
_RE_NESTED_G = re.compile(r"^G(\d)$")
_RE_NESTED_ST = re.compile(r"^(PP|PK)(\d)_(.+)$")
_RE_FLAT_F = re.compile(r"^(LW|C|RW)(\d)$")
_RE_FLAT_D = re.compile(r"^D(\d)$")
_RE_FLAT_PP_F = re.compile(r"^(PP\d)_(LW|C|RW)$")
_RE_FLAT_ST_D = re.compile(r"^((?:PP|PK)\d)_D(\d)$")


def slot_position(slot_id):
    """Position key for any slot spelling, or None if unrecognized.

    'LW1'/'F1_LW'/'PP1_LW'/'PP1_F_LW' -> 'LW'; 'D3'/'D2_L'/'PP1_D1'
    -> 'LD' (odd = left side), 'D4'/'PP1_D2' -> 'RD'; 'PK1_F1' -> 'F'
    (generic forward); 'G1' -> 'G'."""
    s = str(slot_id or "").strip().upper()
    m = _RE_SLOT_ST_F.match(s)
    if m:
        return m.group(1)
    m = _RE_SLOT_ST_GENERIC_F.match(s)
    if m:
        return "F"
    m = _RE_SLOT_ST_D.match(s)
    if m:
        if m.group(2):
            return "LD" if m.group(2) == "L" else "RD"
        return "LD" if int(m.group(1)) % 2 else "RD"
    m = _RE_SLOT_FLAT_F.match(s)
    if m:
        return m.group(1)
    m = _RE_SLOT_FLAT_D.match(s)
    if m:
        return "LD" if m.group(1) == "L" else "RD"
    m = _RE_SLOT_ES_F.match(s)
    if m:
        return m.group(1)
    m = _RE_SLOT_ES_D.match(s)
    if m:
        return "LD" if int(m.group(1)) % 2 else "RD"
    if _RE_SLOT_G.match(s):
        return "G"
    if s in ("LW", "C", "RW", "LD", "RD", "D", "F", "G"):
        return s
    return None


def _nested_slot(lineup, slot):
    """Player for a canonical slot from the nested spelling, or None."""
    # Fast path (lane7 perf): canonical slots resolve through the
    # static _SLOT_PLAN table -- no regex. Non-canonical spellings
    # keep the original regex path below, byte-for-byte semantics.
    if isinstance(slot, str):
        entry = _SLOT_PLAN.get(slot)
        if entry is not None:
            return _nested_from_plan(lineup, entry[2])
    try:
        m = _RE_NESTED_F.match(slot)
        if m:
            rows = lineup.get("Forwards") or lineup.get("forwards") or []
            row = rows[int(m.group(2)) - 1]
            return row[("LW", "C", "RW").index(m.group(1))]
        m = _RE_NESTED_D.match(slot)
        if m:
            rows = (lineup.get("Defense") or lineup.get("Defence")
                    or lineup.get("defense") or [])
            n = int(m.group(1))
            return rows[(n - 1) // 2][(n - 1) % 2]
        m = _RE_NESTED_G.match(slot)
        if m:
            rows = lineup.get("Goalies") or lineup.get("goalies") or []
            return rows[int(m.group(1)) - 1]
        m = _RE_NESTED_ST.match(slot)
        if m:
            unit = lineup.get(m.group(1) + m.group(2))
            if not isinstance(unit, dict):
                return None
            fw = unit.get("Forwards") or []
            df = unit.get("Defense") or unit.get("Defence") or []
            tail = m.group(3)
            if tail in ("LW", "C", "RW"):
                return fw[("LW", "C", "RW").index(tail)]
            if tail.startswith("F"):
                return fw[int(tail[1:]) - 1]
            if tail.startswith("D"):
                return df[int(tail[1:]) - 1]
    except Exception:
        return None
    return None


def _sim_flat_key(slot):
    """Sim-flat spelling of a canonical slot (None if identical)."""
    if isinstance(slot, str):
        entry = _SLOT_PLAN.get(slot)
        if entry is not None:
            return entry[0]
    m = _RE_FLAT_F.match(slot)
    if m:
        return f"F{m.group(2)}_{m.group(1)}"
    m = _RE_FLAT_D.match(slot)
    if m:
        n = int(m.group(1))
        return f"D{(n + 1) // 2}_{'L' if n % 2 else 'R'}"
    m = _RE_FLAT_PP_F.match(slot)
    if m:
        return f"{m.group(1)}_F_{m.group(2)}"
    m = _RE_FLAT_ST_D.match(slot)
    if m:
        return f"{m.group(1)}_D_{'L' if int(m.group(2)) % 2 else 'R'}"
    return None


def _nested_plan_for(slot):
    """Static nested-lookup descriptor for a canonical slot.

    Derived with the same regexes _nested_slot's fallback uses, so
    the table cannot disagree with the regex path for ALL_SLOTS.
    ('F', row, col) / ('D', pair, side) / ('G', idx) /
    ('ST', unit_key, 'F'|'D', idx)."""
    m = _RE_NESTED_F.match(slot)
    if m:
        return ("F", int(m.group(2)) - 1,
                ("LW", "C", "RW").index(m.group(1)))
    m = _RE_NESTED_D.match(slot)
    if m:
        n = int(m.group(1))
        return ("D", (n - 1) // 2, (n - 1) % 2)
    m = _RE_NESTED_G.match(slot)
    if m:
        return ("G", int(m.group(1)) - 1)
    m = _RE_NESTED_ST.match(slot)
    if m:
        tail = m.group(3)
        if tail in ("LW", "C", "RW"):
            return ("ST", m.group(1) + m.group(2), "F",
                    ("LW", "C", "RW").index(tail))
        if tail.startswith("F"):
            return ("ST", m.group(1) + m.group(2), "F",
                    int(tail[1:]) - 1)
        return ("ST", m.group(1) + m.group(2), "D", int(tail[1:]) - 1)
    return None


def _nested_from_plan(lineup, plan):
    """_nested_slot via a static plan; same reads, same
    exception-to-None contract as the regex path. A word where a line
    belongs is no line: its letters are not players."""
    try:
        kind = plan[0]
        if kind == "F":
            rows = lineup.get("Forwards") or lineup.get("forwards") or []
            row = rows[plan[1]]
            return None if row.__class__ is str else row[plan[2]]
        if kind == "D":
            rows = (lineup.get("Defense") or lineup.get("Defence")
                    or lineup.get("defense") or [])
            row = rows[plan[1]]
            return None if row.__class__ is str else row[plan[2]]
        if kind == "G":
            rows = lineup.get("Goalies") or lineup.get("goalies") or []
            return rows[plan[1]]
        unit = lineup.get(plan[1])
        if not isinstance(unit, dict):
            return None
        fw = unit.get("Forwards") or []
        df = unit.get("Defense") or unit.get("Defence") or []
        return fw[plan[3]] if plan[2] == "F" else df[plan[3]]
    except Exception:
        return None


# Static per-slot plan (lane7 perf): slot -> (sim_flat_key, is_st,
# nested_plan). Built once at import from the regex definitions
# above; canonical_lineup_slots previously re-derived the flat key
# and nested lookup with up to 8 re.match calls per slot per call
# (38 slots x ~474k calls in 10 sim days). _SLOT_PLAN is referenced
# by _nested_slot/_sim_flat_key fast paths defined above it -- they
# only run after module load completes.
_SLOT_PLAN = {}
for _slot in ALL_SLOTS:
    _flat = None
    _m = _RE_FLAT_F.match(_slot)
    if _m:
        _flat = f"F{_m.group(2)}_{_m.group(1)}"
    else:
        _m = _RE_FLAT_D.match(_slot)
        if _m:
            _n = int(_m.group(1))
            _flat = f"D{(_n + 1) // 2}_{'L' if _n % 2 else 'R'}"
        else:
            _m = _RE_FLAT_PP_F.match(_slot)
            if _m:
                _flat = f"{_m.group(1)}_F_{_m.group(2)}"
            else:
                _m = _RE_FLAT_ST_D.match(_slot)
                if _m:
                    _flat = (f"{_m.group(1)}_D_"
                             f"{'L' if int(_m.group(2)) % 2 else 'R'}")
    _SLOT_PLAN[_slot] = (_flat, _slot.startswith(("PP", "PK")),
                         _nested_plan_for(_slot))
_SLOT_PLAN_ITEMS = tuple(
    (slot, _SLOT_PLAN[slot][0], _SLOT_PLAN[slot][1],
     _SLOT_PLAN[slot][2]) for slot in ALL_SLOTS)
ALL_SLOTS_SET = frozenset(ALL_SLOTS)
del _slot, _flat, _m, _n


def canonical_lineup_slots(lineup):
    """{canonical slot: player} for any lineup spelling; {} if none."""
    if not isinstance(lineup, dict) or not lineup:
        return {}
    out = {}
    get = lineup.get
    for slot, flat, is_st, plan in _SLOT_PLAN_ITEMS:
        player = None
        if is_st:
            # GameSim dressed the nested ST unit; editor flat keys
            # (native + sim) agree with each other when nested absent.
            candidates = (_nested_from_plan(lineup, plan),
                          get(flat) if flat else None,
                          get(slot))
        else:
            # Engines dressed sim-flat first, nested second; the
            # native editor keys are display/load-back spelling.
            candidates = (get(flat) if flat else None,
                          _nested_from_plan(lineup, plan),
                          get(slot))
        for cand in candidates:
            if cand is not None:
                player = cand
                break
        if player is not None:
            out[slot] = player
    return out


def canonical_slot_player(lineup, slot):
    """Player at one canonical slot, or None.

    Exactly ``canonical_lineup_slots(lineup).get(slot)`` -- same
    spelling precedence, same candidate evaluation order -- without
    resolving the other 37 slots. The sim's _lineup_player read one
    slot per call and paid the full 38-slot rebuild (~369k calls in
    10 sim days). Non-canonical slots fall back to the full map."""
    if not isinstance(lineup, dict) or not lineup:
        return None
    entry = _SLOT_PLAN.get(slot) if isinstance(slot, str) else None
    if entry is None:
        return canonical_lineup_slots(lineup).get(slot)
    flat, is_st, plan = entry
    if is_st:
        candidates = (_nested_from_plan(lineup, plan),
                      lineup.get(flat) if flat else None,
                      lineup.get(slot))
    else:
        candidates = (lineup.get(flat) if flat else None,
                      _nested_from_plan(lineup, plan),
                      lineup.get(slot))
    for cand in candidates:
        if cand is not None:
            return cand
    return None


def _same_player(a, b):
    if a is b:
        return True
    aid, bid = getattr(a, "id", None), getattr(b, "id", None)
    return aid is not None and bid is not None and aid == bid


def player_slot(player, lineup, situation=None):
    """Canonical slot `player` occupies, or None.

    situation 'PP'/'PK' prefers that unit's slot and falls back to
    the ES slot (a topped-up ES skater on the PP still carries his
    ES designation); 'ES' reads ES/goalie slots only; None reads ES
    first, then PP, then PK."""
    slots = canonical_lineup_slots(lineup)
    if not slots or player is None:
        return None
    sit = str(situation or "").upper()
    if sit == "PP":
        order = PP_SLOTS + ES_SLOTS
    elif sit == "PK":
        order = PK_SLOTS + ES_SLOTS
    elif sit == "ES":
        order = ES_SLOTS
    else:
        order = ES_SLOTS + PP_SLOTS + PK_SLOTS
    for slot in order:
        occupant = slots.get(slot)
        if occupant is not None and _same_player(occupant, player):
            return slot
    return None


def oop_factor(player, lineup, situation=None):
    """OOP performance multiplier from the player's designated slot.

    1.0 when the player has no designated slot (auto-filled cover
    with no designation is not penalized for a slot nobody gave
    him) or is in his natural/secondary position."""
    slot = player_slot(player, lineup, situation)
    if slot is None:
        return 1.0
    pos = slot_position(slot)
    if pos is None:
        return 1.0
    return performance_modifier(player, pos)


def designated_goalie(lineup):
    """The G1-designated player in any spelling, or None."""
    return canonical_lineup_slots(lineup).get("G1")
