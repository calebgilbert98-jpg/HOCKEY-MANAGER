"""Behaviour fixed in quick-fix queue batch 1 (reviews/quick-fix-queue.md)."""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_memorial_cup_label_works_in_a_fictional_universe(monkeypatch):
    import pipeline_leagues as plg
    monkeypatch.setattr(plg, "_invented",
                        lambda league, code: {"OHL": {"short": "XHL"}}[code])
    assert plg._label(None, "Memorial Cup") == "Memorial Cup"
    assert plg._label(None, "OHL") == "XHL"


def test_trait_bonus_default_fits_the_kind_of_effect():
    from player_traits import ALL_TRAITS, get_sim_bonus
    plain, hitter = NS(traits=[]), NS(traits=["big_hitter"])
    assert get_sim_bonus(plain, "hit_frequency_mult") == 1.0
    assert get_sim_bonus(plain, "intimidation") == 0.0
    assert get_sim_bonus(hitter, "intimidation") == pytest.approx(
        ALL_TRAITS["big_hitter"].sim_effects["intimidation"])


def test_anchor_tables_follow_edits_made_after_first_use():
    from grade_ladder import grade_value
    table = {"A": 10.0, "C": 4.0}
    first = grade_value("B", table)
    table["A"] = 20.0
    assert grade_value("B", table) > first


def test_hype_line_keeps_lower_case_letters():
    from season_intensity import hype_line
    assert "Canucks vs Kings" in hype_line("BOILING", "Canucks", "Kings")
    assert "sens:" in hype_line("BOILING", "", "sens")


def test_multiplayer_trade_is_journaled_as_a_persons():
    from game_classes import Team
    import decision_journal as dj
    client = Team("Client", "C", "D", "E")
    client.is_human_managed = True
    assert dj._is_human(client)
    assert not dj._is_human(Team("CPU", "C", "D", "E"))


def test_best_team_ranks_by_standings_points(monkeypatch):
    import random
    import daily_news as dn

    def club(name, w, l, otl):
        return NS(team_name=name, wins=w, losses=l, ot_losses=otl)
    teams = [club("Winners", 11, 9, 0), club("Points", 10, 2, 8)]
    monkeypatch.setattr(dn, "_w_in_season", lambda *a: True)
    monkeypatch.setattr(dn, "_all_teams", lambda app: teams)
    monkeypatch.setattr(dn, "_all_players", lambda app: [(NS(), teams[0])])
    monkeypatch.setattr(dn, "_pos", lambda p: "")
    monkeypatch.setattr(dn, "_recent_ok", lambda *a, **k: True)
    monkeypatch.setattr(dn, "_mark_recent", lambda *a, **k: None)
    out = dn._league_notes(NS(), date(2026, 12, 1), random.Random(1))
    assert any("Points" in s for s in out) and not any(
        "Winners" in s for s in out)


@pytest.mark.parametrize("before, after", [(85, 45), (45, 45), (38, 38)])
def test_changing_systems_never_raises_familiarity(before, after):
    import tactics
    from game_classes import Team
    team = Team("T", "C", "D", "E")
    tactics.ensure_team_tactics(team)
    category = next(iter(tactics.CATALOGS))
    other = next(k for k in tactics.CATALOGS[category]
                 if k != team.tactics.get(category))
    team.tactics_familiarity = before
    assert tactics.set_team_system(team, category, other)
    assert team.tactics_familiarity == after


def test_season_rollover_runs_once_per_season():
    import revolutionary_systems as rs
    league = NS(season_year=2031)
    assert rs.cap_ecosystem(league).season == 2031
    rs.advance_season(league, 2032)
    assert rs.cap_ecosystem(league).season == 2032
    assert "skipped" in rs.advance_season(league, 2032)
    assert rs.cap_ecosystem(league).season == 2032
    rs.advance_season(league, 2033)
    assert rs.cap_ecosystem(league).season == 2033


def test_zero_or_negative_film_gives_no_confidence():
    from adaptive_personalities import scout_tendencies
    for games in (0, -4, None):
        assert scout_tendencies({}, games)["confidence"] == 0


def test_media_beef_level_is_clamped():
    from headlines import _media_beef_headline
    for level in (-1, 0, None, 9):
        assert _media_beef_headline(date(2026, 12, 1), level=level).subject


def test_missing_height_is_average_not_tiny():
    import hitting_model as hm
    assert hm.height_inches(NS(height=0)) == hm.REF_HEIGHT_IN
    assert hm.height_inches(NS(height="6'5\"")) == 77
    assert hm.height_inches(NS(height=185)) == pytest.approx(72.83, abs=0.01)


