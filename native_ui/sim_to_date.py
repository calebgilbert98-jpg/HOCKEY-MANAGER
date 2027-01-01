"""Sim-to-date: pick a calendar date, choose who makes the decisions.

Caleb's two options, exactly:
  1. PROMPT    -- "Ask me": the sim PAUSES whenever a decision comes up
                  (a Continue blocker), the blocker dialog prompts him,
                  and once he has decided the sim resumes to the target
                  date on its own. If he closes the prompt without
                  deciding (or jumps to a screen to fix it), the run
                  stops there and a Resume button picks it back up.
  2. ASSISTANT -- "Assistant GM takes over": no prompts, no pauses. The
                  Assistant GM resolves every blocker with the game's
                  own auto_action callbacks (the same ones the blocker
                  dialog's Auto-* buttons and the headless auto-resolver
                  fire) and conservative, status-quo defaults for due
                  inbox decisions, through the real apply_* routes.
                  Everything he decided is listed in the end summary.
                  The one honest exception: a blocker with no safe
                  automatic resolution (e.g. a season-integrity stop)
                  still stops the run -- the summary names it instead
                  of simming past it silently.

Reuse, not reinvention:
  - bulk flag: season_flow.bulk_simming (career prompts/pressers behave
    as bulk, exactly like Skip Week/Month).
  - blocker source: game.get_continue_state() checked BEFORE each day,
    the run_bulk_advance contract.
  - progress/cancel: dialogs.sim_progress.run_threaded + fallback save.
  - worker notify guard: season_flow._install_worker_notify_guard.
  - prompts: main_window.show_blockers (the real blocker dialog).
  - assistant actions: blocker auto_action / secondary_action callbacks
    and GameManager.apply_*_decision / trade_negotiation declines --
    the identical routes the inbox buttons call.

The core (run_sim_to_date / resolve_blockers_as_assistant) is Qt-free
and unit-tested with fakes; the dialogs/controller below are the Qt
shell. Entry points: Calendar screen ("Sim to Date..." + future
day-detail button) and Season Flow quick actions.
"""
import queue
import threading
from dataclasses import dataclass, field
from datetime import date, timedelta

MODE_PROMPT = "prompt"
MODE_ASSISTANT = "assistant"

MODE_LABELS = {
    MODE_PROMPT: "Ask me — pause when a decision comes up",
    MODE_ASSISTANT: "Assistant GM takes over — no prompts, no pauses",
}

# Assistant GM inbox defaults, stated up front in the picker so the
# takeover is never a surprise. Status-quo-preserving: keep the
# player/staff/rights, decline incoming offers, accept fines/awards.
# Mirrors assistant_gm_delegate's published defaults -- keep in sync.
ASSISTANT_POLICY = (
    "Your Assistant GM will: decline trade offers and contract "
    "counters, extend qualifying offers (keep RFA rights), keep "
    "players instead of buying them out, re-sign staff for 2 years, "
    "match offer sheets only when the AAV fits your cap space "
    "(otherwise take the picks), accept arbitration awards and "
    "league fines, run drafts to completion (your queue first), and "
    "use the game's auto-fix for roster/cap/captaincy/meeting "
    "blockers. Every call is listed in the summary when the sim ends."
)


@dataclass
class SimToDateResult:
    target: object = None            # date the user picked
    mode: str = MODE_PROMPT
    start_date: object = None
    end_date: object = None          # game date when the segment stopped
    days_done: int = 0               # calendar days advanced (segment)
    reached: bool = False            # end_date >= target
    cancelled: bool = False
    paused_blockers: list = field(default_factory=list)  # prompt mode stop
    unresolvable: list = field(default_factory=list)     # assistant stop
    decisions: list = field(default_factory=list)        # dicts, see below
    error: object = None

    @property
    def stopped_on_decision(self):
        return bool(self.paused_blockers or self.unresolvable)


def _today(game):
    d = getattr(game, "current_date", None)
    if isinstance(d, date):
        return d
    try:
        return date.fromisoformat(str(d)[:10])
    except Exception:
        return None


def _blockers(game):
    try:
        _label, blockers = game.get_continue_state()
    except Exception:
        return []
    return [b for b in (blockers or []) if isinstance(b, dict)]


