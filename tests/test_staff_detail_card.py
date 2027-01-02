"""Staff detail = player-card design (Caleb 2026-12-29).

Regressions covered:
- John Adams GM org-chart bar was unstyled -> theme-default blue.
  Every staff bar now carries the shared ramp (red <60, white
  60-74, green 75-84, gold 85+) on the 40-100 card fill scale.
- "Edit Attributes" dialog mislabelled native 1-100 values as a
  1-20 scale and let anyone rewrite staff. No commissioner mode
  exists, so the editor is gone entirely; attributes read-only.
- Staff detail stats/record page differed from player screens:
  now tile header + hero tiles + Overview-first tabs (stat cards,
  contract panel, attribute panels), Record hero tiles.
Runnable directly: python tests/test_staff_detail_card.py
"""
import os
import random
import sys
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

BLUE = ("#3b82f6", "#06b6d4", "#2dd4bf", "#38bdf8", "#60a5fa",
        "#93c5fd")


def _game_with_staff():
    from game_classes import Staff, StaffRole
    random.seed(11)
    gm_staff = Staff("John", "Adams", StaffRole.GENERAL_MANAGER, age=52)
    # Deterministic spread across all four ramp tiers.
    for attr, val in (("judging_player_ability", 88),
                      ("judging_player_potential", 79),
                      ("man_management", 71),
                      ("tactical_knowledge", 66),
                      ("media_handling", 54),
                      ("determination", 92)):
        setattr(gm_staff, attr, val)
    hc = Staff("Head", "Coachman", StaffRole.HEAD_COACH, age=48)
    hc.career_record = [
        {"season": "2024-25", "team": "Test Club", "role": "Head Coach",
         "w": 48, "l": 26, "otl": 8, "playoff": "Won Stanley Cup",
         "jack_adams": True},
        {"season": "2025-26", "team": "Test Club", "role": "Head Coach",
         "w": 44, "l": 30, "otl": 8, "playoff": "Lost in Round 2",
         "jack_adams": False},
    ]
    team = NS(team_name="Test Club", staff=[gm_staff, hc], roster=[],
              ahl_roster=[], prospects=[], wins=20, losses=12,
              ot_losses=3)
    game = NS(game_manager=NS(user_team=team, league=NS(teams=[team])),
              user_team=team)
    return game, team, gm_staff, hc


def main():
    from PySide6.QtWidgets import (QApplication, QLabel, QProgressBar,
                                   QPushButton)
    app = QApplication.instance() or QApplication([])
    from native_ui.theme import theme_qss
    app.setStyleSheet(theme_qss())
    game, team, gm_staff, hc = _game_with_staff()

    # --- staff detail: player-card structure, no editor ---
    from native_ui.screens.staff_detail import StaffDetailScreen
    scr = StaffDetailScreen(game, None)
    scr.resize(1500, 950)
    scr.set_staff(gm_staff)
    scr.show()
    app.processEvents()
    assert scr._name_lbl.text() == "John Adams"
    assert not scr._portrait.pixmap().isNull()
    assert scr._tabs.tabText(0) == "Overview", scr._tabs.tabText(0)
    texts = [b.text() for b in scr.findChildren(QPushButton)]
    assert not any("Edit" in t for t in texts), texts
    assert not hasattr(scr, "_edit_attributes")
    labels = " ".join(l.text() for l in scr.findChildren(QLabel))
    assert "1-20" not in labels and "1–20" not in labels
    assert "ATTRIBUTES" in labels.upper()
    assert "40" in labels  # bar scale labelled, player-card parity
    # Attribute bars: ramp colours only, card fill scale.
    from native_ui.widgets.attribute_bar import AttributeBar, rescale
    bars = scr.findChildren(AttributeBar)
    assert len(bars) >= 15, len(bars)
    sheets = " ".join(b._bar.styleSheet().lower() for b in bars)
    for blue in BLUE:
        assert blue not in sheets, blue
    for colour in ("#e8b34b", "#22c55e", "#f1f5f9", "#ef4444"):
        from native_ui import skin  # as the look draws it
        drawn = skin.sheet("#x { color: %s; }" % colour)
        drawn = drawn.split(": ")[1].split(";")[0].lower()
        assert drawn in sheets, colour
    by_val = {b._val_label.text(): b._bar.value() for b in bars}
    assert by_val["88"] == rescale(88) == 80
    assert by_val["71"] == rescale(71)
    scr.close()

    # --- record tab: hero tiles like player history ---
    scr2 = StaffDetailScreen(game, None)
    scr2.resize(1500, 950)
    scr2.set_staff(hc)
    scr2.show()
    app.processEvents()
    idx = [scr2._tabs.tabText(i) for i in range(scr2._tabs.count())]
    assert "Record" in idx, idx
    scr2._tabs.setCurrentIndex(idx.index("Record"))
    app.processEvents()
    labels2 = " ".join(l.text() for l in scr2.findChildren(QLabel))
    assert "92-56-16" in labels2, labels2[:400]
    assert "STANLEY CUPS" in labels2.upper()
    scr2.close()

    # --- org chart: GM bar styled on the ramp, never blue ---
    from native_ui.screens.staff import StaffScreen
    org = StaffScreen(game, None)
    org.resize(1500, 950)
    org.refresh()
    org.show()
    app.processEvents()
    progress = org.findChildren(QProgressBar)
    assert progress, "org chart bars missing"
    for bar in progress:
        sheet = bar.styleSheet().lower()
        assert sheet, "unstyled bar falls back to theme blue"
        for blue in BLUE:
            assert blue not in sheet, (blue, sheet)
    org.close()

    # --- a low value shows as it is: old 1-20 staff are converted when
    # the save loads, so a 14 here is a real 14 ---
    from native_ui.screens.staff_detail import _staff_tabs
    gm_staff.media_handling = 14
    groups = _staff_tabs(gm_staff)["attributes"]
    vals = {it["name"]: it["value"]
            for g in groups for it in g["items"]}
    assert vals["Media"] == 14, vals

    print("test_staff_detail_card: PASS")


def test_everything():
    assert not main()


if __name__ == "__main__":
    main()
