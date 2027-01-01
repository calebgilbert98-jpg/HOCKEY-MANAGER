"""Trade Center: native Qt port of the web UI trade builder.

Ports web_ui/templates/trades.html + web_ui/screens/trades.py +
web_ui/static/js/trades.js. Calls the game object DIRECTLY -- no Flask,
no HTTP, no command queue.

Game methods used (all real, same as the web bridge called):
  - gm.league.teams, gm.user_team (team objects: team_name, city, name)
  - app.trade_block (players on the block)
  - team.roster / team.ahl_roster / team.prospects / team.draft_picks
  - trade_engine.evaluate_trade(user_assets, partner_assets,
      user_team=..., partner_team=..., perceiver_team=...)
  - trade_engine.ai_consider_trade(partner, give_assets, want_assets,
      user_team=..., retention={...})  (read-only AI verdict)
  - trade_engine.retention_slots_used(team), MAX_RETENTION_SLOTS,
      MAX_RETENTION_PCT
  - trade_engine.apply_retention_dry_run(team, player, pct, extra={...})
  - trade_engine.protection_label(code); codes "top-3"|"top-10"|"lottery"
  - trade_engine.trade_vetoes(from, to, [players], league)
  - trade_engine.will_waive_ntc(player, from, to, league)
  - trade_engine.clause_offer_label(kind)
  - trade_engine.pick_trade_value(pick)   (protection haircut heuristic)
  - transaction_windows.check_window("trade", date, ctx)
  - trade_negotiation.send_offer(app, partner, give, want,
      retention=..., pick_protection=...)
  - trade_negotiation.send_counter(app, neg, give, want,
      retention=..., pick_protection=...)
  - trade_negotiation.get_negotiation(app, id), .asset_summary(...),
      .accept_negotiation(app, id), .decline_negotiation(app, id),
      .find_team(app, name)
  - gm.trade_negotiations (open negotiation threads)
  - gm.trade_history (completed-trade log)
  - MP: game._mp_propose_trade(params, team, manager) on the host machine,
      mp_client.send_action("propose_trade", {...}) on a client machine;
      partner teams flagged via team.is_human_managed.
"""

import re

from native_ui.safe import safe_call
from datetime import date

from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFrame, QGroupBox, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QMessageBox, QProgressBar, QPushButton, QScrollArea, QSplitter,
    QSizePolicy, QTabWidget, QTableWidget, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from native_ui.skin import QColor

from .base import (BaseScreen, clear_layout, SortItem, FlowLayout,
                   empty_state_panels)
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text
from native_ui.team_colors import colors as _team_colors, mix as _mix

# Engine's real protection codes -- never invent others.
PROTECTION_CODES = ("top-3", "top-10", "lottery")
# Retention pct choices offered in the UI (engine max is 50).
RETENTION_OPTIONS = (0, 25, 50)
# Protection valuation haircut for the verdict display (UI heuristic only;
# the engine's pick_trade_value does not price protection).
PROTECTION_HAIRCUT = {"top-3": 0.15, "top-10": 0.25, "lottery": 0.35}


# ---------------------------------------------------------------------------
# helpers (ported from web_ui/screens/trades.py, Flask removed)
# ---------------------------------------------------------------------------

_ACRONYMS = {"pp": "PP", "pk": "PK", "nhl": "NHL", "ahl": "AHL",
             "gm": "GM", "inj": "INJ"}


def _humanize(value):
    """Display label for a raw engine key/value: never show snake_case
    (``awaiting_ai`` -> "Awaiting AI"). Human text passes through."""
    text = str(value or "").strip()
    if "_" not in text:
        return text
    if " " in text:
        return text.replace("_", " ")
    return " ".join(_ACRONYMS.get(part.lower(), part.capitalize())
                    for part in text.split("_") if part)


def _fmt_money(n):
    try:
        n = int(n or 0)
    except Exception:
        return "$0"
    if n < 0:
        return "-" + _fmt_money(-n)
    if n >= 1_000_000:
        return f"${n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"${round(n / 1_000)}K"
    return f"${n:,}"


def _pid(p):
    return str(safe_call(lambda: getattr(p, "id", ""), "", context='trades/_pid') or "")


def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context='trades/_resolve_gm') or game


def _user_team(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.user_team, context='trades/_user_team')
            or safe_call(lambda: getattr(game, "user_team", None), context='trades/_user_team'))


def _league(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.league, context='trades/_league')
            or safe_call(lambda: getattr(game, "league", None), context='trades/_league'))


def _team_name(t):
    if isinstance(t, str):
        return _humanize(t)
    return _humanize(safe_call(
        lambda: getattr(t, "team_name", str(t)), "?",
        context='trades/_team_name') or "?")


def _today(game):
    gm = _resolve_gm(game)
    d = (safe_call(lambda: gm.current_date, context='trades/_today')
         or safe_call(lambda: getattr(game, "current_date", None), context='trades/_today'))
    if isinstance(d, date):
        return d
    return date.today()


def _player_name(p):
    return _humanize(safe_call(
        lambda: getattr(p, "full_name", "?"), "?",
        context='trades/_player_name') or "?")


_POSITION_ABBR = {
    "CENTER": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
    "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD", "GOALIE": "G",
}


def _pos_str(p):
    pos = safe_call(lambda: getattr(p, "primary_position", ""), "", context='trades/_pos_str')
    s = str(getattr(pos, "value", pos) or "")
    if "." in s:
        s = s.split(".")[-1]
    s = s.strip().upper()
    return _POSITION_ABBR.get(s, s or "?")


def _player_ovr(p):
    fn = safe_call(lambda: getattr(p, "overall_rating", None), context='trades/_player_ovr')
    if callable(fn):
        v = safe_call(fn, 0, context='trades/_player_ovr') or 0
        if v:
            return int(v)
    return safe_call(lambda: int(getattr(p, "overall", 0) or 0), 0, context='trades/_player_ovr') or 0


def _player_age(p):
    return safe_call(lambda: int(getattr(p, "age", 0) or 0), 0, context='trades/_player_age') or 0


def _player_cap_hit(p):
    hit = safe_call(lambda: int(getattr(getattr(p, "contract", None),
                                   "salary", 0) or 0), 0, context='trades/_player_cap_hit')
    if not hit:
        hit = safe_call(lambda: int(getattr(p, "salary", 0) or 0), 0, context='trades/_player_cap_hit')
    hit -= safe_call(lambda: int(getattr(p, "retained_amount", 0) or 0), 0, context='trades/_player_cap_hit')
    return max(0, hit)


def _player_injured(p):
    return bool(safe_call(lambda: getattr(p, "injured", False), False, context='trades/_player_injured')
                or safe_call(lambda: getattr(p, "is_injured", False), False, context='trades/_player_injured'))


def _player_captaincy(p):
    c = safe_call(lambda: getattr(p, "captaincy", ""), "", context='trades/_player_captaincy') or ""
    if c:
        return str(c)
    if safe_call(lambda: getattr(p, "is_captain", False), False, context='trades/_player_captaincy'):
        return "C"
    if safe_call(lambda: getattr(p, "is_alternate", False), False, context='trades/_player_captaincy'):
        return "A"
    return ""


def _contract_years(p):
    c = safe_call(lambda: getattr(p, "contract", None),
                  context='trades/_contract_years')
    y = safe_call(lambda: getattr(c, "years_remaining", None),
                  context='trades/_contract_years')
    if y is None:
        y = safe_call(lambda: getattr(p, "contract_years", 0),
                      context='trades/_contract_years')
    return safe_call(lambda: int(y or 0), 0,
                     context='trades/_contract_years') or 0


def _clause(p):
    c = safe_call(lambda: getattr(p, "contract", None),
                  context='trades/_clause')
    if safe_call(lambda: bool(getattr(c, "no_movement_clause", False)),
                 False, context='trades/_clause'):
        return "NMC"
    if safe_call(lambda: bool(getattr(c, "no_trade_clause", False)),
                 False, context='trades/_clause'):
        return "NTC"
    return ""


def _pstat(p, field):
    st = safe_call(lambda: getattr(p, "stats", None),
                   context='trades/_pstat')
    v = safe_call(lambda: getattr(st, field, None),
                  context='trades/_pstat')
    if v is None:
        v = safe_call(lambda: getattr(p, field, 0), 0,
                      context='trades/_pstat')
    return v or 0


def _form(p):
    """(text, sort_key) season form: skaters GP G-A-P, goalies GP SV%."""
    gp = int(_pstat(p, "games_played") or 0)
    if _pos_str(p) == "G":
        sv = float(_pstat(p, "save_percentage") or 0)
        if sv > 1.5:
            sv = sv / 100.0
        w = int(_pstat(p, "wins") or 0)
        return (f"{gp}gp {w}W .{int(round(sv * 1000)):03d}" if gp
                else "—", sv * 100)
    g = int(_pstat(p, "goals") or 0)
    a = int(_pstat(p, "assists") or 0)
    return (f"{gp}gp {g}-{a}-{g + a}" if gp else "—", g + a)


def _team_record(t):
    w = safe_call(lambda: int(getattr(t, "wins", 0) or 0), 0,
                  context='trades/_team_record') or 0
    l = safe_call(lambda: int(getattr(t, "losses", 0) or 0), 0,
                  context='trades/_team_record') or 0
    otl = safe_call(lambda: int(getattr(t, "ot_losses", 0)
                                or getattr(t, "otl", 0) or 0), 0,
                    context='trades/_team_record') or 0
    return f"{w}-{l}-{otl}", (
        2 * w + otl + getattr(t, "bonus_points", 0))


def _cap_space(team):
    """Real cap room via salary_cap_system; None when unavailable."""
    if team is None:
        return None
    try:
        from salary_cap_system import cap_space
        return int(cap_space(team))
    except Exception:
        return None


def _ovr_color(ovr):
    """Shared ramp: gold 85+, green 75-84, white 60-74, red <60."""
    from native_ui.palette import rating_color
    return rating_color(ovr)


def _team_fg(name):
    return _mix(_team_colors(name)["primary"], "#ffffff", 0.45)


def _team_trade_lists(team):
    """(players, picks) the game lets a team trade."""
    players = []
    for attr, level in (("roster", "NHL"), ("ahl_roster", "AHL"),
                        ("prospects", "Prospects")):
        for p in safe_call(lambda: list(getattr(team, attr, None) or []), [], context='trades/_team_trade_lists') or []:
            players.append((p, level))
    picks = []
    by_year = safe_call(lambda: dict(getattr(team, "draft_picks", None) or {}),
                    {}, context='trades/_team_trade_lists') or {}
    for year in sorted(by_year.keys()):
        for pk in safe_call(lambda: list(by_year.get(year) or []), [], context='trades/_team_trade_lists') or []:
            picks.append(pk)
    return players, picks


def _find_team(game, team_id):
    """Match a team by name, city+name, or abbr."""
    if not team_id:
        return None
    league = _league(game)
    teams = safe_call(lambda: list(getattr(league, "teams", None) or []), [], context='trades/_find_team') or []
    want = str(team_id).strip().lower()
    for t in teams:
        cands = {
            _team_name(t).lower(),
            f"{safe_call(lambda: getattr(t, 'city', ''), '', context='trades/_find_team')} "
            f"{safe_call(lambda: getattr(t, 'name', ''), '', context='trades/_find_team')}".strip().lower(),
        }
        if want in cands:
            return t
    return None


def _trade_engine():
    try:
        import trade_engine
        return trade_engine
    except Exception:
        return None


def _pick_label(pk):
    year = safe_call(lambda: int(getattr(pk, "year", 0) or 0), 0, context='trades/_pick_label')
    rnd = safe_call(lambda: int(getattr(pk, "round", 0) or 0), 0, context='trades/_pick_label')
    orig = safe_call(lambda: str(getattr(pk, "original_team", "") or ""), "", context='trades/_pick_label')
    cur = safe_call(lambda: str(getattr(pk, "current_team", "") or ""), "", context='trades/_pick_label')
    suffix = {1: "st", 2: "nd", 3: "rd"}.get(rnd % 10, "th") \
        if not (11 <= (rnd % 100) <= 13) else "th"
    if orig and cur and orig != cur:
        return f"{year} {rnd}{suffix} (from {_humanize(orig)})"
    return f"{year} {rnd}{suffix}"


def _protection_label(code):
    te = _trade_engine()
    if te:
        lab = safe_call(lambda: te.protection_label(code), "", context='trades/_protection_label')
        if lab:
            return _humanize(lab)
    return _humanize(str(code or "").replace("-", " "))


def retention_slots_summary(team):
    """{used, max} retention slots for a club."""
    te = _trade_engine()
    used = safe_call(lambda: int(te.retention_slots_used(team)), 0, context='trades/retention_slots_summary') if te else 0
    mx = safe_call(lambda: int(te.MAX_RETENTION_SLOTS), 3, context='trades/retention_slots_summary') if te else 3
    return {"used": max(0, used), "max": max(1, mx)}


