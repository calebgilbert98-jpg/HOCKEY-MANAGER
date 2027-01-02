"""Offer Sheets screen: sign a rival club's unsigned RFA.

Native port of the web UI offer sheets screen
(web_ui/templates/offer_sheets.html + web_ui/screens/offer_sheets.py +
web_ui/static/js/offer_sheets.js). Calls the game object DIRECTLY --
no Flask/HTTP, no command queue, no JSON.

Game methods used (all real, same rulebook as the desktop
OfferSheetWindow and the July pass):
  - rfa_system: is_rfa, market_value_estimate, offer_sheet_compensation,
    own_pick_available, ai_match_decision, apply_offer_sheet_matched,
    execute_offer_sheet
  - player_decision: contract_appeal (interest read),
    player_accepts_offer_sheet (player decision)
  - salary_cap_system.cap_breakdown(team)["space"]
  - transaction_windows.check_window("offer_sheet", date)
  - attribute_composites.talent_tier
"""

from PySide6.QtWidgets import (
    QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMessageBox, QPushButton, QSlider, QSplitter, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt, QTimer

from .base import BaseScreen, clear_layout, team_accent
from .spice import (identity_header, severity_pill, spice_empty,
                    timeline_panel)
from native_ui.safe import safe_call
from roster_limits import ACTIVE_ROSTER_MAX, active_roster_count
from native_ui.dialogs import modal


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------


def _pid(p):
    return str(safe_call(lambda: getattr(p, "id", id(p)), "", context='offer_sheets/_pid'))


def _player_name(p):
    return safe_call(lambda: getattr(p, "full_name", "?"), "?", context='offer_sheets/_player_name')


def _pos_str(p):
    pos = safe_call(lambda: getattr(p, "primary_position", ""), "", context='offer_sheets/_pos_str')
    raw = getattr(pos, "value", pos)
    try:
        return str(raw or "?").strip()
    except Exception:
        return "?"


def _player_ovr(p):
    try:
        fn = getattr(p, "overall_rating", None)
        if callable(fn):
            v = fn()
            if v:
                return int(v)
    except Exception:
        pass
    return safe_call(lambda: int(getattr(p, "overall", 0) or 0), 0, context='offer_sheets/_player_ovr')


def _fmt_money(v):
    try:
        v = int(v or 0)
    except Exception:
        return "--"
    if v < 0:
        return "-" + _fmt_money(-v)
    if v >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"${v / 1_000:.0f}K"
    return f"${v:,}"


def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context='offer_sheets/_resolve_gm') or game


def _user_team(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.user_team, context='offer_sheets/_user_team')
            or safe_call(lambda: getattr(game, "user_team", None), context='offer_sheets/_user_team'))


def _user_league(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.league, context='offer_sheets/_user_league')
            or safe_call(lambda: getattr(game, "league", None), context='offer_sheets/_user_league'))


# ---------------------------------------------------------------------------
# game-data helpers (ported from web_ui/screens/offer_sheets.py)
# ---------------------------------------------------------------------------

def _rfa_mod():
    try:
        import rfa_system as _rfa
        return _rfa
    except Exception:
        return None


def _tier_label(ovr, player):
    from attribute_composites import talent_tier_at
    return talent_tier_at(player, ovr)


def _targets(game):
    """Unsigned RFAs on rival NHL clubs (arbitration filers excluded --
    filing blocks offer sheets, same as the desktop and the July pass).
    Returns [(player, team, market), ...] sorted by market desc."""
    rfa = _rfa_mod()
    if rfa is None:
        return []
    league = _user_league(game)
    user = _user_team(game)
    user_name = str(safe_call(lambda: getattr(user, "team_name", ""), "", context='offer_sheets/_targets'))
    teams = safe_call(lambda: list(getattr(league, "teams", None) or []),
                  [], context='offer_sheets/_targets') or []
    out = []
    for team in teams:
        try:
            if team is user:
                continue
            if str(safe_call(lambda: getattr(team, "team_name", ""),
                         "", context='offer_sheets/_targets')) == user_name:
                continue
            if str(safe_call(lambda: getattr(team, "league_name", ""),
                         "", context='offer_sheets/_targets')) != "National Hockey League":
                continue
            for p in list(safe_call(lambda: getattr(team, "roster", None)
                                or [], [], context='offer_sheets/_targets') or []):
                try:
                    if not rfa.is_rfa(p):
                        continue
                    if bool(getattr(p, "arbitration_filed", False)):
                        continue
                    if bool(getattr(p, "offer_sheet_pending", False)):
                        continue
                    market = int(rfa.market_value_estimate(p, league) or 0)
                    out.append((p, team, market))
                except Exception:
                    continue
        except Exception:
            continue
    out.sort(key=lambda t: t[2], reverse=True)
    return out


def _cap_space(game, team):
    try:
        from salary_cap_system import cap_breakdown
        return int(safe_call(lambda: cap_breakdown(team).get("space", 0),
                         0, context='offer_sheets/_cap_space') or 0)
    except Exception:
        return 0


