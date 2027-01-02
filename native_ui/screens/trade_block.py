"""Trade Block screen: full 3-tab management.

Tabs (matching the Tkinter TradeBlockWindow and the web port):
1. My Block -- your trade block with filters (position pills, min OVR,
   max age), add/remove, Shop, Simulate Offers, Find Buyers.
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
    QDialog, QHBoxLayout, QLabel, QLineEdit,
    QAbstractItemView, QComboBox, QListWidget, QListWidgetItem,
    QFrame, QGridLayout, QPushButton, QScrollArea,
    QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt

from .base import (
    BaseScreen, avatar_icon, clear_layout, left_click, people_panel,
    soul_hero, team_accent, team_icon, user_team)

from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.theme import style_text


# Spice sweep: shared coloured bars (pos/severity pills, team disc)
# instead of the local plain-label copy -- see spice.py.
from .spice import heatmap_panel as _heatmap_panel
from .spice import spice_bar_panel as _coloured_bar_panel


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------


def _pid(p):
    return str(safe_call(lambda: getattr(p, "id", id(p)), "", context="trade_block/get_player_id"))


def _player_name(p):
    return safe_call(lambda: getattr(p, "full_name", "?"), "?", context="trade_block/get_player_name")


def _pos_str(p):
    from .base import player_pos
    return player_pos(p)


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
    if v < 0:
        return "-" + _fmt_money(-v)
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


def _listed_man(league, pid):
    """(player, his club) for a listing's id, whatever it was saved as."""
    import trade_market as tm
    for key in (pid, str(pid or ""), safe_call(lambda: int(pid), None)):
        player, team = tm.resolve_player(league, key)
        if player is not None:
            return player, team
    return None, None


def _my_interest(game):
    """Clubs after the men on your block: the bids they have made, and
    the ones found with Find buyers. One row a club and man."""
    league = _user_league(game)
    mine = getattr(_user_team(game), "team_name", "")
    out = []
    for li in _market_listings(game):
        if (li.get("source") != "user_block"
                or li.get("status", "open") != "open"
                or (li.get("seller") or mine) != mine):
            continue
        man, _team = _listed_man(league, li.get("player_id"))
        name = _player_name(man) if man is not None \
            else li.get("player_name") or ""
        seen = set(li.get("declined_teams") or [])
        for r in (li.get("ai_interest") or []) + (li.get("bids") or []):
            # Older saves kept the club as "Team(Name)".
            club = str(r.get("team") or "").removeprefix(
                "Team(").rstrip(")")
            if not club or club in seen or r.get("status") == "Declined":
                continue
            seen.add(club)
            out.append({"player": name, "man": man, "team": club,
                        "player_id": str(li.get("player_id") or ""),
                        "bid": "round" in r})
    return out


def _others_blocks(game):
    """Everyone the other clubs would move: the open listings on the
    trade market first, then each club's own block. Best first."""
    import trade_market as tm
    league = _user_league(game)
    mine = getattr(_user_team(game), "team_name", "")
    out, seen = [], set()

    def add(pid, seller, listing=None):
        man, team = _listed_man(league, pid)
        seller = seller or getattr(team, "team_name", "")
        if (man is None or _pid(man) in seen or seller == mine
                or getattr(team, "team_name", "") != seller):
            return
        seen.add(_pid(man))
        out.append({"man": man, "player": _player_name(man),
                    "player_id": _pid(man), "team": seller,
                    "position": _pos_str(man),
                    "overall": _seen_overall(game, man),
                    "listing": listing})

    for li in _market_listings(game):
        if li.get("status") == "open" and li.get("source") != "user_block":
            add(li.get("player_id"), li.get("seller"), li)
    for club, pids in tm.get_trade_blocks(league).items():
        for pid in list(pids or []):
            add(pid, club)
    for t in getattr(league, "teams", None) or []:
        if getattr(t, "league_name", "NHL") == "NHL":
            for p in getattr(t, "trade_block", None) or []:
                add(_pid(p), getattr(t, "team_name", ""))
    out.sort(key=lambda d: -d["overall"])
    return out


