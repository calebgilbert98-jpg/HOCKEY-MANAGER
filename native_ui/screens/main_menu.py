"""True landing / main menu: New, Load, Settings, Multiplayer."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton

from .base import BaseScreen
from native_ui.theme import style_text


class MainMenuScreen(BaseScreen):
    title = "Main Menu"

    def _build_body(self):
        hero = QLabel("PUCK DYNASTY")
        style_text(hero, None, 32, "bold")
        hero.setAlignment(Qt.AlignCenter)
        self._layout.addWidget(hero)
        sub = QLabel("Hockey Manager")
        style_text(sub, "muted", 14)
        sub.setAlignment(Qt.AlignCenter)
        self._layout.addWidget(sub)
        self._layout.addSpacing(24)
        self._buttons = {}
        for label, screen in [
                ("Continue", "hub"),
                ("New Game", "setup"),
                ("Load Game", "save"),
                ("Settings", "settings"),
                ("Multiplayer", "multiplayer")]:
            btn = QPushButton(label)
            btn.setObjectName("primary-btn" if label in
                              ("Continue", "New Game") else "nav-btn")
            btn.setMinimumHeight(44)
            btn.setMinimumWidth(320)
            btn.clicked.connect(
                lambda _c=False, s=screen:
                self.main_window.show_screen(s))
            self._layout.addWidget(btn, 0, Qt.AlignCenter)
            self._buttons[label] = btn
        self._layout.addStretch()
        self.refresh()

    def refresh(self):
        has_career = bool(getattr(self.game, "user_team", None))
        if "Continue" in self._buttons:
            self._buttons["Continue"].setVisible(has_career)
