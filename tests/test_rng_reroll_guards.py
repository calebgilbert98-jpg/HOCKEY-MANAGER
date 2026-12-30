"""Save/reload RNG reroll + stream-burning guards.

Before: the global career stream was persisted (reload+same action
reproduced bulk games/trades/injuries), but several consequential
streams entropy-reseeded around it, so reload was a free reroll:

- watched spatial game: seed=None -> random.Random().getrandbits
  (entropy), different game every reload;
- draft war-room AI picks (native UI): random.Random() per pick;
- salary-cap growth: private Random(seed=None), state not in
  to_dict, so from_dict entropy-reseeded before rollover;
- replay shot-spot jitter drew the GLOBAL stream, so viewing a
  replay burned draws and shifted every later roll;
- rng_seed/rng_state were not bound by the save fingerprint
  (undetected edit = reroll) and rng_seed shipped to MP clients
  (precomputable per-event outcomes).

After: per-event seeds (rng_state.event_seed) for the watched game
and draft-day calls, journaled session stream for AI picks,
persisted cap stream, cosmetic replay jitter on its own stream,
fingerprint binds RNG, MP strip blanks RNG material.
"""
import copy
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))


class _Team:
    def __init__(self, name):
        self.team_name = name
        self.roster = []


def _burn(n=25):
    for _ in range(n):
        random.random()


# --- per-event seeding ---------------------------------------------------

def test_event_seed_reload_and_burn_proof():
    from rng_state import event_rng, event_seed
    a = event_seed(42, "watched-game", "2026-10-01", "A", "B")
    _burn()
    b = event_seed(42, "watched-game", "2026-10-01", "A", "B")
    assert a == b
    # Different fixture / different career -> different seed.
    assert a != event_seed(42, "watched-game", "2026-10-02", "A", "B")
    assert a != event_seed(43, "watched-game", "2026-10-01", "A", "B")
    assert event_rng(42, "x").random() == event_rng(42, "x").random()


def test_event_seed_no_career_seed_uses_persisted_global_stream():
    from rng_state import (event_seed, restore_global_state,
                           serialize_global_state)
    random.seed(7)
    _burn(5)
    snap = serialize_global_state()
    first = event_seed(None, "watched-game")
    # Simulate reload: stream position restored from the save.
    assert restore_global_state(snap)
    assert event_seed(None, "watched-game") == first


def test_global_stream_reload_same_burn_shifts_documented():
    """Bulk/trade/injury contract: reload+same action identical."""
    from rng_state import restore_global_state, serialize_global_state
    random.seed(123)
    _burn(5)
    snap = serialize_global_state()
    restore_global_state(snap)
    x = random.random()
    restore_global_state(snap)
    assert random.random() == x


# --- watched spatial game ------------------------------------------------

def test_spatial_default_seed_reload_identical_not_entropy():
    from rng_state import restore_global_state, serialize_global_state
    from spatial_hockey_engine import SpatialHockeySim
    random.seed(99)
    _burn(3)
    snap = serialize_global_state()
    a = SpatialHockeySim(_Team("A"), _Team("B"))
    restore_global_state(snap)  # reload
    b = SpatialHockeySim(_Team("A"), _Team("B"))
    assert a.seed == b.seed


def test_spatial_event_seed_burn_proof():
    from rng_state import event_seed
    from spatial_hockey_engine import SpatialHockeySim
    seed = event_seed(42, "watched-game", "2026-10-01", "A", "B",
                      False, False, 0)
    a = SpatialHockeySim(_Team("A"), _Team("B"), seed=seed)
    _burn(100)  # throwaway actions before watching
    b = SpatialHockeySim(_Team("A"), _Team("B"), seed=seed)
    assert a.seed == b.seed == seed
    assert a.rng.random() == b.rng.random()


def test_watch_screen_passes_event_seed():
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))),
        "native_ui", "screens", "watch.py")).read()
    assert "event_seed" in src and "seed=_seed" in src


# --- draft session stream --------------------------------------------------

def test_draft_journal_rng_roundtrip_dict_and_legacy_tuple():
    from draft_night import EntryDraftSession
    rng = random.Random(2027)
    [rng.random() for _ in range(10)]
    expect = [rng.random() for _ in range(3)]

    for journal_state in ("dict", "tuple"):
        s = EntryDraftSession()
        s.year = 2027
        s.slots = [{"overall": 1, "round": 1, "owner": "A",
                    "pick_id": None}]
        probe = random.Random(2027)
        [probe.random() for _ in range(10)]
        s.rng_state = probe.getstate()
        d = s.to_dict()
        if journal_state == "dict":
            assert isinstance(d["rng_state"], dict)
            assert len(d["rng_state"]["internal"]) == 625
        else:  # pre-patch journal: raw getstate tuple
            d["rng_state"] = probe.getstate()
        restored = EntryDraftSession.from_dict(copy.deepcopy(d))
        out = random.Random()
        out.setstate(restored.rng_state)
        assert [out.random() for _ in range(3)] == expect