def _record(decisions, game, title, action, by="Assistant GM"):
    decisions.append({
        "date": _today(game),
        "title": str(title or "Decision"),
        "action": str(action or ""),
        "by": by,
    })


# ---------------------------------------------------------------------------
# Assistant GM: resolve blockers with the game's own machinery
# ---------------------------------------------------------------------------

def _find_inbox_message(game, blocker):
    mid = str(blocker.get("message_id") or "")
    team = getattr(game, "user_team", None)
    msgs = list(getattr(getattr(team, "inbox", None), "messages", None)
                or [])
    for m in msgs:
        if mid and str(getattr(m, "id", "") or "") == mid:
            return m
    return None


def _assistant_inbox_decision(game, msg, decisions):
    """One due inbox decision, decided the conservative way through the
    same apply_* route its inbox buttons call. Returns True when the
    decision was made (message retired), False when this type has no
    safe default."""
    at = getattr(msg, "action_type", None)
    data = getattr(msg, "action_data", None) or {}
    subject = str(getattr(msg, "subject", "") or at or "Inbox decision")
    # One-shot: never re-resolve a spent decision.
    if getattr(msg, "action_done", False):
        return True
    try:
        if at in ("trade_offer", "trade_counter"):
            neg_id = data.get("negotiation_id")
            if neg_id:
                import trade_negotiation as tn
                tn.decline_negotiation(game, neg_id)
            msg.action_done = True
            _record(decisions, game, subject,
                    "Declined the trade offer" if at == "trade_offer"
                    else "Walked away from the counter")
            return True
        if at == "contract_counter":
            _decline = getattr(game, "decline_contract_counter", None)
            if callable(_decline):
                _decline(msg)
            msg.action_done = True
            _record(decisions, game, subject,
                    "Walked away from the contract counter")
            return True
        if at == "rfa_qualifying":
            decided = data.get("decided") or {}
            for c in data.get("cards") or []:
                pid = c.get("player_id")
                if str(pid) in decided:
                    continue
                game.apply_rfa_qualifying_decision(msg, pid, True)
                _record(decisions, game, subject,
                        f"Extended qualifying offer to "
                        f"{c.get('name', 'RFA')} (kept his rights)")
            if not getattr(msg, "action_done", False):
                msg.action_done = True
            return True
        if at == "buyout_window":
            decided = data.get("decided") or {}
            for c in data.get("cards") or []:
                pid = c.get("player_id")
                if str(pid) in decided:
                    continue
                game.apply_buyout_decision(msg, pid, False)
                _record(decisions, game, subject,
                        f"Kept {c.get('name', 'player')} "
                        f"(no buyout)")
            if not getattr(msg, "action_done", False):
                msg.action_done = True
            return True
        if at == "staff_renewal":
            decided = data.get("decided") or {}
            for o in data.get("offers") or []:
                sid = o.get("staff_id")
                if str(sid) in decided:
                    continue
                game.apply_staff_renewal_decision(msg, sid, 2)
                _record(decisions, game, subject,
                        f"Re-signed {o.get('name', 'staffer')} "
                        f"({o.get('role', 'staff')}) for 2 years")
            if not getattr(msg, "action_done", False):
                msg.action_done = True
            return True
        if at == "media_fine_response":
            import media_engine
            outcome = media_engine.resolve_fine_appeal(
                game, data, "accept")
            data["outcome"] = outcome
            msg.action_data = data
            msg.action_done = True
            _record(decisions, game, subject,
                    "Accepted the league fine")
            return True
        if at == "offer_sheet_match":
            from salary_cap_system import cap_breakdown
            space = cap_breakdown(
                game.user_team, current_date=_today(game))["space"]
            fits = int(data.get("aav") or 0) <= space
            ok = game.apply_offer_sheet_match_decision(msg, fits)
            _record(decisions, game, subject,
                    "Matched the offer sheet (kept the player)" if fits
                    else "Took the picks: the offer sheet doesn't fit "
                         "the cap space")
            return bool(ok) or bool(getattr(msg, "action_done", False))
        if at == "offer_sheet_trade_alt":
            ok = game.apply_offer_sheet_trade_alt_decision(msg, False)
            _record(decisions, game, subject,
                    "Declined the sign-and-trade, took the picks")
            return bool(ok) or bool(getattr(msg, "action_done", False))
        if at == "arbitration_walkaway":
            ok = game.apply_arbitration_walkaway_decision(msg, False)
            _record(decisions, game, subject,
                    "Accepted the arbitration award (kept the player)")
            return bool(ok) or bool(getattr(msg, "action_done", False))
    except Exception as e:
        print(f"[sim_to_date] assistant inbox decision failed "
              f"({at}): {e}")
        return False
    return False


