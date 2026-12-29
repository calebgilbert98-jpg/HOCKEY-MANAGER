"""Inbox screen: receive-only GM communications.

Native port of the web UI inbox (web_ui/templates/inbox.html +
web_ui/screens/inbox_actions.py + web_ui/static/js/inbox.js). Calls the
game object DIRECTLY -- no Flask/HTTP, no command queue, no JSON.

RECEIVE-ONLY by Caleb's order (v0.26.16): no compose/reply/forward
anywhere on this screen.

Game methods used (same paths the web bridge's /api/command ops took):
  - inbox: team.inbox.messages / mark_all_read() / mark_message_read(mid) /
    delete_message(mid)
  - EmailMessage attrs: id, sender, sender_type, subject, content, category,
    date_sent, is_read, is_urgent, is_important, is_saved, requires_response,
    priority, action_type, action_data, action_done; is_overdue(),
    get_age_days()
  - trade_negotiation.accept_negotiation(app, neg_id) /
    trade_negotiation.decline_negotiation(app, neg_id)
  - app.accept_contract_counter(msg)
  - app._answer_bundle_presser(msg, q, a) / app._skip_bundle_presser(msg)
  - app._answer_bundle_team_talk(msg, option)
  - app._answer_bundle_instruction(msg, option_id)
  - app._answer_postmatch_presser(msg, q, a)
  - app.apply_rfa_qualifying_decision(msg, player_id, qualify)
  - app.apply_buyout_decision(msg, player_id, buyout)
  - app.apply_staff_renewal_decision(msg, staff_id, years_or_None)
  - media_engine.resolve_fine_appeal(app, action_data, choice)
  - app.apply_offer_sheet_match_decision(msg, match)
  - app.apply_offer_sheet_trade_alt_decision(msg, accept)
  - app.apply_arbitration_walkaway_decision(msg, walk_away)
  - app.advance_day() (gameday Quick Sim; fallback _on_continue_pressed)
"""

from native_ui.safe import safe_call
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QListWidget, QListWidgetItem, QSplitter, QScrollArea, QFrame,
    QGroupBox, QTextEdit, QTextBrowser, QStackedWidget, QMessageBox,
    QSizePolicy, QComboBox, QMenu, QInputDialog,
)
from PySide6.QtCore import Qt, QTimer, QSettings
from PySide6.QtGui import QKeySequence, QShortcut

from .base import BaseScreen, clear_layout
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------

def _fmt_money(v):
    try:
        return f"${int(v or 0):,}"
    except Exception:
        return "--"


def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None),
                     context="inbox/resolve_gm") or game


def _user_team(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: getattr(gm, "user_team", None),
                      context="inbox/resolve_team")
            or safe_call(lambda: getattr(game, "user_team", None),
                         context="inbox/resolve_team"))


def _user_league(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: getattr(gm, "league", None),
                      context="inbox/resolve_league")
            or safe_call(lambda: getattr(game, "league", None),
                         context="inbox/resolve_league"))


def _inbox_of(game):
    team = _user_team(game)
    return safe_call(lambda: getattr(team, "inbox", None),
                     context="inbox/resolve_inbox")


def _all_messages(game):
    inbox = _inbox_of(game)
    return safe_call(lambda: list(getattr(inbox, "messages", None) or []),
                     [], context="inbox/load_messages") or []


def _try_all_messages(game):
    """Return (ok, messages): ok=False when retrieval itself failed.

    Distinguishes a genuinely empty inbox from a retrieval failure so
    handlers can warn instead of reporting "no messages".
    """
    inbox = _inbox_of(game)
    if inbox is None:
        return False, []
    try:
        msgs = list(getattr(inbox, "messages", None) or [])
        return True, msgs
    except Exception:
        return False, []


def _msg_id(m):
    return safe_call(lambda: str(getattr(m, "id", "")), "",
                     context="inbox/msg_id")


def _find_message(game, mid):
    mid_s = str(mid)
    for m in _all_messages(game):
        if _msg_id(m) == mid_s:
            return m
    return None


def _user_team_name(game):
    return (safe_call(lambda: getattr(_user_team(game), "team_name", ""), "",
                      context="inbox/team_name")
            or "")


def _today(game):
    gm = _resolve_gm(game)
    t = (safe_call(lambda: getattr(gm, "current_date", None),
                      context="inbox/today")
         or safe_call(lambda: getattr(game, "current_date", None),
                      context="inbox/today"))
    return t


def _today_iso(game):
    t = _today(game)
    try:
        if hasattr(t, "isoformat"):
            return t.isoformat()
    except Exception:
        pass
    return str(t or "")


# ---------------------------------------------------------------------------
# Continue blockers that are NOT mail (captains, coach meeting, cap, ...)
#
# Root cause of "hub says 2 blockers, inbox says 0": get_continue_state()
# blockers live outside team.inbox.messages, while every inbox count
# (summary, pills, hub badge/tile) only tier-counted messages.  These
# helpers are the one bridge: non-mail blockers become pinned task rows
# in the inbox and are added to every blocker count.  Mail blockers
# (action_id "inbox" / id "inbox_decision_*") are excluded here because
# tier_counts already counts the underlying message -- counting both
# would double-count one decision.
# ---------------------------------------------------------------------------

# blocker id/action_id -> (screen, destination label for its button)
_BLOCKER_DESTINATIONS = {
    "captaincy": ("captains", "Captains"),
    "captaincy_choice": ("captains", "Captains"),
    "season_meeting": ("season_meeting", "Coach Meeting"),
    "fantasy_draft": ("fantasy_draft", "Fantasy Draft"),
    "entry_draft": ("draft", "Draft War Room"),
    "trade": ("trades", "Trade Center"),
    "salary_cap": ("trades", "Trade Center"),
    "ltir_compliance": ("trades", "Trade Center"),
    "free_agency": ("free_agents", "Free Agency"),
    "salary_floor": ("free_agents", "Free Agency"),
    "roster_limit_23": ("roster", "Roster"),
    "dress_minimum": ("recall_picker", "Call-Ups"),
    "inbox": ("inbox", "Inbox"),
}


def _blocker_destination(blocker):
    """(screen_or_None, button_label) naming where the button goes.

    Never a bare "Open"/"Review": the label is the blocker's own
    action label when it names the task ("Choose Captains"), else
    "Open <destination>" derived from the target screen.
    """
    if not isinstance(blocker, dict):
        return None, "Open Hub"
    screen = label = None
    for key in (blocker.get("action_id"), blocker.get("id")):
        hit = _BLOCKER_DESTINATIONS.get(str(key or ""))
        if hit:
            screen, label = hit
            break
    own = str(blocker.get("action_label") or "").strip()
    if not own:
        action = blocker.get("action")
        if isinstance(action, (tuple, list)) and action:
            own = str(action[0] or "").strip()
    if own and own.lower() not in ("open", "review", "go to it"):
        return screen, own
    if screen:
        return screen, "Open %s" % label
    return None, "Review on Hub"


def _continue_blockers(game):
    """Deduped Continue blockers (one row per decision), [] on failure."""
    for obj in (game, _resolve_gm(game)):
        fn = getattr(obj, "get_continue_state", None)
        if not callable(fn):
            continue
        try:
            _label, blockers = fn()
        except Exception:
            continue
        seen, out = set(), []
        for b in blockers or []:
            if not isinstance(b, dict):
                continue
            key = (str(b.get("id")), str(b.get("title")),
                   str(b.get("detail")))
            if key in seen:
                continue
            seen.add(key)
            out.append(b)
        return out
    return []


def _is_mail_blocker(blocker):
    return (str(blocker.get("action_id") or "") == "inbox"
            or str(blocker.get("id") or "").startswith("inbox_decision_"))


def _external_blockers(game):
    """Continue blockers with no inbox message behind them."""
    return [b for b in _continue_blockers(game)
            if not _is_mail_blocker(b)]


def _blocker_total(game, mail_blockers=None):
    """All Continue-stopping blockers: due mail + non-mail tasks."""
    if mail_blockers is None:
        try:
            import workflow_inbox as _wi
            mail_blockers = _wi.tier_counts(
                _all_messages(game), _today(game))["blocker"]
        except Exception:
            mail_blockers = 0
    return int(mail_blockers or 0) + len(_external_blockers(game))


def _tier_totals(game):
    """Blocker/decision/FYI totals shared by pills AND summary line.

    One definition, or the two contradict each other on screen (hub
    cycle 1: pill "Decisions (2)" beside summary "0 decision(s)").
    The Decisions view (workflow_inbox.matches_view_filter) shows
    blocker-tier mail + decision-tier mail + pinned non-mail blocker
    tasks -- a blocker IS a due decision -- so its count is
    blocker_total + decision-tier mail.  The summary must quote that
    same number (labelled "incl. blockers"), not the raw
    decision-tier mail count.
    """
    ext = len(_external_blockers(game))
    try:
        import workflow_inbox as _wi
        tc = _wi.tier_counts(_all_messages(game), _today(game))
    except Exception:
        tc = {"blocker": 0, "decision": 0, "fyi": 0, "due_soon": 0}
    blocker = int(tc.get("blocker") or 0) + ext
    return {
        "blocker": blocker,
        "decision": blocker + int(tc.get("decision") or 0),
        "fyi": int(tc.get("fyi") or 0),
        "due_soon": int(tc.get("due_soon") or 0),
        "external": ext,
    }


# ---------------------------------------------------------------------------
# filters, indicators, search
# ---------------------------------------------------------------------------

_INBOX_FILTERS = [
    ("Workflow", "workflow"), ("⛔ Blockers", "blocker"),
    ("Decisions", "decision"), ("FYI", "fyi"),
    ("All", "all"), ("Unread", "unread"), ("Urgent", "urgent"),
    ("Saved", "saved"), ("Story", "story"),
    ("Trade", "Trade"), ("Scouting", "Scouting"),
    ("Contracts", "Contracts"), ("Injuries", "Injuries"),
    ("Media", "Media"), ("League", "League"),
]


