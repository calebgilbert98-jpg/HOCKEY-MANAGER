"""Your scouts as people: how good each man's eye is, where he is sent,
how often he has been right, and the best he has found for you."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
    QWidget,
)

from native_ui.theme import style_text
from .base import avatar_icon, clear_layout, left_click
from .history_book import bar, man_row


def finds_of(team, scout_id, by_id, limit=2):
    """[(player, grade)] his best filed reads, best first."""
    from grade_ladder import grade_rank
    from scout_synthesis import ensure_synthesis
    rows = []
    for pid, opinions in ensure_synthesis(team)["opinions"].items():
        man = by_id.get(str(pid))
        for o in opinions:
            if man is not None and str(o.get("scout_id")) == scout_id:
                rows.append((man, o["grade"], o.get("viewings", 0)))
    rows.sort(key=lambda r: (-(grade_rank(r[1]) or 0), -r[2]))
    return [(p, g) for p, g, _v in rows[:limit]], len(rows)


def record_words(row):
    """His track record in words. ``row`` is from reliability_rows."""
    if not row or not row["graded"]:
        waiting = (row or {}).get("pending", 0)
        return (f"{waiting} calls waiting to be proven" if waiting
                else "No calls on file yet")
    lean = row["bias"] or 0
    return (f"Within a grade {row['within1_pct']}% of the time, "
            f"{row['graded']} calls"
            + (", tends to rate high" if lean > 0.5 else
               ", tends to rate low" if lean < -0.5 else ""))


class ScoutCards(QWidget):
    def __init__(self, open_scout, open_player, assign, parent=None):
        super().__init__(parent)
        self._open_scout = open_scout
        self._open_player = open_player
        self._assign = assign
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(10)
        for c in range(3):
            self._grid.setColumnStretch(c, 1)

    def show_scouts(self, team, scouts, beat_of, role_of, by_id,
                    trips=()):
        from scout_synthesis import reliability_rows
        clear_layout(self._grid)
        records = {r["scout_id"]: r for r in reliability_rows(team)} \
            if team is not None else {}
        scouts = sorted(scouts, key=lambda s: -(
            int(getattr(s, "judging_player_ability", 0) or 0)
            + int(getattr(s, "judging_player_potential", 0) or 0)))
        for i, s in enumerate(scouts):
            self._grid.addWidget(self._card(
                team, s, beat_of(s), role_of(s), records, by_id,
                sum(a is s for a in trips)), i // 3, i % 3)
        self._grid.setRowStretch(len(scouts) // 3 + 1, 1)

    def _card(self, team, s, beat, role, records, by_id, trips):
        card = QFrame()
        card.setObjectName("tile")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)
        head = QWidget()
        head.setCursor(Qt.PointingHandCursor)
        head.mouseReleaseEvent = left_click(lambda: self._open_scout(s))
        top = QHBoxLayout(head)
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(12)
        face = QLabel()
        face.setPixmap(avatar_icon(s, size=60).pixmap(60, 60))
        top.addWidget(face)
        words = QVBoxLayout()
        words.setSpacing(1)
        years = int(getattr(s, "experience", 0) or 0)
        for text, tone, px, weight in (
                (str(getattr(s, "full_name", "?")), "text_strong", 15, 800),
                (role, "text_soft", 12, 600),
                (f"Aged {getattr(s, 'age', '?')}, {years} year"
                 f"{'s' * (years != 1)} in the game", "muted", 12, 500)):
            lab = QLabel(text)
            style_text(lab, tone, px, weight)
            words.addWidget(lab)
        top.addLayout(words, 1)
        lay.addWidget(head)
        eye = QGridLayout()
        eye.setHorizontalSpacing(10)
        eye.setVerticalSpacing(3)
        for i, (label, key) in enumerate((
                ("Sees what a man is", "judging_player_ability"),
                ("Sees what he will be", "judging_player_potential"))):
            v = int(getattr(s, key, 0) or 0)
            name, figure = QLabel(label), QLabel(str(v))
            style_text(name, "text_soft", 12)
            style_text(figure, "text_strong", 13, 800)
            eye.addWidget(name, i, 0)
            eye.addWidget(bar(v / 100, "good" if v >= 70 else "danger"
                              if v < 50 else "text_soft"), i, 1)
            eye.addWidget(figure, i, 2)
        eye.setColumnStretch(1, 1)
        lay.addLayout(eye)
        where = QHBoxLayout()
        out = f", {trips} player{'s' * (trips != 1)} to watch" \
            if trips else ""
        on = QLabel(f"Covering {beat}{out}" if beat else
                    "No beat. He files nothing until you send him "
                    f"somewhere{out}.")
        on.setWordWrap(True)
        style_text(on, "text" if beat else "warn", 12, 600)
        where.addWidget(on, 1)
        send = QPushButton("Move him" if beat else "Send him out")
        send.clicked.connect(lambda _=False: self._assign(s))
        where.addWidget(send)
        lay.addLayout(where)
        sid = str(getattr(s, "id", "") or getattr(s, "full_name", ""))
        finds, filed = finds_of(team, sid, by_id) if team is not None \
            else ([], 0)
        say = QLabel(record_words(records.get(sid)))
        say.setWordWrap(True)
        style_text(say, "muted", 12)
        lay.addWidget(say)
        for p, grade in finds:
            lay.addWidget(man_row(
                p, f"He says {grade}, aged {getattr(p, 'age', '?')}",
                "gold", self._open_player, 36))
        lay.addStretch()
        return card
