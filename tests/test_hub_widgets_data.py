"""Phase-2 hub widget data builders: synthetic in-season + preseason
fixtures mirroring verified engine attributes, plus a real-career
smoke against the Boston save (skipped when the save is absent).

Direct-run:  ~/workspace/.pdvenv/bin/python tests/test_hub_widgets_data.py
Pytest:      pytest tests/test_hub_widgets_data.py
"""
import os
import sys
from datetime import date, timedelta
from types import SimpleNamespace as NS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from native_ui.hub_widgets_data import WIDGET_BUILDERS, WIDGET_META

EXPECTED_KEYS = {
    "cap_expiring", "trade_watch", "draft_picks", "key_dates",
    "goalie_tandem", "special_teams", "injury_timeline",
    "line_performance", "morale_chemistry", "league_leaders",
    "playoff_race", "around_league", "rival_watch",
    "pinned_players", "prospect_watch", "milestone_watch",
    "trophy_case", "headlines",
}
BOSTON_SAVE = os.path.expanduser(
    "~/workspace/HOCKEY-MANAGER-native-ui/saves/"
    "Boston_Bruins_career.hm")


def _stats(**kw):
    base = dict(games_played=0, goals=0, assists=0, plus_minus=0,
                wins=0, losses=0, ot_losses=0, shutouts=0, saves=0,
                shots_against=0, goals_against=0, minutes_played=0.0,
                save_percentage=0.0, goals_against_avg=0.0)
    base.update(kw)
    return NS(**base)


def _player(name, pos, age=27, salary=5_000_000, years=3, morale=75,
            stats=None, prior=None, **kw):
    p = NS(full_name=name, primary_position=pos, age=age,
           salary=salary, morale=morale,
           stats=stats or _stats(),
           prior_season_stats=prior,
           contract=NS(salary=salary, years_remaining=years,
                       no_trade_clause=False,
                       no_movement_clause=False, two_way=False),
           is_goalie=(pos == "G"), is_injured=False,
           injury_type="None", games_remaining_injured=0,
           ir_status="None", ahl_stats=_stats(),
           career_games=0, career_goals=0, career_assists=0,
           career_points=0, career_wins=0, career_shutouts=0,
           career_games_goalie=0, career_accolades=[],
           # Fog traps: builders must never surface these.
           overall=97, potential=99, potential_grade="A+")
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def _team(name, division, conference, roster=None, **kw):
    t = NS(team_name=name, division=division, conference=conference,
           league_name="National Hockey League", league_level=1,
           parent_team=None, roster=roster or [], ahl_roster=[],
           prospects=[], draft_picks={}, lineup={}, trade_block=[],
           inbox=NS(messages=[]), wins=0, losses=0, ot_losses=0,
           goals_for=0, goals_against=0, salary_cap=104_000_000)
    for k, v in kw.items():
        setattr(t, k, v)
    return t


