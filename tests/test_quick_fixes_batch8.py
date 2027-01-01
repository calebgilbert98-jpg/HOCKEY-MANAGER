"""Quick-fix queue, batch 8: reputation, roster limits and the main window."""
import os
import subprocess
import sys
import types
from types import SimpleNamespace as NS

import pytest

import reputation_system as rep
import roster_limits as rl
from game_classes import (Contract, Player, PlayerPosition, Staff, StaffRole,
                          Team)
from salary_cap_system import league_minimum_salary

POS = ([PlayerPosition.CENTER] * 4 + [PlayerPosition.LEFT_WING] * 4
       + [PlayerPosition.RIGHT_WING] * 4 + [PlayerPosition.LEFT_DEFENSE] * 3
       + [PlayerPosition.RIGHT_DEFENSE] * 3 + [PlayerPosition.GOALIE] * 2)


def _player(i, pos, age=27):
    p = Player(first_name=f"F{i}", last_name=f"L{i}", age=age,
               primary_position=pos)
    p.contract = Contract(salary=900_000, years_remaining=2)
    return p


def _club(name="Boston Bruins", n=20, start=0):
    t = Team(team_name=name, city=name, division="Atlantic",
             conference="Eastern")
    t.league_name = "National Hockey League"
    t.roster = [_player(start + i, POS[i]) for i in range(n)]
    for p in t.roster:
        p.team_name = name
    return t


class _App(NS):
    def send_email_to_team(self, team, msg):
        self.mail.append((team, msg))


def _app(team, *others, **kw):
    lg = NS(teams=[team, *others], free_agents=[], waiver_list=[],
            rivalries=[], season_year=2026, standings={})
    return _App(user_team=team, league=lg, current_date=None, mail=[],
                news_log=[], add_news=lambda *_: None, **kw)


def test_blocker_check_changes_nothing():
    t = _club(n=19)                      # one goalie short
    t.ahl_roster = [_player(50, PlayerPosition.GOALIE)]
    before = list(t.roster), list(t.ahl_roster)
    blockers = rl.roster_limit_blockers(_app(t))
    assert (t.roster, t.ahl_roster) == before
    assert [b["id"] for b in blockers] == ["dress_minimum"]


def test_daily_pass_recalls_and_tells_the_gm():
    t = _club(n=19)
    t.ahl_roster = [_player(50, PlayerPosition.GOALIE)]
    app = _app(t)
    rl.user_roster_compliance(t, app=app)
    assert rl.can_dress_lineup(t) and not rl.roster_limit_blockers(app)
    assert app.mail and app.mail[0][0] is t


def test_daily_pass_leaves_the_call_to_a_gm_who_wants_it():
    t = _club(n=19)
    t.ahl_roster = [_player(50, PlayerPosition.GOALIE)]
    app = _app(t, auto_recall_on_shortage=False)
    rl.user_roster_compliance(t, app=app)
    assert not rl.can_dress_lineup(t)


def test_short_club_does_not_jump_the_waiver_queue():
    t, other = _club(n=19), _club("Ottawa Senators", start=100)
    wired = _player(60, PlayerPosition.GOALIE)
    wired.on_waivers = False
    app = _app(t, other)
    other.ahl_roster = [wired]
    app.league.waiver_list = [wired]
    rl.ensure_legal_lineup(t, league=app.league, app=app)
    assert wired not in t.roster or getattr(wired, "emergency_loan_from", "")


def test_loan_goes_home_by_name_or_waits():
    t, donor = _club(), _club("Ottawa Senators", start=100)
    p = _player(70, PlayerPosition.CENTER)
    p.emergency_loan_from, p.emergency_loan_home_name = (donor.team_name,) * 2
    t.roster.append(p)
    assert rl.release_unneeded_fillers(t, league=NS(teams=[t])) == 0
    assert p in t.roster and p not in t.ahl_roster
    assert rl.release_unneeded_fillers(t, league=NS(teams=[t, donor])) == 1
    assert p in donor.ahl_roster and p not in t.roster


def test_lineup_check_fails_closed_and_fillers_cost_the_minimum(monkeypatch):
    t = _club()
    filler = rl.make_emergency_filler(PlayerPosition.CENTER, team=t)
    assert filler.contract.salary == league_minimum_salary()
    monkeypatch.setattr(rl, "_unique_players", lambda *_: 1 / 0)
    assert rl.would_break_dress_minimum(t, [t.roster[0]])


