"""Decision Journal: every trade, draft pick, signing and coach request
on file, and how each looks today: who got whom, what they were then and
what they have done since. Homegrown: the men your club drafted.

Data: decision_journal.py (league.decision_journal plain dicts). Table
rows carry the player in Qt.UserRole so the app-wide name actions work.
"""
import re
from datetime import date

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QScrollArea, QSplitter, QTableWidget, QTabWidget,
    QVBoxLayout, QWidget,
)

from .base import (BaseScreen, SortItem, apply_table_density, avatar_icon,
                   clear_layout, empty_state_panels, head_like_column,
                   make_button, make_caption, make_section_header,
                   make_tiles, team_icon)
from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text
from native_ui.widgets.conversation import tidy

_KIND_LABEL = {"trade": "Trade", "draft": "Draft pick",
               "signing": "Signing", "coach": "Coach request"}
_KINDS = {"All decisions": None, "Trades": "trade", "Draft picks": "draft",
          "Signings": "signing", "Coach requests": "coach"}
# What the engine calls it -> (what the page says, tone).
GRADE = {"WIN": ("Ahead", "good"), "LOSS": ("Behind", "danger"),
         "EVEN": ("Even", "text"), "UNRESOLVED": ("Too close to call", "muted"),
         "TOO EARLY": ("Too early", "muted"), "STEAL": ("Steal", "good"),
         "ON TRACK": ("On track", "good"), "BEHIND": ("Slow start", "gold"),
         "BUST (so far)": ("Bust so far", "danger"),
         "NO NHL GP YET": ("Not in the NHL yet", "muted"),
         "NO RETURN YET": ("Nothing yet", "muted"),
         "VALUE": ("Good value", "good"), "GOOD VALUE": ("Great value", "good"),
         "FAIR": ("Fair", "text"), "OVERPAY": ("Overpaid", "danger"),
         "AGREED": ("He agreed", "good"), "REFUSED": ("He refused", "danger")}
_MAX_ROWS = 600


def plain(text):
    """The engine's shorthand as words: `12 GP \u00b7 3G 4A 7P (0.58 P/GP)`
    -> `3 goals, 4 assists in 12 games`."""
    text = tidy(text)
    text = re.sub(r"(\d+) GP \u00b7 (\d+)G (\d+)A(?: \d+P)?(?: \([\d.]+ P/GP\))?",
                  r"\2 goals, \3 assists in \1 games", text)
    text = re.sub(r"(\d+) GP \u00b7 (\d+)W-(\d+)L \u00b7 (\d+) SO",
                  r"\2 wins and \4 shutouts in \1 games", text)
    text = re.sub(r"^0 goals, 0 assists in 0 games|^0 wins and 0 shutouts "
                  r"in 0 games", "hasn't played", text)
    text = re.sub(r"\b1 (goal|assist|win|shutout|game)s\b", r"1 \1", text)
    text = re.sub(r"(\d) NHL GP\b", r"\1 NHL games", text)
    text = re.sub(r"(\d) (career )?GP\b", r"\1 \2games", text)
    text = text.replace(" career GP projected", " career games expected")
    for a, b in (("~", "about "), (" vs ", " against "),
                 ("season(s)", "seasons"), ("pick(s)", "picks"),
                 (" \u00b7 now ", ", now with "), ("/yr", " a year"),
                 ("\U0001f3c6 ", "Won the "), ("\u2192 ", "became ")):
        text = text.replace(a, b)
    return text


def day_words(entry):
    """`Oct 23, 2026`, or the season when no day is on file."""
    try:
        d = date.fromisoformat(str(entry.get("date"))[:10])
        return f"{d:%b} {d.day}, {d.year}"
    except ValueError:
        season = entry.get("season")
        return f"{season}-{(season + 1) % 100:02d}" if season else ""


def _gm(game):
    return getattr(game, "game_manager", None) or game


def _league(game):
    gm = _gm(game)
    return getattr(gm, "league", None) or getattr(game, "league", None)


def _user_team_name(game):
    gm = _gm(game)
    t = getattr(gm, "user_team", None) or getattr(game, "user_team", None)
    return getattr(t, "team_name", "") or ""


def pick_words(name):
    """`2029 R4 (Vancouver Canucks)` -> `Vancouver Canucks 4th round, 2029`."""
    m = re.match(r"(\d{4}) R(\d)(?: \((.+)\))?$", str(name))
    if not m:
        return tidy(name)
    nth = {"1": "1st", "2": "2nd", "3": "3rd"}.get(m[2], m[2] + "th")
    return f"{nth} round, {m[1]}" + (f" ({m[3]})" if m[3] else "")


