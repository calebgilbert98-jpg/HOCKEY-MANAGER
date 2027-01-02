"""The trophy races while the season is on: who leads each one today, by
the same rankings that hand the trophies out."""
import logging

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
    QWidget,
)

from native_ui.theme import TOKENS, style_text
from .base import avatar_icon, clear_layout, team_icon
from .rivalries_tab import own_league_clubs

_log = logging.getLogger(__name__)
SHOWN = 5


def _num(entry, key):
    return int(entry.get(key, 0) or 0)


def _save(entry):
    import awards_race as ar
    return f"{ar._sv_pct(entry['player']):.3f}".lstrip("0")


def _points(entry):
    import awards_race as ar
    return f"{ar._pts(entry['player'])} pts"


#: (trophy, what it is for, which race, the figure shown)
RACES = (
    ("Hart", "Most valuable player", "hart_race", _points),
    ("Art Ross", "Most points", "art_ross_race", _points),
    ("Rocket Richard", "Most goals", "rocket_race",
     lambda e: f"{_num(e, 'goals')} goals"),
    ("Norris", "Best defenceman", "norris_race", _points),
    ("Vezina", "Best goaltender", "vezina_race", _save),
    ("Calder", "Best rookie", "calder_race", _points),
    ("Selke", "Best defensive forward", "selke_race",
     lambda e: f"{_num(e, 'plus_minus'):+d}"),
    ("Lady Byng", "Skill and sportsmanship", "byng_race", _points),
    ("Jack Adams", "Coach of the year", "adams_race",
     lambda e: f"{_num(e, 'points')} pts"),
)


def league_clubs(league, team):
    """The clubs that play for the same trophies as `team`."""
    if team is None:
        return [t for t in getattr(league, "teams", None) or []
                if (getattr(t, "league_name", "") or "NHL") == "NHL"]
    return [team, *own_league_clubs(league, team)]


def standings_of_races(league, team, when):
    """[(trophy, meaning, [(player or None, name, club, figure)])]."""
    import awards_race as ar
    clubs = league_clubs(league, team)
    played = [int(getattr(t, "wins", 0) or 0)
              + int(getattr(t, "losses", 0) or 0)
              + int(getattr(t, "ot_losses", 0) or 0) for t in clubs]
    if not any(played):
        return []
    # Men who have hardly played can't lead a race yet.
    enough = max(1, int(0.3 * sum(played) / len(played)))
    players = [p for t in clubs for p in getattr(t, "roster", None) or []]
    club_of = {id(p): t.team_name for t in clubs
               for p in getattr(t, "roster", None) or []}
    pct = {t.team_name: ar._team_points_pct(t) for t in clubs}
    names = ar.roster_team_map(clubs)
    out = []
    for trophy, meaning, race, figure in RACES:
        fn = getattr(ar, race)
        try:
            if race == "hart_race":
                rows = fn(players, pct, roster_map=names)
            elif race == "adams_race":
                rows = fn(clubs)
            elif race == "vezina_race":
                rows = fn([p for p in players if ar._is_goalie(p)],
                          min_gp=min(15, enough))
            elif race == "calder_race":
                rows = fn(players, min_gp=min(10, enough),
                          season_year=ar.calder_season_year(when)
                          if when is not None else None)
            elif race in ("art_ross_race", "rocket_race"):
                rows = fn(players)
            else:
                rows = fn(players, min_gp=min(20, enough))
        except Exception:
            _log.exception("award race %s", race)
            rows = []
        shown = []
        for e in rows[:SHOWN]:
            p = e.get("player")
            if p is None:
                club = str(e.get("team") or "")
                shown.append((None, str(e.get("coach") or club), club,
                              figure(e)))
            else:
                shown.append((p, str(getattr(p, "full_name", "?")),
                              club_of.get(id(p), ""), figure(e)))
        out.append((trophy, meaning, shown))
    return out


def before_the_season(game, text):
    """What stands here until a game is played: last year's best men and
    what there is to win."""
    from .base import (
        empty_state_panels, last_season_line, player_pos, user_team)
    team = user_team(game)
    rows = []
    for p in getattr(team, "roster", None) or []:
        ls = last_season_line(p)
        if ls and player_pos(p) != "G":
            rows.append((ls["pts"], p, ls))
    rows.sort(key=lambda r: -r[0])
    men = [(f"{getattr(p, 'full_name', '?')} ({player_pos(p)})",
            f"{ls['g']} goals, {ls['a']} assists")
           for _pts, p, ls in rows[:8]] or [("Nobody yet", "")]
    return empty_state_panels(
        game, text, panels=[
            ("Your best men last season", men),
            ("What there is to win", [(r[0], r[1]) for r in RACES])])


class AwardRaces(QWidget):
    """One card a trophy, five names in each."""

    def __init__(self, open_player, parent=None):
        super().__init__(parent)
        self._open = open_player
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(10)
        for c in range(3):
            self._grid.setColumnStretch(c, 1)

    def show_races(self, races, mine=""):
        clear_layout(self._grid)
        # The races somebody leads come first.
        races = sorted(races, key=lambda r: not r[2])
        for i, (trophy, meaning, rows) in enumerate(races):
            card = QFrame()
            card.setObjectName("tile")
            lay = QVBoxLayout(card)
            lay.setContentsMargins(12, 8, 12, 10)
            lay.setSpacing(3)
            head = QHBoxLayout()
            name, what = QLabel(trophy), QLabel(meaning)
            style_text(name, "gold", 15, 800)
            style_text(what, "muted", 12)
            head.addWidget(name)
            head.addStretch()
            head.addWidget(what)
            lay.addLayout(head)
            for k, row in enumerate(rows):
                lay.addWidget(self._row(row, mine, lead=not k))
            if not rows:
                none = QLabel("Too early to call.")
                style_text(none, "muted", 12)
                lay.addWidget(none)
            lay.addStretch()
            self._grid.addWidget(card, i // 3, i % 3)
        self._grid.setRowStretch(len(races) // 3 + 1, 1)

    def _row(self, entry, mine, lead=False):
        player, name, club, figure = entry
        holder = QWidget()
        row = QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        size = 46 if lead else 24
        face = QLabel()
        icon = avatar_icon(player, size=size) if player is not None \
            else team_icon(club, size)
        if icon is not None:
            face.setPixmap(icon.pixmap(size, size))
        face.setFixedSize(size, size)
        row.addWidget(face)
        words = QPushButton(name)
        words.setObjectName("link-btn")
        words.setEnabled(player is not None)
        words.setToolTip(club)
        tone = TOKENS["accent" if club == mine else "text_strong"]
        words.setStyleSheet(
            f"QPushButton {{ color:{tone}; background:transparent;"
            "border:none; padding:0; text-align:left; "
            f"font-size:{16 if lead else 13}px;"
            f"font-weight:{800 if lead else 600}; }}")
        if player is not None:
            words.setCursor(Qt.PointingHandCursor)
            words.clicked.connect(lambda _c=False, p=player: self._open(p))
        row.addWidget(words, 1)
        if player is not None:
            crest = QLabel()
            crest.setToolTip(club)
            icon = team_icon(club, 20)
            if icon is not None:
                crest.setPixmap(icon.pixmap(20, 20))
            row.addWidget(crest)
        value = QLabel(figure)
        style_text(value, "gold" if lead else "text_strong",
                   17 if lead else 13, 800 if lead else 700)
        value.setMinimumWidth(64)
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(value)
        return holder