def resolve_blockers_as_assistant(game, blockers, decisions,
                                  max_rounds=5):
    """Assistant GM clears ``blockers``; returns the ones still standing.

    Primary path is the delegate lane's assistant_gm_delegate:
    plan_for says whether a safe delegate exists (and why not), and
    run_delegate executes it -- auto_actions, synthesized inbox/draft
    delegates -- returning report lines that become the summary's
    decision records. Bounded rounds with a re-check each round,
    mirroring GameManager._headless_auto_resolve_blockers. The
    hand-rolled fallback below only runs if the delegate module is
    unavailable.
    """
    try:
        import assistant_gm_delegate as _delegate
    except Exception:
        _delegate = None
    remaining = list(blockers or [])
    for _round in range(max_rounds):
        if not remaining:
            return []
        progressed = False
        for b in remaining:
            if _delegate is not None:
                title = b.get("title") or b.get("id") or "Decision"
                try:
                    plan = _delegate.plan_for(game, b)
                    if not plan.get("available"):
                        continue
                    report = _delegate.run_delegate(game, b)
                except Exception as e:
                    print(f"[sim_to_date] delegate failed "
                          f"({title}): {e}")
                    continue
                if report.get("cleared") or report.get("ok"):
                    progressed = True
                    lines = [str(x) for x in report.get("lines") or []
                             if x and not str(x).startswith(
                                 "Blocker cleared")]
                    _record(decisions, game, title,
                            "; ".join(lines[:3]) or plan.get("label"))
                continue
            title = b.get("title") or b.get("id") or "Decision"
            auto = b.get("auto_action")
            if auto:
                try:
                    label, cb = auto
                    if cb() is not False:
                        progressed = True
                        _record(decisions, game, title, label)
                    continue
                except Exception as e:
                    print(f"[sim_to_date] auto_action failed "
                          f"({title}): {e}")
                    continue
            if str(b.get("action_id") or "") == "inbox" or str(
                    b.get("id") or "").startswith("inbox_decision_"):
                msg = _find_inbox_message(game, b)
                if msg is not None and _assistant_inbox_decision(
                        game, msg, decisions):
                    progressed = True
                    continue
            secondary = b.get("secondary_action")
            if secondary:
                try:
                    label, cb = secondary
                    if cb() is not False:
                        progressed = True
                        _record(decisions, game, title, label)
                    continue
                except Exception as e:
                    print(f"[sim_to_date] secondary_action failed "
                          f"({title}): {e}")
                    continue
        remaining = _blockers(game)
        if not remaining:
            return []
        if not progressed:
            break
    return remaining


# ---------------------------------------------------------------------------
# Core loop (Qt-free)
# ---------------------------------------------------------------------------