def _seen_overall(game, man):
    """Another club's man as your own scouts have him."""
    from .deadline import _ovr
    return safe_call(lambda: _ovr(man, _user_team(game)), 0,
                     context="trade_block/seen_overall") or 0


def _why_listed(d):
    """(words, tone): why this man can be had."""
    li = d.get("listing") or {}
    clubs = len({b.get("team") for b in li.get("bids") or []})
    tail = (f". {clubs} club{'s' if clubs != 1 else ''} asking"
            if clubs else "")
    if li.get("source") == "trade_request" or getattr(
            d["man"], "transfer_requested", False):
        return "He has asked to leave" + tail, "danger"
    if li.get("source") == "soft_sell":
        return "They would listen" + tail, "text_soft"
    if li:
        return "They want to move him" + tail, "accent"
    return "On their block", "text_soft"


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


def _is_client(game):
    gm = getattr(game, "game_manager", None) or game
    return (getattr(gm, "mp_client", None) is not None
            and getattr(gm, "mp_host", None) is None)


def _send_block(game, block):
    """On a multiplayer client the host keeps the real block: send it."""
    if not _is_client(game):
        return
    from mp_routes import _mp_route
    _mp_route(getattr(game, "game_manager", None) or game,
              "set_trade_block", {"player_ids": [_pid(p) for p in block]})


_HOST_ONLY = ("In multiplayer the host's computer runs the trade market. "
              "Your block is sent to it; offers come to your inbox.")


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
    _send_block(game, block)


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
    _send_block(game, block)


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
        if _is_client(game):
            return False, _HOST_ONLY
        # The engine reads the manager's list; this screen edits the
        # club's. Hand it the players you can see here.
        gm = getattr(game, "game_manager", None) or game
        gm.trade_block = list(_team_block_list(game) or [])
        # One round of calls a day for the same men. Each press used to
        # bring three new offers a man, until one was a gift.
        club = _user_team(game)
        asked = [str(getattr(gm, "current_date", "")),
                 sorted(str(getattr(p, "id", "")) for p in gm.trade_block)]
        if getattr(club, "block_calls_made", None) == asked:
            return False, ("The clubs have answered for today. Continue to "
                           "another day and they will look again.")
        fn()
        club.block_calls_made = asked
        return True, ""
    except Exception as e:
        return False, f"Simulation failed: {e}"


def _generate_interest(game):
    """Find Buyers: mirror of TradeBlockWindow.generate_trade_interest
    -- sync the manual block into real trade_market listings, then run the
    genuine AI bidder computation per listing. Returns (ok, message)."""
    if _is_client(game):
        return False, _HOST_ONLY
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
                                     else getattr(b, "team_name", str(b)))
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


def _decline_interest(game, player_name, team_name, player_id=""):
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
                if (li.get("player_name") != player_name
                        and str(li.get("player_id")) != str(player_id)):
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



def _expiry_label(player):
    try:
        import rfa_system as _rs
        if _rs.is_ufa(player):
            return "UFA"
        if _rs.is_rfa(player):
            return "RFA"
    except Exception:
        pass
    return "expiring"


