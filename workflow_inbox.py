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
SOFT_TYPES = {"postmatch_presser", "fallout"}
# Types that never block even when due (they have their own flow).
NEVER_BLOCK = {"game_day", "postmatch_presser", "fallout"}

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


def _own_deadline(data):
    """The date a message's own data names, or None."""
    for key in ("match_deadline", "trade_deadline", "deadline"):
        d = _as_date(data.get(key)) if isinstance(data, dict) else None
        if d is not None:
            return d
    return None


def deadline_for(msg, today=None):
    """The game-calendar deadline for a decision message, or None.

    A response_deadline stamped from the wall clock (old producers used
    date.today()) is only trusted when it sits in a sane window around
    the sent date / today; otherwise sent+window wins.
    """
    if not is_decision(msg):
        return None
    named = _own_deadline(getattr(msg, "action_data", None) or {})
    if named is not None:
        return named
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
            explicit = _own_deadline(data)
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
# Every player/team name in the inbox is a link -- not just exact
# full names from structured fields.  Generated mail routinely says
# "Aho", "Sebastian", "S. Aho", "the Hurricanes", "NY Islanders" or
# "Bakersfield Condors"; the scanner below resolves those forms
# against the live pools, disambiguating duplicates by message
# context (related ids, full-name mentions elsewhere in the same
# message, related/sender/user team) and refusing to link when the
# context cannot separate candidates -- a missing link beats a
# mislink to the wrong player.  Staff-role context ("head coach
# Gary Martin", a scout sender who shares a player's name) never
# links to a player profile.

import unicodedata as _unicodedata

LINK_COLOR = "#6db3f2"
_LINK_STYLE = f"color:{LINK_COLOR};text-decoration:none;"

# Single tokens that are also ordinary English: a bare mention needs
# message-context evidence, uniqueness in the pool is not enough.
_COMMON_WORDS = {
    "will", "mark", "bill", "chase", "hunter", "grant", "cole",
    "reed", "read", "wade", "brown", "white", "black", "green",
    "king", "young", "long", "short", "best", "west", "east",
    "north", "south", "stone", "wood", "woods", "field", "fields",
    "hill", "hall", "ford", "lane", "page", "price", "rich",
    "sharp", "smart", "strong", "swift", "wild", "stars", "star",
    "kings", "blues", "jets", "sharks", "ducks", "flames",
    "rangers", "devils", "capitals", "senators", "wings",
    "knights", "jackets", "leafs", "avalanche", "lightning",
    "predators", "panthers", "sabres", "flyers", "penguins",
    "islanders", "bruins", "hurricanes", "canadiens", "oilers",
    "canucks", "kraken", "mammoth", "blackhawks", "summer",
    "winter", "spring", "fall", "march", "may", "june", "august",
    "christian", "angel", "victor", "roman", "frank", "earnest",
    "ernest", "justice", "chance", "cash", "duke", "earl", "guy",
    "major", "general", "coach", "scout", "agent", "owner",
}
_PARTICLES = {"van", "von", "de", "der", "den", "del", "della",
              "di", "du", "la", "le", "ter", "ten", "dos", "das"}
_ROLE_PREV = {"coach", "scout", "agent", "gm", "manager", "owner",
              "president", "director", "trainer", "doctor"}
_TEAM_PREV = {"the", "at", "vs", "versus", "against", "from", "for",
              "with", "over", "beat", "beaten", "host", "hosts",
              "visit", "visits", "face", "faces", "play", "plays"}
_TEAM_NEXT = {
    "win", "won", "wins", "lose", "lost", "loses", "beat",
    "defeated", "announced", "announce", "announces", "sign",
    "signed", "signs", "trade", "traded", "trades", "acquired",
    "acquire", "coach", "gm", "roster", "captain", "goalie",
    "forward", "defenseman", "defenceman", "season", "playoffs",
    "playoff", "game", "games", "home", "road", "opening",
    "host", "hosts", "visit", "visiting", "face", "faces",
    "play", "playing", "lead", "leads", "trail", "trails", "are",
    "were", "have", "has", "will", "would", "confirmed",
    "reported", "placed", "recalled", "assigned", "activated",
    "management", "front", "office", "bench", "power", "penalty",
    "scoring", "streak", "record", "division", "conference",
    "fans", "arena", "organization", "organisation", "club",
    "vs", "versus",
    "team", "lineup", "dressing", "injured", "injury",
}
_TOKEN_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?", re.UNICODE)


def _fold(s):
    s = _unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not _unicodedata.combining(c))
    return s.replace("’", "'").lower()


def _name_tokens(name):
    """Normalized token tuple for a name ('Jean-Gabriel Pageau' ->
    ('jean', 'gabriel', 'pageau'); possessives stripped)."""
    out = []
    for m in _TOKEN_RE.finditer(str(name or "")):
        out.append(_norm_token(m.group(0))[0])
    return tuple(t for t in out if t)