def _inseason():
    """Mid-season world: Boston 9th in the East, 1 pt back of cut."""
    star = _player("Adam Star", "C", salary=11_000_000, years=1,
                   morale=92,
                   stats=_stats(games_played=55, goals=30, assists=42,
                                plus_minus=18),
                   career_games=490, career_goals=298,
                   career_assists=390, career_points=688, id=1)
    winger = _player("Will Wing", "LW", salary=6_000_000, years=1,
                     morale=38,
                     stats=_stats(games_played=50, goals=20,
                                  assists=15, plus_minus=4), id=2)
    hurt = _player("Harry Hurt", "RD", salary=4_000_000, years=2,
                   stats=_stats(games_played=40, goals=3, assists=9),
                   is_injured=True, injury_type="Lower body",
                   games_remaining_injured=6, ir_status="IR", id=3)
    goalie = _player("Gus Goalie", "G", salary=7_000_000, years=4,
                     stats=_stats(games_played=40, wins=24, losses=12,
                                  ot_losses=4, shutouts=3, saves=1104,
                                  shots_against=1200,
                                  save_percentage=0.920,
                                  goals_against_avg=2.40), id=4)
    backup = _player("Ben Backup", "G", salary=1_500_000, years=2,
                     stats=_stats(games_played=15, wins=8, losses=6,
                                  ot_losses=1, saves=405,
                                  shots_against=450,
                                  save_percentage=0.900,
                                  goals_against_avg=3.00), id=5)
    filler = [_player("Filler %d" % i, pos,
                      stats=_stats(games_played=55, goals=5,
                                   assists=8, plus_minus=-2),
                      id=10 + i)
              for i, pos in enumerate(
                  ["RW", "LW", "C", "RW", "LD", "RD", "LD", "RD"])]
    boston = _team("Boston Bruins", "Atlantic", "Eastern",
                   roster=[star, winger, hurt, goalie, backup] + filler)
    boston.lineup = {"LW1": winger, "C1": star, "RW1": filler[0],
                     "D1": filler[4], "D2": filler[5],
                     "G1": goalie, "G2": backup}
    boston.trade_block = [winger]
    boston.inbox.messages = [
        NS(subject="Trade offer: picks for Wing", sender="Toronto GM",
           category="Trade", action_type="trade_offer",
           action_done=False, requires_response=True, is_read=False,
           is_archived=False, date_sent=date(2027, 1, 10),
           game_date_sent=date(2027, 1, 10)),
        NS(subject="Old archived", sender="X", category="Trade",
           action_type="trade_offer", action_done=False,
           requires_response=True, is_read=True, is_archived=True,
           date_sent=date(2026, 12, 1),
           game_date_sent=date(2026, 12, 1)),
    ]
    prospect = _player("Pete Prospect", "C", age=20, salary=925_000,
                       years=2,
                       ahl_stats=_stats(games_played=40, goals=18,
                                        assists=22), id=20)
    ahl_vet = _player("Al Ahl", "LW", age=26, salary=850_000, years=1,
                      ahl_stats=_stats(games_played=40, goals=10,
                                       assists=10), id=21)
    boston.ahl_roster = [ahl_vet]
    boston.prospects = [prospect]
    boston.draft_picks = {
        2027: [NS(id="p1", year=2027, round=1,
                  original_team="Boston Bruins",
                  current_team="Boston Bruins", protection=""),
               NS(id="p2", year=2027, round=1,
                  original_team="Toronto Maple Leafs",
                  current_team="Boston Bruins",
                  protection="top-10"),
               NS(id="p3", year=2027, round=2,
                  original_team="Boston Bruins",
                  current_team="Boston Bruins", protection="")],
        2028: [NS(id="p4", year=2028, round=r,
                  original_team="Boston Bruins",
                  current_team="Boston Bruins", protection="")
               for r in range(1, 8)],
    }

    toronto_star = _player("Tom Toronto", "C",
                           stats=_stats(games_played=55, goals=35,
                                        assists=30), id=30)
    toronto_g = _player("Tim Tender", "G",
                        stats=_stats(games_played=45, wins=28,
                                     losses=14, ot_losses=3,
                                     saves=1242, shots_against=1350,
                                     save_percentage=0.920,
                                     goals_against_avg=2.40), id=31)
    teams = [boston,
             _team("Toronto Maple Leafs", "Atlantic", "Eastern",
                   roster=[toronto_star, toronto_g])]
    east_names = ["Montreal Canadiens", "Buffalo Sabres",
                  "Detroit Red Wings", "Florida Panthers",
                  "Ottawa Senators", "Tampa Bay Lightning",
                  "NY Rangers", "Carolina Hurricanes"]
    for i, n in enumerate(east_names):
        teams.append(_team(n, "Atlantic", "Eastern",
                           roster=[_player(n + " Skater", "C",
                                           stats=_stats(
                                               games_played=55,
                                               goals=10, assists=10),
                                           id=1000 + i)]))
    # East points: Toronto 80 ... Boston 64, cut (8th) 65.
    points = {"Toronto Maple Leafs": 80, "Montreal Canadiens": 78,
              "Buffalo Sabres": 76, "Detroit Red Wings": 74,
              "Florida Panthers": 72, "Ottawa Senators": 70,
              "Tampa Bay Lightning": 68, "NY Rangers": 65,
              "Boston Bruins": 64, "Carolina Hurricanes": 60}
    standings = {}
    for t in teams:
        pts = points[t.team_name]
        w = pts // 2
        standings[t.team_name] = {"W": w, "L": 55 - w, "OTL": pts - 2 * w,
                                  "RW": w - 2, "ROW": w - 1,
                                  "Points": pts}
        t.wins, t.goals_for, t.goals_against = w, 170, 150
    league = NS(teams=teams, standings=standings, season_year=2026,
                schedule=[], rivalries=[
                    {"a_name": "Boston Bruins",
                     "b_name": "Toronto Maple Leafs",
                     "kind": "team_team", "intensity": 88}],
                trade_market={"listings": [
                    {"source": "user_block",
                     "player_name": "Will Wing",
                     "seller": "Boston Bruins",
                     "ai_interest": [
                         {"team": "Buffalo Sabres",
                          "interest": "High", "status": "Open"},
                         {"team": "Ottawa Senators",
                          "interest": "Low", "status": "Declined"}]},
                    {"source": "ai_block", "player_name": "Dan Dangle",
                     "seller": "Buffalo Sabres", "position": "LW",
                     "overall": 91},
                ]})
    today = date(2027, 1, 15)
    results = []
    for i in range(20):
        d = today - timedelta(days=20 - i)
        win = i % 3 != 2
        results.append({
            "date": d, "home_team": "Boston Bruins",
            "away_team": "Toronto Maple Leafs" if i % 2 else
            "Buffalo Sabres",
            "home_score": 4 if win else 2,
            "away_score": 2 if win else 3,
            "winner": "Boston Bruins" if win else
            ("Toronto Maple Leafs" if i % 2 else "Buffalo Sabres"),
            "overtime": False, "shootout": False, "preseason": False,
            "team_stats": {
                "Boston Bruins": {
                    "power_play_goals": 1 if i >= 10 else 0,
                    "power_play_opportunities": 3,
                    "penalty_kill_goals_against": 0,
                    "penalty_kill_opportunities": 3},
                "Toronto Maple Leafs": {
                    "power_play_goals": 0,
                    "power_play_opportunities": 3,
                    "penalty_kill_goals_against": 1,
                    "penalty_kill_opportunities": 3}}})
    schedule = [
        (date(2027, 3, 10), "NHL_EVENT",
         {"type": "trade_deadline", "title": "NHL Trade Deadline"}),
        (date(2027, 6, 27), "NHL_EVENT",
         {"type": "entry_draft", "title": "NHL Entry Draft"}),
        (date(2027, 7, 1), "NHL_EVENT",
         {"type": "free_agency", "title": "NHL Free Agency Opens"}),
    ]
    for i in range(1, 15):
        schedule.append({"date": today + timedelta(days=i * 2),
                         "home_team": boston,
                         "away_team": teams[1], "league": "NHL",
                         "preseason": False})
    schedule.append({"date": date(2026, 10, 8),
                     "home_team": boston, "away_team": teams[1],
                     "league": "NHL", "preseason": False})
    schedule.append({"date": date(2027, 4, 15),
                     "home_team": boston, "away_team": teams[1],
                     "league": "NHL", "preseason": False})
    league.schedule = schedule
    gm = NS(user_team=boston, league=league, current_date=today,
            game_results=results,
            news_log=[
                {"date": date(2027, 1, 14),
                 "story": "Bruins win a thriller in overtime"},
                {"date": date(2026, 11, 1),
                 "story": "Ancient headline that must drop"},
                {"date": date(2027, 1, 13),
                 "story": "Star reaches 30 goals on the season"}],
            league_history=NS(seasons=[
                {"year": 2026, "champion": "Boston Bruins",
                 "runner_up": "Toronto Maple Leafs",
                 "series_score": "4-2",
                 "presidents_trophy": "Toronto Maple Leafs",
                 "conn_smythe": "Adam Star"},
                {"year": 2025, "champion": "Florida Panthers",
                 "runner_up": "Boston Bruins",
                 "series_score": "4-3",
                 "presidents_trophy": "Boston Bruins",
                 "conn_smythe": "Someone Else"}]),
            get_live_cap=lambda: 104_000_000)
    star.career_accolades = [{"award": "hart", "year": "2026"}]
    game = NS(game_manager=gm, user_team=boston, league=league,
              current_date=today, news_log=gm.news_log,
              get_live_cap=lambda: 104_000_000)
    return game, gm, boston


