"""P7 twin merge / P9 day-one variance / #39 MP lobby life.

P7: Team Analytics is the Team tab of the one Analytics screen;
    the team_analytics route redirects (Records->Stats precedent).
P9: regional rivalries, GM respect and player condition seed with
    per-pair/per-player variance instead of flat 55/75, +50, 100.
#39: lobby rows carry ready state; claim combo reads live taken
    state; pairing strip persists.
"""
from types import SimpleNamespace as NS

import pytest


# ---------------------------------------------------------------- P9
def _teams(*names):
    return [NS(team_name=n) for n in names]


def test_regional_rivalries_vary_and_are_idempotent():
    import reputation_system as rs
    names = sorted({n for pair in rs.REGIONAL_RIVALRIES for n in pair})
    rivs = []
    assert rs.seed_regional_rivalries(rivs, _teams(*names)) == 14
    intensities = [r["intensity"] for r in rivs]
    grudges = [r["grudge"] for r in rivs]
    assert len(set(intensities)) >= 8, intensities
    assert len(set(grudges)) >= 8, grudges
    assert all(42 <= i <= 72 for i in intensities)
    assert all(58 <= g <= 88 for g in grudges)
    # Re-seed: merge-by-max with deterministic values = no change.
    before = sorted((r["intensity"], r["grudge"]) for r in rivs)
    rs.seed_regional_rivalries(rivs, _teams(*names))
    assert sorted((r["intensity"], r["grudge"]) for r in rivs) == before
    assert len(rivs) == 14


def test_gm_respect_seeds_vary_around_neutral():
    # v0.26.93 replaced the per-lookup pair prior with records seeded
    # once per career by seed_gm_respect.
    import reputation_system as rs
    teams = [NS(team_name=n, league_name="National Hockey League")
             for n in ("Boston Bruins", "Toronto Maple Leafs",
                       "Montreal Canadiens", "New York Rangers",
                       "Chicago Blackhawks", "Detroit Red Wings",
                       "Buffalo Sabres", "Ottawa Senators")]
    league = NS(rivalries=[], teams=teams)
    assert rs.seed_gm_respect(league.rivalries, teams, seed=7) == 28
    vals = [rs.gm_gm_respect(league, teams[0], t) for t in teams[1:]]
    assert len(set(vals)) >= 4, vals
    assert all(25 <= v <= 85 for v in vals)
    assert rs.gm_gm_respect(league, teams[0], teams[1]) == \
        rs.gm_gm_respect(league, teams[1], teams[0])
    assert rs.seed_gm_respect(league.rivalries, teams, seed=8) == 0


def test_first_respect_bump_starts_from_seed_not_flat_50():
    import reputation_system as rs
    teams = [NS(team_name=n, league_name="National Hockey League")
             for n in ("Boston Bruins", "Montreal Canadiens")]
    league = NS(rivalries=[], teams=teams)
    rs.seed_gm_respect(league.rivalries, teams, seed=7)
    seed = rs.gm_gm_respect(league, *teams)
    assert rs._bump_gm_respect(league, *teams, +6) == seed + 6
    assert rs.gm_gm_respect(league, *teams) == seed + 6


def test_day_one_condition_varies_inside_fresh_band():
    import condition_system as cs
    players = [NS(full_name=f"Player {i}", age=19 + i % 20,
                  condition=100.0, games_played=0) for i in range(60)]
    assert cs.seed_day_one_condition(players) == 60
    vals = [p.condition for p in players]
    assert all(90.0 <= v <= 100.0 for v in vals)
    assert len({round(v, 1) for v in vals}) >= 20
    # Lived-in bodies are never re-seeded.
    worn = NS(full_name="Worn Vet", age=35, condition=71.0,
              games_played=40)
    assert cs.seed_day_one_condition([worn]) == 0
    assert worn.condition == 71.0


