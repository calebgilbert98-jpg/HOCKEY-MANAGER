# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Delegate to Assistant GM gets a person's club to the salary floor with
a full roster, and its report says what happened (PD-100)."""
import os
import sys
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import assistant_gm_delegate as agd  # noqa: E402
import roster_limits as rl  # noqa: E402
import waiver_system  # noqa: E402
from ai_team_management import AITeamManager  # noqa: E402
from fa_market_fixtures import P, PP, league, skaters, team  # noqa: E402
from salary_cap_system import salary_floor_for_team, total_cap_charge  # noqa: E402

TODAY = date(2027, 7, 20)


def _club(extra, short=1_000_000):
    men = skaters(12, 6) + [P(PP.GOALIE, 84), P(PP.GOALIE, 80)] + extra
    club = team("Mine", men, human=True)
    club.salary_floor = int(total_cap_charge(club)) + short
    return club


def _spare():
    return [P(PP.CENTER, 60, 900_000, age=21, name=f"Spare {i}")
            for i in range(3)]


def _free_agents():
    return [P(PP.CENTER, 88, 9_000_000, years=0, name="Star"),
            P(PP.LEFT_WING, 75, 2_400_000, years=0, name="Depth"),
            P(PP.LEFT_WING, 70, 900_000, years=0, name="Cheap")]


def _enforce(club, pool):
    manager = AITeamManager.__new__(AITeamManager)
    manager.team_strategies, manager._pending_news = {}, []
    manager._league_ref = league([club], pool)
    manager._player_ask = lambda p, league=None: p.asking_salary
    return manager._enforce_salary_floor(club, pool, TODAY)


def _names(men):
    return {p.full_name for p in men}


def test_a_full_roster_still_reaches_the_floor_without_a_star():
    club = _club(_spare())
    assert rl.active_roster_count(club) == 23
    assert _enforce(club, _free_agents()) == 1
    assert total_cap_charge(club) >= salary_floor_for_team(club)
    assert rl.active_roster_count(club) <= 23
    assert "Depth" in _names(club.roster) and "Star" not in _names(club.roster)


def test_nobody_good_is_risked_on_waivers():
    good = [P(PP.CENTER, 86, 3_000_000, name=f"Good {i}") for i in range(3)]
    club = _club(good)
    before = _names(club.roster)
    assert _enforce(club, _free_agents()) == 0
    assert _names(club.roster) == before


def test_only_the_gms_own_order_moves_his_men():
    club = _club(_spare())
    man = club.roster[-1]
    assert waiver_system.demote_or_waive(club, man) is False
    assert man in club.roster


def test_the_report_survives_a_full_news_log_and_says_what_to_do():
    story = {"story": "He found nobody."}
    game = NS(user_team=None, league=None,
              news_log=[{"story": f"old {i}"} for i in range(50)])

    def act():
        game.news_log.append(story)
        del game.news_log[0]        # a full log keeps its length

    blocker = {"id": "salary_floor", "title": "Under the floor",
               "auto_action": ("Sign", act)}
    game.get_continue_state = lambda: ("Blocked", [blocker])
    game.add_news = lambda text: None
    lines = agd.run_delegate(game, blocker)["lines"]
    assert lines[0] == "He found nobody."
    assert not any(line.startswith("old") for line in lines)
    assert any("sign a free agent" in line for line in lines)


def test_over_23_with_nobody_safe_to_send_down_uses_ir(monkeypatch):
    club = _club([P(PP.CENTER, 86, 3_000_000) for _ in range(4)])
    stashed = []
    monkeypatch.setattr(rl, "apply_ir_quick_fix", lambda t, today=None: (
        stashed.append(t) or (1, ["Hurt Man"])))
    news = []
    app = NS(user_team=club, league=league([club], []), current_date=TODAY,
             add_news=news.append)
    blocker = next(b for b in rl.roster_limit_blockers(app)
                   if b["id"] == "roster_limit_23")
    blocker["auto_action"][1]()
    assert stashed == [club] and any("Hurt Man" in n for n in news)
