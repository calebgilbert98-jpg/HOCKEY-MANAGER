"""One talk, twenty ways to hear it (dressing_room.talk_taste/give_talk and
Morale's Groups and Team Talk tabs, which replaced the Dressing Room page)."""
import os
import random
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

import dressing_room as dr  # noqa: E402
import manager_career as mc  # noqa: E402

PRE = {"situation": "pregame", "score_state": "tied"}


def man(pid, morale=70):
    return NS(id=pid, full_name=f"Al {pid}", first_name="Al",
              last_name=str(pid), morale=morale, happiness=70, age=26,
              captaincy="", stats=NS(games_played=5), attributes={},
              position="C", primary_position=NS(value="C", name="CENTER"))


@pytest.fixture
def club(monkeypatch):
    monkeypatch.setattr(dr, "_coach_influence", lambda t: 65)
    return NS(team_name="Home", roster=[man(i) for i in range(1, 13)],
              staff=[], recent_results=[], dressing_room=None)


def test_no_tone_is_right_for_every_room():
    for tone in dr.TONES:
        likes = [t[0] for t in dr.TALK_TASTE.values()].count(tone)
        hates = [t[1] for t in dr.TALK_TASTE.values()].count(tone)
        assert abs(likes - hates) <= 1
    assert set(dr.TALK_TASTE) == set(mc.PERSONALITIES)


def test_men_take_the_same_talk_differently(club):
    out = dr.give_talk(club, "fired-up", PRE, rng=random.Random(1),
                       day_key="d1")
    by_kind = {}
    for p in club.roster:
        by_kind.setdefault(mc.get_player_personality(p), set()).add(p.morale)
        assert out["heard"][str(p.id)] == p.morale - 70
    assert by_kind["Driven"] != by_kind["Laid-back"]


def test_a_low_man_needs_a_quiet_word(club):
    p = club.roster[0]
    before, _w = dr.talk_taste(club, p)
    p.morale = 30
    after, words = dr.talk_taste(club, p)
    assert after["calm"] > before["calm"]
    assert after["fired-up"] < before["fired-up"]
    assert "confidence" in words


def test_the_captain_reaches_men_who_gave_up_on_the_coach(club, monkeypatch):
    import reputation_system as rs
    monkeypatch.setattr(rs, "player_coach_response",
                        lambda *a, **k: {"label": "Quit on coach"})
    p = club.roster[0]
    coach, _w = dr.talk_taste(club, p, "coach")
    captain, _w = dr.talk_taste(club, p, "captain")
    assert all(captain[t] > coach[t] or captain[t] == -1 for t in dr.TONES)


def test_talking_again_changes_nothing(club):
    dr.give_talk(club, "calm", PRE, rng=random.Random(1), day_key="d1")
    mood = [p.morale for p in club.roster]
    for seed in range(10):
        dr.give_talk(club, "fired-up", PRE, rng=random.Random(seed),
                     day_key="d1")
    assert [p.morale for p in club.roster] == mood
    assert len(club.dressing_room["mood_log"]) == 1


@pytest.fixture
def page(club, monkeypatch):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    import datetime
    from native_ui.screens.morale import MoraleScreen
    day = datetime.date(2026, 11, 3)
    other = NS(team_name="Away", roster=[])
    league = NS(teams=[club, other], schedule=[
        {"date": day, "home_team": club, "away_team": other}])
    game = NS(user_team=club, league=league, current_date=day,
              mp_client=None)
    return MoraleScreen(game, NS(show_player=lambda p: None))


def test_the_page_gives_the_talk_once(page, club):
    page._load_talk()
    assert "Away" in page._talk_moment.text()
    page._talk_tones.buttons()[1].setChecked(True)
    page._deliver_talk()
    assert club.dressing_room["pregame"]["tone"] == "fired-up"
    assert not page._talk_btn.isEnabled()
    words = {page._talk_table.item(r, 4).text()
             for r in range(page._talk_table.rowCount())}
    assert len(words) > 1 and "" not in words


def test_a_failed_talk_says_so(page, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("no roster")
    monkeypatch.setattr(dr, "give_talk", boom)
    page._deliver_talk()
    assert "couldn't be given" in page._talk_result.text()


def test_an_online_talk_goes_to_the_host(page, club, monkeypatch):
    sent = []
    page.game.mp_client = NS(send_action=lambda a, p: sent.append((a, p)))
    monkeypatch.setattr(dr, "give_talk", lambda *a, **k: 1 / 0)
    page._deliver_talk()
    assert sent[0][0] == "team_talk" and sent[0][1]["tone"] == "calm"
    assert sent[0][1]["team_id"] == "Home"


def test_groups_and_what_moved_the_room_are_real(page, club, monkeypatch):
    monkeypatch.setattr(dr, "form_cliques", lambda t: [
        {"name": "Veterans", "leader": "Al 1", "member_ids": {1, 2, 3}}])
    dr.ensure_dressing_room_fields(club)["mood_log"] = [
        "Al 9 arrived.", "Practice: Systems / Moderate (Head coach)."]
    page._load_groups()
    t = page._groups_table
    groups = [t.item(r, 4).text() for r in range(t.rowCount())]
    assert groups.count("Veterans") == 3
    assert page._room_log.text() == "Al 9 arrived."


def test_old_shortcuts_open_morale():
    from native_ui.main_window import MainWindow
    assert MainWindow._resolve_screen_name("dressing_room") == "morale"