def _norm_token(raw):
    """(normalized, possessive_suffix_len) for one raw token."""
    folded = _fold(raw)
    if folded.endswith("'s") and len(folded) > 2:
        return folded[:-2], 2
    if folded.endswith("'") and len(folded) > 1:
        return folded[:-1], 1
    return folded, 0


class _Entry(object):
    __slots__ = ("player", "name", "first", "surname", "team_name",
                 "pid", "tier")

    def __init__(self, player, name, first, surname, team_name, tier):
        self.player = player
        self.name = name
        self.first = first
        self.surname = surname
        self.team_name = team_name
        pid = getattr(player, "id", None)
        self.pid = str(pid) if pid is not None else None
        self.tier = tier


class MentionIndex(object):
    """Name pools + mention forms.  Unpacks/indexes as the legacy
    (by_id, by_name, teams) tuple; by_name holds only unambiguous
    full names so a bare-name lookup can never pick the wrong twin."""

    def __init__(self):
        self.by_id = {}
        self.by_name = {}
        self.teams = {}
        self.entries = []
        self.last_context = None    # (message, its MentionContext)
        self.phrases = {}      # token tuple -> [candidate]
        self.singles = {}      # token -> [candidate]
        self.staff_names = set()
        self.user_team_name = ""
        self._team_canon = {}  # full/alias token tuple -> canonical
        self._ahl_parent = {}

    def __iter__(self):
        return iter((self.by_id, self.by_name, self.teams))

    def __getitem__(self, i):
        return (self.by_id, self.by_name, self.teams)[i]

    def __len__(self):
        return 3

    def canonical_team(self, name):
        """Canonical NHL team name for a full/alias team string."""
        if not name:
            return None
        return self._team_canon.get(_name_tokens(name))


class MentionContext(object):
    __slots__ = ("related_ids", "strong_teams", "user_team",
                 "player_ids", "team_names", "sender_type",
                 "sender_tokens")

    def __init__(self):
        self.related_ids = set()
        self.strong_teams = set()
        self.user_team = ""
        self.player_ids = set()
        self.team_names = set()
        self.sender_type = ""
        self.sender_tokens = ()


def _cand(kind, form, entry=None, name=None, tier=0, parent=None):
    return {"kind": kind, "form": form, "entry": entry,
            "name": name, "tier": tier, "parent": parent}


