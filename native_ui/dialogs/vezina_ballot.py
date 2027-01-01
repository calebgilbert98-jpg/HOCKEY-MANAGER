# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Your Vezina ballot: three goalies, 5-3-1 points, one vote among the GMs."""
import threading

from PySide6.QtWidgets import (QApplication, QComboBox, QDialog,
                               QDialogButtonBox, QFormLayout, QLabel,
                               QVBoxLayout)

from native_ui.dialogs import modal


def _line(row):
    p = row.get("player")
    club = row.get("club") or getattr(p, "team_name", "")
    return (f"{getattr(p, 'full_name', '?')} ({club}) \u2014 "
            f"{row.get('wins', 0)} W, "
            f"{row.get('sv_pct', 0) or 0:.3f} SV%, "
            f"{row.get('gaa', 0) or 0:.2f} GAA, "
            f"{row.get('shutouts', 0)} SO")


class VezinaBallot(QDialog):
    def __init__(self, candidates, parent=None):
        super().__init__(parent)
        self._rows = list(candidates)[:8]
        self.setWindowTitle("Vezina Trophy: your ballot")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "The general managers vote for the best goalie. Rank three: "
            "5, 3 and 1 points."))
        form = QFormLayout()
        self._picks = []
        for place, label in enumerate(("First", "Second", "Third")):
            box = QComboBox()
            box.addItems([_line(r) for r in self._rows])
            box.setCurrentIndex(place)
            box.currentIndexChanged.connect(self._check)
            form.addRow(label, box)
            self._picks.append(box)
        layout.addLayout(form)
        self._note = QLabel("")
        layout.addWidget(self._note)
        self._buttons = QDialogButtonBox()
        self._send = self._buttons.addButton(
            "Send ballot", QDialogButtonBox.AcceptRole)
        self._buttons.addButton("Abstain", QDialogButtonBox.RejectRole)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        layout.addWidget(self._buttons)

    def _check(self, *_):
        clash = len({b.currentIndex() for b in self._picks}) < 3
        self._send.setEnabled(not clash)
        self._note.setText("Pick three different goalies." if clash else "")

    def picks(self):
        return [self._rows[b.currentIndex()].get("player")
                for b in self._picks]


def ask(candidates):
    """Ranked three, or None (abstained, nobody to ask, or a simulation
    running on a worker thread, which must not open a window)."""
    if (len(candidates or ()) < 3 or QApplication.instance() is None
            or threading.current_thread() is not threading.main_thread()):
        return None
    dialog = VezinaBallot(candidates, QApplication.activeWindow())
    if modal.exec_dialog(dialog, "Vezina ballot") != QDialog.Accepted:
        return None
    return dialog.picks()
