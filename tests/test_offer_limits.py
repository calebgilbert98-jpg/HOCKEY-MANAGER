"""Offers can't be crept up, or thrown low every day until one sticks."""
import os
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import extension_talks as talks  # noqa: E402


def test_an_agent_hears_three_offers_then_rests():
    man, day = NS(full_name="A B"), date(2026, 11, 1)
    for _ in range(talks.OFFERS):
        assert not talks.agent_closed(man, day)
        talks.note_refusal(man, day)
    assert "3 offers" in talks.agent_closed(man, day)
    assert not talks.agent_closed(man, day, "Another Club")
    assert not talks.agent_closed(
        man, day + timedelta(days=talks.REST_DAYS))


def test_nobody_takes_a_job_for_a_dollar():
    """The chance had a floor of 5%, so a dollar a day hired anyone."""
    from native_ui.screens.free_agents import _staff_offer_chance
    from staff_market import acceptance_chance, ask_of
    man = NS(salary=1_000_000, reputation=90, overall_rating=90,
             full_name="Coach", ambition="")
    club = NS(wins=0, losses=0, ot_losses=0, prestige=50)
    ask = ask_of(man)
    assert ask > 0
    assert acceptance_chance(man, club, 1) == 0
    assert _staff_offer_chance(NS(user_team=club), man, 1) == 0
    assert acceptance_chance(man, club, ask) > 0.3


def test_simulate_offers_answers_once_a_day(monkeypatch):
    from native_ui.screens import trade_block as tb
    calls = []
    club = NS(trade_block=[NS(id="7")])
    gm = NS(user_team=club, current_date=date(2026, 11, 1), trade_block=[],
            process_trade_block_offers=lambda: calls.append(1))
    monkeypatch.setattr(tb, "_team_block_list", lambda g: club.trade_block)
    monkeypatch.setattr(tb, "_is_client", lambda g: False)
    assert tb._simulate_offers(gm)[0]
    assert not tb._simulate_offers(gm)[0]
    gm.current_date = date(2026, 11, 2)
    assert tb._simulate_offers(gm)[0]
    assert len(calls) == 2
