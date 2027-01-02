"""Free Agent Frenzy hub: signing wire, top-UFA cards, done-deals feed,
cap snapshot.

Native port of web_ui/templates/fa_frenzy.html +
web_ui/static/js/fa_frenzy.js + the /api/fa_frenzy endpoint in
web_ui/screens/free_agents.py. Calls the game object DIRECTLY --
no Flask/HTTP, no JSON.

Data helpers are reused from the native free_agents screen
(native_ui/screens/free_agents.py::_frenzy_active / _frenzy_data),
which already ports the web bridge logic. Auto-refresh every 60s via
QTimer (web parity); the timer runs only while the frenzy is active.
Only meaningful on free-agency day (July 1) -- an empty state is
shown otherwise.

Game methods used (all real, same as the web bridge called):
  - event_day_hubs.is_free_agency_day(date) (via _frenzy_active)
  - league.free_agents pool (via _frenzy_data)
  - attribute_composites.talent_tier (via _frenzy_data)
  - game.news_log (signing wire / done deals)
  - salary_cap_system.total_cap_charge (cap snapshot)
"""

from PySide6.QtWidgets import (
    QGridLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSplitter, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt, QTimer

from .base import (
    BaseScreen, clear_layout, left_click, player_pos, portrait, shown_ovr,
)
from .tactics_boards import text, tile
from native_ui.brand import NAME, BrandMark
from native_ui.theme import TOKENS, style_text


def _fmt_money(v):
    try:
        v = int(v or 0)
    except Exception:
        return "--"
    if v < 0:
        return "-" + _fmt_money(-v)
    if v >= 1_000_000:
        return f"${v / 1_000_000:.1f}M"
    if v >= 1_000:
        return f"${v / 1_000:.0f}K"
    return f"${v:,}"


def _runs_out(p):
    """His contract ends on June 30."""
    return int(getattr(getattr(p, "contract", None), "years_remaining", 0)
               or 0) == 1


def _restricted(p):
    """Young enough that his club may match any offer."""
    from rfa_system import is_ufa_eligible
    return not is_ufa_eligible(p)


def _pay(p):
    from salary_cap_system import player_aav
    return int(player_aav(p) or 0)


class FaFrenzyScreen(BaseScreen):
    """Free Agent Frenzy hub."""

    title = "Free agent frenzy"

    # ------------------------------------------------------------------
    # build
    # ------------------------------------------------------------------
    def _build_body(self):
        # Header: title tagline + quick nav buttons (web: frenzy-head).
        head = QHBoxLayout()
        title_box = QVBoxLayout()
        kicker = QLabel("Event day")
        style_text(kicker, "muted", 11, None, extra="letter-spacing: 2px;")
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        brand_row.addWidget(BrandMark(NAME, 13))
        brand_row.addWidget(kicker, 1)
        title_box.addLayout(brand_row)
        self._tagline = QLabel("Free agent frenzy")
        style_text(self._tagline, "text", 13)
        self._tagline.setWordWrap(True)
        title_box.addWidget(self._tagline)
        head.addLayout(title_box, 1)

        self._btn_market = QPushButton("Open FA Market")
        self._btn_market.setObjectName("primary-btn")
        self._btn_market.clicked.connect(lambda: self._navigate("free_agents"))
        head.addWidget(self._btn_market)
        self._btn_cap = QPushButton("My Cap Space")
        self._btn_cap.clicked.connect(lambda: self._navigate("finances"))
        head.addWidget(self._btn_cap)
        self._btn_trades = QPushButton("Trade Center")
        self._btn_trades.clicked.connect(lambda: self._navigate("trades"))
        head.addWidget(self._btn_trades)
        self._layout.addLayout(head)

        # The rest of the year: who is coming, and what you could spend.
        self._empty_host = QScrollArea()
        self._empty_host.setWidgetResizable(True)
        self._empty_host.setFrameShape(QScrollArea.NoFrame)
        inner = QWidget()
        self._empty_lay = QVBoxLayout(inner)
        self._empty_lay.setContentsMargins(0, 0, 0, 0)
        self._empty_lay.setSpacing(12)
        self._empty_host.setWidget(inner)
        self._layout.addWidget(self._empty_host, 1)

        # Three-column hub (web: frenzy-cols).
        self._cols = QSplitter(Qt.Horizontal)
        self._layout.addWidget(self._cols, 1)

        # LEFT: signing wire.
        self._wire_box = self._make_panel("Signing wire")
        self._wire_list = QVBoxLayout()
        self._wire_list.setAlignment(Qt.AlignTop)
        _fill_panel(self._wire_box, self._wire_list)
        self._cols.addWidget(self._wire_box)

        # CENTER: top-UFA cards with Offer buttons.
        self._ufas_box = self._make_panel("Top available free agents")
        self._ufas_list = QVBoxLayout()
        self._ufas_list.setAlignment(Qt.AlignTop)
        _fill_panel(self._ufas_box, self._ufas_list)
        self._cols.addWidget(self._ufas_box)

        # RIGHT: done deals + cap snapshot.
        right = QWidget()
        right_l = QVBoxLayout(right)
        right_l.setContentsMargins(0, 0, 0, 0)
        right_l.setSpacing(12)
        self._deals_box = self._make_panel("Done deals")
        self._deals_list = QVBoxLayout()
        self._deals_list.setAlignment(Qt.AlignTop)
        _fill_panel(self._deals_box, self._deals_list)
        right_l.addWidget(self._deals_box, 1)
        self._cap_box = self._make_panel("Your cap picture")
        self._cap_list = QVBoxLayout()
        self._cap_list.setAlignment(Qt.AlignTop)
        _fill_panel(self._cap_box, self._cap_list)
        right_l.addWidget(self._cap_box, 1)
        self._cols.addWidget(right)

        self._cols.setStretchFactor(0, 1)
        self._cols.setStretchFactor(1, 2)
        self._cols.setStretchFactor(2, 1)

        # Auto-refresh every 60s (web: setInterval(loadFrenzy, 60000)).
        self._timer = QTimer(self)
        self._timer.setInterval(60_000)
        self._timer.timeout.connect(self._auto_refresh)

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def _make_panel(self, label):
        grp = QGroupBox(label)
        grp.setObjectName("tile")
        return grp

    def _navigate(self, name):
        fn = getattr(self.main_window, "show_screen", None)
        if callable(fn):
            try:
                fn(name)
            except Exception:
                pass

    @staticmethod
    def _clear(layout):
        clear_layout(layout)

    def hideEvent(self, event):
        self._timer.stop()      # refresh() on the next visit starts it
        super().hideEvent(event)

    def _auto_refresh(self):
        # The wire streams live during the frenzy (web parity). Guard
        # against the screen being destroyed while the timer fires.
        try:
            self.refresh()
        except Exception:
            pass

    def _frenzy(self):
        """Shared data builder from the native free_agents screen."""
        try:
            from .free_agents import _frenzy_active, _frenzy_data
            if not _frenzy_active(self.game):
                return None
            return _frenzy_data(self.game)
        except Exception:
            return None

    # ------------------------------------------------------------------
    # refresh
    # ------------------------------------------------------------------
    def refresh(self):
        data = self._frenzy()
        active = bool(data and data.get("cards"))
        self._cols.setVisible(active)
        self._empty_host.setVisible(not active)
        if not active:
            self._render_waiting()
        self._tagline.setText("The biggest day of the summer.")
        if active:
            self._tagline.setText("The market is open. Every contender is "
                                  "on the phone. Don't get left behind.")
            self._render_wire(data)
            self._render_ufas(data)
            self._render_deals(data)
            self._render_cap(data)
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    # ------------------------------------------------------------------
    # render sections
    # ------------------------------------------------------------------
    def _render_waiting(self):
        """Until July 1: the countdown, the men whose deals run out, and
        the money you would have for them."""
        from datetime import date

        from .base import soul_hero, team_accent, user_team
        from .history_book import man_row
        lay = self._empty_lay
        clear_layout(lay)
        gm = getattr(self.game, "game_manager", None) or self.game
        mine = user_team(self.game)
        today = getattr(gm, "current_date", None) or date.today()
        opens = date(today.year, 7, 1)
        if (today.month, today.day) > (7, 1):
            opens = date(today.year + 1, 7, 1)
        left = (opens - date(today.year, today.month, today.day)).days
        clubs = [t for t in getattr(getattr(gm, "league", None), "teams",
                                    None) or []
                 if mine is not None and getattr(t, "league_name", None)
                 == getattr(mine, "league_name", None)]
        coming = sorted(
            ((shown_ovr(p, mine), t, p) for t in clubs if t is not mine
             for p in getattr(t, "roster", None) or [] if _runs_out(p)),
            key=lambda r: -r[0])
        ours = sorted((p for p in getattr(mine, "roster", None) or []
                       if _runs_out(p)), key=lambda p: -shown_ovr(p, mine))
        cap = int(getattr(mine, "salary_cap", 0) or 0)
        booked = sum(_pay(p) for p in getattr(mine, "roster", None) or []
                     if not _runs_out(p))
        lay.addWidget(soul_hero(
            f"{left} days until the market opens" if left else
            "The market opens today",
            f"{coming[0][2].full_name} is the biggest name whose contract "
            "runs out. His club can still sign him before then."
            if coming else "Nobody's contract runs out this summer.",
            [("Contracts running out", len(coming)),
             ("Your own", len(ours)),
             ("You could spend", _fmt_money(cap - booked))],
            team_accent(self.game)))
        lay.addWidget(text("The biggest names", "text_strong", 15, 700))
        for start in range(0, min(len(coming), 10), 5):
            row = QHBoxLayout()
            row.setSpacing(10)
            for ovr, club, p in coming[start:start + 5]:
                row.addWidget(self._name_card(ovr, club, p), 1)
            lay.addLayout(row)
        if ours:
            box, inner = tile(
                "Your men who could walk",
                "Extend them, trade them, or lose them for nothing.")
            grid = QGridLayout()
            grid.setHorizontalSpacing(24)
            for i, p in enumerate(ours[:9]):
                grid.addWidget(man_row(
                    p, f"{player_pos(p)}, {shown_ovr(p, mine)} overall, "
                    f"{_fmt_money(_pay(p))}", "text_soft", self._show),
                    i // 3, i % 3)
            for c in range(3):
                grid.setColumnStretch(c, 1)
            inner.addLayout(grid)
            lay.addWidget(box)
        lay.addStretch(1)

    def _show(self, p):
        show = getattr(self.main_window, "show_player", None)
        if callable(show):
            show(p)

    def _name_card(self, ovr, club, p):
        box, lay = tile()
        box.setCursor(Qt.PointingHandCursor)
        box.mousePressEvent = left_click(lambda q=p: self._show(q))
        face = QLabel()
        pic = portrait(p, 96)
        if pic is not None:
            face.setPixmap(pic)
        face.setAlignment(Qt.AlignCenter)
        lay.addWidget(face)
        for words, tone, px, weight in (
                (p.full_name, "text_strong", 14, 700),
                (club.team_name, "muted", 12, 400),
                (f"{player_pos(p)}, {p.age}, {ovr} overall", "text_soft",
                 13, 400),
                (f"Makes {_fmt_money(_pay(p))}", "gold", 13, 700),
                ("His club keeps his rights" if _restricted(p) else
                 "Free to go anywhere", "muted", 12, 400)):
            lab = text(words, tone, px, weight)
            lab.setAlignment(Qt.AlignCenter)
            lay.addWidget(lab)
        return box

    def _render_wire(self, data):
        self._clear(self._wire_list)
        cards = data.get("cards") or []
        lines = [f"{story}" for story in (data.get("deals") or [])[:6]] \
            or ["The floodgates are open — teams are racing to call "
                "agents."]
        if cards:
            lines.append("Headliners still available:")
            lines += [f"  {c['rank']}. {c['name']} ({c['position']}, "
                      f"age {c['age']})  {c.get('tier') or ''}"
                      for c in cards[:3]]
        else:
            lines = ["The market hasn't opened yet."]
        lines += ["", f"{data.get('count', 0)} free agents on the market.",
                  "Signings will stream in here live."]
        for line in lines:
            lbl = QLabel(line if line else " ")
            lbl.setWordWrap(True)
            style_text(lbl, "text_soft", 13)
            self._wire_list.addWidget(lbl)

    def _render_ufas(self, data):
        self._clear(self._ufas_list)
        cards = data.get("cards") or []
        if not cards:
            note = QLabel("No free agents on the market.")
            style_text(note, "muted", 13)
            self._ufas_list.addWidget(note)
            return
        for c in cards:
            from .base import draft_people_row
            from .base import people_dict, user_team
            _pl = c.get("player")
            _d = people_dict(_pl, team=user_team(self.game)) if _pl is not None else {
                "name": c.get("name", "?"), "id": c.get("id", ""),
                "position": c.get("position", ""), "age": c.get("age", "")}
            # fog: scout belief, never true OVR
            _bel = c.get("ovr_belief") or 0
            _d["overall"] = _bel
            _d["ovr_text"] = f"est {int(round(_bel))}" if _bel else "—"
            _d["archetype"] = _d.get("archetype") or c.get("tier") or ""
            _d["contract_short"] = f"Ask {_fmt_money(c.get('ask'))}/yr"
            frame = draft_people_row(_d, badge=f"#{c['rank']}")
            fl = frame.layout()
            season = QLabel(str(c.get("season_line") or ""))
            style_text(season, "muted", 12)
            season.setWordWrap(True)
            fl.addWidget(season)
            offer = QPushButton("Make offer")
            offer.setObjectName("primary-btn")
            pid = c.get("id")
            offer.clicked.connect(lambda _=False, _pid=pid:
                                  self._on_offer(_pid))
            fl.addWidget(offer)
            self._ufas_list.addWidget(frame)

    def _render_deals(self, data):
        self._clear(self._deals_list)
        for story in (data.get("deals") or []):
            lbl = QLabel(f"• {story}")
            lbl.setWordWrap(True)
            style_text(lbl, "text_soft", 13)
            self._deals_list.addWidget(lbl)

    def _render_cap(self, data):
        self._clear(self._cap_list)
        rows = [
            ("Cap ceiling", data.get("cap", 0), False),
            ("Committed", data.get("committed", 0), False),
            ("Cap space", data.get("space", 0), True),
        ]
        for label, val, emph in rows:
            row = QHBoxLayout()
            lab = QLabel(label)
            style_text(lab, "muted", 13)
            row.addWidget(lab, 1)
            v = QLabel(_fmt_money(val))
            style_text(v, None, 14, "bold")
            if emph:
                v.setStyleSheet("font-weight: bold; font-size: 14px; "
                                "color: %s;" % (
                                    TOKENS["good"] if val >= 0 else TOKENS["danger"]))
            row.addWidget(v)
            wrap = QWidget()
            wrap.setLayout(row)
            self._cap_list.addWidget(wrap)

    # ------------------------------------------------------------------
    # actions
    # ------------------------------------------------------------------
    def _on_offer(self, pid):
        # Web: /free_agents?offer=<id>. Navigate to the FA market and
        # open the real offer dialog for the player. Ports the old
        # FrenzyDialog._go_offer deep-link: FreeAgentsScreen.set_offer_player
        # focuses the Players tab first (setCurrentIndex(0)) and warns when
        # the player is no longer a free agent.
        self._navigate("free_agents")
        try:
            scroll = getattr(self.main_window, "_screens", {}).get(
                "free_agents")
            inner = scroll.widget() if scroll is not None \
                and hasattr(scroll, "widget") else None
            if inner is not None and hasattr(inner, "set_offer_player"):
                inner.set_offer_player(pid)
            elif inner is not None and hasattr(inner, "open_offer"):
                inner.open_offer(pid)
        except Exception:
            pass


def _fill_panel(group_box, layout):
    """Put a scrollable list layout inside a panel."""
    wrap = QScrollArea()
    wrap.setWidgetResizable(True)
    wrap.setFrameShape(QScrollArea.NoFrame)
    inner = QWidget()
    inner.setLayout(layout)
    wrap.setWidget(inner)
    box_l = QVBoxLayout(group_box)
    box_l.setContentsMargins(8, 16, 8, 8)
    box_l.addWidget(wrap)
