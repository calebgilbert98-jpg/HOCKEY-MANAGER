"""Auto Best lines: the slots a club dresses and who fills them.

No Qt here. Setup, the daily roster pass and the Lines screen all build a
lineup through this one module.
"""
import re

_POS_NAME_TO_KEY = {
    "CENTER": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
    "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD", "DEFENSE": "D",
    "GOALIE": "G", "GOALTENDER": "G",
}


def _pos_key(pos):
    """Normalize a position to its string key (enum, value, or name)."""
    try:
        v = pos.value if hasattr(pos, "value") else str(pos)
    except Exception:
        v = str(pos)
    return _POS_NAME_TO_KEY.get(str(v).upper(), v)


def _natural_fit(primary_pos, slot_pos):
    """True when primary_pos is a natural fit for slot_pos, treating
    generic 'F'/'D' slots (e.g. PK1_F1, PP1_D1) by position group."""
    p, s = primary_pos.upper(), slot_pos.upper()
    if p == s:
        return True
    if s == "F":
        return p in ("LW", "C", "RW", "F")
    if s == "D":
        return p in ("LD", "RD", "D")
    if s in ("LD", "RD"):
        # Generic D has no side; an LD on the right (or vice versa)
        # is off-side -- playable (fam 75), never "Natural".
        return p == "D"
    return False


def _slot_pos(slot_id):
    """'LW1' -> 'LW'; 'PP1_LW' -> 'LW'; 'D3' -> 'LD' (odd = left
    side of the pair, even = 'RD'); 'PP1_D1' -> 'LD', 'PP1_D2' ->
    'RD'; 'PK1_F1' -> 'F'; 'G1' -> 'G'. Collapsing D slots to a
    generic 'D' made every off-side defenceman read "Natural"."""
    import re
    s = str(slot_id or "")
    m = re.match(r"^D(\d+)$", s)
    if m:
        return "LD" if int(m.group(1)) % 2 else "RD"
    m = re.match(r"^[A-Z]+\d+_D(\d+)$", s)
    if m:
        return "LD" if int(m.group(1)) % 2 else "RD"
    m = re.match(r"^([A-Z]+)\d+$", s)
    if m:
        return m.group(1)
    m = re.match(r"^[A-Z]+\d+_([A-Z]+?)(\d*)$", s)
    if m:
        return m.group(1)
    return ""


UNIT_SLOTS = {
    "line1": [("LW1", "Left Wing"), ("C1", "Center"), ("RW1", "Right Wing"),
              ("D1", "Defense"), ("D2", "Defense")],
    "goalies": [("G1", "Starter"), ("G2", "Backup")],
    "line2": [("LW2", "Left Wing"), ("C2", "Center"), ("RW2", "Right Wing"),
              ("D3", "Defense"), ("D4", "Defense")],
    "line3": [("LW3", "Left Wing"), ("C3", "Center"), ("RW3", "Right Wing"),
              ("D5", "Defense"), ("D6", "Defense")],
    "line4": [("LW4", "Left Wing"), ("C4", "Center"), ("RW4", "Right Wing")],
    "pp1": [("PP1_LW", "Left Wing"), ("PP1_C", "Center"),
            ("PP1_RW", "Right Wing"), ("PP1_D1", "Defense"),
            ("PP1_D2", "Defense")],
    "pp2": [("PP2_LW", "Left Wing"), ("PP2_C", "Center"),
            ("PP2_RW", "Right Wing"), ("PP2_D1", "Defense"),
            ("PP2_D2", "Defense")],
    "pk1": [("PK1_F1", "Forward"), ("PK1_F2", "Forward"),
            ("PK1_D1", "Defense"), ("PK1_D2", "Defense")],
    "pk2": [("PK2_F1", "Forward"), ("PK2_F2", "Forward"),
            ("PK2_D1", "Defense"), ("PK2_D2", "Defense")],
}


