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
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from native_ui.app_icon import apply_app_identity, icon_path
    assert icon_path()
    apply_app_identity(app)
    assert app.applicationName() == "Puck Dynasty"
    assert not app.windowIcon().isNull()

def test_windows_reloads_a_new_icon_once(monkeypatch, tmp_path):
    import ctypes
    from types import SimpleNamespace as NS

    import user_paths
    from native_ui import app_icon
    asked = []
    monkeypatch.setattr(app_icon.sys, "platform", "win32")
    monkeypatch.setattr(user_paths, "user_data_dir", lambda: str(tmp_path))
    monkeypatch.setattr(ctypes, "windll", NS(shell32=NS(
        SHChangeNotify=lambda *a: asked.append(a))), raising=False)
    assert app_icon.reload_windows_icon() is True
    assert app_icon.reload_windows_icon() is False
    assert len(asked) == 1
    monkeypatch.setattr(app_icon, "ICON_ART", "next")
    assert app_icon.reload_windows_icon() is True


def test_the_icon_has_no_background():
    from PIL import Image
    with Image.open(os.path.join(ROOT, "puck_dynasty_icon.ico")) as im:
        im = im.convert("RGBA")
        assert all(im.getpixel(c)[3] == 0 for c in (
            (0, 0), (im.width - 1, 0), (im.width - 1, im.height - 1)))

if __name__ == "__main__":
    test_icon_asset_multisize(); test_packaging_wiring()
    test_runtime_identity(); print("PASS app identity")