def _roster_context(game):
    """Real roster context for the (often empty) My Block tab:
    expiring deals, cap picture, positional surplus/shortage."""
    team = _user_team(game)
    roster = safe_call(lambda: list(getattr(team, "roster", None) or []),
                       [], context="trade_block/_roster_context") or []
    ahl = safe_call(lambda: list(getattr(team, "ahl_roster", None) or []),
                    [], context="trade_block/_roster_context") or []

    def years(pl):
        c = getattr(pl, "contract", None)
        try:
            return int(getattr(c, "years_remaining", 99) or 99)
        except Exception:
            return 99

    expiring = [pl for pl in roster if years(pl) <= 1]
    expiring.sort(key=_player_salary, reverse=True)
    cap = {}
    try:
        from salary_cap_system import cap_breakdown
        cap = dict(cap_breakdown(team) or {})
    except Exception:
        cap = {}
    spots = {"F": 14, "D": 7, "G": 2}

    def group(pl):
        pos = _pos_str(pl)
        return "G" if pos == "G" else "D" if pos in ("LD", "RD", "D") else "F"

    depth = {}
    for g in ("F", "D", "G"):
        nhl = [pl for pl in roster if group(pl) == g]
        depth[g] = {
            "nhl": len(nhl),
            "ahl": len([pl for pl in ahl if group(pl) == g]),
            "spots": spots[g],
            "avg_ovr": (round(sum(_player_ovr(pl) for pl in nhl)
                              / len(nhl)) if nhl else 0),
        }
    pos_counts = {}
    for pl in roster:
        pos_counts[_pos_str(pl)] = pos_counts.get(_pos_str(pl), 0) + 1
    top_paid = sorted(roster, key=_player_salary, reverse=True)[:5]
    two_year = [pl for pl in roster if years(pl) == 2]
    return {"team": team, "roster_n": len(roster),
            "expiring": expiring, "cap": cap, "depth": depth,
            "pos_counts": pos_counts, "top_paid": top_paid,
            "two_year_n": len(two_year),
            "two_year_money": sum(_player_salary(pl) for pl in two_year),
            "expiring_money": sum(_player_salary(pl) for pl in expiring)}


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
            from .base import add_people_item
            add_people_item(self._list, item, p,
                                team=_user_team(self._game))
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

        self._hero_host = QWidget()
        self._hero_lay = QVBoxLayout(self._hero_host)
        self._hero_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._hero_host)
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
        filt_row.setContentsMargins(0, 0, 0, 0)
        self._filter_bar = QWidget()
        self._filter_bar.setLayout(filt_row)
        lay.addWidget(self._filter_bar)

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

        # Roster context: people/bar panels (real data), rebuilt in
        # _refresh_context. _ctx_labels survive as one-line captions
        # under each panel, not text walls.
        self._ctx_labels = {k: QLabel("") for k in
                            ("expiring", "cap", "depth", "others",
                             "interest")}
        for lbl in self._ctx_labels.values():
            style_text(lbl, "muted", 12, 600)
            lbl.setWordWrap(True)
        self._ctx_host = QWidget()
        self._ctx_lay = QVBoxLayout(self._ctx_host)
        self._ctx_lay.setContentsMargins(0, 0, 0, 0)
        self._ctx_lay.setSpacing(8)
        ctx_scroll = QScrollArea()
        ctx_scroll.setWidgetResizable(True)
        ctx_scroll.setFrameShape(QFrame.NoFrame)
        ctx_scroll.setWidget(self._ctx_host)
        lay.addWidget(ctx_scroll, 2)

        act_row = QHBoxLayout()
        add_btn = QPushButton("Add Players")
        add_btn.setToolTip("Put players from your roster on the block")
        add_btn.clicked.connect(self._on_add)
        act_row.addWidget(add_btn)
        remove_btn = QPushButton("Remove Selected")
        remove_btn.clicked.connect(self._on_remove)
        self._remove_btn = remove_btn
        act_row.addWidget(remove_btn)
        self._shop_btn = QPushButton("Shop to All Clubs")
        self._shop_btn.clicked.connect(self._on_shop)
        act_row.addWidget(self._shop_btn)
        self._value_btn = QPushButton("Suggest Value")
        self._value_btn.clicked.connect(self._on_value)
        act_row.addWidget(self._value_btn)
        sim_btn = QPushButton("Simulate Offers")
        sim_btn.clicked.connect(self._on_simulate)
        self._sim_btn = sim_btn
        act_row.addWidget(sim_btn)
        interest_btn = QPushButton("Find Buyers")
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
                "Nobody is on your block. Add Players puts a man on it; "
                "then Shop to All Clubs asks the league about him.")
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
            from .base import add_people_item
            add_people_item(self._block_list, item, p,
                            badge=_fmt_money(sal),
                            team=_user_team(self.game))
        # Nobody listed: the panels below take the room, not an empty box.
        self._block_list.setVisible(bool(self._mine_players))
        self._filter_bar.setVisible(total_block > 0)
        self._selected = None
        self._update_shop_state()
        self._refresh_context()

    def _player_index(self):
        """id/name -> player object across the league (for people
        rows from name-only market listings)."""
        idx = {}
        league = _user_league(self.game)
        for t in getattr(league, "teams", []) or []:
            for coll in ("roster", "ahl_roster", "prospects",
                         "trade_block"):
                for pl in getattr(t, coll, None) or []:
                    idx.setdefault(str(_pid(pl)), pl)
                    idx.setdefault(_player_name(pl), pl)
        return idx

    def _open_player(self, player):
        try:
            self.main_window.show_player(player)
        except Exception:
            pass

    def _refresh_hero(self):
        try:
            block = _user_block(self.game)
            interest = _my_interest(self.game)
            others = _others_blocks(self.game)
            ctx = _roster_context(self.game)
        except Exception:
            return
        cap = ctx.get("cap") or {}
        if block:
            best = max(block, key=_player_ovr)
            story = (f"{_player_name(best)} ({_player_ovr(best)} overall) "
                     "is the best man on your block. "
                     + (f"{len({r['team'] for r in interest})} clubs "
                        "have called."
                        if interest else
                        "Find Buyers asks who wants him."))
        elif ctx["expiring"]:
            story = (f"Nobody is on your block. {len(ctx['expiring'])} "
                     f"deals worth {_fmt_money(ctx['expiring_money'])} "
                     "run out this summer: trade or extend them.")
        else:
            story = ("Nobody is on your block, and no deals run out this "
                     "summer.")
        clear_layout(self._hero_lay)
        self._hero_lay.addWidget(soul_hero(
            "The trade market", story,
            [("On your block", len(block)),
             ("Calls about yours", len(interest)),
             ("To be had elsewhere", len(others)),
             ("Cap space", _fmt_money(cap.get("space", 0))
              if cap else "—"),
             ("Running out", _fmt_money(ctx["expiring_money"]))],
            team_accent(self.game)))

    def _refresh_context(self):
        labels = getattr(self, "_ctx_labels", None)
        if not labels or not hasattr(self, "_ctx_lay"):
            return
        try:
            ctx = _roster_context(self.game)
        except Exception:
            return
        accent = team_accent(self.game)
        team = user_team(self.game)
        from native_ui.team_colors import colors
        colours = colors(getattr(team, "team_name", "") if team else "")
        clear_layout(self._ctx_lay)
        # The captions sit inside the panels just thrown away, so they
        # are made again with them.
        for key in list(labels):
            labels[key] = QLabel("")
            style_text(labels[key], "muted", 12, 600)
            labels[key].setWordWrap(True)

        # Row 1: expiring people | cap bars + top paid | depth bars
        row1 = QHBoxLayout(); row1.setSpacing(8)
        exp = ctx["expiring"]
        exp_col = QWidget(); el = QVBoxLayout(exp_col)
        el.setContentsMargins(0, 0, 0, 0); el.setSpacing(4)
        el.addWidget(people_panel(
            "Expiring deals — shop or extend",
            [(pl, f"{_expiry_label(pl)} · "
                  f"{_fmt_money(_player_salary(pl))}")
             for pl in exp[:5]], accent, team_colours=colours,
            team=team, on_click=self._open_player,
            empty="No deals expire this year."))
        labels["expiring"].setText(
            (f"{_player_name(exp[0])} leads "
             f"{len(exp)} expiring deal(s); "
             f"{_fmt_money(ctx['expiring_money'])} comes off the books"
             + (f"; next summer {ctx['two_year_n']} more, "
                f"{_fmt_money(ctx['two_year_money'])}."
                if ctx.get("two_year_n") else "."))
            if exp else "No deals expire this year.")
        el.addWidget(labels["expiring"])
        row1.addWidget(exp_col, 1)

        cap = ctx["cap"]
        cap_col = QWidget(); cl = QVBoxLayout(cap_col)
        cl.setContentsMargins(0, 0, 0, 0); cl.setSpacing(4)
        if cap and cap.get("cap"):
            _committed_frac = (float(cap.get("total", 0) or 0)
                               / float(cap["cap"]))
            cl.addWidget(_coloured_bar_panel(
                "Cap picture",
                [{"label": "Committed", "value": cap.get("total", 0),
                  "max": cap["cap"],
                  "right": f"{_fmt_money(cap.get('total', 0))} "
                           f"({_committed_frac:.0%})",
                  "pill": ("OVER" if cap.get("over_cap") else
                           "TIGHT" if _committed_frac > 0.88 else
                           "HEALTHY"),
                  "pill_kind": ("bad" if _committed_frac > 0.97 else
                                "warn" if _committed_frac > 0.88
                                else "good")},
                 {"label": "Space", "value": max(0, cap.get("space", 0)),
                  "max": cap["cap"],
                  "right": _fmt_money(cap.get("space", 0)),
                  "pill": "OVER CAP" if cap.get("over_cap") else "ROOM",
                  "pill_kind": "bad" if cap.get("over_cap") else "good"},
                 {"label": "Floor", "value": cap.get("floor", 0),
                  "max": cap["cap"],
                  "right": _fmt_money(cap.get("floor", 0)),
                  "pill": ("UNDER FLOOR" if cap.get("under_floor")
                           else "CLEARED"),
                  "pill_kind": ("bad" if cap.get("under_floor")
                                else "info")}], accent,
                team_name=getattr(team, "team_name", "") or ""))
        cl.addWidget(people_panel(
            "Top cap hits",
            [(pl, _fmt_money(_player_salary(pl)))
             for pl in ctx.get("top_paid", [])[:3]], accent,
            team_colours=colours, team=team,
            on_click=self._open_player, empty="No contracts loaded."))
        labels["cap"].setText(
            f"Roster: {ctx['roster_n']}/23"
            + (f" · Space {_fmt_money(cap.get('space', 0))} of "
               f"{_fmt_money(cap.get('cap', 0))}" if cap else "")
            + (" · OVER THE CAP" if cap.get("over_cap") else "")
            + (" · UNDER THE FLOOR" if cap.get("under_floor") else ""))
        cl.addWidget(labels["cap"])
        row1.addWidget(cap_col, 1)

        names = {"F": "Forwards", "D": "Defence", "G": "Goalies"}
        depth_rows = []
        for g in ("F", "D", "G"):
            d = ctx["depth"][g]
            diff = d["nhl"] - d["spots"]
            tag = (f"surplus +{diff}" if diff > 0 else
                   f"shortage {diff}" if diff < 0 else "at spots")
            depth_rows.append(
                {"label": names[g], "pos": g if g in ("G", "D") else "C",
                 "value": d["nhl"], "max": max(d["spots"], d["nhl"], 1),
                 "right": f"{d['nhl']}/{d['spots']} · {d['ahl']} AHL · "
                          f"{d['avg_ovr']} avg OVR",
                 "pill": tag.upper(),
                 "pill_kind": ("good" if diff > 0 else
                               "bad" if diff < 0 else "info")})
        pc = ctx.get("pos_counts", {})
        _pos_max = max(1, max(pc.values()) if pc else 1)
        pos_rows = [{"label": "", "pos": pos, "value": pc.get(pos, 0),
                     "max": _pos_max, "right": str(pc.get(pos, 0)),
                     "pill": ("DEEPEST" if pc.get(pos, 0) >= _pos_max
                              else "THIN" if pc.get(pos, 0) <= 1
                              else "COVERED"),
                     "pill_kind": ("gold" if pc.get(pos, 0) >= _pos_max
                                   else "bad" if pc.get(pos, 0) <= 1
                                   else "good")}
                    for pos in ("C", "LW", "RW", "LD", "RD", "G")]
        depth_col = QWidget(); dl = QVBoxLayout(depth_col)
        dl.setContentsMargins(0, 0, 0, 0); dl.setSpacing(4)
        bars_row = QHBoxLayout(); bars_row.setSpacing(8)
        _tname = getattr(team, "team_name", "") or ""
        bars_row.addWidget(_heatmap_panel(
            "Positional depth", depth_rows, accent, team_name=_tname), 1)
        bars_row.addWidget(_heatmap_panel(
            "By position", pos_rows, accent, team_name=_tname), 1)
        dl.addLayout(bars_row)
        weakest = min(ctx["depth"].items(),
                      key=lambda kv: kv[1]["avg_ovr"])
        labels["depth"].setText(
            " · ".join(f"{names[g]}: {ctx['depth'][g]['nhl']}/"
                       f"{ctx['depth'][g]['spots']}"
                       for g in ("F", "D", "G"))
            + f" — weakest group: {names[weakest[0]]} "
              f"({weakest[1]['avg_ovr']} avg OVR), the natural "
              "trade target.")
        dl.addWidget(labels["depth"])
        self._ctx_lay.addLayout(row1, 1)
        # Depth bars full width: three people/bar columns overflowed.
        depth_row = QHBoxLayout(); depth_row.setSpacing(8)
        depth_row.addWidget(depth_col, 1)
        self._ctx_lay.addLayout(depth_row)

        # Row 2: other blocks people | interest people
        row2 = QHBoxLayout(); row2.setSpacing(8)
        try:
            others = _others_blocks(self.game)
        except Exception:
            others = []
        try:
            interest = _my_interest(self.game)
        except Exception:
            interest = []
        index = self._player_index()
        other_entries = []
        for d in others[:6]:
            pl = index.get(str(d.get("player_id") or "")) \
                or index.get(d.get("player") or "")
            if pl is not None:
                other_entries.append((pl, d.get("team", "")))
        others_col = QWidget(); ol = QVBoxLayout(others_col)
        ol.setContentsMargins(0, 0, 0, 0); ol.setSpacing(4)
        ol.addWidget(people_panel(
            "Around the league — other blocks", other_entries, accent,
            team=_user_team(self.game),
            on_click=self._open_player,
            empty=("No other clubs have anyone on the block right "
                   "now. Check the Other Teams tab as the deadline "
                   "heats up." if not others else
                   "Listed players could not be resolved.")))
        labels["others"].setText(
            f"{len(others)} men listed by other clubs. "
            "See the Other Teams tab." if others else
            "No other clubs have anyone on the block right now.")
        ol.addWidget(labels["others"])
        row2.addWidget(others_col, 1)

        int_entries = []
        seen = set()
        for r in interest:
            pl = index.get(str(r.get("player_id") or "")) \
                or index.get(r.get("player") or "")
            if pl is not None and _pid(pl) not in seen:
                seen.add(_pid(pl))
                int_entries.append(
                    (pl, f"{r.get('team', '')}"
                         + (f" · {r['interest']}"
                            if r.get("interest") else "")))
        int_col = QWidget(); il = QVBoxLayout(int_col)
        il.setContentsMargins(0, 0, 0, 0); il.setSpacing(4)
        il.addWidget(people_panel(
            "Interest in your players", int_entries[:6], accent,
            team_colours=colours, team=team,
            on_click=self._open_player,
            empty="Nobody has called yet. Add a player to your block, "
                  "then Find Buyers or Shop to All Clubs — "
                  "offers land in the Interest tab."))
        labels["interest"].setText(
            f"{len(interest)} calls. Answer them on the Interest tab." if interest else
            "Nobody has called yet.")
        il.addWidget(labels["interest"])
        row2.addWidget(int_col, 1)
        self._ctx_lay.addLayout(row2, 1)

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
                from game_classes import is_human_managed
                from trade_engine import shop_player
                # A friend's club answers for itself, on the Trades screen.
                offers = shop_player(p, team, league=league, teams=[
                    t for t in (getattr(league, "teams", None) or [])
                    if not is_human_managed(t)])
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
                        "Try Find Buyers, or lower the ask by "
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
                self, "Find buyers",
                "The clubs who would take one of your men are on the "
                "Interest tab.")
            self._tabs.setCurrentIndex(1)
        else:
            modal.warning(self, "Find buyers", msg)

    # -- tab 2: interest --------------------------------------------------

    def _scroll_grid(self, parent_lay):
        """A grid of cards that scrolls."""
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(0, 0, 4, 0)
        grid.setSpacing(10)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        area.setWidget(host)
        parent_lay.addWidget(area, 1)
        return grid

    def _build_interest_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)
        self._interest_say = QLabel("")
        self._interest_say.setWordWrap(True)
        style_text(self._interest_say, "text_soft", 13)
        lay.addWidget(self._interest_say)
        self._interest_grid = self._scroll_grid(lay)
        self._tabs.addTab(tab, "Interest")

    def _man_card(self, man, line, why=None, club=""):
        """A man with his face, his line, why he is here; (card, layout)
        so the caller can add what can be done with him."""
        from .fog_display import archetype_label
        card = QFrame()
        card.setObjectName("tile")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(10)
        face = QLabel()
        face.setPixmap(avatar_icon(man, size=56).pixmap(56, 56))
        face.setCursor(Qt.PointingHandCursor)
        face.mouseReleaseEvent = left_click(lambda: self._open_player(man))
        top.addWidget(face)
        words = QVBoxLayout()
        words.setSpacing(1)
        name = QPushButton(_player_name(man))
        name.setObjectName("link-btn")
        name.setCursor(Qt.PointingHandCursor)
        name.clicked.connect(lambda _=False: self._open_player(man))
        words.addWidget(name, 0, Qt.AlignLeft)
        for text, tone in ((line, "text_soft"),
                           (archetype_label(man) or "", "muted")):
            lab = QLabel(text)
            style_text(lab, tone, 12)
            words.addWidget(lab)
        top.addLayout(words, 1)
        icon = team_icon(club, 26) if club else None
        if icon is not None:
            badge = QLabel()
            badge.setPixmap(icon.pixmap(26, 26))
            badge.setToolTip(club)
            top.addWidget(badge, 0, Qt.AlignTop)
        lay.addLayout(top)
        if why:
            lab = QLabel(why[0])
            lab.setWordWrap(True)
            style_text(lab, why[1], 12, 600)
            lay.addWidget(lab)
        return card, lay

    @staticmethod
    def _terms(man):
        years = safe_call(lambda: int(man.contract.years_remaining), 0) or 0
        return (f"{_fmt_money(_player_salary(man))}, "
                + ("deal runs out" if years <= 1 else f"{years} years left"))

    def _refresh_interest(self):
        rows = _my_interest(self.game)
        clear_layout(self._interest_grid)
        team = _user_team(self.game)
        by_man = {}
        for r in rows:
            if r["man"] is not None:
                by_man.setdefault(_pid(r["man"]), []).append(r)
        if by_man:
            clubs = len({r["team"] for r in rows})
            self._interest_say.setText(
                f"{clubs} club{'s' if clubs != 1 else ''} asking about "
                f"{len(by_man)} of your men.")
        else:
            block = _user_block(self.game)
            self._interest_say.setText(
                "Nobody has called about the men on your block yet. Find "
                "buyers asks around." if block else
                "Nobody has called, because nobody is on your block. These "
                "men's deals run out this summer: put one up and clubs "
                "start calling.")
        cards = []
        for group in by_man.values():
            man = group[0]["man"]
            card, lay = self._man_card(
                man, f"{_pos_str(man)}, {_player_ovr(man)} overall, "
                f"{man.age}. {self._terms(man)}")
            group.sort(key=lambda r: not r["bid"])
            for r in group[:6]:
                row = QHBoxLayout()
                badge = QLabel()
                icon = team_icon(r["team"], 22)
                if icon is not None:
                    badge.setPixmap(icon.pixmap(22, 22))
                row.addWidget(badge)
                lab = QLabel(r["team"] + (", made a bid" if r["bid"]
                                          else ""))
                style_text(lab, "text", 12)
                row.addWidget(lab, 1)
                talk = QPushButton("Talk")
                talk.clicked.connect(
                    lambda _=False, d=r: self._open_trade_with(
                        d["team"], d["player_id"]))
                no = QPushButton("Not him")
                no.clicked.connect(lambda _=False, d=r: self._turn_away(d))
                row.addWidget(talk)
                row.addWidget(no)
                lay.addLayout(row)
            if len(group) > 6:
                lab = QLabel(f"And {len(group) - 6} more clubs: " + ", ".join(
                    r["team"] for r in group[6:]))
                lab.setWordWrap(True)
                style_text(lab, "muted", 12)
                lay.addWidget(lab)
            lay.addStretch()
            cards.append(card)
        if not by_man:
            block = _user_block(self.game)
            for man in (block or _roster_context(self.game)["expiring"])[:9]:
                card, lay = self._man_card(
                    man, f"{_pos_str(man)}, {_player_ovr(man)} overall, "
                    f"{man.age}. {self._terms(man)}",
                    ("On your block", "accent") if block else None,
                    getattr(team, "team_name", ""))
                go = QPushButton("Find buyers" if block
                                 else "Put him on the block")
                go.clicked.connect(
                    (lambda _=False: self._on_generate_interest()) if block
                    else lambda _=False, m=man: self._put_up(m))
                lay.addWidget(go, 0, Qt.AlignLeft)
                cards.append(card)
        for i, card in enumerate(cards):
            self._interest_grid.addWidget(card, i // 3, i % 3)
        self._interest_grid.setRowStretch(len(cards) // 3 + 1, 1)

    def _put_up(self, man):
        _block_add(self.game, [_pid(man)])
        self._status(f"{_player_name(man)} is on your block.")
        self.refresh()

    def _turn_away(self, r):
        _decline_interest(self.game, r["player"], r["team"], r["player_id"])
        self._refresh_interest()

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

    # -- tab 3: other teams -----------------------------------------------

    def _build_others_tab(self):
        tab = QWidget()
        lay = QVBoxLayout(tab)
        row = QHBoxLayout()
        self._others_say = QLabel("")
        style_text(self._others_say, "text_soft", 13)
        row.addWidget(self._others_say, 1)
        self._others_pos = QComboBox()
        self._others_pos.addItems(
            ["Everyone", "C", "LW", "RW", "LD", "RD", "G"])
        self._others_sort = QComboBox()
        self._others_sort.addItems(["Best first", "Youngest", "Cheapest"])
        for box in (self._others_pos, self._others_sort):
            box.currentIndexChanged.connect(
                lambda _i: self._refresh_others())
            row.addWidget(box)
        lay.addLayout(row)
        self._others_grid = self._scroll_grid(lay)
        self._tabs.addTab(tab, "Other Teams")

    def _refresh_others(self):
        everyone = _others_blocks(self.game)
        want = self._others_pos.currentText()
        rows = [d for d in everyone
                if self._others_pos.currentIndex() == 0
                or d["position"] == want]
        key = self._others_sort.currentIndex()
        if key == 1:
            rows.sort(key=lambda d: d["man"].age)
        elif key == 2:
            rows.sort(key=lambda d: _player_salary(d["man"]))
        clear_layout(self._others_grid)
        asked = sum(_why_listed(d)[1] == "danger" for d in everyone)
        self._others_say.setText(
            f"{len(everyone)} men can be had"
            + (f", {asked} of them asked to leave" if asked else "")
            + (f". Showing {min(30, len(rows))}." if len(rows) > 30 else ".")
            if everyone else "No other club has a man up for trade today.")
        for i, d in enumerate(rows[:30]):
            man = d["man"]
            card, lay = self._man_card(
                man, f"{d['position']}, {d['overall']} overall, {man.age}. "
                f"{self._terms(man)}", _why_listed(d), d["team"])
            acts = QHBoxLayout()
            offer = QPushButton("Make an offer")
            offer.clicked.connect(
                lambda _=False, r=d: self._open_trade_with(
                    r["team"], r["player_id"]))
            watch = QPushButton("Watch him")
            watch.setToolTip("Puts him on your trade shortlist")
            watch.clicked.connect(lambda _=False, r=d: self._on_express(r))
            acts.addWidget(offer)
            acts.addWidget(watch)
            acts.addStretch()
            lay.addLayout(acts)
            self._others_grid.addWidget(card, i // 3, i % 3)
        self._others_grid.setRowStretch(len(rows[:30]) // 3 + 1, 1)

    def _on_express(self, d):
        _express_interest(self.game, d["player"], d["team"], d["player_id"])
        self._status(f"{d['player']} ({d['team']}) is on your shortlist.")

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
        try:
            self._refresh_hero()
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
