"""Quick-fix queue, batch 12: new deals, the AI front office, the viewer."""
import random
from types import SimpleNamespace as NS

import pytest

import rfa_system as rfa
import salary_cap_system as caps
from game_classes import Team
from player_generator import PlayerGenerator


def _player(**contract):
    random.seed(3)
    player = PlayerGenerator().create_player(
        skill_tier="NHL_DEPTH", age_category="PRIME", team_name="Here")
    for name, value in contract.items():
        setattr(player.contract, name, value)
    return player


# -- new deals --

def test_a_new_deal_keeps_nothing_of_the_old_one():
    player = _player(no_trade_clause=True, no_trade_list=["Somewhere"],
                     two_way=True, ahl_salary=90_000, entry_level=True,
                     performance_bonus=500_000, modified_ntc_teams=8,
                     pending_extension_salary=5_000_000)
    team = Team("Here", "City", "Atlantic", "Eastern")
    assert rfa._sign_player(team, player, 1_000_000, 2, journal=False)
    c = player.contract
    assert (c.salary, c.years_remaining) == (1_000_000, 2)
    assert not (c.no_trade_clause or c.no_trade_list or c.two_way
                or c.ahl_salary or c.entry_level or c.performance_bonus
                or c.modified_ntc_teams or c.pending_extension_salary)


def test_a_qualifying_offer_is_never_under_the_minimum():
    low = caps.league_minimum_salary()
    assert rfa.qualifying_offer_for(_player(salary=775_000)) == low
    assert rfa.qualifying_offer_for(_player(salary=3_000_000)) == 3_000_000


def test_a_failed_sign_and_trade_leaves_him_as_he_was(monkeypatch):
    import trade_engine
    player = _player(salary=2_000_000, years_remaining=0, signing_bonus=70)
    player.qo_extended = True
    monkeypatch.setattr(trade_engine, "execute_trade",
                        lambda *a, **k: NS(summary="BLOCKED: no"))
    here = Team("Here", "City", "Atlantic", "Eastern")
    there = Team("There", "City", "Atlantic", "Eastern")
    assert rfa.execute_offer_sheet_trade(
        NS(rivalries=[]), there, here, player, 6_000_000, 5,
        {"package": [object()]}) is None
    c = player.contract
    assert (c.salary, c.years_remaining, c.signing_bonus) == (2_000_000, 0, 70)
    assert player.qo_extended


# -- the AI front office --

def test_an_ai_club_without_a_plan_gets_one():
    import ai_team_management as ai
    manager = ai.AITeamManager.__new__(ai.AITeamManager)
    manager.team_strategies, manager.gm_identities = {}, {}
    manager.gm_security, manager._sec_flags = {}, {}
    team = Team("Given Up", "City", "Atlantic", "Eastern")
    team.roster = [_player() for _ in range(3)]
    manager._league_ref = NS(teams=[team])
    strategy = manager._strategy_for(team)
    assert manager.team_strategies["Given Up"] is strategy
    assert manager._strategy_for(team) is strategy


def test_wanting_a_free_agent_grows_with_his_ability():
    import ai_team_management as ai
    manager = ai.AITeamManager.__new__(ai.AITeamManager)
    strategy = NS(position_needs=[], prefer_youth=False,
                  prefer_experience=False, priority=None)
    want = [manager._calculate_fa_priority(_player(), strategy, None, ovr)
            for ovr in (66, 74, 84)]
    assert want[0] < want[1] < want[2]


# -- the viewer --

def _viewer():
    from visualizer_engine import VisualizerEngine
    return VisualizerEngine("Home", "Away")


def test_the_picture_does_not_change_ends():
    viewer = _viewer()
    first = viewer.feed({"type": "skate", "t": 10.0, "period": 1,
                         "puck": (150, 30), "positions": {1: (180, 40)},
                         "attack_dir_home": 1.0})
    second = viewer.feed({"type": "skate", "t": 1210.0, "period": 2,
                          "puck": (50, 55), "positions": {1: (20, 45)},
                          "attack_dir_home": -1.0})
    for key in ("puck", "positions"):
        assert first.data[key] == second.data[key]


