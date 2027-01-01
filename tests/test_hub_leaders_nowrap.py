"""Hub Team Leaders wrapping (Caleb photo): 'Felix Schulz  G |
18 W .907 SV% 41 GP' spilled 'GP' onto a second line.

Root defect: _hub_row's plain QLabels both carry
minimumSizeHint == full text, so in a narrow panel the layout
squeezed the right-hand stat label below its text width.
Fix: left (name/subject) elides, right (stat) keeps its full
width (capped at 190px so freak-long injury descriptions elide
instead of crushing the name), neither wraps.  _hub_row backs
leaders, ones-to-watch, opening stretch, injuries/morale,
prospects, milestones and inbox rows; the in-season
POINTS/GOALS/ASSISTS sub-columns get the same treatment.
"""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _row_host(rows, width):
    from PySide6.QtWidgets import QWidget, QVBoxLayout
    host = QWidget()
    lay = QVBoxLayout(host)
    lay.setContentsMargins(10, 4, 10, 4)
    lay.setSpacing(3)
    made = []
    for left, right in rows:
        from native_ui.main_window import HubPage
        row = HubPage._hub_row(None, left, right)
        lay.addLayout(row)
        made.append(row)
    host.setFixedWidth(width)
    host.show()
    _app().processEvents()
    return host, made


FELIX = ("Felix Schulz  G", "18 W \u00b7 0.907 SV% \u00b7 41 GP")
LEADER_ROWS = [
    FELIX,
    ("Alexander Barkov  RW", "69 PTS \u00b7 82 GP"),
    ("Nathan MacKinnon  C", "90 PTS \u00b7 79 GP"),
    ("Connor McDavid  C", "90 OVR \u00b7 age 28 \u00b7 breakout"),
    # similar hub panels sharing _hub_row
    ("Star Wing", "Day-to-day (lower body) \u00b7 INJ \u00b7 3 games out"),
    ("\u25cf \u25d0 Trade offer expires tonight",
     "GM, Toronto Maple Leafs"),
    ("Goalie Prospect A  G \u00b7 20", "A- \u00b7 Elite"),
    ("Triple-OT classic", "2026-04-18 \u00b7 4-3"),
    ("Tue Sep 22", "vs WSH \u00b7 PRE"),
    ("Morale", "72 \u00b7 Good \u00b7 no concerns"),
]


def test_felix_row_stat_never_squeezed_or_wrapped():
    _app()
    for width in (340, 300, 265, 230, 200):
        host, rows = _row_host([FELIX], width)
        nm, vl = rows[0].itemAt(0).widget(), rows[0].itemAt(1).widget()
        assert not nm.wordWrap() and not vl.wordWrap()
        # stat side whole, single line, at every panel width
        assert vl.text() == FELIX[1], (width, vl.text())
        assert vl.width() >= vl.sizeHint().width()
        assert vl.height() <= 20 and nm.height() <= 20
        # name side gives way by eliding, full text retained
        assert nm.full_text() == FELIX[0]
        if width >= 265:
            assert nm.width() >= 40
        host.close()


def test_all_hub_rows_single_line_stat_intact():
    _app()
    for width in (340, 300, 265):
        host, rows = _row_host(LEADER_ROWS, width)
        for row, (left, right) in zip(rows, LEADER_ROWS):
            nm, vl = row.itemAt(0).widget(), row.itemAt(1).widget()
            assert not nm.wordWrap() and not vl.wordWrap()
            assert nm.height() <= 20 and vl.height() <= 20, (
                width, left, nm.height(), vl.height())
            assert nm.full_text() == left
            assert vl.full_text() == right
            # right side keeps full width unless it exceeds the
            # 190px cap (only the injury description does)
            if vl.fontMetrics().horizontalAdvance(right) <= 190:
                assert vl.text() == right, (width, vl.text())
            else:
                assert vl.width() == 190
                assert vl.text().endswith("\u2026")
            # name never crushed to nothing by a long right side
            assert nm.width() >= 40, (width, left, nm.width())
        host.close()