def _window_check(game):
    try:
        import transaction_windows as _tw
        d = safe_call(lambda: getattr(game, "current_date", None), context='offer_sheets/_window_check')
        ok, why = _tw.check_window("offer_sheet", d)
        return bool(ok), (why or "")
    except Exception:
        return True, ""


def _compensation_pick_status(user_team, year, picks):
    """Port of compensation_pick_status (offer_sheet_ui.py): which required
    compensation picks the user can actually furnish (own picks, no
    double-count). Returns (lines, missing_rounds). Never raises."""
    rfa = _rfa_mod()
    lines, missing, used = [], [], set()
    if rfa is None:
        return lines, picks
    for rnd in picks:
        pk, y = None, year
        for yy in range(year, year + 7):
            cand = safe_call(lambda: rfa.own_pick_available(user_team, yy, rnd), context='offer_sheets/_compensation_pick_status')
            if cand is not None and id(cand) not in used:
                pk, y = cand, yy
                break
        if pk is None:
            missing.append(rnd)
            lines.append({"ok": False,
                          "text": f"round {rnd}: not yours to trade "
                                  f"({year}-{year + 6})"})
        else:
            used.add(id(pk))
            lines.append({"ok": True,
                          "text": f"{y} round {rnd} (your own pick)"})
    return lines, missing


def _preview(game, player, aav, years):
    """Live preview: compensation, checks, qualitative interest read
    (no roll revealed -- desktop rule). Mirrors
    OfferSheetWindow._update_preview. Returns dict; never raises."""
    out = {"ok": False, "error": "", "compensation": None, "checks": [],
           "valid": False, "interest": "", "market": 0}
    rfa = _rfa_mod()
    user = _user_team(game)
    league = _user_league(game)
    if rfa is None or user is None or league is None:
        out["error"] = "Offer-sheet engine unavailable."
        return out
    try:
        label, picks = rfa.offer_sheet_compensation(
            aav, rfa._cap_of(league), years=years)
    except Exception:
        label, picks = "?", []
    year = int(safe_call(lambda: getattr(league, "season_year", 2026),
                     2026, context='offer_sheets/_preview') or 2026) + 1
    comp_lines, missing = _compensation_pick_status(user, year, picks)
    out["compensation"] = {"label": label or "No compensation",
                           "lines": comp_lines, "missing": missing}
    checks = []
    space = _cap_space(game, user)
    checks.append({"ok": space >= aav,
                   "text": f"Cap space {_fmt_money(space)} vs "
                           f"{_fmt_money(aav)}/yr"})
    n_roster = safe_call(lambda: active_roster_count(user), 0, context='offer_sheets/_preview')
    checks.append({"ok": n_roster < ACTIVE_ROSTER_MAX,
                   "text": f"Roster {n_roster}/{ACTIVE_ROSTER_MAX}"})
    if missing:
        checks.append({"ok": False,
                       "text": "Missing own picks — sheet can't be signed"})
    win_ok, win_msg = _window_check(game)
    checks.append({"ok": win_ok,
                   "text": ("Offer-sheet window open" if win_ok
                            else f"Window closed — {win_msg}")})
    out["checks"] = checks
    out["valid"] = bool(all(c["ok"] for c in checks))
    # Qualitative interest read (no roll revealed) -- desktop rule.
    try:
        import player_decision as _pd
        original_team = None
        for (p, t, _m) in _targets(game):
            if _pid(p) == _pid(player):
                original_team = t
                break
        appeal, _reasons = _pd.contract_appeal(
            player, user, aav, years, current_team=original_team,
            league=league, app=game, is_offer_sheet=True)
        if appeal >= 0.7:
            out["interest"] = "His camp is listening closely."
        elif appeal >= 0.52:
            out["interest"] = "His camp is lukewarm — money talks."
        elif appeal >= 0.35:
            out["interest"] = "His camp sounds cool on the idea."
        else:
            out["interest"] = "His camp wants nothing to do with this."
    except Exception:
        pass
    try:
        out["market"] = int(rfa.market_value_estimate(player, league) or 0)
    except Exception:
        pass
    out["ok"] = True
    return out


