"""Lane C third pass: ELC auto-sign perceived-only pricing + hub PP/PK.

ELC: determine_contract_info's default path (sign_drafted_prospect /
finalize ahl derivation / draft_night AHL / database_manager) used to
price sealed overall_rating(); it now defaults to perceived pricing
with seeded rng. Hub: strip PP/PK read team.power_play_pct (does not
exist -> permanent dash); now derived from game_results team_stats,
regular season only."""
import os, sys
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _young_player(attrs=70):
    from game_classes import Player, PlayerPosition
    p = Player(first_name="Test", last_name="Prospect", age=20,
               primary_position=PlayerPosition.CENTER)
    for a in ("skating", "shooting", "passing", "hockey_iq", "composure",
              "defensive_awareness", "offensive_awareness", "vision",
              "stickhandling", "deking", "faceoffs", "endurance"):
        if hasattr(p, a):
            setattr(p, a, attrs)
    p.id = "elc-test-1"
    return p


def test_elc_default_path_ignores_sealed_truth(monkeypatch=None):
    # Freeze the perceived read; sealed attrs must not move terms.
    import salary_cap_system as scs
    orig = scs.generation_pricing_overall
    scs.generation_pricing_overall = lambda p: 72.0
    try:
        from player_generator import PlayerGenerator
        gen = PlayerGenerator()
        lo = gen.determine_contract_info(
            _young_player(55), "NHL_ROOKIE", season_year=2026)
        hi = gen.determine_contract_info(
            _young_player(95), "NHL_ROOKIE", season_year=2026)
        # Same id/age seed + same perceived -> identical terms.
        assert lo == hi, (lo, hi)
        assert lo[1] == 3 and lo[2] is True  # ELC term/two-way
        floor, ceil = scs.elc_band(20, 2026)[:2]
        assert floor <= lo[0] <= ceil
    finally:
        scs.generation_pricing_overall = orig


def test_hub_special_teams_from_game_results_regular_only():
    from native_ui.main_window import _special_teams_pct
    team = NS(team_name="Boston Bruins")
    assert not hasattr(team, "power_play_pct")
    def res(ppg, ppo, pko, pkga, preseason=False):
        return {"preseason": preseason, "team_stats": {
            "Boston Bruins": {
                "power_play_goals": ppg, "power_play_opportunities": ppo,
                "penalty_kill_opportunities": pko,
                "penalty_kill_goals_against": pkga}}}
    gm = NS(game_results=[res(1, 16, 10, 0, preseason=True),
                          res(6, 29, 15, 5)])
    pp, pk = _special_teams_pct(gm, team)
    assert abs(pp - 100.0 * 6 / 29) < 1e-9
    assert abs(pk - 100.0 * 10 / 15) < 1e-9
    # No data -> None (honest dash), not 0.0.
    assert _special_teams_pct(NS(game_results=[]), team) == (None, None)
    assert _special_teams_pct(
        NS(game_results=[res(0, 0, 0, 0)]), team) == (None, None)


if __name__ == "__main__":
    test_elc_default_path_ignores_sealed_truth()
    test_hub_special_teams_from_game_results_regular_only()
    print("2/2 PASS")
