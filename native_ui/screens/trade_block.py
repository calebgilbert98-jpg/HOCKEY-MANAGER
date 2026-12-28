"""Trade Block screen: full 3-tab management.

Tabs (matching the Tkinter TradeBlockWindow and the web port):
1. My Block -- your trade block with filters (position pills, min OVR,
   max age), add/remove, Shop, Simulate Offers, Generate Interest.
2. Interest -- AI teams interested in your block players, backed by the
   real league.trade_market store. Decline interest.
3. Other Teams -- other clubs' block players; Express Interest,
   Negotiate (jump to the trade center).

Native port of web_ui/templates/trade_block.html +
web_ui/screens/trade_block.py + web_ui/static/js/trade_block.js. Calls
the game object DIRECTLY -- no Flask/HTTP, no command queue, no JSON.

Game methods used (all real, same as the web bridge called):
  - team.trade_block (list; add/remove by id) — canonical location read by
    trade_market.refresh_trade_blocks
  - market_value.calculate_player_value(p, team=user) (belief-priced;
    game.calculate_player_value read sealed truth -- audit2 #4)
  - game.process_trade_block_offers()
  - trade_market: get_market, add_target, _sync_user_block,
    _find_bidders, _today, deadline_heat, _heat_params
  - league.trade_history / add_news as needed
"""

from PySide6.QtWidgets import (
    QCheckBox, QDialog, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QAbstractItemView, QComboBox, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QScrollArea,
    QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt

from .base import BaseScreen

from native_ui.safe import safe_call
from native_ui.dialogs import modal


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------


def _pid(p):
    return str(safe_call(lambda: getattr(p, "id", id(p)), "", context="trade_block/get_player_id"))


def _player_name(p):
    return safe_call(lambda: getattr(p, "full_name", "?"), "?", context="trade_block/get_player_name")


def _pos_str(p):
    pos = safe_call(lambda: getattr(p, "primary_position", ""), "", context="trade_block/get_position")
    raw = getattr(pos, "value", pos)
    try:
        return str(raw or "?").strip().upper()
    except Exception:
        return "?"


def _player_ovr(p):
    try:
        fn = getattr(p, "overall_rating", None)
        if callable(fn):
            v = fn()
            if v:
                return int(v)
    except Exception:
        pass
    return safe_call(lambda: int(getattr(p, "overall", 0) or 0), 0, context="trade_block/get_overall")


def _player_salary(p):
    c = safe_call(lambda: getattr(p, "contract", None),
                  context="trade_block/get_contract")
    hit = safe_call(lambda: int(getattr(c, "salary", 0) or 0), 0,
                    context="trade_block/get_contract_salary") if c else 0
    return hit or safe_call(
        lambda: int(getattr(p, "salary", 0) or 0), 0,
        context="trade_block/get_player_salary") or 0


def _fmt_money(v):
    try:
        v = int(v or 0)
    except Exception:
        return "--"
    if v >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"${v / 1_000:.0f}K"
    return f"${v:,}"


def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="trade_block/get_game_manager") or game


def _user_team(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.user_team, context="trade_block/load_user_team")
            or safe_call(lambda: getattr(game, "user_team", None), context="trade_block/get_user_team"))


def _user_league(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.league, context="trade_block/load_league")
            or safe_call(lambda: getattr(game, "league", None), context="trade_block/get_league"))


# ---------------------------------------------------------------------------
# game-data helpers (ported from web_ui/screens/trade_block.py)
# ---------------------------------------------------------------------------

def _user_block(game):
    """User's trade block players (dedupe by id). Never raises."""
    block = _team_block_list(game)
    block = list(block) if block else []
    seen, out = set(), []
    for p in block:
        try:
            pid = _pid(p)
        except Exception:
            pid = ""
        if pid and pid in seen:
            continue
        if pid:
            seen.add(pid)
        out.append(p)
    return out


def _market_listings(game):
    try:
        import trade_market as tm
        league = _user_league(game)
        if league is None:
            return []
        market = tm.get_market(league)
        return safe_call(lambda: list(market.get("listings", []) or []), [],
                     context="trade_block/load_market_listings") or []
    except Exception:
        return []


