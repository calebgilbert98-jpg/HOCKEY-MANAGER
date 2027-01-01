"""Decision Journal: every trade / draft pick / signing / coach
request the front office made, with provenance, and -- years later --
the audit: what each asset produced since, picks resolved to the
player drafted with them, verdict with the arithmetic shown.
Plus Homegrown: drafted -> development -> NHL story per player.

Data: decision_journal.py (league.decision_journal plain dicts).
Names are hyperlinks (profile / team) and table rows carry the
player object in Qt.UserRole so the app-wide name-action filter
(double-click / right-click) works here like everywhere else.
"""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QScrollArea, QSplitter,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from .base import (BaseScreen, SortItem, apply_table_density,
                   clear_layout, empty_state_panels, make_button,
                   make_caption, make_section_header, make_tiles)
from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text

_KIND_LABEL = {"trade": "TRADE", "draft": "DRAFT",
               "signing": "SIGNING", "coach": "COACH ASK"}
_GRADE_TONE = {"WIN": "good", "STEAL": "good", "GOOD VALUE": "good",
               "VALUE": "good", "ON TRACK": "good", "AGREED": "good",
               "LOSS": "danger", "BUST (so far)": "danger",
               "OVERPAY": "danger", "REFUSED": "danger",
               "BEHIND": "gold", "NO RETURN YET": "gold",
               "NO NHL GP YET": "gold"}
_MAX_ROWS = 600


def _gm(game):
    return getattr(game, "game_manager", None) or game


def _league(game):
    gm = _gm(game)
    return getattr(gm, "league", None) or getattr(game, "league", None)


def _user_team_name(game):
    gm = _gm(game)
    t = getattr(gm, "user_team", None) or getattr(game, "user_team", None)
    return getattr(t, "team_name", "") or ""