def _preseason():
    game, gm, team = _inseason()
    gm.current_date = game.current_date = date(2026, 9, 15)
    gm.game_results = []
    gm.news_log = game.news_log = [
        {"date": date(2026, 9, 1), "story": "Welcome to the new season!"}]
    gm.league_history = NS(seasons=[])
    for t in gm.league.teams:
        gm.league.standings[t.team_name] = {
            "W": 0, "L": 0, "OTL": 0, "RW": 0, "ROW": 0, "Points": 0}
        for p in t.roster:
            p.prior_season_stats = _stats(
                games_played=80, goals=25, assists=35,
                wins=30, losses=20, ot_losses=5, saves=1800,
                shots_against=2000, save_percentage=0.900,
                goals_against_avg=2.80)
            p.stats = _stats()
    for p in team.roster:
        p.career_accolades = []
    team.inbox.messages = []
    team.trade_block = []
    gm.league.trade_market = {"listings": []}
    return game, gm, team


def _check_shape(res, limit=5):
    assert isinstance(res["title"], str) and res["title"]
    assert isinstance(res["rows"], list)
    assert len(res["rows"]) <= limit
    assert isinstance(res["empty"], str) and res["empty"]
    assert isinstance(res["note"], str)
    for r in res["rows"]:
        assert set(r) == {"left", "right", "sub", "player", "team",
                          "screen", "bold"}, r
        assert isinstance(r["left"], str) and r["left"]
        assert isinstance(r["right"], str)
        assert isinstance(r["sub"], str)
        assert isinstance(r["bold"], bool)


