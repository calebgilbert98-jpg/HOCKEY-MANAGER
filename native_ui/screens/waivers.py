"""Waivers screen: waiver wire claims, claim-priority strip, and placing
your own players on waivers.

Native port of the web UI waivers screen (web_ui/templates/waivers.html
+ web_ui/screens/waivers.py + web_ui/static/js/waivers.js). Calls the
game object DIRECTLY -- no Flask/HTTP, no command queue, no JSON.

Game methods used (all real, same as the web bridge called):
  - _claim_waiver() queues via player.user_claim_pending (host/SP)
    or routes "claim_waivers" to the host (MP client) -- never calls
    _execute_waiver_claim directly (that is the transfer primitive for
    when a claim WINS at process_waivers time)
  - game.add_news(...)                         (placement notice)
  - game.waiver_list / team.roster             (reads)
  - waiver_logic.is_waiver_eligible(p)         (exempt read)
  - waiver_logic.waiver_priority_order / waiver_priority_rank /
    waiver_priority_basis_label                 (priority strip)
  - trade_engine.clause_of(p)                  (NMC/NTC/M-NTC + injury block placement)
  - transaction_windows.check_window("waiver_place", date)
"""

from PySide6.QtWidgets import (
    QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt, QTimer

from .base import (BaseScreen, bar_panel, clear_layout, people_panel,
                   player_row_widget, soul_hero, team_accent, user_team,
                   _ovr)

from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.theme import style_text


# ---------------------------------------------------------------------------
# generic helpers
# ---------------------------------------------------------------------------


def _pid(p):
    return str(safe_call(lambda: getattr(p, "id", id(p)), "", context="waivers/get_player_id"))


def _player_name(p):
    return safe_call(lambda: getattr(p, "full_name", "?"), "?", context="waivers/get_player_name")


_POSITION_ABBR = {
    "CENTER": "C", "LEFT_WING": "LW", "RIGHT_WING": "RW",
    "LEFT_DEFENSE": "LD", "RIGHT_DEFENSE": "RD", "GOALIE": "G",
    "C": "C", "LW": "LW", "RW": "RW", "LD": "LD", "RD": "RD", "G": "G",
}


def _pos_str(p):
    pos = safe_call(lambda: getattr(p, "primary_position", ""), "", context="waivers/get_position")
    raw = getattr(pos, "value", pos)
    try:
        s = str(raw or "")
        if "." in s:
            s = s.split(".")[-1]
        return _POSITION_ABBR.get(s.strip().upper(), s.strip().upper() or "?")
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
    return safe_call(lambda: int(getattr(p, "overall", 0) or 0), 0, context="waivers/get_overall")


def _fmt_money(v):
    try:
        v = int(v or 0)
    except Exception:
        return "--"
    if v >= 1_000_000:
        return f"${v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"${v / 1_000:.0f}K"
    return f"${v:,}"


def _deadline_str(days):
    try:
        d = int(days or 0)
    except Exception:
        d = 0
    if d <= 0:
        return "Expires today"
    return f"{d} day{'s' if d != 1 else ''} left"


def _resolve_gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None), context="waivers/get_game_manager") or game


def _user_team(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.user_team, context="waivers/load_user_team")
            or safe_call(lambda: getattr(game, "user_team", None), context="waivers/get_user_team"))


def _user_league(game):
    gm = _resolve_gm(game)
    return (safe_call(lambda: gm.league, context="waivers/load_league")
            or safe_call(lambda: getattr(game, "league", None), context="waivers/get_league"))


# ---------------------------------------------------------------------------
# game-data helpers (ported from web_ui/screens/waivers.py)
# ---------------------------------------------------------------------------

def _wire(game):
    wire = safe_call(lambda: list(getattr(game, "waiver_list", None) or []), [],
                 context="waivers/load_waiver_list") or []
    wire.sort(key=lambda p: safe_call(
        lambda: int(getattr(p, "waiver_days", 0) or 0), 0,
        context="waivers/get_waiver_days"))
    return wire


