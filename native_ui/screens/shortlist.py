"""Shortlist screen: player shortlist management.

Ports main.py open_shortlist_window (shortlist_system.ShortlistView).
Categories: Trade Targets, Free Agent Targets, Draft Prospects,
Future Prospects, Development Watch, Injury Replacements, Custom.
Priorities: High / Medium / Low. Per-entry notes.

Game data used (all real):
  - shortlist_system.ShortlistManager (per-save storage)
  - shortlist_system.ShortlistEntry (player_id, category, priority, notes)
"""
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QTextEdit, QVBoxLayout, QWidget,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt

from .base import (BaseScreen, clear_layout, people_panel, player_pos,
                   soul_hero, team_accent, tier_label, user_team, _ovr,
                   shown_ovr)
from .fog_display import ovr_estimate
from .spice import spice_bar_panel
from ..widgets.player_table import PlayerTable

from native_ui.palette import rating_color
from native_ui.safe import safe_call
from native_ui.dialogs import modal


CATEGORIES = [
    "Trade Targets",
    "Free Agent Targets",
    "Draft Prospects",
    "Future Prospects",
    "Development Watch",
    "Injury Replacements",
    "Custom",
]

PRIORITIES = {1: "High Priority", 2: "Medium Priority", 3: "Low Priority"}


_CATEGORY = Qt.UserRole + 7        # which list a row stands on


def _league_players(league):
    """{id: player} for everyone who can go on a list."""
    pools = [getattr(league, src, None) or []
             for src in ("free_agents", "draft_prospects")]
    for t in getattr(league, "teams", None) or []:
        pools += [getattr(t, src, None) or []
                  for src in ("roster", "ahl_roster", "prospects")]
    return {str(p.id): p for pool in pools for p in pool}


class AddPlayerDialog(QDialog):
    """Add a player to the shortlist."""

    def __init__(self, game, parent=None):
        super().__init__(parent)
        self.game = game
        self.setWindowTitle("Add to Shortlist")
        self.setMinimumWidth(450)

        layout = QFormLayout(self)

        self._table = PlayerTable()
        # Get main_window from parent (the screen) if available
        main_window = getattr(parent, "main_window", None)
        if main_window:
            self._table.set_main_window(main_window)
        self._selected = None
        self._table.player_clicked.connect(self._on_pick)
        self._search = QLineEdit()
        self._search.setPlaceholderText(
            "Search every club, the farm, free agents and the draft…")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self._show_matches)
        layout.addRow(self._search)
        layout.addRow(self._table)

        self._category = QComboBox()
        self._category.addItems(CATEGORIES)
        layout.addRow("Category:", self._category)

        self._priority = QComboBox()
        self._priority.addItems(
            ["High Priority", "Medium Priority", "Low Priority"])
        layout.addRow("Priority:", self._priority)

        self._notes = QTextEdit()
        self._notes.setMaximumHeight(80)
        self._notes.setPlaceholderText("Notes (optional)…")
        layout.addRow("Notes:", self._notes)

        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

        self._load_players()

    def _load_players(self):
        gm = safe_call(lambda: getattr(self.game, "game_manager", None),
                       context="shortlist/get_game_manager") or self.game
        league = safe_call(lambda: gm.league, context="shortlist/load_league")
        # Free agents and the draft first: they are what most lists hold.
        self._everyone = list(_league_players(league).values())
        self._show_matches("")

    def _show_matches(self, text):
        words = text.lower().split()
        self._selected = None
        self._table.set_players(
            [p for p in self._everyone
             if all(w in (getattr(p, "full_name", "") or "").lower()
                    for w in words)][:500])

    def _on_pick(self, player):
        self._selected = player

    def get_entry(self):
        prio_map = {"High Priority": 1, "Medium Priority": 2, "Low Priority": 3}
        return {
            "player": self._selected,
            "category": self._category.currentText(),
            "priority": prio_map[self._priority.currentText()],
            "notes": self._notes.toPlainText().strip(),
        }


