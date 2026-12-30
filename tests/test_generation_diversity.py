"""PD-08 generation diversity: identity dealt, modern proportions."""
import random
from collections import Counter
from game_classes import Player, PlayerPosition
from generation_diversity import ARCHETYPE_WEIGHTS, deal_generation_identity


def _players(n=600, seed=1000):
    random.seed(seed)
    out = []
    for i in range(n):
        pos = random.choice([PlayerPosition.CENTER, PlayerPosition.LEFT_WING,
                             PlayerPosition.RIGHT_WING, PlayerPosition.LEFT_DEFENSE,
                             PlayerPosition.RIGHT_DEFENSE, PlayerPosition.GOALIE])
        p = Player(first_name=f"P{i}", last_name="Test", age=random.randint(18, 36),
                   primary_position=pos)
        deal_generation_identity(p)
        out.append(p)
    return out


def test_enforcer_rare_skill_present():
    fwd = ARCHETYPE_WEIGHTS["F"]
    assert fwd["Enforcer"] <= 3
    assert fwd["Sniper"] >= 15 and fwd["Playmaker"] >= 15


def test_identity_dealt_for_every_player():
    players = _players()
    assert all(getattr(p, "archetype", "") for p in players)
    assert all(getattr(p, "ambition", "") in
               ("cup", "money", "ice_time", "stability", "home") for p in players)
    assert all(getattr(p, "personality_blend", "") for p in players)
    labels = Counter("Model" if (p.controversy or 0) < 20 else "other"
                     for p in players)
    assert labels["Model"] < len(players) * 0.6  # not flat
    arch = Counter(p.archetype for p in players)
    assert len(arch) >= 12
    assert arch["Enforcer"] < len(players) * 0.06


def test_old_save_identity_never_redealt():
    random.seed(7)
    p = Player(first_name="Old", last_name="Save", age=30,
               primary_position=PlayerPosition.CENTER)
    p.base_controversy = 12
    p.controversy = 12
    p.ambition = "cup"
    deal_generation_identity(p)
    assert p.base_controversy == 12
    assert p.ambition == "cup"


def test_seed_pass_single_source_no_redeal():
    from player_decision import seed_identity_fields
    random.seed(11)
    fresh = [Player(first_name=f"F{i}", last_name="Pool", age=27,
                    primary_position=PlayerPosition.CENTER)
             for i in range(200)]
    seed_identity_fields(fresh)
    assert all(getattr(p, "personality_blend", "") for p in fresh)
    assert all(getattr(p, "ambition", "") for p in fresh)
    locked = [(p.base_controversy, p.ambition, p.personality_blend)
              for p in fresh]
    seed_identity_fields(fresh)
    assert locked == [(p.base_controversy, p.ambition,
                       p.personality_blend) for p in fresh]


def test_player_generator_dealt_identity_not_classifier():
    """PD-08 residual: create_player overwrote the dealt archetype
    with classify_player (Two-Way 63-75%, Enforcer 6-8%, Grinder ~2%
    of forwards). Dealt identity must survive at modern proportions."""
    from player_generator import PlayerGenerator
    random.seed(42)
    pg = PlayerGenerator()
    fwd = [pg.create_player(
        skill_tier="NHL_STARTER", age_category="PRIME",
        position=random.choice([PlayerPosition.CENTER,
                                PlayerPosition.LEFT_WING,
                                PlayerPosition.RIGHT_WING]),
        team_name="Free Agent") for _ in range(600)]
    arch = Counter(p.archetype for p in fwd)
    assert all(p.intended_archetype == p.archetype for p in fwd)
    assert arch["Two-Way Forward"] < len(fwd) * 0.40
    assert arch["Enforcer"] < len(fwd) * 0.04
    assert arch["Grinder"] > len(fwd) * 0.08
    assert arch["Sniper"] + arch["Playmaker"] > len(fwd) * 0.20
    # Tendencies carry the identity (was a flat 30-70 wipe).
    enf = [p for p in fwd if p.archetype == "Enforcer"]
    if enf:
        assert sum(p.hitting_tendency for p in enf) / len(enf) > 70


def test_entry_archetype_grade_correlated_no_elite_enforcer():
    """An A-grade Enforcer/Grinder must never be dealt (the #1-entry
    Enforcer), while the low grades still carry the physical tail."""
    from draft_generator import get_archetype_for_position
    random.seed(9)
    elite = Counter(get_archetype_for_position(
        PlayerPosition.CENTER, potential=g)[0]
        for g in ("A+", "A", "A-") for _ in range(400))
    assert elite["Enforcer"] == 0 and elite["Grinder"] == 0
    low = Counter(get_archetype_for_position(
        PlayerPosition.CENTER, potential="C")[0] for _ in range(2000))
    assert low["Enforcer"] > 0 and low["Grinder"] > low["Sniper"]


def test_entry_board_top_is_skill_not_enforcer_or_goalie_sweep():
    from draft_generator import generate_draft_class
    random.seed(1000)
    cls = generate_draft_class(336)
    top32 = [p.archetype for p in cls[:32]]
    assert "Enforcer" not in top32 and "Grinder" not in top32
    assert cls[0].archetype not in ("Enforcer", "Grinder")
    assert sum(1 for p in cls[:10]
               if p.primary_position == PlayerPosition.GOALIE) <= 2


