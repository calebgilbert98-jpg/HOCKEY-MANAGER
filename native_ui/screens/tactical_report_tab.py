"""Post-Game Why tab (Item 6): tactical why-feedback, dense one screen.

Renders tactical_report only: matchup losses, zone entries for/against,
shot quality, every lever's effect + cost, and ranked why explanations
-- all from the recorded game data, whichever generator ran it.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from native_ui.skin import QColor
from PySide6.QtWidgets import (
    QComboBox, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text

_log = logging.getLogger(__name__)

GOOD, BAD, WARN, DIM = (TOKENS["good"], TOKENS["danger"],
                        TOKENS["warn"], TOKENS["muted"])


def _gm(game):
    return safe_call(lambda: getattr(game, "game_manager", None),
                     context="why/gm") or game


def _fmt(v, spec="{:.0f}", dash="—"):
    return dash if v is None else spec.format(v)


def _pct(v):
    return "—" if v is None else f"{v:.0%}"


class TacticalReportTab(QWidget):
    def __init__(self, game, main_window=None, parent=None):
        super().__init__(parent)
        self.game = game
        self.main_window = main_window
        self._results = []
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.setContentsMargins(4, 4, 4, 4)

        top = QHBoxLayout()
        self._headline = QLabel("No game played yet.")
        style_text(self._headline, TOKENS["text"], 16, weight=700)
        top.addWidget(self._headline, 1)
        self._picker = QComboBox()
        self._picker.setMinimumWidth(340)
        self._picker.currentIndexChanged.connect(self._on_pick)
        top.addWidget(self._picker)
        lay.addLayout(top)

        self._strip = QLabel("")
        self._strip.setWordWrap(True)
        style_text(self._strip, DIM, 12)
        lay.addWidget(self._strip)

        cols = QHBoxLayout()
        cols.setSpacing(10)
        left = QVBoxLayout()
        right = QVBoxLayout()
        cols.addLayout(left, 5)
        cols.addLayout(right, 6)
        lay.addLayout(cols, 1)

        self._why_box = QGroupBox("WHY — ranked, from this game's data")
        self._why_lay = QVBoxLayout(self._why_box)
        left.addWidget(self._why_box)

        self._mu_box = QGroupBox("MATCHUPS — high-danger chances by line pair")
        mu_lay = QVBoxLayout(self._mu_box)
        self._mu_table = self._table(
            ["Pair", "HD for–against", "MD", "Goals", "Verdict"])
        mu_lay.addWidget(self._mu_table)
        left.addWidget(self._mu_box, 1)

        self._flow_box = QGroupBox("ENTRIES && SHOT QUALITY")
        self._flow_lay = QVBoxLayout(self._flow_box)
        right.addWidget(self._flow_box)

        self._lever_box = QGroupBox(
            "LEVERS — what each system buys you, and what it costs")
        lev_lay = QVBoxLayout(self._lever_box)
        self._lever_table = self._table(
            ["Lever", "System", "Effect", "Cost"])
        lev_lay.addWidget(self._lever_table)
        right.addWidget(self._lever_box, 1)

        # Item 8: event-grain commentary highlights (priority feed).
        self._comm_box = QGroupBox(
            "COMMENTARY — event-grain highlights by priority")
        self._comm_lay = QVBoxLayout(self._comm_box)
        left.addWidget(self._comm_box)

    @staticmethod
    def _table(headers):
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QTableWidget.NoEditTriggers)
        t.setSelectionMode(QTableWidget.NoSelection)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        t.setFont(QFont(t.font().family(), 11))
        t.setWordWrap(True)
        return t

    # ------------------------------------------------------------ data
    def _user_results(self):
        gm = _gm(self.game)
        user = safe_call(lambda: gm.user_team, context="why/team")
        name = getattr(user, "team_name", None)
        results = safe_call(
            lambda: list(getattr(gm, "game_results", None) or []), [],
            context="why/results") or []
        mine = []
        for r in reversed(results):
            if not isinstance(r, dict):
                continue
            names = {getattr(r.get(k), "team_name", None)
                     or (r.get("tactical_report") or {}).get(
                         "home_name" if k == "home_team" else "away_name")
                     for k in ("home_team", "away_team")}
            if name in names:
                mine.append(r)
            if len(mine) >= 20:
                break
        return name, mine

    def refresh(self):
        name, self._results = self._user_results()
        self._picker.blockSignals(True)
        self._picker.clear()
        for r in self._results:
            rep = r.get("tactical_report") or {}
            label = rep.get("headline") or (
                f"{getattr(r.get('away_team'), 'team_name', '?')} "
                f"{r.get('away_score', '?')} @ "
                f"{getattr(r.get('home_team'), 'team_name', '?')} "
                f"{r.get('home_score', '?')}")
            date = str(r.get("date") or rep.get("date") or "")[:10]
            self._picker.addItem(f"{date}  {label}".strip())
        self._picker.blockSignals(False)
        if self._results:
            self._picker.setCurrentIndex(0)
            self._render(0)
        else:
            self._headline.setText(
                "No game played yet — sim or watch one, then come back "
                "for the why.")
            self._strip.setText("")

    def _on_pick(self, idx):
        if 0 <= idx < len(self._results):
            self._render(idx)

    def _render(self, idx):
        import tactical_report as tr
        gm = _gm(self.game)
        user = safe_call(lambda: gm.user_team, context="why/team")
        name = getattr(user, "team_name", None)
        try:
            rep = tr.report_from_game_result(self._results[idx],
                                             focus_name=name,
                                             teams=getattr(getattr(
                                                 gm, "league", None),
                                                 "teams", None))
        except Exception:
            _log.exception("tactical report failed")
            rep = None
        self._report = rep
        if not rep:
            self._headline.setText("No report could be built for this game.")
            self._strip.setText("")
            return
        color = GOOD if rep["result"] == "W" else \
            BAD if rep["result"] == "L" else WARN
        self._headline.setText(
            f"<span style='color:{color}'>{rep['headline']}</span>")
        e, q = rep["entries"], rep["shot_quality"]
        self._strip.setText(
            f"Generator: {rep['generator']} · Entries "
            f"{_fmt(e['for'])}–{_fmt(e['against'])} "
            f"(controlled {_pct(e['controlled_pct_for'])} vs "
            f"{_pct(e['controlled_pct_against'])}) · xG "
            f"{_fmt(q['xg_for'], '{:.2f}')}–{_fmt(q['xg_against'], '{:.2f}')} "
            f"· Shots {_fmt(q['shots_for'])}–{_fmt(q['shots_against'])} · "
            f"Grade-A {_fmt(q['grade_a_for'])}–{_fmt(q['grade_a_against'])}"
            + (f" · Not recorded: {'; '.join(rep['unavailable'])}"
               if rep["unavailable"] else ""))
        self._render_why(rep)
        self._render_commentary(rep)
        self._render_matchups(rep)
        self._render_flow(rep)
        self._render_levers(rep)

    @staticmethod
    def _clear(lay):
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _render_why(self, rep):
        self._clear(self._why_lay)
        for i, w in enumerate(rep["why"], 1):
            lab = QLabel(f"<b>{i}. [{w['kind']}]</b> {w['text']}"
                         + (f"<br><span style='color:{WARN}'>→ "
                            f"{w['adjustment']}</span>"
                            if w["adjustment"] else ""))
            lab.setWordWrap(True)
            style_text(lab, TOKENS["text"], 12)
            self._why_lay.addWidget(lab)

    def _render_commentary(self, rep):
        self._clear(self._comm_lay)
        comm = rep.get("commentary") or {}
        if not comm.get("available"):
            lab = QLabel(
                "No event-grain commentary recorded for this game "
                "(generator or save predates the commentary table).")
            lab.setWordWrap(True)
            style_text(lab, DIM, 12)
            self._comm_lay.addWidget(lab)
            return
        cats = comm.get("by_category") or {}
        top = " · ".join(f"{k} {v}" for k, v in
                         sorted(cats.items(), key=lambda kv: -kv[1])[:5])
        head = QLabel(f"{comm.get('total_lines', 0)} lines · {top}")
        head.setWordWrap(True)
        style_text(head, DIM, 11)
        self._comm_lay.addWidget(head)
        for h in comm.get("highlights") or []:
            clock = h.get("clock") or 0
            stamp = f"P{h.get('period', 1)} {int(clock // 60)}:" \
                f"{int(clock % 60):02d}"
            lab = QLabel(f"<span style='color:{DIM}'>{stamp}</span> "
                         f"{h.get('text', '')}")
            lab.setWordWrap(True)
            style_text(lab, TOKENS["text"], 12)
            self._comm_lay.addWidget(lab)

    def _render_matchups(self, rep):
        rows = rep["matchups"]
        t = self._mu_table
        t.setRowCount(len(rows) if rows else 1)
        if not rows:
            t.setItem(0, 0, QTableWidgetItem(
                "No dangerous chances tagged to a line pair."))
            t.setSpan(0, 0, 1, 5)
            return
        t.clearSpans()
        for col, w in enumerate((150, 110, 70, 70)):
            t.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.Interactive)
            t.setColumnWidth(col, w)
        for i, r in enumerate(rows):
            vals = [f"Your {r['my_line']} vs their {r['their_line']}",
                    f"{r['hd_for']}–{r['hd_against']}",
                    f"{r['md_for']}–{r['md_against']}",
                    f"{r['goals_for']}–{r['goals_against']}",
                    r["verdict"] or "—"]
            for j, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if r["hd_diff"] <= -2 or r["goal_diff"] <= -1:
                    item.setForeground(QColor(BAD))
                elif r["hd_diff"] >= 2 or r["goal_diff"] >= 1:
                    item.setForeground(QColor(GOOD))
                t.setItem(i, j, item)
        t.resizeRowsToContents()

    def _render_flow(self, rep):
        self._clear(self._flow_lay)
        e, q, f, o = (rep["entries"], rep["shot_quality"],
                       rep["focus"], rep["opp"])
        lines = [
            f"Entries for–against: {_fmt(e['for'])}–{_fmt(e['against'])}"
            f" (diff {_fmt(e['diff'], '{:+.0f}')}, share {_pct(e['share'])})",
            f"Controlled: {_fmt(e['controlled_for'])}–"
            f"{_fmt(e['controlled_against'])} "
            f"({_pct(e['controlled_pct_for'])} of yours, "
            f"{_pct(e['controlled_pct_against'])} of theirs) · "
            f"Dump-ins {_fmt(e['dump_for'])}–{_fmt(e['dump_against'])}",
            f"xG {_fmt(q['xg_for'], '{:.2f}')}–"
            f"{_fmt(q['xg_against'], '{:.2f}')} "
            f"(share {_pct(q['xg_share'])}) · xG/shot "
            f"{_fmt(q['xg_per_shot_for'], '{:.3f}')} vs "
            f"{_fmt(q['xg_per_shot_against'], '{:.3f}')}",
            f"Grade mix you: A {_fmt(q['grade_a_for'])} / B "
            f"{_fmt(q['grade_b_for'])} / C {_fmt(q['grade_c_for'])} · "
            f"them: A {_fmt(q['grade_a_against'])} / B "
            f"{_fmt(q['grade_b_against'])} / C {_fmt(q['grade_c_against'])}",
            f"Finishing {_fmt(q['finishing'], '{:+.2f}')} goals vs xG · "
            f"Goaltending {_fmt(q['goaltending'], '{:+.2f}')} GSAx",
            f"PP {_fmt(f['pp_goals'])}/{_fmt(f['pp_opp'])} · "
            f"PK against {_fmt(o['pp_goals'])}/{_fmt(o['pp_opp'])} · "
            f"Faceoffs {_fmt(f['faceoffs_won'])}–"
            f"{_fmt(f['faceoffs_lost'])} · Hits {_fmt(f['hits'])}–"
            f"{_fmt(o['hits'])}",
        ]
        for line in lines:
            lab = QLabel(line)
            lab.setWordWrap(True)
            style_text(lab, TOKENS["text"], 12)
            self._flow_lay.addWidget(lab)

    def _render_levers(self, rep):
        t = self._lever_table
        rows = rep["levers"]
        t.setRowCount(len(rows))
        for col, w in ((0, 105), (1, 140)):
            t.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.Interactive)
            t.setColumnWidth(col, w)
        def _short(parts):
            shown = [p for p in parts
                     if not p.startswith("Room still learning")]
            text = " · ".join(shown[:3])
            if len(shown) > 3:
                text += f" · +{len(shown) - 3} more (hover)"
            return text
        for i, r in enumerate(rows):
            for j, v in enumerate((r["category_label"], r["system_name"],
                                   _short(r["effects"]),
                                   _short(r["costs"]))):
                item = QTableWidgetItem(v)
                item.setToolTip(r["effect_text"] if j == 2 else
                                r["cost_text"] if j == 3 else v)
                if j == 2:
                    item.setForeground(QColor(GOOD))
                elif j == 3:
                    item.setForeground(QColor(WARN))
                t.setItem(i, j, item)
        t.resizeRowsToContents()
