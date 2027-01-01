"""Daily results dialog: shown after advancing the day.

Shows games played, scores, and notable events. Replaces the web UI's
/api/daily_results modal.
"""
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QWidget, QFrame,
)
from PySide6.QtCore import Qt
from native_ui.theme import style_text


class DailyResultsDialog(QDialog):
    """Modal showing the results of the simmed day."""

    def __init__(self, game, parent=None):
        super().__init__(parent)
        self.game = game
        self.setWindowTitle("Daily Results")
        self.setMinimumSize(600, 400)

        layout = QVBoxLayout(self)

        title = QLabel("Daily results")
        title.setObjectName("dialog-title")
        layout.addWidget(title)

        self._date_label = QLabel("")
        style_text(self._date_label, "muted2", 13)
        layout.addWidget(self._date_label)

        # Scrollable game list
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        layout.addWidget(scroll, 1)

        self._games_widget = QWidget()
        self._games_layout = QVBoxLayout(self._games_widget)
        self._games_layout.setSpacing(8)
        scroll.setWidget(self._games_widget)

        # Close button. Beta22 footage: labelled "Continue", users (and
        # the footage driver) read it as the hub's Continue Season --
        # dismissing results must never look like advancing another
        # day. It only closes this dialog; advancing stays on the hub.
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.setObjectName("primary-btn")
        close_btn.setCursor(Qt.PointingHandCursor)
        close_btn.setDefault(True)
        close_btn.setAutoDefault(True)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)
        self._close_btn = close_btn

        self._load_results()

    def showEvent(self, event):
        super().showEvent(event)
        # Keyboard dismissal must be deterministic: focus the Close
        # button so Enter/Space close, Escape rejects (keyPressEvent).
        try:
            self._close_btn.setFocus()
        except Exception as e:
            print(f"[daily-results] focus failed: {e}")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()
            event.accept()
            return
        super().keyPressEvent(event)

    def _load_results(self):
        """Load today's game results from the game object."""
        try:
            gm = getattr(self.game, "game_manager", None) or self.game
            # Date
            cur_date = getattr(gm, "current_date", None)
            if cur_date and hasattr(cur_date, "strftime"):
                self._date_label.setText(cur_date.strftime("%B %d, %Y"))

            # Get today's completed games from the schedule
            games = self._get_todays_games(gm)
            if not games:
                lbl = QLabel("No games played today.")
                style_text(lbl, "faint", 14)
                lbl.setAlignment(Qt.AlignCenter)
                self._games_layout.addWidget(lbl)
                return

            for game_info in games:
                self._games_layout.addWidget(self._make_game_card(game_info))

            self._games_layout.addStretch()
        except Exception as e:
            print(f"[daily-results] load failed: {e}")

    def _get_todays_games(self, gm):
        """Extract today's completed games from the league schedule."""
        games = []
        try:
            league = getattr(gm, "league", None)
            if not league:
                return games
            schedule = getattr(league, "schedule", None) or []
            today = getattr(gm, "current_date", None)
            # The day is advanced before this dialog opens, so tonight's
            # games carry yesterday's date.
            if today is not None and not any(
                    isinstance(e, dict) and e.get("date") == today
                    and e.get("home_score") is not None for e in schedule):
                from datetime import timedelta
                today = today - timedelta(days=1)
            for entry in schedule:
                if not isinstance(entry, dict):
                    continue
                # Only completed games from today
                if entry.get("home_score") is None:
                    continue
                game_date = entry.get("date")
                # Match today's date (or most recent if no date match)
                if today and game_date and game_date != today:
                    continue
                games.append(entry)
                if len(games) >= 20:  # cap display
                    break
        except Exception:
            pass
        return games

    def _make_game_card(self, game_info):
        card = QFrame()
        card.setObjectName("tile")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(16, 10, 16, 10)

        home = self._team_name(game_info.get("home_team"))
        away = self._team_name(game_info.get("away_team"))
        hs = game_info.get("home_score", "?")
        aws = game_info.get("away_score", "?")

        label = QLabel(f"{away}  {aws}  —  {hs}  {home}")
        style_text(label, "text_strong", 15, 700)
        layout.addWidget(label)
        layout.addStretch()
        return card

    @staticmethod
    def _team_name(team):
        if isinstance(team, str):
            return team
        return getattr(team, "team_name", str(team))
