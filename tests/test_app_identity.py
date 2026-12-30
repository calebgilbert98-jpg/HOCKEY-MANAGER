"""Puck Dynasty name + logo icon wired everywhere."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def test_icon_asset_multisize():
    from PIL import Image
    im = Image.open(os.path.join(ROOT, "puck_dynasty_icon.ico"))
    sizes = {s[0] for s in im.info["sizes"]}
    assert {16, 32, 48, 256} <= sizes, sizes
    assert os.path.isfile(os.path.join(ROOT, "PUCK DYNASTY LOGO.png"))

def test_packaging_wiring():
    iss = open(os.path.join(ROOT, "packaging/installer.iss")).read()
    for needle in ('AppName "Puck Dynasty"', "SetupIconFile",
                   "UninstallDisplayName", "UninstallDisplayIcon",
                   "IconFilename", "Puck-Dynasty-Setup"):
        assert needle in iss, needle
    spec = open(os.path.join(ROOT, "puck_dynasty_native.spec")).read()
    assert "icon='puck_dynasty_icon.ico'" in spec
    assert "version='packaging/version_info.txt'" in spec
    assert "PUCK DYNASTY LOGO.png" in spec

def test_runtime_identity():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    sys.path.insert(0, os.path.expanduser(
        "~/workspace/puck-struct10-scratch/pylibs"))
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from native_ui.app_icon import apply_app_identity, icon_path
    assert icon_path()
    apply_app_identity(app)
    assert app.applicationName() == "Puck Dynasty"
    assert not app.windowIcon().isNull()

if __name__ == "__main__":
    test_icon_asset_multisize(); test_packaging_wiring()
    test_runtime_identity(); print("PASS app identity")
