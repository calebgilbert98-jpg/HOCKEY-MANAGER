"""Board PD-76 (Claude C, 2027-01-01): ticket pricing can't farm fan
sentiment.

club_finances.set_pricing added +2 sentiment (price under 90% of fair)
and +1 (concessions under 0.85) on every call, with no check that the
prices changed. Pressing Apply Pricing over and over, or bouncing
between two cheap prices, pushed fan sentiment to 100 in seconds."""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import club_finances as cf  # noqa: E402
from test_club_finances import make_club  # noqa: E402


def _club():
    t = make_club("Boston Bruins", user=True)
    cf.ensure_finances(t, season=2026)
    t.fan_sentiment = 50
    return t, cf.fair_ticket_price(t)


def test_pressing_apply_again_moves_nothing():
    t, fair = _club()
    first = cf.set_pricing(t, fair * 0.8, 0.8, when=date(2026, 10, 1))
    assert first["sentiment_delta"] > 0
    after_first = t.fan_sentiment
    for _ in range(20):
        out = cf.set_pricing(t, fair * 0.8, 0.8, when=date(2026, 10, 1))
        assert out["sentiment_delta"] == 0
    assert t.fan_sentiment == after_first


def test_bouncing_between_cheap_prices_pays_once_a_month():
    t, fair = _club()
    for i in range(20):
        cf.set_pricing(t, fair * (0.8 if i % 2 else 0.85), 0.8,
                       when=date(2026, 10, 3))
    october = t.fan_sentiment
    assert october <= 53                        # one +3 lift at most
    cf.set_pricing(t, fair * 0.85, 0.8, when=date(2026, 11, 2))
    assert t.fan_sentiment > october            # a new month, a new lift


def test_price_hikes_still_cost_sentiment():
    t, fair = _club()
    out = cf.set_pricing(t, fair * 1.6, 1.4, when=date(2026, 10, 1))
    assert out["sentiment_delta"] < -3
    out = cf.set_pricing(t, fair * 1.6, 1.4, when=date(2026, 10, 1))
    assert out["sentiment_delta"] == 0          # same prices: no new hit
    assert len(t.club_finances["price_log"]) == 2