def run_sim_to_date(game, target, mode=MODE_PROMPT, cancel_event=None,
                    progress=None, decisions=None):
    """Sim from today to ``target`` (a date). One segment: in prompt
    mode it returns at the first decision (paused_blockers set) so the
    UI can prompt and resume; in assistant mode it only returns early
    on cancel, error, or a blocker nobody can auto-clear.

    ``decisions`` is a shared list the caller keeps across resume
    segments; assistant calls append to it. Progress callback gets
    (fraction, status_text) like run_bulk_advance.
    """
    if decisions is None:
        decisions = []
    start = _today(game)
    gm = getattr(game, "game_manager", None) or game
    if getattr(gm, "mp_client", None) is not None \
            or getattr(gm, "mp_host", None) is not None:
        return SimToDateResult(
            target=target, mode=mode, start_date=start, end_date=start,
            error="In multiplayer the days move with everyone: use "
                  "Continue instead of simming to a date.")
    result = SimToDateResult(target=target, mode=mode, start_date=start,
                             end_date=start, decisions=decisions)
    if start is None or target is None or target <= start:
        result.reached = bool(start is not None and target is not None
                              and start >= target)
        return result
    total_days = (target - start).days

    from native_ui.screens.season_flow import bulk_simming
    stall = 0
    with bulk_simming(game):
        # Cap iterations like run_bulk_advance: deadline day ticks the
        # clock in 30-minute steps without moving the date.
        for _i in range(total_days + 60):
            now = _today(game)
            result.end_date = now
            if now is not None and now >= target:
                result.reached = True
                break
            if cancel_event is not None and cancel_event.is_set():
                result.cancelled = True
                break
            blockers = _blockers(game)
            if blockers:
                if mode == MODE_ASSISTANT:
                    # These calls were built for buttons, and some touch
                    # screens: they run where buttons do.
                    from native_ui.dialogs.sim_progress import on_gui_thread
                    remaining = on_gui_thread(
                        lambda: resolve_blockers_as_assistant(
                            game, blockers, decisions))
                    if remaining:
                        result.unresolvable = remaining
                        break
                else:
                    result.paused_blockers = blockers
                    break
            before = _today(game)
            game.simulate_day()
            after = _today(game)
            result.end_date = after
            if after is not None and start is not None:
                result.days_done = max(0, (after - start).days)
            if after == before:
                stall += 1
                if stall > 48:
                    result.error = (
                        "The calendar stopped advancing "
                        f"({after}); sim halted instead of spinning.")
                    break
            else:
                stall = 0
            if progress is not None:
                frac = (min(1.0, result.days_done / total_days)
                        if total_days else 1.0)
                when = after.strftime("%b %d, %Y") if after else ""
                progress(frac, f"{when} — day "
                               f"{min(result.days_done, total_days)} "
                               f"of {total_days}…")
    now = _today(game)
    result.end_date = now
    if now is not None and start is not None:
        result.days_done = max(0, (now - start).days)
    if now is not None and now >= target:
        result.reached = True
        result.paused_blockers = []
        result.unresolvable = []
    return result


def summary_lines(result, decisions):
    """Plain-language summary: headline + decision lines. Shared by the
    summary dialog and tests so the words can't drift."""
    fmt = lambda d: d.strftime("%b %d, %Y") if isinstance(d, date) \
        else str(d or "—")
    if result.error:
        head = f"Sim stopped: {result.error}"
    elif result.reached:
        head = (f"Reached {fmt(result.target)} — "
                f"{result.days_done} day"
                f"{'s' if result.days_done != 1 else ''} simmed.")
    elif result.cancelled:
        head = (f"Cancelled at {fmt(result.end_date)} "
                f"({result.days_done} of "
                f"{(result.target - result.start_date).days if result.target and result.start_date else '?'} "
                f"days toward {fmt(result.target)}).")
    elif result.unresolvable:
        names = "; ".join(str(b.get("title") or b.get("id"))
                          for b in result.unresolvable)
        head = (f"Stopped at {fmt(result.end_date)}: the Assistant GM "
                f"could not safely clear — {names}. "
                f"That one needs you; nothing was simmed past it.")
    elif result.paused_blockers:
        head = (f"Paused at {fmt(result.end_date)} — a decision is "
                f"waiting. Resolve it, then Resume to keep simming "
                f"to {fmt(result.target)}.")
    else:
        head = f"Stopped at {fmt(result.end_date)}."
    lines = []
    for d in decisions or []:
        when = fmt(d.get("date"))
        by = d.get("by") or "Assistant GM"
        lines.append(f"{when} · {by}: {d.get('action') or d.get('title')}"
                     f"  ({d.get('title')})")
    return head, lines


# ---------------------------------------------------------------------------
# Qt shell: picker dialog, summary dialog, pause/resume controller
# ---------------------------------------------------------------------------
from PySide6.QtCore import QDate, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QCalendarWidget, QDialog, QGroupBox, QHBoxLayout, QLabel,
    QPushButton, QRadioButton, QVBoxLayout,
)

from native_ui.dialogs import modal  # noqa: E402
from native_ui.theme import style_text  # noqa: E402