@pytest.mark.parametrize("strength, left", [("pp", 0), ("ev", 1), ("sh", 1)])
def test_only_a_power_play_goal_frees_him(strength, left):
    viewer = _viewer()
    viewer.feed({"type": "penalty", "t": 10.0, "period": 1, "player": 7,
                 "team": "Away", "minutes": 2})
    viewer.feed({"type": "goal", "t": 40.0, "period": 1, "shooter": 9,
                 "scoring_team": "Home", "strength": strength})
    state, _ = viewer._state_at(60.0)
    assert len(state.penalty_box) == left


def test_a_second_penalty_is_served_after_the_first():
    viewer = _viewer()
    for t in (10.0, 30.0, 30.0):   # the last one is the same event again
        viewer.feed({"type": "penalty", "t": t, "period": 1, "player": 7,
                     "team": "Away", "minutes": 2})
    state, _ = viewer._state_at(40.0)
    assert state.penalty_box[7] == pytest.approx(250.0)


# -- the updater --

def _install(tmp_path, monkeypatch):
    from native_ui import updater
    monkeypatch.setenv("PD_USER_DATA", str(tmp_path / "data"))
    target, stage = tmp_path / "game", tmp_path / "stage"
    for root, version in ((target, "1.0.0"), (stage, "1.0.1")):
        (root / "_internal").mkdir(parents=True)
        (root / "VERSION").write_text(version)
        (root / "_internal" / "lib").write_text(version)
    return updater, target, stage


def test_an_update_that_stops_halfway_puts_everything_back(
        tmp_path, monkeypatch):
    updater, target, stage = _install(tmp_path, monkeypatch)

    def half_a_copy(src, dst):
        import os
        os.makedirs(dst)
        raise OSError("disk full")
    monkeypatch.setattr(updater, "_copy_payload_tree", half_a_copy)
    with pytest.raises(OSError):
        updater._swap(str(stage), str(target))
    assert (target / "_internal" / "lib").read_text() == "1.0.0"
    assert sorted(p.name for p in target.iterdir()) == ["VERSION", "_internal"]


def test_the_only_copy_is_kept_when_it_cannot_go_back(tmp_path, monkeypatch):
    updater, target, stage = _install(tmp_path, monkeypatch)
    (stage / "VERSION").write_text("none")      # refused at the check
    monkeypatch.setattr(updater, "_remove",
                        lambda path: (_ for _ in ()).throw(OSError("locked")))
    with pytest.raises(ValueError):
        updater._swap(str(stage), str(target))
    kept = next(target.glob(".rollback-new-*"))
    assert (kept / "_internal" / "lib").read_text() == "1.0.0"


def test_two_hashes_that_disagree_stop_the_update():
    import io
    import json
    from native_ui import updater
    zipped = {"name": "x-update.zip", "browser_download_url": "https://z",
              "digest": "sha256:" + "a" * 64}
    listed = {"name": "update.json", "browser_download_url": "https://m"}
    answers = {"https://m": {"sha256": "b" * 64}}

    def opener(req, timeout=None):
        url = req if isinstance(req, str) else req.full_url
        return io.BytesIO(json.dumps(answers.get(
            url, {"tag_name": "v9.9.9", "assets": [zipped, listed]})).encode())
    with pytest.raises(ValueError):
        updater.check_for_update("0.0.1", opener=opener)
    answers["https://m"] = {"sha256": "A" * 64}
    assert updater.check_for_update("0.0.1", opener=opener)["sha256"] == "a" * 64


# -- the season review --