def _filter_counts(game):
    """Live pill counts, deduped (one decision = one count)."""
    counts = {}
    _msgs = _all_messages(game)
    try:
        import workflow_inbox as _wi
        _msgs = [m for m, _n in _wi.dedupe_messages(_msgs, _today(game))]
    except Exception:
        pass
    for m in _msgs:
        try:
            cat = str(getattr(m, "category", "General") or "General")
            counts[cat] = counts.get(cat, 0) + 1
            if not bool(getattr(m, "is_read", True)):
                counts["unread"] = counts.get("unread", 0) + 1
            if bool(getattr(m, "is_urgent", False)):
                counts["urgent"] = counts.get("urgent", 0) + 1
            if bool(getattr(m, "is_saved", False)):
                counts["saved"] = counts.get("saved", 0) + 1
        except Exception:
            continue
    counts["all"] = len(_msgs)
    # Non-mail Continue blockers (captains/coach meeting/...) are
    # pinned task rows in workflow/blocker/decision/all -- count them
    # there too, or the pills contradict the hub's ACTION NEEDED card.
    totals = _tier_totals(game)
    counts["all"] += totals["external"]
    counts["workflow"] = counts["all"]
    counts["blocker"] = totals["blocker"]
    counts["decision"] = totals["decision"]
    counts["fyi"] = totals["fyi"]
    return counts


def _matches_filter(m, fkey, today=None):
    try:
        if fkey in ("workflow", "all"):
            return True
        if fkey in ("blocker", "decision", "fyi"):
            import workflow_inbox as _wi
            return _wi.matches_view_filter(m, fkey, today)
        if fkey == "unread":
            return not bool(getattr(m, "is_read", True))
        if fkey == "urgent":
            return bool(getattr(m, "is_urgent", False))
        if fkey == "saved":
            return bool(getattr(m, "is_saved", False))
        return str(getattr(m, "category", "General") or "General") == fkey
    except Exception:
        return False


def _matches_search(m, q):
    q = (q or "").strip().lower()
    if not q:
        return True
    hay = " ".join([
        str(getattr(m, "sender", "") or ""),
        str(getattr(m, "subject", "") or ""),
        str(getattr(m, "content", "") or "")[:2000],
    ]).lower()
    return q in hay


def _indicator(m, today=None):
    """red = blocker, gold = decision/urgent, blue = unread.

    Tier-driven (Item 7): generic requires_response FYI mail no longer
    paints red -- red means Continue is actually stopped."""
    try:
        import workflow_inbox as _wi
        tier, _dl, _days = _wi.classify(m, today)
        if tier == _wi.TIER_BLOCKER:
            return "red"
        if tier == _wi.TIER_DECISION:
            return "gold"
        prio = safe_call(lambda: int(getattr(m, "priority", 1) or 1), 1,
                         context="inbox/indicator_priority")
        if bool(getattr(m, "is_urgent", False)) or prio >= 4:
            return "gold"
        if bool(getattr(m, "is_important", False)) or prio >= 3:
            return "gold"
        if not bool(getattr(m, "is_read", False)):
            return "blue"
    except Exception:
        pass
    return "none"


_IND_COLORS = {"red": TOKENS["danger"], "gold": TOKENS["warn2"], "blue": TOKENS["accent"]}


def _date_label(m, today=None):
    sent = getattr(m, "game_date_sent", None) or getattr(m, "date_sent", None)
    if today is not None and sent is not None:
        try:
            age = (today - sent).days
            if age <= 0:
                return "Today"
            if age == 1:
                return "Yesterday"
            return sent.strftime("%m/%d")
        except Exception:
            pass
    try:
        return sent.strftime("%m/%d")
    except Exception:
        return ""


def _snippet(m, n=120):
    return safe_call(
        lambda: (getattr(m, "content", "") or "").replace("\n", " "
                ).strip()[:n], "",
        context="inbox/snippet")


# ---------------------------------------------------------------------------
# special actions (fantasy draft / lottery reveal header buttons)
# ---------------------------------------------------------------------------

def _special_action(game, m):
    """Port of bridge._inbox_special_action: 'fantasy_draft',
    'lottery_reveal', or ''."""
    try:
        gm = _resolve_gm(game)
        subject = str(getattr(m, "subject", "") or "").upper()
        sender_type = str(getattr(m, "sender_type", "") or "")
        if "DRAFT RECAP" in subject and sender_type == "League":
            return "draft_recap"
        if ("FANTASY DRAFT" in subject and sender_type == "League"
                and gm is not None
                and bool(getattr(gm, "pending_fantasy_draft", False))):
            return "fantasy_draft"
        pending = getattr(gm, "_pending_lottery_reveal", None) if gm else None
        if ("DRAFT LOTTERY" in subject and sender_type == "Media"
                and pending):
            return "lottery_reveal"
    except Exception:
        pass
    return ""


def _gameday_is_preseason(game, team, today):
    """Mirror of inbox_window._is_preseason_game_day."""
    try:
        if team is None or today is None:
            return False
        gm = _resolve_gm(game)
        league = safe_call(lambda: getattr(gm, "league", None),
                             context="inbox/preseason_schedule")
        tname = safe_call(lambda: getattr(team, "team_name", ""),
                          context="inbox/preseason_schedule")
        for item in (getattr(league, "schedule", None) or []):
            try:
                if isinstance(item, dict):
                    d, h, a = (item.get("date"), item.get("home_team"),
                               item.get("away_team"))
                elif isinstance(item, (tuple, list)) and len(item) >= 3:
                    d, h, a = item[0], item[1], item[2]
                else:
                    continue
                hn = getattr(h, "team_name", h) if h else ""
                an = getattr(a, "team_name", a) if a else ""
                if d == today and (h is team or a is team
                                   or hn == tname or an == tname):
                    return bool(item.get("preseason")) \
                        if isinstance(item, dict) else False
            except Exception:
                continue
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# story view (ported from web_ui/screens/inbox_actions.py)
# ---------------------------------------------------------------------------

_STORY_KIND_ICONS = {
    "rivalry": "🔥", "milestone": "🏆", "controversy": "⚡",
    "streak": "📈", "trade": "🔄", "injury": "🩹",
}


def _story_developing(game):
    """Live narrative state: active storylines + hot rivalries."""
    items = []
    gm = _resolve_gm(game)
    league = _user_league(game)
    now = safe_call(lambda: getattr(gm, "current_date", None),
                      context="inbox/story_now")
    try:
        for n in (getattr(league, "media_narratives", None) or []):
            try:
                heat = float(getattr(n, "heat", 0) or 0)
                kind = str(getattr(n, "kind", "") or "")
                items.append({
                    "icon": _STORY_KIND_ICONS.get(kind, "📰"),
                    "title": str(getattr(n, "title",
                                        "Developing storyline") or ""),
                    "desc": f"{getattr(n, 'team_name', '')} · "
                            f"heat {heat:.0f}/100",
                    "heat": heat,
                })
            except Exception:
                continue
    except Exception:
        pass
    try:
        ms = safe_call(lambda: getattr(gm, "media_system", None),
                         context="inbox/story_media_system")
        for s in (getattr(ms, "storylines", None) or []):
            try:
                try:
                    active = s.is_active(now) if now is not None else True
                except Exception:
                    active = True
                if not active:
                    continue
                inten = int(getattr(s, "intensity", 5) or 5)
                items.append({
                    "icon": "📰",
                    "title": str(getattr(s, "title", "") or "Storyline"),
                    "desc": f"intensity {inten}/10",
                    "heat": inten * 10.0,
                })
            except Exception:
                continue
    except Exception:
        pass
    try:
        seen = set()
        for r in (getattr(league, "rivalries", None) or []):
            try:
                if not isinstance(r, dict) or r.get("kind") != "team_team":
                    continue
                heat = float(r.get("intensity", 0) or 0)
                if heat < 50:
                    continue
                key = (r.get("a"), r.get("b"))
                if key in seen:
                    continue
                seen.add(key)
                label = "Bad blood" if heat >= 65 else "Heated"
                items.append({
                    "icon": "🔥",
                    "title": f"{r.get('a_name') or '?'} vs "
                            f"{r.get('b_name') or '?'}",
                    "desc": f"{label} · {heat:.0f}/100",
                    "heat": heat,
                })
            except Exception:
                continue
    except Exception:
        pass
    items.sort(key=lambda d: d.get("heat", 0), reverse=True)
    return items[:8]


def _story_feed(game, limit=60):
    """Chronological backbone: recent Media/League messages."""
    out = []
    try:
        msgs = [m for m in _all_messages(game)
                if str(getattr(m, "category", "") or "")
                in ("Media", "League")]
    except Exception:
        return out

    def _d(m):
        return (safe_call(lambda: getattr(m, "game_date_sent", None),
                          context="inbox/story_feed_date")
                or safe_call(lambda: getattr(m, "date_sent", None),
                             context="inbox/story_feed_date"))

    try:
        msgs.sort(key=lambda m: (_d(m) is None, _d(m)), reverse=True)
    except Exception:
        pass
    return msgs[:limit]


def _esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def _clear_layout(layout):
    clear_layout(layout)

# =====================================================================
# InboxScreen
# =====================================================================