def to_sim_format(slot_map):
    """Convert native slot IDs to sim-readable F1_LW format."""
    sim = {}
    # LW1 -> F1_LW, C1 -> F1_C, RW1 -> F1_RW
    for slot_id, player in slot_map.items():
        if not player:
            continue
        m = re.match(r'^(LW|C|RW)(\d+)$', slot_id)
        if m:
            pos, num = m.groups()
            sim[f'F{num}_{pos}'] = player
            continue
        # D1, D2 -> D1_L, D1_R (pair them)
        m = re.match(r'^D(\d+)$', slot_id)
        if m:
            num = int(m.group(1))
            pair = (num + 1) // 2  # D1,D2 -> D1 pair; D3,D4 -> D2 pair
            side = 'L' if num % 2 == 1 else 'R'
            sim[f'D{pair}_{side}'] = player
            continue
        # G1/G2 -> G1/G2 (flat keys the sim reads; G2 is the backup —
        # web parity: web_ui writes both flat G1/G2 keys)
        if slot_id in ('G1', 'G2'):
            sim[slot_id] = player
            continue
        # PP/PK slots: PP1_LW -> PP1_F_LW, PP1_D1 -> PP1_D_L, PK1_F1 -> PK1_F_L
        m = re.match(r'^(PP\d+|PK\d+)_(LW|C|RW|D\d+|F\d+|G)$', slot_id)
        if m:
            unit, pos = m.groups()
            if pos in ('LW', 'C', 'RW'):
                sim[f'{unit}_F_{pos}'] = player
            elif pos.startswith('D'):
                dnum = int(pos[1:])
                side = 'L' if dnum % 2 == 1 else 'R'
                sim[f'{unit}_D_{side}'] = player
            elif pos.startswith('F'):
                sim[f'{unit}_{pos}'] = player
            elif pos == 'G':
                sim[f'{unit}_G'] = player
            continue
    return sim


def _player_overall(p):
    """100-scale overall (overall_rating when available; raw overall
    can be a 0-1 fraction on fresh players)."""
    try:
        fn = getattr(p, "overall_rating", None)
        if callable(fn):
            v = float(fn())
            if v:
                # Canonical Player.overall_rating() is int 1-99, but
                # fraction-scale players (fresh/save-state) can return
                # 0-1 here too; unscaled, a 93 dresses below an 82.
                return v * 100.0 if 0 < v <= 1.5 else v
        v = float(getattr(p, "overall", 0) or 0)
        return v * 100.0 if 0 < v <= 1.5 else v
    except Exception:
        return 0.0


def _auto_pick_slots(slot_ids, all_players, used_ids):
    """{slot_id: player} best-available picks; used_ids mutated.

    Prefer natural position, fall back to best overall; skip players
    already dressed in the same situation group (used_ids).
    """
    def _is_goalie(pl):
        from position_utils import is_goalie as _shared_is_goalie
        return _shared_is_goalie(pl)

    # Hard eligibility: injured/IR players are never auto-dressed,
    # even when that leaves a slot empty (empty is honest; dressing
    # an IR man on L1/PP1 was the lying state).
    from ir_system import dress_eligible as _eligible
    pool = [pl for pl in all_players if _eligible(pl)]
    skaters = sorted([pl for pl in pool if not _is_goalie(pl)],
                     key=_player_overall, reverse=True)
    goalies = sorted([pl for pl in pool if _is_goalie(pl)],
                     key=_player_overall, reverse=True)

    def _pid(pl):
        return str(getattr(pl, "id", id(pl)))

    def pick_skater(want_pos):
        want = want_pos.upper()

        def _matches(pl):
            ppos = _pos_key(getattr(pl, "primary_position", None)
                            or getattr(pl, "position", "")).upper()
            if ppos == want:
                return True
            if want == "D" and ppos in ("LD", "RD", "D"):
                return True
            if want == "F" and ppos in ("LW", "C", "RW", "F"):
                return True
            if want in ("LD", "RD") and ppos == "D":
                return True
            return False

        for pl in skaters:
            if _pid(pl) not in used_ids and _matches(pl):
                used_ids.add(_pid(pl))
                return pl
        for pl in skaters:
            if _pid(pl) not in used_ids:
                used_ids.add(_pid(pl))
                return pl
        return None

    out = {}
    for slot_id in slot_ids:
        want = _slot_pos(slot_id)
        if want == "G":
            pick = None
            for pl in goalies:
                if _pid(pl) not in used_ids:
                    used_ids.add(_pid(pl))
                    pick = pl
                    break
            out[slot_id] = pick
        else:
            out[slot_id] = pick_skater(want)
    return out