def build_name_index(game):
    """MentionIndex over the same pools the app-wide name-action
    filter indexes (rosters, AHL, prospects, database, free agents,
    draft pool), plus team city/nickname/alias forms, AHL affiliate
    names, and staff names (for mislink suppression)."""
    gm = getattr(game, "game_manager", None) or game
    league = getattr(gm, "league", None) or getattr(game, "league", None)
    index = MentionIndex()

    def pool(v):
        if not v:
            return []
        try:
            return list(v.values()) if isinstance(v, dict) else list(v)
        except Exception:
            return []

    user_team = (getattr(gm, "user_team", None)
                 or getattr(game, "user_team", None))
    index.user_team_name = getattr(user_team, "team_name", "") or ""

    raw_entries = {}   # id(player) -> _Entry (best tier wins)
    ahl_teams = {}     # ahl name -> parent canonical or None

    def add_player(p, team_name, tier):
        nm = (getattr(p, "full_name", "") or getattr(p, "name", "")
              or "").strip()
        if not nm:
            return
        first = (getattr(p, "first_name", "") or "").strip()
        surname = (getattr(p, "last_name", "") or "").strip()
        if not first or not surname:
            toks = nm.split()
            first = first or (toks[0] if toks else "")
            surname = surname or " ".join(toks[1:])
        if not team_name:
            t = getattr(p, "team", None)
            team_name = (getattr(t, "team_name", "") if t is not None
                         else getattr(p, "team_name", "") or "")
        key = id(p)
        old = raw_entries.get(key)
        if old is not None and old.tier <= tier:
            if not old.team_name and team_name:
                old.team_name = team_name
            return
        raw_entries[key] = _Entry(p, nm, first, surname,
                                  team_name or "", tier)

    def add_staff(team):
        for s in pool(getattr(team, "staff", None)):
            nm = (getattr(s, "full_name", "") or getattr(s, "name", "")
                  or " ".join(x for x in (
                      getattr(s, "first_name", ""),
                      getattr(s, "last_name", "")) if x)).strip()
            if nm:
                index.staff_names.add(_name_tokens(nm))

    teams = pool(getattr(league, "teams", None))
    # league.teams carries NHL + AHL clubs together (AHL division
    # is "Unknown"): tier AHL clubs/players below NHL so a bare
    # "Bruins"/"Toronto" resolves to Boston/the Leafs, while full
    # AHL names still link to their own club page.
    _nhl_divisions = {"Atlantic", "Metropolitan", "Central",
                      "Pacific"}

    def _team_tier(t):
        return 0 if getattr(t, "division", "") in _nhl_divisions \
            else 1

    for t in teams:
        tname = getattr(t, "team_name", "") or ""
        if tname:
            index.teams.setdefault(tname, t)
        add_staff(t)
        aff = getattr(t, "affiliate_team", None)
        aff_name = getattr(aff, "team_name", "") if aff is not None \
            else ""
        if aff_name:
            ahl_teams.setdefault(aff_name, tname or None)
            add_staff(aff)
        base_tier = _team_tier(t)
        for attr, tier in (("roster", base_tier), ("ahl_roster", 1),
                           ("prospects", 2)):
            for p in pool(getattr(t, attr, None)):
                add_player(p, tname, tier)
    for src in (league, gm, game):
        for at in pool(getattr(src, "ahl_teams", None)):
            aname = getattr(at, "team_name", "") or ""
            if not aname or aname in index.teams:
                continue
            parent = getattr(at, "parent_team", None)
            ahl_teams.setdefault(
                aname, getattr(parent, "team_name", "") or None)
            add_staff(at)
            for p in pool(getattr(at, "roster", None)):
                add_player(p, aname, 1)
    db = getattr(gm, "database_manager", None)
    for p in pool(getattr(db, "all_players", None)):
        add_player(p, "", 4)
    for attr, tier in (("free_agents", 3), ("draft_prospects", 3),
                       ("prospects", 2)):
        for p in pool(getattr(league, attr, None)):
            add_player(p, "", tier)
        for p in pool(getattr(gm, attr, None)):
            add_player(p, "", tier)

    index.entries = list(raw_entries.values())
    for e in index.entries:
        if e.pid is not None:
            index.by_id.setdefault(e.pid, e.player)
    full_counts = {}
    for e in index.entries:
        full_counts[_name_tokens(e.name)] = \
            full_counts.get(_name_tokens(e.name), 0) + 1
    for e in index.entries:
        if full_counts.get(_name_tokens(e.name)) == 1:
            index.by_name.setdefault(e.name, e.player)

    def reg_phrase(tokens, cand):
        if tokens:
            index.phrases.setdefault(tuple(tokens), []).append(cand)

    def reg_single(token, cand):
        if token:
            index.singles.setdefault(token, []).append(cand)

    # -- player forms -------------------------------------------------
    for e in index.entries:
        full = _name_tokens(e.name)
        first_toks = _name_tokens(e.first)
        sur_toks = _name_tokens(e.surname)
        if not full:
            continue
        reg_phrase(full, _cand("player", "full", e, tier=e.tier))
        if first_toks and sur_toks:
            combo = first_toks + sur_toks
            if combo != full:
                reg_phrase(combo, _cand("player", "full", e,
                                        tier=e.tier))
            reg_phrase((first_toks[0][:1],) + sur_toks,
                       _cand("player", "initial", e, tier=e.tier))
        if len(sur_toks) > 1:
            reg_phrase(sur_toks, _cand("player", "surname", e,
                                       tier=e.tier))
        if sur_toks:
            last = sur_toks[-1]
            if len(last) >= 2:
                reg_single(last, _cand("player", "surname", e,
                                       tier=e.tier))
            # Hyphenated surname parts ("Hopkins" for
            # Nugent-Hopkins) and particle-free surname.
            for part in sur_toks[:-1]:
                if len(part) >= 3 and part not in _PARTICLES:
                    reg_single(part, _cand("player", "surname_part",
                                           e, tier=e.tier))
        if first_toks and len(first_toks[0]) >= 2:
            reg_single(first_toks[0],
                       _cand("player", "first", e, tier=e.tier))

    # -- team forms ---------------------------------------------------
    multi_nick = {("golden", "knights"), ("blue", "jackets"),
                  ("maple", "leafs"), ("red", "wings"),
                  ("hockey", "club"), ("wolf", "pack"),
                  ("ice", "hogs"), ("silver", "knights"),
                  ("fire", "birds"), ("thunder", "birds")}
    # IceHogs/Thunderbirds/Firebirds are one token; keep the two-
    # token spellings too via the multi set above where relevant.

    def team_forms(name, city, kind, tier, parent=None):
        toks = _name_tokens(name)
        if not toks:
            return
        reg_phrase(toks, _cand(kind, "full", name=name, tier=tier,
                               parent=parent))
        if kind == "team":
            index._team_canon.setdefault(toks, name)
        # NY <-> New York, St <-> Saint aliases.
        aliases = []
        if toks[:1] == ("ny",):
            aliases.append(("new", "york") + toks[1:])
        if toks[:2] == ("new", "york"):
            aliases.append(("ny",) + toks[2:])
        if toks[:1] == ("st",):
            aliases.append(("saint",) + toks[1:])
        if toks[:1] == ("saint",):
            aliases.append(("st",) + toks[1:])
        for alias in aliases:
            reg_phrase(alias, _cand(kind, "full", name=name,
                                    tier=tier, parent=parent))
            if kind == "team":
                index._team_canon.setdefault(alias, name)
        # Nickname = trailing token(s); city = the rest (or the
        # team's own city field when it prefixes the name).
        city_toks = _name_tokens(city)
        if city_toks and toks[:len(city_toks)] == city_toks \
                and len(toks) > len(city_toks):
            nick = toks[len(city_toks):]
        elif len(toks) >= 3 and toks[-2:] in multi_nick:
            nick = toks[-2:]
            city_toks = toks[:-2]
        elif len(toks) >= 2:
            nick = toks[-1:]
            city_toks = toks[:-1]
        else:
            nick, city_toks = toks, ()
        if len(nick) > 1:
            reg_phrase(nick, _cand(kind, "nickname", name=name,
                                   tier=tier, parent=parent))
        if nick:
            reg_single(nick[-1], _cand(kind, "nickname", name=name,
                                       tier=tier, parent=parent))
        # Alias city forms for NY clubs ("New York" / "NY").
        city_variants = [city_toks]
        if city_toks[:1] == ("ny",):
            city_variants.append(("new", "york") + city_toks[1:])
        if city_toks[:2] == ("new", "york"):
            city_variants.append(("ny",) + city_toks[2:])
        for cv in city_variants:
            if len(cv) > 1:
                reg_phrase(cv, _cand(kind, "city", name=name,
                                     tier=tier, parent=parent))
            elif cv:
                reg_single(cv[0], _cand(kind, "city", name=name,
                                        tier=tier, parent=parent))

    for tname, t in index.teams.items():
        team_forms(tname, getattr(t, "city", "") or "", "team",
                   _team_tier(t))
        abbr = (getattr(t, "abbreviation", "")
                or getattr(t, "abbr", "") or "")
        if abbr:
            reg_single(_fold(abbr),
                       _cand("team", "abbr", name=tname, tier=0))
    for aname, parent in ahl_teams.items():
        if aname in index.teams:
            continue
        index._ahl_parent[aname] = parent
        team_forms(aname, "", "ahl", 1, parent=parent)
    return index


