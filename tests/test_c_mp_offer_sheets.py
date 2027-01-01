"""Lane D (Claude C, 2027-01-01, board PD-70): multiplayer offer sheets
and RFA answers.

1. GameManager.__init__ set `self._mp_swapped_user_team = None`, which
   hid the mixin method of the same name, so rfa_qualify, arbitration
   walk-away and both offer-sheet answers raised TypeError on a real
   host. The method is now `_mp_acting_as`.
2. `_mp_offer_sheet` let the AI decide the match for a human original
   club. That club now gets the 7-day match message, as in July.
3. The offer-sheet deadline sweep read only the host's inbox, so a
   client's unanswered sheet never expired.
"""
import ast
import os
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from game_classes import EmailMessage, Player, PlayerPosition, Team  # noqa: E402
from game_manager import GameManager  # noqa: E402
import rfa_system as rfa  # noqa: E402


def _team(name, human=False):
    t = Team(team_name=name, city=name, division="D", conference="C")
    t.is_human_managed = human
    return t


def _rfa_player(pid):
    p = Player("Rfa", f"P{pid}", 23, PlayerPosition.CENTER)
    p.id = pid
    p.birth_date = "2003-06-01"
    p.contract.salary = 1_000_000
    p.contract.years_remaining = 0
    return p


def _host(teams, when=date(2026, 7, 5)):
    g = object.__new__(GameManager)
    g.league = NS(teams=teams, season_year=2026, salary_cap_system=None)
    g.current_date = when
    g.user_team = teams[0]
    g.add_news = lambda *a, **k: None
    # What GameManager.__init__ does on every real host.
    g._mp_swapped_user_team = None
    return g


# ------------------------------------------------------------ 1. shadow
def _init_attrs():
    tree = ast.parse(open(os.path.join(ROOT, "game_manager.py"),
                          encoding="utf-8").read())
    cls = next(n for n in tree.body
               if isinstance(n, ast.ClassDef) and n.name == "GameManager")
    init = next(n for n in cls.body
                if isinstance(n, ast.FunctionDef) and n.name == "__init__")
    return {n.attr for n in ast.walk(init)
            if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)
            and isinstance(n.value, ast.Name) and n.value.id == "self"}


def _methods():
    names = set()
    for f in ("game_manager.py", "game_manager_mp.py",
              "game_manager_captaincy.py", "game_manager_inbox.py",
              "multiplayer/host_contracts.py", "multiplayer/host_drafts.py",
              "multiplayer/host_roster.py", "multiplayer/host_staff.py",
              "multiplayer/host_trades.py"):
        tree = ast.parse(open(os.path.join(ROOT, f), encoding="utf-8").read())
        for c in tree.body:
            if not isinstance(c, ast.ClassDef):
                continue
            for m in c.body:
                if not isinstance(m, ast.FunctionDef):
                    continue
                decs = [ast.unparse(d) for d in m.decorator_list]
                if "property" in decs or any(".setter" in d for d in decs):
                    continue
                names.add(m.name)
    return names


# Known, older shadows (code review 2027-01-01): `_mp_host_ready` is read
# as a bool on purpose, and `career` is a dead method. Not new ones.
_KNOWN_SHADOWS = {"_mp_host_ready", "career"}


def test_init_attributes_never_hide_a_method():
    hidden = (_init_attrs() & _methods()) - _KNOWN_SHADOWS
    assert not hidden, f"__init__ attributes hide methods: {sorted(hidden)}"


@pytest.mark.parametrize("handler,action,params", [
    ("_mp_offer_sheet_match", "apply_offer_sheet_match", {"match": True}),
    ("_mp_offer_sheet_trade_alt", "apply_offer_sheet_trade_alt",
     {"accept": True}),
])
def test_offer_sheet_answers_run_on_a_real_host(monkeypatch, handler,
                                                action, params):
    host, client = _team("Host", True), _team("Client", True)
    g = _host([host, client])
    seen = {}

    def fake(app, league, player_id, choice, **kw):
        seen["user_team"] = app.user_team
        return {"ok": True}
    monkeypatch.setattr(rfa, action, fake)
    monkeypatch.setattr(GameManager, "_mp_inbox_decision_spent",
                        lambda *a, **k: False, raising=False)
    monkeypatch.setattr(GameManager, "_mp_find_inbox_msg",
                        lambda *a, **k: None, raising=False)
    monkeypatch.setattr(GameManager, "_mp_force_inbox_done",
                        lambda *a, **k: None, raising=False)
    ok, _msg = getattr(g, handler)(
        dict(params, message_id="m1", player_id=7), client, "Mgr")
    assert ok
    assert seen["user_team"] is client      # ran as the acting club
    assert g.user_team is host              # and put the host back