class ShortlistScreen(BaseScreen):
    _index = None           # {id: player}, built by the last full refresh
    title = "Shortlist"

    def _build_body(self):
        # Soul hero: who you're watching, in tiles not a text list.
        self._hero_host = QWidget()
        self._hero_lay = QVBoxLayout(self._hero_host)
        self._hero_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._hero_host)
        # Category filter
        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Category:"))
        self._cat_filter = QComboBox()
        self._cat_filter.addItem("All")
        self._cat_filter.addItems(CATEGORIES)
        self._cat_filter.currentIndexChanged.connect(
            lambda _i: self.refresh(keep_index=True))
        filter_row.addWidget(self._cat_filter)
        filter_row.addStretch()

        add_btn = QPushButton("＋ Add Player")
        add_btn.setObjectName("primary-btn")
        add_btn.setCursor(Qt.PointingHandCursor)
        add_btn.clicked.connect(self._add_player)
        filter_row.addWidget(add_btn)
        self._layout.addLayout(filter_row)

        # Entry list
        self._list = QListWidget()
        self._list.itemDoubleClicked.connect(self._view_player)
        self._layout.addWidget(self._list, 1)
        self._suggest_host = QWidget()
        self._suggest_lay = QVBoxLayout(self._suggest_host)
        self._suggest_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._suggest_host, 1)

        # Actions
        btn_row = QHBoxLayout()
        remove_btn = QPushButton("Remove")
        remove_btn.setCursor(Qt.PointingHandCursor)
        remove_btn.clicked.connect(self._remove_selected)
        btn_row.addWidget(remove_btn)
        btn_row.addStretch()
        self._layout.addLayout(btn_row)

    def _manager(self):
        try:
            _ss = importlib.import_module("shortlist_system")
            gm = safe_call(lambda: getattr(self.game, "game_manager", None),
                           context="shortlist/get_game_manager") or self.game
            save_key = None
            try:
                import trade_market as _tm
                league = safe_call(lambda: gm.league,
                                   context="shortlist/load_league")
                if league is not None and hasattr(
                        _tm, "league_shortlist_key"):
                    save_key = _tm.league_shortlist_key(league)
            except Exception:
                pass
            return _ss.ShortlistManager(save_key=save_key)
        except Exception:
            return None

    def _add_player(self):
        dlg = AddPlayerDialog(self.game, self)
        if modal.exec_dialog(dlg) != QDialog.Accepted:
            return
        entry = dlg.get_entry()
        if entry["player"] is None:
            modal.warning(
                self, "Shortlist", "Select a player first.")
            return
        try:
            mgr = self._manager()
            if mgr is not None:
                ok = mgr.add_player(
                    str(getattr(entry["player"], "id", "")),
                    getattr(entry["player"], "full_name", "?"),
                    entry["category"],
                    notes=entry["notes"],
                    priority=entry["priority"],
                    on_date=getattr(self.game, "current_date", None),
                )
                if not ok:
                    modal.warning(
                        self, "Already on Shortlist",
                        f"{getattr(entry['player'], 'full_name', '?')} "
                        f"is already in {entry['category']}.")
            self.refresh()
        except Exception as ex:
            modal.warning(self, "Shortlist", f"Failed: {ex}")

    def _remove_selected(self):
        item = self._list.currentItem()
        if not item:
            return
        pid = item.data(Qt.UserRole)
        if pid is None:
            return
        try:
            mgr = self._manager()
            if mgr is not None:
                # This entry only: he may be on another list as well.
                mgr.remove_player(pid, item.data(_CATEGORY))
            self.refresh()
        except Exception as ex:
            modal.warning(self, "Shortlist", f"Failed: {ex}")

    def _view_player(self, item):
        player = item.data(Qt.UserRole + 1)
        if player is not None:
            try:
                self.main_window.show_player(player)
            except Exception:
                pass

    # -- soul panels ---------------------------------------------------

    def _league(self):
        gm = getattr(self.game, "game_manager", None) or self.game
        return getattr(gm, "league", None) or getattr(
            self.game, "league", None)

    def _open(self, player):
        try:
            self.main_window.show_player(player)
        except Exception:
            pass

    def _hero(self, entries, tracked):
        accent = team_accent(self.game)
        high = sum(1 for e in entries
                   if getattr(e, "priority", 3) == 1)
        cats = len({getattr(e, "category", "") for e in entries} - {""})
        best = max((shown_ovr(p, user_team(self.game))
                    for p, _b in tracked), default=0)
        fa = list(getattr(self._league(), "free_agents", []) or [])
        if entries:
            top = tracked[0][0] if tracked else None
            story = (f"{len(entries)} name(s) on the board"
                     + (f" — {getattr(top, 'full_name', '?')} leads it."
                        if top else "."))
        else:
            story = ("Nobody tracked yet — the best free agents and "
                     "your core are below; Add Player puts a name "
                     "on the board.")
        clear_layout(self._hero_lay)
        self._hero_lay.addWidget(soul_hero(
            "Who you're watching", story,
            [("Tracked", len(entries)), ("High priority", high),
             ("Categories", cats),
             ("Best tracked OVR", best or "—"),
             ("Free agents", len(fa))], accent))

    def _fill_suggestions(self, entries=(), tracked=()):
        """People/bar panels, never a void: tracked faces when the
        board has names, best free agents + your core when it doesn't."""
        try:
            accent = team_accent(self.game)
            team = user_team(self.game)
            from native_ui.team_colors import colors
            colours = colors(getattr(team, "team_name", "")
                             if team else "")
            clear_layout(self._suggest_lay)
            row = QHBoxLayout(); row.setSpacing(8)
            if tracked:
                row.addWidget(people_panel(
                    "On your board", tracked[:8], accent,
                    team_colours=colours, team=team,
                    on_click=self._open), 2)
                _prio_kind = {1: "bad", 2: "warn", 3: "info"}
                prio_rows = [
                    {"label": PRIORITIES[k].replace(" Priority", ""),
                     "value": sum(1 for e in entries
                                  if getattr(e, "priority", 3) == k),
                     "max": max(1, len(entries)),
                     "right": str(sum(1 for e in entries
                                      if getattr(e, "priority", 3) == k)),
                     "pill": PRIORITIES[k].split()[0].upper(),
                     "pill_kind": _prio_kind[k]}
                    for k in (1, 2, 3)]
                _cat_kind = ["bad", "warn", "violet", "info", "good",
                             "gold", "neutral"]
                cat_rows = [
                    {"label": c,
                     "value": sum(1 for e in entries
                                  if getattr(e, "category", "") == c),
                     "max": max(1, len(entries)),
                     "right": str(sum(1 for e in entries
                                      if getattr(e, "category", "") == c)),
                     "pill_kind": _cat_kind[CATEGORIES.index(c)
                                            % len(_cat_kind)]}
                    for c in CATEGORIES
                    if any(getattr(e, "category", "") == c
                           for e in entries)]
                side = QWidget(); sl = QVBoxLayout(side)
                sl.setContentsMargins(0, 0, 0, 0); sl.setSpacing(8)
                sl.addWidget(spice_bar_panel("By priority", prio_rows, accent))
                if cat_rows:
                    sl.addWidget(spice_bar_panel("By category", cat_rows,
                                                 accent))
                row.addWidget(side, 1)
            else:
                league = self._league()
                fa = list(getattr(league, "free_agents", []) or [])
                fa.sort(key=lambda p: shown_ovr(p, team), reverse=True)
                prospects = list(
                    getattr(league, "draft_prospects", []) or [])
                prospects.sort(key=lambda p: shown_ovr(p, team),
                               reverse=True)
                roster = sorted(
                    list(getattr(team, "roster", []) or []),
                    key=_ovr, reverse=True) if team else []
                self._list.setMaximumHeight(64)
                row.addWidget(people_panel(
                    "Top free agents to track",
                    [(p, f"Age {getattr(p, 'age', '?')}")
                     for p in fa[:7]], accent, team=team, on_click=self._open,
                    empty="No free agents listed."), 1)
                row.addWidget(people_panel(
                    "Your core (protect / extend)",
                    [(p, "CORE") for p in roster[:7]], accent,
                    team_colours=colours, team=team,
                    on_click=self._open,
                    empty="No roster loaded."), 1)
            self._suggest_lay.addLayout(row, 1)
            if not tracked and prospects:
                self._suggest_lay.addWidget(spice_bar_panel(
                    "Draft prospects to watch (OVR)",
                    [{"label": getattr(p, "full_name", "?"),
                      "sub": f"Age {getattr(p, 'age', '?')}",
                      "player": p, "pos": player_pos(p),
                      # 40-100 scale: raw /100 made every prospect
                      # bar ~2/3 grey; tier colour at 65-69 is grey.
                      "value": max(0, ovr - 40), "max": 60,
                      "colour": rating_color(ovr),
                      "right": ovr_estimate(p, team)[0],
                      "pill": tier_label(ovr, p).upper(),
                      "pill_kind": ("gold" if ovr >= 85 else
                                    "good" if ovr >= 75 else
                                    "info" if ovr >= 65
                                    else "neutral")}
                     for p in prospects[:6]
                     for ovr in (shown_ovr(p, team),)], accent,
                    team_name=getattr(team, "team_name", "") or ""))
            self._suggest_host.show()
        except Exception as e:
            print(f"[shortlist] suggestions failed: {e}")

    def refresh(self, keep_index=False):
        self._list.clear()
        self._list.setMaximumHeight(16777215)
        cat_filter = self._cat_filter.currentText()
        try:
            mgr = self._manager()
            if mgr is None:
                self._list.addItem("Shortlist unavailable.")
                self._hero([], [])
                self._fill_suggestions()
                return
            entries = list(getattr(mgr, "entries", None) or [])
            entries.sort(key=lambda e: (
                getattr(e, "priority", 3),
                getattr(e, "player_name", "")))
            # Resolve player objects once (rosters + FA + prospects);
            # entries store the player's `id` (see _add_player).
            league = self._league()
            index = self._index if keep_index else None
            if index is None:
                index = self._index = _league_players(league)
            shown = 0
            tracked = []
            for e in entries:
                player_obj = index.get(str(getattr(e, "player_id", "")))
                if player_obj is not None:
                    prio = PRIORITIES.get(
                        getattr(e, "priority", 3), "?")
                    tracked.append((player_obj,
                                    f"{prio.split()[0].upper()} · "
                                    f"{getattr(e, 'category', '')}"))
                cat = getattr(e, "category", "")
                if cat_filter != "All" and cat != cat_filter:
                    continue
                prio = PRIORITIES.get(getattr(e, "priority", 3), "?")
                name = getattr(e, "player_name", "?")
                notes = getattr(e, "notes", "")
                text = f"[{prio}] {name} — {cat}"
                if notes:
                    text += f" ({notes[:40]})"
                item = QListWidgetItem(text)
                item.setData(Qt.UserRole, getattr(e, "player_id", ""))
                item.setData(Qt.UserRole + 1, player_obj)
                item.setData(_CATEGORY, cat)
                if player_obj is not None:
                    from .base import add_people_item
                    add_people_item(self._list, item, player_obj,
                                    badge=f"{prio.split()[0].upper()} · {cat}",
                                    team=user_team(self.game))
                else:
                    self._list.addItem(item)
                shown += 1
            self._hero(entries, tracked)
            if not shown:
                self._list.addItem(
                    "Shortlist is empty — Add Player to track targets."
                    if not entries else
                    f"No entries in {cat_filter} — switch the filter "
                    "or Add Player.")
            self._fill_suggestions(entries, tracked)
        except Exception as ex:
            self._list.addItem(f"Could not load shortlist: {ex}")
