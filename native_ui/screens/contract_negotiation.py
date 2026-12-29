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
    QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget,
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
        picker.setMinimumWidth(430)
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
        self._clause_combo.addItems(
            ["None", "No-Trade Clause (NTC)", "No-Movement Clause (NMC)"])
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
        frame = QFrame(); frame.setObjectName("panel")
        frame.setStyleSheet(
            f"QFrame#panel {{ border-top: 3px solid {accent}; }}")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 8, 12, 10); lay.setSpacing(2)
        head = QLabel(str(title).upper()); head.setObjectName("panel-title")
        lay.addWidget(head)
        for row in rows or [("—", "")]:
            left, right = (list(row) + [""])[:2] if isinstance(
                row, (tuple, list)) else (row, "")
            h = QHBoxLayout(); h.setSpacing(8)
            ll = QLabel(str(left)); style_text(ll, "text_soft", 13)
            ll.setWordWrap(True); ll.setMinimumHeight(38)
            h.addWidget(ll, 1)
            if str(right) != "":
                rl = QLabel(str(right))
                style_text(rl, "text_strong", 13, 700)
                rl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
                h.addWidget(rl)
            lay.addLayout(h)
        lay.addStretch()
        return frame

    # -- player picker ---------------------------------------------------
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
                   if int(getattr(getattr(p, "contract", None),
                                  "years_remaining", 99) or 99) <= 1]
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

    @staticmethod
    def _ovr(p):
        try:
            v = float(p.overall_rating())
            return int(round(v * 100)) if 0 < v <= 1.5 else int(round(v))
        except Exception:
            try:
                v = float(getattr(p, "overall", 0) or 0)
                return int(round(v * 100)) if 0 < v <= 1.5 else int(round(v))
            except Exception:
                return 0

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
                   if int(getattr(getattr(p, "contract", None),
                                  "years_remaining", 99) or 99) <= 1]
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
            row = QFrame(); row.setObjectName("tile")
            row.setMinimumHeight(54)
            if self._player is p:
                row.setStyleSheet(
                    f"QFrame#tile {{ border-left: 4px solid "
                    f"{TOKENS['accent']}; }}")
            h = QHBoxLayout(row)
            h.setContentsMargins(10, 5, 8, 5); h.setSpacing(8)
            c = getattr(p, "contract", None)
            yrs = int(getattr(c, "years_remaining", 0) or 0) if c else 0
            hit = float(getattr(c, "cap_hit",
                                getattr(c, "salary", 0)) or 0) if c else 0
            deal = (f"${hit / 1e6:.2f}M · {yrs} yr left" if hit
                    else "unsigned" if is_elc else "free agent")
            info = QLabel(
                f"<b>{getattr(p, 'full_name', '?')}</b>  "
                f"{player_pos(p)} · age {getattr(p, 'age', '?')} · "
                f"{self._ovr(p)} OVR<br>"
                f"<span style='color:{TOKENS['muted2']}'>{deal}</span>")
            info.setWordWrap(True); info.setMinimumHeight(36)
            h.addWidget(info, 1)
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
        row = QHBoxLayout(); row.setSpacing(8)
        from .base import top_player_rows
        extra = [top_player_rows(self.game, 7),
                 top_player_rows(self.game, 8, pool="ahl_roster")]
        for i, (title, rows) in enumerate(ctx):
            merged = (list(rows) + list(extra[i]))[:12] \
                if i < len(extra) else list(rows)
            row.addWidget(self._dense_panel(title, merged, accent), 1)
        gm = _resolve_game(self.game)
        team = getattr(gm, "user_team", None)
        cap_rows = []
        try:
            from salary_cap_system import cap_breakdown
            bd = cap_breakdown(team) if team else {}
            for k in ("cap", "charge", "space"):
                if bd.get(k) is not None:
                    cap_rows.append((k.title(),
                                     f"${float(bd[k]) / 1e6:.2f}M"))
        except Exception:
            pass
        roster = list(getattr(team, "roster", []) or []) if team else []
        exp = sum(1 for p in roster
                  if int(getattr(getattr(p, "contract", None),
                                 "years_remaining", 99) or 99) <= 1)
        cap_rows += [("Roster", f"{len(roster)} players"),
                     ("Expiring ≤1 yr", str(exp)),
                     ("Prospects unsigned",
                      str(len(getattr(team, "prospects", []) or [])))]
        top_hits = sorted(
            roster,
            key=lambda p: float(getattr(
                getattr(p, "contract", None), "cap_hit", 0) or 0),
            reverse=True)[:6]
        cap_rows += [(f"Top hit: {getattr(p, 'full_name', '?')}",
                      f"${float(getattr(getattr(p, 'contract', None), 'cap_hit', 0) or 0) / 1e6:.2f}M")
                     for p in top_hits]
        row.addWidget(self._dense_panel(
            "Cap picture", cap_rows[:12], accent), 1)
        self._context_lay.addLayout(row)

    def _apply_engine_limits(self):
        """Re-derive every offer widget's range from the engine's contract
        rules for the current negotiation mode (extension vs external,
        ELC vs standard). Called on refresh so the UI can never be
        stricter than the engine's own validation."""
        min_y, max_y = _engine_term_bounds(self._is_extension)
        self._years_slider.setRange(min_y, max_y)
        self._years_slider.setValue(
            max(min_y, min(max_y, self._years_slider.value())))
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
        # Cap fit check
        try:
            from salary_cap_system import cap_breakdown
            team = safe_call(
                lambda: (getattr(self.game, "game_manager", None)
                         or self.game).user_team)
            if team is not None:
                bd = cap_breakdown(team)
                space = bd.get("space", 0) / 1e6
                fits = aav <= space
                color = TOKENS["good"] if fits else TOKENS["danger"]
                self._preview_label.setText(
                    f"Total: ${total:.2f}M over {years} years. "
                    f"Cap space: ${space:.2f}M. "
                    f"<span style='color:{color}'>"
                    f"{'Fits under cap' if fits else 'OVER CAP'}</span>")
                self._counter_btn.setEnabled(
                    bool(fits and self._player is not None))
                return
        except Exception:
            pass
        self._preview_label.setText(f"Total: ${total:.2f}M over {years} years.")

    def _get_offer(self):
        clause_map = {0: None, 1: "NTC", 2: "NMC"}
        return {
            "years": self._years_slider.value(),
            "aav": int(self._aav_spin.value() * 1_000_000),
            "clause": clause_map[self._clause_combo.currentIndex()],
            "signing_bonus": int(self._sb_spin.value() * 1_000_000),
            "performance_bonus": int(self._pb_spin.value() * 1_000_000),
        }

    def _on_counter(self):
        if not self._player:
            return
        offer = self._get_offer()
        try:
            game = getattr(self.game, "game_manager", None) or self.game
            if self._is_elc:
                # ELC path: the engine's handle_elc_offer takes salary and
                # both bonus types as params (band validation, prospect
                # handshake inside). No player-attribute staging needed.
                result = safe_call(
                    lambda: game.handle_elc_offer(
                        self._player, offer["aav"],
                        offer["signing_bonus"],
                        offer["performance_bonus"]))
                self._handle_agent_response(result, offer)
                return
            # Validate through the game's own gate
            ok, reason = safe_call(
                lambda: game._validate_contract_terms(
                    self._player, offer["aav"], offer["years"],
                    extension=self._is_extension),
                (True, ""))
            if not ok:
                modal.warning(
                    self, "Invalid Terms", str(reason or "Invalid terms."))
                return
            # The engine reads offer terms from person.salary and
            # person.contract_years — the caller MUST set these on the
            # player BEFORE calling. Passing dollars positionally would
            # land them in the extension/notify params (real signature:
            # handle_contract_offer(person, extension=False, notify="popup")).
            # It also reads person.offered_clause_kind /
            # person.offered_clause_list_size for trade protection, so the
            # clause picker is staged there too. Snapshot first: if the
            # deal isn't accepted, the offered terms must not leak into
            # the player's attributes.
            staged = ("salary", "contract_years", "offered_clause_kind",
                      "offered_clause_list_size")
            orig = {a: getattr(self._player, a, None) for a in staged}
            self._player.salary = offer["aav"]
            self._player.contract_years = offer["years"]
            self._player.offered_clause_kind = offer["clause"] or "none"
            self._player.offered_clause_list_size = 10
            # Submit the offer — the agent responds via the game's
            # negotiation logic (may accept, counter, or reject)
            result = safe_call(
                lambda: game.handle_contract_offer(
                    self._player, extension=self._is_extension,
                    notify="popup"))
            accepted = self._handle_agent_response(result, offer)
            if not accepted:
                for a in staged:
                    try:
                        setattr(self._player, a, orig[a])
                    except Exception:
                        pass
        except Exception as e:
            modal.warning(self, "Offer", f"Failed: {e}")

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

    def _offer_accepted(self, result):
        """True iff the engine actually signed the deal.

        Real engine shapes: True = signed (standard path),
        dict verdict "accept" = signed (standard path),
        dict verdict "accepted" = signed (ELC path via
        handle_elc_offer). False/None = refused or blocked (buyout ban,
        Dec-1 RFA ineligibility, already-signed player, failed
        validation), "consideration" = UFA bid period, still no deal.
        Everything else — counter, invalid, missing verdict,
        unrecognized — is not an acceptance.
        """
        if result is True:
            return True
        if isinstance(result, dict):
            return str(result.get("verdict", "")).lower() in ("accept",
                                                              "accepted")
        return False

    def _handle_agent_response(self, result, offer, signed_title="Deal!",
                               signed_text=None):
        """Process the agent's verdict on our offer.

        Returns True iff the deal was actually accepted (the only case
        where staged terms may stay on the player and we navigate away).
        signed_title/signed_text let the accept flow keep its "Signed!"
        wording while sharing the exact same verdict logic.
        """
        name = getattr(self._player, "full_name", "Player")
        if self._offer_accepted(result):
            modal.information(
                self, signed_title,
                signed_text if signed_text is not None
                else offer_outcome_text("accepted"))
            self.navigate_to("contracts")
            return True
        if result == "consideration":
            modal.information(
                self, "Under Consideration",
                offer_outcome_text("consideration"))
            return False
        if isinstance(result, dict):
            verdict = str(result.get("verdict", "")).lower()
            if verdict == "counter":
                counter = result.get("counter", {}) or {}
                self._show_counter(counter)
                return False
            note = result.get("note") or offer_outcome_text("rejected")
            modal.information(self, "Rejected", str(note))
            return False
        # Falsy or unrecognized: the engine refused or blocked the offer.
        modal.information(
            self, "Offer Not Accepted",
            offer_outcome_text("rejected") +
            " Your negotiation is still open.")
        return False

    def _show_counter(self, counter):
        """Display the agent's counter-offer."""
        try:
            aav = counter.get("aav", 0) / 1_000_000
            years = counter.get("years", 0)
            self._agent_ask = counter
            self._demand_label.setText(
                f"${aav:.2f}M × {years} years")
            # Pre-fill our form near their ask for one-click accept --
            # clamp to the engine-sourced widget bounds.
            min_y, max_y = _engine_term_bounds(self._is_extension)
            min_sal, max_sal = _engine_salary_bounds(self.game, self._is_elc)
            self._aav_spin.setValue(
                max(min_sal / 1_000_000,
                    min(max_sal / 1_000_000, aav)))
            self._years_slider.setValue(
                max(min_y, min(max_y, years)))
            modal.information(
                self, "Counter-Offer",
                offer_outcome_text("countered") +
                f"\n${aav:.2f}M × {years} years.\n"
                "Your offer form has been updated — adjust or accept.")
        except Exception:
            pass

    def _on_accept(self):
        if not self._player or not self._agent_ask:
            modal.information(
                self, "Accept",
                "No agent offer to accept yet. Make an offer first.")
            return
        try:
            game = getattr(self.game, "game_manager", None) or self.game
            if self._is_elc:
                # ELC accept: the agent's counter carries salary and both
                # bonus types; handle_elc_offer takes them as params.
                ask = self._agent_ask
                salary = ask.get("salary", ask.get("aav", 0))
                sb = ask.get("signing_bonus", 0)
                pb = ask.get("performance_bonus", 0)
                result = safe_call(
                    lambda: game.handle_elc_offer(
                        self._player, salary, sb, pb))
                self._handle_agent_response(
                    result, {"aav": salary, "years": 3,
                             "signing_bonus": sb,
                             "performance_bonus": pb},
                    signed_title="Signed!",
                    signed_text="Contract signed.")
                return
            aav = self._agent_ask.get("aav", 0)
            years = self._agent_ask.get("years", 0)
            # Validate the agent's terms through the same gate as our own
            # offers — a stale or illegal ask must not slip through.
            ok, reason = safe_call(
                lambda: game._validate_contract_terms(
                    self._player, aav, years,
                    extension=self._is_extension),
                (True, ""))
            if not ok:
                modal.warning(
                    self, "Invalid Terms", str(reason or "Invalid terms."))
                return
            # Same contract as _on_counter: the engine reads the terms from
            # person.salary / person.contract_years, so set them first —
            # plus the clause the agent asked for — but snapshot them so a
            # non-acceptance can't leak the ask into the player's
            # attributes.
            staged = ("salary", "contract_years", "offered_clause_kind",
                      "offered_clause_list_size")
            orig = {a: getattr(self._player, a, None) for a in staged}
            self._player.salary = aav
            self._player.contract_years = years
            ask_clause = self._agent_ask.get("clause")
            self._player.offered_clause_kind = ask_clause or "none"
            self._player.offered_clause_list_size = 10
            result = safe_call(
                lambda: game.handle_contract_offer(
                    self._player, extension=self._is_extension,
                    notify="popup"))
            accepted = self._handle_agent_response(
                result, {"aav": aav, "years": years},
                signed_title="Signed!", signed_text="Contract signed.")
            if not accepted:
                for a in staged:
                    try:
                        setattr(self._player, a, orig[a])
                    except Exception:
                        pass
        except Exception as e:
            modal.warning(self, "Accept", f"Failed: {e}")

    def _on_walk(self):
        reply = modal.question(
            self, "Walk Away",
            "Walk away from this negotiation?",
            QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            # Clear negotiation state
            try:
                game = getattr(self.game, "game_manager", None) or self.game
                negs = getattr(game, "_web_negotiations", None)
                if negs is not None and self._player is not None:
                    negs.pop(str(getattr(self._player, "id", "")), None)
            except Exception:
                pass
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
        self._accept_btn.setEnabled(True)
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
        # Seed the agent demand from the player's ask if available
        try:
            ask = getattr(p, "contract_ask", None) or getattr(p, "ask", None)
            if ask:
                aav = (ask.get("aav", 0) / 1_000_000) if isinstance(ask, dict) else 0
                years = ask.get("years", 0) if isinstance(ask, dict) else 0
                if aav and years:
                    self._demand_label.setText(f"${aav:.2f}M × {years} years")
                    min_y, max_y = _engine_term_bounds(self._is_extension)
                    min_sal, max_sal = _engine_salary_bounds(
                        self.game, self._is_elc)
                    self._aav_spin.setValue(
                        max(min_sal / 1_000_000,
                            min(max_sal / 1_000_000, aav)))
                    self._years_slider.setValue(
                        max(min_y, min(max_y, years)))
        except Exception:
            pass
        self._update_preview()
