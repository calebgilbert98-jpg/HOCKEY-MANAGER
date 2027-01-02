"""Media Center screen: news wire, journalists, narratives, fines, fan buzz.

Native port of the web UI news screen (web_ui/templates/news.html +
web_ui/screens/news.py + web_ui/static/js/news.js). Calls the game object
DIRECTLY -- no Flask/HTTP, no command queue, no JSON. All read-only.

Game systems used (same as the web payloads):
  - News wire: app.news_log (fed by daily_news.py story generators via
    app.add_news(), plus trades/injuries/signings from the sim core).
  - Journalists: media_engine (Reporter, ensure_media_state, reporters_for,
    market_of) -- 3 real reporters per NHL market.
  - Narratives: league.media_narratives and league.coach_media_beefs.
  - Fines: league.media_fines.
  - Fan buzz: fan_sentiment (get_fan_sentiment, sentiment_label) +
    fan_narratives (sentiment_tier, media_tone_for_sentiment) for the
    team-level section, and reputation_system.fan_favourite_score
    (mainline's TRACK C fan buzz view) for the player-level section —
    "Fan favourites" (70+) and "On the rise" (55-69) on the user's team.
"""

import re
from datetime import date, datetime

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QListWidget, QListWidgetItem, QSplitter, QScrollArea, QTabWidget,
)
from PySide6.QtCore import QSize, Qt, QTimer

from .base import (BaseScreen, avatar_icon, bar_panel, clear_layout,
                   people_panel, soul_hero, team_accent, team_icon,
                   user_team, _ovr)
from .news_pages import NewsPagesMixin, is_player, season_stat_line
from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------


def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context='news/resolve_gm') or game


def _league(game):
    gm = _resolve_gm(game)
    league = safe_call(lambda: getattr(gm, "league", None), context='news/resolve_league')
    if league is None:
        league = safe_call(lambda: getattr(game, "league", None), context='news/resolve_league')
    return league


def _teams(league):
    if league is None:
        return []
    return safe_call(lambda: list(getattr(league, "teams", None) or []), [], context='news/teams') or []


def _team_name(t):
    return safe_call(lambda: str(getattr(t, "team_name", "") or ""), "", context='news/team_name') or ""


