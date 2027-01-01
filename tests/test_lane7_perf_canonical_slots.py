"""Lane7 perf: static slot-plan canonicalization must be exact.

canonical_lineup_slots / _nested_slot / _sim_flat_key used to run up
to 8 re.match calls per slot per call (95.5M re.match in a 10-day
regular-season profile, ~50% of day-advance CPU). They now resolve
canonical slots through the import-time _SLOT_PLAN table, and
canonical_slot_player resolves a single slot for the sim's
_lineup_player. These tests pin the equivalence: single-slot reads
must equal the full map for every slot and spelling, and the plan
table must carry the documented flat keys / precedence.
"""
import random

from position_training import (
    ALL_SLOTS, _SLOT_PLAN, _nested_slot, _sim_flat_key,
    canonical_lineup_slots, canonical_slot_player, slot_position,
)


def _full_lineup(spelling):
    """Same 38 designated players in one spelling."""
    players = {slot: object() for slot in ALL_SLOTS}
    lu = {}
    if spelling == "native":
        lu.update(players)
    elif spelling == "flat":
        for slot, p in players.items():
            lu[_sim_flat_key(slot) or slot] = p
    elif spelling == "nested":
        lu["Forwards"] = [[players[f"{pos}{n}"] for pos in ("LW", "C", "RW")]
                          for n in range(1, 5)]
        lu["Defense"] = [[players[f"D{2 * i + 1}"], players[f"D{2 * i + 2}"]]
                         for i in range(3)]
        lu["Goalies"] = [players["G1"], players["G2"]]
        for u in (1, 2):
            lu[f"PP{u}"] = {
                "Forwards": [players[f"PP{u}_{pos}"]
                             for pos in ("LW", "C", "RW")],
                "Defense": [players[f"PP{u}_D1"], players[f"PP{u}_D2"]],
            }
            lu[f"PK{u}"] = {
                "Forwards": [players[f"PK{u}_F1"], players[f"PK{u}_F2"]],
                "Defense": [players[f"PK{u}_D1"], players[f"PK{u}_D2"]],
            }
    return lu, players


def test_plan_table_covers_all_slots_with_documented_flat_keys():
    assert set(_SLOT_PLAN) == set(ALL_SLOTS)
    assert _sim_flat_key("LW1") == "F1_LW"
    assert _sim_flat_key("D3") == "D2_L"
    assert _sim_flat_key("D4") == "D2_R"
    assert _sim_flat_key("PP1_LW") == "PP1_F_LW"
    assert _sim_flat_key("PP1_D2") == "PP1_D_R"
    assert _sim_flat_key("PK1_F1") is None
    assert _sim_flat_key("G1") is None
    # Non-canonical spellings keep the regex path.
    assert _sim_flat_key("LW5") == "F5_LW"
    assert _sim_flat_key("XX") is None


def test_every_spelling_resolves_identically():
    for spelling in ("native", "flat", "nested"):
        lu, players = _full_lineup(spelling)
        assert canonical_lineup_slots(lu) == players, spelling
        for slot in ALL_SLOTS:
            assert canonical_slot_player(lu, slot) is players[slot]
            assert _nested_slot(lu, slot) is (
                players[slot] if spelling == "nested" else None)


def test_precedence_sim_flat_es_nested_st():
    flat, nested, native = object(), object(), object()
    lu = {"F1_LW": flat, "LW1": native,
          "Forwards": [[nested, None, None]],
          "PP1_F_LW": flat, "PP1_LW": native,
          "PP1": {"Forwards": [nested], "Defense": []}}
    slots = canonical_lineup_slots(lu)
    assert slots["LW1"] is flat       # ES: sim-flat first
    assert slots["PP1_LW"] is nested  # ST: nested first
    assert canonical_slot_player(lu, "LW1") is flat
    assert canonical_slot_player(lu, "PP1_LW") is nested


def test_single_slot_equals_full_map_randomized():
    rng = random.Random(20261230)
    keys = (list(ALL_SLOTS)
            + [f"F{n}_{p}" for n in range(1, 6) for p in ("LW", "C", "RW")]
            + [f"D{n}_{s}" for n in range(1, 5) for s in ("L", "R")]
            + ["Forwards", "Defense", "Goalies", "PP1", "PK2", "junk"])
    for _ in range(300):
        lu = {}
        for k in rng.sample(keys, rng.randint(0, 20)):
            if k in ("Forwards", "Defense"):
                lu[k] = [[object() for _ in range(rng.randint(0, 3))]
                         for _ in range(rng.randint(0, 4))]
            elif k == "Goalies":
                lu[k] = [object() for _ in range(rng.randint(0, 3))]
            elif k in ("PP1", "PK2"):
                lu[k] = {"Forwards": [object()] * rng.randint(0, 3),
                         "Defense": [object()] * rng.randint(0, 2)}
            else:
                lu[k] = rng.choice([object(), None])
        full = canonical_lineup_slots(lu)
        for slot in ALL_SLOTS:
            assert canonical_slot_player(lu, slot) is full.get(slot)


def test_malformed_lineups_never_raise():
    for lu in (None, {}, [], "x", 0,
               {"Forwards": "junk", "PP1": 42, "Defense": {0: "a"}}):
        assert not any(canonical_lineup_slots(lu).values()), lu
        assert canonical_slot_player(lu, "LW1") is None, lu
    assert canonical_slot_player({"F1_LW": "a"}, "NOPE") is None
    assert canonical_slot_player({"F1_LW": "a"}, None) is None


def test_slot_position_spellings_unchanged():
    assert slot_position("LW1") == slot_position("F1_LW") == "LW"
    assert slot_position("PP1_F_LW") == "LW"
    assert slot_position("D3") == slot_position("D2_L") == "LD"
    assert slot_position("PP1_D2") == slot_position("PP1_D_R") == "RD"
    assert slot_position("PK1_F1") == "F"
    assert slot_position("G1") == "G"
    assert slot_position("junk") is None
    assert slot_position(None) is None