def _all_text(res):
    return " | ".join([res["title"], res["empty"], res["note"]] +
                      [r["left"] + " " + r["right"] + " " + r["sub"]
                       for r in res["rows"]])


def test_registry_complete():
    assert set(WIDGET_BUILDERS) == EXPECTED_KEYS
    assert set(WIDGET_META) == EXPECTED_KEYS
    cats = {v[0] for v in WIDGET_META.values()}
    assert cats == {"Front Office", "Team", "League", "Yours"}
    for cat, label, desc in WIDGET_META.values():
        assert cat and label and desc


def test_inseason_widgets():
    game, gm, team = _inseason()
    out = {k: fn(game, gm, team) for k, fn in WIDGET_BUILDERS.items()}
    for res in out.values():
        _check_shape(res)
    # Fog: trap ratings never surface.
    for key, res in out.items():
        text = _all_text(res)
        assert "97" not in text and "A+" not in text, (key, text)
        assert "OVR" not in text and "potential" not in text.lower(), key

    cap = out["cap_expiring"]
    assert cap["rows"][0]["left"].startswith("Adam Star")
    assert cap["rows"][0]["right"] == "$11.00M"
    assert "Final year" in cap["rows"][0]["sub"]
    assert "Cap $" in cap["note"] and "expiring" in cap["note"]

    trade = out["trade_watch"]
    assert "Trade offer" in trade["rows"][0]["left"]
    assert any("Buffalo Sabres" in r["right"] for r in trade["rows"])
    assert not any("Ottawa" in _all_text(trade) for _ in [0]) \
        or "Declined" not in _all_text(trade)
    assert "deadline" in trade["note"].lower()

    picks = out["draft_picks"]
    assert picks["rows"][0]["left"] == "2027 draft"
    assert "extra 1st from Toronto Maple Leafs" in picks["rows"][0]["sub"]
    assert "protected" in picks["rows"][0]["sub"]

    dates = out["key_dates"]
    labels = [r["left"] for r in dates["rows"]]
    assert "NHL Trade Deadline" in labels
    assert all("days away" in r["sub"] or r["sub"] in
               ("Today", "Tomorrow") for r in dates["rows"])

    goalies = out["goalie_tandem"]
    assert goalies["rows"][0]["left"] == "Gus Goalie"
    assert "24-12-4" in goalies["rows"][0]["right"]
    assert ".920" in goalies["rows"][0]["right"]

    st = out["special_teams"]
    assert st["rows"][0]["left"] == "Power play"
    assert "16.7%" in st["rows"][0]["right"]      # 10/60
    assert "Last 10: 33.3%" in st["rows"][0]["sub"]
    assert "100.0%" in st["rows"][1]["right"]     # PK 60/60

    inj = out["injury_timeline"]
    assert len(inj["rows"]) == 1
    assert "6 games out" in inj["rows"][0]["right"]
    assert "est. back around" in inj["rows"][0]["sub"]

    lines = out["line_performance"]
    assert lines["rows"][0]["left"].startswith("Line 1")
    assert "PTS" in lines["rows"][0]["right"]
    assert "isn't tracked" in lines["note"]

    morale = out["morale_chemistry"]
    assert morale["rows"][0]["left"] == "Room average"
    assert any("Will Wing" in r["left"] for r in morale["rows"])

    leaders = out["league_leaders"]
    assert leaders["rows"][0]["left"] == "Points · Adam Star"
    assert leaders["rows"][0]["right"] == "72 PTS"
    assert any(r["left"].startswith("Goals · Tom Toronto")
               for r in leaders["rows"])
    assert any(r["left"].startswith("SV%") for r in leaders["rows"])

    race = out["playoff_race"]
    assert any(r["bold"] and "Boston Bruins" in r["left"]
               for r in race["rows"])
    assert "1 pts back" in _all_text(race)
    assert "cut line below" in _all_text(race)

    around = out["around_league"]
    assert around["rows"] and "Bruins" in around["rows"][0]["left"]

    rival = out["rival_watch"]
    assert rival["rows"][0]["left"] == "Toronto Maple Leafs"
    assert "intensity 88" in rival["rows"][0]["sub"]
    assert any(r["left"] == "Next meeting" for r in rival["rows"])
    named = WIDGET_BUILDERS["rival_watch"](
        game, gm, team, rival_name="Montreal Canadiens")
    assert named["rows"][0]["left"] == "Montreal Canadiens"
    missing = WIDGET_BUILDERS["rival_watch"](
        game, gm, team, rival_name="Seattle Kraken")
    assert missing["rows"] == [] and "not found" in missing["empty"]

    pinned = WIDGET_BUILDERS["pinned_players"](
        game, gm, team, pinned_ids=[1, "Tom Toronto", 999])
    assert [r["left"].split("  ")[0] for r in pinned["rows"]] == \
        ["Adam Star", "Tom Toronto"]
    assert "1 pinned player not found" in pinned["note"]
    assert WIDGET_BUILDERS["pinned_players"](game, gm, team)["rows"] == []

    prosp = out["prospect_watch"]
    assert prosp["rows"][0]["left"].startswith("Pete Prospect")
    assert "40 PTS (AHL)" in prosp["rows"][0]["right"]

    miles = out["milestone_watch"]
    assert any("2 G from 300" in r["right"] or
               "10 GP from 500" in r["right"] for r in miles["rows"])

    trophy = out["trophy_case"]
    assert trophy["rows"][0]["left"] == "Stanley Cup · 2026"
    assert "1 Stanley Cup" in trophy["note"]
    assert any("Hart" in r["left"] for r in trophy["rows"])

    heads = out["headlines"]
    assert heads["rows"][0]["left"].startswith("Bruins win")
    assert "Ancient" not in _all_text(heads)


