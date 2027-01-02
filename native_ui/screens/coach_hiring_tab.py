"""Morale's Coach hiring tab: the man behind your bench, his staff, who
is free, and whose seat is hot around the league."""
import importlib
import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QHeaderView, QLabel, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)

from native_ui.safe import safe_call
from native_ui.skin import QColor
from native_ui.theme import TOKENS, style_text
from native_ui.widgets.conversation import PersonHead
from .base import (
    SortItem, avatar_icon, clear_layout, head_like_column, make_table,
    team_icon,
)
from .rivalries_tab import own_league_clubs
from .systems_common import fit_rows

try:
    _rs = importlib.import_module("reputation_system")
except Exception:
    _rs = None
try:
    _dr = importlib.import_module("dressing_room")
except Exception:
    _dr = None

_log = logging.getLogger(__name__)


def hot_seats(league, team):
    """The other clubs' head coaches, worst record first:
    (coach, club name, "W-L-OTL", points a game)."""
    rows = []
    for t in own_league_clubs(league, team):
        coach = next((s for s in getattr(t, "staff", None) or []
                      if getattr(getattr(s, "role", None), "name", "")
                      == "HEAD_COACH"), None)
        w, l, o = (int(getattr(t, k, 0) or 0)
                   for k in ("wins", "losses", "ot_losses"))
        if coach is not None and w + l + o:
            rows.append((coach, t.team_name, f"{w}-{l}-{o}",
                         (2 * w + o) / (w + l + o)))
    return sorted(rows, key=lambda r: r[3])


