"""Controls and mails that existed but reached nothing (audit of
v0.26.103, board PD-43 to PD-49 and PD-32). No Qt needed."""
import os
import re
import sys
import time
from datetime import date
from types import SimpleNamespace as NS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)


def _src(rel):
    with open(os.path.join(REPO, *rel.split("/")), encoding="utf-8") as fh:
        return fh.read()


# ------------------------------------------------- PD-43 hidden ratings
def test_trade_and_negotiation_screens_never_read_true_rating_of_others():
    neg = _src("native_ui/screens/contract_negotiation.py")
    assert "overall_rating()" not in neg
    dl = _src("native_ui/screens/deadline.py")
    # The one true read left is the user's own roster needs.
    assert dl.count("overall_rating()") == 1
    pool = dl[dl.index("def _their_pool("):dl.index("def _evaluate_offer(")]
    assert "asset_value(player, perceiver_team=user)" in pool
    assert "_ovr(player, user)" in pool


# ------------------------------------------------- PD-44 scout beats
def test_beat_menu_only_offers_regions_the_engine_scouts():
    import scouting
    src = _src("native_ui/screens/scouting.py")
    assert "REGIONS = list(_ALL_SCOUT_REGIONS)" in src
    assert "_sm.set_scout_region(_resolve_gm(self.game), scout, region)" \
        in src
    assert "apply_region_assignment" not in src
    gm = NS()
    scout = NS(id="s1")
    for region in scouting.ALL_SCOUT_REGIONS:
        scouting.set_scout_region(gm, scout, region)
        assert scouting.get_scout_region(gm, scout) == region


def test_scout_on_a_beat_files_reports_from_that_beat():
    import random
    import scouting
    from game_classes import StaffRole
    random.seed(3)
    prospects = [NS(id=f"{nat}{i}", nationality=nat, draft_ranking=i)
                 for nat in ("Canada", "Sweden") for i in range(20)]
    scout = NS(id="s1", role=StaffRole.AMATEUR_SCOUT,
               judging_player_ability=95, judging_player_potential=95)
    team = NS(staff=[scout], scouting_reports={})
    gm = NS(league=NS(draft_prospects=prospects), user_team=team)
    seen = []
    import game_classes
    real = game_classes.ScoutingReport

    class Report:
        def __init__(self, player, scout):
            self.player, self.viewings = player, 0

        def update_report(self, player, scout):
            self.viewings += 1
            seen.append(player.nationality)
    game_classes.ScoutingReport = Report
    try:
        scouting.set_scout_region(gm, scout, "Europe")
        for _ in range(200):
            scouting.process_regional_scouting(gm)
        assert seen and set(seen) == {"Sweden"}
        seen.clear()
        scouting.set_scout_region(gm, scout, "CHL")
        for _ in range(200):
            scouting.process_regional_scouting(gm)
        assert seen and set(seen) == {"Canada"}
    finally:
        game_classes.ScoutingReport = real


# ------------------------------------------------- PD-46 watch colours
def test_watch_uses_each_clubs_own_colour():
    from native_ui.team_colors import colors
    src = _src("native_ui/screens/watch.py")
    assert '_colors(name)["primary"]' in src
    assert "_vis.get_team_colors" not in src
    picked = {colors(t)["primary"] for t in (
        "Boston Bruins", "Toronto Maple Leafs", "Detroit Red Wings",
        "Vancouver Canucks", "Edmonton Oilers")}
    assert len(picked) >= 4


# ------------------------------------------------- PD-47 line trends
def test_line_label_follows_the_lineup_not_roster_order():
    import simulation
    fw = [NS(name=n) for n in range(12)]
    # Lines deliberately run opposite to the roster list.
    lineup = {}
    for line in range(4):
        for slot, key in enumerate(("LW", "C", "RW")):
            lineup[f"F{line + 1}_{key}"] = fw[11 - (line * 3 + slot)]
    spare, defender = NS(name="spare"), NS(name="d")
    lineup["D1_L"] = defender
    team = NS(team_name="T", roster=fw + [spare, defender])
    sim = NS(lineups={"T": lineup})
    label = simulation.GameSim._analytics_line_of
    assert label(sim, fw[11], team) == "L1"
    assert label(sim, fw[0], team) == "L4"
    assert label(sim, spare, team) == "-"
    assert label(sim, defender, team) == "-"


