"""Hub-footage lane B: tactics / staff / scouting / trades screens.

Pins: roster-fit display capped at 100, preseason familiarity derived
from games played (not the engine's seeded 85), no snake_case labels
on these screens, trades POS/FROM/partner-name truncation fixes, the
NHL-healthy default trade filter, collapsed tactics detail, capped
scouting panels, and compact staff cards with fixed-width bars.

Cycle2 (real-career hub screenshots): scroll-content layouts carry
SetMinimumSize so tactics modules / staff cards / club-finances
pricing are not squeezed into the viewport as thin empty lines on
the first layout pass, club-finances group titles escape the Qt
mnemonic "&", and the trades TERM column fits "1y NMC EXP" with
Fixed (non-shrinking) sections.
"""
import os
import re
import sys
import unittest
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QGroupBox, QHeaderView, QLabel, QLayout,
    QProgressBar, QScrollArea, QTabWidget, QVBoxLayout, QWidget)

from native_ui.screens import tactics as tactics_screen  # noqa: E402
from native_ui.screens import staff as staff_screen  # noqa: E402
from native_ui.screens import scouting as scouting_screen  # noqa: E402
from native_ui.screens import trades as trades_screen  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _visible_texts(widget):
    texts = []
    for lab in widget.findChildren(QLabel):
        if lab.text():
            texts.append(lab.text())
    return texts


class HumanizeTest(unittest.TestCase):
    def test_snake_case_labels_humanized_everywhere(self):
        for mod in (tactics_screen, staff_screen, scouting_screen,
                    trades_screen):
            self.assertEqual(mod._humanize("HEAD_COACH"), "Head Coach")
            self.assertEqual(mod._humanize("neutral_zone"),
                             "Neutral Zone")
            self.assertEqual(mod._humanize("special_teams"),
                             "Special Teams")
            # Sentences keep casing; underscores just become spaces.
            self.assertEqual(
                mod._humanize("awaiting_ai answer due soon"),
                "awaiting ai answer due soon")
            # Already-human text is untouched.
            self.assertEqual(mod._humanize("Boston Bruins"),
                             "Boston Bruins")

    def test_staff_role_never_screaming_snake(self):
        role = SimpleNamespace(value="HEAD_COACH", name="HEAD_COACH")
        s = SimpleNamespace(role=role)
        self.assertEqual(staff_screen._staff_role_value(s),
                         "Head Coach")

    def test_scouting_position_abbr(self):
        p = SimpleNamespace(primary_position="LEFT_WING")
        self.assertEqual(scouting_screen._pos_str(p), "LW")
        p = SimpleNamespace(primary_position="GOALIE")
        self.assertEqual(scouting_screen._pos_str(p), "G")


class TacticsFitFamiliarityTest(unittest.TestCase):
    def test_roster_fit_capped_at_100(self):
        # The engine's player fit runs 0.6..1.2: shown end to end, so two
        # systems over 1.0 no longer both read 100.
        self.assertEqual(tactics_screen._fit_pct(1.2), 100)
        self.assertEqual(tactics_screen._fit_pct(1.3), 100)
        self.assertEqual(tactics_screen._fit_pct(0.9), 50)
        self.assertEqual(tactics_screen._fit_pct(0.0), 0)

    def test_preseason_familiarity_derived_not_85(self):
        shown, capped = tactics_screen._display_familiarity(85, 0)
        self.assertEqual(shown, 60.0)
        self.assertTrue(capped)
        # Ceiling rises with games; raw shows once earned.
        shown, capped = tactics_screen._display_familiarity(85, 10)
        self.assertEqual(shown, 85.0)
        self.assertFalse(capped)
        # A system-change drop always shows through, even preseason.
        shown, _ = tactics_screen._display_familiarity(45, 0)
        self.assertEqual(shown, 45.0)

    def test_detail_text_fit_capped_and_scannable(self):
        if tactics_screen._tx is None:
            self.skipTest("tactics engine unavailable")
        scr = tactics_screen.TacticsScreen.__new__(
            tactics_screen.TacticsScreen)
        skater = SimpleNamespace(
            primary_position="C", shoot_pass_tendency=100, flair=100,
            hitting_tendency=100, work_rate=100, aggressiveness=100,
            speed=100)
        scr._skaters = lambda team: [skater]
        catalog = {"oz_micro": {
            "name": "oz_micro",
            "blurb": "First sentence here. Second sentence is a wall "
                     "of extra text that should not render inline.",
            "exemplars": ["some_team"]}}
        text = scr._system_detail_text(
            "ozone", "oz_micro", "oz_micro", catalog, object())
        for pct in re.findall(r"(\d+)%", text):
            self.assertLessEqual(int(pct), 100)
        self.assertNotIn("_", re.sub(r"<[^>]+>", "", text))
        self.assertNotIn("Second sentence", text)


def _trade_player(pid, name, level_pos="RW", injured=False, ovr=85):
    return SimpleNamespace(
        id=pid, full_name=name, primary_position=level_pos,
        overall=ovr, age=27, salary=5_000_000, injured=injured,
        contract=SimpleNamespace(salary=5_000_000, years_remaining=3),
        stats=SimpleNamespace(games_played=10, goals=5, assists=5))