def test_limit_and_category_opts():
    game, gm, team = _inseason()
    leaders = WIDGET_BUILDERS["league_leaders"](
        game, gm, team, limit=2, category="goals")
    _check_shape(leaders, limit=2)
    assert leaders["rows"][0]["left"].startswith("1.")
    assert "35 G" in leaders["rows"][0]["right"]
    picks = WIDGET_BUILDERS["draft_picks"](game, gm, team, limit=1)
    assert len(picks["rows"]) == 1


def test_preseason_honest_empties():
    game, gm, team = _preseason()
    out = {k: fn(game, gm, team) for k, fn in WIDGET_BUILDERS.items()}
    for res in out.values():
        _check_shape(res)
    assert out["special_teams"]["rows"] == []
    assert "first regular-season game" in out["special_teams"]["empty"]
    assert out["playoff_race"]["rows"] == []
    assert out["around_league"]["rows"] == []
    assert out["trade_watch"]["rows"] == []
    assert out["trophy_case"]["rows"] == []
    # Labelled prior-season fallbacks, not fake current stats.
    assert "last season" in out["league_leaders"]["note"].lower()
    assert "Last season" in out["goalie_tandem"]["rows"][0]["sub"]
    assert "Last season" in out["line_performance"]["rows"][0]["sub"]
    assert out["headlines"]["rows"][0]["left"].startswith("Welcome")
    assert out["draft_picks"]["rows"]
    assert out["key_dates"]["rows"]