def _my_interest(game):
    """AI interest in the user's block players from the real
    trade_market store. Returns list of dicts; never raises."""
    out = []
    team = _user_team(game)
    my_name = safe_call(lambda: getattr(team, "team_name", ""), "", context="trade_block/get_team_name")
    for li in _market_listings(game):
        try:
            if not isinstance(li, dict):
                continue
            if li.get("source") != "user_block":
                continue
            seller = li.get("seller") or li.get("team") or ""
            if my_name and seller and seller != my_name:
                continue
            pname = li.get("player_name") or ""
            for r in (li.get("ai_interest") or []):
                if not isinstance(r, dict):
                    continue
                if r.get("status") == "Declined":
                    continue
                out.append({
                    "player": pname,
                    "player_id": str(li.get("player_id") or ""),
                    "team": r.get("team", ""),
                    "interest": r.get("interest") or r.get("level") or "",
                    "status": r.get("status") or "Open",
                })
        except Exception:
            continue
    return out


def _others_blocks(game):
    """Other teams' trade-block players: trade_market listings first,
    per-team trade_block attrs as fallback. Never raises."""
    out = []
    team = _user_team(game)
    my_name = safe_call(lambda: getattr(team, "team_name", ""), "", context="trade_block/get_team_name")
    for li in _market_listings(game):
        try:
            if not isinstance(li, dict):
                continue
            seller = li.get("seller") or li.get("team") or ""
            if not seller or (my_name and seller == my_name):
                continue
            if (li.get("source") or "") not in ("ai_block", "team_block",
                                                "block"):
                continue
            out.append({
                "player": li.get("player_name") or "?",
                "player_id": str(li.get("player_id") or ""),
                "team": seller,
                "position": li.get("position") or "?",
                "overall": int(li.get("overall") or 0),
            })
        except Exception:
            continue
    if not out:
        league = _user_league(game)
        teams = safe_call(lambda: list(getattr(league, "teams", None) or []), [],
                      context="trade_block/load_teams") or []
        for t in teams:
            try:
                tn = safe_call(lambda: getattr(t, "team_name", ""), "", context="trade_block/get_team_name")
                if not tn or tn == my_name:
                    continue
                for p in (safe_call(lambda: list(getattr(t, "trade_block",
                                                    None) or []), [],
                             context="trade_block/load_trade_block") or []):
                    out.append({
                        "player": _player_name(p),
                        "player_id": _pid(p),
                        "team": tn,
                        "position": _pos_str(p),
                        "overall": _player_ovr(p),
                    })
            except Exception:
                continue
    try:
        out.sort(key=lambda d: d.get("overall", 0), reverse=True)
    except Exception:
        pass
    return out


def _team_block_list(game):
    """Return the canonical trade-block list object for the user's team.

    The trade engine (trade_market.refresh_trade_blocks) reads the block
    from ``team.trade_block`` — that is the canonical location. This helper
    returns the LIVE list (creating it if missing), never a copy, so
    mutations persist.
    """
    team = _user_team(game)
    if team is None:
        return None
    block = getattr(team, "trade_block", None)
    if not isinstance(block, list):
        block = []
        try:
            team.trade_block = block
        except Exception:
            return None
    return block


def _block_add(game, pids):
    block = _team_block_list(game)
    if block is None:
        return
    team = _user_team(game)
    pool = []
    for lst in ("roster", "ahl_roster", "prospects"):
        pool.extend(safe_call(lambda: list(getattr(team, lst, None) or []), [],
                          context="trade_block/load_player_pool") or [])
    for pid in pids:
        pid = str(pid)
        for p in pool:
            try:
                if _pid(p) == pid and p not in block:
                    block.append(p)
                    break
            except Exception:
                continue


def _block_remove(game, pids):
    block = _team_block_list(game)
    if block is None:
        return
    for pid in pids:
        pid = str(pid)
        for p in list(block):
            try:
                if _pid(p) == pid:
                    block.remove(p)
                    break
            except Exception:
                continue


def _shop(game, player):
    """Shop Player: value + interested teams for one block player.
    Port of /api/trade_block/shop. Never raises."""
    out = {"player": _player_name(player), "player_id": _pid(player),
           "market_value": 0, "block_value": 0, "interested": []}
    try:
        from market_value import calculate_player_value as _cpv
        base = int(safe_call(
            lambda: _cpv(player, team=_user_team(game)),
            0, context="trade_block/calculate_player_value") or 0)
    except Exception:
        base = 0
    out["market_value"] = base
    out["block_value"] = int(base * 0.85)
    pid = _pid(player)
    for li in _market_listings(game):
        try:
            if not isinstance(li, dict):
                continue
            if str(li.get("player_id") or "") != pid:
                continue
            for r in (li.get("ai_interest") or []):
                if isinstance(r, dict) and r.get("status") != "Declined":
                    out["interested"].append({
                        "team": r.get("team", ""),
                        "interest": r.get("interest") or r.get("level")
                        or "",
                    })
        except Exception:
            continue
    return out


