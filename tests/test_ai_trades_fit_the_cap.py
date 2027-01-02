# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Two computer clubs never make a deal one of them can't fit under the cap.
Clubs that did went $3-10M over and buried half their lineup the same night."""
import random
from datetime import date

import pytest

import salary_cap_system as sc
import trade_engine as te
import trade_market as tm
from game_manager import GameManager


@pytest.fixture(scope="module")
def game():
    random.seed(5)
    gm = GameManager()
    gm._headless_sim = True
    gm.apply_startup_settings({
        "database_size": "Small", "fantasy_draft": False,
        "user_league": "NHL", "gm_name": "A"})
    gm.set_user_team("Detroit Red Wings")
    gm.setup_new_game()
    gm.current_date = date(2026, 11, 2)
    return gm


def _deal(game, room):
    """A $10M man for a cheap one, with this much room at the buyer."""
    clubs = [t for t in game.league.teams
             if t.league_name == "National Hockey League"
             and not t.is_user_team]
    seller, buyer = clubs[0], clubs[1]

    def free(p):
        c = p.contract
        c.no_trade_clause = c.no_movement_clause = False
        return "GOAL" not in str(p.primary_position).upper()
    star = next(p for p in seller.roster if free(p))
    cheap = next(p for p in buyer.roster if free(p))
    star.contract.salary, star.contract.signing_bonus = 10_000_000, 0
    cheap.contract.salary, cheap.contract.signing_bonus = 1_000_000, 0
    for club, extra in ((seller, 30_000_000), (buyer, room)):
        club.salary_cap += extra - sc.cap_headroom(club)
    te.invalidate_day_cache(seller, buyer)
    done = tm._execute_market_deal(
        game, game.league, {"player_id": star.id}, star, seller, buyer,
        [cheap], game.current_date)
    return done, star in buyer.roster, sc.cap_headroom(buyer)


def test_a_deal_that_doesnt_fit_is_off(game):
    done, moved, _room = _deal(game, 2_000_000)
    assert not done and not moved


def test_one_that_fits_goes_through(game):
    done, moved, room = _deal(game, 12_000_000)
    assert done and moved and room >= 0


def test_a_star_package_is_checked_too(game, monkeypatch):
    """Offers for stars are rebuilt into packages after the cap check."""
    clubs = [t for t in game.league.teams
             if t.league_name == "National Hockey League"
             and not t.is_user_team]
    seller, buyer = clubs[2], clubs[3]
    star = max(seller.roster, key=lambda p: p.overall_rating())
    star.contract.salary = 12_000_000
    buyer.salary_cap += 500_000 - sc.cap_headroom(buyer)
    te.invalidate_day_cache(seller, buyer)
    small = min(buyer.roster, key=lambda p: p.contract.salary)
    monkeypatch.setattr(tm, "_is_headliner", lambda *a: True)
    monkeypatch.setattr(tm, "_shape_headliner_bid", lambda *a, **k: [small])
    bid = tm.build_bid(game, game.league, buyer, star, seller, 500)
    assert list(bid) != [small]
    assert not bid or te._cap_ok_after(
        buyer, list(bid), [star], retention=bid.retention or None)


def test_the_seller_has_to_fit_what_comes_back(game, monkeypatch):
    """On deadline day the offer goes straight to the deal. A club with no
    room can't trade a cheap man for a dear one either."""
    clubs = [t for t in game.league.teams
             if t.league_name == "National Hockey League"
             and not t.is_user_team]
    seller, buyer = clubs[4], clubs[5]
    star = max(seller.roster, key=lambda p: p.overall_rating())
    star.contract.salary, star.contract.signing_bonus = 2_000_000, 0
    dear = max(buyer.roster, key=lambda p: p.overall_rating())
    dear.contract.salary, dear.contract.signing_bonus = 11_000_000, 0
    monkeypatch.setattr(tm, "_is_headliner", lambda *a: True)
    monkeypatch.setattr(tm, "_shape_headliner_bid", lambda *a, **k: [dear])
    monkeypatch.setattr(tm, "too_dear_for_buyer", lambda *a, **k: False)

    def offer(room):
        buyer.salary_cap += 30_000_000 - sc.cap_headroom(buyer)
        seller.salary_cap += room - sc.cap_headroom(seller)
        te.invalidate_day_cache(seller, buyer)
        return tm.build_bid(game, game.league, buyer, star, seller, 500)
    bid = offer(500_000)
    assert dear not in list(bid)
    assert not bid or te._cap_ok_after(
        seller, [star], list(bid), retention=bid.retention or None)
    assert dear in list(offer(30_000_000))
