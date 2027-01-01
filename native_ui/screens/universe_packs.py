"""Universe Packs wizard (Item 3): create / import a fictional league,
validate it, pass the test-sim gate, then start a career in it.

Embedded as a tab in the Setup screen. The pack engine lives in
``universe_packs.py`` (repo root, no Qt); this widget is only the
front door. Start stays disabled until validation AND the test-sim
gate pass on the exact pack shown -- no starting on a stale report.
"""
from PySide6.QtCore import Qt
from native_ui.skin import QColor
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
    QSpinBox, QVBoxLayout, QWidget,
)

import universe_packs as up
from native_ui.dialogs import modal
from native_ui.theme import TOKENS, style_text


class _NoWheelCombo(QComboBox):
    def wheelEvent(self, event):
        event.ignore()


class _NoWheelSpin(QSpinBox):
    def wheelEvent(self, event):
        event.ignore()


def _label(text, tone="muted_blue", size=13, weight=None, wrap=False):
    lbl = QLabel(text)
    style_text(lbl, tone, size, weight)
    lbl.setWordWrap(wrap)
    return lbl


class UniversePackWizard(QWidget):
    """on_start(pack, team_name, gm_name) fires from the Start button."""

    def __init__(self, on_start, parent=None):
        super().__init__(parent)
        self._on_start = on_start
        self.pack = None
        self.validation = None
        self.gate = None
        self._history = []  # (pack, source) for Undo
        self._build()

    # -- layout ---------------------------------------------------------
    def _build(self):
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.setContentsMargins(14, 14, 14, 14)

        head = _label("Universe Packs", "text_strong", 20, 800)
        lay.addWidget(head)
        lay.addWidget(_label(
            "Invent a whole hockey universe — fictional clubs, players, "
            "cap, era and history — or import a pack someone shared. "
            "Every pack is validated and test-simmed before it can "
            "start a career.", wrap=True))
        self._steps = _label("", "accent_pale", 13, 700)
        lay.addWidget(self._steps)

        cols = QHBoxLayout()
        cols.setSpacing(18)
        cols.addWidget(self._make_create_panel(), 2)
        cols.addWidget(self._make_pack_panel(), 3)
        lay.addLayout(cols, 1)

        # Bottom action bar: pick club + GM, gate, start. FlowLayout so
        # a narrow window wraps instead of pushing Start off-screen.
        from native_ui.screens.base import FlowLayout
        bar = FlowLayout(spacing=10)
        bar.addWidget(_label("Your club", "muted_blue", 12, 700))
        self._team_combo = _NoWheelCombo()
        self._team_combo.setMinimumWidth(200)
        bar.addWidget(self._team_combo)
        bar.addWidget(_label("GM name", "muted_blue", 12, 700))
        self._gm_edit = QLineEdit()
        self._gm_edit.setPlaceholderText("General Manager")
        self._gm_edit.setMaximumWidth(200)
        bar.addWidget(self._gm_edit)
        self._undo_btn = QPushButton("Undo")
        self._undo_btn.setToolTip("Back to the previous pack")
        self._undo_btn.clicked.connect(self._undo)
        bar.addWidget(self._undo_btn)
        self._reset_btn = QPushButton("Reset")
        self._reset_btn.setToolTip(
            "Clear the loaded pack and restore default settings")
        self._reset_btn.clicked.connect(self._reset)
        bar.addWidget(self._reset_btn)
        self._export_btn = QPushButton("Export pack…")
        self._export_btn.setCursor(Qt.PointingHandCursor)
        self._export_btn.clicked.connect(self._export)
        bar.addWidget(self._export_btn)
        self._gate_btn = QPushButton("Run test sim")
        self._gate_btn.setCursor(Qt.PointingHandCursor)
        self._gate_btn.clicked.connect(self._run_gate)
        bar.addWidget(self._gate_btn)
        self._start_btn = QPushButton("Start career in this universe →")
        self._start_btn.setObjectName("primary-btn")
        self._start_btn.setCursor(Qt.PointingHandCursor)
        self._start_btn.clicked.connect(self._start)
        bar.addWidget(self._start_btn)
        lay.addLayout(bar)
        self._refresh_state()

    def _panel(self, title):
        frame = QFrame()
        # Object-name selector: a bare QFrame rule also boxes every
        # child QLabel (QLabel is a QFrame subclass).
        frame.setObjectName("universe-panel")
        frame.setStyleSheet(
            f"#universe-panel {{ background: {TOKENS['panel']};"
            f" border: 1px solid {TOKENS['border']};"
            " border-radius: 8px; }")
        lay = QVBoxLayout(frame)
        lay.setSpacing(8)
        lay.addWidget(_label(title, "accent_pale", 14, 700))
        return frame, lay

    def _make_create_panel(self):
        frame, lay = self._panel("1 · Create or import")
        form = QFormLayout()
        form.setSpacing(6)
        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("e.g. Northern Lights League")
        form.addRow(_label("Universe name", size=12), self._name_edit)
        self._teams_spin = _NoWheelSpin()
        self._teams_spin.setRange(4, 32)
        self._teams_spin.setValue(12)
        form.addRow(_label("Clubs", size=12), self._teams_spin)
        self._games_spin = _NoWheelSpin()
        self._games_spin.setRange(10, 84)
        self._games_spin.setSingleStep(2)
        self._games_spin.setValue(44)
        form.addRow(_label("Games per club", size=12), self._games_spin)
        self._cap_spin = _NoWheelSpin()
        self._cap_spin.setRange(5, 200)
        self._cap_spin.setValue(60)
        self._cap_spin.setSuffix(" $M cap")
        form.addRow(_label("Salary cap", size=12), self._cap_spin)
        self._year_spin = _NoWheelSpin()
        self._year_spin.setRange(1950, 2100)
        self._year_spin.setValue(2031)
        form.addRow(_label("Start year", size=12), self._year_spin)
        self._seed_spin = _NoWheelSpin()
        self._seed_spin.setRange(0, 999999)
        self._seed_spin.setValue(7)
        form.addRow(_label("Seed (same seed = same universe)", size=12),
                    self._seed_spin)
        # Narrow windows: fields shrink instead of clipping their text
        # off the left edge (cycle-5 film review).
        from PySide6.QtWidgets import QSizePolicy
        for field in (self._name_edit, self._teams_spin, self._games_spin,
                      self._cap_spin, self._year_spin, self._seed_spin):
            field.setMinimumWidth(0)
            field.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addLayout(form)

        gen = QPushButton("Generate fictional universe")
        gen.setObjectName("primary-btn")
        gen.setCursor(Qt.PointingHandCursor)
        gen.clicked.connect(self._generate)
        lay.addWidget(gen)
        sample = QPushButton("Load shipped sample pack")
        sample.setCursor(Qt.PointingHandCursor)
        sample.clicked.connect(self._load_sample)
        lay.addWidget(sample)
        imp = QPushButton("Import pack file… (.pdpack / .zip / .json)")
        imp.setCursor(Qt.PointingHandCursor)
        imp.clicked.connect(self._import)
        lay.addWidget(imp)
        lay.addWidget(_label(
            "Packs are clean-room fictional only: the validator "
            "requires the manifest's fictional attestation and rejects "
            "real-roster packs.", "faint", 12, wrap=True))
        lay.addStretch(1)
        return frame

    def _make_pack_panel(self):
        frame, lay = self._panel("2 · Validate  →  3 · Test-sim gate")
        self._summary = _label(
            "No pack loaded yet. Generate one, load the sample, or "
            "import a file.", wrap=True)
        lay.addWidget(self._summary)
        self._team_list = QListWidget()
        self._team_list.setMinimumHeight(150)
        self._team_list.setSpacing(1)
        self._team_list.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff)
        from PySide6.QtWidgets import QSizePolicy
        self._team_list.setSizePolicy(QSizePolicy.Expanding,
                                      QSizePolicy.Expanding)
        self._team_list.itemClicked.connect(self._team_clicked)
        lay.addWidget(self._team_list, 1)
        self._report = QPlainTextEdit()
        self._report.setReadOnly(True)
        self._report.setFixedHeight(96)
        self._report.setPlaceholderText(
            "Validation and test-sim results appear here.")
        lay.addWidget(self._report)
        return frame

    # -- state ------------------------------------------------------------
    def _set_pack(self, pack, source, _record=True):
        # Generating/importing used to silently destroy the loaded
        # pack (and its passed gate) with no way back.
        if _record and self.pack is not None and pack is not self.pack:
            self._history.append((self.pack, getattr(
                self, "_pack_source", "Previous pack")))
            del self._history[:-10]
        self._pack_source = source
        self.pack = pack
        self.gate = None
        self.validation = up.validate_pack(pack)
        manifest = pack.get("manifest") or {}
        rules = pack.get("rules") or {}
        era = pack.get("era") or {}
        stats = self.validation["stats"]
        league_bit = ("" if manifest.get("league_name")
                      in ("", manifest.get("name"))
                      else f" · {manifest.get('league_name')}")
        self._summary.setText(
            f"<b>{manifest.get('name', '?')}</b>{league_bit} · "
            f"{era.get('name', '')} ({era.get('start_year', '?')})<br>"
            f"{stats['teams']} clubs · {rules.get('games_per_team', '?')} "
            f"games/club · cap ${rules.get('salary_cap', 0):,} · "
            f"{stats['players']} players "
            f"({stats['free_agents']} free agents, "
            f"{stats['draft_prospects']} draft prospects) · "
            f"{stats['records']} history records<br>"
            f"<i>{source}</i>")
        # Club list with payroll + best player, colour chip via abbr.
        payroll, best = {}, {}
        for p in pack.get("players") or []:
            if p.get("pool", "roster") == "roster":
                payroll[p.get("team_id")] = payroll.get(
                    p.get("team_id"), 0) + float(p.get("salary") or 0)
                if p.get("rating", 0) > best.get(p.get("team_id"), (0, ""))[0]:
                    best[p.get("team_id")] = (
                        p.get("rating", 0),
                        f"{p.get('first_name', '')} {p.get('last_name', '')}")
        self._team_list.clear()
        self._team_combo.clear()
        for t in pack.get("teams") or []:
            # A pack that failed validation may miss any of these.
            tid, tname = t.get("id"), str(t.get("name") or "?")
            top = best.get(tid, (0, ""))
            item = QListWidgetItem(
                f"{t.get('abbr', ''):4} {tname} — {t.get('division', '?')} · "
                f"${payroll.get(tid, 0) / 1e6:.1f}M · "
                f"star {top[1].split()[-1] if top[1] else ''} ({top[0]})")
            color = t.get("secondary_color") or t.get("primary_color")
            if color:
                item.setForeground(QColor(color))
            item.setData(Qt.UserRole, tname)
            self._team_list.addItem(item)
            self._team_combo.addItem(tname)
        lines = []
        if self.validation["ok"]:
            lines.append("✓ Validation passed — pack structure, rosters, "
                         "cap and slate are all playable.")
        else:
            lines.append("✗ Validation failed:")
            lines += [f"  • {e}" for e in self.validation["errors"]]
        lines += [f"  ⚠ {w}" for w in self.validation["warnings"]]
        lines.append("Next: run the test sim. Start unlocks only when "
                     "the gate passes on this exact pack.")
        self._report.setPlainText("\n".join(lines))
        self._refresh_state()

    def _refresh_state(self):
        has_pack = self.pack is not None
        valid = bool(self.validation and self.validation["ok"])
        gated = bool(self.gate and self.gate["ok"])
        if hasattr(self, "_undo_btn"):
            self._undo_btn.setEnabled(bool(self._history))
            self._reset_btn.setEnabled(has_pack or bool(self._history))
        self._export_btn.setEnabled(has_pack and valid)
        self._gate_btn.setEnabled(has_pack and valid)
        self._start_btn.setEnabled(gated and bool(
            self._team_combo.currentText()))
        mark = lambda done: "✓" if done else "○"  # noqa: E731
        self._steps.setText(
            f"{mark(has_pack)} 1 Create/import    "
            f"{mark(valid)} 2 Validate    "
            f"{mark(gated)} 3 Test-sim gate    "
            f"{mark(gated)} 4 Pick your club & start")

    def _undo(self):
        if not self._history:
            return
        pack, source = self._history.pop()
        self._set_pack(pack, source + " (restored via Undo)",
                       _record=False)
        self._refresh_state()

    def _reset(self):
        self.pack = None
        self.validation = None
        self.gate = None
        self._history = []
        self._pack_source = ""
        self._summary.setText(
            "No pack loaded yet. Generate one, load the sample, or "
            "import a file.")
        self._team_list.clear()
        self._team_combo.clear()
        self._report.clear()
        # Form back to shipped defaults.
        self._name_edit.clear()
        self._teams_spin.setValue(12)
        self._games_spin.setValue(44)
        self._cap_spin.setValue(60)
        self._year_spin.setValue(2031)
        self._seed_spin.setValue(7)
        self._gm_edit.clear()
        self._refresh_state()

    def _team_clicked(self, item):
        name = item.data(Qt.UserRole)
        idx = self._team_combo.findText(name)
        if idx >= 0:
            self._team_combo.setCurrentIndex(idx)

    # -- actions ----------------------------------------------------------
    def _generate(self):
        teams = self._teams_spin.value()
        games = self._games_spin.value()
        if (teams * games) % 2:  # impossible slate: nudge to feasible
            games += 1 if games < 84 else -1
            self._games_spin.setValue(games)
        try:
            pack = up.create_fictional_pack(
                name=self._name_edit.text().strip()
                or "Northern Lights League",
                team_count=teams, games_per_team=games,
                salary_cap=self._cap_spin.value() * 1_000_000,
                start_year=self._year_spin.value(),
                seed=self._seed_spin.value(),
                era_name="The Founding Era")
        except Exception as exc:
            modal.warning(self, "Universe Packs", str(exc))
            return
        self._set_pack(pack, "Generated in the wizard (fictional).")

    def _load_sample(self):
        try:
            pack = up.load_sample_pack()
        except Exception as exc:
            modal.warning(self, "Universe Packs",
                          f"Sample pack failed to load:\n{exc}")
            return
        self._set_pack(pack, "Shipped sample pack (fictional).")

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import universe pack", "",
            "Universe packs (*.pdpack *.zip *.json);;All files (*)")
        if not path:
            return
        try:
            pack = up.load_pack(path)
        except Exception as exc:
            modal.warning(self, "Universe Packs",
                          f"Could not import that pack:\n{exc}")
            return
        self._set_pack(pack, f"Imported from {path}")

    def _export(self):
        if not self.pack:
            return
        slug = (self.pack.get("manifest") or {}).get("id", "universe")
        path, _ = QFileDialog.getSaveFileName(
            self, "Export universe pack", f"{slug}.pdpack",
            "Universe pack (*.pdpack);;JSON bundle (*.json)")
        if not path:
            return
        try:
            up.export_pack(self.pack, path)
        except Exception as exc:
            modal.warning(self, "Universe Packs",
                          f"Export failed:\n{exc}")
            return
        self._report.appendPlainText(f"✓ Exported to {path}")

    def _run_gate(self):
        if not self.pack:
            return
        self._gate_btn.setEnabled(False)
        self._gate_btn.setText("Test-simming…")
        try:
            from PySide6.QtWidgets import QApplication
            QApplication.processEvents()
            self.gate = up.test_sim_pack(self.pack)
        except Exception as exc:
            self.gate = {"ok": False, "errors": [f"The test sim stopped: {exc}"]}
        finally:
            self._gate_btn.setText("Run test sim")
        gate = self.gate
        if gate["ok"]:
            self._report.appendPlainText(
                f"✓ Test-sim gate PASSED: {gate['games']} real engine "
                f"games, {gate['goals_per_team_game']:.2f} "
                f"goals/team/game, home wins {gate['home_wins']}/"
                f"{gate['games']}. Pick your club and start.")
        else:
            self._report.appendPlainText(
                "✗ Test-sim gate FAILED:\n"
                + "\n".join(f"  • {e}" for e in gate["errors"]))
            self._gate_btn.setEnabled(True)
        self._refresh_state()

    def _start(self):
        if not (self.pack and self.gate and self.gate["ok"]):
            modal.warning(
                self, "Universe Packs",
                "Run the test sim first — a pack only starts a career "
                "after the gate passes.")
            return
        team = self._team_combo.currentText()
        gm = self._gm_edit.text().strip() or "General Manager"
        self._on_start(self.pack, team, gm)
