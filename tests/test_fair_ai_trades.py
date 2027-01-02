# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Both clubs look at the price when computer clubs trade (PD-59)."""
from types import SimpleNamespace as NS

import pytest

import trade_engine as te
import trade_market as tm


@pytest.fixture
def prices(monkeypatch):
    """Everything is worth its own .worth, whoever looks."""
    def worth(a, perceiver_team=None, **_k):
        return a.worth
    monkeypatch.setattr(te, "asset_value", worth)
    monkeypatch.setattr(te, "player_trade_value", worth)
    monkeypatch.setattr(tm, "contract_worth",
                        lambda p: (getattr(p, "deal", 1.0), ""))


def thing(worth, **kw):
    return NS(worth=worth, id=worth, **kw)


def test_the_seller_turns_down_a_light_offer(prices):
    star = thing(1000)
    assert not tm.enough_for_seller(None, star, [thing(120)] * 3)
    assert tm.enough_for_seller(None, star, [thing(500), thing(380)])


@pytest.mark.parametrize("why", [
    dict(deal=0.5), dict(transfer_requested=True)])
def test_he_takes_less_with_a_reason(prices, why):
    offer = [thing(500), thing(270)]
    assert not tm.enough_for_seller(None, thing(1000), offer)
    assert tm.enough_for_seller(None, thing(1000, **why), offer)


def test_a_cut_asking_price_counts_but_has_a_floor(prices):
    p = thing(1000)
    assert tm.seller_floor(None, p, {"ask_points": 900}) == 765
    assert tm.seller_floor(None, p, {"ask_points": 10}) == \
        pytest.approx(595)


def test_bids_are_sized_not_stuffed_with_small_picks():
    cands = [("pick", thing(w)) for w in (40, 45, 50, 300, 620, 2000)]
    got, total = tm._fitted_bid(cands, 1000, lambda c: c[1].worth,
                                lambda assets: True)
    assert 900 <= total <= 1080
    assert [a.worth for a in got][:2] == [620, 300]


def test_the_buyer_has_a_limit_and_need_stretches_it(prices):
    p = thing(1000)
    assert not tm.too_dear_for_buyer(None, p, [thing(1100)])
    assert tm.too_dear_for_buyer(None, p, [thing(1000), thing(300)])
    assert not tm.too_dear_for_buyer(None, p, [thing(1000), thing(300)], 1.0)
    assert tm.too_dear_for_buyer(None, p, [thing(1000), thing(500)], 1.0)
