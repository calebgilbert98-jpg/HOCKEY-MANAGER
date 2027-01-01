# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Themes: every look is whole and readable, the app and single pages can
each have one, and switching really redraws what is on screen."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from native_ui import skin
from native_ui.hub_theme import contrast_ratio
from native_ui.theme import THEME_QSS, TOKENS


@pytest.fixture(autouse=True)
def _own_store(monkeypatch):
    kept = {}
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(skin, "_read", lambda k: dict(kept.get(k, {})))
    monkeypatch.setattr(skin, "_write", lambda k, v: kept.update({k: v}))
    before = {k: v for k, v in vars(skin._State).items()
              if not k.startswith("__")}
    skin._State.app = skin._State.pages = skin._State.page = None
    skin._State.painted, skin._State.club = False, None
    yield kept
    for k, v in before.items():
        setattr(skin._State, k, v)


def _look(**choices):
    return {**skin.THEMES["rink"][2], **choices}


@pytest.mark.parametrize("name", skin.THEMES)
def test_every_theme_is_whole_and_readable(name):
    _label, about, look = skin.THEMES[name]
    assert about and skin.clean(look) == look
    tones = skin.tones(look)
    for ground in ("bg", "panel", "panel_alt", "surface"):
        for ink in ("text", "text_strong", "muted"):
            assert contrast_ratio(tones[ink], tones[ground]) >= 4.5, (
                name, ink, ground)
        assert contrast_ratio(tones["faint"], tones[ground]) >= 3.0, (
            name, ground)
    for bg, fg in (("#166534", "#dcfce7"), ("#7f1d1d", "#fecaca"),
                   ("#e8b34b", "#1a1205")):
        bg, fg = skin.badge(bg, fg, look=look)
        assert contrast_ratio(bg, fg) >= 4.4, (name, bg, fg)


@pytest.mark.parametrize("accent", ("#001a33", "#ffffff", "#000000",
                                    "#fcb514"))
def test_any_club_colour_makes_a_visible_accent(accent):
    skin.set_club(accent)
    for palette in skin.PALETTES:
        tones = skin.tones(_look(palette=palette, accent="club"))
        assert contrast_ratio(tones["accent"], tones["panel"]) >= 3.0, palette


def test_navy_is_what_the_screens_are_written_in():
    look = skin.THEMES["navy"][2]
    drawn = skin.sheet("color: #e8edf5; background: #1d3f7d;", look)
    assert drawn == "color: #e8edf5; background: #1d3f7d;"


def test_options_change_what_they_say():
    css = ("font-size: 10px; border-radius: 6px; padding: 10px;"
           " font-weight: 900;")
    assert "font-size: 12.5px" in skin.sheet(css, _look(text="largest"))
    assert "border-radius: 0px" in skin.sheet(css, _look(corners="square"))
    assert "border-radius: 10px" in skin.sheet(css, _look(corners="round"))
    assert "padding: 7px" in skin.sheet(css, _look(spacing="tight"))
    assert "900" in skin.sheet(css, _look(lettering="heavy"))
    assert "900" not in skin.sheet(css, _look())
    assert "Georgia" in skin.sheet(THEME_QSS, _look(lettering="print"))


def test_white_text_on_a_button_stays_readable_in_a_light_theme():
    ice = skin.THEMES["ice"][2]
    block = skin.sheet(THEME_QSS, ice)
    block = block[block.index("QPushButton#primary-btn {"):]
    assert "color: #ffffff" in block[:block.index("}")]
    assert "#ffffff" not in skin.sheet("color: #ffffff;", ice)


def test_meanings_and_club_colours_keep_their_hue():
    skin.keep("#0a2342")
    ice = skin.THEMES["ice"][2]
    assert "#0a2342" in skin.sheet("background: #0a2342;", ice)
    green = skin.sheet("color: #22c55e;", ice).split("#")[1][:6]
    r, g, b = (int(green[i:i + 2], 16) for i in (0, 2, 4))
    assert g > r and g > b


def test_a_page_can_have_its_own_theme_and_give_it_back():
    skin.set_page("roster", skin.THEMES["retro"][2])
    skin.enter("roster")
    assert skin.active()["palette"] == "retro"
    with skin.app_look():
        assert skin.active()["palette"] == "rink"
    skin.enter("lines")
    assert skin.active()["palette"] == "rink"
    skin._State.app = None      # as after a restart
    assert skin.page_look("roster")["palette"] == "retro"
    skin.set_page("roster", None)
    assert skin.page_look("roster") is None


