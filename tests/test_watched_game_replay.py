# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""A watched game reads in Replay and the box score like any other, and a
fight names both men."""
from types import SimpleNamespace as NS

import commentary_micro_events as cme
from bulk_event_model import watched_event_log
from game_manager import GameManager

A, B, G = (NS(id=i, full_name=n) for i, n in
           ((1, "Al Ames"), (2, "Bo Birch"), (3, "Cy Cole")))


def _ev(kind, **kw):
    return dict({"type": kind, "period": 2, "t": 1260.0, "spatial": True,
                 "home_score": 1, "away_score": 0}, **kw)


LOG = [_ev("skate"), _ev("pass", player=A), _ev("shot", player=A),
       _ev("goalie_freeze", goalie=G),
       _ev("goal", player=A, scorer=A, shooter=A, goalie=G, assists=[B],
           quality=0.2, strength="ev"),
       _ev("save", player=A, shooter=A, goalie=G, quality=0.03),
       _ev("penalty", player=B, minutes=2, infraction="hooking"),
       _ev("fight", player=A, opponent=B, winner=B)]


def test_a_watched_game_is_stored_like_every_other():
    rows = watched_event_log(LOG)
    assert [r["type"] for r in rows] == ["GOAL", "SAVE", "PENALTY", "FIGHT"]
    goal, save, penalty, fight = (r["details"] for r in rows)
    assert goal["scorer_id"] == 1 and goal["assist_ids"] == [2]
    assert goal["goaltender_id"] == 3 and goal["shot_quality"] == "high"
    assert save["shot_quality"] == "low"
    assert penalty["player_id"] == 2 and penalty["infraction"] == "hooking"
    assert (fight["player_id"], fight["opponent_id"],
            fight["winner_id"]) == (1, 2, 2)
    assert all(r["timestamp"] == 60.0 and r["period"] == 2 for r in rows)


def test_only_a_watched_log_is_converted():
    full = [{"type": "GOAL_ADVANCED", "timestamp": 5, "details": {}}]
    assert GameManager._stored_event_log(NS(event_log=full)) is full
    assert GameManager._stored_event_log(NS(event_log=None)) == []
    assert len(GameManager._stored_event_log(NS(event_log=LOG))) == 4


def test_the_live_line_names_both_fighters():
    for winner in (A, None):
        for t in range(12):
            ev = cme.enrich_event(_ev("fight", player=A, opponent=B,
                                      winner=winner, clock=t))
            assert "Al Ames" in ev["commentary"]
            assert "Bo Birch" in ev["commentary"]
    # Full sim's event without an opponent keeps its own lines.
    assert "Al Ames" in cme.enrich_event(
        _ev("fight", player=A, team="X"))["commentary"]
