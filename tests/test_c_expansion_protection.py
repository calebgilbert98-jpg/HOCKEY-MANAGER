"""Claude C (2027-01-01), Caleb's ruling: before an expansion draft the
human GM picks his own protected list. The League Office's expansion
passed no overrides, so the game auto-protected every club, the human
one included."""
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "mp_adversarial")]
try:
    import PySide6  # noqa: F401
except ImportError:  # local runs without Qt: the repo's stub is enough
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))

import commissioner_era as ce  # noqa: E402
import native_ui.dialogs.expansion_protection as xp  # noqa: E402
from fakeapp import make_player, make_team  # noqa: E402
from game_classes import PlayerPosition as PP  # noqa: E402


def _club():
    t = make_team("Human Club", n_players=0)
    pos = [PP.CENTER] * 6 + [PP.LEFT_WING] * 4 + [PP.RIGHT_WING] * 4 \
        + [PP.LEFT_DEFENSE] * 4 + [PP.RIGHT_DEFENSE] * 3 + [PP.GOALIE] * 3
    t.roster = []
    for i, p in enumerate(pos):
        pl = make_player(100 + i, pos=p, age=28)
        pl.nhl_games_played = 400          # veterans: not exempt
        pl.seasons_played = 6
        t.roster.append(pl)
    t.ahl_roster = []
    return t


def test_suggested_list_fills_the_scheme_and_is_legal():
    pool = xp.club_pool(_club())
    ids = xp.suggested_list(pool, "7-3-1")
    c = xp.counts(pool, set(ids), "7-3-1")
    assert c == {"F": (7, 7), "D": (3, 3), "G": (1, 1)}
    ok, errors, _w = xp.check(pool, ids, "7-3-1")
    assert ok, errors


def test_check_rejects_too_many_forwards():
    pool = xp.club_pool(_club())
    fwd = [i["id"] for _p, i in pool
           if ce.position_group(i["position"]) == "F"]
    ok, errors, _w = xp.check(pool, fwd[:9], "7-3-1")
    assert not ok and errors


def test_pooled_scheme_counts_skaters_together():
    pool = xp.club_pool(_club())
    ids = xp.suggested_list(pool, "8-1")
    assert xp.counts(pool, set(ids), "8-1") == {"S": (8, 8), "G": (1, 1)}


def test_expansion_passes_the_gms_list(monkeypatch):
    import expansion_live as ex
    import native_ui.screens.gm_options as gmo
    team = _club()
    seen = {}
    monkeypatch.setattr(ex, "run_expansion",
                        lambda league, specs, mode="auto", overrides=None, **k:
                        seen.update(overrides=overrides) or {"queued": True})
    texts = iter([("Quebec City", True), ("Nordiques", True)])
    monkeypatch.setattr(gmo.modal, "get_text", lambda *a, **k: next(texts))
    monkeypatch.setattr(gmo.modal, "information", lambda *a, **k: None)
    league = NS(teams=[team])
    scr = NS(_league_or_warn=lambda: league)
    scr._expansion_protection = lambda lg: {team.team_name: ["p100"]}
    cls = next(v for v in vars(gmo).values()
               if isinstance(v, type) and hasattr(v, "league_office_expansion"))
    cls.league_office_expansion(scr)
    assert seen["overrides"] == {"Human Club": ["p100"]}


def test_cancel_stops_the_expansion(monkeypatch):
    import expansion_live as ex
    import native_ui.screens.gm_options as gmo
    called = []
    monkeypatch.setattr(ex, "run_expansion", lambda *a, **k: called.append(1))
    texts = iter([("Quebec City", True), ("Nordiques", True)])
    monkeypatch.setattr(gmo.modal, "get_text", lambda *a, **k: next(texts))
    scr = NS(_league_or_warn=lambda: NS(teams=[]),
             _expansion_protection=lambda lg: False)
    cls = next(v for v in vars(gmo).values()
               if isinstance(v, type) and hasattr(v, "league_office_expansion"))
    cls.league_office_expansion(scr)
    assert called == []


def test_dialog_under_real_qt():
    """Runs where real PySide6 is installed (CI); the local Qt stub has
    no table items with flags."""
    import pytest
    qtw = pytest.importorskip("PySide6.QtWidgets")
    if not hasattr(qtw.QTableWidgetItem, "setFlags"):
        pytest.skip("Qt stub, not real PySide6")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = qtw.QApplication.instance() or qtw.QApplication([])
    from PySide6.QtCore import Qt
    dlg = xp.ExpansionProtectionDialog(_club(), "7-3-1")
    assert len(dlg.protected_ids()) == 11 and dlg._ok.isEnabled()
    # Tick one forward too many: the list is illegal and can't be sent.
    for row in range(dlg._table.rowCount()):
        it = dlg._table.item(row, 0)
        pos = dlg._table.item(row, 2).text()
        if it.checkState() == Qt.Unchecked and pos in ("C", "LW", "RW"):
            it.setCheckState(Qt.Checked)
            break
    assert not dlg._ok.isEnabled()
    dlg._suggest()
    assert dlg._ok.isEnabled()
    assert app is not None
