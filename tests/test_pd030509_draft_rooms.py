"""PD-03/05/09 (+08): full contract, full-pool fantasy search,
archetype/personality/ambition in fantasy + entry draft rooms and
compare; nationality/junior league in entry Available."""
import os
import sys
from enum import Enum
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class Pos(Enum):
    CENTER = "C"; LEFT_WING = "LW"; RIGHT_WING = "RW"
    LEFT_DEFENSE = "LD"; RIGHT_DEFENSE = "RD"; GOALIE = "G"


def _contract(**kw):
    base = dict(salary=8_500_000, years_remaining=4, signing_bonus=0,
                performance_bonus=0, no_trade_clause=False,
                no_movement_clause=False, modified_ntc_teams=0,
                modified_ntc_approved=False, no_trade_list=[],
                two_way=False, ahl_salary=0, entry_level=False,
                pending_extension_salary=0, pending_extension_years=0)
    base.update(kw)
    return NS(**base)


def _player(i, **kw):
    p = NS(id=f"p{i}", full_name=f"Player {i}", age=27,
           primary_position=Pos.CENTER, overall=80,
           overall_rating=lambda: 80, potential_grade="B",
           archetype="Sniper", controversy=65, ambition="cup",
           nationality="Canada", junior_league="OHL",
           contract=_contract(), salary=8_500_000, former_team="",
           height="6'1\"", weight=200, handedness="Left",
           stats=NS(games_played=0, goals=0, assists=0, wins=0,
                    save_percentage=0.0, goals_against_avg=0.0,
                    shutouts=0, shots_against=0, plus_minus=0,
                    penalties_in_minutes=0, hits=0, blocked_shots=0,
                    shots=0),
           prior_season_stats=None, recent_game_grades=[],
           team_name="Toronto Maple Leafs", draft_year=2020,
           draft_position="Round 1, Pick 5")
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def test_contract_info_full_deal():
    from native_ui.screens.fantasy_draft import contract_info
    ci = contract_info(_player(1, contract=_contract(
        no_movement_clause=True, signing_bonus=2_000_000,
        performance_bonus=500_000)), season_year=2026)
    assert ci["summary"] == ("$8.50M AAV · × 4 yrs · expires 2030 · "
                             "NMC · one-way · signing bonus $2.00M · "
                             "perf. bonus $500K/yr")
    assert ci["short"] == "$8.50M · 4yr · NMC"

    mntc = contract_info(_player(2, contract=_contract(
        modified_ntc_teams=10)), 2026)
    assert "m-NTC (10-team no-trade list)" in mntc["summary"]
    appr = contract_info(_player(3, contract=_contract(
        modified_ntc_teams=16, modified_ntc_approved=True)), 2026)
    assert "m-NTC (16 approved teams)" in appr["summary"]
    ntc = contract_info(_player(4, contract=_contract(
        no_trade_clause=True, modified_ntc_teams=10)), 2026)
    assert "· NTC ·" in ntc["summary"] and "m-NTC" not in ntc["summary"]

    elc = contract_info(_player(5, age=19, contract=_contract(
        salary=950_000, years_remaining=3, entry_level=True,
        two_way=True, ahl_salary=80_000)), 2026)
    assert "ELC" in elc["summary"] and "two-way (AHL $80K)" in elc["summary"]
    assert elc["expires"] == "2029"

    exp = contract_info(_player(6, age=30, contract=_contract(
        years_remaining=1)), 2026)
    assert exp["expires"] == "2027" and "→ UFA" in exp["summary"]
    rfa = contract_info(_player(7, age=22, contract=_contract(
        years_remaining=1)), 2026)
    assert "→ RFA" in rfa["summary"]

    ext = contract_info(_player(8, contract=_contract(
        years_remaining=1, pending_extension_salary=10_000_000,
        pending_extension_years=8)), 2026)
    assert "extension signed: $10.00M AAV × 8 yrs" in ext["summary"]

    none = contract_info(_player(9, contract=None, salary=0), 2026)
    assert none["summary"] == "No contract on file"
    unsigned = contract_info(_player(10, age=18, contract=_contract(
        salary=750_000, years_remaining=0)), 2026)
    assert unsigned["summary"].startswith("Unsigned (RFA)")
    assert unsigned["short"] == "unsigned"


def test_identity_info_public_labels():
    from native_ui.screens.fantasy_draft import identity_info
    ident = identity_info(_player(1))
    assert ident == {"archetype": "Sniper", "personality": "Fiery",
                     "ambition": "Stanley Cup", "ambition_key": "cup",
                     "nationality": "Canada", "junior_league": "OHL"}
    # Missing ambition/controversy stays unknown -- no RNG seeding.
    bare = _player(2)
    del bare.ambition, bare.controversy
    ident = identity_info(bare)
    assert ident["ambition"] == "" and ident["personality"] == ""
    assert not hasattr(bare, "ambition")


def _pool_game(n=320):
    players = []
    for i in range(n):
        ovr = 95 - i // 10
        players.append(_player(
            i, full_name=f"Pool Player {i}", overall=ovr,
            overall_rating=lambda o=ovr: o,
            archetype="Grinder" if i == n - 1 else "Sniper",
            ambition="money" if i == n - 1 else "cup",
            controversy=5 if i == n - 1 else 65))
    team = NS(team_name="Toronto Maple Leafs",
              league_name="National Hockey League", roster=players,
              ahl_roster=[], prospects=[], salary_cap=104_000_000)
    league = NS(teams=[team], season_year=2026)
    return NS(game_manager=None, league=league, user_team=team,
              pending_fantasy_draft=True, fantasy_prequeue_ids=[]), players


