"""Keyboard shortcuts cheat-sheet dialog.

Ports main.py show_shortcuts_dialog. A simple reference dialog listing
every keyboard shortcut available in the native app.
"""
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QLabel, QPushButton, QVBoxLayout,
)
from PySide6.QtCore import Qt
from . import modal
from native_ui.theme import TOKENS, style_text

# Shortcut definitions: (key label, description)
SHORTCUT_ROWS = [
    ("Tab / Shift+Tab", "Move between controls (focus ring shows where)"),
    ("Space / Enter", "Press the focused button"),
    ("Space (nothing focused)", "Continue — advance to the next day"),
    ("Ctrl+S", "Quick save the game"),
    ("Esc", "Back one screen (closes this dialog first)"),
    ("Alt+Left / Backspace", "Back (previous screen, with context)"),
    ("Alt+Right", "Forward"),
    ("Mouse back/forward", "Back / forward"),
    ("Right-click a name", "Player/team actions menu (any table)"),
    ("Double-click a name", "Open player profile / team page"),
    ("?", "Show this cheat sheet"),
    ("C / N / L / S / M", "Main menu: Continue / New / Load / "
                           "Settings / Multiplayer"),
    ("1", "Hub"),
    ("2", "Roster"),
    ("3", "Lines"),
    ("4", "Team"),
    ("5", "Inbox"),
    ("6", "Standings"),
    ("7", "Stats"),
    ("8", "Trades"),
    ("9", "Schedule"),
]


class ShortcutsDialog(QDialog):
    """Modal cheat-sheet listing all keyboard shortcuts."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts")
        self.setMinimumWidth(460)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(8)

        title = QLabel("Keyboard Shortcuts")
        title.setObjectName("dialog-title")
        layout.addWidget(title)

        note = QLabel("Shortcuts stay quiet while you are typing in a text field.")
        note.setObjectName("dialog-note")
        style_text(note, "faint", None, None, italic=True)
        layout.addWidget(note)

        grid = QGridLayout()
        grid.setColumnStretch(1, 1)
        for i, (key, desc) in enumerate(SHORTCUT_ROWS):
            key_label = QLabel(key)
            key_label.setObjectName("shortcut-key")
            key_label.setAlignment(Qt.AlignCenter)
            key_label.setMinimumWidth(70)
            style_text(key_label, "accent", None, "bold", extra=f"background: {TOKENS['panel']}; padding: 6px 10px; border-radius: 4px;")
            grid.addWidget(key_label, i, 0)

            desc_label = QLabel(desc)
            desc_label.setObjectName("shortcut-desc")
            style_text(desc_label, "muted")
            grid.addWidget(desc_label, i, 1)

        layout.addLayout(grid)

        close_btn = QPushButton("Close")
        close_btn.setObjectName("primary-btn")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignCenter)


def show_shortcuts(parent=None):
    """Show the shortcuts cheat-sheet dialog."""
    dlg = ShortcutsDialog(parent)
    modal.exec_dialog(dlg)