class TradesFilterTruncationTest(unittest.TestCase):
    def _screen(self):
        scr = trades_screen.TradesScreen.__new__(
            trades_screen.TradesScreen)
        scr._updating = False
        return scr

    def test_default_filter_nhl_healthy_excludes_inj_ahl(self):
        scr = self._screen()
        table = scr._make_asset_table(
            ["✓", "OVR", "PLAYER", "POS", "AGE", "CAP", "TERM",
             "FORM"],
            {0: 28, 1: 40, 3: 48, 4: 40, 5: 64, 6: 96, 7: 72}, 2)
        items = [
            (_trade_player("1", "Healthy Star"), "NHL"),
            (_trade_player("2", "Hurt Star", injured=True), "NHL"),
            (_trade_player("3", "Farm Hand"), "AHL"),
            (_trade_player("4", "Young Prospect"), "Prospects"),
        ]
        # Default (no level_filter passed) is NHL healthy.
        scr._fill_table(table, items, "player", set())
        names = [table.item(r, 2).text()
                 for r in range(table.rowCount())]
        self.assertEqual(names, ["Healthy Star"])
        # Toggle to All levels brings everyone back.
        scr._fill_table(table, items, "player", set(),
                        level_filter="All levels")
        self.assertEqual(table.rowCount(), 4)
        # A ticked injured player stays visible under the default.
        scr._fill_table(table, items, "player", {"2"})
        names = [table.item(r, 2).text()
                 for r in range(table.rowCount())]
        self.assertTrue(any("Hurt Star" in n for n in names))

    def test_pos_from_columns_wide_enough_not_truncated(self):
        scr = self._screen()
        # Widths the builder actually uses (see _side_column).
        players = scr._make_asset_table(
            ["✓", "OVR", "PLAYER", "POS", "AGE", "CAP", "TERM",
             "FORM"],
            {0: 28, 1: 40, 3: 48, 4: 40, 5: 64, 6: 96, 7: 72}, 2)
        self.assertGreaterEqual(players.columnWidth(3), 46)  # POS
        picks = scr._make_asset_table(
            ["✓", "PICK", "FROM", "VALUE", "PROT."],
            {0: 28, 2: 56, 3: 76, 4: 72}, 1)
        self.assertGreaterEqual(picks.columnWidth(2), 54)  # FROM
        self.assertGreaterEqual(picks.columnWidth(3), 72)  # VALUE
        self.assertGreaterEqual(picks.columnWidth(4), 68)  # PROT.
        from PySide6.QtCore import Qt
        self.assertEqual(players.textElideMode(), Qt.ElideNone)
        self.assertEqual(picks.textElideMode(), Qt.ElideNone)


class StaffCardTest(unittest.TestCase):
    def test_compact_card_fixed_width_bar_no_underscores(self):
        scr = staff_screen.StaffScreen.__new__(staff_screen.StaffScreen)
        s = SimpleNamespace(
            full_name="Pat Quinn", overall_rating=88, age=55,
            nationality="Canada", morale=80, experience=20,
            salary=2_500_000,
            role=SimpleNamespace(value="HEAD_COACH",
                                 name="HEAD_COACH"))
        card = scr._make_staff_card(s)
        self.assertLessEqual(card.maximumHeight(), 190)
        bars = card.findChildren(QProgressBar)
        self.assertGreaterEqual(len(bars), 1)  # rating bar + attribute mini-bars
        for text in _visible_texts(card):
            self.assertNotIn("_", re.sub(r"<[^>]+>", "", text))


class ScoutingPanelsTest(unittest.TestCase):
    def test_work_panels_capped_and_counted(self):
        scr = scouting_screen.ScoutingScreen.__new__(
            scouting_screen.ScoutingScreen)
        scr.game = SimpleNamespace(scout_region_assignments={})
        scr._work_tab_widget = scr._build_work_tab()
        for lst in (scr._assign_list, scr._beat_list,
                    scr._suggest_list, scr._report_list):
            # They share the height now, so none may claim much of it.
            self.assertLessEqual(lst.minimumHeight(), 260)
        # Empty beats panel is dense/useful: idle scouts + regions,
        # counted title, no snake_case.
        staff = [SimpleNamespace(
            full_name="Sam Scout", region=None, beat=None,
            judging_player_ability=90, judging_player_potential=85,
            role=SimpleNamespace(value="HEAD_SCOUT"))]
        scr._refresh_beats(staff)
        self.assertIn("(0)", scr._beat_box.title())
        rows = [scr._beat_list.item(i).text()
                for i in range(scr._beat_list.count())]
        self.assertTrue(any("Sam Scout" in r for r in rows))
        self.assertTrue(any(r.startswith("Regions:") for r in rows))
        for r in rows:
            self.assertNotIn("_", r)
        # The panel shows the beat the engine is scouting (PD-44).
        staff[0].id = "s1"
        scr.game.scout_region_assignments["s1"] = "Europe"
        scr._refresh_beats(staff)
        self.assertIn("(1)", scr._beat_box.title())
        self.assertIn("Sam Scout: Europe", scr._beat_list.item(0).text())

    def test_staff_tab_builds_and_summary_fills(self):
        scr = scouting_screen.ScoutingScreen.__new__(
            scouting_screen.ScoutingScreen)
        scr.game = SimpleNamespace(scouting_assignments={})
        scr._staff_tab_widget = scr._build_staff_tab()
        staff = [SimpleNamespace(
            full_name="Sam Scout", region=None, beat=None, age=50,
            experience=12, judging_player_ability=90,
            judging_player_potential=85,
            role=SimpleNamespace(value="HEAD_SCOUT"))]
        scr._refresh_staff_table(staff)
        self.assertIn("1 scouts", scr._staff_summary.text())
        from PySide6.QtWidgets import QLabel
        told = [w.text() for w in scr._scout_cards.findChildren(QLabel)]
        self.assertIn("Head Scout", told)
        self.assertIn("90", told)