def name_index_fingerprint(game):
    """Cheap identity of everything build_name_index reads.

    Building the mention index registers ~10k name forms over
    ~6k players (0.2s+); the inbox refreshes on every visit and
    after every action.  This fingerprint (team/player/staff
    membership) lets the screen reuse the index until a trade,
    signing, call-up or new career actually changes the pools.
    """
    gm = getattr(game, "game_manager", None) or game
    league = getattr(gm, "league", None) or getattr(game, "league", None)

    def pool(v):
        if not v:
            return []
        try:
            return list(v.values()) if isinstance(v, dict) else list(v)
        except Exception:
            return []

    h = 1469598103934665603

    def mix(value):
        nonlocal h
        h = ((h ^ hash(value)) * 1099511628211) & 0xFFFFFFFFFFFFFFFF

    user_team = (getattr(gm, "user_team", None)
                 or getattr(game, "user_team", None))
    mix(getattr(user_team, "team_name", "") or "")
    for t in pool(getattr(league, "teams", None)):
        mix(getattr(t, "team_name", "") or "")
        mix(getattr(t, "division", "") or "")
        aff = getattr(t, "affiliate_team", None)
        mix(getattr(aff, "team_name", "") if aff is not None else "")
        for attr in ("roster", "ahl_roster", "prospects"):
            for pl in pool(getattr(t, attr, None)):
                mix((getattr(pl, "id", None),
                     getattr(pl, "full_name", "") or ""))
        for st in pool(getattr(t, "staff", None)):
            mix((getattr(st, "first_name", ""),
                 getattr(st, "last_name", "")))
    db = getattr(gm, "database_manager", None)
    for pl in pool(getattr(db, "all_players", None)):
        mix((getattr(pl, "id", None),
             getattr(pl, "full_name", "") or ""))
    for attr in ("free_agents", "draft_prospects", "prospects"):
        for src in (league, gm):
            for pl in pool(getattr(src, attr, None)):
                mix((getattr(pl, "id", None),
                     getattr(pl, "full_name", "") or ""))
    return h


