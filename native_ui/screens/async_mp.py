"""Async multiplayer league — native UI wiring.

Audit finding: transport + rules exist and are tested headless
(multiplayer/net_host.py signed async envelopes, net_client.
send_async_submit, multiplayer/async_bridge.AsyncHostSession,
async_mp_league.AsyncMPLeague) but had NO production caller — the
native Multiplayer screen never enabled a session, submitted, or
resolved, so the feature was unreachable.

This screen is that caller:
- Host: enable/disable the async league (deadline in hours), see the
  submission inbox, approve/reject, resolve the round, apply accepted
  trades/waiver claims/lines to the real rosters, publish the story
  digest to connected peers and open the next round. Session state
  persists in league.revolutionary_state["async_mp"] (rides saves).
- Client: submit current lines, claim a waived player, accept/reject
  a trade or withdraw a submission by id — all through the signed
  envelope transport. Acks/state/digests land in the log.
- Event routing: installs game._handle_host_event/_handle_client_event
  wrappers (chaining any existing handler) so the Multiplayer
  screen's pump delivers async events here instead of dropping them.
"""
import time

from PySide6.QtWidgets import (
    QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QLineEdit, QSpinBox, QPlainTextEdit, QGroupBox,
)
from PySide6.QtCore import QTimer

from .base import BaseScreen
from .depth_common import (gm_of, league_of, user_team_of, nhl_teams,
                           make_table, fill_table)


def _pid(p):
    return str(getattr(p, "id", "") or getattr(p, "full_name", ""))


def _lines_payload(team):
    lineup = getattr(team, "lineup", None) or {}
    lines = {}
    if isinstance(lineup, dict):
        for slot, val in lineup.items():
            if val is None:
                continue
            lines[str(slot)] = _pid(val) if not isinstance(
                val, (str, int)) else str(val)
    if not lines:
        lines = {"roster": [_pid(p) for p in
                            list(getattr(team, "roster", None) or [])]}
    return {"lines": lines}


def canonical_provider(game):
    """(teams, owners, waiver_wire, default_lines) from real state."""
    from multiplayer.async_bridge import gm_id_for_team
    gm = gm_of(game)
    human = set()
    team = user_team_of(game)
    if team is not None:
        human.add(getattr(team, "team_name", ""))
    host = getattr(gm, "mp_host", None) or getattr(game, "mp_host", None)
    if host is not None:
        try:
            for m in host.active_managers():
                if m.get("team_id"):
                    human.add(m["team_id"])
        except Exception:
            pass
    teams, owners, wire, defaults = {}, {}, [], {}
    for t in nhl_teams(game):
        name = getattr(t, "team_name", "")
        teams[name] = gm_id_for_team(name) if name in human else None
        defaults[name] = _lines_payload(t)
        for p in list(getattr(t, "roster", None) or []):
            owners[_pid(p)] = name
            if getattr(p, "on_waivers", False):
                wire.append(_pid(p))
    return teams, owners, wire, defaults


def get_or_create_session(game):
    gm = gm_of(game)
    session = getattr(gm, "_async_mp_session", None)
    if session is not None:
        return session
    from multiplayer.async_bridge import AsyncHostSession
    team = user_team_of(game)
    host_team = getattr(team, "team_name", "") if team else ""
    if not host_team:
        return None
    league = league_of(game)
    state = None
    try:
        from revolutionary_systems import async_mp_state
        state = async_mp_state(league) if league is not None else None
    except Exception:
        state = None
    provider = lambda: canonical_provider(game)  # noqa: E731
    if isinstance(state, dict) and state:
        session = AsyncHostSession.from_state(state, host_team, provider)
    else:
        session = AsyncHostSession(host_team, provider)
    gm._async_mp_session = session
    return session


def persist_session(game):
    gm = gm_of(game)
    session = getattr(gm, "_async_mp_session", None)
    league = league_of(game)
    if session is None or league is None:
        return False
    try:
        from revolutionary_systems import save_async_mp_state
        save_async_mp_state(league, session.to_state())
        return True
    except Exception:
        return False