# ------------------------------------------------- PD-48 / PD-49 mail
def _gm(deadline=None, roster=()):
    from game_manager import GameManager
    sent = []
    gm = NS(user_team=NS(roster=list(roster)),
            send_email_to_user=sent.append,
            is_trade_deadline_day=lambda: gm.today == deadline)
    league = NS(event_day_prompted=[])

    def run(day):
        gm.today = day
        GameManager._notify_event_day(gm, day, day.year, league)
        return [m.action_data["screen"] for m in sent]
    return run, sent, league


def test_each_event_day_mails_once_a_year():
    run, sent, league = _gm(deadline=date(2027, 3, 5))
    assert run(date(2027, 3, 4)) == []
    assert run(date(2027, 3, 5)) == ["deadline"]
    assert run(date(2027, 3, 5)) == ["deadline"]
    assert run(date(2027, 6, 24)) == ["deadline", "draft_central"]
    assert run(date(2027, 7, 2)) == [
        "deadline", "draft_central", "fa_frenzy"]
    assert run(date(2027, 7, 3))[-1] == "fa_frenzy" and len(sent) == 3
    assert run(date(2028, 6, 23))[-1] == "draft_central" and len(sent) == 4


def test_mail_buttons_open_registered_screens_and_never_block_the_day():
    import workflow_inbox as wi
    from event_day_hubs import EVENT_MAIL
    main = _src("native_ui/main_window.py")
    for _s, _b, screen, button in list(EVENT_MAIL.values()) + [
            ("", "", "contracts", "x")]:
        assert re.search(r'"%s": \("native_ui\.screens' % screen, main)
        assert button
    assert '"open_screen": self._actions_open_screen' in _src(
        "native_ui/screens/inbox.py")
    run, sent, _ = _gm()
    run(date(2027, 6, 23))
    assert not wi.continue_blockers(sent, date(2027, 6, 23))


def _player(name, age, years, ovr=80, ext=0):
    return NS(full_name=name, age=age, birth_date="", overall_rating=lambda:
              ovr, contract=NS(years_remaining=years, salary=2_000_000,
                               pending_extension_years=ext),
              pro_seasons_accrued=8 if age >= 27 else 2, nhl_games_played=400)


def test_april_reminder_names_only_players_who_can_walk():
    roster = [_player("Leaving Vet", 31, 1), _player("Signed Vet", 31, 3),
              _player("Extended Vet", 31, 1, ext=4),
              _player("Young Rfa", 22, 1)]
    run, sent, _ = _gm(roster=roster)
    assert run(date(2027, 3, 31)) == []
    assert run(date(2027, 4, 1)) == ["contracts"]
    assert run(date(2027, 4, 2)) == ["contracts"]
    body = sent[0].content
    assert "Leaving Vet" in body
    for other in ("Signed Vet", "Extended Vet", "Young Rfa"):
        assert other not in body


# ------------------------------------------------- PD-32 temp folders
def test_old_update_folders_are_removed_and_nothing_else(tmp_path,
                                                         monkeypatch):
    from native_ui import updater
    monkeypatch.setattr(updater.tempfile, "gettempdir",
                        lambda: str(tmp_path))
    old = time.time() - 7200
    for name in ("puckdynasty-update-a", "pd-helper-b", "pd-download-c",
                 "pd-launcher-d", "someone-else", "pd-helper-new"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "f.bin").write_bytes(b"x")
        if name != "pd-helper-new":
            os.utime(tmp_path / name, (old, old))
    (tmp_path / "pd-helper-file").write_text("not a folder")
    assert updater.clean_update_temp() == 4
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "pd-helper-file", "pd-helper-new", "someone-else"]