def _present(game, player, aav, years):
    """Run the desktop present-offer-sheet flow on the Qt thread:
    revalidate window/picks/cap/roster, then the real engine
    (player_accepts_offer_sheet -> ai_match_decision ->
    apply_offer_sheet_matched / execute_offer_sheet).
    Port of handle_present_offer_sheet_command. Returns (ok, summary)."""
    rfa = _rfa_mod()
    if rfa is None:
        return False, "Offer-sheet engine unavailable."
    league = _user_league(game)
    user = _user_team(game)
    pname = _player_name(player)
    if user is None or league is None:
        return False, f"{pname} is no longer an available target."
    # 1. Window gate.
    win_ok, win_msg = _window_check(game)
    if not win_ok:
        return False, (win_msg or "Offer-sheet window closed.")
    from mp_routes import _mp_route, is_mp_client
    if is_mp_client(game):
        _mp_route(getattr(game, "game_manager", None) or game, "offer_sheet", {
            "player_id": str(getattr(player, "id", "")),
            "aav": int(aav), "years": int(years)})
        return True, f"Offer sheet for {pname} sent to the host."
    # 2. Compensation + own picks.
    try:
        label, picks = rfa.offer_sheet_compensation(
            aav, rfa._cap_of(league), years=years)
    except Exception as e:
        return False, f"Could not price compensation: {e}"
    year = int(safe_call(lambda: getattr(league, "season_year", 2026),
                     2026, context='offer_sheets/_present') or 2026) + 1
    _lines, missing = _compensation_pick_status(user, year, picks)
    if missing:
        return False, (f"You don't hold your own picks for the required "
                       f"compensation ({label}). Without them the sheet "
                       "can't be signed.")
    # 3. Cap + roster room.
    space = _cap_space(game, user)
    if space < aav:
        return False, (f"Not enough cap space: {_fmt_money(space)} "
                       f"available vs {_fmt_money(aav)}/yr.")
    n_roster = safe_call(lambda: active_roster_count(user), 0, context='offer_sheets/_present')
    if n_roster >= ACTIVE_ROSTER_MAX:
        return False, "Your NHL roster is full."
    # 4. The player must agree to sign (real engine). Asking over and over
    #    used to work sooner or later: his answer has luck in it.
    import extension_talks
    gm = getattr(game, "game_manager", None) or game
    today = getattr(gm, "current_date", None)
    closed = extension_talks.agent_closed(player, today, user.team_name)
    if closed:
        return False, closed
    try:
        import player_decision as _pd
        original_team = None
        for (p, t, _m) in _targets(game):
            if _pid(p) == _pid(player):
                original_team = t
                break
        rng = None
        willing, _appeal, reasons = _pd.player_accepts_offer_sheet(
            player, user, aav, years, original_team,
            league=league, app=game, rng=rng)
    except Exception:
        # No answer is not a yes.
        willing, reasons = False, ["His agent could not be reached."]
    if not willing:
        extension_talks.note_refusal(player, today, user.team_name)
        why = f" {reasons[0]}" if reasons else ""
        try:
            news = getattr(game, "add_news", None)
            if callable(news):
                news(f"{pname} rejects your offer sheet "
                     f"({_fmt_money(aav)}/yr x {years}y).{why}")
        except Exception:
            pass
        return False, f"{pname} won't sign.{why}"
    # 5. The original club matches or declines -- ai_match_decision,
    #    the same the July pass uses. One rulebook.
    try:
        tname = (safe_call(lambda: getattr(original_team, "team_name", "?"),
                       "?", context='offer_sheets/_present') if original_team is not None else "?")
        if rfa.ai_match_decision(original_team, player, aav, label):
            mres = rfa.apply_offer_sheet_matched(
                league, user, original_team, player, aav, years, app=game)
            story = mres.get("story", "") if isinstance(mres, dict) else ""
            msg = f"{tname} matched. He stays."
            if story:
                msg += f" {story}"
            return True, msg
        res = rfa.execute_offer_sheet(
            league, user, original_team, player, aav, years,
            app=game)
        if isinstance(res, dict) and not res.get("ok"):
            return False, (f"The sheet failed: "
                           f"{res.get('reason', 'unknown')}.")
        story = res.get("story", "") if isinstance(res, dict) else ""
        msg = f"He's yours! {label} goes to {tname}."
        if story:
            msg += f" {story}"
        return True, msg
    except Exception as e:
        return False, f"Offer sheet failed: {e}"



def _compensation_tiers(cap=0):
    """[(range_label, compensation_label)] from the real rfa bands."""
    rfa = _rfa_mod()
    bands = None
    if rfa is not None:
        try:
            bands = rfa._scaled_offer_sheet_bands(int(cap or 0))
        except Exception:
            bands = getattr(rfa, "OFFER_SHEET_COMPENSATION", None)
    if not bands:
        return []
    out, prev = [], 0
    for upper, label, _picks in bands:
        if upper >= 10 ** 17:
            rng = f"Over {_fmt_money(prev)} AAV"
        elif prev == 0:
            rng = f"Up to {_fmt_money(upper)} AAV"
        else:
            rng = f"{_fmt_money(prev)} – {_fmt_money(upper)} AAV"
        out.append((rng, label))
        prev = upper
    return out


def _own_picks_text(game, user):
    """Own-pick availability for compensation rounds, next 2 drafts."""
    rfa = _rfa_mod()
    league = _user_league(game)
    if rfa is None or user is None or league is None:
        return ""
    year = int(safe_call(lambda: getattr(league, "season_year", 2026),
                         2026, context="offer_sheets/_own_picks") or 2026) + 1
    bits = []
    for yy in (year, year + 1):
        marks = []
        for rnd in (1, 2, 3):
            ok = safe_call(
                lambda yy=yy, rnd=rnd: rfa.own_pick_available(user, yy, rnd),
                context="offer_sheets/_own_picks") is not None
            marks.append(f"R{rnd} {'✓' if ok else '✗'}")
        bits.append(f"{yy}: " + " ".join(marks))
    return "Your own picks (compensation needs your own) — " + " · ".join(bits)


