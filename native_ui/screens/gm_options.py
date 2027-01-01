"""GM Options Hub: executive management tools.

Port of mainline GMOptionsView (main.py, CustomTkinter rebuild) to the
native PySide6/Qt UI. Calls the game object directly -- no Flask/HTTP.

Sections (unchanged from mainline):
- Player Management: Player Shortlist -> "shortlist" screen,
  Set Captains -> "captains" screen.
- Executive Actions: GM Dashboard -> "manager" (GM hub) screen,
  Team Analytics -> "team_analytics" (Team 2's screen when it lands;
  falls back to the "analytics" hub meanwhile), Season Goals ->
  "season_goals" screen.
- Quick Actions: Auto-Negotiate Extensions (negotiates extensions with
  every player/staff with 1 year left, sends one inbox digest), Check
  Inbox -> "inbox" screen.
- Game Presentation: mode picker (Quick Sim / Ask Each Game / Watch
  Live) persisted via settings['simulation']['user_game_mode'] with the
  same legacy use_game_viewer migration mainline uses.
"""
from datetime import date

from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QFrame, QMessageBox, QSizePolicy, QInputDialog, QWidget,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt

from .base import (BaseScreen, clear_layout, cross_link_row, soul_hero,
                   team_accent)
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


# Same labels/keys as mainline GAME_MODE_LABELS.
MODE_LABELS = (
    ("Quick Sim", "quick"),
    ("Ask Each Game", "ask"),
    ("Watch Live", "watch"),
)