def test_none_and_garbage_never_raise():
    for fn in WIDGET_BUILDERS.values():
        _check_shape(fn(None, None, None))
        _check_shape(fn(NS(), NS(), NS()))
        _check_shape(fn("junk", 42, object(), limit="x"))


_REAL = {}


def _real_career():
    if "game" not in _REAL:
        os.chdir(REPO)
        from game_manager import GameManager
        gm = GameManager()
        assert gm.save_manager.load_game(BOSTON_SAVE, quiet=True), \
            "Boston save failed to load"
        _REAL["game"] = gm
        _REAL["gm"] = getattr(gm, "game_manager", None) or gm
        _REAL["team"] = _REAL["gm"].user_team
    return _REAL["game"], _REAL["gm"], _REAL["team"]


def test_real_boston_career_smoke():
    if not os.path.exists(BOSTON_SAVE):
        try:
            import pytest
            pytest.skip("Boston save not present")
        except ImportError:
            print("SKIP real Boston career: save not present")
            return
    game, gm, team = _real_career()
    print("real career: %s on %s" % (team.team_name, gm.current_date))
    for key, fn in WIDGET_BUILDERS.items():
        opts = {}
        if key == "pinned_players":
            opts = {"pinned_names": [team.roster[0].full_name]}
        res = fn(game, gm, team, limit=8, **opts)
        _check_shape(res, limit=8)
        sample = res["rows"][0]["left"] + " | " + \
            res["rows"][0]["right"] if res["rows"] else res["empty"]
        print("  %-18s %d rows  %s" % (key, len(res["rows"]), sample))
        text = _all_text(res)
        assert "OVR" not in text and "potential" not in text.lower(), key
    # Known preseason truths of this save (2026-09-15, 0 GP).
    assert WIDGET_BUILDERS["draft_picks"](game, gm, team)["rows"]
    dates = WIDGET_BUILDERS["key_dates"](game, gm, team, limit=10)
    assert any("Trade Deadline" in r["left"] for r in dates["rows"])
    assert len(WIDGET_BUILDERS["injury_timeline"](
        game, gm, team)["rows"]) >= 1
    assert len(WIDGET_BUILDERS["goalie_tandem"](
        game, gm, team)["rows"]) >= 2
    assert WIDGET_BUILDERS["headlines"](game, gm, team)["rows"]
    assert WIDGET_BUILDERS["special_teams"](game, gm, team)["rows"] == []
    assert WIDGET_BUILDERS["playoff_race"](game, gm, team)["rows"] == []


def _main():
    tests = [(k, v) for k, v in sorted(globals().items())
             if k.startswith("test_") and callable(v)]
    passed, failed = 0, []
    for name, fn in tests:
        try:
            fn()
            passed += 1
            print("PASS %s" % name)
        except Exception as exc:
            failed.append(name)
            print("FAIL %s: %r" % (name, exc))
    print("%d/%d passed" % (passed, len(tests)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_main())