def parse_retention_terms(raw, valid_pids=None):
    """Sanitize retention terms -> {str pid: float pct} (0 < pct <= 50)."""
    te = _trade_engine()
    cap = safe_call(lambda: float(te.MAX_RETENTION_PCT), 50.0, context='trades/parse_retention_terms') if te else 50.0
    out = {}
    items = raw.items() if isinstance(raw, dict) else []
    for k, v in items:
        pid = str(k)
        if valid_pids is not None and pid not in {str(x) for x in valid_pids}:
            continue
        try:
            pct = float(v)
        except Exception:
            continue
        if 0 < pct <= cap:
            out[pid] = pct
    return out


def parse_protection_terms(raw, valid_pick_ids=None):
    """Sanitize pick protection -> {str pick id: code} (real codes only)."""
    out = {}
    items = raw.items() if isinstance(raw, dict) else []
    for k, v in items:
        kid = str(k)
        if valid_pick_ids is not None and \
                kid not in {str(x) for x in valid_pick_ids}:
            continue
        code = str(v or "").strip()
        if code in PROTECTION_CODES:
            out[kid] = code
    return out


def validate_retention_terms(team, players, retention_terms):
    """Dry-run retention terms against the real engine rules.

    Returns (ok, [error strings]).
    """
    te = _trade_engine()
    if not retention_terms:
        return True, []
    if te is None or team is None:
        return False, ["Trade engine unavailable for retention check."]
    by_id = {}
    for p in players or []:
        by_id[_pid(p)] = p
    errors = []
    for pid, pct in retention_terms.items():
        player = by_id.get(str(pid))
        if player is None:
            errors.append(f"Retention target {pid} is not in the deal.")
            continue
        others = {k: v for k, v in retention_terms.items()
                  if str(k) != str(pid)}
        ok, msg = safe_call(
            lambda: te.apply_retention_dry_run(team, player, pct,
                                              extra=others),
            (False, "retention check failed"), context='trades/validate_retention_terms')
        if not ok:
            errors.append(f"{_player_name(player)}: {msg}")
    return (len(errors) == 0), errors


def protection_value_adjustment(pick_objs, protection_terms, te=None):
    """Heuristic point discount for protected outgoing picks (display)."""
    te = te or _trade_engine()
    if not protection_terms or te is None:
        return 0
    adj = 0
    for pk in pick_objs or []:
        code = (protection_terms or {}).get(_pid(pk))
        haircut = PROTECTION_HAIRCUT.get(code)
        if not haircut:
            continue
        val = safe_call(lambda: te.pick_trade_value(pk), 0, context='trades/protection_value_adjustment') or 0
        adj += int(round(val * haircut))
    return adj


def deal_terms_note(give_players, give_pick_objs, retention_terms,
                    protection_terms, want_players=None, acquire_terms=None):
    """Human-readable summary of the deal's retention/protection terms."""
    te = _trade_engine()
    bits = []
    for p in give_players or []:
        pct = (retention_terms or {}).get(_pid(p))
        if pct:
            amt = int(round(_player_cap_hit(p)
                            * min(float(pct), 50.0) / 100.0))
            bits.append(f"you retain {float(pct):g}% "
                        f"({_fmt_money(amt)}) on {_player_name(p)}")
    for p in want_players or []:
        pct = (acquire_terms or {}).get(_pid(p))
        if pct:
            amt = int(round(_player_cap_hit(p)
                            * min(float(pct), 50.0) / 100.0))
            bits.append(f"they retain {float(pct):g}% "
                        f"({_fmt_money(amt)}) on {_player_name(p)}")
    for pk in give_pick_objs or []:
        code = (protection_terms or {}).get(_pid(pk))
        if code:
            label = safe_call(lambda: te.protection_label(code), code, context='trades/deal_terms_note') \
                if te else code
            bits.append(f"{_pick_label(pk)} is {str(label).lower()}")
    if not bits:
        return ""
    return "Deal terms: " + "; ".join(bits) + "."


def _trade_window_state(game):
    """(frozen: bool, reason: str). Never raises."""
    try:
        import transaction_windows as _tw
    except Exception:
        return False, ""
    try:
        league = _league(game)
        today = _today(game)
        allowed, reason = _tw.check_window(
            "trade", today, {"league": league, "date_str": str(today)})
        if not allowed:
            return True, str(reason or "Trades are frozen.")
        return False, ""
    except Exception:
        return False, ""


def _preflight_flag(te, player, from_team, to_team, league, partner_name):
    """One player's clause preflight. None when no clause bites."""
    try:
        vetoes = te.trade_vetoes(from_team, to_team, [player], league)
        if not vetoes:
            return None
        v = vetoes[0]
        kind = str(v.get("clause") or "")
        detail = str(v.get("detail") or "")
        name = _player_name(player)
        pid = _pid(player)
        if kind == "OFFER-SHEET-NO-TRADE":
            return {"player_id": pid, "name": name, "clause": kind,
                    "detail": detail, "waive_likely": False,
                    "waive_note": detail, "hard_block": True}
        try:
            wok, why = te.will_waive_ntc(player, from_team, to_team, league)
        except Exception:
            wok, why = False, "consent check unavailable"
        clause_label = safe_call(
            lambda: te.clause_offer_label(
                {"nmc": "nmc", "ntc": "ntc", "M-NTC": "mntc"}.get(
                    kind, "none")),
            "none", context='trades/_preflight_flag') or kind
        return {"player_id": pid, "name": name, "clause": kind,
                "clause_label": clause_label, "detail": detail,
                "waive_likely": bool(wok), "waive_note": str(why or ""),
                "hard_block": False}
    except Exception:
        return None

# ---------------------------------------------------------------------------
# NTC/NMC consent preflight dialog (desktop parity, windows.py:~6212)
# ---------------------------------------------------------------------------

class _ConsentDialog(QDialog):
    """Modal consent preflight.

    Lists flagged clause players (ours = asked to waive; theirs = heads-up).
    Hard-block case (offer-sheet-match year) gets "Back to the deal" only.
    Dismiss = safe default (don't send). Returns True only via "Send anyway".
    """

    def __init__(self, parent, our_flags, their_flags, partner_name):
        super().__init__(parent)
        self.setWindowTitle("Trade protection")
        self.setMinimumWidth(560)
        self._send = False
        hard = any(f.get("hard_block") for f in our_flags + their_flags)

        layout = QVBoxLayout(self)
        title = QLabel("Trade blocked" if hard else "Trade protection")
        title.setObjectName("dialog-title")
        style_text(title, None, 18, "bold")
        layout.addWidget(title)

        def flag_card(f, ours):
            card = QGroupBox()
            card.setProperty("untitled", "true")
            cl = QVBoxLayout(card)
            head = QLabel(f"{f['name']}  —  "
                          f"{f.get('clause_label') or f.get('clause', '')}")
            style_text(head, None, None, "bold")
            cl.addWidget(head)
            if f.get("detail"):
                d = QLabel(f["detail"])
                d.setWordWrap(True)
                style_text(d, "muted2")
                cl.addWidget(d)
            if f.get("hard_block"):
                w = QLabel("Cannot be traded for one year — no consent ask "
                           "applies. Remove this player to send the offer.")
                style_text(w, "danger")
            else:
                wt = (("Likely to waive" if f.get("waive_likely")
                       else "May refuse")
                      + (": " + f["waive_note"] if f.get("waive_note") else ""))
                w = QLabel(wt)
                w.setStyleSheet(
                    f"color: {TOKENS['good']};" if f.get("waive_likely")
                    else f"color: {TOKENS['warn2']};")
            w.setWordWrap(True)
            cl.addWidget(w)
            if ours and not f.get("hard_block"):
                a = QLabel("He will be asked to waive for a move to "
                           f"{partner_name or 'the other club'} when the "
                           "offer is sent.")
            elif not ours and not f.get("hard_block"):
                a = QLabel("Their camp will be asked to waive — a refusal "
                           "kills the deal 1-3 days from now.")
            else:
                a = None
            if a:
                a.setWordWrap(True)
                style_text(a, "muted2")
                cl.addWidget(a)
            return card

        if our_flags:
            sec = QLabel("Your players with clauses — each will be asked "
                         "to waive:")
            style_text(sec, None, None, "bold", extra="margin-top: 8px;")
            layout.addWidget(sec)
            for f in our_flags:
                layout.addWidget(flag_card(f, True))
        if their_flags:
            sec = QLabel("Their players with clauses — heads-up, refusal "
                         "kills the deal:")
            style_text(sec, None, None, "bold", extra="margin-top: 8px;")
            layout.addWidget(sec)
            for f in their_flags:
                layout.addWidget(flag_card(f, False))
        if not our_flags and not their_flags:
            layout.addWidget(QLabel("No trade protection on either side."))

        btns = QDialogButtonBox()
        if hard:
            back = btns.addButton("Back to the deal",
                                  QDialogButtonBox.AcceptRole)
            back.clicked.connect(self.reject)
        else:
            btns.addButton("Keep editing (don't send)",
                           QDialogButtonBox.RejectRole)
            send = btns.addButton("Send anyway", QDialogButtonBox.AcceptRole)
            send.setObjectName("primary-btn")
            send.clicked.connect(self._on_send)
            btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _on_send(self):
        self._send = True
        self.accept()

    @property
    def send(self):
        return self._send


# ---------------------------------------------------------------------------
# Trades screen
# ---------------------------------------------------------------------------

def _plain_freeze(game, reason):
    """When trading comes back, in words."""
    day = safe_call(lambda: re.search(r"\d{4}-\d\d-\d\d", reason), None,
                    context="trades/freeze")
    if day is None or "deadline" not in str(reason):
        return str(reason or "Trades are frozen.")
    when = date.fromisoformat(day.group(0))
    return (f"Trading is closed. The deadline was {when:%B} {when.day}; it "
            "opens again once the Stanley Cup has been won.")


