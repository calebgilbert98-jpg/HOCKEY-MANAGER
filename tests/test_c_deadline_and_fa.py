"""Claude C (2027-01-01): the trade deadline manager follows the game,
and the FA scarcity cache expires.

1. is_trade_deadline_day / is_deadline_passed defaulted to the
   computer's clock, not the game date.
2. get_deadline_manager is a singleton that kept the first game manager
   and a latched deadline_passed flag: after one save passed its
   deadline, another save or career in the same session kept the AI
   trade market shut.
3. fa_market_scarcity keyed its cache on league.game_manager, which
   League doesn't have (it is _game_manager), so the first answer for a
   position group was cached forever."""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import trade_deadline_manager as tdm  # noqa: E402
import salary_cap_system as scs  # noqa: E402


def _gm(today, deadline=date(2027, 3, 5)):
    league = NS(teams=[], season_year=2026)
    gm = NS(league=league, current_date=today)
    return gm, deadline


def _mgr(monkeypatch, today, deadline=date(2027, 3, 5)):
    monkeypatch.setattr(tdm, "trade_deadline_date", lambda league: deadline)
    gm, _ = _gm(today, deadline)
    return tdm.TradeDeadlineManager(gm), gm


def test_deadline_day_uses_game_date(monkeypatch):
    m, _ = _mgr(monkeypatch, date(2027, 3, 5))
    assert m.is_trade_deadline_day() is True
    m2, _ = _mgr(monkeypatch, date(2026, 11, 1))
    assert m2.is_trade_deadline_day() is False


def test_passed_uses_game_date(monkeypatch):
    m, gm = _mgr(monkeypatch, date(2027, 2, 1))
    assert m.is_deadline_passed() is False
    gm.current_date = date(2027, 3, 6)
    assert m.is_deadline_passed() is True


def test_latch_does_not_carry_to_another_league(monkeypatch):
    m, gm = _mgr(monkeypatch, date(2027, 3, 6))
    assert m.is_deadline_passed() is True
    # Another save loads into the same manager: new league, before its
    # deadline.
    gm.league = NS(teams=[], season_year=2026)
    gm.current_date = date(2027, 1, 10)
    assert m.deadline_passed is False
    assert m.is_deadline_passed() is False


def test_singleton_rebinds_to_new_game_manager(monkeypatch):
    monkeypatch.setattr(tdm, "trade_deadline_date",
                        lambda league: date(2027, 3, 5))
    if hasattr(tdm.get_deadline_manager, "_instance"):
        del tdm.get_deadline_manager._instance
    gm1, _ = _gm(date(2027, 3, 6))
    gm2, _ = _gm(date(2027, 1, 1))
    a = tdm.get_deadline_manager(gm1)
    assert a.is_deadline_passed() is True
    b = tdm.get_deadline_manager(gm2)
    assert b.game_manager is gm2
    assert b.is_deadline_passed() is False
    assert tdm.get_deadline_manager() is b
    del tdm.get_deadline_manager._instance


def test_fa_scarcity_cache_sees_the_date():
    """The review's check: a stale 0.9 cached with an empty date key
    came back for an empty pool on any later day."""
    scs._SCARCITY_CACHE.clear()
    gm = NS(current_date=date(2026, 7, 2))
    league = NS(teams=[], free_agents=[], _game_manager=gm,
                league_id="cache-test")
    group = scs.position_group("C")
    token = scs._scarcity_league_token(league)
    scs._SCARCITY_CACHE[(token, group, "")] = {
        "multiplier": 0.9, "supply": 9, "demand": 1,
        "signal": "buyers_market", "group": group}
    out = scs.fa_market_scarcity(league, "C")
    assert out["multiplier"] == 1.0 and out["supply"] == 0
    scs._SCARCITY_CACHE.clear()
