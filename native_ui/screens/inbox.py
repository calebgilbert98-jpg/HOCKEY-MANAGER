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

import time as _time

from native_ui.safe import safe_call
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QListWidget, QListWidgetItem, QSplitter, QScrollArea, QFrame,
    QGroupBox, QTextEdit, QTextBrowser, QStackedWidget, QMessageBox,
    QSizePolicy, QComboBox, QMenu, QInputDialog, QApplication,
)
from PySide6.QtCore import Qt, QTimer, QSettings, QEvent
from PySide6.QtGui import QKeySequence, QShortcut

from .base import BaseScreen, clear_layout, designed_empty_state
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text

import logging

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------

def _fmt_money(v):
    try:
        v = int(v or 0)
        return f"-${-v:,}" if v < 0 else f"${v:,}"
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
        _log.debug("suppressed exception", exc_info=True)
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


def _tier_totals(game, external=None):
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
    ext = len(_external_blockers(game) if external is None else external)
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
    ("All", "all"), ("Unread", "unread"), ("Important", "important"),
    ("Urgent", "urgent"), ("Saved", "saved"), ("Archived", "archived"),
    ("Story", "story"),
    ("Trade", "Trade"), ("Scouting", "Scouting"),
    ("Contracts", "Contracts"), ("Injuries", "Injuries"),
    ("Media", "Media"), ("League", "League"),
]

# Email-client folder rail: (section, [(icon, label, filter_key), ...]).
# Labels match _INBOX_FILTERS so counts/text stay one definition.
_FOLDER_SECTIONS = [
    ("MAIL", [("✉", "Workflow", "workflow"),
              ("⛔", "Blockers", "blocker"),
              ("⏳", "Decisions", "decision"),
              ("●", "Unread", "unread"),
              ("!", "Important", "important"),
              ("🔥", "Urgent", "urgent"),
              ("📰", "FYI", "fyi")]),
    ("LIBRARY", [("🗂", "All", "all"), ("★", "Saved", "saved"),
                 ("🗄", "Archived", "archived"),
                 ("📖", "Story", "story")]),
    ("CATEGORIES", [("🔄", "Trade", "Trade"),
                    ("🔭", "Scouting", "Scouting"),
                    ("📝", "Contracts", "Contracts"),
                    ("🩹", "Injuries", "Injuries"),
                    ("🎙", "Media", "Media"),
                    ("🏒", "League", "League")]),
]

_SENDER_COLORS = {
    "Owner": TOKENS["gold"], "Staff": TOKENS["accent"],
    "Scout": TOKENS["teal"], "Media": TOKENS["violet"],
    "League": TOKENS["orange"], "Agent": TOKENS["pink"],
    "Player": TOKENS["good"], "System": TOKENS["muted2"],
}


def _is_archived(m):
    return bool(getattr(m, "is_archived", False))


def _initials(name):
    parts = [p for p in str(name or "?").replace("—", " ").split()
             if p[:1].isalnum()]
    if not parts:
        return "?"
    if len(parts) == 1:
        return parts[0][:2].upper()
    return (parts[0][:1] + parts[-1][:1]).upper()


def _filter_counts(game, totals=None):
    """Live pill counts, deduped (one decision = one count)."""
    counts = {}
    _msgs = _all_messages(game)
    try:
        import workflow_inbox as _wi
        _msgs = [m for m, _n in _wi.dedupe_messages(_msgs, _today(game))]
    except Exception:
        _log.debug("suppressed exception", exc_info=True)
    _live = 0
    for m in _msgs:
        try:
            if _is_archived(m):
                counts["archived"] = counts.get("archived", 0) + 1
                continue
            _live += 1
            cat = str(getattr(m, "category", "General") or "General")
            counts[cat] = counts.get(cat, 0) + 1
            if not bool(getattr(m, "is_read", True)):
                counts["unread"] = counts.get("unread", 0) + 1
            if bool(getattr(m, "is_important", False)):
                counts["important"] = counts.get("important", 0) + 1
            if bool(getattr(m, "is_urgent", False)):
                counts["urgent"] = counts.get("urgent", 0) + 1
            if bool(getattr(m, "is_saved", False)):
                counts["saved"] = counts.get("saved", 0) + 1
        except Exception:
            continue
    counts.setdefault("archived", 0)
    counts.setdefault("important", 0)
    counts.setdefault("urgent", 0)
    for _cat in ("Trade", "Scouting", "Contracts", "Injuries",
                 "Media", "League"):
        counts.setdefault(_cat, 0)
    counts["story"] = counts.get("Media", 0) + counts.get("League", 0)
    counts.setdefault("saved", 0)
    counts.setdefault("unread", 0)
    counts["all"] = _live
    # Non-mail Continue blockers (captains/coach meeting/...) are
    # pinned task rows in workflow/blocker/decision/all -- count them
    # there too, or the pills contradict the hub's ACTION NEEDED card.
    totals = totals or _tier_totals(game)
    counts["all"] += totals["external"]
    counts["workflow"] = counts["all"]
    counts["blocker"] = totals["blocker"]
    counts["decision"] = totals["decision"]
    counts["fyi"] = totals["fyi"]
    return counts