class SimToDateDialog(QDialog):
    """Calendar date pick + Caleb's two modes."""

    def __init__(self, parent, game, initial_date=None):
        super().__init__(parent)
        self.setWindowTitle("Sim to Date")
        self.setMinimumSize(600, 640)
        self._today = _today(game) or date.today()

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        title = QLabel("Sim to date")
        title.setObjectName("dialog-title")
        layout.addWidget(title)
        sub = QLabel(f"Today is {self._today.strftime('%A, %B %d, %Y')}. "
                     f"Pick the date to sim to:")
        style_text(sub, "muted", 13)
        layout.addWidget(sub)

        self._calendar = QCalendarWidget()
        self._calendar.setGridVisible(True)
        self._calendar.setVerticalHeaderFormat(
            QCalendarWidget.NoVerticalHeader)
        from native_ui.theme import TOKENS
        self._calendar.setStyleSheet(
            "QCalendarWidget QWidget { background: "
            f"{TOKENS['panel']}; color: {TOKENS['text']}; }}"
            "QCalendarWidget QTableView { background: "
            f"{TOKENS['panel_alt']}; alternate-background-color: "
            f"{TOKENS['panel']}; selection-background-color: "
            f"{TOKENS['accent']}; selection-color: white; }}"
            "QCalendarWidget QAbstractItemView:disabled { color: "
            f"{TOKENS['faint']}; }}")
        self._calendar.setMinimumDate(
            QDate(self._today + timedelta(days=1)))
        self._calendar.setMaximumDate(
            QDate(self._today + timedelta(days=400)))
        initial = initial_date
        if not isinstance(initial, date) or initial <= self._today:
            initial = self._today + timedelta(days=7)
        self._calendar.setSelectedDate(QDate(initial))
        self._calendar.selectionChanged.connect(self._refresh_days)
        layout.addWidget(self._calendar)

        self._days_lbl = QLabel("")
        style_text(self._days_lbl, "gold", 13, 700)
        layout.addWidget(self._days_lbl)

        mode_box = QGroupBox("When a decision comes up")
        mode_layout = QVBoxLayout(mode_box)
        self._prompt_radio = QRadioButton(MODE_LABELS[MODE_PROMPT])
        self._prompt_radio.setChecked(True)
        prompt_note = QLabel(
            "The sim stops, you get the decision prompt, and it "
            "resumes on its own once you've decided.")
        prompt_note.setWordWrap(True)
        style_text(prompt_note, "muted", 12)
        self._assistant_radio = QRadioButton(MODE_LABELS[MODE_ASSISTANT])
        assistant_note = QLabel(ASSISTANT_POLICY)
        assistant_note.setWordWrap(True)
        style_text(assistant_note, "muted", 12)
        mode_layout.addWidget(self._prompt_radio)
        mode_layout.addWidget(prompt_note)
        mode_layout.addWidget(self._assistant_radio)
        mode_layout.addWidget(assistant_note)
        layout.addWidget(mode_box)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        btn_row.addWidget(cancel)
        self._go_btn = QPushButton("Sim")
        self._go_btn.setObjectName("primary-btn")
        self._go_btn.clicked.connect(self.accept)
        btn_row.addWidget(self._go_btn)
        layout.addLayout(btn_row)
        self._refresh_days()

    def _refresh_days(self):
        target = self.selected_date()
        days = (target - self._today).days
        self._days_lbl.setText(
            f"{target.strftime('%A, %B %d, %Y')} — {days} day"
            f"{'s' if days != 1 else ''} of sim")
        self._go_btn.setText(f"Sim {days} day{'s' if days != 1 else ''} →")

    def selected_date(self):
        return self._calendar.selectedDate().toPython()

    def selected_mode(self):
        return (MODE_ASSISTANT if self._assistant_radio.isChecked()
                else MODE_PROMPT)