# ------------------------------------------------ 2. human original club
def _open_gates(monkeypatch, g):
    import transaction_windows
    import salary_cap_system
    import player_decision
    monkeypatch.setattr(transaction_windows, "check_window",
                        lambda *a, **k: (True, ""))
    monkeypatch.setattr(rfa, "own_pick_available",
                        lambda team, yr, rnd: object())
    monkeypatch.setattr(salary_cap_system, "cap_breakdown",
                        lambda team: {"space": 50_000_000})
    monkeypatch.setattr(player_decision, "player_accepts_offer_sheet",
                        lambda *a, **k: (True, 1.0, ["likes the city"]))
    monkeypatch.setattr(g, "_validate_contract_terms",
                        lambda *a, **k: (True, ""), raising=False)


def test_human_original_club_decides_for_itself(monkeypatch):
    offering, original = _team("Offering", True), _team("Original", True)
    host = _team("Host", True)
    p = _rfa_player(41)
    original.roster = [p]
    g = _host([host, offering, original])
    _open_gates(monkeypatch, g)

    def never(*a, **k):
        raise AssertionError("the AI answered for a human club")
    monkeypatch.setattr(rfa, "ai_match_decision", never)
    monkeypatch.setattr(rfa, "execute_offer_sheet", never)

    ok, msg = g._mp_offer_sheet(
        {"player_id": 41, "aav": 3_000_000, "years": 3}, offering, "Mgr")
    assert ok, msg
    assert "7 days" in msg
    assert p in original.roster                 # he stays until they answer
    assert p.offer_sheet_pending
    box = [m for m in original.inbox.messages
           if m.action_type == "offer_sheet_match"]
    assert len(box) == 1
    assert box[0].action_data["offering_team_name"] == "Offering"
    assert not [m for m in host.inbox.messages
                if m.action_type == "offer_sheet_match"]

    # A second club can't sheet him while the first one is open.
    other = _team("Other", True)
    g.league.teams.append(other)
    ok2, msg2 = g._mp_offer_sheet(
        {"player_id": 41, "aav": 3_500_000, "years": 3}, other, "Mgr")
    assert not ok2 and "already has an offer sheet" in msg2


def test_ai_original_club_still_uses_the_ai_decision(monkeypatch):
    offering, original = _team("Offering", True), _team("Original")
    p = _rfa_player(42)
    original.roster = [p]
    g = _host([offering, original])
    _open_gates(monkeypatch, g)
    calls = []
    monkeypatch.setattr(rfa, "ai_match_decision",
                        lambda *a, **k: calls.append(a) or True)
    monkeypatch.setattr(rfa, "apply_offer_sheet_matched",
                        lambda *a, **k: {"ok": True})
    ok, msg = g._mp_offer_sheet(
        {"player_id": 42, "aav": 3_000_000, "years": 3}, offering, "Mgr")
    assert ok and "matched" in msg
    assert len(calls) == 1
    assert not original.inbox.messages


# ----------------------------------------------- 3. the deadline sweep
def _sheet(pid, offering, original, deadline):
    return EmailMessage(
        sender=offering.team_name, subject="Offer sheet", content="x",
        action_type="offer_sheet_match",
        action_data={"player_id": pid, "match_deadline": deadline,
                     "offering_team_name": offering.team_name,
                     "original_team_name": original.team_name})


def test_finders_look_in_the_club_they_are_given():
    host, client = _team("Host", True), _team("Client", True)
    client.inbox.add_message(_sheet(9, host, client, "2026-07-01"))
    app = NS(user_team=host, current_date=date(2026, 7, 9))
    assert rfa._find_offer_sheet_message(app, 9) is None
    assert rfa._find_offer_sheet_message(app, 9, team=client) is not None


def test_deadline_sweep_reaches_a_client_inbox(monkeypatch):
    host, client, ai = (_team("Host", True), _team("Client", True),
                        _team("Ai"))
    today = date(2026, 7, 20)
    past = (today - timedelta(days=1)).isoformat()
    client.inbox.add_message(_sheet(9, host, client, past))
    ai.inbox.add_message(_sheet(10, host, ai, past))
    app = NS(user_team=host, current_date=today, add_news=lambda *a: None)
    league = NS(teams=[host, client, ai])
    done = []
    monkeypatch.setattr(
        rfa, "apply_offer_sheet_match",
        lambda app, league, pid, match, team=None, **k:
        done.append((pid, match, team)) or {"ok": True})
    assert rfa.process_offer_sheet_deadlines(app, league) == 1
    assert done == [(9, False, client)]        # the AI club's box is not read
