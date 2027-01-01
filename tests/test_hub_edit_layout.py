import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from tests.test_hub_lane_b import _game, _hub

def test_edit_move_resize_persist_reset(tmp_path):
    # The hub's layout store, in this test's own folder.
    from PySide6.QtCore import QSettings
    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope,
                      str(tmp_path))
    hub, _ = _hub(_game())
    hub._hub_reset_layout()
    hub._set_hub_edit(True)
    assert hub._hub_edit and hub.edit_layout_btn.text().endswith("Done Editing")
    assert hub._hub_move_widget("tiles", "stats", "roster")
    assert hub._hub_order["tiles"][0] == "stats"
    assert hub._hub_resize_widget("panels", "next", 2) == 2
    assert hub._hub_resize_widget("tiles", "roster", 3) == 3
    assert hub._load_widget_sizes()["panels"]["next"] == 2
    hub._hub_reset_layout()
    assert hub._hub_order["tiles"][0] == "roster"
    assert hub._hub_size("panels", "next") == 1
    hub._set_hub_edit(False)
