"""EHM-style name actions for every screen (Lane C, 2026-12-24).

Dec 23-24 Tk fixes made player/team names clickable + right-clickable on
dashboard/standings/Trade Block (qa_gui_clickthrough 11/11). The native
port only had that on roster/lines/camp/scouting (custom context menus)
plus ad-hoc cellClicked handlers; 35 screens use QTableWidget and most
names were dead text.

This app-level event filter gives every QTableWidget/QListWidget that does
not already own a custom context menu:
  * right-click / Menu key / Shift+F10 -> context menu (View Profile /
    View Team / Open in Trade Center) when the row resolves to a player
    or team;
  * double-click on a name cell -> profile/team, except on screens where
    double-click already means something else (draft pick, line edit...).

Resolution order: Qt.UserRole payload (player object or team-name string)
anywhere in the row, then exact cell text, then longest player/team name
contained in the row text (Trade Block rows are "85 OVR  Name · C ...").
Never raises; unresolved rows fall through to default Qt behaviour.
"""
import re
import time

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QDialog, QListWidget, QMenu, QTableWidget

from native_ui.dialogs import modal

# Screens where double-click has its own meaning -- context menu still works.
_NO_DBLCLICK_SCREENS = {
    "draft", "fantasy_draft", "lines", "camp", "setup", "save", "compare",
    "shortlist", "jersey_numbers", "multiplayer", "season_goals",
    "finances", "roster", "contracts", "scouting", "trade_block",
}


def _own_words(name, text):
    """True when ``name`` stands in ``text`` as whole words."""
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text) is not None


