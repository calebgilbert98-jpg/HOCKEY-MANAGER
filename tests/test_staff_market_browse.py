"""Free Agents, Staff tab: everyone on the market can be found, sorted
and filtered, and a stranger's profile does not pass for your own staff.
"""
import os
import random
import sys
from datetime import date
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _screen(pool_size=90):
    """A market bigger than the old 60-card limit, plus a rival's coach
    in the last year of his deal and one coach overseas."""
    _app()
    from game_classes import Staff, StaffRole
    from native_ui.screens.free_agents import FreeAgentsScreen
    random.seed(5)
    roles = (StaffRole.GOALIE_COACH, StaffRole.AMATEUR_SCOUT,
             StaffRole.ASSISTANT_COACH)
    pool = [Staff(f"Free{i}", f"Agent{i:03d}", roles[i % 3], age=30 + i % 30,
                  reputation=20 + i % 70) for i in range(pool_size)]
    rival_coach = Staff("Rival", "Expiring", StaffRole.GOALIE_COACH, age=45,
                        contract_years=1)
    overseas = Staff("Over", "Seas", StaffRole.HEAD_COACH, age=50)
    mine = Staff("My", "Goaliecoach", StaffRole.GOALIE_COACH, age=50)
    club = NS(team_name="Boston Bruins", roster=[], staff=[mine],
              staff_budget=1_500_000, staff_payroll=lambda: 1_000_000)
    rival = NS(team_name="New York Rangers", roster=[], staff=[rival_coach])
    league = NS(schedule=[], teams=[club, rival], news_log=[],
                free_agent_staff=pool, overseas_staff=[overseas])
    game = NS(user_team=club, current_date=date(2026, 7, 5), league=league,
              game_results=[], free_agents=[])
    game.game_manager = game
    main = NS(game=game, show_screen=lambda n: None, _screens={})
    screen = FreeAgentsScreen(game, main)
    return screen, screen._staff_tab, game


def _pick(box, key):
    i = box.findData(key)
    assert i >= 0, (key, [box.itemData(j) for j in range(box.count())])
    box.setCurrentIndex(i)


def _column(tab, key):
    return [tab._by_id[i][key] for i in tab.visible_ids()]


def test_everyone_is_listed_best_first():
    _s, tab, _g = _screen()
    assert len(tab.visible_ids()) == 92
    ratings = _column(tab, "overall")
    assert ratings == sorted(ratings, reverse=True)
    assert tab.count.text() == "92 candidates"


def test_headers_sort_numbers_as_numbers_and_flip():
    _s, tab, _g = _screen()
    from native_ui.screens.staff_market_tab import _COL
    header = tab.table.horizontalHeader()
    header.sectionClicked.emit(_COL["ask"])
    asks = _column(tab, "ask")
    assert asks == sorted(asks) and asks[0] < asks[-1]
    header.sectionClicked.emit(_COL["ask"])
    assert _column(tab, "ask") == sorted(asks, reverse=True)
    header.sectionClicked.emit(_COL["reputation"])   # high first
    reps = _column(tab, "reputation")
    assert reps == sorted(reps, reverse=True)


def test_filters_combine_and_survive_a_sort():
    _s, tab, _g = _screen()
    _pick(tab.department, "Coaching")
    _pick(tab.role, "Goalie Coach")
    tab.affordable.setChecked(True)
    tab.sort_by("age", False)
    rows = [tab._by_id[i] for i in tab.visible_ids()]
    assert rows
    assert {r["role"] for r in rows} == {"Goalie Coach"}
    assert all(r["ask"] <= 500_000 for r in rows)
    assert [r["age"] for r in rows] == sorted(r["age"] for r in rows)
    tab.reset_filters()
    assert len(tab.visible_ids()) == 92
    assert not tab.reset_btn.isEnabled()


