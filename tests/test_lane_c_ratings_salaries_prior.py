"""Lane C 2026-12-29 footage fixes: attribute compression/position
shape, smooth star salary curve, ELC-aware Assistant expected AAV,
prior-season stats seeding. Distributions measured in the lane
report (seed 101/202 fresh leagues); these pin the mechanisms."""
import os, random, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game_classes import Player, PlayerPosition
from player_generator import PlayerGenerator, compress_attribute


def test_compress_attribute_caps_and_softens():
    assert compress_attribute(100) == 94  # 90 + 10*.45
    assert compress_attribute(120) == 97  # generation hard cap
    assert compress_attribute(90) == 90
    assert compress_attribute(70) == 70
    assert compress_attribute(1) == 1


def test_generated_winger_faceoffs_and_goalie_attrs():
    random.seed(7)
    gen = PlayerGenerator()
    wingers = [gen.create_player("NHL_ELITE", "PRIME",
                                 PlayerPosition.LEFT_WING)
               for _ in range(60)]
    assert max(p.faceoffs for p in wingers) <= 80
    assert max(max(p.passing, p.strength, p.teamwork)
               for p in wingers) <= 97
    assert all(p.goaltending <= 60 for p in wingers)
    centres = [gen.create_player("NHL_ELITE", "PRIME",
                                 PlayerPosition.CENTER)
               for _ in range(60)]
    assert (sum(p.faceoffs for p in centres)
            > sum(p.faceoffs for p in wingers) + 600)
    goalies = [gen.create_player("NHL_ELITE", "PRIME",
                                 PlayerPosition.GOALIE)
               for _ in range(30)]
    assert all(p.faceoffs <= 65 and p.shooting <= 65 for p in goalies)


def test_star_salary_curve_has_no_gate_cliffs():
    gen = PlayerGenerator()
    p = Player(first_name="T", last_name="P", age=28,
               primary_position=PlayerPosition.CENTER)
    sals = {}
    for ovr in (84, 85, 86, 87, 89, 90, 91, 92):
        sal, _y, _t, _a = gen.determine_contract_info(
            p, "NHL_ELITE", pricing_overall=float(ovr),
            rng=random.Random(1))
        sals[ovr] = sal
    # No multi-million jump across the old 85/90 category gates.
    assert sals[85] - sals[84] < 1_500_000, sals
    assert sals[90] - sals[89] < 2_000_000, sals
    assert sals[87] >= 8_000_000 and sals[92] >= 12_000_000, sals


def test_assistant_expected_aav_elc_and_curve():
    from fantasy_draft import FantasyDraftManager as M
    # Footage case: 89-OVR on $1M ELC is not "$10.6M under market".
    assert M._expected_aav_m(89, age=22, sal_m=1.0) == 1.0
    # Prime-age 89 expects high-single-digit millions, not $11.6M.
    assert 7.5 <= M._expected_aav_m(89, age=28, sal_m=1.0) <= 10.0
    assert M._expected_aav_m(72, age=28) <= 2.5      # depth ~min-2M
    assert M._expected_aav_m(94, age=28) >= 14.0     # stars higher
    vals = [M._expected_aav_m(m, age=28) for m in range(64, 100)]
    assert vals == sorted(vals)  # monotonic


def _mk(pos, age, target):
    p = Player(first_name="T", last_name="P", age=age,
               primary_position=pos)
    for attr in ("skating", "shooting", "shooting_accuracy",
                 "shooting_power", "passing", "passing_accuracy",
                 "passing_creativity", "deking", "stickhandling",
                 "vision", "hockey_iq", "offensive_awareness",
                 "defensive_awareness", "faceoffs", "faceoff_wins",
                 "composure", "endurance", "determination",
                 "off_the_puck", "one_timer", "loose_puck",
                 "wristshot", "slapshot", "backhand", "screen_shots",
                 "strength", "checking", "bodycheck", "shot_blocking",
                 "pokecheck", "anticipation", "aggressiveness",
                 "balance", "pressure_player", "goaltending",
                 "reflexes", "positioning", "rebound_control",
                 "puck_handling", "glove_hand", "stick_side",
                 "breakaway_skill", "confidence", "focus"):
        setattr(p, attr, target)
    return p


def test_prior_season_seeding_ranges_and_idempotent():
    from database_generator import seed_prior_season_stats
    star = _mk(PlayerPosition.CENTER, 27, 88)
    assert seed_prior_season_stats(star, "Toronto Maple Leafs")
    st = star.prior_season_stats
    assert 60 <= st.games_played <= 84
    assert st.goals + st.assists >= 60  # star production
    assert star.season_history[0]["gp"] == st.games_played
    assert star.stats.games_played == 0  # current season untouched
    assert not seed_prior_season_stats(star, "Toronto Maple Leafs")

    dman = _mk(PlayerPosition.LEFT_DEFENSE, 27, 88)
    seed_prior_season_stats(dman, "Toronto Maple Leafs")
    dst = dman.prior_season_stats
    assert dst.goals + dst.assists < st.goals + st.assists

    goalie = _mk(PlayerPosition.GOALIE, 28, 86)
    seed_prior_season_stats(goalie, "Toronto Maple Leafs")
    gst = goalie.prior_season_stats
    assert 35 <= gst.games_played <= 70
    assert gst.wins >= 15 and 0.885 <= gst.save_percentage <= 0.935
    assert 1.8 <= gst.goals_against_avg <= 3.6

    teen = _mk(PlayerPosition.CENTER, 18, 70)
    assert not seed_prior_season_stats(teen, "Toronto Maple Leafs")
    assert not teen.season_history


if __name__ == "__main__":
    for _n, _f in sorted(list(globals().items())):
        if _n.startswith("test_"):
            _f(); print(_n, "OK")
