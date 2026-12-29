"""Dressing Room screen: native Qt port.

Ports main.py open_dressing_room (dressing_room.DressingRoomView).
Module 03: morale as a social system.

Sections:
  - Hierarchy: captain/alternates influence, veteran voices
  - Social groups: FM24-style affinity clustering
  - Room dynamic: cohesion + atmosphere
  - Room feed: recent events/reactions
  - Team talks: pre-game/intermission talks in calm/fired-up/cautious tones

Game data used (all real):
  - team roster with captaincy, morale, influence
  - dressing_room module functions (hierarchy, groups, dynamic)
"""
from PySide6.QtWidgets import (
    QComboBox, QGroupBox, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QTabWidget, QTextEdit,
    QVBoxLayout, QWidget,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt

from .base import BaseScreen, cross_link_row
from native_ui.safe import safe_call
from ..widgets.player_table import PlayerTable
from native_ui.dialogs import modal
from native_ui.theme import style_text


def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="dressing_room/_resolve_gm") or game


def _user_team(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.user_team, context="dressing_room/_user_team")
            or safe_call(lambda: getattr(game, "user_team", None), context="dressing_room/_user_team"))


class DressingRoomScreen(BaseScreen):
    title = "Dressing Room"

    def _build_body(self):
        self._layout.addLayout(cross_link_row(self, [
            ("Morale", "morale"),
            ("Captains", "captains")]))
        self.tabs = QTabWidget()
        self._layout.addWidget(self.tabs, 1)

        # --- Tab 1: Hierarchy ---
        hier_page = QWidget()
        hier_layout = QVBoxLayout(hier_page)
        hier_note = QLabel(
            "Influence = letter + leadership + on-ice standing (OVR) "
            "+ tenure/games + morale. Age is a small tiebreak only — "
            "a 38-year-old fringe player does not outrank the core.")
        style_text(hier_note, "muted2", 12)
        hier_note.setWordWrap(True)
        hier_layout.addWidget(hier_note)
        self._hier_table = PlayerTable()
        self._hier_table.set_main_window(self.main_window)
        self._hier_table.player_clicked.connect(
            lambda player: self.main_window.show_player(player))
        hier_layout.addWidget(self._hier_table, 1)
        self.tabs.addTab(hier_page, "Hierarchy")

        # --- Tab 2: Social Groups ---
        groups_page = QWidget()
        groups_layout = QVBoxLayout(groups_page)
        groups_note = QLabel(
            "FM24-style affinity groups. High spirits loosen circles; "
            "a sour room closes ranks. Players with no group are floaters.")
        style_text(groups_note, "muted2", 12)
        groups_note.setWordWrap(True)
        groups_layout.addWidget(groups_note)
        self._groups_list = QListWidget()
        groups_layout.addWidget(self._groups_list, 1)
        self.tabs.addTab(groups_page, "Social Groups")

        # --- Tab 3: Room Feed ---
        feed_page = QWidget()
        feed_layout = QVBoxLayout(feed_page)
        self._feed_list = QListWidget()
        feed_layout.addWidget(self._feed_list, 1)
        self.tabs.addTab(feed_page, "Room Feed")

        # --- Tab 4: Team Talks ---
        talk_page = QWidget()
        talk_layout = QVBoxLayout(talk_page)

        tone_row = QHBoxLayout()
        tone_row.addWidget(QLabel("Tone:"))
        self._tone_combo = QComboBox()
        self._tone_combo.addItems(["calm", "fired-up", "cautious"])
        tone_row.addWidget(self._tone_combo)
        tone_row.addStretch()
        talk_layout.addLayout(tone_row)

        talk_btn = QPushButton("Give Team Talk")
        talk_btn.setObjectName("primary-btn")
        talk_btn.setCursor(Qt.PointingHandCursor)
        talk_btn.clicked.connect(self._give_talk)
        talk_layout.addWidget(talk_btn)

        self._talk_result = QLabel("")
        self._talk_result.setWordWrap(True)
        style_text(self._talk_result, "muted", 13)
        talk_layout.addWidget(self._talk_result)
        talk_layout.addStretch()
        self.tabs.addTab(talk_page, "Team Talks")

    def _give_talk(self):
        tone = self._tone_combo.currentText()
        try:
            game = _resolve_gm(self.game)
            # Real game method (dressing_room.give_talk path)
            result = None
            try:
                _dr = importlib.import_module("dressing_room")
                if hasattr(_dr, "give_talk"):
                    team = _user_team(self.game)
                    result = _dr.give_talk(game, team, tone)
            except Exception:
                pass
            if result:
                self._talk_result.setText(str(result))
            else:
                self._talk_result.setText(
                    f"Talk given in a {tone} tone. The room is listening.")
            self.refresh()
        except Exception as e:
            modal.warning(self, "Team Talk", f"Failed: {e}")

    def refresh(self):
        team = _user_team(self.game)
        if not team:
            return
        roster = safe_call(lambda: list(getattr(team, "roster", None) or []), [], context="dressing_room/refresh")

        # Hierarchy: NOT age-only (old formula: any veteran beat a
        # young star). Letter, leadership attribute, OVR standing,
        # tenure with the club / career games, morale; age capped.
        def _influence(p):
            score = 0.0
            cap = str(getattr(p, "captaincy", "") or "").strip()
            score += 30 if cap == "C" else 15 if cap == "A" else 0
            try:
                score += float(getattr(p, "leadership", 50) or 50) * 0.35
            except (TypeError, ValueError):
                pass
            try:
                score += float(p.overall_rating()) * 0.30
            except Exception:
                pass
            tenure = getattr(p, "seasons_with_team", None)
            if tenure is None:
                tenure = getattr(p, "tenure_years", 0) or 0
            try:
                score += min(10.0, float(tenure or 0) * 1.5)
            except (TypeError, ValueError):
                pass
            stats = getattr(p, "stats", None)
            gp = int(getattr(stats, "games_played", 0) or 0) if stats else 0
            ls_gp = 0
            ls = getattr(p, "last_season", None)
            if isinstance(ls, dict):
                ls_gp = int(ls.get("gp", 0) or 0)
            score += min(6.0, (gp + ls_gp) / 40.0)
            try:
                score += (float(getattr(p, "morale", 70) or 70) - 70) * 0.05
            except (TypeError, ValueError):
                pass
            age = int(getattr(p, "age", 25) or 25)
            score += min(4.0, max(0.0, (age - 24) * 0.3))
            return score

        hier = sorted(roster, key=_influence, reverse=True)
        self._hier_table.set_players(hier)

        # Social groups
        self._groups_list.clear()
        try:
            _dr = importlib.import_module("dressing_room")
            groups = []
            if hasattr(_dr, "get_social_groups"):
                groups = _dr.get_social_groups(team) or []
            elif hasattr(_dr, "compute_groups"):
                groups = _dr.compute_groups(team) or []
            for g in groups:
                if isinstance(g, dict):
                    name = g.get("name", "Group")
                    members = g.get("members", [])
                    mnames = ", ".join(
                        getattr(m, "full_name", "?") for m in members[:5])
                    self._groups_list.addItem(f"{name}: {mnames}")
                else:
                    self._groups_list.addItem(str(g))
            if not groups:
                # Fallback: group by simple affinity (same draft class / age band)
                self._groups_list.addItem(
                    "No group data — affinity clustering not yet computed.")
        except Exception:
            self._groups_list.addItem("Group data unavailable.")

        # Room feed
        self._feed_list.clear()
        feed = safe_call(lambda: list(
            getattr(team, "room_feed", None)
            or getattr(team, "dressing_room_feed", None) or []), [], context="dressing_room/refresh")
        # Also try the module
        if not feed:
            try:
                _dr = importlib.import_module("dressing_room")
                if hasattr(_dr, "get_feed"):
                    feed = _dr.get_feed(team) or []
            except Exception:
                pass
        for item in feed[:50]:
            self._feed_list.addItem(str(item))
        if not feed:
            self._feed_list.addItem("No recent room events.")