@pytest.mark.parametrize("when, yes", [
    ("2026-10-08", True), ("2027-04-12", True), ("2027-10-08", False),
    ("2026-03-02", False), ("Nov 2026", True), ("Nov 2027", False),
    ("2027", True), ("", False), (None, False)])
def test_what_belongs_to_a_season(when, yes):
    import season_review
    assert season_review._in_season(when, 2026) is yes


def _review_app(people):
    from game_classes import League
    random.seed(8)
    clubs = []
    for name in ("One", "Two", "Three"):
        club = Team(name, "City", "Atlantic", "Eastern")
        club.league_name = "National Hockey League"
        club.is_human_managed = name in people
        club.roster = [_player() for _ in range(3)]
        for i, p in enumerate(club.roster):
            p.id = f"{name}{i}"
        clubs.append(club)
    league = NS(teams=clubs, season_year=2026, standings={},
                all_star_rosters={"2026-27": {"Atlantic": {
                    "captain_id": "One0", "skater_ids": ["One0", "One1"],
                    "goalie_ids": ["Two2"]}}},
                get_all_players=lambda: [p for c in clubs for p in c.roster])
    sent = []
    return NS(league=league, user_team=clubs[0], current_date=None,
              send_email_to_team=lambda t, m: sent.append((t.team_name, m))
              ), sent


def test_every_person_gets_their_own_review():
    import season_review
    app, sent = _review_app({"One", "Three"})
    assert season_review.deliver_season_review(app)
    assert [name for name, _ in sent] == ["One", "Three"]
    first = app.league.teams[0]
    nods = [line for line in sent[0][1].content.splitlines()
            if "All-Star" in line]
    assert nods == [f"- {first.roster[0].full_name} (All-Star captain)",
                    f"- {first.roster[1].full_name} (All-Star)"]


# -- the inbox --

@pytest.fixture
def inbox(monkeypatch):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from game_classes import EmailInbox, EmailMessage
    from native_ui.screens import inbox as screens
    box = EmailInbox()
    for i in range(screens.InboxScreen.PAGE + 5):
        box.add_message(EmailMessage(
            sender="S", sender_type="League", subject=f"Note {i}",
            content="x", category="League", is_milestone=True))
    team = Team("Here", "City", "Atlantic", "Eastern")
    team.inbox = box
    asked = []

    def state():
        asked.append(1)
        return "Continue", []
    from datetime import date
    game = NS(user_team=team, league=NS(teams=[team]), get_continue_state=state,
              current_date=date(2026, 11, 2), career=None)
    game.game_manager = game
    screen = screens.InboxScreen(game, NS())
    return screen, box, asked, screens


def test_a_long_inbox_is_shown_in_parts(inbox):
    screen, box, asked, _ = inbox
    asked.clear()
    screen.refresh()
    assert len(asked) == 1
    assert screen._list.count() == screen.PAGE + 1     # and "Show more"
    screen._show_more()
    assert screen._list.count() == screen.PAGE + 5


def test_a_waiting_decision_is_not_deleted_by_a_slip(inbox, monkeypatch):
    screen, box, _, screens = inbox
    m = box.messages[0]
    m.action_type, m.action_data = "trade_offer", {"negotiation_id": "n"}
    monkeypatch.setattr(screen, "_current_message", lambda: m)
    monkeypatch.setattr(screens.modal, "confirm", lambda *a: False)
    screen._on_delete()
    assert m in box.messages
    monkeypatch.setattr(screens.modal, "confirm", lambda *a: True)
    screen._on_delete()
    assert m not in box.messages


def test_an_appeal_is_not_rolled_again():
    import media_engine
    fine = {"fine_name": "A", "fine_team": "B", "fine_date": "2026-11-01"}
    app = NS(rng_seed=4)
    assert len({media_engine._appeal_won(app, fine) for _ in range(20)}) == 1
    won = sum(media_engine._appeal_won(NS(rng_seed=i), fine)
              for i in range(2000))
    assert 420 < won < 580
