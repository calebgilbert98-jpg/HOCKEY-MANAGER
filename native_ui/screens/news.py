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
    QListWidget, QListWidgetItem, QSplitter, QScrollArea, QFrame,
    QGroupBox, QTextEdit, QTabWidget, QSizePolicy,
)
from PySide6.QtCore import Qt, QTimer

from .base import (BaseScreen, bar_panel, clear_layout, people_panel,
                   soul_hero, team_accent, user_team, _ovr)
from ..widgets.attribute_bar import AttributeBar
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


def _esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _clear_layout(layout):
    clear_layout(layout)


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
        m = _GENERIC_PREFIX_RE.match(s)
        if m:
            return m.group(1).strip().title()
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


def _wire_payload(game):
    items = _news_payload(game)
    names = [_team_name(t) for t in _teams(_league(game))]
    names = sorted([n for n in names if n], key=len, reverse=True)
    out = []
    for it in items:
        story = it["story"]
        out.append({
            "date": it["date"], "date_label": it["date_label"],
            "story": story, "category": _categorize(story),
            "teams": _story_teams(story, names),
        })
    categories = sorted({i["category"] for i in out})
    return out, categories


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
        for market in me.MARKET_PROFILES:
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

_SENT_COLORS = {
    'Electric': TOKENS["warn"], 'Happy': TOKENS["good_light"], 'Content': TOKENS["muted"],
    'Restless': TOKENS["warn2"], 'Disgruntled': TOKENS["danger_light"], 'Toxic': TOKENS["danger"],
}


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
        for t in _teams(league):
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

_PLAYER_TIER_COLORS = {
    "Beloved icon": TOKENS["warn"], "Fan favourite": TOKENS["good_light"],
    "Popular": TOKENS["accent_light"], "Known quantity": TOKENS["muted"],
    "Anonymous": TOKENS["faint"],
}

_FAN_FAV_THRESHOLD = 70
_ON_RISE_THRESHOLD = 55


def _player_full_name(p):
    return safe_call(lambda: str(getattr(p, "full_name", "") or ""), "", context='news/helper_full_name') or (
        f"{safe_call(lambda: str(getattr(p, 'first_name', '') or ''), '', context='news/helper_first_name')} "
        f"{safe_call(lambda: str(getattr(p, 'last_name', '') or ''), '', context='news/helper_last_name')}"
        .strip()) or "Unknown Player"


from .base import user_team as _user_team


def _playerbuzz_payload(game):
    league = _league(game)
    if league is None:
        return None
    try:
        import reputation_system as rs
    except Exception:
        return None
    team = _user_team(game)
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

_ARCH_STYLE = {
    "stirrer": ("Stirrer", TOKENS["danger_light"]),
    "loyalist": ("Loyalist", TOKENS["good_light"]),
    "neutral": ("Neutral", TOKENS["muted"]),
}


