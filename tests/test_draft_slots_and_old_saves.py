"""Trade-ups aim at the right slot; expansion rounds; junior awards;
old saves are converted once."""
import importlib
import types

import pytest

import draft_day_trades as ddt
import draft_night as dn
import prospect_accolades as pa
import scouting_profiles as sp
from game_classes import League, Player, PlayerPosition
from save_load_system import GameSaveManager


def _prospect(name, pos=PlayerPosition.CENTER, rank=0.0):
    p = Player(name, "Test", 18, pos)
    p.draft_ranking = rank
    return p


def _pick(pid, overall, club, rnd=1):
    return types.SimpleNamespace(id=pid, round=rnd, overall_pick=overall,
                                 current_team=club, year=2027)


def _club(name, *picks):
    return types.SimpleNamespace(
        team_name=name, get_picks_for_year=lambda y, p=list(picks): p)


# --- trade-ups --------------------------------------------------------

def test_trade_up_counts_slots_from_the_pick_on_the_clock(monkeypatch):
    monkeypatch.setattr(ddt, "_needs_of", lambda t: ["C", "LW"])
    # Ten picks are in: the best player left goes at #11, not #1.
    left = [_prospect("P%d" % i, rank=90.0 - 3 * i) for i in range(20)]
    club = _club("Movers")
    got = ddt._trade_up_target(club, 15, left, "neutral", on_clock=11)
    assert got is not None
    slot, man = got
    assert 11 <= slot < 15 and left[slot - 11] is man
    # Before the draft nothing has moved.
    slot, man = ddt._trade_up_target(club, 5, left, "neutral")
    assert 1 <= slot < 5 and left[slot - 1] is man


def test_offer_asks_for_the_pick_being_chased():
    early, late = _pick("a", 5, "Holders"), _pick("b", 20, "Holders")
    mine, second = _pick("c", 24, "Movers"), _pick("d", 56, "Movers", 2)
    gives, gets = ddt._build_trade_up_offer(
        None, _club("Movers", mine, second), mine,
        _club("Holders", early, late), 2027, holder_pick=late)
    assert gets == [late] and gives == [mine, second]


def test_pre_draft_trade_up_negotiates_for_the_target_slot(monkeypatch):
    early, late = _pick("a", 5, "Holders"), _pick("b", 20, "Holders")
    mine, second = _pick("c", 24, "Movers"), _pick("d", 56, "Movers", 2)
    movers = _club("Movers", mine, second)
    holders = _club("Holders", early, late)
    asked = []
    monkeypatch.setattr(ddt, "_priority_of", lambda *a: None)
    monkeypatch.setattr(ddt, "_trade_up_target",
                        lambda *a, **k: (20, _prospect("Guy")))
    monkeypatch.setattr(ddt, "_negotiate",
                        lambda te, a, b, gives, gets, *r, **k:
                        asked.append(gets))
    ddt._attempt_trade_up(movers, 24, mine, None, 2027, [], None, None,
                          [(5, holders, early), (20, holders, late),
                           (24, movers, mine)])
    assert asked == [[late]]


def test_call_names_the_real_projection():
    left = [_prospect("Ann"), _prospect("Bob")]
    te = types.SimpleNamespace(team_needs=lambda t: [])
    lines = ddt._call_why_lines(te, _club("X"), left[1], left, "neutral",
                                on_clock=12)
    assert "projected #13 overall" in str(lines)


# --- rounds after expansion ------------------------------------------

@pytest.mark.parametrize("clubs,overall,rnd", [(32, 33, 2), (33, 33, 1),
                                               (33, 34, 2)])
def test_round_follows_the_number_of_clubs(clubs, overall, rnd):
    nhl = [types.SimpleNamespace(team_name="T%d" % i,
                                 league_name="National Hockey League")
           for i in range(clubs)]
    lg = types.SimpleNamespace(teams=nhl, decision_journal=[])
    p = _prospect("Late")
    dn.persist_draft_grades(lg, 2027, [("T1", overall, p)])
    assert p.draft_round == rnd
    assert lg.draft_history["2027"][0]["round"] == rnd
    row = next(e for e in lg.decision_journal if e["kind"] == "draft")
    assert row["assets"][0]["pick"]["round"] == rnd


def test_next_pick_comes_from_its_own_slot(monkeypatch):
    pytest.importorskip("PySide6")
    dc = importlib.import_module("native_ui.screens.draft_central")
    draft = importlib.import_module("native_ui.screens.draft")
    monkeypatch.setattr(draft, "get_draft_state",
                        lambda g: {"user_picks": [33, 60]})
    session = types.SimpleNamespace(slots=[
        {"overall": 20, "round": 1, "pick_id": "used"},
        {"overall": 33, "round": 1, "pick_id": "next"}])
    game = types.SimpleNamespace(
        league=types.SimpleNamespace(entry_draft_session=session))
    cls = next(v for v in vars(dc).values()
               if isinstance(v, type) and "_next_pick_id" in vars(v))
    me = types.SimpleNamespace(game=game)
    assert cls._next_pick_id(me) == "next"
    session.slots = []
    assert cls._next_pick_id(me) is None


# --- prospects --------------------------------------------------------

def test_every_junior_league_is_eligible_but_not_the_minors():
    assert {"CJHL", "NAHL", "J20", "MHL", "OHL", "NCAA", "SHL"} \
        <= pa._JUNIOR_FARM_LEAGUES
    assert not {"ECHL", "AHL"} & pa._JUNIOR_FARM_LEAGUES


def test_a_world_junior_reads_like_any_undrafted_player():
    p = _prospect("Kid")
    p.team_name = "Free Agent"
    unsigned = sp.belief_prior_mu(p)
    p.team_name = "Prospect World"
    assert sp.belief_prior_mu(p) == unsigned
    p.team_name = "Boston Bruins"
    assert sp.belief_prior_mu(p) > unsigned


# --- old saves --------------------------------------------------------

def _weak_league():
    lg = League("NHL")
    lg.teams[:] = lg.teams[:1]
    lg.free_agents = []
    t = lg.teams[0]
    t.ahl_roster, t.prospects, t.roster = [], [], []
    for i in range(30):
        p = _prospect("W%d" % i)
        p.skating = p.shooting = p.passing = 40
        t.roster.append(p)
    mgr = GameSaveManager(types.SimpleNamespace(league=lg))
    return mgr, t.roster


def test_players_doubled_on_restore_are_not_doubled_again():
    mgr, men = _weak_league()
    mgr._migrate_50_to_100 = True
    mgr._migrate_legacy_attribute_scale(50)
    assert {p.skating for p in men} == {40}


def test_a_modern_stamp_written_as_text_is_still_modern():
    mgr, men = _weak_league()
    mgr._migrate_legacy_attribute_scale("100")
    assert {p.skating for p in men} == {40}


def test_an_unstamped_weak_league_still_converts():
    mgr, men = _weak_league()
    mgr._migrate_legacy_attribute_scale(None)
    assert {p.skating for p in men} == {80}
