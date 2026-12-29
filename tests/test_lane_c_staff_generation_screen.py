"""Lane C staff pass: generation coherence + staff screen structure.

Generation invariants (distributions, several seeds):
- GM rating >= every AGM rating on all 32 clubs (farm AGM included),
  and old-save repair (backfill_team_staff) fixes an inverted pair.
- experience <= age - 22 for team / free-agent / overseas staff.
- starting morale inside 55-75.
- salary monotonic in rating within role (+ assignment tier), priced
  from the role base: a 54 never out-earns a 73 in the same role.

Screen: Org Chart is the default (first) tab; Staff cards sit in one
3-column grid filling the width; cards carry attribute mini-bars and
a contract-expiry badge at <=1 year (0 years included).

Runnable directly: python tests/test_lane_c_staff_generation_screen.py
"""
import os
import random
import sys
from collections import defaultdict
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))


def _league_teams():
    from game_classes import Team
    teams = []
    for i in range(32):
        t = Team(f"T{i}", "City", "Div", "Conf")
        t.league_name = "National Hockey League"
        teams.append(t)
    return teams


def _salary_violations(pool):
    groups = defaultdict(list)
    for s in pool:
        groups[(s.role, getattr(s, "assignment", "nhl"))].append(s)
    bad = 0
    for members in groups.values():
        members.sort(key=lambda s: s.overall_rating)
        bad += sum(1 for a, b in zip(members, members[1:])
                   if b.salary < a.salary)
    return bad


def test_generation_invariants():
    from game_classes import StaffRole
    from database_generator import (DATABASE_CONFIGURATIONS,
                                    DatabaseGenerator)
    for seed in (1, 2, 3, 42):
        random.seed(seed)
        teams = _league_teams()
        gen = DatabaseGenerator(DATABASE_CONFIGURATIONS["Default"])
        gen._generate_team_staff(teams)
        pool = ([s for t in teams for s in t.staff]
                + gen._generate_free_agent_staff(600)
                + gen._generate_overseas_staff(40))
        for t in teams:
            gm = [s for s in t.staff
                  if s.role == StaffRole.GENERAL_MANAGER]
            agms = [s for s in t.staff
                    if s.role == StaffRole.ASSISTANT_GENERAL_MANAGER]
            assert len(gm) == 1 and agms, (seed, t.team_name)
            assert gm[0].overall_rating >= max(
                a.overall_rating for a in agms), (
                seed, t.team_name, gm[0].overall_rating,
                [a.overall_rating for a in agms])
        assert all(s.experience <= s.age - 22 for s in pool), seed
        assert all(55 <= s.morale <= 75 for s in pool), seed
        assert _salary_violations(pool) == 0, seed


def test_salary_role_base_anchor():
    from game_classes import StaffRole, staff_salary_for
    # 67 (league mean) earns exactly the role base; 54 < 73 always.
    assert staff_salary_for(StaffRole.GENERAL_MANAGER, 67) == 700_000
    for role in StaffRole:
        pays = [staff_salary_for(role, r) for r in range(35, 98)]
        assert pays == sorted(pays), role
        assert staff_salary_for(role, 54) < staff_salary_for(role, 73)


def test_staff_defaults_coherent():
    from game_classes import Staff, StaffRole
    random.seed(7)
    for role in StaffRole:
        for _ in range(50):
            s = Staff("A", "B", role)
            assert 55 <= s.morale <= 75
            assert s.experience <= s.age - 22
            assert s.salary > 0
    # Explicit impossible experience is clamped, not kept.
    s = Staff("A", "B", StaffRole.HEAD_COACH, age=35, experience=20)
    assert s.experience == 13


