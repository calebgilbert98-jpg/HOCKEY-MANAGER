"""Next batch 2 (2026-12-29): game_manager except-pass completion,
scout reliability outcome truth, all-10 consumer audit fixes
(universe-pack playoff field + cap, dead tactical extractor)."""
import ast
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


# -- except-pass: game_manager complete --------------------------------

def test_game_manager_except_pass_zero():
    src = _src("game_manager.py")
    tree = ast.parse(src)
    silent = [n for n in ast.walk(tree)
              if isinstance(n, ast.ExceptHandler)
              and len(n.body) == 1 and isinstance(n.body[0], ast.Pass)]
    assert silent == []
    # 522 at audit start (150 + 372 converted in chunks).
    # PD-30: 5 of the converted handlers moved verbatim to
    # game_manager_inbox; census is 520 across both files (the 522
    # figure was already stale by 2 before PD-30).
    total = src.count('_log.debug("suppressed exception"') + \
        _src("game_manager_inbox.py").count(
            '_log.debug("suppressed exception"')
    # Exact, so it can only be moved on purpose: 518 since v0.26.102,
    # 516 since PD-63 removed the weekly development code nothing ran.
    # 505 once ten that hid real errors were replaced (0.26.114).
    # It may only go down: lower the number when it does.
    assert total <= 505


# -- scout reliability: outcome from the real career ledger ------------

def _scout(sid="s1", name="Ann A"):
    return NS(id=sid, full_name=name, role=NS(name="AMATEUR_SCOUT"),
              judging_player_potential=70)


def _kid(pid, age=18, **kw):
    p = NS(id=pid, full_name=f"Kid {pid}", age=age,
           primary_position=NS(value=kw.get("pos", "C")),
           potential_grade="C+", true_potential_grade="A+",
           draft_ranking=50.0,
           nhl_games_played=kw.get("nhl_gp", 0),
           career_games=kw.get("career_games", 0),
           career_points=kw.get("career_points", 0),
           career_goals=0, career_assists=0,
           season_history=kw.get("season_history", []),
           stats=NS(games_played=0, goals=0, assists=0, wins=0,
                    shutouts=0, saves=0, shots_against=0),
           playoff_stats=NS(games_played=0, goals=0, assists=0,
                            wins=0, shutouts=0, saves=0,
                            shots_against=0))
    return p


def test_outcome_grade_reads_season_history_not_flat_points():
    import scout_synthesis as ss
    # A star whose flat career_points never accrued (the live write
    # path never touches it): history says 300 GP / 300 pts.
    star = _kid("p1", age=26, nhl_gp=300, career_points=0,
                season_history=[
                    {"season": 2028 + i, "gp": 75, "g": 40, "a": 35}
                    for i in range(4)])
    assert ss.outcome_grade(star) == "A"
    # Seeded veteran GP must not dilute the ledger rate.
    vet = _kid("p2", age=31, nhl_gp=900, career_points=70,
               season_history=[{"season": 2029, "gp": 80,
                                "g": 35, "a": 40}])
    assert ss.outcome_grade(vet) == "A-"  # not diluted to F by 900 GP
    # Depth outcome from history.
    depth = _kid("p3", age=25, nhl_gp=60,
                 season_history=[{"season": 2029, "gp": 60,
                                  "g": 5, "a": 7}])
    assert ss.outcome_grade(depth) == "C-"
    # Retired archive dict snapshot.
    arch = {"player_id": "p4", "name": "Old", "position": "GOALIE",
            "retired_year": 2030,
            "season_history": [{"gp": 450, "g": 0, "a": 0}]}
    assert ss.outcome_grade(arch) == "B+"