def _ensure_index(index, game=None):
    if isinstance(index, MentionIndex):
        return index
    # Legacy plain tuple: rebuild forms from what it carries.
    idx = MentionIndex()
    try:
        by_id, by_name, teams = index
    except Exception:
        return idx
    idx.by_id, idx.teams = dict(by_id or {}), dict(teams or {})
    seen = set()
    for nm, p in (by_name or {}).items():
        if id(p) in seen:
            continue
        seen.add(id(p))
        toks = str(nm).split()
        idx.entries.append(_Entry(
            p, nm, toks[0] if toks else "",
            " ".join(toks[1:]), "", 0))
    idx.by_name = dict(by_name or {})
    # Re-register forms by running the same registration the rich
    # builder uses, via a shim game is overkill; register inline.
    for e in idx.entries:
        full = _name_tokens(e.name)
        first_toks = _name_tokens(e.first)
        sur_toks = _name_tokens(e.surname)
        if full:
            idx.phrases.setdefault(full, []).append(
                _cand("player", "full", e))
        if first_toks and sur_toks:
            idx.phrases.setdefault(
                (first_toks[0][:1],) + sur_toks, []).append(
                _cand("player", "initial", e))
            if len(sur_toks) > 1:
                idx.phrases.setdefault(sur_toks, []).append(
                    _cand("player", "surname", e))
            if len(sur_toks[-1]) >= 2:
                idx.singles.setdefault(sur_toks[-1], []).append(
                    _cand("player", "surname", e))
            if len(first_toks[0]) >= 2:
                idx.singles.setdefault(first_toks[0], []).append(
                    _cand("player", "first", e))
    for tname in idx.teams:
        toks = _name_tokens(tname)
        if toks:
            idx.phrases.setdefault(toks, []).append(
                _cand("team", "full", name=tname))
            idx._team_canon.setdefault(toks, tname)
            if len(toks) >= 2:
                idx.singles.setdefault(toks[-1], []).append(
                    _cand("team", "nickname", name=tname))
                if len(toks[:-1]) == 1:
                    idx.singles.setdefault(toks[0], []).append(
                        _cand("team", "city", name=tname))
    return idx


def _tokenize(text):
    toks = []
    for m in _TOKEN_RE.finditer(text):
        raw = m.group(0)
        norm, poss = _norm_token(raw)
        if not norm:
            continue
        # Sentence start: previous non-space/quote character.
        j = m.start() - 1
        while j >= 0 and text[j] in " \t\"'“”‘’([{*":
            j -= 1
        toks.append({
            "raw": raw, "norm": norm, "start": m.start(),
            "end": m.end(), "name_end": m.end() - poss,
            "possessive": poss > 0,
            "cap": raw[:1].isupper(),
            "upper": raw.isupper() and len(raw) > 1,
            "sentence_start": j < 0 or text[j] in ".!?\n",
        })
    return toks


def _cap_ok(toks, form):
    if form == "abbr":
        return len(toks) == 1 and toks[0]["upper"]
    if form == "initial":
        return (toks[0]["cap"] and len(toks[0]["raw"]) == 1
                and all(t["cap"] or t["norm"] in _PARTICLES
                        for t in toks[1:]))
    return all(t["cap"] or t["norm"] in _PARTICLES for t in toks)