def test_sending_down_a_waiver_eligible_man_uses_the_wire():
    t = _club(n=20)
    vet, kid = _player(80, POS[0], age=31), _player(81, POS[0], age=19)
    vet.nhl_games_played = vet.career_games = 500
    t.roster += [vet, kid]
    app = _app(t)
    import waiver_logic
    real = waiver_logic.is_waiver_eligible
    waiver_logic.is_waiver_eligible = lambda p: p is vet
    try:
        assert rl._send_down(app, t, kid) and not rl._send_down(app, t, vet)
    finally:
        waiver_logic.is_waiver_eligible = real
    assert vet.on_waivers and vet.waiver_placed_by_human in (True, False)
    assert not kid.on_waivers and kid in t.ahl_roster


def test_auto_lineup_needs_no_qt():
    code = ("import sys, auto_lineup; "
            "sys.exit(any(m.startswith('PySide6') for m in sys.modules))")
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
    from auto_lineup import auto_populate_team_lines
    t = _club()
    t.lineup = {}
    assert auto_populate_team_lines(t)
    assert t.lineup["C1"] and t.lineup["F1_C"] is t.lineup["C1"]
    hurt = t.lineup["C1"]
    hurt.is_injured = True
    t.roster.append(_player(90, PlayerPosition.CENTER))
    assert auto_populate_team_lines(t) and t.lineup["C1"] is not hurt


def test_every_coach_lookup_finds_the_same_man():
    import coach_practice
    t = _club()
    ahl = Staff(first_name="A", last_name="H", role=StaffRole.HEAD_COACH)
    ahl.assignment = "ahl"
    nhl = Staff(first_name="N", last_name="H", role=StaffRole.HEAD_COACH)
    nhl.assignment = "nhl"
    t.staff = [ahl, nhl]
    for look in (rep._head_coach_of, rep._tick_head_coach,
                 rep._tactics_coach, coach_practice.head_coach_of):
        assert look(t) is nhl
    assert rep.opp_head_coach_of([], t) is nhl


def test_rivalry_index_follows_the_list():
    store = []
    rep.add_rivalry(store, "Ann Ek", "Bo Dahl", "gm_gm", 25, "x", "s")
    assert rep.rivalry_between(store, "Bo Dahl", "Ann Ek")
    rep.add_rivalry(store, "Ann Ek", "Cy Falk", "gm_gm", 30, "y", "s")
    assert rep.rivalry_between(store, "Cy Falk", "Ann Ek", "gm_gm")
    del store[0]
    assert rep.rivalry_between(store, "Bo Dahl", "Ann Ek") is None


def test_trade_read_moves_respect_once(monkeypatch):
    a, b = _club(), _club("Ottawa Senators", start=100)
    lg = NS(teams=[a, b], rivalries=[], standings={})
    nudges = []
    monkeypatch.setattr(rep, "_nudge_gm_rep",
                        lambda t, d, r: nudges.append((t.team_name, d)))
    before = rep.gm_gm_respect(lg, a, b)
    rep._credit_trade_read(lg, a, b, "sold_low")
    assert rep.gm_gm_respect(lg, a, b) == before + 3
    assert nudges == [("Boston Bruins", 3), ("Ottawa Senators", -3)]


def test_a_club_is_not_a_staff_member_and_backfill_is_repeatable():
    assert not rep._is_staff_entity(_club())
    got = []
    for _ in range(2):
        s = types.SimpleNamespace(id="s1", role="Scout", reputation=0)
        rep.ensure_reputation_fields(s)
        got.append(getattr(s, "leadership", None))
    assert got[0] == got[1] and 40 <= got[0] <= 85


def test_market_reset_skips_the_farm_clubs():
    nhl, ahl = _club(), _club("Providence Bruins", start=100)
    ahl.league_name = "American Hockey League"
    assert rep._nhl_teams(NS(teams=[nhl, ahl])) == [nhl]
    import staff_poaching
    assert staff_poaching._nhl_teams(NS(teams=[nhl, ahl])) == [nhl]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