def test_goalie_turnover_curve_has_no_jump():
    from goalie_personality import turnover_chance_per_game
    near, at = (turnover_chance_per_game(NS(puck_handling=v))
                for v in (73.999, 74))
    assert near == pytest.approx(at, rel=0.02)


def test_real_clauses_match_the_leagues_own_club_names():
    from real_ntc_data import REAL_CLAUSES_2026_27, seed_real_clauses
    for real, ours in (("Montreal Canadiens", "Montréal Canadiens"),
                       ("Utah Mammoth", "Utah Hockey Club")):
        name = next(r[0] for r in REAL_CLAUSES_2026_27 if r[1] == real)
        first, last = name.split(" ", 1)
        player = NS(first_name=first, last_name=last, contract=NS())
        team = NS(team_name=ours, city="", roster=[player])
        assert seed_real_clauses(NS(teams=[team])) == 1


def _swap_room(partner_human=False):
    from fantasy_draft import FantasyDraftManager
    me, other = NS(team_name="Me"), NS(team_name="Other",
                                       is_human_managed=partner_human)
    picks = [NS(team=me if i % 2 else other, player=None, overall_pick=i + 200)
             for i in range(12)]
    return NS(draft_picks=picks, current_pick=0, user_team=me, pick_swaps=0,
              PICK_SWAP_LIMIT=FantasyDraftManager.PICK_SWAP_LIMIT)


def test_fantasy_pick_swaps_are_limited(monkeypatch):
    import native_ui.screens.fantasy_draft as fd
    room = _swap_room()
    monkeypatch.setattr(fd, "_get_manager", lambda g, create=False: (room, ""))
    results = []
    for _ in range(5):
        target = next(p for p in room.draft_picks[1:]
                      if p.team is not room.user_team)
        results.append(fd.trade_pick_swap(None, target.overall_pick))
    assert results[:3] == ["", "", ""]
    assert all("limit" in r for r in results[3:])


def test_fantasy_pick_swap_needs_a_persons_consent(monkeypatch):
    import native_ui.screens.fantasy_draft as fd
    room = _swap_room(partner_human=True)
    monkeypatch.setattr(fd, "_get_manager", lambda g, create=False: (room, ""))
    assert "another player" in fd.trade_pick_swap(None, 202)
    assert room.draft_picks[2].team.team_name == "Other"


def test_skip_all_media_events_is_neutral(monkeypatch):
    import native_ui.screens.media_center as mc
    answers = []
    events = [NS(), NS()]
    monkeypatch.setattr(mc, "_media_system", lambda gm: NS(
        get_pending_media_events=lambda: events))
    if not hasattr(mc.QMessageBox, "Yes"):       # the Qt stub
        monkeypatch.setattr(mc, "QMessageBox", NS(Yes=1, No=0))
    monkeypatch.setattr(mc._modal, "question",
                        lambda *a, **k: mc.QMessageBox.Yes)
    monkeypatch.setattr(mc._modal, "information", lambda *a, **k: None)
    screen = NS(game=NS(), _resolve_event=lambda e, r: answers.append(r))
    screen._skip_event = lambda e: mc.MediaCenterScreen._skip_event(screen, e)
    mc.MediaCenterScreen._skip_all_events(screen)
    assert answers == ["skipped", "skipped"]


def test_offseason_program_uses_the_game_date(monkeypatch):
    import native_ui.screens.offseason_programs as op
    seen = {}
    monkeypatch.setattr(op, "_osp", NS(assign_offseason_program=lambda *a, **k:
                                       seen.update(k) or (True, "")))
    box = NS(currentText=lambda: "x")
    cls = next(c for c in vars(op).values()
               if isinstance(c, type) and hasattr(c, "_on_assign"))
    cls._on_assign(NS(game=NS(current_date=date(2033, 7, 4)),
                      _selected_player=lambda: NS(id=1),
                      _mp_route=lambda *a, **k: False,
                      _focus_combo=box, _int_combo=box,
                      refresh=lambda: None))
    assert seen["on_date"] == date(2033, 7, 4)


def test_ai_strategies_do_not_print(capsys):
    import inspect
    import ai_team_management as atm
    cls = next(c for c in vars(atm).values() if isinstance(c, type)
               and hasattr(c, "initialize_team_strategies"))
    assert "print(" not in inspect.getsource(cls.initialize_team_strategies)
