"""Finances screen: salary-cap dashboard, future-season projections, the 5
desktop financial reports, management recommendations + quick actions,
contracts view with filters, cap-position breakdown, and the buyout
calculator.

Native port of the web UI finances screen
(web_ui/templates/finances.html + web_ui/screens/finances.py +
web_ui/static/js/finances.js). Calls the game object DIRECTLY --
no Flask/HTTP, no command queue, no JSON.

Game methods used (all real, same as the web bridge called):
  - game manager / game.user_team, game.league.season_year
  - salary_cap_system: cap_breakdown, cap_space, total_cap_charge,
    BURY_THRESHOLD, SALARY_CAP_FLOOR, DEFAULT_CAP
  - windows.buyout_schedule(player)                    (real NHL buyout math)
  - buyout_window.execute_buyout(league, team, player)  (the single mutation)
  - transaction_windows.check_window("buyout", current_date)
  - game._validate_contract_terms / game.handle_contract_offer /
    game.send_email_to_user (auto-negotiate quick action)
"""

from native_ui.safe import safe_call

from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QLineEdit,
    QFrame, QGridLayout, QGroupBox, QTabWidget, QTableWidget, QProgressBar,
    QMessageBox, QScrollArea, QWidget, QHeaderView, QSplitter,
)
from PySide6.QtCore import Qt

from .base import BaseScreen, clear_layout
from .history_book import bar, man_row
from .spice import apply_table_spice, gauge_colour, style_gauge
from native_ui.dialogs import modal
from native_ui.theme import style_text


# ---------------------------------------------------------------------------
# generic helpers (same conventions as native_ui/screens/contracts.py)
# ---------------------------------------------------------------------------

def _fmt_money(v):
    try:
        v = int(v or 0)
    except Exception:
        return "--"
    sign = "-" if v < 0 else ""
    v = abs(v)
    if v >= 1_000_000:
        return f"{sign}${v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"{sign}${v / 1_000:.0f}K"
    return f"{sign}${v:,}"


def _pid(p):
    return str(safe_call(lambda: getattr(p, "id", id(p)), "", context="finances/get_id"))


_POSITION_ABBR = {
    "CENTER": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
    "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD",
    "DEFENSE": "D", "GOALIE": "G",
    "C": "C", "LW": "LW", "RW": "RW", "LD": "LD", "RD": "RD", "G": "G",
}


def _clean_position(pos):
    try:
        s = str(pos or "")
        if "." in s:
            s = s.split(".")[-1]
        s = s.strip().upper()
        return _POSITION_ABBR.get(s, s or "?")
    except Exception:
        return "?"


def _pos_str(p):
    """Enum-safe position string: PlayerPosition -> 'RW', never raw enum."""
    pos = safe_call(lambda: getattr(p, "primary_position", ""), "", context="finances/get_primary_position")
    return _clean_position(getattr(pos, "value", pos))


def _player_ovr(p):
    try:
        fn = getattr(p, "overall_rating", None)
        if callable(fn):
            v = fn()
            if v:
                return int(v)
        v = getattr(p, "overall", None)
        if v:
            return int(v)
    except Exception:
        pass
    return 0


def _player_name(p):
    return safe_call(lambda: getattr(p, "full_name", "?"), "?", context="finances/get_full_name")


def _resolve_gm(game):
    gm = safe_call(lambda: getattr(game, "game_manager", None), context="finances/get_game_manager")
    return gm if gm is not None else game


def _user_team(game):
    gm = _resolve_gm(game)
    return safe_call(lambda: gm.user_team, context="finances/load_user_team") or safe_call(lambda: game.user_team, context="finances/load_user_team")


def _season_year(game):
    gm = _resolve_gm(game)
    return safe_call(
        lambda: int(getattr(getattr(gm, "league", None), "season_year", 0)
                    or 0), 0, context="finances/get_league")


# ---------------------------------------------------------------------------
# contract helpers (ported from web_ui/screens/finances.py)
# ---------------------------------------------------------------------------

def _contract_salary(p):
    c = safe_call(lambda: getattr(p, "contract", None), context="finances/get_contract")
    s = safe_call(lambda: int(getattr(c, "salary", 0) or 0), 0, context="finances/get_salary")
    if s <= 0:
        s = safe_call(lambda: int(getattr(p, "salary", 0) or 0), 0, context="finances/get_salary")
    return max(0, s)


def _contract_years_left(p):
    c = safe_call(lambda: getattr(p, "contract", None), context="finances/get_contract")
    y = safe_call(lambda: getattr(c, "years_remaining", None), context="finances/get_years_remaining")
    if y is None:
        y = safe_call(lambda: getattr(p, "contract_years", 1), 1, context="finances/get_contract_years")
    return max(0, safe_call(lambda: int(y or 0), 0, context="finances/get_y_or_0"))


