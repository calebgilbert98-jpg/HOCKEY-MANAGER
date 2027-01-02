"""Staff tab of the Free Agents screen: the whole staff market in one
table, with filters, sortable columns and a panel for the selected person.

The market holds about 2,000 people. The old list drew one card each and
stopped at 60, so nobody outside the top ratings could be found without
knowing the name. Table rows are cheap enough to show everyone.

Display only: FreeAgentsScreen builds the rows and owns hiring.
"""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QPushButton, QScrollArea,
    QStackedWidget, QTableWidget, QVBoxLayout, QWidget,
)

from .base import SortItem, clear_layout, designed_empty_state
from .contracts import _fmt_money
from .staff import _ATTR_SHORT, _humanize, _top_attributes
from native_ui.palette import rating_color
from native_ui.skin import QColor
from native_ui.theme import style_text
from native_ui.wording import sentence

DEPARTMENTS = ("Management", "Coaching", "Development", "Scouting",
               "Medical", "Analytics")
_SOURCES = (("All", "Anywhere"), ("pool", "Free agents"),
            ("overseas", "Overseas"), ("rival", "At other clubs"))
_RATINGS = ((0, "Any rating"), (60, "60 and up"), (70, "70 and up"),
            (80, "80 and up"), (90, "90 and up"))

# key, heading, width, first click sorts high to low
_COLUMNS = (("overall", "OVR", 54, True), ("name", "Name", 0, False),
            ("role", "Role", 158, False),
            ("skill", "Best skill", 156, True), ("age", "Age", 48, False),
            ("experience", "Exp", 48, True),
            ("reputation", "Rep", 48, True), ("ask", "Ask / yr", 76, False),
            ("status", "Status", 0, False))
# "Def" beside "Defensive" says nothing in a column of its own.
_SKILL_SHORT = {**_ATTR_SHORT, "coaching_forwards": "Forwards",
                "coaching_defensemen": "Defensemen"}
_COL = {c[0]: i for i, c in enumerate(_COLUMNS)}
_NUMBERS = ("overall", "skill", "age", "experience", "reputation", "ask")


def role_skills(staff):
    """{attribute: value} for the skills this person's job uses."""
    try:
        return {k: int(v) for k, v in staff.get_attributes_for_role().items()
                if v is not None}
    except Exception:
        return {}


def status_text(row):
    """Short 'where is he now' for the table."""
    source = row.get("source")
    if source == "rival":
        return f"{row.get('employer')}, {row.get('contract_years', 0)}y left"
    return "Overseas" if source == "overseas" else "Free agent"


def matches(row, query="", dept="All", role="All", source="All",
            min_rating=0, max_ask=None):
    """Does this candidate pass every filter?"""
    if dept != "All" and row["department"] != dept:
        return False
    if role != "All" and row["role"] != role:
        return False
    if source != "All" and row.get("source") != source:
        return False
    if row["overall"] < min_rating:
        return False
    if max_ask is not None and row["ask"] > max_ask:
        return False
    # Every word must appear somewhere: "goalie rangers" works.
    return all(word in row["search"] for word in query.lower().split())


