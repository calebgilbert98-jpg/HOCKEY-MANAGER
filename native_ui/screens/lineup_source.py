"""One lineup source of truth for Lines + Depth Chart (Lane B).

team.lineup exists in three spellings in the wild:
  flat native  LW1/C1/RW1..LW4, D1..D6, G1/G2   (Lines editor)
  flat sim     F1_LW.., D1_L/D1_R.., G1/G2      (engine keys, merged
                                                  into the same dict)
  nested       {"Forwards": [[lw,c,rw],...], "Defense": [[ld,rd],...],
                "Goalies": [g1,g2]}              (legacy/web saves)

Depth Chart used to require the nested spelling and otherwise threw
the GM's lineup away and re-picked best_lines() -- so Depth and Lines
disagreed. Everything now normalizes through here; native keys win,
then sim keys, then nested fills only still-empty slots.
"""
import re

ES_SLOTS = (
    [f"{pos}{n}" for n in range(1, 5) for pos in ("LW", "C", "RW")]
    + [f"D{n}" for n in range(1, 7)] + ["G1", "G2"])

_SIM_F = re.compile(r"^F(\d+)_(LW|C|RW)$")
_SIM_D = re.compile(r"^D(\d+)_(L|R)$")


def _nested_slots(lineup):
    """Native slot map from a nested lineup dict ({} if not nested)."""
    if not isinstance(lineup, dict):
        return {}
    out = {}

    def put(slot, player):
        if player is not None and slot not in out:
            out[slot] = player

    def rows(value):
        if isinstance(value, dict):  # {LW1: p} or {1: [lw,c,rw]}
            for k, v in value.items():
                if str(k).upper() in ES_SLOTS:
                    put(str(k).upper(), v)
                elif isinstance(v, (list, tuple)):
                    yield v
            return
        if isinstance(value, (list, tuple)):
            for v in value:
                yield v if isinstance(v, (list, tuple)) else [v]

    for key in ("Forwards", "forwards", "ForwardLines", "lines"):
        for i, row in enumerate(rows(lineup.get(key))):
            if i >= 4:
                break
            for pos, p in zip(("LW", "C", "RW"), row):
                put(f"{pos}{i + 1}", p)
    for key in ("Defense", "Defence", "defense", "Pairings", "pairings"):
        for i, row in enumerate(rows(lineup.get(key))):
            if i >= 3:
                break
            for j, p in enumerate(list(row)[:2]):
                put(f"D{i * 2 + j + 1}", p)
    for key in ("Goalies", "goalies", "Goaltenders"):
        for i, row in enumerate(rows(lineup.get(key))):
            if i >= 2:
                break
            put(f"G{i + 1}", row[0] if row else None)
    return out


def normalize_lineup(lineup):
    """{native ES slot: player} for any lineup spelling. Empty -> {}."""
    if not isinstance(lineup, dict) or not lineup:
        return {}
    out = {}
    # 1) flat native (Lines editor spelling) wins.
    for slot in ES_SLOTS:
        if lineup.get(slot) is not None:
            out[slot] = lineup[slot]
    # 2) flat sim keys fill gaps.
    for key, player in lineup.items():
        if player is None:
            continue
        m = _SIM_F.match(str(key))
        if m:
            out.setdefault(f"{m.group(2)}{m.group(1)}", player)
            continue
        m = _SIM_D.match(str(key))
        if m:
            base = (int(m.group(1)) - 1) * 2 + (1 if m.group(2) == "L" else 2)
            if 1 <= base <= 6:
                out.setdefault(f"D{base}", player)
    # 3) nested fills whatever is still empty.
    for slot, player in _nested_slots(lineup).items():
        out.setdefault(slot, player)
    return {s: out[s] for s in ES_SLOTS if s in out}


def depth_units(lineup):
    """Ordered Depth Chart units from any lineup spelling.

    Same shape roster._load_depth renders: [{label, group, slots:
    [{slot, player}]}]. All units present (empty slots shown empty)
    when anyone is dressed; [] when the lineup is truly empty.
    """
    norm = normalize_lineup(lineup)
    if not norm:
        return []
    units = []
    for n in range(1, 5):
        slots = [f"{pos}{n}" for pos in ("LW", "C", "RW")]
        units.append({"group": "forwards", "label": f"Line {n}",
                      "slots": [{"slot": s, "player": norm.get(s)}
                                for s in slots]})
    for n in range(1, 4):
        slots = [f"D{(n - 1) * 2 + 1}", f"D{(n - 1) * 2 + 2}"]
        units.append({"group": "defense", "label": f"Pairing {n}",
                      "slots": [{"slot": s, "player": norm.get(s)}
                                for s in slots]})
    units.append({"group": "goalies", "label": "Goalies",
                  "slots": [{"slot": s, "player": norm.get(s)}
                            for s in ("G1", "G2")]})
    return units


def dress_eligible(player):
    """Hard eligibility (healthy + not IR/LTIR); backend owns it."""
    try:
        from ir_system import dress_eligible as _eligible
        return _eligible(player)
    except Exception:
        if player is None:
            return False
        ir = str(getattr(player, "ir_status", "None") or "None")
        return (ir not in ("IR", "LTIR")
                and not bool(getattr(player, "on_waivers", False))
                and not bool(getattr(player, "is_injured", False)))


def injury_label(player):
    """'INJ · 5 games' / 'LTIR' / '' -- never raises."""
    try:
        if player is None:
            return ""
        ir = str(getattr(player, "ir_status", "None") or "None")
        injured = bool(getattr(player, "is_injured", False))
        if ir not in ("IR", "LTIR") and not injured:
            return ""
        label = ir if ir in ("IR", "LTIR") else "INJ"
        games = int(getattr(player, "games_remaining_injured", 0) or 0)
        if games > 0:
            label += f" · {games} game" + ("s" if games != 1 else "")
        return label
    except Exception:
        return ""


def injured_dressed(lineup_or_slot_map):
    """[(player, [slots], label)] for injured players dressed anywhere
    in a flat slot map (ES+PP+PK) or any team.lineup spelling.
    De-duplicated per player; native/sim duplicate keys collapse."""
    if not isinstance(lineup_or_slot_map, dict):
        return []
    # ES via normalization (collapses native+sim+nested dupes);
    # special-teams slots read straight off the flat map.
    slots = dict(normalize_lineup(lineup_or_slot_map))
    for key, player in lineup_or_slot_map.items():
        if player is not None and re.match(r"^(PP|PK)[12]_", str(key)):
            slots[str(key)] = player
    by_player = {}
    for slot, player in slots.items():
        label = injury_label(player)
        if not label:
            continue
        pid = str(getattr(player, "id", id(player)))
        entry = by_player.setdefault(pid, (player, [], label))
        entry[1].append(slot)
    return list(by_player.values())
