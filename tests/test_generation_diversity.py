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
