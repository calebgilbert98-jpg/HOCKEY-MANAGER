"""Polish lane 4: WATCH goalie tokens / empty-net pill.

Display-only.  Pure helpers live in visualizer_qt (Qt-free); the
spatial snapshot never emits goalie_pulled_* and feed() drops them,
so EN is derived in the render layer from membership + id_meta.
Zero sim outcome change: no sim file is touched (asserted by the
lane patch, not here).
"""
import os

import pytest

from native_ui.widgets.visualizer_qt import (
    bob_amplitude, derive_net_empty, separation_distance,
    strength_pill_text, token_radius)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _meta(home_skaters=5, away_skaters=5, home_goalie=True,
          away_goalie=True):
    meta, home, away, pos = {}, [], [], {}
    for i in range(home_skaters):
        pid = f"h{i}"
        meta[pid] = {"team": 0, "goalie": False, "name": f"Home {i}",
                     "jersey": str(10 + i)}
        home.append(pid)
        pos[pid] = (50.0 + i * 8, 30.0)
    for i in range(away_skaters):
        pid = f"a{i}"
        meta[pid] = {"team": 1, "goalie": False, "name": f"Away {i}",
                     "jersey": str(20 + i)}
        away.append(pid)
        pos[pid] = (130.0 + i * 8, 55.0)
    if home_goalie:
        meta["hg"] = {"team": 0, "goalie": True, "name": "Home Goalie",
                      "jersey": "31"}
        home.append("hg")
        pos["hg"] = (13.0, 42.5)
    if away_goalie:
        meta["ag"] = {"team": 1, "goalie": True, "name": "Away Goalie",
                      "jersey": "30"}
        away.append("ag")
        pos["ag"] = (187.0, 42.5)
    return meta, home, away, pos


# -- derived net-empty ------------------------------------------------

def test_en_not_pulled_5v5():
    meta, home, away, pos = _meta()
    assert derive_net_empty(pos, home, away, meta) == (False, False)


def test_en_home_pulled_6v5():
    meta, home, away, pos = _meta(home_skaters=6, home_goalie=False)
    assert derive_net_empty(pos, home, away, meta) == (True, False)


def test_en_away_pulled_and_both_pulled():
    meta, home, away, pos = _meta(away_skaters=6, away_goalie=False)
    assert derive_net_empty(pos, home, away, meta) == (False, True)
    meta, home, away, pos = _meta(home_skaters=6, away_skaters=6,
                                  home_goalie=False, away_goalie=False)
    assert derive_net_empty(pos, home, away, meta) == (True, True)


def test_en_meta_missing_never_guesses():
    meta, home, away, pos = _meta(home_skaters=6, home_goalie=False)
    assert derive_net_empty(pos, home, away, {}) == (False, False)
    del meta["h5"]                      # one unknown token on ice
    assert derive_net_empty(pos, home, away, meta) == (False, False)


def test_en_partial_membership_and_goalie_in_positions():
    meta, home, away, pos = _meta(home_skaters=3, home_goalie=False)
    assert derive_net_empty(pos, home, away, meta) == (False, False)
    # goalie token in positions but missing from on-ice list: occupied
    meta, home, away, pos = _meta(home_skaters=6)
    home.remove("hg")
    assert derive_net_empty(pos, home, away, meta) == (False, False)


def test_en_positions_only_no_on_ice_lists():
    meta, home, away, pos = _meta(home_skaters=6, home_goalie=False)
    assert derive_net_empty(pos, [], [], meta) == (True, False)


# -- pill precedence ---------------------------------------------------

def test_pill_en_beats_pp_at_6v5():
    assert strength_pill_text(6, 5, "HOM", "AWY",
                              en_home=True) == "EN HOM net empty · 6v5"
    assert strength_pill_text(5, 6, "HOM", "AWY",
                              en_away=True) == "EN AWY net empty · 6v5"
    assert strength_pill_text(6, 4, "HOM", "AWY",
                              en_home=True) == "EN HOM net empty · 6v4"
    assert strength_pill_text(6, 6, "HOM", "AWY", en_home=True,
                              en_away=True) == \
        "EN HOM+AWY nets empty · 6v6"


def test_pill_pp_and_even_unchanged():
    assert strength_pill_text(5, 5, "HOM", "AWY") == ""
    assert strength_pill_text(5, 4, "HOM", "AWY") == "PP HOM 5v4"
    assert strength_pill_text(4, 5, "HOM", "AWY") == "PP AWY 5v4"
    assert strength_pill_text(4, 4, "HOM", "AWY") == "4v4"
    assert strength_pill_text(0, 0, "HOM", "AWY") == ""


# -- radii / separation / bob -----------------------------------------

def test_token_radius_and_separation_radii_aware():
    assert token_radius(True) == 3.1
    assert token_radius(False) == 2.45
    assert separation_distance(3.1, 2.45) == pytest.approx(5.9)
    assert separation_distance(2.45, 2.45) == pytest.approx(5.25)
    assert separation_distance(3.1, 3.1) == pytest.approx(6.55)
    assert separation_distance(2.45, 2.45, corner=True) == 5.7
    assert separation_distance(3.1, 2.45, corner=True) == \
        pytest.approx(5.9)