class CoachHiringTabMixin:
    """The Coach hiring tab of MoraleScreen."""

    def _make_coach_tab(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        page = QWidget()
        body = QHBoxLayout(page)
        body.setContentsMargins(0, 8, 0, 0)
        body.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(8)
        self._coach_head = PersonHead()
        left.addWidget(self._coach_head)
        row = QHBoxLayout()
        self._carousel_current = QLabel("")
        self._carousel_current.setWordWrap(True)
        style_text(self._carousel_current, "text_soft", 13)
        row.addWidget(self._carousel_current, 1)
        self._fire_btn = QPushButton("Fire Coach")
        self._fire_btn.setObjectName("danger-btn")
        self._fire_btn.setCursor(Qt.PointingHandCursor)
        self._fire_btn.clicked.connect(self._on_fire_clicked)
        self._fire_armed = False
        self._fire_timer = None
        row.addWidget(self._fire_btn)
        left.addLayout(row)
        left.addWidget(self._tab_title("Your staff"))
        self._bench_table = self._coach_grid(
            ["Name", "Job", "Overall", "Years left", "Pay"],
            [170, 200, 66, 74, 76])
        self._bench_table.cellClicked.connect(self._open_staff)
        left.addWidget(self._bench_table)
        left.addStretch()
        body.addLayout(left, 3)

        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(self._tab_title("Who you could hire"))
        self._carousel_list = QVBoxLayout()
        self._carousel_list.setSpacing(8)
        right.addLayout(self._carousel_list)
        self._seat_title = self._tab_title("Who could be next")
        right.addWidget(self._seat_title)
        self._seat_table = self._coach_grid(
            ["Coach", "Club", "Record"], [140, 214, 70])
        right.addWidget(self._seat_table)
        right.addStretch()
        body.addLayout(right, 2)
        scroll.setWidget(page)
        return scroll

    @staticmethod
    def _tab_title(text):
        lab = QLabel(text)
        lab.setObjectName("section-subheader")
        return lab

    @staticmethod
    def _coach_grid(headers, widths):
        table = make_table(headers, widths, sortable=False)
        head = table.horizontalHeader()
        for c, width in enumerate(widths):
            head.setSectionResizeMode(c, QHeaderView.Interactive)
            head.resizeSection(c, width)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        table._keep_stretch = True
        return table

    def _open_staff(self, row, col):
        item = self._bench_table.item(row, 0) if col == 0 else None
        man = item.data(Qt.UserRole + 1) if item else None
        if man is None or not self.main_window:
            return
        self.main_window.show_screen("staff_detail")
        page = getattr(self.main_window, "_screens", {}).get("staff_detail")
        page = page.widget() if hasattr(page, "widget") else page
        if hasattr(page, "set_staff"):
            page.set_staff(man)

    def _load_coach(self):
        _gm, team, league = self._resolve()
        if team is None or _dr is None:
            return
        coach = safe_call(lambda: _dr._room_head_coach(team), None)
        self._fire_btn.setVisible(coach is not None)
        if coach is None:
            self._coach_head.show_person(None, "Nobody is behind your bench.")
            self._carousel_current.setText(
                "Pick a coach on the right, or hire one from Staff.")
        else:
            style = safe_call(lambda: _rs.coach_style(coach), {}) or {}
            axis = safe_call(lambda: _dr.coach_demanding_axis(coach), 0.5)
            manner = ("Demanding" if axis >= 0.7 else
                      "A players' coach" if axis <= 0.3 else
                      "Firm when he needs to be")
            self._coach_head.show_person(
                coach, "  ·  ".join(x for x in (
                    style.get("label", ""), manner,
                    f"Age {getattr(coach, 'age', '?')}") if x),
                safe_call(lambda: float(getattr(coach, "gm_trust", 70)
                                        or 70), 70.0))
            self._carousel_current.setText(self._seat_words(team, coach))
        self._load_bench(team)
        self._load_candidates(team)
        seats = hot_seats(league, team)[:8]
        table = self._seat_table
        for w in (table, self._seat_title):
            w.setVisible(bool(seats))
        table.setRowCount(len(seats))
        for i, (man, club, record, _pace) in enumerate(seats):
            name = SortItem(str(getattr(man, "full_name", "?")))
            name.setIcon(avatar_icon(man))
            where = SortItem(club)
            where.setIcon(team_icon(club))
            tally = SortItem(record)
            tally.setTextAlignment(Qt.AlignCenter)
            for c, item in enumerate((name, where, tally)):
                table.setItem(i, c, item)
        head_like_column(table)
        fit_rows(table)

    @staticmethod
    def _seat_words(team, coach):
        """Where he stands. Read only: the hot-seat check itself moves
        trust, so it never runs from here."""
        hot = safe_call(lambda: _dr.ensure_dressing_room_fields(
            team).get("coach_hot_seat"), None)
        words = []
        if hot:
            words.append("His seat is hot: you're behind what you agreed.")
            if hot.get("pitch"):
                words.append(f"He says: “{hot['pitch']}”")
        else:
            words.append("His job is safe for now.")
        weeks = safe_call(
            lambda: int(getattr(coach, "shelf_weeks", 0) or 0), 0)
        if weeks >= 30:
            words.append("The players have heard it all from him by now.")
        words.append("If you fire him, the players will feel it and he "
                     "takes what he knows to his next club.")
        return " ".join(words)

    def _load_bench(self, team):
        from .staff_detail import _staff_role_value
        staff = list(getattr(team, "staff", None) or [])
        table = self._bench_table
        table.setRowCount(len(staff))
        for i, man in enumerate(staff):
            name = SortItem(str(getattr(man, "full_name", "?")))
            name.setIcon(avatar_icon(man))
            name.setData(Qt.UserRole + 1, man)
            level = int(getattr(man, "overall_rating", 0) or 0)
            years = int(getattr(man, "contract_years", 0) or 0)
            pay = int(getattr(man, "salary", 0) or 0)
            cells = [name, SortItem(str(_staff_role_value(man))),
                     SortItem(str(level or "")), SortItem(str(years)),
                     SortItem(f"${pay / 1e6:.2f}M" if pay >= 1e6
                              else f"${pay // 1000}K")]
            if years <= 1:
                cells[3].setForeground(QColor(TOKENS["warn2"]))
            for c, item in enumerate(cells):
                if c > 1:
                    item.setTextAlignment(Qt.AlignCenter)
                table.setItem(i, c, item)
        head_like_column(table)
        fit_rows(table)

    def _load_candidates(self, team):
        clear_layout(self._carousel_list)
        found = safe_call(lambda: _dr.coaching_candidates(team), []) or []
        for i, c in enumerate(found):
            card = QFrame()
            card.setObjectName("tile")
            row = QHBoxLayout(card)
            row.setContentsMargins(12, 8, 12, 8)
            words = QVBoxLayout()
            words.setSpacing(2)
            name = QLabel(str(c.get("name", "?")))
            style_text(name, "text_strong", 14, 700)
            words.addWidget(name)
            about = [{"retread": "Been around", "specialist": "Systems man",
                      "fresh blood": "First head job"}.get(
                          c.get("archetype"), ""),
                     "On your staff" if c.get("source") == "promotion"
                     else "Out of work"]
            line = QLabel("  ·  ".join(x for x in about if x))
            style_text(line, "text_soft", 12, 600)
            words.addWidget(line)
            if c.get("note"):
                note = QLabel(str(c["note"]).replace(" -- ", ", "))
                style_text(note, "muted", 12)
                note.setWordWrap(True)
                words.addWidget(note)
            row.addLayout(words, 1)
            hire = QPushButton("Hire")
            hire.setCursor(Qt.PointingHandCursor)
            hire.clicked.connect(
                lambda _c=False, idx=i: self._hire_candidate(idx))
            row.addWidget(hire, 0, Qt.AlignVCenter)
            self._carousel_list.addWidget(card)
        if not found:
            empty = QLabel(
                "Nobody yet. Coaches turn up here when a club lets one go, "
                "or when one of your assistants is ready.")
            empty.setWordWrap(True)
            style_text(empty, "text_soft", 13)
            self._carousel_list.addWidget(empty)

    def _host_decides(self, label):
        """On a multiplayer client these run on the host's league: a local
        change would vanish on the next sync. True when that is so."""
        from mp_routes import is_mp_client
        if not is_mp_client(self.game):
            return False
        label.setText("The host's game runs this in a multiplayer league. "
                      "Ask the host to make the change for your club.")
        return True

    def _disarm_fire(self):
        self._fire_armed = False
        if self._fire_timer is not None:
            try:
                self._fire_timer.stop()
            except Exception:
                _log.debug("fire timer", exc_info=True)
            self._fire_timer = None
        self._fire_btn.setText("Fire Coach")

    def _on_fire_clicked(self):
        if self._host_decides(self._carousel_current):
            return
        if not self._fire_armed:
            # First click arms the two-step confirm; auto-disarms after 4s.
            self._fire_armed = True
            self._fire_btn.setText("Confirm: fire the coach?")
            if self._fire_timer is not None:
                try:
                    self._fire_timer.stop()
                except Exception:
                    _log.debug("fire timer", exc_info=True)
            self._fire_timer = QTimer(self)
            self._fire_timer.setSingleShot(True)
            self._fire_timer.timeout.connect(self._disarm_fire)
            self._fire_timer.start(4000)
            return
        self._disarm_fire()
        _gm, team, league = self._resolve()
        if team is None or _dr is None:
            return
        try:
            entry = _dr.fire_coach(
                team, reason="fired", date_str=self._date_str(),
                league=league)
        except Exception as e:
            self._carousel_current.setText(
                f"<b style='color:{TOKENS['danger']}'>Could not fire coach: {e}</b>")
            return
        if entry is None:
            self._carousel_current.setText(
                f"<b style='color:{TOKENS['danger']}'>No head coach to fire.</b>")
        else:
            self._carousel_current.setText(
                f"<b>{entry.get('name', 'The coach')} is out.</b> "
                f"The room absorbs the shock.")
        QTimer.singleShot(1200, self.refresh)

    def _hire_candidate(self, idx):
        if self._host_decides(self._carousel_current):
            return
        _gm, team, league = self._resolve()
        if team is None or _dr is None:
            return
        try:
            # Re-fetch on hire so the pick always matches the advertised list.
            cands = _dr.coaching_candidates(team)
            cand = cands[idx] if 0 <= idx < len(cands) else None
        except Exception:
            cand = None
        if cand is None:
            return
        try:
            lines = _dr.hire_coach(
                team, cand, date_str=self._date_str(),
                league=league)
        except Exception as e:
            self._carousel_current.setText(
                f"<b style='color:{TOKENS['danger']}'>Hire failed: {e}</b>")
            return
        text = " ".join(lines) if lines else f"{cand.get('name', '')} hired."
        self._carousel_current.setText(
            f"<b style='color:{TOKENS['good']}'>{text}</b>")
        QTimer.singleShot(1500, self.refresh)