class SimToDateSummaryDialog(QDialog):
    """End-of-run summary: where it stopped and every decision made."""

    def __init__(self, parent, result, decisions, can_resume=False):
        super().__init__(parent)
        self.setWindowTitle("Sim to Date — Summary")
        self.setMinimumSize(620, 340)
        self.resume_requested = False

        head, lines = summary_lines(result, decisions)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        title = QLabel("Sim summary")
        title.setObjectName("dialog-title")
        layout.addWidget(title)
        head_lbl = QLabel(head)
        head_lbl.setWordWrap(True)
        style_text(head_lbl, None, 14, 700)
        layout.addWidget(head_lbl)

        dec_title = QLabel(
            f"Decisions made during the sim ({len(lines)})"
            if lines else "No decisions came up during the sim.")
        style_text(dec_title, "muted", 13, 700)
        layout.addWidget(dec_title)
        if lines:
            from PySide6.QtWidgets import QPlainTextEdit
            lst = QPlainTextEdit("\n\n".join("• " + x for x in lines))
            lst.setReadOnly(True)
            lst.setMinimumHeight(160)
            layout.addWidget(lst, 1)
        if result.stopped_on_decision:
            blockers = result.paused_blockers or result.unresolvable
            names = "\n".join(
                f"• {b.get('title') or b.get('id')}"
                + (f" — {b.get('detail')}" if b.get("detail") else "")
                for b in blockers)
            wait_lbl = QLabel("Waiting on you:\n" + names)
            wait_lbl.setWordWrap(True)
            style_text(wait_lbl, "warn2", 12)
            layout.addWidget(wait_lbl)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        if can_resume:
            resume = QPushButton(
                f"Resume sim to "
                f"{result.target.strftime('%b %d, %Y')} →")
            resume.setObjectName("primary-btn")
            resume.clicked.connect(self._resume)
            btn_row.addWidget(resume)
        close = QPushButton("Close")
        if not can_resume:
            close.setObjectName("primary-btn")
        close.clicked.connect(self.accept)
        btn_row.addWidget(close)
        layout.addLayout(btn_row)

    def _resume(self):
        self.resume_requested = True
        self.accept()


def open_sim_to_date(parent, game, main_window, initial_date=None,
                     on_finished=None):
    """Picker -> run. Returns True when a run started."""
    dlg = SimToDateDialog(parent, game, initial_date=initial_date)
    if modal.exec_dialog(dlg, "sim_to_date") != QDialog.Accepted:
        return False
    return run_sim_to_date_flow(
        parent, game, main_window, dlg.selected_date(),
        dlg.selected_mode(), on_finished=on_finished)


def resume_sim_to_date(parent, game, main_window, on_finished=None):
    """Resume a paused run stored on the main window, if any."""
    pending = getattr(main_window, "_sim_to_date_pending", None)
    if not pending:
        return False
    target, mode, decisions = pending
    if _today(game) is None or _today(game) >= target:
        main_window._sim_to_date_pending = None
        return False
    return run_sim_to_date_flow(
        parent, game, main_window, target, mode,
        decisions=decisions, on_finished=on_finished)


