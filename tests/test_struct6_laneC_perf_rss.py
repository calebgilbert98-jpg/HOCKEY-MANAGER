"""Structural pass6 laneC permanent guards (REGRESSION_GUARDS.md).

Repeat classes: advance perf fixed by calibration/RNG drift (must be
bit-identical), RSS slope claimed from a dead/incomplete run.
These are the fast CI forms: sanitize fast-path equivalence fuzz,
ensure_band identity/no-churn + reseed still fires, practice/coach
factor cache equivalence with RNG-state equality, Player.__eq__
identity, veteran pedigree fast path, RSS slope script resumability
contract (workspace checkpoints, not /tmp).
"""
import copy
import os
import random
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import potential_bands as pb


def _player(band=None, grade="B", true="B", age=21):
    return SimpleNamespace(potential_band=band, potential_grade=grade,
                           true_potential_grade=true, age=age,
                           primary_position=SimpleNamespace(value="C"),
                           overall_rating=lambda: 70)


def _seeded():
    p = _player()
    band = pb.seed_band(p, force=True)
    assert band is not None
    return p, band


def test_sanitized_fast_path_equivalence_fuzz():
    _p, band = _seeded()
    assert pb._is_sanitized(band)
    rng = random.Random(20261228)
    keys = list(band.keys())
    for trial in range(300):
        b = copy.deepcopy(band)
        for _ in range(rng.randint(0, 3)):
            k = rng.choice(keys)
            b[k] = rng.choice([None, "x", 0, 1, 0.5, 70.123456, -3.0,
                               99.99, [], [1], True, float("nan")])
        p = _player(band=copy.deepcopy(b))
        got = pb.get_band(p)
        want = pb._sanitize(copy.deepcopy(b))
        # repr compare: NaN fields survive sanitize and NaN != NaN.
        assert repr(got) == repr(want), (trial, b, got, want)
        if pb._is_sanitized(b):
            assert repr(pb._sanitize(copy.deepcopy(b))) == repr(b)


def test_ensure_band_no_identity_churn_and_reseed():
    p, band = _seeded()
    band["years"] = 1  # frozen band
    out1 = pb.ensure_band(p)
    out2 = pb.ensure_band(p)
    assert out1 is band and out2 is band
    assert p.potential_band is band
    # Pre-first-year truth change still reseeds.
    p2, band2 = _seeded()
    p2.true_potential_grade = "A+"
    out = pb.ensure_band(p2)
    assert out is not band2 and out["seeded_from"] == "A+"
    # Corrupt band still reseeds.
    p3 = _player(band={"low": "junk"})
    assert pb.ensure_band(p3)["v"] == pb.BAND_VERSION


def test_practice_total_is_the_product_of_its_parts():
    import coach_practice as cp
    team = SimpleNamespace(tactic_even_strength="Offensive",
                           tactic_power_play="Very Offensive",
                           tactic_penalty_kill="Defensive", staff=[],
                           roster=[])
    player = SimpleNamespace(archetype="Sniper",
                             primary_position=SimpleNamespace(value="RW"),
                             coachability=70, work_ethic=70, morale=70,
                             determination=70, adaptability=70)
    for drill in ("skating", "shooting", "passing", "checking",
                  "defense", "hockey_iq", "conditioning"):
        bd = cp.practice_breakdown(team, player, drill)
        aff, _ = cp.archetype_affinity(player, drill)
        sysfit, _l, _t = cp.system_practice_fit(team, drill)
        assert aff == bd["affinity"] and sysfit == bd["system"]
        product = (bd["coach_mult"] * bd["affinity"] * bd["attitude"]
                   * bd["fit"] * bd["system"] * bd["style_fit"])
        want = min(1.75, max(0.45, product))
        assert abs(bd["total_mult"] - want) < 0.005


def test_dev_ctx_cache_rng_and_result_identical():
    from game_classes import PlayerPosition
    from player_development_system import PlayerDevelopmentEngine
    eng = PlayerDevelopmentEngine.__new__(PlayerDevelopmentEngine)
    eng.development_history = {}

    def mk():
        p = SimpleNamespace(
            age=20, primary_position=PlayerPosition.CENTER,
            development_arc="standard", emergency_filler=False,
            potential=object(), skating=60, shooting=60, passing=60,
            checking=60, defense=60, hockey_iq=60, determination=60,
            leadership=60, strength=60, conditioning=60, faceoffs=60,
            controversy=10, happiness=70, potential_grade="B",
            archetype="Sniper", id=1)
        p._potential_cap = lambda: 82
        return p

    team = SimpleNamespace(tactic_even_strength="Offensive",
                           tactic_power_play="", tactic_penalty_kill="",
                           staff=[], roster=[])
    def mk_coach():
        # Fresh per arm: ensure_reputation_fields deals
        # base_controversy with RNG on first touch.
        return SimpleNamespace(influence=80, working_with_youngsters=70,
                               id=9)
    # Uncached (legacy per-attribute) vs shared ctx: same changes,
    # same RNG stream position afterwards.
    random.seed(777)
    p1 = mk()
    ch1 = eng.process_monthly_development(p1, coach=mk_coach(), team=team)
    state1 = random.getstate()
    # Legacy path: no ctx, attribute by attribute, applying changes
    # exactly as process_monthly does.
    random.seed(777)
    p2 = mk(); coach2 = mk_coach()
    ch2 = {}
    for attr in ('skating', 'shooting', 'passing', 'checking', 'defense',
                 'hockey_iq', 'determination', 'leadership', 'strength',
                 'conditioning', 'faceoffs'):
        c = eng.calculate_attribute_development(p2, attr, coach=coach2,
                                                team=team)
        if c != 0:
            setattr(p2, attr, max(1, min(100, getattr(p2, attr) + c)))
            ch2[attr] = c
    assert ch1 == ch2
    assert random.getstate() == state1


def test_player_eq_identity_and_id():
    from game_classes import Player
    a = Player.__new__(Player); a.id = 5
    b = Player.__new__(Player); b.id = 5
    c = Player.__new__(Player); c.id = 6
    assert a == a and a == b and a != c and a != 5
    assert hash(a) == hash(b)


def test_veteran_pedigree_fast_path_and_young_dealt():
    import reputation_system as rs
    vet = SimpleNamespace(primary_position="C", age=31,
                          true_potential_grade="B", potential_grade="B",
                          pedigree_floor="", farm_league="",
                          farm_season={}, farm_history=[],
                          draft_round=1, reputation=50, controversy=0,
                          base_controversy=10, controversy_history=[],
                          reputation_history=[])
    rs.ensure_reputation_fields(vet)
    assert vet.pedigree_floor == ""
    young = SimpleNamespace(primary_position="C", age=19,
                            true_potential_grade="B", potential_grade="B",
                            pedigree_floor="", farm_league="",
                            farm_season={}, farm_history=[],
                            draft_round=1, reputation=50, controversy=0,
                            base_controversy=10, controversy_history=[],
                            reputation_history=[])
    rs.ensure_reputation_fields(young)
    assert young.pedigree_floor  # dealt, not skipped


def test_rss_slope_script_resumable_workspace_checkpoints():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "qa_struct6_laneC",
                            "rss_slope6.py")).read()
    # Pass5 checkpoints lived in /tmp and died with the VM restart;
    # pass6 must checkpoint under the workspace and support resume.
    assert "checkpoints" in src and "/tmp/struct" not in src
    assert "resume" in src
    assert "2036" in src  # S6-10 slope endpoint unchanged