def trade_words(audit, other):
    """How a trade looks today, in a sentence."""
    us, a, b = (audit.get("perspective") or "They",
                audit.get("in_score", 0), audit.get("out_score", 0))
    unused = sum("not yet used" in r["since_text"] for r in audit["rows"])
    later = (f" {unused} draft pick{'s' if unused != 1 else ''} still to "
             "come." if unused else "")
    if not a and not b:
        return "Nobody in this trade has played since." + later
    lead = {"WIN": f"The {us} have had more from it so far.",
            "LOSS": f"The {other} have had more from it so far."}.get(
        audit.get("grade"), "Both clubs have had about the same from it.")
    return lead + later


class DecisionJournalScreen(BaseScreen):
    title = "Decision Journal"

    def _build_body(self):
        self._entries, self._rows, self._home_rows = [], [], []
        self._index, self._audits = ({}, {}), {}
        self._scope_chosen = False
        self._tabs = QTabWidget()
        self._tabs.addTab(self._make_journal(), "Decisions")
        self._tabs.addTab(self._make_homegrown(), "Homegrown")
        self._layout.addWidget(self._tabs, 1)

    # -- building --------------------------------------------------------
    @staticmethod
    def _grid(headers, widths, stretch):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        apply_table_density(table)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSortingEnabled(True)
        table._keep_stretch = True
        for c, w in enumerate(widths):
            table.horizontalHeader().resizeSection(c, w)
        table.horizontalHeader().setSectionResizeMode(
            stretch, QHeaderView.Stretch)
        return table

    def _pair(self, lay, table):
        """The list on the left, what it says about the row on the right."""
        split = QSplitter(Qt.Horizontal)
        split.addWidget(table)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        side = QVBoxLayout(inner)
        side.setAlignment(Qt.AlignTop)
        side.setSpacing(8)
        side.setContentsMargins(12, 4, 4, 4)
        scroll.setWidget(inner)
        split.addWidget(scroll)
        split.setSizes([720, 600])
        lay.addWidget(split, 1)
        return side

    def _make_journal(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(8)
        self._tiles = QVBoxLayout()
        lay.addLayout(self._tiles)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self._journal_scope = QComboBox()
        self._journal_scope.addItems(["My club", "All clubs"])
        self._journal_scope.activated.connect(
            lambda _i: setattr(self, "_scope_chosen", True))
        self._journal_kind = QComboBox()
        self._journal_kind.addItems(list(_KINDS))
        for combo in (self._journal_scope, self._journal_kind):
            combo.currentIndexChanged.connect(lambda _i: self._fill_journal())
            bar.addWidget(combo)
        self._journal_search = QLineEdit()
        self._journal_search.setPlaceholderText(
            "Search a player or club\u2026")
        # Typing filters once the typing stops.
        wait = QTimer(self)
        wait.setSingleShot(True)
        wait.setInterval(180)
        wait.timeout.connect(self._fill_journal)
        self._journal_search.textChanged.connect(lambda _t: wait.start())
        bar.addWidget(self._journal_search, 1)
        lay.addLayout(bar)
        self._journal_table = self._grid(
            ["Date", "What", "Who", "How it looks now"],
            [104, 104, 320, 150], 2)
        self._journal_table.itemSelectionChanged.connect(self._on_entry)
        self._journal_detail = self._pair(lay, self._journal_table)
        return page

    def _make_homegrown(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(8)
        self._home_tiles = QVBoxLayout()
        lay.addLayout(self._home_tiles)
        self._home_table = self._grid(
            ["Player", "Draft", "Pos", "Where he is", "NHL games", "Points"],
            [200, 92, 52, 200, 90, 70], 3)
        self._home_table.itemSelectionChanged.connect(self._on_home)
        self._home_detail = self._pair(lay, self._home_table)
        return page

    # -- filling -----------------------------------------------------------
    def refresh(self):
        league = _league(self.game)
        if league is None:
            return
        import decision_journal as dj

        def load():
            dj.ensure_backfill(league, _gm(self.game))
            return (dj.entries(league),
                    dj.player_index(league, _gm(self.game)))
        self._entries, self._index = safe_call(
            load, context="decision_journal/load") or ([], ({}, {}))
        self._audits = {}
        # A club that hasn't dealt yet reads about everybody else's.
        mine = _user_team_name(self.game)
        if not self._scope_chosen:
            own = any(mine in (e.get("team"), e.get("other_team"))
                      for e in self._entries)
            self._journal_scope.blockSignals(True)
            self._journal_scope.setCurrentIndex(
                0 if own or not self._entries else 1)
            self._journal_scope.blockSignals(False)
        self._fill_journal()
        self._fill_homegrown()

    def _filtered(self):
        want = _KINDS[self._journal_kind.currentText()]
        mine = _user_team_name(self.game)
        q = self._journal_search.text().strip().lower()
        out = []
        for e in self._entries:
            clubs = (e.get("team", ""), e.get("other_team", ""))
            if want and e.get("kind") != want:
                continue
            if self._journal_scope.currentIndex() == 0 and mine \
                    and mine not in clubs:
                continue
            if q and q not in " ".join(
                    [e.get("title", ""), e.get("detail", ""),
                     *(str(c or "") for c in clubs),
                     *(a.get("name", "")
                       for a in e.get("assets") or [])]).lower():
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

    def _fill_journal(self):
        found = self._filtered()
        rows = self._rows = list(reversed(found))[:_MAX_ROWS]
        table = self._journal_table
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        clear_layout(self._tiles)
        good = bad = 0
        from native_ui.skin import QColor
        for r, e in enumerate(rows):
            words, tone = GRADE.get(
                self._audit(e).get("grade"), ("\u2014", "muted"))
            good += tone == "good"
            bad += tone == "danger"
            who = (f"{e.get('team', '')} and {e['other_team']}"
                   if e.get("kind") == "trade" and e.get("other_team")
                   else tidy(e.get("title", "")))
            cells = [SortItem(day_words(e),
                              e.get("date") or str(e.get("season") or "")),
                     SortItem(_KIND_LABEL.get(e.get("kind"), "?")),
                     SortItem(who), SortItem(words)]
            icon = team_icon(e.get("team"))
            if icon:
                cells[2].setIcon(icon)
            cells[2].setToolTip(tidy(e.get("detail", "")))
            # The first man in the deal: double-click opens his page.
            for a in e.get("assets") or []:
                hit = self._index[0].get(str(a.get("player_id", "")))
                if hit:
                    cells[2].setData(Qt.UserRole, hit[0])
                    break
            cells[3].setForeground(QColor(TOKENS[tone]))
            for c, item in enumerate(cells):
                item.setData(Qt.UserRole + 1, r)
                table.setItem(r, c, item)
        head_like_column(table)
        if not rows:
            self._tiles.addLayout(make_tiles([
                ("Decisions on file", str(len(self._entries))),
                ("Match your search", "0")]))
            table.setSortingEnabled(True)
            self._show_entry(None)
            return
        self._tiles.addLayout(make_tiles([
            ("Decisions", str(len(found)) if len(found) == len(rows)
             else f"{len(rows)} of {len(found)}"),
            ("Look good", str(good)), ("Look bad", str(bad)),
            ("Still open", str(len(rows) - good - bad))]))
        table.setSortingEnabled(True)
        table.sortByColumn(0, Qt.DescendingOrder)
        table.selectRow(0)
        self._on_entry()

    @staticmethod
    def _picked(table, rows):
        sel = table.selectedItems()
        r = sel[0].data(Qt.UserRole + 1) if sel else None
        return rows[r] if r is not None and 0 <= r < len(rows) else None

    def _on_entry(self):
        entry = self._picked(self._journal_table, self._rows)
        if entry is not None:
            self._show_entry(entry)

    # -- one decision --------------------------------------------------------
    def _link(self, text, on_click, tip=""):
        btn = make_button(text, "link", tip)
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(lambda _c=False: on_click())
        return btn

    def _asset_card(self, row, kind):
        """A man or a pick in the deal: then, and since."""
        card = QFrame()
        card.setObjectName("tile")
        line = QHBoxLayout(card)
        line.setContentsMargins(10, 8, 12, 8)
        line.setSpacing(10)
        hit = self._index[0].get(str(row.get("player_id", "")))
        if hit:
            face = QLabel()
            face.setPixmap(avatar_icon(hit[0], size=48).pixmap(48, 48))
            line.addWidget(face, 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(1)
        name = pick_words(row["name"])
        if row.get("resolved_name") and row["resolved_name"] not in name:
            name = f"{name} ({row['resolved_name']})"
        if hit:
            words.addWidget(self._link(
                name, lambda p=hit[0]: self.main_window.show_player(p),
                "Open his page"), 0, Qt.AlignLeft)
        else:
            lab = QLabel(name)
            lab.setWordWrap(True)
            style_text(lab, "text_strong", 14, 700)
            words.addWidget(lab)
        snap = row.get("snap") or {}
        if snap.get("ovr"):
            then = [str(snap.get("pos", "")), f"{snap.get('age', '?')}",
                    f"{snap['ovr']} overall"]
            if snap.get("pot"):
                then.append(f"{snap['pot']} potential")
            if snap.get("aav") and kind != "draft":
                then.append(f"${snap['aav'] / 1e6:.2f}M")
            lab = QLabel("Then " + ", ".join(x for x in then if x))
            lab.setWordWrap(True)
            style_text(lab, "muted", 12)
            words.addWidget(lab)
        lab = QLabel("Not used yet" if "not yet used" in row["since_text"]
                     else "Since: " + plain(row["since_text"]))
        lab.setWordWrap(True)
        style_text(lab, "text_soft", 12, 600)
        words.addWidget(lab)
        line.addLayout(words, 1)
        return card

    def _show_entry(self, entry):
        lay = self._journal_detail
        clear_layout(lay)
        if entry is None:
            lay.addWidget(empty_state_panels(
                self.game, "Nothing on file here yet. Trades, draft picks, "
                "signings and coach requests are kept as they happen. "
                "Waiting on your desk:", panels=self._on_deck_panels()))
            return
        audit, kind = self._audit(entry), entry.get("kind")
        club, other = entry.get("team", ""), entry.get("other_team", "")
        ours = audit.get("perspective") or club
        theirs = other if ours == club else club
        words, tone = GRADE.get(audit.get("grade"), ("\u2014", "muted"))
        lay.addWidget(make_caption(" \u00b7 ".join(
            x for x in (_KIND_LABEL.get(kind, ""), day_words(entry)) if x)))
        title = (f"{club} and {other}" if kind == "trade" and other
                 else tidy(entry.get("title", "")))
        lay.addWidget(make_section_header(title, "title"))
        badge = QLabel(f"{ours}: {words.lower()}" if kind == "trade"
                       else words)
        style_text(badge, tone, 17, 800)
        lay.addWidget(badge)
        said = (trade_words(audit, theirs) if kind == "trade"
                else plain(audit.get("verdict", "")))
        line = QLabel(said)
        line.setWordWrap(True)
        style_text(line, "text", 13, 600)
        lay.addWidget(line)
        sides = QHBoxLayout()
        sides.setAlignment(Qt.AlignTop)
        sides.setSpacing(10)
        for way, head in (("in", f"{ours} got" if kind == "trade" else ""),
                          ("out", f"{theirs} got")):
            rows = [r for r in audit.get("rows") or []
                    if r["direction"] == way]
            if not rows:
                continue
            col = QVBoxLayout()
            col.setSpacing(6)
            if head:
                col.addWidget(make_section_header(head))
            for r in rows:
                col.addWidget(self._asset_card(r, kind))
            col.addStretch()
            sides.addLayout(col, 1)
        lay.addLayout(sides)
        if kind != "trade":
            for note in audit.get("notes") or []:
                lay.addWidget(make_caption(plain(note)))
        row = QHBoxLayout()
        for c in (club, other):
            if c:
                row.addWidget(self._link(
                    c, lambda c=c: self.main_window.open_team(c),
                    "Open the club's page"))
        row.addStretch()
        lay.addLayout(row)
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
    def _young_men(self):
        """Before your first draft: the young men you took over."""
        from .base import player_pos
        from .camp import _ovr, camp_pool
        team = getattr(_gm(self.game), "user_team", None)
        men = [(p, where) for p, where in camp_pool(team)
               if int(getattr(p, "age", 99) or 99) <= 23]
        men.sort(key=lambda m: -_ovr(m[0]))
        out = []
        for p, where in men:
            stats = getattr(p, "stats", None)
            nhl = where == "NHL"
            out.append({
                "player_id": str(getattr(p, "id", "")),
                "name": str(getattr(p, "full_name", "?")),
                "overall": 0, "draft_year": 0, "pos": player_pos(p),
                "status": {"NHL": "In your line-up",
                           "AHL": "On the farm"}.get(where, "Prospect"),
                "gp": int(getattr(stats, "games_played", 0) or 0)
                if nhl else 0,
                "pts": int((getattr(stats, "goals", 0) or 0)
                           + (getattr(stats, "assists", 0) or 0))
                if nhl else 0, "w": 0, "timeline": []})
        return out

    def _fill_homegrown(self):
        import decision_journal as dj
        mine = _user_team_name(self.game)
        rows = safe_call(
            lambda: dj.homegrown(_league(self.game), _gm(self.game), mine),
            [], context="decision_journal/homegrown") or []
        drafted = bool(rows)
        rows = self._home_rows = rows or self._young_men()
        clear_layout(self._home_tiles)
        if drafted:
            self._home_tiles.addLayout(make_tiles([
                ("Drafted by you", str(len(rows))),
                ("Reached the NHL", str(sum(r["gp"] > 0 for r in rows))),
                ("In your line-up", str(sum(
                    "homegrown core" in r["status"] for r in rows))),
                ("NHL games between them",
                 f"{sum(r['gp'] for r in rows):,}")]))
        else:
            self._home_tiles.addWidget(make_caption(
                "You have not drafted anybody yet. Until then, these are "
                "the men of 23 and under you took over."))
        table = self._home_table
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        table.setColumnHidden(1, not drafted)
        for i, r in enumerate(rows):
            cells = [SortItem(r["name"]),
                     SortItem(f"{r['draft_year']}, #{r['overall'] or '?'}"
                              if r["draft_year"] else "\u2014",
                              (r["draft_year"], r["overall"])),
                     SortItem(r["pos"] or "\u2014"),
                     SortItem(self._where(r["status"])),
                     SortItem(str(r["gp"]), r["gp"]),
                     SortItem(f"{r['w']} wins" if r["w"] else str(r["pts"]),
                              r["w"] or r["pts"])]
            hit = self._index[0].get(str(r.get("player_id", "")))
            if hit:
                cells[0].setData(Qt.UserRole, hit[0])
                cells[0].setIcon(avatar_icon(hit[0]))
            for c, item in enumerate(cells):
                if c in (2, 4, 5):
                    item.setTextAlignment(Qt.AlignCenter)
                item.setData(Qt.UserRole + 1, i)
                table.setItem(i, c, item)
        head_like_column(table)
        table.setSortingEnabled(True)
        # Best man on top: the newest pick, or whoever has done most.
        table.sortByColumn(1 if drafted else 5, Qt.DescendingOrder)
        if rows:
            table.selectRow(0)
            self._on_home()
        else:
            clear_layout(self._home_detail)
            self._home_detail.addWidget(make_caption(
                "Nobody of 23 or under is in the club."))

    @staticmethod
    def _where(status):
        return tidy(status).replace(
            "NHL roster (homegrown core)", "In your line-up").replace(
            "AHL affiliate", "On the farm").replace(
            "Prospect pipeline", "Prospect").replace(
            "Out of league pools", "Out of the league")

    def _on_home(self):
        row = self._picked(self._home_table, self._home_rows)
        if row is not None:
            self._show_home(row)

    def _show_home(self, row):
        from ..widgets.season_strip import StarCard
        lay = self._home_detail
        clear_layout(lay)
        hit = self._index[0].get(str(row.get("player_id", "")))
        drafted = (f"Drafted {row['draft_year']}, number "
                   f"{row['overall'] or '?'}" if row["draft_year"] else
                   f"{row['pos']}, here when you arrived")
        if hit:
            p = hit[0]
            card = StarCard(
                p, self._where(row["status"]),
                f"{row['w']} wins" if row["w"] else f"{row['pts']} pts",
                f"{drafted}. {row['gp']} NHL games")
            card.clicked.connect(self.main_window.show_player)
            lay.addWidget(card)
            from .fog_display import archetype_label, pot_band
            team = getattr(_gm(self.game), "user_team", None)
            facts = [("Age", getattr(p, "age", "?")),
                     ("Plays", archetype_label(p)),
                     ("Scouts see", safe_call(
                         lambda: pot_band(p, team=team)[0], "\u2014",
                         context="decision_journal/potential"))]
            lay.addLayout(make_tiles([(k, str(v)) for k, v in facts]))
        else:
            lay.addWidget(make_section_header(row["name"], "title"))
            lay.addWidget(make_caption(drafted))
        lay.addWidget(make_section_header("His story so far"))
        for event in row["timeline"] or [
                "It starts the day he plays his first game for you."]:
            lab = QLabel(plain(event))
            lab.setWordWrap(True)
            style_text(lab, "text", 13)
            lay.addWidget(lab)
        lay.addStretch()
