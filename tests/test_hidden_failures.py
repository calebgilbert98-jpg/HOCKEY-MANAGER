"""Things that failed without a sound: found by making every silent
`except` in a copy of the game report what it swallowed."""
import contextlib
import io
import os
import random
import sys
from datetime import date
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture(scope="module")
def world():
    with contextlib.redirect_stdout(io.StringIO()):
        from game_manager import GameManager
        gm = GameManager()
        gm._headless_sim = True
        gm.apply_startup_settings({
            "database_size": "Small", "user_team": "Boston Bruins",
            "rng_seed": 12})
        gm.set_user_team("Boston Bruins")
        gm.setup_new_game()
    return gm


def test_rest_is_read_from_a_real_schedule(world):
    """It holds events (All-Star Game, deadline) next to the games; one of
    them used to break the lookup, so nobody was ever tired or rested."""
    import condition_system as cs
    schedule = world.league.schedule
    assert any(isinstance(g, tuple) for g in schedule)
    club = world.league.teams[0]
    days = sorted(
        g["date"] for g in schedule if isinstance(g, dict)
        and club in (g["home_team"], g["away_team"]))
    found = {cs.rest_days_after(schedule, club, a) for a in days[:30]}
    assert len(found) > 1, found
    a, b = next((a, b) for a, b in zip(days, days[1:]) if a != b)
    assert cs.rest_days_after(schedule, club, a) == min(
        cs.rest_days_after([{"date": b, "home_team": club,
                             "away_team": NS(team_name="X")}], club, a),
        (b - a).days)
    assert isinstance(a, date)


def test_a_period_break_credits_each_shift_once(world):
    import deployment_policy
    from simulation import GameSim
    clubs = [t for t in world.league.teams
             if t.league_name == "National Hockey League"]
    random.seed(1)
    with contextlib.redirect_stdout(io.StringIO()):
        sim = GameSim(clubs[1], clubs[2])
        sim.run()
    minutes = {k: v / 60 for k, v in
               deployment_policy.finalize_game_toi(sim).items()}
    length = 20 * sim.period
    assert max(minutes.values()) < length + 2, max(minutes.values())
    assert sum(minutes.values()) < 12.5 * length


