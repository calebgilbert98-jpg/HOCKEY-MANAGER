"""Item 6 tactical why-feedback: report from real data, all generators."""
import json
import random
from types import SimpleNamespace as NS

import tactical_report as tr
import tactics as tx


def _team(name, tactics=None, fam=85):
    return NS(team_name=name, tactics=tactics or {},
              tactics_familiarity=fam, roster=[])


HOME = _team("Carolina Hurricanes")
AWAY = _team("New York Islanders")

HOME_STATS = {
    "goals_for": 2, "shots_on_goal": 28, "shot_attempts": 52,
    "canonical_entries_controlled": 18, "canonical_entries_dump": 14,
    "expected_goals_for": 2.1, "grade_a_shots": 5, "grade_b_shots": 11,
    "grade_c_shots": 12, "power_play_opportunities": 4,
    "power_play_goals": 0, "penalty_kill_opportunities": 2,
    "penalty_kill_goals_against": 1, "faceoffs_won": 22,
    "faceoffs_lost": 33, "hits": 20,
}
AWAY_STATS = {
    "goals_for": 4, "shots_on_goal": 30, "shot_attempts": 55,
    "canonical_entries_controlled": 30, "canonical_entries_dump": 10,
    "expected_goals_for": 3.4, "grade_a_shots": 10, "grade_b_shots": 10,
    "grade_c_shots": 10, "power_play_opportunities": 2,
    "power_play_goals": 1, "penalty_kill_opportunities": 4,
    "penalty_kill_goals_against": 0, "faceoffs_won": 33,
    "faceoffs_lost": 22, "hits": 24,
}
MATCHUPS = [
    {"home_line": 1, "away_line": 1, "hd_for": 1, "hd_against": 6,
     "md_for": 2, "md_against": 3, "goals_for": 0, "goals_against": 2},
    {"home_line": 3, "away_line": 2, "hd_for": 4, "hd_against": 1,
     "md_for": 1, "md_against": 1, "goals_for": 1, "goals_against": 0},
]


def test_every_catalog_system_has_effect_and_cost():
    for cat, _label, _src in tx.ALL_CATEGORIES:
        for key in tx.CATALOGS[cat]:
            row = tr.lever_row(cat, key)
            assert row["effects"], (cat, key)
            assert row["costs"], (cat, key)
            assert row["effect_text"] and row["cost_text"]


def test_lever_rows_seven_in_whiteboard_order():
    rows = tr.lever_rows(HOME)
    assert [r["category"] for r in rows] == \
        [c for c, _l, _s in tx.ALL_CATEGORIES]


def test_report_matchup_loss_entries_quality_why():
    rep = tr.build_report(HOME, AWAY, 2, 4, HOME_STATS, AWAY_STATS,
                          MATCHUPS, generator="full")
    assert rep["result"] == "L"
    assert rep["entries"]["for"] == 32
    assert rep["entries"]["against"] == 40
    assert rep["entries"]["controlled_for"] == 18
    assert rep["shot_quality"]["xg_diff"] == -1.3
    assert rep["matchup_losses"][0]["my_line"] == 1
    assert rep["matchup_losses"][0]["hd_against"] == 6
    kinds = [w["kind"] for w in rep["why"]]
    assert "matchup" in kinds and "entries" in kinds
    assert "shot_quality" in kinds and "special_teams" in kinds
    # Every why number traces to the input data.
    assert any("1–6" in w["text"] for w in rep["why"])
    assert any("0-for-4" in w["text"] for w in rep["why"])
    json.dumps(rep)  # save-safe


def test_focus_away_perspective_flips():
    rep = tr.build_report(HOME, AWAY, 2, 4, HOME_STATS, AWAY_STATS,
                          MATCHUPS, generator="full",
                          focus_name="New York Islanders")
    assert rep["result"] == "W"
    assert rep["entries"]["for"] == 40
    assert rep["matchup_wins"][0]["my_line"] == 1
    assert rep["matchup_wins"][0]["hd_for"] == 6


def test_missing_channels_unavailable_not_invented():
    rep = tr.build_report(HOME, AWAY, 3, 1,
                          {"shots_on_goal": 30}, {"shots_on_goal": 25},
                          [], generator="quick")
    assert rep["entries"]["for"] is None
    assert any("entries" in u for u in rep["unavailable"])
    assert any("matchup" in u for u in rep["unavailable"])


def test_bulk_generator_records_grades_entries_matchups():
    # Real bulk game on stub rosters via the production dress() path
    # needs real players; use the report extractor on a synthetic
    # bulk-shaped game_result + the module's own recording is
    # covered by the footage run. Here: live-path shape.
    # Live bulk path: _record_game_result stamps via attach_to_result
    # on the game_result dict (team_stats/matchup_rows stashed pops).
    result = {"home_team": HOME, "away_team": AWAY,
              "home_score": 2, "away_score": 4,
              "generator": "bulk", "matchup_rows": MATCHUPS,
              "team_stats": {
                  "Carolina Hurricanes": dict(
                      HOME_STATS, entries=32, controlled_entries=18),
                  "New York Islanders": dict(
                      AWAY_STATS, entries=40, controlled_entries=30)}}
    rep = tr.attach_to_result(result)
    assert rep["generator"] == "bulk"
    assert rep["entries"]["diff"] == -8
    assert rep["matchup_losses"]