class InboxScreen(BaseScreen):
    """Receive-only GM inbox: filters, search, two-pane reader, and the
    full set of per-message interactive action buttons. NO compose."""

    title = "Inbox"

    def __init__(self, game, main_window, parent=None):
        self._filter = "workflow"
        self._columns = None
        self._saved_views = []
        self._view_name = "Workflow (due first)"
        self._name_index = None
        try:
            import workflow_inbox as _wi
            self._columns = list(_wi.DEFAULT_COLUMNS)
            qs = QSettings("PuckDynasty", "PuckDynasty")
            self._saved_views = _wi.views_from_json(
                qs.value("inbox_views", "") or "")
            saved_cols = qs.value("inbox_columns", "") or ""
            cols = [c for c in str(saved_cols).split(",")
                    if c in _wi.COLUMN_KEYS]
            if cols and "subject" in cols:
                self._columns = cols
            last_view = str(qs.value("inbox_last_view", "") or "")
            for v in list(_wi.BUILTIN_VIEWS) + self._saved_views:
                if v["name"] == last_view:
                    self._view_name = v["name"]
                    self._filter = v["filter"]
                    if not cols:
                        self._columns = list(v["columns"])
                    break
        except Exception:
            pass
        self._search = ""
        self._open_id = None
        self._pill_buttons = {}
        # B-UX3: single-level undo snapshot for mark-all-read. List of
        # (message_id, previous is_read, previous date_read) for exactly the
        # messages that changed. Session-local only: it does NOT survive
        # save/load (documented choice -- the snapshot is in-memory UI
        # state, not game state). The screen instance persists across
        # navigation, so undo still works after navigating away and back.
        self._mark_all_undo = None
        self._undo_btn = None
        super().__init__(game, main_window, parent)

    # -- layout -------------------------------------------------------

    def _build_body(self):
        # legend (red = action needed, gold = urgent, blue = unread)
        legend = QHBoxLayout()
        legend.setSpacing(16)
        for color, text in ((TOKENS["danger"], "⛔ Blocker — stops Continue"),
                            (TOKENS["warn2"], "⏳ Decision — deadline counting"),
                            (TOKENS["accent"], "FYI — never stops Continue")):
            lab = QLabel(f'<span style="color:{color}">●</span> {text}')
            style_text(lab, "muted", 12)
            legend.addWidget(lab)
        legend.addStretch()
        self._layout.addLayout(legend)

        # toolbar: category pills + search + mark-all-read
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        pill_scroll = QScrollArea()
        pill_scroll.setWidgetResizable(True)
        # Overflow must be reachable, not squeezed/clipped (hub
        # cycle 1 truncated pill counts): pills keep natural width
        # and the row scrolls when the window is too narrow.  Height
        # leaves room for the scrollbar under the pills.
        pill_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        pill_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        pill_scroll.setFixedHeight(54)
        self._pill_scroll = pill_scroll
        pill_host = QWidget()
        self._pill_layout = QHBoxLayout(pill_host)
        self._pill_layout.setContentsMargins(0, 4, 0, 4)
        self._pill_layout.setSpacing(6)
        pill_scroll.setWidget(pill_host)
        toolbar.addWidget(pill_scroll, 1)

        self._search_box = QLineEdit()
        self._search_box.setPlaceholderText("Search messages…")
        self._search_box.setClearButtonEnabled(True)
        self._search_box.setMaximumWidth(200)
        self._search_box.textChanged.connect(self._on_search_changed)
        toolbar.addWidget(self._search_box)

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(350)
        self._search_timer.timeout.connect(self._apply_search)

        mark_all = QPushButton("Mark all read")
        mark_all.clicked.connect(self._on_mark_all_read)
        self._mark_all_btn = mark_all
        toolbar.addWidget(mark_all)

        # B-UX3: undo for mark-all-read (button + Ctrl+Z). Enabled only
        # while a snapshot exists.
        self._undo_btn = QPushButton("Undo")
        self._undo_btn.setToolTip(
            "Nothing to undo yet — Undo lights up after Mark all read")
        self._undo_btn.setEnabled(False)
        self._undo_btn.clicked.connect(self._on_undo_mark_all_read)
        toolbar.addWidget(self._undo_btn)
        undo_shortcut = QShortcut(QKeySequence("Ctrl+Z"), self)
        undo_shortcut.setContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut)
        undo_shortcut.activated.connect(self._on_undo_mark_all_read)
        self._layout.addLayout(toolbar)

        # Item 7: saved views + custom columns (persisted in QSettings).
        view_bar = QHBoxLayout()
        view_bar.setSpacing(8)
        view_lbl = QLabel("View:")
        style_text(view_lbl, "muted", 12)
        view_bar.addWidget(view_lbl)
        self._view_combo = QComboBox()
        self._view_combo.setMinimumWidth(220)
        self._view_combo.currentIndexChanged.connect(self._on_view_picked)
        view_bar.addWidget(self._view_combo)
        save_view_btn = QPushButton("Save view…")
        save_view_btn.setToolTip(
            "Save the current filter, search and columns as a named view")
        save_view_btn.clicked.connect(self._on_save_view)
        view_bar.addWidget(save_view_btn)
        self._delete_view_btn = QPushButton("Delete view")
        self._delete_view_btn.clicked.connect(self._on_delete_view)
        view_bar.addWidget(self._delete_view_btn)
        cols_btn = QPushButton("Columns ▾")
        cols_btn.setToolTip("Choose which columns each row shows")
        cols_btn.clicked.connect(self._on_columns_menu)
        view_bar.addWidget(cols_btn)
        self._workflow_summary = QLabel("")
        style_text(self._workflow_summary, "muted", 12)
        view_bar.addWidget(self._workflow_summary)
        view_bar.addStretch()
        self._layout.addLayout(view_bar)
        self._rebuild_view_combo()

        self._count_lbl = QLabel("")
        style_text(self._count_lbl, "muted", 12)
        self._layout.addWidget(self._count_lbl)

        # pages: 0 = normal two-pane, 1 = story view
        self._pages = QStackedWidget()
        self._layout.addWidget(self._pages, 1)

        # -- page 0: list + reader --
        splitter = QSplitter(Qt.Horizontal)
        self._list = QListWidget()
        self._list.setMinimumWidth(360)
        self._list.itemClicked.connect(self._on_row_clicked)
        splitter.addWidget(self._list)

        self._reader = self._build_reader()
        splitter.addWidget(self._reader)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        self._pages.addWidget(splitter)

        # -- page 1: story view --
        self._story_page = QScrollArea()
        self._story_page.setWidgetResizable(True)
        self._story_host = QWidget()
        self._story_layout = QVBoxLayout(self._story_host)
        self._story_layout.setSpacing(10)
        self._story_page.setWidget(self._story_host)
        self._pages.addWidget(self._story_page)

    def _build_reader(self):
        page = QScrollArea()
        page.setWidgetResizable(True)
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setSpacing(8)

        self._r_deadline = QLabel("")
        self._r_deadline.setWordWrap(True)
        layout.addWidget(self._r_deadline)

        self._r_meta = QLabel("")
        self._r_meta.setWordWrap(True)
        self._r_meta.setTextInteractionFlags(Qt.LinksAccessibleByMouse)
        self._r_meta.linkActivated.connect(self._on_link_activated)
        style_text(self._r_meta, "text_soft", 13)
        layout.addWidget(self._r_meta)

        self._r_links = QLabel("")
        self._r_links.setWordWrap(True)
        self._r_links.setTextInteractionFlags(Qt.LinksAccessibleByMouse)
        self._r_links.linkActivated.connect(self._on_link_activated)
        layout.addWidget(self._r_links)

        self._r_body = QTextBrowser()
        self._r_body.setOpenExternalLinks(False)
        self._r_body.setOpenLinks(False)
        self._r_body.anchorClicked.connect(
            lambda url: self._on_link_activated(url.toString()))
        self._r_body.setMinimumHeight(160)
        layout.addWidget(self._r_body)

        # dynamic per-message action buttons (the core of this screen)
        self._r_actions = QWidget()
        self._r_actions_layout = QVBoxLayout(self._r_actions)
        self._r_actions_layout.setContentsMargins(0, 0, 0, 0)
        self._r_actions_layout.setSpacing(8)
        layout.addWidget(self._r_actions)

        # reader buttons: save / important / read / delete
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._r_save = QPushButton("Save")
        self._r_save.clicked.connect(self._on_toggle_save)
        btn_row.addWidget(self._r_save)
        self._r_important = QPushButton("Mark important")
        self._r_important.clicked.connect(self._on_toggle_important)
        btn_row.addWidget(self._r_important)
        self._r_read = QPushButton("Mark as read")
        self._r_read.clicked.connect(self._on_toggle_read)
        btn_row.addWidget(self._r_read)
        self._r_delete = QPushButton("Delete")
        style_text(self._r_delete, "danger_light")
        self._r_delete.clicked.connect(self._on_delete)
        btn_row.addWidget(self._r_delete)
        btn_row.addStretch()
        layout.addLayout(btn_row)
        layout.addStretch()

        page.setWidget(host)
        page.setVisible(False)
        return page

    # -- data loading -------------------------------------------------

    def _apply_scale_heights(self):
        from .base import scaled
        if getattr(self, "_pill_scroll", None) is not None:
            self._pill_scroll.setFixedHeight(scaled(54))

    def refresh(self):
        try:
            import workflow_inbox as _wi
            self._name_index = _wi.build_name_index(self.game)
            # Same totals as the pills (_tier_totals): decision count
            # includes blockers, exactly like the Decisions view, or
            # pill and summary contradict each other on screen.
            tc = _tier_totals(self.game)
            self._workflow_summary.setText(
                f"⛔ {tc['blocker']} blocker(s) stop Continue · "
                f"⏳ {tc['decision']} decision(s)"
                f"{' incl. blockers' if tc['blocker'] else ''}"
                f"{' (' + str(tc['due_soon']) + ' due ≤3d)' if tc['due_soon'] else ''}"
                f" · {tc['fyi']} FYI")
        except Exception:
            pass
        self._rebuild_pills()
        # Keep the Undo affordance in sync: the screen instance persists
        # across navigation, so a snapshot taken earlier in the session is
        # still undoable after navigating away and back.
        self._set_undo_enabled(bool(self._mark_all_undo))
        if self._filter == "story":
            self._show_story()
        else:
            self._pages.setCurrentIndex(0)
            self._reload_list()
        if self._open_id is not None:
            m = _find_message(self.game, self._open_id)
            if m is not None:
                self._paint_reader(m)
            else:
                self._close_reader()

    def _rebuild_pills(self):
        counts = _filter_counts(self.game)
        for key in list(self._pill_buttons):
            btn = self._pill_buttons.pop(key)
            self._pill_layout.removeWidget(btn)
            btn.setParent(None)
            btn.deleteLater()
        for label, key in _INBOX_FILTERS:
            n = counts.get(key)
            text = f"{label} ({n})" if n is not None else label
            btn = QPushButton(text)
            # Never squeeze a pill below its text (hub cycle 1:
            # "Workflow (2" / "Blockers (2" lost the closing paren
            # when the scroll-area viewport was narrower than the
            # pill row).  Fixed width = natural sizeHint; overflow
            # scrolls instead of truncating counts.  Tighter padding
            # than the global button style so all 15 pills fit a
            # 1600px window beside search/mark-all/undo.
            btn.setStyleSheet("padding: 5px 9px;")
            btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            btn.setCheckable(True)
            btn.setChecked(key == self._filter)
            btn.setProperty("pill_key", key)
            btn.clicked.connect(self._on_pill_clicked)
            self._pill_layout.addWidget(btn)
            # Measure AFTER parenting + polish: sizeHint taken on an
            # unparented button ignores the window stylesheet
            # (font/padding) and under-measures, clipping the text
            # on both sides in the real window.
            btn.ensurePolished()
            btn.setMinimumWidth(btn.sizeHint().width())
            self._pill_buttons[key] = btn

    def _visible_pairs(self):
        """Deduped (message, dup_count) rows, workflow-sorted."""
        q = (self._search or "").strip()
        today = _today(self.game)
        if q:
            msgs = [m for m in _all_messages(self.game)
                    if _matches_search(m, q)]
        else:
            msgs = [m for m in _all_messages(self.game)
                    if _matches_filter(m, self._filter, today)]
        try:
            import workflow_inbox as _wi
            return _wi.sort_workflow(
                _wi.dedupe_messages(msgs, today), today)
        except Exception:
            return [(m, 1) for m in msgs]

    def _visible_messages(self):
        return [m for m, _n in self._visible_pairs()]

    def _visible_blocker_tasks(self):
        """Non-mail Continue blockers pinned above the mail rows.

        Shown in the views that count them (workflow/blocker/
        decision/all); a search must match title/detail.
        """
        if self._filter not in ("workflow", "blocker", "decision",
                                "all"):
            return []
        tasks = _external_blockers(self.game)
        q = (self._search or "").strip().lower()
        if q:
            tasks = [b for b in tasks if q in (
                str(b.get("title") or "") + " "
                + str(b.get("detail") or "")).lower()]
        return tasks

    def _make_blocker_row(self, blocker):
        """Pinned ⛔ task row: title, detail, destination button."""
        screen, label = _blocker_destination(blocker)
        row = QFrame()
        row.setFrameShape(QFrame.NoFrame)
        row.setStyleSheet(
            f"background: rgba(220,38,38,0.10);"
            f" border-left: 3px solid {TOKENS['danger']};")
        v = QVBoxLayout(row)
        v.setContentsMargins(8, 6, 8, 6)
        v.setSpacing(3)
        head = QLabel("⛔ BLOCKER — stops Continue")
        style_text(head, "danger", 11, "bold",
                   extra="background: transparent;")
        v.addWidget(head)
        title = QLabel(str(blocker.get("title")
                           or "Needs attention").strip())
        style_text(title, "text_strong", 13, "bold",
                   extra="background: transparent;")
        title.setWordWrap(True)
        v.addWidget(title)
        detail = str(blocker.get("detail") or "").strip()
        if detail:
            d = QLabel(detail)
            style_text(d, "muted", 12, None,
                       extra="background: transparent;")
            d.setWordWrap(True)
            v.addWidget(d)
        btn = QPushButton(label)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip("Go to %s to clear this blocker"
                       % label.replace("Open ", ""))
        btn.clicked.connect(
            lambda _c=False, s=screen:
            self.main_window.show_screen(s or "hub"))
        v.addWidget(btn, 0, Qt.AlignLeft)
        return row

    def _reload_list(self):
        pairs = self._visible_pairs()
        msgs = [m for m, _n in pairs]
        tasks = self._visible_blocker_tasks()
        if self._search.strip():
            self._count_lbl.setText(
                f'{len(msgs) + len(tasks)} result'
                f'{"s" if len(msgs) + len(tasks) != 1 else ""} '
                f'for "{self._search.strip()}"')
        else:
            _dups = sum(n - 1 for _m, n in pairs)
            self._count_lbl.setText(
                (f'⛔ {len(tasks)} blocker task'
                 f'{"s" if len(tasks) != 1 else ""} · ' if tasks else '')
                + f'{len(msgs)} message{"s" if len(msgs) != 1 else ""}'
                + (f' ({_dups} duplicate{"s" if _dups != 1 else ""} '
                   'collapsed)' if _dups else ''))
        # Mark-all-read disables with its reason when nothing is unread.
        try:
            _unread = sum(1 for m in _all_messages(self.game)
                          if not bool(getattr(m, "is_read", False)))
        except Exception:
            _unread = 0
        btn = getattr(self, "_mark_all_btn", None)
        if btn is not None:
            btn.setEnabled(_unread > 0)
            btn.setToolTip(
                f"Mark {_unread} unread message(s) as read"
                if _unread else
                "No unread messages — nothing to mark read")
        self._list.clear()
        if not msgs and not tasks:
            if self._search.strip():
                lines = [f'No messages match "{self._search.strip()}".',
                         "Clear the search box to see everything."]
            elif self._filter != "all":
                lines = ["Nothing in this category yet.",
                         "Pick the All pill above, or Continue from "
                         "the hub — new mail arrives as days pass."]
            else:
                lines = ["No messages yet — enjoy the quiet, briefly.",
                         "Next steps while you wait:"]
                try:
                    _label, _blockers = self.game.get_continue_state()
                except Exception:
                    _blockers = []
                for b in (_blockers or [])[:3]:
                    title = str((b or {}).get("title") or "").strip()
                    if title:
                        lines.append(f"\u2022 First task: {title} "
                                     "(hub > Continue)")
                lines += [
                    "\u2022 Check your lines (Club > Lines — "
                    "Auto Best fills them)",
                    "\u2022 Continue from the hub to advance a day — "
                    "mail, offers and pressers land here",
                ]
            for text in lines:
                item = QListWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemIsSelectable
                              & ~Qt.ItemIsEnabled)
                self._list.addItem(item)
            return
        for b in tasks:
            item = QListWidgetItem()
            item.setData(Qt.UserRole,
                         "blocker:" + str(b.get("id") or ""))
            row = self._make_blocker_row(b)
            item.setSizeHint(row.sizeHint())
            self._list.addItem(item)
            self._list.setItemWidget(item, row)
        for m, dup_n in pairs:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, _msg_id(m))
            row = self._make_row(m, dup_n)
            _hint = row.sizeHint()
            _hint.setHeight(min(_hint.height(), 118))
            item.setSizeHint(_hint)
            self._list.addItem(item)
            self._list.setItemWidget(item, row)

    def _make_row(self, m, dup_n=1):
        """Workflow row: tier chip, deadline, sender/subject, flags, date.

        Which fields show is the saved custom-columns choice; subject
        always shows. Duplicate copies collapse to a xN badge.
        """
        cols = self._columns or []
        today = _today(self.game)
        try:
            import workflow_inbox as _wi
            tier, _dl, _days = _wi.classify(m, today)
            dl_label = _wi.deadline_label(m, today)
        except Exception:
            tier, dl_label = "fyi", ""
        row = QFrame()
        row.setFrameShape(QFrame.NoFrame)
        h = QHBoxLayout(row)
        h.setContentsMargins(4, 6, 4, 6)
        h.setSpacing(8)

        ind = _indicator(m, today)
        bar = QLabel("┃")
        style_text(bar, _IND_COLORS.get(ind, TOKENS["border"]), 18)
        h.addWidget(bar)

        text = QVBoxLayout()
        text.setSpacing(1)
        sender = str(getattr(m, "sender", "") or "(no sender)")
        subject = str(getattr(m, "subject", "") or "(no subject)")
        snip = _snippet(m)
        bold = "" if bool(getattr(m, "is_read", False)) else "font-weight: bold;"
        head_bits = []
        if "tier" in cols:
            chip = {"blocker": "⛔ BLOCKER", "decision": "⏳ DECISION",
                    "fyi": "FYI"}.get(tier, "FYI")
            chip_color = {"blocker": TOKENS["danger"],
                          "decision": TOKENS["warn2"]}.get(
                              tier, TOKENS["muted2"])
            head_bits.append(
                f'<span style="color:{chip_color};font-weight:bold">'
                f'{chip}</span>')
        if "sender" in cols:
            head_bits.append(
                f'<span style="{bold}">{_esc(sender)}</span>')
        if "category" in cols:
            head_bits.append(
                f'<span style="color:{TOKENS["muted2"]}">'
                f'[{_esc(str(getattr(m, "category", "General") or "General"))}]</span>')
        if dup_n > 1:
            head_bits.append(
                f'<span style="color:{TOKENS["warn2"]};font-weight:bold">'
                f'×{dup_n} duplicates collapsed</span>')
        if head_bits:
            s_lbl = QLabel(" · ".join(head_bits))
            s_lbl.setWordWrap(True)
            style_text(s_lbl, None, 13)
            text.addWidget(s_lbl)
        subj_html = f'<span style="{bold}">{_esc(subject)}</span>'
        if snip:
            subj_html += f' <span style="color:{TOKENS["muted2"]}">— {_esc(snip)}</span>'
        j_lbl = QLabel(subj_html)
        j_lbl.setWordWrap(True)
        style_text(j_lbl, None, 12)
        text.addWidget(j_lbl)
        if "deadline" in cols and dl_label:
            d_lbl2 = QLabel(_esc(dl_label))
            style_text(d_lbl2, "danger" if tier == "blocker" else "warn2",
                       12, "bold" if tier == "blocker" else None)
            d_lbl2.setWordWrap(True)
            text.addWidget(d_lbl2)
        h.addLayout(text, 1)

        if "flags" in cols:
            flags = QHBoxLayout()
            flags.setSpacing(2)
            saved = bool(getattr(m, "is_saved", False))
            important = bool(getattr(m, "is_important", False))
            star = QPushButton("★")
            star.setFlat(True)
            star.setToolTip("Save")
            style_text(star, TOKENS["warn2"] if saved else TOKENS["faint"], 14)
            mid = _msg_id(m)
            star.clicked.connect(lambda _c, i=mid: self._toggle_flag(i, "saved"))
            flags.addWidget(star)
            bang = QPushButton("❗")
            bang.setFlat(True)
            bang.setCheckable(True)
            bang.setChecked(important)
            bang.setToolTip("Important" if not important else "Unmark important")
            bang.setAccessibleName(
                "Mark as important" if not important else "Unmark important")
            bang.setAccessibleDescription(
                f"Message {'is' if important else 'is not'} marked important.")
            style_text(bang, TOKENS["danger"] if important else TOKENS["faint"], 13)
            bang.clicked.connect(
                lambda _c, i=mid: self._toggle_flag(i, "important"))
            flags.addWidget(bang)
            h.addLayout(flags)

        if "date" in cols:
            right = QVBoxLayout()
            right.setSpacing(1)
            d_lbl = QLabel(_date_label(m, today))
            style_text(d_lbl, "muted2", 12)
            d_lbl.setAlignment(Qt.AlignRight)
            right.addWidget(d_lbl)
            h.addLayout(right)
        return row

    # -- toolbar handlers ----------------------------------------------

    def _on_pill_clicked(self):
        btn = self.sender()
        if btn is None:
            return
        key = btn.property("pill_key")
        self._filter = key
        for k, b in self._pill_buttons.items():
            b.setChecked(k == key)
        if key == "story":
            self._show_story()
        else:
            self._pages.setCurrentIndex(0)
            self._reload_list()


    # -- saved views / custom columns (Item 7) ---------------------------

    def _all_views(self):
        import workflow_inbox as _wi
        return list(_wi.BUILTIN_VIEWS) + list(self._saved_views)

    def _rebuild_view_combo(self):
        combo = getattr(self, "_view_combo", None)
        if combo is None:
            return
        combo.blockSignals(True)
        combo.clear()
        for v in self._all_views():
            combo.addItem(("★ " if not v.get("builtin") else "") + v["name"],
                          v["name"])
        idx = combo.findData(self._view_name)
        combo.setCurrentIndex(idx if idx >= 0 else 0)
        combo.blockSignals(False)
        self._sync_delete_view_btn()

    def _sync_delete_view_btn(self):
        btn = getattr(self, "_delete_view_btn", None)
        if btn is None:
            return
        custom = any(v["name"] == self._view_name and not v.get("builtin")
                     for v in self._all_views())
        btn.setEnabled(custom)
        btn.setToolTip("Delete this saved view" if custom else
                       "Built-in views cannot be deleted — save your "
                       "own view first")

    def _persist_views(self):
        try:
            import workflow_inbox as _wi
            qs = QSettings("PuckDynasty", "PuckDynasty")
            qs.setValue("inbox_views", _wi.views_to_json(self._saved_views))
            qs.setValue("inbox_columns", ",".join(self._columns or []))
            qs.setValue("inbox_last_view", self._view_name)
            qs.sync()
        except Exception:
            pass

    def _apply_view(self, view):
        self._view_name = view["name"]
        self._filter = view["filter"]
        self._search = view.get("search") or ""
        if getattr(self, "_search_box", None) is not None:
            self._search_box.blockSignals(True)
            self._search_box.setText(self._search)
            self._search_box.blockSignals(False)
        self._columns = list(view["columns"])
        for k, b in self._pill_buttons.items():
            b.setChecked(k == self._filter)
        self._persist_views()
        self._sync_delete_view_btn()
        if self._filter == "story":
            self._show_story()
        else:
            self._pages.setCurrentIndex(0)
            self._reload_list()

    def _on_view_picked(self, _idx):
        name = self._view_combo.currentData()
        for v in self._all_views():
            if v["name"] == name:
                self._apply_view(v)
                return

    def _on_save_view(self):
        name, ok = QInputDialog.getText(
            self, "Save inbox view",
            "Name for this view (filter + search + columns):")
        if not ok or not name.strip():
            return
        import workflow_inbox as _wi
        view = _wi.validate_view({
            "name": name.strip(), "filter": self._filter,
            "search": self._search, "columns": list(self._columns or [])})
        if view is None:
            return
        if any(v["name"] == view["name"] and v.get("builtin")
               for v in self._all_views()):
            modal.warning(self, "Save view",
                          "That name is a built-in view. Pick another.")
            return
        self._saved_views = [v for v in self._saved_views
                             if v["name"] != view["name"]] + [view]
        self._view_name = view["name"]
        self._persist_views()
        self._rebuild_view_combo()

    def _on_delete_view(self):
        self._saved_views = [v for v in self._saved_views
                             if v["name"] != self._view_name]
        self._view_name = "Workflow (due first)"
        self._persist_views()
        self._rebuild_view_combo()
        for v in self._all_views():
            if v["name"] == self._view_name:
                self._apply_view(v)
                break

    def _on_columns_menu(self):
        import workflow_inbox as _wi
        menu = QMenu(self)
        for key, label in _wi.COLUMNS:
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(key in (self._columns or []))
            act.setEnabled(key != "subject")  # subject always shows
            act.toggled.connect(
                lambda checked, k=key: self._toggle_column(k, checked))
        btn = self.sender()
        if btn is not None:
            menu.exec(btn.mapToGlobal(btn.rect().bottomLeft()))

    def _toggle_column(self, key, checked):
        cols = list(self._columns or [])
        if checked and key not in cols:
            import workflow_inbox as _wi
            cols = [c for c in _wi.COLUMN_KEYS if c in cols or c == key]
        elif not checked and key in cols and key != "subject":
            cols.remove(key)
        self._columns = cols
        self._persist_views()
        self._reload_list()

    # -- hyperlinked names (Item 7) ---------------------------------------

    def _on_link_activated(self, href):
        href = str(href or "")
        try:
            if href.startswith("player:"):
                key = href[len("player:"):]
                index = self._name_index
                if index is None:
                    import workflow_inbox as _wi
                    index = self._name_index = _wi.build_name_index(self.game)
                player = index[0].get(key) or index[1].get(key)
                if player is not None:
                    self.main_window.show_player(player)
            elif href.startswith("team:"):
                self.main_window.open_team(href[len("team:"):])
        except Exception:
            pass

    def open_message_by_id(self, mid):
        """Land on one exact message (Continue blocker route)."""
        m = _find_message(self.game, mid)
        if m is None:
            return False
        self._pages.setCurrentIndex(0)
        self._open_message(m)
        return True

    def _on_search_changed(self, text):
        self._search = text
        self._search_timer.start()

    def _apply_search(self):
        self._pages.setCurrentIndex(0)
        self._reload_list()

    def _on_mark_all_read(self):
        inbox = _inbox_of(self.game)
        if inbox is None:
            return
        # Count unread before acting so we can report the result.
        # Use the fallible variant: a retrieval failure must warn,
        # not masquerade as "no unread messages".
        ok, msgs = _try_all_messages(self.game)
        if not ok:
            modal.warning(
                self, "Mark all read",
                "Could not load messages. Please try again.")
            return
        try:
            unread = [m for m in msgs
                      if not bool(getattr(m, "is_read", False))]
        except Exception:
            unread = []
        if not unread:
            modal.information(
                self, "Mark all read", "No unread messages.")
            return
        confirm = modal.question(
            self, "Mark all read",
            f"Mark {len(unread)} message{'s' if len(unread) != 1 else ''} "
            "as read?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if confirm != QMessageBox.Yes:
            return
        # B-UX3: snapshot the exact pre-change state of every message that
        # is about to change, BEFORE mark_all_read() runs. mark_as_read()
        # sets is_read=True AND date_read=today(), so both must be
        # snapshotted for an exact restore. Single-level: this replaces any
        # previous snapshot.
        snapshot = []
        for m in unread:
            try:
                snapshot.append((
                    str(getattr(m, "id", "")),
                    bool(getattr(m, "is_read", False)),
                    getattr(m, "date_read", None),
                ))
            except Exception:
                continue
        try:
            inbox.mark_all_read()
        except Exception as exc:
            modal.warning(
                self, "Mark all read failed",
                f"Could not mark messages as read: {exc}")
            return
        self._mark_all_undo = snapshot
        self._set_undo_enabled(True)
        modal.information(
            self, "Mark all read",
            f"{len(unread)} message{'s' if len(unread) != 1 else ''} "
            "marked as read. You can undo this (Ctrl+Z).")
        self.refresh()

    def _set_undo_enabled(self, enabled):
        if self._undo_btn is not None:
            self._undo_btn.setEnabled(bool(enabled))
            self._undo_btn.setToolTip(
                "Undo mark-all-read (Ctrl+Z)" if enabled else
                "Nothing to undo yet — Undo lights up after "
                "Mark all read")

    def _on_undo_mark_all_read(self):
        """B-UX3: restore the exact pre-mark-all-read read/unread state.

        Only snapshotted message ids are touched: a message that arrived
        (or was added) after the mark keeps its own state, and a
        snapshotted message that was deleted in the meantime is skipped.
        unread_count is recomputed from actual message states so the
        engine counter agrees with what undo produced. Consumes the
        snapshot (single-level undo)."""
        snap = self._mark_all_undo
        if not snap:
            return  # no-op: nothing to undo, no crash
        for mid, prev_read, prev_date_read in snap:
            m = _find_message(self.game, mid)
            if m is None:
                continue
            try:
                m.is_read = bool(prev_read)
                try:
                    m.date_read = prev_date_read
                except Exception:
                    pass
            except Exception:
                continue
        inbox = _inbox_of(self.game)
        if inbox is not None:
            try:
                msgs = getattr(inbox, "messages", None) or []
                inbox.unread_count = sum(
                    1 for mm in msgs
                    if not bool(getattr(mm, "is_read", False)))
            except Exception:
                pass
        self._mark_all_undo = None
        self._set_undo_enabled(False)
        self.refresh()

    def _toggle_flag(self, mid, flag):
        m = _find_message(self.game, mid)
        if m is None:
            return
        try:
            if flag == "saved":
                m.is_saved = not bool(getattr(m, "is_saved", False))
            elif flag == "important":
                m.is_important = not bool(
                    getattr(m, "is_important", False))
        except Exception:
            pass
        self._reload_list()
        if str(self._open_id) == str(mid):
            self._paint_reader(m)

    # -- reader ---------------------------------------------------------

    def _on_row_clicked(self, item):
        mid = item.data(Qt.UserRole)
        if not mid:
            return
        if str(mid).startswith("blocker:"):
            bid = str(mid)[len("blocker:"):]
            for b in _external_blockers(self.game):
                if str(b.get("id") or "") == bid:
                    screen, _label = _blocker_destination(b)
                    self.main_window.show_screen(screen or "hub")
                    return
            return
        m = _find_message(self.game, mid)
        if m is not None:
            self._open_message(m)

    def _open_message(self, m):
        self._open_id = _msg_id(m)
        self._paint_reader(m)
        self._reader.setVisible(True)

    def _close_reader(self):
        self._open_id = None
        self._reader.setVisible(False)

    def _paint_reader(self, m):
        sender = str(getattr(m, "sender", "") or "(no sender)")
        subject = str(getattr(m, "subject", "") or "(no subject)")
        category = str(getattr(m, "category", "General") or "General")
        try:
            _sent = getattr(m, "game_date_sent", None) or m.date_sent
            date_s = _sent.strftime("%b %d, %Y")
        except Exception:
            date_s = _date_label(m, _today(self.game))
        # Item 7: deadline banner, hyperlinked names everywhere feasible.
        links = []
        try:
            import workflow_inbox as _wi
            tier, _dl, _days = _wi.classify(m, _today(self.game))
            dl_label = _wi.deadline_label(m, _today(self.game))
            if self._name_index is None:
                self._name_index = _wi.build_name_index(self.game)
            links = _wi.message_links(m, self._name_index)
        except Exception:
            tier, dl_label = "fyi", ""
        if dl_label:
            self._r_deadline.setText(_esc(dl_label))
            style_text(self._r_deadline,
                       "danger" if tier == "blocker" else "warn2",
                       14, "bold")
            self._r_deadline.setVisible(True)
        else:
            self._r_deadline.setText("FYI — this mail never stops Continue.")
            style_text(self._r_deadline, "muted", 12)
            self._r_deadline.setVisible(True)
        try:
            import workflow_inbox as _wi
            from_html = _wi.linkify_html(sender, links)
            subj_html = _wi.linkify_html(subject, links)
        except Exception:
            from_html, subj_html = _esc(sender), _esc(subject)
        self._r_meta.setText(
            f"<b>From:</b> {from_html}<br>"
            f"<b>Date:</b> {_esc(date_s)}<br>"
            f"<b>Subject:</b> {subj_html}<br>"
            f"<b>Category:</b> {_esc(category)}")
        if links:
            chips = []
            for kind, label, target in links:
                if kind == "player":
                    pid = getattr(target, "id", None)
                    href = f"player:{pid if pid is not None else label}"
                else:
                    href = f"team:{label}"
                chips.append(
                    f'<a href="{_esc(href)}" '
                    f'style="color:#6db3f2;text-decoration:none;">'
                    f'{_esc(label)}</a>')
            self._r_links.setText("Linked: " + " · ".join(chips))
            self._r_links.setVisible(True)
        else:
            self._r_links.setText("")
            self._r_links.setVisible(False)
        content = str(getattr(m, "content", "") or "") or _snippet(m, 2000) \
            or "(no content)"
        try:
            import workflow_inbox as _wi
            self._r_body.setHtml(_wi.linkify_html(content, links))
        except Exception:
            self._r_body.setPlainText(content)

        saved = bool(getattr(m, "is_saved", False))
        important = bool(getattr(m, "is_important", False))
        self._r_save.setText("Unsave" if saved else "Save")
        self._r_important.setText(
            "Unmark important" if important else "Mark important")
        self._r_read.setText(
            "Mark as unread" if bool(getattr(m, "is_read", False))
            else "Mark as read")

        _clear_layout(self._r_actions_layout)
        self._build_special(self._r_actions_layout, m)
        self._build_actions(self._r_actions_layout, m)

    def _current_message(self):
        if self._open_id is None:
            return None
        return _find_message(self.game, self._open_id)

    def _on_toggle_save(self):
        m = self._current_message()
        if m is not None:
            self._toggle_flag(_msg_id(m), "saved")

    def _on_toggle_important(self):
        m = self._current_message()
        if m is not None:
            self._toggle_flag(_msg_id(m), "important")

    def _on_toggle_read(self):
        m = self._current_message()
        if m is None:
            return
        try:
            inbox = _inbox_of(self.game)
            if bool(getattr(m, "is_read", False)):
                m.is_read = False
                try:
                    m.date_read = None
                except Exception:
                    pass
            elif inbox is not None:
                inbox.mark_message_read(_msg_id(m))
        except Exception:
            pass
        self._paint_reader(m)
        self._reload_list()

    def _on_delete(self):
        m = self._current_message()
        if m is None:
            return
        try:
            inbox = _inbox_of(self.game)
            if inbox is not None:
                inbox.delete_message(_msg_id(m))
        except Exception:
            pass
        self._close_reader()
        self.refresh()

    # -- story view -------------------------------------------------------

    def _show_story(self):
        self._pages.setCurrentIndex(1)
        self._count_lbl.setText("Season story")
        _clear_layout(self._story_layout)

        developing = _story_developing(self.game)
        h = QLabel("DEVELOPING STORYLINES")
        h.setObjectName("section-header")
        self._story_layout.addWidget(h)
        if developing:
            for s in developing:
                card = QGroupBox()
                cl = QVBoxLayout(card)
                title = QLabel(f"{s.get('icon', '📰')}  {s.get('title', '')}")
                style_text(title, None, 14, "bold")
                title.setWordWrap(True)
                cl.addWidget(title)
                desc = QLabel(s.get("desc", ""))
                style_text(desc, "muted", 12)
                desc.setWordWrap(True)
                cl.addWidget(desc)
                self._story_layout.addWidget(card)
        else:
            empty = QLabel("No storylines yet — check back as the season "
                           "develops.")
            style_text(empty, "muted2", 13)
            self._story_layout.addWidget(empty)

        h2 = QLabel("STORY FEED")
        h2.setObjectName("section-header")
        self._story_layout.addWidget(h2)
        feed = _story_feed(self.game)
        if feed:
            for m in feed:
                row = QPushButton()
                row.setFlat(True)
                style_text(row, None, None, None, extra="text-align: left; padding: 6px;")
                sender = str(getattr(m, "sender", "") or "")
                subject = str(getattr(m, "subject", "") or "")
                snip = _snippet(m, 90)
                bold = "font-weight: bold;" \
                    if not bool(getattr(m, "is_read", False)) else ""
                row.setText(
                    f'<div style="{bold}">{sender} — {subject}'
                    f' <span style="color:{TOKENS["muted2"]}">— {snip}</span></div>'
                    f'<div style="color:{TOKENS["muted2"]}; font-size:11px">'
                    f'{_date_label(m)}</div>')
                mid = _msg_id(m)
                row.clicked.connect(
                    lambda _c, i=mid: self._open_story_message(i))
                self._story_layout.addWidget(row)
        else:
            empty = QLabel("No media or league messages yet.")
            style_text(empty, "muted2", 13)
            self._story_layout.addWidget(empty)
        self._story_layout.addStretch()

    def _open_story_message(self, mid):
        m = _find_message(self.game, mid)
        if m is None:
            return
        self._pages.setCurrentIndex(0)
        self._open_message(m)

    # -- reader action buttons --------------------------------------------

    def _build_special(self, layout, m):
        sa = _special_action(self.game, m)
        if sa == "draft_recap":
            btn = QPushButton("▶  VIEW DRAFT RECAP")
            btn.setObjectName("primary-btn")
            btn.setMinimumHeight(44)
            btn.clicked.connect(lambda: self.navigate_to("draft_recap"))
            layout.addWidget(btn)
        elif sa == "fantasy_draft":
            btn = QPushButton("▶  START FANTASY DRAFT")
            btn.setObjectName("primary-btn")
            btn.setMinimumHeight(44)
            btn.clicked.connect(lambda: self.navigate_to("fantasy_draft"))
            layout.addWidget(btn)
        elif sa == "lottery_reveal":
            btn = QPushButton("▶  WATCH THE REVEAL")
            btn.setObjectName("primary-btn")
            btn.setMinimumHeight(44)
            btn.clicked.connect(lambda: self.navigate_to("lottery"))
            layout.addWidget(btn)

    def _ia_btn(self, layout, label, callback, primary=False):
        btn = QPushButton(label)
        if primary:
            btn.setObjectName("primary-btn")
        btn.clicked.connect(callback)
        layout.addWidget(btn)
        return btn

    def _ia_section(self, layout, title):
        head = QLabel(title.upper())
        style_text(head, "muted", 12, "bold", extra="letter-spacing: 1px;")
        layout.addWidget(head)
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(8, 4, 8, 4)
        bl.setSpacing(6)
        layout.addWidget(box)
        return bl

    def _ia_note(self, layout, text):
        lab = QLabel(text)
        lab.setWordWrap(True)
        style_text(lab, "muted", 12, None, italic=True)
        layout.addWidget(lab)

    def _ia_line(self, layout, text):
        lab = QLabel(text)
        lab.setWordWrap(True)
        style_text(lab, None, 13)
        layout.addWidget(lab)

    def _build_actions(self, layout, m):
        at = safe_call(lambda: getattr(m, "action_type", None),
                         context="inbox/action_type")
        if not at:
            return
        done = bool(safe_call(lambda: getattr(m, "action_done", False), False,
                              context="inbox/action_done"))
        d = (safe_call(lambda: getattr(m, "action_data", None) or {}, {},
                       context="inbox/action_data")
             or {})
        builder = {
            "trade_offer": self._actions_trade,
            "trade_counter": self._actions_trade,
            "contract_counter": self._actions_contract,
            "game_day": self._actions_gameday,
            "postmatch_presser": self._actions_postmatch,
            "rfa_qualifying": self._actions_rfa,
            "buyout_window": self._actions_buyout,
            "staff_renewal": self._actions_staff,
            "media_fine_response": self._actions_fine,
            "offer_sheet_match": self._actions_offer_match,
            "offer_sheet_trade_alt": self._actions_offer_trade,
            "arbitration_walkaway": self._actions_arbitration,
        }.get(at)
        if builder is not None:
            try:
                builder(layout, m, d, done)
            except Exception:
                pass

    def _after_action(self):
        """Re-render the reader in place after an action ran."""
        mid = self._open_id
        m = _find_message(self.game, mid) if mid else None
        if m is not None:
            self._paint_reader(m)
        self._reload_list()

    # -- trade ------------------------------------------------------------

    def _actions_trade(self, layout, m, d, done):
        at = safe_call(lambda: getattr(m, "action_type", ""),
                       context="inbox/trade_action_type")
        if done:
            self._ia_note(layout, "This negotiation is no longer on the "
                                  "table.")
            return
        neg_id = d.get("negotiation_id")
        accept_label = "Accept Counter" if at == "trade_counter" \
            else "Accept Trade"
        decline_label = "Walk Away" if at == "trade_counter" else "Decline"

        def _accept():
            try:
                import trade_negotiation as tn
                if neg_id:
                    tn.accept_negotiation(self.game, neg_id)
                m.action_done = True
            except Exception:
                pass
            self._after_action()

        def _decline():
            try:
                import trade_negotiation as tn
                if neg_id:
                    tn.decline_negotiation(self.game, neg_id)
                m.action_done = True
            except Exception:
                pass
            self._after_action()

        row = QHBoxLayout()
        row.setSpacing(8)
        acc = QPushButton(accept_label)
        acc.setObjectName("primary-btn")
        acc.clicked.connect(_accept)
        row.addWidget(acc)
        dec = QPushButton(decline_label)
        dec.clicked.connect(_decline)
        row.addWidget(dec)
        review = QPushButton("Review && Adjust")
        review.clicked.connect(lambda: self.navigate_to("trades"))
        row.addWidget(review)
        layout.addLayout(row)

    # -- contract counter ---------------------------------------------------

    def _actions_contract(self, layout, m, d, done):
        if done:
            self._ia_note(layout, "This negotiation is closed.")
            return

        def _accept():
            try:
                fn = getattr(self.game, "accept_contract_counter", None)
                if callable(fn):
                    fn(m)
                m.action_done = True
            except Exception:
                pass
            self._after_action()

        def _walkaway():
            try:
                m.action_done = True
            except Exception:
                pass
            self._after_action()

        row = QHBoxLayout()
        row.setSpacing(8)
        acc = QPushButton("Accept")
        acc.setObjectName("primary-btn")
        acc.clicked.connect(_accept)
        row.addWidget(acc)
        new = QPushButton("Make New Offer")
        new.clicked.connect(lambda: self.navigate_to("contracts"))
        row.addWidget(new)
        walk = QPushButton("Walk Away")
        walk.clicked.connect(_walkaway)
        row.addWidget(walk)
        layout.addLayout(row)

    # -- game day -----------------------------------------------------------

    def _gameday_is_playable(self, d, done):
        """Check if the gameday actions are still available."""
        team = _user_team(self.game)
        today = _today_iso(self.game)
        stale = bool(d.get("game_date") and today
                     and d.get("game_date") != today)
        return not (stale or done)

    def _gameday_presser(self, layout, m, d):
        """Render the pre-match presser section."""
        sec = self._ia_section(layout, "Pre-match presser")
        questions = d.get("presser") or []
        answered = d.get("presser_answered") or []
        reactions = d.get("presser_reactions") or {}
        all_answered = (len(questions) > 0
                        and len(answered) >= len(questions)
                        and all(answered))
        if not all_answered and questions:
            self._ia_btn(sec, "🤖 Auto-answer all (1 click)",
                         lambda: self._presser_auto(m))
            self._ia_btn(sec, "⏩ Skip presser", lambda: self._presser_skip(m))
        if d.get("presser_skipped"):
            self._ia_note(sec, "✓ Skipped — no comment for the press today.")
        else:
            for qi, q in enumerate(questions):
                is_a = qi < len(answered) and bool(answered[qi])
                self._ia_line(sec, f"Q{qi + 1}: {q.get('question', '')}")
                self._ia_note(sec, f"— {q.get('journalist', '')}")
                if is_a:
                    self._ia_note(sec, "✓ Answered")
                    react = reactions.get(str(qi), reactions.get(qi))
                    if react:
                        self._ia_note(sec, f"“{react}”")
                else:
                    qrow = QHBoxLayout()
                    qrow.setSpacing(6)
                    for ai, a in enumerate(q.get("answers") or []):
                        b = QPushButton(str(a.get("label", "")))
                        b.clicked.connect(
                            lambda _c, qq=qi, aa=ai, mm=m:
                            self._presser_answer(mm, qq, aa))
                        qrow.addWidget(b)
                    qrow.addStretch()
                    sec.addLayout(qrow)

    def _gameday_team_talk(self, layout, m, d):
        """Render the dressing room team talk section."""
        sec = self._ia_section(layout, "Dressing room: team talk")
        talks = d.get("talk_options") or []
        if d.get("talk_chosen") is not None:
            opt = talks[d["talk_chosen"]] if 0 <= int(
                d["talk_chosen"]) < len(talks) else {}
            self._ia_note(sec, f"✓ “{opt.get('label', '')}”")
            if d.get("talk_reaction"):
                self._ia_note(sec, f"“{d['talk_reaction']}”")
        else:
            self._ia_note(sec, "Rally the room before puck drop:")
            for oi, opt in enumerate(talks):
                fit = {"good": " ✓ looks ideal",
                       "risky": " ⚠ risky"}.get(opt.get("fit"), "")
                btn = QPushButton(f"{opt.get('label', '')}{fit}")
                btn.clicked.connect(
                    lambda _c, o=oi, mm=m: self._team_talk(mm, o))
                sec.addWidget(btn)
                note = QLabel(f"“{opt.get('text', '')}”")
                note.setWordWrap(True)
                style_text(note, "muted", 12)
                sec.addWidget(note)

    def _gameday_instruction(self, layout, m, d):
        """Render the coach's instruction section."""
        sec = self._ia_section(layout, "Coach's instruction")
        instrs = d.get("instruction_options") or []
        if d.get("instruction_chosen") is not None:
            chosen = next((o for o in instrs
                           if o.get("id") == d["instruction_chosen"]), {})
            self._ia_note(
                sec, f"✓ “{chosen.get('label', d['instruction_chosen'])}”")
        else:
            self._ia_note(sec, "The bench's marching orders for tonight:")
            for o in instrs:
                btn = QPushButton(str(o.get("label", "")))
                btn.clicked.connect(
                    lambda _c, oid=o.get("id"), mm=m:
                    self._instruction(mm, oid))
                sec.addWidget(btn)
                note = QLabel(f"“{o.get('text', '')}”")
                note.setWordWrap(True)
                style_text(note, "muted", 12)
                sec.addWidget(note)

    def _gameday_play_options(self, layout, m):
        """Render the watch/quick-sim play options."""
        team = _user_team(self.game)
        preseason = _gameday_is_preseason(self.game, team, _today(self.game))
        sec = self._ia_section(layout, "How to play tonight")
        qrow = QHBoxLayout()
        qrow.setSpacing(8)
        watch_btn = QPushButton("▶ Watch Live")
        watch_btn.setObjectName("primary-btn")
        watch_btn.clicked.connect(lambda: self._gameday_resolve(m, True))
        if preseason:
            watch_btn.setEnabled(False)
            watch_btn.setToolTip("Preseason exhibitions aren't watchable")
        qrow.addWidget(watch_btn)
        quick_btn = QPushButton("⚡ Quick Sim")
        quick_btn.clicked.connect(lambda: self._gameday_resolve(m, False))
        qrow.addWidget(quick_btn)
        qrow.addStretch()
        sec.addLayout(qrow)
        if preseason:
            self._ia_note(sec, "Preseason exhibitions aren't watchable — "
                               "they're quick-simmed and no stats are "
                               "recorded.")

    def _actions_gameday(self, layout, m, d, done):
        self._ia_line(layout,
                      f"Game Day: {d.get('away', '')} @ {d.get('home', '')}")
        if not self._gameday_is_playable(d, done):
            self._ia_note(layout, "This game has already been played — "
                                  "these options are no longer available.")
            return
        self._gameday_presser(layout, m, d)
        self._gameday_team_talk(layout, m, d)
        self._gameday_instruction(layout, m, d)
        self._gameday_play_options(layout, m)

    def _presser_answer(self, m, q, a):
        try:
            self.game._answer_bundle_presser(m, int(q), int(a))
        except Exception as e:
            print(f"[inbox] presser answer failed: {e}")
        self._after_action()

    def _presser_auto(self, m):
        try:
            self.game._auto_bundle_presser(m)
        except Exception as e:
            print(f"[inbox] presser auto failed: {e}")
        self._after_action()

    def _presser_skip(self, m):
        try:
            self.game._skip_bundle_presser(m)
        except Exception:
            pass
        self._after_action()

    def _team_talk(self, m, option):
        try:
            self.game._answer_bundle_team_talk(m, int(option))
        except Exception:
            pass
        self._after_action()

    def _instruction(self, m, option_id):
        try:
            self.game._answer_bundle_instruction(m, option_id)
        except Exception:
            pass
        self._after_action()

    def _resolve_gameday_bundle(self, m, watch):
        """Native port of bridge._resolve_gameday_bundle (desktop
        HockeyManagerGUI._resolve_game_day parity): mark the bundle done,
        record the GM's choices in app._game_day_resolution for the day
        advance, and let the day advance consume them."""
        app = self.game
        try:
            data = getattr(m, "action_data", None) or {}
            try:
                talk_boost = float(data.get("talk_boost", 1.0) or 1.0)
            except Exception:
                talk_boost = 1.0
            instruction = data.get("instruction_chosen")
            try:
                m.action_done = True
            except Exception:
                pass
            today = (safe_call(lambda: app.game_manager.current_date,
                                 context="inbox/gameday_today")
                     or safe_call(lambda: getattr(app, "current_date", None),
                                  context="inbox/gameday_today"))
            try:
                app._game_day_resolution = {
                    "watch": bool(watch), "talk_boost": talk_boost,
                    "instruction": instruction, "date": today,
                    "web": True,
                }
            except Exception:
                pass
            try:
                app._continue_after_bundle = True
            except Exception:
                pass
        except Exception:
            pass

    def _gameday_resolve(self, m, watch):
        self._resolve_gameday_bundle(m, watch)
        if watch:
            self.navigate_to("watch")
            return
        try:
            app = self.game
            fn = (getattr(app, "advance_day", None)
                  or getattr(app, "_on_continue_pressed", None)
                  or getattr(app, "_on_continue", None))
            if callable(fn):
                fn()
        except Exception:
            pass
        self._close_reader()
        self.refresh()
        try:
            self.navigate_to("hub")
        except Exception:
            pass

    # -- post-match presser -------------------------------------------------

    def _actions_postmatch(self, layout, m, d, done):
        self._ia_line(layout, "Post-match presser")
        questions = d.get("questions") or []
        answered = d.get("answered") or []
        reactions = d.get("reactions") or {}
        if questions and not done and not (answered and all(answered)):
            self._ia_btn(layout, "🤖 Auto-answer all (1 click)",
                         lambda: self._postmatch_auto(m))
        for qi, q in enumerate(questions):
            is_a = qi < len(answered) and bool(answered[qi])
            self._ia_line(layout, f"Q{qi + 1}: {q.get('question', '')}")
            self._ia_note(layout, f"— {q.get('journalist', '')}")
            if is_a:
                self._ia_note(layout, "✓ Answered")
                react = reactions.get(str(qi), reactions.get(qi))
                if react:
                    self._ia_note(layout, f"“{react}”")
            elif not done:
                qrow = QHBoxLayout()
                qrow.setSpacing(6)
                for ai, a in enumerate(q.get("answers") or []):
                    b = QPushButton(str(a.get("label", "")))
                    b.clicked.connect(
                        lambda _c, qq=qi, aa=ai, mm=m:
                        self._postmatch_answer(mm, qq, aa))
                    qrow.addWidget(b)
                qrow.addStretch()
                layout.addLayout(qrow)
        if done or (answered and all(answered)):
            self._ia_note(layout, "Presser complete — the story is filed.")

    def _postmatch_auto(self, m):
        try:
            self.game._auto_postmatch_presser(m)
        except Exception as e:
            print(f"[inbox] postmatch auto failed: {e}")
        self._after_action()

    def _postmatch_answer(self, m, q, a):
        try:
            self.game._answer_postmatch_presser(m, int(q), int(a))
        except Exception as e:
            print(f"[inbox] postmatch answer failed: {e}")
        self._after_action()

    # -- RFA qualifying -----------------------------------------------------

    def _actions_rfa(self, layout, m, d, done):
        self._ia_line(layout, "Qualifying offers")
        decided = d.get("decided") or {}
        rem = [c for c in (d.get("cards") or [])
               if str(c.get("player_id")) not in decided]
        if done or not rem:
            self._ia_note(layout, "All qualifying decisions are in.")
            return
        for c in rem:
            sec = self._ia_section(layout, str(
                c.get("name", "Unknown")).upper())
            self._ia_line(
                sec, f"Qualifying offer: {_fmt_money(c.get('qo_amount'))} "
                     f"(was {_fmt_money(c.get('prior_salary'))})")
            pid = c.get("player_id")
            qrow = QHBoxLayout()
            qrow.setSpacing(8)
            ext = QPushButton(f"Extend QO {_fmt_money(c.get('qo_amount'))}")
            ext.setObjectName("primary-btn")
            ext.clicked.connect(
                lambda _c, p=pid, mm=m: self._rfa_decide(mm, p, True))
            qrow.addWidget(ext)
            no = QPushButton("Don't qualify (walks as UFA)")
            no.clicked.connect(
                lambda _c, p=pid, mm=m: self._rfa_decide(mm, p, False))
            qrow.addWidget(no)
            qrow.addStretch()
            sec.addLayout(qrow)
        self._ia_note(layout, "Qualifying keeps his rights; declining makes "
                              "him a UFA.")

    def _rfa_decide(self, m, player_id, qualify):
        try:
            self.game.apply_rfa_qualifying_decision(
                m, player_id, bool(qualify))
        except Exception:
            pass
        self._after_action()

    # -- buyout window ------------------------------------------------------

    def _actions_buyout(self, layout, m, d, done):
        self._ia_line(layout, "Buyout window — June 15-30")
        decided = d.get("decided") or {}
        rem = [c for c in (d.get("cards") or [])
               if str(c.get("player_id")) not in decided]
        if done or not rem:
            self._ia_note(layout, "The window has closed.")
            return
        for c in rem:
            flag = "  ⚠️ Dead weight" if c.get("dead_weight") else ""
            sec = self._ia_section(
                layout, str(c.get("name", "Unknown")).upper() + flag)
            self._ia_line(
                sec, f"Age {c.get('age')} · {c.get('overall')} ovr · "
                     f"{_fmt_money(c.get('cap_hit'))}/yr × "
                     f"{c.get('years_left')} left")
            self._ia_line(
                sec, f"Buyout: {_fmt_money(c.get('buyout_cost'))} total → "
                     f"{_fmt_money(c.get('annual_dead'))}/yr dead cap × "
                     f"{c.get('dead_years')} yrs. "
                     f"Saves {_fmt_money(c.get('savings_y1'))} this season.")
            pid = c.get("player_id")
            last = str(c.get("name", "") or "").split(" ")[-1]
            brow = QHBoxLayout()
            brow.setSpacing(8)
            buy = QPushButton(f"Buy out ({last})")
            buy.setObjectName("primary-btn")
            buy.clicked.connect(
                lambda _c, p=pid, mm=m: self._buyout_decide(mm, p, True))
            brow.addWidget(buy)
            keep = QPushButton("Keep him")
            keep.clicked.connect(
                lambda _c, p=pid, mm=m: self._buyout_decide(mm, p, False))
            brow.addWidget(keep)
            brow.addStretch()
            sec.addLayout(brow)
        self._ia_note(layout, "Buyouts clear cap now but leave dead money "
                              "for years. Undecided players stay put.")

    def _buyout_decide(self, m, player_id, buyout):
        try:
            self.game.apply_buyout_decision(m, player_id, bool(buyout))
        except Exception:
            pass
        self._after_action()

    # -- staff renewal ------------------------------------------------------

    def _actions_staff(self, layout, m, d, done):
        self._ia_line(layout, "Staff contract renewals")
        decided = d.get("decided") or {}
        rem = [o for o in (d.get("offers") or [])
               if str(o.get("staff_id")) not in decided]
        if done or not rem:
            self._ia_note(layout, "All renewal decisions are in.")
            return
        for o in rem:
            sec = self._ia_section(
                layout,
                f"{o.get('name', 'Unknown')} — "
                f"{str(o.get('role', 'staffer')).upper()}")
            self._ia_line(
                sec, f"Age {o.get('age')} · career standing "
                     f"{o.get('reputation')}/100 · "
                     f"{o.get('years_with_team') or 0} yrs with the club · "
                     f"{_fmt_money(o.get('salary'))}/yr")
            self._ia_note(
                sec, "His deal expired. Re-sign him now on a fresh deal "
                     "(same role, same salary) or let him walk to the "
                     "free-agent pool.")
            sid = o.get("staff_id")
            for yrs, label, primary in (
                    (1, "Re-sign × 1 yr", False),
                    (2, "Re-sign × 2 yrs (recommended)", True),
                    (3, "Re-sign × 3 yrs", False),
                    (None, "Let him walk", False)):
                btn = QPushButton(label)
                if primary:
                    btn.setObjectName("primary-btn")
                btn.clicked.connect(
                    lambda _c, s=sid, y=yrs, mm=m:
                    self._staff_renew(mm, s, y))
                sec.addWidget(btn)
        self._ia_note(layout, "Undecided staff walk to the pool when the new "
                              "season starts.")

    def _staff_renew(self, m, staff_id, years):
        try:
            self.game.apply_staff_renewal_decision(m, staff_id, years)
        except Exception:
            pass
        self._after_action()

    # -- media fine ----------------------------------------------------------

    def _actions_fine(self, layout, m, d, done):
        self._ia_line(layout, "League fine")
        amount = d.get("fine_amount", 0)
        self._ia_line(layout,
                      f"{d.get('fine_name', '')} ({d.get('fine_team', '')})")
        self._ia_line(layout,
                      f"{_fmt_money(amount)} — {d.get('fine_reason', '')}")
        if done or d.get("responded"):
            self._ia_note(layout, str(
                d.get("outcome") or "This fine has been answered."))
            return
        if d.get("fine_team") != _user_team_name(self.game):
            self._ia_note(layout, "Not your club's fine — nothing for you to "
                                  "answer for.")
            return
        sec = self._ia_section(layout, "Your response")
        self._ia_note(sec, "The league office awaits your answer. An appeal "
                           "works about one time in four — and the head "
                           "office remembers who complains.")
        frow = QHBoxLayout()
        frow.setSpacing(8)
        appeal = QPushButton("Appeal the fine")
        appeal.clicked.connect(
            lambda: self._fine_respond(m, "appeal"))
        frow.addWidget(appeal)
        accept = QPushButton("Accept and move on")
        accept.setObjectName("primary-btn")
        accept.clicked.connect(lambda: self._fine_respond(m, "accept"))
        frow.addWidget(accept)
        frow.addStretch()
        sec.addLayout(frow)

    def _fine_respond(self, m, choice):
        try:
            import media_engine
            outcome = media_engine.resolve_fine_appeal(
                self.game, getattr(m, "action_data", None) or {},
                choice or "accept")
            try:
                data = getattr(m, "action_data", None) or {}
                data["outcome"] = outcome
                m.action_data = data
                m.action_done = True
            except Exception:
                pass
        except Exception:
            pass
        self._after_action()

    # -- offer sheet ---------------------------------------------------------

    def _actions_offer_match(self, layout, m, d, done):
        self._ia_line(layout, "Offer sheet")
        if done:
            self._ia_note(layout, "Decision made.")
            return
        self._ia_line(layout,
                      f"{_fmt_money(d.get('aav'))}/yr × {d.get('years') or 1}y.")
        self._ia_line(layout, f"Decline and take: {d.get('compensation', '')}")
        self._ia_note(layout, "Matching keeps him at these terms — he can't "
                              "be traded for a year without his consent.")
        mrow = QHBoxLayout()
        mrow.setSpacing(8)
        match = QPushButton("Match the offer sheet")
        match.setObjectName("primary-btn")
        match.clicked.connect(lambda: self._offer_match(m, True))
        mrow.addWidget(match)
        decline = QPushButton("Decline, take the picks")
        decline.clicked.connect(lambda: self._offer_match(m, False))
        mrow.addWidget(decline)
        mrow.addStretch()
        layout.addLayout(mrow)

    def _offer_match(self, m, match):
        try:
            self.game.apply_offer_sheet_match_decision(m, bool(match))
        except Exception:
            pass
        self._after_action()

    def _actions_offer_trade(self, layout, m, d, done):
        self._ia_line(layout, "Trade alternative")
        if done:
            self._ia_note(layout, "Decision made.")
            return
        pkg = d.get("package_player_ids") or []
        self._ia_line(layout,
                      f"{_fmt_money(d.get('aav'))}/yr × {d.get('years') or 1}y.")
        self._ia_line(
            layout, f"Trade offer: {len(pkg)} player(s) "
                    f"(~{_fmt_money(d.get('package_value'))} trade value) "
                    f"instead of: {d.get('compensation', '')}")
        self._ia_note(layout, "Accepting trades his rights for the package — "
                              "the picks stay with the offering club. "
                              "Declining takes the pick compensation, exactly "
                              "as the original decline.")
        trow = QHBoxLayout()
        trow.setSpacing(8)
        acc = QPushButton("Accept the trade")
        acc.setObjectName("primary-btn")
        acc.clicked.connect(lambda: self._offer_trade(m, True))
        trow.addWidget(acc)
        dec = QPushButton("Decline, take the picks")
        dec.clicked.connect(lambda: self._offer_trade(m, False))
        trow.addWidget(dec)
        trow.addStretch()
        layout.addLayout(trow)

    def _offer_trade(self, m, accept):
        try:
            self.game.apply_offer_sheet_trade_alt_decision(m, bool(accept))
        except Exception:
            pass
        self._after_action()

    # -- arbitration ----------------------------------------------------------

    def _actions_arbitration(self, layout, m, d, done):
        self._ia_line(layout, "Arbitration walk-away window")
        if done:
            self._ia_note(layout, "Decision made.")
            return
        self._ia_line(layout, f"Award: {_fmt_money(d.get('award_aav'))}/yr × "
                              f"{d.get('term_years') or 1}y.")
        self._ia_note(layout, "Walk away within 48 hours and he becomes a "
                              "UFA. Otherwise the award is binding.")
        arow = QHBoxLayout()
        arow.setSpacing(8)
        acc = QPushButton("Accept the award")
        acc.setObjectName("primary-btn")
        acc.clicked.connect(lambda: self._arbitration(m, False))
        arow.addWidget(acc)
        walk = QPushButton("Walk away (becomes UFA)")
        walk.clicked.connect(lambda: self._arbitration(m, True))
        arow.addWidget(walk)
        arow.addStretch()
        layout.addLayout(arow)

    def _arbitration(self, m, walk_away):
        try:
            self.game.apply_arbitration_walkaway_decision(m, bool(walk_away))
        except Exception:
            pass
        self._after_action()
