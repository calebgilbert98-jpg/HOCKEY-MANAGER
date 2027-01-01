"""Lane D (Claude C, 2027-01-01): a client's lines reach the host, and
the host dresses only healthy NHL-roster players.

1. LinesScreen._save wrote `user_team.lineup` on the client's own copy
   with no `set_lines` route, so a client's lines (the main daily MP
   action) vanished on the next sync.
2. GameManager._mp_set_lines resolved ids through `_mp_team_player`,
   which also searches the AHL roster and prospects, with no injury
   check; the sim dresses a stored lineup as it is."""
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "mp_adversarial"))
try:
    import PySide6  # noqa: F401
except ImportError:  # local runs without Qt: the repo's stub is enough
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))

from fakeapp import ChaosApp, make_player  # noqa: E402


def _ids(app):
    r = app.team_a.roster            # 0-1 goalies, 2.. skaters
    return [str(p.id) for p in r]


def _lines(ids, **over):
    lines = {"Forwards": [ids[2:5], ids[5:8], ids[8:11], ids[11:14]],
             "Defense": [ids[14:16], ids[16:18], ids[18:20]],
             "Goalies": ids[0:2]}
    lines.update(over)
    return lines


# ------------------------------------------------------------- host
def test_host_stores_a_legal_lineup():
    app = ChaosApp()
    ok, msg = app._mp_set_lines({"lines": _lines(_ids(app))},
                                app.team_a, "Mgr")
    assert ok, msg
    assert app.team_a.lineup.get("F1_LW") is app.team_a.roster[2]


def test_host_refuses_an_ahl_player_or_prospect():
    app = ChaosApp()
    farm = make_player("farm1", last="Farm")
    kid = make_player("kid1", last="Kid")
    app.team_a.ahl_roster.append(farm)
    app.team_a.prospects.append(kid)
    ids = _ids(app)
    for extra in (farm, kid):
        bad = _lines(ids, Forwards=[[str(extra.id)] + ids[3:5],
                                    ids[5:8], ids[8:11], ids[11:14]])
        app.team_a.lineup = {}
        ok, msg = app._mp_set_lines({"lines": bad}, app.team_a, "Mgr")
        assert not ok and "NHL roster" in msg
        assert app.team_a.lineup == {}          # nothing stored


def test_host_refuses_an_injured_player():
    app = ChaosApp()
    hurt = app.team_a.roster[2]
    hurt.is_injured = True
    app.team_a.lineup = {}
    ok, msg = app._mp_set_lines({"lines": _lines(_ids(app))},
                                app.team_a, "Mgr")
    assert not ok and "injured" in msg
    hurt.is_injured = False
    hurt.ir_status = "LTIR"
    ok, _ = app._mp_set_lines({"lines": _lines(_ids(app))},
                              app.team_a, "Mgr")
    assert not ok


# ----------------------------------------------------------- client
import native_ui.screens.lines as lines_mod  # noqa: E402

LinesScreen = lines_mod.LinesScreen


def _slot_map():
    p = {k: NS(id=f"id-{k}") for k in (
        [f"{pos}{i}" for i in range(1, 5) for pos in ("LW", "C", "RW")]
        + [f"D{i}" for i in range(1, 7)] + ["G1", "G2",
           "PP1_LW", "PP1_C", "PP1_RW", "PP1_D1", "PP1_D2",
           "PK1_F1", "PK1_F2", "PK1_D1", "PK1_D2"])}
    return p


def test_payload_matches_the_host_shape():
    pay = LinesScreen._mp_lines_payload(_slot_map())
    assert pay["Forwards"][0] == ["id-LW1", "id-C1", "id-RW1"]
    assert pay["Forwards"][3] == ["id-LW4", "id-C4", "id-RW4"]
    assert pay["Defense"] == [["id-D1", "id-D2"], ["id-D3", "id-D4"],
                              ["id-D5", "id-D6"]]
    assert pay["Goalies"] == ["id-G1", "id-G2"]
    assert pay["PP1"] == {"Forwards": ["id-PP1_LW", "id-PP1_C",
                                       "id-PP1_RW"],
                          "Defense": ["id-PP1_D1", "id-PP1_D2"]}
    assert pay["PK1"] == {"Forwards": ["id-PK1_F1", "id-PK1_F2"],
                          "Defense": ["id-PK1_D1", "id-PK1_D2"]}
    assert pay["PP2"] == {"Forwards": [], "Defense": []}
    empty = LinesScreen._mp_lines_payload({})
    assert empty["Forwards"][0] == [None, None, None]


def _fake_screen(routed, sent, team):
    full = {"LW1": NS(id="7", is_injured=False, ir_status="None")}

    def route(action, params):
        sent.append((action, params))
        return routed
    return NS(_line_tabs={"es": NS(get_slot_map=lambda: full)},
              SITUATION_GROUPS={}, _mp_route=route,
              _mp_lines_payload=LinesScreen._mp_lines_payload,
              _to_sim_format=LinesScreen._to_sim_format,
              game=NS(user_team=team),
              _take_snapshot=lambda: None, _render_overview=lambda: None)


def test_client_save_goes_to_the_host_not_the_local_copy(monkeypatch):
    shown = []
    monkeypatch.setattr(lines_mod.modal, "information",
                        lambda *a, **k: shown.append(a[-1]))
    monkeypatch.setattr(lines_mod.modal, "warning",
                        lambda *a, **k: shown.append(a[-1]))
    team = NS(lineup={"old": 1})
    sent = []
    LinesScreen._save(_fake_screen(True, sent, team))
    assert sent and sent[0][0] == "set_lines"
    assert sent[0][1]["lines"]["Forwards"][0][0] == "7"
    assert team.lineup == {"old": 1}            # host owns it
    assert "sent to the host" in shown[-1]


def test_single_player_save_still_writes_locally(monkeypatch):
    monkeypatch.setattr(lines_mod.modal, "information", lambda *a, **k: None)
    monkeypatch.setattr(lines_mod.modal, "warning", lambda *a, **k: None)
    team = NS(lineup={})
    LinesScreen._save(_fake_screen(False, [], team))
    assert team.lineup.get("F1_LW") is not None
