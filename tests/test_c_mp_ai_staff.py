"""Lane D (Claude C, 2027-01-01, board PD-75): the AI stops running a
remote human club's staff renewals, season meeting and public GM quotes.

A club a multiplayer client runs is `is_human_managed` but not
`is_user_team`.
1. game_classes.tick_staff_contracts let `ai_renew_staff_decision`
   renew or release that club's expiring staff, so the routed
   `staff_renew` answer had nothing to apply.
2. coach_season_meeting resolved that club's meeting with the AI, which
   overwrites line and tactics control.
3. media_engine posted a "front office" quote in that GM's name after
   home games, with free coach trust and room morale."""
import os
import random
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import coach_season_meeting as csm  # noqa: E402
import game_classes as gc  # noqa: E402
import media_engine  # noqa: E402


def _staffer(name):
    return NS(first_name=name, last_name="Coach", name=f"{name} Coach",
              contract_years=1, role=NS(value="Assistant Coach"))


def test_client_staff_are_held_for_the_renewal_answer(monkeypatch):
    host = NS(team_name="Host", is_user_team=True, is_human_managed=True,
              staff=[_staffer("H")])
    client = NS(team_name="Client", is_user_team=False,
                is_human_managed=True, staff=[_staffer("C")])
    ai = NS(team_name="Ai", is_user_team=False, is_human_managed=False,
            staff=[_staffer("A")], staff_payroll=lambda: 0, staff_budget=9)
    decided = []
    monkeypatch.setattr(gc, "ai_renew_staff_decision",
                        lambda s, t: decided.append(t.team_name) or True)
    league = NS(teams=[host, client, ai], user_team=host,
                staff_renewal_offers=[], free_agent_staff=[])
    gc.tick_staff_contracts(league)
    held = {o["team"].team_name for o in league.staff_renewal_offers}
    assert held == {"Host", "Client"}
    assert decided == ["Ai"]
    assert client.staff[0].contract_years == 0    # still employed, pending


def test_user_team_check_covers_clients():
    league = NS(user_team=None)
    assert gc._is_user_team(league, NS(is_human_managed=True))
    assert not gc._is_user_team(league, NS())


def test_client_season_meeting_is_armed_not_resolved(monkeypatch):
    armed, resolved = [], []
    monkeypatch.setattr(csm, "arm_season_meeting",
                        lambda t, **k: armed.append(t.team_name) or True)
    monkeypatch.setattr(csm, "_maybe_resolve_ai",
                        lambda t, season: resolved.append(t.team_name))
    monkeypatch.setattr(csm, "resolve_ai_season_meeting",
                        lambda t, **k: resolved.append(t.team_name))
    host = NS(team_name="Host", is_user_team=True)
    client = NS(team_name="Client", is_user_team=False,
                is_human_managed=True)
    ai = NS(team_name="Ai", is_user_team=False, is_human_managed=False)
    gm = NS(league=NS(teams=[host, client, ai], season_year=2026),
            user_team=host)
    csm.on_training_camp(gm)
    assert armed == ["Host", "Client"] and resolved == ["Ai"]
    armed.clear(); resolved.clear()
    csm.on_coach_hired(client)            # dressing_room passes no gm
    assert armed == ["Client"] and resolved == []


def test_no_front_office_quote_for_a_human_home_club():
    import inspect
    src = inspect.getsource(media_engine)
    # The guard sits on the step-5 call, after the roll.
    i = src.index("# ---- 5. The front office speaks")
    block = src[i:i + 1400]
    assert "is_human_managed" in block
    assert block.index("rng.random()") < block.index("_human_home")
    assert block.index("_human_home = bool") < block.index(
        "_gm_backing(league, home_team")
