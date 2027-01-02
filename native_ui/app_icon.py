"""Puck Dynasty app identity: name + logo icon everywhere.

Single source for the window/taskbar icon (Qt), so the exe, installer,
Start Menu/desktop shortcuts, uninstaller and in-app dialogs all show
the same logo. The .ico (multi-size 16..256, derived from
``PUCK DYNASTY LOGO.png``) is wired into PyInstaller
(puck_dynasty_native.spec ``icon=``) and Inno Setup
(packaging/installer.iss ``SetupIconFile``); this module covers the
runtime Qt side, which previously never set a window icon at all.
"""
import os
import sys

APP_NAME = "Puck Dynasty"

_ICON_NAMES = ("puck_dynasty_icon.ico", "PUCK DYNASTY LOGO.png",
               os.path.join("assets", "puck_dynasty_logo.png"))


def icon_path():
    """First existing logo file, dev tree or frozen bundle."""
    roots = []
    if getattr(sys, "frozen", False):
        roots.append(getattr(sys, "_MEIPASS", ""))
        roots.append(os.path.dirname(sys.executable))
    roots.append(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    roots.append(os.getcwd())
    for root in roots:
        if not root:
            continue
        for name in _ICON_NAMES:
            p = os.path.join(root, name)
            if os.path.isfile(p):
                return p
    return None


def logo_path():
    """Full-res logo PNG for splash/dialog art (ico is for icons)."""
    for name in ("PUCK DYNASTY LOGO.png",
                 os.path.join("assets", "puck_dynasty_logo.png")):
        for root in (getattr(sys, "_MEIPASS", ""),
                     os.path.dirname(os.path.dirname(
                         os.path.abspath(__file__))), os.getcwd()):
            if root and os.path.isfile(os.path.join(root, name)):
                return os.path.join(root, name)
    return icon_path()


def app_icon():
    """QIcon of the Puck Dynasty logo, or None if asset missing."""
    p = icon_path()
    if not p:
        return None
    try:
        from PySide6.QtGui import QIcon
        icon = QIcon(p)
        return icon if not icon.isNull() else None
    except Exception:
        return None


#: Change it with the icon file, so each computer reloads the icon once.
ICON_ART = "pd-transparent-1"


def reload_windows_icon():
    """Windows keeps its own copy of a program's icon, and an update puts
    the new one at the same path, so the old picture stays on the taskbar
    and shortcuts. Ask it to look again, once per new icon."""
    if sys.platform != "win32":
        return False
    import ctypes

    import user_paths
    seen = os.path.join(user_paths.user_data_dir(), "icon_seen.txt")
    try:
        with open(seen, encoding="utf-8") as f:
            if f.read().strip() == ICON_ART:
                return False
    except OSError:
        pass        # first run with this, or the note can't be read
    # SHCNE_ASSOCCHANGED, SHCNF_IDLIST: redraw every icon.
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    with open(seen, "w", encoding="utf-8") as f:
        f.write(ICON_ART)
    return True


def apply_app_identity(app):
    """Name + logo on the QApplication: every window/dialog/taskbar
    entry inherits it unless it sets its own icon."""
    try:
        app.setApplicationName(APP_NAME)
        app.setOrganizationName(APP_NAME)
        app.setApplicationDisplayName(APP_NAME)
        icon = app_icon()
        if icon is not None:
            app.setWindowIcon(icon)
        reload_windows_icon()
    except Exception:
        pass
    return app
