"""Generational talents exist and look it (Caleb, 2026-12-31)."""
import os
import random
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import draft_generator as dg  # noqa: E402
from game_classes import PlayerPosition as P  # noqa: E402


def _star(grade="A+", pos=P.CENTER, seed=1):
    random.seed(seed)
    return dg.create_prospect(age=18, position=pos, potential=grade,
                              draft_year=2030)


def test_generational_prospect_is_an_nhl_star_at_18():
    for seed in range(12):
        pos = (P.CENTER, P.LEFT_WING, P.RIGHT_DEFENSE)[seed % 3]
        kid = _star(pos=pos, seed=seed)
        assert dg.crown_generational([kid], chance=1.0) is kid
        assert kid.generational and kid.true_potential_grade == "A+"
        assert 81 <= kid.overall_rating() <= 92
        assert kid.potential >= 97


def test_only_an_a_plus_skater_at_number_one():
    for kid in (_star("A"), _star(pos=P.GOALIE)):
        before = kid.overall_rating()
        assert dg.crown_generational([kid], chance=1.0) is None
        assert not kid.generational and kid.overall_rating() == before
    first, second = _star("A"), _star("A+")
    assert dg.crown_generational([first, second], chance=1.0) is None


def test_the_prospect_world_produces_them():
    """v0.26.102's world pool skipped this step: 0 in 60 classes."""
    import prospect_world as pw
    seen = 0
    for seed in range(4):
        random.seed(seed)
        lg = NS(teams=[], free_agents=[], undrafted_pool=[],
                draft_reentries=[], season_year=2026,
                revolutionary_state={}, draft_prospects_year=2027,
                prospect_world_pool=[],
                draft_prospects=dg.generate_draft_class(
                    336, draft_year=2027))
        chance, dg.GENERATIONAL_CHANCE = dg.GENERATIONAL_CHANCE, 1.0
        try:
            cls = pw.build_draft_pool(lg, 2027)
        finally:
            dg.GENERATIONAL_CHANCE = chance
        flagged = [p for p in cls if p.generational]
        assert len(flagged) == (1 if cls[0].potential_grade == "A+"
                                and cls[0].primary_position != P.GOALIE
                                else 0)
        seen += len(flagged)
    assert seen > 0, "no generational prospect in any class"
    assert 0 < dg.GENERATIONAL_CHANCE < 1


def test_class_as_a_whole_is_not_inflated():
    """No cap on stars; the middle of the class is what must not drift."""
    random.seed(20261013)
    cls = dg.generate_draft_class(336, draft_year=2030)
    kids = sorted(p.overall_rating() for p in cls if p.age == 18)
    assert 46 <= kids[len(kids) // 2] <= 51
    assert kids[int(len(kids) * .9)] <= 62


def test_generational_ceiling_is_95_plus_and_stars_can_pass_91():
    import potential_bands as pb
    for seed in range(8):
        kid = _star(seed=seed)
        dg.crown_generational([kid], chance=1.0)
        assert 97 <= pb.effective_ceiling(kid) <= 99
        assert kid._potential_cap() >= 97
    star = _star("A+")
    band = pb.seed_band(star, force=True)
    assert round(pb.effective_ceiling(star)) == 90  # expected peak as before
    assert band["high"] == pb.STAR_PEAK == 96       # a great run goes further


def test_new_league_opens_with_players_at_the_very_top():
    from database_generator import DatabaseGenerator
    import database_generator as db

    def league(seed):
        random.seed(seed)
        gen = db.DatabaseGenerator(db.DATABASE_CONFIGURATIONS["Small"])
        players = [gen._create_enhanced_player(25, pos, 1.55)
                   for pos in (P.CENTER, P.LEFT_WING, P.RIGHT_DEFENSE,
                               P.CENTER, P.RIGHT_WING, P.LEFT_WING)]
        for i, p in enumerate(players):
            DatabaseGenerator._scale_player_to_overall(p, 91 - i // 3)
        return NS(teams=[NS(league_name="National Hockey League",
                            roster=players)])
    crowned = 0
    for seed in range(20):
        lg = league(seed)
        DatabaseGenerator._crown_league_stars(lg)
        top = sorted((int(p.overall_rating()) for p in lg.teams[0].roster),
                     reverse=True)
        gens = [p for p in lg.teams[0].roster
                if getattr(p, "generational", False)]
        assert len(gens) == (top[0] >= 95)
        crowned += len(gens)
        rest = top[len(gens):]
        assert 92 <= rest[0] <= 94 and rest[3] <= 91, top
    assert 8 <= crowned <= 19
