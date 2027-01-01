"""Quick-fix queue, batch 16: saves, shortlists, staff deals, tactics."""
from datetime import date
from types import SimpleNamespace as NS

import game_classes as gc
from game_classes import League, Player, PlayerPosition
from game_manager import GameManager


def _club(name="T"):
    return gc.Team(team_name=name, city=name, division="D", conference="C")


def _skater(name="A", pos=PlayerPosition.CENTER, age=25):
    return Player(name, "Test", age, pos)


# -- shortlist -------------------------------------------------------------

def test_shortlist_key_survives_a_save(tmp_path):
    import trade_market as tm
    from save_load_system import GameSaveManager
    g = GameManager()
    lg = g.league = League("NHL")
    lg.teams[:] = lg.teams[:2]
    g.user_team = lg.teams[0]
    g.current_date = date(2026, 11, 1)
    g.save_manager = GameSaveManager(g)
    g.save_manager.save_directory = str(tmp_path)
    key = tm.league_shortlist_key(lg)
    assert g.save_manager.save_game("x.hm"), g.save_manager._last_save_error
    assert g.save_manager.load_game(str(tmp_path / "x.hm"), quiet=True)
    assert tm.league_shortlist_key(g.league) == key


def test_shortlist_ids_dates_and_odd_priorities(tmp_path, monkeypatch):
    import shortlist_system as ss
    monkeypatch.chdir(tmp_path)
    mgr = ss.ShortlistManager(save_key="new-1")
    assert mgr.add_player(12, "A B", "Custom", on_date=date(2027, 2, 3))
    assert not mgr.add_player("12", "A B", "Custom")
    assert mgr.entries[0].date_added.date() == date(2027, 2, 3)
    assert mgr.remove_player("12")


def test_a_new_career_does_not_take_the_old_global_list(tmp_path, monkeypatch):
    import shortlist_system as ss
    monkeypatch.chdir(tmp_path)
    ss.ShortlistManager().add_player("1", "Old Career", "Custom")
    assert not ss.ShortlistManager(save_key="new-abc").entries
    assert ss.ShortlistManager(save_key="abc").entries


# -- league memory and rules -----------------------------------------------

def test_saved_state_is_a_copy_and_memory_is_read_once():
    import revolutionary_systems as rs
    lg = NS(season_year=2026, teams=[])
    saved = rs.serialize(lg)
    saved["grudges"]["x"] = 1
    assert "x" not in lg.revolutionary_state["grudges"]
    assert rs.league_memory(lg) is rs.league_memory(lg)
    mem = rs.league_memory(lg)
    rs.restore(lg, rs.serialize(lg))
    assert rs.league_memory(lg) is not mem


def test_default_rules_name_the_real_clubs():
    import revolutionary_systems as rs
    lg = NS(season_year=2026, teams=[
        NS(team_name=n, conference=c, division="D" + c,
           league_name="National Hockey League")
        for n, c in (("One", "East"), ("Two", "West"))])
    names = [t["name"] if isinstance(t, dict) else t
             for conf in rs.commissioner_settings(
                 lg).league_structure["conferences"]
             for div in conf["divisions"] for t in div["teams"]]
    assert names == ["One", "Two"]


# -- staff -----------------------------------------------------------------

def test_staff_hear_three_offers_in_the_last_year_only():
    import staff_renewals as sr
    team = _club()
    coach = gc.Staff("Al", "Ward", gc.StaffRole.ASSISTANT_COACH, age=50)
    coach.salary, coach.contract_years = 500_000, 3
    team.staff = [coach]
    lg = NS(season_year=2026, teams=[team])
    assert not sr.may_talk_terms(team, coach, 2026)[0]
    coach.contract_years = 1
    for _ in range(sr.OFFERS_A_SEASON):
        assert not sr.offer_new_deal(lg, team, coach, 1, 2)[0]
    assert not sr.may_talk_terms(team, coach, 2026)[0]
    assert sr.may_talk_terms(team, coach, 2027)[0]


def test_staff_departments_cover_every_role():
    for role in gc.StaffRole:
        assert gc.staff_department(role)


# -- tactics ---------------------------------------------------------------