def test_backfill_repairs_existing():
    from game_classes import Staff, StaffRole, Team, _STAFF_ATTRS
    from database_generator import backfill_team_staff
    team = Team("Old Save", "City", "Div", "Conf")
    team.league_name = "National Hockey League"
    weak = {a: 50 for a in _STAFF_ATTRS}
    strong = {a: 85 for a in _STAFF_ATTRS}
    gm = Staff("Weak", "GM", StaffRole.GENERAL_MANAGER, age=40,
               experience=30, morale=20, salary=700_000, **weak)
    agm = Staff("Strong", "AGM", StaffRole.ASSISTANT_GENERAL_MANAGER,
                age=45, experience=10, salary=300_000, **strong)
    # Simulate a restored save: values bypass __post_init__ clamps.
    gm.experience = 30
    team.staff = [gm, agm]
    backfill_team_staff(SimpleNamespace(teams=[team],
                                        free_agent_staff=[]))
    assert gm.overall_rating >= agm.overall_rating, (
        gm.overall_rating, agm.overall_rating)
    assert gm.experience <= gm.age - 22
    # Morale is a living system: repair does not reset it.
    assert gm.morale == 20
    # Idempotent: a second backfill changes neither rating.
    before = (gm.overall_rating, agm.overall_rating)
    backfill_team_staff(SimpleNamespace(teams=[team],
                                        free_agent_staff=[]))
    assert (gm.overall_rating, agm.overall_rating) == before


def test_staff_screen_structure():
    from PySide6.QtWidgets import (QApplication, QGridLayout, QLabel,
                                   QProgressBar)
    app = QApplication.instance() or QApplication([])
    from game_classes import Staff, StaffRole
    from native_ui.screens.staff import StaffScreen, _expiry_badge_text

    random.seed(5)
    team = SimpleNamespace(team_name="Test Club", staff=[])
    roles = [StaffRole.GENERAL_MANAGER,
             StaffRole.ASSISTANT_GENERAL_MANAGER,
             StaffRole.HEAD_COACH] + [StaffRole.ASSISTANT_COACH] * 6
    for i, role in enumerate(roles):
        s = Staff(f"First{i}", f"Last{i}", role, age=45)
        s.contract_years = [0, 1, 4][i % 3]
        team.staff.append(s)
    game = SimpleNamespace(
        game_manager=SimpleNamespace(user_team=team), user_team=team)
    scr = StaffScreen(game, None)
    scr.resize(1500, 950)
    scr.refresh()  # main window calls this on show
    scr.show()
    app.processEvents()
    try:
        # Org Chart is the default tab.
        assert scr._tabs.tabText(0) == "Org Chart"
        assert scr._tabs.currentIndex() == 0
        # Expiry badges on the org chart (0y and 1y staff present).
        badges = [w for w in scr.findChildren(QLabel)
                  if w.objectName() == "staff-expiry-badge"]
        assert badges, "org chart expiry badge missing"
        # Staff tab: one 3-column grid filling the width.
        scr._tabs.setCurrentIndex(1)
        app.processEvents()
        grids = [lay for lay in scr.findChildren(QGridLayout)
                 if lay.columnCount() == 3 and lay.count() >= 9]
        assert grids, "3-column staff grid missing"
        grid = grids[0]
        cards = [grid.itemAt(i).widget() for i in range(grid.count())]
        assert len(cards) == len(roles)
        # First row spans the viewport width (no empty right half).
        row0 = cards[:3]
        span = (max(c.x() + c.width() for c in row0)
                - min(c.x() for c in row0))
        assert span > scr.width() * 0.8, (span, scr.width())
        # Cards: attribute mini-bars + expiry badge where due.
        mini = [b for b in scr.findChildren(QProgressBar)
                if b.objectName() == "staff-attr-mini-bar"]
        assert len(mini) >= 3 * len(roles), len(mini)
        card_badges = [w for w in scr.findChildren(QLabel)
                       if w.objectName() == "staff-expiry-badge"
                       and "EXPIRING" in w.text()]
        due = sum(1 for s in team.staff if _expiry_badge_text(s))
        assert len(card_badges) >= due, (len(card_badges), due)
        assert _expiry_badge_text(
            SimpleNamespace(contract_years=0)) != ""
        assert _expiry_badge_text(
            SimpleNamespace(contract_years=2)) == ""
    finally:
        scr.close()
        scr.deleteLater()
        app.processEvents()


def main():
    test_generation_invariants()
    test_salary_role_base_anchor()
    test_staff_defaults_coherent()
    test_backfill_repairs_existing()
    test_staff_screen_structure()
    print("test_lane_c_staff_generation_screen: PASS")


if __name__ == "__main__":
    main()