class StaffMarketTab(QWidget):
    def __init__(self, on_hire, on_profile, navigate, conflict=None,
                 parent=None):
        super().__init__(parent)
        self._on_hire = on_hire
        self._on_profile = on_profile
        self._navigate = navigate
        self._conflict = conflict or (lambda staff: "")
        self._rows = []            # table row numbers change; ids do not
        self._by_id = {}
        self._own_staff = []
        self._budget_left = None
        self._sort = ("overall", True)
        self._selected_id = None
        self._busy = False         # filling widgets, ignore their signals
        self._build()

    # -- build ----------------------------------------------------------

    def _build(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.setContentsMargins(0, 8, 0, 0)

        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search name, role or club…")
        self.search.setClearButtonEnabled(True)
        self._typing = QTimer(self)
        self._typing.setSingleShot(True)
        self._typing.setInterval(150)
        self._typing.timeout.connect(self.apply_filters)
        self.search.textChanged.connect(lambda _t: self._typing.start())
        top.addWidget(self.search, 1)
        self.department = self._combo(
            "Department", [("All", "All departments")]
            + [(d, d) for d in DEPARTMENTS], self._on_department)
        self.role = self._combo("Role", [("All", "All roles")],
                                self._on_role)
        self.source = self._combo("Where they are now", _SOURCES,
                                  self.apply_filters)
        self.rating = self._combo("Lowest rating to show", _RATINGS,
                                  self.apply_filters)
        self.role.setMaximumWidth(210)
        for box in (self.department, self.role, self.source, self.rating):
            top.addWidget(box)
        lay.addLayout(top)

        second = QHBoxLayout()
        self.affordable = QCheckBox("Within budget")
        self.affordable.toggled.connect(lambda _on: self.apply_filters())
        second.addWidget(self.affordable)
        second.addSpacing(12)
        second.addWidget(QLabel("Skill column:"))
        self.skill = self._combo("Skill to show and sort by",
                                 [("", "Best skill")], self._on_skill)
        second.addWidget(self.skill)
        self.reset_btn = QPushButton("Reset filters")
        self.reset_btn.clicked.connect(self.reset_filters)
        second.addWidget(self.reset_btn)
        second.addStretch()
        self.count = QLabel("")
        style_text(self.count, "text_soft", 12, 700)
        second.addWidget(self.count)
        lay.addLayout(second)

        self.budget = QLabel("")
        style_text(self.budget, "muted2", 12)
        self.budget.setWordWrap(True)
        lay.addWidget(self.budget)

        body = QHBoxLayout()
        body.setSpacing(12)
        self._stack = QStackedWidget()
        self._stack.addWidget(self._build_table())
        self._empty = QWidget()
        QVBoxLayout(self._empty).setContentsMargins(0, 0, 0, 0)
        self._stack.addWidget(self._empty)
        body.addWidget(self._stack, 1)
        self.panel = QFrame()
        self.panel.setObjectName("tile")
        self.panel.setFixedWidth(280)
        self._panel_lay = QVBoxLayout(self.panel)
        self._panel_lay.setContentsMargins(14, 12, 14, 12)
        self._panel_lay.setSpacing(6)
        body.addWidget(self.panel)
        lay.addLayout(body, 1)

    def _combo(self, name, options, on_change):
        box = QComboBox()
        box.setAccessibleName(name)
        box.setToolTip(name)
        for key, label in options:
            box.addItem(label, key)
        box.currentIndexChanged.connect(
            lambda _i: None if self._busy else on_change())
        return box

    def _build_table(self):
        t = self.table = QTableWidget(0, len(_COLUMNS))
        t.setHorizontalHeaderLabels([c[1] for c in _COLUMNS])
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.setAlternatingRowColors(True)
        t.setShowGrid(False)
        t._keep_stretch = True     # BaseScreen._fit_tables: widths are ours
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(30)
        head = t.horizontalHeader()
        head.setSectionsClickable(True)
        head.setSortIndicatorShown(True)
        head.setHighlightSections(False)
        for i, (key, _label, width, _desc) in enumerate(_COLUMNS):
            if width:
                head.setSectionResizeMode(i, QHeaderView.Interactive)
                t.setColumnWidth(i, width)
            else:
                head.setSectionResizeMode(i, QHeaderView.Stretch)
            t.horizontalHeaderItem(i).setTextAlignment(
                Qt.AlignCenter if key in _NUMBERS
                else Qt.AlignLeft | Qt.AlignVCenter)
            t.horizontalHeaderItem(i).setToolTip("Click to sort")
        head.sectionClicked.connect(self._on_header)
        t.itemSelectionChanged.connect(self._on_select)
        t.itemDoubleClicked.connect(lambda _i: self._profile())
        return t

    # -- data -----------------------------------------------------------

    def set_data(self, rows, own_staff=(), budget_line="", budget_left=None):
        """New market. Filters, sort and selection carry over."""
        self._rows = rows
        self._own_staff = list(own_staff or ())
        self._budget_left = budget_left
        self._by_id = {}
        for r in rows:
            r["skills"] = role_skills(r["staff"])
            r["search"] = " ".join((
                r["name"], r["role"], r["department"], status_text(r),
                "ex-player" if r.get("ex_player") else "")).lower()
            self._by_id[r["id"]] = r
        self.budget.setText(budget_line)
        self.affordable.setText(
            "Within budget" if budget_left is None
            else f"Within budget ({_fmt_money(max(0, budget_left))} left)")
        self.affordable.setEnabled(budget_left is not None)
        self._fill_choices()
        self._fill_table()
        self._sort_table()
        self.apply_filters()

    def _fill_choices(self):
        """Roles of the chosen department, and the skills those jobs use."""
        dept = self.department.currentData()
        here = [r for r in self._rows
                if dept == "All" or r["department"] == dept]
        counts = {}
        for r in here:
            counts[r["role"]] = counts.get(r["role"], 0) + 1
        self._refill(self.role, [("All", "All roles")] + [
            (name, f"{name} ({n})") for name, n in sorted(counts.items())])
        role = self.role.currentData()
        used = {k for r in here if role in ("All", r["role"])
                for k in r["skills"]}
        self._refill(self.skill, [("", "Best skill")] + sorted(
            ((k, sentence(_humanize(k))) for k in used), key=lambda kv: kv[1]))

    def _refill(self, box, options):
        """Swap a dropdown's options, keeping the choice if it survives."""
        was_busy, self._busy = self._busy, True
        keep = box.currentData()
        box.clear()
        for key, label in options:
            box.addItem(label, key)
        box.setCurrentIndex(max(0, box.findData(keep)))
        self._busy = was_busy

    def _fill_table(self):
        t = self.table
        self._busy = True
        t.setUpdatesEnabled(False)
        t.setRowCount(0)
        t.setRowCount(len(self._rows))
        for i, r in enumerate(self._rows):
            last_first = " ".join(reversed(r["name"].lower().split(" ", 1)))
            cells = {
                "overall": (str(r["overall"]), r["overall"]),
                "name": (r["name"], last_first),
                "role": (r["role"], r["role"]),
                "age": (str(r["age"] or "—"), r["age"]),
                "experience": (str(r["experience"]), r["experience"]),
                "reputation": (str(r["reputation"]), r["reputation"]),
                "ask": (_fmt_money(r["ask"]), r["ask"]),
                "status": (status_text(r), status_text(r).lower()),
                "skill": self._skill_cell(r),
            }
            over = (self._budget_left is not None
                    and r["ask"] > self._budget_left)
            for key, (text, sort_key) in cells.items():
                item = SortItem(text, sort_key)
                if key in _NUMBERS:
                    item.setTextAlignment(Qt.AlignCenter)
                if key in ("overall", "reputation"):
                    item.setForeground(QColor(rating_color(sort_key)))
                if key == "name":
                    item.setData(Qt.UserRole + 1, r["id"])
                    item.setToolTip("Double-click to open the profile")
                if key == "ask" and over:
                    item.setForeground(QColor(rating_color(0)))
                    item.setToolTip("More than your staff budget has left")
                if key == "role":
                    item.setToolTip(text)
                if key == "status":
                    item.setToolTip(r.get("source_label") or text)
                t.setItem(i, _COL[key], item)
        self._paint_skill_colors()
        t.setUpdatesEnabled(True)
        self._busy = False

    def _skill_cell(self, r):
        """(text, sort value) of the skill column for one person."""
        key = self.skill.currentData()
        if key:
            value = r["skills"].get(key)
            return ("—", -1) if value is None else (str(value), value)
        if not r["skills"]:
            return "—", -1
        best = max(r["skills"], key=r["skills"].get)
        return (f"{_SKILL_SHORT.get(best, _humanize(best))} "
                f"{r['skills'][best]}", r["skills"][best])

    def _paint_skill_colors(self):
        for i in range(self.table.rowCount()):
            item = self.table.item(i, _COL["skill"])
            value = item.data(Qt.UserRole)
            if value >= 0:
                item.setForeground(QColor(rating_color(value)))

    def _refresh_skill_column(self):
        key = self.skill.currentData()
        self.table.horizontalHeaderItem(_COL["skill"]).setText(
            _SKILL_SHORT.get(key, sentence(_humanize(key))) if key else "Best skill")
        for i in range(self.table.rowCount()):
            text, value = self._skill_cell(self._by_id[self._row_id(i)])
            item = SortItem(text, value)
            item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(i, _COL["skill"], item)
        self._paint_skill_colors()

    def _row_id(self, i):
        return self.table.item(i, _COL["name"]).data(Qt.UserRole + 1)

    # -- sort and filter ------------------------------------------------

    def _on_header(self, col):
        key, _label, _w, high_first = _COLUMNS[col]
        same, desc = self._sort
        self.sort_by(key, (not desc) if same == key else high_first)

    def sort_by(self, key, descending):
        self._sort = (key, descending)
        self._sort_table()
        self._reselect()
        self.table.scrollToTop()

    def _sort_table(self):
        key, desc = self._sort
        order = Qt.DescendingOrder if desc else Qt.AscendingOrder
        # Ties read best rating first. Qt's sort is stable.
        # Hidden flags belong to row numbers, so the filter runs again.
        self._busy = True
        if key != "overall":
            self.table.sortItems(_COL["overall"], Qt.DescendingOrder)
        self.table.sortItems(_COL[key], order)
        self.table.horizontalHeader().setSortIndicator(_COL[key], order)
        self._busy = False
        self._hide_rows()

    def _on_department(self):
        self._fill_choices()
        self._refresh_skill_column()
        self._sort_table()
        self.apply_filters()

    _on_role = _on_department

    def _on_skill(self):
        self._refresh_skill_column()
        if self.skill.currentData():
            self.sort_by("skill", True)
        elif self._sort[0] == "skill":
            self.sort_by("overall", True)

    def reset_filters(self):
        self._busy = True
        self.search.clear()
        self._typing.stop()
        for box in (self.department, self.role, self.source, self.rating,
                    self.skill):
            box.setCurrentIndex(0)
        self.affordable.blockSignals(True)
        self.affordable.setChecked(False)
        self.affordable.blockSignals(False)
        self._busy = False
        self._sort = ("overall", True)
        self._on_department()

    def _filters(self):
        return {"query": self.search.text(),
                "dept": self.department.currentData(),
                "role": self.role.currentData(),
                "source": self.source.currentData(),
                "min_rating": self.rating.currentData(),
                "max_ask": (self._budget_left
                            if self.affordable.isChecked() else None)}

    def visible_ids(self):
        """Candidates on show, in table order."""
        return [self._row_id(i) for i in range(self.table.rowCount())
                if not self.table.isRowHidden(i)]

    def _hide_rows(self):
        f = self._filters()
        shown = 0
        self.table.setUpdatesEnabled(False)
        for i in range(self.table.rowCount()):
            ok = matches(self._by_id[self._row_id(i)], **f)
            self.table.setRowHidden(i, not ok)
            shown += ok
        self.table.setUpdatesEnabled(True)
        return shown

    def apply_filters(self):
        shown = self._hide_rows()
        total = len(self._rows)
        self.count.setText(
            f"{total:,} candidates" if shown == total
            else f"{shown:,} of {total:,} candidates")
        f = self._filters()
        self.reset_btn.setEnabled(bool(
            f["query"].strip() or f["min_rating"] or self.skill.currentData()
            or f["max_ask"] is not None or self._sort != ("overall", True)
            or any(f[k] != "All" for k in ("dept", "role", "source"))))
        if shown:
            self._stack.setCurrentIndex(0)
        else:
            self._show_empty(total)
        self._reselect()

    def _show_empty(self, total):
        lay = self._empty.layout()
        clear_layout(lay)
        if total:
            card = designed_empty_state(
                "🧢", "Nobody matches these filters",
                "Widen the search or clear the filters to see all "
                f"{total:,} candidates.",
                actions=(("Reset filters", self.reset_filters),),
                compact=True)
        else:
            card = designed_empty_state(
                "🧢", "No staff on the market",
                "Nobody is available right now. Check your current "
                "bench in Staff.",
                actions=(("Open staff ›", lambda: self._navigate("staff")),
                         ("Back to hub ›", lambda: self._navigate("hub"))),
                compact=True)
        card.setMaximumHeight(130)
        lay.addWidget(card)
        lay.addStretch()
        self._stack.setCurrentIndex(1)

    # -- selected person ------------------------------------------------

    def _reselect(self):
        """Keep the same person selected, else the first one on show."""
        t = self.table
        first = target = None
        for i in range(t.rowCount()):
            if t.isRowHidden(i):
                continue
            first = i if first is None else first
            if self._row_id(i) == self._selected_id:
                target = i
                break
        target = first if target is None else target
        self._busy = True
        if target is None:
            t.clearSelection()
        else:
            t.selectRow(target)
        self._busy = False
        self._selected_id = None if target is None else self._row_id(target)
        self._render_panel()

    def _on_select(self):
        if self._busy:
            return
        picked = self.table.selectionModel().selectedRows()
        if picked:
            self._selected_id = self._row_id(picked[0].row())
            self._render_panel()

    def selected(self):
        return self._by_id.get(self._selected_id)

    def _profile(self):
        r = self.selected()
        if r:
            self._on_profile(r["staff"])

    def _hire(self):
        r = self.selected()
        if r:
            self._on_hire(r)

    def _line(self, text, tone="muted2", size=12, weight=None):
        lab = QLabel(text)
        lab.setWordWrap(True)
        style_text(lab, tone, size, weight)
        return lab

    def _render_panel(self):
        lay = self._panel_lay
        clear_layout(lay)
        r = self.selected()
        self.panel.setVisible(r is not None)
        if r is None:
            return
        lay.addWidget(self._line(r["name"], "text_strong", 17, 800))
        lay.addWidget(self._line(
            f"{r['role']} · Age {r['age']} · {r['experience']} yrs exp",
            "text_soft"))
        lay.addWidget(self._line(r.get("source_label") or status_text(r)))
        lay.addWidget(self._line(
            f"Rating {r['overall']} · asks {_fmt_money(r['ask'])}/yr",
            "text_strong", 13, 700))
        if self._budget_left is not None and r["ask"] > self._budget_left:
            lay.addWidget(self._line(
                f"{_fmt_money(r['ask'] - max(0, self._budget_left))} more "
                "than your staff budget has left", "danger_light", 12, 700))

        buttons = QHBoxLayout()
        self.hire_btn = QPushButton("Hire…")
        self.hire_btn.setObjectName("primary-btn")
        self.hire_btn.clicked.connect(self._hire)
        buttons.addWidget(self.hire_btn, 1)
        self.profile_btn = QPushButton("Profile")
        self.profile_btn.clicked.connect(self._profile)
        buttons.addWidget(self.profile_btn, 1)
        lay.addLayout(buttons)
        blocked = self._conflict(r["staff"])
        if blocked:
            self.hire_btn.setEnabled(False)
            self.hire_btn.setToolTip(blocked)
            lay.addWidget(self._line(blocked, "warn"))

        lay.addWidget(self._line("Your club now", "text_strong", 13, 700))
        same = sorted((s for s in self._own_staff
                       if getattr(getattr(s, "role", None), "value", None)
                       == r["role"]),
                      key=lambda s: -int(getattr(s, "overall_rating", 0) or 0))
        for s in same:
            farm = (" (AHL)" if getattr(s, "assignment", "") == "ahl" else "")
            lay.addWidget(self._line(
                f"{getattr(s, 'full_name', '?')}{farm}: rating "
                f"{int(getattr(s, 'overall_rating', 0) or 0)}, "
                f"{_fmt_money(getattr(s, 'salary', 0))}/yr", "text_soft"))
        if not same:
            lay.addWidget(self._line("Nobody in this job"))

        lay.addWidget(self._line("Skills", "text_strong", 13, 700))
        holder = QWidget()
        holder.setObjectName("bare")
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 8, 0)
        grid.setVerticalSpacing(4)
        for i, (_short, full, value) in enumerate(
                _top_attributes(r["staff"], 30)):
            grid.addWidget(self._line(sentence(full), "text_soft"), i, 0)
            num = QLabel(str(value))
            style_text(num, rating_color(value), 13, 800)
            num.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            grid.addWidget(num, i, 1)
        grid.setRowStretch(grid.rowCount(), 1)
        grid.setColumnStretch(0, 1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(holder)
        for w in (scroll, scroll.viewport(), holder):
            w.setStyleSheet("background: transparent;")
        lay.addWidget(scroll, 1)
