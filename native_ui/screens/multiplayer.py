from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QListWidget, QListWidgetItem, QDialog, QMessageBox, QGroupBox,
    QComboBox, QFrame, QTextEdit,
)
from PySide6.QtCore import Qt, QTimer, Signal, Slot
from PySide6.QtGui import QIntValidator

from .base import BaseScreen, clear_layout
from native_ui.theme import TOKENS, style_text
from native_ui.dialogs import modal

DEFAULT_MP_PORT = 27107


class HostDialog(QDialog):
    """Dialog to host a multiplayer game."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Host Multiplayer Game")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Your name:"))
        self._name = QLineEdit()
        self._name.setPlaceholderText("Enter your name")
        name_row.addWidget(self._name, 1)
        layout.addLayout(name_row)
        port_row = QHBoxLayout()
        port_row.addWidget(QLabel("Port:"))
        self._port = QLineEdit(str(DEFAULT_MP_PORT))
        self._port.setValidator(QIntValidator(1, 65535, self))
        self._port.setMaximumWidth(100)
        port_row.addWidget(self._port)
        port_row.addStretch()
        layout.addLayout(port_row)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        btn_row.addWidget(cancel)
        host_btn = QPushButton("Host Game")
        host_btn.setObjectName("primary-btn")
        host_btn.clicked.connect(self.accept)
        btn_row.addWidget(host_btn)
        layout.addLayout(btn_row)

    def get_config(self):
        raw = (self._port.text() or "").strip()
        try:
            port = int(raw) if raw else DEFAULT_MP_PORT
        except ValueError:
            port = DEFAULT_MP_PORT
        if not 1 <= port <= 65535:
            port = DEFAULT_MP_PORT
        return {"name": self._name.text().strip(), "port": port}


class JoinDialog(QDialog):
    """Dialog to join a multiplayer game."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Join Multiplayer Game")
        self.setMinimumWidth(400)
        layout = QVBoxLayout(self)
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Your name:"))
        self._name = QLineEdit()
        self._name.setPlaceholderText("Enter your name")
        name_row.addWidget(self._name, 1)
        layout.addLayout(name_row)
        addr_row = QHBoxLayout()
        addr_row.addWidget(QLabel("Host IP:"))
        self._host = QLineEdit()
        self._host.setPlaceholderText("192.168.1.x")
        addr_row.addWidget(self._host, 1)
        layout.addLayout(addr_row)
        code_row = QHBoxLayout()
        code_row.addWidget(QLabel("Pairing code:"))
        self._code = QLineEdit()
        self._code.setPlaceholderText("Code shown in host lobby")
        code_row.addWidget(self._code, 1)
        layout.addLayout(code_row)
        port_row = QHBoxLayout()
        port_row.addWidget(QLabel("Port:"))
        self._port = QLineEdit(str(DEFAULT_MP_PORT))
        self._port.setValidator(QIntValidator(1, 65535, self))
        self._port.setMaximumWidth(100)
        port_row.addWidget(self._port)
        port_row.addStretch()
        layout.addLayout(port_row)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        btn_row.addWidget(cancel)
        join_btn = QPushButton("Join Game")
        join_btn.setObjectName("primary-btn")
        join_btn.clicked.connect(self.accept)
        btn_row.addWidget(join_btn)
        layout.addLayout(btn_row)

    def get_config(self):
        raw = (self._port.text() or "").strip()
        try:
            port = int(raw) if raw else DEFAULT_MP_PORT
        except ValueError:
            port = DEFAULT_MP_PORT
        if not 1 <= port <= 65535:
            port = DEFAULT_MP_PORT
        return {
            "name": self._name.text().strip(),
            "host": self._host.text().strip(),
            "port": port,
            "join_secret": self._code.text().strip(),
        }


def _scouted_as(player):
    """What the league's scouts make of him, as a tier."""
    from attribute_composites import talent_tier_at
    from salary_cap_system import _public_belief_overall
    return talent_tier_at(player, _public_belief_overall(player))


class DraftPickDialog(QDialog):
    """Simplified MP draft-clock picker."""

    def __init__(self, payload, parent=None):
        super().__init__(parent)
        self.setWindowTitle(payload.get("title", "Your pick"))
        self.setMinimumSize(600, 500)
        self._payload = payload
        self._picked_id = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(payload.get("title", "Your pick")))
        self._list = QListWidget()
        for p in payload.get("players", []):
            row = p if isinstance(p, dict) else {
                "id": getattr(p, "id", ""),
                "name": getattr(p, "full_name", "?"),
                "position": getattr(getattr(p, "primary_position", None),
                                    "value", ""),
                "age": getattr(p, "age", "")}
            row = {**row, "name": row.get("name")
                   or row.get("full_name") or "?"}
            seen = "" if isinstance(p, dict) else _scouted_as(p)
            item = QListWidgetItem(
                " · ".join(str(part) for part in (
                    row["name"], row.get("position"), row.get("age"), seen)
                    if part))
            item.setData(Qt.UserRole, str(row.get("id") or ""))
            from .base import add_people_item
            add_people_item(self._list, item, row)
        self._list.itemDoubleClicked.connect(self._on_double_click)
        layout.addWidget(self._list, 1)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        pick_btn = QPushButton(payload.get("draft_button_text", "DRAFT"))
        pick_btn.setObjectName("primary-btn")
        pick_btn.clicked.connect(self._on_pick)
        btn_row.addWidget(pick_btn)
        layout.addLayout(btn_row)

    def _on_double_click(self, item):
        self._picked_id = item.data(Qt.UserRole)
        self.accept()

    def _on_pick(self):
        item = self._list.currentItem()
        if item:
            self._picked_id = item.data(Qt.UserRole)
            self.accept()

    @property
    def picked_id(self):
        return self._picked_id


