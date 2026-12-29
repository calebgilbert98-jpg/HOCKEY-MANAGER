"""Draft Day Central: draft-day event hub — pick-by-pick wire, on-the-clock
panel, top-available prospect cards, draft-day deals feed, class snapshot.

Native port of main:event_day_hubs.py :: DraftDayCentral (Tkinter).
Calls the game object DIRECTLY -- no Flask/HTTP, no JSON.

Data helpers are reused from the native draft screen
(native_ui/screens/draft.py::get_draft_state / available_prospects /
buzz_items / trade_feed), which already ports the bridge logic.
Auto-refresh every 10s via QTimer (Tkinter refreshed every 4s; 10s is
plenty for a hub view); only meaningful around draft week (June 20-25)
or while an entry-draft session is active -- an empty state is shown
otherwise.

Game data used (all real, same as the Tkinter original read):
  - league.entry_draft_session board (via get_draft_state)
  - league.draft_prospects (via available_prospects)
  - league.draft_day_deals (via trade_feed)
  - draft_night / draft_stories storylines (via buzz_items)
"""

from PySide6.QtWidgets import (
    QFrame, QGroupBox, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSplitter, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt, QTimer

from .base import (BaseScreen, clear_layout, pos_pill, pill_label,
                   ovr_pill)

from native_ui.safe import safe_call
from native_ui.theme import style_text


class DraftCentralScreen(BaseScreen):
    """Draft Day Central hub."""

    title = "Draft Day Central"

    # ------------------------------------------------------------------
    # build
    # ------------------------------------------------------------------
    def _build_body(self):
        # Header: kicker + tagline + quick nav buttons (Tkinter: action bar).
        head = QHBoxLayout()
        title_box = QVBoxLayout()
        self._kicker = QLabel("PUCK DYNASTY · DRAFT PREVIEW")
        kicker = self._kicker
        style_text(kicker, "muted", 11, None, extra="letter-spacing: 2px;")
        title_box.addWidget(kicker)
        self._tagline = QLabel("DRAFT DAY CENTRAL")
        style_text(self._tagline, "text", 13)
        self._tagline.setWordWrap(True)
        title_box.addWidget(self._tagline)
        head.addLayout(title_box, 1)

        self._btn_board = QPushButton("Draft Board / War Room")
        self._btn_board.setObjectName("primary-btn")
        self._btn_board.clicked.connect(lambda: self._navigate("draft"))
        head.addWidget(self._btn_board)
        self._btn_trade = QPushButton("Trade This Pick")
        self._btn_trade.setToolTip(
            "Open the Trade Center to shop this pick")
        self._btn_trade.clicked.connect(self._open_trade_center)
        head.addWidget(self._btn_trade)
        self._btn_scout = QPushButton("Scouting Department")
        self._btn_scout.clicked.connect(lambda: self._navigate("scouting"))
        head.addWidget(self._btn_scout)
        self._layout.addLayout(head)

        # Empty state (only meaningful around draft week / live draft).
        self._empty = QLabel(
            "Preseason draft preview — this is not draft day.\n"
            "The entry draft runs June 23-25; until then this is your "
            "needs board and the class to scout.")
        self._empty.setAlignment(Qt.AlignCenter)
        self._empty.setWordWrap(True)
        style_text(self._empty, "muted", 16)
        self._empty.setVisible(False)
        self._empty.setMaximumHeight(64)
        self._layout.addWidget(self._empty)
        # Preseason preview host: rebuilt on every refresh (the old
        # panels were built once in _build_body -- before a career was
        # loaded -- then height-capped over a stretch void).
        self._preview_host = QWidget()
        self._preview_lay = QVBoxLayout(self._preview_host)
        self._preview_lay.setContentsMargins(0, 0, 0, 0)
        self._preview_lay.setSpacing(8)
        self._preview_host.setVisible(False)
        self._layout.addWidget(self._preview_host, 1)

        # Three-column hub (Tkinter: left/center/right).
        self._cols = QSplitter(Qt.Horizontal)
        self._layout.addWidget(self._cols, 1)

        # LEFT: pick-by-pick wire.
        self._wire_box = self._make_panel("📡 Pick-by-pick wire")
        self._wire_list = QVBoxLayout()
        self._wire_list.setAlignment(Qt.AlignTop)
        _fill_panel(self._wire_box, self._wire_list)
        self._cols.addWidget(self._wire_box)

        # CENTER: on-the-clock panel + top-available prospect cards.
        center = QWidget()
        center_l = QVBoxLayout(center)
        center_l.setContentsMargins(0, 0, 0, 0)
        center_l.setSpacing(12)
        self._clock_box = self._make_panel("⏰ On the clock")
        self._clock_list = QVBoxLayout()
        self._clock_list.setAlignment(Qt.AlignTop)
        _fill_panel(self._clock_box, self._clock_list)
        center_l.addWidget(self._clock_box, 0)
        self._prosp_box = self._make_panel("⭐ Top available prospects")
        self._prosp_list = QVBoxLayout()
        self._prosp_list.setAlignment(Qt.AlignTop)
        _fill_panel(self._prosp_box, self._prosp_list)
        center_l.addWidget(self._prosp_box, 1)
        self._cols.addWidget(center)

        # RIGHT: draft-day deals + class snapshot.
        right = QWidget()
        right_l = QVBoxLayout(right)
        right_l.setContentsMargins(0, 0, 0, 0)
        right_l.setSpacing(12)
        self._deals_box = self._make_panel("🤝 Draft-day deals")
        self._deals_list = QVBoxLayout()
        self._deals_list.setAlignment(Qt.AlignTop)
        _fill_panel(self._deals_box, self._deals_list)
        right_l.addWidget(self._deals_box, 1)
        self._snap_box = self._make_panel("📊 Class snapshot")
        self._snap_list = QVBoxLayout()
        self._snap_list.setAlignment(Qt.AlignTop)
        _fill_panel(self._snap_box, self._snap_list)
        right_l.addWidget(self._snap_box, 1)
        self._cols.addWidget(right)

        self._cols.setStretchFactor(0, 1)
        self._cols.setStretchFactor(1, 2)
        self._cols.setStretchFactor(2, 1)
        # Default splitter sizes came from sizeHints: rails collapsed
        # to ~110px and clipped their text at 1024. Seed proportions.
        self._cols.setChildrenCollapsible(False)
        for i, w in enumerate((230, 520, 230)):
            self._cols.widget(i).setMinimumWidth(170 if i != 1 else 300)
        self._cols.setSizes([230, 520, 230])

        # Auto-refresh (Tkinter: after(4000, _live_tick)).
        self._timer = QTimer(self)
        self._timer.setInterval(10_000)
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

    def _open_trade_center(self):
        """Open the Trade Center for pick trading.

        The draft screen's war room doesn't handle pick trades; the
        Trade Center is the real trade flow. When the user's next pick
        can be resolved, it is preloaded into the "You give" side.
        """
        self._navigate("trades")
        pick_id = self._next_pick_id()
        if not pick_id:
            return
        try:
            screen = self.main_window._screens.get("trades")
        except Exception:
            screen = None
        if screen is None:
            return
        widget = screen.widget() if hasattr(screen, "widget") else screen
        # Public deep-link API (B NEW-2): route staging through
        # TradesScreen.preload_give_asset instead of poking _give_picks
        # and hand-rolling the render pipeline.
        fn = getattr(widget, "preload_give_asset", None)
        if not callable(fn):
            return
        try:
            fn(str(pick_id))
        except Exception:
            pass

    def _next_pick_id(self):
        """ID of the user's next unmade draft pick, or None.

        Maps the draft board's overall pick number to the pick object
        in the user's ``draft_picks`` for the draft year.
        """
        try:
            from .draft import get_draft_state
            st = get_draft_state(self.game) or {}
        except Exception:
            return None
        ups = st.get("user_picks") or []
        if not ups:
            return None
        overall = int(ups[0])
        year = st.get("year")
        # Round from overall: 32 picks per round.
        rnd = (overall - 1) // 32 + 1
        gm = getattr(self.game, "game_manager", None) or self.game
        team = getattr(gm, "user_team", None)
        if team is None:
            return None
        try:
            by_year = dict(getattr(team, "draft_picks", None) or {})
            picks = list(by_year.get(year) or by_year.get(str(year)) or [])
        except Exception:
            return None
        for pk in picks:
            try:
                if int(getattr(pk, "round", -1) or -1) == rnd:
                    return str(getattr(pk, "id", "") or "")
            except Exception:
                continue
        return None

    @staticmethod
    def _clear(layout):
        clear_layout(layout)

    def _auto_refresh(self):
        # The wire streams live while the draft runs. Guard against the
        # screen being destroyed while the timer fires.
        try:
            self.refresh()
        except Exception:
            pass

    def _draft_active(self):
        """Meaningful when draft week is on or a draft session is live."""
        try:
            from .draft import get_draft_state
            if bool(get_draft_state(self.game).get("active")):
                return True
        except Exception:
            pass
        # A generated prospect class existing in September does NOT
        # make it draft day (footage: fake EVENT DAY hub all
        # preseason). Only a live session or draft week counts.
        # Draft week fallback (Tkinter: is_draft_day June 23-25, buzz
        # window June 20-25).
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            d = getattr(gm, "current_date", None)
            if d is not None and getattr(d, "month", 0) == 6 \
                    and 20 <= getattr(d, "day", 0) <= 25:
                return True
        except Exception:
            pass
        return False

    def _clock_data(self):
        """(team, pickinfo) for the on-the-clock panel."""
        try:
            from .draft import get_draft_state
            st = get_draft_state(self.game) or {}
        except Exception:
            st = {}
        if not st.get("active"):
            gm = getattr(self.game, "game_manager", None) or self.game
            team = safe_call(lambda: getattr(gm.user_team, "team_name", ""),
                               context="draft_central/get_user_team_name") \
                or "Your team"
            return (team,
                    "Your war room is ready — open the draft board to "
                    "make your picks.")
        cur = st.get("current_overall", 0) or 0
        owner = ""
        try:
            for b in (st.get("board") or []):
                if int(b.get("overall", -1)) == int(cur):
                    owner = str(b.get("owner", "") or "")
                    break
        except Exception:
            pass
        made = st.get("made_count", 0) or 0
        total = st.get("total_slots", 0) or 0
        info = f"Pick #{cur} of {total} · {made} made"
        ups = st.get("user_picks") or []
        if ups:
            info += f" · your next: #{ups[0]}"
        return (owner or "Draft in progress", info)

    def _prospect_rows(self, n=6):
        try:
            from .draft import available_prospects
            return (available_prospects(self.game) or [])[:n]
        except Exception:
            return []

    def _wire_lines(self):
        """Pick-by-pick wire from the live draft board; buzz when empty."""
        lines = []
        try:
            from .draft import get_draft_state
            st = get_draft_state(self.game) or {}
            for b in (st.get("board") or []):
                try:
                    if not b.get("made"):
                        continue
                    rec = b.get("prospect") or {}
                    pname = str(rec.get("name") or "?")
                    team = str(b.get("team") or b.get("owner") or "?")
                    lines.append(f"Pick #{b.get('overall')}: {team} "
                                 f"select {pname}")
                except Exception:
                    continue
            lines = lines[-30:]
        except Exception:
            lines = []
        if not lines:
            # Board, not buzz: the wire duplicated the buzz ticker
            # (buzz = board). Show who picks next instead.
            lines = ["No picks made yet. Next on the board:"]
            try:
                from .draft import get_draft_state
                st = get_draft_state(self.game) or {}
                for b in [b for b in (st.get("board") or [])
                          if not b.get("made")][:8]:
                    lines.append(
                        f"Pick #{b.get('overall')}: "
                        f"{b.get('owner') or b.get('team') or '?'}")
                ups = st.get("user_picks") or []
                if ups:
                    lines.append(f"Your next pick: #{ups[0]}")
            except Exception:
                pass
            if len(lines) == 1:
                lines.append("Open the Draft Board to run your war room.")
        return lines

    def _deals_lines(self):
        try:
            from .draft import trade_feed
            deals = trade_feed(self.game) or []
        except Exception:
            deals = []
        if not deals:
            return ["No draft-day trades yet.",
                    "Pick swaps will be tracked here as they happen."]
        out = []
        for d in deals[:8]:
            text = d.get("text") if isinstance(d, dict) else str(d)
            if text:
                out.append(f"• {text}")
        return out or ["No draft-day trades yet."]

    def _snapshot_rows(self):
        prosp = self._prospect_rows(1000)
        if not prosp:
            return [("Prospects", "—")]
        from collections import Counter
        pos = Counter((p.get("position") or "?") for p in prosp)
        top3 = ", ".join(f"{k}: {v}" for k, v in pos.most_common(3))
        return [("Remaining prospects", str(len(prosp))),
                ("Top positions", top3 or "—"),
                ("Rounds", "7")]

    # ------------------------------------------------------------------
    # refresh
    # ------------------------------------------------------------------
    def refresh(self):
        active = self._draft_active()
        self._empty.setVisible(False)  # hero carries this copy now
        if hasattr(self, "_preview_host"):
            self._preview_host.setVisible(not active)
            if not active:
                self._render_preview()
        self._cols.setVisible(active)
        self._kicker.setText("PUCK DYNASTY · EVENT DAY" if active
                             else "PUCK DYNASTY · DRAFT PREVIEW")
        self._btn_trade.setEnabled(active)
        self._btn_trade.setToolTip(
            "Open the Trade Center to shop this pick" if active else
            "Pick trading opens on draft day")
        if active:
            self._tagline.setText(
                "Seven rounds. 224 picks. One future. Follow every "
                "selection live.")
            self._render_clock()
            self._render_prospects()
            self._render_wire()
            self._render_deals()
            self._render_snapshot()
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._tagline.setText(
                "DRAFT PREVIEW — needs, holes and the class to scout "
                "until June 23-25.")
            self._timer.stop()


    # -- preseason preview (fills the screen, real data only) ----------
    def _dense_panel(self, title, rows, accent):
        frame = QFrame(); frame.setObjectName("panel")
        frame.setStyleSheet(
            f"QFrame#panel {{ border-top: 3px solid {accent}; }}")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 8, 12, 10); lay.setSpacing(2)
        head = QLabel(str(title).upper()); head.setObjectName("panel-title")
        lay.addWidget(head)
        for row in rows or [("—", "")]:
            left, right = (list(row) + [""])[:2] if isinstance(
                row, (tuple, list)) else (row, "")
            h = QHBoxLayout(); h.setSpacing(8)
            ll = QLabel(str(left)); style_text(ll, "text_soft", 14)
            ll.setWordWrap(True); ll.setMinimumHeight(28)
            h.addWidget(ll, 1)
            if str(right) != "":
                rl = QLabel(str(right)); style_text(rl, "text_strong", 14, 700)
                rl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                h.addWidget(rl)
            lay.addLayout(h)
        lay.addStretch()
        return frame

    def _render_preview(self):
        from collections import Counter
        from PySide6.QtWidgets import QGridLayout
        from .base import (clear_layout, context_panels, soul_hero,
                           team_accent, top_player_rows)
        from .draft import available_prospects
        clear_layout(self._preview_lay)
        accent = team_accent(self.game)
        cls = available_prospects(self.game)
        gm = getattr(self.game, "game_manager", None) or self.game
        team = getattr(gm, "user_team", None)
        capital = {}
        try:
            for year, picks in dict(
                    getattr(team, "draft_picks", None) or {}).items():
                rows = sorted(int(getattr(pk, "round", 0) or 0)
                              for pk in list(picks or []))
                if rows:
                    capital[str(year)] = rows
        except Exception:
            pass
        n_picks = sum(len(v) for v in capital.values())
        self._preview_lay.addWidget(soul_hero(
            "Draft preview — not draft day",
            "The entry draft runs June 23–25. Until then: your needs "
            "board, your pick capital, and the class to scout.",
            [("Draft class", f"{len(cls)} prospects" if cls else "—"),
             ("Your picks", str(n_picks)),
             ("Top of class", cls[0]["name"] if cls else "—"),
             ("Draft day", "June 23–25")], accent))
        class_rows = [
            (f"#{i} {c['name']} ({c['position']})",
             f"{c.get('ovr_text') or c['overall']} · POT "
             f"{c.get('pot_text') or c.get('potential') or '—'}")
            for i, c in enumerate(cls[:12], 1)] or [
            ("No draft class generated yet", "")]
        cap_rows = [(f"{y} · Round {r}", "your own")
                    for y in sorted(capital) for r in capital[y][:7]][:11]
        cap_rows.append(("Total picks", str(n_picks)))
        ctx = context_panels(self.game, context="draft_central")
        mgr = context_panels(self.game, context="manager")
        pos_counts = Counter(c["position"] for c in cls)
        snap = [(f"{pos} in class", str(n))
                for pos, n in pos_counts.most_common()]
        panels = [
            ("Top of the class (scout belief)", class_rows),
            ("Your pick capital", cap_rows or [("No picks on file", "")]),
            ("Needs + holes opening up",
             (list(ctx[0][1]) + list(ctx[1][1]))[:12] if len(ctx) > 1
             else []),
            ("Age curve + class snapshot",
             ((list(ctx[2][1]) if len(ctx) > 2 else []) + snap)[:12]),
            ("Young core to build around", top_player_rows(self.game, 12)),
            ("Watch list + rivals",
             ((list(mgr[0][1]) if mgr else []) +
              (list(mgr[1][1]) if len(mgr) > 1 else []))[:12]),
        ]
        grid = QGridLayout(); grid.setSpacing(8)
        for i, (t, rows) in enumerate(panels):
            grid.addWidget(self._dense_panel(t, rows, accent),
                           i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        grid.setRowStretch(0, 1); grid.setRowStretch(1, 1)
        self._preview_lay.addLayout(grid, 1)
        btns = QHBoxLayout(); btns.setSpacing(8)
        for label, target in (("War room →", "draft"),
                              ("Scouting →", "scouting"),
                              ("Shortlist →", "shortlist"),
                              ("Lottery odds →", "lottery")):
            b = QPushButton(label)
            b.clicked.connect(
                lambda _=False, t=target: self._navigate(t))
            btns.addWidget(b)
        btns.addStretch()
        self._preview_lay.addLayout(btns)

    # ------------------------------------------------------------------
    # render sections
    # ------------------------------------------------------------------
    def _render_clock(self):
        self._clear(self._clock_list)
        team, info = self._clock_data()
        t = QLabel(team)
        style_text(t, "text", 16, "bold")
        t.setWordWrap(True)
        self._clock_list.addWidget(t)
        i = QLabel(info)
        style_text(i, "muted", 12)
        i.setWordWrap(True)
        self._clock_list.addWidget(i)

    def _render_prospects(self):
        self._clear(self._prosp_list)
        cards = self._prospect_rows(6)
        if not cards:
            note = QLabel("No draft class generated yet.")
            style_text(note, "muted", 13)
            self._prosp_list.addWidget(note)
            return
        for rank, p in enumerate(cards, 1):
            frame = QFrame()
            frame.setObjectName("tile")
            fl = QVBoxLayout(frame)
            fl.setSpacing(4)
            top = QHBoxLayout()
            r = QLabel(f"#{rank}")
            style_text(r, "gold", None, "bold")
            top.addWidget(r)
            name = QLabel(str(p.get("name") or "?"))
            style_text(name, None, 14, "bold")
            name.setWordWrap(True)
            top.addWidget(name, 1)
            top.addWidget(pos_pill(p.get("position") or "?"))
            meta = QLabel(f"Age {p.get('age') or '?'} · "
                          f"OVR {p.get('ovr_text') or '?'} (scout est.)")
            style_text(meta, "muted", 12)
            top.addWidget(meta)
            fl.addLayout(top)

            mid = QHBoxLayout()
            pot = QLabel(f"POT {p.get('pot_text') or p.get('potential') or '—'}")
            style_text(pot, "accent_light", 12, "bold")
            mid.addWidget(pot)
            fl.addLayout(mid)

            bot = QHBoxLayout()
            war = QPushButton("War room")
            war.setObjectName("primary-btn")
            war.clicked.connect(lambda _=False: self._navigate("draft"))
            bot.addWidget(war)
            fl.addLayout(bot)
            self._prosp_list.addWidget(frame)

    def _render_wire(self):
        self._clear(self._wire_list)
        for line in self._wire_lines():
            lbl = QLabel(line if line else " ")
            lbl.setWordWrap(True)
            style_text(lbl, "text_soft", 13)
            self._wire_list.addWidget(lbl)

    def _render_deals(self):
        self._clear(self._deals_list)
        for line in self._deals_lines():
            lbl = QLabel(line if line else " ")
            lbl.setWordWrap(True)
            style_text(lbl, "text_soft", 13)
            self._deals_list.addWidget(lbl)

    def _render_snapshot(self):
        self._clear(self._snap_list)
        for label, value in self._snapshot_rows():
            row = QHBoxLayout()
            lab = QLabel(label)
            style_text(lab, "muted", 13)
            row.addWidget(lab, 1)
            v = QLabel(value)
            style_text(v, "gold", 13, "bold")
            v.setWordWrap(True)
            v.setAlignment(Qt.AlignRight)
            row.addWidget(v, 1)
            wrap = QWidget()
            wrap.setLayout(row)
            self._snap_list.addWidget(wrap)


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
