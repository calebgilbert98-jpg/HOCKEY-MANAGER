"""Workflow inbox (Item 7): decisions that matter stop Continue, FYI never does.

One classification consumed by every surface -- the inbox screen, the
hub badge, and GameManager.get_continue_state -- so a message cannot be
"urgent" in one place and invisible in another.

Tiers
-----
blocker   An undecided decision whose deadline is today or past. This is
          the ONLY inbox tier that stops Continue. Stale mail more than
          STALE_OVERDUE_DAYS past its deadline demotes to ``decision``:
          a broken/orphaned message from an old save must never deadlock
          the calendar forever.
decision  An undecided decision with time left (or no stamped deadline).
          Prominent, deadline-counted, but Continue advances freely.
fyi       Everything else: news, results, notices, decided mail, and
          optional interactions (post-match presser). Urgent/important
          flags alone never promote FYI mail -- only a real decision
          with a real deadline stops the day.

Deadlines are game-calendar dates, never wall-clock. Resolution order:
action_data match/trade deadline, a sane response_deadline, then
game_date_sent + the decision type's real window (trade offers expire
after 14 days of silence in trade_negotiation, offer sheets get the
CBA 7-day match window, arbitration walk-away is 48 hours, ...).
``stamp_message`` fills game_date_sent/response_deadline at send time
(centrally, in send_email_to_user/team) so new mail always carries its
deadline; the sent+window fallback covers old saves.

Dedupe is by decision identity, not byte identity: the same undecided
decision re-sent with tweaked copy is one stop, one row (with a xN
badge), not two. EmailInbox.add_message already drops exact copies;
this layer collapses near-duplicates for display and gating.

Custom views/columns are a pure serializable model here; the screen
persists them in QSettings (user-level, like window geometry).
"""
import json
import re
from datetime import date, timedelta

TIER_BLOCKER = "blocker"
TIER_DECISION = "decision"
TIER_FYI = "fyi"

# Real windows from the systems that produce these decisions.
DECISION_WINDOWS = {
    "trade_offer": 14,          # stale offers expire after 14d silence
    "trade_counter": 14,
    "contract_counter": 7,
    "offer_sheet_match": 7,     # CBA Art. 10.3 match window
    "offer_sheet_trade_alt": 3, # OFFER_SHEET_TRADE_WINDOW_DAYS
    "arbitration_walkaway": 2,  # 48-hour walk-away window
    "rfa_qualifying": 7,
    "buyout_window": 15,        # June 15-30 window
    "staff_renewal": 14,
    "media_fine_response": 7,
    "game_day": 0,              # its own Continue stop; never a blocker
}
# Optional interactions: a decision the GM may skip without the day
# stopping, whatever the flags say.
SOFT_TYPES = {"postmatch_presser"}
# Types that never block even when due (they have their own flow).
NEVER_BLOCK = {"game_day", "postmatch_presser"}

STALE_OVERDUE_DAYS = 30

_TIER_RANK = {TIER_BLOCKER: 0, TIER_DECISION: 1, TIER_FYI: 2}


def _as_date(v):
    if v is None:
        return None
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except Exception:
        return None


def is_decision(msg):
    """True when the message asks the GM to decide something IN the inbox.

    A typed action is required: generic requires_response mail (media
    interview requests, agent letters) carries no inbox action buttons,
    so stopping Continue on it would demand a decision the GM cannot
    make there -- a deadlock, not a workflow. That mail is FYI."""
    if getattr(msg, "action_done", False):
        return False
    at = getattr(msg, "action_type", None)
    return at in DECISION_WINDOWS or at in SOFT_TYPES