class GMOptionsScreen(BaseScreen):
    title = "GM Options"

    def __init__(self, game, main_window, parent=None):
        # Collected for testing / debugging: records which navigation
        # names each button resolves to.
        self._nav_log = []
        super().__init__(game, main_window, parent)

    # ------------------------------------------------------------------
    # game access (mirrors mainline's self.app = HockeyManagerGUI)
    # ------------------------------------------------------------------
    def _app(self):
        """The app-level object (HockeyManagerGUI or GameManager instance).

        Both expose user_team, handle_contract_offer, and get_settings;
        the mode/inbox helpers use getattr with fallbacks because the
        GameManager does not carry the GUI's _get/_set_user_game_mode.
        """
        return self.game

    def _user_team(self):
        app = self._app()
        team = getattr(app, "user_team", None)
        if team is None:
            gm = getattr(self.game, "game_manager", None)
            team = getattr(gm, "user_team", None) if gm else None
        return team

    # ------------------------------------------------------------------
    # layout
    # ------------------------------------------------------------------
    def _build_body(self):
        sub = QLabel("Executive Management Tools")
        style_text(sub, "muted", 13)
        self._layout.addWidget(sub)
        self._brief_host = QVBoxLayout()
        self._layout.addLayout(self._brief_host)
        self._layout.addLayout(cross_link_row(self, [
            ("Manager dashboard", "manager"),
            ("GM Relationships", "gm_relationships")]))

        # Sections in two columns: a single left column of buttons
        # over a bottom void read as an unfinished screen.
        self._section_grid = QHBoxLayout()
        self._section_grid.setSpacing(10)
        self._section_cols = [QVBoxLayout(), QVBoxLayout()]
        for _col in self._section_cols:
            _col.setSpacing(10)
            self._section_grid.addLayout(_col, 1)
        self._layout.addLayout(self._section_grid)
        self._section_idx = 0
        self._build_section("Player Management", [
            ("Player Shortlist", lambda: self._navigate_first(
                ["shortlist"], fallback=self._shortlist_unavailable)),
            ("Set Captains", lambda: self._go("captains")),
        ])
        self._build_section("Executive Actions", [
            ("GM Dashboard", lambda: self._go("manager")),
            ("Team Analytics", lambda: self._navigate_first(
                ["team_analytics", "analytics"])),
            ("Season Goals", lambda: self._go("season_goals")),
        ])
        self._build_section("Quick Actions", [
            ("Auto-Negotiate Extensions", self.auto_negotiate_extensions),
            ("Check Inbox", lambda: self._go("inbox")),
        ])
        self._build_section("League Office (Commissioner)", [
            ("Expansion Team\u2026", self.league_office_expansion),
            ("Relocate Team\u2026", self.league_office_relocation),
            ("Scoring Era\u2026", self.league_office_scoring_era),
            ("Cap Era\u2026", self.league_office_cap_era),
        ])
        self._build_presentation_section()
        # Own front-office content filling the rest: expiring
        # deals to protect + room state (context panels, rebuilt
        # in refresh so they never go stale).
        self._panels_host = QWidget()
        self._panels_lay = QVBoxLayout(self._panels_host)
        self._panels_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._panels_host, 1)

    def _build_section(self, title, buttons):
        """Tile card with a heading and full-width action buttons."""
        card = QFrame()
        card.setObjectName("tile")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(6)

        head = QLabel(title.upper())
        head.setObjectName("section-header")
        layout.addWidget(head)

        for text, command in buttons:
            btn = QPushButton(text)
            btn.setObjectName("action-btn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton#action-btn {"
                f" background-color: {TOKENS['surface']}; color: {TOKENS['text']};"
                f" border: 1px solid {TOKENS['border_strong']}; border-radius: 6px;"
                " font-size: 14px; font-weight: 700;"
                " padding: 6px 14px; text-align: left; }"
                "QPushButton#action-btn:hover {"
                f" background-color: {TOKENS['surface']}; border-color: {TOKENS['accent']}; }}"
                "QPushButton#action-btn:pressed {"
                f" background-color: {TOKENS['surface']}; }}")
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.clicked.connect(command)
            layout.addWidget(btn)
            # Keep a handle for adversarial / unit testing.
            self._nav_log.append((text, command))

        col = self._section_cols[self._section_idx % 2]
        self._section_idx += 1
        col.addWidget(card)

    def _build_presentation_section(self):
        """Game-presentation mode picker (Quick Sim / Ask Each Game / Watch)."""
        card = QFrame()
        card.setObjectName("tile")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(6)

        head = QLabel("GAME PRESENTATION")
        head.setObjectName("section-header")
        layout.addWidget(head)

        sub = QLabel("Your games:")
        style_text(sub, "muted", 13)
        layout.addWidget(sub)

        self._mode_combo = QComboBox()
        self._mode_combo.setMinimumHeight(36)
        for label, key in MODE_LABELS:
            self._mode_combo.addItem(label, key)
        current = self._get_user_game_mode()
        for i, (_label, key) in enumerate(MODE_LABELS):
            if key == current:
                self._mode_combo.setCurrentIndex(i)
                break
        self._mode_combo.currentIndexChanged.connect(self._on_mode_pick)
        layout.addWidget(self._mode_combo)

        note = QLabel(
            "Quick Sim resolves instantly. Watch Live opens the real-time "
            "rink. Ask Each Game lets you choose on game day.")
        style_text(note, "muted", 12)
        note.setWordWrap(True)
        layout.addWidget(note)

        self._section_cols[0].addWidget(card)
        for _col in self._section_cols:
            _col.addStretch()

    def refresh(self):
        """Front-office brief: the live state behind the buttons --
        unread mail, expiring deals, letters, injuries, next game.
        Real engine counts only; absent data reads as absent."""
        host = getattr(self, "_brief_host", None)
        if host is None:
            return
        clear_layout(host)
        try:
            from .base import (context_panels, empty_state_panels)
            clear_layout(self._panels_lay)
            # Text rows: people-rows carry a wide min-width that
            # pushed this screen past the window edge.
            panels = [(title, [(getattr(left, "full_name", left), right)
                                for left, right in rows])
                      for title, rows in context_panels(
                          self.game, context="gm_options")]
            self._panels_lay.addWidget(empty_state_panels(
                self.game, "", panels=panels), 1)
        except Exception:
            pass
        team = self._user_team()
        if team is None:
            host.addWidget(soul_hero(
                "No club loaded",
                "Start or load a career and the front-office brief "
                "lands here.", [], team_accent(self.game)))
            return
        roster = list(getattr(team, "roster", None) or [])
        w = int(getattr(team, "wins", 0) or 0)
        l = int(getattr(team, "losses", 0) or 0)
        otl = int(getattr(team, "ot_losses", 0) or 0)
        msgs = list(getattr(getattr(team, "inbox", None),
                            "messages", None) or [])
        unread = sum(1 for m in msgs
                     if not getattr(m, "is_read", False)
                     and not getattr(m, "is_archived", False))
        expiring = self._find_expiring()
        letters = [p for p in roster
                   if str(getattr(p, "captaincy", "") or "") in ("C", "A")]
        hurt = [p for p in roster if getattr(p, "is_injured", False)]
        nxt = self._next_game(team)
        bits = []
        if unread:
            bits.append(f"{unread} unread in the inbox")
        if expiring:
            top = max(expiring, key=lambda p: float(
                getattr(getattr(p, "contract", None), "cap_hit", 0)
                or getattr(p, "salary", 0) or 0))
            bits.append(f"{len(expiring)} deal(s) in their final year "
                        "(incl. AHL/staff), "
                        f"biggest {self._person_name(top)}")
        bits.append("letters: " + (", ".join(
            f"{self._person_name(p)} ({p.captaincy})" for p in letters)
            if letters else "none named yet"))
        if hurt:
            bits.append("unavailable: " + ", ".join(
                self._person_name(p) for p in hurt[:3]))
        if nxt:
            bits.append(f"next: {nxt}")
        host.addWidget(soul_hero(
            f"{getattr(team, 'team_name', 'Your club')} front office",
            " · ".join(bits) + ".",
            [("Record", f"{w}-{l}-{otl}"), ("Unread mail", unread),
             ("Final-year deals", len(expiring)),
             ("Letters named", len(letters)),
             ("Injured", len(hurt))],
            team_accent(self.game)))

    def _next_game(self, team):
        league = self._league()
        name = getattr(team, "team_name", "") or ""
        gm = getattr(self.game, "game_manager", None) or self.game
        today = str(getattr(gm, "current_date", "") or "")[:10]
        best = None
        for g in getattr(league, "schedule", None) or []:
            if not isinstance(g, dict):
                continue
            home = getattr(g.get("home_team"), "team_name",
                           g.get("home_team"))
            away = getattr(g.get("away_team"), "team_name",
                           g.get("away_team"))
            if name not in (home, away):
                continue
            if g.get("home_score") is not None:
                continue
            d = str(g.get("date", "") or "")[:10]
            if today and d < today:
                continue
            if best is None or d < best[0]:
                opp = away if home == name else home
                best = (d, f"{'vs' if home == name else '@'} {opp}"
                        + (f" on {d}" if d else "")
                        + (" (preseason)" if g.get("preseason") else ""))
        return best[1] if best else ""

    # ------------------------------------------------------------------
    # navigation
    # ------------------------------------------------------------------
    def _go(self, screen_name):
        """Navigate to a registered screen."""
        fn = getattr(self.main_window, "show_screen", None)
        if callable(fn):
            try:
                fn(screen_name)
            except Exception:
                pass

    def _navigate_first(self, names, fallback=None):
        """Navigate to the first registered screen name in `names`."""
        registry = getattr(self.main_window, "_screen_classes", None)
        for name in names:
            if registry is None or name in registry:
                self._go(name)
                return name
        if fallback is not None:
            fallback()
        return None

    def _shortlist_unavailable(self):
        modal.information(
            self, "Shortlist",
            "The shortlist screen is not registered yet.")

    # ------------------------------------------------------------------
    # game presentation mode (port of mainline _get/_set_user_game_mode)
    # ------------------------------------------------------------------
    def _get_user_game_mode(self):
        """How the user's own games are presented. Migrates legacy bool."""
        app = self._app()
        getter = getattr(app, "_get_user_game_mode", None)
        if callable(getter):
            try:
                mode = getter()
                if mode in ("quick", "watch", "ask"):
                    return mode
            except Exception:
                pass
        try:
            settings = self._settings()
            sim = settings.get("simulation", {}) if settings else {}
            mode = sim.get("user_game_mode")
            if mode in ("quick", "watch", "ask"):
                return mode
            if sim.get("use_game_viewer", False):
                return "watch"
        except Exception:
            pass
        return "ask"

    def _settings(self):
        app = self._app()
        getter = getattr(app, "get_settings", None)
        if callable(getter):
            try:
                return getter() or {}
            except Exception:
                return {}
        return {}

    def _on_mode_pick(self, index):
        key = self._mode_combo.itemData(index)
        if key not in ("quick", "watch", "ask"):
            return
        app = self._app()
        setter = getattr(app, "_set_user_game_mode", None)
        if callable(setter):
            try:
                setter(key)
                return
            except Exception:
                pass
        # Fallback: replicate mainline's settings persistence.
        try:
            settings = self._settings()
            settings.setdefault("simulation", {})["user_game_mode"] = key
            settings["simulation"]["use_game_viewer"] = (key == "watch")
            self._persist_settings(settings)
        except Exception:
            pass

    @staticmethod
    def _persist_settings(settings):
        import json
        import os
        # Lane K: settings.json lives in user_data_dir() (outside
        # the install folder when frozen); the __file__-relative
        # path landed in _internal and was deleted by updates.
        import user_paths
        path = user_paths.settings_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump(settings, f, indent=2)


    # ------------------------------------------------------------------
    # league office (lane F): expansion / relocation / era presets.
    # Engine: expansion_live + commissioner_era via
    # revolutionary_systems.apply_commissioner; cap era rides the live
    # SalaryCapSystem.era. Previously engine-only, no native entry.
    # ------------------------------------------------------------------
    def _league(self):
        app = self._app()
        league = getattr(app, "league", None)
        if league is None:
            gm = getattr(app, "game_manager", None)
            league = getattr(gm, "league", None) if gm else None
        return league

    def _league_or_warn(self):
        league = self._league()
        if league is None:
            modal.information(
                self, "League Office", "No career league is loaded.")
            return league
        # Commissioner actions mutate league rules (scoring era, cap
        # era, expansion, relocation): host/single-player only. An
        # MP client editing its local copy desyncs from the host's
        # authoritative state (and could promote the edited copy).
        _app = self._app()
        _gm = getattr(_app, "game_manager", None)
        if (getattr(_app, "mp_client", None) is not None
                or getattr(_gm, "mp_client", None) is not None):
            modal.information(
                self, "League Office",
                "Commissioner actions are host-only in multiplayer.")
            return None
        return league

    def league_office_expansion(self):
        league = self._league_or_warn()
        if league is None:
            return
        city, ok = modal.get_text(
            self, "Expansion Team", "City (e.g. Quebec City):")
        if not ok or not city.strip():
            return
        name, ok = modal.get_text(
            self, "Expansion Team", "Team name (e.g. Nordiques):")
        if not ok or not name.strip():
            return
        try:
            import expansion_live as ex
            mine = self._choose_protected(league)
            if mine is None:
                return
            result = ex.run_expansion(
                league, [{"city": city.strip(), "name": name.strip()}],
                mode="auto", overrides=mine)
        except Exception as e:
            modal.warning(self, "Expansion Team", str(e))
            return
        queued = isinstance(result, dict) and result.get("queued")
        modal.information(
            self, "Expansion Team",
            "%s %s %s." % (city.strip(), name.strip(),
                           "queued for next season rollover"
                           if queued else "joined the league"))

    def _choose_protected(self, league):
        """Our expansion-draft list: {club: [ids]}, or None if cancelled.
        Starts from the automatic list; other clubs pick their own."""
        import commissioner_era as ce
        import expansion_live as ex
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QLabel,
                                       QListWidget, QListWidgetItem,
                                       QVBoxLayout)
        team = getattr(self._app(), "user_team", None)
        scheme = ex.commissioner_settings(league).protection_scheme
        bodies = {id(p): p for p in
                  list(getattr(team, "roster", None) or [])
                  + list(getattr(team, "ahl_roster", None) or [])
                  if not getattr(p, "emergency_filler", False)}
        rows = [dict(ex.player_expansion_dict(p), name=p.full_name)
                for p in bodies.values()]
        if not rows:
            return {}
        auto, _result = ce.auto_protect(rows, scheme)
        open_rows = [r for r in rows if not ce.is_exempt(r, scheme)]
        open_rows.sort(key=lambda r: (r["id"] not in auto,
                                      str(r["position"]), str(r["name"])))
        dlg = QDialog(self)
        dlg.setWindowTitle("Protect your players")
        dlg.setMinimumSize(460, 560)
        lay = QVBoxLayout(dlg)
        note = QLabel(
            f"Scheme {scheme}. Ticked players cannot be drafted by the new "
            "club. First and second year pros are exempt and not listed.")
        note.setWordWrap(True)
        lay.addWidget(note)
        box = QListWidget()
        for r in open_rows:
            item = QListWidgetItem(f"{r['position']}   {r['name']}"
                                   + ("   (NMC)" if r.get("nmc") else ""))
            item.setData(Qt.UserRole, r["id"])
            item.setCheckState(
                Qt.Checked if r["id"] in auto else Qt.Unchecked)
            box.addItem(item)
        lay.addWidget(box, 1)
        problem = QLabel("")
        problem.setWordWrap(True)
        lay.addWidget(problem)
        buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        lay.addWidget(buttons)

        def chosen():
            return [box.item(i).data(Qt.UserRole) for i in range(box.count())
                    if box.item(i).checkState() == Qt.Checked]

        def accept():
            check = ce.validate_protection_list(rows, chosen(), scheme)
            errors = [e for e in check.errors if "exposed" not in e]
            if errors:
                problem.setText("\n".join(errors))
                return
            dlg.accept()

        buttons.accepted.connect(accept)
        buttons.rejected.connect(dlg.reject)
        if modal.exec_dialog(dlg) != QDialog.Accepted:
            return None
        return {team.team_name: chosen()}

    def league_office_relocation(self):
        league = self._league_or_warn()
        if league is None:
            return
        try:
            import expansion_live as ex
            names = [t.team_name for t in ex.nhl_teams(league)]
        except Exception as e:
            modal.warning(self, "Relocate Team", str(e))
            return
        team, ok = modal.get_item(
            self, "Relocate Team", "Team:", names, 0, False)
        if not ok:
            return
        city, ok = modal.get_text(
            self, "Relocate Team", "New city:")
        if not ok or not city.strip():
            return
        name, ok = modal.get_text(
            self, "Relocate Team",
            "New name (blank keeps the nickname):")
        if not ok:
            return
        try:
            result = ex.relocate_live(
                league, team, city.strip(),
                new_name=name.strip() or None)
        except Exception as e:
            modal.warning(self, "Relocate Team", str(e))
            return
        modal.information(
            self, "Relocate Team",
            "%s is now %s." % (team, result["record"]["to"]))

    def league_office_scoring_era(self):
        league = self._league_or_warn()
        if league is None:
            return
        import commissioner_era as ce
        keys = [k for k in ce.ERA_PRESETS if k != "custom"]
        labels = ["%s (%.0f%% scoring)" % (
            ce.ERA_PRESETS[k]["label"],
            ce.ERA_PRESETS[k]["multiplier"] * 100) for k in keys]
        label, ok = modal.get_item(
            self, "Scoring Era", "Era for this career:", labels, 2, False)
        if not ok:
            return
        era = keys[labels.index(label)]
        try:
            import revolutionary_systems as rs
            settings = rs.commissioner_settings(league)
            settings.era = era
            rs.apply_commissioner(league, settings)
        except Exception as e:
            modal.warning(self, "Scoring Era", str(e))
            return
        modal.information(
            self, "Scoring Era",
            "%s applied: league scoring rate %.2f."
            % (ce.ERA_PRESETS[era]["label"], league.scoring_rate))

    def league_office_cap_era(self):
        league = self._league_or_warn()
        if league is None:
            return
        labels = ["Flat cap era (0%/yr)", "Steady growth era (2-4%/yr)",
                  "Inflation era (6%/yr)"]
        keys = ["flat", "growth", "inflation"]
        label, ok = modal.get_item(
            self, "Cap Era", "Cap era for this career:", labels, 1, False)
        if not ok:
            return
        era = keys[labels.index(label)]
        cap_sys = getattr(league, "salary_cap_system", None)
        if cap_sys is None:
            modal.warning(
                self, "Cap Era", "This league has no salary cap system.")
            return
        cap_sys.era = era
        # Keep the shadow cap-ecosystem state in agreement.
        try:
            import revolutionary_systems as rs
            eco = rs.cap_ecosystem(league)
            eco.era = era
            rs.save_cap(league, eco)
        except Exception:
            pass
        modal.information(
            self, "Cap Era",
            "%s applied from next cap year (announced caps still "
            "honoured)." % label)

    # ------------------------------------------------------------------
    # auto-negotiate extensions (port of mainline's version)
    # ------------------------------------------------------------------
    @staticmethod
    def _person_name(person):
        return (getattr(person, "full_name", None)
                or getattr(person, "name", None) or "Unknown")

    @staticmethod
    def _years_left(person):
        """Years remaining on contract, same getattr chain as mainline."""
        years = getattr(person, "contract_years", None)
        if years is None:
            contract = getattr(person, "contract", None)
            years = getattr(contract, "years_remaining", 0) \
                if contract is not None else getattr(
                    person, "years_remaining", 0)
        return years or 0

    def _find_expiring(self):
        """Players and staff with exactly 1 year left on contract."""
        expiring = []
        team = self._user_team()
        if team is None:
            return expiring
        try:
            roster = list(getattr(team, "roster", None) or [])
            ahl = list(getattr(team, "ahl_roster", None) or [])
            staff = list(getattr(team, "staff", None) or [])
        except Exception:
            return expiring
        for person in roster + ahl + staff:
            try:
                if self._years_left(person) == 1:
                    expiring.append(person)
            except Exception:
                continue
        return expiring

    def auto_negotiate_extensions(self):
        """Auto-negotiate contract extensions with expiring players/staff."""
        expiring = self._find_expiring()

        if not expiring:
            modal.information(
                self, "No Extensions Needed",
                "No expiring contracts found.")
            return

        confirm = modal.question(
            self, "Confirm Auto-Negotiate",
            f"Automatically negotiate extensions with "
            f"{len(expiring)} expiring contract(s)?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if confirm != QMessageBox.Yes:
            return

        results = []
        for person in expiring:
            # Ensure salary and contract_years attributes exist.
            # Note: getattr's default is evaluated eagerly, so guard the
            # contract lookup - Staff objects have salary/contract_years
            # fields directly and never carry a .contract attribute.
            contract = getattr(person, "contract", None)
            if contract is not None:
                salary = getattr(person, "salary",
                                 getattr(contract, "salary", 750000))
                years = getattr(person, "contract_years",
                                getattr(contract, "years_remaining", 1))
            else:
                salary = getattr(person, "salary", 750000)
                years = getattr(person, "contract_years", 1)
            _orig = {a: getattr(person, a, None)
                     for a in ("salary", "contract_years")}
            try:
                person.salary = salary
                person.contract_years = years
            except Exception:
                pass
            try:
                accepted = self._offer_extension(person)
            except Exception:
                accepted = False
            if not accepted:
                for a, v in _orig.items():
                    try:
                        setattr(person, a, v)
                    except Exception:
                        pass
            results.append(
                f"{self._person_name(person)}: "
                f"{'Accepted' if accepted else 'Rejected'}")

        # One inbox digest instead of a popup (FM24 style).
        self._send_negotiation_digest(results)
        modal.information(
            self, "Auto-Negotiate Complete",
            "Automatic extension negotiations complete. "
            "A digest was sent to your inbox.")

    def _offer_extension(self, person):
        """Route the extension offer through the app's contract handler."""
        app = self._app()
        handler = getattr(app, "handle_contract_offer", None)
        if callable(handler):
            try:
                return bool(handler(person, extension=True, notify="quiet"))
            except Exception:
                return False
        # Last resort: GameManager directly.
        try:
            gm = getattr(self.game, "game_manager", None)
            if gm is not None and hasattr(gm, "handle_contract_offer"):
                return bool(gm.handle_contract_offer(
                    person, extension=True, notify="quiet"))
        except Exception:
            pass
        return False

    def _send_negotiation_digest(self, results):
        try:
            from game_classes import EmailMessage
        except Exception:
            return
        message = EmailMessage(
            sender="System", sender_type="System", date_sent=date.today(),
            category="Contracts", priority=2,
            subject="Auto-Negotiation Results",
            content="Automatic extension negotiations complete:\n"
                    + "\n".join(f"\u2022 {r}" for r in results))
        app = self._app()
        sender = getattr(app, "send_email_to_user", None)
        if callable(sender):
            try:
                sender(message)
                return
            except Exception:
                pass
        # Fallback: deliver straight to the team inbox.
        try:
            team = self._user_team()
            inbox = getattr(team, "inbox", None)
            if inbox is not None:
                inbox.add_message(message)
                try:
                    updater = getattr(app, "update_inbox_notification", None)
                    if callable(updater):
                        updater()
                except Exception:
                    pass
        except Exception:
            pass