def test_source_rating_and_search():
    _s, tab, _g = _screen()
    _pick(tab.source, "rival")
    assert _column(tab, "name") == ["Rival Expiring"]
    _pick(tab.source, "overseas")
    assert _column(tab, "name") == ["Over Seas"]
    tab.reset_filters()
    tab.search.setText("goalie rangers")
    tab.apply_filters()
    assert _column(tab, "name") == ["Rival Expiring"]
    tab.reset_filters()
    _pick(tab.rating, 70)
    assert all(v >= 70 for v in _column(tab, "overall"))


def test_roles_follow_the_department_and_skills_follow_the_role():
    _s, tab, _g = _screen()
    _pick(tab.role, "Goalie Coach")
    _pick(tab.department, "Scouting")      # no goalie coaches in there
    assert tab.role.currentData() == "All"
    assert tab.role.findData("Goalie Coach") < 0
    assert tab.skill.findData("judging_player_potential") >= 0
    assert tab.skill.findData("coaching_goalies") < 0
    assert len(tab.visible_ids()) == 30


def test_picking_a_skill_ranks_by_it():
    _s, tab, _g = _screen()
    _pick(tab.role, "Amateur Scout")
    _pick(tab.skill, "judging_player_potential")
    values = [s["judging_player_potential"] for s in _column(tab, "skills")]
    assert len(values) == 30
    assert values == sorted(values, reverse=True)


def test_nobody_matches_offers_a_reset():
    from PySide6.QtWidgets import QPushButton
    _s, tab, _g = _screen()
    tab.search.setText("zzzz")
    tab.apply_filters()
    assert tab.selected() is None and tab.panel.isHidden()
    button = [b for b in tab._empty.findChildren(QPushButton)
              if b.text() == "Reset filters"][0]
    button.click()
    assert len(tab.visible_ids()) == 92 and tab.selected()


def test_filters_and_selection_survive_a_hire_and_budget_moves():
    screen, tab, game = _screen()
    _pick(tab.role, "Goalie Coach")
    keep, gone = tab.visible_ids()[3], tab.visible_ids()[0]
    tab._selected_id = keep
    tab._reselect()
    hired = tab._by_id[gone]["staff"]
    game.league.free_agent_staff.remove(hired)
    game.user_team.staff.append(hired)
    game.user_team.staff_payroll = lambda: 1_200_000
    screen.refresh()
    assert gone not in tab.visible_ids()
    assert set(_column(tab, "role")) == {"Goalie Coach"}
    assert tab.selected()["id"] == keep
    assert tab._budget_left == 300_000


def test_budget_change_alone_is_noticed():
    screen, tab, game = _screen()
    game.user_team.staff_payroll = lambda: 1_450_000
    screen.refresh()
    assert tab._budget_left == 50_000


def test_hire_button_opens_the_selected_person(monkeypatch):
    screen, tab, _g = _screen()
    from native_ui.screens import free_agents as fa
    opened = []
    monkeypatch.setattr(fa, "HireDialog",
                        lambda game, row, **kw: opened.append(row["id"]))
    monkeypatch.setattr(fa.modal, "exec_dialog", lambda dlg: None)
    tab._selected_id = tab.visible_ids()[7]
    tab._reselect()
    tab.hire_btn.click()
    assert opened == [tab.visible_ids()[7]]


def test_profile_of_someone_on_the_market_is_not_yours():
    _s, tab, game = _screen()
    from native_ui.screens.staff_detail import StaffDetailScreen
    detail = StaffDetailScreen(game, NS(game=game))

    detail.set_staff(game.user_team.staff[0])
    assert not detail._neg_btn.isHidden()
    assert detail._team_chip[0] == "Boston Bruins"

    detail.set_staff(game.league.free_agent_staff[0])
    assert detail._neg_btn.isHidden()
    assert not detail._team_chip[0]
    assert "Not under contract" in detail._role_lbl.text()

    detail.set_staff(game.league.teams[1].staff[0])
    assert detail._neg_btn.isHidden()
    assert detail._team_chip[0] == "New York Rangers"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