def test_established_batch_goalie_depth_org_mix():
    """Established batches deal ~11% goalies (org depth), not the 6%
    draft share that left classic orgs with ~3 goalies total."""
    from player_generator import PlayerGenerator
    random.seed(5)
    pg = PlayerGenerator()
    pool = [pg.create_player(skill_tier="NHL_DEPTH",
                             age_category="PRIME",
                             team_name="Free Agent")
            for _ in range(800)]
    goalies = sum(1 for p in pool
                  if p.primary_position == PlayerPosition.GOALIE)
    assert goalies > len(pool) * 0.08


def test_skilled_finesse_is_a_real_archetype():
    """Draft/player generation dealt Skilled Finesse but the taxonomy
    did not know it, so get_archetype silently reclassified it away."""
    from player_archetypes import get_archetype, signature_composites
    p = Player(first_name="Skill", last_name="Finesse", age=24,
               primary_position=PlayerPosition.LEFT_WING)
    p.archetype = "Skilled Finesse"
    assert get_archetype(p) == "Skilled Finesse"
    assert signature_composites(p)


def test_classic_org_goalie_depth_and_prospects_assigned():
    """Classic population left orgs at ~3 goalies with an empty
    prospects bucket (the Free-Agent filter never matched rookie
    team names). Every org now carries 5+ goalies and prospects."""
    from database_manager import DatabaseManager
    from game_classes import Team
    random.seed(20261229)
    dm = DatabaseManager()
    database = dm.initialize_database()
    teams = [Team(f"Team {i}", f"City {i}", "Atlantic", "Eastern")
             for i in range(32)]
    for t in teams:
        t.league_name = "National Hockey League"
    dm.populate_nhl_teams(teams, database["nhl_players"])
    for t in teams:
        goalies = [p for b in ("roster", "ahl_roster", "prospects")
                   for p in (getattr(t, b, []) or [])
                   if p.primary_position == PlayerPosition.GOALIE]
        assert len(goalies) >= 5, (t.team_name, len(goalies))
        assert len(t.prospects) >= 5


def test_goalie_overall_aligned_with_skaters_at_ahl_quality():
    """PD-08 residual: +9/+14 crease boost made AHL goalies average
    73.1 vs skaters 62.0 (AHL top-8 and U23 top-20 all goalies)."""
    import statistics
    from database_generator import (DATABASE_CONFIGURATIONS,
                                    DatabaseGenerator)
    gen = DatabaseGenerator(DATABASE_CONFIGURATIONS["Small"])
    means = {}
    for pos in (PlayerPosition.CENTER, PlayerPosition.GOALIE):
        random.seed(1)
        means[pos] = statistics.mean(
            gen._create_enhanced_player(24, pos, 1.02).overall_rating()
            for _ in range(200))
    assert abs(means[PlayerPosition.GOALIE]
               - means[PlayerPosition.CENTER]) < 4.0, means


def test_ahl_farm_slate_is_dressable_12f6d2g():
    """PD-08 AHL slate: farm bucket was 18 (10F/6D/2G)."""
    from collections import Counter as _C
    from database_generator import (DATABASE_CONFIGURATIONS,
                                    DatabaseGenerator)
    from game_classes import Team
    random.seed(3)
    gen = DatabaseGenerator(DATABASE_CONFIGURATIONS["Small"])
    team = Team("Farm", "City", "Div", "Conf")
    pool = gen._generate_players_by_position(20, 1.0, team, profile="ahl")
    counts = _C(p.primary_position for p in pool)
    assert len(pool) == 20
    assert counts[PlayerPosition.GOALIE] == 2
    assert sum(counts[p] for p in (PlayerPosition.CENTER,
               PlayerPosition.LEFT_WING,
               PlayerPosition.RIGHT_WING)) == 12
    assert sum(counts[p] for p in (PlayerPosition.LEFT_DEFENSE,
               PlayerPosition.RIGHT_DEFENSE)) == 6


def test_depth_forward_dealt_to_low_grades_never_elite():
    from draft_generator import get_archetype_for_position
    random.seed(9)
    elite = Counter(get_archetype_for_position(
        PlayerPosition.CENTER, potential=g)[0]
        for g in ("A+", "A", "A-") for _ in range(300))
    assert elite["Depth Forward"] == 0
    low = Counter(get_archetype_for_position(
        PlayerPosition.CENTER, potential="C")[0] for _ in range(2000))
    assert low["Depth Forward"] > 40


def test_top_salary_identity_caps():
    """No $17M goalie / $13M Depth Forward at generation."""
    from salary_cap_system import generation_band_ceiling
    g = Player(first_name="G", last_name="T", age=28,
               primary_position=PlayerPosition.GOALIE)
    g.archetype = "Butterfly Goalie"
    assert generation_band_ceiling(95, g) <= 12_500_000
    d = Player(first_name="D", last_name="T", age=28,
               primary_position=PlayerPosition.LEFT_WING)
    d.archetype = "Depth Forward"
    assert generation_band_ceiling(95, d) <= 6_000_000
    d.archetype = "Grinder"
    assert generation_band_ceiling(95, d) <= 9_500_000
    d.archetype = "Sniper"
    assert generation_band_ceiling(95, d) == 17_000_000
