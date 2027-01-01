"""Expansion protection screen: the human GM picks his own protected list.

Caleb's ruling (2027-01-01): before an expansion draft, a human club's
GM chooses which players to protect instead of the game choosing for
him. The engine already takes a per-club list
(``expansion_live.run_expansion(..., overrides={team_name: [ids]})``);
this dialog builds that list and checks it with the same rules the
engine uses (``commissioner_era.validate_protection_list``).

Nothing here shows true ratings: the suggested list is ranked by the
public (market) estimate, and the table shows position, age, contract,
no-movement clause and whether the player is exempt.
"""
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)
from PySide6.QtCore import Qt

from native_ui.theme import style_text


# --- engine-free helpers (tested without Qt) -------------------------------
def club_pool(team):
    """[(player, info_dict)] for every player the draft could take from
    this club: NHL roster plus contracted farm list, no emergency fillers
    (the same pool ``expansion_live.build_protection_lists`` uses)."""
    import expansion_live as ex
    seen, out = set(), []
    for p in (list(getattr(team, "roster", None) or [])
              + list(getattr(team, "ahl_roster", None) or [])):
        if id(p) in seen or getattr(p, "emergency_filler", False):
            continue
        seen.add(id(p))
        out.append((p, ex.player_expansion_dict(p)))
    return out


def slot_limits(scheme):
    """{'F': n, 'D': n, 'G': n} or {'S': n, 'G': n} for a pooled scheme."""
    import commissioner_era as ce
    r = ce.PROTECTION_SCHEMES[scheme]
    if r.skaters is not None:
        return {"S": r.skaters, "G": r.goalies}
    return {"F": r.forwards, "D": r.defence, "G": r.goalies}


def _group(info, limits):
    import commissioner_era as ce
    g = ce.position_group(info["position"])
    return "S" if ("S" in limits and g != "G") else g


def counts(pool, chosen_ids, scheme):
    """{group: (used, limit)} for the chosen list."""
    limits = slot_limits(scheme)
    used = {k: 0 for k in limits}
    for _p, info in pool:
        if info["id"] in chosen_ids:
            used[_group(info, limits)] += 1
    return {k: (used[k], limits[k]) for k in limits}


def _public_rank(player):
    try:
        import salary_cap_system as scs
        return float(scs._public_belief_overall(player))
    except Exception:
        return 0.0


def suggested_list(pool, scheme):
    """A legal starting list: no-movement players first, then the best by
    the public estimate, exempt players left out (they are safe anyway)."""
    import commissioner_era as ce
    limits = slot_limits(scheme)
    left = dict(limits)
    picks = []
    order = sorted(
        [(p, i) for p, i in pool if not ce.is_exempt(i, scheme)],
        key=lambda pi: (-bool(pi[1].get("nmc")), -_public_rank(pi[0]),
                        str(pi[1]["id"])))
    for _p, info in order:
        g = _group(info, limits)
        if left.get(g, 0) > 0:
            left[g] -= 1
            picks.append(info["id"])
    return picks


def check(pool, chosen_ids, scheme):
    """(ok, errors, warnings) with the engine's own rules. Errors that
    are only about the exposure minimums don't block: the engine waives
    those when the club has nobody who qualifies to expose."""
    import commissioner_era as ce
    dicts = [i for _p, i in pool]
    res = ce.validate_protection_list(dicts, list(chosen_ids), scheme)
    hard = [e for e in res.errors if "exposed" not in e]
    soft = [e for e in res.errors if "exposed" in e]
    return (not hard, hard, list(res.warnings) + soft)


# --- dialog ------------------------------------------------------------------
_COLS = ["Protect", "Player", "Pos", "Age", "Cap hit", "Years", "NMC",
         "Exempt"]