def deadline_for(msg, today=None):
    """The game-calendar deadline for a decision message, or None.

    A response_deadline stamped from the wall clock (old producers used
    date.today()) is only trusted when it sits in a sane window around
    the sent date / today; otherwise sent+window wins.
    """
    if not is_decision(msg):
        return None
    data = getattr(msg, "action_data", None) or {}
    if isinstance(data, dict):
        for key in ("match_deadline", "trade_deadline", "deadline"):
            d = _as_date(data.get(key))
            if d is not None:
                return d
    at = getattr(msg, "action_type", None)
    if at in SOFT_TYPES:
        return None  # optional interaction: no countdown, ever
    sent = _as_date(getattr(msg, "game_date_sent", None))
    # Generic requires_response mail (no typed action) still gets a
    # bounded window so an old presser ask cannot block months later.
    window = DECISION_WINDOWS.get(
        at, 7 if getattr(msg, "requires_response", False) else None)
    stamped = _as_date(getattr(msg, "response_deadline", None))
    if stamped is not None:
        # Wall-clock stamps (date.today()+N from old producers) land
        # wherever the real calendar is vs the game calendar. Trust a
        # stamp only when it agrees with sent+window; otherwise the
        # derived game-calendar deadline wins.
        if sent is not None and window is not None:
            derived = sent + timedelta(days=window)
            if abs((stamped - derived).days) <= 2:
                return stamped
            return derived
        anchor = sent or today
        if anchor is None or abs((stamped - anchor).days) <= 60:
            return stamped
    if sent is not None and window is not None:
        return sent + timedelta(days=window)
    return None


def classify(msg, today):
    """-> (tier, deadline_or_None, days_left_or_None)."""
    if not is_decision(msg):
        return TIER_FYI, None, None
    at = getattr(msg, "action_type", None)
    dl = deadline_for(msg, today)
    if dl is None or today is None:
        return TIER_DECISION, dl, None
    days_left = (dl - today).days
    if at in NEVER_BLOCK:
        return TIER_DECISION, dl, days_left
    if days_left <= 0 and days_left >= -STALE_OVERDUE_DAYS:
        return TIER_BLOCKER, dl, days_left
    return TIER_DECISION, dl, days_left


def deadline_label(msg, today):
    """Unmistakable deadline text, or '' for FYI mail."""
    tier, dl, days_left = classify(msg, today)
    if tier == TIER_FYI:
        return ""
    if dl is None:
        return "DECISION — no deadline stamped"
    when = dl.strftime("%b %d")
    if days_left is None:
        return f"DECISION — due {when}"
    if days_left < -STALE_OVERDUE_DAYS:
        return f"OVERDUE {-days_left}d (stale — no longer stops Continue) · was due {when}"
    if days_left < 0:
        return f"⛔ OVERDUE {-days_left}d — decide to continue · was due {when}"
    if days_left == 0:
        return f"⛔ DUE TODAY ({when}) — decide to continue"
    if days_left == 1:
        return f"⏳ Due tomorrow ({when})"
    return f"⏳ Due in {days_left}d ({when})"


def stamp_message(msg, today):
    """Fill game_date_sent / response_deadline at send time.

    Central stamping (send_email_to_user/team) means every producer --
    including ones that forgot -- lands mail with a game-calendar
    deadline the workflow can count down. Never overwrites a sane
    existing stamp; replaces wall-clock stamps that are wildly off
    the game calendar. Returns True if anything changed.
    """
    if msg is None or today is None:
        return False
    today = _as_date(today)
    if today is None:
        return False
    changed = False
    if _as_date(getattr(msg, "game_date_sent", None)) is None:
        try:
            msg.game_date_sent = today
            changed = True
        except Exception:
            pass
    if is_decision(msg):
        at = getattr(msg, "action_type", None)
        window = DECISION_WINDOWS.get(at)
        if window is not None:
            want = today + timedelta(days=window)
            have = _as_date(getattr(msg, "response_deadline", None))
            data = getattr(msg, "action_data", None) or {}
            explicit = None
            if isinstance(data, dict):
                explicit = _as_date(data.get("match_deadline")
                                    or data.get("trade_deadline"))
            if explicit is not None:
                want = explicit
            if have != want and (have is None
                                 or abs((have - today).days) > 366
                                 or explicit is not None):
                try:
                    msg.response_deadline = want
                    changed = True
                except Exception:
                    pass
    return changed


# ---------------------------------------------------------------------------
# dedupe by decision identity
# ---------------------------------------------------------------------------