def _prior(gp, g=0, a=0, w=0, sv=0, sa=0):
    return NS(games_played=gp, goals=g, assists=a, wins=w,
              saves=sv, shots_against=sa)


def test_preseason_leaders_panel_felix_row_at_narrow_hub():
    _app()
    from PySide6.QtWidgets import QLabel
    from tests.test_hub_lane_b import _game, _hub
    game = _game()
    hub, _main = _hub(game)
    team = game.user_team
    names = ["Alexander Barkov", "Nathan MacKinnon",
             "Some Very Longnamed Defenseman", "Depth Wing",
             "Top Defense", "Second Defense",
             "Felix Schulz", "Backup Goalie"]
    priors = [_prior(82, 28, 41), _prior(79, 35, 55),
              _prior(82, 12, 38), _prior(70, 10, 12),
              _prior(82, 8, 30), _prior(75, 4, 18),
              _prior(41, w=18, sv=907, sa=1000),
              _prior(20, w=9, sv=450, sa=500)]
    for p, n, pr in zip(team.roster, names, priors):
        p.full_name = n
        p.prior_season_stats = pr
    hub._fill_leaders(team, game)
    hub._has_career = True
    hub._relayout_panels()
    for w, h in ((1600, 1000), (1280, 860), (1024, 800)):
        hub.resize(w, h)
        hub.show()
        _app().processEvents()
        labels = hub.panel_lead.findChildren(QLabel)
        texts = [lab.text() for lab in labels]
        # Whole, or with an initial where a wide font leaves no room in
        # the narrowest window: never cut through the surname.
        assert "Felix Schulz  G" in texts or (
            w == 1024 and "F. Schulz  G" in texts), (w, texts)
        assert "18 W \u00b7 0.907 SV% \u00b7 41 GP" in texts, (w, texts)
        for lab in labels:
            if lab is hub.panel_lead._head:
                continue
            if lab.wordWrap():
                continue  # the explanatory note sentence
            assert lab.height() <= 20, (w, lab.text(), lab.height())


def test_inseason_leaders_values_intact_names_elide():
    _app()
    from PySide6.QtWidgets import QLabel
    from tests.test_hub_lane_b import _game, _hub
    game = _game()
    hub, _main = _hub(game)
    team = game.user_team
    for p, n, (g, a) in zip(
            team.roster,
            ["Alexander Barkov", "Nathan MacKinnon",
             "Some Very Longnamed Winger", "Depth Wing",
             "Top Defense", "Second Defense",
             "Felix Schulz", "Backup Goalie"],
            [(28, 41), (35, 55), (22, 30), (10, 12),
             (8, 30), (4, 18), (0, 1), (0, 0)]):
        p.full_name = n
        p.stats = NS(goals=g, assists=a)
    hub._fill_leaders(team, game)
    hub._has_career = True
    hub._relayout_panels()
    for w, h in ((1600, 1000), (1280, 860), (1024, 800)):
        hub.resize(w, h)
        hub.show()
        _app().processEvents()
        labels = hub.panel_lead.findChildren(QLabel)
        texts = [lab.text() for lab in labels]
        # values/ranks/positions never squeezed away
        for want in ("Points", "Goals", "Assists", "90", "69", "52",
                     "35", "55"):
            assert want in texts, (w, want, texts)
        for lab in labels:
            if lab is hub.panel_lead._head \
                    or not lab.pixmap().isNull():   # the portraits
                continue
            assert not lab.wordWrap(), (w, lab.text())
            assert lab.height() <= 30, (w, lab.text(), lab.height())
            # elided/shortened names keep full identity in tooltip:
            # leaders names render initial+surname with tooltip
            # "Full Name · POS" (v93), other rows tooltip == full
            full = getattr(lab, "full_text", None)
            if full is not None and lab.text() != full():
                tip = lab.toolTip()
                surname = full().split()[-1] if full().split() else ""
                assert tip == full() or (surname and surname in tip), \
                    (lab.text(), full(), tip)