class TradesScreen(BaseScreen):
    title = "Trades"

    def __init__(self, game, main_window, parent=None):
        # deal state
        self._teams = []
        self._partner = None          # team object
        self._partner_name = ""
        self._my_players = []         # [(player, level)]
        self._my_picks = []
        self._partner_players = []
        self._partner_picks = []
        self._give_pids = set()
        self._give_picks = set()
        self._want_pids = set()
        self._want_picks = set()
        self._retention = {}          # pid -> pct (our club, outgoing)
        self._retention_acquire = {}  # pid -> pct (ask partner, incoming)
        self._protection = {}         # pick id -> code (outgoing picks)
        self._slots_used = 0
        self._slots_max = 3
        self._partner_slots_used = 0
        self._partner_slots_max = 3
        self._frozen = False
        self._freeze_reason = ""
        self._updating = False
        self._last_verdict = None
        self._neg_timer = None
        super().__init__(game, main_window, parent)

    # -- layout ------------------------------------------------------------

    def _build_body(self):
        # freeze banner
        self._freeze_banner = QLabel("")
        self._freeze_banner.setWordWrap(True)
        style_text(self._freeze_banner, "warn2", None, "bold", extra=f"background: {TOKENS['danger_bg']}; padding: 8px; border-radius: 6px;")
        self._freeze_banner.setVisible(False)
        self._layout.addWidget(self._freeze_banner)

        # Club summary strip: identity + cap + retention, both clubs.
        # (Was two grey pills + a paragraph of hint text; the partner
        # pill read "Wings retention" -- last-word-only name leak,
        # tester defect 11. Full club names now, always.)
        strip = QHBoxLayout()
        strip.setSpacing(8)
        self._my_chip = QLabel("Your club")
        self._my_chip.setWordWrap(True)
        self._slots_lbl = QLabel("Retention: 0/3 slots")
        style_text(self._slots_lbl, "muted", 11.5)
        mid = QLabel("⇄")
        style_text(mid, "muted2", 16, "bold")
        mid.setAlignment(Qt.AlignCenter)
        self._partner_chip = QLabel("Pick a trade partner →")
        self._partner_chip.setWordWrap(True)
        style_text(self._partner_chip, "muted2", 12, "bold",
                   extra=f"background: {TOKENS['panel_alt']};"
                         " padding: 4px 10px; border-radius: 4px;")
        self._partner_slots_lbl = QLabel("")
        style_text(self._partner_slots_lbl, "muted", 11.5)
        self._partner_slots_lbl.setVisible(False)
        hint = QLabel("Tick assets on both sides · answer "
                      "(accept / counter / reject) in your inbox "
                      "in 1–3 days.")
        self._strip_hint = hint
        hint.setWordWrap(True)
        hint.setMinimumWidth(0)
        hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        style_text(hint, "muted2", 11.5)
        strip.addWidget(self._my_chip)
        strip.addWidget(self._slots_lbl)
        strip.addWidget(mid)
        strip.addWidget(self._partner_chip)
        strip.addWidget(self._partner_slots_lbl)
        strip.addWidget(hint, 1)
        self._layout.addLayout(strip)

        self._tabs = QTabWidget()
        self._layout.addWidget(self._tabs, 1)
        self._build_builder_tab()
        self._build_negotiations_tab()
        self._build_completed_tab()
        self._tabs.currentChanged.connect(self._on_tab_changed)

    # -- builder pieces ---------------------------------------------------

    def _make_asset_table(self, headers, widths, stretch_col):
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        hdr = t.horizontalHeader()
        # 28, not 42, and BEFORE the widths below: the larger floor
        # silently overrode the declared 28/40px check/OVR/AGE
        # widths, and lowering it afterwards does not restore them.
        hdr.setMinimumSectionSize(28)
        hdr.setSectionResizeMode(stretch_col, QHeaderView.Stretch)
        for col, w in widths.items():
            # Fixed, not Interactive: an Interactive section shrinks
            # below its set width when the table is squeezed on the
            # first layout pass, eliding TERM to "6y ..." (hub
            # cycle1) even with ElideNone. PLAYER/PICK stretches.
            hdr.setSectionResizeMode(col, QHeaderView.Fixed)
            t.setColumnWidth(col, w)
        t.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # POS / FROM headers and values must never elide to "R..".
        t.setTextElideMode(Qt.ElideNone)
        t.setAlternatingRowColors(True)
        t.setSelectionBehavior(QTableWidget.SelectRows)
        t.verticalHeader().setVisible(False)
        t.verticalHeader().setDefaultSectionSize(22)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSortingEnabled(True)
        t.setMinimumWidth(0)
        t.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        return t

    def _side_column(self, side):
        """One deal side: colour band, filter, player table, pick table."""
        box = QFrame()
        box.setObjectName("panel")
        box.setMinimumWidth(0)
        box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(5)
        band = QLabel("")
        band.setMinimumHeight(28)
        band.setMinimumWidth(0)
        band.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addWidget(band)
        filt = QHBoxLayout()
        filt.setSpacing(5)
        search = QLineEdit()
        search.setPlaceholderText("Filter players / picks…")
        search.setClearButtonEnabled(True)
        search.textChanged.connect(self._render_asset_lists)
        level = QComboBox()
        # Default: NHL roster, healthy only — injured/AHL/prospect
        # rows are noise in most deals. Toggle to All levels (or a
        # single level) to bring them back; ticked players always
        # stay visible.
        level.addItems(["NHL healthy", "All levels", "NHL", "AHL",
                        "Prospects"])
        level.setCurrentIndex(0)
        level.setToolTip(
            "Default hides injured, AHL and prospect players. "
            "Pick All levels to show everyone.")
        level.currentIndexChanged.connect(self._render_asset_lists)
        filt.addWidget(search, 1)
        filt.addWidget(level)
        lay.addLayout(filt)
        phdr = QLabel("PLAYERS — tick to add")
        style_text(phdr, "muted2", 10.5, "bold",
                   extra="letter-spacing: 1px;")
        lay.addWidget(phdr)
        players = self._make_asset_table(
            ["✓", "OVR", "PLAYER", "POS", "AGE", "CAP", "TERM", "FORM"],
            # TERM 96: longest cell "1y NMC EXP" is ~73px of text
            # at the themed 13px, but item padding + delegate
            # margins push resizeColumnToContents to 88px in a real
            # career; at 64 it clipped to "6y ..." and even 84
            # still elided "1y NTC ..." (hub cycle1/2).
            {0: 28, 1: 40, 3: 48, 4: 40, 5: 64, 6: 96, 7: 72}, 2)
        players.setMinimumHeight(52)
        players.itemChanged.connect(
            lambda item, s=side: self._on_asset_toggled(item, s))
        lay.addWidget(players, 3)
        khdr = QLabel("Draft picks")
        style_text(khdr, "muted2", 10.5, "bold",
                   extra="letter-spacing: 1px;")
        lay.addWidget(khdr)
        picks = self._make_asset_table(
            ["✓", "PICK", "FROM", "VALUE", "PROT."],
            {0: 28, 2: 56, 3: 76, 4: 72}, 1)
        picks.setMinimumHeight(64)
        picks.setMaximumHeight(112)
        picks.itemChanged.connect(
            lambda item, s=side: self._on_asset_toggled(item, s))
        lay.addWidget(picks, 1)
        if side == "want":
            self._partner_name_lbl = band
            self._get_search, self._get_level = search, level
            self._get_player_hdr, self._get_pick_hdr = phdr, khdr
            self._get_players, self._get_picks = players, picks
        else:
            self._my_name_lbl = band
            self._give_search, self._give_level = search, level
            self._give_player_hdr, self._give_pick_hdr = phdr, khdr
            self._give_players, self._give_picks_list = players, picks
        return box

    def _build_builder_tab(self):
        tab = QWidget()
        root = QVBoxLayout(tab)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        main = QHBoxLayout()
        main.setSpacing(8)
        # Partner rail: club colours, records, cap room, block tags
        rail = QFrame()
        rail.setObjectName("panel")
        rail.setFixedWidth(238)
        self._partner_rail = rail
        rail_l = QVBoxLayout(rail)
        rail_l.setContentsMargins(6, 6, 6, 6)
        rail_l.setSpacing(5)
        rail_hdr = QLabel("Trade partner")
        style_text(rail_hdr, "muted2", 10.5, "bold",
                   extra="letter-spacing: 1px;")
        rail_l.addWidget(rail_hdr)
        self._team_search = QLineEdit()
        self._team_search.setPlaceholderText("Search teams…")
        self._team_search.setClearButtonEnabled(True)
        self._team_search.textChanged.connect(self._render_teams)
        rail_l.addWidget(self._team_search)
        self._team_list = QListWidget()
        # Team list density: shared theme list style. Partner names
        # wrap to a second line rather than truncating.
        self._team_list.setWordWrap(True)
        self._team_list.setTextElideMode(Qt.ElideNone)
        self._team_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff)
        self._team_list.setMinimumHeight(0)
        self._team_list.setSizePolicy(QSizePolicy.Ignored,
                                      QSizePolicy.Ignored)
        self._team_list.itemSelectionChanged.connect(
            self._on_team_selected)
        rail_l.addWidget(self._team_list, 1)
        main.addWidget(rail)
        main.addWidget(self._side_column("want"), 1)
        main.addWidget(self._side_column("give"), 1)
        root.addLayout(main, 1)

        # Deal bar: always visible (was hidden groups stacked under
        # the lists -- Propose clipped off the bottom, defect 11).
        # Staged assets + retention/protection terms + cap totals on
        # each side, verdict + value bars + Propose in the middle.
        deal = QFrame()
        deal.setObjectName("panel")
        deal.setMinimumHeight(178)
        deal.setMaximumHeight(220)
        dl = QHBoxLayout(deal)
        dl.setContentsMargins(8, 6, 8, 6)
        dl.setSpacing(10)

        def deal_side(title):
            col = QVBoxLayout()
            col.setSpacing(4)
            hdr = QLabel(title)
            style_text(hdr, "text_strong", 12, "bold",
                       extra="letter-spacing: 1px;")
            col.addWidget(hdr)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setMinimumHeight(0)
            scroll.setSizePolicy(QSizePolicy.Ignored,
                                 QSizePolicy.Ignored)
            inner = QWidget()
            rows = QVBoxLayout(inner)
            rows.setContentsMargins(0, 0, 0, 0)
            rows.setSpacing(3)
            scroll.setWidget(inner)
            col.addWidget(scroll, 1)
            return col, hdr, rows

        get_col, self._deal_get_hdr, self._deal_get_chips = \
            deal_side("YOU GET")
        give_col, self._deal_give_hdr, self._deal_give_chips = \
            deal_side("YOU GIVE")

        centre = QVBoxLayout()
        centre.setSpacing(3)
        self._verdict_badge = QLabel("—")
        style_text(self._verdict_badge, None, 15, "bold")
        self._verdict_badge.setAlignment(Qt.AlignCenter)
        centre.addWidget(self._verdict_badge)
        self._verdict_reason = QLabel(
            "Select a partner team and tick players or picks on "
            "both sides.")
        self._verdict_reason.setWordWrap(True)
        self._verdict_reason.setAlignment(Qt.AlignCenter)
        self._verdict_reason.setMaximumHeight(46)
        self._verdict_reason.setMinimumWidth(270)
        style_text(self._verdict_reason, "muted2", 11.5)
        centre.addWidget(self._verdict_reason)
        for label, bar_attr, val_attr in (
                ("Give", "_give_bar", "_give_val_lbl"),
                ("Get", "_get_bar", "_get_val_lbl")):
            row = QHBoxLayout()
            row.setSpacing(5)
            lab = QLabel(label)
            lab.setFixedWidth(30)
            style_text(lab, "muted2", 11, "bold")
            bar = QProgressBar()
            bar.setMaximum(1000)
            bar.setTextVisible(False)
            bar.setFixedHeight(9)
            # Tier-bar styling (base.py _tier_bar): surface track,
            # coloured chunk; _render_bars recolours by balance.
            bar.setStyleSheet(
                f"QProgressBar{{background:{TOKENS['surface']};"
                f"border:none;border-radius:4px;}}"
                f"QProgressBar::chunk{{background:#64748b;"
                f"border-radius:4px;}}")
            val = QLabel("")
            val.setFixedWidth(64)
            style_text(val, "muted", 11)
            row.addWidget(lab)
            row.addWidget(bar, 1)
            row.addWidget(val)
            setattr(self, bar_attr, bar)
            setattr(self, val_attr, val)
            centre.addLayout(row)
        self._cap_line = QLabel("")
        self._cap_line.setAlignment(Qt.AlignCenter)
        style_text(self._cap_line, "muted", 11.5, "bold")
        centre.addWidget(self._cap_line)
        self._verdict_terms = QLabel("")
        self._verdict_terms.setWordWrap(True)
        self._verdict_terms.setAlignment(Qt.AlignCenter)
        self._verdict_terms.setMaximumHeight(30)
        style_text(self._verdict_terms, "warn2", 11)
        self._verdict_terms.setVisible(False)
        centre.addWidget(self._verdict_terms)
        self._propose_btn = QPushButton("Propose trade")
        self._propose_btn.setObjectName("primary-btn")
        self._propose_btn.setCursor(Qt.PointingHandCursor)
        self._propose_btn.setEnabled(False)
        self._propose_btn.setToolTip(
            "Add at least one player or pick to either side first")
        self._propose_btn.clicked.connect(self._on_propose)
        centre.addWidget(self._propose_btn)
        self._propose_reason = QLabel(
            "Add at least one player or pick to either side first.")
        self._propose_reason.setAlignment(Qt.AlignCenter)
        self._propose_reason.setWordWrap(True)
        style_text(self._propose_reason, "muted2", 11)
        centre.addWidget(self._propose_reason)
        self._note = QLabel("")
        self._note.setWordWrap(True)
        self._note.setVisible(False)
        self._note.setAlignment(Qt.AlignCenter)
        style_text(self._note, "muted2", 11)
        centre.addWidget(self._note)

        dl.addLayout(get_col, 1)
        dl.addLayout(centre, 0)
        dl.addLayout(give_col, 1)
        # centre column fixed-ish width so bars read at any size
        centre_widget_hint = 300
        self._deal_group = deal
        self._terms_group = deal  # terms live in the deal rows now
        root.addWidget(deal)
        self._tabs.addTab(tab, "Deal builder")
        self._update_side_headers()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Narrow: drop FORM/TERM before any table can h-scroll.
        try:
            w = self.width()
            for t in (self._get_players, self._give_players):
                t.setColumnHidden(7, w < 1180)   # FORM
                t.setColumnHidden(4, w < 1120)   # AGE
                t.setColumnHidden(6, w < 940)    # TERM
            if hasattr(self, "_strip_hint"):
                self._strip_hint.setVisible(w >= 1180)
            if hasattr(self, "_partner_rail"):
                self._partner_rail.setFixedWidth(
                    190 if w < 1120 else 238)
        except Exception:
            pass

    def _band(self, label, text, team_name):
        label.setWordWrap(True)
        label.setToolTip(_humanize(text))
        if team_name:
            c = _team_colors(team_name)
            label.setText(text)
            # The club's colour is a mark at the edge, not the floor the
            # words stand on.
            style_text(label, "text_strong", 13, 800,
                       extra=f"background: {TOKENS['panel_alt']};"
                             " border-radius: 4px; padding: 6px 10px;"
                             f" border-left: 2px solid {c['primary']};")
        else:
            label.setText(text)
            style_text(label, "muted2", 12.5, "bold",
                       extra=f"background: {TOKENS['panel_alt']};"
                             " border-radius: 4px; padding: 4px 8px;")

    def _update_side_headers(self):
        my = _user_team(self.game)
        my_name = getattr(self, "_my_team_name", "") or \
            (_team_name(my) if my else "")
        if my_name:
            rec, pts = _team_record(my) if my else ("", 0)
            space = _cap_space(my)
            cap_txt = (f" · cap space {_fmt_money(space)}"
                       if space is not None else "")
            self._band(self._my_name_lbl,
                       f"You give · {_team_colors(my_name)['abbr']} "
                       f"{my_name}"
                       + (f"  {rec}" if rec != "0-0-0" else "")
                       + cap_txt, my_name)
            c = _team_colors(my_name)
            self._my_chip.setText(f"{c['abbr']}  {my_name}")
            self._my_chip.setToolTip(my_name)
            style_text(self._my_chip, "text_strong", 13, 800,
                       extra="background: transparent; padding: 4px 2px;")
        else:
            self._band(self._my_name_lbl, "You give · your roster", "")
        partner = self._partner
        if partner is not None and self._partner_name:
            rec, pts = _team_record(partner)
            space = _cap_space(partner)
            cap_txt = (f" · cap space {_fmt_money(space)}"
                       if space is not None else "")
            div = _humanize(safe_call(
                lambda: getattr(partner, "division", ""), "",
                context='trades/side_headers') or "")
            self._band(
                self._partner_name_lbl,
                f"You get · {_team_colors(self._partner_name)['abbr']} "
                f"{self._partner_name}"
                + (f"  {rec} · {pts} pts" if rec != "0-0-0" else "")
                + f"{(' · ' + div) if div else ''}{cap_txt}",
                self._partner_name)
            c = _team_colors(self._partner_name)
            self._partner_chip.setText(
                f"{c['abbr']}  {self._partner_name}")
            self._partner_chip.setToolTip(self._partner_name)
            style_text(self._partner_chip, "text_strong", 13, 800,
                       extra="background: transparent; padding: 4px 2px;")
        else:
            self._band(self._partner_name_lbl,
                       "You get · select a partner team", "")
            self._partner_chip.setText("Pick a trade partner →")
            style_text(self._partner_chip, "muted2", 12, "bold",
                       extra=f"background: {TOKENS['panel_alt']};"
                             " padding: 4px 10px; border-radius: 4px;")


    def _build_negotiations_tab(self):
        tab = QWidget()
        l = QVBoxLayout(tab)
        top = QHBoxLayout()
        hint = QLabel("Offers you sent are with the other GM — they answer "
                      "in 1-3 days via your inbox. Counters addressed to you "
                      "can be answered from the inbox, or countered again "
                      "with the builder.")
        hint.setWordWrap(True)
        style_text(hint, "muted2")
        top.addWidget(hint, 1)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self._load_negotiations)
        top.addWidget(refresh_btn)
        l.addLayout(top)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._neg_inner = QWidget()
        self._neg_layout = QVBoxLayout(self._neg_inner)
        self._neg_layout.setSpacing(10)
        self._neg_layout.addStretch()
        scroll.setWidget(self._neg_inner)
        l.addWidget(scroll, 1)
        self._tabs.addTab(tab, "Open negotiations")

    def _build_completed_tab(self):
        tab = QWidget()
        l = QVBoxLayout(tab)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self._log_inner = QWidget()
        self._log_layout = QVBoxLayout(self._log_inner)
        self._log_layout.setSpacing(8)
        self._log_layout.addStretch()
        scroll.setWidget(self._log_inner)
        l.addWidget(scroll, 1)
        self._tabs.addTab(tab, "Completed trades")

    # -- data loading --------------------------------------------------------

    def _apply_scale_heights(self):
        from .base import scaled
        if getattr(self, "_terms_area", None) is not None:
            self._terms_area.setMinimumHeight(scaled(130))
            self._terms_area.setMaximumHeight(scaled(260))

    def refresh(self):
        was = self._frozen
        self._check_window()
        if self._frozen and not was:
            # Nothing can be built while trading is shut: start with what
            # has been done.
            self._tabs.setCurrentIndex(self._tabs.count() - 1)
        elif was and not self._frozen:
            self._tabs.setCurrentIndex(0)
        self._load_teams()
        self._load_my_assets()
        if self._partner is not None:
            self._load_partner_assets()
        self._load_negotiations()
        self._load_completed_log()
        self._render_deal_chips()
        self._update_propose_state(self._last_verdict)
        if self._partner is not None:
            self._schedule_evaluate()

    def _load_teams(self):
        league = _league(self.game)
        teams = safe_call(lambda: list(getattr(league, "teams", None) or []),
                      [], context='trades/_load_teams') or []
        my = _user_team(self.game)
        my_name = _team_name(my) if my else ""
        # The clubs with men on the market, as the Trade Block screen has it.
        from .trade_block import _others_blocks
        block_teams = {row["team"] for row in _others_blocks(self.game)}
        self._teams = [t for t in teams if _team_name(t) != my_name]
        self._my_team_name = my_name
        self._block_teams = block_teams
        self._render_teams()
        self._update_side_headers()

    def _render_teams(self):
        """Partner rail: club colour wash, record/pts, cap room and
        trade-block tag per club (was plain text names, defect 11)."""
        q = self._team_search.text().strip().lower()
        self._updating = True
        try:
            self._team_list.clear()
            for t in self._teams:
                name = _team_name(t)
                if q and q not in name.lower():
                    continue
                c = _team_colors(name)
                rec, pts = _team_record(t)
                on_block = name in getattr(self, "_block_teams", set())
                tag = "  ● block" if on_block else ""
                div0 = _humanize(safe_call(
                    lambda: getattr(t, "division", ""), "",
                    context='trades/_render_teams') or "")
                sub = (f"{rec} · {pts} pts" if rec != "0-0-0"
                       else (div0 or "Preseason"))
                item = QListWidgetItem(
                    f"▮ {c['abbr']}  {name}{tag}\n    {sub}")
                item.setData(Qt.UserRole, name)
                item.setData(Qt.UserRole + 1, name)
                item.setBackground(QColor(c["soft"]))
                item.setForeground(QColor(TOKENS["text"]))
                space = _cap_space(t)
                div = _humanize(safe_call(
                    lambda: getattr(t, "division", ""), "",
                    context='trades/_render_teams') or "")
                item.setToolTip(
                    f"{name} · {rec} · {pts} pts"
                    + (f" · {div}" if div else "")
                    + (f"\nCap space {_fmt_money(space)}"
                       if space is not None else "")
                    + ("\nHas players on the trade block"
                       if on_block else ""))
                if name == self._partner_name:
                    item.setSelected(True)
                self._team_list.addItem(item)
        finally:
            self._updating = False

    def _on_team_selected(self):
        if self._updating:
            return
        items = self._team_list.selectedItems()
        if not items:
            return
        name = items[0].data(Qt.UserRole)
        self._select_partner(name)

    def _select_partner(self, name):
        self._partner = _find_team(self.game, name)
        self._partner_name = _team_name(self._partner) if self._partner \
            else (name or "")
        self._want_pids.clear()
        self._want_picks.clear()
        self._retention_acquire.clear()
        self._load_partner_assets()
        self._update_side_headers()
        self._prune_terms()
        self._render_asset_lists()
        self._update_slot_labels()
        self._render_deal_chips()
        self._render_terms()
        self._schedule_evaluate()

    def _load_my_assets(self):
        my = _user_team(self.game)
        if my is None:
            return
        players, picks = _team_trade_lists(my)
        self._my_players = players
        self._my_picks = picks
        slots = retention_slots_summary(my)
        self._slots_used = slots["used"]
        self._slots_max = slots["max"]
        self._prune_terms()
        self._render_asset_lists()
        self._update_slot_labels()
        self._render_terms()

    def _load_partner_assets(self):
        if self._partner is None:
            self._partner_players = []
            self._partner_picks = []
            self._partner_slots_used = 0
            return
        players, picks = _team_trade_lists(self._partner)
        self._partner_players = players
        self._partner_picks = picks
        slots = retention_slots_summary(self._partner)
        self._partner_slots_used = slots["used"]
        self._partner_slots_max = slots["max"]

    # -- asset lists ----------------------------------------------------------

    def _asset_text(self, obj, kind, level=""):
        """Searchable text for one asset (filter matching)."""
        if kind == "pick":
            prot = safe_call(lambda: getattr(obj, "protection", ""), "",
                             context='trades/_asset_text') or ""
            return f"{_pick_label(obj)} {prot}", None
        name = _player_name(obj)
        return (f"{name} {_pos_str(obj)} {level} "
                f"{_player_ovr(obj)}"), name

    def _fill_table(self, table, items, kind, selected, query="",
                    level_filter="NHL healthy", team_name=""):
        """Fill one asset table. Rows are real columns with numeric
        sort keys (was one text string per row, defect 11); the
        checkbox item carries (kind, pid) so toggling after a header
        sort stages the player actually clicked."""
        self._updating = True
        try:
            q = (query or "").strip().lower()
            if kind == "player":
                rows = sorted(items, key=lambda pl: -_player_ovr(pl[0]))
                if level_filter == "NHL healthy":
                    # Default view: NHL roster, not injured. Ticked
                    # players stay visible so a staged deal never
                    # loses a row when the filter flips.
                    rows = [(p, lv) for p, lv in rows
                            if (lv == "NHL" and not _player_injured(p))
                            or _pid(p) in selected]
                elif level_filter != "All levels":
                    rows = [(p, lv) for p, lv in rows
                            if lv == level_filter
                            or _pid(p) in selected]
            else:
                rows = [(pk, "") for pk in sorted(
                    items,
                    key=lambda pk: (
                        safe_call(lambda: int(getattr(pk, "year", 0)
                                              or 0), 0,
                                  context='trades/sort_pick_year'),
                        safe_call(lambda: int(getattr(pk, "round", 0)
                                              or 0), 0,
                                  context='trades/sort_pick_round')))]
            if q:
                rows = [(o, lv) for o, lv in rows
                        if q in self._asset_text(o, kind, lv)[0].lower()
                        or _pid(o) in selected]
            table.setSortingEnabled(False)
            table.setRowCount(len(rows) if rows else 1)
            wash = (QColor(_mix(_team_colors(team_name)["primary"],
                                TOKENS["bg"], 0.72))
                    if team_name else None)
            if not rows:
                it = SortItem(
                    "🏒 — none match — pick a partner club on "
                    "the left, or clear the filter above", "")
                it.setForeground(QColor(TOKENS["faint"]))
                it.setFlags(it.flags() & ~Qt.ItemIsEnabled)
                table.setItem(0, 0, it)
                table.setSpan(0, 0, 1, table.columnCount())
            else:
                table.clearSpans()
            for r, (obj, level) in enumerate(rows):
                pid = _pid(obj)
                checked = pid in selected
                chk = SortItem("", 1 if checked else 0)
                chk.setData(Qt.UserRole, (kind, pid))
                chk.setFlags(chk.flags() | Qt.ItemIsUserCheckable)
                chk.setCheckState(Qt.Checked if checked
                                  else Qt.Unchecked)
                chk.setTextAlignment(Qt.AlignCenter)
                table.setItem(r, 0, chk)
                if kind == "player":
                    self._player_row(table, r, obj, level)
                else:
                    self._pick_row(table, r, obj)
                if checked and wash is not None:
                    for c in range(table.columnCount()):
                        it = table.item(r, c)
                        if it is not None:
                            it.setBackground(wash)
            table.setSortingEnabled(True)
        finally:
            self._updating = False

    def _player_row(self, table, r, p, level):
        ovr = _player_ovr(p)
        ovr_it = SortItem(str(ovr), ovr)
        ovr_it.setTextAlignment(Qt.AlignCenter)
        ovr_it.setForeground(QColor(_ovr_color(ovr)))
        f = QFont(); f.setBold(True); ovr_it.setFont(f)
        table.setItem(r, 1, ovr_it)
        name = _player_name(p)
        tags = []
        cap = _player_captaincy(p)
        if cap:
            tags.append(f"({cap})")
        if _player_injured(p):
            tags.append("[INJ]")
        if level and level != "NHL":
            tags.append(f"· {_humanize(level)}")
        name_it = SortItem(name + (" " + " ".join(tags) if tags else ""),
                           name.lower())
        name_it.setData(Qt.UserRole + 1, p)  # name click/right-click
        name_it.setToolTip(
            f"{name} · {_pos_str(p)} · Age {_player_age(p)} · "
            f"{_humanize(level)}\nCap hit {_fmt_money(_player_cap_hit(p))} · "
            f"{_contract_years(p)} yr left"
            + (f" · {_clause(p)}" if _clause(p) else "")
            + "\nTick the box to add to the deal · "
              "double-click name: profile · right-click: menu")
        if _player_injured(p):
            name_it.setForeground(QColor(TOKENS["danger_light"]))
        table.setItem(r, 2, name_it)
        pos_it = SortItem(_pos_str(p), _pos_str(p))
        pos_it.setTextAlignment(Qt.AlignCenter)
        table.setItem(r, 3, pos_it)
        age = _player_age(p)
        age_it = SortItem(str(age), age)
        age_it.setTextAlignment(Qt.AlignCenter)
        table.setItem(r, 4, age_it)
        hit = _player_cap_hit(p)
        cap_it = SortItem(_fmt_money(hit), hit)
        cap_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        table.setItem(r, 5, cap_it)
        years = _contract_years(p)
        clause = _clause(p)
        term_txt = f"{years}y" + (f" {clause}" if clause else "")
        if years <= 1:
            term_txt += " EXP"
        term_it = SortItem(term_txt, years)
        term_it.setTextAlignment(Qt.AlignCenter)
        if clause:
            term_it.setForeground(QColor(TOKENS["warn2"]))
        elif years <= 1:
            term_it.setForeground(QColor(TOKENS["gold2"]))
        table.setItem(r, 6, term_it)
        form_txt, form_key = _form(p)
        form_it = SortItem(form_txt, form_key)
        form_it.setTextAlignment(Qt.AlignCenter)
        form_it.setForeground(QColor(TOKENS["muted"]))
        table.setItem(r, 7, form_it)
        from .base import decorate_player_row, people_table_style
        people_table_style(table)
        decorate_player_row(table, r, p, 2, 3, 1)

    def _pick_row(self, table, r, pk):
        label = _pick_label(pk)
        year = safe_call(lambda: int(getattr(pk, "year", 0) or 0), 0,
                         context='trades/_pick_row') or 0
        rnd = safe_call(lambda: int(getattr(pk, "round", 0) or 0), 0,
                        context='trades/_pick_row') or 0
        pick_it = SortItem(label, (year, rnd))
        pick_it.setToolTip(f"{label} — tick to add to the deal")
        table.setItem(r, 1, pick_it)
        orig = safe_call(lambda: str(getattr(pk, "original_team", "")
                                     or ""), "",
                         context='trades/_pick_row') or ""
        from_it = SortItem(
            _team_colors(orig)["abbr"] if orig else "—", orig.lower())
        from_it.setTextAlignment(Qt.AlignCenter)
        if orig:
            from_it.setForeground(QColor(_team_fg(orig)))
            from_it.setToolTip(f"Originally {_humanize(orig)}'s pick")
        table.setItem(r, 2, from_it)
        te = _trade_engine()
        val = safe_call(lambda: int(te.pick_trade_value(pk)), 0,
                        context='trades/_pick_row') if te else 0
        val_it = SortItem(f"{val} pts" if val else "—", val or 0)
        val_it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
        val_it.setForeground(QColor(TOKENS["muted"]))
        table.setItem(r, 3, val_it)
        prot = safe_call(lambda: str(getattr(pk, "protection", "")
                                     or ""), "",
                         context='trades/_pick_row') or ""
        prot_label = _protection_label(prot) if prot else "—"
        # Short form in the cell ("Top 10"), full label in tooltip:
        # the long engine label truncated to "Top-10 ..." here.
        prot_short = prot_label.replace(" protected", "").replace(
            "-", " ")
        prot_it = SortItem(prot_short, prot)
        if prot:
            prot_it.setToolTip(prot_label)
        prot_it.setTextAlignment(Qt.AlignCenter)
        if prot:
            prot_it.setForeground(QColor(TOKENS["warn2"]))
        table.setItem(r, 4, prot_it)

    def _update_asset_counts(self):
        self._get_player_hdr.setText(
            f"PLAYERS — tick to add ({len(self._want_pids)} selected)")
        self._get_pick_hdr.setText(
            f"DRAFT PICKS ({len(self._want_picks)} selected)")
        self._give_player_hdr.setText(
            f"PLAYERS — tick to add ({len(self._give_pids)} selected)")
        self._give_pick_hdr.setText(
            f"DRAFT PICKS ({len(self._give_picks)} selected)")

    def _render_asset_lists(self):
        self._fill_table(
            self._give_players, self._my_players, "player",
            self._give_pids, query=self._give_search.text(),
            level_filter=self._give_level.currentText(),
            team_name=getattr(self, "_my_team_name", ""))
        self._fill_table(
            self._give_picks_list, self._my_picks, "pick",
            self._give_picks, query=self._give_search.text(),
            team_name=getattr(self, "_my_team_name", ""))
        self._fill_table(
            self._get_players, self._partner_players, "player",
            self._want_pids, query=self._get_search.text(),
            level_filter=self._get_level.currentText(),
            team_name=self._partner_name)
        self._fill_table(
            self._get_picks, self._partner_picks, "pick",
            self._want_picks, query=self._get_search.text(),
            team_name=self._partner_name)
        self._update_asset_counts()

    def _on_asset_toggled(self, item, side):
        if self._updating:
            return
        data = item.data(Qt.UserRole)
        if not data:
            return
        kind, pid = data
        if side == "give":
            s = self._give_pids if kind == "player" else self._give_picks
        else:
            s = self._want_pids if kind == "player" else self._want_picks
        if item.checkState() == Qt.Checked:
            s.add(pid)
        else:
            s.discard(pid)
        self._prune_terms()
        self._update_slot_labels()
        self._update_asset_counts()
        self._render_deal_chips()
        self._render_terms()
        self._schedule_evaluate()


    def _prune_terms(self):
        # Evict staged outgoing assets that are no longer tradable (the
        # asset lists refresh under us -- e.g. a player moved off-roster
        # while the screen sat open). Without this, _mp_propose builds the
        # human-to-human offer from raw staged sets and a stale pid goes
        # out as a phantom asset.
        try:
            _players = self._my_players
            if _players is not None:
                _valid_pids = set()
                for _entry in _players:
                    try:
                        _valid_pids.add(_pid(_entry[0]))
                    except Exception:
                        continue
                for k in list(self._give_pids):
                    if k not in _valid_pids:
                        self._give_pids.discard(k)
        except Exception:
            pass
        try:
            _picks = self._my_picks
            if _picks is not None:
                _valid_picks = set()
                for _pk in _picks:
                    try:
                        _valid_picks.add(_pid(_pk))
                    except Exception:
                        continue
                for k in list(self._give_picks):
                    if k not in _valid_picks:
                        self._give_picks.discard(k)
        except Exception:
            pass
        try:
            # Partner-side mirror of the above: staged wants must be
            # validated against the partner's refreshed asset lists, or a
            # partner-side roster move while the screen sat open ships
            # phantom players_in/picks_in. None means "not loaded" (don't
            # wipe); [] means "loaded empty" (evict everything staged).
            _wplayers = self._partner_players
            if _wplayers is not None:
                _valid_wpids = set()
                for _entry in _wplayers:
                    try:
                        _valid_wpids.add(_pid(_entry[0]))
                    except Exception:
                        continue
                for k in list(self._want_pids):
                    if k not in _valid_wpids:
                        self._want_pids.discard(k)
        except Exception:
            pass
        try:
            _wpicks = self._partner_picks
            if _wpicks is not None:
                _valid_wpicks = set()
                for _pk in _wpicks:
                    try:
                        _valid_wpicks.add(_pid(_pk))
                    except Exception:
                        continue
                for k in list(self._want_picks):
                    if k not in _valid_wpicks:
                        self._want_picks.discard(k)
        except Exception:
            pass
        for k in list(self._retention):
            if k not in self._give_pids:
                del self._retention[k]
        for k in list(self._retention_acquire):
            if k not in self._want_pids:
                del self._retention_acquire[k]
        for k in list(self._protection):
            if k not in self._give_picks:
                del self._protection[k]

    def _slots_remaining(self):
        fresh = sum(1 for v in self._retention.values() if v > 0)
        return self._slots_max - self._slots_used - fresh

    def _slots_remaining_acquire(self):
        fresh = sum(1 for v in self._retention_acquire.values() if v > 0)
        return self._partner_slots_max - self._partner_slots_used - fresh

    def _update_slot_labels(self):
        fresh = sum(1 for v in self._retention.values() if v > 0)
        used = self._slots_used + fresh
        my_name = getattr(self, "_my_team_name", "") or "Your club"
        self._slots_lbl.setText(
            f"{my_name} retention: {used}/{self._slots_max} slots")
        afresh = sum(1 for v in self._retention_acquire.values() if v > 0)
        aused = self._partner_slots_used + afresh
        # Full partner name, never last-word-only ("Wings retention"
        # read as a wrong-team leak for Boston -- tester defect 11).
        self._partner_slots_lbl.setVisible(bool(self._partner_name))
        self._partner_slots_lbl.setText(
            f"{self._partner_name} retention: "
            f"{aused}/{self._partner_slots_max} slots"
            if self._partner_name else "")

    def _note_err(self, msg):
        self._note.setText(msg)
        self._note.setVisible(bool(msg))
        style_text(self._note, "danger")

    def _note_ok(self, msg):
        self._note.setText(msg)
        self._note.setVisible(bool(msg))
        style_text(self._note, "good")

    def _note_plain(self, msg):
        self._note.setText(msg)
        self._note.setVisible(bool(msg))
        style_text(self._note, "muted2")

    # -- deal chips ----------------------------------------------------------

    def _clear_layout(self, layout):
        clear_layout(layout)

    def _asset_lookup(self, pid, side):
        src = (self._my_players if side == "give" else self._partner_players)
        for p, _lvl in src:
            if _pid(p) == pid:
                return p, "player"
        src = self._my_picks if side == "give" else self._partner_picks
        for pk in src:
            if _pid(pk) == pid:
                return pk, "pick"
        return None, None

    def _deal_cap_totals(self):
        """(give_cap, get_cap) after staged retention terms."""
        give = 0
        for pid in self._give_pids:
            p, kind = self._asset_lookup(pid, "give")
            if kind == "player":
                hit = _player_cap_hit(p)
                give += hit - int(round(
                    hit * float(self._retention.get(pid, 0)) / 100.0))
        get = 0
        for pid in self._want_pids:
            p, kind = self._asset_lookup(pid, "get")
            if kind == "player":
                hit = _player_cap_hit(p)
                get += hit - int(round(
                    hit * float(self._retention_acquire.get(pid, 0))
                    / 100.0))
        return give, get

    def _render_deal_chips(self):
        """Deal bar rows: staged asset + its retention/protection
        term inline + cap totals. Always visible, empty state says
        what to do (was two hidden groups, defect 11)."""
        import time as _time
        self._deal_rendered_at = _time.monotonic()
        self._clear_layout(self._deal_get_chips)
        self._clear_layout(self._deal_give_chips)

        def row(layout, text, tooltip, on_remove, combo=None):
            h = QHBoxLayout()
            h.setSpacing(4)
            b = QPushButton(str(text).replace("&", "&&") + "  ✕")
            b.setToolTip(tooltip)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(
                "QPushButton { text-align: left; padding: 3px 8px;"
                f" border-radius: 6px; background: {TOKENS['border']};"
                " font-size: 11.5px; }")
            b.clicked.connect(on_remove)
            b.setMinimumWidth(0)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
            h.addWidget(b, 1)
            if combo is not None:
                combo.setFixedWidth(122)
                h.addWidget(combo)
            layout.addLayout(h)

        def retention_combo(pid, store, acquire):
            cur = store.get(pid, 0)
            remaining = (self._slots_remaining_acquire() if acquire
                         else self._slots_remaining())
            max_slots = (self._partner_slots_max if acquire
                         else self._slots_max)
            no_slots = remaining <= 0 and cur == 0
            combo = QComboBox()
            for pct in RETENTION_OPTIONS:
                combo.addItem(f"{'Ask ' if acquire else 'Retain '}{pct}%",
                              pct)
                if pct == cur:
                    combo.setCurrentIndex(combo.count() - 1)
                if pct > 0 and no_slots:
                    combo.model().item(combo.count() - 1).setEnabled(False)
            combo.setToolTip(
                f"No retention slots left (max {max_slots} per club)"
                if no_slots else
                ("Salary you ask " + (self._partner_name or "the partner")
                 + " to keep on this player (NHL max 50%)")
                if acquire else
                "Salary your club keeps on this player (NHL max 50%)")

            def on_change(idx, _pid=pid, _store=store, _acq=acquire,
                          _prev=[cur], _combo=combo, _max=max_slots):
                pct = _combo.itemData(idx) or 0
                prev = _prev[0]
                if pct == 0:
                    _store.pop(_pid, None)
                else:
                    _store[_pid] = pct
                _prev[0] = pct
                left = (self._slots_remaining_acquire() if _acq
                        else self._slots_remaining())
                if left < 0:
                    if prev == 0:
                        _store.pop(_pid, None)
                    else:
                        _store[_pid] = prev
                    _prev[0] = prev
                    self._note_err(
                        f"Retention slot limit reached ({_max} per club) "
                        "— remove a term to add another.")
                self._update_slot_labels()
                self._render_deal_chips()
                self._schedule_evaluate()

            combo.currentIndexChanged.connect(on_change)
            return combo

        def protection_combo(pid):
            combo = QComboBox()
            combo.addItem("No protection", "")
            for code in PROTECTION_CODES:
                combo.addItem(_protection_label(code), code)
            idx = combo.findData(self._protection.get(pid, ""))
            combo.setCurrentIndex(max(0, idx))
            combo.setToolTip("Protection on this pick "
                             "(NHL: top-3 / top-10 / lottery)")

            def on_prot(idx, _pid=pid, _combo=combo):
                code = _combo.itemData(idx) or ""
                if code:
                    self._protection[_pid] = code
                else:
                    self._protection.pop(_pid, None)
                self._schedule_evaluate()

            combo.currentIndexChanged.connect(on_prot)
            return combo

        def fill(layout, pids, pick_ids, side, empty_txt):
            n = 0
            for pid in sorted(pids):
                obj, kind = self._asset_lookup(pid, side)
                if obj is None:
                    continue
                n += 1
                ret = ""
                store = (self._retention if side == "give"
                         else self._retention_acquire)
                if store.get(pid):
                    ret = f" ({store[pid]:g}% ret.)"
                row(layout,
                    f"{_player_ovr(obj)} {_player_name(obj)} · "
                    f"{_fmt_money(_player_cap_hit(obj))}{ret}",
                    "Click to remove from the deal",
                    lambda _=None, p=pid, s=side:
                    self._remove_from_deal(p, "player", s),
                    combo=retention_combo(pid, store, side == "get"))
            for pid in sorted(pick_ids):
                obj, kind = self._asset_lookup(pid, side)
                if obj is None:
                    continue
                n += 1
                row(layout, _pick_label(obj),
                    "Click to remove from the deal",
                    lambda _=None, p=pid, s=side:
                    self._remove_from_deal(p, "pick", s),
                    combo=(protection_combo(pid)
                           if side == "give" else None))
            if not n:
                lbl = QLabel(empty_txt)
                lbl.setWordWrap(True)
                style_text(lbl, "faint", 11.5, italic=True)
                layout.addWidget(lbl)
            layout.addStretch()
            return n

        n_get = fill(self._deal_get_chips, self._want_pids,
                     self._want_picks, "get",
                     "Nothing staged — tick players/picks from "
                     "the partner's lists above.")
        n_give = fill(self._deal_give_chips, self._give_pids,
                      self._give_picks, "give",
                      "Nothing staged — tick players/picks from "
                      "your lists above.")
        give_cap, get_cap = self._deal_cap_totals()
        self._deal_get_hdr.setText(
            f"YOU GET · {_fmt_money(get_cap)} cap in · {n_get} asset"
            + ("s" if n_get != 1 else ""))
        self._deal_give_hdr.setText(
            f"YOU GIVE · {_fmt_money(give_cap)} cap out · {n_give} asset"
            + ("s" if n_give != 1 else ""))
        if n_get or n_give:
            net = get_cap - give_cap
            sign = "+" if net > 0 else "−" if net < 0 else ""
            txt = f"Net cap {sign}{_fmt_money(abs(net))}"
            space = _cap_space(_user_team(self.game))
            if space is not None:
                proj = space - net
                txt += f" · projected space {_fmt_money(proj)}"
                style_text(self._cap_line,
                           "danger" if proj < 0 else "muted",
                           11.5, "bold")
            self._cap_line.setText(txt)
        else:
            self._cap_line.setText("")

    def _remove_from_deal(self, pid, kind, side):
        if side == "give":
            (self._give_pids if kind == "player"
             else self._give_picks).discard(pid)
        else:
            (self._want_pids if kind == "player"
             else self._want_picks).discard(pid)
        self._prune_terms()
        self._render_asset_lists()
        self._update_slot_labels()
        self._render_deal_chips()
        self._render_terms()
        self._schedule_evaluate()

    def _render_terms(self):
        """Terms render inside the deal rows now; kept as the
        canonical pipeline step. Skips the duplicate render when
        _render_deal_chips just ran in the same sequence."""
        import time as _time
        if _time.monotonic() - getattr(self, "_deal_rendered_at", 0) \
                < 0.05:
            return
        self._render_deal_chips()


    # -- evaluate ------------------------------------------------------------

    def _schedule_evaluate(self):
        # One restartable timer: quick clicks evaluate once, at the end.
        timer = getattr(self, "_eval_timer", None)
        if timer is None:
            timer = self._eval_timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self._evaluate)
        timer.start(450)

    def _staged_values(self):
        """(give_pts, get_pts) priced directly from staged assets.
        Fallback so the value bars never sit at 0% while assets are
        staged (tester defect 11: bars empty with a deal built)."""
        te = _trade_engine()
        if te is None:
            return 0, 0
        def val(obj, kind):
            fn = (te.pick_trade_value if kind == "pick"
                  else te.player_trade_value)
            return safe_call(lambda: int(fn(obj)), 0,
                             context='trades/_staged_values') or 0
        give = get = 0
        for pid in self._give_pids:
            o, k = self._asset_lookup(pid, "give")
            if o is not None: give += val(o, k)
        for pid in self._give_picks:
            o, k = self._asset_lookup(pid, "give")
            if o is not None: give += val(o, k)
        for pid in self._want_pids:
            o, k = self._asset_lookup(pid, "get")
            if o is not None: get += val(o, k)
        for pid in self._want_picks:
            o, k = self._asset_lookup(pid, "get")
            if o is not None: get += val(o, k)
        return give, get

    def _render_bars(self, gv, pv):
        if (not gv and not pv) and (self._give_pids or self._give_picks
                                    or self._want_pids
                                    or self._want_picks):
            gv, pv = self._staged_values()
        mx = max(gv, pv, 1)
        self._give_bar.setValue(int(1000 * gv / mx) if gv else 0)
        self._get_bar.setValue(int(1000 * pv / mx) if pv else 0)
        # Colour by balance, ramp style: winning side green, the
        # overpaying side amber/red, neutral/even white (no blue).
        if not gv and not pv:
            give_col = get_col = "#64748b"
        elif pv >= gv * 1.08:
            give_col, get_col = "#f1f5f9", TOKENS["good"]
        elif gv >= pv * 1.08:
            give_col = (TOKENS["danger"] if gv >= pv * 1.3
                        else TOKENS["warn2"])
            get_col = "#f1f5f9"
        else:
            give_col, get_col = "#f1f5f9", "#22c55e"
        for bar, col in ((self._give_bar, give_col),
                         (self._get_bar, get_col)):
            bar.setStyleSheet(
                f"QProgressBar{{background:{TOKENS['surface']};"
                f"border:none;border-radius:4px;}}"
                f"QProgressBar::chunk{{background:{col};"
                f"border-radius:4px;}}")
        self._give_val_lbl.setText(f"{gv} pts" if gv else "—")
        self._get_val_lbl.setText(f"{pv} pts" if pv else "—")
        style_text(self._give_val_lbl, give_col, 11, 700)
        style_text(self._get_val_lbl, get_col, 11, 700)
        return gv, pv

    def _evaluate(self):
        if not self._partner:
            self._reset_verdict(
                "Select a partner team, then tick players or picks "
                "on both sides.")
            self._update_propose_state(None)
            return
        te = _trade_engine()
        my = _user_team(self.game)
        if te is None or my is None:
            self._reset_verdict("Trade engine unavailable.")
            return
        give_players = [p for p, _ in self._my_players
                        if _pid(p) in self._give_pids]
        give_picks = [pk for pk in self._my_picks
                      if _pid(pk) in self._give_picks]
        want_players = [p for p, _ in self._partner_players
                        if _pid(p) in self._want_pids]
        want_picks = [pk for pk in self._partner_picks
                      if _pid(pk) in self._want_picks]
        give_assets = give_players + give_picks
        want_assets = want_players + want_picks
        if not give_assets and not want_assets:
            self._reset_verdict(
                "Select a partner team and add players or picks on both "
                "sides.")
            self._update_propose_state(None)
            return
        try:
            retention_terms = parse_retention_terms(
                self._retention, {_pid(p) for p in give_players})
            protection_terms = parse_protection_terms(
                self._protection, {_pid(pk) for pk in give_picks})
            ret_ok, ret_errors = validate_retention_terms(
                my, give_players, retention_terms)
            acquire_terms = parse_retention_terms(
                self._retention_acquire, {_pid(p) for p in want_players})
            acq_ok, acq_errors = validate_retention_terms(
                self._partner, want_players, acquire_terms)
            prot_adj = protection_value_adjustment(
                give_picks, protection_terms, te)
            terms_note = deal_terms_note(
                give_players, give_picks, retention_terms, protection_terms,
                want_players=want_players, acquire_terms=acquire_terms)

            ev = safe_call(lambda: te.evaluate_trade(
                give_assets, want_assets, user_team=my,
                partner_team=self._partner, perceiver_team=self._partner),
                context='trades/evaluate_trade')
            gv = safe_call(lambda: ev.user_value, 0,
                           context='trades/evaluate_user_value') or 0
            pv = safe_call(lambda: ev.partner_value, 0,
                           context='trades/evaluate_partner_value') or 0
            ratio = safe_call(lambda: ev.ratio, 0.0,
                              context='trades/evaluate_ratio') or 0.0
            label = safe_call(lambda: ev.label, "Incomplete",
                              context='trades/evaluate_label') \
                or "Incomplete"

            all_retention = {**retention_terms, **acquire_terms}

            def _verdict_call():
                # Read-only verdict: preview=True so evaluating a deal
                # never stamps clause waivers onto contracts, and
                # protection terms price into the AI's answer.
                try:
                    return te.ai_consider_trade(
                        self._partner, give_assets, want_assets,
                        user_team=my, retention=all_retention,
                        preview=True, pick_protection=protection_terms)
                except TypeError:
                    return te.ai_consider_trade(
                        self._partner, give_assets, want_assets,
                        user_team=my)

            if not give_assets or not want_assets:
                verdict = "incomplete"
                reason = ("Add assets to the "
                          + ("YOU GIVE" if not give_assets else "YOU GET")
                          + " side to complete the deal — value bars "
                            "show what is staged so far.")
            else:
                resp = safe_call(_verdict_call,
                                 context='trades/ai_consider_trade')
                verdict = (safe_call(lambda: resp.decision, "reject",
                                     context='trades/verdict_decision')
                           or "reject")
                reason = safe_call(lambda: resp.message, "",
                                   context='trades/verdict_message') or ""
            data = {
                "verdict": verdict, "reason": reason,
                "give_value": gv, "get_value": pv, "ratio": ratio,
                "label": label,
                "retention_valid": ret_ok, "retention_errors": ret_errors,
                "retention_acquire_valid": acq_ok,
                "retention_acquire_errors": acq_errors,
                "protection_adjustment": prot_adj,
                "terms_note": terms_note,
            }
            self._last_verdict = data
            self._render_verdict(data)
            self._update_propose_state(data)
        except Exception as e:
            self._reset_verdict(f"Could not reach the trade evaluator: {e}")
            self._update_propose_state(None)

    def _reset_verdict(self, msg):
        self._verdict_badge.setText("AI GM verdict")
        style_text(self._verdict_badge, "muted2", 15, "bold")
        self._verdict_reason.setText(_humanize(msg))
        self._render_bars(0, 0)
        self._verdict_terms.setVisible(False)

    def _render_verdict(self, d):
        v = str(d.get("verdict", "reject")).lower()
        if v == "accept":
            badge, color = "Likely: accepts", TOKENS["good"]
        elif v == "counter":
            badge, color = "Likely: counters", TOKENS["warn2"]
        elif v == "incomplete":
            badge, color = "Deal incomplete", TOKENS["muted"]
        else:
            badge, color = "Likely: rejects", TOKENS["danger"]
        lbl = d.get("label", "")
        if lbl and v != "incomplete":
            badge += f" · {lbl}"
        self._verdict_badge.setText(badge)
        style_text(self._verdict_badge, color, 15, "bold")
        self._verdict_reason.setText(_humanize(d.get("reason", "")))
        self._render_bars(d.get("give_value", 0) or 0,
                          d.get("get_value", 0) or 0)
        bits = []
        if d.get("terms_note"):
            bits.append(d["terms_note"])
        if (d.get("protection_adjustment") or 0) > 0:
            bits.append("Pick protection discounts your offer by ≈"
                        f"{d['protection_adjustment']} pts to the receiving "
                        "GM (estimate).")
        if d.get("retention_errors"):
            bits.append("⚠ Retention problem: "
                        + " ".join(d["retention_errors"]))
        if d.get("retention_acquire_errors"):
            bits.append("⚠ Partner retention problem: "
                        + " ".join(d["retention_acquire_errors"]))
        self._verdict_terms.setText(
            "\n".join(_humanize(b) for b in bits))
        self._verdict_terms.setVisible(bool(bits))

    def _update_propose_state(self, data):
        has_assets = bool(self._give_pids or self._give_picks
                          or self._want_pids or self._want_picks)
        ret_bad = False
        if data:
            ret_bad = (bool(data.get("retention_errors"))
                       or data.get("retention_valid") is False
                       or bool(data.get("retention_acquire_errors"))
                       or data.get("retention_acquire_valid") is False)
        enabled = has_assets and not ret_bad and not self._frozen \
            and bool(self._partner)
        self._propose_btn.setEnabled(enabled)
        if self._frozen:
            reason = self._freeze_reason or "Trades are frozen."
        elif not self._partner:
            reason = "Pick a trade partner first."
        elif ret_bad:
            reason = "Fix the salary-retention errors above first."
        elif not has_assets:
            reason = ("Add at least one player or pick to either "
                      "side first.")
        else:
            reason = ("Sends the offer — answer in 1–3 days "
                      "via your inbox.")
        # Disabled reason is visible text, not tooltip-only.
        self._propose_btn.setToolTip(reason)
        if hasattr(self, "_propose_reason"):
            self._propose_reason.setText(reason)
            style_text(self._propose_reason,
                       "muted2" if enabled else "warn2", 11)

    # -- trade window --------------------------------------------------------

    def _check_window(self):
        frozen, reason = _trade_window_state(self.game)
        self._frozen = frozen
        self._freeze_reason = reason
        self._freeze_banner.setVisible(frozen)
        if frozen:
            self._freeze_banner.setText(
                _plain_freeze(self.game, reason))
            self._propose_btn.setEnabled(False)
            self._propose_btn.setToolTip(reason or "Trades are frozen")
            if hasattr(self, "_propose_reason"):
                self._propose_reason.setText(
                    reason or "Trades are frozen.")

    # -- consent preflight ---------------------------------------------------

    def _consent_preflight(self):
        """Run the NTC/NMC preflight. Returns True if the user may send.

        Fail-open on engine trouble (like the desktop). Dismiss = don't send.
        """
        te = _trade_engine()
        if te is None:
            return True
        try:
            league = _league(self.game)
            my = _user_team(self.game)
            if my is None or self._partner is None:
                return True
            give_players = [p for p, _ in self._my_players
                            if _pid(p) in self._give_pids]
            want_players = [p for p, _ in self._partner_players
                            if _pid(p) in self._want_pids]
            our = [f for f in
                   (_preflight_flag(te, p, my, self._partner, league,
                                    self._partner_name)
                    for p in give_players) if f]
            theirs = [f for f in
                      (_preflight_flag(te, p, self._partner, my, league,
                                       self._my_team_name)
                       for p in want_players) if f]
            if not our and not theirs:
                return True
            dlg = _ConsentDialog(self, our, theirs, self._partner_name)
            modal.exec_dialog(dlg)
            return dlg.send
        except Exception:
            return True  # fail-open on engine error

    # -- propose --------------------------------------------------------------

    def _mp_state(self):
        """(host, client) multiplayer objects if an MP session is active."""
        host = safe_call(lambda: getattr(self.game, "mp_host", None), context='trades/_mp_state')
        client = safe_call(lambda: getattr(self.game, "mp_client", None), context='trades/_mp_state')
        if host is None and client is None:
            try:
                from .multiplayer import MultiplayerScreen
                mw = self.main_window
                for scr in safe_call(lambda: mw.findChildren(MultiplayerScreen),
                                [], context='trades/_mp_state') or []:
                    host = host or safe_call(lambda: scr._host, context='trades/_mp_state')
                    client = client or safe_call(lambda: scr._client, context='trades/_mp_state')
            except Exception:
                pass
        return host, client

    @staticmethod
    def _mp_flag(obj, name):
        """MultiplayerHost.running and MultiplayerClient.connected are
        properties; the old `host.running()` called the bool, raised, and
        safe_call turned that into False, so a client's trades never
        reached the host. Reads a property or a method alike."""
        value = getattr(obj, name, False)
        return bool(value() if callable(value) else value)

    def _mp_active(self):
        host, client = self._mp_state()
        if host is not None and safe_call(lambda: self._mp_flag(host, "running"), False, context='trades/_mp_active'):
            return True
        if client is not None and safe_call(lambda: self._mp_flag(client, "connected"), False, context='trades/_mp_active'):
            return True
        return False

    def _partner_is_human(self):
        return bool(safe_call(lambda: getattr(self._partner, "is_human_managed",
                                        False), False, context='trades/_partner_is_human'))

    def _on_propose(self):
        if not self._propose_btn.isEnabled():
            return
        if self._frozen:
            self._note_err(self._freeze_reason or "Trades are frozen.")
            return
        # Batch D: NTC/NMC waiver-consent preflight (desktop parity).
        # Dismiss = safe default (don't send).
        if not self._consent_preflight():
            return
        self._propose_btn.setEnabled(False)
        self._propose_btn.setText("Proposing…")
        self._note_plain("")
        try:
            # Multiplayer (Batch E): human-run partner club -> route the
            # offer through the MP layer instead of the AI negotiation path.
            # On a client every offer goes through the host: its own copy
            # of the league is only a picture of the real one.
            _host, _client = self._mp_state()
            if self._mp_active() and (
                    self._partner_is_human()
                    or (_client is not None and _host is None)):
                self._mp_propose()
                return
            self._ai_propose()
        finally:
            self._propose_btn.setText("Propose trade")

    def _collect_assets(self):
        give_players = [p for p, _ in self._my_players
                        if _pid(p) in self._give_pids]
        give_picks = [pk for pk in self._my_picks
                      if _pid(pk) in self._give_picks]
        want_players = [p for p, _ in self._partner_players
                        if _pid(p) in self._want_pids]
        want_picks = [pk for pk in self._partner_picks
                      if _pid(pk) in self._want_picks]
        return give_players, give_picks, want_players, want_picks

    def _validate_terms(self, my, partner, give_players, give_picks,
                        want_players):
        """Server-grade validation before an offer goes out. Returns
        (retention, retention_acquire, protection) or raises ValueError."""
        te = _trade_engine()
        if te is None:
            raise ValueError("Trade engine unavailable.")
        retention = parse_retention_terms(
            self._retention, {_pid(p) for p in give_players})
        acquire = parse_retention_terms(
            self._retention_acquire, {_pid(p) for p in want_players})
        protection = parse_protection_terms(
            self._protection, {_pid(pk) for pk in give_picks})
        ok, errs = validate_retention_terms(my, give_players, retention)
        if not ok:
            raise ValueError("retention invalid: " + "; ".join(errs))
        ok, errs = validate_retention_terms(partner, want_players, acquire)
        if not ok:
            raise ValueError("retention_acquire invalid: " + "; ".join(errs))
        return retention, acquire, protection

    def _ai_propose(self):
        te = _trade_engine()
        my = _user_team(self.game)
        if te is None or my is None or self._partner is None:
            self._note_err("Could not resolve teams or trade engine.")
            self._schedule_evaluate()
            return
        give_players, give_picks, want_players, want_picks = \
            self._collect_assets()
        if not (give_players or give_picks or want_players or want_picks):
            self._note_err("Empty proposal.")
            self._schedule_evaluate()
            return
        try:
            retention, acquire, protection = self._validate_terms(
                my, self._partner, give_players, give_picks, want_players)
        except ValueError as e:
            self._note_err(str(e))
            self._schedule_evaluate()
            return
        try:
            import trade_negotiation as tn
        except Exception:
            tn = None
        if tn is None:
            self._note_err("Negotiation machinery unavailable.")
            self._schedule_evaluate()
            return
        try:
            all_retention = {**retention, **acquire}
            neg = tn.send_offer(
                self.game, self._partner,
                give_players + give_picks, want_players + want_picks,
                retention=all_retention, pick_protection=protection)
        except Exception as e:
            self._note_err(f"Could not send offer: {e}")
            self._schedule_evaluate()
            return
        pname = _team_name(self._partner)
        if safe_call(lambda: neg.status, "", context='trades/_ai_propose') == "declined" and \
                safe_call(lambda: getattr(neg, "last_message", ""), "", context='trades/_ai_propose'):
            self._note_err(str(neg.last_message))
        elif safe_call(lambda: neg.status, "", context='trades/_ai_propose') == "awaiting_ai" and \
                safe_call(lambda: getattr(neg, "response_due", None), context='trades/_ai_propose') is not None:
            self._note_ok(f"Offer sent to {pname}. Their GM needs 1-3 "
                          "days — the answer lands in your inbox (accept, "
                          "counter, or reject). Track it under Open "
                          "negotiations.")
        else:
            self._note_ok(f"Deadline-day rush: {pname}'s GM answered "
                          "instantly — check your inbox.")
        self._clear_deal()
        self._load_my_assets()
        self._load_partner_assets()
        self._select_partner(self._partner_name)
        self._load_negotiations()

    def _mp_propose(self):
        """Human-to-human propose through the MP layer."""
        # Defensive prune FIRST: the roster can mutate between the last
        # prune-triggering UI event and the Propose click. Without this,
        # the offer below is built from raw staged sets and ships phantom
        # players_out/picks_out/players_in/picks_in.
        self._prune_terms()
        # The partner-retention ask (retention WE want the other side to
        # keep on players we receive) is a native-UI concept only: the MP
        # wire format has no field for it, so it would be silently dropped
        # from the offer. Warn instead of silently stripping.
        acquire_terms = parse_retention_terms(
            self._retention_acquire, set(self._want_pids))
        if acquire_terms:
            n = len(acquire_terms)
            box = QMessageBox(QMessageBox.Icon.Question,
                              "Retention ask not sent",
                              "You asked the partner GM to retain salary on "
                              f"{n} incoming player{'s' if n != 1 else ''}. "
                              "Partner-retention asks only apply to AI "
                              "trade evaluations — they are NOT transmitted "
                              "in multiplayer offers.\n\nContinue anyway "
                              "(the offer goes through WITHOUT the "
                              "retention ask), or Cancel to go back and "
                              "adjust the deal?",
                              QMessageBox.StandardButton.NoButton, self)
            cont_btn = box.addButton("Continue",
                                     QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            modal.exec_dialog(box)
            if box.clickedButton() is not cont_btn:
                self._schedule_evaluate()
                return
        host, client = self._mp_state()
        my = _user_team(self.game)
        my_name = _team_name(my)
        offer = {
            "players_out": sorted(self._give_pids),
            "players_in": sorted(self._want_pids),
            "picks_out": sorted(self._give_picks),
            "picks_in": sorted(self._want_picks),
            "retention": {str(k): float(v)
                          for k, v in self._retention.items() if v > 0},
            "pick_protection": {str(k): v
                                for k, v in self._protection.items() if v},
        }
        try:
            if client is not None and host is None and \
                    safe_call(lambda: self._mp_flag(client, "connected"), False, context='trades/_mp_propose'):
                # Client machine: the offer goes to the host for routing.
                client.send_action("propose_trade", {
                    "team_id": my_name,
                    "partner_team_id": self._partner_name,
                    "offer": offer})
                self._note_ok("Offer sent through the host. The answer "
                              "appears in the multiplayer feed.")
                self._clear_deal()
                self._schedule_evaluate()
                return
            # Host machine (or local human GMs): run the real
            # _mp_propose_trade path directly.
            fn = safe_call(lambda: getattr(self.game, "_mp_propose_trade", None), context='trades/_mp_propose')
            if fn is None:
                raise RuntimeError("MP trade routing unavailable.")
            params = {"partner_team_id": self._partner_name, "offer": offer}
            res = fn(params, my,
                     safe_call(lambda: getattr(self.game, "gm_name", "Host"),
                           "Host", context='trades/_mp_propose'))
            ok = bool(res[0]) if isinstance(res, (list, tuple)) else bool(res)
            detail = (str(res[1]) if isinstance(res, (list, tuple))
                      and len(res) > 1 else "")
            if ok:
                self._note_ok("Done: " + (detail or "offer routed."))
                self._clear_deal()
            else:
                self._note_err("Failed: " + (detail or "offer rejected."))
        except Exception as e:
            self._note_err(f"Failed: {e}")
        finally:
            self._schedule_evaluate()

    def _clear_deal(self):
        self._give_pids.clear()
        self._give_picks.clear()
        self._want_pids.clear()
        self._want_picks.clear()
        self._retention.clear()
        self._retention_acquire.clear()
        self._protection.clear()
        self._prune_terms()
        self._render_asset_lists()
        self._update_slot_labels()
        self._render_deal_chips()
        self._render_terms()
        self._reset_verdict(
            "Tick players or picks on both sides to build the deal."
            if self._partner else
            "Select a partner team, then tick players or picks on "
            "both sides.")
        self._update_propose_state(None)

    # -- open negotiations ----------------------------------------------------

    def _on_tab_changed(self, idx):
        if self._tabs.tabText(idx) == "Open negotiations":
            self._start_neg_timer()
            self._load_negotiations()
        else:
            self._stop_neg_timer()

    def _start_neg_timer(self):
        self._stop_neg_timer()
        self._neg_timer = QTimer(self)
        self._neg_timer.timeout.connect(self._load_negotiations)
        self._neg_timer.start(30000)

    def _stop_neg_timer(self):
        if self._neg_timer is not None:
            self._neg_timer.stop()
            self._neg_timer = None

    def _open_negotiations(self):
        gm = _resolve_gm(self.game)
        store = safe_call(lambda: list(
            getattr(gm, "trade_negotiations", None) or []), [], context='trades/_open_negotiations') or []
        out = []
        for n in store:
            try:
                status = str(safe_call(lambda: getattr(n, "status", ""), "", context='trades/_open_negotiations'))
                if status not in ("awaiting_ai", "awaiting_user"):
                    continue
                out.append(n)
            except Exception:
                continue

        def _created(n):
            c = safe_call(lambda: getattr(n, "created", None), context='trades/_created')
            return str(c) if c is not None else ""

        out.sort(key=_created, reverse=True)
        return out

    def _load_negotiations(self):
        self._clear_layout(self._neg_layout)
        negs = self._open_negotiations()
        try:
            import trade_negotiation as tn
        except Exception:
            tn = None
        if not negs:
            self._neg_layout.addWidget(empty_state_panels(
                self.game,
                "No open negotiations — propose a trade from the "
                "Deal builder and the thread will appear here. "
                "Meanwhile, your club at a glance:"))
            self._neg_layout.addStretch()
            return
        for n in negs:
            neg_id = str(safe_call(lambda: getattr(n, "id", ""), "", context='trades/_load_negotiations'))
            partner = str(safe_call(lambda: getattr(
                n, "partner_team_name", "?"), "?", context='trades/_load_negotiations'))
            status = str(safe_call(lambda: getattr(n, "status", ""), "", context='trades/_load_negotiations'))
            rounds = safe_call(lambda: int(getattr(n, "rounds", 0) or 0), 0, context='trades/_load_negotiations')
            patience = safe_call(lambda: float(getattr(n, "patience", 1.0)
                                          or 1.0), 1.0, context='trades/_load_negotiations')
            due = safe_call(lambda: getattr(n, "response_due", None), context='trades/_load_negotiations')
            last = str(safe_call(lambda: getattr(n, "last_message", ""), "", context='trades/_load_negotiations')
                       or "")
            if status == "awaiting_ai":
                status_txt = (f"With {partner}'s GM — answer due "
                              f"{due if due else 'soon'}")
            elif status == "awaiting_user":
                status_txt = "Their move — answer from the inbox or below"
            else:
                status_txt = _humanize(status)
            card = QGroupBox(f"{_team_colors(partner)['abbr']}  "
                            f"{partner}  ·  round {rounds}  ·  "
                            f"patience {patience:.0%}")
            card.setStyleSheet(
                "QGroupBox { border-left: 4px solid "
                f"{_team_colors(partner)['primary']}; }}")
            cl = QVBoxLayout(card)
            st = QLabel(status_txt)
            style_text(st, "warn2", None, "bold")
            cl.addWidget(st)
            if tn is not None:
                you_send = safe_call(
                    lambda: tn.asset_summary(
                        getattr(n, "user_assets", []),
                        getattr(n, "retention", {}),
                        getattr(n, "pick_protection", {})),
                    "?", context='trades/_load_negotiations')
                you_get = safe_call(
                    lambda: tn.asset_summary(
                        getattr(n, "partner_assets", [])), "?", context='trades/_load_negotiations')
            else:
                you_send = you_get = "?"
            terms = QLabel(f"You send: {_humanize(you_send)}\nYou get: {_humanize(you_get)}")
            terms.setWordWrap(True)
            cl.addWidget(terms)
            if last:
                lm = QLabel(_humanize(last))
                lm.setWordWrap(True)
                style_text(lm, "muted2", None, None, italic=True)
                cl.addWidget(lm)
            hist = safe_call(lambda: list(getattr(n, "history", None) or []),
                         [], context='trades/_load_negotiations') or []
            if hist:
                htxt = "\n".join(
                    f"{h.get('date', '')} — "
                    f"{'You' if h.get('by') == 'user' else _humanize(h.get('by', ''))}: "
                    f"{_humanize(h.get('summary', ''))}"
                    for h in hist if isinstance(h, dict))
                h = QLabel(htxt)
                h.setWordWrap(True)
                style_text(h, "muted2", 12)
                cl.addWidget(h)
            btns = QHBoxLayout()
            if status == "awaiting_user":
                acc = QPushButton("Accept")
                acc.setObjectName("primary-btn")
                acc.clicked.connect(
                    lambda _=None, nid=neg_id: self._neg_answer(nid, True))
                dec = QPushButton("Decline")
                dec.clicked.connect(
                    lambda _=None, nid=neg_id: self._neg_answer(nid, False))
                ctr = QPushButton("Counter with current builder terms")
                ctr.clicked.connect(
                    lambda _=None, nid=neg_id: self._neg_counter(nid))
                btns.addWidget(acc)
                btns.addWidget(dec)
                btns.addWidget(ctr)
            inbox = QPushButton("Open inbox to answer")
            inbox.clicked.connect(self._open_inbox)
            btns.addWidget(inbox)
            btns.addStretch()
            cl.addLayout(btns)
            self._neg_layout.addWidget(card)
        self._neg_layout.addStretch()

    def _open_inbox(self):
        try:
            self.main_window.show_inbox()
        except Exception as e:
            modal.information(self, "Inbox",
                                    f"Could not open the inbox: {e}")

    def _neg_answer(self, neg_id, accept):
        if self._mp_send_or_warn("Negotiation", "answer_ai_offer", {
                "negotiation_id": str(neg_id),
                "decision": "accept" if accept else "decline"}):
            return
        try:
            import trade_negotiation as tn
        except Exception:
            tn = None
        if tn is None:
            modal.warning(self, "Negotiation",
                                "Negotiation machinery unavailable.")
            return
        try:
            ok = (tn.accept_negotiation(self.game, neg_id) if accept
                  else tn.decline_negotiation(self.game, neg_id))
        except Exception as e:
            modal.warning(self, "Negotiation",
                                f"Could not answer: {e}")
            return
        if ok:
            self._note_ok("Trade accepted — done deal."
                          if accept else "Walked away from the table.")
        else:
            self._note_err("That negotiation is no longer open.")
        self._load_negotiations()
        self._load_my_assets()

    def _neg_counter(self, neg_id):
        if self._mp_host_only("Counter-offer"):
            return
        has_assets = bool(self._give_pids or self._give_picks
                          or self._want_pids or self._want_picks)
        if not has_assets:
            self._note_err("Build your counter in the Deal builder first, "
                           "then press this button again.")
            return
        try:
            import trade_negotiation as tn
        except Exception:
            tn = None
        if tn is None:
            self._note_err("Negotiation machinery unavailable.")
            return
        neg = safe_call(lambda: tn.get_negotiation(self.game, neg_id), context='trades/_neg_counter')
        if neg is None or not safe_call(lambda: neg.is_open, False, context='trades/_neg_counter'):
            self._note_err("That negotiation is no longer open.")
            return
        my = _user_team(self.game)
        partner = safe_call(lambda: tn.find_team(
            self.game, getattr(neg, "partner_team_name", "")), context='trades/_neg_counter')
        if my is None or partner is None:
            self._note_err("Could not resolve teams.")
            return
        if self._partner is not None and _team_name(self._partner) \
                != _team_name(partner):
            self._note_err(
                f"The Deal builder is set to {_team_name(self._partner)}. "
                f"Switch it to {_team_name(partner)} before you counter.")
            return
        give_players, give_picks, want_players, want_picks = \
            self._collect_assets()
        if not (give_players or give_picks or want_players or want_picks):
            self._note_err("Empty counter-offer.")
            return
        try:
            retention, acquire, protection = self._validate_terms(
                my, partner, give_players, give_picks, want_players)
        except ValueError as e:
            self._note_err(str(e))
            return
        try:
            tn.send_counter(
                self.game, neg,
                give_players + give_picks, want_players + want_picks,
                retention={**retention, **acquire},
                pick_protection=protection)
            self._note_ok(
                f"Counter sent to {getattr(neg, 'partner_team_name', '')} — "
                "they answer in 1-3 days via your inbox.")
        except Exception as e:
            self._note_err(f"Counter failed: {e}")
        self._load_negotiations()

    # -- completed-trade log ---------------------------------------------------

    def _load_completed_log(self):
        self._clear_layout(self._log_layout)
        gm = _resolve_gm(self.game)
        recs = safe_call(lambda: list(
            getattr(gm, "trade_history", None) or []), [], context='trades/_load_completed_log') or []
        if not recs:
            self._log_layout.addWidget(empty_state_panels(
                self.game,
                "No completed trades yet this career — the log "
                "fills in as deals get done. Your club at a glance:"))
            self._log_layout.addStretch()
            return
        for r in reversed(recs[-30:]):
            try:
                dt = str(safe_call(lambda: getattr(r, "date", ""), "", context='trades/_load_completed_log') or "")
                ta = str(safe_call(lambda: getattr(r, "team_a", ""), "", context='trades/_load_completed_log') or "")
                tb = str(safe_call(lambda: getattr(r, "team_b", ""), "", context='trades/_load_completed_log') or "")
                a_gave = [_humanize(x) for x in
                          (safe_call(lambda: list(
                              getattr(r, "a_gave", None) or []), [], context='trades/_load_completed_log') or [])]
                b_gave = [_humanize(x) for x in
                          (safe_call(lambda: list(
                              getattr(r, "b_gave", None) or []), [], context='trades/_load_completed_log') or [])]
                summ = str(safe_call(lambda: getattr(r, "summary", ""),
                                 "", context='trades/_load_completed_log') or "")
                card = QGroupBox(f"{_team_colors(ta)['abbr']} {_humanize(ta)} ⇄ "
                                 f"{_team_colors(tb)['abbr']} {_humanize(tb)}"
                                 f"  ·  {dt}")
                card.setStyleSheet(
                    "QGroupBox { border-left: 4px solid "
                    f"{_team_colors(ta)['primary']}; }}")
                cl = QVBoxLayout(card)
                d1 = QLabel(f"{_humanize(ta)} sent: "
                            f"{', '.join(a_gave) if a_gave else '—'}")
                d2 = QLabel(f"{_humanize(tb)} sent: "
                            f"{', '.join(b_gave) if b_gave else '—'}")
                d1.setWordWrap(True)
                d2.setWordWrap(True)
                cl.addWidget(d1)
                cl.addWidget(d2)
                if summ:
                    s = QLabel(_humanize(summ))
                    s.setWordWrap(True)
                    style_text(s, "muted2")
                    cl.addWidget(s)
                self._log_layout.addWidget(card)
            except Exception:
                continue
        self._log_layout.addStretch()

    # -- deep-link --------------------------------------------------------------

    def set_teams(self, team_name, player_id, give_picks=None,
                  want_picks=None):
        """Preload a partner (from compare / draft deep-links).

        /trades?team=<name>&player=<id> (+ give_picks=/want_picks= for
        draft-day counter starting points).
        """
        target = (team_name or "").strip()
        if not target and player_id:
            target = self._team_for_player(player_id)
        if not target:
            return
        self._select_partner(target)
        if player_id and str(player_id) in {
                _pid(p) for p, _ in self._partner_players}:
            self._want_pids.add(str(player_id))
        touched = False
        for pid in (give_picks or []):
            if str(pid) in {_pid(pk) for pk in self._my_picks}:
                self._give_picks.add(str(pid))
                touched = True
        for pid in (want_picks or []):
            if str(pid) in {_pid(pk) for pk in self._partner_picks}:
                self._want_picks.add(str(pid))
                touched = True
        self._prune_terms()
        self._render_asset_lists()
        self._update_slot_labels()
        self._render_deal_chips()
        self._render_terms()
        self._schedule_evaluate()
        if touched:
            self._note_plain("Counter starting point loaded — adjust the "
                             "deal and propose.")

    def preload_give_asset(self, asset):
        """Stage one asset on the user's (give) side of the trade, then
        re-render through the single canonical pipeline.

        PUBLIC deep-link API for external callers (draft war room,
        context menus, trade block). Callers must use this instead of
        poking the private ``_give_pids`` / ``_give_picks`` sets and
        hand-rolling their own render sequences — the two old call
        sites diverged (one skipped ``_render_deal_chips``), which is
        exactly the drift this method exists to prevent.

        ``asset`` may be:
          - a player object (staged into ``_give_pids``), or
          - a pick object (staged into ``_give_picks``), or
          - a string id, auto-resolved against the user's tradable
            players first, then the user's tradable picks.

        The asset is staged only when it is actually in the user's
        tradable lists, so phantom selections can never be created.
        After staging, the canonical pipeline runs — the same sequence
        used by ``set_teams`` and partner selection::

            _prune_terms -> _render_asset_lists -> _update_slot_labels
            -> _render_deal_chips -> _render_terms -> _schedule_evaluate

        Returns True when the asset was staged, False when the asset
        was missing / not tradable. Never raises: a missed preload is
        cosmetic, not an error.
        """
        try:
            if asset is None:
                return False
            # Ensure the user's tradable lists are populated (no-op once
            # the screen has refreshed).
            if not self._my_players and not self._my_picks:
                self._load_my_assets()
            pid = (str(asset).strip() if isinstance(asset, str)
                   else _pid(asset))
            if not pid:
                return False
            if pid in {_pid(p) for p, _ in self._my_players}:
                self._give_pids.add(pid)
            elif pid in {_pid(pk) for pk in self._my_picks}:
                self._give_picks.add(pid)
            else:
                return False
            self._prune_terms()
            self._render_asset_lists()
            self._update_slot_labels()
            self._render_deal_chips()
            self._render_terms()
            self._schedule_evaluate()
            return True
        except Exception as exc:
            print(f"[trades] preload_give_asset failed: {exc}")
            return False

    def _team_for_player(self, player_id):
        league = _league(self.game)
        teams = safe_call(lambda: list(getattr(league, "teams", None) or []),
                      [], context='trades/_team_for_player') or []
        for t in teams:
            players, _picks = _team_trade_lists(t)
            for p, _lvl in players:
                if _pid(p) == str(player_id):
                    return _team_name(t)
        return ""