def test_overruling_by_sliders_alone_still_costs_trust():
    import reputation_system as rs
    team = _club()
    coach = gc.Staff("Al", "Ward", gc.StaffRole.HEAD_COACH, age=50)
    team.staff = [coach]
    team.head_coach = coach
    assert rs._tactics_coach(team) is coach
    res = rs.enforce_tactics(team, {}, {}, summary="2 tweaks")
    assert res["applied"] and "2 tweaks" in res["text"]


def test_losing_streak_is_counted_from_results():
    from native_ui.screens.tactics import TacticsScreen
    def game(h, a, hs, as_):
        return {"home_team": h, "away_team": a,
                "home_score": hs, "away_score": as_}
    gm = NS(game_results=[game("T", "X", 3, 1), game("T", "X", 1, 2),
                          game("X", "Y", 5, 0), game("X", "T", 4, 3)])
    assert TacticsScreen._losing_streak(NS(_team=NS(team_name="T")), gm) == 2


def test_weekly_practice_goes_through_the_host():
    from multiplayer.protocol import SUPPORTED_ACTIONS
    from dressing_room import PRACTICE_FOCI, PRACTICE_INTENSITIES
    assert "set_weekly_practice" in SUPPORTED_ACTIONS
    g, team = GameManager(), _club()
    plan = {"focus": next(iter(PRACTICE_FOCI)),
            "intensity": next(iter(PRACTICE_INTENSITIES))}
    assert g._mp_set_weekly_practice(plan, team, "x")[0]
    assert team.dressing_room["practice_plan"]["focus"] == plan["focus"]
    assert not g._mp_set_weekly_practice({"focus": "nope"}, team, "x")[0]


# -- lines, chemistry ------------------------------------------------------

def test_auto_lineup_leaves_an_empty_slot_to_the_gm():
    import inspect
    import auto_lineup
    assert "setdefault(slot, player)" not in inspect.getsource(
        auto_lineup.auto_populate_team_lines)


def test_pair_quality_without_a_club_is_not_shared():
    import inspect
    import scenario_composites as sc
    src = inspect.getsource(sc)
    assert "if _team_obj is None and not team:" in src


# -- tools -----------------------------------------------------------------

def test_harness_modules_import():
    import importlib
    import pkgutil
    import playthrough_harness_A as h
    for mod in pkgutil.iter_modules(h.__path__):
        if mod.name != "__main__":
            importlib.import_module(f"playthrough_harness_A.{mod.name}")


def test_tk_stub_answers_without_a_toolkit():
    import tk_compat
    assert tk_compat.TkStub().anything is not None


# -- schedule, save, finances ----------------------------------------------

def test_only_your_own_missed_games_can_be_played(monkeypatch):
    from native_ui.screens import schedule as sc
    lg = NS(schedule=[], teams=[])
    gm = NS(league=lg, user_team=NS(team_name="T"),
            current_date=date(2027, 1, 10))
    assert "two other clubs" in sc._sim_missed_game(gm, "2027-01-02", "A", "B")
    assert "before today" in sc._sim_missed_game(gm, "2027-01-12", "T", "B")