def test_missing_bust_grades_and_index_covers_all_pools():
    import scout_synthesis as ss
    team = NS(team_name="Test", staff=[_scout()],
              scouting_reports={})
    gone = _kid("gone", age=18)
    ss.record_opinion(team, gone, _scout(), "A-", season=2026)
    # 3 seasons on, absence is not yet proof: pending.
    res = ss.grade_outcomes(team, {}, season=2029)
    assert res == {"graded": 0, "pending": 1}
    # 5 seasons on (unsigned-rights expiry), gone from every pool
    # is the realized outcome -- no survivorship bias.
    res = ss.grade_outcomes(team, {}, season=2031)
    assert res["graded"] == 1
    row = ss.reliability_rows(team)[0]
    assert row["graded"] == 1 and row["bias"] > 0
    assert row["history"][0]["outcome"] == "F"

    fa = _kid("fa")
    reentry = _kid("re")
    league = NS(
        teams=[NS(roster=[_kid("r")], ahl_roster=[],
                  prospects=[_kid("pr")])],
        free_agents=[fa], draft_prospects=[_kid("dp")],
        draft_reentries=[reentry], undrafted_pool=[_kid("ud")],
        retired_players=[{"player_id": "ret", "name": "Ret",
                          "position": "C", "retired_year": 2030,
                          "season_history": []}])
    idx = ss.league_player_index(league)
    assert set(idx) == {"r", "pr", "fa", "dp", "re", "ud", "ret"}
    # Monthly + tab grading both consume the full index.
    assert "league_player_index" in _src("game_manager.py")
    assert "league_player_index" in _src(
        "native_ui/screens/scout_synthesis_tab.py")


def test_reliability_row_survives_opinion_pruning():
    import scout_synthesis as ss
    team = NS(team_name="Test", staff=[], scouting_reports={})
    state = ss.ensure_synthesis(team)
    state["reliability"]["s9"] = {
        "name": "Gone Scout", "graded": 6, "abs_err": 6,
        "bias_sum": 2, "exact": 2, "within1": 5, "history": []}
    rows = ss.reliability_rows(team)
    assert [r["name"] for r in rows] == ["Gone Scout"]
    assert rows[0]["graded"] == 6


# -- Item 3: pack playoff field + cap are consumed ----------------------

def test_pack_playoff_field_bracket_completes():
    import universe_packs as up
    from playoff_system import PlayoffBracket
    pack = up.load_sample_pack()
    assert up.validate_pack(pack)["ok"]
    league = up.build_league(pack)
    league.standings = {
        t.team_name: {"Points": 100 - i * 3, "W": 40 - i,
                      "GF": 200, "GA": 180}
        for i, t in enumerate(league.teams)}
    bracket = PlayoffBracket(league)
    bracket.generate_playoff_bracket()
    # rules.playoff_teams = 8: 4+4 qualifiers, 4 first-round series.
    assert len(bracket.eastern_teams) == 4
    assert len(bracket.western_teams) == 4
    assert bracket.round_plan_keys() == [
        "wild_card", "division_semifinals", "stanley_cup_final"]
    assert len(bracket.playoff_series["wild_card"]) == 4
    for rnd in list(bracket.round_plan_keys()):
        for s in bracket.playoff_series[rnd]:
            s.is_complete = True
            s.winner = s.team1
            s.team1_wins = 4
            s.games_played = 4
        assert bracket.advance_to_next_round(rnd), rnd
    assert bracket.stanley_cup_champion is not None
    assert bracket.current_round == "complete"
    # A skipped round advances as a no-op, never a deadlock.
    assert bracket.advance_to_next_round("division_finals")


def test_pack_validator_rejects_non_power_of_two_field():
    import copy
    import universe_packs as up
    pack = copy.deepcopy(up.load_sample_pack())
    pack["rules"]["playoff_teams"] = 12
    report = up.validate_pack(pack)
    assert not report["ok"]
    assert any("power of two" in e for e in report["errors"])


def test_pack_cap_and_floor_survive_rollover():
    import universe_packs as up
    from salary_cap_system import SalaryCapSystem, salary_floor_for_team
    league = up.build_league(up.load_sample_pack())
    cap_sys = league.salary_cap_system
    assert cap_sys.current_cap == 60_000_000
    assert cap_sys.custom_base
    # The real league's announced 2027 cap must not land on a pack.
    new_cap = cap_sys.advance_cap_year(2027)
    assert 60_000_000 <= new_cap <= 63_000_000
    team = league.teams[0]
    assert team.salary_floor == 37_200_000
    assert salary_floor_for_team(team) == 37_200_000
    # Save/load round-trip keeps the custom base.
    restored = SalaryCapSystem.from_dict(cap_sys.to_dict())
    assert restored.custom_base
    assert restored.current_cap == cap_sys.current_cap
    # NHL default unchanged.
    assert SalaryCapSystem().current_cap >= 70_000_000


# -- Item 6: dead extractor deleted, live path is the consumer ---------

def test_tactical_bulk_live_path_only():
    import tactical_report as tr
    assert not hasattr(tr, "report_from_bulk")
    assert "attach_to_result" in _src("game_manager.py")


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_"):
            fn()
            print("ok", name)