class NameActionFilter(QObject):
    def __init__(self, main_window, parent=None):
        super().__init__(parent)
        self._mw = main_window
        self._index = None        # (players_by_name, teams_by_name, player_team)
        self._index_at = 0.0
        self._index_state = None

    # -- index ---------------------------------------------------------
    @staticmethod
    def _pool_values(pool):
        """Player pool as a list. all_players is a dict BY ID -- iterating
        it yielded ids, so the index held only team-roster players
        (814 of 2,190) and every free agent / unsigned prospect name
        was dead. Dict pools contribute their values."""
        if not pool:
            return []
        if isinstance(pool, dict):
            return list(pool.values())
        return list(pool)

    def _build_index(self):
        players, teams, pteam = {}, {}, {}
        by_id_team = {}
        game = getattr(self._mw, "game", None)
        gm = getattr(game, "game_manager", None) or game
        league = getattr(gm, "league", None)

        def add(p, tname=""):
            nm = getattr(p, "full_name", "") or getattr(p, "name", "")
            if not nm:
                return
            # Duplicates: keep every same-name player; resolution
            # disambiguates by row team / payload identity instead of
            # silently routing to whichever was indexed first.
            lst = players.setdefault(nm, [])
            if not any(q is p for q in lst):
                lst.append(p)
            if tname:
                by_id_team[id(p)] = tname
                pteam.setdefault(nm, tname)

        for t in self._pool_values(getattr(league, "teams", None)):
            tname = getattr(t, "team_name", "") or ""
            if tname:
                teams[tname] = t
            for attr in ("roster", "ahl_roster", "prospects"):
                for p in self._pool_values(getattr(t, attr, None)):
                    add(p, tname)
        # Free agents, draft class, unsigned -- the missing ~1,400.
        db = getattr(gm, "database_manager", None)
        for p in self._pool_values(getattr(db, "all_players", None)):
            add(p, getattr(p, "team_name", "") or "")
        for attr in ("free_agents", "draft_prospects", "prospects"):
            for p in self._pool_values(getattr(league, attr, None)):
                add(p)
            for p in self._pool_values(getattr(gm, attr, None)):
                add(p)
        self._index = (players, teams, pteam, by_id_team)
        self._index_at = time.monotonic()
        self._index_state = self._clubs_state()
        return self._index

    def _clubs_state(self):
        """Changes when men move: how many each club has, and the free
        agents."""
        game = getattr(self._mw, "game", None)
        league = getattr(getattr(game, "game_manager", None) or game,
                         "league", None)
        return (id(league), len(getattr(league, "free_agents", None) or ()),
                *((len(t.roster), len(t.ahl_roster), len(t.prospects))
                  for t in getattr(league, "teams", None) or ()))

    def _idx(self):
        if self._index is None or time.monotonic() - self._index_at > 30 \
                or self._clubs_state() != self._index_state:
            try:
                return self._build_index()
            except Exception:
                return ({}, {}, {}, {})
        return self._index

    def invalidate(self):
        self._index = None

    def index_size(self):
        players, teams, _pt, _bt = self._idx()
        return sum(len(v) for v in players.values()), len(teams)

    # -- resolution ------------------------------------------------------
    def _pick(self, candidates, texts, by_id_team):
        """Choose among same-name players: the one whose team appears
        in the row wins; else the first."""
        if len(candidates) == 1:
            return candidates[0]
        row = " | ".join(texts or [])
        for p in candidates:
            tname = by_id_team.get(id(p), "")
            if tname and tname in row:
                return p
        return candidates[0]

    def resolve_texts(self, texts, payloads=()):
        """Return ('player', obj, team_name) | ('team', name) | None.

        ``texts`` is ordered clicked-cell-first (see _row_data) so a row
        containing both a player and a team resolves to what was
        actually clicked, not whichever column came first.
        """
        players, teams, pteam, by_id_team = self._idx()
        # Clicked cell exact match first: clicking the team column of a
        # player row must open the team, not the row's player payload.
        if texts:
            t0 = (texts[0] or "").strip()
            if t0 in teams:
                return ("team", t0)
            if t0 in players:
                p = self._pick(players[t0], texts, by_id_team)
                return ("player", p,
                        by_id_team.get(id(p), pteam.get(t0, "")))
        for pay in payloads:
            if pay is None or isinstance(pay, (int, float)):
                continue  # numeric sort payloads (UserRole), not people
            if isinstance(pay, str):
                if pay in teams:
                    return ("team", pay)
                continue
            nm = getattr(pay, "full_name", None) or getattr(pay, "name", None)
            if nm:
                # Payload IS the row's player object -- return it
                # directly. Mapping it back through the name index
                # misrouted same-name duplicates to a different person.
                return ("player", pay,
                        by_id_team.get(id(pay), pteam.get(nm, "")))
        for txt in texts:
            t = (txt or "").strip()
            if t in players:
                p = self._pick(players[t], texts, by_id_team)
                return ("player", p,
                        by_id_team.get(id(p), pteam.get(t, "")))
            if t in teams:
                return ("team", t)
        # Longest known name standing as its own words in a row text that
        # reads like a name cell, not a sentence that mentions someone.
        texts = [t for t in texts if t and len(t) <= 60]
        best = None
        for txt in texts:
            t = txt or ""
            for nm, cands in players.items():
                if len(nm) > 4 and nm in t and _own_words(nm, t) and (
                        best is None or len(nm) > len(best[0])):
                    p = self._pick(cands, texts, by_id_team)
                    best = (nm, ("player", p,
                                 by_id_team.get(id(p), pteam.get(nm, ""))))
            for nm in teams:
                if nm in t and (best is None or len(nm) > len(best[0])):
                    best = (nm, ("team", nm))
        return best[1] if best else None

    def _row_data(self, widget, pos):
        """(texts, payloads) for the row under pos, clicked cell first."""
        if isinstance(widget, QTableWidget):
            idx = widget.indexAt(pos)
            if not idx.isValid():
                return None
            texts, payloads = [], []
            cols = [idx.column()] + [c for c in range(widget.columnCount())
                                     if c != idx.column()]
            for c in cols:
                item = widget.item(idx.row(), c)
                if item is not None:
                    texts.append(item.text())
                    # Player refs live at UserRole+1 on roster/contracts
                    # (UserRole is the numeric sort key there).
                    payloads.append(item.data(Qt.UserRole + 1))
                    payloads.append(item.data(Qt.UserRole))
            return texts, payloads
        if isinstance(widget, QListWidget):
            item = widget.itemAt(pos)
            if item is None:
                return None
            return [item.text()], [item.data(Qt.UserRole + 1),
                                    item.data(Qt.UserRole)]
        return None

    def _current_screen(self):
        try:
            cur = self._mw.stack.currentWidget()
            for name, w in self._mw._screens.items():
                if w is cur:
                    return name
        except Exception:
            pass
        return ""

    # -- actions ---------------------------------------------------------
    def _open(self, hit):
        if hit[0] == "player":
            self._mw.show_player(hit[1])
        else:
            self._mw.open_team(hit[1])

    def _menu(self, hit, global_pos, parent):
        menu = QMenu(parent)
        if hit[0] == "player":
            p, tname = hit[1], hit[2]
            nm = getattr(p, "full_name", "") or getattr(p, "name", "Player")
            menu.addAction(f"View Profile — {nm}",
                           lambda: self._mw.show_player(p))
            if tname:
                menu.addAction(f"View Team — {tname}",
                               lambda: self._mw.open_team(tname))
            menu.addAction("Open in Trade Center",
                           lambda p=p, t=tname:
                           self._mw.open_trade_center(player=p,
                                                      team_name=t))
            menu.addAction("Open in Trade Block",
                           lambda: self._mw.show_screen("trade_block"))
        else:
            menu.addAction(f"View Team — {hit[1]}",
                           lambda: self._mw.open_team(hit[1]))
            menu.addAction("League Standings",
                           lambda: self._mw.show_screen("standings"))
            menu.addAction("Open in Trade Center",
                           lambda t=hit[1]:
                           self._mw.open_trade_center(team_name=t))
        menu.exec(global_pos)

    # -- filter ------------------------------------------------------------
    _CTX = QEvent.ContextMenu
    _DBL = QEvent.MouseButtonDblClick
    _SHOW = QEvent.Show
    _RESIZE = QEvent.Resize

    def eventFilter(self, obj, event):
        # Every Qt event in the app passes here, tens of thousands while
        # a page is built, so there is one such filter and not two: it
        # also keeps dialogs on the screen.
        et = event.type()
        if et is not self._CTX and et is not self._DBL:
            if (et is self._SHOW or et is self._RESIZE) \
                    and isinstance(obj, QDialog):
                modal.fit_dialog(obj, only_shrink=et is self._RESIZE)
            return False
        try:
            widget = obj.parent() if hasattr(obj, "parent") else None
            # events land on the viewport; its parent is the table/list
            if not isinstance(widget, (QTableWidget, QListWidget)):
                widget = obj if isinstance(obj, (QTableWidget, QListWidget)) else None
            if widget is None:
                return False
            if widget.contextMenuPolicy() == Qt.CustomContextMenu:
                return False  # screen owns its menu (roster/lines/...)
            if et == QEvent.MouseButtonDblClick:
                if self._current_screen() in _NO_DBLCLICK_SCREENS:
                    return False
                pos = event.position().toPoint()
            else:
                pos = event.pos()
            data = self._row_data(widget, pos)
            if not data:
                return False
            hit = self.resolve_texts(*data)
            if not hit:
                return False
            if et == QEvent.ContextMenu:
                self._menu(hit, event.globalPos(), widget)
                return True
            self._open(hit)
            return True
        except Exception:
            return False
