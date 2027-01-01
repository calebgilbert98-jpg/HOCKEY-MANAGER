"""Contract negotiation screen: dedicated negotiation UI.

Ports main.py open_contract_negotiation_window (ContractNegotiationView)
+ web_ui/screens/contracts.py negotiation endpoints. Separate from the
contracts list screen -- this is the one-on-one negotiation table.

Features:
  - Years slider (1-7)
  - AAV stepper with cap-fit gating
  - No-trade/no-movement clause picker
  - Signing + performance bonus inputs
  - Counter / Accept / Walk away flow
  - ELC mode for unsigned prospects

Game methods used (all real):
  - game._validate_contract_terms(player, aav, years, extension=...)
  - player.negotiate_contract(...) / agent counter logic
"""
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDoubleSpinBox, QFormLayout, QFrame,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QSlider, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt

from .base import BaseScreen
from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


#: Contract-term widget limits. These are LAST-RESORT fallbacks only (used
#: if the engine module can't be imported). They are deliberately
#: permissive so the UI can never be stricter than the engine's own
#: validation. Widget ranges are sourced from the engine at runtime --
#: see _engine_term_bounds() / _engine_salary_bounds() and
#: _apply_engine_limits().
_FALLBACK_MIN_YEARS = 1
_FALLBACK_MAX_YEARS = 7
_FALLBACK_MIN_AAV_M = 0.75
_FALLBACK_MAX_AAV_M = 20.8  # 20% of the 2026-27 $104M cap


def _expiring(player):
    """In the last year of his deal, or already past it."""
    years = getattr(getattr(player, "contract", None), "years_remaining",
                    None)
    return years is not None and int(years) <= 1


def _resolve_game(game):
    """The real game manager behind the screen's game reference."""
    return getattr(game, "game_manager", None) or game


def _engine_elc_bonus_bounds(base_salary):
    """(max_signing_bonus, max_perf_bonus) in dollars for an ELC with the
    given base salary. Engine: salary_cap_system.ELC_SIGNING_BONUS_PCT
    (10% of base -- the real CBA's signing-bonus limit) and
    ELC_PERF_BONUS_MAX ($1M/yr Schedule-A style), enforced by the
    engine's handle_elc_offer."""
    try:
        import salary_cap_system as _scs
        max_sb = int(round(base_salary * _scs.ELC_SIGNING_BONUS_PCT))
        max_pb = int(_scs.ELC_PERF_BONUS_MAX)
        return max(0, max_sb), max(0, max_pb)
    except Exception:
        return 5_000_000, 2_000_000


def _engine_term_bounds(is_extension):
    """(min_years, max_years) from salary_cap_system.max_contract_term.

    New-CBA rule: 7 years to re-sign, 6 externally. Never mirrored here --
    the engine is the single source of truth.
    """
    try:
        from salary_cap_system import max_contract_term
        return 1, int(max_contract_term(bool(is_extension)))
    except Exception:
        return (_FALLBACK_MIN_YEARS,
                _FALLBACK_MAX_YEARS if is_extension else 6)


def _engine_salary_bounds(game, is_elc=False):
    """(min_salary, max_salary) in dollars, sourced from the engine.

    Standard contracts: the same bounds as the engine's
    _validate_contract_terms -- season-aware league minimum
    (salary_cap_system.league_minimum_salary) and 20%-of-live-cap
    (get_live_cap() * 0.20, i.e. salary_cap_system.current_cap when a
    league cap system is attached).

    ELCs: salary_cap_system.elc_band -- floor is the league minimum,
    ceiling is the 9.3(a) max annual compensation for the signing
    season (the same ceiling the engine's handle_elc_offer enforces).
    """
    gm = _resolve_game(game)
    cap = None
    try:
        cap = int(gm.get_live_cap())
    except Exception:
        pass
    if not cap:
        try:
            from salary_cap_system import DEFAULT_CAP
            cap = int(DEFAULT_CAP)
        except Exception:
            cap = 104_000_000
    try:
        from salary_cap_system import league_minimum_salary
        sy = getattr(getattr(gm, "league", None), "season_year", None)
        min_sal = int(league_minimum_salary(sy))
    except Exception:
        min_sal = 775_000
    if is_elc:
        try:
            from salary_cap_system import elc_max_annual_comp
            sy = getattr(getattr(gm, "league", None), "season_year", None)
            ceil = int(elc_max_annual_comp(sy))
        except Exception:
            ceil = int(0.20 * cap)
        return min_sal, max(ceil, min_sal)
    return min_sal, int(0.20 * cap)