class ScrollContentCollapseTest(unittest.TestCase):
    """First-frame squeeze: content taller than the viewport must
    make the scroll area scroll, not crush every card to a line."""

    def test_staff_page_cards_full_height_after_one_event_turn(self):
        scr = staff_screen.StaffScreen.__new__(staff_screen.StaffScreen)
        scroll, lay = scr._page_scroll()
        self.assertEqual(lay.sizeConstraint(),
                         QLayout.SetMinimumSize)
        cards = []
        for i in range(24):
            lay.addWidget(QLabel(f"ROLE ({i})"))
            card = scr._make_staff_card(SimpleNamespace(
                full_name=f"Staffer {i}", overall_rating=70, age=40,
                nationality="Canada", morale=70, experience=5,
                salary=500_000,
                role=SimpleNamespace(value="HEAD_COACH",
                                     name="HEAD_COACH")))
            cards.append(card)
            lay.addWidget(card)
        lay.addStretch()
        # Outer scroll + tab stack, like MainWindow wrapping screens.
        outer = QScrollArea()
        outer.setWidgetResizable(True)
        host = QWidget()
        host_lay = QVBoxLayout(host)
        tabs = QTabWidget()
        tabs.addTab(scroll, "Staff")
        host_lay.addWidget(tabs, 1)
        outer.setWidget(host)
        outer.resize(1600, 1000)
        outer.show()
        _app.processEvents()  # exactly one turn: cycle1 conditions
        try:
            self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
            for card in cards[:6]:
                self.assertGreaterEqual(card.height(), 100)
        finally:
            outer.close()
            outer.deleteLater()
            _app.processEvents()

    def test_tactics_tab_layouts_set_minimum_size(self):
        scr = tactics_screen.TacticsScreen(None, None)
        try:
            self.assertTrue(scr._tab_widgets)
            for _scroll, _body, lay in scr._tab_widgets.values():
                self.assertEqual(lay.sizeConstraint(),
                                 QLayout.SetMinimumSize)
        finally:
            scr.deleteLater()
            _app.processEvents()


class ClubFinancesTitlesTest(unittest.TestCase):
    def test_group_titles_escape_mnemonic_ampersand(self):
        from native_ui.screens.club_finances_tab import ClubFinancesTab
        tab = ClubFinancesTab(None)
        try:
            titles = [b.title() for b in tab.findChildren(QGroupBox)]
            # "&&" in the title string renders as one literal "&";
            # a bare "&" renders as an underscore mnemonic.
            self.assertIn("Season Profit && Loss (actual vs forecast)",
                          titles)
            self.assertIn("Board Budgets && Market", titles)
            self.assertIn("Sponsorship, Media && Last Gate", titles)
            for title in titles:
                self.assertNotIn(" & ", title)
            self.assertEqual(tab._l.sizeConstraint(),
                             QLayout.SetMinimumSize)
        finally:
            tab.deleteLater()
            _app.processEvents()


class TradesTermColumnTest(unittest.TestCase):
    def test_term_column_fits_longest_cell_and_never_shrinks(self):
        from PySide6.QtGui import QFontMetrics
        scr = trades_screen.TradesScreen.__new__(
            trades_screen.TradesScreen)
        scr._render_asset_lists = lambda *a, **k: None
        box = scr._side_column("give")  # keep alive
        table = scr._give_players
        # Longest possible TERM cell: expiring + clause.
        need = QFontMetrics(table.font()).horizontalAdvance(
            "1y NMC EXP")
        # 92 floor: themed delegate wants 88 (see _side_column).
        self.assertGreaterEqual(table.columnWidth(6),
                                max(need + 8, 92))
        hdr = table.horizontalHeader()
        self.assertEqual(hdr.sectionResizeMode(6),
                         QHeaderView.Fixed)
        # Declared narrow widths are honoured (no 42px floor).
        self.assertEqual(table.columnWidth(0), 28)
        self.assertEqual(table.columnWidth(1), 40)


if __name__ == "__main__":
    unittest.main()