def run_sim_to_date_flow(parent, game, main_window, target, mode,
                         decisions=None, on_finished=None):
    """Controller: worker segments + prompt/pause/resume + summary.

    Prompt mode: segment stops on a blocker -> show_blockers prompts ->
    if cleared, next segment starts automatically; if still standing,
    the run parks as pending (Resume) with a summary. Assistant mode:
    one segment unless an unresolvable blocker stops it. Cancel (or
    X-closing the progress dialog) ends with a cancelled summary.
    """
    if getattr(main_window, "_sim_to_date_running", False):
        modal.information(parent, "Busy",
                          "A sim-to-date run is already in progress.")
        return False
    # Refuse to overlap a season-flow worker (same game object).
    sf = None
    try:
        screens = getattr(main_window, "_screens", {}) or {}
        scroll = screens.get("season_flow")
        inner = scroll.widget() if scroll is not None and hasattr(
            scroll, "widget") else None
        sf = inner
        if inner is not None and inner.is_background_sim_running():
            modal.information(
                parent, "Busy",
                "Season Flow automation is simming right now. "
                "Stop it first, then sim to a date.")
            return False
    except Exception:
        pass

    if decisions is None:
        decisions = []
    main_window._sim_to_date_running = True
    main_window._sim_to_date_pending = None
    try:
        from native_ui.dialogs.sim_progress import create_fallback_save
        create_fallback_save(game, "sim_to_date")
    except Exception:
        pass

    state = {"segments": 0, "finished": False}

    def _finish(result):
        if state["finished"]:
            return
        state["finished"] = True
        main_window._sim_to_date_running = False
        can_resume = bool(
            result.stopped_on_decision and not result.reached
            and _today(game) is not None and _today(game) < target)
        if can_resume:
            main_window._sim_to_date_pending = (target, mode, decisions)
        # Refresh whatever is behind us.
        try:
            hub = getattr(main_window, "hub", None)
            if hub is not None and hasattr(hub, "refresh"):
                hub.refresh(game)
        except Exception:
            pass
        try:
            if sf is not None:
                sf.refresh()
        except Exception:
            pass
        summary = SimToDateSummaryDialog(
            parent, result, decisions, can_resume=can_resume)
        modal.exec_dialog(summary, "sim_to_date_summary")
        if summary.resume_requested and can_resume:
            resume_sim_to_date(parent, game, main_window,
                               on_finished=on_finished)
            return
        if on_finished is not None:
            try:
                on_finished(result)
            except Exception as e:
                print(f"[sim_to_date] on_finished failed: {e}")

    def _segment():
        state["segments"] += 1
        if state["segments"] > 200:
            r = SimToDateResult(target=target, mode=mode,
                                start_date=_today(game),
                                end_date=_today(game),
                                decisions=decisions,
                                error="too many decision pauses")
            _finish(r)
            return
        from native_ui.dialogs.sim_progress import run_threaded
        from native_ui.screens.season_flow import (
            _install_worker_notify_guard)
        restore_notify = _install_worker_notify_guard(game)
        result_q = queue.Queue()
        done_fired = [False]

        def _worker(cancel_event, progress):
            result = None
            try:
                result = run_sim_to_date(
                    game, target, mode=mode,
                    cancel_event=cancel_event, progress=progress,
                    decisions=decisions)
            finally:
                result_q.put(result)
            return result

        def _on_done(cancelled, error):
            done_fired[0] = True
            try:
                restore_notify()
            except Exception:
                pass
            try:
                result = result_q.get_nowait()
            except queue.Empty:
                result = None
            if result is None:
                result = SimToDateResult(
                    target=target, mode=mode, start_date=_today(game),
                    end_date=_today(game), decisions=decisions,
                    error=str(error) if error else "sim failed")
            elif cancelled and not result.reached \
                    and not result.stopped_on_decision:
                result.cancelled = True
            _after_segment(result)

        mode_txt = ("Assistant GM" if mode == MODE_ASSISTANT
                    else "Ask me")
        dlg = run_threaded(
            parent,
            f"Sim to {target.strftime('%b %d, %Y')} — {mode_txt}",
            _worker, on_done=_on_done, status="Starting…")
        if done_fired[0]:
            return  # automation bypass: completed synchronously

        # X-close watchdog (season_flow FIX-D1 pattern): closing the
        # progress dialog behaves like Cancel; reclaim the guard and
        # finish with a cancelled summary instead of leaking state.
        def _watchdog():
            if done_fired[0] or state["finished"]:
                return
            if not getattr(dlg, "_closed", False):
                QTimer.singleShot(100, _watchdog)
                return
            try:
                dlg.cancel_event.set()
            except Exception:
                pass
            try:
                result = result_q.get_nowait()
            except queue.Empty:
                QTimer.singleShot(100, _watchdog)
                return
            done_fired[0] = True
            try:
                restore_notify()
            except Exception:
                pass
            if result is None:
                result = SimToDateResult(
                    target=target, mode=mode, start_date=_today(game),
                    end_date=_today(game), decisions=decisions,
                    cancelled=True)
            elif not result.reached and not result.stopped_on_decision:
                result.cancelled = True
            _after_segment(result)

        QTimer.singleShot(100, _watchdog)

    def _after_segment(result):
        # Prompt mode pause: prompt, then auto-resume if decided.
        if mode == MODE_PROMPT and result.paused_blockers \
                and not result.reached:
            titles = [str(b.get("title") or b.get("id"))
                      for b in result.paused_blockers]
            try:
                main_window.show_blockers(result.paused_blockers)
            except Exception as e:
                print(f"[sim_to_date] show_blockers failed: {e}")
            remaining = _blockers(game)
            if not remaining and _today(game) is not None \
                    and _today(game) < target:
                for t in titles:
                    _record(decisions, game, t,
                            "Decided at the prompt", by="You")
                _segment()
                return
            if not remaining:
                result.reached = _today(game) >= target
                result.paused_blockers = []
            else:
                result.paused_blockers = remaining
        _finish(result)

    _segment()
    return True
