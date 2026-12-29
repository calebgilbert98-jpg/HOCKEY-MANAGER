"""Club Finances tab (Item 4): the money screen inside Finances.

Dense by design (EHM rule: everything on one screen): cash/profit/
attendance/board-room tiles, season P&L vs forecast, board budgets,
market/arena/sponsorship, ticket + concessions pricing controls with
a live demand preview, last home gate, season history, and the full
league money table. All numbers come from club_finances -- this tab
only renders and applies pricing decisions through set_pricing().
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDoubleSpinBox, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLayout, QPushButton, QScrollArea, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text
from .spice import apply_table_spice, sparkline_panel


def _money(v):
    try:
        v = int(v or 0)
    except Exception:
        return "--"
    sign = "-" if v < 0 else ""
    v = abs(v)
    if v >= 1_000_000:
        return f"{sign}${v / 1_000_000:.1f}M"
    if v >= 1_000:
        return f"{sign}${v / 1_000:.0f}K"
    return f"{sign}${v:,}"


def _table(columns, rows, height=None):
    tbl = QTableWidget()
    tbl.setColumnCount(len(columns))
    tbl.setHorizontalHeaderLabels(columns)
    from .base import fill_people_table
    fill_people_table(tbl, rows)
    tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
    tbl.setSelectionBehavior(QTableWidget.SelectRows)
    tbl.setEditTriggers(QTableWidget.NoEditTriggers)
    apply_table_spice(tbl)
    tbl.verticalHeader().setVisible(False)
    tbl.verticalHeader().setDefaultSectionSize(30)
    if height:
        tbl.setMaximumHeight(height)
        tbl.setMinimumHeight(height)
    return tbl


def _set_rows(tbl, rows):
    from .base import fill_people_table
    fill_people_table(tbl, rows)


def _kv(pairs):
    return _table(["Item", "Value"], pairs,
                  height=30 * (len(pairs) + 1) + 6)


class ClubFinancesTab(QWidget):
    def __init__(self, game, parent=None):
        super().__init__(parent)
        self.game = game
        self._team = None
        self._fin = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        self._l = QVBoxLayout(body)
        # SetMinimumSize: body minimum tracks content so the scroll
        # area sizes it past the viewport on the first layout pass;
        # without it Pricing Decisions collapsed/overlapped on the
        # first frame (hub cycle1), same class as tactics/staff.
        self._l.setSizeConstraint(QLayout.SetMinimumSize)
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self._build()

    # -- layout ------------------------------------------------------
    def _build(self):
        # Tiles
        tiles = QHBoxLayout()
        self._tiles = {}
        for name, key in (("Cash Balance", "cash"),
                          ("Season Profit", "profit"),
                          ("Revenue", "revenue"),
                          ("Expenses", "expenses"),
                          ("Avg Attendance", "attendance"),
                          ("Board Room", "room")):
            box = QGroupBox(name)
            bl = QVBoxLayout(box)
            v = QLabel("--")
            style_text(v, None, 18, 700)
            bl.addWidget(v)
            sub = QLabel("")
            style_text(sub, "faint", 11)
            sub.setWordWrap(True)
            bl.addWidget(sub)
            tiles.addWidget(box, 1)
            self._tiles[key] = (v, sub)
        self._l.addLayout(tiles)

        mid = QHBoxLayout()
        # Left: P&L vs forecast
        pl_box = QGroupBox("Season Profit && Loss (actual vs forecast)")
        pl_l = QVBoxLayout(pl_box)
        self._pl_table = _table(["Line", "Season", "Forecast"], [])
        pl_l.addWidget(self._pl_table)
        mid.addWidget(pl_box, 3)

        # Right column
        right = QVBoxLayout()
        board_box = QGroupBox("Board Budgets && Market")
        self._board_l = QVBoxLayout(board_box)
        right.addWidget(board_box)

        price_box = QGroupBox("Pricing Decisions")
        pr = QVBoxLayout(price_box)
        self._fair_lbl = QLabel("")
        self._fair_lbl.setWordWrap(True)
        style_text(self._fair_lbl, "faint", 11)
        pr.addWidget(self._fair_lbl)
        row = QHBoxLayout()
        row.addWidget(QLabel("Avg ticket $"))
        self._price_spin = QDoubleSpinBox()
        self._price_spin.setRange(15.0, 400.0)
        self._price_spin.setDecimals(2)
        self._price_spin.setSingleStep(1.0)
        self._price_spin.valueChanged.connect(self._preview)
        row.addWidget(self._price_spin)
        row.addWidget(QLabel("Concessions x"))
        self._conc_spin = QDoubleSpinBox()
        self._conc_spin.setRange(0.60, 1.60)
        self._conc_spin.setDecimals(2)
        self._conc_spin.setSingleStep(0.05)
        self._conc_spin.valueChanged.connect(self._preview)
        row.addWidget(self._conc_spin)
        pr.addLayout(row)
        self._preview_lbl = QLabel("")
        self._preview_lbl.setWordWrap(True)
        pr.addWidget(self._preview_lbl)
        self._apply_btn = QPushButton("Apply Pricing")
        self._apply_btn.setObjectName("primary-btn")
        self._apply_btn.setCursor(Qt.PointingHandCursor)
        self._apply_btn.clicked.connect(self._apply_pricing)
        pr.addWidget(self._apply_btn)
        self._price_result = QLabel("")
        self._price_result.setWordWrap(True)
        style_text(self._price_result, "faint", 11)
        pr.addWidget(self._price_result)
        right.addWidget(price_box)

        sponsor_box = QGroupBox("Sponsorship, Media && Last Gate")
        self._sponsor_l = QVBoxLayout(sponsor_box)
        right.addWidget(sponsor_box)

        hist_box = QGroupBox("Season History")
        hl = QVBoxLayout(hist_box)
        self._hist_spark_host = QWidget()
        self._hist_spark_lay = QVBoxLayout(self._hist_spark_host)
        self._hist_spark_lay.setContentsMargins(0, 0, 0, 0)
        hl.addWidget(self._hist_spark_host)
        self._hist_table = _table(
            ["Season", "Revenue", "Expenses", "Profit", "Avg Att"], [],
            height=22 * 6 + 6)
        hl.addWidget(self._hist_table)
        right.addWidget(hist_box)
        right.addStretch()
        mid.addLayout(right, 2)
        self._l.addLayout(mid)

        league_box = QGroupBox("League Money Table (all clubs)")
        ll = QVBoxLayout(league_box)
        self._league_table = _table(
            ["Club", "Market", "Ticket", "Fill", "Revenue", "Profit",
             "Cash", "Board Budget", "Board Room", "Sponsor/yr"], [],
            height=300)
        self._league_table.setSortingEnabled(True)
        ll.addWidget(self._league_table)
        self._l.addWidget(league_box)

    # -- data --------------------------------------------------------
    def _gm(self):
        gm = safe_call(lambda: getattr(self.game, "game_manager", None),
                       context="club_finances/gm")
        return gm if gm is not None else self.game

    def refresh(self, team):
        self._team = team
        if team is None:
            return
        try:
            import club_finances as cf
        except Exception:
            return
        gm = self._gm()
        league = safe_call(lambda: getattr(gm, "league", None),
                           context="club_finances/league")
        fin = cf.ensure_finances(team, league)
        if fin is None:
            self._tiles["cash"][0].setText("Farm club")
            return
        self._fin = fin
        s = cf.season_summary(team, fin)
        fc = cf.forecast(team, fin)
        room = cf.board_room(team)
        fair = cf.fair_ticket_price(team, fin)
        capacity = int(fin.get("capacity") or 0)
        fill = (s["avg_attendance"] / capacity) if capacity else 0.0

        t = self._tiles
        for _key, _val in (("cash", s["cash"]), ("profit", s["profit"]),
                           ("room", room or 0)):
            style_text(t[_key][0],
                       "danger" if _val < 0 else "good", 18, 900)
        style_text(t["attendance"][0],
                   "good" if fill >= 0.9 else "warn2" if fill >= 0.7
                   else "danger", 18, 900)
        t["cash"][0].setText(_money(s["cash"]))
        t["cash"][1].setText("overdrawn -- interest + board pressure"
                             if s["cash"] < 0 else "owner cash on hand")
        t["profit"][0].setText(_money(s["profit"]))
        t["profit"][1].setText(
            f"full-season forecast {_money(fc['revenue_total'] - fc['nonplayer_total'] - int(getattr(team, 'player_budget', 0) or 0))} at board payroll")
        t["revenue"][0].setText(_money(s["revenue_total"]))
        t["revenue"][1].setText(f"forecast {_money(fc['revenue_total'])}")
        t["expenses"][0].setText(_money(s["expenses_total"]))
        t["expenses"][1].setText(
            f"non-player forecast {_money(fc['nonplayer_total'])}")
        t["attendance"][0].setText(
            f"{s['avg_attendance']:,}" if s["avg_attendance"] else "--")
        t["attendance"][1].setText(
            f"{fill:.0%} of {capacity:,} · {s['sellouts']} sellouts · "
            f"{s['home_games']} home games")
        t["room"][0].setText(_money(room) if room is not None else "--")
        t["room"][1].setText(
            "player cash the board still allows" if (room or 0) >= 0
            else "OVER board budget -- additions blocked")

        # P&L rows
        rev_labels = [("gate", "Gate receipts (net of pool)"),
                      ("concessions", "Concessions & merch margin"),
                      ("sponsorship", "Sponsorship"),
                      ("local_media", "Local media"),
                      ("central_media", "Central media (equal share)"),
                      ("merch", "Merchandise"),
                      ("revenue_sharing", "Revenue sharing")]
        exp_labels = [("player_payroll", "Player payroll (cash)"),
                      ("staff_payroll", "Staff payroll"),
                      ("arena_ops", "Arena operations"),
                      ("travel", "Travel"),
                      ("admin_marketing", "Admin & marketing"),
                      ("league_dues", "League dues & insurance"),
                      ("interest", "Interest")]
        rows = []
        for k, label in rev_labels:
            rows.append([label, _money(s["revenue"].get(k)),
                         _money(fc["revenue"].get(k))])
        rows.append(["TOTAL REVENUE", _money(s["revenue_total"]),
                     _money(fc["revenue_total"])])
        for k, label in exp_labels:
            forecast_v = fc["nonplayer_expenses"].get(k)
            rows.append([label, _money(s["expenses"].get(k)),
                         _money(forecast_v) if forecast_v is not None
                         else "board budget"])
        rows.append(["TOTAL EXPENSES", _money(s["expenses_total"]), "--"])
        rows.append(["PROFIT / (LOSS)", _money(s["profit"]), "--"])
        _set_rows(self._pl_table, rows)

        # Board & market
        board = fin.get("board") or {}
        try:
            committed = int(team.organizational_cash())
        except Exception:
            committed = 0
        try:
            staff_paid = int(team.staff_payroll())
        except Exception:
            staff_paid = 0
        sent = safe_call(lambda: __import__("fan_sentiment")
                         .get_fan_sentiment(
                             team, getattr(gm, "current_date", None)),
                         60.0, context="club_finances/sentiment")
        sent_label = safe_call(
            lambda: __import__("fan_sentiment").sentiment_label(sent),
            "", context="club_finances/sentiment_label")
        self._clear(self._board_l)
        self._board_l.addWidget(_kv([
            ("Market / arena",
             f"{cf.market_tier(fin['market'])} ({fin['market']:.2f}) · "
             f"{capacity:,} seats"),
            ("Board player budget",
             f"{_money(getattr(team, 'player_budget', 0))} "
             f"(reserve {_money(board.get('reserve_target'))})"),
            ("Committed / room",
             f"{_money(committed)} / {_money(room)} "
             f"(bonuses {_money(getattr(team, 'bonus_spent', 0))})"),
            ("Staff budget / payroll",
             f"{_money(getattr(team, 'staff_budget', 0))} / "
             f"{_money(staff_paid)}"),
            ("Board confidence / fans",
             f"{float(getattr(team, 'board_confidence', 70) or 70):.0f}/100"
             f" · sentiment {sent:.0f}/100 ({sent_label})"),
        ]))

        # Pricing controls (don't fight the user's typing on refresh
        # unless values actually changed underneath)
        for spin, val in ((self._price_spin,
                           float(fin.get("ticket_price") or fair)),
                          (self._conc_spin,
                           float(fin.get("concessions_index") or 1.0))):
            if abs(spin.value() - val) > 0.005:
                spin.blockSignals(True)
                spin.setValue(val)
                spin.blockSignals(False)
        self._fair_lbl.setText(
            f"Fair price for this market: ${fair:.2f}. Above it, seats "
            f"empty and fans sour; below it, the building fills and "
            f"the crowd gets louder. AI clubs re-price monthly.")
        self._preview()

        # Sponsorship / media / last gate
        sponsor = fin.get("sponsorship") or {}
        last = fin.get("last_gate") or {}
        self._clear(self._sponsor_l)
        pairs = [
            ("Sponsor", str(sponsor.get("sponsor", "--"))),
            ("Sponsorship / yr", _money(sponsor.get("annual"))),
            ("Sponsor years left", str(sponsor.get("years_left", "--"))),
            ("Local media / yr", _money(fin.get("local_media_annual"))),
            ("Central media / yr",
             _money(fc["revenue"].get("central_media"))),
        ]
        if last:
            pairs += [
                ("Last home gate",
                 f"{last.get('date', '')} vs {last.get('opponent', '')}"),
                ("Attendance",
                 f"{int(last.get('attendance') or 0):,} "
                 f"({float(last.get('fill') or 0):.0%})"),
                ("Gate + concessions",
                 _money(int(last.get("gate") or 0)
                        + int(last.get("concessions") or 0))),
            ]
        self._sponsor_l.addWidget(_kv(pairs))

        # History
        hist = list(fin.get("history") or [])[-5:]
        try:
            from .base import clear_layout as _clear_lay
            _clear_lay(self._hist_spark_lay)
            _spark = sparkline_panel(
                "Profit by season (recorded history)",
                [h.get("profit") or 0 for h in hist],
                labels=[str(h.get("season", "")) for h in hist],
                fmt=_money,
                team_name=getattr(team, "team_name", "") or "")
            if _spark is not None:
                self._hist_spark_lay.addWidget(_spark)
        except Exception:
            pass
        _set_rows(self._hist_table, [
            [h.get("season"), _money(h.get("revenue_total")),
             _money(h.get("expenses_total")), _money(h.get("profit")),
             f"{int(h.get('avg_attendance') or 0):,}"] for h in hist])

        # League table
        rows = []
        for r in cf.league_table(league):
            rows.append([
                r["team"], f"{r['tier'].split()[0]} {r['market']:.2f}",
                f"${r['ticket_price']:.0f}",
                f"{r['fill']:.0%}" if r["fill"] else "--",
                _money(r["revenue_total"]), _money(r["profit"]),
                _money(r["cash"]), _money(r["player_budget"]),
                _money(r["board_room"]),
                _money(r["sponsorship_annual"])])
        self._league_table.setSortingEnabled(False)
        _set_rows(self._league_table, rows)
        try:
            from .spice import team_disc_icon as _team_icon
            from PySide6.QtGui import QColor as _QColor
            _mine = getattr(team, "team_name", "")
            for _r, _row in enumerate(rows):
                _item = self._league_table.item(_r, 0)
                if _item is not None:
                    _ic = _team_icon(_row[0], 24)
                    if _ic is not None:
                        _item.setIcon(_ic)
                    if _row[0] == _mine:
                        from PySide6.QtGui import QBrush as _QB
                        for _c in range(self._league_table.columnCount()):
                            _ci = self._league_table.item(_r, _c)
                            if _ci is not None:
                                _ci.setBackground(_QB(_QColor(
                                    TOKENS["selection"])))
                for _c in (5, 6, 8):  # Profit / Cash / Board Room
                    _ci = self._league_table.item(_r, _c)
                    if _ci is not None:
                        _ci.setForeground(_QColor(
                            TOKENS["danger"]
                            if str(_row[_c]).startswith("-")
                            else TOKENS["good_light"]))
        except Exception:
            pass
        self._league_table.setSortingEnabled(True)

    def _preview(self):
        team, fin = self._team, self._fin
        if team is None or fin is None:
            return
        try:
            import club_finances as cf
            price = self._price_spin.value()
            fill = cf.expected_fill(team, price=price)
            capacity = int(fin.get("capacity") or 0)
            att = int(capacity * fill)
            gate = int(att * price * 0.88)
            conc = int(att * 30.0 * (self._conc_spin.value() ** 0.65)
                       * 0.55)
            fair = cf.fair_ticket_price(team, fin)
            ratio = price / fair if fair else 1.0
            mood = ("fans will call it a gouge" if ratio > 1.25 else
                    "fans will grumble" if ratio > 1.15 else
                    "fans will love it" if ratio < 0.90 else
                    "fans will accept it")
            self._preview_lbl.setText(
                f"At ${price:.2f}: expect {att:,} fans ({fill:.0%} full), "
                f"~{_money(gate + conc)} gate+concessions per home game "
                f"(~{_money((gate + conc) * 41)} over 41), and {mood}.")
        except Exception:
            self._preview_lbl.setText("")

    def _apply_pricing(self):
        team = self._team
        if team is None:
            return
        try:
            import club_finances as cf
            gm = self._gm()
            result = cf.set_pricing(
                team, self._price_spin.value(), self._conc_spin.value(),
                when=getattr(gm, "current_date", None), source="user")
            delta = result.get("sentiment_delta", 0)
            self._price_result.setText(
                f"Applied: tickets ${result['ticket_price']:.2f} "
                f"(fair ${result['fair_price']:.2f}), concessions "
                f"x{result['concessions_index']:.2f}. Fan sentiment "
                f"{delta:+.1f}. Takes effect next home game; next "
                f"season's board budget reads the new forecast.")
            self.refresh(team)
        except Exception as exc:
            self._price_result.setText(f"Pricing failed: {exc}")

    @staticmethod
    def _clear(layout):
        while layout.count():
            child = layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()  # film-review: visible orphan becomes white top-level window
                w.setParent(None)