def _suggest_value(game, player):
    try:
        from market_value import calculate_player_value as _cpv
        base = int(safe_call(
            lambda: _cpv(player, team=_user_team(game)),
            0, context="trade_block/calculate_player_value") or 0)
    except Exception:
        base = 0
    return {"player": _player_name(player), "market_value": base,
            "block_value": int(base * 0.85)}


def _simulate_offers(game):
    """Simulate Offers: the real game method. Returns (ok, message)."""
    try:
        fn = getattr(game, "process_trade_block_offers", None)
        if not callable(fn):
            return False, "Offer simulation unavailable."
        fn()
        return True, ""
    except Exception as e:
        return False, f"Simulation failed: {e}"


def _generate_interest(game):
    """Generate Interest: mirror of TradeBlockWindow.generate_trade_interest
    -- sync the manual block into real trade_market listings, then run the
    genuine AI bidder computation per listing. Returns (ok, message)."""
    try:
        import trade_market as tm
        league = _user_league(game)
        if league is None:
            return False, "No league."
        market = tm.get_market(league)
        today = tm._today(game)
        heat = tm.deadline_heat(game, league, today)
        params = tm._heat_params(heat)
        tm._sync_user_block(game, league, market, today, params)
        for li in list(market.get("listings", []) or []):
            try:
                if (isinstance(li, dict)
                        and li.get("source") == "user_block"):
                    bidders = tm._find_bidders(
                        game, league, li, today, heat >= 0.5)
                    if bidders:
                        ai = li.setdefault("ai_interest", [])
                        seen = {r.get("team") for r in ai
                                if isinstance(r, dict)}
                        for b in bidders:
                            tname = (b.get("team") if isinstance(b, dict)
                                     else str(b))
                            if tname not in seen:
                                ai.append({
                                    "team": tname,
                                    "interest": (b.get("interest")
                                                 if isinstance(b, dict)
                                                 else ""),
                                    "status": "Open",
                                })
            except Exception:
                continue
        return True, ""
    except Exception as e:
        return False, f"Could not generate interest: {e}"


def _decline_interest(game, player_name, team_name):
    """Mirror of TradeBlockWindow.decline_interest: mark the team's row
    Declined on the real listing so it never resurrects."""
    try:
        import trade_market as tm
        league = _user_league(game)
        if league is None:
            return
        market = tm.get_market(league)
        for li in list(market.get("listings", []) or []):
            try:
                if not isinstance(li, dict):
                    continue
                if (li.get("player_name") or "") != player_name:
                    continue
                for r in (li.get("ai_interest") or []):
                    if (isinstance(r, dict)
                            and r.get("team") == team_name
                            and r.get("status") != "Declined"):
                        r["status"] = "Declined"
                dteams = li.setdefault("declined_teams", [])
                if team_name not in dteams:
                    dteams.append(team_name)
            except Exception:
                continue
    except Exception:
        pass


def _express_interest(game, player_name, team_name, player_id):
    """Mirror of TradeBlockWindow.express_interest: record genuine
    interest via trade_market.add_target (canonical user store)."""
    try:
        import trade_market as tm
        league = _user_league(game)
        if league is None:
            return
        player = None
        for t in (getattr(league, "teams", None) or []):
            try:
                if getattr(t, "team_name", "") != team_name:
                    continue
                for p in (getattr(t, "roster", None) or []):
                    if (_pid(p) == str(player_id)
                            or _player_name(p) == player_name):
                        player = p
                        break
                break
            except Exception:
                continue
        if player is not None:
            tm.add_target(
                player, source="user",
                note=f"Trade interest expressed ({team_name} block)")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# add-players dialog
# ---------------------------------------------------------------------------