def _eligible(game):
    """Roster players not already on waivers, with clause + exemption
    reads. Never raises."""
    team = _user_team(game)
    roster = safe_call(lambda: list(getattr(team, "roster", None) or []), [],
                   context="waivers/load_roster") or []
    try:
        import waiver_logic as _wl
        eligible_fn = _wl.is_waiver_eligible
    except Exception as _we:
        print(f"[waivers] waiver_logic unavailable, exemption "
              f"unknown for all: {_we}")
        eligible_fn = None
    try:
        import trade_engine as _te
        clause_fn = _te.clause_of
    except Exception:
        clause_fn = None
    out = []
    for p in roster:
        try:
            if safe_call(lambda: bool(getattr(p, "on_waivers", False)), False, context="waivers/get_on_waivers"):
                continue
            kind = ""
            if clause_fn is not None:
                try:
                    kind, _detail = clause_fn(p)
                    kind = kind or ""
                except Exception:
                    kind = ""
            exempt = None
            if eligible_fn is not None:
                try:
                    exempt = not bool(eligible_fn(p))
                except Exception:
                    exempt = None
            injured = bool(safe_call(
                lambda: getattr(p, "is_injured", False), False,
                context="waivers/get_injured"))
            # Real NHL: only an NMC blocks waiver placement/assignment;
            # an NTC/M-NTC blocks trades, not the wire (AI + MP host
            # already enforced NMC-only; this UI/backend blocked all
            # three). Injured players cannot be waived.
            if kind == "NMC":
                reason = ("NMC — clause blocks waiver "
                          "placement/assignment")
            elif injured:
                reason = "Injured — cannot be placed on waivers"
            else:
                reason = ""
            out.append({
                "player": p,
                "clause": kind,
                "nmc_block": (kind == "NMC"),
                "clause_block": kind == "NMC",
                "injured": injured,
                "block_reason": reason,
                "waiver_exempt": bool(exempt) if exempt is not None else False,
                "exempt_unknown": exempt is None,
            })
        except Exception:
            continue
    out.sort(key=lambda d: _player_ovr(d["player"]), reverse=True)
    return out


def _priority(game):
    """Claim-priority strip data: order rows, user's rank, basis label."""
    try:
        import waiver_logic as _wl
    except Exception as _we:
        print(f"[waivers] waiver priority unavailable: {_we}")
        return {"order": [], "my_rank": None,
                "basis": "waiver logic unavailable"}
    gm = _resolve_gm(game)
    league = safe_call(lambda: gm.league, context="waivers/load_league")
    if league is None:
        return {"order": [], "my_rank": None, "basis": ""}
    today = safe_call(lambda: getattr(gm, "current_date", None), context="waivers/get_current_date")
    team = _user_team(game)
    my_name = safe_call(lambda: getattr(team, "team_name", ""), "", context="waivers/get_team_name")
    rows = []
    try:
        for i, t in enumerate(_wl.waiver_priority_order(league, today) or [],
                              1):
            tname = safe_call(lambda: getattr(t, "team_name", "?"), "?", context="waivers/get_team_name")
            rows.append({"rank": i, "team": tname,
                         "is_user": bool(my_name and tname == my_name)})
    except Exception:
        pass
    rank = safe_call(lambda: _wl.waiver_priority_rank(league, team, today), context="waivers/get_priority_rank")
    basis = safe_call(lambda: _wl.waiver_priority_basis_label(league, today), "", context="waivers/get_priority_basis")
    return {"order": rows, "my_rank": rank, "basis": basis or ""}


def _mp_state(game):
    """(host, client) multiplayer objects if an MP session is active."""
    host = safe_call(lambda: getattr(game, "mp_host", None), context="waivers/get_mp_host")
    client = safe_call(lambda: getattr(game, "mp_client", None), context="waivers/get_mp_client")
    return host, client


def _mp_flag(obj, name):
    """MultiplayerClient.connected is a property; the old `client.connected()`
    called the bool, raised, and safe_call turned that into False, so a
    client's waiver claims never reached the host. Reads a property or a
    method alike."""
    value = getattr(obj, name, False)
    return bool(value() if callable(value) else value)