def _norm(s):
    return re.sub(r"\s+", " ", str(s or "").strip().lower())


def decision_key(msg):
    """Identity of the underlying decision (or FYI item).

    Same action about the same player/team/negotiation is the same
    decision even if the copy was regenerated. FYI mail keys on
    sender+subject+game date so a recurring notice on a later day is
    a new item, not a duplicate.
    """
    at = getattr(msg, "action_type", None)
    data = getattr(msg, "action_data", None) or {}
    if not isinstance(data, dict):
        data = {}
    if is_decision(msg):
        ident = (data.get("negotiation_id") or data.get("player_id")
                 or getattr(msg, "related_player_id", None)
                 or data.get("staff_id") or "")
        cards = data.get("cards")
        if not ident and isinstance(cards, list) and cards:
            ident = ",".join(str(c.get("player_id") or c.get("name") or "")
                             for c in cards if isinstance(c, dict))
        team = (getattr(msg, "related_team", None)
                or data.get("offering_team_name") or "")
        if ident or team:
            return ("decision", at or "response", str(ident), str(team))
        return ("decision", at or "response",
                _norm(getattr(msg, "sender", "")),
                _norm(getattr(msg, "subject", "")))
    sent = _as_date(getattr(msg, "game_date_sent", None)) \
        or _as_date(getattr(msg, "date_sent", None))
    return ("fyi", _norm(getattr(msg, "sender", "")),
            _norm(getattr(msg, "subject", "")),
            str(sent or ""))


def dedupe_messages(messages, today=None):
    """Collapse duplicates -> [(representative, dup_count), ...].

    The representative is the most actionable copy (blocker > decision
    > FYI, then unread, then newest). Order follows first appearance
    of each key in the input (inbox is newest-first).
    """
    groups = {}
    order = []
    for m in messages or []:
        key = decision_key(m)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(m)

    def rank(m):
        tier, _dl, days_left = classify(m, today)
        return (_TIER_RANK.get(tier, 3),
                0 if not getattr(m, "is_read", True) else 1,
                days_left if days_left is not None else 9999,
                -len(str(getattr(m, "content", "") or "")))

    out = []
    for key in order:
        copies = groups[key]
        rep = min(copies, key=rank)
        out.append((rep, len(copies)))
    return out


def sort_workflow(pairs, today):
    """Blockers first (most overdue first), then decisions by deadline,
    then FYI newest-first as delivered. Stable within each tier."""
    def key(item):
        m, _n = item
        tier, _dl, days_left = classify(m, today)
        return (_TIER_RANK.get(tier, 3),
                days_left if days_left is not None else 9999)
    return sorted(pairs, key=key)


def tier_counts(messages, today):
    counts = {TIER_BLOCKER: 0, TIER_DECISION: 0, TIER_FYI: 0,
              "unread": 0, "due_soon": 0}
    for m, _n in dedupe_messages(messages, today):
        tier, _dl, days_left = classify(m, today)
        counts[tier] += 1
        if not getattr(m, "is_read", True):
            counts["unread"] += 1
        if tier == TIER_DECISION and days_left is not None \
                and 0 < days_left <= 3:
            counts["due_soon"] += 1
    return counts


def continue_blockers(messages, today):
    """Blocker dicts for get_continue_state: one stop per due decision.

    FYI and not-yet-due decisions never appear here -- that is the
    whole point. Each blocker routes to the inbox (action_id 'inbox')
    and names the deadline and the way out.
    """
    out = []
    for m, n in dedupe_messages(messages, today):
        tier, dl, days_left = classify(m, today)
        if tier != TIER_BLOCKER:
            continue
        subject = str(getattr(m, "subject", "") or "Inbox decision")
        when = dl.strftime("%b %d, %Y") if dl else ""
        if days_left is not None and days_left < 0:
            head = f"Overdue by {-days_left}d (was due {when})."
        else:
            head = f"Due today ({when})."
        dup = f" ({n} copies collapsed into one decision.)" if n > 1 else ""
        out.append({
            "id": "inbox_decision_" + __import__("hashlib").sha1(repr(decision_key(m)).encode()).hexdigest()[:10],
            "title": f"Inbox decision due: {subject}",
            "detail": (f"{head} Open the inbox and decide — or decline/"
                       f"walk away to let it lapse.{dup} FYI mail never "
                       "stops Continue; only due decisions do."),
            "action_id": "inbox",
            "action_label": "Open Inbox",
            "message_id": str(getattr(m, "id", "") or ""),
        })
    return out


