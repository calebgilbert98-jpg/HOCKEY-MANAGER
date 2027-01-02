"""You can't haggle an extension down to his lowest yes, and a man who
wants out costs more or won't talk."""
import os
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import extension_talks as et  # noqa: E402

DAY = date(2026, 11, 2)


def man(**kw):
    p = NS(full_name="Al Ames", happiness=70, transfer_requested=False, **kw)
    p.negotiate_contract = lambda salary, years: salary >= 5_000_000
    return p


def test_a_content_man_answers_as_before():
    assert et.decide(man(), 5_000_000, 3, DAY)
    assert not et.decide(man(), 4_999_999, 3, DAY)


def test_creeping_up_ends_the_talks():
    p = man()
    for offer in (4_000_000, 4_300_000, 4_600_000):
        assert not et.decide(p, offer, 3, DAY)
    assert "stopped listening" in et.refusal(p, DAY)
    assert not et.decide(p, 9_000_000, 3, DAY)
    later = DAY + timedelta(days=et.REST_DAYS)
    assert et.refusal(p, later) == "" and et.offers_left(p, later) == 3
    assert et.decide(p, 5_000_000, 3, later)


def test_an_unhappy_man_costs_more():
    p = man()
    p.happiness = 15
    assert not et.decide(p, 5_000_000, 3, DAY)
    assert et.decide(p, 6_300_000, 3, DAY)


def test_a_man_who_wants_out_must_be_won_back():
    p = man()
    p.happiness, p.transfer_requested = 20, True
    assert "Win him back" in et.refusal(p, DAY)
    assert not et.decide(p, 20_000_000, 3, DAY)
    p.happiness = 60
    assert et.decide(p, 5_000_000, 3, DAY)
    assert not p.transfer_requested


def test_a_presser_lifts_the_room_once_in_five_days(monkeypatch):
    import reputation_system as rs
    now = [DAY]
    monkeypatch.setattr(rs, "_now_provider", lambda: now[0])
    team = NS(staff=[], roster=[])
    got = []
    for _ in range(10):
        got.append(rs.press_lift(team, 3))
        assert rs.press_lift(team, -2) == -2
        now[0] += timedelta(days=1)
    assert got == [3, 0, 0, 0, 0, 3, 0, 0, 0, 0]
