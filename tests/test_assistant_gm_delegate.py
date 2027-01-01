"""Delegate to Assistant GM: every blocker has a visible delegate
option, it reports what it did, undo restores where feasible, and
non-delegatable stops explain themselves instead of hiding."""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import assistant_gm_delegate as agd


class Player:
    def __init__(self, name):
        self.full_name = name
        self.captaincy = ""
        self.ir_status = "None"
        self.contract = types.SimpleNamespace(salary=1_000_000,
                                              years_remaining=2)


class Msg:
    def __init__(self, mid, action_type, data=None, subject="Decision"):
        self.id = mid
        self.action_type = action_type
        self.action_data = data or {}
        self.action_done = False
        self.subject = subject
        self.sender = "League"
        self.related_player_id = None
        self.related_team = None
        self.game_date_sent = None
        self.date_sent = None
        self.response_deadline = None
        self.requires_response = True
        self.is_read = True
        self.content = ""


class FakeGame:
    def __init__(self):
        self.game_manager = self
        self.news_log = []
        self.current_date = None
        self._captaincy_choice_pending = True
        self.blockers = []
        self.applied = []
        team = types.SimpleNamespace(
            team_name="Test Club",
            roster=[Player("Alpha One"), Player("Bravo Two"),
                    Player("Charlie Three"), Player("Delta Four")],
            ahl_roster=[], prospects=[], lineup={},
            season_mandate=None, season_meeting_pending=True,
            season_meeting_context={"reason": "training_camp"},
            line_control="gm",
            inbox=types.SimpleNamespace(messages=[]))
        self.user_team = team
        self.league = types.SimpleNamespace(free_agents=[Player("Free Agent")],
                                            teams=[team])

    def add_news(self, story):
        self.news_log.append({"date": None, "story": story})

    def get_continue_state(self):
        return ("Continue" if self.blockers else "Next Day",
                list(self.blockers))

    # inbox apply_* recorders (mirror the real GameManager API)
    def apply_rfa_qualifying_decision(self, m, pid, qualify):
        self.applied.append(("rfa", pid, qualify))
        d = m.action_data
        d.setdefault("decided", {})[str(pid)] = qualify

    def apply_buyout_decision(self, m, pid, buyout):
        self.applied.append(("buyout", pid, buyout))
        m.action_data.setdefault("decided", {})[str(pid)] = buyout

    def apply_staff_renewal_decision(self, m, sid, years):
        self.applied.append(("staff", sid, years))
        m.action_data.setdefault("decided", {})[str(sid)] = years

    def apply_offer_sheet_match_decision(self, m, match):
        self.applied.append(("offer_match", match))

    def apply_offer_sheet_trade_alt_decision(self, m, accept):
        self.applied.append(("offer_trade", accept))

    def apply_arbitration_walkaway_decision(self, m, walk):
        self.applied.append(("arbitration", walk))


def test_fake_game_matches_the_real_one():
    import inspect
    from game_manager import GameManager
    for name, fake in vars(FakeGame).items():
        if name.startswith("apply_"):
            real = getattr(GameManager, name)
            want = list(inspect.signature(fake).parameters)
            have = list(inspect.signature(real).parameters)
            assert len(have) >= len(want), name


def _captains_blocker(game):
    def _auto():
        r = game.user_team.roster
        r[0].captaincy = "C"
        r[1].captaincy = "A"
        r[2].captaincy = "A"
        game._captaincy_choice_pending = False
        game.add_news("Auto-named captains: C Alpha One, As Bravo Two, "
                      "Charlie Three.")
    return {"id": "captaincy_choice", "title": "Name your captains",
            "detail": "1C + 2A", "auto_action": ("Auto-pick Captains", _auto)}


def test_captains_delegate_reports_and_undoes():
    game = FakeGame()
    b = _captains_blocker(game)
    game.blockers = [b]
    plan = agd.plan_for(game, b)
    assert plan["available"] and plan["undoable"] and not plan["confirm"]
    assert plan["label"].startswith("Delegate to Assistant GM")

    _orig = b["auto_action"][1]
    def _clear():
        _orig()
        game.blockers = []
    b["auto_action"] = ("Auto-pick Captains", _clear)
    result = agd.run_delegate(game, b)
    assert result["ok"] and result["cleared"] is True
    assert any("C: Alpha One" in ln for ln in result["lines"])
    assert any("Blocker cleared" in ln for ln in result["lines"])
    assert any("Assistant GM (delegated by you)" in n["story"]
               for n in game.news_log), "delegation must hit the feed"
    assert result["undo"] is not None
    ok, _notes = result["undo"]()
    assert ok
    assert all(p.captaincy == "" for p in game.user_team.roster)
    assert game._captaincy_choice_pending is True


def test_roster_demote_delegate_undo_restores_membership():
    game = FakeGame()
    team = game.user_team

    def _demote():
        p = team.roster.pop()
        team.ahl_roster.append(p)
        game.blockers = []
    b = {"id": "roster_limit_23", "title": "Over 23",
         "auto_action": ("Auto-demote (waiver-safe)", _demote)}
    game.blockers = [b]
    result = agd.run_delegate(game, b)
    assert any("Delta Four: NHL roster -> AHL" in ln
               for ln in result["lines"])
    ok, _ = result["undo"]()
    assert ok
    assert [p.full_name for p in team.roster][-1] == "Delta Four"
    assert team.ahl_roster == []


