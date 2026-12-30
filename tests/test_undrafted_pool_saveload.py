"""Undrafted re-entry pool must survive save/load.

Regression: league.undrafted_pool (young undrafted prospects who
re-enter next year's draft, ~75 at rollover) was never serialized,
validated, fingerprinted, deduped, or ID-reseeded -- every save/load
after the draft silently deleted the whole re-entry class.
"""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from save_load_system import _pool_fingerprint, validate_save_data


def _save(undrafted):
    data = {
        "version": "2.0",
        "attribute_scale": 100,
        "save_schema": 3,
        "user_team": "Toronto Maple Leafs",
        "current_date": "2027-07-01",
        "free_agents": [{"id": 900}],
        "league": {
            "season_year": 2027,
            "teams": [{
                "team_name": "Toronto Maple Leafs",
                "roster": [{"id": 1}],
                "ahl_roster": [],
                "prospects": [],
                "staff": [],
            }],
            "draft_prospects": [{"id": 800}],
            "free_agent_staff": [],
        },
    }
    if undrafted is not None:
        data["league"]["undrafted_pool"] = undrafted
        data["league"]["draft_reentries"] = [{"id": 702}]
    data["integrity"] = _pool_fingerprint(data)
    return data


def test_undrafted_pool_validates_and_fingerprints():
    data = _save([{"id": 700}, {"id": 701}])
    ok, errors, _ = validate_save_data(data)
    assert ok, errors
    assert data["integrity"]["counts"]["undrafted_pool"] == 2
    assert data["integrity"]["counts"]["draft_reentries"] == 1
    # Removing a re-entry player breaks the fingerprint.
    tampered = copy.deepcopy(data)
    tampered["league"]["undrafted_pool"] = [{"id": 700}]
    ok, errors, _ = validate_save_data(tampered)
    assert not ok and any("integrity" in e for e in errors), errors


def test_undrafted_duplicate_across_pools_rejected():
    data = _save([{"id": 1}])  # also on Toronto roster
    ok, errors, _ = validate_save_data(data)
    assert not ok and any("duplicate player 1" in e for e in errors), errors


def test_old_save_without_undrafted_key_still_verifies():
    # Pre-fix saves have no undrafted_pool key and a fingerprint
    # computed without it; they must still load.
    data = _save(None)
    assert "undrafted_pool" not in data["integrity"]["counts"]
    ok, errors, _ = validate_save_data(data)
    assert ok, errors
    # Empty pool (new serializer, in-season) also verifies and keeps
    # the old fingerprint shape.
    empty = _save([])
    assert "undrafted_pool" not in empty["integrity"]["counts"]
    ok, errors, _ = validate_save_data(empty)
    assert ok, errors


def test_serialize_restore_wiring_present():
    src = open(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "save_load_system.py"), encoding="utf-8").read()
    # Serialize, restore, dedupe-heal, completeness audit, ID reseed.
    assert src.count("undrafted_pool") >= 10
    assert "'undrafted_pool': [self._serialize_player(p)" in src
    assert "league.undrafted_pool = [" in src
    assert "_dedupe(getattr(_lg_h, 'undrafted_pool', None))" in src
    assert "_scan(getattr(league, 'undrafted_pool', None))" in src


if __name__ == "__main__":
    test_undrafted_pool_validates_and_fingerprints()
    test_undrafted_duplicate_across_pools_rejected()
    test_old_save_without_undrafted_key_still_verifies()
    test_serialize_restore_wiring_present()
    print("undrafted pool saveload: 4/4 pass")