def _fnum(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# category colors (from news.js -- deep blue family + broadcast primaries)
# ---------------------------------------------------------------------------

CAT_COLORS = {
    'Prospects': TOKENS["accent"], 'Coaches': TOKENS["violet"], 'Rumors': TOKENS["warn2"],
    'Draft': TOKENS["orange"], 'Milestones': TOKENS["warn"], 'Players': TOKENS["good_light"],
    'Teams': TOKENS["pink"], 'Injuries': TOKENS["danger_light"], 'Discipline': TOKENS["danger"],
    'Signings': TOKENS["accent_light"], 'League': TOKENS["muted"],
}


def _cat_color(c):
    return CAT_COLORS.get(c, TOKENS["muted"])


# ---------------------------------------------------------------------------
# news wire payload (ported from web_ui/screens/news.py)
# ---------------------------------------------------------------------------

def _news_payload(game):
    """app.news_log -> newest-first list of dicts. Never raises."""
    raw = safe_call(lambda: list(getattr(game, "news_log", None) or []), [], context='news/payload_news_log') or []
    items = []
    for entry in raw:
        try:
            if isinstance(entry, dict):
                d = entry.get("date")
                story = entry.get("story", "")
            else:
                d, story = None, entry
            story_text = safe_call(lambda: str(story), "", context='news/payload_story') or ""
            if isinstance(d, (date, datetime)):
                date_iso = d.isoformat()
                date_label = d.strftime("%b %d, %Y")
            else:
                date_iso = ""
                date_label = safe_call(lambda: str(d), "", context='news/payload_date') or ""
            items.append({"date": date_iso, "date_label": date_label,
                          "story": story_text})
        except Exception:
            continue
    try:
        items.sort(key=lambda x: x["date"], reverse=True)
    except Exception:
        items.reverse()
    return items


_PREFIX_CATS = {
    "RISING STAR": "Prospects", "PROSPECT WATCH": "Prospects",
    "FUTURE WATCH": "Prospects", "DEVELOPMENT CAMP": "Prospects",
    "HOT SEAT": "Coaches", "COACHING MASTERCLASS": "Coaches",
    "SCRATCH WATCH": "Rumors", "RUMOR MILL": "Rumors",
    "CONTRACT WATCH": "Rumors", "DRAFT RISERS": "Draft",
    "MOCK DRAFT BUZZ": "Draft", "DRAFT DEPTH": "Draft",
    "MILESTONE WATCH": "Milestones", "GOALIE DEBATE": "Players",
    "UNDERDOG": "Players", "SCORCHING": "Players", "SLUMP WATCH": "Teams",
    "FREEFALL": "Teams", "INJURY": "Injuries", "DEBUT": "Prospects",
    "BACK IN THE LINEUP": "Injuries", "FIRST NHL GOAL": "Milestones",
    "RECORD ALERT": "Milestones", "SHUTOUT": "Players", "RUMOR": "Rumors",
    "PROSPECT RISERS": "Prospects", "ELIMINATED": "Teams",
    "SCORING RACE": "League", "POWER RANKINGS": "League",
}

_GENERIC_PREFIX_RE = re.compile(r"^([A-Z][A-Z0-9 /&.'-]{2,28}):\s")


def _categorize(story):
    """Category for a story string. Never raises."""
    try:
        s = story or ""
        for prefix, cat in _PREFIX_CATS.items():
            if s.startswith(prefix + ":") or s.startswith(prefix + " "):
                return cat
        from headlines import is_move
        if is_move(s):
            return "Moves"
        low = s.lower()
        if "trade" in low or "rumor" in low:
            return "Rumors"
        if "injur" in low:
            return "Injuries"
        if "suspend" in low or re.search(r"\bfine[ds]?\b", low):
            return "Discipline"
        if re.search(r"\b(re-?)?sign(s|ed|ing|ings)?\b", low) or "extension" in low or "buyout" in low:
            return "Signings"
        if "coach" in low or "fired" in low or "hired" in low:
            return "Coaches"
        if "draft" in low:
            return "Draft"
        if "career" in low or "milestone" in low:
            return "Milestones"
        return "League"
    except Exception:
        return "League"


def _story_teams(story, team_names):
    """Team names mentioned in the story (longest match first, max 2)."""
    try:
        low = (story or "").lower()
        found = []
        for name in team_names:
            if name and name.lower() in low:
                found.append(name)
                if len(found) >= 2:
                    break
        return found
    except Exception:
        return []


_REASONS = {"AI demotion": "to send him to the farm",
            "AHL assignment": "to send him to the farm",
            "assignment to the AHL": "to send him to the farm",
            "cap compliance": "to get under the cap"}


_FILLER = ("Around the league: ",)
_LABEL_IN_QUOTE = re.compile(r'(?<=")[A-Z][A-Z ]{3,24}: ')


def plain_story(text, teams=()):
    """A story as a person would read it: no emoji, no shouted label (the
    row says what kind it is), no office shorthand."""
    from native_ui.widgets.conversation import tidy
    text = str(text or "")
    while text and not (text[0].isalnum() or text[0] in "\"'\u201c$("):
        text = text[1:]
    m = _GENERIC_PREFIX_RE.match(text)
    if m:
        text = text[m.end():]
        text = text[:1].upper() + text[1:]
    for short, long in _REASONS.items():
        text = text.replace(f" ({short})", " " + long)
    text = text.replace("general manager General Manager",
                        "their general manager")
    text = _LABEL_IN_QUOTE.sub("", text).replace(" @ ", " at ")
    from headlines import place_names
    return tidy(place_names(text, teams))


def _wire_payload(game):
    items = _news_payload(game)
    teams = _teams(_league(game))
    names = [_team_name(t) for t in teams]
    names = sorted([n for n in names if n], key=len, reverse=True)
    out = []
    for it in items:
        story = it["story"]
        said = plain_story(story, teams)
        if said.startswith(_FILLER):
            continue
        out.append({
            "date": it["date"], "date_label": it["date_label"],
            "story": said, "category": _categorize(story),
            "teams": _story_teams(story, names),
        })
    return out, sorted({i["category"] for i in out})


# ---------------------------------------------------------------------------
# journalists payload
# ---------------------------------------------------------------------------

_ARCHETYPE_BLURB = {
    "stirrer": "Pokes the bear. Asks the questions nobody wants asked.",
    "loyalist": "Homer press. Defends the team through thick and thin.",
    "neutral": "Straight down the middle. Just the facts.",
}


def _journalists_payload(game):
    league = _league(game)
    if league is None:
        return []
    try:
        import media_engine as me
    except Exception:
        return []
    try:
        markets = []
        from .rivalries_tab import own_league_clubs
        mine = user_team(game)
        for market in ([_team_name(mine)] + [
                t.team_name for t in own_league_clubs(league, mine)]
                if mine else []):
            prof = me.market_of(market)
            reps = me.reporters_for(market, league) or []
            reporters = []
            for r in reps:
                arch = safe_call(lambda: str(getattr(r, "archetype", "") or ""),
                             "",
                                 context='news/reporter_archetype') or "neutral"
                reporters.append({
                    "name": safe_call(lambda: str(getattr(r, "name", "") or ""),
                                  "",
                                      context='news/reporter_name') or "Unknown",
                    "archetype": arch,
                    "archetype_blurb": _ARCHETYPE_BLURB.get(arch, ""),
                    "credibility": round(_fnum(
                        getattr(r, "credibility", 50), 50.0), 1),
                    "fan_approval": round(_fnum(
                        getattr(r, "fan_approval", 50), 50.0), 1),
                })
            markets.append({
                "market": market,
                "intensity": int(prof.get("intensity", 0)),
                "adversarial": int(prof.get("adversarial", 0)),
                "loyalty": int(prof.get("loyalty", 0)),
                "patience": int(prof.get("patience", 0)),
                "reporters": reporters,
            })
        # Fishbowls first: the loudest markets lead the directory.
        markets.sort(key=lambda m: -m["intensity"])
        return markets
    except Exception:
        return []


# ---------------------------------------------------------------------------
# narratives payload
# ---------------------------------------------------------------------------

_NARR_KINDS = {
    "hot_seat": "Hot Seat", "leadership": "Leadership Questions",
    "goalie": "Goalie Controversy", "trade_rumor": "Trade Rumor",
    "prospect_watch": "Prospect Watch", "trust_process": "Trust the Process",
    "cup_window": "Cup Window", "legacy_chase": "Legacy Chase",
    "deadline_race": "Deadline Race", "fan_unrest": "Fan Unrest",
    "fan_buzz": "Fan Buzz",
}

_BEEF_LEVELS = {1: "Testy exchange", 2: "Open hostility", 3: "Full circus"}


def _player_index(league):
    idx = {}
    try:
        for t in _teams(league):
            for coll in ("roster", "prospects"):
                for p in safe_call(lambda: list(getattr(t, coll, None) or []),
                               [],
                                   context='news/player_index_collection') or []:
                    try:
                        pid = getattr(p, "id", None)
                        if pid is None or pid in idx:
                            continue
                        name = (safe_call(lambda: str(
                            getattr(p, "full_name", "") or ""), "",
                                          context='news/player_index_full_name')
                                or (f"{safe_call(lambda: str(getattr(p, 'first_name', '') or ''), '', context='news/player_index_first_name')} "
                                    f"{safe_call(lambda: str(getattr(p, 'last_name', '') or ''), '', context='news/player_index_last_name')}".strip())
                                or "Unknown Player")
                        idx[pid] = name
                    except Exception:
                        continue
    except Exception:
        pass
    return idx


def _narratives_payload(game):
    league = _league(game)
    if league is None:
        return [], []
    try:
        import media_engine as me
    except Exception:
        return [], []
    try:
        names = _player_index(league)
        raw_narrs = safe_call(lambda: list(
            getattr(league, "media_narratives", None) or []), [],
                              context='news/narratives_raw') or []
        narratives = []
        for n in raw_narrs:
            try:
                kind = safe_call(lambda: str(getattr(n, "kind", "") or ""), "", context='news/narrative_kind')
                heat = _fnum(getattr(n, "heat", 0), 0.0)
                subjects = []
                for s in safe_call(lambda: list(
                        getattr(n, "subjects", None) or []), [],
                                   context='news/narrative_subjects') or []:
                    if s:
                        subjects.append({
                            "id": str(s),
                            "name": names.get(s, names.get(str(s),
                                                       "Unknown Player")),
                        })
                narratives.append({
                    "kind": kind,
                    "kind_label": _NARR_KINDS.get(
                        kind, kind.replace("_", " ").title() or "Storyline"),
                    "team": safe_call(lambda: str(
                        getattr(n, "team_name", "") or ""), "",
                                      context='news/narrative_team'),
                    "title": safe_call(lambda: str(
                        getattr(n, "title", "") or ""), "",
                                       context='news/narrative_title'),
                    "subjects": subjects,
                    "heat": round(max(0.0, min(100.0, heat)), 1),
                })
            except Exception:
                continue
        narratives.sort(key=lambda x: -x["heat"])

        raw_beefs = safe_call(lambda: list(
            getattr(league, "coach_media_beefs", None) or []), [],
                              context='news/beefs_raw') or []
        beefs = []
        for b in raw_beefs:
            try:
                level = int(_fnum(getattr(b, "level", 1), 1))
                beefs.append({
                    "coach": safe_call(lambda: str(
                        getattr(b, "coach_name", "") or ""), "",
                                       context='news/beef_coach'),
                    "reporter": safe_call(lambda: str(
                        getattr(b, "reporter_name", "") or ""), "",
                                          context='news/beef_reporter'),
                    "team": safe_call(lambda: str(
                        getattr(b, "team_name", "") or ""), "",
                                      context='news/beef_team'),
                    "level": level,
                    "level_label": _BEEF_LEVELS.get(level,
                                                  f"Level {level}"),
                    "days_quiet": int(_fnum(getattr(b, "days_quiet", 0), 0)),
                })
            except Exception:
                continue
        beefs.sort(key=lambda x: -x["level"])
        return narratives, beefs
    except Exception:
        return [], []


# ---------------------------------------------------------------------------
# fines payload
# ---------------------------------------------------------------------------

def _fines_payload(game):
    league = _league(game)
    if league is None:
        return [], 0
    try:
        raw = safe_call(lambda: list(
            getattr(league, "media_fines", None) or []), [],
                        context='news/fines_raw') or []
        fines = []
        for f in raw:
            try:
                if not isinstance(f, dict):
                    continue
                d = f.get("date")
                if isinstance(d, str) and d:
                    d = date.fromisoformat(d[:10])
                if isinstance(d, (date, datetime)):
                    date_iso = d.isoformat()
                    date_label = d.strftime("%b %d, %Y")
                else:
                    date_iso = ""
                    date_label = safe_call(lambda: str(d), "", context='news/fine_date') or ""
                amount = int(_fnum(f.get("amount", 0), 0))
                fines.append({
                    "date": date_iso, "date_label": date_label,
                    "name": safe_call(lambda: str(f.get("name", "") or ""), "", context='news/fine_name'),
                    "team": safe_call(lambda: str(f.get("team", "") or ""), "", context='news/fine_team'),
                    "amount": amount,
                    "reason": safe_call(lambda: str(
                        f.get("reason", "") or ""), "",
                                        context='news/fine_reason'),
                    "role": safe_call(lambda: str(f.get("role", "") or ""), "", context='news/fine_role'),
                })
            except Exception:
                continue
        # This season only: the ledger is never emptied.
        today = safe_call(lambda: getattr(
            getattr(game, "game_manager", None) or game, "current_date",
            None), None, context='news/fines_today')
        if today is not None:
            start = date(today.year if today.month >= 7
                         else today.year - 1, 7, 1).isoformat()
            fines = [f for f in fines if not f["date"] or f["date"] >= start]
        fines.sort(key=lambda x: x["date"], reverse=True)
        return fines, sum(f["amount"] for f in fines)
    except Exception:
        return [], 0


# ---------------------------------------------------------------------------
# fan buzz payload
# ---------------------------------------------------------------------------

def _fanbuzz_payload(game):
    league = _league(game)
    if league is None:
        return [], {}
    try:
        import fan_sentiment as fs
        import fan_narratives as fn
    except Exception:
        return [], {}
    try:
        current = safe_call(lambda: getattr(game, "current_date", None), context='news/sentiment_current_date')
        teams = []
        from .rivalries_tab import own_league_clubs
        mine = user_team(game)
        for t in ([mine] + own_league_clubs(league, mine) if mine
                  else _teams(league)):
            try:
                name = _team_name(t)
                if not name:
                    continue
                value = max(0.0, min(100.0, _fnum(
                    fs.get_fan_sentiment(t, current), 60.0)))
                label = safe_call(lambda: str(fs.sentiment_label(value) or ""),
                              "",
                                  context='news/sentiment_label') or "Content"
                tier = safe_call(lambda: str(fn.sentiment_tier(value) or ""),
                             "",
                                 context='news/sentiment_tier') or "content"
                tone = safe_call(lambda: str(
                    fn.media_tone_for_sentiment(t, current) or ""),
                    "",
                                 context='news/sentiment_tone') or "neutral"
                trail = safe_call(lambda: list(
                    getattr(t, "fan_sentiment_trail", None) or []), [],
                                  context='news/sentiment_trail') or []
                drivers = []
                for entry in reversed(trail[-4:]):
                    try:
                        if isinstance(entry, dict):
                            drivers.append({
                                "date": safe_call(lambda: str(
                                    entry.get("date", "") or ""), "",
                                                  context='news/driver_date'),
                                "delta": round(_fnum(
                                    entry.get("delta", 0.0), 0.0), 1),
                                "reason": safe_call(lambda: str(
                                    entry.get("reason", "") or ""), "",
                                                    context='news/driver_reason'),
                            })
                    except Exception:
                        continue
                teams.append({
                    "name": name, "sentiment": round(value, 1),
                    "label": label, "tier": tier, "media_tone": tone,
                    "drivers": drivers,
                })
            except Exception:
                continue
        # Happiest fanbases first.
        teams.sort(key=lambda x: -x["sentiment"])
        summary = {}
        for tm in teams:
            summary[tm["label"]] = summary.get(tm["label"], 0) + 1
        return teams, summary
    except Exception:
        return [], {}

# ---------------------------------------------------------------------------
# player buzz payload (ported from mainline's TRACK C in-season fan buzz view,
# trackc_fanbuzz_view.py -- "Fan favourites" / "On the rise").
#
# Reads reputation_system.fan_favourite_score directly: every number comes
# from live game state (production, tenure, reputation, leadership,
# captaincy, controversy, the fan-hate rivalry ledger). Nothing is invented.
# Returns None when the data isn't available; never raises.
# ---------------------------------------------------------------------------


def _player_full_name(p):
    return safe_call(lambda: str(getattr(p, "full_name", "") or ""), "", context='news/helper_full_name') or (
        f"{safe_call(lambda: str(getattr(p, 'first_name', '') or ''), '', context='news/helper_first_name')} "
        f"{safe_call(lambda: str(getattr(p, 'last_name', '') or ''), '', context='news/helper_last_name')}"
        .strip()) or "Unknown Player"


def _playerbuzz_payload(game):
    league = _league(game)
    if league is None:
        return None
    try:
        import reputation_system as rs
    except Exception:
        return None
    team = user_team(game)
    if team is None:
        return None
    try:
        rivs = list(getattr(league, "rivalries", None) or [])
    except Exception:
        rivs = []
    try:
        roster = list(getattr(team, "roster", None) or [])
    except Exception:
        roster = []
    if not roster:
        return None
    rows = []
    for p in roster:
        try:
            res = rs.fan_favourite_score(p, team, rivalries=rivs) or {}
            rows.append({
                "player": p,
                "name": _player_full_name(p),
                "score": float(res.get("score", 0) or 0),
                "tier": str(res.get("tier", "") or ""),
                "reasons": [str(x) for x in (res.get("reasons") or [])],
            })
        except Exception:
            continue
    if not rows:
        return None
    rows.sort(key=lambda r: -r["score"])
    return {"team_name": _team_name(team), "rows": rows}


# =====================================================================
# NewsScreen
# =====================================================================

_NAME_RE = re.compile(
    r"[A-Z\u00c0-\u017d][\w'.\u2019-]+(?: [A-Z\u00c0-\u017d][\w'.\u2019-]+){1,2}")
TABS = ("Wire", "Storylines", "The press", "Fines", "Fans")


class NewsScreen(NewsPagesMixin, BaseScreen):
    """The wire, the storylines, the press, fines and the fans."""

    title = "News"

    def __init__(self, game, main_window, parent=None):
        self._wire_filter = "Headlines"
        self._wire_search = ""
        self._wire_items = []
        self._cat_buttons = {}
        self._people = None
        super().__init__(game, main_window, parent)

    # -- layout -------------------------------------------------------

    def _build_body(self):
        self._hero_host = QWidget()
        self._hero_lay = QVBoxLayout(self._hero_host)
        self._hero_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._hero_host)
        self._tabs = QTabWidget()
        self._layout.addWidget(self._tabs, 1)
        self._wire_tab = QWidget()
        self._build_wire_tab(self._wire_tab)
        self._tabs.addTab(self._wire_tab, TABS[0])
        self._pages = [None]
        for name in TABS[1:]:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            host = QWidget()
            lay = QVBoxLayout(host)
            lay.setSpacing(10)
            scroll.setWidget(host)
            self._pages.append(lay)
            self._tabs.addTab(scroll, name)
        # Only the tab on screen is built; the others when first opened.
        self._dirty_tabs = set(range(len(TABS)))
        self._payloads = {}
        self._tabs.currentChanged.connect(self._on_tab_changed)

    def _build_wire_tab(self, tab):
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self._wire_search_box = QLineEdit()
        self._wire_search_box.setPlaceholderText("Search stories\u2026")
        self._wire_search_box.setClearButtonEnabled(True)
        self._wire_search_box.setMaximumWidth(240)
        # Wait for a pause in typing before rebuilding the list.
        self._wire_search_timer = QTimer(self)
        self._wire_search_timer.setSingleShot(True)
        self._wire_search_timer.setInterval(180)
        self._wire_search_timer.timeout.connect(self._render_wire)
        self._wire_search_box.textChanged.connect(
            lambda _text: self._wire_search_timer.start())
        bar.addWidget(self._wire_search_box)
        self._chip_layout = QHBoxLayout()
        self._chip_layout.setSpacing(6)
        bar.addLayout(self._chip_layout)
        bar.addStretch()
        layout.addLayout(bar)

        split = QSplitter(Qt.Horizontal)
        self._wire_list = QListWidget()
        self._wire_list.setMinimumWidth(340)
        self._wire_list.setWordWrap(True)
        self._wire_list.setIconSize(QSize(34, 34))
        self._wire_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._wire_list.currentItemChanged.connect(self._on_wire_row)
        split.addWidget(self._wire_list)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        self._reader = QVBoxLayout(host)
        self._reader.setContentsMargins(14, 10, 14, 10)
        self._reader.setSpacing(10)
        scroll.setWidget(host)
        split.addWidget(scroll)
        split.setStretchFactor(0, 5)
        split.setStretchFactor(1, 6)
        split.setSizes([500, 600])
        self._wire_splitter = split
        self._wire_layout = layout
        layout.addWidget(split, 1)

        self._wire_empty_host = QWidget()
        self._wire_empty_lay = QVBoxLayout(self._wire_empty_host)
        self._wire_empty_lay.setContentsMargins(0, 0, 0, 0)
        self._wire_empty_host.hide()
        layout.addWidget(self._wire_empty_host, 1)

    # -- who a story is about ---------------------------------------------

    def _person_named(self, name):
        """The player or staff member of that name, or None."""
        if self._people is None:
            self._people = {}
            for t in _teams(_league(self.game)):
                for where in ("staff", "ahl_roster", "prospects", "roster"):
                    for p in getattr(t, where, None) or []:
                        self._people[_player_full_name(p)] = p
        return self._people.get(str(name or ""))

    def _men_in(self, story, most=3):
        """The people a story names, in the order it names them."""
        out = []
        for m in _NAME_RE.finditer(story):
            words = re.sub(r"['\u2019]s?$", "",
                           m.group(0).rstrip(".")).split(" ")
            for cut in (words, words[:2], words[1:]):
                man = self._person_named(" ".join(cut))
                if man is not None and man not in out:
                    out.append(man)
                    break
            if len(out) >= most:
                break
        return out

    # -- the wire -----------------------------------------------------------

    def _in_filter(self, item):
        pick = self._wire_filter
        if pick == "Headlines":
            return item["category"] != "Moves"
        if pick == "Your club":
            return self._my_name() in item["teams"]
        return item["category"] == pick

    def _my_name(self):
        return _team_name(user_team(self.game)) or "?"

    def _filtered_wire(self):
        q = self._wire_search_box.text().strip().lower()
        return [it for it in self._wire_items
                if self._in_filter(it) and q in it["story"].lower()]

    def _render_chips(self):
        clear_layout(self._chip_layout)
        self._cat_buttons = {}
        count = {}
        for it in self._wire_items:
            count[it["category"]] = count.get(it["category"], 0) + 1
        moves = count.pop("Moves", 0)
        count.pop("League", None)
        top = sorted(count, key=lambda c: -count[c])[:5]
        names = ["Headlines", "Your club", *sorted(top)]
        if moves:
            names.append("Moves")
        if self._wire_filter not in names:
            self._wire_filter = "Headlines"
        for name in names:
            chip = QPushButton(name)
            chip.setCheckable(True)
            chip.setChecked(name == self._wire_filter)
            chip.clicked.connect(
                lambda _on=False, n=name: self._pick_filter(n))
            self._chip_layout.addWidget(chip)
            self._cat_buttons[name] = chip

    def _pick_filter(self, name):
        self._wire_filter = name
        for n, chip in self._cat_buttons.items():
            chip.setChecked(n == name)
        self._render_wire()

    def _render_wire(self):
        items = self._filtered_wire()
        sparse = len(self._wire_items) <= 2
        self._wire_empty_host.setVisible(sparse)
        clear_layout(self._wire_empty_lay)
        if sparse:
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(self._core_people(), 1)
            bars = self._sentiment_bars()
            if bars is not None:
                row.addWidget(bars, 1)
            self._wire_empty_lay.addLayout(row)
        box = self._wire_list
        box.blockSignals(True)
        box.clear()
        day = None
        rows = {}
        for it in items:
            if it["date_label"] != day:
                day = it["date_label"]
                head = QListWidgetItem(day or "Earlier")
                head.setFlags(Qt.NoItemFlags)
                font = head.font()
                font.setBold(True)
                head.setFont(font)
                box.addItem(head)
            first = it["story"].split("\n")[0]
            if len(first) > 130:
                first = first[:128].rsplit(" ", 1)[0] + "\u2026"
            item = QListWidgetItem(first)
            item.setData(Qt.UserRole, self._wire_items.index(it))
            rows[id(it)] = box.count()
            item.setToolTip(it["category"])
            men = self._men_in(it["story"], 1)
            icon = (avatar_icon(men[0], size=34) if men else
                    team_icon(it["teams"][0], size=34) if it["teams"]
                    else None)
            if icon:
                item.setIcon(icon)
            box.addItem(item)
        box.blockSignals(False)
        # Open on your own club's news if today has any.
        today = [it for it in items if it["date"] == items[0]["date"]]
        lead = next((it for it in today
                     if self._my_name() in it["teams"]),
                    next((it for it in today if self._men_in(
                        it["story"], 1)), today[0] if today else None))
        if lead is not None:
            box.setCurrentRow(rows[id(lead)])
        box.scrollToTop()
        if lead is None:
            clear_layout(self._reader)
            self._reader.addWidget(QLabel(
                "No stories match." if self._wire_items else
                "The first stories come with the first games."))
            self._reader.addStretch()

    def _on_wire_row(self, item, _before=None):
        i = item.data(Qt.UserRole) if item is not None else None
        if i is not None:
            self._read(self._wire_items[i])

    def _read(self, it):
        from ..widgets.season_strip import StarCard
        lay = self._reader
        clear_layout(lay)
        top = QLabel(" \u00b7 ".join(
            x for x in (it["category"], it["date_label"]) if x))
        style_text(top, _cat_color(it["category"]), 12, 700)
        lay.addWidget(top)
        story = QLabel(it["story"])
        story.setTextFormat(Qt.PlainText)
        story.setWordWrap(True)
        style_text(story, "text_strong", 19 if len(it["story"]) < 160
                   else 15, 700)
        lay.addWidget(story)
        men = self._men_in(it["story"])
        for man in men:
            if not is_player(man):
                continue
            figure, line = season_stat_line(man)
            card = StarCard(man, self._club_of(man), figure, line)
            card.clicked.connect(self._open_player)
            lay.addWidget(card)
        if it["teams"]:
            row = QHBoxLayout()
            row.setSpacing(8)
            for name in it["teams"]:
                b = QPushButton(name)
                icon = team_icon(name)
                if icon:
                    b.setIcon(icon)
                b.clicked.connect(
                    lambda _on=False, n=name: self._open_team(n))
                row.addWidget(b)
            row.addStretch()
            lay.addLayout(row)
        told = [it]
        for name in [*map(_player_full_name, men), *it["teams"],
                     *(self._club_of(m) for m in men)]:
            more = [o for o in self._wire_items
                    if o["category"] != "Moves" and name in o["story"]
                    and not any(o is t for t in told)][:5]
            if not more or len(told) > 8:
                continue
            told += more
            head = QLabel(f"More on {name}")
            head.setObjectName("section-header")
            lay.addWidget(head)
            for o in more:
                lab = QLabel(f"{o['date_label'][:6]}:  {o['story']}")
                lab.setTextFormat(Qt.PlainText)
                lab.setWordWrap(True)
                style_text(lab, "text_soft", 13)
                lay.addWidget(lab)
        lay.addStretch()

    def _club_of(self, man):
        for t in _teams(_league(self.game)):
            if any(p is man for where in ("roster", "ahl_roster")
                   for p in getattr(t, where, None) or []):
                return _team_name(t)
        return "No club"

    def _open_team(self, name):
        safe_call(lambda: self.main_window.open_team(name),
                  context="news/open_team")

    def _open_player(self, player):
        safe_call(lambda: self.main_window.open_player(player),
                  context="news/open_player")

    # -- before there is news -----------------------------------------------

    def _core_people(self):
        team = user_team(self.game)
        roster = sorted(list(getattr(team, "roster", []) or []),
                        key=_ovr, reverse=True)
        from native_ui.team_colors import colors
        return people_panel(
            "Faces of your club", [(pl, "") for pl in roster[:8]],
            team_accent(self.game),
            team_colours=colors(getattr(team, "team_name", "") or ""),
            team=team, on_click=self._open_player, empty="No players yet.")

    def _sentiment_bars(self):
        teams = (self._payloads.get(4) or ([],))[0]
        if not teams:
            return None
        return bar_panel(
            "The mood in every building",
            [(t["name"], t["sentiment"], 100,
              f"{t['sentiment']:.0f} {t['label']}") for t in teams[:12]],
            team_accent(self.game))

    def _next_up(self):
        league, name = _league(self.game), self._my_name()
        nexts = []
        for g in getattr(league, "schedule", None) or []:
            if not isinstance(g, dict) or g.get("home_score") is not None:
                continue
            home, away = (getattr(g.get(k), "team_name", g.get(k))
                          for k in ("home_team", "away_team"))
            if name in (home, away):
                nexts.append((str(g.get("date", "") or "")[:10], home, away))
        if not nexts:
            return ""
        day, home, away = min(nexts, key=lambda g: g[0])
        when = safe_call(lambda: f"{date.fromisoformat(day):%b} "
                         f"{date.fromisoformat(day).day}", day,
                         context="news/next_day")
        return (f"Next up: {away if home == name else home} "
                f"{'at home' if home == name else 'away'}, {when}.")

    def _refresh_hero(self):
        items = self._wire_items
        stories, beefs = self._payloads[1]
        _fines, total = self._payloads[3]
        teams = self._payloads[4][0]
        mine = next((t for t in teams if t["name"] == self._my_name()), None)
        lead = next((n["title"] for n in stories), "")
        if not lead:
            lead = next((it["story"].split("\n")[0][:110] for it in items
                         if it["category"] != "Moves"), "")
        from native_ui.widgets.conversation import tidy
        clear_layout(self._hero_lay)
        self._hero_lay.addWidget(soul_hero(
            "Around the league",
            " ".join(x for x in (tidy(lead), self._next_up()) if x),
            [("Your fans", mine["label"] if mine else "\u2014"),
             ("Stories about you", sum(self._my_name() in it["teams"]
                                       for it in items)),
             ("Storylines", len(stories) + len(beefs)),
             ("Fines this season", f"${total:,}")], team_accent(self.game)))

    # -- refresh --------------------------------------------------------------

    def refresh(self):
        self._people = None
        wire = safe_call(lambda: _wire_payload(self.game), ([], []),
                         context="news/wire") or ([], [])
        self._wire_items = wire[0]
        self._payloads = {
            1: _narratives_payload(self.game),
            2: _journalists_payload(self.game),
            3: _fines_payload(self.game), 4: _fanbuzz_payload(self.game)}
        self._dirty_tabs = set(range(len(TABS)))
        self._refresh_hero()
        self._render_tab(self._tabs.currentIndex())

    def _on_tab_changed(self, idx):
        if idx in self._dirty_tabs and self._payloads:
            self._render_tab(idx)

    def _render_tab(self, idx):
        lay, data = self._pages[idx], self._payloads.get(idx)
        if idx == 0:
            self._render_chips()
            self._render_wire()
        elif idx == 1:
            self._fill_storylines(lay, *data)
        elif idx == 2:
            self._fill_press(lay, data)
        elif idx == 3:
            self._fill_fines(lay, *data)
        else:
            self._fill_fans(lay, data[0], _playerbuzz_payload(self.game))
        self._dirty_tabs.discard(idx)