def _is_mp_client(game):
    """True when this machine is a non-host multiplayer client."""
    host, client = _mp_state(game)
    return (client is not None
            and host is None
            and safe_call(lambda: _mp_flag(client, "connected"), False, context="waivers/check_mp_connected"))


def _claim_waiver(game, player):
    """Submit a waiver claim to the pending-claims queue.

    Mirrors the desktop Tk UI (windows.py): the claim is QUEUED and
    resolved at the next waiver run (game_manager.process_waivers) in
    priority order -- never granted instantly. Returns (ok, message).
    Never raises.

    Multiplayer routing:
      - MP client: sends "claim_waivers" action to the host. The host
        runs GameManager._mp_claim_waivers which appends the team's name
        to player.mp_claim_teams (per-team claim tracking). Never sets
        local state -- the next STATE_SYNC refreshes the UI.
      - Host / single-player: sets player.user_claim_pending = True
        (the legacy host flag, checked only for the host's own club
        at process_waivers time).
    """
    team = _user_team(game)
    if team is None:
        return False, "No team to claim with."
    gm = _resolve_gm(game)
    # MP client: route to host, do not mutate local state.
    if _is_mp_client(game):
        _host, client = _mp_state(game)
        pid = safe_call(lambda: str(getattr(player, "id", "")), "", context="waivers/get_player_id")
        tname = safe_call(lambda: getattr(team, "team_name", ""), "", context="waivers/get_team_name")
        try:
            client.send_action("claim_waivers",
                               {"player_id": pid, "team_id": tname})
        except Exception as e:
            return False, (f"Couldn't reach the host ({e}). Nothing "
                           "changed -- try again.")
        pname = safe_call(lambda: getattr(player, "full_name", "him"), "him", context="waivers/get_player_name")
        return True, (f"Waiver claim sent for {pname}. The host will "
                      f"process it at the next waiver run in priority "
                      f"order.")
    wire = safe_call(lambda: list(getattr(game, "waiver_list", None) or []), [],
                 context="waivers/load_waiver_list") or []
    if player not in wire:
        return False, "Player is no longer on the wire."
    # No reclaiming your own waived player (MP host already refuses;
    # the SP queue accepted it and parked a pending flag that could
    # auto-fire on a later placement by another club).
    if str(safe_call(lambda: getattr(player, "team_name", ""), "",
                     context="waivers/get_player_team") or "") == \
            str(safe_call(lambda: getattr(team, "team_name", ""), "",
                          context="waivers/get_team_name") or ""):
        return False, "You can't claim your own player."
    if bool(safe_call(lambda: getattr(player, "is_injured", False),
                      False, context="waivers/get_injured")) or \
            str(safe_call(lambda: getattr(player, "ir_status", "None"),
                          "None", context="waivers/get_ir") or "None") \
            in ("IR", "LTIR"):
        return False, "Injured players cannot be claimed off waivers."
    # Roster space check (matches desktop UI).
    if len(safe_call(lambda: list(getattr(team, "roster", None) or []), [],
                    context="waivers/load_roster")
           or []) >= 23:
        return False, ("Your NHL roster is full. Release or reassign a "
                       "player before claiming from waivers.")
    # Cap space check (matches desktop UI).
    try:
        salary = int(getattr(getattr(player, "contract", None),
                             "salary", 0) or 0)
        cap = safe_call(lambda: getattr(team, "cap_space", 0), 0, context="waivers/get_cap_space") or 0
        if salary > cap:
            return False, (f"You don't have enough cap space to add "
                           f"${salary:,} in salary.")
    except Exception:
        pass
    # Already pending check (matches desktop UI).
    if safe_call(lambda: bool(getattr(player, "user_claim_pending",
                                  False)), False,
                context="waivers/get_claim_pending"):
        return True, (f"You already have a pending claim on "
                      f"{safe_call(lambda: getattr(player, 'full_name', 'him'), 'him', context='waivers/get_player_name')}. "
                      f"It will be processed in waiver priority order.")
    # Queue the claim -- do NOT call _execute_waiver_claim directly.
    # That is the transfer primitive for when a claim WINS at
    # process_waivers time. Calling it here bypasses priority
    # resolution and lets a lower-priority club steal the player.
    try:
        player.user_claim_pending = True
    except Exception as e:
        return False, f"Claim failed: {e}"
    # News entry (matches desktop UI).
    try:
        tname = safe_call(lambda: getattr(team, "team_name", ""), "", context="waivers/get_team_name")
        pname = safe_call(lambda: getattr(player, "full_name", ""), "", context="waivers/get_player_name")
        add_news = getattr(gm, "add_news", None)
        if callable(add_news) and tname and pname:
            add_news(f"{tname} submitted a waiver claim for {pname}.")
    except Exception:
        pass
    pname = safe_call(lambda: getattr(player, "full_name", "him"), "him", context="waivers/get_player_name")
    return True, (f"Waiver claim submitted for {pname}. It will be "
                  f"processed at the next waiver run in priority order -- "
                  f"a higher-priority club that also claims him gets him "
                  f"first.")