def test_bob_skips_goalies():
    assert bob_amplitude(True, 20.0) == 0.0
    assert bob_amplitude(False, 20.0) == pytest.approx(0.4)
    assert bob_amplitude(False, 100.0) == 0.55
    src = open(os.path.join(ROOT, "native_ui/screens/watch.py")).read()
    assert 'not getattr(\n                                    item, "_goalie", False)' in src \
        or '"_goalie", False)' in src.split("_interp_tick")[1] \
        .split("_readability_pass")[0]


# -- headless Qt: tokens / pill / panel --------------------------------

def _screen():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication, QGraphicsScene
    from PySide6.QtGui import QColor
    QApplication.instance() or QApplication([])
    from native_ui.screens import watch as W
    scr = W.WatchScreen.__new__(W.WatchScreen)
    scr._dots, scr._targets = {}, {}
    scr._scene = QGraphicsScene()
    scr._carrier_ring = None
    scr._puck_item = None
    scr._fx_on = False
    scr._label_mode = "numbers"
    scr._strength = ""
    scr._carrier_pid = None
    scr._ring_pid = None
    scr._puck_mode = "carrier"
    scr._token_colors = (QColor("#0038a8"), QColor("#ce1148"))
    scr._skate = {}
    return W, scr


def _snap(meta, home, away, pos):
    return {"positions": dict(pos), "on_ice_home": list(home),
            "on_ice_away": list(away), "puck": (100.0, 42.5),
            "puck_mode": "loose", "possession_player": None}


def _set_meta(W, meta):
    with W._watch_lock:
        W._watch["id_meta"] = meta
        W._watch["home_abbr"], W._watch["away_abbr"] = "HOM", "AWY"


def test_qt_goalie_token_ring_badge_z_tooltip_and_label_modes():
    W, scr = _screen()
    meta, home, away, pos = _meta()
    _set_meta(W, meta)
    scr._render_skate(_snap(meta, home, away, pos))
    hg, ag, hs = scr._dots["hg"], scr._dots["ag"], scr._dots["h0"]
    assert hg._radius == 3.1 and hs._radius == 2.45
    assert hg.zValue() == 3 and ag.zValue() == 3 and hs.zValue() == 2
    assert hg._goalie_ring.isVisible() and hg._goalie_badge.isVisible()
    assert ag._goalie_ring.isVisible() and ag._goalie_badge.isVisible()
    assert not hs._goalie_ring.isVisible()
    assert not hs._goalie_badge.isVisible()
    # away goalie keeps the team-colour ring (not black overwrite)
    assert ag.pen().color().name() == "#ce1148"
    assert ag._goalie_ring.pen().color().name() == "#ce1148"
    # home goalie inner ring contrasts with the team fill
    assert hg._goalie_ring.pen().color().name() == "#ffffff"
    assert hg.toolTip() == "Home Goalie · HOM · G"
    assert hs.toolTip() == "Home 0 · HOM"
    assert scr._strength == "" and scr._net_empty == (False, False)
    # G badge survives names/off label modes; number label hides off
    for mode in ("names", "off", "numbers"):
        scr._label_mode = mode
        for item in scr._dots.values():
            scr._apply_label(item)
        assert hg._goalie_badge.isVisible()
        assert hg._label.isVisible() == (mode != "off")


def test_qt_en_pill_and_panel_row_6v5():
    W, scr = _screen()
    meta, home, away, pos = _meta(home_skaters=6, home_goalie=False)
    _set_meta(W, meta)
    snap = _snap(meta, home, away, pos)
    scr._render_skate(snap)
    assert scr._strength == "EN HOM net empty · 6v5"
    assert scr._net_empty == (True, False)
    scr._skate = snap
    rows_home = scr._on_ice_rows(0)
    rows_away = scr._on_ice_rows(1)
    assert "EN" in rows_home and "net empty" in rows_home
    assert "net empty" not in rows_away
    assert "&nbsp;G&nbsp;" in rows_away


def test_qt_token_resize_on_goalie_style_flip():
    W, scr = _screen()
    meta, home, away, pos = _meta()
    # token created before meta arrives: skater-sized, no identity
    _set_meta(W, {})
    scr._render_skate(_snap(meta, home, away, pos))
    hg = scr._dots["hg"]
    assert hg._radius == 2.45 and hg.zValue() == 2
    # meta arrives: style flip must resize, re-z, badge, tooltip
    _set_meta(W, meta)
    scr._render_skate(_snap(meta, home, away, pos))
    assert hg._radius == 3.1
    assert hg.rect().width() == pytest.approx(6.2)
    assert hg.zValue() == 3
    assert hg._goalie_badge.isVisible()
    assert hg.toolTip() == "Home Goalie · HOM · G"
    assert hg._label.toPlainText() == "31"


def test_qt_readability_goalie_separation_and_crease_clamp():
    W, scr = _screen()
    meta, home, away, pos = _meta()
    _set_meta(W, meta)
    # crease pile: skater stacked on the home goalie
    pos["h0"] = (13.5, 42.5)
    pos["hg"] = (10.0, 42.5)          # inside the net box
    scr._render_skate(_snap(meta, home, away, pos))
    for pid, xy in pos.items():
        scr._dots[pid].setPos(*xy)
    scr._carrier_pid = None
    scr._puck_item = None
    scr._readability_pass()
    hg, h0 = scr._dots["hg"].pos(), scr._dots["h0"].pos()
    dist = ((hg.x() - h0.x()) ** 2 + (hg.y() - h0.y()) ** 2) ** 0.5
    assert dist >= 5.9 - 0.05, dist
    assert hg.x() >= 12.2 - 0.01      # clamped out of the net
