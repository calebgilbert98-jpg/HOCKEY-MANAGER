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


# --- second half of the batch ---------------------------------------------

def test_856_a_story_lives_for_about_two_weeks():
    from media_engine import Narrative, _tick_narrative
    n = Narrative("hot_seat", "T", "x", heat=45)
    days = 1
    while _tick_narrative(n):
        days += 1
    assert 12 <= days <= 18


def test_980_a_call_up_does_not_bring_his_whole_season():
    import stars
    p = NS(stats=NS(goals=20, games_played=40))
    team = NS(roster=[], ahl_roster=[p], prospects=[])
    stars.stamp_monthly_baselines([team])
    p.stats.goals = 22
    assert stars.month_production(p)[0]["g"] == 2


def test_1025_a_season_is_folded_once():
    from league_history import FranchiseRecords
    fr = FranchiseRecords()
    p = NS(id="a", full_name="A", primary_position=None, playoff_stats=None,
           stats=NS(games_played=82, goals=30, assists=30))
    team = NS(team_name="T", roster=[p], ahl_roster=[])
    fr.update_from_season(team, "2026-27")
    fr = FranchiseRecords.from_dict(fr.to_dict())
    fr.update_from_season(team, "2026-27")
    acc = fr.franchise_career["T"]["a"]
    assert acc["games"] == 82
    fr.update_from_season(team, "2027-28")
    assert fr.franchise_career["T"]["a"]["games"] == 164


def test_1061_the_losing_streak_is_read_from_results():
    from dressing_room import _team_form
    team = NS(team_name="T", recent_results=["W", "L", "OTL", "L"])
    league = NS(standings={"T": {"W": 1, "L": 2, "OTL": 1}})
    assert _team_form(team, league)["losing_streak"] == 3


def test_1160_reading_a_profile_does_not_move_the_dice():
    from player_decision import ensure_decision_fields
    def player():
        return NS(id="p9", age=27, loyalty=None, ambition=None)
    random.seed(2)
    before = random.getstate()
    a, b = player(), player()
    ensure_decision_fields(a)
    ensure_decision_fields(b)
    assert random.getstate() == before
    assert (a.loyalty, a.ambition) == (b.loyalty, b.ambition)


def test_1289_a_real_zero_is_not_missing():
    from player_decision import wants_out
    assert wants_out(NS(id=1, happiness=0, loyalty=10, ambition="money"))


def test_1284_overtime_losses_count_as_games():
    import headlines
    assert headlines._team_win_pct(
        NS(wins=5, losses=3, ot_losses=2, ties=0)) == 0.5


def test_953_the_screen_shows_who_the_engine_dresses():
    from native_ui.screens.lineup_source import normalize_lineup
    assert normalize_lineup({"LW1": "old", "F1_LW": "new"})["LW1"] == "new"


def test_1216_a_persons_staff_is_not_on_the_market(monkeypatch):
    import game_classes
    import staff_market as sm
    monkeypatch.setattr(game_classes, "can_approach_staff",
                        lambda *a, **k: (True, ""))
    def club(name, human):
        return NS(team_name=name, is_human_managed=human, is_user_team=False,
                  staff=[NS(first_name=name, last_name="Coach",
                            full_name=name, role=None)])
    me = club("Me", False)
    league = NS(teams=[me, club("Human", True), club("Bot", False)],
                free_agent_staff=[], overseas_staff=[])
    assert [c["employer"] for c in sm.candidates(league, me)] == ["Bot"]


def test_1358_an_old_career_is_rescued_once(tmp_path):
    from user_paths import migrate_legacy_user_data
    install, dest = tmp_path / "app", tmp_path / "data"
    (install / "saves").mkdir(parents=True)
    dest.mkdir()
    (install / "saves" / "career.hm").write_bytes(b"old")
    copied, errors = migrate_legacy_user_data(str(install), str(dest))
    assert len(copied) == 1 and not errors
    (dest / "saves" / "career.hm").write_bytes(b"new progress")
    copied, errors = migrate_legacy_user_data(str(install), str(dest))
    assert copied == [] and errors == []
    (install / "saves" / "career.hm").write_bytes(b"another old career")
    copied, _ = migrate_legacy_user_data(str(install), str(dest))
    assert len(copied) == 1