def _resolve(cands, ctx, toks, i, n, field, all_toks):
    """Pick one candidate or None (never guess between twins)."""
    if not cands:
        return None
    form = cands[0]["form"]
    # Staff-role context never links to a player profile.
    prev = all_toks[i - 1]["norm"] if i > 0 else ""
    nxt = [t["norm"] for t in all_toks[i + n:i + n + 5]]
    staff_ctx = prev in _ROLE_PREV or (
        nxt[:3] == ["has", "been", "named"]
        or nxt[:2] == ["named", "head"]
        or (nxt[:1] == ["named"] and "coach" in nxt[:4]))
    players = [c for c in cands if c["kind"] == "player"]
    teams = [c for c in cands if c["kind"] in ("team", "ahl")]
    if staff_ctx and players:
        players = [c for c in players
                   if c["entry"].pid in ctx.related_ids]
        if not players and not teams:
            return None
        cands = players + teams
        if not cands:
            return None
    if field == "sender" and players:
        stype = (ctx.sender_type or "").strip().lower()
        sender_is_name = ctx.sender_tokens == tuple(
            t["norm"] for t in toks)
        if sender_is_name and stype not in ("player", "team", ""):
            players = [c for c in players
                       if c["entry"].pid in ctx.related_ids]
            cands = players + teams
            if not cands:
                return None

    def pick_player(pool):
        if not pool:
            return None
        for evidence in (
                lambda e: e.pid in ctx.related_ids,
                lambda e: e.pid in ctx.player_ids,
                lambda e: e.team_name in ctx.strong_teams,
                lambda e: e.team_name == ctx.user_team
                and bool(ctx.user_team)):
            hit = [c for c in pool if evidence(c["entry"])]
            if len(hit) == 1:
                return hit[0], True
            if hit:
                pool = hit
        return None, False

    def pick_team(pool):
        if not pool:
            return None, False
        for evidence in (
                lambda c: c["name"] in ctx.strong_teams
                or c.get("parent") in ctx.strong_teams,
                lambda c: c["name"] in ctx.team_names,
                lambda c: c["name"] == ctx.user_team
                or c.get("parent") == ctx.user_team):
            hit = [c for c in pool if evidence(c)]
            if len(hit) == 1:
                return hit[0], True
            if hit:
                pool = hit
        return None, False

    # Mixed player/team forms: context decides; a full team name
    # beats a same-spelled player only with team evidence, and
    # vice versa.  No evidence either way -> no link.
    if players and teams:
        pc, pev = pick_player(players)
        tc, tev = pick_team(teams)
        if pc is not None and pev and not tev:
            return pc
        if tc is not None and tev and not pev:
            return tc
        if form == "full" and len(teams) == 1 and not pev:
            return teams[0]
        if form == "full" and len(players) == 1 and not tev:
            return players[0]
        return None

    if players:
        hit, evidence = pick_player(players)
        if hit is not None:
            return hit
        # Dedupe identical entries (first+surname double forms).
        uniq = {id(c["entry"]): c for c in players}
        pool = list(uniq.values())
        if form in ("full", "initial"):
            if len(pool) == 1:
                return pool[0]
            best = min(c["tier"] for c in pool)
            top = [c for c in pool if c["tier"] == best]
            return top[0] if len(top) == 1 else None
        # Bare surname / first name.
        token = toks[0]["norm"]
        if token in _COMMON_WORDS:
            return None  # needs evidence, and there was none
        if form == "first" and len(pool) > 1:
            return None
        if len(pool) == 1:
            return pool[0]
        best = min(c["tier"] for c in pool)
        top = [c for c in pool if c["tier"] == best]
        if len(top) == 1 and form == "surname":
            return top[0]
        return None

    if teams:
        if form == "city":
            # A city alone is as often a place as a club ("weather
            # in Carolina"): team evidence never bypasses the need
            # for team syntax around a city mention.
            syntax = (prev in _TEAM_PREV
                      or (nxt and nxt[0] in _TEAM_NEXT)
                      or toks[-1]["possessive"])
            if field == "sender" or not syntax:
                return None
        hit, evidence = pick_team(teams)
        if hit is not None:
            return hit
        if form in ("full", "abbr"):
            uniq = {(c["kind"], c["name"]): c for c in teams}
            pool = list(uniq.values())
            if len(pool) == 1:
                return pool[0]
            nhl = [c for c in pool if c["kind"] == "team"]
            return nhl[0] if len(nhl) == 1 else None
        # City / nickname: needs syntax or team evidence.
        syntax = (prev in _TEAM_PREV
                  or (nxt and nxt[0] in _TEAM_NEXT)
                  or toks[-1]["possessive"])
        if form == "nickname" and not toks[0]["sentence_start"] \
                and toks[0]["norm"] not in _COMMON_WORDS:
            syntax = True
        if field == "sender":
            syntax = False
        if not syntax:
            return None
        uniq = {(c["kind"], c["name"]): c for c in teams}
        pool = list(uniq.values())
        if len(pool) == 1:
            return pool[0]
        # "the Bruins" = Boston, not Providence; "Toronto" = the
        # Leafs, not the Marlies.  NHL tier beats AHL tier.
        best = min(c["tier"] for c in pool)
        top = [c for c in pool if c["tier"] == best]
        return top[0] if len(top) == 1 else None
    return None



def find_mentions(text, index, ctx=None, field=None):
    """Resolved mentions in text: [{start,end,kind,label,target,
    href,form}] with spans over the original text."""
    index = _ensure_index(index)
    text = str(text or "")
    if ctx is None:
        ctx = MentionContext()
        ctx.user_team = index.user_team_name
    # Sender who is staff (by name) never links as a player.
    if field == "sender" and ctx.sender_tokens in index.staff_names \
            and (ctx.sender_type or "").strip().lower() \
            not in ("player", "team"):
        ctx = _copy_ctx(ctx)
        ctx.sender_type = ctx.sender_type or "Staff"
    toks = _tokenize(text)
    out = []
    i = 0
    while i < len(toks):
        matched = False
        for n in range(min(4, len(toks) - i), 0, -1):
            span = toks[i:i + n]
            # Phrases are contiguous words: allow only space /
            # hyphen / slash / period(initial) between tokens.
            contiguous = True
            for a, b in zip(span, span[1:]):
                gap = text[a["end"]:b["start"]]
                if not re.fullmatch(r"[\s\-/\.]*", gap or " "):
                    contiguous = False
                    break
            if not contiguous:
                continue
            key = tuple(t["norm"] for t in span)
            cands = index.phrases.get(key) if n > 1 else None
            if cands is None and n == 1:
                cands = index.singles.get(key[0])
            if not cands:
                continue
            # All candidates for a key share a form family; check
            # capitalization against the strongest form present.
            forms = {c["form"] for c in cands}
            if not any(_cap_ok(span, f) for f in forms):
                continue
            cands = [c for c in cands if _cap_ok(span, c["form"])]
            hit = _resolve(cands, ctx, span, i, n, field, toks)
            if hit is None:
                # A recognized multi-word name that cannot be
                # disambiguated: skip the whole phrase so its
                # parts cannot mislink on their own.
                if n > 1:
                    i += n
                    matched = True
                break
            if hit["kind"] == "player":
                e = hit["entry"]
                label, target = e.name, e.player
                href = "player:%s" % (e.pid if e.pid is not None
                                      else e.name)
                title = e.name + ((" — " + e.team_name)
                                  if e.team_name else "")
            elif hit["kind"] == "team":
                label = target = hit["name"]
                href = "team:%s" % label
                title = label
            else:
                label = target = hit["name"]
                href = "ahl:%s" % label
                title = label + ((" (AHL affiliate of %s)"
                                  % hit["parent"])
                                 if hit.get("parent") else " (AHL)")
            out.append({
                "start": span[0]["start"],
                "end": span[-1]["name_end"],
                "kind": hit["kind"], "label": label,
                "target": target, "href": href,
                "form": hit["form"], "title": title,
            })
            i += n
            matched = True
            break
        if not matched:
            i += 1
    return out