def _contract_status(p, years_left):
    """What he is when the deal ends: RFA or UFA by the league's own rule."""
    if years_left <= 1:
        from rfa_system import is_ufa_eligible
        return "UFA" if is_ufa_eligible(p) else "RFA"
    if years_left <= 2:
        return "Next summer"
    return "Long-term"


def _estimate_ask(p):
    """What his agent would ask, from the same estimate the offer screen
    shows."""
    from .contracts import _extension_estimate
    return int(_extension_estimate(
        p, None, getattr(p, "current_team", None))["aav_estimate"])


def _player_cap_hit(p):
    """Per-player cap hit as the cap system counts it, then .salary."""
    from salary_cap_system import _contract_aav
    hit = safe_call(lambda: int(_contract_aav(p)), None,
                    context="finances/get_retained_amount")
    if hit is not None and hit > 0:
        return max(0, hit)
    return safe_call(lambda: int(getattr(p, "salary", 0) or 0), 0, context="finances/get_salary")


def _floor_for(team):
    """This club's floor: explicit pack floor, else cap-derived.
    The old fixed $78M fallback showed a universe club (cap $60M)
    a floor above its ceiling (PD-11, 2026-12-30)."""
    try:
        from salary_cap_system import salary_floor_for_team
        return int(salary_floor_for_team(team) or 0)
    except Exception:
        return int(getattr(team, "salary_floor", 0) or 78_000_000)


def _cap_charge(team):
    """What the cap counts: salaries plus buried, retained and dead money."""
    from salary_cap_system import total_cap_charge
    return int(total_cap_charge(team))


def _cap_breakdown(team, current_date=None):
    """Cap breakdown dict. Real salary_cap_system.cap_breakdown first,
    sum-of-salaries fallback (same chain as the web endpoint)."""
    try:
        from salary_cap_system import cap_breakdown as _cb
        bd = safe_call(lambda: _cb(team, current_date=current_date), context="finances/get_cb_team")
    except Exception:
        bd = None
    cap = safe_call(lambda: int(getattr(team, "salary_cap", 104_000_000)
                            or 104_000_000), 104_000_000, context="finances/get_salary_cap")
    floor = _floor_for(team)
    roster = safe_call(lambda: list(getattr(team, "roster", None) or []), [], context="finances/load_roster") or []
    sum_hits = safe_call(lambda: sum(_player_cap_hit(p) for p in roster), 0, context="finances/calc_player_cap_hit_p_for_p_in_roster")
    if (not isinstance(bd, dict)
            or (safe_call(lambda: int(bd.get("total", 0) or 0), 0, context="finances/get_total") == 0
                and sum_hits > 0)):
        bd = {
            "cap": cap, "roster": sum_hits, "buried": 0,
            "waivers_shed": 0, "buyouts": 0, "seeded_buyout": 0,
            "seeded_retained": 0, "seeded_overage": 0, "retained": 0,
            "retention_slots": "0/3", "dead_cap": 0, "total": sum_hits,
            "space": cap - sum_hits, "over_cap": (cap - sum_hits) < 0,
            "floor": floor, "floor_space": sum_hits - floor,
            "under_floor": sum_hits < floor,
        }
    return bd or {}


def _cap_status(bd):
    space = safe_call(lambda: int(bd.get("space", 0) or 0), 0, context="finances/get_space")
    cap = safe_call(lambda: int(bd.get("cap", 1) or 1), 1, context="finances/get_cap")
    # Summer window: over the hard cap but under cap+10% is legal
    # until Oct 1 -- status must agree with the gate/signing/AI.
    if bd.get("summer_window") and not bd.get(
            "over_applicable_ceiling", True):
        return "summer"
    if safe_call(lambda: bool(bd.get("over_cap", space < 0)), space < 0, context="finances/get_over_cap"):
        return "over"
    if safe_call(lambda: bool(bd.get("under_floor", False)), False, context="finances/get_under_floor"):
        return "under_floor"
    if cap and space / cap < 0.03:
        return "tight"
    return "comfortable"


def _position_breakdown(team):
    """Desktop calculate_position_breakdown: Goalies / Defense / Forwards."""
    pos = {"Goalies": {"count": 0, "total": 0},
           "Defense": {"count": 0, "total": 0},
           "Forwards": {"count": 0, "total": 0}}
    try:
        from game_classes import PlayerPosition as _PP
    except Exception:
        _PP = None
    roster = safe_call(lambda: list(getattr(team, "roster", None) or []), [], context="finances/load_roster") or []
    for p in roster:
        try:
            s = _contract_salary(p)
            pp = getattr(p, "primary_position", None)
            if _PP is not None and pp == _PP.GOALIE:
                key = "Goalies"
            elif _PP is not None and pp in (
                    _PP.LEFT_DEFENSE, _PP.RIGHT_DEFENSE,
                    getattr(_PP, "DEFENSE", None)):
                key = "Defense"
            else:
                key = "Forwards"
            pos[key]["count"] += 1
            pos[key]["total"] += s
        except Exception:
            continue
    for d in pos.values():
        d["avg"] = d["total"] // d["count"] if d["count"] else 0
    return pos