def test_pending_pool_is_full_not_top250():
    from native_ui.screens.fantasy_draft import (filter_available,
                                                 pending_status)
    game, players = _pool_game(320)
    st = pending_status(game)
    assert len(st["available"]) == 320 == st["available_count"]
    last = st["available"][-1]
    assert last["name"] == "Pool Player 319"
    assert last["archetype"] == "Grinder"
    assert last["contract"].startswith("$8.50M AAV")
    # Search/filter reach below the old 250 cap.
    assert [p["name"] for p in filter_available(
        st["available"], q="pool player 319")] == ["Pool Player 319"]
    assert len(filter_available(st["available"],
                                archetype="Grinder")) == 1
    assert len(filter_available(st["available"],
                                ambition="money")) == 1
    assert len(filter_available(st["available"],
                                personality="Model professional")) == 1
    assert len(filter_available(st["available"], q="grinder")) == 1


def test_entry_available_identity_and_filters():
    from native_ui.screens.draft import (available_prospects,
                                         filter_prospects, scout_report)
    kids = [_player(i, full_name=f"Kid {i}", age=18,
                    nationality="Sweden" if i == 2 else "Canada",
                    junior_league="SHL" if i == 2 else "WHL",
                    archetype="Playmaker" if i == 2 else "Sniper",
                    ambition="ice_time", controversy=25,
                    contract=_contract(salary=0, years_remaining=0))
            for i in range(5)]
    team = NS(team_name="Toronto Maple Leafs", roster=[],
              ahl_roster=[], prospects=[])
    league = NS(teams=[team], draft_prospects=kids, season_year=2026,
                entry_draft_session=None)
    game = NS(game_manager=None, league=league, user_team=team)
    rows = available_prospects(game)
    assert len(rows) == 5
    kid = next(r for r in rows if r["name"] == "Kid 2")
    assert (kid["archetype"], kid["nationality"], kid["junior_league"],
            kid["personality"], kid["ambition"]) == (
                "Playmaker", "Sweden", "SHL", "Even-keeled", "Ice Time")
    assert [r["name"] for r in filter_prospects(
        rows, "All", "", archetype="Playmaker")] == ["Kid 2"]
    assert [r["name"] for r in filter_prospects(
        rows, "All", "shl")] == ["Kid 2"]
    assert len(filter_prospects(rows, "All", "",
                                ambition="ice_time")) == 5
    rep = scout_report(game, kid["id"])
    assert rep["archetype"] == "Playmaker"
    assert rep["junior_league"] == "SHL"


def test_compare_player_data_contract_and_identity():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from native_ui.screens.compare import CompareScreen
    team = NS(team_name="Toronto Maple Leafs", roster=[],
              ahl_roster=[], prospects=[])
    league = NS(teams=[team], season_year=2026)
    game = NS(game_manager=None, league=league, user_team=team)
    scr = CompareScreen(game, None)
    data = scr._player_data(_player(1, contract=_contract(
        no_movement_clause=True, signing_bonus=1_000_000)))
    contract = {r["key"]: r["display"] for r in data["contract"]}
    assert contract["CONTRACT"].startswith("$8.50M AAV · × 4 yrs")
    assert contract["EXPIRES"] == "2030"
    assert contract["CLAUSE"] == "NMC"
    assert contract["BONUSES"] == "signing bonus $1.00M"
    profile = {r["key"]: r["display"] for r in data["profile"]}
    assert profile["ARCH"] == "Sniper"
    assert profile["PERS"] == "Fiery"
    assert profile["AMB"] == "Stanley Cup"
    assert profile["NAT"] == "Canada · OHL"


def test_pd09_identity_seeding_distribution_and_idempotent():
    """Fantasy/established pool: dealt personality + ambition, not
    all Model professional / empty; never re-dealt."""
    import random
    from collections import Counter
    import player_decision as pd
    from native_ui.screens.fantasy_draft import identity_info
    random.seed(9)
    players = []
    for i in range(400):
        players.append(_player(
            i, age=random.randint(18, 38), controversy=0, ambition="",
            loyalty=None, discipline=random.randint(45, 90),
            composure=random.randint(45, 90),
            aggressiveness=random.randint(25, 90),
            teamwork=random.randint(40, 90),
            leadership=random.randint(40, 90)))
    assert pd.seed_identity_fields(players) == 400
    personalities = Counter(identity_info(p)["personality"]
                            for p in players)
    ambitions = Counter(p.ambition for p in players)
    assert len(personalities) >= 4, personalities
    assert personalities["Model professional"] < 200, personalities
    assert set(ambitions) == set(pd.AMBITIONS), ambitions
    before = [(p.base_controversy, p.ambition) for p in players]
    pd.seed_identity_fields(players)
    assert [(p.base_controversy, p.ambition) for p in players] == before


def test_available_people_row_and_fantasy_pace():
    """Caleb lifeless-text fix + PD-06 pace defaults (source contract;
    offscreen render verified in footage)."""
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1]
    base = (root / "native_ui/screens/base.py").read_text()
    assert "def draft_people_row" in base
    for token in ("avatar_icon", "border-left:5px", "_tier_bar",
                  "archetype", "personality", "contract",
                  "QFrame#draft-people-row:hover", "selected=true"):
        assert token in base, token
    fan = (root / "native_ui/screens/fantasy_draft.py").read_text()
    assert "draft_people_row(p" in fan
    assert '("Pace: 5s/pick", 5)' in fan
    assert "setCurrentIndex(1)  # PD-06: 5s/pick default" in fan
    assert "_btn_pause" in fan and "_pace_tick" in fan
    assert "cur.get(\"is_user_pick\")" in fan  # stops on user pick
    entry = (root / "native_ui/screens/draft.py").read_text()
    assert "draft_people_row(" in entry and "set_selected" in entry