def _copy_ctx(ctx):
    out = MentionContext()
    out.related_ids = set(ctx.related_ids)
    out.strong_teams = set(ctx.strong_teams)
    out.user_team = ctx.user_team
    out.player_ids = set(ctx.player_ids)
    out.team_names = set(ctx.team_names)
    out.sender_type = ctx.sender_type
    out.sender_tokens = ctx.sender_tokens
    return out


def _structured_context(msg, index):
    ctx = MentionContext()
    ctx.user_team = index.user_team_name
    if msg is None:
        return ctx
    data = getattr(msg, "action_data", None) or {}
    if not isinstance(data, dict):
        data = {}
    for pid in (getattr(msg, "related_player_id", None),
                data.get("player_id"), data.get("staff_id")):
        if pid is not None:
            ctx.related_ids.add(str(pid))
    cards = data.get("cards")
    if isinstance(cards, list):
        for c in cards:
            if not isinstance(c, dict):
                continue
            if c.get("player_id") is not None:
                ctx.related_ids.add(str(c["player_id"]))
            elif c.get("name") in index.by_name:
                p = index.by_name[c["name"]]
                if getattr(p, "id", None) is not None:
                    ctx.related_ids.add(str(p.id))
    for name in (getattr(msg, "related_team", None),
                 data.get("offering_team_name"),
                 data.get("team_name"),
                 str(getattr(msg, "sender", "") or "")):
        canon = index.canonical_team(name)
        if canon:
            ctx.strong_teams.add(canon)
    ctx.sender_type = str(getattr(msg, "sender_type", "") or "")
    ctx.sender_tokens = _name_tokens(
        str(getattr(msg, "sender", "") or ""))
    return ctx


def mention_context(msg, index, body_cap=12000):
    """Context for resolving partial mentions in one message:
    structured ids/teams plus every unambiguous full-name mention
    in sender+subject+body (so 'Miller' in the subject resolves
    via 'Micah Miller' in the body)."""
    index = _ensure_index(index)
    if msg is None:
        return _structured_context(msg, index)
    # One scan a message: the reading pane asks for it three times.
    key = (id(msg), getattr(msg, "subject", ""), getattr(msg, "content", ""))
    if index.last_context and index.last_context[0] == key:
        return index.last_context[1]
    ctx = _structured_context(msg, index)
    index.last_context = (key, ctx)
    text = "\n".join([
        str(getattr(msg, "sender", "") or ""),
        str(getattr(msg, "subject", "") or ""),
        str(getattr(msg, "content", "") or "")[:body_cap],
    ])
    for m in find_mentions(text, index, ctx):
        if m["form"] in ("full", "initial"):
            if m["kind"] == "player":
                pid = getattr(m["target"], "id", None)
                if pid is not None:
                    ctx.player_ids.add(str(pid))
            elif m["kind"] == "team":
                ctx.team_names.add(m["label"])
                ctx.strong_teams.add(m["label"])
    return ctx


def text_context(text, index):
    """Context for a bare text blob (blocker task row, storyline):
    user team plus full-name mentions inside the blob itself."""
    index = _ensure_index(index)
    ctx = MentionContext()
    ctx.user_team = index.user_team_name
    for m in find_mentions(str(text or ""), index, ctx):
        if m["form"] in ("full", "initial"):
            if m["kind"] == "player":
                pid = getattr(m["target"], "id", None)
                if pid is not None:
                    ctx.player_ids.add(str(pid))
            elif m["kind"] == "team":
                ctx.team_names.add(m["label"])
                ctx.strong_teams.add(m["label"])
    return ctx


def _anchor_html(href, title, inner_html):
    import html as _html
    # style first: the inbox hover handler swaps this exact prefix
    # to the underlined variant for the hovered href.
    return ('<a style="%s" href="%s" title="%s">%s</a>' % (
        _LINK_STYLE, _html.escape(href, quote=True),
        _html.escape(title, quote=True), inner_html))


