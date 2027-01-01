"""Save / Load screen: real in-page save management -- web parity.

Replicates web_ui/screens/save.py:
- Save button with a name input (Enter in the field = save)
- Save slots list with Load / Delete / Rename / Properties per row;
  double-clicking a row asks the same question as Load
- Quick-save slots 1-6 (desktop _quick_save_to_slot parity)
- Autosave card: wired (fresh-audit fix2 lane B). GameManager.
  simulate_day() calls GameSaveManager.autosave_game_day() after the
  date actually advances; frequency counts GAME days, settings
  (enabled/frequency/last game date) persist in
  saves/autosave_settings.json, newest 3 autosaves are kept, and
  autosave pauses during bulk sim (catches up on the next normal
  advance). The legacy real-time autosave() remains Tk-only.
- Export: copy a .hm file out via a save dialog
- Import: copy a .hm file in via an open dialog
- Ctrl+S = quick-save (shortcut scoped to this screen; uses the newest
  occupied slot, else the first empty one)
- Properties dialog per save

Calls GameSaveManager directly on the game object (no HTTP, no queue).
Saving and loading run on a worker thread behind a modal notice: nothing
can be clicked, and the multiplayer pump and Continue wait until it is done.
"""
import contextlib
import os
import re
import shutil

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QFrame, QScrollArea, QComboBox, QLineEdit, QDialog,
    QFormLayout, QDialogButtonBox, QFileDialog, QMessageBox, QInputDialog,
    QCheckBox,
    QHeaderView, QAbstractItemView, QGridLayout, QApplication,
)
import importlib  # R18: deferred Tk-module imports use importlib.import_module
                  # (invisible to PyInstaller's static analysis).
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut

from .base import BaseScreen, clear_layout

from native_ui.safe import safe_call
from native_ui.dialogs import modal
from native_ui.user_errors import clean_engine_message, log_and_friendly
from native_ui.theme import TOKENS, style_text


def _save_manager(game):
    """GameSaveManager behind the live app (app or game_manager). Web parity
    with bridge._web_save_manager."""
    for fn in (lambda: getattr(game, "save_manager", None),
               lambda: getattr(getattr(game, "game_manager", None),
                               "save_manager", None)):
        sm = safe_call(fn, context="save/get_save_manager")
        if sm is not None:
            return sm
    return None


def _saves_dir(sm):
    """Real saves directory. Web parity with bridge._web_saves_dir."""
    d = getattr(sm, "save_directory", "saves") or "saves"
    return os.path.realpath(d)


def _gm(game):
    """Game manager behind the app, for team/date reads."""
    return getattr(game, "game_manager", None) or game


def _sanitize_name(name):
    """User save name -> 'name.hm'; empty -> None (engine default).
    Web parity with bridge._web_save_filename."""
    name = re.sub(r"[^\w\s\-]", "", str(name or "")).strip()
    name = re.sub(r"\s+", "_", name).strip("_")[:48]
    if not name:
        return None
    if not name.lower().endswith(".hm"):
        name += ".hm"
    return name


def _resolve_save_id(sm, save_id):
    """Resolve a save reference to a real path inside the saves dir.

    Accepts every shape callers actually produce (beta11 lane J root
    cause of "Save file not found" from the setup Load tab): a
    saves-relative id ("Boston.hm", "fallback/x.hm"), the
    get_save_files() filepath ("saves/Boston.hm" relative, or absolute
    since the saves dir was anchored), or a bare filename. The old
    version joined the base onto "saves/Boston.hm" and looked in
    saves/saves/ -- setup-screen loads could never succeed. Anything
    escaping the saves directory still returns None."""
    if sm is None or not save_id:
        return None
    base = _saves_dir(sm)
    raw = str(save_id)
    candidates = []
    if os.path.isabs(raw):
        candidates.append(raw)
    else:
        candidates.append(os.path.join(base, raw))
        # "saves/<file>" (cwd-relative filepath from get_save_files)
        parts = raw.replace("\\", "/").split("/")
        if len(parts) > 1 and parts[0] == os.path.basename(base):
            candidates.append(os.path.join(base, *parts[1:]))
        candidates.append(os.path.join(os.getcwd(), raw))
        # Basename fallback ONLY for a bare filename: with a
        # directory in the reference, falling back to a same-named
        # file elsewhere loaded the WRONG save silently.
        if "/" not in raw.replace("\\", "/"):
            candidates.append(os.path.join(base, os.path.basename(raw)))
    for cand0 in candidates:
        cand = os.path.realpath(cand0)
        if cand == base or not cand.startswith(base + os.sep):
            continue
        if os.path.isfile(cand):
            return cand
    return None


