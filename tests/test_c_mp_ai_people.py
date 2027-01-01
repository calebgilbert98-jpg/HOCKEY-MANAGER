"""Lane D (Claude C, 2027-01-01, board PD-72): the AI stops running the
people side of a remote human club.

A club claimed by a multiplayer client is `is_human_managed` but not
`is_user_team`. These five places only knew the local user, so on a
host the AI poached a client's staff (and let the client's club poach),
resolved its coach check-ins, answered its coach's role requests,
deposed its captain, and rewrote its tactics before games against the
host. Each guard now sits inside the AI function itself."""
import os
import random
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import adaptive_rivals  # noqa: E402
import captaincy_change  # noqa: E402
import coach_checkins  # noqa: E402
import coach_role_requests  # noqa: E402
import staff_poaching  # noqa: E402


def _club(name, human=False, user=False, staff=()):
    return NS(team_name=name, is_user_team=user, is_human_managed=human,
              staff=list(staff), roster=[], reputation=60)


def test_staff_poaching_leaves_a_client_club_alone(monkeypatch):
    seen = {"poachers": [], "victims": []}
    host = _club("Host", human=True, user=True)
    client = _club("Client", human=True, staff=[NS(owner="Client")])
    ai1 = _club("Ai1", staff=[NS(owner="Ai1")])
    ai2 = _club("Ai2", staff=[NS(owner="Ai2")])
    monkeypatch.setattr(staff_poaching, "_has_head_coach",
                        lambda t: seen["poachers"].append(t.team_name) or True)
    monkeypatch.setattr(staff_poaching, "_candidate_lane",
                        lambda s, hc: seen["victims"].append(s.owner) or None)
    league = NS(teams=[host, client, ai1, ai2])
    staff_poaching.offseason_staff_poach(league, user_team=host,
                                         rng=random.Random(3))
    assert "Client" not in seen["poachers"]
    assert "Client" not in seen["victims"]
    assert set(seen["poachers"]) == {"Ai1", "Ai2"}


def test_client_club_gets_its_check_in_to_answer(monkeypatch):
    calls = []
    host = _club("Host", human=True, user=True)
    client = _club("Client", human=True)
    ai = _club("Ai")
    monkeypatch.setattr(coach_checkins, "_postseason_underway",
                        lambda league: False)
    monkeypatch.setattr(coach_checkins, "_maintain_team",
                        lambda t, is_user, gm: calls.append(
                            (t.team_name, is_user)))
    gm = NS(league=NS(teams=[host, client, ai]), user_team=host)
    coach_checkins.maybe_arm_checkins(gm)
    assert calls == [("Host", True), ("Client", True), ("Ai", False)]


def test_no_ai_role_requests_for_a_human_club():
    client = _club("Client", human=True)
    assert coach_role_requests.ai_gm_role_requests(
        client, NS(name="Coach"), rng=random.Random(1)) == 0
    assert not hasattr(client, "_role_request_day")   # cadence untouched


def test_ai_role_requests_still_tick_for_an_ai_club():
    ai = _club("Ai")
    coach_role_requests.ai_gm_role_requests(ai, None, rng=random.Random(1))
    assert ai._role_request_day == 1


def test_ai_never_deposes_a_human_club_captain(monkeypatch):
    def boom(p):
        raise AssertionError("looked at a human club's roster")
    monkeypatch.setattr(captaincy_change, "_skater", boom)
    for club in (_club("Client", human=True),
                 _club("Host", human=True, user=True)):
        club.roster = [NS(captaincy="C")]
        assert captaincy_change.ai_consider_captaincy_change(
            club, NS()) is None


def test_human_club_is_never_the_adapting_side(monkeypatch):
    touched = []
    monkeypatch.setattr(adaptive_rivals._tx, "ensure_team_tactics",
                        lambda t: touched.append(t.team_name))
    client, host = _club("Client", human=True), _club("Host", True, True)
    assert adaptive_rivals.plan_adaptation(client, host, []) == []
    assert adaptive_rivals.adapt_for_opponent(client, host, []) == []
    assert touched == []
    # An AI club still plans (it reads both clubs' tactics).
    adaptive_rivals.plan_adaptation(_club("Ai"), host, [])
    assert touched[:2] == ["Ai", "Host"]