# ---------------------------------------------------------------------------
# buyout helpers (ported from web_ui/screens/finances.py)
# ---------------------------------------------------------------------------

def _buyout_schedule(p, today=None):
    """(total, annual, byears, rows) via the game's real NHL buyout math."""
    try:
        from buyout_math import buyout_schedule
        return buyout_schedule(p, today)
    except Exception:
        return 0, 0, 0, []


def _buyout_candidate(p, today=None):
    c = safe_call(lambda: getattr(p, "contract", None), context="finances/get_contract")
    if c is None:
        return None
    salary = safe_call(lambda: int(getattr(c, "salary", 0) or 0), 0, context="finances/get_salary")
    from buyout_math import seasons_left
    years = safe_call(lambda: int(seasons_left(p, today)), 0, context="finances/get_years_remaining")
    if salary <= 0 or years <= 0:
        return None
    total, annual, byears, rows = _buyout_schedule(p, today)
    if not rows:
        return None
    return {
        "player": p,
        "name": _player_name(p),
        "position": _pos_str(p),
        "age": safe_call(lambda: int(getattr(p, "age", 0) or 0), 0, context="finances/get_age"),
        "cap_hit": salary,
        "years_left": years,
        "buyout_cost": int(total),
        "annual_dead": int(annual),
        "dead_years": int(byears),
        "schedule": [(int(i), int(hit), int(sav)) for (i, hit, sav) in rows],
        "nmc": safe_call(lambda: bool(getattr(c, "no_movement_clause", False)),
                     False, context="finances/get_no_movement_clause"),
        "ntc": safe_call(lambda: bool(getattr(c, "no_trade_clause", False)),
                     False, context="finances/get_no_trade_clause"),
    }


def _buyout_window_ok(game):
    try:
        import transaction_windows as _tw
        cur = safe_call(lambda: getattr(_resolve_gm(game), "current_date", None), context="finances/get_current_date")
        return _tw.check_window("buyout", cur)
    except Exception as e:
        return False, f"Could not check the buyout window ({e})."


def _years_words(years):
    return "ends this summer" if years <= 1 else f"{years} years left"


def _season_words(year):
    return f"{year}-{(year + 1) % 100:02d}"


# ---------------------------------------------------------------------------
# table helpers
# ---------------------------------------------------------------------------

def _make_table(columns, rows, stretch_last=True):
    tbl = QTableWidget()
    tbl.setColumnCount(len(columns))
    tbl.setHorizontalHeaderLabels(columns)
    from .base import fill_people_table
    fill_people_table(tbl, rows)
    head = tbl.horizontalHeader()
    head.setSectionResizeMode(QHeaderView.Stretch)
    if columns[0] == "Player":          # a name needs more than a number
        tbl._keep_stretch = True
        for c in range(1, len(columns)):
            head.setSectionResizeMode(c, QHeaderView.ResizeToContents)
    tbl.verticalHeader().hide()
    tbl.setSelectionBehavior(QTableWidget.SelectRows)
    tbl.setEditTriggers(QTableWidget.NoEditTriggers)
    apply_table_spice(tbl)
    return tbl