class MultiplayerScreen(BaseScreen):
    title = "Multiplayer"

    # Worker-thread -> UI-thread marshal for the _ui_notify overlay.
    # The hook closure emits this on whatever thread fires the notify;
    # it is connected with Qt.QueuedConnection, so the slot runs on the
    # UI thread -- widget touches in _on_mp_notify must NEVER run
    # off-thread.
    _mp_notify_signal = Signal(object)

    def __init__(self, game, main_window, parent=None):
        self._host = None
        self._client = None
        self._role = None
        self._welcome = None
        self._pairing_code = ""
        self._lobby_rows = None
        self._orig_notify = None
        self._mp_hook_fn = None
        self._mp_hook_active = False
        super().__init__(game, main_window, parent)

    def _build_body(self):
        conn_row = QHBoxLayout()
        self._host_btn = QPushButton("Host Game")
        self._host_btn.setObjectName("primary-btn")
        self._host_btn.setCursor(Qt.PointingHandCursor)
        self._host_btn.clicked.connect(self._on_host)
        conn_row.addWidget(self._host_btn)
        self._join_btn = QPushButton("Join Game")
        self._join_btn.setObjectName("primary-btn")
        self._join_btn.setCursor(Qt.PointingHandCursor)
        self._join_btn.clicked.connect(self._on_join)
        conn_row.addWidget(self._join_btn)
        self._disconnect_btn = QPushButton("Disconnect")
        self._disconnect_btn.setCursor(Qt.PointingHandCursor)
        self._disconnect_btn.setVisible(False)
        self._disconnect_btn.clicked.connect(self._on_disconnect)
        conn_row.addWidget(self._disconnect_btn)
        conn_row.addStretch()
        self._layout.addLayout(conn_row)
        self._status = QLabel("Not connected")
        style_text(self._status, TOKENS['muted2'], 14)
        self._status.setWordWrap(True)
        self._layout.addWidget(self._status)
        # #39 pairing strip: the code/port a friend needs must stay
        # on screen (the status line above is overwritten by every
        # notify) with a copy button, not live in one transient line.
        self._pair_row = QHBoxLayout()
        self._pair_label = QLabel("")
        style_text(self._pair_label, TOKENS['muted2'], 13)
        self._pair_label.setWordWrap(True)
        self._pair_row.addWidget(self._pair_label, 1)
        self._pair_copy_btn = QPushButton("Copy pairing code")
        self._pair_copy_btn.setCursor(Qt.PointingHandCursor)
        self._pair_copy_btn.clicked.connect(self._on_copy_pairing)
        self._pair_row.addWidget(self._pair_copy_btn)
        self._pair_host = QWidget()
        self._pair_host.setLayout(self._pair_row)
        self._pair_host.setVisible(False)
        self._layout.addWidget(self._pair_host)
        self._pairing_code = ""
        # Lobby left, league/context rail right (was: one empty list
        # stretched over the whole screen).
        cols = QHBoxLayout(); cols.setSpacing(10)
        self._layout.addLayout(cols, 1)
        left = QWidget()
        llay = QVBoxLayout(left)
        llay.setContentsMargins(0, 0, 0, 0); llay.setSpacing(8)
        cols.addWidget(left, 2)
        self._rail_host = QWidget()
        self._rail_lay = QVBoxLayout(self._rail_host)
        self._rail_lay.setContentsMargins(0, 0, 0, 0)
        self._rail_lay.setSpacing(8)
        self._rail_host.setMinimumWidth(420)
        cols.addWidget(self._rail_host, 3)
        lobby_box = QGroupBox("Lobby")
        lobby_layout = QVBoxLayout(lobby_box)
        self._player_list = QListWidget()
        self._player_list.addItem(
            "No lobby yet — Host a game or Join one above; "
            "players who connect will appear here.")
        lobby_layout.addWidget(self._player_list)
        llay.addWidget(lobby_box, 1)
        self._claim_box = QGroupBox("Claim a Team")
        claim_layout = QHBoxLayout(self._claim_box)
        self._team_combo = QComboBox()
        self._team_combo.setMinimumWidth(220)
        claim_layout.addWidget(self._team_combo, 1)
        self._claim_btn = QPushButton("Claim Team")
        self._claim_btn.setObjectName("primary-btn")
        self._claim_btn.clicked.connect(self._on_claim_team)
        claim_layout.addWidget(self._claim_btn)
        self._claim_box.setVisible(False)
        llay.addWidget(self._claim_box)
        self._ready_box = QGroupBox("Day Advance")
        ready_layout = QHBoxLayout(self._ready_box)
        self._ready_btn = QPushButton("I'm Ready")
        self._ready_btn.setCheckable(True)
        self._ready_btn.setCursor(Qt.PointingHandCursor)
        self._ready_btn.clicked.connect(self._on_ready_toggle)
        ready_layout.addWidget(self._ready_btn)
        self._ready_status = QLabel("")
        style_text(self._ready_status, TOKENS['muted2'])
        self._ready_status.setWordWrap(True)
        ready_layout.addWidget(self._ready_status, 1)
        self._ready_box.setVisible(False)
        llay.addWidget(self._ready_box)
        # Host tools: league-wide roster/cap compliance surfaced for
        # a host ruling (host_rulings.py). Nothing auto-fixes and
        # nothing is exempt until the host rules here.
        self._rulings_box = QGroupBox(
            "Host Tools — Roster/Cap Compliance Rulings")
        rul_lay = QVBoxLayout(self._rulings_box)
        self._rulings_list = QListWidget()
        self._rulings_list.setMinimumHeight(72)
        rul_lay.addWidget(self._rulings_list)
        rul_btns = QHBoxLayout()
        for label, decision in (("Exempt 14 days", "exempt_until"),
                                ("Require fix", "require_fix"),
                                ("Clear ruling", "clear")):
            b = QPushButton(label)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(
                lambda _=False, d=decision: self._on_ruling(d))
            rul_btns.addWidget(b)
        seat = QPushButton("Release absent GM's club")
        seat.setCursor(Qt.PointingHandCursor)
        seat.clicked.connect(self._on_release_club)
        rul_btns.addWidget(seat)
        rul_lay.addLayout(rul_btns)
        self._rulings_note = QLabel(
            "Violations are shown, never auto-fixed. Exempt stands "
            "the gate/AI compliance down until the date; Require fix "
            "flags it with no exemption.")
        self._rulings_note.setWordWrap(True)
        style_text(self._rulings_note, TOKENS['muted2'], 11)
        rul_lay.addWidget(self._rulings_note)
        # Host only: a ruling turns off the cap day gate, so a client
        # or a single-player career must never see or press these.
        self._rulings_box.setVisible(False)
        llay.addWidget(self._rulings_box)
        self._start_btn = QPushButton("Start Game")
        self._start_btn.setObjectName("primary-btn")
        self._start_btn.setCursor(Qt.PointingHandCursor)
        self._start_btn.setVisible(False)
        self._start_btn.clicked.connect(self._on_start)
        llay.addWidget(self._start_btn)
        log_box = QGroupBox("Event Log")
        log_layout = QVBoxLayout(log_box)
        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setPlaceholderText(
            "Connection events will appear here once you host or join.")
        self._log.setMinimumHeight(140)
        log_layout.addWidget(self._log)
        llay.addWidget(log_box)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._timer.start(1000)
        self._pump_timer = QTimer(self)
        self._pump_timer.timeout.connect(self._pump_mp_events)
        self._pump_timer.start(250)
        # Worker-thread -> UI-thread marshal for the notify overlay: the
        # signal is emitted on whatever thread fires the notify;
        # Qt.QueuedConnection delivers it to the UI thread, where the
        # slot runs _on_mp_notify (the only place allowed to touch
        # widgets). The hook itself is session-scoped: installed by
        # _on_host/_on_join/_promote_to_host and restored by
        # _teardown_session.
        self._mp_notify_signal.connect(
            self._on_mp_notify_queued, Qt.QueuedConnection)



    def _render_lobby_preview(self):
        """Disconnected lobby: claimable-club preview instead of one
        line over a void. Host/client polling overwrites this."""
        if self._role in ("host", "client"):
            return
        game = self._game()
        gm = getattr(game, "game_manager", None) or game
        league = getattr(gm, "league", None) or getattr(
            game, "league", None)
        teams = [t for t in (getattr(league, "teams", []) or [])
                 if getattr(t, "league_name",
                            "National Hockey League")
                 == "National Hockey League"]
        team = getattr(gm, "user_team", None)
        self._player_list.clear()
        self._player_list.addItem(
            "No lobby yet — Host a game or Join one above; players "
            "who connect will appear here.")
        if teams:
            self._player_list.addItem(
                f"Clubs claimable in this league ({len(teams)}):")
            for t in teams:
                mark = "  ◀ your club" if team is not None and t is team else ""
                self._player_list.addItem(
                    f"    {getattr(t, 'team_name', '?')} — "
                    f"{getattr(t, 'division', '') or ''}{mark}")
            self._player_list.addItem("")
            self._player_list.addItem("How it runs:")
            for line in ("1. Host shares the address + port "
                         f"({DEFAULT_MP_PORT} by default).",
                         "2. Friends Join, then everyone claims a club.",
                         "3. Each GM toggles I'm Ready.",
                         "4. The host starts the season.",
                         "Days advance when every human GM is ready; "
                         "AI runs unclaimed clubs.",
                         "Disconnecting is safe — rejoin and your "
                         "club is reserved for you."):
                self._player_list.addItem(f"    {line}")
        else:
            self._player_list.addItem(
                "No league loaded — start or load a career, then host.")

    def _dense_panel(self, title, rows, accent):
        from .base import make_panel, user_team
        return make_panel(title, rows, accent, team=user_team(self.game))

    def _render_rail(self):
        if not hasattr(self, "_rail_lay"):
            return
        from .base import (context_panels, soul_hero, team_accent,
                           top_player_rows)
        clear_layout(self._rail_lay)
        accent = team_accent(self.game)
        game = self._game()
        gm = getattr(game, "game_manager", None) or game
        team = getattr(gm, "user_team", None) or getattr(
            game, "user_team", None)
        league = getattr(gm, "league", None) or getattr(
            game, "league", None)
        teams = list(getattr(league, "teams", []) or [])
        # P8 clipping film: hero tiles clipped "not connected" /
        # "Boston Bruins" at rail width, and "64 clubs" counted AHL
        # affiliates. Short tile values + NHL-only count.
        role = self._role or "offline"
        nhl = [t for t in teams
               if getattr(t, "league_name", "National Hockey League")
               == "National Hockey League"] or teams
        try:
            from native_ui.team_colors import abbr as _abbr
            _tn = getattr(team, "team_name", "") or ""
            club_tile = _abbr(_tn) if _tn else "—"
        except Exception:
            club_tile = getattr(team, "team_name", "—") or "—"
        self._rail_lay.addWidget(soul_hero(
            "Multiplayer league",
            "Host a game or join one above. Everyone claims a club, "
            "readies up, and the host starts the season — days advance "
            "when every human GM is ready.",
            [("Status", role),
             ("NHL clubs", str(len(nhl)) if nhl else "—"),
             ("Your club", club_tile),
             ("Default port", str(DEFAULT_MP_PORT))], accent))
        ctx = context_panels(self.game, context="multiplayer")
        team_rows = []
        for t in teams[:12]:
            mark = " ◀ you" if team is not None and t is team else ""
            team_rows.append((
                f"{getattr(t, 'team_name', '?')}{mark}",
                f"{getattr(t, 'wins', 0) or 0}-"
                f"{getattr(t, 'losses', 0) or 0}-"
                f"{getattr(t, 'ot_losses', 0) or 0}"))
        panels = [
            ("How a session runs", [
                ("1 · Host or Join", "buttons above"),
                ("2 · Claim a team", "one club per GM"),
                ("3 · Ready up", "I'm Ready toggle"),
                ("4 · Host starts", "season begins"),
                ("Day advance", "when all humans ready"),
                ("AI clubs", "run the unclaimed teams"),
                ("Trades", "human-to-human market"),
                ("Fantasy draft", "optional at start"),
                ("Disconnect", "rejoin keeps your club"),
                ("Host migration", "session survives"),
                ("Event log", "connection history left"),
                ("Lobby", "connected GMs listed left"),
            ]),
            ("Your club entering the league",
             top_player_rows(self.game, 12)),
            ("Division rivals (human or AI)",
             (list(ctx[1][1]) if len(ctx) > 1 else []) + [
                 ("Claimed clubs", "shown in lobby"),
                 ("Unclaimed", "AI-managed"),
                 ("Your division",
                  getattr(team, "division", "—") or "—"),
                 ("Conference",
                  getattr(team, "conference", "—") or "—"),
             ]),
            ("Clubs in this league", team_rows or [
                ("No league loaded", "start / load a career first")]),
        ]
        for title, rows in panels:
            self._rail_lay.addWidget(
                self._dense_panel(title, rows[:12], accent), 1)

    def _is_ui_thread(self):
        """True when called on the Qt UI thread."""
        try:
            from PySide6.QtCore import QThread
            from PySide6.QtWidgets import QApplication
            app = QApplication.instance()
            ui_thread = app.thread() if app is not None else None
            if ui_thread is None:
                return True
            return QThread.currentThread() == ui_thread
        except Exception:
            return True

    def _install_notify_hook(self):
        """Install the MP notify overlay for the current session.

        Hook-stack discipline (LIFO): whatever ``game._ui_notify``
        currently is (MainWindow's thread-marshalling dispatcher, a
        season_flow worker-thread guard, or the GameManager base hook)
        is saved in ``self._orig_notify`` and restored by
        ``_teardown_session`` -- but only while our hook is still the
        top of the stack. If a guard installed over us, teardown leaves
        the stack alone so the guard is never clobbered; the hook stays
        chained but deactivated until the guard pops it.
        """
        game = self._game()
        if game is None:
            return
        if self._mp_hook_fn is not None:
            # Already in the chain (e.g. under a season_flow guard that
            # installed over us); just reactivate overlay handling.
            self._mp_hook_active = True
            return
        try:
            orig = game._ui_notify

            def _mp_notify(kind, *args, **kwargs):
                active = self._mp_hook_active
                if active:
                    try:
                        if self._is_ui_thread():
                            self._on_mp_notify(kind, *args, **kwargs)
                        else:
                            # Worker thread: NEVER touch widgets here.
                            # Queue to the UI thread; fire-and-forget so
                            # a worker never deadlocks waiting on UI.
                            try:
                                self._mp_notify_signal.emit(
                                    (kind, args, kwargs))
                            except Exception:
                                pass
                    except Exception:
                        pass
                    if kind == "error":
                        # MP owns the error dialog: it was shown exactly
                        # once above (on the UI thread, queued if the
                        # notify came from a worker). Forwarding would
                        # double-dialog via the downstream dispatcher.
                        return None
                try:
                    return orig(kind, *args, **kwargs)
                except Exception:
                    return None

            self._orig_notify = orig
            self._mp_hook_fn = _mp_notify
            self._mp_hook_active = True
            game._ui_notify = _mp_notify
        except Exception:
            self._orig_notify = None
            self._mp_hook_fn = None
            self._mp_hook_active = False

    @Slot(object)
    def _on_mp_notify_queued(self, payload):
        """UI-thread slot: run a worker-thread notify's widget work."""
        try:
            kind, args, kwargs = payload
        except Exception:
            return
        if not self._mp_hook_active:
            # Teardown raced the queued delivery: the hook already
            # suppressed the downstream forward at emit time, so an
            # "error" would vanish silently. Surface it via the
            # pre-session dispatcher -- still exactly once.
            if kind == "error":
                try:
                    orig = self._orig_notify
                    if orig is not None:
                        orig(kind, *args, **kwargs)
                except Exception:
                    pass
            return
        try:
            self._on_mp_notify(kind, *args, **kwargs)
        except Exception:
            pass

    def _game(self):
        return getattr(self, "game", None) or getattr(
            self.main_window, "game", None)

    def _log_msg(self, msg):
        try:
            self._log.append(msg)
        except Exception:
            pass

    def _on_host(self):
        dlg = HostDialog(self)
        if modal.exec_dialog(dlg) != QDialog.Accepted:
            return
        cfg = dlg.get_config()
        if not cfg["name"]:
            modal.warning(self, "Host", "Enter your name.")
            return
        game = self._game()
        if game is None:
            modal.warning(self, "Host", "No game loaded.")
            return
        if getattr(game, "save_manager", None) is None:
            modal.warning(
                self, "Host",
                "Save system unavailable -- cannot host without it.")
            return
        self._teardown_session()
        host = self._start_host(game, cfg, "host-sync")
        if host is None:
            return
        self._install_notify_hook()
        self._host = host
        self._role = "host"
        self._sync_rulings_box()
        game.mp_host = host
        game.mp_client = None
        code = host.join_secret_for_local_display()
        self._status.setText(
            f"Hosting on port {host.endpoint_port} as {cfg['name']}"
            + (f" -- pairing code: {code}" if code else ""))
        self._show_pairing(host)
        self._start_btn.setVisible(True)
        self._ready_box.setVisible(True)
        self._host_btn.setEnabled(False)
        self._join_btn.setEnabled(False)
        self._disconnect_btn.setVisible(True)
        self._log_msg(f"Hosting on port {cfg['port']}")

    def _show_pairing(self, host):
        code = host.join_secret_for_local_display()
        self._pairing_code = code or ""
        self._pair_label.setText(
            f"Friends join at your address, port {host.endpoint_port}"
            + (f"  ·  pairing code: {code}" if code else
               "  ·  no pairing code on this host"))
        self._pair_copy_btn.setVisible(bool(code))
        self._pair_host.setVisible(True)

    def _start_host(self, game, cfg, label, bundle=None, secret=None,
                    lineage=""):
        """Start serving this league. ``bundle`` and ``secret`` come from
        the host who left, when taking over from them. None when it could
        not start (the person has been told)."""

        def _moving_parts():
            return (str(game.current_date), [
                [id(p) for pool in ("roster", "ahl_roster", "prospects")
                 for p in getattr(t, pool, None) or ()]
                for t in game.league.teams])

        def _save_data():
            before = _moving_parts()
            data = game.save_manager.create_save_data()
            if _moving_parts() != before:
                # The host's own click moved someone half-way through the
                # read; the snapshot worker reads again.
                raise RuntimeError("the league changed while it was read")
            return data, str(getattr(game, "current_date", "")), label

        def _get_teams():
            return [{"id": t.team_name, "name": t.team_name}
                    for t in game.league.teams]

        from multiplayer.net_host import MultiplayerHost
        mine = getattr(getattr(game, "user_team", None), "team_name", None)
        wiring = dict(save_data_provider=_save_data, host_name=cfg["name"],
                      port=cfg["port"], get_teams=_get_teams,
                      join_secret=secret)
        try:
            if bundle or secret:
                host = MultiplayerHost.from_handoff(
                    bundle, mine, known_lineage=lineage, **wiring)
            else:
                host = MultiplayerHost(**wiring)
            host.host_team_id = mine
            reservations, names = {}, {}
            for t in game.league.teams:
                tok = getattr(t, "mp_gm_token", "") or ""
                if tok:
                    reservations[tok] = t.team_name
                    names[tok] = getattr(t, "mp_gm_name", "") or ""
            host.seed_reservations(reservations, names)
            host.start()
        except OSError as e:
            modal.warning(
                self, "Host", f"Could not bind port {cfg['port']}: {e}")
            return None
        except Exception as e:
            modal.warning(self, "Host", f"Failed to host: {e}")
            return None
        return host

    def _on_join(self):
        dlg = JoinDialog(self)
        if modal.exec_dialog(dlg) != QDialog.Accepted:
            return
        cfg = dlg.get_config()
        if not cfg["name"] or not cfg["host"]:
            modal.warning(self, "Join", "Enter your name and host IP.")
            return
        game = self._game()
        if game is None:
            modal.warning(self, "Join", "No game loaded.")
            return
        self._teardown_session()
        try:
            from multiplayer.net_client import MultiplayerClient
            client = MultiplayerClient(cfg["name"], join_secret=cfg.get("join_secret") or None)
            welcome = client.connect(cfg["host"], cfg["port"])
        except Exception as e:
            modal.warning(self, "Join", f"Failed to join: {e}")
            return
        self._install_notify_hook()
        self._client = client
        self._role = "client"
        self._sync_rulings_box()
        # Spectator flow: subscribe on join (claiming a team later
        # keeps the feed; teamless peers are pure spectators and
        # never enter the ready gate). Old hosts refuse cleanly.
        try:
            client.subscribe_spectator()
            self._log_msg("Subscribed to spectator event feed")
        except Exception as e:
            self._log_msg(f"Spectator feed unavailable: {e}")
        self._welcome = welcome or {}
        game.mp_client = client
        game.mp_host = None
        self._status.setText(
            f"Connected to {cfg['host']}:{cfg['port']} as {cfg['name']}")
        self._claim_box.setVisible(True)
        self._ready_box.setVisible(True)
        self._host_btn.setEnabled(False)
        self._join_btn.setEnabled(False)
        self._disconnect_btn.setVisible(True)
        self._refresh_team_combo()
        self._log_msg(f"Connected to {cfg['host']}:{cfg['port']}")

    def _refresh_team_combo(self):
        """Claimable clubs, live: taken state comes from the current
        lobby roster, not the join-time WELCOME snapshot -- a club
        claimed after you connected used to stay claimable here and
        fail at the host. Selection is preserved across polls."""
        if not self._welcome:
            return
        teams = self._welcome.get("teams") or []
        taken = dict(self._welcome.get("teams_taken") or {})
        for m in (getattr(self._client, "managers", []) or []):
            if m.get("team_id"):
                taken[m["team_id"]] = m.get("name", "?")
        mine = getattr(self._client, "team_id", None)
        keep = self._team_combo.currentData()
        self._team_combo.blockSignals(True)
        self._team_combo.clear()
        for t in teams:
            tid = t.get("id", "")
            name = t.get("name", tid)
            if not tid:
                continue
            if tid == mine:
                self._team_combo.addItem(f"{name}  ✓ your club", tid)
            elif tid in taken:
                self._team_combo.addItem(
                    f"{name}  — claimed by {taken[tid]}", "")
            else:
                self._team_combo.addItem(name, tid)
        if self._team_combo.count() == 0:
            self._team_combo.addItem("(no teams available)", "")
        for i in range(self._team_combo.count()):
            if self._team_combo.itemData(i) == (mine or keep):
                self._team_combo.setCurrentIndex(i)
                break
        self._team_combo.blockSignals(False)
        # Once claimed, the button says so instead of inviting a
        # silent re-claim the host will reject.
        self._claim_btn.setEnabled(not mine)
        self._claim_btn.setText(
            f"Claimed: {mine}" if mine else "Claim Team")

    def _on_claim_team(self):
        if not self._client:
            return
        team_id = self._team_combo.currentData()
        if not team_id:
            modal.information(self, "Claim Team", "No team selected.")
            return
        try:
            self._client.claim_team(team_id)
            self._status.setText(f"Claimed {team_id} -- waiting for host...")
            self._log_msg(f"Claimed team {team_id}")
        except Exception as e:
            modal.warning(self, "Claim Team", f"Failed to claim: {e}")

    def _on_ready_toggle(self):
        game = self._game()
        ready = self._ready_btn.isChecked()
        self._ready_btn.setText("Ready!" if ready else "I'm Ready")
        try:
            if self._role == "host" and game is not None:
                game._mp_host_ready = bool(ready)
                game._mp_evaluate_advance_gate("host ready toggle")
            elif self._role == "client" and self._client is not None:
                if ready:
                    self._client.send_ready()
                else:
                    self._client.send_unready()
        except Exception as e:
            self._log_msg(f"Ready toggle failed: {e}")

    def _on_start(self):
        if not self._host:
            return
        try:
            game = self._game()
            gm = getattr(game, "game_manager", None) or game
            pending_draft = getattr(gm, "pending_fantasy_draft", False)
            if pending_draft:
                reply = modal.question(
                    self, "Fantasy Draft",
                    "A fantasy draft is pending. Start it now? It runs on "
                    "this computer: when a friend's club is up, the draft "
                    "waits for you to enter the player they ask for.",
                    QMessageBox.Yes | QMessageBox.No)
                if reply == QMessageBox.Yes:
                    self._start_mp_fantasy_draft()
                    return
            self._host.start_game()
            self._status.setText("Game started!")
            self._start_btn.setVisible(False)
            self._log_msg("Game started")
        except Exception as e:
            modal.warning(self, "Start", f"Failed to start: {e}")

    def _start_mp_fantasy_draft(self):
        try:
            game = self._game()
            gm = getattr(game, "game_manager", None) or game
            if gm is not None and hasattr(gm, "start_interactive_fantasy_draft"):
                gm.start_interactive_fantasy_draft()
            try:
                self.main_window.show_screen("fantasy_draft")
            except Exception:
                pass
            self._status.setText("Fantasy draft starting...")
            self._log_msg("Fantasy draft started")
        except Exception as e:
            modal.warning(self, "Draft", f"Failed to start draft: {e}")

    def _on_disconnect(self):
        self._teardown_session()
        self._status.setText("Not connected")
        self._log_msg("Disconnected")

    def _teardown_session(self):
        game = self._game()
        # LIFO hook restore: only rebind when our hook is still the top
        # of the stack. If a season_flow worker guard installed over us,
        # leave the stack untouched (restoring now would clobber the
        # guard); the hook stays chained but deactivated, and the guard
        # pops back onto it when it restores.
        hook = self._mp_hook_fn
        if hook is not None and game is not None:
            try:
                if game._ui_notify is hook:
                    game._ui_notify = self._orig_notify
                    # NOTE: _orig_notify is intentionally NOT cleared here.
                    # A queued _on_mp_notify_queued delivery may still be
                    # in flight (teardown raced it); its drop path needs
                    # the pre-session dispatcher to surface "error" notifies
                    # that were already suppressed downstream at emit time.
                    # The next _install_notify_hook overwrites it, so a
                    # stale value can never leak into a later session.
                    self._mp_hook_fn = None
            except Exception:
                pass
        self._mp_hook_active = False
        if self._host is not None:
            try:
                self._host.stop()
            except Exception:
                pass
            self._host = None
        if self._client is not None:
            try:
                self._client.disconnect()
            except Exception:
                pass
            self._client = None
        if game is not None:
            try:
                game.mp_host = None
            except Exception:
                pass
            try:
                game.mp_client = None
            except Exception:
                pass
        self._role = None
        self._sync_rulings_box()
        self._welcome = None
        self._start_btn.setVisible(False)
        self._claim_box.setVisible(False)
        self._ready_box.setVisible(False)
        self._ready_btn.setChecked(False)
        self._ready_btn.setText("I'm Ready")
        self._host_btn.setEnabled(True)
        self._join_btn.setEnabled(True)
        self._disconnect_btn.setVisible(False)
        self._player_list.clear()

    def _pump_mp_events(self):
        game = self._game()
        if game is None or getattr(
                getattr(game, "game_manager", None) or game,
                "state_busy", False):
            return      # a save or a load is running: the events wait
        host = getattr(game, "mp_host", None) or self._host
        if host is not None:
            try:
                handler = getattr(game, "_handle_host_event", None)
                if callable(handler):
                    for kind, payload in host.poll_events():
                        try:
                            handler(kind, payload)
                        except Exception as e:
                            self._log_msg(f"host event {kind} failed: {e}")
            except Exception:
                pass
        client = getattr(game, "mp_client", None) or self._client
        if client is not None and host is None:
            try:
                handler = getattr(game, "_handle_client_event", None)
                if callable(handler):
                    for kind, payload in client.poll_events():
                        try:
                            handler(kind, payload)
                        except Exception as e:
                            self._log_msg(f"client event {kind} failed: {e}")
            except Exception:
                pass

    def _on_copy_pairing(self):
        if not self._pairing_code:
            return
        try:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(self._pairing_code)
            self._log_msg("Pairing code copied")
        except Exception as e:
            self._log_msg(f"Copy failed: {e}")

    def _render_lobby(self, managers, host_ready=False):
        """Connected lobby with life (#39): who is here, what they
        claimed, who is ready, who is spectating -- and an honest
        empty state instead of a blank list while waiting."""
        rows = []
        claimed = [m for m in managers if m.get("team_id")]
        spectators = [m for m in managers if not m.get("team_id")]
        ready_n = sum(1 for m in claimed if m.get("ready")) + \
            (1 if host_ready else 0)
        total_humans = len(claimed) + (1 if self._role == "host" else 0)
        rows.append(
            f"{len(managers)} connected  ·  {len(claimed)} club(s) "
            f"claimed  ·  {ready_n}/{max(total_humans, 1)} ready")
        if self._role == "host":
            game = self._game()
            team = getattr(game, "user_team", None)
            rows.append(
                f"★ You (host) — "
                f"{getattr(team, 'team_name', 'your club')}"
                f"{'  ✓ ready' if host_ready else '  · not ready'}")
        for m in claimed:
            rows.append(
                f"{m.get('name', '?')} — {m.get('team_id')}"
                f"{'  ✓ ready' if m.get('ready') else '  · not ready'}")
        for m in spectators:
            rows.append(f"{m.get('name', '?')} — spectating "
                        f"(no club claimed yet)")
        if not managers:
            rows.append("Nobody has joined yet — share the address, "
                        "port and pairing code above.")
            rows.append("Unclaimed clubs are AI-managed once the "
                        "season starts.")
        # Only repaint on change: a 1s clear+refill flickered and
        # dropped the user's scroll/selection every poll.
        if rows == getattr(self, "_lobby_rows", None):
            return
        self._lobby_rows = rows
        self._player_list.clear()
        for r in rows:
            self._player_list.addItem(QListWidgetItem(r))

    def _poll(self):
        self._pump_mp_events()
        try:
            host = self._host
            if self._role == "host" and host:
                game = self._game()
                self._render_lobby(
                    host.get_lobby(),
                    host_ready=bool(getattr(game, "_mp_host_ready",
                                            False)))
                self._ready_status.setText(
                    "Days advance when every human GM is ready.")
            elif self._role == "client" and self._client:
                self._render_lobby(
                    getattr(self._client, "managers", []) or [])
                adv = getattr(self._client, "advance_status", {}) or {}
                if adv:
                    waiting = ", ".join(adv.get("waiting") or [])
                    self._ready_status.setText(
                        f"{adv.get('ready_count', 0)}/"
                        f"{adv.get('needed_count', 0)} ready"
                        + (f" — waiting on {waiting}" if waiting
                           else " — everyone ready"))
                self._refresh_team_combo()
        except Exception:
            pass

    def _on_mp_notify(self, kind, *args, **kwargs):
        """Handle an MP notify. UI thread ONLY -- the hook closure and
        _on_mp_notify_queued marshal worker-thread notifies here."""
        if kind == "info":
            msg = str(args[0]) if args else ""
            if msg:
                self._status.setText(msg)
                self._log_msg(msg)
        elif kind == "warning":
            msg = str(args[0]) if args else ""
            if msg:
                self._log_msg(f"WARN: {msg}")
        elif kind == "error":
            title = str(args[0]) if len(args) > 0 else "Error"
            msg = str(args[1]) if len(args) > 1 else str(args[0]) if args else ""
            modal.warning(self, title, msg)
            self._log_msg(f"ERROR: {title}: {msg}")
        elif kind == "mp_trade_offer":
            self._show_trade_offer_dialog(args[0] if args else {})
        elif kind == "mp_ntc_request":
            self._show_ntc_dialog(args[0] if args else {})
        elif kind == "mp_draft_clock":
            self._show_draft_clock_dialog(args[0] if args else {})
        elif kind == "mp_disconnected":
            self._show_disconnect_dialog(str(args[0]) if args else "connection lost")
        elif kind == "mp_state_synced":
            label = str(args[0]) if args else ""
            self._log_msg(f"Synced: {label}")
            self._status.setText(f"Synced: {label}" if label else self._status.text())
        elif kind == "mp_snapshot_failed":
            self._teardown_session()
            self._status.setText("Not connected")
        elif kind == "mp_promote_to_host":
            self._promote_to_host(args[0] if args else "")
        elif kind == "mp_refresh":
            pass

    @staticmethod
    def _offer_text(offer):
        """A serialized offer (GameManager._mp_serialize_offer) in words,
        from the side of the GM who is asked."""
        def side(players, picks):
            kept = offer.get("retention") or {}
            rows = []
            for p in offer.get(players) or []:
                row = (f"  {p.get('name', '?')} ({p.get('pos', '?')}), "
                       f"${int(p.get('salary', 0) or 0):,}")
                if kept.get(str(p.get("id", ""))):
                    row += f", {kept[str(p['id'])]}% retained"
                if p.get("clause"):
                    row += f", {p['clause']}"
                rows.append(row)
            rows += [f"  {k.get('desc', '?')} pick"
                     for k in offer.get(picks) or []]
            return "\n".join(rows) or "  Nothing"
        return (f"You get:\n{side('players_out', 'picks_out')}\n\n"
                f"You send:\n{side('players_in', 'picks_in')}")

    def _show_trade_offer_dialog(self, payload):
        game = self._game()
        if game is None:
            return
        offer_id = payload.get("offer_id", "")
        from_team = payload.get("from_team", "?")
        from_manager = payload.get("from_manager", "?")
        offer = payload.get("offer", {})
        detail = self._offer_text(offer)
        reply = modal.question(
            self, "Trade Offer",
            f"{from_manager} ({from_team}) offers a trade:\n\n{detail}\n\nAccept?",
            QMessageBox.Yes | QMessageBox.No)
        try:
            game._mp_answer_trade_offer(
                offer_id, "accept" if reply == QMessageBox.Yes else "reject")
        except Exception as e:
            self._log_msg(f"Trade answer failed: {e}")

    def _show_ntc_dialog(self, payload):
        game = self._game()
        if game is None:
            return
        waiver_id = payload.get("waiver_id", "")
        player_id = payload.get("player_id", "")
        name = payload.get("player_name", "A player")
        clause = payload.get("clause", "clause")
        dest = payload.get("dest_team", "?")
        context = payload.get("context", "trade")
        if context == "waivers":
            question = (f"{name} has a {clause}.\n\n"
                        f"He must approve being exposed on waivers. Ask him?\n\n"
                        f"Yes = ask him | No = keep him | Cancel = stop")
        else:
            question = (f"{name} has a {clause}.\n\n"
                        f"Ask him to waive it for a move to {dest}?\n\n"
                        f"Yes = ask him | No = remove him | Cancel = stop")
        reply = modal.question(
            self, "No-Trade Clause", question,
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        choice = ("ask" if reply == QMessageBox.Yes
                  else "remove" if reply == QMessageBox.No else "cancel")
        try:
            game._mp_answer_ntc_request_choice(waiver_id, player_id, choice)
        except Exception as e:
            self._log_msg(f"NTC answer failed: {e}")

    def _show_draft_clock_dialog(self, payload):
        game = self._game()
        if game is None:
            return
        dlg = DraftPickDialog(payload, self)
        if modal.exec_dialog(dlg) == QDialog.Accepted and dlg.picked_id:
            try:
                game._mp_answer_draft_clock(
                    payload.get("clock_id", ""),
                    payload.get("action_name", ""),
                    payload.get("answer_attr", ""),
                    payload.get("my_team_id", ""),
                    dlg.picked_id)
            except Exception as e:
                self._log_msg(f"Draft pick failed: {e}")
        else:
            self._log_msg(payload.get("expire_toast", "Draft clock expired."))

    def _show_disconnect_dialog(self, reason):
        client = self._client
        mine = bool(getattr(client, "is_successor", False))
        reply = modal.question(
            self, "Disconnected",
            f"Lost connection to the host.\n\n{reason}\n\n"
            "Your last synced state was kept, and the session can go on "
            "with someone else as host. "
            + ("You are next in line.\n\n" if mine else
               "Someone else is next in line, so waiting is usually "
               "right.\n\n")
            + "Yes = host it myself | No = wait for the new host | "
              "Cancel = stop here",
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
        game = self._game()
        if game is None:
            return
        if reply == QMessageBox.Yes:
            try:
                game._mp_promote_to_host()
            except Exception as e:
                modal.warning(
                    self, "Promote Failed",
                    f"Couldn't take over as host:\n{e}")
        elif reply == QMessageBox.No and client is not None:
            self._wait_for_new_host(client)

    def _wait_for_new_host(self, client):
        """Look for whoever took over, for two minutes, off the screen's
        thread. A timer here picks up the answer."""
        import threading
        found = {}

        def _look():
            try:
                found["welcome"] = client.watch_for_acting_host()
            except Exception as e:
                found["welcome"] = None
                found["error"] = str(e)

        self._status.setText("Looking for the new host...")
        threading.Thread(target=_look, daemon=True).start()
        timer = QTimer(self)

        def _check():
            if self._client is not client:      # left, or joined elsewhere
                timer.stop()
                return
            if "welcome" not in found:
                return
            timer.stop()
            if found["welcome"]:
                self._welcome = found["welcome"]
                self._status.setText(
                    f"Connected to the new host at {client.host_addr}")
                self._log_msg("Connected to the new host")
                self._refresh_team_combo()
            else:
                self._status.setText("No new host was found.")
                self._show_disconnect_dialog(
                    found.get("error") or "No new host answered.")

        timer.timeout.connect(_check)
        timer.start(500)

    def _promote_to_host(self, takeover):
        """Serve the session on from the last synced state. ``takeover``
        has the old host's signed handoff and the pairing code everyone
        joined with, so the others can find this host and come back."""
        game = self._game()
        if game is None:
            return
        takeover = takeover if isinstance(takeover, dict) else {}
        dlg = HostDialog(self)
        if modal.exec_dialog(dlg) != QDialog.Accepted:
            return
        cfg = dlg.get_config()
        if not cfg["name"]:
            modal.warning(self, "Host", "Enter your name.")
            return
        self._teardown_session()
        host = self._start_host(game, cfg, "promoted-host",
                                bundle=takeover.get("bundle"),
                                secret=takeover.get("secret"),
                                lineage=takeover.get("lineage") or "")
        if host is None:
            return
        self._install_notify_hook()
        self._host = host
        self._role = "host"
        self._sync_rulings_box()
        game.mp_host = host
        game.mp_client = None
        self._status.setText(
            f"Hosting (promoted) on port {host.endpoint_port} as "
            f"{cfg['name']}")
        self._show_pairing(host)
        self._start_btn.setVisible(False)
        self._ready_box.setVisible(True)
        self._host_btn.setEnabled(False)
        self._join_btn.setEnabled(False)
        self._disconnect_btn.setVisible(True)
        self._log_msg("Promoted to host")
        warning = getattr(host, "promotion_warning", "")
        if warning:
            self._log_msg(warning)

    # -- host rulings ------------------------------------------------
    def _rulings_context(self):
        game = self._game()
        gm = getattr(game, "game_manager", None) or game
        league = getattr(gm, "league", None) or getattr(
            game, "league", None)
        today = getattr(gm, "current_date", None) or getattr(
            game, "current_date", None)
        return league, today

    def _sync_rulings_box(self):
        """Show the compliance-ruling tools only on the host."""
        box = getattr(self, "_rulings_box", None)
        if box is not None:
            box.setVisible(self._role == "host")

    def _render_rulings(self):
        if not hasattr(self, "_rulings_list"):
            return
        self._sync_rulings_box()
        league, today = self._rulings_context()
        self._rulings_list.clear()
        self._ruling_rows = []
        if league is None:
            self._rulings_list.addItem("No league loaded.")
            return
        try:
            import host_rulings as _hr
            rows = _hr.audit_league_compliance(league, today)
        except Exception as e:
            self._rulings_list.addItem(f"Compliance audit failed: {e}")
            return
        self._ruling_rows = rows
        if not rows:
            self._rulings_list.addItem(
                "All clubs compliant (23-man + applicable cap ceiling).")
            return
        for r in rows:
            ruling = r.get("ruling")
            tag = (f" [EXEMPT until {ruling.get('until')}]"
                   if ruling else " [no ruling]")
            item = QListWidgetItem(
                f"{r['team']} — {r['detail']}{tag}")
            item.setData(Qt.UserRole, (r["team"], r["kind"]))
            self._rulings_list.addItem(item)

    def _on_release_club(self):
        """Host: pick a club whose GM is gone and give it back to the AI."""
        gm = self._game()
        gm = getattr(gm, "game_manager", None) or gm
        if self._role != "host" or getattr(gm, "mp_host", None) is None:
            self._log_msg("Only the host can release a club.")
            return
        names = [t.team_name for t in gm.league.teams
                 if getattr(t, "is_human_managed", False)
                 and t is not gm.user_team
                 and gm._mp_peer_session_for_team(t.team_name) is None]
        if not names:
            self._log_msg("Every club held by a GM has its GM connected.")
            return
        from PySide6.QtWidgets import QInputDialog
        from native_ui.dialogs import modal as _input
        name, ok = _input.get_item(
            self, "Release club",
            "The AI will run this club and its GM loses the seat:",
            names, 0, False)
        if ok:
            self._log_msg(gm.mp_release_club(name)[1])

    def _on_ruling(self, decision):
        if self._role != "host":
            self._log_msg("Only the host can make compliance rulings.")
            return
        item = self._rulings_list.currentItem()
        if item is None or not item.data(Qt.UserRole):
            self._log_msg("Select a compliance violation first.")
            return
        team_name, kind = item.data(Qt.UserRole)
        league, today = self._rulings_context()
        if league is None:
            return
        until = None
        if decision == "exempt_until" and today is not None:
            from datetime import timedelta
            until = today + timedelta(days=14)
        try:
            import host_rulings as _hr
            row = _hr.record_ruling(
                league, team_name, kind, decision, until=until,
                by="host", current_date=today)
        except Exception as e:
            self._log_msg(f"Ruling failed: {e}")
            return
        self._log_msg(
            f"Host ruling: {team_name} {kind} -> {decision}"
            + (f" until {row['until']}" if row.get("until") else ""))
        self._render_rulings()

    def refresh(self):
        self._poll()
        try:
            self._render_rulings()
        except Exception:
            pass
        try:
            self._render_lobby_preview()
            self._render_rail()
        except Exception:
            pass
