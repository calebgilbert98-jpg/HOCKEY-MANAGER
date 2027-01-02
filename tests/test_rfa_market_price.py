"""One price for a player: what an offer sheet, an arbitrator and his own
camp think he is worth is what his agent asks in contract talks."""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _man(grade="C", age=29, goals=0):
    return NS(id="m", full_name="A Man", age=age, potential_grade=grade,
              primary_position=NS(value="LW"),
              stats=NS(goals=goals, assists=0, points=goals, games_played=0))


def _price_all(monkeypatch, overall, **kw):
    import market_value as mv
    import player_decision as pd
    import rfa_system as rfa
    import salary_cap_system as scs
    monkeypatch.setattr(scs, "market_pricing_overall", lambda p: overall)
    man = _man(**kw)
    ask = scs.base_ask_dollars(overall, man.age, True, "LW")
    return ask, (mv.estimate_market_value(man), rfa._market_value(man),
                 pd._market_value(man))


def test_every_system_reads_the_same_price(monkeypatch):
    for overall in (64, 75, 82, 92):
        ask, prices = _price_all(monkeypatch, overall)
        assert len(set(prices)) == 1
        assert abs(prices[0] - ask) <= 1


def test_goals_are_not_paid_for_twice(monkeypatch):
    plain = _price_all(monkeypatch, 75)[1]
    assert _price_all(monkeypatch, 75, goals=40)[1] == plain


def test_the_price_rises_with_the_cap(monkeypatch):
    import rfa_system as rfa
    _price_all(monkeypatch, 82)
    league = NS(teams=[NS(salary_cap=208_000_000,
                          league_name="National Hockey League")])
    assert abs(rfa._market_value(_man(), league=league)
               - 2 * rfa._market_value(_man())) <= 2
