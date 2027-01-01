"""CSV roster import for starting a NEW career only.

No attribute editing (Caleb, 2026-12-30): the former live Player
Editor tab and the export-live-league-to-CSV path are removed, so a
running career cannot be edited in-game or exported, edited in a
spreadsheet and re-imported. Importing a hand-built league replaces
the league only by starting a fresh career with it.
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox,
    QLineEdit, QFileDialog, QPlainTextEdit, QMessageBox,
)

from native_ui.dialogs import modal

from .base import BaseScreen
from .depth_common import make_table, fill_table



# Validation + career attach live in csv_roster_importer (headless,
# unit-tested with synthetic CSVs); re-exported here for callers that
# imported them from this screen.
from csv_roster_importer import validate_csv_files as validate_csv  # noqa: E402,F401
from csv_roster_importer import attach_imported_league  # noqa: E402,F401


class PlayerEditorScreen(BaseScreen):
    title = "CSV Roster Import"

    def _build_body(self):
        # No attribute editing anywhere (Caleb, 2026-12-30): this
        # screen only imports a hand-built league to START a new
        # career. It cannot edit a live player, and there is no
        # export-live-league path to edit-and-reimport a career.
        self._imported = None
        self._layout.addWidget(self._build_csv_tab(), 1)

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
            "then start a career with it as-is.")
        playable.clicked.connect(self._playable)
        row.addWidget(playable)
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
        # PD-28: the Dec-30 no-attribute-editing rewrite dropped
        # _cap_combo but kept this use, so the screen never built.
        self.import_team = QComboBox()
        self.import_team.setMinimumContentsLength(16)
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
        try:
            teams, players = write_templates(folder)
        except OSError as e:
            self.csv_report.setPlainText(f"Could not write there: {e}")
            return
        self.teams_path.setText(teams)
        self.players_path.setText(players)
        self.csv_report.setPlainText(
            f"Templates written:\n{teams}\n{players}\n"
            "Fill them in, then Validate.")

    def _playable(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Folder for playable fictional league")
        if not folder:
            return
        from csv_roster_importer import write_playable_template
        try:
            teams, players = write_playable_template(folder)
        except OSError as e:
            self.csv_report.setPlainText(f"Could not write there: {e}")
            return
        self.teams_path.setText(teams)
        self.players_path.setText(players)
        self.csv_report.setPlainText(
            f"Fictional 32-club league written:\n{teams}\n{players}\n"
            "Validate, then Import league, then start the career.")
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
        gm = getattr(self.game, "game_manager", None) or self.game
        if getattr(gm, "mp_client", None) is not None \
                or getattr(gm, "mp_host", None) is not None:
            modal.information(
                self, "Start imported career",
                "Leave the multiplayer game first: this replaces the "
                "whole league.")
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
        pass
