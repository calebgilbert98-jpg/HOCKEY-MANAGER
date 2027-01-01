#!/usr/bin/env python3
"""Lane 3 (docs/data/systems-weak) regression tests.

Covers: docs truth vs the source zip, pristine-save self-repair
warnings, board calibration/persistence, staff-chair dedupe,
scout deepening + amateur defaults, interval center offset,
league-memory surfacing counter + wiring, CSV/player-editor
missing documentation.
"""
import itertools
import os
import random
from types import SimpleNamespace

_ids = itertools.count(1)
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(name):
    with open(os.path.join(REPO, name), encoding="utf-8") as f:
        return f.read()


# ---------------------------------------------------------------- docs
def test_docs_match_source_zip_no_exe():
    for name in ("QUICKSTART.md", "TESTER_PACKET.md", "README.md"):
        text = _read(name)
        assert "double-click `PuckDynasty.exe`" not in text, name
        assert "no `.exe`" in text, name
        assert "Puck Dynasty.bat" in text, name
        assert "Python 3.11+" in text, name
    quick = _read("QUICKSTART.md")
    for dep in ("PySide6", "Pillow", "customtkinter"):
        assert dep in quick, dep


def test_readme_version_and_facts_current():
    version = _read("VERSION").strip()
    readme = _read("README.md")
    assert version in readme
    assert "0.9.0" not in readme
    assert "84-game" in readme and "82-game" not in readme
    assert "python main.py" not in readme
    assert "puck_dynasty_native.py" in readme
    assert "no goalie-pulling" not in readme


def test_crash_filename_and_version_source_in_docs():
    for name in ("QUICKSTART.md", "TESTER_PACKET.md",
                 "CRASH_REPORTING.md",
                 ".github/ISSUE_TEMPLATE/bug_report.md"):
        text = _read(name)
        assert "crash_<timestamp>_<pid>.txt" in text, name
        assert "crash_<timestamp>.txt" not in text, name
    assert "title bar" not in _read("TESTER_PACKET.md")


def test_spec_bundles_tester_docs():
    spec = _read("puck_dynasty_native.spec")
    for doc in ("TESTER_PACKET.md", "KNOWN_ISSUES.md",
                "SAVE_COMPATIBILITY.md", "CHANGELOG.md",
                "BETA_CHECKLIST.md", "QUICKSTART.md",
                "CRASH_REPORTING.md", "VERSION"):
        assert f"('{doc}', '.')" in spec, doc


def test_csv_player_editor_documented_missing():
    # No attribute editing (Caleb, 2026-12-30): docs must describe
    # CSV import for a new career only, never a player editor.
    known = _read("KNOWN_ISSUES.md")
    assert "CSV Roster" in known
    assert "no attribute editing" in known.lower()
    assert "ROSTER_SOURCE_OPTIONS.md" in known
    assert "CSV Roster" in _read("README.md")
    assert "Player Editor & CSV Import" not in _read("README.md")
    assert "Player Editor" not in _read("QUICKSTART.md")


# ------------------------------------------------------------ save repair
def _team(name, league_name, n_signed):
    players = []
    for i in range(n_signed):
        players.append(SimpleNamespace(
            id=next(_ids), full_name=f"{name} P{i}",
            jersey_number=(i % 98) + 1, captaincy=None, age=25,
            contract=SimpleNamespace(years_remaining=2, salary=1_000_000),
            season_history=[]))
    return SimpleNamespace(
        team_name=name, league_name=league_name, roster=players,
        ahl_roster=[], prospects=[], retired_numbers=[],
        wins=0, losses=0, ot_losses=0, ties=0, games_played=0,
        goals_for=0, goals_against=0)


def test_ahl_shells_do_not_warn_nhl_limits():
    import save_repair
    ahl = _team("Providence Bruins", "American Hockey League", 83)
    league = SimpleNamespace(teams=[ahl], standings={},
                             retired_players=[], season_year=2026)
    report = save_repair.verify_and_repair(league, dry_run=True)
    codes = [w["code"] for w in report["warnings"]]
    assert "over_spc_limit" not in codes
    assert "over_active_roster" not in codes


def test_nhl_club_over_limits_still_warns():
    import save_repair
    nhl = _team("Boston Bruins", "National Hockey League", 60)
    league = SimpleNamespace(teams=[nhl], standings={},
                             retired_players=[], season_year=2026)
    report = save_repair.verify_and_repair(league, dry_run=True)
    codes = [w["code"] for w in report["warnings"]]
    assert "over_spc_limit" in codes
    assert "over_active_roster" in codes


