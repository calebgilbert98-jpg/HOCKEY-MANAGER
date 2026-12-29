"""Veteran POT grade + fantasy-pool salary scale (2026-12-29 film).

Defects: most top-of-board veterans in the fantasy pool read POT A+
(generation truthful-bump + rarity scaling left stale grades), and
drafted 23-man rosters finished ~$90M against the $104M cap (cap
never bound). Pins: age-aware ceiling band shared by generation
assignment and perceived display, prospects keep upside, fog-safe
capping (belief overall only, cap-down only), and the fantasy pool
shaped to a flat near-cap payroll while normal starts keep real
cap posture.
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _player(age, attr=85, grade="A+", pos=None):
    from game_classes import Player, PlayerPosition
    p = Player(first_name="Vet", last_name="Test", age=age,
               primary_position=pos or PlayerPosition.CENTER)
    p.potential_grade = grade
    p.true_potential_grade = grade
    for k, v in list(vars(p).items()):
        if (isinstance(v, (int, float)) and not isinstance(v, bool)
                and 1 <= v <= 100 and k != "age"):
            setattr(p, k, attr)
    return p


def test_veteran_ceiling_band_examples():
    from scouting_profiles import veteran_ceiling_grade as band
    # Remaining ceiling ~ current OVR, declining with age.
    assert band(27, 92) == "A+"      # genuine star, still prime
    assert band(29, 89) == "A+"
    assert band(30, 85) == "B+"      # was A+ on the fantasy board
    assert band(28, 85) == "A-"
    assert band(31, 88) == "A"
    assert band(30, 83) == "B"
    assert band(32, 80) == "C+"
    assert band(34, 75) == "C-"
    assert band(30, 65) == "D"
    assert band(36, 60) == "F"
    # Goalies resolve later: same age/OVR reads one band higher.
    assert band(30, 89, goalie=True) == "A+"
    assert band(30, 89) == "A"
    # Monotonic in overall at every age.
    ladder = ["F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+",
              "A-", "A", "A+"]
    for age in (27, 30, 34, 38):
        ranks = [ladder.index(band(age, ovr)) for ovr in range(55, 96)]
        assert ranks == sorted(ranks), age


def test_perceived_grade_caps_veteran_keeps_prospect():
    import scouting_profiles as sp
    old = sp.FOG_OF_WAR_OVERRIDE
    sp.FOG_OF_WAR_OVERRIDE = False  # exact belief: deterministic band
    try:
        vet = _player(30, attr=85, grade="A+")
        assert vet.overall_rating() == 85
        assert sp.perceived_potential_grade(vet) == "B+"
        # Filed belief above the band is capped too; below it stands.
        vet.scout_belief_grades = {"Alpha": "A+"}
        assert sp.perceived_potential_grade(vet, team="Alpha") == "B+"
        vet.scout_belief_grades = {"Alpha": "C"}
        assert sp.perceived_potential_grade(vet, team="Alpha") == "C"
        # Prospect upside untouched, however raw the current overall.
        kid = _player(20, attr=60, grade="A+")
        assert sp.perceived_potential_grade(kid) == "A+"
        # Unknown stays unknown.
        vet.potential_grade = ""
        vet.scout_belief_grades = {}
        assert sp.perceived_potential_grade(vet) == ""
    finally:
        sp.FOG_OF_WAR_OVERRIDE = old


def test_age_aware_cap_is_fog_safe_direction():
    """Cap reads the perceiver's belief, never raises a grade, and a
    sealed-grade flip alone cannot move the perceived read."""
    from scouting_profiles import age_aware_potential_grade as cap
    vet = _player(30, attr=85, grade="A+")
    assert cap(vet, "A+", belief_ovr=85) == "B+"
    assert cap(vet, "C+", belief_ovr=85) == "C+"   # never raised
    assert cap(vet, "A+", belief_ovr=70) == "D+"   # poor read, low cap
    kid = _player(24, attr=70, grade="A+")
    assert cap(kid, "A+", belief_ovr=70) == "A+"


def test_pot_band_text_and_tip_agree_with_cap():
    import scouting_profiles as sp
    old = sp.FOG_OF_WAR_OVERRIDE
    sp.FOG_OF_WAR_OVERRIDE = False
    try:
        from native_ui.screens.fog_display import pot_band
        vet = _player(30, attr=85, grade="A+")
        text, sort_key, tip = pot_band(vet)
        assert text.startswith("B+ "), text
        assert "A+" not in tip, tip
        assert sort_key < 88
    finally:
        sp.FOG_OF_WAR_OVERRIDE = old


def test_generation_scale_rebands_veteran():
    """Rarity-style rescale must not leave a stale A+ on a veteran."""
    from database_generator import DatabaseGenerator
    vet = _player(30, attr=92, grade="A+")
    DatabaseGenerator._scale_player_to_overall(vet, 84)
    assert vet.overall_rating() <= 85
    assert vet.potential_grade in ("B+", "A-"), vet.potential_grade
    assert vet.true_potential_grade == vet.potential_grade
    # Under-27 projection grade survives a rescale.
    kid = _player(22, attr=92, grade="A+")
    DatabaseGenerator._scale_player_to_overall(kid, 84)
    assert kid.potential_grade == "A+"


def test_fantasy_pool_payroll_near_cap_normal_posture_kept():
    import salary_cap_system as scs
    from game_classes import Team
    random.seed(5)
    team = Team("Toronto Maple Leafs", "Toronto", "Div", "Conf")
    team.league_name = "National Hockey League"
    for i in range(23):
        q = _player(28 + (i % 8), attr=72 + (i % 14), grade="B")
        q.id = f"sal-{i}"
        q.first_name = f"P{i}"
        team.roster.append(q)
    scs.apply_generation_perceived_salaries([team], fantasy_draft=True)
    fantasy_payroll = sum(q.contract.salary for q in team.roster)
    target = scs.DEFAULT_CAP * scs.FANTASY_POOL_PAYROLL_TARGET_FRAC
    assert abs(fantasy_payroll - target) <= 1_000_000, fantasy_payroll
    assert fantasy_payroll <= scs.DEFAULT_CAP
    # Normal start: real public posture, not the fantasy flat target.
    scs.apply_generation_perceived_salaries([team])
    normal_payroll = sum(q.contract.salary for q in team.roster)
    assert abs(normal_payroll
               - scs._public_payroll_target(team)) <= 1_000_000