# ---------------------------------------------------------------------------
# hyperlinked names
# ---------------------------------------------------------------------------

def build_name_index(game):
    """({player_id: player}, {name: player}, {team_name: team}).

    Same pools the app-wide name-action filter indexes, so a name that
    is clickable elsewhere is clickable in the inbox too.
    """
    gm = getattr(game, "game_manager", None) or game
    league = getattr(gm, "league", None) or getattr(game, "league", None)
    by_id, by_name, teams = {}, {}, {}

    def pool(v):
        if not v:
            return []
        return list(v.values()) if isinstance(v, dict) else list(v)

    def add(p):
        nm = getattr(p, "full_name", "") or getattr(p, "name", "")
        if not nm:
            return
        pid = getattr(p, "id", None)
        if pid is not None:
            by_id.setdefault(str(pid), p)
        # First wins for bare-name links; id links are exact.
        by_name.setdefault(nm, p)

    for t in pool(getattr(league, "teams", None)):
        tname = getattr(t, "team_name", "") or ""
        if tname:
            teams.setdefault(tname, t)
        for attr in ("roster", "ahl_roster", "prospects"):
            for p in pool(getattr(t, attr, None)):
                add(p)
    db = getattr(gm, "database_manager", None)
    for p in pool(getattr(db, "all_players", None)):
        add(p)
    for attr in ("free_agents", "draft_prospects", "prospects"):
        for p in pool(getattr(league, attr, None)):
            add(p)
        for p in pool(getattr(gm, attr, None)):
            add(p)
    return by_id, by_name, teams


def message_links(msg, index, cap=8):
    """Ordered [(kind, label, target)] links a message carries.

    kind 'player' -> target is the player object; kind 'team' ->
    target is the team name. Sources, most exact first: related ids,
    action_data ids/cards, related/sender team, then known names
    mentioned in subject+body (longest first so 'New York Rangers'
    beats a player named 'New York'...). Deduped by label.
    """
    by_id, by_name, teams = index
    out, seen = [], set()

    def add_player(p):
        if p is None:
            return
        nm = getattr(p, "full_name", "") or getattr(p, "name", "")
        if nm and nm not in seen:
            seen.add(nm)
            out.append(("player", nm, p))

    def add_team(name):
        if name and name in teams and name not in seen:
            seen.add(name)
            out.append(("team", name, name))

    data = getattr(msg, "action_data", None) or {}
    if not isinstance(data, dict):
        data = {}
    for pid in (getattr(msg, "related_player_id", None),
                data.get("player_id")):
        if pid is not None:
            add_player(by_id.get(str(pid)))
    cards = data.get("cards")
    if isinstance(cards, list):
        for c in cards:
            if isinstance(c, dict):
                if c.get("player_id") is not None:
                    add_player(by_id.get(str(c["player_id"])))
                elif c.get("name") in by_name:
                    add_player(by_name[c["name"]])
    add_team(getattr(msg, "related_team", None))
    add_team(data.get("offering_team_name"))
    add_team(str(getattr(msg, "sender", "") or ""))
    if len(out) < cap:
        text = (str(getattr(msg, "subject", "") or "") + "\n"
                + str(getattr(msg, "content", "") or "")[:4000])
        names = sorted(list(by_name) + list(teams),
                       key=len, reverse=True)
        for nm in names:
            if len(out) >= cap:
                break
            if nm in seen or len(nm) < 5:
                continue
            if nm in text:
                if nm in teams:
                    add_team(nm)
                else:
                    add_player(by_name[nm])
    return out[:cap]