#: Shared contract-offer outcome wording. Use for both inline labels and
#: dialogs; reserve "Signed" for confirmed acceptance only.
OFFER_OUTCOME_TEXT = {
    "accepted": "Signed \u2014 the contract is filed.",
    "countered": "The player countered. Review the proposed terms.",
    "awaiting_agent": "Offer submitted; awaiting the agent's response.",
    "consideration": "Offer is under consideration; no contract is signed.",
    "rejected": "Offer rejected. No contract was signed.",
}


def offer_outcome_text(status):
    """Player-facing text for a contract-offer outcome status."""
    return OFFER_OUTCOME_TEXT.get(
        status, "Offer status unavailable.")


class ContractNegotiationScreen(BaseScreen):
    title = "Negotiation"

    def __init__(self, game, main_window, parent=None):
        self._player = None
        self._is_extension = False
        self._is_elc = False
        self._agent_ask = None  # agent's current demand
        super().__init__(game, main_window, parent)

    def set_negotiation(self, player, is_extension=False, is_elc=False):
        """Open negotiation for a player. Called by contracts screen."""
        self._player = player
        self._is_extension = is_extension
        self._is_elc = is_elc
        self._agent_ask = None
        self.refresh()

    def _build_body(self):
        # Two columns: player picker (left, always usable -- this
        # screen used to open on "No player selected" with dead
        # controls and no way to pick anyone) + negotiation table.
        cols = QHBoxLayout(); cols.setSpacing(10)
        self._layout.addLayout(cols, 1)
        picker = QFrame(); picker.setObjectName("panel")
        play = QVBoxLayout(picker)
        play.setContentsMargins(12, 8, 12, 10); play.setSpacing(6)
        ph = QLabel("PICK A PLAYER TO NEGOTIATE")
        ph.setObjectName("panel-title"); play.addWidget(ph)
        self._picker_search = QLineEdit()
        self._picker_search.setPlaceholderText("Search players…")
        self._picker_search.textChanged.connect(
            lambda _t: self._render_picker())
        play.addWidget(self._picker_search)
        chips = QHBoxLayout(); chips.setSpacing(4)
        self._picker_cat = "expiring"
        self._picker_group = QButtonGroup(self)
        self._picker_group.setExclusive(True)
        for cat, label in (("expiring", "Expiring"), ("roster", "Roster"),
                           ("prospects", "Prospects (ELC)"),
                           ("free_agents", "Free Agents")):
            b = QPushButton(label); b.setCheckable(True)
            b.setChecked(cat == "expiring")
            b.clicked.connect(
                lambda _=False, c=cat: self._set_picker_cat(c))
            self._picker_group.addButton(b)
            chips.addWidget(b)
        chips.addStretch()
        play.addLayout(chips)
        self._picker_count = QLabel("")
        style_text(self._picker_count, "muted2", 12)
        play.addWidget(self._picker_count)
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        self._picker_list = QVBoxLayout(inner)
        self._picker_list.setContentsMargins(2, 2, 2, 2)
        self._picker_list.setSpacing(4)
        self._picker_list.setAlignment(Qt.AlignTop)
        scroll.setWidget(inner)
        play.addWidget(scroll, 1)
        picker.setMinimumWidth(400)
        cols.addWidget(picker, 2)

        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(0, 0, 0, 0); rlay.setSpacing(8)
        cols.addWidget(right, 3)
        self._rlay = rlay

        # Player header
        self._player_label = QLabel("No player selected — pick one left")
        style_text(self._player_label, "text_strong", 20, 800)
        rlay.addWidget(self._player_label)

        self._mode_label = QLabel(
            "Expiring deals and roster players negotiate extensions; "
            "prospects sign entry-level deals; free agents sign new "
            "contracts.")
        self._mode_label.setWordWrap(True)
        style_text(self._mode_label, "muted2", 13)
        rlay.addWidget(self._mode_label)

        # Agent demand display
        self._demand_box = QGroupBox("Agent's Demand")
        demand_layout = QVBoxLayout(self._demand_box)
        self._demand_label = QLabel("—")
        style_text(self._demand_label, "warn", 16, 700)
        demand_layout.addWidget(self._demand_label)
        rlay.addWidget(self._demand_box)

        # Offer form
        form_box = QGroupBox("Your Offer")
        form = QFormLayout(form_box)
        self._offer_form = form  # for showing/hiding ELC-only rows

        # Years slider -- max term sourced from the engine
        # (salary_cap_system.max_contract_term: 7 to re-sign, 6 external)
        years_row = QHBoxLayout()
        self._years_slider = QSlider(Qt.Horizontal)
        min_y, max_y = _engine_term_bounds(self._is_extension)
        self._years_slider.setRange(min_y, max_y)
        self._years_slider.setValue(min(4, max_y))
        self._years_slider.setTickPosition(QSlider.TicksBelow)
        self._years_slider.setTickInterval(1)
        self._years_slider.valueChanged.connect(self._update_preview)
        self._years_label = QLabel("4 years")
        self._years_label.setMinimumWidth(70)
        years_row.addWidget(self._years_slider, 1)
        years_row.addWidget(self._years_label)
        form.addRow("Term:", years_row)

        # AAV stepper -- bounds sourced from the engine:
        # season-aware league minimum, 20%-of-live-cap maximum
        # (same bounds as _validate_contract_terms)
        aav_row = QHBoxLayout()
        self._aav_spin = QDoubleSpinBox()
        min_sal, max_sal = _engine_salary_bounds(self.game, self._is_elc)
        min_m, max_m = min_sal / 1_000_000, max_sal / 1_000_000
        self._aav_spin.setRange(min_m, max_m)
        self._aav_spin.setSingleStep(0.1)
        self._aav_spin.setValue(max(min_m, min(max_m, 3.0)))
        self._aav_spin.setPrefix("$")
        self._aav_spin.setSuffix("M")
        self._aav_spin.setDecimals(2)
        self._aav_spin.valueChanged.connect(self._update_preview)
        aav_row.addWidget(self._aav_spin)
        aav_row.addStretch()
        form.addRow("AAV:", aav_row)

        # Clause picker
        self._clause_combo = QComboBox()
        # The engine's own kinds, as it spells them.
        import trade_engine
        for kind in trade_engine.CLAUSE_KINDS:
            self._clause_combo.addItem(
                "None" if kind == "none"
                else str(trade_engine.clause_offer_label(kind, 10)), kind)
        form.addRow("Clause:", self._clause_combo)

        # Signing bonus -- engine: capped at 10% of base salary
        # (ELC_SIGNING_BONUS_PCT). Max is re-derived from the AAV spin
        # in _update_preview so it always matches the engine rule.
        self._sb_spin = QDoubleSpinBox()
        self._sb_spin.setRange(0, 5.0)
        self._sb_spin.setSingleStep(0.1)
        self._sb_spin.setPrefix("$")
        self._sb_spin.setSuffix("M")
        form.addRow("Signing bonus:", self._sb_spin)

        # Performance bonus -- engine: ELC_PERF_BONUS_MAX ($1M/yr,
        # Schedule-A style). Not a local mirror.
        self._pb_spin = QDoubleSpinBox()
        _, max_pb = _engine_elc_bonus_bounds(0)
        self._pb_spin.setRange(0, max_pb / 1_000_000)
        self._pb_spin.setSingleStep(0.1)
        self._pb_spin.setPrefix("$")
        self._pb_spin.setSuffix("M")
        form.addRow("Performance bonus:", self._pb_spin)

        rlay.addWidget(form_box)

        # Cap fit preview
        self._preview_label = QLabel("")
        style_text(self._preview_label, "muted2", 13)
        self._preview_label.setWordWrap(True)
        rlay.addWidget(self._preview_label)

        # Action buttons
        btn_row = QHBoxLayout()
        self._counter_btn = QPushButton("Make Offer / Counter")
        self._counter_btn.setObjectName("primary-btn")
        self._counter_btn.setCursor(Qt.PointingHandCursor)
        self._counter_btn.clicked.connect(self._on_counter)
        btn_row.addWidget(self._counter_btn)

        self._accept_btn = QPushButton("Accept Agent's Terms")
        self._accept_btn.setCursor(Qt.PointingHandCursor)
        self._accept_btn.clicked.connect(self._on_accept)
        btn_row.addWidget(self._accept_btn)

        walk_btn = QPushButton("Walk Away")
        style_text(walk_btn, "danger", None, None, extra=f"background: transparent; border: 1px solid {TOKENS['danger']}; border-radius: 6px; padding: 10px 20px;")
        walk_btn.setCursor(Qt.PointingHandCursor)
        walk_btn.clicked.connect(self._on_walk)
        btn_row.addWidget(walk_btn)

        btn_row.addStretch()
        rlay.addLayout(btn_row)
        # Club/cap context under the offer, rebuilt on refresh.
        self._context_host = QWidget()
        self._context_lay = QVBoxLayout(self._context_host)
        self._context_lay.setContentsMargins(0, 0, 0, 0)
        rlay.addWidget(self._context_host, 1)
        self._counter_btn.setEnabled(False)
        self._accept_btn.setEnabled(False)
        self._render_picker()
        self._render_context()



    def _dense_panel(self, title, rows, accent):
        from .base import make_panel, user_team
        return make_panel(title, rows, accent, team=user_team(self.game))

    def _set_picker_cat(self, cat):
        self._picker_cat = cat
        self._render_picker()

    def _picker_pool(self):
        gm = _resolve_game(self.game)
        team = getattr(gm, "user_team", None) or getattr(
            self.game, "user_team", None)
        roster = list(getattr(team, "roster", []) or []) if team else []
        if self._picker_cat == "expiring":
            exp = [p for p in roster
                   if _expiring(p)]
            rest = [p for p in roster if p not in exp]
            # Expiring first, then the rest of the roster (also
            # extensions) so the picker is a full list, not 5 rows
            # over a void.
            return exp + rest, True, False
        if self._picker_cat == "roster":
            return roster, True, False
        if self._picker_cat == "prospects":
            return (list(getattr(team, "prospects", []) or [])
                    if team else []), False, True
        fas = safe_call(lambda: list(getattr(gm, "free_agents", None)
                                     or []), [])
        if not fas:
            league = getattr(gm, "league", None)
            fas = list(getattr(league, "free_agents", []) or [])
        return fas, False, False

    def _ovr(self, p):
        """Sort key: what your scouts believe. Sorting by the true
        rating gave away hidden ratings through the list order."""
        from scouting_profiles import belief_overall_fail_closed
        gm = getattr(self.game, "game_manager", None) or self.game
        return belief_overall_fail_closed(
            p, team=getattr(gm, "user_team", None))

    def _render_picker(self):
        if not hasattr(self, "_picker_list"):
            return
        from .base import clear_layout, player_pos
        clear_layout(self._picker_list)
        pool, is_ext, is_elc = self._picker_pool()
        q = (self._picker_search.text() or "").strip().lower()
        if q:
            pool = [p for p in pool
                    if q in str(getattr(p, "full_name", "")).lower()]
        if self._picker_cat == "expiring" and not q:
            exp = [p for p in pool
                   if _expiring(p)]
            rest = [p for p in pool if p not in exp]
            pool = (sorted(exp, key=self._ovr, reverse=True)
                    + sorted(rest, key=self._ovr, reverse=True))
        else:
            pool = sorted(pool, key=self._ovr, reverse=True)
        self._picker_count.setText(
            f"{len(pool)} player{'s' if len(pool) != 1 else ''} · "
            + ("extension" if is_ext else
               "entry-level" if is_elc else "new contract"))
        if not pool:
            lab = QLabel("Nobody here matches. Try another category "
                         "or clear the search.")
            lab.setWordWrap(True); style_text(lab, "muted2", 13)
            self._picker_list.addWidget(lab)
            return
        for p in pool[:60]:
            from .base import draft_people_row, people_dict, user_team
            card = people_dict(p, team=user_team(self.game))
            card["contract_short"] = ""    # the deal is spelled out beside
            row = draft_people_row(card, selected=self._player is p)
            h = row.layout()
            c = getattr(p, "contract", None)
            yrs = int(getattr(c, "years_remaining", 0) or 0) if c else 0
            hit = float(getattr(c, "cap_hit",
                                getattr(c, "salary", 0)) or 0) if c else 0
            deal = (f"${hit / 1e6:.2f}M · {yrs}y" if hit
                    else "unsigned" if is_elc else "free agent")
            info = QLabel(deal)
            style_text(info, "muted", 12, 700)
            h.addWidget(info)
            row.can_go("row", info, 9)
            row.setToolTip(deal)
            btn = QPushButton(
                "Negotiating" if self._player is p else "Negotiate")
            btn.setEnabled(self._player is not p)
            if self._player is not p:
                btn.setObjectName("primary-btn")
            btn.clicked.connect(
                lambda _=False, _p=p, _e=is_ext, _l=is_elc:
                self.set_negotiation(_p, is_extension=_e, is_elc=_l))
            h.addWidget(btn)
            self._picker_list.addWidget(row)
        self._picker_list.addStretch()

    def _render_context(self):
        if not hasattr(self, "_context_lay"):
            return
        from .base import clear_layout, context_panels, make_panel, \
            team_accent
        clear_layout(self._context_lay)
        accent = team_accent(self.game)
        ctx = context_panels(self.game, context="journal")
        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout(); grid.setSpacing(8)
        from .base import top_player_rows
        extra = [top_player_rows(self.game, 7),
                 top_player_rows(self.game, 8, pool="ahl_roster")]
        for i, (title, rows) in enumerate(ctx):
            merged = (list(rows) + list(extra[i]))[:12] \
                if i < len(extra) else list(rows)
            grid.addWidget(self._dense_panel(title, merged, accent), 0, i)
        gm = _resolve_game(self.game)
        team = getattr(gm, "user_team", None)
        cap_rows = []
        try:
            from salary_cap_system import cap_breakdown
            bd = cap_breakdown(team) if team else {}
            for k, label in (("cap", "Cap"), ("total", "Charge"),
                             ("space", "Space")):
                if bd.get(k) is not None:
                    cap_rows.append((label,
                                     f"${float(bd[k]) / 1e6:.2f}M"))
        except Exception:
            pass
        roster = list(getattr(team, "roster", []) or []) if team else []
        exp = sum(1 for p in roster
                  if _expiring(p))
        cap_rows += [("Roster", f"{len(roster)} players"),
                     ("Expiring ≤1 yr", str(exp)),
                     ("Prospects unsigned",
                      str(len(getattr(team, "prospects", []) or [])))]
        top_hits = sorted(
            roster,
            key=lambda p: float(getattr(
                getattr(p, "contract", None), "salary", 0) or 0),
            reverse=True)[:6]
        cap_rows += [(f"Top hit: {getattr(p, 'full_name', '?')}",
                      f"${float(getattr(getattr(p, 'contract', None), 'salary', 0) or 0) / 1e6:.2f}M")
                     for p in top_hits]
        # Under the two lists: three side by side ran off the screen.
        grid.addWidget(self._dense_panel(
            "Cap picture", cap_rows[:12], accent), 1, 0, 1, max(1, len(ctx)))
        for i in range(len(ctx)):
            grid.setColumnStretch(i, 1)
        self._context_lay.addLayout(grid)

    def _apply_engine_limits(self):
        """Re-derive every offer widget's range from the engine's contract
        rules for the current negotiation mode (extension vs external,
        ELC vs standard). Called on refresh so the UI can never be
        stricter than the engine's own validation."""
        min_y, max_y = _engine_term_bounds(self._is_extension)
        if self._is_elc and self._player is not None:
            # An entry-level term is fixed by his age at signing.
            from .contracts import _elc_band_info
            band = _elc_band_info(self.game, self._player)
            if band.get("years"):
                min_y = max_y = band["years"]
        self._years_slider.setRange(min_y, max_y)
        self._years_slider.setEnabled(min_y < max_y)
        min_sal, max_sal = _engine_salary_bounds(self.game, self._is_elc)
        min_m, max_m = min_sal / 1_000_000, max_sal / 1_000_000
        if min_m > max_m:
            min_m = max_m
        self._aav_spin.setRange(min_m, max_m)
        cur = self._aav_spin.value()
        self._aav_spin.setValue(max(min_m, min(max_m, cur)))
        self._update_preview()

    def _update_preview(self):
        years = self._years_slider.value()
        self._years_label.setText(f"{years} year{'s' if years != 1 else ''}")
        aav = self._aav_spin.value()
        total = aav * years
        if self._is_elc:
            # Engine caps ELC signing bonus at 10% of base salary and
            # performance bonuses at $1M/yr -- track the base spin so the
            # bonus spinners always reflect the engine rule.
            max_sb, max_pb = _engine_elc_bonus_bounds(int(aav * 1_000_000))
            self._sb_spin.setMaximum(max_sb / 1_000_000)
            self._pb_spin.setMaximum(max_pb / 1_000_000)
        if self._player is None:
            self._preview_label.setText(
                "Pick a player to price an offer against the cap.")
            return
        from .contracts import _cap_state, _contract_salary
        cap = _cap_state(
            self.game, offer_salary=int(round(aav * 1_000_000)),
            extension=self._is_extension,
            current_hit=_contract_salary(self._player)
            if self._is_extension else 0)
        # An entry-level deal has its own limits and the engine checks them.
        fits = cap["fits"] or self._is_elc
        color = TOKENS["good"] if fits else TOKENS["danger"]
        self._preview_label.setText(
            f"Total: ${total:.2f}M over {years} year"
            f"{'s' if years != 1 else ''}. "
            f"Cap space after: ${cap['space_after'] / 1e6:.2f}M. "
            f"<span style='color:{color}'>"
            f"{'Fits under cap' if fits else 'OVER CAP'}</span>")
        self._counter_btn.setEnabled(bool(fits))

    def _get_offer(self):
        return {
            "years": self._years_slider.value(),
            "aav": int(round(self._aav_spin.value() * 1_000_000)),
            "clause": self._clause_combo.currentData() or "none",
            "signing_bonus": int(round(self._sb_spin.value() * 1_000_000)),
            "performance_bonus": int(round(
                self._pb_spin.value() * 1_000_000)),
        }

    def _on_counter(self):
        """Send our terms. The Contracts screen owns the rules: staging,
        multiplayer routing and reading the agent's answer live there."""
        p = self._player
        if p is None:
            return
        from . import contracts as _c
        offer = self._get_offer()
        if self._is_elc:
            self._show_elc_answer(_c.submit_elc(
                self.game, p, offer["aav"], offer["signing_bonus"],
                offer["performance_bonus"]))
            return
        gm = _resolve_game(self.game)
        ok, reason = safe_call(
            lambda: gm._validate_contract_terms(
                p, offer["aav"], offer["years"],
                extension=self._is_extension),
            (False, "Could not check these terms."),
            context="contract_negotiation/validate")
        if ok and self._is_extension:
            ok, reason = _c._extension_window(self.game, p)
        if not ok:
            modal.warning(self, "Invalid Terms",
                          str(reason or "Invalid terms."))
            return
        extras = {"clause": offer["clause"], "clause_list_size": 10}
        kind = "extend" if self._is_extension else "sign"
        state = _c._negotiations(self.game).get(_c._pid(p)) or {}
        if state.get("status") == "countered":
            ok, reason = _c.negotiate_counter(
                self.game, _c._pid(p), offer["years"], offer["aav"], extras)
            if not ok:
                modal.warning(self, "Offer", str(reason))
                return
        else:
            _c.submit_offer(self.game, p, kind, offer["years"],
                            offer["aav"], extras)
        self._show_answer()

    def _show_answer(self):
        """What the agent said, from the shared negotiation record."""
        from . import contracts as _c
        state = _c._negotiations(self.game).get(_c._pid(self._player)) or {}
        status = state.get("status")
        if status == "accepted":
            modal.information(self, "Deal!", offer_outcome_text("accepted"))
            self.navigate_to("contracts")
        elif status == "countered":
            self._show_counter(state.get("counter_terms") or {})
        elif status == "awaiting_agent":
            modal.information(
                self, "Offer sent",
                state.get("note") or offer_outcome_text("awaiting_agent"))
        else:
            modal.information(
                self, "Offer Not Accepted",
                (state.get("note") or offer_outcome_text("rejected"))
                + " You can make another offer.")

    def _show_elc_answer(self, res):
        verdict = str((res or {}).get("verdict") or "").lower()
        note = str((res or {}).get("note") or "")
        if verdict == "accepted":
            modal.information(self, "Deal!", offer_outcome_text("accepted"))
            self.navigate_to("contracts")
        elif verdict == "counter":
            self._show_counter((res or {}).get("counter") or {})
        elif verdict == "sent":
            modal.information(self, "Offer sent", note)
        else:
            modal.information(self, "Offer Not Accepted",
                              note or offer_outcome_text("rejected"))

    def _set_bonus_rows_visible(self, visible):
        """Signing/performance bonuses only exist on ELCs (the engine's
        handle_elc_offer takes them as params; handle_contract_offer has
        no bonus support). Hide the rows in non-ELC mode so the UI never
        presents terms as applied when the engine would ignore them."""
        try:
            form = self._offer_form
            for spin in (self._sb_spin, self._pb_spin):
                spin.setVisible(visible)
                lbl = form.labelForField(spin)
                if lbl is not None:
                    lbl.setVisible(visible)
        except Exception:
            pass

    def _set_clause_row_visible(self, visible):
        """Trade-protection clauses only exist on standard contracts
        (the engine's handle_elc_offer has no clause parameter).
        Hide the clause picker in ELC mode so the UI never presents
        a term the engine would silently ignore."""
        try:
            form = self._offer_form
            self._clause_combo.setVisible(visible)
            lbl = form.labelForField(self._clause_combo)
            if lbl is not None:
                lbl.setVisible(visible)
        except Exception:
            pass

    def _show_counter(self, counter):
        """The agent's number, put into our form for a one-click yes."""
        aav = int(counter.get("salary") or counter.get("aav") or 0)
        years = int(counter.get("years") or self._years_slider.value())
        self._agent_ask = counter
        self._accept_btn.setEnabled(True)
        self._demand_label.setText(f"${aav / 1e6:.2f}M × {years} years")
        self._aav_spin.setValue(aav / 1_000_000)     # clamps to its range
        self._years_slider.setValue(years)
        self._sb_spin.setValue((counter.get("signing_bonus") or 0) / 1e6)
        self._pb_spin.setValue((counter.get("performance_bonus") or 0) / 1e6)
        modal.information(
            self, "Counter-Offer",
            offer_outcome_text("countered")
            + f"\n${aav / 1e6:.2f}M × {years} years.\n"
            "Your offer form has been updated. Adjust it or accept.")

    def _on_accept(self):
        if self._player is None or not self._agent_ask:
            modal.information(
                self, "Accept",
                "No agent offer to accept yet. Make an offer first.")
            return
        from . import contracts as _c
        ask = self._agent_ask
        if self._is_elc:
            self._show_elc_answer(_c.submit_elc(
                self.game, self._player,
                ask.get("salary") or ask.get("aav") or 0,
                ask.get("signing_bonus") or 0,
                ask.get("performance_bonus") or 0))
            return
        ok, reason = _c.negotiate_accept(self.game, _c._pid(self._player))
        if not ok:
            modal.warning(self, "Accept", str(reason))
            return
        self._show_answer()

    def _on_walk(self):
        reply = modal.question(
            self, "Walk Away",
            "Walk away from this negotiation?",
            QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            if self._player is not None:
                from . import contracts as _c
                _c.negotiate_walk(self.game, _c._pid(self._player))
            self._agent_ask = None
            self.navigate_to("contracts")

    def refresh(self):
        self._render_picker()
        self._render_context()
        p = self._player
        if p is None:
            self._player_label.setText(
                "No player selected — pick one left")
            self._mode_label.setText(
                "Expiring deals and roster players negotiate "
                "extensions; prospects sign entry-level deals; free "
                "agents sign new contracts.")
            self._demand_label.setText("—")
            self._counter_btn.setEnabled(False)
            self._accept_btn.setEnabled(False)
            self._set_bonus_rows_visible(False)
            self._set_clause_row_visible(True)
            self._update_preview()
            return
        self._counter_btn.setEnabled(True)
        name = getattr(p, "full_name", "?")
        self._player_label.setText(name)
        if self._is_elc:
            mode = "Entry-Level Contract"
        elif self._is_extension:
            mode = "Contract Extension"
        else:
            mode = "New Contract (Free Agent)"
        # Bonuses only exist on ELCs — hide the rows otherwise so the UI
        # never presents terms the engine would silently ignore.
        # Clauses only exist on standard contracts — hide in ELC mode.
        self._set_bonus_rows_visible(self._is_elc)
        self._set_clause_row_visible(not self._is_elc)
        try:
            pos = getattr(p, "position", "?")
            pos_s = getattr(pos, "value", str(pos))
            age = getattr(p, "age", "?")
            mode += f" — {pos_s}, age {age}"
        except Exception:
            pass
        self._mode_label.setText(mode)
        # Re-derive widget ranges from the engine for this mode
        # (extension vs external term, ELC vs standard salary bounds).
        self._apply_engine_limits()
        self._seed_ask()
        self._update_preview()

    def _seed_ask(self):
        """Open on the agent's number: his counter if talks are open, else
        what the Contracts screen estimates he will ask."""
        from . import contracts as _c
        p, state = self._player, {}
        if not self._is_elc:
            state = _c._negotiations(self.game).get(_c._pid(p)) or {}
        if state.get("status") == "countered" and state.get("counter_terms"):
            ask = self._agent_ask = dict(state["counter_terms"])
            aav, years = ask.get("aav") or 0, ask.get("years") or 1
            self._demand_label.setText(f"${aav / 1e6:.2f}M × {years} years")
        else:
            years = self._years_slider.value()
            if self._is_elc:
                ask = _c._elc_band_info(self.game, p).get("agent_ask") or {}
                aav = ask.get("salary") or 0
                self._sb_spin.setValue((ask.get("signing_bonus") or 0) / 1e6)
                self._pb_spin.setValue(
                    (ask.get("performance_bonus") or 0) / 1e6)
            else:
                aav = _c._extension_estimate(
                    p, _c._live_cap(self.game), _c._user_team(self.game),
                    years=years)["aav_estimate"]
            self._demand_label.setText(
                f"about ${aav / 1e6:.2f}M a year" if aav else "—")
        self._accept_btn.setEnabled(bool(self._agent_ask))
        if aav:
            self._aav_spin.setValue(aav / 1_000_000)
        self._years_slider.setValue(int(years))