# ------------------------------------------------------------------ board
def test_deserved_confidence_calibration():
    import ai_gm_identity as g
    # Meeting expectation centres at 55; merely bad is watched,
    # a sustained disaster deserves ultimatum territory (<20).
    assert g.deserved_confidence(0.60, "contend") == 55.0
    assert g.deserved_confidence(0.50, "contend") == 41.0
    assert g.deserved_confidence(0.35, "contend") == 20.0
    assert g.deserved_confidence(0.30, "contend") < g.ULTIMATUM_CONFIDENCE


def _sim_board(expectation, pace, weeks=26):
    import ai_gm_identity as g
    sec = g.GMJobSecurity(team_name="X", expectation=expectation)
    ident = SimpleNamespace(tenure_years=3)
    warn = fired = None
    for wk in range(1, weeks + 1):
        gp = 3 * wk
        w = round(pace * gp)
        team = SimpleNamespace(team_name="X", wins=w, losses=gp - w,
                               ot_losses=0)
        g.update_job_security(sec, ident, team, None, 2026)
        if sec.owner_warning and warn is None:
            warn = wk
        if sec.gm_fired:
            fired = wk
            break
    return sec, warn, fired


def test_board_firing_reachable_for_disaster_only():
    _, warn, fired = _sim_board("contend", 0.30)
    assert warn is not None and fired is not None
    sec, warn, fired = _sim_board("contend", 0.50)
    assert warn is None and fired is None and not sec.hot_seat
    sec, warn, fired = _sim_board("contend", 0.60)
    assert warn is None and fired is None
    # Rebuild boards never ultimatum.
    _, warn, fired = _sim_board("rebuild", 0.25)
    assert warn is None and fired is None


def test_gm_security_roundtrip_and_adopt_on_update():
    import ai_gm_identity as g
    sec = g.GMJobSecurity(team_name="Boston Bruins",
                          expectation="contend", confidence=23.5,
                          hot_seat=True)
    restored = g.GMJobSecurity.from_dict(sec.to_dict())
    assert restored.confidence == 23.5 and restored.hot_seat
    assert g.GMJobSecurity.from_dict(None) is None
    assert g.GMJobSecurity.from_dict({"junk": 1}) is None
    # Fresh seat (confidence 60) adopts the save stamp on first update.
    fresh = g.GMJobSecurity(team_name="Boston Bruins",
                            expectation="playoffs")
    team = SimpleNamespace(team_name="Boston Bruins", wins=10,
                           losses=20, ot_losses=0,
                           _gm_security_restore=sec.to_dict())
    g.update_job_security(fresh, SimpleNamespace(tenure_years=1),
                          team, None, 2026)
    assert fresh.expectation == "contend"
    assert fresh.confidence < 40  # adopted 23.5, drifted a little
    assert team._gm_security_restore is None


def test_board_consequence_terms():
    from manager_career import BoardSystem
    board = BoardSystem()
    board.confidence = 10
    terms = board.consequence_terms()
    assert terms["frozen"] and terms["spending_multiplier"] == 0.0
    assert terms["morale_tick"] < 0
    board.confidence = 30
    assert board.consequence_terms()["spending_multiplier"] == 0.75
    board.confidence = 90
    terms = board.consequence_terms()
    assert terms["spending_multiplier"] == 1.0
    assert not terms["approval_required"]


def test_dedupe_staff_chairs_keeps_ahl_chair():
    from people_systems import dedupe_staff_chairs

    def staff(role, assignment, years, exp):
        return SimpleNamespace(role=SimpleNamespace(value=role),
                               assignment=assignment,
                               contract_years=years, experience=exp,
                               salary=100_000)
    hc_nhl_old = staff("Head Coach", "nhl", 1, 5)
    hc_nhl_new = staff("Head Coach", "nhl", 3, 10)
    hc_ahl = staff("Head Coach", "ahl", 2, 4)
    gm = staff("General Manager", "nhl", 2, 8)
    asst = staff("Assistant Coach", "nhl", 2, 3)
    team = SimpleNamespace(
        team_name="Boston Bruins",
        staff=[hc_nhl_old, hc_nhl_new, hc_ahl, gm, asst])
    removed = dedupe_staff_chairs(team)
    assert removed == [hc_nhl_old]
    assert hc_nhl_new in team.staff and hc_ahl in team.staff
    assert dedupe_staff_chairs(team) == []  # idempotent


