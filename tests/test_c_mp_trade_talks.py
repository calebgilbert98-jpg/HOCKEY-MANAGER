"""Lane D (Claude C, 2027-01-01): AI trade talks stop when a person now
runs the partner club.

trade_negotiation.process_due_negotiations answered an offer 1-3 days
after the user sent it. If a multiplayer client claimed the partner
club in between (or the save loaded with it claimed), the AI still
accepted, countered or executed the deal in that human's name."""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import trade_engine  # noqa: E402
import trade_negotiation as tn  # noqa: E402
from game_classes import Team  # noqa: E402


def _app(partner_human):
    user = Team(team_name="User", city="U", division="D", conference="C")
    partner = Team(team_name="Partner", city="P", division="D",
                   conference="C")
    partner.is_human_managed = partner_human
    gm = NS(league=NS(teams=[user, partner]), user_team=user,
            current_date=date(2026, 11, 3), trade_negotiations=[])
    gm.game_manager = gm
    neg = tn.TradeNegotiation(partner_team_name="Partner",
                              user_assets=[{"kind": "player", "id": 1}],
                              partner_assets=[{"kind": "player", "id": 2}],
                              response_due=date(2026, 11, 2),
                              created=date(2026, 11, 1))
    gm.trade_negotiations.append(neg)
    return gm, neg, user


def test_claimed_partner_gets_no_ai_answer(monkeypatch):
    gm, neg, user = _app(partner_human=True)

    def never(*a, **k):
        raise AssertionError("the AI answered for a human club")
    monkeypatch.setattr(trade_engine, "ai_consider_trade", never)
    monkeypatch.setattr(tn, "_complete", never)
    monkeypatch.setattr(tn, "resolve_assets",
                        lambda app, assets: ([object()], []))
    tn.process_due_negotiations(gm)
    assert neg.status == "expired"
    subjects = [m.subject for m in user.inbox.messages]
    assert any("are off" in s for s in subjects)


def test_ai_partner_still_answers(monkeypatch):
    gm, neg, _user = _app(partner_human=False)
    calls = []
    monkeypatch.setattr(tn, "resolve_assets",
                        lambda app, assets: ([object()], []))
    monkeypatch.setattr(trade_engine, "ai_consider_trade",
                        lambda *a, **k: calls.append(1) or NS(
                            decision="reject", message="no", counter=None))
    tn.process_due_negotiations(gm)
    assert calls == [1]
    assert neg.status == "declined"
