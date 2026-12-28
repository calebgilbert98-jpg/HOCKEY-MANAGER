"""Structural pass6 laneA permanent guards: bulk emergent assists.

Repeat class: allocated assists (invented primary p=.75, secondary
dice p=.78 regardless of touches; bulk A/G 1.56 allocated vs spatial
1.125 emergent). Shipped path credits the last two distinct
non-shooter touches in the real touch ledger; no dice. Distributions:
qa_struct6_laneA/REPORT.md (PREREG.md pre-registered).
"""
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from simulation import GameSim


class _P:
    def __init__(self, i):
        self.id = i
        self.full_name = "P%d" % i


class _T:
    def __init__(self, name):
        self.team_name = name


def _sim():
    gs = GameSim.__new__(GameSim)
    gs._touch_ledger = []
    gs.assist_pairs = []
    return gs


def test_emergent_default_shipped():
    assert GameSim.EMERGENT_ASSISTS_V2 is True


def test_solo_goal_unassisted():
    gs, home, shooter = _sim(), _T("Home"), _P(1)
    gs._touch_book(home, shooter)
    assert gs._award_assists(shooter, home) == []


def test_give_and_go_keeps_secondary():
    gs, home = _sim(), _T("Home")
    x, a, b = _P(1), _P(2), _P(3)
    for p in (x, a, b, a):  # X->A->B->A goal: primary B, secondary X
        gs._touch_book(home, p)
    assert gs._award_assists(a, home) == [b, x]


def test_opponent_touch_breaks_chain():
    gs, home, away = _sim(), _T("Home"), _T("Away")
    a, b, opp, shooter = _P(1), _P(2), _P(3), _P(4)
    gs._touch_book(home, a)
    gs._touch_book(home, b)
    gs._touch_book(away, opp)  # interception: chain restarts
    gs._touch_book(home, shooter)
    assert gs._award_assists(shooter, home) == []


def test_thread_passer_not_credited():
    gs, home = _sim(), _T("Home")
    shooter, thread = _P(1), _P(2)
    gs._touch_book(home, shooter)
    # Thread setup man affects shot quality only (pass5 spec).
    assert gs._award_assists(shooter, home, passer=thread) == []


def test_clears_on_goal_faceoff_turnover():
    gs, home = _sim(), _T("Home")
    a, shooter = _P(1), _P(2)
    for clear in (gs._touch_clear,):
        gs._touch_book(home, a)
        gs._touch_book(home, shooter)
        clear()
        assert gs._award_assists(shooter, home) == []
    # Clear call sites are wired in the three possession endings.
    for fn in (GameSim._handle_goal, GameSim._resolve_faceoff,
               GameSim._turnover_possession):
        assert "_touch_clear" in inspect.getsource(fn), fn.__name__


def test_rebound_original_shooter_primary():
    gs, home = _sim(), _T("Home")
    passer, shooter, recoverer = _P(1), _P(2), _P(3)
    gs._touch_book(home, passer)
    gs._touch_book(home, shooter)      # booked at shot resolution
    gs._touch_book(home, recoverer)    # rebound recovery
    assert gs._award_assists(recoverer, home) == [shooter, passer]


def test_no_random_in_emergent_path():
    src = inspect.getsource(GameSim._award_assists_emergent)
    assert "random" not in src
    src = inspect.getsource(GameSim._touch_book)
    assert "random" not in src


def test_booking_sites_wired():
    # Real touches book at pass completion, faceoff, shot, dump
    # retrieval; a future refactor dropping one re-opens the gap.
    assert "_touch_book" in inspect.getsource(GameSim._attempt_pass)
    assert "_touch_book" in inspect.getsource(GameSim._resolve_faceoff)
    assert "_touch_book" in inspect.getsource(
        GameSim._resolve_shot_on_goal)
