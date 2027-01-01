"""Beta11 lane J regression: launch/setup/hub/nav/load defects 5,6,7,13,15.

Fast unit tests (no career generation): save-id resolution shapes,
save discovery de-clutter, anchored saves dir, batch jersey-number
assignment equivalence, single nav system labels.
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class _FakeSM:
    def __init__(self, base, files):
        self.save_directory = str(base)
        self._files = files

    def get_save_files(self):
        return list(self._files)


def _mk(tmp_path, rel):
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * 10)
    return p


def test_resolve_save_id_all_shapes(tmp_path):
    from native_ui.screens.save import _resolve_save_id
    _mk(tmp_path, "Boston_Bruins_career.hm")
    _mk(tmp_path, "fallback/fallback_continue_1.hm")
    sm = _FakeSM(tmp_path, [])
    # saves-relative id (Save screen)
    assert _resolve_save_id(sm, "Boston_Bruins_career.hm")
    # get_save_files filepath shapes (setup Load tab root-cause bug:
    # "saves/<file>" used to resolve to saves/saves/<file> -> None)
    assert _resolve_save_id(
        sm, os.path.join(os.path.basename(str(tmp_path)),
                         "Boston_Bruins_career.hm"))
    assert _resolve_save_id(sm, str(tmp_path / "Boston_Bruins_career.hm"))
    assert _resolve_save_id(sm, "fallback/fallback_continue_1.hm")
    # escapes and missing files still refused
    assert _resolve_save_id(sm, "../outside.hm") is None
    assert _resolve_save_id(sm, "nope.hm") is None
    assert _resolve_save_id(sm, "") is None
    assert _resolve_save_id(None, "Boston_Bruins_career.hm") is None


def test_discover_saves_declutters_fallback(tmp_path):
    from native_ui.screens.save import discover_saves
    def row(name, cat="General"):
        return {"filename": name, "filepath": str(tmp_path / cat / name)
                if cat != "General" else str(tmp_path / name),
                "category": cat, "modified": "2026-12-26", "size": 100}
    files = [row("fallback_continue_3.hm", "fallback"),
             row("Boston_Bruins_career.hm"),
             row("fallback_continue_2.hm", "fallback"),
             row("QuickSave_Slot_1.hm", "QuickSaves"),
             row("fallback_continue_1.hm", "fallback")]
    rows, base, err = discover_saves(_FakeSM(tmp_path, files))
    assert err == "" and base == str(tmp_path)
    names = [r["filename"] for r in rows]
    assert "Boston_Bruins_career.hm" in names
    assert sum(n.startswith("fallback_") for n in names) == 1
    assert not any("QuickSave" in n for n in names)
    cont = [r for r in rows if r["filename"].startswith("fallback_")][0]
    assert cont["label"].startswith("Continue snapshot")
    assert cont["id"].endswith("fallback_continue_3.hm")


def test_save_directory_anchored_to_app_folder():
    from save_load_system import GameSaveManager
    sm = GameSaveManager.__new__(GameSaveManager)
    # __init__ needs a game manager; check the anchored default by
    # constructing with a stub (it only stores it + mkdirs saves).
    class _GM:
        pass
    sm = GameSaveManager(_GM())
    assert os.path.isabs(sm.save_directory)
    assert sm.save_directory.endswith(os.sep + "saves")


def test_batch_number_assignment_matches_rescan():
    import copy
    import immortality as im

    class P:
        def __init__(s, n, pref, sec, pos="C", cg=0, ovr=70):
            s.jersey_number = n
            s.preferred_number = pref
            s.second_number = sec
            s.primary_position = pos
            s.position = pos
            s.career_games = cg
            s.overall = ovr
            s.jersey_number_since = None

        def overall_rating(s):    # what a real player has
            return s.overall

    class T:
        pass

    for trial in range(40):
        rng = random.Random(trial)
        a = T()
        a.team_name = "Boston Bruins"
        a.retired_numbers = [{"number": 4}, {"number": 7}]
        a.roster = [P(rng.choice([0, 1, 4, 9, 13, 30, 88]),
                      rng.randint(0, 99), rng.randint(0, 99),
                      rng.choice(["C", "G", "D"]),
                      rng.randint(0, 1000), rng.randint(50, 95))
                    for _ in range(28)]
        a.ahl_roster = [P(rng.choice([0, 9, 13, 31]), 0, 0)
                        for _ in range(12)]
        b = copy.deepcopy(a)
        for p in sorted(a.roster,
                        key=lambda p: (p.career_games, p.overall),
                        reverse=True):
            im.assign_arrival_number(a, p, 2026)
        im.initial_number_assignment(b, 2026)
        assert [p.jersey_number for p in a.roster] == \
               [p.jersey_number for p in b.roster]


def test_single_nav_system_labels():
    """Topbar sections == dropdown menu names; no menu-bar row."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from native_ui.main_window import MainWindow
    win = MainWindow(game=None)
    try:
        assert not win.menuBar().isVisible()
        sections = list(win.topbar._nav_buttons.keys())
        assert sections == ["CLUB", "FRONT OFFICE", "LEAGUE",
                            "TRANSACTIONS", "FINANCES", "SYSTEMS"]
        for name in sections:
            assert win._nav_menus[name].title() == name
            assert win.topbar._nav_buttons[name].menu() is \
                win._nav_menus[name]
        assert win.topbar.game_btn.menu() is win._nav_menus["GAME"]
        # every menu action label unique within its menu
        for menu in win._nav_menus.values():
            labels = [a.text() for a in menu.actions() if a.text()]
            assert len(labels) == len(set(labels)), labels
    finally:
        win.close()
