#!/usr/bin/env python3
"""Free-swap guards: declared rivalries + captaincy letters.

Before: a GM could declare every opponent a rival (instant heat 70,
floor 40) and renounce/redeclare at will -- rotate the declaration
onto tonight's home opponent for the crowd/chance-tilt/physicality
heat, drop it before the road game. Letters could likewise be
overwritten daily through _persist_captaincy_pick / MP set_captaincy
with no deposition fallout, no tenure reset, no cooldown (rotate the
C onto a young star the night before the leadership-growth pass).

Now: max 2 live declarations per club, 30-day per-kind declaration
cooldown (stamps on the persisted rivalry records), only the
declaring club can renounce; voluntary letter changes after the
season starts stamp team._captaincy_last_change (persisted), block
re-swaps for 30 days, price the deposition, and reset lost tenure.
Preseason letter tinkering and idempotent re-saves stay free.

Direct run: python3 tests/test_rivalry_captaincy_swap_guard.py
"""
import os
import random
import sys
import types

import pytest
from datetime import date, timedelta

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO)

import captaincy_change as cc
import reputation_system as rs

DAY = date(2027, 1, 15)
_clock = {"today": DAY}


@pytest.fixture(autouse=True)
def _own_clock():
    before = rs._now_provider
    rs.register_date_provider(lambda: _clock["today"])
    yield
    rs.register_date_provider(before)


def set_day(d):
    _clock["today"] = d


def mkteam(name):
    return types.SimpleNamespace(team_name=name, gm_name="GM " + name,
                                 roster=[], staff=[])


def mkplayer(name, leadership=70, age=28, tenure=0, alt_tenure=0):
    return types.SimpleNamespace(
        full_name=name, leadership=leadership, age=age, captaincy=None,
        captain_tenure_years=tenure, alternate_tenure_years=alt_tenure,
        morale=70.0, happiness=70.0, controversy=20, determination=60)


def expect_value_error(fn):
    try:
        fn()
    except ValueError as e:
        return str(e)
    return None


# ---------------------------------------------------------------- rivalry
def test_declare_all_blocked_by_cooldown_and_cap():
    set_day(DAY)
    league = types.SimpleNamespace(rivalries=[])
    me = mkteam("Mine")
    opps = [mkteam(f"Opp{i}") for i in range(6)]
    rec, _ = rs.declare_rivalry_for_gm(league, me, opps[0], "team")
    assert rec["intensity"] >= 70 and rec["declared_on"] == DAY.isoformat()
    assert rec["declared_by_key"] == ["club", "Mine"]
    # Second team declaration the same day: cooldown, not free rotation.
    err = expect_value_error(
        lambda: rs.declare_rivalry_for_gm(league, me, opps[1], "team"))
    assert err and "cooldown" in err, err
    # Renounce does not dodge it: declare someone else still blocked.
    assert rs.renounce_rivalry_for_gm(league, me, opps[0], "team")
    err = expect_value_error(
        lambda: rs.declare_rivalry_for_gm(league, me, opps[1], "team"))
    assert err and "cooldown" in err, err
    # ...and re-declaring the same pair inside the window is blocked too.
    err = expect_value_error(
        lambda: rs.declare_rivalry_for_gm(league, me, opps[0], "team"))
    assert err and "cooldown" in err, err
    # After the cooldown a fresh declaration works.
    set_day(DAY + timedelta(days=rs.DECLARE_COOLDOWN_DAYS))
    rec, _ = rs.declare_rivalry_for_gm(league, me, opps[1], "team")
    assert rec["user_declared"]
    # Re-declaring the live one is an idempotent no-op (no stamp refresh).
    again, _ = rs.declare_rivalry_for_gm(league, me, opps[1], "team")
    assert again is rec
    assert again["declared_on"] == _clock["today"].isoformat()