def test_analytics_opens_any_game_and_refreshes_once():
    pytest.importorskip("PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from native_ui.screens.analytics import AnalyticsScreen
    me, rival = NS(team_name="A", roster=[]), NS(team_name="B", roster=[])
    games = [{"home_team": me, "away_team": rival, "home_score": i,
              "away_score": 1, "date": date(2026, 10, 8 + i),
              "season": 2026} for i in range(3)]
    game = NS(user_team=me, league=NS(teams=[me, rival]), game_results=games)
    page = AnalyticsScreen(game, NS(game=game, show_player=lambda p: None,
                                    show_screen=lambda *a: None))
    page._games = lambda: games
    counted, real = [], page._render_tab
    page._render_tab = lambda i: (counted.append(i), real(i))[1]
    page.refresh()
    app.processEvents()
    assert len(counted) == 1 and page._game_idx == 2
    page._game_combo.setCurrentIndex(0)
    app.processEvents()
    assert len(counted) == 2 and page._game_idx == 0


def test_every_event_an_engine_sends_is_a_known_one():
    import glob
    import re
    from engine_contract import CANONICAL_EVENT_TYPES
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    unknown = set()
    for path in glob.glob(os.path.join(root, "*.py")):
        with open(path, encoding="utf-8") as fh:
            sent = re.findall(r"""_emit_pbp\(\s*["'](\w+)["']""", fh.read())
        unknown |= {(os.path.basename(path), e) for e in sent
                    if e not in CANONICAL_EVENT_TYPES}
    assert not unknown


def test_staff_prefer_a_winning_club():
    import staff_market
    man = NS(reputation=60, overall=60, ambition="", salary=500_000)
    ask = staff_market.ask_of(man)
    good = NS(wins=30, losses=8, ot_losses=2)
    bad = NS(wins=8, losses=28, ot_losses=4)
    assert staff_market.acceptance_chance(man, good, ask) > \
        staff_market.acceptance_chance(man, bad, ask) + 0.1


def test_time_with_a_club_grows_and_starts_again_after_a_move():
    import dressing_room
    season = {"gp": 70, "team": "BOS"}
    man = NS(team_name="Boston Bruins", team_tenure="This season",
             season_history=[dict(season, season=y) for y in (2024, 2025)])
    from game_classes import _team_abbr_safe
    for s in man.season_history:
        s["team"] = _team_abbr_safe("Boston Bruins")
    assert dressing_room.tenure_years(man) == 2
    man.team_name = "Calgary Flames"
    assert dressing_room.tenure_years(man) == 0
    assert dressing_room.tenure_years(
        NS(team_tenure="3 years", season_history=[])) == 3


def test_mvp_talk_can_reach_the_rumour_page(world):
    import media_rumors
    clubs = [t for t in world.league.teams
             if t.league_name == "National Hockey League"]
    star = next(p for p in clubs[0].roster if p.primary_position.name == "CENTER")
    old = (star.stats.games_played, star.stats.goals, star.stats.assists)
    star.stats.games_played, star.stats.goals = 40, 40
    star.stats.assists = 50
    try:
        pct = {t: 0.5 for t in clubs}
        ctx = NS(league=world.league, teams=clubs, roster=[
            (t, p) for t in clubs for p in t.roster],
            team_by_name={t.team_name: t for t in clubs},
            standings=[(t, 20, 20, 0, 40, s) for t, s in pct.items()])
        told = repr(media_rumors._b_award_races(ctx))
    finally:
        (star.stats.games_played, star.stats.goals,
         star.stats.assists) = old
    assert "MVP" in told


def test_a_defence_pair_pinned_on_a_long_shift_tires(world, monkeypatch):
    import mesh_system
    from simulation import GameSim
    clubs = [t for t in world.league.teams
             if t.league_name == "National Hockey League"]
    seen, real = [], mesh_system._chance_matchup_tilt

    def spy(*a, **k):
        seen.append(k.get("d_fatigue"))
        return real(*a, **k)
    monkeypatch.setattr(mesh_system, "_chance_matchup_tilt", spy)
    random.seed(2)
    with contextlib.redirect_stdout(io.StringIO()):
        GameSim(clubs[3], clubs[4]).run()
        GameSim(clubs[5], clubs[6]).run()
    assert len(set(seen)) > 5 and max(seen) > 60 >= min(seen)


def test_a_man_on_injured_reserve_is_not_sent_down(world):
    import auto_resolve
    men = [NS(id=i, ir_status="None", is_injured=False) for i in range(5)]
    men[0].ir_status = "IR"
    picked = []
    real = auto_resolve.rank_demotion_candidates
    auto_resolve.rank_demotion_candidates = \
        lambda found: (picked.extend(found), ([], []))[1]
    try:
        auto_resolve.auto_fix_roster_limit(NS(roster=men), 1)
    finally:
        auto_resolve.rank_demotion_candidates = real
    assert picked == men[1:]


def test_a_milestone_reaches_the_headlines(monkeypatch):
    """The story carried its own date as well, and the call was refused."""
    import headlines
    sent = []
    monkeypatch.setattr(headlines, "deliver",
                        lambda app, msg, **kw: sent.append(msg) or True)
    spec = {"kind": "milestone_hit", "player": "Al Able",
            "milestone": "500 goals", "team": "Boston Bruins",
            "game_date": date(2027, 1, 1), "room_line": "r",
            "fans_line": "f", "media_line": "m", "league_line": "l",
            "involved": ("Boston Bruins",)}
    assert headlines.deliver_spec(NS(current_date=date(2027, 1, 1)), spec)
    assert sent


def test_practice_passes_over_a_skill_his_position_is_not_rated_on(world):
    from enhanced_practice_system import (PracticeEngine, PracticeIntensity,
                                          PracticeType)
    club = world.league.teams[0]
    goalie = next(p for p in club.roster if p.primary_position.value == "G")
    assert goalie.defensive_positioning is None
    for kind in PracticeType:
        PracticeEngine().execute_practice(
            goalie, kind, PracticeIntensity.MODERATE, duration_minutes=60,
            team=club)


def test_commentary_knows_how_good_the_chance_was(world):
    """It was handed the words high, medium and low and read them as 0."""
    import simulation
    home, away = world.league.teams[:2]
    random.seed(3)
    with contextlib.redirect_stdout(io.StringIO()):
        sim = simulation.GameSim(home, away)
        seen = []
        sim.pbp_listeners.append(seen.append)
        sim.simulate_game()
    shots = [e["quality"] for e in seen if e["type"] in ("shot", "save")]
    assert len(shots) > 40
    assert all(isinstance(q, float) and 0 < q < 1 for q in shots)
