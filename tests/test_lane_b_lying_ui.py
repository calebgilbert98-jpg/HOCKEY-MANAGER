"""Lane B lying-UI fixes: AHL tab, Depth==Lines source, injured
dressed flag/warn, preseason leaders fallback, save metadata/
Properties/hub routing."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


_POS = {"C": "CENTER", "LW": "LEFT_WING", "RW": "RIGHT_WING",
        "LD": "LEFT_DEFENSE", "RD": "RIGHT_DEFENSE", "G": "GOALIE"}


def make_player(pid, pos="C", ovr=80, age=26, name=None):
    from game_classes import PlayerPosition
    pp = PlayerPosition[_POS[pos]]
    p = SimpleNamespace(
        id=pid, full_name=name or f"Player {pid}", age=age,
        primary_position=pp, position=pp,
        overall=ovr / 100.0, potential=ovr + 5, potential_grade="B",
        morale=70, jersey_number=9, games_played=0, goals=0, assists=0,
        points=0, plus_minus=0, avg_toi="0:00", captaincy=None,
        is_injured=False, games_remaining_injured=0, ir_status="None",
        contract=SimpleNamespace(salary=1_000_000, years_remaining=2),
        stats=SimpleNamespace(games_played=0, goals=0, assists=0),
        season_history=[], prior_season_stats=None)
    p.overall_rating = lambda ovr=ovr: ovr
    return p


def make_team(roster, ahl=None, name="Boston Bruins"):
    return SimpleNamespace(
        team_name=name, roster=roster, ahl_roster=ahl or [],
        prospects=[], staff=[], scouting_reports={}, lineup={},
        wins=0, losses=0, otl=0, division="", conference="")


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)


def full_roster():
    positions = ["LW", "C", "RW"] * 4 + ["LD", "RD"] * 3 + ["G", "G"]
    return [make_player(f"p{i}", pos, ovr=88 - i)
            for i, pos in enumerate(positions)]


# 1 -- AHL Roster tab shows the affiliate roster, not standings -------

def test_ahl_tab_shows_18_affiliate_players(app):
    from native_ui.screens.roster import RosterScreen
    ahl = [make_player(f"a{i}", ("LW", "C", "RW", "LD", "RD", "G")[i % 6],
                       ovr=70, name=f"Farmhand {i}") for i in range(18)]
    team = make_team(full_roster(), ahl=ahl)
    nav = []
    game = SimpleNamespace(user_team=team,
                           game_manager=SimpleNamespace(user_team=team))
    mw = SimpleNamespace(show_screen=nav.append, game=game)
    scr = RosterScreen(game, mw)
    scr.refresh()
    scr._tabs.setCurrentIndex(1)  # AHL Roster
    assert scr._tabs.currentIndex() == 1       # stayed on the tab
    assert nav == []                            # no bounce to standings
    table = scr._views["ahl"]["table"]
    names = {table.item(r, 1).text() for r in range(table.rowCount())
             if table.item(r, 1) and table.item(r, 1).text()}
    assert len([n for n in names if n.startswith("Farmhand")]) == 18
    assert any("Farmhand 0" in n for n in names)


# 2 -- Depth Chart reads the same lineup source as Lines -------------

def test_depth_flat_nested_sim_invariant():
    from native_ui.screens.lineup_source import depth_units, normalize_lineup
    players = full_roster()
    flat = {}
    slots = ([f"{pos}{n}" for n in range(1, 5) for pos in ("LW", "C", "RW")]
             + [f"D{n}" for n in range(1, 7)] + ["G1", "G2"])
    # GM's own (scrambled) order -- not best-lines order.
    order = list(reversed(players))
    flat = dict(zip(slots, order))
    nested = {
        "Forwards": [[flat[f"LW{n}"], flat[f"C{n}"], flat[f"RW{n}"]]
                     for n in range(1, 5)],
        "Defense": [[flat[f"D{n * 2 + 1}"], flat[f"D{n * 2 + 2}"]]
                    for n in range(3)],
        "Goalies": [flat["G1"], flat["G2"]],
    }
    sim = {}
    for n in range(1, 5):
        for pos in ("LW", "C", "RW"):
            sim[f"F{n}_{pos}"] = flat[f"{pos}{n}"]
    for n in range(1, 4):
        sim[f"D{n}_L"] = flat[f"D{(n - 1) * 2 + 1}"]
        sim[f"D{n}_R"] = flat[f"D{(n - 1) * 2 + 2}"]
    sim["G1"], sim["G2"] = flat["G1"], flat["G2"]
    merged = dict(flat); merged.update(sim)  # what Lines._save writes

    def ids(units):
        return [(u["label"], [(s["slot"], s["player"].id)
                              for s in u["slots"]]) for u in units]
    assert ids(depth_units(flat)) == ids(depth_units(nested))
    assert ids(depth_units(flat)) == ids(depth_units(sim))
    assert ids(depth_units(flat)) == ids(depth_units(merged))
    assert normalize_lineup(flat)["LW1"].id == order[0].id


def test_roster_depth_uses_gm_lineup_not_best_lines(app):
    from native_ui.screens.roster import RosterScreen
    players = full_roster()
    team = make_team(players)
    # Dress the worst forward on Line 1: Depth must show him there.
    team.lineup = {"LW1": players[11], "C1": players[1],
                   "RW1": players[2], "G1": players[-1]}
    game = SimpleNamespace(user_team=team,
                           game_manager=SimpleNamespace(user_team=team))
    scr = RosterScreen(game, SimpleNamespace(game=game))
    units = scr._lines_units(team)
    line1 = {s["slot"]: s["player"] for s in units[0]["slots"]}
    assert line1["LW1"] is players[11]
    assert units[-1]["slots"][0]["player"] is players[-1]


# 3 -- injured dressed flagged + warned -------------------------------

def test_injured_dressed_flag_and_warning(app):
    from native_ui.screens.lineup_source import injured_dressed
    from native_ui.screens.lines import LineSlot, LinesScreen
    players = full_roster()
    hurt = players[1]
    hurt.is_injured = True
    hurt.games_remaining_injured = 5
    # native+sim duplicate keys collapse to one entry
    hits = injured_dressed({"C1": hurt, "F1_C": hurt, "PP1_C": hurt})
    assert len(hits) == 1 and "INJ" in hits[0][2] and "5 games" in hits[0][2]

    slot = LineSlot("C1", "Center")
    slot.set_player(hurt)
    slot_text = slot._meta2.text() + getattr(
        getattr(slot, "_inj", None), "text", lambda: "")()
    assert "INJ" in slot_text
    slot.set_player(players[0])
    slot_text = slot._meta2.text() + getattr(
        getattr(slot, "_inj", None), "text", lambda: "")()
    assert "INJ" not in slot_text or not slot._inj.isVisible()

    players.append(make_player("p20", "C", ovr=75))  # healthy cover
    team = make_team(players)
    game = SimpleNamespace(user_team=team, game_manager=None)
    scr = LinesScreen(game, SimpleNamespace(game=game))
    scr.refresh()  # auto-populates; healthy cover dresses, hurt sits
    assert hurt not in (team.lineup or {}).values()
    assert injured_dressed(team.lineup) == []


# 4 -- preseason leaders: last season / ones to watch, mixed ---------

def _prior(p, gp, g, a, w=0, sv=0, sa=0):
    p.prior_season_stats = SimpleNamespace(
        games_played=gp, goals=g, assists=a, wins=w, saves=sv,
        shots_against=sa)
    return p


def test_preseason_leaders_last_season_mixed_with_goalie():
    from native_ui.screens.team import leaders_panel, preseason_leaders
    roster = [
        _prior(make_player("f1", "C", 90), 80, 40, 50),
        _prior(make_player("f2", "LW", 88), 78, 30, 40),
        _prior(make_player("f3", "RW", 86), 75, 25, 30),
        _prior(make_player("d1", "LD", 89), 82, 10, 45),
        _prior(make_player("d2", "RD", 85), 70, 5, 20),
        _prior(make_player("g1", "G", 90), 60, 0, 0, w=35, sv=1700, sa=1850),
    ]
    team = make_team(roster)
    mode, rows = preseason_leaders(team)
    assert mode == "last_season"
    poss = [r["pos"] for r in rows]
    assert "G" in poss and "LD" in poss and "C" in poss
    goalie = next(r for r in rows if r["pos"] == "G")
    assert "35 W" in goalie["detail"] and "SV%" in goalie["detail"]
    title, rows2 = leaders_panel(team)
    assert title == "Team Leaders — Last Season" and rows2


def test_preseason_leaders_ones_to_watch_when_no_prior():
    from native_ui.screens.team import leaders_panel
    roster = [make_player("f1", "C", 90), make_player("f2", "LW", 88),
              make_player("d1", "LD", 87), make_player("g1", "G", 89),
              make_player("kid", "RW", 80, age=20)]
    title, rows = leaders_panel(make_team(roster))
    assert title == "Ones to Watch"
    assert {r["pos"] for r in rows} >= {"C", "LD", "G"}


# 5 -- save metadata / Properties / hub routing -----------------------

class _FakeSM:
    def __init__(self, base, files):
        self.save_directory = str(base)
        self._files = files
        self.autosave_enabled = False
        self.autosave_frequency = 7
        self.last_autosave_game_date = None

    def get_save_files(self):
        return list(self._files)

    def load_game(self, path):
        return True


def _write_save(tmp_path, name="career.hm"):
    from save_load_system import _atomic_write_pickle
    path = tmp_path / name
    _atomic_write_pickle(str(path), {
        "version": "2.0", "user_team": "Boston Bruins",
        "game_date": "2026-11-14", "current_date": "2026-11-14",
        "season_year": 2026, "timestamp": "2026-12-29T00:00:00"})
    return path


def test_save_list_metadata_real_not_unknown(tmp_path):
    from native_ui.screens.save import discover_saves
    path = _write_save(tmp_path)
    assert os.path.exists(str(path) + ".meta.json")  # sidecar at save time
    row = {"filename": "career.hm", "filepath": str(path),
           "category": "General", "modified": "2026-12-29", "size": 10,
           "team": "Unknown", "game_date": "Unknown"}
    rows, _base, err = discover_saves(_FakeSM(tmp_path, [row]))
    assert err == ""
    assert rows[0]["team"] == "Boston Bruins"
    assert rows[0]["game_date"] == "2026-11-14"


def test_legacy_save_without_sidecar_decodes_once_and_caches(tmp_path):
    from save_load_system import encode_save_bytes, cached_save_metadata
    path = tmp_path / "legacy.hm"
    path.write_bytes(encode_save_bytes({
        "user_team": "Toronto Maple Leafs", "game_date": "2027-01-05"}))
    assert not os.path.exists(str(path) + ".meta.json")
    meta = cached_save_metadata(str(path))
    assert meta["user_team"] == "Toronto Maple Leafs"
    assert meta["game_date"] == "2027-01-05"
    assert os.path.exists(str(path) + ".meta.json")  # cached for list


def test_properties_not_truncated_and_load_routes_to_hub(app, tmp_path,
                                                         monkeypatch):
    from native_ui.screens import save as save_mod
    path = _write_save(tmp_path, "a_very_long_career_filename_here.hm")
    row = {"filename": path.name, "filepath": str(path),
           "category": "General", "modified": "2026-12-29", "size": 10,
           "team": "Unknown", "game_date": "Unknown"}
    sm = _FakeSM(tmp_path, [row])
    team = make_team(full_roster())
    gm = SimpleNamespace(user_team=team, current_date=None,
                         on_game_loaded=None)
    game = SimpleNamespace(user_team=team, game_manager=gm,
                           save_manager=sm)
    nav = []
    mw = SimpleNamespace(show_screen=nav.append, game=game,
                         refresh=lambda: None)
    scr = save_mod.SaveScreen(game, mw)
    # list shows real metadata
    assert scr._table.item(0, 1).text() == "Boston Bruins"
    assert scr._table.item(0, 2).text() == "2026-11-14"
    # Properties dialog: wide + wrapping value labels
    captured = {}
    monkeypatch.setattr(save_mod.modal, "exec_dialog",
                        lambda dlg: captured.update(dlg=dlg))
    scr.do_properties(0)
    dlg = captured["dlg"]
    assert dlg.minimumWidth() >= 560
    from PySide6.QtWidgets import QLabel
    labels = dlg.findChildren(QLabel)
    assert any(l.wordWrap() for l in labels)
    assert any("Boston Bruins" in l.text() for l in labels)
    # load auto-routes to hub
    scr._do_load(scr._rows[0])
    assert nav == ["hub"]
