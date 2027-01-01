"""Lane D (Claude C, 2027-01-01): async-league caretakers, host consent
and retry dedupe.

- refresh_caretakers listed every AI club (gm_id None) as "AI caretaker
  running (GM absent)" in the digest.
- Host approval "spoke for" a partner in caretaker_teams, which includes
  human clubs whose GM missed rounds, so the host could take assets
  from an absent human GM.
- finish_round cleared the seen client ids, so a client that resent a
  trade after the round rolled over got it booked twice."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from async_mp_league import AsyncMPLeague  # noqa: E402
from multiplayer.async_bridge import AsyncHostSession, gm_id_for_team  # noqa: E402


def _league():
    return AsyncMPLeague(
        "t", host_gm_id="gm:H",
        teams={"H": "gm:H", "AWAY": "gm:AWAY", "AI": None},
        player_owners={"p1": "H", "p2": "AWAY", "p3": "AI"},
        deadline=100.0, caretaker_missed_rounds=2)


def test_ai_club_is_not_a_caretaker():
    lg = _league()
    lg.last_seen.update({"gm:H": 40.0, "gm:AWAY": 40.0})
    assert lg.refresh_caretakers(50.0) == []
    lg.missed_rounds["AWAY"] = 2
    assert lg.refresh_caretakers(50.0) == ["AWAY"]


def test_host_approval_does_not_speak_for_absent_human():
    lg = _league()
    lg.caretaker_teams.add("AWAY")
    sub = lg.submit("H", "gm:H", "trade",
                    {"partner_team": "AWAY", "give": ["p1"], "get": ["p2"]},
                    submitted_at=10.0)
    lg.host_decide(sub.submission_id, approve=True)
    ok, reason, _d, _p = lg._validate_trade(sub, "gm:H")
    assert not ok and reason == "partner_not_consented"


def test_host_approval_still_speaks_for_ai_club():
    lg = _league()
    sub = lg.submit("H", "gm:H", "trade",
                    {"partner_team": "AI", "give": ["p1"], "get": ["p3"]},
                    submitted_at=10.0)
    lg.host_decide(sub.submission_id, approve=True)
    ok, reason, _d, _p = lg._validate_trade(sub, "gm:H")
    assert reason != "partner_not_consented"


def test_retry_after_round_rollover_is_not_booked_twice():
    def canon():
        return ({"H": gm_id_for_team("H"), "C": gm_id_for_team("C")},
                {"p1": "H", "p2": "C"}, [], {})
    s = AsyncHostSession("H", canon)
    s.enable()
    payload = {"partner_team": "H", "give": ["p2"], "get": ["p1"]}
    first = s.submit("C", "trade", payload, client_submission_id="abc",
                     now=1.0)
    assert first["ok"]
    s.resolve(force=True, now=2.0)
    s.finish_round([], now=3.0)
    again = s.submit("C", "trade", payload, client_submission_id="abc",
                     now=4.0)
    assert again.get("duplicate") is True
    assert again["submission_id"] == first["submission_id"]
    assert not [x for x in s.league.inbox if x.kind == "trade"]