def test_draft_journal_damaged_rng_degrades_to_none():
    from draft_night import EntryDraftSession
    d = {"year": 2027,
         "slots": [{"overall": 1, "round": 1, "owner": "A",
                    "pick_id": None}],
         "rng_state": {"version": 3, "internal": [1, 2, 3]}}
    assert EntryDraftSession.from_dict(d).rng_state is None


def test_draft_ui_ai_pick_uses_session_stream_not_entropy():
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))),
        "native_ui", "screens", "draft.py")).read()
    assert "restore_rng_state" in src
    assert "session.rng_state = rnd.getstate()" in src
    # Draft-day trade-up call no longer draws the global stream.
    assert "_ddt_rng.random()" in src


# --- salary cap ------------------------------------------------------------

def test_cap_growth_reload_identical_and_burn_proof():
    from salary_cap_system import SalaryCapSystem
    cap = SalaryCapSystem(initial_cap=120_000_000, seed=5)
    saved = cap.to_dict()
    assert saved["rng_state"] is not None
    a = SalaryCapSystem.from_dict(copy.deepcopy(saved))
    _burn(50)
    b = SalaryCapSystem.from_dict(copy.deepcopy(saved))
    assert a.advance_cap_year(2035) == b.advance_cap_year(2035)


def test_cap_legacy_save_without_rng_state_reload_identical():
    from salary_cap_system import SalaryCapSystem
    legacy = {"current_cap": 120_000_000, "initial_cap": 104_000_000,
              "cap_history": [], "era": "growth"}
    vals = {SalaryCapSystem.from_dict(copy.deepcopy(legacy))
            .advance_cap_year(2035) for _ in range(3)}
    assert len(vals) == 1


# --- fingerprint + MP strip ------------------------------------------------

def _save_data():
    from rng_state import serialize_global_state
    random.seed(42)
    _burn(4)
    return {"version": "2.0", "save_schema": 3, "user_team": "A",
            "current_date": "2026-10-01", "rng_seed": 42,
            "rng_state": serialize_global_state(),
            "league": {"season_year": 2026, "teams": [
                {"team_name": "A", "roster": [{"id": 1}],
                 "ahl_roster": [], "prospects": [], "staff": []}]},
            "free_agents": []}


def test_fingerprint_binds_rng_tamper_rejected():
    from save_load_system import _pool_fingerprint, validate_save_data
    sd = _save_data()
    sd["integrity"] = _pool_fingerprint(sd)
    assert validate_save_data(sd)[0]
    tampered = copy.deepcopy(sd)
    tampered["rng_state"]["internal"][0] ^= 1
    ok, errors, _ = validate_save_data(tampered)
    assert not ok and any("RNG" in e for e in errors)
    tampered2 = copy.deepcopy(sd)
    tampered2["rng_seed"] = 999
    assert not validate_save_data(tampered2)[0]


def test_legacy_save_without_rng_binding_still_validates():
    from save_load_system import _pool_fingerprint, validate_save_data
    sd = _save_data()
    sd["integrity"] = _pool_fingerprint(sd)
    del sd["integrity"]["rng_sha256"]  # pre-patch save
    assert validate_save_data(sd)[0]


def test_mp_strip_blanks_rng_material_and_still_validates():
    from multiplayer.snapshot import strip_mp_tokens
    from save_load_system import _pool_fingerprint, validate_save_data
    sd = _save_data()
    sd["league"]["entry_draft_session"] = {
        "rng_state": {"version": 3, "internal": [1] * 625}}
    sd["league"]["salary_cap_system"] = {
        "rng_state": {"version": 3, "internal": [2] * 625}}
    sd["integrity"] = _pool_fingerprint(sd)
    stripped = strip_mp_tokens(sd)
    assert stripped["rng_seed"] is None
    assert stripped["rng_state"] is None
    assert stripped["league"]["entry_draft_session"]["rng_state"] is None
    assert stripped["league"]["salary_cap_system"]["rng_state"] is None
    assert "rng_sha256" not in stripped["integrity"]
    # Signed-envelope snapshot must pass client save validation.
    assert validate_save_data(stripped)[0]
    # Host's unstripped data is untouched.
    assert sd["rng_seed"] == 42 and sd["rng_state"] is not None


# --- replay cosmetic burn ----------------------------------------------------

def test_replay_shot_spot_does_not_burn_career_stream():
    try:
        from native_ui.screens.replay import _shot_spot
    except Exception:
        import pytest
        pytest.skip("native UI imports unavailable headless")
    details = {"shot_quality": "medium", "shooter_id": 7,
               "period": 2, "timestamp": 300}
    random.seed(11)
    before = random.getstate()
    spot1 = _shot_spot(details, True)
    assert random.getstate() == before
    assert _shot_spot(details, True) == spot1
