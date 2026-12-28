"""Player Editor + CSV roster import (native UI wiring).

Audit finding (lane D): editor/mod support weak — staff editor wired,
but "player editor + roster/CSV import in native UI missing
(csv_roster_importer.py works headless, zero native_ui references)".

This screen wires both, without touching engine modules:
- Editor: pick any NHL/free-agent player, edit identity, contract and
  attributes (1–99) with validation; Apply mutates the live player
  (overall recomputes from attributes), Revert restores the snapshot.
  Edits ride the normal career save.
- CSV import: teams.csv + players.csv (csv_roster_importer format).
  Validate first — every bad row reported in plain language with its
  row number, errors block import, warnings don't. Preview, then
  import and optionally start a career with the imported league
  (attach + set_user_team + setup_new_game, rolled back on failure).
"""
import os

from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QLineEdit, QSpinBox, QTabWidget, QScrollArea, QFrame, QGridLayout,
    QFileDialog, QPlainTextEdit, QMessageBox,
)
from PySide6.QtCore import Qt

from native_ui.dialogs import modal

from .base import BaseScreen
from .depth_common import (gm_of, league_of, nhl_teams, all_players,
                           pos_label, make_table, fill_table)

_ATTR_GROUPS = [
    ("Skating & Physical", ["skating", "acceleration", "agility", "speed",
                            "stamina", "balance", "strength", "endurance"]),
    ("Offence", ["shooting", "shooting_accuracy", "shooting_power",
                 "wristshot", "slapshot", "passing", "deking",
                 "stickhandling", "offensive_awareness", "vision",
                 "creativity", "deflections"]),
    ("Defence & Two-Way", ["defensive_awareness", "checking", "bodycheck",
                           "pokecheck", "faceoffs", "anticipation",
                           "decision_making", "hockey_iq", "work_rate",
                           "composure"]),
    ("Mental", ["determination", "leadership", "discipline", "teamwork",
                "flair", "consistency", "important_matches"]),
    ("Goaltending", ["goaltending", "reflexes", "positioning",
                     "rebound_control", "glove_hand", "stick_side",
                     "breakaway_skill"]),
]
_POSITIONS = ["C", "LW", "RW", "LD", "RD", "G"]


# Validation + career attach live in csv_roster_importer (headless,
# unit-tested with synthetic CSVs); re-exported here for callers that
# imported them from this screen.
from csv_roster_importer import validate_csv_files as validate_csv  # noqa: E402,F401
from csv_roster_importer import attach_imported_league  # noqa: E402,F401