class DecisionJournalScreen(BaseScreen):
    title = "Decision Journal"

    def _build_body(self):
        self._entries = []
        self._index = ({}, {})
        self._audits = {}
        self._tabs = QTabWidget()
        self._journal_page = self._make_entries_page("journal")
        self._audit_page = self._make_entries_page("audit")
        self._home_page = self._make_homegrown_page()
        self._tabs.addTab(self._journal_page, "Journal")
        self._tabs.addTab(self._audit_page, "Trade && Draft Audit")
        self._tabs.addTab(self._home_page, "Homegrown")
        self._layout.addWidget(self._tabs, 1)

    # ------------------------------------------------------------------
    def refresh(self):
        league = _league(self.game)
        if league is None:
            return
        try:
            import decision_journal as dj
            dj.ensure_backfill(league, _gm(self.game))
            self._entries = dj.entries(league)
            self._index = dj.player_index(league, _gm(self.game))
            self._audits = {}
        except Exception as e:
            print(f"[decision_journal] load failed: {e}")
            self._entries = []
        self._fill_entries("journal")
        self._fill_entries("audit")
        self._fill_homegrown()

    # -- shared entry pages ---------------------------------------------
    def _make_entries_page(self, key):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(6)
        tiles_host = QVBoxLayout()
        lay.addLayout(tiles_host)
        setattr(self, f"_{key}_tiles", tiles_host)
        ctl = QHBoxLayout()
        ctl.setSpacing(6)
        scope = QComboBox()
        scope.addItems(["My club", "All clubs"])
        scope.currentIndexChanged.connect(
            lambda _i, k=key: self._fill_entries(k))
        kind = QComboBox()
        if key == "journal":
            kind.addItems(["All decisions", "Trades", "Draft picks",
                           "Signings", "Coach asks"])
        else:
            kind.addItems(["Trades + draft", "Trades only",
                           "Draft only"])
        kind.currentIndexChanged.connect(
            lambda _i, k=key: self._fill_entries(k))
        search = QLineEdit()
        search.setPlaceholderText("Search player / club…")
        # Typing filters once the typing stops.
        wait = QTimer(self)
        wait.setSingleShot(True)
        wait.setInterval(180)
        wait.timeout.connect(lambda k=key: self._fill_entries(k))
        search.textChanged.connect(lambda _t, w=wait: w.start())
        for w in (scope, kind):
            ctl.addWidget(w)
        ctl.addWidget(search, 1)
        lay.addLayout(ctl)

        split = QSplitter(Qt.Horizontal)
        table = QTableWidget(0, 5)
        table.setHorizontalHeaderLabels(
            ["Date", "Kind", "Decision", "Club(s)", "Verdict now"])
        apply_table_density(table)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSortingEnabled(True)
        hdr = table.horizontalHeader()
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        for c, w in ((0, 100), (1, 100), (3, 128), (4, 122)):
            hdr.resizeSection(c, w)
        table.itemSelectionChanged.connect(
            lambda k=key: self._on_entry_selected(k))
        split.addWidget(table)

        detail_host, detail_lay = self._scroll_host()
        split.addWidget(detail_host)
        split.setSizes([760, 520])
        lay.addWidget(split, 1)
        setattr(self, f"_{key}_split", split)
        setattr(self, f"_{key}_scope", scope)
        setattr(self, f"_{key}_kind", kind)
        setattr(self, f"_{key}_search", search)
        setattr(self, f"_{key}_table", table)
        setattr(self, f"_{key}_detail", detail_lay)
        setattr(self, f"_{key}_rows", [])
        return page

    def _scroll_host(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setAlignment(Qt.AlignTop)
        lay.setSpacing(6)
        lay.setContentsMargins(8, 2, 2, 2)
        scroll.setWidget(inner)
        return scroll, lay

    def _filtered(self, key):
        scope = getattr(self, f"_{key}_scope").currentText()
        kind_txt = getattr(self, f"_{key}_kind").currentText()
        q = getattr(self, f"_{key}_search").text().strip().lower()
        user = _user_team_name(self.game)
        kinds = {"All decisions": None, "Trades": {"trade"},
                 "Draft picks": {"draft"}, "Signings": {"signing"},
                 "Coach asks": {"coach"},
                 "Trades + draft": {"trade", "draft"},
                 "Trades only": {"trade"}, "Draft only": {"draft"}}
        want = kinds.get(kind_txt)
        out = []
        for e in self._entries:
            if want and e.get("kind") not in want:
                continue
            if scope == "My club" and user and user not in (
                    e.get("team"), e.get("other_team")):
                continue
            if q:
                hay = " ".join([e.get("title", ""), e.get("detail", ""),
                                e.get("team", ""), e.get("other_team", "")]
                               + [a.get("name", "")
                                  for a in e.get("assets") or []]).lower()
                if q not in hay:
                    continue
            out.append(e)
        return out

    def _audit(self, entry):
        """The verdict on one entry, worked out once a refresh."""
        import decision_journal as dj
        key = id(entry)
        if key not in self._audits:
            self._audits[key] = safe_call(
                lambda: dj.audit_entry(
                    entry, _league(self.game), _gm(self.game),
                    user_team=_user_team_name(self.game),
                    _index=self._index),
                {}, context="decision_journal/audit") or {}
        return self._audits[key]

    def _fill_entries(self, key):
        if not hasattr(self, f"_{key}_table"):
            return
        user = _user_team_name(self.game)
        rows = self._filtered(key)
        total = len(rows)
        # Journal reads newest-first; audit reads oldest-first (the
        # deals old enough to judge). Cap render, say so honestly.
        rows = list(reversed(rows)) if key == "journal" else rows
        rows = rows[:_MAX_ROWS]
        setattr(self, f"_{key}_rows", rows)
        table = getattr(self, f"_{key}_table")
        table.setSortingEnabled(False)
        table.setRowCount(0)
        if not rows:
            tiles_host = getattr(self, f"_{key}_tiles", None)
            if tiles_host is not None:
                clear_layout(tiles_host)
                mine = [e for e in self._entries
                        if user in (e.get("team"), e.get("other_team"))]
                tiles_host.addLayout(make_tiles([
                    ("Decisions on file", str(len(self._entries))),
                    ("Your club", str(len(mine))),
                    ("Trades", str(sum(1 for e in self._entries
                                       if e.get("kind") == "trade"))),
                    ("Draft picks", str(sum(
                        1 for e in self._entries
                        if e.get("kind") == "draft"))),
                ]))
            # Empty journal: the table is a void at full width --
            # collapse it and give the on-deck panels the screen.
            split = getattr(self, f"_{key}_split", None)
            if split is not None:
                split.setSizes([460, 820])
            self._show_detail(key, None)
            table.setSortingEnabled(True)
            return
        by_id, _by_name = self._index
        # The entries are saved with the league: keep grades out of them.
        shown = []
        for r, e in enumerate(rows):
            audit = self._audit(e)
            grade = audit.get("grade", "—")
            shown.append(grade)
            date = e.get("date") or (f"{e.get('season')} season"
                                     if e.get("season") else "—")
            from native_ui.team_colors import abbr as _abbr
            clubs = _abbr(e.get("team", "")) if e.get("team") else ""
            if e.get("other_team"):
                clubs += f" ⇄ {_abbr(e['other_team'])}"
            clubs_full = e.get("team", "") + (
                f" ⇄ {e['other_team']}" if e.get("other_team") else "")
            cells = [SortItem(date, e.get("date") or ""),
                     QTableWidgetItem(_KIND_LABEL.get(e.get("kind"), "?")),
                     QTableWidgetItem(e.get("title", "")),
                     QTableWidgetItem(clubs),
                     QTableWidgetItem(grade)]
            cells[3].setToolTip(clubs_full)
            # Name-action payload: first resolvable player in the deal.
            for a in e.get("assets") or []:
                hit = by_id.get(str(a.get("player_id", "")))
                if hit:
                    cells[2].setData(Qt.UserRole, hit[0])
                    break
            tone = _GRADE_TONE.get(grade)
            if tone:
                from native_ui.skin import QColor
                cells[4].setForeground(QColor(TOKENS[tone]))
            table.insertRow(r)
            for c, item in enumerate(cells):
                item.setData(Qt.UserRole + 1, r)
                table.setItem(r, c, item)
        tiles_host = getattr(self, f"_{key}_tiles", None)
        if tiles_host is not None:
            clear_layout(tiles_host)
            grades = shown
            good = sum(1 for g in grades if g in
                       ("WIN", "STEAL", "GOOD VALUE", "VALUE",
                        "ON TRACK", "AGREED"))
            bad = sum(1 for g in grades if g in
                      ("LOSS", "BUST (so far)", "OVERPAY", "REFUSED",
                       "BEHIND"))
            early = sum(1 for g in grades if g in
                        ("TOO EARLY", "UNRESOLVED", "NO NHL GP YET",
                         "NO RETURN YET"))
            tiles_host.addLayout(make_tiles([
                ("Decisions shown",
                 str(len(rows)) if total <= len(rows)
                 else f"{len(rows)} of {total}"),
                ("Ahead / on track", str(good)),
                ("Behind / refused", str(bad)),
                ("Too early to judge", str(early)),
            ]))
        split = getattr(self, f"_{key}_split", None)
        if split is not None:
            split.setSizes([760, 520])
        table.setSortingEnabled(True)
        # Journal newest-first, audit oldest-first -- and the sort
        # indicator must say so (footage cycle 1: arrow lied and the
        # highlighted row disagreed with the detail pane).
        table.sortByColumn(0, Qt.DescendingOrder if key == "journal"
                           else Qt.AscendingOrder)
        table.selectRow(0)
        self._on_entry_selected(key)

    def _on_entry_selected(self, key):
        table = getattr(self, f"_{key}_table")
        rows = getattr(self, f"_{key}_rows")
        sel = table.selectedItems()
        if not sel:
            return
        r = sel[0].data(Qt.UserRole + 1)
        if r is not None and 0 <= r < len(rows):
            self._show_detail(key, rows[r])

    # -- detail / audit pane ---------------------------------------------
    def _link_button(self, text, on_click, tip=""):
        btn = make_button(text, "link", tip)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda _c=False: on_click())
        return btn

    def _show_detail(self, key, entry):
        lay = getattr(self, f"_{key}_detail")
        clear_layout(lay)
        if entry is None:
            lay.addWidget(empty_state_panels(
                self.game,
                "No decisions match yet. Trades, draft picks, "
                "signings and coach asks are journaled as they happen "
                "— here is what is already on your desk:",
                panels=self._on_deck_panels()))
            return
        audit = self._audit(entry)
        ctx = entry.get("context") or {}
        lay.addWidget(make_section_header(entry.get("title", ""), "title"))
        meta = " · ".join(x for x in [
            _KIND_LABEL.get(entry.get("kind"), ""),
            entry.get("date") or (f"{entry.get('season')} season"
                                  if entry.get("season") else ""),
            f"actor: {entry.get('actor')}" if entry.get("actor") else "",
            f"source: {ctx.get('source')}" if ctx.get("source") else "",
        ] if x)
        lay.addWidget(make_caption(meta))
        if entry.get("detail"):
            d = QLabel(entry["detail"])
            d.setWordWrap(True)
            style_text(d, "text", 13)
            lay.addWidget(d)
        prov = []
        for k in ("record_a", "record_b", "asking", "aav", "years",
                  "extension", "role", "coach", "probability",
                  "overall", "round"):
            if ctx.get(k) not in (None, "", False):
                prov.append(f"{k.replace('_', ' ')}: {ctx[k]}")
        if ctx.get("retention"):
            prov.append(f"retention: {ctx['retention']}")
        if prov:
            lay.addWidget(make_caption("Context — " + " · ".join(prov)))

        grade = audit.get("grade", "—")
        verdict = QLabel(f"{grade} — {audit.get('verdict', '')}")
        verdict.setWordWrap(True)
        style_text(verdict, _GRADE_TONE.get(grade, "text"), 14, 700)
        lay.addWidget(verdict)

        by_id, _ = self._index
        for direction, head in (("in", "Received / signed / drafted"),
                                ("out", "Gave up")):
            rows = [r for r in audit["rows"]
                    if r["direction"] == direction]
            if not rows:
                continue
            lay.addWidget(make_section_header(head))
            for r in rows:
                row_w = QWidget()
                rl = QHBoxLayout(row_w)
                rl.setContentsMargins(0, 0, 0, 0)
                rl.setSpacing(6)
                hit = by_id.get(str(r.get("player_id", "")))
                name = r["name"]
                if r.get("resolved_name") and \
                        r["resolved_name"] not in name:
                    name = f"{name} → {r['resolved_name']}"
                if hit:
                    player = hit[0]
                    rl.addWidget(self._link_button(
                        name,
                        lambda p=player: self.main_window.show_player(p),
                        "Open player profile"))
                else:
                    lab = QLabel(name)
                    style_text(lab, "text", 13, 600)
                    rl.addWidget(lab)
                snap = r.get("snap") or {}
                if snap.get("ovr"):
                    s = QLabel(f"then: {snap.get('pos', '')} "
                               f"{snap.get('age', '?')}yo · "
                               f"{snap['ovr']} OVR"
                               + (f" · {snap['pot']} pot"
                                  if snap.get("pot") else "")
                               + (f" · ${snap['aav'] / 1e6:.2f}M"
                                  if snap.get("aav")
                                  and entry.get("kind") != "draft"
                                  else ""))
                    style_text(s, "muted", 12)
                    rl.addWidget(s)
                rl.addStretch()
                lay.addWidget(row_w)
                since = QLabel(f"    since: {r['since_text']}")
                since.setWordWrap(True)
                style_text(since, "muted", 12)
                lay.addWidget(since)
        for note in audit.get("notes") or []:
            lay.addWidget(make_caption(note))
        # Club hyperlinks
        clubs = [c for c in (entry.get("team"), entry.get("other_team"))
                 if c]
        if clubs:
            crow = QHBoxLayout()
            crow.addWidget(make_caption("Clubs:"))
            for c in clubs:
                crow.addWidget(self._link_button(
                    c, lambda c=c: self.main_window.open_team(c),
                    "Open team overview"))
            crow.addStretch()
            lay.addLayout(crow)
        lay.addStretch()

    def _on_deck_panels(self):
        """Real decisions already facing the GM (own club only --
        fog-safe): final-year deals, vacant letters, injuries."""
        gm = _gm(self.game)
        team = getattr(gm, "user_team", None) or \
            getattr(self.game, "user_team", None)
        roster = list(getattr(team, "roster", None) or []) if team else []
        expiring, hurt, letters = [], [], []
        for p in roster:
            c = getattr(p, "contract", None)
            yrs = getattr(c, "years_remaining", None)
            if yrs is not None and int(yrs or 0) <= 1:
                hit = float(getattr(c, "cap_hit", 0)
                            or getattr(c, "salary", 0) or 0)
                expiring.append((hit, p))
            if getattr(p, "is_injured", False):
                hurt.append(p)
            if str(getattr(p, "captaincy", "") or "") in ("C", "A"):
                letters.append(p)
        expiring.sort(key=lambda x: -x[0])
        deal_rows = [(getattr(p, "full_name", "?"),
                      f"${hit / 1e6:.2f}M · final year")
                     for hit, p in expiring[:12]] or \
            [("No final-year deals", "nothing expiring")]
        desk = [(getattr(p, "full_name", "?"), f"letter {p.captaincy}")
                for p in letters] or \
            [("Leadership", "no letters named yet")]
        desk += [(getattr(p, "full_name", "?"), "unavailable")
                 for p in hurt] or \
            [("Unavailable", "everyone healthy")]
        desk.append(("Roster", f"{len(roster)} NHL players"))
        return [("Final-year deals to decide", deal_rows),
                ("Also on the desk", desk)]

    # -- homegrown --------------------------------------------------------
    def _make_homegrown_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(6)
        self._home_tiles_host = QVBoxLayout()
        lay.addLayout(self._home_tiles_host)
        split = QSplitter(Qt.Horizontal)
        table = QTableWidget(0, 7)
        table.setHorizontalHeaderLabels(
            ["Player", "Draft", "Pos", "Status", "NHL GP", "Pts / W",
             "Now"])
        apply_table_density(table)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSortingEnabled(True)
        hdr = table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.Stretch)
        for c, w in ((1, 92), (2, 48), (4, 70), (5, 70), (6, 150)):
            hdr.resizeSection(c, w)
        table.itemSelectionChanged.connect(self._on_home_selected)
        split.addWidget(table)
        detail_host, self._home_detail = self._scroll_host()
        split.addWidget(detail_host)
        split.setSizes([780, 500])
        lay.addWidget(split, 1)
        self._home_table = table
        self._home_rows = []
        return page

    def _fill_homegrown(self):
        if not hasattr(self, "_home_table"):
            return
        import decision_journal as dj
        league = _league(self.game)
        user = _user_team_name(self.game)
        rows = safe_call(
            lambda: dj.homegrown(league, _gm(self.game), user),
            [], context="decision_journal/homegrown") or []
        self._home_rows = rows
        clear_layout(self._home_tiles_host)
        core = sum(1 for r in rows if "homegrown core" in r["status"])
        nhl = sum(1 for r in rows if r["gp"] > 0)
        self._home_tiles_host.addLayout(make_tiles([
            ("Drafted by " + (user or "you"), str(len(rows))),
            ("Reached the NHL", str(nhl)),
            ("On your roster now", str(core)),
            ("Combined NHL GP", f"{sum(r['gp'] for r in rows):,}"),
        ]))
        table = self._home_table
        table.setSortingEnabled(False)
        table.setRowCount(0)
        by_id, _ = self._index
        for r_i, r in enumerate(rows):
            draft = (f"{r['draft_year']} #{r['overall']}"
                     if r["draft_year"] else "—")
            cells = [QTableWidgetItem(r["name"]),
                     SortItem(draft, (r["draft_year"], r["overall"])),
                     QTableWidgetItem(r["pos"] or "—"),
                     QTableWidgetItem(r["status"]),
                     SortItem(str(r["gp"]), r["gp"]),
                     SortItem(str(r["pts"] or r["w"]),
                              r["pts"] or r["w"]),
                     QTableWidgetItem(r["now_team"] or "—")]
            hit = by_id.get(str(r.get("player_id", "")))
            if hit:
                cells[0].setData(Qt.UserRole, hit[0])
            table.insertRow(r_i)
            for c, item in enumerate(cells):
                item.setData(Qt.UserRole + 1, r_i)
                table.setItem(r_i, c, item)
        table.setSortingEnabled(True)
        table.sortByColumn(1, Qt.DescendingOrder)
        if rows:
            table.selectRow(0)
            self._on_home_selected()
        else:
            clear_layout(self._home_detail)
            self._home_detail.addWidget(empty_state_panels(
                self.game,
                "No homegrown players on file yet.\n\nOnce your club "
                "makes entry-draft picks, their drafted → development "
                "→ NHL story is tracked here."))

    def _on_home_selected(self):
        sel = self._home_table.selectedItems()
        if not sel:
            return
        r = sel[0].data(Qt.UserRole + 1)
        if r is not None and 0 <= r < len(self._home_rows):
            self._show_home_detail(self._home_rows[r])

    def _show_home_detail(self, row):
        lay = self._home_detail
        clear_layout(lay)
        by_id, _ = self._index
        hit = by_id.get(str(row.get("player_id", "")))
        if hit:
            player = hit[0]
            lay.addWidget(self._link_button(
                row["name"],
                lambda p=player: self.main_window.show_player(p),
                "Open player profile"))
        else:
            lay.addWidget(make_section_header(row["name"], "title"))
        lay.addWidget(make_caption(
            f"{row['pos'] or ''} · drafted {row['draft_year'] or '?'} "
            f"#{row['overall'] or '?'} · {row['status']} · "
            f"{row['gp']} NHL GP · {row['pts']} pts"
            + (f" · {row['w']} W" if row["w"] else "")))
        lay.addWidget(make_section_header("Story so far"))
        for event in row["timeline"] or ["No recorded milestones yet."]:
            lab = QLabel(f"•  {event}")
            lab.setWordWrap(True)
            style_text(lab, "text", 13)
            lay.addWidget(lab)
        lay.addStretch()