def test_1115_a_heavy_sim_question_is_asked_once(monkeypatch):
    import popup_system
    import sim_progress
    asked, got = [], []
    monkeypatch.setattr(popup_system, "cards_available", lambda p: False)
    monkeypatch.setattr(sim_progress, "confirm_heavy_sim",
                        lambda *a, **k: asked.append(1) or False)
    sim_progress.ask_heavy_sim(None, "t", "d", on_yes=lambda: got.append("y"),
                               on_answer=got.append)
    assert asked == [1] and got == [False]


def test_1091_ordinals():
    from milestones import _ordinal_suffix
    assert [f"{n}{_ordinal_suffix(n)}" for n in (1, 2, 3, 4, 11, 12, 21)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "21st"]


def test_880_hometown_matches_whole_names_only():
    from player_decision import _hometown_pull
    club = NS(city="York", team_name="York")
    assert _hometown_pull(NS(birthplace="Yorkton, Canada"), club)[0] == 0.0
    assert _hometown_pull(NS(birthplace="York, Canada"), club)[0] == 1.0


def test_576_1107_starred_games_and_last_season_are_kept():
    from iconic_games import prune_iconic_games
    team = NS(iconic_games=[{"id": 1, "season": 2026},
                            {"id": 2, "season": 2025},
                            {"id": 3, "season": 2020, "starred": True}])
    prune_iconic_games(NS(season_year=2027, teams=[team]))
    assert [e["id"] for e in team.iconic_games] == [1, 3]


def test_526_news_categories_use_whole_words():
    src = (ROOT / "native_ui/screens/news.py").read_text(encoding="utf-8")
    assert '"fine" in low' not in src and '"sign" in low' not in src


def test_874_a_negative_question_is_ignored():
    from game_manager_inbox import InboxMixin
    msg = NS(action_data={"presser": [{"answers": [{"reaction": "x"}]}]})
    assert InboxMixin._answer_bundle_presser(NS(), msg, -1, 0) == ""
    assert "presser_answered" not in msg.action_data


def test_1175_the_owner_has_a_say_in_the_target():
    from manager_career import BoardSystem
    b = BoardSystem()
    b.set_expectation("contend")
    ok, why = b.request_expectation("rebuild", "contend")
    assert not ok and why and b.expectation == "contend"
    assert b.request_expectation("playoffs", "contend")[0]
    b.season_wins = 1
    assert not b.request_expectation("rebuild", "playoffs")[0]
    assert b.request_expectation("win_cup", "playoffs")[0]


def test_1175_a_rebuild_year_earns_little():
    from manager_career import BoardSystem
    gains = {}
    for key, kw in (("rebuild", (False, 0)), ("playoffs", (True, 0))):
        b = BoardSystem()
        b.set_expectation(key)
        start = b.confidence
        b.season_review(kw[0], kw[1], False)
        gains[key] = b.confidence - start
    assert gains["rebuild"] < gains["playoffs"]


def test_1214_milestone_watches_follow_the_career():
    from milestones import scan_watches
    p = NS(id=1, full_name="P", primary_position=NS(name="CENTER", value="C"),
           career_goals=400, playoff_stats=None,
           stats=NS(goals=18, games_played=40),
           season_history=[{"g": 479, "gp": 700, "a": 100}])
    league = NS(season_year=2030, teams=[NS(team_name="T", roster=[p])])
    hit = [w for w in scan_watches(league) if w["kind"] == "goals_500"]
    assert hit and hit[0]["current"] == 497


def test_1196_a_dealt_identity_survives_the_monthly_refresh():
    import player_archetypes as pa
    name = next(iter(pa.ARCHETYPE_FIT))
    p = NS(intended_archetype=name, archetype=name)
    assert pa.refresh_archetype(p) == name


def test_1231_post_game_questions_know_who_won():
    from media_system import MediaSystem
    ms = MediaSystem.__new__(MediaSystem)
    ms.game_manager = NS(user_team=NS(team_name="B"))
    r = ms._from_our_side({"home_team": "A", "away_team": "B",
                           "home_score": 1, "away_score": 4})
    assert (r["won"], r["goals_for"], r["goals_against"]) == (True, 4, 1)


def test_1291_the_coach_is_found_on_the_staff_list():
    from staff_morale import head_coach_morale_factor
    coach = NS(role=NS(value="Head Coach"), assignment="nhl", morale=100)
    assert head_coach_morale_factor(NS(staff=[coach])) > 1.0
