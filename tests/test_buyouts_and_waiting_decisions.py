"""Bought-out players reach free agency; unanswered decisions stay put."""
from datetime import date

import buyout_window as bw
import game_classes as gc
from ai_team_management import _bought_out
from game_classes import EmailInbox, EmailMessage, League, Player
from game_classes import PlayerPosition


def _club_with_player():
    lg = League("NHL")
    lg.current_date = date(2027, 6, 20)
    lg.free_agents = []
    team = lg.teams[0]
    p = Player("Big", "Deal", 31, PlayerPosition.CENTER)
    p.contract.salary, p.contract.years_remaining = 6_000_000, 3
    p.contract.no_trade_clause = p.contract.no_movement_clause = False
    team.is_user_team = True
    team.roster = [p]
    return lg, team, p


def test_bought_out_player_is_a_free_agent():
    lg, team, p = _club_with_player()
    assert bw.execute_buyout(lg, team, p, 2027)[3]
    assert lg.free_agents == [p] and team.roster == []
    assert p.contract.years_remaining == 0
    assert team.buyout_cap_hits
    # His old club waits a year; everyone else may call.
    assert _bought_out(p, team, date(2027, 7, 2))
    assert not _bought_out(p, lg.teams[1], date(2027, 7, 2))
    assert not _bought_out(p, team, date(2028, 7, 2))


def test_refused_buyout_changes_nothing():
    lg, team, p = _club_with_player()
    # Only the club that holds his contract can buy him out.
    assert not bw.execute_buyout(lg, lg.teams[1], p, 2027)[3]
    assert lg.free_agents == [] and team.roster == [p]


def test_a_clause_does_not_stop_a_buyout():
    lg, team, p = _club_with_player()
    p.contract.no_movement_clause = True
    assert bw.execute_buyout(lg, team, p, 2027)[3]
    assert lg.free_agents == [p]


def test_full_inbox_keeps_the_open_decision():
    box = EmailInbox()
    ask = EmailMessage(subject="Re-sign?", action_type="staff_renewal",
                       date_sent=date(2027, 7, 1))
    done = EmailMessage(subject="Old", action_type="trade_offer",
                        action_done=True, date_sent=date(2027, 7, 1))
    for m in (ask, done):
        box.add_message(m)
    for i in range(80):
        box.add_message(EmailMessage(subject="News %d" % i,
                                     date_sent=date(2027, 7, 2)))
    assert ask in box.messages and done not in box.messages


def test_mail_ages_by_the_career_not_the_pc_clock(monkeypatch):
    class Late(date):
        @classmethod
        def today(cls):
            return cls(2035, 1, 1)
    monkeypatch.setattr(gc, "date", Late)
    box = EmailInbox()
    for i in range(3):
        box.add_message(EmailMessage(subject="M%d" % i,
                                     date_sent=Late(2026, 10, 1 + i)))
    assert len(box.messages) == 3