class ExpansionProtectionDialog(QDialog):
    """Pick the club's protected list. ``protected_ids()`` after Accepted."""

    def __init__(self, team, scheme="7-3-1", parent=None):
        super().__init__(parent)
        import commissioner_era as ce
        self.team, self.scheme = team, scheme
        self.pool = club_pool(team)
        self.setWindowTitle("Expansion Draft: Protect Your Players")
        self.setMinimumSize(720, 560)
        lay = QVBoxLayout(self)
        head = QLabel(
            f"{getattr(team, 'team_name', 'Your club')}: choose who to "
            f"protect ({scheme}). Everyone else on your NHL roster and "
            "farm list can be taken. First- and second-year pros are "
            "exempt and safe without a slot; no-movement clauses must "
            "be protected.")
        head.setWordWrap(True)
        style_text(head, "text_strong", 13, 700)
        lay.addWidget(head)
        self._counts = QLabel("")
        lay.addWidget(self._counts)
        self._table = QTableWidget()
        self._table.setRowCount(len(self.pool))
        self._table.setColumnCount(len(_COLS))
        self._table.setHorizontalHeaderLabels(_COLS)
        chosen = set(suggested_list(self.pool, scheme))
        for row, (p, info) in enumerate(self.pool):
            box = QTableWidgetItem("")
            exempt = ce.is_exempt(info, scheme)
            if exempt:
                box.setFlags(Qt.ItemIsEnabled)
            else:
                box.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                box.setCheckState(Qt.Checked if info["id"] in chosen
                                  else Qt.Unchecked)
            box.setData(Qt.UserRole, info["id"])
            self._table.setItem(row, 0, box)
            contract = getattr(p, "contract", None)
            cells = [getattr(p, "full_name", "?"), info["position"],
                     str(getattr(p, "age", "")),
                     f"${info['salary'] / 1e6:.2f}M",
                     str(getattr(contract, "years_remaining", "") or ""),
                     "Yes" if info.get("nmc") else "",
                     "Yes" if exempt else ""]
            for c, val in enumerate(cells, start=1):
                it = QTableWidgetItem(str(val))
                it.setFlags(Qt.ItemIsEnabled)
                self._table.setItem(row, c, it)
        self._table.itemChanged.connect(lambda _i: self._refresh())
        lay.addWidget(self._table, 1)
        self._msg = QLabel("")
        self._msg.setWordWrap(True)
        lay.addWidget(self._msg)
        row = QHBoxLayout()
        sug = QPushButton("Suggest a list")
        sug.clicked.connect(self._suggest)
        row.addWidget(sug)
        row.addStretch()
        cancel = QPushButton("Cancel expansion")
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        self._ok = QPushButton("Protect these players")
        self._ok.clicked.connect(self.accept)
        row.addWidget(self._ok)
        lay.addLayout(row)
        self._refresh()

    def protected_ids(self):
        out = []
        for row in range(self._table.rowCount()):
            it = self._table.item(row, 0)
            if it is not None and it.checkState() == Qt.Checked:
                out.append(it.data(Qt.UserRole))
        return out

    def _suggest(self):
        chosen = set(suggested_list(self.pool, self.scheme))
        for row in range(self._table.rowCount()):
            it = self._table.item(row, 0)
            if it is not None and it.flags() & Qt.ItemIsUserCheckable:
                it.setCheckState(Qt.Checked if it.data(Qt.UserRole) in chosen
                                 else Qt.Unchecked)
        self._refresh()

    def _refresh(self):
        ids = set(self.protected_ids())
        names = {"F": "Forwards", "D": "Defence", "G": "Goalies",
                 "S": "Skaters"}
        self._counts.setText("   ".join(
            f"{names[k]} {u}/{lim}" for k, (u, lim)
            in counts(self.pool, ids, self.scheme).items()))
        ok, errors, warnings = check(self.pool, ids, self.scheme)
        self._ok.setEnabled(ok)
        self._msg.setText("\n".join(errors) if errors
                          else "\n".join(warnings))