# ---------------------------------------------------------------- P7
@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_analytics_twin_tabs_and_team_route(qapp):
    from native_ui.screens.analytics import AnalyticsScreen
    scr = AnalyticsScreen(NS(), None)
    assert scr.title == "Analytics"
    assert scr._outer_tabs.count() == 2
    assert scr._outer_tabs.tabText(0) == "Player Hub"
    assert scr._outer_tabs.tabText(1) == "Team"
    scr.show_team_page()
    assert scr._outer_tabs.currentIndex() == 1
    assert scr._team_screen is not None
    # Embedded twin must not carry a second identity band.
    assert not scr._team_screen._identity_band.isVisible()
    scr.show_player_page()
    assert scr._outer_tabs.currentIndex() == 0


def test_main_window_redirects_team_analytics():
    import inspect
    from native_ui.main_window import MainWindow
    src = inspect.getsource(MainWindow.show_screen)
    assert 'name == "team_analytics"' in src
    assert "_focus_team_analytics_tab" in src
    menu_src = inspect.getsource(MainWindow._build_menus) \
        if hasattr(MainWindow, "_build_menus") else ""
    if menu_src:
        assert "Analytics (Player + Team)" in menu_src
        assert '"Team Analytics"' not in menu_src


# ---------------------------------------------------------------- #39
def test_host_lobby_rows_carry_ready():
    import inspect
    from multiplayer.net_host import MultiplayerHost
    src = inspect.getsource(MultiplayerHost.get_lobby)
    assert '"ready"' in src


def test_mp_lobby_render_claim_and_empty_states(qapp):
    from native_ui.screens.multiplayer import MultiplayerScreen
    scr = MultiplayerScreen(NS(), None)
    # Honest empty state while hosting alone.
    scr._role = "host"
    scr._render_lobby([], host_ready=False)
    texts = [scr._player_list.item(i).text()
             for i in range(scr._player_list.count())]
    assert any("Nobody has joined yet" in t for t in texts), texts
    # Claim + ready + spectator rows.
    scr._render_lobby([
        {"name": "Chris", "team_id": "Toronto Maple Leafs",
         "ready": True},
        {"name": "Sam", "team_id": "", "ready": False},
    ], host_ready=True)
    texts = [scr._player_list.item(i).text()
             for i in range(scr._player_list.count())]
    assert any("Toronto Maple Leafs" in t and "✓ ready" in t
               for t in texts), texts
    assert any("spectating" in t for t in texts), texts
    assert any("2/2 ready" in t for t in texts), texts
    # Pairing strip exists and starts hidden.
    assert hasattr(scr, "_pair_host")
    assert not scr._pair_host.isVisible()


def test_claim_combo_reads_live_taken_state(qapp):
    from native_ui.screens.multiplayer import MultiplayerScreen
    scr = MultiplayerScreen(NS(), None)
    scr._welcome = {
        "teams": [{"id": "Toronto Maple Leafs",
                   "name": "Toronto Maple Leafs"},
                  {"id": "Boston Bruins", "name": "Boston Bruins"}],
        "teams_taken": {},
    }
    # Toronto claimed AFTER join: WELCOME said free, lobby says taken.
    scr._client = NS(managers=[{"name": "Chris",
                                "team_id": "Toronto Maple Leafs"}],
                     team_id=None)
    scr._refresh_team_combo()
    items = [(scr._team_combo.itemText(i), scr._team_combo.itemData(i))
             for i in range(scr._team_combo.count())]
    tor = [x for x in items if "Toronto" in x[0]][0]
    assert "claimed by Chris" in tor[0] and tor[1] == ""
    bos = [x for x in items if "Boston" in x[0]][0]
    assert bos[1] == "Boston Bruins"
    # Own claim locks the button with the club named.
    scr._client.team_id = "Boston Bruins"
    scr._refresh_team_combo()
    assert not scr._claim_btn.isEnabled()
    assert "Boston Bruins" in scr._claim_btn.text()
