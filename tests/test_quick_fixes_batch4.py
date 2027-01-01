"""Batch 4 of reviews/quick-fix-queue.md; the numbers are its rows."""
import random
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class _Client:
    def __init__(self):
        self.sent = []

    def send_action(self, action, params):
        self.sent.append((action, params))


def _client_game(**kw):
    return NS(mp_client=_Client(), mp_host=None,
              user_team=NS(team_name="Mine"), **kw)


@pytest.mark.parametrize("n", [4, 7, 12, 32, 33])
def test_1118_orientation_keeps_every_game_and_balances_home_dates(n):
    from expansion_live import _eulerian_orientation
    edges = [(i, j) for i in range(n) for j in range(i + 1, n)]
    out = _eulerian_orientation(edges, n)
    assert [tuple(sorted(e)) for e in out] == edges
    home, away = Counter(h for h, _ in out), Counter(a for _, a in out)
    assert all(abs(home[v] - away[v]) <= 1 for v in range(n))


def test_1366_shootouts_convert_about_a_third():
    import player_traits as pt
    from attribute_composites import raw_composite
    from game_classes import Player, PlayerPosition
    shooter = Player(first_name="S", last_name="S", age=27,
                     primary_position=PlayerPosition.CENTER)
    goalie = Player(first_name="G", last_name="G", age=27,
                    primary_position=PlayerPosition.GOALIE)
    gap = raw_composite(shooter, "finishing") - raw_composite(
        goalie, "goalie_save")
    want = max(.12, min(.60, pt.SHOOTOUT_BASE + gap * pt.SHOOTOUT_GAP))
    random.seed(1)
    got = sum(pt.resolve_shootout_attempt(shooter, goalie)
              for _ in range(6000)) / 6000
    assert pt.SHOOTOUT_BASE == 0.32
    assert abs(got - want) < 0.05


def test_782_the_defending_club_cannot_change_in_its_own_end():
    from shift_engine import _puck_is_safe
    from simulation import Zone
    us, them = object(), object()
    sim = NS(possession_team=them, current_zone=Zone.OFFENSIVE_ZONE)
    assert not _puck_is_safe(sim, us)
    assert _puck_is_safe(sim, them)
    sim.current_zone = Zone.DEFENSIVE_ZONE      # they are stuck in theirs
    assert _puck_is_safe(sim, us)


def test_968_the_grade_roll_uses_the_models_own_tilt_range():
    import six_on_five as s
    src = (ROOT / "mesh_system.py").read_text(encoding="utf-8")
    assert "_s65.SCRAMBLE_TILT_MAX" in src and "_s65.OT_TILT_MAX" in src
    assert s.OT_TILT_MIN < s.OT_TILT_BASE < s.OT_TILT_MAX


def test_235_an_average_coach_has_an_average_name():
    from people_systems import travelling_reputation
    coach = NS(reputation=0, career_reputation=0, controversy=0,
               career_record=[{"w": 41, "l": 41, "otl": 0}])
    assert travelling_reputation(coach) == 50.0


def test_364_second_tier_european_clubs_are_not_farm_clubs():
    from ahl_league import _is_ahl_shell
    assert not _is_ahl_shell(NS(league_name="HockeyAllsvenskan",
                                league_level=2))
    assert _is_ahl_shell(NS(league_name="American Hockey League"))
    assert _is_ahl_shell(NS(league_name="Farm", league_level=2,
                            parent_team=object()))


def test_507_looking_at_a_goalie_does_not_move_the_dice():
    from goalie_personality import goalie_temperament
    def goalie():
        return NS(id=7, traits=[], aggressiveness=50, composure=50,
                  reflexes=50, agility=50, positioning=50)
    random.seed(4)
    before = random.getstate()
    first = goalie_temperament(goalie())
    assert random.getstate() == before
    assert goalie_temperament(goalie()) == first


def test_810_every_club_gets_its_monthly_reset(monkeypatch):
    import headlines
    import reputation_system as rs
    monkeypatch.setattr(rs, "trade_request_risk", lambda *a, **k: 5.0)
    monkeypatch.setattr(headlines, "_is_notable", lambda p: False)
    teams = [NS(team_name=f"T{i}", league_name="National Hockey League",
                wins=1, losses=1, roster=[NS(transfer_requested=False)],
                _room_trade_risk_mult=2.0) for i in range(6)]
    fired = headlines.monthly_trade_request_check(
        NS(league=NS(teams=teams), current_date=None))
    assert fired <= headlines.TRADE_REQUEST_MONTHLY_CAP
    assert all(t._room_trade_risk_mult == 1.0 for t in teams)


def test_786_a_shared_name_is_not_enough_to_move_a_player():
    import trade_negotiation as tn
    twins = [NS(id=i, full_name="Sebastian Aho") for i in (1, 2)]
    team = NS(team_name="T", roster=twins, ahl_roster=[], prospects=[],
              draft_picks={})
    app = NS(league=NS(teams=[team]), user_team=team)
    objs, missing = tn.resolve_assets(
        app, [{"kind": "player", "id": 99, "name": "Sebastian Aho"}])
    assert objs == [] and missing == ["Sebastian Aho"]


def test_client_offers_and_sheets_go_to_the_host():
    from native_ui.screens import contracts
    p = NS(id="p1", full_name="A Player", salary=1, contract_years=1)
    game = _client_game()
    contracts.submit_offer(game, p, "extend", 3, 2_000_000)
    contracts.submit_offer(game, p, "sign", 2, 1_000_000)
    assert [a for a, _ in game.mp_client.sent] == [
        "extend_contract", "sign_free_agent"]
    assert game.mp_client.sent[0][1]["years"] == 3
    assert (p.salary, p.contract_years) == (1, 1)


def test_client_helper_is_off_for_the_host_and_single_player():
    from mp_routes import is_mp_client
    assert is_mp_client(_client_game())
    assert not is_mp_client(NS(mp_client=None, mp_host=None))
    assert not is_mp_client(NS(mp_client=object(), mp_host=object()))


def test_98_release_notes_come_from_this_version():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "release_notes", ROOT / "packaging" / "release_notes.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    notes = mod.notes
    text = ("What's new in Puck Dynasty 2.0\n===\n2.0 (x)\n- New.\n\n"
            "What's new in Puck Dynasty 1.0\n===\n- Old.\n")
    assert notes(text, "2.0") == "- New.\n"
    with pytest.raises(SystemExit):
        notes(text, "3.0")
