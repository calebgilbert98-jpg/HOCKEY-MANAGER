import os,sys
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from tests.test_hub_lane_b import _app,_game,_hub

def test_bare_bones_default_and_persist_rearrange(tmp_path,monkeypatch):
    from PySide6.QtCore import QSettings
    from native_ui.main_window import HubPage,HUB_DEFAULT_VISIBLE
    _app(); QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(tmp_path))
    st=QSettings("Puck Dynasty","Hub"); st.clear(); st.sync()
    vis,order=HubPage._load_widget_prefs()
    assert {g:set(v) for g,v in HUB_DEFAULT_VISIBLE.items()}==vis
    hub,_=_hub(_game()); hub._hub_visible={g:set(v) for g,v in vis.items()}
    hub._hub_order=order; hub._has_career=True
    # add Lines, remove Stats, move Lines first
    hub._hub_visible["tiles"].add("lines"); hub._hub_visible["tiles"].discard("stats")
    hub._hub_order["tiles"].remove("lines"); hub._hub_order["tiles"].insert(0,"lines")
    hub._apply_widget_prefs()
    assert hub._nav_tiles["lines"].isVisible() or not hub.isVisible()
    assert hub._tile_grid.itemAtPosition(0,0).widget() is hub._nav_tiles["lines"]
    assert hub._nav_tiles["stats"].isHidden()
    vis2,order2=HubPage._load_widget_prefs()
    assert "lines" in vis2["tiles"] and "stats" not in vis2["tiles"]
    assert order2["tiles"][0]=="lines"
    st.clear(); st.sync()

def test_customize_home_screen_dialog(tmp_path,monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QLabel,QPushButton
    _app(); QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(tmp_path))
    st=QSettings("Puck Dynasty","Hub"); st.clear(); st.sync()
    hub,_=_hub(_game()); hub._has_career=True
    from native_ui.main_window import HUB_DEFAULT_VISIBLE
    hub._hub_visible={g:set(v) for g,v in HUB_DEFAULT_VISIBLE.items()}
    assert "Customize Home Screen" in hub.customize_btn.text()
    dlg=hub._build_customize_dialog()
    assert dlg.windowTitle()=="Customize Home Screen"
    texts=[l.text() for l in dlg.findChildren(QLabel)]
    assert "Customize Home Screen" in texts
    assert "ON YOUR HOME SCREEN" in texts
    assert set(dlg._cat_btns)=={"tiles","strip","panels"}
    # cards for navigation category with Add/Added toggles
    assert ("tiles","roster") in dlg._toggles
    assert dlg._toggles[("tiles","roster")].text()=="\u2713 Added"
    assert dlg._toggles[("tiles","lines")].text()=="+ Add"
    # toggling a card adds widget live + side list
    dlg._toggles[("tiles","lines")].setChecked(True)
    assert "lines" in hub._hub_visible["tiles"]
    side=[dlg._order_lists["tiles"].item(i).text() for i in range(dlg._order_lists["tiles"].count())]
    assert "Lines" in side
    # category switch rebuilds cards
    dlg._cat_btns["panels"].click()
    assert ("panels","next") in dlg._toggles
    btns=[b.text() for b in dlg.findChildren(QPushButton)]
    for want in ("Bare bones","Essentials","Show all","Done"):
        assert want in btns
    st.clear(); st.sync()