def discover_saves(sm):
    """Save rows for Load UIs, newest first, de-cluttered.

    get_save_files() also scans fallback/ + QuickSaves/, so seven
    fallback_continue snapshots buried the player's real saves (and
    were the only rows after a session that never pressed Save).
    Manual/autosave files list individually; quick-saves keep their
    own slot grid elsewhere; fallback snapshots collapse to the
    single newest, labelled as the Continue snapshot it is.
    Returns (rows, saves_dir, error_str)."""
    base = _saves_dir(sm) if sm is not None else ""
    if sm is None:
        return [], base, "Save system unavailable."
    try:
        files = sm.get_save_files() or []
    except Exception as e:
        return [], base, log_and_friendly(
            e, "Couldn't read the saves folder",
            "save/list").split("\n")[0]
    rows, fallback = [], []
    for f in files:
        if not isinstance(f, dict):
            continue
        fp = str(f.get("filepath", "") or "")
        cat = str(f.get("category", "General") or "General")
        name = str(f.get("filename", "") or os.path.basename(fp))
        if cat == "QuickSaves" or "QuickSaves" in fp:
            continue
        row = dict(f)
        row["id"] = os.path.relpath(fp, base) if fp else name
        if cat == "fallback" or name.startswith("fallback_"):
            fallback.append(row)
        else:
            rows.append(row)
    if fallback:
        # Don't trust scan order: newest by mtime wins.
        def _mtime(r):
            m = r.get("modified")
            return m.timestamp() if hasattr(m, "timestamp") else 0
        newest = max(fallback, key=_mtime)
        newest["label"] = "Continue snapshot (auto, before last sim)"
        rows.append(newest)
    # Lane B: Team/Game date must be real, not the stat-only scan's
    # "Unknown". Sidecar first; a legacy save decodes once and the
    # result is cached to its sidecar (see save_load_system).
    for row in rows:
        if row.get("team") not in (None, "", "Unknown") and \
                row.get("game_date") not in (None, "", "Unknown"):
            continue
        fp = str(row.get("filepath", "") or "")
        if not fp or not os.path.isfile(fp):
            continue
        try:
            from save_load_system import cached_save_metadata
            meta = cached_save_metadata(fp) or {}
        except Exception:
            meta = {}
        if meta.get("user_team"):
            row["team"] = meta["user_team"]
        if meta.get("game_date"):
            row["game_date"] = meta["game_date"]
        if meta.get("description") and not row.get("description"):
            row["description"] = meta["description"]
    rows.sort(key=lambda r: (r["modified"].timestamp()
                             if hasattr(r.get("modified"), "timestamp")
                             else 0), reverse=True)
    return rows, base, ""


@contextlib.contextmanager
def _suppress_tk_popups():
    """Silence tkinter.messagebox during save/load (web parity with
    bridge._web_suppress_tk_popups): failures report in-page, never as
    hidden Tk popups in the Qt process."""
    try:
        _mb = importlib.import_module("tkinter.messagebox")
    except Exception:
        yield
        return
    _o = (_mb.showerror, _mb.showinfo, _mb.showwarning)
    _mb.showerror = lambda *a, **k: None
    _mb.showinfo = lambda *a, **k: None
    _mb.showwarning = lambda *a, **k: None
    try:
        yield
    finally:
        _mb.showerror, _mb.showinfo, _mb.showwarning = _o


def _fmt_size(size_kb):
    try:
        kb = int(size_kb or 0)
    except Exception:
        return "—"
    if kb >= 1024:
        return f"{kb / 1024:.1f} MB"
    return f"{kb} KB"


_AUTOSAVE_FREQS = [
    ("Every game day", 1),
    ("Every 7 game days", 7),
    ("Every 14 game days", 14),
    ("Every 30 game days", 30),
]

# Fresh-audit fix2 lane B: native autosave IS wired -- game-day hook
# in GameManager.simulate_day + persisted settings in
# GameSaveManager, proven by qa_fresh_fix2_laneB/test_lane_b.py
# (simulated day advance writes autosave_<game-date>.hm; settings
# survive a fresh GameSaveManager). One flag still drives every
# autosave label/control so unwiring can never leave lying UI.
_AUTOSAVE_WIRED = True
_AUTOSAVE_OFF_TEXT = (
    "Autosave is not available in this build yet — no automatic "
    "saves are written. Use Save / quick-save; the last few days' "
    "fallback saves still protect against crashes.")