def linkify_html(text, links):
    """Escape text, then wrap linked names in <a href=...> anchors.

    hrefs: player:<id-or-name>, team:<name>. Longest label first and
    already-linked spans are never re-wrapped.
    """
    import html as _html
    out = _html.escape(str(text or "")).replace("\n", "<br>")
    # Work on escaped labels; placeholder-protect inserted anchors.
    placeholders = {}
    for i, (kind, label, target) in enumerate(
            sorted(links or [], key=lambda x: -len(x[1]))):
        esc = _html.escape(label)
        if esc not in out:
            continue
        if kind == "player":
            pid = getattr(target, "id", None)
            href = f"player:{pid if pid is not None else label}"
        else:
            href = f"team:{label}"
        anchor = (f'<a href="{_html.escape(href, quote=True)}" '
                  f'style="color:#6db3f2;text-decoration:none;">{esc}</a>')
        token = f"\x00{i}\x00"
        placeholders[token] = anchor
        out = out.replace(esc, token)
    for token, anchor in placeholders.items():
        out = out.replace(token, anchor)
    return out


# ---------------------------------------------------------------------------
# custom columns / saved views (pure model; QSettings persists in UI)
# ---------------------------------------------------------------------------

COLUMNS = [
    ("tier", "Tier"), ("deadline", "Deadline"), ("sender", "Sender"),
    ("subject", "Subject"), ("category", "Category"), ("date", "Date"),
    ("flags", "Flags"),
]
COLUMN_KEYS = [k for k, _ in COLUMNS]
DEFAULT_COLUMNS = ["tier", "deadline", "sender", "subject", "date", "flags"]

BUILTIN_VIEWS = [
    {"name": "Workflow (due first)", "filter": "workflow", "search": "",
     "columns": list(DEFAULT_COLUMNS), "builtin": True},
    {"name": "Blockers only", "filter": "blocker", "search": "",
     "columns": list(DEFAULT_COLUMNS), "builtin": True},
    {"name": "Decisions", "filter": "decision", "search": "",
     "columns": list(DEFAULT_COLUMNS), "builtin": True},
    {"name": "FYI / news", "filter": "fyi", "search": "",
     "columns": ["sender", "subject", "category", "date", "flags"],
     "builtin": True},
    {"name": "Unread", "filter": "unread", "search": "",
     "columns": list(DEFAULT_COLUMNS), "builtin": True},
]


def validate_view(view):
    """Normalize a view dict or return None if unusable."""
    if not isinstance(view, dict):
        return None
    name = str(view.get("name") or "").strip()
    if not name:
        return None
    cols = [c for c in (view.get("columns") or []) if c in COLUMN_KEYS]
    if "subject" not in cols:
        cols.append("subject")
    return {"name": name[:60],
            "filter": str(view.get("filter") or "workflow"),
            "search": str(view.get("search") or "")[:200],
            "columns": cols or list(DEFAULT_COLUMNS),
            "builtin": bool(view.get("builtin"))}


def views_to_json(views):
    clean = [v for v in (validate_view(v) for v in views or [])
             if v and not v["builtin"]]
    return json.dumps(clean)


def views_from_json(raw):
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    out, seen = [], set()
    for v in data:
        cv = validate_view(v)
        if cv and not cv["builtin"] and cv["name"] not in seen:
            seen.add(cv["name"])
            out.append(cv)
    return out


def matches_view_filter(msg, fkey, today):
    tier, _dl, _days = classify(msg, today)
    if fkey in ("workflow", "all"):
        return True
    if fkey == "blocker":
        return tier == TIER_BLOCKER
    if fkey == "decision":
        return tier in (TIER_BLOCKER, TIER_DECISION)
    if fkey == "fyi":
        return tier == TIER_FYI
    if fkey == "unread":
        return not getattr(msg, "is_read", True)
    if fkey == "urgent":
        return bool(getattr(msg, "is_urgent", False))
    if fkey == "saved":
        return bool(getattr(msg, "is_saved", False))
    return str(getattr(msg, "category", "General") or "General") == fkey
