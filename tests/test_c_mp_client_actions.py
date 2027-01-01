"""Lane D (Claude C, 2027-01-01): a client's captaincy pick and buyout
reach the host.

CaptainsScreen._save called gm._persist_captaincy_pick and
FinancesScreen._execute_buyout called buyout_window.execute_buyout on
the client's own copy of the league. The host never heard about either
(the set_captaincy and buyout_player actions existed but were unused),
so the change vanished on the next sync, and the host's cooldown,
deposition fallout, dead cap and re-sign ban never ran."""
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import PySide6  # noqa: F401
except ImportError:  # local runs without Qt: the repo's stub is enough
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))

import native_ui.screens.captains as cap_mod  # noqa: E402
import native_ui.screens.finances as fin_mod  # noqa: E402


def _player(pid, name):
    return NS(id=pid, full_name=name, captaincy="")


class _Combo:
    def __init__(self, p):
        self._p = p

    def currentData(self):
        return self._p


def _captains_screen(routed, sent, persisted, gm):
    c, a1, a2 = _player(1, "Cap"), _player(2, "Alt One"), _player(3, "Alt Two")
    status = []

    def route(action, params, team=None):
        sent.append((action, params))
        return routed
    return NS(_combos={"c": _Combo(c), "a1": _Combo(a1), "a2": _Combo(a2)},
              _validate_pick=lambda *a: None,
              _team=lambda: NS(team_name="Client"),
              _speak_first=lambda cap, team: True,
              _mp_route=route, game=NS(game_manager=gm),
              _status=NS(setText=status.append), _roster=lambda: [c, a1, a2],
              refresh=lambda: None), status


def test_client_captaincy_goes_to_the_host(monkeypatch):
    persisted, sent = [], []
    gm = NS(_persist_captaincy_pick=lambda *a, **k: persisted.append((a, k)),
            _captaincy_choice_pending=True)
    monkeypatch.setattr(cap_mod.modal, "information", lambda *a, **k: None)
    scr, status = _captains_screen(True, sent, persisted, gm)
    cap_mod.CaptainsScreen._save(scr)
    assert sent == [("set_captaincy",
                     {"captain_id": "1", "alt_ids": ["2", "3"],
                      "deposition": {"talked": True}})]
    assert persisted == []                      # no local write
    assert gm._captaincy_choice_pending is False
    assert "Sent to the host" in status[-1]


def test_single_player_captaincy_still_saves_locally(monkeypatch):
    persisted, sent = [], []
    gm = NS(_persist_captaincy_pick=lambda *a, **k: persisted.append((a, k)),
            _captaincy_choice_pending=True)
    monkeypatch.setattr(cap_mod.modal, "information", lambda *a, **k: None)
    scr, _status = _captains_screen(False, sent, persisted, gm)
    cap_mod.CaptainsScreen._save(scr)
    assert persisted and persisted[0][0][1:] == (
        "Cap", "Alt One", "Alt Two")
    assert persisted[0][1] == {"talked": True}


def _finances_screen(routed, sent):
    p = NS(id=44, full_name="Bought Out")

    def route(action, params, team=None):
        sent.append((action, params))
        return routed
    return NS(_buyout_selected={"player": p, "name": "Bought Out",
                                "cap_hit": 1, "buyout_cost": 1,
                                "annual_dead": 1, "dead_years": 1},
              _team=NS(team_name="Client"), _mp_route=route,
              game=NS(league=NS(season_year=2031)), refresh=lambda: None)


def _patch_fin(monkeypatch, executed, shown):
    import buyout_window
    monkeypatch.setattr(fin_mod, "_buyout_window_ok", lambda g: (True, ""))
    if not hasattr(fin_mod.QMessageBox, "Yes"):       # the Qt stub
        monkeypatch.setattr(fin_mod, "QMessageBox", NS(Yes=1, No=0))
    monkeypatch.setattr(fin_mod.modal, "question",
                        lambda *a, **k: fin_mod.QMessageBox.Yes)
    monkeypatch.setattr(fin_mod.modal, "information",
                        lambda *a, **k: shown.append(a[-1]))
    monkeypatch.setattr(fin_mod.modal, "critical",
                        lambda *a, **k: shown.append(a[-1]))

    def execute(league, team, player, season_year=None):
        executed.append((player, season_year))
        return 1, 1, 1, [(season_year, 1)]       # total, annual, years, rows
    monkeypatch.setattr(buyout_window, "execute_buyout", execute)


def test_client_buyout_goes_to_the_host(monkeypatch):
    executed, shown, sent = [], [], []
    _patch_fin(monkeypatch, executed, shown)
    fin_mod.FinancesScreen._execute_buyout(_finances_screen(True, sent))
    assert sent == [("buyout_player", {"player_id": "44"})]
    assert executed == []
    assert "sent to the host" in shown[-1]


def test_single_player_buyout_still_runs_locally(monkeypatch):
    executed, shown, sent = [], [], []
    _patch_fin(monkeypatch, executed, shown)
    fin_mod.FinancesScreen._execute_buyout(_finances_screen(False, sent))
    assert [(p.id, season) for p, season in executed] == [(44, 2032)]