# --------------------------------------------------------------- scouting
def test_amateur_and_head_scout_default_regions():
    import scouting
    from game_classes import StaffRole
    staff = [
        SimpleNamespace(id="a1", role=StaffRole.AMATEUR_SCOUT),
        SimpleNamespace(id="a2", role=StaffRole.AMATEUR_SCOUT),
        SimpleNamespace(id="h1", role=StaffRole.HEAD_SCOUT),
        SimpleNamespace(id="p1", role=StaffRole.PROFESSIONAL_SCOUT),
        SimpleNamespace(id="e1", role=StaffRole.EUROPEAN_SCOUT),
        SimpleNamespace(id="a3", role=StaffRole.AMATEUR_SCOUT),
    ]
    gm = SimpleNamespace(
        user_team=SimpleNamespace(staff=staff),
        scout_region_assignments={"a3": "Europe"})  # user assignment wins
    scouting.ensure_default_pro_beats(gm)
    regions = gm.scout_region_assignments
    assert regions["a1"] == "CHL"
    assert regions["a2"] == "USHL / NCAA"
    assert regions["a3"] == "Europe"
    assert regions["h1"] == "Top 50 Prospects"
    assert regions["p1"] == "AHL"
    assert regions["e1"] in scouting.PRO_BEATS
    scouting.ensure_default_pro_beats(gm)  # idempotent
    assert gm.scout_region_assignments == regions


def test_pick_scout_target_deepens_existing_reports():
    import scouting
    rng = random.Random(7)
    pool = [SimpleNamespace(id=i) for i in range(100)]
    reports = {i: SimpleNamespace(viewings=1) for i in range(20)}
    picks = [scouting.pick_scout_target(pool, reports, rng=rng).id
             for _ in range(400)]
    deepened = sum(1 for pid in picks if pid in reports)
    # ~55% deepen when both kinds exist; old behaviour was 0%.
    assert 0.40 < deepened / len(picks) < 0.70
    # Deep reports stop being deepened by default.
    reports = {i: SimpleNamespace(viewings=20) for i in range(20)}
    picks = [scouting.pick_scout_target(pool, reports, rng=rng).id
             for _ in range(100)]
    assert all(pid not in reports for pid in picks)


def test_interval_coverage_by_grade():
    import scout_perception as sp
    coverage = {}
    for grade in "FDCB":
        covered = total = 0
        for i in range(250):
            player = SimpleNamespace(
                id=f"p{i}",
                primary_position=SimpleNamespace(name="CENTER"),
                **{a: 60 for a in sp.SKATER_ATTRS})
            out = sp.perceived_attributes(
                player, SimpleNamespace(id="s1", tip_record={}),
                SimpleNamespace(accuracy=grade, viewings=3))
            for v in out.values():
                total += 1
                covered += (v[0] <= 60 <= v[1]) if isinstance(v, tuple) \
                    else v == 60
        coverage[grade] = covered / total
    # No longer brackets truth by construction; better grade, better
    # coverage, none of them certain.
    assert coverage["F"] < coverage["D"] < coverage["C"] < coverage["B"]
    assert coverage["D"] < 0.90
    assert coverage["B"] < 0.99


# ----------------------------------------------------------- league memory
def test_league_memory_surfacing_counter_persists():
    import league_memory as lm
    mem = lm.LeagueMemory(season=2026)
    mem.record_trade_fleecing("Boston Bruins", "Toronto Maple Leafs",
                              season=2026, value_gap=0.8)
    lines = mem.callback_lines("Boston Bruins", "Toronto Maple Leafs",
                               season=2027)
    assert lines
    report = mem.surfacing_report()
    assert report["events_recorded"] == 1
    assert report["hooks_surfaced"] >= 1
    clone = lm.LeagueMemory.from_dict(mem.to_dict())
    assert clone.surfacing_report() == report


def test_revolutionary_fleecing_actually_records_and_surfaces():
    import revolutionary_systems as rs
    league = SimpleNamespace(revolutionary_state=None)
    rs.record_trade_outcome(league, "Toronto Maple Leafs",
                            "Boston Bruins", 0.6, season=2026,
                            fleecing_severity=0.8)
    mem = rs.league_memory(league)
    assert mem.surfacing_report()["events_recorded"] == 1
    lines = rs.memory_callback_lines(
        league, "Boston Bruins", "Toronto Maple Leafs", season=2027)
    assert lines and "fleeced" in lines[0]
    assert rs.league_memory(league).surfacing_report()["hooks_surfaced"] >= 1
    event = rs.record_playoff_series_memory(
        league, "Boston Bruins", "Toronto Maple Leafs",
        season=2027, games=7)
    assert event is not None
    lines = rs.memory_callback_lines(
        league, "Toronto Maple Leafs", "Boston Bruins", season=2028)
    assert any("Revenge" in line for line in lines)


def test_memory_wiring_points_present():
    playoff = _read("playoff_system.py")
    import ast
    called = {getattr(n.func, "attr", getattr(n.func, "id", ""))
              for n in ast.walk(ast.parse(playoff))
              if isinstance(n, ast.Call)}
    assert "record_playoff_series_memory" in called
    assert "_league_memory_recorded" in playoff
    trade = _read("trade_engine.py")
    assert "memory_callback_lines" in trade