def _keep_plan(game, plan):
    """The resolved round waits in the save until it is applied; ``None``
    when it has been."""
    league = league_of(game)
    if league is None:
        return
    from revolutionary_systems import ensure_state
    ensure_state(league)["async_mp_plan"] = plan


def _kept_plan(game):
    league = league_of(game)
    if league is None:
        return None
    from revolutionary_systems import ensure_state
    return ensure_state(league).get("async_mp_plan")


def apply_resolution(game, plan):
    """Apply accepted trades/waivers/lines to real rosters.
    Returns (applied_notes, apply_errors) for the digest."""
    notes, errors = [], []
    teams = {getattr(t, "team_name", ""): t for t in nhl_teams(game)}

    def find(pid):
        for t in teams.values():
            for p in list(getattr(t, "roster", None) or []):
                if _pid(p) == str(pid):
                    return p, t
        return None, None

    gm = gm_of(game)
    for trade in plan.get("trades") or []:
        clubs = f"{trade.get('team_id')} and {trade.get('partner_team')}"
        # The same road as a live deal: clauses, cap, retention, picks and
        # lineups are the trade engine's business.
        done, why = gm._mp_execute_mp_trade({
            "proposer_team_id": trade.get("team_id"),
            "partner_team_id": trade.get("partner_team"),
            "players_out": trade.get("give") or [],
            "players_in": trade.get("get") or [],
            "picks_out": trade.get("give_picks") or [],
            "picks_in": trade.get("get_picks") or [],
            "retention": trade.get("retention") or {},
            "pick_protection": trade.get("pick_protection") or {}})
        if done:
            notes.append(f"Trade between {clubs} completed.")
        else:
            errors.append(f"Trade between {clubs} not made: {why}")
    for claim in plan.get("waiver_claims") or []:
        club = teams.get(claim.get("team_id"))
        player, _owner = find(claim.get("player_id"))
        name = getattr(player, "full_name", claim.get("player_id"))
        if club is None:
            errors.append(f"Claim on {name}: "
                          f"{claim.get('team_id')} not found.")
            continue
        done, why = gm._mp_claim_waivers(
            {"player_id": claim.get("player_id")}, club, "")
        if done:
            notes.append(f"{claim.get('team_id')}'s claim on {name} is in; "
                         f"the wire settles it by priority.")
        else:
            errors.append(f"{claim.get('team_id')}'s claim on {name} not "
                          f"made: {why}")
    for team_name, lines in (plan.get("final_lines") or {}).items():
        team = teams.get(team_name)
        payload = lines.get("lines") if isinstance(lines, dict) else None
        if team is None or not isinstance(payload, dict):
            continue
        lineup = dict(getattr(team, "lineup", None) or {})
        changed = 0
        for slot, pid in payload.items():
            if isinstance(pid, list):
                continue
            player, owner = find(pid)
            if player is not None and owner is team:
                # Keep the representation the Lines screen saved.
                lineup[slot] = pid if isinstance(
                    lineup.get(slot), (str, int)) else player
                changed += 1
        if changed:
            team.lineup = lineup
            notes.append(f"{team_name}: {changed} line slots updated.")
    return notes, errors