def linkify_mentions(text, index, ctx=None, msg=None, field=None):
    """Escape text and wrap every resolved player/team mention in
    an anchor (player:<id>, team:<canonical>, ahl:<name>)."""
    import html as _html
    text = str(text or "")
    index = _ensure_index(index)
    if ctx is None:
        ctx = mention_context(msg, index) if msg is not None \
            else text_context(text, index)
    mentions = find_mentions(text, index, ctx, field=field)
    if not mentions:
        return _html.escape(text).replace("\n", "<br>")
    parts, pos = [], 0
    for m in mentions:
        parts.append(_html.escape(text[pos:m["start"]]))
        parts.append(_anchor_html(
            m["href"], m["title"],
            _html.escape(text[m["start"]:m["end"]])))
        pos = m["end"]
    parts.append(_html.escape(text[pos:]))
    return "".join(parts).replace("\n", "<br>")


def message_links(msg, index, cap=None):
    """Ordered [(kind, label, target)] links a message carries.

    kind 'player' -> player object; 'team' -> canonical team name;
    'ahl' -> AHL affiliate name.  Structured ids/teams first, then
    every resolved mention in sender, subject and body (full,
    surname-only, first-name-only, city/nickname, alias forms).
    Deduped by (kind, label); cap=None means no cap (the reader's
    chip row passes a cap -- body/list linkification never does).
    """
    index = _ensure_index(index)
    out, seen = [], set()

    def add(kind, label, target):
        if label and (kind, label) not in seen:
            seen.add((kind, label))
            out.append((kind, label, target))

    ctx = mention_context(msg, index)
    data = getattr(msg, "action_data", None) or {}
    if not isinstance(data, dict):
        data = {}
    for pid in (getattr(msg, "related_player_id", None),
                data.get("player_id")):
        if pid is not None:
            p = index.by_id.get(str(pid))
            if p is not None:
                add("player",
                    getattr(p, "full_name", "") or getattr(p, "name", ""),
                    p)
    cards = data.get("cards")
    if isinstance(cards, list):
        for c in cards:
            if isinstance(c, dict):
                if c.get("player_id") is not None:
                    p = index.by_id.get(str(c["player_id"]))
                    if p is not None:
                        add("player",
                            getattr(p, "full_name", "")
                            or getattr(p, "name", ""), p)
                elif c.get("name") in index.by_name:
                    add("player", c["name"], index.by_name[c["name"]])
    for name in (getattr(msg, "related_team", None),
                 data.get("offering_team_name")):
        canon = index.canonical_team(name)
        if canon:
            add("team", canon, canon)
    sender = str(getattr(msg, "sender", "") or "")
    canon = index.canonical_team(sender)
    if canon:
        add("team", canon, canon)
    for field, text in (
            ("sender", sender),
            (None, str(getattr(msg, "subject", "") or "")),
            (None, str(getattr(msg, "content", "") or "")[:12000])):
        for m in find_mentions(text, index, ctx, field=field):
            add(m["kind"], m["label"], m["target"])
    return out[:cap] if cap is not None else out


def linkify_html(text, links, msg=None, field=None, ctx=None):
    """Escape text, then wrap linked names in <a href=...> anchors.

    `links` may be a MentionIndex (full mention scanning: surname /
    first-name / city / nickname / alias forms, context-resolved)
    or the legacy [(kind, label, target)] list from message_links
    (exact label occurrences, longest first, word-boundary safe).
    hrefs: player:<id-or-name>, team:<canonical>, ahl:<name>.
    """
    import html as _html
    text = str(text or "")
    if isinstance(links, MentionIndex) or ctx is not None:
        return linkify_mentions(text, links, ctx=ctx, msg=msg,
                                field=field)
    # Legacy list mode.
    spans = []
    for kind, label, target in sorted(
            links or [], key=lambda x: -len(x[1])):
        if not label:
            continue
        for m in re.finditer(r"(?<!\w)" + re.escape(label) + r"(?!\w)",
                             text):
            if any(m.start() < e and s < m.end() for s, e, _k, _l, _t
                   in spans):
                continue
            spans.append((m.start(), m.end(), kind, label, target))
    spans.sort()
    parts, pos = [], 0
    for s, e, kind, label, target in spans:
        parts.append(_html.escape(text[pos:s]))
        if kind == "player":
            pid = getattr(target, "id", None)
            href = "player:%s" % (pid if pid is not None else label)
        elif kind == "ahl":
            href = "ahl:%s" % label
        else:
            href = "team:%s" % label
        parts.append(_anchor_html(href, label,
                                  _html.escape(text[s:e])))
        pos = e
    parts.append(_html.escape(text[pos:]))
    return "".join(parts).replace("\n", "<br>")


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