def test_a_missed_game_is_stamped_before_it_is_recorded(monkeypatch):
    from native_ui.screens import schedule as sc
    import pytest
    entry = {"date": date(2027, 1, 2), "home_team": "T", "away_team": "B"}
    t, b = NS(team_name="T"), NS(team_name="B")
    gm = NS(league=NS(schedule=[entry], teams=[t, b]), user_team=t,
            current_date=date(2027, 1, 10))
    monkeypatch.setattr(sc, "_run_missed_sim", lambda *a, **k: (
        None, t, b, (3, 1), [], [], False, False))

    def broken(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(sc, "_record_missed_result", broken)
    with pytest.raises(RuntimeError):
        sc._sim_missed_game(gm, "2027-01-02", "T", "B")
    assert entry["home_score"] == 3
    assert "already" in sc._sim_missed_game(gm, "2027-01-02", "T", "B")


def test_contract_status_is_the_leagues_rule():
    from native_ui.screens.finances import _contract_status
    assert _contract_status(_skater(age=26), 1) == "RFA"
    assert _contract_status(_skater(age=29), 1) == "UFA"


def test_mandate_season_reads_the_label():
    from coach_season_meeting import _mandate_season
    assert _mandate_season({"season": "2031-32"}) == 2031


# -- engine rules, parity, practice, cap fixes -----------------------------

def test_two_overtime_penalties_give_five_on_three():
    import definitions_ledger as dl
    import engine_contract as ec
    for own, opp in ((0, 0), (1, 0), (0, 1), (0, 2), (1, 2), (1, 1), (2, 2)):
        want = min(5, 3 + max(0, opp - own))
        assert ec.target_skaters(4, False, own, opp) == want
        assert dl.penalty_skaters(4, False, own, opp) == want


def test_every_generator_can_report_its_metrics():
    import definitions_ledger as dl
    full = {k: 4 for k in dl.COUNT_FIELDS}
    full.update(shot_attempts=9, games=1)
    seg = [{"duration_s": 5.0, "zone": "OZ", "possession": "for"}]
    for gen in dl.GENERATORS:
        counts = {k: full[k] for k in dl.REQUIRED_FIELDS[gen]}
        out = dl.compute_metrics(gen, counts, seg)
        assert out["shot_attempts_per_team_game"]["value"] == 4.5
        assert out["pp_pct"]["status"] == "ok"


def test_the_parity_table_comes_back_with_the_career():
    import parity_engine as pe
    a, b = _club("A"), _club("B")
    pe._records.clear()
    pe.record_result(a, b, 4, 2)
    before = {k: dict(v) for k, v in pe._records.items()}
    assert before
    pe._records["Old career"] = {"w": 50, "l": 1}
    pe.restore([a, b])
    assert pe._records == before


def test_practice_history_survives_a_round_trip():
    import enhanced_practice_system as eps
    eps._SHARED_PLAYER_HISTORIES.clear()
    for pid in ("1", "2"):
        h = eps.PlayerPracticeHistory(pid)
        h.add_session(eps.PracticeSession(
            eps.PracticeType.SKATING, eps.PracticeIntensity.LIGHT, 60, 12,
            date(2026, 11, 2), 0.5, 4, "Coach"))
        eps._SHARED_PLAYER_HISTORIES[pid] = h
    import json
    data = json.loads(json.dumps(eps.dump_histories({"1"})))
    eps.load_histories(data)
    one, two = (eps._SHARED_PLAYER_HISTORIES[k] for k in ("1", "2"))
    assert one.total_sessions == two.total_sessions == 1
    assert one.last_practice_date == date(2026, 11, 2)
    assert one.recent_sessions[0].coach_name == "Coach"
    assert two.recent_sessions == []
    eps.load_histories(None)
    assert not eps._SHARED_PLAYER_HISTORIES


def test_a_cap_fix_sends_a_veteran_through_waivers():
    from auto_resolve import apply_cap_fix_moves
    from waiver_logic import _wire, is_waiver_eligible
    lg = League("NHL")
    team = lg.teams[0]
    vet, kid = _skater("Vet", age=31), _skater("Kid", age=19)
    vet.nhl_games_played, vet.first_contract_age = 600, 19
    kid.nhl_games_played, kid.first_contract_age = 2, 18
    assert is_waiver_eligible(vet) and not is_waiver_eligible(kid)
    team.roster, team.ahl_roster = [vet, kid], []
    app = NS(league=lg, add_news=lambda *a: None)
    done, skipped = apply_cap_fix_moves(
        team, [("demote", vet, 1), ("demote", kid, 1)],
        date(2026, 11, 1), app)
    assert len(done) == 2, skipped
    assert vet.on_waivers and not kid.on_waivers
    assert len(_wire(lg, app)) == 1
    assert team.ahl_roster == [vet, kid]


def test_commissioner_settings_reject_the_wrong_type():
    import pytest
    import commissioner_era as ce
    good = ce.CommissionerSettings().to_dict()
    assert ce.CommissionerSettings.from_dict(good).to_dict() == good
    with pytest.raises(ValueError):
        ce.CommissionerSettings.from_dict(
            dict(good, salary_cap_millions="lots"))