def test_saved_themes_and_a_damaged_store(_own_store):
    assert skin.save("  Barn  ", _look(accent="gold")) == "Barn"
    assert skin.saved()["Barn"]["accent"] == "gold"
    assert skin.save("   ", _look()) == ""
    skin.forget("Barn")
    assert skin.saved() == {}
    assert skin.clean({"palette": "gone", "text": 7}) == skin.clean(None)


def test_switching_redraws_widgets_that_already_exist():
    label = QLabel()
    label.setStyleSheet(f"color: {TOKENS['text']};")
    dark = label.styleSheet()
    skin.set_app(skin.THEMES["ice"][2])
    skin.redraw(label)
    assert label.styleSheet() != dark
    skin.set_app(skin.THEMES["rink"][2])
    skin.redraw(label)
    assert label.styleSheet() == dark


def test_rich_text_follows_the_theme():
    skin.set_app(skin.THEMES["ice"][2])
    made = QLabel("<span style='color:#e8edf5'>x</span>")
    set_later = QLabel()
    set_later.setText("<span style='color:#e8edf5'>x</span>")
    assert made.text() == set_later.text() and "#e8edf5" not in made.text()


def test_the_themes_page_picks_builds_and_saves():
    from native_ui.screens.looks import LooksScreen

    class Main:
        _SCREEN_LABELS = {"roster": "ROSTER"}
        _screen_classes = {"roster": None, "hub": None, "looks": None}
        _navigating = True

        def apply_look(self):
            page.refresh()

    page = LooksScreen(None, None)
    page.main_window = Main()
    page.refresh()
    cards = [page._cards.itemAt(i).widget()
             for i in range(page._cards.count())]
    assert len(cards) == len(skin.THEMES)
    cards[3].picked.emit()
    assert skin.theme_of(skin.app()) == "ice"
    page.edit("roster")
    page._chips["corners", "round"].click()
    assert skin.page_look("roster")["corners"] == "round"
    assert skin.app()["corners"] == "soft"
    page.name.setText("Mine")
    page._save()
    assert "Mine" in skin.saved() and not page.drop.isHidden()
    page.follow.click()
    assert skin.page_look("roster") is None
    assert all(isinstance(c, QPushButton) for c in page._chips.values())


def test_the_ticker_obeys_the_movement_choice():
    from native_ui.widgets.ticker import FRAME_MS, PAGE_MS, Ticker
    for motion, wait in (("normal", FRAME_MS), ("off", PAGE_MS)):
        skin.set_app(_look(motion=motion))
        ticker = Ticker("a final score " * 40)
        ticker.resize(200, 20)
        ticker.show()
        ticker._sync()
        assert ticker._timer.interval() == wait
        ticker._step()
        assert ticker._offset > 0 or motion == "normal"
        ticker.close()


def test_a_window_opened_from_a_page_wears_that_pages_theme():
    from PySide6.QtWidgets import QDialog
    skin.set_page("roster", skin.THEMES["ice"][2])
    skin.enter("roster")
    dialog = QDialog()
    dialog.setStyleSheet("QDialog { padding: 3px; }")
    skin.dress_dialog(dialog, THEME_QSS)
    assert skin.tones(skin.THEMES["ice"][2])["panel"] in dialog.styleSheet()
    assert "padding: 3px" in dialog.styleSheet()
    skin.enter("lines")
    skin.dress_dialog(dialog, THEME_QSS)
    assert dialog.styleSheet() == "QDialog { padding: 3px; }"


def test_home_widgets_keep_their_paint_place_and_size_in_any_theme(tmp_path):
    from PySide6.QtCore import QSettings
    from tests.test_hub_lane_b import _game, _hub
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope,
                      str(tmp_path))
    hub, _main = _hub(_game())
    hub._hub_reset_layout()
    hub._hub_move_widget("tiles", "stats", "roster")
    hub._hub_resize_widget("panels", "next", 2)
    hub._set_widget_paint("tiles", "roster", "body", "#b91c1c")
    for theme in ("ice", "retro", "navy"):
        skin.set_app(skin.THEMES[theme][2])
        hub._restyle_hub_widgets()
        drawn = hub._nav_tiles["roster"].styleSheet()
        assert "185,28,28" in drawn.replace(" ", ""), theme
        assert hub._hub_order["tiles"][0] == "stats"
        assert hub._hub_size("panels", "next") == 2
    hub._set_hub_edit(True)
    assert hub.edit_layout_btn.text().endswith("Done Editing")
    hub._set_hub_edit(False)
    hub._set_widget_paint("tiles", "roster", "body", None)
    hub._hub_reset_layout()