class _AddPlayersDialog(QDialog):
    """Add modal with roster search: pick players to add to the block."""

    def __init__(self, game, parent=None):
        super().__init__(parent)
        self._game = game
        self.setWindowTitle("Add to trade block")
        self.setMinimumWidth(520)
        self._pids = set()

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Select players to put on the trade block:"))
        self._search = QLineEdit()
        self._search.setPlaceholderText("Search your roster…")
        self._search.textChanged.connect(self._filter)
        layout.addWidget(self._search)

        self._list = QListWidget()
        self._list.itemChanged.connect(self._on_check)
        layout.addWidget(self._list, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        btn_row.addWidget(cancel)
        self._add_btn = QPushButton("Add Selected")
        self._add_btn.setObjectName("primary-btn")
        self._add_btn.clicked.connect(self._on_add)
        btn_row.addWidget(self._add_btn)
        layout.addLayout(btn_row)

        self._pool = []
        self._load()

    def _load(self):
        team = _user_team(self._game)
        pool = []
        for lst in ("roster", "ahl_roster", "prospects"):
            pool.extend(safe_call(lambda: list(getattr(team, lst, None) or []), [],
                              context="trade_block/load_player_pool") or [])
        on_block = {_pid(p) for p in _user_block(self._game)}
        self._pool = [p for p in pool if _pid(p) not in on_block]
        self._filter("")

    def _filter(self, text):
        q = (text or "").lower()
        self._list.blockSignals(True)
        self._list.clear()
        self._pids = set()
        for p in self._pool:
            name = _player_name(p)
            if q and q not in name.lower():
                continue
            item = QListWidgetItem(
                f"{name}  ·  {_pos_str(p)} · {_player_ovr(p)} OVR")
            item.setData(Qt.UserRole, _pid(p))
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            self._list.addItem(item)
        self._list.blockSignals(False)

    def _on_check(self, item):
        pid = item.data(Qt.UserRole)
        if item.checkState() == Qt.Checked:
            self._pids.add(pid)
        else:
            self._pids.discard(pid)

    def _on_add(self):
        if not self._pids:
            modal.information(self, "Add to trade block",
                                    "Select at least one player.")
            return
        _block_add(self._game, list(self._pids))
        self.accept()


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------

class TradeBlockScreen(BaseScreen):
    """Three tabs: your block, AI interest in it, other teams' blocks."""

    title = "Trade Block"

    _POS_PILLS = ("All", "C", "W", "D", "G")

    def _build_body(self):
        self._pos_filter = "All"
        self._min_ovr = 0
        self._max_age = 0
        self._selected = None  # pid of the selected block player

        self._tabs = QTabWidget()
        self._layout.addWidget(self._tabs, 1)

        self._build_mine_tab()
        self._build_interest_tab()
        self._build_others_tab()

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        self._layout.addWidget(self._status_lbl)
        self._tabs.currentChanged.connect(self.refresh)

        self.refresh()

    # -- tab 1: my block -------------------------------------------------

    def _build_mine_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)

        filt_row = QHBoxLayout()
        self._pill_btns = {}
        for v in self._POS_PILLS:
            b = QPushButton(v)
            b.setCheckable(True)
            b.setChecked(v == "All")
            b.clicked.connect(lambda _c, val=v: self._set_pos(val))
            self._pill_btns[v] = b
            filt_row.addWidget(b)
        filt_row.addWidget(QLabel("Min OVR"))
        self._min_ovr_spin = QSpinBox()
        self._min_ovr_spin.setRange(0, 99)
        filt_row.addWidget(self._min_ovr_spin)
        filt_row.addWidget(QLabel("Max age"))
        self._max_age_spin = QSpinBox()
        self._max_age_spin.setRange(0, 60)
        filt_row.addWidget(self._max_age_spin)
        apply_btn = QPushButton("Apply")
        apply_btn.clicked.connect(self._apply_filters)
        filt_row.addWidget(apply_btn)
        filt_row.addWidget(QLabel("Sort"))  # Lane C: RowList sort parity
        self._sort_box = QComboBox()
        self._sort_box.addItems(["OVR", "Age", "Salary", "Name"])
        self._sort_box.currentTextChanged.connect(
            lambda _t: self._refresh_mine())
        filt_row.addWidget(self._sort_box)
        filt_row.addStretch()
        lay.addLayout(filt_row)

        self._block_count = QLabel("")
        lay.addWidget(self._block_count)

        self._block_list = QListWidget()
        # Lane C: multi-select (Dec24 RowList) + double-click profile.
        # Right-click comes from the app-level NameActionFilter.
        self._block_list.setSelectionMode(
            QAbstractItemView.ExtendedSelection)
        self._block_list.currentRowChanged.connect(self._on_block_select)
        self._block_list.itemDoubleClicked.connect(
            lambda it: self._open_row_player(
                getattr(self, "_mine_players", []),
                self._block_list.row(it)))
        lay.addWidget(self._block_list, 1)

        act_row = QHBoxLayout()
        add_btn = QPushButton("Add Players")
        add_btn.setToolTip("Put players from your roster on the block")
        add_btn.clicked.connect(self._on_add)
        act_row.addWidget(add_btn)
        remove_btn = QPushButton("Remove Selected")
        remove_btn.clicked.connect(self._on_remove)
        self._remove_btn = remove_btn
        act_row.addWidget(remove_btn)
        self._shop_btn = QPushButton("🛒 Shop to All Clubs")
        self._shop_btn.clicked.connect(self._on_shop)
        act_row.addWidget(self._shop_btn)
        self._value_btn = QPushButton("Suggest Value")
        self._value_btn.clicked.connect(self._on_value)
        act_row.addWidget(self._value_btn)
        sim_btn = QPushButton("Simulate Offers")
        sim_btn.clicked.connect(self._on_simulate)
        self._sim_btn = sim_btn
        act_row.addWidget(sim_btn)
        interest_btn = QPushButton("Generate Interest")
        interest_btn.clicked.connect(self._on_generate_interest)
        self._interest_btn = interest_btn
        act_row.addWidget(interest_btn)
        act_row.addStretch()
        lay.addLayout(act_row)

        self._tabs.addTab(tab, "My Block")

    def _set_pos(self, val):
        self._pos_filter = val
        for v, b in self._pill_btns.items():
            b.setChecked(v == val)

    def _apply_filters(self):
        self._min_ovr = int(self._min_ovr_spin.value())
        self._max_age = int(self._max_age_spin.value())
        self._refresh_mine()

    def _block_entries(self):
        entries = []
        for p in _user_block(self.game):
            pos = _pos_str(p)
            ovr = _player_ovr(p)
            age = safe_call(lambda: int(getattr(p, "age", 0) or 0), 0, context="trade_block/get_age")
            if self._pos_filter != "All":
                hit = (pos == self._pos_filter
                       or (self._pos_filter == "W" and pos in ("LW", "RW"))
                       or (self._pos_filter == "D" and pos in ("LD", "RD")))
                if not hit:
                    continue
            if self._min_ovr and ovr < self._min_ovr:
                continue
            if self._max_age and age > self._max_age:
                continue
            entries.append((p, ovr))
        sort = getattr(self, "_sort_box", None)
        key = sort.currentText() if sort is not None else "OVR"
        if key == "Age":
            entries.sort(key=lambda e: safe_call(
                lambda: int(getattr(e[0], "age", 0) or 0), 0))
        elif key == "Salary":
            entries.sort(key=lambda e: -_player_salary(e[0]))
        elif key == "Name":
            entries.sort(key=lambda e: _player_name(e[0]))
        else:
            entries.sort(key=lambda e: e[1], reverse=True)
        return entries

    def _refresh_mine(self):
        entries = self._block_entries()
        self._block_list.clear()
        self._mine_players = [p for (p, _o) in entries]
        n = len(entries)
        total_block = len(_user_block(self.game))
        if total_block == 0:
            self._block_count.setText(
                "Your trade block is empty — click Add Players to "
                "shop someone, then Shop to All Clubs for offers.")
        elif n == 0:
            self._block_count.setText(
                f"{total_block} player(s) on your block, none match "
                "the current filters — loosen Pos / Min OVR / Max age.")
        else:
            self._block_count.setText(
                f"{n} player{'s' if n != 1 else ''} on your block "
                "— select one to Shop or Suggest Value.")
        for p in self._mine_players:
            sal = _player_salary(p)
            age = safe_call(lambda: int(getattr(p, "age", 0) or 0), 0, context="trade_block/get_age")
            item = QListWidgetItem(
                f"{_player_ovr(p)} OVR  {_player_name(p)}  ·  "
                f"{_pos_str(p)} · Age {age} · {_fmt_money(sal)}")
            item.setData(Qt.UserRole, _pid(p))
            self._block_list.addItem(item)
        if not self._mine_players:
            hint = QListWidgetItem(
                "No players listed. Next: Add Players (below) puts a "
                "roster player here; selecting him enables Shop to All "
                "Clubs and Suggest Value.")
            hint.setFlags(hint.flags() & ~Qt.ItemIsSelectable
                          & ~Qt.ItemIsEnabled)
            self._block_list.addItem(hint)
        self._selected = None
        self._update_shop_state()

    def _on_block_select(self, row):
        if 0 <= row < len(getattr(self, "_mine_players", [])):
            self._selected = _pid(self._mine_players[row])
        else:
            self._selected = None
        self._update_shop_state()

    def _update_shop_state(self):
        # Disabled buttons carry their reason, not just grey.
        has_sel = self._selected is not None
        has_block = bool(getattr(self, "_mine_players", None))
        self._shop_btn.setEnabled(has_sel)
        self._shop_btn.setToolTip(
            "Shop the selected player to every club for offers"
            if has_sel else
            "Select a player on your block first — Add Players if "
            "the block is empty")
        self._value_btn.setEnabled(has_sel)
        self._value_btn.setToolTip(
            "Estimate a fair return for the selected player"
            if has_sel else
            "Select a player on your block first — Add Players if "
            "the block is empty")
        for attr, verb in (("_remove_btn", "remove"),
                           ("_sim_btn", "simulate offers for"),
                           ("_interest_btn", "generate interest in")):
            btn = getattr(self, attr, None)
            if btn is None:
                continue
            btn.setEnabled(has_block)
            btn.setToolTip(
                f"{verb.capitalize()} players on your block"
                if has_block else
                f"Nothing to {verb} yet — Add Players to put "
                "someone on the block first")

    def _selected_player(self):
        if self._selected is None:
            return None
        for p in getattr(self, "_mine_players", []):
            if _pid(p) == self._selected:
                return p
        return None

    def _on_add(self):
        dlg = _AddPlayersDialog(self.game, self)
        if modal.exec_dialog(dlg):
            self._refresh_mine()

    def _open_row_player(self, players, row):
        if 0 <= row < len(players or []):
            try:
                self.main_window.show_player(players[row])
            except Exception:
                pass

    def _on_remove(self):
        # Lane C: remove every selected row, not just the current one.
        pids = [it.data(Qt.UserRole)
                for it in self._block_list.selectedItems()]
        pids = [p for p in pids if p] or (
            [self._selected] if self._selected else [])
        if not pids:
            modal.information(self, "Trade block",
                                    "Select a player first.")
            return
        _block_remove(self.game, pids)
        self._refresh_mine()

    def _on_shop(self):
        """Bulk shop (188 clicks -> 2): one action shops the player to
        every club; ranked buyer-validated offers, Accept Best (or a
        selected offer) executes. Engine: trade_engine.shop_player /
        accept_best_shop_offer (Lane B port)."""
        p = self._selected_player()
        if p is None:
            return
        team, league = _user_team(self.game), _user_league(self.game)
        # Anti-reroll (exploit lane 2026-12-25): shop_player rerolls
        # every buyer's greed noise per call, so re-clicking Shop and
        # keeping the best draw was free value. Same player + same day
        # + unchanged seller roster returns the same offers; the
        # market re-shops tomorrow (or when your roster changes).
        _gm = _resolve_gm(self.game)
        _cache = getattr(_gm, "_shop_cache", None)
        if not isinstance(_cache, dict):
            _cache = {}
            try:
                _gm._shop_cache = _cache
            except Exception:
                pass
        _roster_key = frozenset(
            str(getattr(q, "id", "")) for attr in
            ("roster", "ahl_roster", "prospects")
            for q in (getattr(team, attr, None) or []))
        _key = (str(getattr(p, "id", "")), 
                str(getattr(_gm, "current_date", "") or ""), _roster_key)
        _cached = _key in _cache
        try:
            if _cached:
                offers = list(_cache[_key])
            else:
                from trade_engine import shop_player
                offers = shop_player(p, team, league=league)
                _cache.clear()
                _cache[_key] = list(offers)
        except Exception as e:
            modal.warning(self, "Shop player",
                                f"Shopping failed: {e}")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Shop {_player_name(p)} — all clubs")
        dlg.setMinimumWidth(640)
        lay = QVBoxLayout(dlg)
        d = _shop(self.game, p)
        lay.addWidget(QLabel(
            f"Market value {_fmt_money(d['market_value'])} · "
            f"{len(offers)} club(s) made a validated offer. "
            "Best for you first; accepting executes immediately."
            + (" (Same offers as earlier today — the market "
               "re-shops tomorrow.)" if _cached else "")))
        lst = QListWidget()
        for o in offers:
            lst.addItem(o.summary())
        if offers:
            lst.setCurrentRow(0)
        else:
            lst.addItem("No club made an acceptable offer. "
                        "Try Generate Interest, or lower the ask by "
                        "waiting for deadline heat.")
        lay.addWidget(lst, 1)
        row = QHBoxLayout()
        best_btn = QPushButton("✅ Accept Best Offer")
        best_btn.setObjectName("primary-btn")
        sel_btn = QPushButton("Accept Selected")
        close_btn = QPushButton("Close")
        best_btn.setEnabled(bool(offers))
        sel_btn.setEnabled(bool(offers))
        row.addWidget(best_btn); row.addWidget(sel_btn)
        row.addStretch(1); row.addWidget(close_btn)
        lay.addLayout(row)
        result = {}

        def _accept(chosen):
            try:
                from trade_engine import accept_best_shop_offer
                gm = _resolve_gm(self.game)
                date_str = str(getattr(gm, "current_date", "") or "")
                offer, res = accept_best_shop_offer(
                    p, team, chosen, date_str=date_str, league=league)
            except Exception as e:
                modal.warning(dlg, "Shop player",
                                    f"Accept failed: {e}")
                return
            if offer is None:
                modal.warning(
                    dlg, "Shop player",
                    "Every offer was blocked at execution "
                    "(clause/cap/freeze) — no assets moved.\n"
                    + str(getattr(res, "summary", "") or ""))
                return
            result["offer"] = offer
            modal.information(
                dlg, "Trade complete",
                f"{_player_name(p)} → {offer.team_name}\n"
                f"Return: {offer.summary()}\n"
                + str(getattr(res, "summary", "") or ""))
            dlg.accept()

        best_btn.clicked.connect(lambda: _accept(list(offers)))
        sel_btn.clicked.connect(
            lambda: _accept([offers[lst.currentRow()]]
                            if 0 <= lst.currentRow() < len(offers)
                            else []))
        close_btn.clicked.connect(dlg.reject)
        modal.exec_dialog(dlg)
        if result:
            try:
                _cache.clear()
            except Exception:
                pass
            self.refresh()

    def _on_value(self):
        p = self._selected_player()
        if p is None:
            return
        d = _suggest_value(self.game, p)
        modal.information(
            self, f"Trade value: {d['player']}",
            f"Market value: {_fmt_money(d['market_value'])}\n"
            f"Trade-block value: {_fmt_money(d['block_value'])} "
            "(15% discount)")

    def _on_simulate(self):
        ok, msg = _simulate_offers(self.game)
        if ok:
            modal.information(
                self, "Simulate offers",
                "Offer simulation complete — check your inbox for "
                "incoming offers.")
        else:
            modal.warning(self, "Simulate offers", msg)

    def _on_generate_interest(self):
        ok, msg = _generate_interest(self.game)
        if ok:
            modal.information(
                self, "Generate interest",
                "Interest generation complete — check the Trade "
                "Interest tab.")
            self._tabs.setCurrentIndex(1)
        else:
            modal.warning(self, "Generate interest", msg)

    # -- tab 2: interest --------------------------------------------------

    def _build_interest_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)
        self._interest_list = QListWidget()
        self._interest_list.itemDoubleClicked.connect(
            lambda _it: self._on_negotiate())
        lay.addWidget(self._interest_list, 1)
        btn_row = QHBoxLayout()
        neg_btn = QPushButton("Negotiate")
        neg_btn.clicked.connect(self._on_negotiate)
        btn_row.addWidget(neg_btn)
        dec_btn = QPushButton("Decline")
        dec_btn.clicked.connect(self._on_decline)
        btn_row.addWidget(dec_btn)
        btn_row.addStretch()
        lay.addLayout(btn_row)
        self._tabs.addTab(tab, "Interest")

    def _refresh_interest(self):
        self._interest_list.clear()
        self._interest_rows = _my_interest(self.game)
        if not self._interest_rows:
            self._interest_list.addItem(
                "No AI interest yet — use Generate Interest on your block.")
            return
        for r in self._interest_rows:
            bits = [r["player"], f"({r['team']})", r.get("interest") or ""]
            status = r.get("status") or "Open"
            if status != "Open":
                bits.append(f"[{status}]")
            item = QListWidgetItem(" ".join(b for b in bits if b))
            self._interest_list.addItem(item)

    def _interest_row(self):
        row = self._interest_list.currentRow()
        rows = getattr(self, "_interest_rows", [])
        if 0 <= row < len(rows):
            return rows[row]
        return None

    def _open_trade_with(self, team_name, player_id):
        """Jump to the Trade Center, preselecting a partner team/player."""
        try:
            self.navigate_to("trades")
            screen = None
            try:
                screen = self.main_window._screens.get("trades")
            except Exception:
                pass
            if screen is not None:
                widget = screen.widget() if hasattr(screen, "widget") \
                    else screen
                setter = getattr(widget, "set_teams", None)
                if callable(setter):
                    setter(team_name, player_id)
        except Exception:
            modal.information(
                self, "Negotiate",
                "Open the Trade Center to negotiate this deal.")

    def _on_negotiate(self):
        # Interest tab: jump to the trade center for this player,
        # preselecting the interested team and player.
        r = self._interest_row()
        if r is None:
            modal.information(self, "Negotiate",
                                    "Select an interest row first.")
            return
        # r has "team" (name) and "player" (name); resolve the player id
        # from the trade-block list.
        pid = None
        pname = str(r.get("player", ""))
        for p in getattr(self, "_mine_players", []):
            if str(getattr(p, "name",
                           getattr(p, "full_name", ""))) == pname:
                pid = _pid(p)
                break
        self._open_trade_with(r.get("team"), pid)

    def _on_negotiate_others(self):
        # Other Teams tab: jump to the trade center for the selected
        # block player, preselecting their team and player id directly.
        row = self._others_list.currentRow()
        rows = getattr(self, "_other_rows", [])
        if not (0 <= row < len(rows)):
            modal.information(self, "Negotiate",
                                    "Select a player first.")
            return
        d = rows[row]
        self._open_trade_with(d.get("team"), d.get("player_id"))

    def _on_decline(self):
        r = self._interest_row()
        if r is None:
            modal.information(self, "Decline interest",
                                    "Select an interest row first.")
            return
        _decline_interest(self.game, r["player"], r["team"])
        self._refresh_interest()

    # -- tab 3: other teams -----------------------------------------------

    def _build_others_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)
        self._others_list = QListWidget()
        self._others_list.itemDoubleClicked.connect(
            lambda _it: self._on_negotiate_others())
        lay.addWidget(self._others_list, 1)
        btn_row = QHBoxLayout()
        exp_btn = QPushButton("Express Interest")
        exp_btn.clicked.connect(self._on_express)
        btn_row.addWidget(exp_btn)
        neg_btn = QPushButton("Negotiate")
        neg_btn.clicked.connect(self._on_negotiate_others)
        btn_row.addWidget(neg_btn)
        btn_row.addStretch()
        lay.addLayout(btn_row)
        self._tabs.addTab(tab, "Other Teams")

    def _refresh_others(self):
        self._others_list.clear()
        self._other_rows = _others_blocks(self.game)
        if not self._other_rows:
            self._others_list.addItem("No other block players listed.")
            return
        for d in self._other_rows:
            item = QListWidgetItem(
                f"{d['player']}  ·  {d['position']} · {d['overall']} OVR  "
                f"({d['team']})")
            self._others_list.addItem(item)

    def _on_express(self):
        row = self._others_list.currentRow()
        rows = getattr(self, "_other_rows", [])
        if not (0 <= row < len(rows)):
            modal.information(self, "Express interest",
                                    "Select a player first.")
            return
        d = rows[row]
        _express_interest(self.game, d["player"], d["team"],
                          d.get("player_id", ""))
        self._status(f"Interest expressed in {d['player']} "
                     f"({d['team']}).")

    # -- refresh ------------------------------------------------------------

    def refresh(self):
        try:
            idx = self._tabs.currentIndex()
        except Exception:
            idx = 0
        try:
            self._refresh_mine()
        except Exception:
            pass
        if idx == 1:
            try:
                self._refresh_interest()
            except Exception:
                pass
        if idx == 2:
            try:
                self._refresh_others()
            except Exception:
                pass

    def _status(self, text):
        self._status_lbl.setText(text)