def test_declared_cap_two_live_per_club():
    set_day(DAY)
    league = types.SimpleNamespace(rivalries=[])
    me, other = mkteam("Mine"), mkteam("Other")
    opps = [mkteam(f"Opp{i}") for i in range(4)]
    # Seed two live declarations directly (as a long-running save would).
    for i, opp in enumerate(opps[:2]):
        r = rs.add_rivalry(league.rivalries, me, opp, "team_team", 70,
                           "declared", "feud", grudge=80)
        r["user_declared"] = True
        r["declared_by_key"] = ["club", "Mine"]
        r["declared_on"] = (DAY - timedelta(days=90)).isoformat()
    err = expect_value_error(
        lambda: rs.declare_rivalry_for_gm(league, me, opps[2], "team"))
    assert err and "renounce one" in err, err
    # Another club is not capped by Mine's declarations.
    rec, _ = rs.declare_rivalry_for_gm(league, other, opps[3], "team")
    assert rec["user_declared"]


def test_only_declaring_club_can_renounce():
    set_day(DAY)
    league = types.SimpleNamespace(rivalries=[])
    me, opp = mkteam("Mine"), mkteam("Opp")
    rs.declare_rivalry_for_gm(league, me, opp, "team")
    # The target club cannot renounce the declarer's feud for them.
    assert not rs.renounce_rivalry_for_gm(league, opp, me, "team")
    assert rs.declared_rivalries_for(league.rivalries, me)
    assert rs.renounce_rivalry_for_gm(league, me, opp, "team")
    rec = league.rivalries[0]
    assert rec["renounced_on"] == DAY.isoformat()


# -------------------------------------------------------------- captaincy
def _club(season_started=True):
    old = mkplayer("Old Cap", leadership=90, age=34, tenure=5)
    young = mkplayer("Young Star", leadership=70, age=21)
    a1 = mkplayer("Alt One", leadership=80, alt_tenure=3)
    a2 = mkplayer("Alt Two", leadership=78)
    a3 = mkplayer("Alt Three", leadership=76)
    team = types.SimpleNamespace(
        team_name="Mine", roster=[old, young, a1, a2, a3],
        games_played=40 if season_started else 0)
    old.captaincy, a1.captaincy, a2.captaincy = "C", "A", "A"
    return team, old, young, a1, a2, a3


def test_midseason_swap_priced_stamped_and_cooldown_blocked():
    team, old, young, a1, a2, a3 = _club()
    report = cc.apply_letter_change(
        team, young, [a1, a2], today=DAY, season_started=True,
        rng=random.Random(7))
    assert report["changed"] and report["tier"] in (
        "graceful", "grumbles", "pushback", "extreme")
    assert young.captaincy == "C" and old.captaincy == ""
    # Deposition fallout landed (every tier dips morale/happiness).
    assert old.morale < 70 and old.happiness < 70
    # Tenure reset: swap-back cannot preserve the streak.
    assert old.captain_tenure_years == 0
    assert team._captaincy_last_change == DAY.isoformat()
    # Immediate swap back (the farm) is blocked, letters untouched.
    err = expect_value_error(lambda: cc.apply_letter_change(
        team, old, [a1, a2], today=DAY + timedelta(days=2),
        season_started=True))
    assert err and "cooldown" in err, err
    assert young.captaincy == "C"
    # Idempotent re-save of the same letters is always free.
    same = cc.apply_letter_change(
        team, young, [a2, a1], today=DAY + timedelta(days=2),
        season_started=True)
    assert not same["changed"]
    # After the cooldown the change is allowed again.
    later = cc.apply_letter_change(
        team, old, [a1, a3], today=DAY + timedelta(
            days=cc.LETTER_CHANGE_COOLDOWN_DAYS),
        season_started=True, rng=random.Random(7))
    assert later["changed"] and old.captaincy == "C"
    # Alt Three in, Alt Two out: lost A tenure reset + dip.
    assert a2.captaincy == "" and a2.alternate_tenure_years == 0
    assert a2.morale < 70


def test_preseason_tinkering_free_until_established():
    team, old, young, a1, a2, a3 = _club(season_started=False)
    old.captain_tenure_years = 0  # named five minutes ago, not established
    for cap, alts in ((young, [a1, a2]), (old, [a1, a3]),
                      (young, [a2, a3])):
        rep = cc.apply_letter_change(team, cap, alts, today=DAY,
                                     season_started=False)
        assert rep["changed"] and rep["tier"] is None
    assert getattr(team, "_captaincy_last_change", None) is None
    assert old.morale == 70 and old.happiness == 70


