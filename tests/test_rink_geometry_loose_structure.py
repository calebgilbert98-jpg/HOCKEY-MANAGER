"""Rink markings NHL geometry + loose-puck structure (Dec 29 footage).

Caleb: "The ice is fucked now look at the blue lines. Also the players
play nothing like real hockey still, all 5 players chase the puck like
its pee wee."

Blue lines were drawn at corner-origin x=25/175 (centre-origin offsets
used as corner coords) -- through the faceoff circles, neutral zone
150 ft. NHL: blues at 75/125, goal lines 11/189, end dots 31/169.
Loose-puck anchors were puck-relative forecheck/DZ/NZ spots dragging
all five toward the puck; now one chaser + anchored structure.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def test_blue_lines_at_nhl_positions():
    src = open(os.path.join(os.path.dirname(__file__), "..",
                            "native_ui", "screens", "watch.py")).read()
    assert "_line(75, _BLUE" in src and "_line(125, _BLUE" in src
    assert "_line(25, _BLUE" not in src and "_line(175, _BLUE" not in src
    assert "_line(11, _RED" in src and "_line(189, _RED" in src
    # Lines clipped to the rounded ice, never overshooting the boards.
    assert "ItemClipsChildrenToShape" in src


def _drawn(width, height, x0=0.0, x1=200.0):
    """The shared rink painted on a picture, and where its feet land."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication
    global _qt
    _qt = QApplication.instance() or QApplication([])
    from native_ui.widgets.rink import paint_rink
    image = QImage(width, height, QImage.Format_RGB32)
    image.fill(0)
    painter = QPainter(image)
    place, scale = paint_rink(painter, QRectF(0, 0, width, height), x0, x1)
    painter.end()

    def ink(x, y):
        at = place(x, y)
        return image.pixelColor(int(at.x()), int(at.y()))
    return ink, place, scale


def test_shot_chart_blue_lines_at_three_eighths():
    """Blue lines at 75 and 125 ft, goal lines at 11 and 189, and the ice
    keeps its shape in a box of any shape."""
    for box in ((1000, 425), (900, 900), (1600, 300)):
        ink, place, scale = _drawn(*box)
        for x in (75, 125):
            tone = ink(x, 30)
            assert tone.blue() > tone.red() + 60, (box, x)
        assert ink(50, 30).red() > 200      # quarter ice: nothing there
        for x in (11, 189):
            tone = ink(x, 32)
            assert tone.red() > tone.blue() + 40, (box, x)
        across = place(200, 0).x() - place(0, 0).x()
        down = place(0, 85).y() - place(0, 0).y()
        assert abs(across / down - 200 / 85) < 0.01
    src = open(os.path.join(os.path.dirname(__file__), "..",
                            "native_ui", "screens",
                            "shot_chart_viewer.py")).read()
    assert "paint_rink(" in src


def test_shot_map_marks_from_one_spot_do_not_hide_each_other():
    from native_ui.widgets.rink import spread
    laid = spread([(178.0, 42.5)] * 12, 11)
    for i, (ax, ay) in enumerate(laid):
        for bx, by in laid[:i]:
            assert ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5 > 8


class _P:
    def __init__(self, pid, pos, x, y):
        self.id = pid
        self.primary_position = pos
        self.x, self.y = x, y
        self.vx = self.vy = 0.0
        self.skating = self.hockey_iq = 78
        self.anticipation = self.decision_making = 78
        self.defensive_positioning = self.offensive_positioning = 78
        self.off_the_puck = self.work_rate = 78


def _team(base):
    spots = [("LW", 60, 20), ("C", 55, 0), ("RW", 60, -20),
             ("LD", 35, 15), ("RD", 35, -15), ("G", 89, 0)]
    return [_P(base + i, pos, x, y) for i, (pos, x, y) in enumerate(spots)]


def test_loose_puck_one_chaser_anchored_structure():
    from positional_rules import plan_team, PuckView
    for pu, label in ((70, "oz"), (-70, "dz"), (0, "nz")):
        plan = plan_team(1.0, _team(0),
                         PuckView(x=pu, y=18, vx=0, vy=0,
                                  possession="loose"))
        jobs = [a.job for a in plan.assignments.values()]
        assert jobs.count("chase") == 1, (label, jobs)
        # Non-chasers hold anchored spots: at most one other skater
        # may anchor within 15 ft of the puck.
        near = [a for a in plan.assignments.values()
                if a.job != "chase"
                and ((a.u - pu) ** 2 + (a.v - 18) ** 2) ** 0.5 < 15]
        assert len(near) <= 1, (label, [(a.job, a.u, a.v) for a in near])
        if label == "dz":
            assert "net_front_d" in jobs, jobs
        # Spread: structure spans at least 35 ft of ice length.
        us = [a.u for a in plan.assignments.values()]
        assert max(us) - min(us) >= 35, (label, us)