class NewsScreen(BaseScreen):
    """Media Center: 5 tabs (wire, journalists, narratives, fines,
    fan buzz). All read-only."""

    title = "News"

    def __init__(self, game, main_window, parent=None):
        self._wire_filter = "All"
        self._wire_search = ""
        self._wire_items = []
        self._wire_categories = []
        self._cat_buttons = {}
        super().__init__(game, main_window, parent)

    # -- layout -------------------------------------------------------

    def _build_body(self):
        self._hero_host = QWidget()
        self._hero_lay = QVBoxLayout(self._hero_host)
        self._hero_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._hero_host)
        self._tabs = QTabWidget()
        self._layout.addWidget(self._tabs, 1)

        # 1. wire
        self._wire_tab = QWidget()
        self._build_wire_tab(self._wire_tab)
        self._tabs.addTab(self._wire_tab, "News Wire")

        # 2. journalists
        self._jour_tab = self._scroll_page()
        self._tabs.addTab(self._jour_tab, "Journalists")

        # 3. narratives
        self._narr_tab = self._scroll_page()
        self._tabs.addTab(self._narr_tab, "Narratives")

        # 4. fines
        self._fines_tab = self._scroll_page()
        self._tabs.addTab(self._fines_tab, "Fines")

        # 5. fan buzz
        self._buzz_tab = self._scroll_page()
        self._tabs.addTab(self._buzz_tab, "Fan Buzz")
        # Beta9 perf: refresh() rebuilt all 5 tabs (1747 widgets).
        # Payloads+tab counts are computed on refresh (labels stay
        # exact); widget trees build only for the visible tab, other
        # tabs build from the cached payload on first switch.
        self._dirty_tabs = set(range(5))
        self._payloads = {}
        self._tabs.currentChanged.connect(self._on_tab_changed)

    def _scroll_page(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setSpacing(10)
        scroll.setWidget(host)
        # Keep a direct Python reference: findChild(QWidget) would return
        # the scroll viewport first, not our host widget.
        scroll._host_layout = layout
        return scroll

    def _host_layout(self, scroll):
        return scroll._host_layout

    # -- wire tab --------------------------------------------------------

    def _build_wire_tab(self, tab):
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        # toolbar: search + refresh
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self._wire_search_box = QLineEdit()
        self._wire_search_box.setPlaceholderText("Search stories…")
        self._wire_search_box.setClearButtonEnabled(True)
        self._wire_search_box.setMaximumWidth(280)
        # Wait for a pause in typing before rebuilding the list.
        self._wire_search_timer = QTimer(self)
        self._wire_search_timer.setSingleShot(True)
        self._wire_search_timer.setInterval(180)
        self._wire_search_timer.timeout.connect(
            lambda: self._on_wire_search_changed(
                self._wire_search_box.text()))
        self._wire_search_box.textChanged.connect(
            lambda _text: self._wire_search_timer.start())
        toolbar.addWidget(self._wire_search_box)
        self._wire_refresh_btn = QPushButton("⟳ Refresh")
        self._wire_refresh_btn.clicked.connect(self._on_wire_refresh)
        toolbar.addWidget(self._wire_refresh_btn)
        self._wire_fresh = QLabel("")
        style_text(self._wire_fresh, "muted", 12)
        toolbar.addWidget(self._wire_fresh)
        toolbar.addStretch()
        layout.addLayout(toolbar)

        # category chips
        self._chip_scroll = QScrollArea()
        self._chip_scroll.setWidgetResizable(True)
        self._chip_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff)
        self._chip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._chip_scroll.setFixedHeight(40)  # scale hook below
        chip_host = QWidget()
        self._chip_layout = QHBoxLayout(chip_host)
        self._chip_layout.setContentsMargins(0, 4, 0, 4)
        self._chip_layout.setSpacing(6)
        self._chip_scroll.setWidget(chip_host)
        layout.addWidget(self._chip_scroll)

        # two-pane: headline list + reader
        splitter = QSplitter(Qt.Horizontal)
        self._wire_list = QListWidget()
        self._wire_list.setMinimumWidth(380)
        self._wire_list.itemClicked.connect(self._on_wire_row_clicked)
        splitter.addWidget(self._wire_list)

        self._wire_reader = QTextEdit()
        self._wire_reader.setReadOnly(True)
        splitter.addWidget(self._wire_reader)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        self._wire_splitter = splitter
        self._wire_layout = layout
        layout.addWidget(splitter, 1)

        self._wire_empty_host = QWidget()
        self._wire_empty_lay = QVBoxLayout(self._wire_empty_host)
        self._wire_empty_lay.setContentsMargins(0, 0, 0, 0)
        self._wire_empty_host.hide()
        layout.addWidget(self._wire_empty_host)
        self._wire_empty = QLabel("")
        self._wire_empty.setAlignment(Qt.AlignCenter)
        style_text(self._wire_empty, "muted2", 13)
        layout.addWidget(self._wire_empty)

    def _on_wire_search_changed(self, text):
        self._wire_search = text
        self._render_wire()

    def _on_wire_refresh(self):
        """Re-pull the wire (read-only: the engine owns generation) and
        show a freshness signal."""
        self._wire_refresh_btn.setEnabled(False)
        try:
            items, cats = _wire_payload(self.game)
            self._wire_items = items
            self._wire_categories = cats
            latest = items[0].get("date_label", "") if items else ""
            self._wire_fresh.setText(
                f"{len(items)} stories"
                + (f" · latest {latest}" if latest else ""))
        except Exception:
            self._wire_fresh.setText("Refresh failed")
        self._wire_refresh_btn.setEnabled(True)
        self._render_wire()
        QTimer.singleShot(8000, self, lambda: self._wire_fresh.setText(""))

    def _filtered_wire(self):
        q = (self._wire_search or "").lower()
        out = []
        for it in self._wire_items:
            if (self._wire_filter != "All"
                    and it.get("category") != self._wire_filter):
                continue
            if q and q not in (it.get("story") or "").lower():
                continue
            out.append(it)
        return out

    def _render_wire(self):
        items = self._filtered_wire()
        found = len(items)
        try:
            from .settings import get_setting
            _max = str(get_setting(
                "game_results", "max_news_display", "All"))
            if _max.isdigit():
                items = items[:int(_max)]
        except Exception:
            pass
        shown = (f"{len(items)} of {found}" if len(items) < found
                 else str(found))
        self._tabs.setTabText(
            0, f"News Wire ({shown})" if found else "News Wire")
        self._wire_list.clear()
        self._wire_empty.setText(
            "" if self._wire_items else
            "No news yet — trades, injuries, suspensions, awards and the "
            "daily beat will be reported here as the season unfolds.")
        clear_layout(self._wire_empty_lay)
        if len(self._wire_items) <= 2:
            # Sparse wire is still a void under the reader: fill it
            # with the club faces + sentiment the beat will write
            # about, labelled as such (not invented stories).
            note = QLabel(
                "Quiet wire so far — the faces and the mood the "
                "beat will be writing about:")
            style_text(note, "muted2", 12, 600)
            self._wire_empty_lay.addWidget(note)
            row = QHBoxLayout(); row.setSpacing(8)
            row.addWidget(self._core_people(), 1)
            bars = self._sentiment_bars()
            if bars is not None:
                row.addWidget(bars, 1)
            self._wire_empty_lay.addLayout(row, 1)
            self._wire_empty_host.show()
            # Sparse wire: reader/list shrink, own panels fill.
            self._wire_layout.setStretchFactor(self._wire_splitter, 1)
            self._wire_layout.setStretchFactor(self._wire_empty_host, 2)
        else:
            self._wire_empty_host.hide()
            self._wire_layout.setStretchFactor(self._wire_splitter, 1)
            self._wire_layout.setStretchFactor(self._wire_empty_host, 0)
        index_of = {id(w): i for i, w in enumerate(self._wire_items)}
        for it in items:
            cat = it.get("category", "League")
            color = _cat_color(cat)
            head = str(it.get("story", "") or "").split("\n")[0][:110]
            item = QListWidgetItem()
            # store the wire-item index on the item itself
            item.setData(Qt.UserRole, index_of[id(it)])
            row = QFrame()
            row.setFrameShape(QFrame.NoFrame)
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 6, 4, 6)
            h.setSpacing(8)
            dot = QLabel("●")
            style_text(dot, color, 14)
            h.addWidget(dot)
            txt = QLabel(
                f"{_esc(head)}<br><span style='color:{TOKENS['muted2']}; "
                f"font-size:11px'>{_esc(cat)} · "
                f"{_esc(it.get('date_label', ''))}</span>")
            txt.setWordWrap(True)
            txt.setTextFormat(Qt.RichText)
            h.addWidget(txt, 1)
            item.setSizeHint(row.sizeHint())
            self._wire_list.addItem(item)
            self._wire_list.setItemWidget(item, row)
        if items:
            self._paint_wire_item(items[0])

    def _on_wire_row_clicked(self, item):
        idx = item.data(Qt.UserRole)
        try:
            self._paint_wire_item(self._wire_items[int(idx)])
        except Exception:
            pass

    def _paint_wire_item(self, it):
        cat = it.get("category", "League")
        color = _cat_color(cat)
        story = _esc(it.get("story", ""))
        date_label = _esc(it.get("date_label", "") or "Unknown date")
        teams = it.get("teams") or []
        team_html = ""
        if teams:
            team_html = "<br><b>Teams:</b> " + ", ".join(_esc(t) for t in teams)
        html = (f"<h3 style='color:{color}'>{_esc(cat)}</h3>"
                f"<p>{story}</p>"
                f"{team_html}"
                f"<p><span style='color:{TOKENS['muted2']}'>Filed: {date_label}</span>"
                f"</p>")
        self._wire_reader.setHtml(html)

    def _open_team(self, name):
        try:
            self.main_window.open_team(name)
        except Exception:
            try:
                self.navigate_to("team")
            except Exception:
                pass

    def _open_player(self, player):
        try:
            self.main_window.open_player(player)
        except Exception:
            pass

    # -- player buzz (player-level fan favourites) ---------------------------

    def _render_playerbuzz(self, layout, pb):
        rows = pb["rows"]
        favs = [r for r in rows if r["score"] >= _FAN_FAV_THRESHOLD]
        rising = [r for r in rows
                  if _ON_RISE_THRESHOLD <= r["score"] < _FAN_FAV_THRESHOLD]
        title = QLabel(f"Fan Favourites — {pb['team_name'] or 'Your Team'}")
        style_text(title, None, 16, "bold")
        layout.addWidget(title)
        sub = QLabel("Player-level buzz, computed from live game state — "
                     "production, tenure, reputation, leadership, the C, "
                     "and the fan-hate ledger. Scores move as the season "
                     "progresses.")
        sub.setWordWrap(True)
        style_text(sub, "muted2", 12)
        layout.addWidget(sub)
        if rows:
            layout.addWidget(bar_panel(
                "Fan buzz leaderboard",
                [(r["name"], r["score"], 100, f"{r['score']:.0f}")
                 for r in rows[:8]], team_accent(self.game)))
            layout.addWidget(people_panel(
                "Faces the building loves",
                [(r["player"], f"{r['score']:.0f} · {r['tier']}")
                 for r in rows[:6]], team_accent(self.game),
                team=user_team(self.game),
                on_click=self._open_player))
        self._render_playerbuzz_group(
            layout, "Fan Favourites",
            (f"{len(favs)} player{'s' if len(favs) != 1 else ''} the "
             "building would run through a wall for.")
            if favs else f"Nobody has cracked the fans' hearts yet "
            f"({_FAN_FAV_THRESHOLD}+).",
            favs)
        self._render_playerbuzz_group(
            layout, "On the Rise",
            (f"One hot stretch from favourite status "
             f"({_ON_RISE_THRESHOLD}-{_FAN_FAV_THRESHOLD - 1}).")
            if rising else "Nobody bubbling under right now.",
            rising)

    def _render_playerbuzz_group(self, layout, heading, subtitle, rows):
        h = QLabel(heading)
        style_text(h, None, 14, "bold")
        layout.addWidget(h)
        d = QLabel(subtitle)
        d.setWordWrap(True)
        style_text(d, "muted2", 12)
        layout.addWidget(d)
        for r in rows:
            card = QGroupBox()
            card.setProperty("untitled", "true")
            cl = QVBoxLayout(card)
            cl.setSpacing(4)
            head = QHBoxLayout()
            head.setSpacing(8)
            pbtn = QPushButton(r["name"])
            pbtn.setFlat(True)
            style_text(pbtn, "good_light", 14, "bold", extra="text-align: left;")
            pbtn.clicked.connect(
                lambda _c, p=r["player"]: self._open_player(p))
            head.addWidget(pbtn)
            tcol = _PLAYER_TIER_COLORS.get(r["tier"], TOKENS["muted"])
            tag = QLabel(r["tier"] or "—")
            style_text(tag, tcol, 11, None, extra=f"border: 1px solid {tcol}; border-radius: 8px; padding: 1px 8px;")
            head.addWidget(tag)
            head.addStretch()
            val = QLabel(f"{r['score']:.0f}")
            style_text(val, None, 14, "bold")
            head.addWidget(val)
            cl.addLayout(head)
            cl.addWidget(AttributeBar("Fan Buzz",
                                      int(max(0, min(100, r["score"])))))
            for reason in r["reasons"][:3]:
                why = QLabel(f"• {reason}")
                why.setWordWrap(True)
                style_text(why, "muted", 12)
                cl.addWidget(why)
            layout.addWidget(card)

    # -- refresh (all tabs) ----------------------------------------------

    def _apply_scale_heights(self):
        from .base import scaled
        if getattr(self, "_chip_scroll", None) is not None:
            self._chip_scroll.setFixedHeight(scaled(40))

    # -- soul panels ---------------------------------------------------

    def _core_people(self, title="Faces of your club",
                     badge="HEADLINER", n=8):
        team = user_team(self.game)
        roster = sorted(list(getattr(team, "roster", []) or []),
                        key=_ovr, reverse=True)
        from native_ui.team_colors import colors
        colours = colors(getattr(team, "team_name", "") if team else "")
        return people_panel(
            title, [(pl, badge) for pl in roster[:n]],
            team_accent(self.game), team_colours=colours, team=team,
            on_click=self._open_player, empty="No roster loaded.")

    def _sentiment_bars(self, title="Fan sentiment around the league"):
        teams = []
        payload = getattr(self, "_payloads", {}).get(4)
        if payload:
            teams = payload[0] or []
        if not teams:
            return None
        # Top 8 + bottom 4: 6 rows left the panel half void.
        picks = teams[:8] + [t for t in teams[-4:]
                             if t not in teams[:8]]
        return bar_panel(
            title,
            [(t["name"], t["sentiment"], 100,
              f"{t['sentiment']:.0f} {t['label']}") for t in picks],
            team_accent(self.game))

    def _empty_row(self, layout, note, people_title="Faces of your club",
                   badge="HEADLINER"):
        lab = QLabel(note)
        lab.setWordWrap(True)
        style_text(lab, "muted2", 13, 600)
        layout.addWidget(lab)
        row = QHBoxLayout(); row.setSpacing(8)
        row.addWidget(self._core_people(people_title, badge), 1)
        bars = self._sentiment_bars()
        if bars is not None:
            row.addWidget(bars, 1)
        layout.addLayout(row)
        layout.addStretch()

    def _refresh_hero(self, wire, markets, narratives, beefs, fines,
                      fines_total, teams):
        accent = team_accent(self.game)
        items = wire[0] if wire else []
        latest = items[0] if items else None
        if latest:
            head = str(latest.get("story", "")).split("\n")[0][:110]
            story = f"Latest: {head}"
        else:
            story = ("No stories filed yet — trades, injuries and the "
                     "daily beat will land here as the season unfolds.")
        if len(items) <= 2:
            team = user_team(self.game)
            league = _league(self.game)
            name = getattr(team, "team_name", "") or ""
            fixtures = []
            for g in getattr(league, "schedule", None) or []:
                if not isinstance(g, dict) \
                        or g.get("home_score") is not None:
                    continue
                home = getattr(g.get("home_team"), "team_name",
                               g.get("home_team"))
                away = getattr(g.get("away_team"), "team_name",
                               g.get("away_team"))
                if name in (home, away):
                    fixtures.append((str(g.get("date", "") or "")[:10],
                                     home, away,
                                     bool(g.get("preseason"))))
            fixtures.sort()
            if fixtures:
                d, home, away, pre = fixtures[0]
                opp = away if home == name else home
                story += (f" Next up: {'vs' if home == name else '@'} "
                          f"{opp}" + (f" on {d}" if d else "")
                          + (" (preseason)." if pre else "."))
        avg = (sum(t["sentiment"] for t in teams) / len(teams)
               if teams else None)
        clear_layout(self._hero_lay)
        self._hero_lay.addWidget(soul_hero(
            "Around the league", story,
            [("Stories", len(items)),
             ("Storylines", len(narratives) + len(beefs)),
             ("Reporters", sum(len(m["reporters"])
                                for m in markets or [])),
             ("Fines total", f"${fines_total:,}"),
             ("Avg fan sentiment",
              f"{avg:.0f}" if avg is not None else "—")], accent))

    def refresh(self):
        try:
            wire = _wire_payload(self.game)
        except Exception:
            wire = ([], [])
        markets = _journalists_payload(self.game)
        narratives, beefs = _narratives_payload(self.game)
        fines, fines_total = _fines_payload(self.game)
        teams, summary = _fanbuzz_payload(self.game)
        self._payloads = {
            0: wire, 1: markets, 2: (narratives, beefs),
            3: (fines, fines_total), 4: (teams, summary),
        }
        counts = [
            ("News Wire", len(wire[0])),
            ("Journalists", sum(len(m["reporters"]) for m in markets)),
            ("Narratives", len(narratives) + len(beefs)),
            ("Fines", len(fines)),
            ("Fan Buzz", len(teams)),
        ]
        for i, (label, count) in enumerate(counts):
            self._tabs.setTabText(i, f"{label} ({count})" if count else label)
        self._dirty_tabs = set(range(5))
        try:
            self._refresh_hero(wire, markets, narratives, beefs,
                               fines, fines_total, teams)
        except Exception:
            pass
        self._render_tab(self._tabs.currentIndex())

    def _on_tab_changed(self, idx):
        if idx in getattr(self, "_dirty_tabs", set()):
            self._render_tab(idx)

    def _render_tab(self, idx):
        render = (self._refresh_wire, self._refresh_journalists,
                  self._refresh_narratives, self._refresh_fines,
                  self._refresh_fanbuzz)[idx]
        render(self._payloads.get(idx))
        self._dirty_tabs.discard(idx)

    def _refresh_wire(self, payload=None):
        if payload is None:
            try:
                payload = _wire_payload(self.game)
            except Exception:
                payload = ([], [])
        items, cats = payload
        self._wire_items = items
        self._wire_categories = cats
        # category chips
        for key in list(self._cat_buttons):
            btn = self._cat_buttons.pop(key)
            self._chip_layout.removeWidget(btn)
            btn.hide()  # film-review: visible orphan becomes white top-level window
            btn.setParent(None)
            btn.deleteLater()
        for c in ["All"] + cats:
            btn = QPushButton(c)
            btn.setCheckable(True)
            btn.setChecked(c == self._wire_filter)
            btn.setProperty("cat", c)
            btn.clicked.connect(self._on_chip_clicked)
            self._chip_layout.addWidget(btn)
            self._cat_buttons[c] = btn
        self._chip_scroll.setVisible(bool(cats))
        self._render_wire()

    def _on_chip_clicked(self):
        btn = self.sender()
        if btn is None:
            return
        c = btn.property("cat")
        self._wire_filter = c
        for k, b in self._cat_buttons.items():
            b.setChecked(k == c)
        self._render_wire()

    # -- journalists tab ---------------------------------------------------

    def _refresh_journalists(self, payload=None):
        layout = self._host_layout(self._jour_tab)
        _clear_layout(layout)
        markets = payload if payload is not None else \
            _journalists_payload(self.game)
        count = sum(len(m["reporters"]) for m in markets)
        self._tabs.setTabText(
            1, f"Journalists ({count})" if count else "Journalists")
        if not markets:
            self._empty_row(
                layout,
                "No press corps — reporters assemble once the league "
                "media state initializes. Until then, these are the "
                "faces they'd be chasing.")
            return
        intro = QLabel(f"{count} reporters across {len(markets)} markets. "
                       "Markets ranked by media intensity — the fishbowls "
                       "lead.")
        intro.setWordWrap(True)
        style_text(intro, "muted", 13)
        layout.addWidget(intro)
        layout.addWidget(bar_panel(
            "Loudest markets (media intensity)",
            [(mk["market"], mk["intensity"], 100,
              str(mk["intensity"])) for mk in markets[:8]],
            team_accent(self.game)))
        for mk in markets:
            card = QGroupBox(mk["market"])
            cl = QVBoxLayout(card)
            cl.setSpacing(4)
            for label, val in (("Intensity", mk["intensity"]),
                               ("Adversarial", mk["adversarial"]),
                               ("Loyalty", mk["loyalty"]),
                               ("Patience", mk["patience"])):
                cl.addWidget(AttributeBar(label, max(0, min(100, val))))
            for r in mk["reporters"]:
                arch_label, arch_color = _ARCH_STYLE.get(
                    r["archetype"], _ARCH_STYLE["neutral"])
                rep = QFrame()
                rep.setFrameShape(QFrame.StyledPanel)
                rl = QVBoxLayout(rep)
                rl.setSpacing(2)
                head = QHBoxLayout()
                head.setSpacing(8)
                name = QLabel(r["name"])
                style_text(name, None, 13, "bold")
                head.addWidget(name)
                tag = QLabel(arch_label)
                style_text(tag, arch_color, 11, None, extra=f"border: 1px solid {arch_color}; border-radius: 8px; padding: 1px 8px;")
                head.addWidget(tag)
                head.addStretch()
                rl.addLayout(head)
                if r["archetype_blurb"]:
                    blurb = QLabel(r["archetype_blurb"])
                    blurb.setWordWrap(True)
                    style_text(blurb, "muted", 12)
                    rl.addWidget(blurb)
                stats = QLabel(f"⭐ Credibility {r['credibility']}   "
                               f"👍 Fan approval {r['fan_approval']}")
                style_text(stats, "muted", 12)
                rl.addWidget(stats)
                cl.addWidget(rep)
            layout.addWidget(card)
        layout.addStretch()

    # -- narratives tab ------------------------------------------------------

    def _heat_color(self, heat):
        if heat >= 70:
            return TOKENS["danger"]
        if heat >= 40:
            return TOKENS["warn2"]
        return TOKENS["accent"]

    def _refresh_narratives(self, payload=None):
        layout = self._host_layout(self._narr_tab)
        _clear_layout(layout)
        narratives, beefs = payload if payload is not None else \
            _narratives_payload(self.game)
        count = len(narratives) + len(beefs)
        self._tabs.setTabText(
            2, f"Narratives ({count})" if count else "Narratives")
        if not narratives and not beefs:
            self._empty_row(
                layout,
                "Quiet around the league — no ongoing media narratives "
                "or coach-reporter feuds right now. Slumps, "
                "controversies and heated losses will start them, "
                "and these are the likely subjects.")
            return
        if narratives:
            layout.addWidget(bar_panel(
                "Storyline heat",
                [(n["title"][:48] or n["kind_label"], n["heat"], 100,
                  f"{n['heat']:.0f}") for n in narratives[:8]],
                team_accent(self.game)))
        if narratives:
            h = QLabel("Ongoing storylines")
            h.setObjectName("section-header")
            layout.addWidget(h)
            for n in narratives:
                card = QGroupBox()
                card.setProperty("untitled", "true")
                cl = QVBoxLayout(card)
                top = QHBoxLayout()
                top.setSpacing(8)
                kind = QLabel(n["kind_label"])
                style_text(kind, "accent", 11, None, extra=f"border: 1px solid {TOKENS['accent']}; border-radius: 8px; padding: 1px 8px;")
                top.addWidget(kind)
                if n["team"]:
                    tbtn = QPushButton(n["team"])
                    tbtn.setFlat(True)
                    style_text(tbtn, "accent", None, None, extra="text-align: left;")
                    tbtn.clicked.connect(
                        lambda _c, name=n["team"]: self._open_team(name))
                    top.addWidget(tbtn)
                else:
                    top.addWidget(QLabel(n["team"]))
                top.addStretch()
                cl.addLayout(top)
                title = QLabel(n["title"])
                title.setWordWrap(True)
                style_text(title, None, 14, "bold")
                cl.addWidget(title)
                subs = n.get("subjects") or []
                if subs:
                    sub_lab = QLabel("Subjects: " + ", ".join(
                        s["name"] for s in subs))
                    style_text(sub_lab, "muted", 12)
                    cl.addWidget(sub_lab)
                heat = max(0.0, min(100.0, n["heat"]))
                cl.addWidget(AttributeBar("Heat", int(heat)))
                layout.addWidget(card)
        if beefs:
            h = QLabel("Coach vs. media beefs")
            h.setObjectName("section-header")
            layout.addWidget(h)
            for b in beefs:
                color = (TOKENS["danger"] if b["level"] >= 3
                         else TOKENS["warn2"] if b["level"] == 2 else TOKENS["muted"])
                card = QGroupBox()
                card.setProperty("untitled", "true")
                cl = QVBoxLayout(card)
                lvl = QLabel(f"⚔️ {b['level_label']}")
                style_text(lvl, color, 11, None, extra=f"border: 1px solid {color}; border-radius: 8px; padding: 1px 8px;")
                cl.addWidget(lvl)
                title = QLabel(f"{b['coach']}  vs.  {b['reporter']}")
                title.setWordWrap(True)
                style_text(title, None, 14, "bold")
                cl.addWidget(title)
                if b["team"]:
                    tbtn = QPushButton(b["team"])
                    tbtn.setFlat(True)
                    style_text(tbtn, "accent", None, None, extra="text-align: left;")
                    tbtn.clicked.connect(
                        lambda _c, name=b["team"]: self._open_team(name))
                    cl.addWidget(tbtn)
                quiet = (f"{b['days_quiet']} quiet days"
                         if b["days_quiet"] else "Fresh exchange")
                qlab = QLabel(quiet)
                style_text(qlab, "muted", 12)
                cl.addWidget(qlab)
                layout.addWidget(card)
        layout.addStretch()

    # -- fines tab ------------------------------------------------------------

    def _refresh_fines(self, payload=None):
        layout = self._host_layout(self._fines_tab)
        _clear_layout(layout)
        fines, total = payload if payload is not None else \
            _fines_payload(self.game)
        self._tabs.setTabText(
            3, f"Fines ({len(fines)})" if fines else "Fines")
        if not fines:
            self._empty_row(
                layout,
                "No fines this season — player outbursts and skipped "
                "media availabilities land here, with a running "
                "season total.",
                people_title="Staying out of trouble",
                badge="CLEAN SHEET")
            return
        summary = QLabel(f"Season total  ${total:,}")
        style_text(summary, None, 16, "bold")
        layout.addWidget(summary)
        cnt = QLabel(f"{len(fines)} fine{'s' if len(fines) != 1 else ''} "
                     "handed down")
        style_text(cnt, "muted", 12)
        layout.addWidget(cnt)
        top_fine = max((f["amount"] for f in fines), default=1) or 1
        layout.addWidget(bar_panel(
            "Biggest fines",
            [(f["name"], f["amount"], top_fine, f"${f['amount']:,}")
             for f in sorted(fines, key=lambda x: -x["amount"])[:8]],
            team_accent(self.game)))
        for f in fines:
            card = QFrame()
            card.setFrameShape(QFrame.StyledPanel)
            h = QHBoxLayout(card)
            h.setSpacing(12)
            amt = QLabel(f"${f['amount']:,}")
            style_text(amt, "danger", 16, "bold")
            amt.setMinimumWidth(110)
            h.addWidget(amt)
            main = QVBoxLayout()
            main.setSpacing(2)
            name_text = f["name"]
            if f["role"]:
                name_text += f"  ({f['role']})"
            name = QLabel(name_text)
            style_text(name, None, 13, "bold")
            main.addWidget(name)
            reason = QLabel(f["reason"])
            reason.setWordWrap(True)
            style_text(reason, None, 12)
            main.addWidget(reason)
            meta = QHBoxLayout()
            meta.setSpacing(6)
            if f["team"]:
                tbtn = QPushButton(f["team"])
                tbtn.setFlat(True)
                style_text(tbtn, "accent", 12, None, extra="text-align: left;")
                tbtn.clicked.connect(
                    lambda _c, name=f["team"]: self._open_team(name))
                meta.addWidget(tbtn)
            if f["date_label"]:
                dl = QLabel(f"· {f['date_label']}")
                style_text(dl, "muted2", 12)
                meta.addWidget(dl)
            meta.addStretch()
            main.addLayout(meta)
            h.addLayout(main, 1)
            layout.addWidget(card)
        layout.addStretch()

    # -- fan buzz tab ----------------------------------------------------------

    def _refresh_fanbuzz(self, payload=None):
        layout = self._host_layout(self._buzz_tab)
        _clear_layout(layout)
        teams, summary = payload if payload is not None else \
            _fanbuzz_payload(self.game)
        self._tabs.setTabText(
            4, f"Fan Buzz ({len(teams)})" if teams else "Fan Buzz")
        # Player-level section first (mainline: TRACK C fan buzz view).
        pb = _playerbuzz_payload(self.game)
        if pb:
            self._render_playerbuzz(layout, pb)
            # divider between player-level and team-level sections
            if teams:
                div = QLabel("Team Buzz — League Sentiment")
                style_text(div, None, 16, "bold", extra="padding-top: 8px;")
                layout.addWidget(div)
                rule = QFrame()
                rule.setFrameShape(QFrame.HLine)
                style_text(rule, "border_strong")
                layout.addWidget(rule)
        if not teams:
            if not pb:
                self._empty_row(
                    layout,
                    "No fan data — fan sentiment per team will appear "
                    "here once the season is underway.")
            else:
                layout.addStretch()
            return
        # summary pills
        order = ['Electric', 'Happy', 'Content', 'Restless', 'Disgruntled',
                 'Toxic']
        pills = QHBoxLayout()
        pills.setSpacing(8)
        for k in order:
            if summary.get(k):
                color = _SENT_COLORS.get(k, TOKENS["muted"])
                pill = QLabel(f"{k} · {summary[k]}")
                style_text(pill, color, 12, None, extra=f"border: 1px solid {color}; border-radius: 10px; padding: 2px 10px;")
                pills.addWidget(pill)
        pills.addStretch()
        layout.addLayout(pills)

        for t in teams:
            color = _SENT_COLORS.get(t["label"], TOKENS["muted"])
            card = QGroupBox()
            card.setProperty("untitled", "true")
            cl = QVBoxLayout(card)
            head = QHBoxLayout()
            head.setSpacing(8)
            tbtn = QPushButton(t["name"])
            tbtn.setFlat(True)
            style_text(tbtn, "accent", 14, "bold", extra="text-align: left;")
            tbtn.clicked.connect(
                lambda _c, name=t["name"]: self._open_team(name))
            head.addWidget(tbtn)
            tag = QLabel(t["label"])
            style_text(tag, color, 11, None, extra=f"border: 1px solid {color}; border-radius: 8px; padding: 1px 8px;")
            head.addWidget(tag)
            val = QLabel(str(t["sentiment"]))
            style_text(val, None, 14, "bold")
            head.addWidget(val)
            head.addStretch()
            cl.addLayout(head)
            cl.addWidget(AttributeBar("Sentiment",
                                      int(max(0, min(100,
                                                    t["sentiment"])))))
            tone = QLabel(f"Media tone: {t['media_tone']}")
            style_text(tone, "muted", 12)
            cl.addWidget(tone)
            drivers = t.get("drivers") or []
            if drivers:
                dl = QLabel("Recent buzz")
                style_text(dl, "muted", 12, "bold")
                cl.addWidget(dl)
                for dr in drivers:
                    delta = dr.get("delta", 0) or 0
                    sign = "+" if delta > 0 else ""
                    dcol = (TOKENS["good_light"] if delta > 0
                            else TOKENS["danger_light"] if delta < 0 else TOKENS["muted"])
                    row = QLabel(
                        f"<span style='color:{dcol}; font-weight:bold'>"
                        f"{sign}{dr.get('delta')}</span>  "
                        f"{dr.get('reason') or '—'}"
                        f"<span style='color:{TOKENS['muted2']}'>"
                        f"{(' · ' + dr['date']) if dr.get('date') else ''}"
                        f"</span>")
                    row.setWordWrap(True)
                    row.setTextFormat(Qt.RichText)
                    style_text(row, None, 12)
                    cl.addWidget(row)
            else:
                none = QLabel("No recorded buzz drivers.")
                style_text(none, "muted2", 12)
                cl.addWidget(none)
            layout.addWidget(card)
        layout.addStretch()