class SaveScreen(BaseScreen):
    title = "Save"

    def _build_body(self):
        self._sm = None
        self._rows = []          # list of save dicts backing the table
        self._quick_slots = []   # slot dicts backing the grid

        # --- current game header (web /api/save parity) ---
        info = QFrame()
        info.setObjectName("tile")
        il = QHBoxLayout(info)
        self._info_team = QLabel("")
        self._info_team.setObjectName("tile-title")
        self._info_date = QLabel("")
        style_text(self._info_date, "muted")
        il.addWidget(self._info_team, 1)
        il.addWidget(self._info_date)
        self._layout.addWidget(info)

        # --- save row: name input + Save button (Enter = save) ---
        save_row = QFrame()
        save_row.setObjectName("tile")
        sl = QVBoxLayout(save_row)
        sl.addWidget(self._section("Save game"))
        name_row = QHBoxLayout()
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText(
            "Save name (optional -- blank uses the default name)")
        self._name_edit.returnPressed.connect(self.do_save)
        name_row.addWidget(self._name_edit, 1)
        self._save_btn = QPushButton("Save Game")
        self._save_btn.setObjectName("primary-btn")
        self._save_btn.setCursor(Qt.PointingHandCursor)
        self._save_btn.clicked.connect(self.do_save)
        name_row.addWidget(self._save_btn)
        sl.addLayout(name_row)
        self._status = QLabel("")
        style_text(self._status, "muted", 12)
        sl.addWidget(self._status)
        self._layout.addWidget(save_row)

        # --- save slots table ---
        list_card = QFrame()
        list_card.setObjectName("tile")
        ll = QVBoxLayout(list_card)
        hdr = QHBoxLayout()
        hdr.addWidget(self._section("Saved games"))
        hdr.addStretch()
        self._save_count = QLabel("")
        style_text(self._save_count, "muted")
        hdr.addWidget(self._save_count)
        ll.addLayout(hdr)
        self._table = QTableWidget()
        self._table.setColumnCount(7)
        self._table.setHorizontalHeaderLabels(
            ["File", "Team", "Game date", "Modified", "Size", "Type",
             "Actions"])
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        # File stretches; every other column (incl. Actions, whose
        # "Properties" button used to truncate) sizes to content.
        _hdr = self._table.horizontalHeader()
        _hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        _hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        self._table.verticalHeader().setVisible(False)
        # Action buttons/badge were clipped by the default row
        # height; give cell widgets room.
        self._table.verticalHeader().setDefaultSectionSize(40)
        # double-click a row = immediate load, no confirm
        self._table.cellDoubleClicked.connect(self._on_row_double_clicked)
        ll.addWidget(self._table)
        self._auto_line = QLabel("")
        style_text(self._auto_line, "muted", 12)
        ll.addWidget(self._auto_line)
        self._layout.addWidget(list_card, 1)

        # --- quick-save slots ---
        qs_card = QFrame()
        qs_card.setObjectName("tile")
        ql = QVBoxLayout(qs_card)
        ql.addWidget(self._section("Quick saves"))
        self._qs_grid = QGridLayout()
        self._qs_grid.setSpacing(10)
        ql.addLayout(self._qs_grid)
        self._layout.addWidget(qs_card)

        # --- autosave + import ---
        bottom = QHBoxLayout()
        auto_card = QFrame()
        auto_card.setObjectName("tile")
        al = QVBoxLayout(auto_card)
        al.addWidget(self._section("Autosave"))
        self._auto_status = QLabel("")
        style_text(self._auto_status, "muted", 12)
        al.addWidget(self._auto_status)
        self._auto_enabled = QCheckBox("Enable autosave")
        al.addWidget(self._auto_enabled)
        af_row = QHBoxLayout()
        self._auto_freq = QComboBox()
        for label, days in _AUTOSAVE_FREQS:
            self._auto_freq.addItem(label, days)
        af_row.addWidget(self._auto_freq, 1)
        self._auto_btn = QPushButton("Save autosave settings")
        self._auto_btn.setCursor(Qt.PointingHandCursor)
        self._auto_btn.clicked.connect(self.do_autosave_config)
        af_row.addWidget(self._auto_btn)
        al.addLayout(af_row)
        self._auto_note = QLabel("")
        style_text(self._auto_note, "muted", 12)
        self._auto_note.setWordWrap(True)
        al.addWidget(self._auto_note)
        if not _AUTOSAVE_WIRED:
            # Honest dead-UI removal: controls disabled, reason shown.
            self._auto_enabled.setEnabled(False)
            self._auto_freq.setEnabled(False)
            self._auto_btn.setEnabled(False)
            self._auto_status.setText("Currently: Off (not wired)")
            self._auto_note.setText(_AUTOSAVE_OFF_TEXT)
        bottom.addWidget(auto_card, 1)

        imp_card = QFrame()
        imp_card.setObjectName("tile")
        il2 = QVBoxLayout(imp_card)
        il2.addWidget(self._section("Import save"))
        il2.addWidget(QLabel("Import copies a .hm file from your computer "
                             "into the saves folder."),
                      )
        imp_row = QHBoxLayout()
        self._imp_btn = QPushButton("Choose .hm file…")
        self._imp_btn.setCursor(Qt.PointingHandCursor)
        self._imp_btn.clicked.connect(self.do_import)
        imp_row.addWidget(self._imp_btn)
        imp_row.addStretch()
        il2.addLayout(imp_row)
        self._imp_note = QLabel("")
        style_text(self._imp_note, "muted", 12)
        il2.addWidget(self._imp_note)
        bottom.addWidget(imp_card, 1)
        self._layout.addLayout(bottom)

        # --- Ctrl+S = quick-save (scoped to this screen) ---
        self._qs_shortcut = QShortcut(QKeySequence("Ctrl+S"), self)
        self._qs_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self._qs_shortcut.activated.connect(self.do_ctrl_s_quicksave)

        self.refresh()

    @staticmethod
    def _section(text):
        lab = QLabel(text)
        lab.setObjectName("section-header")
        return lab

    # ------------------------------------------------------------------
    # data loading
    # ------------------------------------------------------------------
    def refresh(self):
        self._sm = _save_manager(self.game)
        self._load_header()
        self._load_saves()
        self._load_quick_slots()
        self._load_autosave()

    def _load_header(self):
        gm = _gm(self.game)
        cur = safe_call(lambda: getattr(gm, "current_date", None),
                        context="save/get_current_date")
        date_str = safe_call(lambda: cur.strftime("%B %d, %Y"),
                             context="save/format_date") if cur else None
        team = safe_call(lambda: getattr(getattr(self.game, "user_team", None),
                                         "team_name", None),
                         context="save/get_team_name")
        self._info_team.setText(team or "No team")
        self._info_date.setText(date_str or "")

    def _load_saves(self):
        """Rebuild the save table (web /api/save/list parity)."""
        self._rows = []
        sm = self._sm
        if sm is not None:
            try:
                base = _saves_dir(sm)
                # Lane J discovery: fallback snapshots collapse to one
                # labelled Continue row; quick-saves have their own grid.
                files, _base2, _err = discover_saves(sm)
                for f in files:
                    try:
                        if not isinstance(f, dict):
                            continue
                        fp = f.get("filepath", "") or ""
                        rel = os.path.relpath(fp, base) if fp else ""
                        mod = f.get("modified")
                        mod_s = (mod.strftime("%Y-%m-%d %H:%M")
                                 if hasattr(mod, "strftime")
                                 else str(mod or ""))
                        self._rows.append({
                            "id": rel,
                            # Real filename stays the filename (confirm
                            # dialogs name the file they load); the
                            # discovery label is display-only.
                            "filename": str(f.get("filename", "") or ""),
                            "label": str(f.get("label", "") or ""),
                            "team": str(f.get("team", "Unknown") or "Unknown"),
                            "game_date": str(f.get("game_date", "Unknown")
                                             or "Unknown"),
                            "modified": mod_s,
                            "size_kb": int((f.get("size") or 0) // 1024),
                            "is_autosave": bool(f.get("is_autosave")),
                            "category": str(f.get("category", "General")
                                            or "General"),
                            "description": str(f.get("description", "") or ""),
                        })
                    except Exception:
                        continue
            except Exception:
                pass
        self._rows.sort(key=lambda r: r["modified"], reverse=True)

        t = self._table
        t.setRowCount(0)
        t.setRowCount(len(self._rows))
        for i, s in enumerate(self._rows):
            t.setItem(i, 0, QTableWidgetItem(
                s.get("label") or s["filename"]))
            t.setItem(i, 1, QTableWidgetItem(s["team"]))
            t.setItem(i, 2, QTableWidgetItem(s["game_date"]))
            t.setItem(i, 3, QTableWidgetItem(s["modified"]))
            t.setItem(i, 4, QTableWidgetItem(_fmt_size(s["size_kb"])))
            badge = QLabel("Auto" if s["is_autosave"] else "MANUAL")
            badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet(
                "font-size: 11px; font-weight: 800; padding: 3px 8px; "
                f"border-radius: 4px; background-color: %s; color: {TOKENS['bg']};"
                % (TOKENS["gold"] if s["is_autosave"] else TOKENS["accent"]))
            t.setCellWidget(i, 5, badge)
            t.setCellWidget(i, 6, self._action_buttons(i))
        self._save_count.setText(
            f"({len(self._rows)})" if self._rows else "")

        auto = self._autosave_info()
        if not _AUTOSAVE_WIRED:
            self._auto_line.setText(
                "Autosave: Off — not available in this build yet "
                "(manual, quick and fallback saves only)")
        else:
            self._auto_line.setText(
                ("Autosave: On (every %s game days)%s" % (
                    auto.get("frequency_days") or "?",
                    (" · last at game date " + auto["last"])
                    if auto.get("last") else " · none yet"))
                if auto.get("enabled") else "Autosave: Off")

    def _autosave_info(self):
        sm = self._sm
        if sm is None:
            return {"enabled": False}
        last_auto = safe_call(lambda: sm.last_autosave_game_date,
                                context="save/get_last_autosave_game_date")
        return {
            "enabled": bool(safe_call(lambda: sm.autosave_enabled, False,
                                      context="save/get_autosave_enabled")),
            "frequency_days": int(safe_call(lambda: sm.autosave_frequency, 0,
                                            context="save/get_autosave_frequency")
                                  or 0),
            "last": (last_auto.strftime("%Y-%m-%d")
                     if hasattr(last_auto, "strftime") else None),
        }

    def _load_quick_slots(self):
        """6 quick-save slots (web /api/save/quick_slots parity)."""
        self._quick_slots = []
        sm = self._sm
        if sm is not None:
            try:
                import datetime as _dt
                qdir = os.path.join(_saves_dir(sm), "QuickSaves")
                for i in range(1, 7):
                    fp = os.path.join(qdir, f"QuickSave_Slot_{i}.hm")
                    slot = {"slot": i, "name": f"Quick Save {i}",
                            "occupied": False, "modified": None,
                            "team": None, "game_date": None}
                    if os.path.exists(fp):
                        try:
                            st = os.stat(fp)
                            mod = _dt.datetime.fromtimestamp(st.st_mtime)
                            try:
                                from save_load_system import \
                                    cached_save_metadata
                                meta = cached_save_metadata(fp) or {}
                            except Exception:
                                meta = {}
                            slot.update(
                                occupied=True,
                                modified=mod.strftime("%Y-%m-%d %H:%M"),
                                team=str(meta.get("user_team", "Unknown")
                                         or "Unknown"),
                                game_date=str(meta.get("game_date", "") or ""),
                                size_kb=int(st.st_size // 1024),
                            )
                        except Exception:
                            slot["occupied"] = True
                    self._quick_slots.append(slot)
            except Exception:
                pass
        clear_layout(self._qs_grid)
        for col, s in enumerate(self._quick_slots):
            card = QFrame()
            card.setObjectName("tile")
            cl = QVBoxLayout(card)
            head = QLabel(f"Slot {s['slot']}")
            head.setObjectName("tile-title")
            cl.addWidget(head)
            if s["occupied"]:
                meta = QLabel(
                    f"{s.get('game_date') or ''}\n"
                    f"{s.get('modified') or ''}".strip())
            else:
                meta = QLabel("Empty")
            style_text(meta, "muted", 12)
            cl.addWidget(meta)
            btn = QPushButton(
                "Overwrite quick-save" if s["occupied"]
                else "Quick-save here")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(
                lambda _=False, slot=s["slot"]: self.do_quicksave(slot))
            cl.addWidget(btn)
            self._qs_grid.addWidget(card, 0, col)

    def _load_autosave(self):
        auto = self._autosave_info()
        freq = auto.get("frequency_days") or 7
        idx = self._auto_freq.findData(freq)
        self._auto_freq.setCurrentIndex(idx if idx >= 0 else 1)
        self._auto_enabled.setChecked(bool(auto.get("enabled")))
        if not _AUTOSAVE_WIRED:
            self._auto_status.setText("Currently: Off (not wired)")
            self._auto_note.setText(_AUTOSAVE_OFF_TEXT)
            return
        self._auto_status.setText(
            "Currently: %s" % (
                "On (every %s game days)%s" % (
                    freq,
                    (" · last at game date " + auto["last"])
                    if auto.get("last") else " · none yet")
                if auto.get("enabled") else "Off"))
        self._auto_note.setText(
            "Writes an autosave when the date advances "
            "(newest 3 of this career kept). Paused during bulk sim; catches up on "
            "the next normal advance.")

    # ------------------------------------------------------------------
    # actions
    # ------------------------------------------------------------------
    def _action_buttons(self, row):
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(4)
        for label, handler in (
                ("Load", lambda r=row: self.do_load_confirm(r)),
                ("Rename", lambda r=row: self.do_rename(r)),
                ("Properties", lambda r=row: self.do_properties(r)),
                ("Export", lambda r=row: self.do_export(r)),
                ("Delete", lambda r=row: self.do_delete(r))):
            b = QPushButton(label)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(30)
            if label == "Delete":
                style_text(b, "danger_light")
            b.clicked.connect(handler)
            lay.addWidget(b)
        return w

    def _busy(self, fn, label="Working"):
        """Run a save/load op off the UI thread, pumping events.

        Inline, the "Saving…/Loading…" note never even painted
        before the window froze for the whole op (no elapsed, no
        animation -- indistinguishable from a hang, and no fake
        percent is claimed: just honest elapsed time). fn must not
        touch widgets. A modal notice takes every click meanwhile, and
        ``state_busy`` on the game holds off Continue and the multiplayer
        pump, which would change the league halfway through the file.
        """
        import threading
        import time as _time
        box = {}
        t0 = _time.monotonic()
        base_note = self._status.text() if hasattr(self, "_status") else ""

        def _run():
            try:
                box["ok"] = fn()
            except Exception as e:  # re-raised below, same as inline
                box["err"] = e

        gm = _gm(self.game) or self.game
        notice = QDialog(self, Qt.Dialog | Qt.CustomizeWindowHint
                         | Qt.WindowTitleHint)
        notice.setWindowTitle(label)
        notice.reject = lambda: None    # Escape does not stop a save
        QVBoxLayout(notice).addWidget(QLabel(f"{label}. One moment."))
        notice.setWindowModality(Qt.ApplicationModal)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        gm.state_busy = True
        notice.show()
        QApplication.processEvents()  # paint the note before work
        try:
            t = threading.Thread(target=_run, daemon=True)
            t.start()
            while t.is_alive():
                el = int(_time.monotonic() - t0)
                if el >= 2 and base_note:
                    self._status.setText(
                        f"{base_note}  ({el // 60}:{el % 60:02d} "
                        "elapsed — still working, no percentage is "
                        "shown because this is one step)")
                QApplication.processEvents()
                t.join(0.03)
        finally:
            gm.state_busy = False
            notice.hide()
            notice.deleteLater()
            QApplication.restoreOverrideCursor()
        if "err" in box:
            raise box["err"]
        return box.get("ok")

    def _note(self, msg):
        self._status.setText(msg)

    def do_save(self):
        """Save button / Enter in the name field (web doSave parity)."""
        sm = self._sm
        if sm is None:
            self._note("Save system unavailable.")
            return
        fname = _sanitize_name(self._name_edit.text())
        self._save_btn.setEnabled(False)
        self._note("Saving…")
        try:
            def _op():
                with _suppress_tk_popups():
                    return bool(sm.save_game(fname))
            ok = self._busy(_op, "Saving")
            if ok:
                self._note("Game saved.")
            else:
                self._note(clean_engine_message(
                    getattr(sm, "_last_save_error", ""),
                    "Save failed") or
                    "Save failed — your previous save was not "
                    "overwritten. Details are in save_crash_log.txt "
                    "inside the saves folder; free up disk space "
                    "and check the folder isn't read-only, then "
                    "try again.")
            if ok:
                self._name_edit.clear()
                self.refresh()
        except Exception as e:
            self._note(log_and_friendly(e, "Save failed", "save/save"))
        finally:
            self._save_btn.setEnabled(True)

    def do_load_confirm(self, row):
        """Load button: confirm first (web doLoad parity)."""
        if not (0 <= row < len(self._rows)):
            return
        s = self._rows[row]
        ans = modal.question(
            self, "Load game",
            f'Load "{s["filename"]}"? Any unsaved progress will be lost.',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            return
        self._do_load(s)

    def _on_row_double_clicked(self, row, _col):
        """A double-click is the Load button, question included."""
        self.do_load_confirm(row)

    def _do_load(self, s):
        if self._mp_host_only("Load game"):
            return
        if getattr(_gm(self.game) or self.game, "mp_host", None) is not None:
            modal.information(
                self, "Load game",
                "You are hosting a multiplayer league. Stop hosting first: "
                "everyone else would be left in the league you load over.")
            return
        sm = self._sm
        if sm is None:
            self._note("Save system unavailable.")
            return
        path = _resolve_save_id(sm, s["id"])
        if not path:
            self._note("Unknown save file.")
            return
        self._note(f'Loading "{s["filename"]}"…')

        def _op():
            with _suppress_tk_popups():
                return bool(sm.load_game(path))

        try:
            ok = self._busy(_op, "Loading")
        except Exception as e:
            self._note(log_and_friendly(
                e, f'Couldn\'t load "{s["filename"]}"', "save/load"))
            return
        if not ok:
            self._note(clean_engine_message(
                getattr(sm, "_last_load_error", ""),
                f'Couldn\'t load "{s["filename"]}"') or
                "Load failed — the save could not be read; it may "
                "be damaged or from a much older version. The file "
                "was not changed.")
            return
        # Post-load hook on the UI thread (it may touch widgets);
        # its failure is logged + noted, not print-only.
        hook = getattr(_gm(self.game), "on_game_loaded", None)
        if hook is None:
            hook = getattr(self.game, "on_game_loaded", None)
        if callable(hook):
            try:
                hook()
            except Exception as he:
                log_and_friendly(he, "Post-load refresh failed",
                                 "save/load-hook")
        _warns = [str(w) for w in
                  (getattr(sm, "_last_load_warnings", None) or [])]
        self._note("Game loaded." if not _warns else
                   "Game loaded with warnings — some state may be "
                   "missing: " + "; ".join(_warns[:3]))
        if ok:
            self.refresh()
            try:
                self.main_window.refresh()
            except Exception:
                pass
            # Lane B: a loaded career lands on the hub, not stranded
            # on the save list.
            try:
                self.navigate_to("hub")
            except Exception:
                try:
                    self.main_window.show_screen("hub")
                except Exception:
                    pass
            # Beta13: loading a post-rollover save directly must offer
            # the season's Wrapped too, not only the next Continue.
            try:
                from native_ui.screens.season_wrapped import (
                    maybe_prompt_season_wrapped)
                maybe_prompt_season_wrapped(self.main_window)
            except Exception as e:
                print(f"[save] wrapped prompt failed: {e}")

    def do_delete(self, row):
        if not (0 <= row < len(self._rows)):
            return
        s = self._rows[row]
        ans = modal.question(
            self, "Delete save",
            f'Delete "{s["filename"]}" permanently?',
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            return
        sm = self._sm
        path = _resolve_save_id(sm, s["id"]) if sm else None
        if not path:
            self._note("Unknown save file.")
            return
        self._note(f'Deleting "{s["filename"]}"…')
        try:
            os.remove(path)
            try:
                os.remove(path + ".meta.json")
            except OSError:
                pass
            self._note("Save deleted.")
            self._load_saves()
        except Exception as e:
            self._note(log_and_friendly(e, "Couldn't delete that save", "save/delete"))

    def do_rename(self, row):
        if not (0 <= row < len(self._rows)):
            return
        s = self._rows[row]
        sm = self._sm
        path = _resolve_save_id(sm, s["id"]) if sm else None
        if not path:
            self._note("Unknown save file.")
            return
        base_name = s["filename"]
        if base_name.lower().endswith(".hm"):
            base_name = base_name[:-3]
        name, ok = modal.get_text(
            self, "Rename save", f'Rename "{s["filename"]}":',
            QLineEdit.Normal, base_name)
        if not ok or not name.strip():
            return
        new = _sanitize_name(name)
        if not new:
            self._note("Invalid name.")
            return
        dest = os.path.join(os.path.dirname(path), new)
        if not dest.startswith(_saves_dir(sm) + os.sep):
            self._note("Invalid name.")
            return
        if os.path.exists(dest):
            self._note(f"{new} already exists.")
            return
        try:
            os.rename(path, dest)
            try:
                os.rename(path + ".meta.json", dest + ".meta.json")
            except OSError:
                pass
            self._note(f"Renamed to {new}.")
            self._load_saves()
        except Exception as e:
            self._note(log_and_friendly(e, "Couldn't rename that save", "save/rename"))

    def do_properties(self, row):
        if not (0 <= row < len(self._rows)):
            return
        s = self._rows[row]
        sm = self._sm
        path = _resolve_save_id(sm, s["id"]) if sm else None
        props = dict(s)
        if sm is not None and path:
            try:
                import datetime as _dt
                try:
                    from save_load_system import cached_save_metadata
                    meta = cached_save_metadata(path) or {}
                except Exception:
                    meta = {}
                st = os.stat(path)
                props.update(
                    filename=os.path.basename(path),
                    team=str(meta.get("user_team")
                             or props.get("team") or "—"),
                    game_date=str(meta.get("game_date")
                                  or props.get("game_date") or ""),
                    modified=_dt.datetime.fromtimestamp(
                        st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    size_kb=int(st.st_size // 1024),
                    category=str(meta.get("category")
                                 or props.get("category") or "General"),
                    description=str(meta.get("description")
                                    or props.get("description") or ""),
                    is_autosave=bool(props.get("is_autosave")),
                )
            except Exception:
                pass
        dlg = QDialog(self)
        dlg.setWindowTitle("Save properties")
        dlg.setMinimumWidth(560)
        form = QFormLayout(dlg)
        title = QLabel("Save properties")
        title.setObjectName("dialog-title")
        form.addRow(title)
        rows = [
            ("Filename", props.get("filename", "")),
            ("Team", props.get("team") or "—"),
            ("Game date", props.get("game_date") or "—"),
            ("Modified", props.get("modified") or "—"),
            ("Size", _fmt_size(props.get("size_kb"))),
            ("Type", "Autosave" if props.get("is_autosave") else "Manual"),
            ("Category", props.get("category") or "General"),
        ]
        if props.get("description"):
            rows.append(("Description", props["description"]))
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        for k, v in rows:
            val = QLabel(str(v))
            # Long filenames/descriptions wrap instead of truncating.
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            form.addRow(k + ":", val)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok)
        buttons.accepted.connect(dlg.accept)
        form.addRow(buttons)
        modal.exec_dialog(dlg)

    def do_export(self, row):
        """Copy the .hm out via a save dialog (web /api/save/export parity)."""
        if not (0 <= row < len(self._rows)):
            return
        s = self._rows[row]
        sm = self._sm
        path = _resolve_save_id(sm, s["id"]) if sm else None
        if not path:
            self._note("Unknown save file.")
            return
        dest, _flt = QFileDialog.getSaveFileName(
            self, "Export save", s["filename"],
            "Puck Dynasty saves (*.hm)")
        if not dest:
            return
        try:
            shutil.copy(path, dest)
            self._note(f'Exported to {os.path.basename(dest)}.')
        except Exception as e:
            self._note(log_and_friendly(e, "Couldn't export that save", "save/export"))

    def do_import(self):
        """Copy a .hm file in via an open dialog (web /api/save/import)."""
        sm = self._sm
        if sm is None:
            self._imp_note.setText("Save system unavailable.")
            return
        src, _flt = QFileDialog.getOpenFileName(
            self, "Import save", "", "Puck Dynasty saves (*.hm)")
        if not src:
            return
        fname = os.path.basename(src)
        if not fname.lower().endswith(".hm"):
            self._imp_note.setText("Only .hm save files can be imported.")
            return
        safe = "".join(
            c for c in fname if c.isalnum() or c in "._- ")[:80]
        if not safe:
            self._imp_note.setText("Bad filename.")
            return
        dest = os.path.join(_saves_dir(sm), safe)
        if os.path.exists(dest):
            self._imp_note.setText(f"{safe} already exists.")
            return
        self._imp_note.setText("Importing…")
        try:
            shutil.copy(src, dest)
            self._imp_note.setText("Imported.")
            self._load_saves()
        except Exception as e:
            self._imp_note.setText(log_and_friendly(e, "Couldn't import that save", "save/import"))

    def do_quicksave(self, slot):
        """Quick-save into slot 1-6 (desktop _quick_save_to_slot parity)."""
        sm = self._sm
        if sm is None:
            self._note("Save system unavailable.")
            return
        slot = max(1, min(6, int(slot or 1)))
        self._note(f"Quick-saving to slot {slot}…")
        qdir = os.path.join(_saves_dir(sm), "QuickSaves")
        try:
            os.makedirs(qdir, exist_ok=True)
            slot_name = f"QuickSave_Slot_{slot}"
            fp = os.path.join(qdir, slot_name + ".hm")

            def _op():
                with _suppress_tk_popups():
                    return bool(sm.save_enhanced_game(
                        slot_name + ".hm", True,
                        {"description": f"Quick Save Slot {slot}",
                         "category": "QuickSaves",
                         "include_stats": True,
                         "screenshot": False,
                         "slot_number": slot},
                        fp))
            ok = self._busy(_op, "Saving")
        except Exception as e:
            self._note(log_and_friendly(e, "Quick-save failed", "save/quicksave"))
            return
        self._note(f"Quick-saved to slot {slot}." if ok else
                   (clean_engine_message(
                       getattr(sm, "_last_save_error", ""),
                       "Quick-save failed") or
                    "Quick-save failed — the slot's previous save "
                    "was not overwritten."))
        if ok:
            self._load_quick_slots()
            self._load_saves()
            self._load_header()

    def do_ctrl_s_quicksave(self):
        """Ctrl+S: newest occupied slot, else the first empty one
        (web keydown-handler parity)."""
        occupied = [s for s in self._quick_slots if s.get("occupied")]
        if occupied:
            occupied.sort(key=lambda s: s.get("modified") or "",
                          reverse=True)
            self.do_quicksave(occupied[0]["slot"])
            return
        empty = [s for s in self._quick_slots if not s.get("occupied")]
        if empty:
            self.do_quicksave(empty[0]["slot"])
        else:
            self._note("No quick-save slots available.")

    def do_autosave_config(self):
        """Set + persist autosave enabled/frequency (game days).
        Success is claimed only when the settings file was written."""
        if not _AUTOSAVE_WIRED:
            self._auto_note.setText(_AUTOSAVE_OFF_TEXT)
            return
        sm = self._sm
        if sm is None:
            self._auto_note.setText("Save system unavailable.")
            return
        freq = int(self._auto_freq.currentData() or 7)
        if not 0 <= freq <= 365:
            self._auto_note.setText("Frequency must be 0-365 game days.")
            return
        self._auto_note.setText("Saving…")
        try:
            ok = sm.set_autosave_config(
                self._auto_enabled.isChecked(), max(0, freq))
        except Exception as e:
            self._auto_note.setText(log_and_friendly(e, "Couldn't save autosave settings", "save/autosave-config"))
            return
        self._load_saves()
        self._load_autosave()
        # Set the outcome note AFTER reloads (they rewrite the note).
        self._auto_note.setText(
            "Autosave settings updated." if ok else
            "Could not write autosave settings file — settings "
            "apply this session only.")