def _send_to_host(game, action, player):
    """On a multiplayer client the host makes the move. True when sent."""
    gm = _resolve_gm(game)
    if getattr(gm, "mp_host", None) is not None:
        return False
    from mp_routes import _mp_route
    return _mp_route(gm, action, {"player_id": str(getattr(player, "id", ""))})


def _place_on_waivers(game, player):
    """Place a roster player on the wire (mirrors the bridge op:
    window gate, NMC block, 2-day wire, news). Returns (ok, message)."""
    gm = _resolve_gm(game)
    team = (safe_call(lambda: gm.user_team, context="waivers/load_user_team")
            or safe_call(lambda: getattr(game, "user_team", None), context="waivers/get_user_team"))
    if team is None:
        return False, "No user team."
    # Ownership/state guards at the function root (the screen lists
    # only own roster players, but roster.py also routes here):
    # never waive another club's player, a player already on the
    # wire (clock reset), or a player not on the NHL roster.
    _roster = safe_call(lambda: list(getattr(team, "roster", None) or []),
                        [], context="waivers/load_roster") or []
    if player not in _roster:
        return False, f"{_player_name(player)} is not on your NHL roster."
    if bool(safe_call(lambda: getattr(player, "on_waivers", False),
                      False, context="waivers/get_on_waivers")):
        return False, f"{_player_name(player)} is already on waivers."
    try:
        import transaction_windows as _tw
        ok, why = _tw.check_window(
            "waiver_place", safe_call(lambda: getattr(game, "current_date",
                                                  None),
                                 context="waivers/get_current_date"))
        if not ok:
            return False, str(why or "Waiver placement window closed.")
    except Exception:
        pass
    if bool(safe_call(lambda: getattr(player, "is_injured", False),
                      False, context="waivers/get_injured")) or \
            str(safe_call(lambda: getattr(player, "ir_status", "None"),
                          "None", context="waivers/get_ir") or "None") \
            in ("IR", "LTIR"):
        return False, (f"{_player_name(player)} is injured — injured "
                       "players cannot be placed on waivers.")
    try:
        import trade_engine as _te
        kind, _detail = _te.clause_of(player)
        if kind == "NMC":  # NTC/M-NTC do not block the wire (real NHL)
            return False, (f"{_player_name(player)} has an NMC "
                           "clause — waiver placement blocked.")
    except Exception:
        pass
    if _send_to_host(game, "place_on_waivers", player):
        return True, "Sent to the host."
    try:
        player.on_waivers = True
        player.waiver_days = 2
        player.waiver_placed_by_human = True
        wire = getattr(game, "waiver_list", None)
        if wire is not None and player not in wire:
            wire.append(player)
        news = getattr(game, "add_news", None)
        if callable(news):
            news(f"{_player_name(player)} placed on waivers by "
                 f"{safe_call(lambda: getattr(team, 'team_name', 'your team'), 'your team', context='waivers/get_team_name')}.")
    except Exception as e:
        return False, f"Could not place on waivers: {e}"
    return True, ""