def test_season_meeting_delegate_undo_restores_mandate():
    game = FakeGame()
    team = game.user_team

    def _auto():
        team.season_mandate = {"expected_pace": "climb",
                               "lines_owner": "coach", "meeting_done": True}
        team.season_meeting_pending = False
        team.line_control = "coach"
        game.blockers = []
        return True
    b = {"id": "season_meeting", "title": "Meet with your head coach",
         "auto_action": ("Hold meeting (AI resolution)", _auto)}
    game.blockers = [b]
    result = agd.run_delegate(game, b)
    assert any("Season mandate agreed" in ln for ln in result["lines"])
    ok, _ = result["undo"]()
    assert ok
    assert team.season_mandate is None
    assert team.season_meeting_pending is True
    assert team.line_control == "gm"


def test_non_delegatable_blockers_explain_never_hide():
    game = FakeGame()
    for bid in ("season_integrity", "compliance_check_failed_salary_cap",
                "q:sess:counter"):
        b = {"id": bid, "title": "Stop"}
        plan = agd.plan_for(game, b)
        assert not plan["available"], bid
        assert "No delegate" in plan["reason"]
        result = agd.run_delegate(game, b)
        assert not result["ok"] and result["undo"] is None


def test_missing_auto_actions_synthesized():
    game = FakeGame()
    msg = Msg("m1", "rfa_qualifying",
              {"cards": [{"player_id": 7, "name": "Kid", "qo_amount": 900_000}]})
    game.user_team.inbox.messages = [msg]
    blockers = [
        {"id": "fantasy_draft", "title": "Fantasy draft in progress"},
        {"id": "entry_draft", "title": "Entry draft awaiting your picks"},
        {"id": "inbox_decision_abc", "title": "Inbox decision due",
         "message_id": "m1"},
        {"id": "season_integrity", "title": "Halt"},
    ]
    agd.attach_auto_actions(game, blockers)
    assert blockers[0]["auto_action"] and blockers[1]["auto_action"]
    assert blockers[2]["auto_action"]
    assert "auto_action" not in blockers[3]
    for b in blockers[:3]:
        plan = agd.plan_for(game, b)
        assert plan["available"] and plan["confirm"], b["id"]
        assert not plan["undoable"]


def test_inbox_defaults_are_conservative_and_mark_duplicates():
    game = FakeGame()
    cards = [{"player_id": 7, "name": "Kid", "qo_amount": 900_000},
             {"player_id": 8, "name": "Vet", "qo_amount": 2_000_000}]
    msg = Msg("m1", "rfa_qualifying", {"cards": list(cards)})
    dup = Msg("m2", "rfa_qualifying", {"cards": list(cards)})
    game.user_team.inbox.messages = [msg, dup]
    lines = agd.resolve_inbox_decision(game, msg)
    assert game.applied == [("rfa", 7, True), ("rfa", 8, True)]
    assert msg.action_done and dup.action_done
    assert any("Qualified Kid" in ln for ln in lines)

    game2 = FakeGame()
    buy = Msg("m3", "buyout_window",
              {"cards": [{"player_id": 9, "name": "Anchor"}]})
    staff = Msg("m4", "staff_renewal",
                {"offers": [{"staff_id": 3, "name": "Coach",
                             "role": "head coach"}]})
    arb = Msg("m5", "arbitration_walkaway", {"award_aav": 4_000_000})
    game2.user_team.inbox.messages = [buy, staff, arb]
    agd.resolve_inbox_decision(game2, buy)
    agd.resolve_inbox_decision(game2, staff)
    agd.resolve_inbox_decision(game2, arb)
    assert game2.applied == [("buyout", 9, False), ("staff", 3, 2),
                             ("arbitration", False)]


def test_inbox_trade_declined_never_accepted(monkeypatch):
    game = FakeGame()
    calls = []
    fake_tn = types.SimpleNamespace(
        decline_negotiation=lambda g, nid: calls.append(nid),
        accept_negotiation=lambda g, nid: calls.append(("ACCEPT", nid)))
    monkeypatch.setitem(sys.modules, "trade_negotiation", fake_tn)
    msg = Msg("m1", "trade_offer", {"negotiation_id": "neg-1"})
    game.user_team.inbox.messages = [msg]
    lines = agd.resolve_inbox_decision(game, msg)
    assert calls == ["neg-1"]
    assert msg.action_done
    assert any("Declined" in ln for ln in lines)


def test_inbox_unknown_type_has_no_delegate():
    game = FakeGame()
    msg = Msg("m1", "some_future_decision")
    game.user_team.inbox.messages = [msg]
    b = {"id": "inbox_decision_x", "title": "Due", "message_id": "m1"}
    plan = agd.plan_for(game, b)
    assert not plan["available"]
    lines = agd.resolve_inbox_decision(game, msg)
    assert not msg.action_done
    assert any("No safe" in ln for ln in lines)


def test_failed_delegate_reports_honestly():
    game = FakeGame()
    b = {"id": "salary_cap", "title": "Over cap",
         "auto_action": ("Auto-shed", lambda: False)}
    game.blockers = [b]
    result = agd.run_delegate(game, b)
    assert not result["ok"] and result["cleared"] is False
    assert any("no safe move" in ln for ln in result["lines"])
    assert any("still standing" in ln for ln in result["lines"])


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    class _MP:
        def setitem(self, d, k, v):
            self._old = (d, k, d.get(k))
            d[k] = v
        def undo(self):
            d, k, old = self._old
            if old is None:
                d.pop(k, None)
            else:
                d[k] = old
    for name, fn in tests:
        mp = _MP()
        try:
            import inspect
            if inspect.signature(fn).parameters:
                fn(mp)
            else:
                fn()
            print(f"PASS {name}")
        except Exception as e:
            failed += 1
            import traceback
            traceback.print_exc()
            print(f"FAIL {name}: {e}")
        finally:
            if hasattr(mp, "_old"):
                mp.undo()
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
