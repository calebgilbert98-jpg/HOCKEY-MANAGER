"""Lane A truth pass 2026-12-29: POT one source, fog, nav/HOME,
lines D-side/TOI/chemistry/goalies tab, honest save progress."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace as NS


def _app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


def _mins(t):
    m, s = t.split(":")
    return int(m) + int(s) / 60


def test_toi_sums_60_partners_equal():
    from native_ui.screens.fog_display import _PROJ_TOI
    for col in (("LW1", "LW2", "LW3", "LW4"), ("C1", "C2", "C3", "C4"),
                ("RW1", "RW2", "RW3", "RW4"), ("D1", "D3", "D5"),
                ("D2", "D4", "D6")):
        assert sum(_mins(_PROJ_TOI[s]) for s in col) == 60, col
    for a, b in (("D1", "D2"), ("D3", "D4"), ("D5", "D6"),
                 ("LW1", "RW1"), ("LW4", "C4")):
        assert _PROJ_TOI[a] == _PROJ_TOI[b]


def test_chemistry_word_matches_engine_hook():
    from native_ui.screens.fog_display import CHEM_BANDS, chemistry_word
    import line_chemistry as lc
    for score in range(0, 101):
        hook, _tags, _why = lc._story_for(score / 100, "ev", None, {})
        band = next(b for b in CHEM_BANDS if score >= b[0])
        assert band[2] == hook, score
        assert chemistry_word(score) == band[1]


def test_leadership_word_bands():
    from native_ui.screens.fog_display import leadership_word
    assert [leadership_word(v) for v in (92, 80, 70, 55, 30)] == \
        ["Elite", "Strong", "Solid", "Average", "Quiet"]


def test_d_side_not_natural():
    from native_ui.screens.lines import _slot_pos, position_fit
    assert (_slot_pos("D1"), _slot_pos("D2"), _slot_pos("PP1_D2"),
            _slot_pos("PK2_D1")) == ("LD", "RD", "RD", "LD")
    ld = NS(primary_position="LD", position="LD")
    rd = NS(primary_position="RD", position="RD")
    assert position_fit(ld, "D1") == "green"
    assert position_fit(ld, "D2") == "yellow"   # off-side: playable
    assert position_fit(rd, "PP1_D1") == "yellow"
    assert position_fit(rd, "D2") == "green"


def test_goalies_distinct_tab():
    _app()
    from native_ui.screens.lines import (LineEditorTab, LinesScreen,
                                         build_auto_lineup)
    assert "G1" not in dict(LineEditorTab.SLOTS["line1"])
    assert dict(LineEditorTab.SLOTS["goalies"]) == \
        {"G1": "Starter", "G2": "Backup"}
    assert ("goalies", "GOALIES") in LinesScreen.TAB_ORDER
    assert LinesScreen.SITUATION_GROUPS["goalies"] == ("goalies",)
    roster = [NS(id=i, full_name=f"P{i}", primary_position=p,
                 position=p, overall_rating=lambda o=90 - i: float(o),
                 is_injured=False, ir_status="None")
              for i, p in enumerate(
                  ["LW", "C", "RW"] * 4 + ["LD", "RD"] * 3 + ["G", "G"])]
    m = build_auto_lineup(roster)
    assert m["G1"].primary_position == "G"
    assert m["G2"].primary_position == "G" and m["G1"] is not m["G2"]
    # sim translation unchanged: flat G1/G2 keys
    sim = LinesScreen._to_sim_format(m)
    assert sim["G1"] is m["G1"] and sim["G2"] is m["G2"]


def test_pot_passes_user_team_on_own_screens():
    # No pot_band(p)/pot_text(p) without a team on any screen, whatever
    # the player's variable is called.
    import ast
    import pathlib
    root = pathlib.Path(__file__).parent.parent / "native_ui"
    bad = []
    for f in list((root / "screens").glob("*.py")) + \
            list((root / "widgets").glob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(
                    node.func, "attr", getattr(node.func, "id", "")) in (
                    "pot_band", "pot_text") \
                    and len(node.args) + len(node.keywords) < 2:
                bad.append(f"{f.name}:{node.lineno}")
    assert not bad, bad


def test_draft_prospect_fog_fields():
    _app()
    from native_ui.screens.draft import available_prospects
    prosp = NS(id=1, full_name="Kid", primary_position="C", position="C",
               age=18, potential_grade="B", overall_rating=lambda: 61.0)
    team = NS(team_name="Boston Bruins", roster=[])
    game = NS(user_team=team,
              game_manager=NS(user_team=team,
                              league=NS(draft_prospects=[prosp])))
    rows = available_prospects(game)
    assert rows and "–" in rows[0]["ovr_text"]      # range, not exact
    assert "–" in rows[0]["pot_text"]               # band, not grade only


def test_home_hidden_until_career_and_single_nav_highlight():
    _app()
    from native_ui.main_window import TopBar
    bar = TopBar(NS(show_section=lambda n: None, go_home=lambda: None,
                    go_back=lambda: None, go_forward=lambda: None,
                    show_inbox=lambda: None,
                    show_screen=lambda n: None,
                    show_shortcuts_dialog=lambda: None))
    bar.show()
    assert bar.home_btn.isHidden()                  # pre-career
    bar.refresh_gating(True)
    assert bar.home_btn.isVisible()
    bar.set_loading(True)
    assert bar.home_btn.isHidden()                  # incl. loading
    bar.set_loading(False)
    assert bar.home_btn.isVisible()
    bar.set_main_menu_mode(True)                    # career + menu
    assert bar.home_btn.isVisible()
    bar.set_main_menu_mode(False)
    # exactly one highlight across sections + HOME/INBOX/SAVE
    def checked():
        return [b.text() for b in list(bar._nav_buttons.values()) +
                [bar.home_btn, bar.inbox_btn, bar.save_btn]
                if b.isChecked()]
    bar.set_active("CLUB", screen="roster")
    assert checked() == ["CLUB"]
    bar.save_btn.setFocus()
    bar.set_active(None, screen="hub")
    assert checked() == ["HOME"]
    assert not bar.save_btn.hasFocus()              # stale focus gone
    bar.set_active(None, screen="save")
    assert checked() == ["SAVE"]
    bar.set_active(None, screen="settings")
    assert checked() == []
    bar.close()


def test_save_progress_indeterminate_not_94():
    _app()
    from native_ui.screens.setup import (CareerProgressOverlay,
                                         _save_off_ui_thread)
    ov = CareerProgressOverlay()
    ov.start(show_cancel=False)
    ov.set_progress(None, "Saving your career", "writing")
    assert ov._bar.maximum() == 0                   # indeterminate
    assert "94" not in ov._bar.format()
    ov.stop()
    seen = {}
    sm = NS(save_game=lambda fn: seen.setdefault("fn", fn) or True)
    assert _save_off_ui_thread(sm, "x_career.hm") is True
    assert seen["fn"] == "x_career.hm"
    def boom(fn):
        raise RuntimeError("disk")
    try:
        _save_off_ui_thread(NS(save_game=boom), "x.hm")
        raise AssertionError("should re-raise")
    except RuntimeError:
        pass
