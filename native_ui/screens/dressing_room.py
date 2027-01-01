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


def _clique_text(g):
    """One Social Groups line from a dressing_room.form_cliques dict."""
    name = str(g.get("name", "Group"))
    members = [str(m) for m in (g.get("members") or [])]
    more = f" +{len(members) - 5}" if len(members) > 5 else ""
    leader = g.get("leader")
    lead = f" (led by {leader})" if leader else ""
    return f"{name}{lead}: {', '.join(members[:5])}{more}"


def _talk_outcome_text(out, tone):
    """What the room made of a talk, from give_talk's outcome dict."""
    if not isinstance(out, dict):
        return f"Talk given in a {tone} tone."
    who = str(out.get("speaker_name") or "The coach")
    outcome = str(out.get("outcome", "") or "")
    note = str(out.get("note", "") or "")
    if not outcome:
        return f"Talk given in a {tone} tone."
    return f"{who[:1].upper()}{who[1:]} gave a {tone} talk: {outcome}. {note}".strip()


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
        team = _user_team(self.game)
        if team is None:
            return
        # A pregame coach talk, the same call the Morale screen makes.
        # The old call passed (game, team, tone) to give_talk(team, tone,
        # context), raised, and showed a made-up success instead.
        ctx = {"situation": "pregame", "score_state": "tied",
               "rival": False, "streak": 0}
        try:
            if self._mp_route("team_talk", dict(ctx, tone=tone,
                                                speaker="coach"), team):
                self._talk_result.setText(
                    f"Talk sent to the host ({tone}). The room hears it "
                    "when the host applies it.")
                return
        except Exception as e:
            modal.warning(self, "Team Talk", f"Couldn't reach the host: {e}")
            return
        try:
            _dr = importlib.import_module("dressing_room")
            try:
                day_key = self.game.current_date.isoformat()
            except Exception:
                day_key = None
            out = _dr.give_talk(team, tone, ctx, "coach", day_key=day_key)
        except Exception as e:
            self._talk_result.setText(f"Could not deliver the talk: {e}")
            return
        self._talk_result.setText(_talk_outcome_text(out, tone))
        self.refresh()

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
            groups = list(_dr.form_cliques(team) or [])
            for g in groups:
                if isinstance(g, dict):
                    self._groups_list.addItem(_clique_text(g))
                else:
                    self._groups_list.addItem(str(g))
            _float = list(_dr.floaters(team) or []) if groups else []
            if _float:
                self._groups_list.addItem(
                    "On their own: " + ", ".join(
                        str(f.get("name", "?")) for f in _float[:8]))
            if not groups:
                self._groups_list.addItem(
                    "No groups yet: the room hasn't formed any cliques.")
        except Exception:
            self._groups_list.addItem("Group data unavailable.")

        # Room feed
        self._feed_list.clear()
        # The room's story lines live in team.dressing_room["mood_log"]
        # (newest last); show newest first.
        feed = safe_call(lambda: list(reversed(
            (getattr(team, "dressing_room", None) or {}).get("mood_log")
            or [])), [], context="dressing_room/refresh")
        for item in feed[:50]:
            self._feed_list.addItem(str(item))
        if not feed:
            self._feed_list.addItem("No recent room events.")