def _cap_total(team):
    try:
        from salary_cap_system import cap_breakdown
        return int(cap_breakdown(team).get("cap", 0) or 0)
    except Exception:
        return 0


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------

class OfferSheetsScreen(BaseScreen):
    """Sign a rival club's unsigned RFA: pick a target, tune AAV/term,
    watch the live compensation preview, present the sheet."""

    title = "Offer Sheets"

    _AAV_MIN = 1.0
    _AAV_MAX = 12.0    # until the cap is known; see _fit_slider

    def _build_body(self):
        self._selected = None  # (player, team, market)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.timeout.connect(self._refresh_preview)

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        self._layout.addWidget(self._status_lbl)
        self._timeline_host = QWidget()
        self._timeline_lay = QVBoxLayout(self._timeline_host)
        self._timeline_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._timeline_host)

        # With nobody to sign, the page shows who is coming instead of an
        # empty workshop.
        from PySide6.QtWidgets import QFrame, QScrollArea
        self._waiting = QScrollArea()
        self._waiting.setWidgetResizable(True)
        self._waiting.setFrameShape(QFrame.NoFrame)
        self._waiting.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        self._waiting_lay = QVBoxLayout(host)
        self._waiting_lay.setContentsMargins(0, 0, 0, 0)
        self._waiting_lay.setSpacing(10)
        self._waiting.setWidget(host)
        self._waiting.hide()
        self._layout.addWidget(self._waiting, 1)

        splitter = self._workshop = QSplitter(Qt.Horizontal)
        self._layout.addWidget(splitter, 1)

        # --- left: target list ---
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_group = QGroupBox("Unsigned RFAs")
        lg = QVBoxLayout(left_group)
        self._count_lbl = QLabel("")
        lg.addWidget(self._count_lbl)
        self._target_list = QListWidget()
        self._target_list.currentRowChanged.connect(self._on_select)
        self._left_group_lay = lg
        lg.addWidget(self._target_list, 1)
        # Under the (often empty) target list: your own expiring
        # RFAs to protect + needs a sheet could fill -- own
        # content, rebuilt in refresh, never a void.
        self._left_panels_host = QWidget()
        self._left_panels_lay = QVBoxLayout(self._left_panels_host)
        self._left_panels_lay.setContentsMargins(0, 0, 0, 0)
        lg.addWidget(self._left_panels_host, 1)
        left_layout.addWidget(left_group)
        splitter.addWidget(left)

        # --- right: detail + terms ---
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)

        detail_group = QGroupBox("Target")
        dg = QVBoxLayout(detail_group)
        self._detail_host = QWidget()
        self._detail_lay = QVBoxLayout(self._detail_host)
        self._detail_lay.setContentsMargins(0, 0, 0, 0)
        dg.addWidget(self._detail_host)
        self._detail_lbl = QLabel("Select a player on the left.")
        self._detail_lbl.setWordWrap(True)
        dg.addWidget(self._detail_lbl)
        right_layout.addWidget(detail_group)

        terms_group = QGroupBox("Terms")
        tg = QVBoxLayout(terms_group)

        aav_row = QHBoxLayout()
        aav_row.addWidget(QLabel("A year"))
        self._aav_slider = QSlider(Qt.Horizontal)
        self._aav_slider.setRange(int(self._AAV_MIN * 10),
                                 int(self._AAV_MAX * 10))
        self._aav_slider.setValue(40)
        self._aav_slider.setTickPosition(QSlider.TicksBelow)
        self._aav_slider.setTickInterval(10)
        self._aav_slider.valueChanged.connect(self._on_terms_changed)
        aav_row.addWidget(self._aav_slider, 1)
        self._aav_val = QLabel("$4.0M")
        self._aav_val.setMinimumWidth(70)
        aav_row.addWidget(self._aav_val)
        tg.addLayout(aav_row)

        yrs_row = QHBoxLayout()
        yrs_row.addWidget(QLabel("Years"))
        self._yrs_slider = QSlider(Qt.Horizontal)
        self._yrs_slider.setRange(1, 5)
        self._yrs_slider.setValue(4)
        self._yrs_slider.setTickPosition(QSlider.TicksBelow)
        self._yrs_slider.setTickInterval(1)
        self._yrs_slider.valueChanged.connect(self._on_terms_changed)
        yrs_row.addWidget(self._yrs_slider, 1)
        self._yrs_val = QLabel("4 yrs")
        self._yrs_val.setMinimumWidth(70)
        yrs_row.addWidget(self._yrs_val)
        tg.addLayout(yrs_row)
        right_layout.addWidget(terms_group)

        comp_group = QGroupBox("What he costs you")
        cg = QVBoxLayout(comp_group)
        self._comp_lbl = QLabel("Select a target to preview compensation.")
        self._comp_lbl.setWordWrap(True)
        cg.addWidget(self._comp_lbl)
        right_layout.addWidget(comp_group)

        checks_group = QGroupBox("Can you do it?")
        chg = QVBoxLayout(checks_group)
        self._checks_host = QWidget()
        self._checks_lay = QVBoxLayout(self._checks_host)
        self._checks_lay.setContentsMargins(0, 0, 0, 0)
        self._checks_lay.setSpacing(4)
        chg.addWidget(self._checks_host)
        self._checks_lbl = QLabel("")
        self._checks_lbl.setWordWrap(True)
        chg.addWidget(self._checks_lbl)
        right_layout.addWidget(checks_group)

        self._interest_lbl = QLabel("")
        self._interest_lbl.setWordWrap(True)
        right_layout.addWidget(self._interest_lbl)

        self._result_lbl = QLabel("")
        self._result_lbl.setWordWrap(True)
        right_layout.addWidget(self._result_lbl)

        self._present_btn = QPushButton("Present Offer Sheet")
        self._present_btn.setToolTip(
            "Select an unsigned RFA on the left first")
        self._present_btn.setObjectName("primary-btn")
        self._present_btn.setEnabled(False)
        self._present_btn.clicked.connect(self._on_present)
        right_layout.addWidget(self._present_btn)

        guide_group = QGroupBox("How offer sheets work")
        gg = QVBoxLayout(guide_group)
        self._guide_lbl = QLabel("")
        self._guide_lbl.setWordWrap(True)
        self._guide_lbl.setAlignment(Qt.AlignTop)
        gg.addWidget(self._guide_lbl)
        gg.addStretch()
        right_layout.addWidget(guide_group, 1)
        self._set_terms_enabled(False)
        splitter.addWidget(right)
        splitter.setSizes([320, 520])

        self.refresh()

    def _set_terms_enabled(self, enabled):
        for w in (getattr(self, "_aav_slider", None),
                  getattr(self, "_yrs_slider", None)):
            if w is not None:
                w.setEnabled(bool(enabled))
                w.setToolTip("" if enabled else
                             "Select an unsigned RFA target first")
        if not enabled and getattr(self, "_present_btn", None) is not None:
            self._present_btn.setEnabled(False)

    def _refresh_timeline(self, n_targets, win_ok, win_msg, space):
        """Window timeline from the real game date (Jul 1 - Dec 1)."""
        try:
            user = _user_team(self.game)
            tname = safe_call(lambda: getattr(user, "team_name", ""),
                              "", context="offer_sheets/timeline")
            d = safe_call(lambda: getattr(
                _resolve_gm(self.game), "current_date", None),
                context="offer_sheets/timeline") or safe_call(
                lambda: getattr(self.game, "current_date", None),
                context="offer_sheets/timeline")
            today_frac = today_label = None
            if d is not None and hasattr(d, "timetuple"):
                today_frac = (d.timetuple().tm_yday - 1) / 365.0
                today_label = f"Today {d:%b %d}"
            n_roster = safe_call(
                lambda: len(list(getattr(user, "roster", None) or [])),
                0, context="offer_sheets/timeline")
            clear_layout(self._timeline_lay)
            self._timeline_lay.addWidget(timeline_panel(
                "Offer-sheet window", "Jul 1 — window opens",
                "Dec 1 — window closes", 181 / 365.0, 334 / 365.0,
                today_frac=today_frac, today_label=today_label,
                open_now=win_ok, accent=team_accent(self.game),
                team_name=tname or "",
                chips=[("WINDOW OPEN" if win_ok else
                        f"WINDOW CLOSED — {win_msg or 'outside window'}",
                        "good" if win_ok else "bad"),
                       (f"{n_targets} unsigned RFA"
                        f"{'s' if n_targets != 1 else ''}",
                        "gold" if n_targets else "neutral"),
                       (f"Cap space {_fmt_money(space)}",
                        "good" if space > 0 else "bad"),
                       (f"Roster {n_roster}/{ACTIVE_ROSTER_MAX}",
                        "warn" if n_roster >= ACTIVE_ROSTER_MAX else "info")]))
        except Exception as e:
            print(f"[offer_sheets] timeline failed: {e}")

    def _refresh_detail_card(self):
        """Identity header for the selected target (hero: portrait),
        or an honest empty-state panel filling the void."""
        try:
            clear_layout(self._detail_lay)
            accent = team_accent(self.game)
            if self._selected is None:
                user = _user_team(self.game)
                self._detail_lay.addWidget(spice_empty(
                    "No target selected",
                    "Pick an unsigned RFA on the left to price a sheet. "
                    "His club can match and keep him, or take the "
                    "compensation picks — terms stay disabled until "
                    "a target is chosen.",
                    accent,
                    team_name=safe_call(
                        lambda: getattr(user, "team_name", ""), "",
                        context="offer_sheets/detail_card") or "",
                    chips=[("JUL 1 – DEC 1 WINDOW", "info"),
                           ("OWN PICKS ONLY", "warn")]))
                return
            player, team, market = self._selected
            tname = safe_call(lambda: getattr(team, "team_name", "?"),
                              "?", context="offer_sheets/detail_card")
            ovr = _player_ovr(player)
            self._detail_lay.addWidget(identity_header(
                _player_name(player),
                f"Rights held by {tname} · worth about "
                f"{_fmt_money(market)}/yr",
                team_name=tname, accent=accent, portrait_player=player,
                chips=[(_pos_str(player), "info"),
                       (f"AGE {safe_call(lambda: int(getattr(player, 'age', 0) or 0), 0, context='offer_sheets/detail_card')}",
                        "neutral"),
                       (_tier_label(ovr, player).upper(),
                        "gold" if ovr >= 85 else "good" if ovr >= 75
                        else "info"),
                       (f"EST {_fmt_money(market)}/YR", "warn")]))
        except Exception as e:
            print(f"[offer_sheets] detail card failed: {e}")

    def _refresh_guide(self, n_targets, win_ok, win_msg, space):
        user = _user_team(self.game)
        lines = [
            f"Window: July 1 – December 1 "
            f"({'OPEN' if win_ok else 'CLOSED — ' + (win_msg or 'outside window')}). "
            "Only a rival club's unsigned RFA can be sheeted; "
            "arbitration filers are excluded. His club can match "
            "and keep him, or take the compensation picks below.",
        ]
        if n_targets == 0:
            lines.append(
                "No targets right now: every rival RFA is signed, "
                "filed for arbitration, or the window is shut. "
                "Check back in the July 1 – December 1 window — "
                "terms stay disabled until a target is selected.")
        tiers = _compensation_tiers(_cap_total(user))
        if tiers:
            lines.append("Compensation by AAV (your own picks, "
                         "next draft):")
            lines += [f"• {rng}: {label}" for rng, label in tiers]
        n_roster = safe_call(
            lambda: len(list(getattr(user, "roster", None) or [])), 0,
            context="offer_sheets/_refresh_guide")
        lines.append(f"Your cap space: {_fmt_money(space)} · "
                     f"Roster: {n_roster}/{ACTIVE_ROSTER_MAX}")
        picks = _own_picks_text(self.game, user)
        if picks:
            lines.append(picks)
        self._guide_lbl.setText("\n".join(lines))
        self._refresh_timeline(n_targets, win_ok, win_msg, space)
        self._refresh_detail_card()

    def _show_person(self, player):
        show = getattr(self.main_window, "show_player", None)
        if callable(show):
            show(player)

    def _render_waiting(self, win_ok, space):
        """Nobody to sign: who could be there in July, what each would cost
        you, and which of your own men a rival could come for."""
        from datetime import date

        from PySide6.QtWidgets import QGridLayout

        from .base import (left_click, player_pos, portrait, shown_ovr,
                           soul_hero)
        from .fa_frenzy import _restricted, _runs_out
        from .history_book import man_row
        from .tactics_boards import text, tile
        lay = self._waiting_lay
        clear_layout(lay)
        rfa, league = _rfa_mod(), _user_league(self.game)
        mine = _user_team(self.game)
        cap = _cap_total(mine)

        def price(p):
            worth = int(safe_call(lambda: rfa.market_value_estimate(p, league), 0,
                                  context="offer_sheets/waiting") or 0)
            label, _picks = safe_call(
                lambda: rfa.offer_sheet_compensation(worth, cap, years=4),
                ("?", []), context="offer_sheets/waiting")
            return worth, str(label)
        coming = sorted(
            ((shown_ovr(p, mine), t, p)
             for t in getattr(league, "teams", None) or []
             if t is not mine and getattr(t, "league_name", None)
             == getattr(mine, "league_name", None)
             for p in getattr(t, "roster", None) or []
             if _runs_out(p) and _restricted(p)), key=lambda r: -r[0])
        ours = sorted((p for p in getattr(mine, "roster", None) or []
                       if _runs_out(p) and _restricted(p)),
                      key=lambda p: -shown_ovr(p, mine))
        today = getattr(_resolve_gm(self.game), "current_date", None)
        left = None
        if today is not None and not win_ok:
            day = date(today.year, today.month, today.day)
            opens = date(day.year + ((day.month, day.day) > (7, 1)), 7, 1)
            left = (opens - day).days
        lay.addWidget(soul_hero(
            "Nobody to sign right now" if left is None else
            f"{left} day{'s' if left != 1 else ''} until you can go after "
            "other clubs' young players",
            "From July 1 to December 1 you can offer a contract to a young "
            "player whose club has not signed him. His club then pays him "
            "the same and keeps him, or lets him go for your draft picks.",
            [("Could be there", len(coming)),
             ("Your own at risk", len(ours)),
             ("Cap space", _fmt_money(space))],
            team_accent(self.game)))
        if coming:
            lay.addWidget(text("The best who could be there",
                               "text_strong", 15, 700))
        for start in range(0, min(len(coming), 10), 5):
            row = QHBoxLayout()
            row.setSpacing(10)
            for ovr, club, p in coming[start:start + 5]:
                worth, picks = price(p)
                box, inner = tile()
                box.setCursor(Qt.PointingHandCursor)
                box.mousePressEvent = left_click(
                    lambda q=p: self._show_person(q))
                face = QLabel()
                pic = portrait(p, 96)
                if pic is not None:
                    face.setPixmap(pic)
                face.setAlignment(Qt.AlignCenter)
                inner.addWidget(face)
                for words, tone, px, weight in (
                        (p.full_name, "text_strong", 14, 700),
                        (getattr(club, "team_name", ""), "muted", 12, 400),
                        (f"{player_pos(p)}, {p.age}, {ovr} overall",
                         "text_soft", 13, 400),
                        (f"About {_fmt_money(worth)} a year", "gold", 13,
                         700),
                        (f"Costs you: {picks}", "text_soft", 12, 400)):
                    lab = text(words, tone, px, weight)
                    lab.setAlignment(Qt.AlignCenter)
                    inner.addWidget(lab)
                inner.addStretch(1)
                row.addWidget(box, 1)
            lay.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(10)
        if ours:
            box, inner = tile("Yours they could come for",
                              "Sign them before July and nobody can.")
            grid = QGridLayout()
            grid.setHorizontalSpacing(24)
            for i, p in enumerate(ours[:8]):
                grid.addWidget(man_row(
                    p, f"{player_pos(p)}, {shown_ovr(p, mine)} overall, "
                    f"worth about {_fmt_money(price(p)[0])}", "text_soft",
                    self._show_person), i // 2, i % 2)
            inner.addLayout(grid)
            inner.addStretch(1)
            row.addWidget(box, 3)
        box, inner = tile("What a player costs you",
                          "The more you pay him a year, the more picks his "
                          "club gets. They must be your own picks.")
        grid = QGridLayout()
        for i, (pay, picks) in enumerate(_compensation_tiers(cap)):
            grid.addWidget(text(pay.replace(" AAV", "").replace(
                " – ", " to "), "text_soft", 13), i, 0)
            grid.addWidget(text(picks, "text_strong", 13, 600), i, 1)
        inner.addLayout(grid)
        inner.addStretch(1)
        row.addWidget(box, 2)
        lay.addLayout(row)
        lay.addStretch(1)

    # -- data ----------------------------------------------------------

    def refresh(self):
        try:
            from .base import clear_layout, empty_state_panels
            clear_layout(self._left_panels_lay)
            self._left_panels_lay.addWidget(empty_state_panels(
                self.game, "", context="offer_sheets"), 1)
        except Exception:
            pass
        try:
            self._load_targets()
        except Exception:
            pass

    def _load_targets(self):
        game = self.game
        targets = _targets(game)
        win_ok, win_msg = _window_check(game)
        user = _user_team(game)
        space = _cap_space(game, user)
        self._target_list.clear()
        self._items = []
        for (p, team, market) in targets:
            tname = safe_call(lambda: getattr(team, "team_name", "?"), "?", context='offer_sheets/_load_targets')
            text = (f"{_player_name(p)} — {_pos_str(p)}, age "
                    f"{safe_call(lambda: int(getattr(p, 'age', 0) or 0), 0, context='offer_sheets/_load_targets')}, "
                    f"{tname}, {_tier_label(_player_ovr(p), p)}\n"
                    f"Est. value {_fmt_money(market)}/yr")
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, _pid(p))
            from .base import add_people_item
            add_people_item(self._target_list, item, p, team_name=tname,
                            badge=f"est {_fmt_money(market)}/yr",
                            team=_user_team(self.game))
            self._items.append((p, team, market))
        if not targets:
            _tiers = ""
            try:
                _tiers = "\n".join(
                    f"    {rng}  →  {comp}"
                    for rng, comp in _compensation_tiers(_cap_total(user)))
            except Exception:
                _tiers = ""
            empty = QListWidgetItem(
                "No unsigned RFA targets right now. Targets appear "
                "when a rival club's RFA is unsigned in the "
                "July 1 – December 1 window (arbitration filers "
                "can't be sheeted).\n\n"
                "Compensation if you sheet one (AAV → picks owed, "
                "your own picks only):\n" + _tiers)
            empty.setFlags(empty.flags() & ~Qt.ItemIsSelectable
                           & ~Qt.ItemIsEnabled)
            self._target_list.addItem(empty)
        n = len(targets)
        for w in (self._workshop, self._status_lbl, self._timeline_host):
            w.setVisible(bool(targets))
        self._waiting.setVisible(not targets)
        if not targets:
            safe_call(lambda: self._render_waiting(win_ok, space),
                      context="offer_sheets/waiting")
        # Empty list capped to its message; expiring-RFA/needs
        # panels below take the space (was a ~300px void).
        self._target_list.setMaximumHeight(185 if not targets
                                           else 16777215)
        self._left_group_lay.setStretchFactor(self._target_list,
                                              0 if not targets else 1)
        self._left_group_lay.setStretchFactor(
            self._left_panels_host, 1)
        self._count_lbl.setText(
            f"{n} target{'s' if n != 1 else ''}")
        win_txt = ("window OPEN (Jul 1 – Dec 1)" if win_ok
                   else f"window CLOSED — {win_msg or 'unknown reason'}")
        self._status_lbl.setText(
            f"{win_txt}  •  {n} unsigned RFA{'s' if n != 1 else ''} on "
            f"the market  •  Your cap space: {_fmt_money(space)}")
        if self._selected is not None:
            sel_pid = _pid(self._selected[0])
            still = [t for t in targets if _pid(t[0]) == sel_pid]
            self._selected = still[0] if still else None
        if self._selected is None:
            self._detail_lbl.setText(
                "Select a player on the left." if targets else
                "No unsigned RFA targets — see the guide below.")
            self._comp_lbl.setText(
                "Select a target to preview compensation.")
            self._checks_lbl.setText("")
            self._set_terms_enabled(False)
        self._refresh_guide(n, win_ok, win_msg, space)

    # -- selection ------------------------------------------------------

    def _on_select(self, row):
        if row < 0 or row >= len(getattr(self, "_items", [])):
            self._selected = None
            self._set_terms_enabled(False)
            self._refresh_detail_card()
            return
        self._selected = self._items[row]
        self._set_terms_enabled(True)
        self._refresh_detail_card()
        player, team, market = self._selected
        self._result_lbl.setText("")
        tname = safe_call(lambda: getattr(team, "team_name", "?"), "?", context='offer_sheets/_on_select')
        self._detail_lbl.setText(
            f"{_player_name(player)} — {_pos_str(player)}, age "
            f"{safe_call(lambda: int(getattr(player, 'age', 0) or 0), 0, context='offer_sheets/_on_select')}, "
            f"{_tier_label(_player_ovr(player), player)}\n"
            f"Rights held by: {tname}\n"
            f"Worth about {_fmt_money(market)}/yr")
        self._fit_slider()
        # Start the AAV at his market read (desktop behavior).
        aav = max(self._AAV_MIN, min(self._AAV_MAX, market / 1_000_000))
        self._aav_slider.setValue(int(round(aav * 10)))
        self._schedule_preview()

    def _fit_slider(self):
        """No contract may pay more than a fifth of the cap."""
        cap = _cap_total(_user_team(self.game))
        if cap > 0:
            self._AAV_MAX = int(cap * 0.20 / 100_000) / 10.0
            self._aav_slider.setRange(int(self._AAV_MIN * 10),
                                      int(self._AAV_MAX * 10))

    # -- terms -----------------------------------------------------------

    def _current_terms(self):
        aav = self._aav_slider.value() / 10.0
        years = self._yrs_slider.value()
        self._aav_val.setText(f"${aav:.1f}M")
        self._yrs_val.setText(f"{years} yr{'s' if years != 1 else ''}")
        return int(round(aav * 1_000_000)), years

    def _on_terms_changed(self, _v):
        self._current_terms()
        self._schedule_preview()

    def _schedule_preview(self):
        self._preview_timer.stop()
        self._preview_timer.start(250)  # 250ms debounce

    def _refresh_preview(self):
        if self._selected is None:
            return
        player, _team, _market = self._selected
        aav, years = self._current_terms()
        self._present_btn.setEnabled(False)
        pv = _preview(self.game, player, aav, years)
        if not pv.get("ok"):
            self._comp_lbl.setText(pv.get("error")
                                   or "Preview unavailable.")
            self._checks_lbl.setText("")
            clear_layout(self._checks_lay)
            self._interest_lbl.setText("")
            return
        comp = pv.get("compensation") or {}
        lines = [f"{'Have' if l['ok'] else 'Missing'} {l['text']}"
                 for l in comp.get("lines") or []]
        if not lines:
            lines = ["No picks change hands."]
        self._comp_lbl.setText(
            (comp.get("label") or "") + "\n" + "\n".join(lines))
        checks = [c["text"]
                  for c in pv.get("checks") or []]
        self._checks_lbl.setText("\n".join(checks))
        try:
            clear_layout(self._checks_lay)
            for c in pv.get("checks") or []:
                row = QHBoxLayout(); row.setSpacing(6)
                row.addWidget(severity_pill(
                    "Fine" if c["ok"] else "Not yet",
                    "good" if c["ok"] else "bad"))
                lab = QLabel(c["text"]); lab.setWordWrap(True)
                row.addWidget(lab, 1)
                self._checks_lay.addLayout(row)
        except Exception:
            pass
        interest = pv.get("interest") or ""
        self._interest_lbl.setText(interest)
        self._present_btn.setEnabled(bool(pv.get("valid")))
        self._present_btn.setToolTip(
            "Present this offer sheet" if pv.get("valid") else
            "Fix the failed checks above before presenting")

    # -- present ----------------------------------------------------------

    def _on_present(self):
        if self._selected is None:
            return
        player, _team, _market = self._selected
        aav, years = self._current_terms()
        name = _player_name(player)
        ret = modal.question(
            self, "Present offer sheet",
            f"Present an offer sheet to {name} "
            f"({_fmt_money(aav)}/yr × {years}y)?")
        if ret != QMessageBox.Yes:
            return
        self._present_btn.setEnabled(False)
        self._result_lbl.setText("Presenting…")
        ok, summary = _present(self.game, player, aav, years)
        if ok:
            self._result_lbl.setText(summary)
            self._selected = None
            self._detail_lbl.setText("Select a player on the left.")
            self.refresh()
        else:
            self._result_lbl.setText(summary)
            self._refresh_preview()