def test_themes_differ_in_more_than_colour():
    shapes = {(t[2]["menu"], t[2]["home"], t[2]["boxes"], t[2]["headings"],
               t[2]["tables"]) for t in skin.THEMES.values()}
    assert len(shapes) == len(skin.THEMES)
    # The house look stays as it was made.
    rink = skin.THEMES["rink"][2]
    assert (rink["menu"], rink["home"], rink["boxes"], rink["headings"],
            rink["tables"]) == ("left", "matchup", "filled", "plain", "quiet")


def test_every_home_layout_names_real_widgets():
    from native_ui.main_window import (HUB_LAYOUTS, HUB_WIDGET_GROUPS,
                                       _hub_arrangement)
    assert set(HUB_LAYOUTS) == {v for v, _l in skin.OPTIONS["home"][1]}
    for name, plan in HUB_LAYOUTS.items():
        for group, defs in HUB_WIDGET_GROUPS.items():
            keys = {k for k, _l in defs}
            assert set(plan[group]) <= keys, (name, group)
            assert sorted(_hub_arrangement(name)[1][group]) == sorted(keys)
        panels = {k for k, _l in HUB_WIDGET_GROUPS["panels"]}
        assert set(plan["spare"]) <= panels - set(plan["panels"]), name
        assert set(plan.get("wide", {})) <= set(plan["panels"]), name


def test_boxes_headings_and_tables_are_drawn_as_chosen():
    css = ("QFrame#panel { background: #0d1320; border: 1px solid #1e2a44; }"
           " QLabel#panel-title { color: #e8edf5; }"
           " QTableWidget { background-color: #0d1320; }")
    house = skin.sheet(css, _look())
    assert house == skin.sheet(css, skin.THEMES["rink"][2])
    bare = skin.sheet(css, _look(boxes="open"))
    assert "border: none" in bare and "background: transparent" in bare
    assert "border-bottom: 3px" in skin.sheet(css, _look(boxes="raised"))
    assert "border-left: 4px" in skin.sheet(css, _look(headings="marked"))
    assert "border-bottom: 2px" in skin.sheet(css, _look(headings="ruled"))
    assert "alternate-background" in skin.sheet(css, _look(tables="striped"))
    # A box painted by hand keeps its paint.
    painted = skin.sheet("#hub-panel { background: rgb(1,2,3); }",
                         _look(boxes="open"))
    assert "transparent" not in painted


def test_a_theme_kept_before_layouts_is_still_that_theme():
    new = ("menu", "home", "boxes", "headings", "tables")
    old = {k: v for k, v in skin.THEMES["broadcast"][2].items()
           if k not in new}
    assert skin.theme_of(old) == "broadcast"
    assert skin.clean(old)["menu"] == "top"
    mine = skin.clean({**old, "accent": "teal"})
    assert mine["menu"] == "left" and mine["accent"] == "teal"


def test_home_takes_the_themes_layout_until_it_is_arranged(tmp_path):
    from native_ui.main_window import HUB_LAYOUTS, HubPage
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QWidget
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope,
                      str(tmp_path))
    QSettings("Puck Dynasty", "Hub").clear()
    hub = HubPage(QWidget())
    for theme in ("broadcast", "programme", "film", "navy", "rink"):
        skin.set_app(skin.THEMES[theme][2])
        hub._follow_theme_layout()
        plan = HUB_LAYOUTS[skin.THEMES[theme][2]["home"]]
        assert hub._hub_visible["panels"] == set(plan["panels"]), theme
        assert not hub._hub_own
    hub._hub_move_widget("panels", "inbox", "next")
    assert hub._hub_own
    before = [dict(x) for x in hub._arranged()]
    skin.set_app(skin.THEMES["broadcast"][2])
    assert hub._follow_theme_layout() is False
    assert [dict(x) for x in hub._arranged()] == before
    # After a restart it is still the player's.
    again = HubPage(QWidget())
    assert again._hub_own and again._hub_order["panels"][0] == "inbox"
    # Reset hands Home back to the theme.
    again._hub_reset_layout()
    assert not again._hub_own
    assert again._hub_order["panels"][0] == "around_league"