def _matches_filter(m, fkey, today=None):
    try:
        if fkey == "archived":
            return _is_archived(m)
        if _is_archived(m):
            return False  # archived mail leaves every inbox folder
        if fkey in ("workflow", "all"):
            return True
        if fkey in ("blocker", "decision", "fyi"):
            import workflow_inbox as _wi
            return _wi.matches_view_filter(m, fkey, today)
        if fkey == "unread":
            return not bool(getattr(m, "is_read", True))
        if fkey == "important":
            return bool(getattr(m, "is_important", False))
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
        _log.debug("suppressed exception", exc_info=True)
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
            _log.debug("suppressed exception", exc_info=True)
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
        _log.debug("suppressed exception", exc_info=True)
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
        _log.debug("suppressed exception", exc_info=True)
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
        _log.debug("suppressed exception", exc_info=True)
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
        _log.debug("suppressed exception", exc_info=True)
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
        _log.debug("suppressed exception", exc_info=True)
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
        _log.debug("suppressed exception", exc_info=True)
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
    PAGE = 60       # a row is a widget of its own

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
            _log.debug("suppressed exception", exc_info=True)
        self._search = ""
        self._shown = self.PAGE     # messages with a row; the rest wait
        self._shown_of = None       # the folder and search they belong to
        self._open_id = None
        self._ctx_cache = {}
        self._name_index_fp = None
        self._hovered_link_href = ""
        self._last_link_click = 0.0
        self._last_click_open = ("", 0.0)
        self._pending_row_open = None
        self._reader_ctx = None
        self._reader_msg = None
        self._body_base_html = ""
        self._body_hover_href = ""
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
        # Email-client chrome in game style: command bar, then
        # folders | message list | reading pane.
        bar = QHBoxLayout()
        bar.setSpacing(8)
        title = QLabel("✉  Mail")
        style_text(title, "text_strong", 15, "bold")
        bar.addWidget(title)
        self._unread_lbl = QLabel("")
        style_text(self._unread_lbl, "accent_light", 12, "bold")
        bar.addWidget(self._unread_lbl)
        bar.addStretch()
        self._search_box = QLineEdit()
        self._search_box.setPlaceholderText("Search sender, subject, or body…")
        self._search_box.setClearButtonEnabled(True)
        self._search_box.setMinimumWidth(300)
        self._search_box.textChanged.connect(self._on_search_changed)
        bar.addWidget(self._search_box)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(350)
        self._search_timer.timeout.connect(self._apply_search)
        mark_all = QPushButton("Mark all read")
        mark_all.clicked.connect(self._on_mark_all_read)
        self._mark_all_btn = mark_all
        bar.addWidget(mark_all)
        self._undo_btn = QPushButton("Undo")
        self._undo_btn.setToolTip(
            "Nothing to undo yet — Undo lights up after Mark all read")
        self._undo_btn.setEnabled(False)
        self._undo_btn.clicked.connect(self._on_undo_mark_all_read)
        bar.addWidget(self._undo_btn)
        undo_shortcut = QShortcut(QKeySequence("Ctrl+Z"), self)
        undo_shortcut.setContext(
            Qt.ShortcutContext.WidgetWithChildrenShortcut)
        undo_shortcut.activated.connect(self._on_undo_mark_all_read)
        self._layout.addLayout(bar)

        # Slim status/view strip: workflow truth left, saved views right.
        view_bar = QHBoxLayout()
        view_bar.setSpacing(8)
        self._workflow_summary = QLabel("")
        style_text(self._workflow_summary, "muted", 12)
        view_bar.addWidget(self._workflow_summary)
        self._count_lbl = QLabel("")
        style_text(self._count_lbl, "muted2", 12)
        view_bar.addWidget(self._count_lbl)
        view_bar.addStretch()
        view_lbl = QLabel("View:")
        style_text(view_lbl, "muted", 12)
        view_bar.addWidget(view_lbl)
        self._view_combo = QComboBox()
        self._view_combo.setMinimumWidth(200)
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
        self._layout.addLayout(view_bar)
        self._rebuild_view_combo()

        self._pages = QStackedWidget()
        self._layout.addWidget(self._pages, 1)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        # Folder rail (buttons kept in _pill_buttons: one count source).
        rail_scroll = QScrollArea()
        rail_scroll.setWidgetResizable(True)
        rail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rail_scroll.setFrameShape(QFrame.NoFrame)
        rail = QWidget()
        rail.setStyleSheet(
            f"background: {TOKENS['panel']};"
            f" border-right: 1px solid {TOKENS['border']};")
        self._pill_layout = QVBoxLayout(rail)
        self._pill_layout.setContentsMargins(8, 10, 8, 10)
        self._pill_layout.setSpacing(3)
        rail_scroll.setWidget(rail)
        rail_scroll.setMinimumWidth(196)
        rail_scroll.setMaximumWidth(240)
        self._pill_scroll = rail_scroll
        splitter.addWidget(rail_scroll)

        self._list = QListWidget()
        self._list.setMinimumWidth(380)
        self._list.setFrameShape(QFrame.NoFrame)
        self._list.setStyleSheet(
            f"QListWidget {{ background: {TOKENS['panel_alt']};"
            f" border-right: 1px solid {TOKENS['border']}; outline: 0; }}"
            f"QListWidget::item {{ border-bottom: 1px solid"
            f" {TOKENS['border']}; padding: 0; }}"
            f"QListWidget::item:selected {{ background:"
            f" {TOKENS['selection']}; }}"
            f"QListWidget::item:hover {{ background:"
            f" {TOKENS['surface']}; }}")
        self._list.setViewportMargins(0, 0, 16, 0)
        self._list.itemClicked.connect(self._on_row_clicked)
        self._list.currentRowChanged.connect(self._on_row_current)
        self._list.viewport().installEventFilter(self)
        splitter.addWidget(self._list)

        self._reader = self._build_reader()
        splitter.addWidget(self._reader)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 2)
        splitter.setStretchFactor(2, 3)
        splitter.setSizes([210, 520, 760])
        self._pages.addWidget(splitter)

        self._story_page = QScrollArea()
        self._story_page.setWidgetResizable(True)
        self._story_host = QWidget()
        self._story_layout = QVBoxLayout(self._story_host)
        self._story_layout.setSpacing(10)
        self._story_page.setWidget(self._story_host)
        self._pages.addWidget(self._story_page)

        for seq, fn in (("j", lambda: self._step_row(1)),
                        ("k", lambda: self._step_row(-1))):
            sc = QShortcut(QKeySequence(seq), self._list)
            sc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)

    def _step_row(self, delta):
        row = self._list.currentRow() + delta
        if 0 <= row < self._list.count():
            self._list.setCurrentRow(row)

    def _on_row_current(self, row):
        # Keyboard up/down (and j/k) opens as you move, like real
        # mail.  A mouse press also changes the current row (and
        # grabs focus) -- that path must not open here, or it beats
        # a name-link click inside the row to the punch.
        if row < 0 or not self._list.hasFocus():
            return
        if QApplication.mouseButtons() & Qt.LeftButton:
            return
        item = self._list.item(row)
        if item is not None:
            self._on_row_clicked(item, from_keyboard=True)

    def _avatar(self, sender, sender_type, size=40):
        lab = QLabel(_initials(sender))
        lab.setAlignment(Qt.AlignCenter)
        lab.setFixedSize(size, size)
        color = _SENDER_COLORS.get(str(sender_type or ""), TOKENS["muted2"])
        lab.setStyleSheet(
            f"background: {TOKENS['surface']}; color: {color};"
            f" border: 2px solid {color}; border-radius: {size // 2}px;"
            f" font-size: {max(11, size * 2 // 5)}px; font-weight: bold;")
        return lab

    def _build_reader(self):
        page = QScrollArea()
        page.setWidgetResizable(True)
        page.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        # By name: unscoped, it painted over the main button's colour.
        host.setObjectName("reader")
        host.setStyleSheet(
            f"QWidget#reader {{ background: {TOKENS['bg']}; }}")
        layout = QVBoxLayout(host)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(10)

        # Empty state (no message open): designed card with the
        # next move, not a blank pane (polish lane 3).
        self._r_empty = QWidget()
        ev = QVBoxLayout(self._r_empty)
        ev.setContentsMargins(40, 0, 40, 0)
        ev.addStretch()
        ev.addWidget(designed_empty_state(
            "✉️", "Select a message to read it here.",
            "↑ ↓ or j / k moves through mail · decisions and "
            "blockers are badged in the list. Quiet inbox? "
            "Set your lines or check the schedule while camp "
            "rolls on.",
            actions=(("Set lines ›",
                      lambda: self.navigate_to("lines")),
                     ("View schedule ›",
                      lambda: self.navigate_to("schedule")))))
        ev.addStretch()
        layout.addWidget(self._r_empty, 1)

        self._r_content = QWidget()
        cv = QVBoxLayout(self._r_content)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(10)

        self._r_subject = QLabel("")
        self._r_subject.setWordWrap(True)
        self._wire_link_label(self._r_subject)
        style_text(self._r_subject, "text_strong", 19, "bold")
        cv.addWidget(self._r_subject)

        # Header card: avatar, From/To, date, chips.
        card = QFrame()
        card.setStyleSheet(
            f"background: {TOKENS['panel']};"
            f" border: 1px solid {TOKENS['border']};"
            f" border-left: 3px solid {TOKENS['gold']};"
            " border-radius: 8px;")
        ch = QHBoxLayout(card)
        ch.setContentsMargins(12, 10, 12, 10)
        ch.setSpacing(12)
        self._r_avatar_host = QWidget()
        self._r_avatar_layout = QVBoxLayout(self._r_avatar_host)
        self._r_avatar_layout.setContentsMargins(0, 0, 0, 0)
        ch.addWidget(self._r_avatar_host, 0, Qt.AlignTop)
        meta_box = QVBoxLayout()
        meta_box.setSpacing(2)
        self._r_meta = QLabel("")
        self._r_meta.setWordWrap(True)
        self._wire_link_label(self._r_meta)
        style_text(self._r_meta, "text_soft", 13,
                   extra="background: transparent; border: none;")
        meta_box.addWidget(self._r_meta)
        self._r_links = QLabel("")
        self._r_links.setWordWrap(True)
        self._wire_link_label(self._r_links)
        style_text(self._r_links, None, 12,
                   extra="background: transparent; border: none;")
        meta_box.addWidget(self._r_links)
        ch.addLayout(meta_box, 1)
        self._r_date = QLabel("")
        style_text(self._r_date, "muted2", 12,
                   extra="background: transparent; border: none;")
        self._r_date.setAlignment(Qt.AlignRight | Qt.AlignTop)
        ch.addWidget(self._r_date)
        cv.addWidget(card)

        self._r_deadline = QLabel("")
        self._r_deadline.setWordWrap(True)
        cv.addWidget(self._r_deadline)

        # Message toolbar (archive/save/important/read/delete).
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self._r_archive = QPushButton("Archive")
        self._r_archive.clicked.connect(self._on_toggle_archive)
        btn_row.addWidget(self._r_archive)
        self._r_save = QPushButton("★ Save")
        self._r_save.clicked.connect(self._on_toggle_save)
        btn_row.addWidget(self._r_save)
        self._r_important = QPushButton("Important")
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
        cv.addLayout(btn_row)

        self._r_body = QTextBrowser()
        self._r_body.setOpenExternalLinks(False)
        self._r_body.setOpenLinks(False)
        self._r_body.anchorClicked.connect(
            lambda url: self._on_link_activated(url.toString()))
        self._r_body.highlighted.connect(self._on_body_highlighted)
        self._r_body.setFrameShape(QFrame.NoFrame)
        self._r_body.setStyleSheet(
            f"background: {TOKENS['panel_alt']};"
            f" border: 1px solid {TOKENS['border']};"
            " border-radius: 8px; padding: 6px;")
        self._r_body.setMinimumHeight(220)
        cv.addWidget(self._r_body, 1)

        self._r_actions = QWidget()
        self._r_actions_layout = QVBoxLayout(self._r_actions)
        self._r_actions_layout.setContentsMargins(0, 0, 0, 0)
        self._r_actions_layout.setSpacing(8)
        cv.addWidget(self._r_actions)
        layout.addWidget(self._r_content, 1)
        self._r_content.setVisible(False)

        page.setWidget(host)
        return page

    def _apply_scale_heights(self):
        from .base import scaled
        if getattr(self, "_pill_scroll", None) is not None:
            self._pill_scroll.setMinimumWidth(scaled(196))
            self._pill_scroll.setMaximumWidth(scaled(240))

    def refresh(self):
        totals = external = None    # worked out once, for every part below
        try:
            external = _external_blockers(self.game)
            self._ensure_name_index(recheck=True)
            # Same totals as the pills (_tier_totals): decision count
            # includes blockers, exactly like the Decisions view, or
            # pill and summary contradict each other on screen.
            tc = totals = _tier_totals(self.game, external)
            self._workflow_summary.setText(
                f"⛔ {tc['blocker']} blocker(s) stop Continue · "
                f"⏳ {tc['decision']} decision(s)"
                f"{' incl. blockers' if tc['blocker'] else ''}"
                f"{' (' + str(tc['due_soon']) + ' due ≤3d)' if tc['due_soon'] else ''}"
                f" · {tc['fyi']} FYI")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        self._rebuild_pills(totals)
        # Keep the Undo affordance in sync: the screen instance persists
        # across navigation, so a snapshot taken earlier in the session is
        # still undoable after navigating away and back.
        self._set_undo_enabled(bool(self._mark_all_undo))
        if self._filter == "story":
            self._show_story()
        else:
            self._pages.setCurrentIndex(0)
            self._reload_list(external)
        if self._open_id is not None:
            m = _find_message(self.game, self._open_id)
            if m is not None:
                self._paint_reader(m)
            else:
                self._close_reader()

    def _rebuild_pills(self, totals=None):
        """Folder rail with true counts (unread/important = actual)."""
        counts = _filter_counts(self.game, totals)
        unread = counts.get("unread", 0)
        if getattr(self, "_unread_lbl", None) is not None:
            self._unread_lbl.setText(
                f"{unread} unread" if unread else "all caught up")
        # Clear rail (section headers + folder buttons).
        while self._pill_layout.count():
            item = self._pill_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()  # film-review: visible orphan becomes white top-level window
                w.setParent(None)
                w.deleteLater()
        self._pill_buttons = {}
        labels = dict((k, lbl) for lbl, k in _INBOX_FILTERS)
        for section, folders in _FOLDER_SECTIONS:
            head = QLabel(section)
            style_text(head, "faint", 11, "bold",
                       extra="background: transparent; padding-top: 8px;")
            self._pill_layout.addWidget(head)
            for icon, _lbl, key in folders:
                label = labels.get(key, _lbl)
                n = counts.get(key)
                # Text keeps "Label (n)" -- the count is the truth.
                text = f"{label} ({n})" if n is not None else label
                btn = QPushButton(text)
                btn.setCheckable(True)
                btn.setChecked(key == self._filter)
                btn.setProperty("pill_key", key)
                btn.setCursor(Qt.PointingHandCursor)
                bold = "font-weight: bold;" if (
                    key == "unread" and unread) else ""
                btn.setStyleSheet(
                    "QPushButton { text-align: left; padding: 6px 10px;"
                    f" border: none; border-radius: 6px; {bold}"
                    " background: transparent; }"
                    f"QPushButton:hover {{ background:"
                    f" {TOKENS['surface']}; }}"
                    f"QPushButton:checked {{ background:"
                    f" {TOKENS['selection']}; color:"
                    f" {TOKENS['text_strong']};"
                    f" border-left: 3px solid {TOKENS['gold']}; }}")
                btn.clicked.connect(self._on_pill_clicked)
                self._pill_layout.addWidget(btn)
                btn.ensurePolished()
                btn.setMinimumWidth(btn.sizeHint().width())
                self._pill_buttons[key] = btn
        self._pill_layout.addStretch()
        note = QLabel("⛔ stops Continue\n⏳ decision\n● unread")
        style_text(note, "muted2", 11,
                   extra="background: transparent; padding-top: 10px;")
        self._pill_layout.addWidget(note)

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

    def _visible_blocker_tasks(self, external=None):
        """Non-mail Continue blockers pinned above the mail rows.

        Shown in the views that count them (workflow/blocker/
        decision/all); a search must match title/detail.
        """
        if self._filter not in ("workflow", "blocker", "decision",
                                "all"):
            return []
        tasks = (_external_blockers(self.game) if external is None
                 else external)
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
        title_text = str(blocker.get("title")
                         or "Needs attention").strip()
        detail = str(blocker.get("detail") or "").strip()
        try:
            import workflow_inbox as _wi
            ctx = _wi.text_context(
                title_text + "\n" + detail,
                self._ensure_name_index())
        except Exception:
            ctx = None
        mid = "blocker:" + str(blocker.get("id") or "")
        title = self._make_link_label(
            self._linkify(title_text, ctx=ctx), mid=mid)
        style_text(title, "text_strong", 13, "bold",
                   extra="background: transparent;")
        title.setWordWrap(True)
        v.addWidget(title)
        if detail:
            d = self._make_link_label(
                self._linkify(detail, ctx=ctx), mid=mid)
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
        brow = QHBoxLayout()
        brow.setSpacing(8)
        brow.addWidget(btn)
        # Delegate to Assistant GM on every pinned blocker row -- same
        # engine/report/undo as the blocker dialog; disabled with the
        # reason in the tooltip when no safe delegate exists.
        try:
            import assistant_gm_delegate as _agd
            _plan = _agd.plan_for(self.game, blocker)
        except Exception:
            _plan = None
        if _plan is not None:
            dbtn = QPushButton("Delegate to Assistant GM")
            dbtn.setCursor(Qt.PointingHandCursor)
            dbtn.setToolTip(_plan["plan"])
            if _plan["available"]:
                def _delegate(_c=False, bb=blocker):
                    self.main_window.delegate_blocker(bb, parent=self)
                    self._reload_list()
                dbtn.clicked.connect(_delegate)
            else:
                dbtn.setEnabled(False)
            brow.addWidget(dbtn)
        brow.addStretch()
        v.addLayout(brow)
        return row

    def _show_more(self):
        self._shown += self.PAGE
        at = self._list.verticalScrollBar().value()
        self._reload_list()
        self._list.verticalScrollBar().setValue(at)

    def _reload_list(self, external=None):
        pairs = self._visible_pairs()
        msgs = [m for m, _n in pairs]
        tasks = self._visible_blocker_tasks(external)
        if (self._filter, self._search) != self._shown_of:
            self._shown_of = (self._filter, self._search)
            self._shown = self.PAGE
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
                          if not bool(getattr(m, "is_read", False))
                          and not _is_archived(m))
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
            elif self._filter == "unread":
                lines = ["✉  Inbox zero.",
                         "Every message read. Continue from the hub — "
                         "the next offer, report or presser lands here."]
            elif self._filter == "archived":
                lines = ["Nothing filed away yet.",
                         "Archive a message from its reading pane and "
                         "it lives here, out of your way."]
            elif self._filter == "important":
                lines = ["Nothing flagged important.",
                         "Mark a message important and it collects here."]
            elif self._filter != "all":
                lines = ["Nothing in this folder yet.",
                         "Pick All on the left, or Continue from "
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
            host = QWidget()
            hv = QVBoxLayout(host)
            hv.setContentsMargins(22, 30, 22, 30)
            hv.setSpacing(8)
            for i, text in enumerate(lines):
                lab = QLabel(text)
                lab.setWordWrap(True)
                lab.setAlignment(Qt.AlignCenter)
                style_text(lab, "text_soft" if i == 0 else "muted2",
                           15 if i == 0 else 12,
                           "bold" if i == 0 else None,
                           extra="background: transparent;")
                hv.addWidget(lab)
            item = QListWidgetItem()
            item.setFlags(item.flags() & ~Qt.ItemIsSelectable
                          & ~Qt.ItemIsEnabled)
            item.setSizeHint(host.sizeHint())
            self._list.addItem(item)
            self._list.setItemWidget(item, host)
            return
        for b in tasks:
            item = QListWidgetItem()
            item.setData(Qt.UserRole,
                         "blocker:" + str(b.get("id") or ""))
            row = self._make_blocker_row(b)
            item.setSizeHint(row.sizeHint())
            self._list.addItem(item)
            self._list.setItemWidget(item, row)
        for m, dup_n in pairs[:self._shown]:
            item = QListWidgetItem()
            item.setData(Qt.UserRole, _msg_id(m))
            row = self._make_row(m, dup_n)
            _hint = row.sizeHint()
            _hint.setHeight(min(_hint.height(), 132))
            item.setSizeHint(_hint)
            self._list.addItem(item)
            self._list.setItemWidget(item, row)
        older = len(pairs) - self._shown
        if older > 0:
            more = QPushButton(f"Show more ({older} older)")
            more.clicked.connect(self._show_more)
            item = QListWidgetItem()
            item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
            item.setSizeHint(more.sizeHint())
            self._list.addItem(item)
            self._list.setItemWidget(item, more)
        if len(tasks) + len(pairs) <= 4 and not self._search.strip():
            # Short pile (preseason: two blockers, then half a screen
            # of blank list): designed next-step card fills the
            # bottom instead of a void (polish lane 3).
            card = designed_empty_state(
                "🏒", "That's the whole pile — for now",
                "Camp mail is light until games start. Clear any "
                "blockers above, set your lines, then Continue "
                "from the hub — offers, reports and pressers "
                "land here as days pass.",
                actions=(("Set lines ›",
                          lambda: self.navigate_to("lines")),
                         ("Back to hub ›",
                          lambda: self.navigate_to("hub"))),
                compact=True)
            card.setProperty("inbox_list_filler", True)
            item = QListWidgetItem()
            item.setFlags(item.flags() & ~Qt.ItemIsSelectable)
            _used = sum(self._list.item(i).sizeHint().height()
                        for i in range(self._list.count()))
            _remain = self._list.viewport().height() - _used - 8
            _hint = card.sizeHint()
            if _remain > _hint.height():
                _hint.setHeight(_remain)
            item.setSizeHint(_hint)
            self._list.addItem(item)
            self._list.setItemWidget(item, card)

    def _make_row(self, m, dup_n=1):
        """Email row: avatar, sender+date, subject, snippet, badges.

        Unread = bold + accent dot; tier/category/deadline badges only
        when true. Custom-columns choice still gates sender/date/flags.
        """
        cols = self._columns or []
        today = _today(self.game)
        try:
            import workflow_inbox as _wi
            tier, _dl, _days = _wi.classify(m, today)
            dl_label = _wi.deadline_label(m, today)
        except Exception:
            tier, dl_label = "fyi", ""
        unread = not bool(getattr(m, "is_read", False))
        sender = str(getattr(m, "sender", "") or "(no sender)")
        subject = str(getattr(m, "subject", "") or "(no subject)")
        row = QFrame()
        row.setFrameShape(QFrame.NoFrame)
        row.setStyleSheet("background: transparent;")
        h = QHBoxLayout(row)
        h.setContentsMargins(8, 8, 6, 8)
        h.setSpacing(10)
        dot = QLabel("●" if unread else " ")
        style_text(dot, "accent", 10, extra="background: transparent;")
        dot.setFixedWidth(12)
        h.addWidget(dot, 0, Qt.AlignTop)
        h.addWidget(self._avatar(sender, getattr(m, "sender_type", ""), 38),
                    0, Qt.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(6)
        if "sender" in cols or True:
            s_lbl = self._make_link_label(
                self._linkify(sender, m=m, field="sender"),
                mid=_msg_id(m))
            style_text(s_lbl, "text_strong" if unread else "text_soft",
                       13, "bold" if unread else None,
                       extra="background: transparent;")
            top.addWidget(s_lbl, 1)
        if "date" in cols:
            d_lbl = QLabel(_date_label(m, today))
            style_text(d_lbl, "accent_light" if unread else "muted2", 12,
                       "bold" if unread else None,
                       extra="background: transparent;")
            d_lbl.setAlignment(Qt.AlignRight)
            top.addWidget(d_lbl)
        text.addLayout(top)
        j_lbl = self._make_link_label(
            self._linkify(subject, m=m), mid=_msg_id(m))
        j_lbl.setWordWrap(True)
        j_lbl.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        style_text(j_lbl, "text" if unread else "muted", 13,
                   "bold" if unread else None,
                   extra="background: transparent;")
        text.addWidget(j_lbl)
        snip = _snippet(m, 58)
        if snip:
            # Word-boundary cut: a name sliced in half at the
            # ellipsis could resolve as a different (wrong) name.
            full_snip = _snippet(m, 10000)
            if len(full_snip) > len(snip) and " " in snip:
                snip = snip.rsplit(" ", 1)[0]
            sn_lbl = self._make_link_label(
                self._linkify(snip, m=m) + "…", mid=_msg_id(m))
            sn_lbl.setWordWrap(False)
            sn_lbl.setSizePolicy(QSizePolicy.Ignored,
                                 QSizePolicy.Preferred)
            style_text(sn_lbl, "muted2", 12,
                       extra="background: transparent;")
            text.addWidget(sn_lbl)
        badges = []
        if "tier" in cols and tier in ("blocker", "decision"):
            chip = "⛔ BLOCKER" if tier == "blocker" else "⏳ DECISION"
            color = TOKENS["danger"] if tier == "blocker" \
                else TOKENS["warn2"]
            badges.append(f'<span style="color:{color};'
                          f'font-weight:bold">{chip}</span>')
        if "category" in cols:
            badges.append(
                f'<span style="color:{TOKENS["muted_blue"]}">'
                f'{_esc(str(getattr(m, "category", "General") or "General"))}</span>')
        if bool(getattr(m, "is_important", False)):
            badges.append(f'<span style="color:{TOKENS["danger"]}">'
                          'Important</span>')
        if bool(getattr(m, "is_saved", False)):
            badges.append(f'<span style="color:{TOKENS["warn2"]}">'
                          '★ Saved</span>')
        if _is_archived(m):
            badges.append(f'<span style="color:{TOKENS["muted2"]}">'
                          'Archived</span>')
        if dup_n > 1:
            badges.append(f'<span style="color:{TOKENS["warn2"]};'
                          f'font-weight:bold">×{dup_n} duplicates '
                          'collapsed</span>')
        if "deadline" in cols and dl_label:
            badges.append(
                f'<span style="color:'
                f'{TOKENS["danger"] if tier == "blocker" else TOKENS["warn2"]}">'
                f'{_esc(dl_label)}</span>')
        if badges:
            b_lbl = QLabel(" · ".join(badges))
            b_lbl.setWordWrap(True)
            style_text(b_lbl, None, 11, extra="background: transparent;")
            text.addWidget(b_lbl)
        h.addLayout(text, 1)
        if "flags" in cols:
            flags_host = QWidget()
            flags_host.setFixedWidth(30)
            flags = QVBoxLayout(flags_host)
            flags.setContentsMargins(0, 0, 0, 0)
            flags.setSpacing(2)
            saved = bool(getattr(m, "is_saved", False))
            important = bool(getattr(m, "is_important", False))
            mid = _msg_id(m)
            star = QPushButton("★")
            star.setFlat(True)
            star.setToolTip("Save")
            star.setFixedSize(26, 24)
            style_text(star, TOKENS["warn2"] if saved else TOKENS["faint"],
                       14, extra="background: transparent; border: none; padding: 0;")
            star.clicked.connect(
                lambda _c, i=mid: self._toggle_flag(i, "saved"))
            flags.addWidget(star)
            bang = QPushButton("!")
            bang.setFlat(True)
            bang.setCheckable(True)
            bang.setChecked(important)
            bang.setFixedSize(26, 24)
            bang.setToolTip("Important" if not important
                            else "Unmark important")
            bang.setAccessibleName(
                "Mark as important" if not important
                else "Unmark important")
            bang.setAccessibleDescription(
                f"Message {'is' if important else 'is not'} "
                "marked important.")
            style_text(bang, TOKENS["danger"] if important
                       else TOKENS["faint"], 12,
                       extra="background: transparent; border: none; padding: 0;")
            bang.clicked.connect(
                lambda _c, i=mid: self._toggle_flag(i, "important"))
            flags.addWidget(bang)
            flags.addStretch()
            h.addWidget(flags_host)
        return row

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
            _log.debug("suppressed exception", exc_info=True)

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
        from native_ui.dialogs import modal as _input
        name, ok = _input.get_text(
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
    # Every player/team name in the list and reader is a link:
    # full, surname-only, first-name-only, initial, city, nickname
    # and alias forms, resolved against the message context by
    # workflow_inbox (duplicates that context cannot separate are
    # left unlinked rather than mislinked).  Links are link-coloured,
    # underline on hover, and carry a pointing-hand cursor.

    def _ensure_name_index(self, recheck=False):
        # Reuse the mention index until the pools actually change
        # (trade/signing/call-up/new career): rebuilding ~10k name
        # forms on every inbox visit was a visible hitch.
        # Checking the pools walks every player in the world, so once for
        # a refresh, not once for a name.
        if self._name_index is not None and not recheck:
            return self._name_index
        import workflow_inbox as _wi
        try:
            fp = _wi.name_index_fingerprint(self.game)
        except Exception:
            fp = None
        if self._name_index is None or fp != self._name_index_fp:
            self._name_index = _wi.build_name_index(self.game)
            self._name_index_fp = fp
            self._ctx_cache = {}
        return self._name_index

    def _msg_ctx(self, m):
        """Mention context for one message, cached per content."""
        index = self._ensure_name_index()
        key = (id(m), hash((
            str(getattr(m, "sender", "") or ""),
            str(getattr(m, "subject", "") or ""),
            str(getattr(m, "content", "") or ""))))
        ctx = self._ctx_cache.get(key)
        if ctx is None:
            import workflow_inbox as _wi
            ctx = _wi.mention_context(m, index)
            if len(self._ctx_cache) > 400:
                self._ctx_cache.clear()
            self._ctx_cache[key] = ctx
        return ctx

    def _linkify(self, text, m=None, ctx=None, field=None):
        try:
            import workflow_inbox as _wi
            index = self._ensure_name_index()
            if ctx is None and m is not None:
                ctx = self._msg_ctx(m)
            return _wi.linkify_html(text, index, ctx=ctx, field=field)
        except Exception:
            return _esc(text)

    def _wire_link_label(self, label):
        label.setTextFormat(Qt.RichText)
        # PD-28 a11y: inbox links (clickable names) must be
        # keyboard-reachable, not mouse-only.
        label.setTextInteractionFlags(
            Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard)
        label.setFocusPolicy(Qt.StrongFocus)
        label._base_html = ""
        label._hover_href = ""
        label.linkActivated.connect(self._on_link_activated)
        label.linkHovered.connect(
            lambda href, lab=label: self._on_link_hovered(lab, href))
        return label

    def _make_link_label(self, html, mid=None):
        label = self._wire_link_label(QLabel(""))
        self._set_link_html(label, html)
        if mid is not None:
            # Clicking the row text (not a name) still opens the
            # message even though the label sits over the list item.
            label.setProperty("inbox_mid", str(mid))
            label.installEventFilter(self)
        return label

    def _set_link_html(self, label, html):
        label._base_html = html
        label._hover_href = ""
        label.setText(html)

    @staticmethod
    def _hover_html(base_html, href):
        if not href:
            return base_html
        plain = ('<a style="color:#6db3f2;text-decoration:none;" '
                 'href="%s"' % href)
        hover = ('<a style="color:#6db3f2;text-decoration:underline;" '
                 'href="%s"' % href)
        return base_html.replace(plain, hover)

    def _on_link_hovered(self, label, href):
        href = str(href or "")
        if getattr(label, "_hover_href", "") == href:
            return
        label._hover_href = href
        self._hovered_link_href = href
        if href:
            label.setCursor(Qt.PointingHandCursor)
        else:
            label.unsetCursor()
        label.setText(self._hover_html(
            getattr(label, "_base_html", ""), href))

    def _on_body_highlighted(self, url):
        href = url.toString() if hasattr(url, "toString") else str(url)
        if href == self._body_hover_href:
            return
        self._body_hover_href = href
        self._hovered_link_href = href
        if href:
            self._r_body.viewport().setCursor(Qt.PointingHandCursor)
        else:
            self._r_body.viewport().unsetCursor()
        scroll = self._r_body.verticalScrollBar()
        pos = scroll.value()
        self._r_body.setHtml(self._hover_html(
            self._body_base_html, href))
        scroll.setValue(pos)

    def eventFilter(self, obj, event):
        # Row text labels cover the list item, so the list may
        # never see a click on row text.  Defer the open one
        # event-loop turn: if the release was on a name link,
        # linkActivated fires during the label's own release
        # handling and the deferred open stands down.  (Deciding
        # from hover state alone loses fast clicks, where hover
        # has not updated before the release.)
        if event.type() == QEvent.MouseButtonRelease \
                and event.button() == Qt.LeftButton:
            mid = obj.property("inbox_mid") \
                if hasattr(obj, "property") else None
            if mid:
                released_at = _time.monotonic()
                QTimer.singleShot(
                    0, lambda m=str(mid), t=released_at:
                    self._deferred_row_open(m, t))
            elif obj is getattr(self._list, "viewport", lambda: None)():
                QTimer.singleShot(0, self._flush_pending_row_open)
        return super().eventFilter(obj, event)

    def _deferred_row_open(self, mid, released_at):
        if self._last_link_click >= released_at:
            # The click was on a name link; it navigated.  Drop
            # any pending row open from the press.
            if self._pending_row_open \
                    and self._pending_row_open[0] == mid:
                self._pending_row_open = None
            return
        self._open_from_click(mid)

    def _flush_pending_row_open(self, press_time=None):
        pending = self._pending_row_open
        if not pending:
            return
        mid, pressed_at = pending
        if press_time is not None and press_time != pressed_at:
            return
        self._pending_row_open = None
        if self._last_link_click >= pressed_at:
            return  # name link won the click
        self._open_from_click(mid)

    def _open_from_click(self, mid):
        now = _time.monotonic()
        last_mid, last_t = self._last_click_open
        if mid == last_mid and now - last_t < 0.4:
            return
        self._last_click_open = (mid, now)
        if mid.startswith("blocker:"):
            bid = mid[len("blocker:"):]
            for b in _external_blockers(self.game):
                if str(b.get("id") or "") == bid:
                    screen, _label = _blocker_destination(b)
                    self.main_window.show_screen(screen or "hub")
                    return
            return
        m = _find_message(self.game, mid)
        if m is not None:
            self._open_message(m)

    def _on_link_activated(self, href):
        href = str(href or "")
        self._last_link_click = _time.monotonic()
        self._hovered_link_href = ""
        try:
            if href.startswith("player:"):
                key = href[len("player:"):]
                index = self._ensure_name_index()
                player = index[0].get(key) or index[1].get(key)
                if player is not None:
                    self.main_window.show_player(player)
            elif href.startswith("team:"):
                name = href[len("team:"):]
                index = self._ensure_name_index()
                canon = index.canonical_team(name) \
                    if hasattr(index, "canonical_team") else None
                self.main_window.open_team(canon or name)
            elif href.startswith("ahl:"):
                # AHL affiliate names land on the AHL screen (the
                # affiliate's home), never on a wrong NHL club.
                self.main_window.show_screen("ahl")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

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
                      if not bool(getattr(m, "is_read", False))
                      and not _is_archived(m)]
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
        _arch_unread = [m for m in msgs if _is_archived(m)
                        and not bool(getattr(m, "is_read", False))]
        try:
            inbox.mark_all_read()
            for m in _arch_unread:  # archived mail keeps its state
                m.is_read = False
                m.date_read = None
            inbox.unread_count = len(_arch_unread)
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
                    _log.debug("suppressed exception", exc_info=True)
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
                _log.debug("suppressed exception", exc_info=True)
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
            _log.debug("suppressed exception", exc_info=True)
        self._reload_list()
        if str(self._open_id) == str(mid):
            self._paint_reader(m)

    # -- reader ---------------------------------------------------------

    def _on_row_clicked(self, item, from_keyboard=False):
        mid = item.data(Qt.UserRole)
        if not mid:
            return
        # A click on a name link inside the row navigates to that
        # player/team; it must not also open the message.  Mouse
        # only -- keyboard row movement always opens, even with
        # the pointer parked over a link.
        if from_keyboard:
            self._open_from_click(str(mid))
            return
        if self._hovered_link_href \
                or _time.monotonic() - self._last_link_click < 0.4:
            return
        # itemClicked fires on press, before a name link inside
        # the row activates on release.  Defer the open until
        # release (viewport/label filter flushes it; the timer is
        # the safety net for a release outside the list) so the
        # link can win the click.
        pressed_at = _time.monotonic()
        self._pending_row_open = (str(mid), pressed_at)
        QTimer.singleShot(
            600, lambda t=pressed_at:
            self._flush_pending_row_open(t))

    def _open_message(self, m):
        self._open_id = _msg_id(m)
        # Opening mail marks it read, like a real client.
        if not bool(getattr(m, "is_read", False)):
            inbox = _inbox_of(self.game)
            try:
                if inbox is not None:
                    inbox.mark_message_read(_msg_id(m))
                else:
                    m.is_read = True
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
            self._rebuild_pills()
            self._reload_list()
        for i in range(self._list.count()):
            it = self._list.item(i)
            if it is not None and str(it.data(Qt.UserRole)) == _msg_id(m):
                self._list.blockSignals(True)
                self._list.setCurrentRow(i)
                self._list.blockSignals(False)
                break
        self._paint_reader(m)
        self._reader.setVisible(True)

    def _close_reader(self):
        self._open_id = None
        if getattr(self, "_r_content", None) is not None:
            self._r_content.setVisible(False)
            self._r_empty.setVisible(True)

    def _paint_reader(self, m):
        sender = str(getattr(m, "sender", "") or "(no sender)")
        subject = str(getattr(m, "subject", "") or "(no subject)")
        category = str(getattr(m, "category", "General") or "General")
        stype = str(getattr(m, "sender_type", "") or "")
        try:
            _sent = getattr(m, "game_date_sent", None) or m.date_sent
            date_s = _sent.strftime("%a, %b %d, %Y")
        except Exception:
            date_s = _date_label(m, _today(self.game))
        links = []
        ctx = None
        try:
            import workflow_inbox as _wi
            tier, _dl, _days = _wi.classify(m, _today(self.game))
            dl_label = _wi.deadline_label(m, _today(self.game))
            ctx = self._msg_ctx(m)
            # Chip row is capped; subject/sender/body linkification
            # below scans every mention with no cap.
            links = _wi.message_links(m, self._ensure_name_index(),
                                      cap=12)
        except Exception:
            tier, dl_label = "fyi", ""
        self._reader_msg = m
        self._reader_ctx = ctx
        from_html = self._linkify(sender, m=m, ctx=ctx,
                                  field="sender")
        subj_html = self._linkify(subject, m=m, ctx=ctx)
        self._r_empty.setVisible(False)
        self._r_content.setVisible(True)
        self._set_link_html(self._r_subject, subj_html)
        _clear_layout(self._r_avatar_layout)
        self._r_avatar_layout.addWidget(self._avatar(sender, stype, 46))
        team_name = _user_team_name(self.game) or "General Manager"
        chips = [category]
        if tier == "blocker":
            chips.append("⛔ Blocker")
        elif tier == "decision":
            chips.append("⏳ Decision")
        if bool(getattr(m, "is_important", False)):
            chips.append("Important")
        if _is_archived(m):
            chips.append("Archived")
        self._set_link_html(self._r_meta,
            f"<b>{from_html}</b>"
            + (f' <span style="color:{TOKENS["muted2"]}">· '
               f'{_esc(stype)}</span>' if stype else "")
            + f"<br>To: {self._linkify(team_name, m=m, ctx=ctx)} GM"
            + f'<br><span style="color:{TOKENS["muted_blue"]}">'
            + " · ".join(_esc(c) for c in chips) + "</span>")
        self._r_date.setText(_esc(date_s))
        if dl_label:
            self._r_deadline.setText(
                ("⛔ " if tier == "blocker" else "⏳ ") + _esc(dl_label))
            style_text(self._r_deadline,
                       "danger" if tier == "blocker" else "warn2",
                       13, "bold",
                       extra=f"background: {TOKENS['danger_bg'] if tier == 'blocker' else TOKENS['panel']};"
                             " border-radius: 6px; padding: 7px 10px;")
            self._r_deadline.setVisible(True)
        else:
            self._r_deadline.setText("")
            self._r_deadline.setVisible(False)
        if links:
            chips_html = []
            for kind, label, target in links:
                if kind == "player":
                    pid = getattr(target, "id", None)
                    href = f"player:{pid if pid is not None else label}"
                elif kind == "ahl":
                    href = f"ahl:{label}"
                else:
                    href = f"team:{label}"
                chips_html.append(
                    f'<a style="color:#6db3f2;text-decoration:none;" '
                    f'href="{_esc(href)}" title="{_esc(label)}">'
                    f'{_esc(label)}</a>')
            self._set_link_html(
                self._r_links, "Linked: " + " · ".join(chips_html))
            self._r_links.setVisible(True)
        else:
            self._set_link_html(self._r_links, "")
            self._r_links.setVisible(False)
        content = str(getattr(m, "content", "") or "") or _snippet(m, 2000) \
            or "(no content)"
        body_html = self._linkify(content, m=m, ctx=ctx)
        self._body_base_html = (
            f'<div style="font-size:14px; line-height:1.6;'
            f' color:{TOKENS["text_soft"]};">{body_html}</div>')
        self._body_hover_href = ""
        self._r_body.setHtml(self._body_base_html)

        saved = bool(getattr(m, "is_saved", False))
        important = bool(getattr(m, "is_important", False))
        archived = _is_archived(m)
        self._r_save.setText("★ Saved" if saved else "★ Save")
        self._r_important.setText(
            "Important" if important else "Mark important")
        self._r_read.setText(
            "Mark as unread" if bool(getattr(m, "is_read", False))
            else "Mark as read")
        pending = bool(getattr(m, "requires_response", False)) and \
            not bool(getattr(m, "action_done", False))
        self._r_archive.setText("Unarchive" if archived else "Archive")
        self._r_archive.setEnabled(archived or not pending)
        self._r_archive.setToolTip(
            "Move back to the inbox" if archived else
            "Decide this first — pending decisions can't be archived"
            if pending else "File this away (kept in Archived)")

        _clear_layout(self._r_actions_layout)
        self._build_special(self._r_actions_layout, m)
        self._build_actions(self._r_actions_layout, m)
        if self._r_actions_layout.count():
            head = QLabel("DECISION — answer in this message")
            style_text(head, "gold", 11, "bold")
            self._r_actions_layout.insertWidget(0, head)

    def _current_message(self):
        if self._open_id is None:
            return None
        return _find_message(self.game, self._open_id)

    def _on_toggle_archive(self):
        m = self._current_message()
        if m is None:
            return
        try:
            m.is_archived = not _is_archived(m)
        except Exception:
            return
        self._rebuild_pills()
        self._reload_list()
        self._paint_reader(m)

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
                    _log.debug("suppressed exception", exc_info=True)
            elif inbox is not None:
                inbox.mark_message_read(_msg_id(m))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        self._paint_reader(m)
        self._reload_list()

    def _on_delete(self):
        m = self._current_message()
        if m is None:
            return
        import workflow_inbox
        if workflow_inbox.is_decision(m) and not modal.confirm(
                self, "Delete message",
                "This message is waiting for your answer. Deleting it takes "
                "the buttons to answer with it. Archive keeps it out of the "
                "way instead.\n\nDelete it anyway?"):
            return
        try:
            inbox = _inbox_of(self.game)
            if inbox is not None:
                inbox.delete_message(_msg_id(m))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        self._close_reader()
        self.refresh()

    # -- story view -------------------------------------------------------

    def _show_story(self):
        self._pages.setCurrentIndex(1)
        self._count_lbl.setText("Season story")
        _clear_layout(self._story_layout)

        developing = _story_developing(self.game)
        h = QLabel("Developing storylines")
        h.setObjectName("section-header")
        self._story_layout.addWidget(h)
        if developing:
            for s in developing:
                card = QGroupBox()
                card.setProperty("untitled", "true")
                cl = QVBoxLayout(card)
                title = self._make_link_label(
                    _esc(s.get('icon', '📰')) + "  "
                    + self._linkify(str(s.get('title', '') or "")))
                style_text(title, None, 14, "bold")
                title.setWordWrap(True)
                cl.addWidget(title)
                desc = self._make_link_label(
                    self._linkify(str(s.get("desc", "") or "")))
                style_text(desc, "muted", 12)
                desc.setWordWrap(True)
                cl.addWidget(desc)
                self._story_layout.addWidget(card)
        else:
            self._story_layout.addWidget(designed_empty_state(
                "📰", "No storylines yet",
                "Check back as the season develops — rivalries, "
                "streaks and dressing-room drama write themselves "
                "once games count.",
                actions=(("View schedule ›",
                          lambda: self.navigate_to("schedule")),),
                compact=True))

        h2 = QLabel("Story feed")
        h2.setObjectName("section-header")
        self._story_layout.addWidget(h2)
        feed = _story_feed(self.game)
        if feed:
            for m in feed:
                # Names in the story feed are links like everywhere
                # else in the inbox; opening the message is its own
                # explicit button so a name click never opens mail.
                sender = str(getattr(m, "sender", "") or "")
                subject = str(getattr(m, "subject", "") or "")
                snip = _snippet(m, 90)
                if len(_snippet(m, 10000)) > len(snip) and " " in snip:
                    snip = snip.rsplit(" ", 1)[0]
                unread = not bool(getattr(m, "is_read", False))
                row = QFrame()
                row.setStyleSheet(
                    f"background: {TOKENS['panel_alt']};"
                    f" border: 1px solid {TOKENS['border']};"
                    " border-radius: 8px;")
                rv = QVBoxLayout(row)
                rv.setContentsMargins(12, 8, 12, 8)
                rv.setSpacing(3)
                head = self._make_link_label(
                    self._linkify(sender, m=m, field="sender")
                    + " — " + self._linkify(subject, m=m))
                style_text(head, "text_strong" if unread else "text",
                           13, "bold" if unread else None,
                           extra="background: transparent;")
                head.setWordWrap(True)
                rv.addWidget(head)
                if snip:
                    sn = self._make_link_label(
                        self._linkify(snip, m=m) + "…")
                    style_text(sn, "muted2", 12,
                               extra="background: transparent;")
                    sn.setWordWrap(True)
                    rv.addWidget(sn)
                foot = QHBoxLayout()
                dl = QLabel(_date_label(m))
                style_text(dl, "muted2", 11,
                           extra="background: transparent;")
                foot.addWidget(dl)
                foot.addStretch()
                open_btn = QPushButton("Open message")
                open_btn.setCursor(Qt.PointingHandCursor)
                mid = _msg_id(m)
                open_btn.clicked.connect(
                    lambda _c, i=mid: self._open_story_message(i))
                foot.addWidget(open_btn)
                rv.addLayout(foot)
                self._story_layout.addWidget(row)
        else:
            self._story_layout.addWidget(designed_empty_state(
                "🎙️", "No media or league messages yet",
                "Pressers and league notices land here once the "
                "season is rolling. Continue from the hub to "
                "advance a day.",
                actions=(("Back to hub ›",
                          lambda: self.navigate_to("hub")),),
                compact=True))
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
            btn = QPushButton("▶  View draft recap")
            btn.setObjectName("primary-btn")
            btn.setMinimumHeight(44)
            btn.clicked.connect(lambda: self.navigate_to("draft_recap"))
            layout.addWidget(btn)
        elif sa == "fantasy_draft":
            btn = QPushButton("▶  Start fantasy draft")
            btn.setObjectName("primary-btn")
            btn.setMinimumHeight(44)
            btn.clicked.connect(lambda: self.navigate_to("fantasy_draft"))
            layout.addWidget(btn)
        elif sa == "lottery_reveal":
            btn = QPushButton("▶  Watch the reveal")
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
        head = self._make_link_label(self._linkify(
            title.upper(), m=self._reader_msg,
            ctx=self._reader_ctx))
        style_text(head, "muted", 12, "bold", extra="letter-spacing: 1px;")
        layout.addWidget(head)
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(8, 4, 8, 4)
        bl.setSpacing(6)
        layout.addWidget(box)
        return bl

    def _ia_note(self, layout, text):
        lab = self._make_link_label(self._linkify(
            text, m=self._reader_msg, ctx=self._reader_ctx))
        lab.setWordWrap(True)
        style_text(lab, "muted", 12, None, italic=True)
        layout.addWidget(lab)

    def _ia_line(self, layout, text):
        lab = self._make_link_label(self._linkify(
            text, m=self._reader_msg, ctx=self._reader_ctx))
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
            "fallout": self._actions_fallout,
            "offer_sheet_match": self._actions_offer_match,
            "offer_sheet_trade_alt": self._actions_offer_trade,
            "arbitration_walkaway": self._actions_arbitration,
            "open_screen": self._actions_open_screen,
        }.get(at)
        if builder is not None:
            try:
                builder(layout, m, d, done)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)

    def _after_action(self):
        """Re-render the reader in place after an action ran."""
        mid = self._open_id
        m = _find_message(self.game, mid) if mid else None
        if m is not None:
            self._paint_reader(m)
        self._reload_list()

    def _actions_open_screen(self, layout, m, d, done):
        """One button that opens the screen the mail is about."""
        btn = QPushButton(str(d["label"]))
        btn.setObjectName("primary-btn")
        btn.clicked.connect(
            lambda _c=False, s=str(d["screen"]): self.navigate_to(s))
        layout.addWidget(btn, 0, Qt.AlignLeft)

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

        def _answer(accept):
            if self._mp_send_or_warn("Trade offer", "answer_ai_offer", {
                    "negotiation_id": str(neg_id or ""),
                    "decision": "accept" if accept else "decline"}):
                return
            try:
                import trade_negotiation as tn
                if neg_id:
                    (tn.accept_negotiation if accept
                     else tn.decline_negotiation)(self.game, neg_id)
            except Exception as e:
                _log.exception("trade answer failed")
                modal.warning(self, "Trade offer",
                              f"Your answer didn't go through: {e}")
            else:
                # Accepted, expired or refused: either way it is settled,
                # unless the talks are still open.
                neg = tn.get_negotiation(self.game, neg_id) if neg_id else None
                m.action_done = neg is None or not neg.is_open
            self._after_action()

        row = QHBoxLayout()
        row.setSpacing(8)
        acc = QPushButton(accept_label)
        acc.setObjectName("primary-btn")
        acc.clicked.connect(lambda: _answer(True))
        row.addWidget(acc)
        dec = QPushButton(decline_label)
        dec.clicked.connect(lambda: _answer(False))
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
                _log.debug("suppressed exception", exc_info=True)
            self._after_action()

        def _walkaway():
            try:
                # Engine one-shot: retire duplicate copies too, so a
                # stale copy cannot accept a counter already walked
                # away from.
                decline = getattr(self.game, "decline_contract_counter",
                                  None)
                if callable(decline):
                    decline(m)
                else:
                    m.action_done = True
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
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
            _log.debug("suppressed exception", exc_info=True)
        self._after_action()

    def _team_talk(self, m, option):
        try:
            self.game._answer_bundle_team_talk(m, int(option))
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        self._after_action()

    def _instruction(self, m, option_id):
        try:
            self.game._answer_bundle_instruction(m, option_id)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
        self._after_action()

    def _resolve_gameday_bundle(self, m, watch):
        """Native port of bridge._resolve_gameday_bundle (desktop
        HockeyManagerGUI._resolve_game_day parity): mark the bundle done,
        record the GM's choices in app._game_day_resolution for the day
        advance, and let the day advance consume them."""
        app = self.game
        # One-shot: a spent bundle never re-arms the day resolution
        # (quick-sim would otherwise advance a second day).
        if getattr(m, "action_done", False):
            return
        try:
            data = getattr(m, "action_data", None) or {}
            try:
                talk_boost = float(data.get("talk_boost", 1.0) or 1.0)
            except Exception:
                talk_boost = 1.0
            instruction = data.get("instruction_chosen")
            try:
                m.action_done = True
                retire = getattr(app, "retire_inbox_duplicates", None)
                if callable(retire):
                    retire(m)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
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
                _log.debug("suppressed exception", exc_info=True)
            try:
                app._continue_after_bundle = True
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

    def _gameday_resolve(self, m, watch):
        if getattr(m, "action_done", False):
            return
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
            _log.debug("suppressed exception", exc_info=True)
        self._close_reader()
        self.refresh()
        try:
            self.navigate_to("hub")
        except Exception:
            _log.debug("suppressed exception", exc_info=True)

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
            _log.debug("suppressed exception", exc_info=True)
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
            _log.debug("suppressed exception", exc_info=True)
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
            _log.debug("suppressed exception", exc_info=True)
        self._after_action()

    # -- media fine ----------------------------------------------------------

    # -- a dispute inside the club --------------------------------------------

    def _actions_fallout(self, layout, m, d, done):
        if done:
            self._ia_note(layout, str(d.get("outcome")
                                      or "You have answered this."))
            return
        if d.get("sides"):
            self._ia_line(layout, "With him: " + ", ".join(d["sides"]))
        sec = self._ia_section(layout, "What do you do?")
        row = QHBoxLayout()
        row.setSpacing(8)
        for choice, label in (d.get("choices") or {}).items():
            btn = QPushButton(str(label))
            btn.clicked.connect(
                lambda _c=False, c=choice: self._fallout_answer(m, c))
            row.addWidget(btn)
        row.addStretch()
        sec.addLayout(row)
        self._ia_note(sec, "You can also leave it and see how it goes.")

    def _fallout_answer(self, m, choice):
        if self._mp_send_or_warn("Your answer", "fallout_answer", {
                "message_id": str(getattr(m, "id", "")), "choice": choice}):
            return
        import fallouts
        gm = getattr(self.game, "game_manager", None) or self.game
        fallouts.answer_letter(gm, gm.user_team, m, choice)
        self._after_action()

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
                retire = getattr(self.game, "retire_inbox_duplicates",
                                 None)
                if callable(retire):
                    retire(m)
            except Exception:
                _log.debug("suppressed exception", exc_info=True)
        except Exception:
            _log.debug("suppressed exception", exc_info=True)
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
            _log.debug("suppressed exception", exc_info=True)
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
            _log.debug("suppressed exception", exc_info=True)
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
            _log.debug("suppressed exception", exc_info=True)
        self._after_action()