def test_preseason_deposing_established_captain_is_priced():
    team, old, young, a1, a2, a3 = _club(season_started=False)
    rep = cc.apply_letter_change(team, young, [a1, a2], today=DAY,
                                 season_started=False,
                                 rng=random.Random(7))
    assert rep["tier"] is not None
    assert old.morale < 70 and old.captain_tenure_years == 0
    assert team._captaincy_last_change == DAY.isoformat()


def test_persist_pick_path_enforces_guard():
    from game_manager import GameManager
    team, old, young, a1, a2, a3 = _club()
    fake = types.SimpleNamespace(
        current_date=DAY, league=types.SimpleNamespace(standings={}),
        news_log=[])
    fake._captaincy_season_started = (
        lambda t: GameManager._captaincy_season_started(fake, t))
    fake._cap_letter_is_goalie = GameManager._cap_letter_is_goalie
    # Validate surfaces the cooldown after a change...
    GameManager._persist_captaincy_pick(
        fake, team, "Young Star", "Alt One", "Alt Two")
    assert young.captaincy == "C" and old.morale < 70
    err = GameManager._validate_captaincy_pick(
        fake, team, "Old Cap", "Alt One", "Alt Two")
    assert err and "cooldown" in err, err
    # ...and persist itself refuses the swap-back.
    err = expect_value_error(lambda: GameManager._persist_captaincy_pick(
        fake, team, "Old Cap", "Alt One", "Alt Two"))
    assert err and "cooldown" in err, err
    assert young.captaincy == "C"


def test_mp_host_derives_deposition_without_client_payload():
    from game_manager_mp import MultiplayerMixin
    team, old, young, a1, a2, a3 = _club()
    for i, p in enumerate(team.roster):
        p.id = f"p{i}"
    host = types.SimpleNamespace(
        current_date=DAY, league=types.SimpleNamespace(standings={}),
        _mp_team_player=lambda t, pid: next(
            (p for p in t.roster if p.id == pid), None),
        _mp_is_goalie=lambda p: False,
        _captaincy_season_started=lambda t: True,
        add_news=lambda line: None)
    # No "deposition" in the payload at all: fallout still lands.
    ok, msg = MultiplayerMixin._mp_set_captaincy(
        host, {"captain_id": young.id, "alt_ids": [a1.id, a2.id]},
        team, None)
    assert ok, msg
    assert young.captaincy == "C" and old.morale < 70
    assert old.captain_tenure_years == 0
    # Swap-back inside the cooldown is refused host-side.
    ok, msg = MultiplayerMixin._mp_set_captaincy(
        host, {"captain_id": old.id, "alt_ids": [a1.id, a2.id],
               "deposition": {"tier": "graceful"}},
        team, None)
    assert not ok and "cooldown" in msg, msg
    assert young.captaincy == "C"


def test_stamp_survives_team_serialization():
    import save_load_system as sls
    team, old, young, a1, a2, a3 = _club()
    team._captaincy_last_change = DAY.isoformat()
    # Minimal team shape for _serialize_team's explicit fields.
    for attr, val in (("city", "X"), ("ahl_roster", []),
                      ("prospects", []), ("staff", [])):
        setattr(team, attr, val)
    for p in team.roster:
        p.id = p.full_name
    saver = object.__new__(sls.GameSaveManager)
    data = saver._serialize_team(team)
    assert data["_captaincy_last_change"] == DAY.isoformat()
    # What was written is what is read; the stub players are not.
    data.update(roster=[], ahl_roster=[], prospects=[])
    restored = saver._restore_team(data)
    assert restored._captaincy_last_change == DAY.isoformat()
    # Rivalry stamps ride the record dicts, which save/load copies
    # wholesale (league.rivalries) -- no extra serialization needed.
    set_day(DAY)
    league = types.SimpleNamespace(rivalries=[])
    rs.declare_rivalry_for_gm(league, mkteam("Mine"), mkteam("Opp"),
                              "team")
    copied = [dict(r) for r in league.rivalries]
    assert copied[0]["declared_on"] == DAY.isoformat()
    assert copied[0]["declared_by_key"] == ["club", "Mine"]


if __name__ == "__main__":
    rs.register_date_provider(lambda: _clock["today"])
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except Exception as e:
            failed += 1
            print(f"FAIL {name}: {type(e).__name__}: {e}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
