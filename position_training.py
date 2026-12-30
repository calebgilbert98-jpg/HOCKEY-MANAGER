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
  fam= 80 -> 0.95x (wing swap, barely noticeable)
  fam= 65 -> 0.90x (wing to center, moderate)
  fam= 35 -> 0.79x (forward to D, significant)
  fam=  5 -> 0.72x (skater in net, disaster -- but won't happen)
"""

import math
import re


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


def _pos_key(pos):
    """Normalize a position to its string key ('C', 'LW', ..., 'G').

    Accepts the PlayerPosition enum (value 'LW'), enum-like stubs
    carrying only .name ('LEFT_WING'), plain strings in either
    spelling, and None (-> '').  The old version str()'d a name-only
    stub into its repr, so every familiarity lookup for such a player
    fell through to the unknown-pair default."""
    if pos is None:
        return ""
    v = getattr(pos, "value", None)
    if v is None:
        v = getattr(pos, "name", None)
    if v is None:
        v = pos
    v = str(v).strip().upper()
    return _POS_ALIASES.get(v, v)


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
    # fam=100 -> 1.00, fam=80 -> 0.95, fam=65 -> 0.90,
    # fam=35 -> 0.79, fam=5 -> 0.72
    return 0.70 + 0.30 * math.pow(max(0, fam) / 100.0, 0.7)


def train_position(player, target_pos, coaching_quality=50):
    """One training session toward a new position.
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
    if current >= 99.5:
        return 100.0, 0.0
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
    except Exception:
        pass
    return new_fam, new_fam - current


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


def slot_position(slot_id):
    """Position key for any slot spelling, or None if unrecognized.

    'LW1'/'F1_LW'/'PP1_LW'/'PP1_F_LW' -> 'LW'; 'D3'/'D2_L'/'PP1_D1'
    -> 'LD' (odd = left side), 'D4'/'PP1_D2' -> 'RD'; 'PK1_F1' -> 'F'
    (generic forward); 'G1' -> 'G'."""
    s = str(slot_id or "").strip().upper()
    m = re.match(r"^(?:PP|PK)\d+_(?:F_)?(LW|C|RW)$", s)
    if m:
        return m.group(1)
    m = re.match(r"^(?:PP|PK)\d+_F\d+$", s)
    if m:
        return "F"
    m = re.match(r"^(?:PP|PK)\d+_D(?:(\d+)|_([LR]))$", s)
    if m:
        if m.group(2):
            return "LD" if m.group(2) == "L" else "RD"
        return "LD" if int(m.group(1)) % 2 else "RD"
    m = re.match(r"^F\d+_(LW|C|RW)$", s)
    if m:
        return m.group(1)
    m = re.match(r"^D\d+_([LR])$", s)
    if m:
        return "LD" if m.group(1) == "L" else "RD"
    m = re.match(r"^(LW|C|RW)\d+$", s)
    if m:
        return m.group(1)
    m = re.match(r"^D(\d+)$", s)
    if m:
        return "LD" if int(m.group(1)) % 2 else "RD"
    if re.match(r"^G\d+$", s):
        return "G"
    if s in ("LW", "C", "RW", "LD", "RD", "D", "F", "G"):
        return s
    return None


def _nested_slot(lineup, slot):
    """Player for a canonical slot from the nested spelling, or None."""
    try:
        m = re.match(r"^(LW|C|RW)(\d)$", slot)
        if m:
            rows = lineup.get("Forwards") or lineup.get("forwards") or []
            row = rows[int(m.group(2)) - 1]
            return row[("LW", "C", "RW").index(m.group(1))]
        m = re.match(r"^D(\d)$", slot)
        if m:
            rows = (lineup.get("Defense") or lineup.get("Defence")
                    or lineup.get("defense") or [])
            n = int(m.group(1))
            return rows[(n - 1) // 2][(n - 1) % 2]
        m = re.match(r"^G(\d)$", slot)
        if m:
            rows = lineup.get("Goalies") or lineup.get("goalies") or []
            return rows[int(m.group(1)) - 1]
        m = re.match(r"^(PP|PK)(\d)_(.+)$", slot)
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
    m = re.match(r"^(LW|C|RW)(\d)$", slot)
    if m:
        return f"F{m.group(2)}_{m.group(1)}"
    m = re.match(r"^D(\d)$", slot)
    if m:
        n = int(m.group(1))
        return f"D{(n + 1) // 2}_{'L' if n % 2 else 'R'}"
    m = re.match(r"^(PP\d)_(LW|C|RW)$", slot)
    if m:
        return f"{m.group(1)}_F_{m.group(2)}"
    m = re.match(r"^((?:PP|PK)\d)_D(\d)$", slot)
    if m:
        return f"{m.group(1)}_D_{'L' if int(m.group(2)) % 2 else 'R'}"
    return None


def canonical_lineup_slots(lineup):
    """{canonical slot: player} for any lineup spelling; {} if none."""
    if not isinstance(lineup, dict) or not lineup:
        return {}
    out = {}
    for slot in ALL_SLOTS:
        player = None
        flat = _sim_flat_key(slot)
        if slot.startswith(("PP", "PK")):
            # GameSim dressed the nested ST unit; editor flat keys
            # (native + sim) agree with each other when nested absent.
            candidates = (_nested_slot(lineup, slot),
                          lineup.get(flat) if flat else None,
                          lineup.get(slot))
        else:
            # Engines dressed sim-flat first, nested second; the
            # native editor keys are display/load-back spelling.
            candidates = (lineup.get(flat) if flat else None,
                          _nested_slot(lineup, slot),
                          lineup.get(slot))
        for cand in candidates:
            if cand is not None:
                player = cand
                break
        if player is not None:
            out[slot] = player
    return out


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