class FinancesScreen(BaseScreen):
    """Salary-cap dashboard + projections, reports, management, contracts,
    cap position, and the buyout calculator."""

    title = "Finances"

    # -- layout ----------------------------------------------------------

    def _build_body(self):
        self._team = None

        # One strip on top of every tab: the cap in a line.
        strip, sl = self._tile()
        nums = QHBoxLayout()
        nums.setSpacing(28)
        self._status_lbl = QLabel("")
        nums.addWidget(self._status_lbl, 1)
        self._hero_vals = {}
        for name, key in (("Payroll", "payroll"), ("Cap room", "space"),
                          ("Salary cap", "cap"),
                          ("Left of the board's money", "board")):
            box = QVBoxLayout()
            box.setSpacing(0)
            v = QLabel("")
            style_text(v, "text_strong", 18, 700)
            t = QLabel(name)
            style_text(t, "muted", 11)
            box.addWidget(v)
            box.addWidget(t)
            nums.addLayout(box)
            self._hero_vals[key] = v
        sl.addLayout(nums)
        self._gauge = QProgressBar()
        self._gauge.setRange(0, 100)
        self._gauge.setTextVisible(False)
        sl.addWidget(self._gauge)
        self._layout.addWidget(strip)

        self._tabs = QTabWidget()
        self._cap_lay = self._scroll_tab("The cap")
        self._build_contracts_tab()
        self._years_lay = self._scroll_tab("Years ahead")
        # Item 4: revenue engine, board budgets, pricing decisions.
        from native_ui.screens.club_finances_tab import ClubFinancesTab
        self._club_fin_tab = ClubFinancesTab(self.game)
        self._tabs.addTab(self._club_fin_tab, "Club money")
        self._build_buyout_section()
        self._fills = [self._load_cap, self._load_contracts,
                       self._load_years,
                       lambda: self._club_fin_tab.refresh(self._team),
                       self._load_buyouts]
        self._stale = set()
        self._tabs.currentChanged.connect(self._fill_tab)
        self._layout.addWidget(self._tabs, 1)

    # -- tabs ------------------------------------------------------------

    @staticmethod
    def _tile(title="", note=""):
        box = QFrame()
        box.setObjectName("tile")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(6)
        for text, tone, px, weight in ((title, "text_strong", 15, 700),
                                       (note, "muted", 12, 400)):
            if text:
                lab = QLabel(text)
                lab.setWordWrap(True)
                style_text(lab, tone, px, weight)
                lay.addWidget(lab)
        return box, lay

    def _scroll_tab(self, title):
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 4, 6, 4)
        lay.setSpacing(12)
        area.setWidget(host)
        self._tabs.addTab(area, title)
        return lay

    def _open_man(self, p):
        show = getattr(self.main_window, "show_player", None)
        if callable(show):
            show(p)

    def _roster(self):
        return safe_call(lambda: list(getattr(self._team, "roster", None)
                                      or []),
                         [], context="finances/load_roster") or []

    def _build_contracts_tab(self):
        page = QWidget()
        l = QVBoxLayout(page)
        ctrls = QHBoxLayout()
        ctrls.addWidget(QLabel("Pos"))
        self._ctr_pos = QComboBox()
        self._ctr_pos.addItems(["All", "C", "LW", "RW", "D", "G"])
        self._ctr_pos.currentIndexChanged.connect(self._load_contracts)
        ctrls.addWidget(self._ctr_pos)
        ctrls.addWidget(QLabel("Status"))
        self._ctr_status = QComboBox()
        self._ctr_status.addItems(
            ["All", "Expiring", "UFA", "RFA", "Long-term"])
        self._ctr_status.currentIndexChanged.connect(self._load_contracts)
        ctrls.addWidget(self._ctr_status)
        ctrls.addWidget(QLabel("Search"))
        self._ctr_q = QLineEdit()
        self._ctr_q.setPlaceholderText("player name…")
        self._ctr_q.textChanged.connect(self._load_contracts)
        ctrls.addWidget(self._ctr_q, 1)
        ctrls.addWidget(QLabel("Sort"))
        self._ctr_sort = QComboBox()
        self._ctr_sort.addItems(["Salary", "Name", "Years left", "Age"])
        self._ctr_sort.currentIndexChanged.connect(self._load_contracts)
        ctrls.addWidget(self._ctr_sort)
        ctrls.addStretch()
        l.addLayout(ctrls)
        self._ctr_table = _make_table(
            ["Player", "Pos", "Age", "OVR", "Status", "Cap Hit", "% of Cap",
             "Yrs Left", "Would Ask", "Clause"], [])
        self._ctr_table.itemDoubleClicked.connect(self._open_profile)
        l.addWidget(self._ctr_table, 1)
        self._ctr_players = []
        self._tabs.addTab(page, "Contracts")

    def _build_buyout_section(self):
        box = QGroupBox("Buyout Calculator")
        l = QVBoxLayout(box)
        note = QLabel(
            "NHL rules: 2/3 of remaining salary (1/3 if under 26), spread over "
            "2× remaining term. A bought-out player becomes a free agent and "
            "cannot be re-signed for one year.")
        note.setWordWrap(True)
        style_text(note, "faint", 11)
        l.addWidget(note)
        self._buyout_window_lbl = QLabel("")
        style_text(self._buyout_window_lbl, "warn2", 11)
        l.addWidget(self._buyout_window_lbl)

        split = QSplitter(Qt.Horizontal)
        self._buyout_list = _make_table(
            ["Player", "Pos", "Age", "Cap Hit", "Yrs", "Buyout Cost",
             "Annual Dead", "Dead Yrs", "Clause"], [])
        self._buyout_list.itemSelectionChanged.connect(
            self._on_buyout_select)
        split.addWidget(self._buyout_list)

        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(8, 0, 0, 0)
        self._buyout_detail_title = QLabel("Select a player to see their "
                                           "buyout breakdown.")
        self._buyout_detail_title.setWordWrap(True)
        dl.addWidget(self._buyout_detail_title)
        self._buyout_sched = _make_table(["Year", "Cap Hit", "Savings"], [])
        dl.addWidget(self._buyout_sched, 1)
        self._buyout_warn = QLabel("")
        self._buyout_warn.setWordWrap(True)
        style_text(self._buyout_warn, "danger", 12)
        dl.addWidget(self._buyout_warn)
        self._buyout_exec = QPushButton("Execute Buyout")
        self._buyout_exec.setObjectName("primary-btn")
        self._buyout_exec.setCursor(Qt.PointingHandCursor)
        self._buyout_exec.clicked.connect(self._execute_buyout)
        dl.addWidget(self._buyout_exec)
        dl.addStretch()
        split.addWidget(detail)
        split.setSizes([560, 340])
        l.addWidget(split, 1)

        self._buyout_active_lbl = QLabel("")
        style_text(self._buyout_active_lbl, "faint", 11)
        l.addWidget(QLabel("Active buyout cap hits:"))
        l.addWidget(self._buyout_active_lbl)
        self._tabs.addTab(box, "Buyouts")
        self._buyout_candidates = []
        self._buyout_selected = None

    # -- data ------------------------------------------------------------

    def refresh(self):
        self._team = _user_team(self.game)
        if self._team is None:
            self._status_lbl.setText("No team loaded.")
            return
        self._load_strip()
        self._stale = set(range(len(self._fills)))
        self._fill_tab(self._tabs.currentIndex())

    def _fill_tab(self, idx):
        if idx in self._stale and self._team is not None:
            self._stale.discard(idx)
            safe_call(self._fills[idx], context=f"finances/tab_{idx}")

    def _board_money(self):
        """(budget, committed): the board's player cash and what of it
        is promised. What is left is what signings may add."""
        team = self._team
        return (safe_call(lambda: int(getattr(team, "player_budget", 0)
                                      or 0), 0,
                          context="finances/get_player_budget"),
                safe_call(lambda: int(team.organizational_cash()), 0,
                          context="finances/get_committed_cash"))

    def _load_strip(self):
        team = self._team
        today = getattr(_resolve_gm(self.game), "current_date", None)
        bd = self._bd = _cap_breakdown(team, today)
        total, space, cap, floor = (int(bd.get(k) or 0) for k in (
            "total", "space", "cap", "floor"))
        from managed_leagues import has_cap
        capped = self._capped = has_cap(team)
        words, tone = {
            "over": ("Over the cap", "danger"),
            "summer": ("Over the cap, which is allowed until October 1",
                       "warn2"),
            "under_floor": (
                f"Under the floor of {_fmt_money(floor)}", "danger"),
            "tight": ("Tight against the cap", "warn2"),
        }.get(_cap_status(bd), ("Room to work with", "good"))
        if not capped:
            words, tone = "No salary cap in this league", "text_strong"
        budget, committed = self._board_money()
        left = budget - committed
        if left < 0:
            words, tone = ("The board's player money is spent: no signings "
                           "that add to it", "danger")
        self._status_lbl.setText(words)
        self._status_lbl.setWordWrap(True)
        style_text(self._status_lbl, tone, 16, 700)
        for key, text, colour in (
                ("payroll", _fmt_money(total), "text_strong"),
                ("space", _fmt_money(space) if capped else "None",
                 "danger" if capped and space < 0 else "good"),
                ("cap", _fmt_money(cap) if capped else "None",
                 "text_strong"),
                ("board", _fmt_money(left),
                 "danger" if left < 0 else "good")):
            self._hero_vals[key].setText(text)
            style_text(self._hero_vals[key], colour, 18, 700)
        share = total / cap if cap else 0
        style_gauge(self._gauge, gauge_colour(share))
        self._gauge.setVisible(capped)
        self._gauge.setValue(min(100, max(0, int(100 * share))))

    # -- the cap: where the money goes, and who is worth it ---------------

    def _deals(self):
        """Every man on the roster with his hit, and what he would ask
        for today."""
        out = []
        for p in self._roster():
            hit = _player_cap_hit(p)
            if hit > 0:
                out.append((p, hit, _estimate_ask(p)))
        return out

    def _men_tile(self, title, note, rows):
        """rows: (player, line, tone)."""
        box, lay = self._tile(title, note)
        for p, line, tone in rows:
            lay.addWidget(man_row(p, line, tone, self._open_man, 44))
        if not rows:
            lab = QLabel("Nobody.")
            style_text(lab, "muted", 12)
            lay.addWidget(lab)
        lay.addStretch()
        return box

    def _bars(self, lay, rows):
        """rows: (label, amount, words, tone) as bars against the most."""
        most = max([abs(r[1]) for r in rows] + [1])
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(7)
        grid.setColumnStretch(1, 1)
        for i, (label, amount, words, tone) in enumerate(rows):
            a, b = QLabel(label), QLabel(words)
            style_text(a, "text_soft", 13)
            style_text(b, "text_strong", 13, 600)
            b.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            grid.addWidget(a, i, 0)
            grid.addWidget(bar(amount / most, tone), i, 1)
            grid.addWidget(b, i, 2)
        lay.addLayout(grid)

    def _load_cap(self):
        clear_layout(self._cap_lay)
        deals, bd = self._deals(), self._bd
        total = max(1, int(bd.get("total") or 0))

        def line(p, hit, ask):
            return f"{_pos_str(p)}, paid {_fmt_money(hit)}, would ask " \
                   f"{_fmt_money(ask)}"

        men = QHBoxLayout()
        men.setSpacing(12)
        big = sorted(deals, key=lambda d: -d[1])[:5]
        good = sorted((d for d in deals if d[2] > d[1]),
                      key=lambda d: d[1] - d[2])[:5]
        poor = sorted((d for d in deals if d[1] > d[2] * 1.05),
                      key=lambda d: d[2] - d[1])[:5]
        men.addWidget(self._men_tile(
            "Your biggest deals",
            f"{sum(d[1] for d in big) / total:.0%} of the payroll",
            [(p, f"{_pos_str(p)}, {_fmt_money(hit)}, "
              f"{_years_words(_contract_years_left(p))}", "text_soft")
             for p, hit, _a in big]), 1)
        men.addWidget(self._men_tile(
            "Good business", "Paid less than they would ask today",
            [(d[0], line(*d), "good") for d in good]), 1)
        men.addWidget(self._men_tile(
            "Overpaid", "Paid more than they would ask today",
            [(d[0], line(*d), "danger") for d in poor]), 1)
        self._cap_lay.addLayout(men)

        row = QHBoxLayout()
        row.setSpacing(12)
        box, lay = self._tile("Where it goes")
        groups = _position_breakdown(self._team)
        self._bars(lay, [
            (f"{name} ({d['count']})", d["total"],
             f"{_fmt_money(d['total'])}, {d['total'] / total:.0%}", "accent")
            for name, d in reversed(list(groups.items()))])
        ages = {"Under 25": 0, "25 to 29": 0, "30 and over": 0}
        for p, hit, _a in deals:
            age = int(getattr(p, "age", 27) or 27)
            ages["Under 25" if age < 25 else "25 to 29" if age < 30
                 else "30 and over"] += hit
        sub = QLabel("By age")
        style_text(sub, "muted", 12)
        lay.addWidget(sub)
        self._bars(lay, [(k, v, f"{_fmt_money(v)}, {v / total:.0%}", "gold")
                         for k, v in ages.items()])
        lay.addStretch()
        row.addWidget(box, 1)

        box, lay = self._tile("Besides the roster")
        farm = list(getattr(self._team, "ahl_roster", None) or [])
        budget, committed = self._board_money()
        for label, words in (
                ("Buried in the minors, still counting",
                 _fmt_money(bd.get("buried"))),
                ("Bought-out players", _fmt_money(bd.get("buyouts"))),
                ("Kept salary on traded players",
                 f"{_fmt_money(bd.get('retained'))}, "
                 f"{bd.get('retention_slots') or '0/3'} slots used"),
                (f"Farm club, {len(farm)} men",
                 _fmt_money(sum(_contract_salary(p) for p in farm))),
                ("The board's player money", _fmt_money(budget)),
                ("Promised of it, bonuses and all", _fmt_money(committed))):
            line_row = QHBoxLayout()
            a, b = QLabel(label), QLabel(words)
            style_text(a, "text_soft", 13)
            style_text(b, "text_strong", 13, 600)
            line_row.addWidget(a)
            line_row.addStretch()
            line_row.addWidget(b)
            lay.addLayout(line_row)
        lay.addStretch()
        row.addWidget(box, 1)
        self._cap_lay.addLayout(row)
        self._cap_lay.addStretch()

    # -- years ahead: whose deal ends when --------------------------------

    def _load_years(self):
        clear_layout(self._years_lay)
        season = _season_year(self.game)
        cap = int(self._bd.get("cap") or 0)
        deals = [(p, hit, max(1, _contract_years_left(p)))
                 for p in self._roster()
                 for hit in (_player_cap_hit(p),) if hit > 0]
        box, lay = self._tile(
            "What is already promised",
            "Signed deals only, for each coming season")
        self._bars(lay, [
            (_season_words(season + ahead), kept,
             _fmt_money(kept) + (f", {_fmt_money(cap - kept)} free"
                                 if self._capped else ""),
             "gold" if not ahead else "accent")
            for ahead in range(6)
            for kept in (sum(h for _p, h, y in deals if y > ahead),)])
        self._years_lay.addWidget(box)

        ends = QGridLayout()
        ends.setSpacing(12)
        for c in range(3):
            ends.setColumnStretch(c, 1)
        shown = 0
        for years in sorted({y for _p, _h, y in deals}):
            men = sorted((d for d in deals if d[2] == years),
                         key=lambda d: -d[1])
            when = season + years
            box, lay = self._tile(
                "This summer" if years == 1 else f"Summer {when}",
                f"{len(men)} deal{'s' if len(men) != 1 else ''} "
                f"worth {_fmt_money(sum(d[1] for d in men))} "
                f"end{'s' if len(men) == 1 else ''}")
            for p, hit, _y in men[:6]:
                line, tone = f"{_pos_str(p)}, {_fmt_money(hit)}", "text_soft"
                if years == 1:
                    ask = _estimate_ask(p)
                    line += (f", {_contract_status(p, 1)}, would ask "
                             f"{_fmt_money(ask)}")
                    tone = "danger" if ask > hit * 1.1 else "good"
                lay.addWidget(man_row(p, line, tone, self._open_man, 40))
            if len(men) > 6:
                more = QLabel("And " + ", ".join(
                    _player_name(d[0]) for d in men[6:]))
                more.setWordWrap(True)
                style_text(more, "muted", 12)
                lay.addWidget(more)
            if years == 1:
                go = QPushButton("Offer them all new deals")
                go.setToolTip("Sends each man his asking price")
                go.clicked.connect(self._auto_negotiate)
                lay.addWidget(go)
            lay.addStretch()
            ends.addWidget(box, shown // 3, shown % 3)
            shown += 1
        self._years_lay.addLayout(ends)
        self._years_lay.addStretch()

    def _load_contracts(self):
        team = self._team
        if team is None:
            return
        roster = safe_call(lambda: list(getattr(team, "roster", None) or []),
                       [], context="finances/load_roster") or []
        filt = self._ctr_status.currentText()
        posf = self._ctr_pos.currentText()
        q = self._ctr_q.text().strip().lower()
        sort = self._ctr_sort.currentText()
        rows = []
        for p in roster:
            try:
                yl = _contract_years_left(p)
                status = _contract_status(p, yl)
                pos = _pos_str(p)
                name = _player_name(p)
                if filt == "Expiring" and yl > 1:
                    continue
                if filt == "UFA" and status != "UFA":
                    continue
                if filt == "RFA" and status != "RFA":
                    continue
                if filt == "Long-term" and status != "Long-term":
                    continue
                if posf != "All" and pos.upper() != posf.upper() \
                        and not (posf == "D" and pos in ("LD", "RD")):
                    continue
                if q and q not in name.lower():
                    continue
                c = safe_call(lambda: getattr(p, "contract", None), context="finances/get_contract")
                rows.append({
                    "player": p, "name": name, "position": pos,
                    "age": safe_call(lambda: int(getattr(p, "age", 0) or 0), 0, context="finances/get_age"),
                    "salary": _contract_salary(p), "years_left": yl,
                    "status": status,
                    "ntc": safe_call(lambda: bool(
                        getattr(c, "no_trade_clause", False)), False, context="finances/get_no_trade_clause"),
                    "nmc": safe_call(lambda: bool(
                        getattr(c, "no_movement_clause", False)), False, context="finances/get_no_movement_clause"),
                    "estimated_ask": _estimate_ask(p),
                })
            except Exception:
                continue
        if sort == "Name":
            rows.sort(key=lambda r: r["name"])
        elif sort == "Years left":
            rows.sort(key=lambda r: r["years_left"])
        elif sort == "Age":
            rows.sort(key=lambda r: -r["age"])
        else:
            rows.sort(key=lambda r: -r["salary"])
        self._ctr_players = rows
        cap = int(self._bd.get("cap") or 0) if self._capped else 0
        tbl_rows = [[r["player"], r["position"], r["age"],
                     _player_ovr(r["player"]), r["status"],
                     _fmt_money(r["salary"]),
                     f"{r['salary'] / cap:.1%}" if cap else "",
                     r["years_left"], _fmt_money(r["estimated_ask"]),
                     "No move" if r["nmc"] else "No trade" if r["ntc"]
                     else ""]
                    for r in rows]
        self._set_table(self._ctr_table, tbl_rows)

    def _auto_negotiate(self):
        from .contracts import auto_negotiate
        if auto_negotiate(self, self.game):
            self.refresh()

    # -- buyouts ---------------------------------------------------------

    def _load_buyouts(self):
        team = self._team
        win_ok, win_msg = _buyout_window_ok(self.game)
        if win_ok:
            self._buyout_window_lbl.setText("")
        else:
            self._buyout_window_lbl.setText(
                f"Buyouts are closed: {win_msg or 'not open'}")
        roster = safe_call(lambda: list(getattr(team, "roster", None) or []),
                       [], context="finances/load_roster") or []
        cands = []
        today = getattr(_resolve_gm(self.game), "current_date", None)
        for p in roster:
            try:
                c = _buyout_candidate(p, today)
                if c:
                    cands.append(c)
            except Exception:
                continue
        cands.sort(key=lambda c: -c["cap_hit"])
        self._buyout_candidates = cands
        rows = []
        for c in cands:
            clause = ""
            if c["nmc"]:
                clause = "NMC"
            elif c["ntc"]:
                clause = "NTC"
            rows.append([c["player"], c["position"], c["age"],
                         _fmt_money(c["cap_hit"]), c["years_left"],
                         _fmt_money(c["buyout_cost"]),
                         _fmt_money(c["annual_dead"]), c["dead_years"],
                         clause])
        self._set_table(self._buyout_list, rows)
        self._buyout_selected = None
        self._buyout_detail_title.setText(
            "Select a player to see their buyout breakdown.")
        self._set_table(self._buyout_sched, [])
        self._buyout_warn.setText("")
        self._buyout_exec.setVisible(False)
        hits = safe_call(lambda: dict(getattr(team, "buyout_cap_hits", None)
                                  or {}), {}, context="finances/load_buyout_cap_hits") or {}
        if hits:
            self._buyout_active_lbl.setText(", ".join(
                f"{y}: {_fmt_money(v)}" for y, v in sorted(hits.items())))
        else:
            self._buyout_active_lbl.setText("None")

    def _on_buyout_select(self):
        rows = self._buyout_list.selectionModel().selectedRows()
        if not rows or not self._buyout_candidates:
            self._buyout_selected = None
            self._buyout_exec.setVisible(False)
            return
        idx = rows[0].row()
        if not (0 <= idx < len(self._buyout_candidates)):
            return
        c = self._buyout_candidates[idx]
        self._buyout_selected = c
        self._buyout_detail_title.setText(
            f"{c['name']} — {c['position']}, age {c['age']}\n"
            f"Cap hit {_fmt_money(c['cap_hit'])}, {c['years_left']} yr(s) "
            f"left · buyout cost {_fmt_money(c['buyout_cost'])}, "
            f"{c['dead_years']} yr(s) of dead cap")
        sched_rows = [[f"Year {i}", _fmt_money(hit), _fmt_money(sav)]
                      for (i, hit, sav) in c["schedule"]]
        self._set_table(self._buyout_sched, sched_rows)
        win_ok, win_msg = _buyout_window_ok(self.game)
        if not win_ok:
            self._buyout_warn.setText(
                f"⚠️ Buyout window closed: {win_msg or 'not open'}.")
            self._buyout_exec.setVisible(False)
            return
        self._buyout_warn.setText("")
        self._buyout_exec.setVisible(True)

    def _execute_buyout(self):
        c = self._buyout_selected
        if c is None:
            return
        win_ok, win_msg = _buyout_window_ok(self.game)
        if not win_ok:
            modal.warning(
                self, "Buyout",
                f"Buyout window is closed: {win_msg or 'not open'}.")
            return
        player = c["player"]
        reply = modal.question(
            self, "Confirm Buyout",
            f"Buy out {c['name']}?\n\n"
            f"Cap hit removed: {_fmt_money(c['cap_hit'])}\n"
            f"Buyout cost: {_fmt_money(c['buyout_cost'])} "
            f"({_fmt_money(c['annual_dead'])}/yr for "
            f"{c['dead_years']} yr(s))\n\n"
            "The player becomes a free agent and cannot be re-signed "
            "for one year.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        team = self._team
        # Multiplayer client: the host runs the buyout (window, dead cap,
        # re-sign ban). A local buyout only changed this machine's copy.
        try:
            routed = self._mp_route("buyout_player", {
                "player_id": str(getattr(player, "id", ""))}, team=team)
        except Exception as e:
            modal.critical(
                self, "Buyout",
                f"Couldn't reach the host ({e}). Nothing changed.")
            return
        if routed:
            modal.information(
                self, "Buyout",
                f"Buyout of {c['name']} sent to the host. It shows here "
                f"after the next sync.")
            return
        league = safe_call(lambda: getattr(_resolve_gm(self.game), "league",
                                       None), context="finances/get_league")
        try:
            from buyout_window import execute_buyout
            # June window: the dead cap starts with the coming season.
            _rows = execute_buyout(
                league, team, player,
                season_year=int(league.season_year) + 1)[3]
        except Exception as e:
            modal.critical(
                self, "Buyout", f"Buyout failed: {e}")
            return
        if not _rows:
            modal.warning(
                self, "Buyout",
                f"{c['name']} can't be bought out: he is no longer on your "
                "books, or his deal is already ending.")
            return
        modal.information(
            self, "Buyout",
            f"{c['name']} has been bought out.")
        self.refresh()

    # -- navigation ------------------------------------------------------

    def _open_profile(self, item):
        tbl = self.sender()
        if tbl is self._ctr_table:
            players = [r["player"] for r in self._ctr_players]
        else:
            return
        row = item.row()
        if not (0 <= row < len(players)):
            return
        player = players[row]
        try:
            self.main_window.show_player(player)
        except Exception:
            try:
                self.navigate_to("player")
            except Exception:
                pass

    # -- small utils -----------------------------------------------------

    @staticmethod
    def _set_table(tbl, rows):
        from .base import fill_people_table
        fill_people_table(tbl, rows)

    @staticmethod
    def _clear_layout(layout):
        while layout.count():
            child = layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()  # film-review: visible orphan becomes white top-level window
                w.setParent(None)
            sub = child.layout()
            if sub is not None:
                FinancesScreen._clear_layout(sub)