def build_auto_lineup(players):
    """Complete native slot map for a roster (ES + PP + PK + goalies).

    Used to auto-populate lines at career start / first Lines visit so a
    new GM never lands on four empty lines. Players may repeat across
    situation groups (ES+PP, PP+PK), never within one.
    """
    players = list(players or [])
    if not players:
        return {}
    out = {}
    for tab_ids in (("line1", "line2", "line3", "line4", "goalies"),
                    ("pp1", "pp2"), ("pk1", "pk2")):
        used = set()
        for tab_id in tab_ids:
            slot_ids = [sid for sid, _ in UNIT_SLOTS[tab_id]]
            out.update(_auto_pick_slots(slot_ids, players, used))
    return out


#: How much better a man on a lower line must be before the coach moves
#: him up. Under this the lines stay as they are: they know each other.
MOVE_UP_GAP = 6.0


def settle_lines(forwards, defense, scratches, only=None):
    """Put a coach's lines back in order after injuries and call-ups.

    An emergency leaves a defenceman on the wing, and a star back from
    injury takes the last open spot. Neither may become the plan: everyone
    plays his own position when somebody can, and a clearly better man
    plays on the higher line. `forwards` and `defense` are lists of lines,
    `scratches` healthy skaters not dressed (best first). All three are
    changed in place; returns how many moves it took, 0 when called again.

    `only`: for a club a person runs, the ids of the men an emergency put
    out of position. They go back; nothing else he set is touched.
    """
    def pos(p):
        return _pos_key(getattr(p, "primary_position", None)
                        or getattr(p, "position", "")).upper()

    def back(p):
        return pos(p) in ("LD", "RD", "D")

    def natural(p, want):
        return pos(p) == want or (want in ("LD", "RD") and pos(p) == "D")

    def worth(p):
        # An empty spot belongs on the last line, and a hurt man only holds
        # one nobody healthy can fill.
        if p is None:
            return -MOVE_UP_GAP
        return 0.0 if getattr(p, "is_injured", False) else _player_overall(p)

    groups = ((forwards, False, ("LW", "C", "RW")),
              (defense, True, ("LD", "RD")))
    moves = 0

    def wrong(rows, is_back):
        return [(row, j) for row in rows for j, p in enumerate(row)
                if p is not None and back(p) != is_back
                and (only is None or str(getattr(p, "id", "")) in only)]

    # 1. Defenders off the wing and forwards off the blue line.
    strays, others = wrong(forwards, False), wrong(defense, True)
    for (fr, fj), (dr, dj) in zip(strays, others):
        fr[fj], dr[dj] = dr[dj], fr[fj]
        moves += 1
    for rows, is_back, wants in groups:
        for row, j in wrong(rows, is_back):
            cover = [p for p in scratches if back(p) == is_back]
            if not cover:
                break
            pick = next((p for p in cover if natural(p, wants[j])), cover[0])
            scratches.remove(pick)
            scratches.append(row[j])
            row[j] = pick
            moves += 1
    if only is not None:
        return moves
    # 2. Two men in each other's spots swap back.
    for rows, _is_back, wants in groups:
        spots = [(row, j) for row in rows for j in range(len(wants))
                 if j < len(row) and row[j] is not None]
        for a, (ra, ja) in enumerate(spots):
            for rb, jb in spots[a + 1:]:
                if (not natural(ra[ja], wants[ja])
                        and not natural(rb[jb], wants[jb])
                        and natural(ra[ja], wants[jb])
                        and natural(rb[jb], wants[ja])):
                    ra[ja], rb[jb] = rb[jb], ra[ja]
                    moves += 1
    # 3. The better man plays higher. Every swap moves the better one up,
    # so this always ends.
    for rows, _is_back, wants in groups:
        for j in range(len(wants)):
            col = [row for row in rows if j < len(row)]
            for hi in range(len(col)):
                low = max(range(hi, len(col)), default=hi,
                          key=lambda i: (worth(col[i][j]), -i))
                if (worth(col[low][j])
                        >= worth(col[hi][j]) + MOVE_UP_GAP):
                    col[hi][j], col[low][j] = col[low][j], col[hi][j]
                    moves += 1
    return moves


