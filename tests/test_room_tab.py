"""Morale's Room tab says who is unhappy and why, from the rules that move
his mood."""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from native_ui import room_mood as rm

TEAM = NS(team_name="Detroit Red Wings", roster=[], recent_results=[])


def man(**kw):
    base = dict(id=1, full_name="Al Ames", morale=70, happiness=70,
                squad_status="Regular Starter", nationality="Canada",
                birthplace="", stats=NS(games_played=40), is_injured=False)
    return NS(**{**base, **kw})


def texts(p, **kw):
    return [t for _w, t in rm.reasons(p, TEAM, 50, **kw)]


def test_a_benched_regular_says_so():
    p = man(stats=NS(games_played=12))
    why = rm.reasons(p, TEAM, 50)
    assert rm.mind_line(p, why) == (
        "Wants to play more: 12 of 50 games, and he sees himself as "
        "a regular")
    assert rm.needs_you(p, why)
    # Hurt men miss games; that is not a complaint about ice time.
    assert not any("play more" in t
                   for t in texts(man(stats=NS(games_played=12),
                                      is_injured=True)))


def test_asking_to_leave_comes_first():
    p = man(transfer_requested=True, stats=NS(games_played=2), morale=90)
    why = rm.reasons(p, TEAM, 50, {"label": "Tuning out"})
    assert why[0][1] == "Has asked to leave" and rm.needs_you(p, why)


def test_a_settled_man_needs_nothing():
    p = man()
    why = rm.reasons(p, TEAM, 50, {"label": "Neutral"})
    assert why == [] and not rm.needs_you(p, why)
    assert rm.mind_line(p, why) == "Nothing pressing"


def test_reading_changes_nobody():
    p = man(transfer_requested=True, promise_made="more_icetime")
    before = dict(vars(p))
    rm.reasons(p, TEAM, 50, {"label": "Bought in"})
    assert vars(p) == before