def _demote_exempt(game, player):
    """Waiver-exempt demote straight to the AHL (desktop waive-and-assign
    destination, web /api/roster/move mirror). Returns (ok, message)."""
    team = _user_team(game)
    if team is None:
        return False, "No user team."
    if bool(safe_call(lambda: getattr(player, "is_injured", False),
                      False, context="waivers/get_injured")) or \
            str(safe_call(lambda: getattr(player, "ir_status", "None"),
                          "None", context="waivers/get_ir") or "None") \
            in ("IR", "LTIR"):
        return False, f"{_player_name(player)} is injured — assignment blocked."
    # Root eligibility check: the screen routes only exempt players
    # here, but the function itself must never quiet-demote a
    # waiver-eligible player past the wire. Unknown = blocked.
    try:
        import waiver_logic as _wl
        if _wl.is_waiver_eligible(player):
            return False, (f"{_player_name(player)} is waiver-eligible "
                           "— he must clear waivers to be assigned.")
    except Exception as e:
        return False, f"Waiver eligibility check failed ({e}) — demotion blocked."
    # PD-21 claim-and-bury: exempt or not, a player claimed within
    # 30 days must clear re-waivers before an AHL bury.
    try:
        import exploit_rulings_pd21 as _pd21_ws
        _bury_why = _pd21_ws.claim_bury_block_reason(
            player, getattr(team, "team_name", ""),
            getattr(game, "current_date", None))
        if _bury_why:
            return False, _bury_why
    except Exception:
        pass
    try:
        import trade_engine as _te
        kind, _detail = _te.clause_of(player)
        if kind == "NMC":  # NTC/M-NTC do not block assignment
            return False, (f"{_player_name(player)} has an NMC "
                           "clause — assignment blocked.")
    except Exception:
        pass
    if _send_to_host(game, "send_to_minors", player):
        return True, "Sent to the host."
    try:
        roster = list(getattr(team, "roster", None) or [])
        if player not in roster:
            return False, "Player is no longer on your NHL roster."
        roster.remove(player)
        try:
            team.roster[:] = roster
        except Exception:
            team.roster = roster
        ahl = safe_call(lambda: list(getattr(team, "ahl_roster", None)), None, context="waivers/load_ahl_roster")
        if ahl is not None:
            ahl.append(player)
            team.ahl_roster = ahl
        try:
            player.playing_where = "AHL"
        except Exception:
            pass
        # Paper-transaction rule: stamp the assignment so he must
        # play an AHL game before recall (roster.py/MP/pipeline
        # demotions all stamp; this screen did not, so demote ->
        # claim/sign -> immediate recall cycled freely).
        try:
            import ahl_system as _ahl
            _ahl.stamp_ahl_assignment(player)
        except Exception:
            pass
        news = getattr(game, "add_news", None)
        if callable(news):
            news(f"{_player_name(player)} assigned to the AHL "
                 f"(waiver-exempt).")
    except Exception as e:
        return False, f"Could not demote: {e}"
    return True, ""


# ---------------------------------------------------------------------------
# screen
# ---------------------------------------------------------------------------