def auto_populate_team_lines(team):
    """Fill team.lineup with Auto Best when it is completely empty.

    Returns True when it populated. Never overwrites an existing (even
    partial) lineup -- that is the GM's own work. Writes both native
    and sim keys, exactly like the Lines screen's save.
    """
    try:
        if team is None:
            return False
        if getattr(team, "_lines_cleared_by_gm", False):
            return False  # GM emptied the lines on purpose; respect it
        lineup = getattr(team, "lineup", None)
        if lineup and any(v is not None for v in lineup.values()):
            # Hard-ineligible override: a saved/GM lineup dressing an
            # injured/IR player is scrubbed and refilled from healthy
            # roster players, never left dressed with just a label.
            # Same for a healthy waiver-wire player (in transit to
            # the AHL, cannot dress): injured_dressed only labels
            # injuries, so a wire man in a slot never triggered the
            # refill -- dress_eligible already excludes him, the
            # trigger just never asked.
            from ir_system import dress_eligible as _eligible
            from position_training import canonical_lineup_slots
            _dressed = list(
                canonical_lineup_slots(lineup).values()) + [
                p for k, p in lineup.items()
                if p is not None and str(k).startswith(
                    ("PP1_", "PP2_", "PK1_", "PK2_"))]
            if all(p is None or _eligible(p) for p in _dressed):
                return False
            players = list(getattr(team, "roster", None) or [])
            fresh = build_auto_lineup(players)
            native = {k: v for k, v in lineup.items()
                      if k in fresh or k in ("G1", "G2")}
            # An empty slot stays as empty as the GM left it.
            # Refill each ineligible slot from healthy roster players
            # not already dressed in that situation group (best
            # overall, natural position first) -- never duplicate a
            # man already dressed, never leave a hole a healthy
            # scratch could fill.
            def _group(slot):
                if slot.startswith(("PP1_", "PP2_")):
                    return "PP"
                if slot.startswith(("PK1_", "PK2_")):
                    return "PK"
                return "ES"
            for slot, player in list(native.items()):
                if player is None or _eligible(player):
                    continue
                used = {str(getattr(q, "id", id(q)))
                        for s2, q in native.items()
                        if q is not None and s2 != slot
                        and _group(s2) == _group(slot)
                        and _eligible(q)}
                want = _slot_pos(slot)
                cands = [q for q in players if _eligible(q)
                         and str(getattr(q, "id", id(q))) not in used]
                cands.sort(key=lambda q: (
                    _natural_fit(_pos_key(
                        getattr(q, "primary_position", None)
                        or getattr(q, "position", "")).upper(), want),
                    _player_overall(q)), reverse=True)
                native[slot] = cands[0] if cands else None
            merged = dict(native)
            merged.update(to_sim_format(native))
            team.lineup = merged
            return True
        players = list(getattr(team, "roster", None) or [])
        slot_map = build_auto_lineup(players)
        if not any(slot_map.values()):
            return False
        merged = dict(slot_map)
        merged.update(to_sim_format(slot_map))
        team.lineup = merged
        return True
    except Exception as e:
        print(f"[lines] auto-populate failed: {e}")
        return False