class PlayerEditorScreen(BaseScreen):
    title = "Player Editor & Import"

    def _build_body(self):
        self._player = None
        self._snapshot = {}
        self._attr_spins = {}
        self._imported = None
        tabs = QTabWidget()
        tabs.addTab(self._build_editor_tab(), "Player Editor")
        tabs.addTab(self._build_csv_tab(), "CSV Roster Import")
        self._layout.addWidget(tabs, 1)
        self.refresh()

    # -- editor -----------------------------------------------------------
    def _build_editor_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        ctl = QHBoxLayout()
        # Combo minimum width must not follow the longest entry:
        # default AdjustToContents made this tab wider than the
        # window at 1024/1280/1600, clipping the right-hand fields
        # off-screen (beta11 lane F). Cap the contents length and
        # let the layout stretch instead.
        def _cap_combo(combo, chars=14):
            combo.setSizeAdjustPolicy(
                QComboBox.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(chars)
            return combo
        self._cap_combo = _cap_combo
        self.team_combo = _cap_combo(QComboBox(), 16)
        self.team_combo.setToolTip("Filter players by club.")
        self.team_combo.currentIndexChanged.connect(
            lambda _i: self._load_players())
        ctl.addWidget(self.team_combo)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search player…")
        self.search.textChanged.connect(lambda _t: self._load_players())
        ctl.addWidget(self.search, 1)
        self.player_combo = _cap_combo(QComboBox(), 18)
        self.player_combo.setToolTip(
            "Pick a player to edit. Changes apply to the live career "
            "and ride your next save.")
        self.player_combo.currentIndexChanged.connect(
            lambda _i: self._load_player())
        ctl.addWidget(self.player_combo, 2)
        lay.addLayout(ctl)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        ilay = QVBoxLayout(inner)
        ident = QGridLayout()
        self.first_name = QLineEdit()
        self.last_name = QLineEdit()
        self.age = QSpinBox(); self.age.setRange(14, 55)
        self.position = self._cap_combo(QComboBox(), 8)
        self.position.addItems(_POSITIONS)
        self.salary = QSpinBox()
        self.salary.setRange(0, 30_000_000)
        self.salary.setSingleStep(25000)
        self.salary.setPrefix("$")
        self.years = QSpinBox(); self.years.setRange(0, 15)
        self.potential = QSpinBox(); self.potential.setRange(1, 99)
        self.potential.setToolTip(
            "Numeric potential (native scale). Applying also syncs "
            "the letter grade scouts/development read. CSV import "
            "uses a 1–20 grade instead — see the import tab.")
        self.jersey = QSpinBox(); self.jersey.setRange(1, 98)
        self.nationality = QLineEdit()
        self.handedness = self._cap_combo(QComboBox(), 8)
        self.handedness.addItems(["Left", "Right"])
        fields = [("First name", self.first_name),
                  ("Last name", self.last_name), ("Age", self.age),
                  ("Position", self.position), ("Salary / yr", self.salary),
                  ("Contract years", self.years),
                  ("Potential", self.potential),
                  ("Jersey #", self.jersey),
                  ("Nationality", self.nationality),
                  ("Shoots/catches", self.handedness)]
        for i, (label, widget) in enumerate(fields):
            ident.addWidget(QLabel(label), i // 4 * 2, i % 4)
            ident.addWidget(widget, i // 4 * 2 + 1, i % 4)
        for c in range(4):
            ident.setColumnStretch(c, 1)
        ilay.addLayout(ident)
        for group, attrs in _ATTR_GROUPS:
            head = QLabel(group.upper())
            head.setObjectName("section-header")
            ilay.addWidget(head)
            grid = QGridLayout()
            for i, attr in enumerate(attrs):
                spin = QSpinBox()
                spin.setRange(1, 99)
                spin.setToolTip(
                    f"{attr.replace('_', ' ').title()} — 1–99, the "
                    "native scale every screen shows.")
                self._attr_spins[attr] = spin
                grid.addWidget(
                    QLabel(attr.replace("_", " ").title()),
                    i // 4 * 2, i % 4)
                grid.addWidget(spin, i // 4 * 2 + 1, i % 4)
            for c in range(4):
                grid.setColumnStretch(c, 1)
            ilay.addLayout(grid)
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)
        row = QHBoxLayout()
        self.editor_status = QLabel("")
        self.editor_status.setWordWrap(True)
        row.addWidget(self.editor_status, 1)
        revert = QPushButton("Revert")
        revert.setToolTip("Restore the values from when you picked "
                          "this player (undoes applied edits too).")
        revert.clicked.connect(self._revert)
        row.addWidget(revert)
        apply_btn = QPushButton("Apply edits")
        apply_btn.setObjectName("primary-btn")
        apply_btn.setToolTip(
            "Write these values onto the live player. Overall "
            "recomputes from attributes immediately.")
        apply_btn.clicked.connect(self._apply)
        row.addWidget(apply_btn)
        lay.addLayout(row)
        return page

    def _load_players(self):
        team = self.team_combo.currentData()
        q = self.search.text().strip().lower()
        pool = all_players(self.game)
        seen = {id(p) for p, _t in pool}
        for t in nhl_teams(self.game):
            for bucket, label in (("ahl_roster", "AHL"),
                                  ("prospects", "Prospects")):
                for pl in getattr(t, bucket, []) or []:
                    if id(pl) not in seen:
                        seen.add(id(pl))
                        pool.append((pl, f"{t.team_name} ({label})"))
        if team:
            pool = [(p, t) for p, t in pool
                    if t == team or t.startswith(team + " (")]
        if q:
            pool = [(p, t) for p, t in pool
                    if q in str(getattr(p, "full_name", "")).lower()]
        pool.sort(key=lambda pt: str(getattr(pt[0], "full_name", "")))
        self.player_combo.blockSignals(True)
        self.player_combo.clear()
        for p, t in pool[:400]:
            try:
                ovr = int(round(float(p.overall_rating())))
            except Exception:
                ovr = 0
            self.player_combo.addItem(
                f"{getattr(p, 'full_name', '?')} ({pos_label(p)}, "
                f"{ovr} OVR) — {t}", p)
        self.player_combo.blockSignals(False)
        self._pool_truncated = len(pool) > 400
        self._load_player()

    def _load_player(self):
        p = self.player_combo.currentData()
        self._player = p
        if p is None:
            self.editor_status.setText(
                "No players match. Start a career or clear the search.")
            return
        self._snapshot = self._read_player(p)
        self._write_form(self._snapshot)
        team_name = getattr(p, "team_name", "") or "Free Agent"
        note = (" Note: free-agent pool edits may not survive a "
                "save/load (the pool is regenerated) — sign him first "
                "to keep them." if team_name == "Free Agent" else "")
        if getattr(self, "_pool_truncated", False):
            note += (" Showing first 400 matches — search or filter "
                     "by club to narrow.")
        self.editor_status.setText(
            f"Editing {getattr(p, 'full_name', '?')} — {team_name}.{note}")

    def _read_player(self, p):
        contract = getattr(p, "contract", None)
        data = {
            "first_name": getattr(p, "first_name", ""),
            "last_name": getattr(p, "last_name", ""),
            "age": int(getattr(p, "age", 24) or 24),
            "position": pos_label(p),
            "salary": int(getattr(contract, "salary", 0) or 0),
            "years": int(getattr(contract, "years_remaining", 0) or 0),
            "potential": int(getattr(p, "potential", 50) or 50),
            "jersey": int(getattr(p, "jersey_number", 1) or 1),
            "nationality": getattr(p, "nationality", "") or "",
            "handedness": getattr(p, "handedness", "Left") or "Left",
        }
        for attr in self._attr_spins:
            try:
                data[attr] = max(1, min(99, int(getattr(p, attr, 50) or 50)))
            except (TypeError, ValueError):
                data[attr] = 50
        return data

    def _write_form(self, d):
        self.first_name.setText(str(d["first_name"]))
        self.last_name.setText(str(d["last_name"]))
        self.age.setValue(d["age"])
        idx = self.position.findText(d["position"])
        self.position.setCurrentIndex(idx if idx >= 0 else 0)
        self.salary.setValue(d["salary"])
        self.years.setValue(d["years"])
        self.potential.setValue(max(1, min(99, d["potential"])))
        self.jersey.setValue(max(1, min(98, d.get("jersey", 1))))
        self.nationality.setText(str(d.get("nationality", "")))
        hidx = self.handedness.findText(str(d.get("handedness", "Left")))
        self.handedness.setCurrentIndex(hidx if hidx >= 0 else 0)
        for attr, spin in self._attr_spins.items():
            spin.setValue(d[attr])

    def _form_data(self):
        data = {
            "first_name": self.first_name.text().strip(),
            "last_name": self.last_name.text().strip(),
            "age": self.age.value(),
            "position": self.position.currentText(),
            "salary": self.salary.value(),
            "years": self.years.value(),
            "potential": self.potential.value(),
            "jersey": self.jersey.value(),
            "nationality": self.nationality.text().strip(),
            "handedness": self.handedness.currentText(),
        }
        for attr, spin in self._attr_spins.items():
            data[attr] = spin.value()
        return data

    def _apply(self):
        p = self._player
        if p is None:
            return
        d = self._form_data()
        if not d["first_name"] or not d["last_name"]:
            self.editor_status.setText(
                "First and last name are both required — nothing applied.")
            return
        p.first_name, p.last_name = d["first_name"], d["last_name"]
        if hasattr(p, "full_name"):
            try:
                p.full_name = f"{d['first_name']} {d['last_name']}"
            except Exception:
                pass
        p.age = d["age"]
        try:
            from game_classes import PlayerPosition
            p.primary_position = PlayerPosition(d["position"])
        except Exception:
            pass
        contract = getattr(p, "contract", None)
        if contract is not None:
            contract.salary = d["salary"]
            contract.years_remaining = d["years"]
        p.potential = d["potential"]
        p.peak_rating = d["potential"]
        _grade = ("A" if d["potential"] >= 85 else "B" if
                  d["potential"] >= 70 else "C" if d["potential"] >= 55
                  else "D" if d["potential"] >= 40 else "F")
        p.potential_grade = _grade
        p.true_potential_grade = _grade
        p.jersey_number = d["jersey"]
        if d["nationality"]:
            p.nationality = d["nationality"]
        p.handedness = d["handedness"]
        for attr in self._attr_spins:
            setattr(p, attr, d[attr])
        try:
            ovr = int(round(float(p.overall_rating())))
        except Exception:
            ovr = 0
        self.editor_status.setText(
            f"Applied to {d['first_name']} {d['last_name']} — now "
            f"{ovr} OVR. Save your career to keep the edit.")
        # Keep the picker label honest without losing the snapshot.
        idx = self.player_combo.currentIndex()
        if idx >= 0:
            self.player_combo.setItemText(
                idx, f"{d['first_name']} {d['last_name']} "
                     f"({d['position']}, {ovr} OVR) — "
                     f"{getattr(p, 'team_name', '') or 'Free Agent'}")

    def _revert(self):
        if self._player is None or not self._snapshot:
            return
        self._write_form(self._snapshot)
        self._apply()
        self.editor_status.setText("Reverted to the original values.")

    # -- CSV import ---------------------------------------------------------
    def _build_csv_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        # Word-wrap is load-bearing: without it this label's minimum
        # width is the full sentence (~2,379px), QTabWidget sizes to
        # its widest page, and the EDITOR tab clipped off-screen at
        # every window width (beta11 lane F).
        _intro = QLabel(
            "Import a hand-built roster: teams.csv + players.csv "
            "(names required, everything else defaults; attributes "
            "on the ~50 scale, doubled on import; potential is a "
            "1–20 grade; roster_bucket routes roster/ahl/prospects/"
            "free_agent). Validate first — bad rows are named in "
            "plain language. Templates are fictional; a roster file "
            "from elsewhere is yours to license-check (see "
            "ROSTER_SOURCE_OPTIONS.md).")
        _intro.setWordWrap(True)
        lay.addWidget(_intro)
        for label, attr in (("teams.csv", "teams_path"),
                            ("players.csv", "players_path")):
            row = QHBoxLayout()
            row.addWidget(QLabel(label))
            edit = QLineEdit()
            edit.setPlaceholderText(f"Path to {label}…")
            setattr(self, attr, edit)
            row.addWidget(edit, 1)
            browse = QPushButton("Browse…")
            browse.clicked.connect(
                lambda _c=False, e=edit: self._browse(e))
            row.addWidget(browse)
            lay.addLayout(row)
        row = QHBoxLayout()
        templates = QPushButton("Write starter templates…")
        templates.setToolTip(
            "Creates teams.csv + players.csv with example rows in a "
            "folder you pick.")
        templates.clicked.connect(self._templates)
        row.addWidget(templates)
        playable = QPushButton("Write playable fictional league…")
        playable.setToolTip(
            "Creates a full fictional 32-club league (23/club) you "
            "can validate, import and start a career with as-is, "
            "then edit names/ratings in a spreadsheet.")
        playable.clicked.connect(self._playable)
        row.addWidget(playable)
        export = QPushButton("Export current league to CSV…")
        export.setToolTip(
            "Writes the live league (roster/AHL/prospects + free "
            "agents) to teams.csv/players.csv for editing and "
            "re-import. Attributes are halved to the CSV scale.")
        export.clicked.connect(self._export)
        row.addWidget(export)
        validate = QPushButton("Validate")
        validate.setToolTip(
            "Check both files row by row. Errors block import; "
            "warnings import with a note.")
        validate.clicked.connect(self._validate)
        row.addWidget(validate)
        self.import_btn = QPushButton("Import league")
        self.import_btn.setObjectName("primary-btn")
        self.import_btn.setEnabled(False)
        self.import_btn.setToolTip(
            "Build the league from these files. Your running career "
            "is untouched until you start a career below.")
        self.import_btn.clicked.connect(self._import)
        row.addWidget(self.import_btn)
        row.addStretch()
        lay.addLayout(row)
        self.csv_report = QPlainTextEdit()
        self.csv_report.setReadOnly(True)
        self.csv_report.setToolTip("Validation report, row by row.")
        lay.addWidget(self.csv_report, 1)
        self.csv_preview = make_table(
            ["Player", "Team", "Pos", "Age", "Salary"], stretch_col=0)
        lay.addWidget(self.csv_preview, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Start career as"))
        self.import_team = self._cap_combo(QComboBox(), 16)
        row.addWidget(self.import_team, 1)
        self.start_btn = QPushButton("Start career with imported league")
        self.start_btn.setObjectName("primary-btn")
        self.start_btn.setEnabled(False)
        self.start_btn.setToolTip(
            "Replaces the current league with the imported one and "
            "runs new-game setup. If setup fails, your current career "
            "is restored untouched. Save first if you want to keep it.")
        self.start_btn.clicked.connect(self._start_imported)
        row.addWidget(self.start_btn)
        lay.addLayout(row)
        return page

    def _browse(self, edit):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose CSV file", "", "CSV files (*.csv);;All files (*)")
        if path:
            edit.setText(path)

    def _templates(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Folder for starter templates")
        if not folder:
            return
        from csv_roster_importer import write_templates
        teams, players = write_templates(folder)
        self.teams_path.setText(teams)
        self.players_path.setText(players)
        self.csv_report.setPlainText(
            f"Templates written:\n{teams}\n{players}\n"
            "Edit them, then Validate.")

    def _playable(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Folder for playable fictional league")
        if not folder:
            return
        from csv_roster_importer import write_playable_template
        teams, players = write_playable_template(folder)
        self.teams_path.setText(teams)
        self.players_path.setText(players)
        self.csv_report.setPlainText(
            f"Fictional 32-club league written:\n{teams}\n{players}\n"
            "Validate, then Import league, then start the career.")
        self._validate()

    def _export(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Folder for exported CSVs")
        if not folder:
            return
        league = league_of(self.game)
        if league is None:
            self.csv_report.setPlainText(
                "No live league to export — start a career first.")
            return
        from csv_roster_importer import export_league_to_csv
        teams, players = export_league_to_csv(league, folder)
        self.teams_path.setText(teams)
        self.players_path.setText(players)
        self.csv_report.setPlainText(
            f"Exported:\n{teams}\n{players}\n"
            "Edit in a spreadsheet, then Validate to re-import.")
        self._validate()

    def _validate(self):
        errors, warnings, preview, team_names = validate_csv(
            self.teams_path.text().strip(),
            self.players_path.text().strip())
        lines = []
        if errors:
            lines.append(f"{len(errors)} ERROR(S) — import blocked:")
            lines += [f"  ✗ {e}" for e in errors]
        if warnings:
            lines.append(f"{len(warnings)} warning(s) — import allowed:")
            lines += [f"  ! {w}" for w in warnings]
        if not errors and not warnings:
            lines.append("Clean — no errors, no warnings.")
        elif not errors:
            lines.append("No blocking errors. Import is enabled.")
        self.csv_report.setPlainText("\n".join(lines))
        fill_table(self.csv_preview, preview)
        self.import_btn.setEnabled(not errors)
        self._csv_team_names = team_names
        return errors

    def _import(self):
        if self._validate():
            return
        from csv_roster_importer import import_league_from_csv
        try:
            league, stats = import_league_from_csv(
                self.teams_path.text().strip(),
                self.players_path.text().strip())
        except Exception as e:
            self.csv_report.setPlainText(f"Import failed: {e}")
            return
        self._imported = league
        self.import_team.clear()
        for t in league.teams:
            self.import_team.addItem(
                f"{t.team_name} ({len(t.roster)} players)", t.team_name)
        self.start_btn.setEnabled(bool(league.teams))
        self.csv_report.setPlainText(
            f"Imported {stats['teams']} teams, {stats['players']} "
            f"players ({stats['buckets']['roster']} roster, "
            f"{stats['buckets']['ahl']} AHL, "
            f"{stats['buckets']['prospects']} prospects, "
            f"{stats['free_agents']} free agents"
            + (f", {stats['unmatched_team']} with an unknown team "
               "name" if stats.get("unmatched_team") else "")
            + (f", {stats['defaulted_position']} defaulted to centre"
               if stats.get("defaulted_position") else "")
            + "). Pick your club and start the career when ready — "
            "your current career is untouched until then.")

    def _start_imported(self):
        if self._imported is None:
            return
        team = self.import_team.currentData()
        answer = modal.question(
            self, "Start imported career",
            f"Start a new career as {team} with the imported league?\n"
            "The current league will be replaced (save it first if "
            "you want to keep it). If setup fails, it is restored.")
        if answer != QMessageBox.Yes:
            return
        try:
            attach_imported_league(self.game, self._imported, team)
        except Exception as e:
            modal.warning(
                self, "Imported career failed",
                f"Setup failed and your previous career was restored:\n{e}")
            return
        self._imported = None
        self.start_btn.setEnabled(False)
        self.main_window.refresh()
        self.main_window.show_screen("hub")

    def refresh(self):
        teams = [getattr(t, "team_name", "") for t in nhl_teams(self.game)]
        cur = self.team_combo.currentData()
        self.team_combo.blockSignals(True)
        self.team_combo.clear()
        self.team_combo.addItem("All clubs + free agents", None)
        for n in sorted(teams):
            self.team_combo.addItem(n, n)
        self.team_combo.addItem("Free Agent", "Free Agent")
        if cur is None:
            # Default to your club: the alphabetical all-clubs list
            # leads with free agents, whose edits may not persist.
            from .depth_common import user_team_of
            team = user_team_of(self.game)
            cur = getattr(team, "team_name", None)
        if cur is not None:
            idx = self.team_combo.findData(cur)
            if idx >= 0:
                self.team_combo.setCurrentIndex(idx)
        self.team_combo.blockSignals(False)
        self._load_players()