class WaiversScreen(BaseScreen):
    """Waiver wire with claims, claim-priority strip, and your own
    waiver-eligible players."""

    title = "Waivers"

    def _build_body(self):
        self._hero_host = QWidget()
        self._hero_lay = QVBoxLayout(self._hero_host)
        self._hero_lay.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self._hero_host)
        # --- claim priority strip ---
        self._prio_group = QGroupBox("Claim priority")
        prio_layout = QVBoxLayout(self._prio_group)
        self._prio_strip = QLabel("")
        self._prio_strip.setWordWrap(True)
        prio_layout.addWidget(self._prio_strip)
        self._prio_grid_w = QWidget()
        self._prio_grid = QGridLayout(self._prio_grid_w)
        self._prio_grid.setContentsMargins(0, 0, 0, 0)
        self._prio_grid.setSpacing(6)
        prio_layout.addWidget(self._prio_grid_w)
        self._layout.addWidget(self._prio_group)

        # --- wire list ---
        self._wire_group = QGroupBox("Waiver wire")
        wire_layout = QVBoxLayout(self._wire_group)
        self._wire_count = QLabel("")
        wire_layout.addWidget(self._wire_count)
        self._wire_scroll = QScrollArea()
        self._wire_scroll.setWidgetResizable(True)
        self._wire_body = QWidget()
        self._wire_rows = QVBoxLayout(self._wire_body)
        self._wire_rows.setSpacing(6)
        self._wire_rows.setAlignment(Qt.AlignTop)
        self._wire_scroll.setWidget(self._wire_body)
        wire_layout.addWidget(self._wire_scroll)
        self._layout.addWidget(self._wire_group, 1)

        # --- eligible to waive ---
        self._elig_group = QGroupBox("Place on waivers")
        elig_layout = QVBoxLayout(self._elig_group)
        self._elig_scroll = QScrollArea()
        self._elig_scroll.setWidgetResizable(True)
        self._elig_body = QWidget()
        self._elig_rows = QVBoxLayout(self._elig_body)
        self._elig_rows.setSpacing(6)
        self._elig_rows.setAlignment(Qt.AlignTop)
        self._elig_scroll.setWidget(self._elig_body)
        elig_layout.addWidget(self._elig_scroll)
        self._layout.addWidget(self._elig_group, 2)

        self._status_lbl = QLabel("")
        self._status_lbl.setWordWrap(True)
        self._layout.addWidget(self._status_lbl)

        self.refresh()

    # -- rows ---------------------------------------------------------

    def _clear_rows(self, rows):
        clear_layout(rows)

    def _make_row(self):
        row = QFrame()
        row.setObjectName("tile")
        row.setMinimumHeight(46)
        lay = QHBoxLayout(row)
        lay.setContentsMargins(10, 6, 10, 6)
        return row, lay


    @staticmethod
    def _fit_scroll_body(body, rows):
        """Scroll content must be as tall as its rows, else Qt
        overlaps them into the viewport height instead of scrolling."""
        total = 18
        for i in range(rows.count()):
            w = rows.itemAt(i).widget()
            if w is not None:
                total += max(46, w.sizeHint().height()) + 6
        body.setMinimumHeight(total)

    # -- refresh --------------------------------------------------------

    def refresh(self):
        for fn in (self._refresh_priority, self._refresh_wire,
                   self._refresh_eligible):
            try:
                fn()
            except Exception:
                pass
        try:
            self._refresh_hero()
        except Exception:
            pass

    def _refresh_hero(self):
        wire = getattr(self, "_wire_cache", [])
        elig = getattr(self, "_elig_cache", [])
        prio = getattr(self, "_prio_cache", {})
        rank = prio.get("my_rank")
        exempt = sum(1 for d in elig if d.get("waiver_exempt"))
        blocked = sum(1 for d in elig if d.get("block_reason"))
        if wire:
            best = max(wire, key=_player_ovr)
            story = (f"{_player_name(best)} ({_player_ovr(best)} OVR) "
                     f"is the best name on the wire — claims resolve "
                     f"in priority order"
                     + (f", you pick #{rank}." if rank else "."))
        else:
            story = ("The wire is clear. Your bubble players and the "
                     "best unsigned free agents are below.")
        clear_layout(self._hero_lay)
        self._hero_lay.addWidget(soul_hero(
            "The waiver wire", story,
            [("On waivers", len(wire)),
             ("Your claim rank", f"#{rank}" if rank else "—"),
             ("You can waive", len(elig) - blocked),
             ("Exempt (free demote)", exempt),
             ("Blocked", blocked)], team_accent(self.game)))

    def _people_row(self, p, caption, badge=""):
        """People-row + money/age caption; click opens the profile."""
        team = user_team(self.game)
        from native_ui.team_colors import colors
        colours = colors(getattr(team, "team_name", "") if team else "")
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(player_row_widget(
            p, colours, team=team, show_pot=False,
            on_click=lambda pl=p: self.main_window.show_player(pl)
            if self.main_window else None), 1)
        cap = QLabel(caption)
        cap.setWordWrap(True)
        style_text(cap, "muted", 12, 600)
        cap.setMinimumWidth(190)
        lay.addWidget(cap)
        return wrap, lay

    def _refresh_priority(self):
        data = _priority(self.game)
        self._prio_cache = data
        order = data.get("order") or []
        basis = data.get("basis") or ""
        rank = data.get("my_rank")
        bits = []
        if basis:
            bits.append(basis)
        if rank:
            bits.append(f"your claim rank: #{rank} of {len(order)}")
        self._prio_strip.setText(
            " · ".join(bits) if bits else "Priority order unavailable.")
        clear_layout(self._prio_grid)
        cols = 8
        for i, t in enumerate(order):
            chip = QFrame()
            chip.setObjectName("tile")
            lay = QHBoxLayout(chip)
            lay.setContentsMargins(8, 4, 8, 4)
            lbl = QLabel(f"#{t['rank']} {t['team']}"
                         + (" (you)" if t.get("is_user") else ""))
            style_text(lbl, "gold" if t.get("is_user") else "text_soft",
                       11, 800 if t.get("is_user") else 400)
            lay.addWidget(lbl)
            self._prio_grid.addWidget(chip, i // cols, i % cols)
        for c in range(cols):
            self._prio_grid.setColumnStretch(c, 1)

    def _refresh_wire(self):
        self._clear_rows(self._wire_rows)
        wire = _wire(self.game)
        self._wire_cache = wire
        self._wire_count.setText(
            f"{len(wire)} player{'s' if len(wire) != 1 else ''} on waivers")
        self._wire_scroll.setMaximumHeight(16777215)
        # Empty wire shows people/bar panels: give it the taller half.
        self._layout.setStretchFactor(self._wire_group,
                                      2 if not wire else 1)
        self._layout.setStretchFactor(self._elig_group,
                                      1 if not wire else 2)
        accent = team_accent(self.game)
        if not wire:
            # Empty wire is not a void: best unsigned bodies + who
            # would pick ahead of you if a name does hit the wire.
            league = _user_league(self.game)
            fa = sorted(list(getattr(league, "free_agents", []) or []),
                        key=_ovr, reverse=True)
            row = QWidget(); rl = QHBoxLayout(row)
            rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(8)
            rl.addWidget(people_panel(
                "Wire is clear — top free agents",
                [(pl, f"Age {getattr(pl, 'age', '?')}") for pl in fa[:4]],
                accent,
                on_click=lambda pl: self.main_window.show_player(pl)
                if self.main_window else None,
                empty="The waiver wire is empty, and no free agents "
                      "are listed either."), 1)
            order = (getattr(self, "_prio_cache", {}) or {}).get(
                "order") or []
            if order:
                rl.addWidget(bar_panel(
                    "Claim priority — first picks",
                    [(f"#{t['rank']} {t['team']}"
                      + (" (you)" if t.get("is_user") else ""),
                      len(order) - t["rank"] + 1, len(order),
                      f"#{t['rank']}") for t in order[:6]], accent), 1)
            self._wire_rows.addWidget(row)
            self._fit_scroll_body(self._wire_body, self._wire_rows)
            return
        for p in wire:
            wteam = safe_call(lambda: getattr(p, "waiver_team", ""), "", context="waivers/get_waiver_team") or ""
            caption = (f"Age {safe_call(lambda: int(getattr(p, 'age', 0) or 0), 0, context='waivers/get_age')} · "
                       f"{_fmt_money(safe_call(lambda: int(getattr(p, 'salary', 0) or 0), 0, context='waivers/get_salary'))}"
                       + (f"\nfrom {wteam}" if wteam else ""))
            row, lay = self._people_row(p, caption)
            clock = QLabel("⏱ " + _deadline_str(
                safe_call(lambda: int(getattr(p, "waiver_days", 0) or 0), 0, context="waivers/get_waiver_days")))
            style_text(clock, "warn", 12, 700)
            lay.addWidget(clock)
            btn = QPushButton("Claim")
            btn.setObjectName("primary-btn")
            btn.clicked.connect(
                lambda _c, b=btn, pl=p: self._on_claim(b, pl))
            lay.addWidget(btn)
            self._wire_rows.addWidget(row)
        self._fit_scroll_body(self._wire_body, self._wire_rows)

    def _refresh_eligible(self):
        self._clear_rows(self._elig_rows)
        elig = _eligible(self.game)
        self._elig_cache = elig
        if not elig:
            team = user_team(self.game)
            roster = sorted(list(getattr(team, "roster", []) or []),
                            key=_ovr, reverse=True)
            self._elig_rows.addWidget(people_panel(
                "Your roster",
                [(pl, "ON ROSTER") for pl in roster[:6]],
                team_accent(self.game),
                on_click=lambda pl: self.main_window.show_player(pl)
                if self.main_window else None,
                empty="No waiver-eligible players on your roster."))
            self._fit_scroll_body(self._elig_body, self._elig_rows)
            return
        for d in elig:
            p = d["player"]
            tags = f"[{d['clause']}] " if d.get("clause") else ""
            if d.get("injured"):
                tags += "[INJURED] "
            reason = d.get("block_reason") or ""
            caption = (tags
                       + f"Age {safe_call(lambda: int(getattr(p, 'age', 0) or 0), 0, context='waivers/get_age')} · "
                       f"{_fmt_money(safe_call(lambda: int(getattr(p, 'salary', 0) or 0), 0, context='waivers/get_salary'))}"
                       + (f"\n{reason}" if reason else
                          "\nexempt — demotes freely"
                          if d.get("waiver_exempt") else ""))
            row, lay = self._people_row(p, caption)
            btn = QPushButton("Demote" if d.get("waiver_exempt") else "Waive")
            if d.get("block_reason"):
                btn.setEnabled(False)
                btn.setToolTip(d["block_reason"])
            else:
                btn.clicked.connect(
                    lambda _c, b=btn, pl=p,
                           ex=d.get("waiver_exempt"): self._on_waive(b, pl, ex))
            lay.addWidget(btn)
            self._elig_rows.addWidget(row)
        self._fit_scroll_body(self._elig_body, self._elig_rows)

    # -- actions --------------------------------------------------------

    def _on_claim(self, btn, player):
        name = _player_name(player)
        btn.setEnabled(False)
        btn.setText("Claiming…")
        ok, msg = _claim_waiver(self.game, player)
        if ok:
            btn.setText("Pending ⏳")
            self._status(f"Claim submitted for {name}. ⏳ "
                         f"Processed at next waiver run in priority order.")
            if msg:
                self._status(msg)
            QTimer.singleShot(800, self.refresh)
        else:
            btn.setText("Claim")
            btn.setEnabled(True)
            self._status(f"❌ {msg}")

    def _on_waive(self, btn, player, exempt):
        name = _player_name(player)
        if exempt:
            ret = modal.question(
                self, "Demote",
                f"Send {name} to the AHL? He is waiver-exempt and "
                "clears freely.")
            if ret != QMessageBox.Yes:
                return
            btn.setEnabled(False)
            btn.setText("Sending…")
            ok, msg = _demote_exempt(self.game, player)
            if ok:
                btn.setText("Sent ✓")
                self._status(f"{name} assigned to the AHL. ✓")
                QTimer.singleShot(800, self.refresh)
            else:
                btn.setText("Demote")
                btn.setEnabled(True)
                self._status(f"❌ {msg}")
            return
        ret = modal.question(
            self, "Place on waivers",
            f"Place {name} on waivers? Other teams will have a chance "
            "to claim him (2-day wire).")
        if ret != QMessageBox.Yes:
            return
        btn.setEnabled(False)
        btn.setText("Waiving…")
        ok, msg = _place_on_waivers(self.game, player)
        if ok:
            btn.setText("On Waivers ✓")
            self._status(f"{name} placed on waivers. ✓")
            QTimer.singleShot(800, self.refresh)
        else:
            btn.setText("Waive")
            btn.setEnabled(True)
            self._status(f"❌ {msg}")

    def _status(self, text):
        self._status_lbl.setText(text)