class AsyncMpScreen(BaseScreen):
    title = "Async League"

    def _build_body(self):
        self._plan = None
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self._layout.addWidget(self.status)
        host_box = QGroupBox("Host — async league control")
        hl = QVBoxLayout(host_box)
        row = QHBoxLayout()
        row.addWidget(QLabel("Round deadline (hours)"))
        self.deadline = QSpinBox()
        self.deadline.setRange(1, 24 * 14)
        self.deadline.setValue(24)
        self.deadline.setToolTip(
            "How long GMs have to submit lines/trades/claims before "
            "the round can resolve. Absent GMs get caretaker lines — "
            "the league never softlocks.")
        row.addWidget(self.deadline)
        self.enable_btn = QPushButton("Enable async league")
        self.enable_btn.setObjectName("primary-btn")
        self.enable_btn.setToolTip(
            "Open an async round. Connected GMs submit from their "
            "own Async League screen; you resolve here.")
        self.enable_btn.clicked.connect(self._toggle_enable)
        row.addWidget(self.enable_btn)
        row.addStretch()
        hl.addLayout(row)
        self.inbox = make_table(
            ["ID", "Team", "Kind", "Status", "Detail"], stretch_col=4,
            tooltip="Submissions this round. Select one to approve or "
                    "reject it before resolving.")
        hl.addWidget(self.inbox, 1)
        row = QHBoxLayout()
        for label, tip, fn in (
                ("Approve selected", "Host-approve the selected "
                 "submission.", lambda: self._decide(True)),
                ("Reject selected", "Host-reject the selected "
                 "submission; it never reaches validation.",
                 lambda: self._decide(False)),
                ("Resolve round now", "Lock the inbox and resolve "
                 "trades, waiver claims and lines in league order "
                 "(early resolve; deadline ignored).", self._resolve),
                ("Apply + publish digest", "Move accepted players on "
                 "the real rosters, broadcast the story digest and "
                 "open the next round. Sim the day with Continue.",
                 self._apply_publish)):
            btn = QPushButton(label)
            btn.setToolTip(tip)
            btn.clicked.connect(fn)
            row.addWidget(btn)
            if label.startswith("Apply"):
                self.apply_btn = btn
                btn.setEnabled(False)
        hl.addLayout(row)
        self._layout.addWidget(host_box, 1)
        # Host controls: hidden on a client (refresh), and each handler
        # refuses there too.
        self._host_box = host_box
        client_box = QGroupBox("My submissions")
        cl = QVBoxLayout(client_box)
        row = QHBoxLayout()
        submit_lines = QPushButton("Submit my lines")
        submit_lines.setObjectName("primary-btn")
        submit_lines.setToolTip(
            "Send your current Lines-screen lineup as this round's "
            "submission (host: recorded directly; client: signed "
            "envelope to the host).")
        submit_lines.clicked.connect(self._submit_lines)
        row.addWidget(submit_lines)
        self.waiver_combo = QComboBox()
        self.waiver_combo.setToolTip("Players currently on waivers.")
        row.addWidget(self.waiver_combo, 1)
        claim = QPushButton("Claim")
        claim.clicked.connect(self._claim_waiver)
        row.addWidget(claim)
        cl.addLayout(row)
        row = QHBoxLayout()
        self.sub_id = QLineEdit()
        self.sub_id.setPlaceholderText("Submission ID (e.g. sub-0003)")
        self.sub_id.setToolTip(
            "For trade consent / withdraw: the ID from the host's "
            "inbox or your ack.")
        row.addWidget(self.sub_id, 1)
        for label, kind in (("Accept trade", "trade_accept"),
                            ("Reject trade", "trade_reject"),
                            ("Withdraw", "withdraw")):
            btn = QPushButton(label)
            btn.clicked.connect(
                lambda _c=False, k=kind: self._consent(k))
            row.addWidget(btn)
        cl.addLayout(row)
        self._layout.addWidget(client_box)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setToolTip("Acks, digests and resolution notes.")
        self._layout.addWidget(self.log, 1)
        self._install_handlers()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._pump)
        self._timer.start(1500)
        self.refresh()

    # -- event routing ------------------------------------------------------
    def _install_handlers(self):
        game = self.game
        if getattr(game, "_async_mp_handlers_installed", False):
            return
        prev_host = getattr(game, "_handle_host_event", None)
        prev_client = getattr(game, "_handle_client_event", None)

        def host_event(kind, payload):
            if kind == "async_submit":
                self._on_async_submit(payload or {})
                return
            if callable(prev_host):
                prev_host(kind, payload)

        def client_event(kind, payload):
            if kind in ("async_ack", "async_state", "async_digest"):
                self._log(f"{kind}: {payload}")
                self.refresh()
                return
            if callable(prev_client):
                prev_client(kind, payload)

        game._handle_host_event = host_event
        game._handle_client_event = client_event
        game._async_mp_handlers_installed = True

    def _is_client(self):
        """True on a multiplayer client machine. The host and a local
        career run the async league; a client only submits."""
        gm = gm_of(self.game)
        return (getattr(gm, "mp_client", None) is not None
                and getattr(gm, "mp_host", None) is None)

    def _client_refused(self):
        if self._is_client():
            self._log("Only the host runs the async league. Submit "
                      "from My submissions below.")
            return True
        return False

    def _pump(self):
        gm = gm_of(self.game)
        host = getattr(gm, "mp_host", None)
        client = getattr(gm, "mp_client", None)
        # poll_events drains the queue, so one failing handler used to
        # drop every event behind it. Each event gets its own try.
        if host is not None:
            source, handle = host, self.game._handle_host_event
        elif client is not None:
            source, handle = client, self.game._handle_client_event
        else:
            return
        try:
            events = list(source.poll_events())
        except Exception as e:
            self._log(f"event pump: {e}")
            return
        for kind, payload in events:
            try:
                handle(kind, payload)
            except Exception as e:
                self._log(f"event pump ({kind}): {e}")

    def _on_async_submit(self, payload):
        session = get_or_create_session(self.game)
        if session is None:
            self._log("Async submission received but no host club.")
            return
        ack = session.submit(
            payload.get("team_id", ""),
            payload.get("submission_kind", ""),
            payload.get("payload") or {},
            version=payload.get("version", 1),
            client_submission_id=payload.get("client_submission_id", ""))
        persist_session(self.game)
        host = getattr(gm_of(self.game), "mp_host", None)
        if host is not None and payload.get("client_id"):
            try:
                host.send_async_ack(payload["client_id"], ack)
            except Exception as e:
                self._log(f"ack send failed: {e}")
        self._log(f"Submission from {payload.get('team_id')}: "
                  f"{ack.get('status')} — {ack.get('detail', '')}")
        self.refresh()

    # -- host actions ---------------------------------------------------------
    def _toggle_enable(self):
        if self._client_refused():
            return
        session = get_or_create_session(self.game)
        if session is None:
            self._log("Start a career first — the host needs a club.")
            return
        if session.enabled:
            session.disable()
            self._log("Async league disabled. Submissions are closed; "
                      "the round state is kept.")
        else:
            summary = session.enable(
                deadline_hours=float(self.deadline.value()))
            self._log(f"Async league enabled — round "
                      f"{summary.get('round_id')} open, deadline in "
                      f"{self.deadline.value()}h.")
        persist_session(self.game)
        self.refresh()

    def _selected_submission(self):
        row = self.inbox.currentRow()
        item = self.inbox.item(row, 0) if row >= 0 else None
        return item.text() if item else ""

    def _decide(self, approve):
        if self._client_refused():
            return
        session = get_or_create_session(self.game)
        sub_id = self._selected_submission()
        if session is None or not sub_id:
            self._log("Select a submission in the inbox first.")
            return
        result = session.host_decide(sub_id, approve)
        persist_session(self.game)
        self._log(result.get("detail", ""))
        self.refresh()

    def _resolve(self):
        if self._client_refused():
            return
        session = get_or_create_session(self.game)
        if session is None:
            return
        try:
            self._plan = session.resolve(force=True)
        except Exception as e:
            self._log(f"Resolve failed: {e}")
            return
        persist_session(self.game)
        _keep_plan(self.game, self._plan)
        report = self._plan.get("report") or {}
        self._log(
            f"Round {report.get('round_id')} resolved: "
            f"{len(report.get('accepted') or [])} accepted, "
            f"{len(report.get('rejected') or [])} rejected, "
            f"caretaker/auto lines: "
            f"{len(self._plan.get('caretaker_teams') or [])} club(s). "
            "Review, then Apply + publish digest.")
        self.apply_btn.setEnabled(True)
        self.refresh()

    def _apply_publish(self):
        if self._client_refused():
            return
        session = get_or_create_session(self.game)
        plan = self._plan or _kept_plan(self.game)
        if session is None or plan is None:
            self._log("Resolve the round first.")
            return
        # Spent before anything moves: a round is never applied twice.
        self._plan = None
        _keep_plan(self.game, None)
        notes, errors = apply_resolution(self.game, plan)
        for n in notes:
            self._log("Applied: " + n)
        try:
            digest = session.finish_round([], apply_errors=errors)
        except Exception as e:
            self._log(f"Digest failed: {e}")
            return
        persist_session(self.game)
        host = getattr(gm_of(self.game), "mp_host", None)
        reached = 0
        if host is not None:
            try:
                reached = host.broadcast_async_digest(digest)
            except Exception as e:
                self._log(f"Digest broadcast failed: {e}")
        self._log(f"Digest published to {reached} peer(s): "
                  f"{digest.get('headline', '')} "
                  "Next round is open — sim the day with Continue.")
        self._plan = None
        self.apply_btn.setEnabled(False)
        self.refresh()

    # -- client / own submissions ---------------------------------------------
    def _submit(self, kind, payload):
        gm = gm_of(self.game)
        client = getattr(gm, "mp_client", None)
        team = user_team_of(self.game)
        if client is not None:
            try:
                sub_id = client.send_async_submit(kind, payload)
                self._log(f"Sent {kind} to host (client id {sub_id}); "
                          "watch for the ack.")
            except Exception as e:
                self._log(f"Submit failed: {e}")
            return
        session = get_or_create_session(self.game)
        if session is None or team is None:
            self._log("Start a career (or join a host) first.")
            return
        ack = session.submit(getattr(team, "team_name", ""), kind, payload)
        persist_session(self.game)
        self._log(f"{kind}: {ack.get('status')} — "
                  f"{ack.get('detail', '')}")
        self.refresh()

    def _submit_lines(self):
        team = user_team_of(self.game)
        if team is None:
            self._log("Start a career first.")
            return
        self._submit("lines", _lines_payload(team))

    def _claim_waiver(self):
        pid = self.waiver_combo.currentData()
        if not pid:
            self._log("No player on waivers to claim.")
            return
        self._submit("waiver_claim", {"player_id": str(pid)})

    def _consent(self, kind):
        sub_id = self.sub_id.text().strip()
        if not sub_id:
            self._log("Enter the submission ID first.")
            return
        self._submit(kind, {"submission_id": sub_id})

    def _log(self, msg):
        self.log.appendPlainText(
            f"[{time.strftime('%H:%M:%S')}] {msg}")

    def refresh(self):
        gm = gm_of(self.game)
        host = getattr(gm, "mp_host", None)
        client = getattr(gm, "mp_client", None)
        try:
            self._host_box.setVisible(not self._is_client())
        except Exception:
            pass
        self.apply_btn.setEnabled(
            bool(self._plan or _kept_plan(self.game)))
        team = user_team_of(self.game)
        role = ("hosting" if host is not None else
                "connected as client" if client is not None else
                "local (host controls work; connect via Multiplayer "
                "to bring in other GMs)")
        session = get_or_create_session(self.game) if team else None
        if session is None:
            self.status.setText(
                "Start a career first. Then enable the async league "
                "here, or join a host from the Multiplayer screen and "
                "submit from this screen.")
            fill_table(self.inbox, [])
        else:
            summary = session.summary(
                for_team=getattr(team, "team_name", ""))
            self.status.setText(
                f"{getattr(team, 'team_name', '')} · {role} · async "
                f"league {'ENABLED' if session.enabled else 'disabled'}"
                f" · round {summary.get('round_id')} "
                f"({summary.get('round_state')}) · "
                f"{len(summary.get('inbox') or [])} submission(s).")
            self.enable_btn.setText(
                "Disable async league" if session.enabled
                else "Enable async league")
            fill_table(self.inbox, [
                [s.get("submission_id", ""), s.get("team_id", ""),
                 s.get("kind", ""), s.get("status", ""),
                 s.get("detail") or s.get("reason") or ""]
                for s in summary.get("inbox") or []])
        self.waiver_combo.clear()
        for t in nhl_teams(self.game):
            for p in list(getattr(t, "roster", None) or []):
                if getattr(p, "on_waivers", False):
                    self.waiver_combo.addItem(
                        f"{getattr(p, 'full_name', '?')} "
                        f"({getattr(t, 'team_name', '')})", _pid(p))
        if not self.waiver_combo.count():
            self.waiver_combo.addItem("Nobody on waivers", None)
