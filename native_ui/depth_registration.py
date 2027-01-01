"""Beta7 depth screens registration (lane 3).

Single hook for MainWindow: register_depth_screens(self) after
_register_all_screens(). Registers the four new screens, their topbar
sections, and menu entries on the existing League / Game menus —
no existing screen files edited.
"""
from PySide6.QtGui import QAction

# screen name -> (class path, menu, label, section)
_DEPTH = [
    ("almanac", "native_ui.screens.almanac", "AlmanacScreen",
     "LEAGUE", "Almanac", "LEAGUE"),
    ("world_leagues", "native_ui.screens.world_leagues",
     "WorldLeaguesScreen", "LEAGUE", "World Leagues", "LEAGUE"),
    ("looks", "native_ui.screens.looks", "LooksScreen", "GAME", "Themes",
     None),
    ("onboarding", "native_ui.screens.onboarding", "OnboardingScreen",
     "GAME", "Getting Started", None),
    ("csv_import", "native_ui.screens.player_editor",
     "PlayerEditorScreen", "GAME", "CSV Roster Import", None),
    ("async_mp", "native_ui.screens.async_mp", "AsyncMpScreen",
     "LEAGUE", "Async League (Multiplayer)", "LEAGUE"),
]


def register_depth_screens(main_window):
    # Beta9 perf: register (module, class) lazily -- importing these
    # four screen modules at startup cost ~80ms for screens most
    # sessions never open. MainWindow imports on first navigation.
    # Beta11 lane J: one nav system -- menus hang off the topbar
    # split buttons (main_window._nav_menus), no menu-bar row.
    menus = getattr(main_window, "_nav_menus", {}) or {}
    for name, module, cls_name, menu_label, label, section in _DEPTH:
        main_window.register_screen(name, (module, cls_name))
        if section:
            main_window._SCREEN_SECTION[name] = section
        menu = menus.get(menu_label)
        if menu is not None:
            act = QAction(label, main_window)
            act.setToolTip(f"Open {label.replace('&&', '&')}.")
            act.setData(name)
            act.triggered.connect(
                lambda _c=False, n=name: main_window.show_screen(n))
            menu.addAction(act)
            # Menu gating (greyed with reason pre-career) tracks these,
            # except Getting Started: it is the pre-career guide itself.
            if name not in ("onboarding", "looks") and hasattr(main_window,
                                                 "_menu_actions"):
                main_window._menu_actions.append(act)
    return [name for name, *_ in _DEPTH]