def test_spatial_extractor_reads_side_channels():
    sim = NS(team_stats={"Carolina Hurricanes": {"shots": 28},
                         "New York Islanders": {"shots": 30}},
             entries={"home": 32, "away": 40},
             controlled_entries={"home": 18, "away": 30},
             dump_entries={"home": 14, "away": 10},
             xg_for={"home": 2.1, "away": 3.4},
             shots={"home": 28, "away": 30},
             _shot_grades={"home": {"a": 5, "b": 11, "c": 12},
                           "away": {"a": 10, "b": 10, "c": 10}},
             _matchup_chances={(1, 1): {"hd": 1, "hd_a": 6, "md": 2,
                                        "md_a": 3, "gf": 0, "ga": 2}},
             home_score=2, away_score=4)
    rep = tr.report_from_sim(sim, HOME, AWAY, generator="spatial")
    assert rep["entries"]["for"] == 32
    assert rep["shot_quality"]["grade_a_against"] == 10
    assert rep["matchup_losses"][0]["their_line"] == 1


def test_quick_extractor_aggregates_shot_log():
    shots = ([{"team": "Carolina Hurricanes", "grade": "A", "xg": 0.14}] * 3
             + [{"team": "New York Islanders", "grade": "C", "xg": 0.05}] * 4)
    sim = NS(team_stats={"Carolina Hurricanes": {"shots_on_goal": 3},
                         "New York Islanders": {"shots_on_goal": 4}},
             _analytics_shots=shots, home_score=1, away_score=0)
    rep = tr.report_from_sim(sim, HOME, AWAY, generator="quick")
    assert rep["shot_quality"]["grade_a_for"] == 3
    assert rep["entries"]["for"] is None  # never recorded: honest


def test_attach_and_rebuild_from_game_result():
    result = {"home_team": HOME, "away_team": AWAY, "home_score": 2,
              "away_score": 4, "generator": "bulk",
              "matchup_rows": MATCHUPS,
              "team_stats": {"Carolina Hurricanes": HOME_STATS,
                             "New York Islanders": AWAY_STATS}}
    rep = tr.attach_to_result(result, focus_name="Carolina Hurricanes")
    assert rep["headline"].startswith("Carolina Hurricanes 2–4")
    assert tr.attach_to_result(result) is rep  # idempotent
    flipped = tr.report_from_game_result(
        result, focus_name="New York Islanders")
    assert flipped["result"] == "W"
    assert flipped["entries"]["for"] == 40


def test_bulk_event_model_emits_matchups_and_grades():
    """Real bulk generator on minimal fake players."""
    from bulk_event_model import simulate_bulk_game

    def player(pid, pos):
        return NS(id=pid, primary_position=NS(name=pos), morale=70,
                  overall_rating=lambda: 75,
                  **{a: 75 for a in (
                      "shooting", "passing", "discipline", "checking",
                      "defensive_awareness", "faceoffs",
                      "injury_proneness")})

    def team(name, base):
        roster = ([player(base + i, p) for i, p in enumerate(
            ["LEFT_WING", "CENTER", "RIGHT_WING"] * 4)]
                  + [player(base + 20 + i, p) for i, p in enumerate(
                      ["LEFT_DEFENSE", "RIGHT_DEFENSE"] * 3)]
                  + [player(base + 30, "GOALIE")])
        return NS(team_name=name, roster=roster, lineup={})

    out = simulate_bulk_game(team("H", 0), team("A", 100), 2.8, 2.4,
                             rng=random.Random(7))
    assert out["matchups"], "line-pair attribution recorded"
    for name in ("H", "A"):
        ts = out["sides"][name].team_stats
        assert ts["entries"] == (ts["canonical_entries_controlled"]
                                 + ts["canonical_entries_dump"])
        assert ts["grade_a_shots"] + ts["grade_b_shots"] \
            + ts["grade_c_shots"] == ts["shot_attempts"]
        assert ts["expected_goals_for"] > 0
    hd = sum(r["hd_for"] + r["hd_against"] for r in out["matchups"])
    assert hd <= sum(out["sides"][n].team_stats["grade_a_shots"]
                     for n in ("H", "A"))


def test_canonical_entries_beat_legacy_counter():
    # GameSim shape: legacy zone_entries beside canonical split.
    s = tr.normalize_stats({"zone_entries": 32,
                            "canonical_entries_controlled": 32,
                            "canonical_entries_dump": 37})
    assert s["entries"] == 69
    assert s["controlled_entries"] == 32
