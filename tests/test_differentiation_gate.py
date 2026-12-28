"""Differentiation gate regression tests (2026-12-24, Lane B).

Fast unit checks for the cosmetic/unwired fixes; paired distribution
proof lives in qa_differentiation_gate.py.
"""
import random
from types import SimpleNamespace


def _team(**kw):
    base = dict(team_name="Boston Bruins", city="Boston", roster=[],
                staff=[], tactics={}, tactics_familiarity=85.0,
                tactic_even_strength="Balanced",
                tactic_power_play="Offensive",
                tactic_penalty_kill="Defensive")
    base.update(kw)
    return SimpleNamespace(**base)


def test_legacy_slider_not_stale_cached():
    import tactics as tx
    t = _team()
    tx.ensure_team_tactics(t)
    t.tactic_even_strength = "Very Defensive"
    low = tx.resolve_team_tactics(t)["attack"]
    # UI path: plain setattr, no cache bust.
    t.tactic_even_strength = "Very Offensive"
    high = tx.resolve_team_tactics(t)["attack"]
    assert high > low + 0.08
    t.tactic_power_play = "Conservative"
    pp_low = tx.resolve_team_tactics(t)["pp"]
    t.tactic_power_play = "Very Offensive"
    assert tx.resolve_team_tactics(t)["pp"] > pp_low + 0.05


def test_special_shares_pp1_majority_by_style():
    from deployment_policy import _special_shares
    drill = _special_shares([420.0, 390.0], "drill_sergeant", "PP")
    players = _special_shares([420.0, 390.0], "players_coach", "PP")
    assert 0.62 <= drill[0] <= 0.80
    assert drill[0] > players[0] + 0.05
    assert abs(sum(drill) - 1.0) < 1e-9
    pk = _special_shares([300.0, 290.0], "balanced", "PK")
    assert 0.50 <= pk[0] <= 0.65


def test_special_unit_rotation():
    from shift_engine import ShiftState, special_unit_for, note_even_strength
    st = ShiftState()
    team = _team()
    sim = SimpleNamespace(clock=1200.0, period=1)
    assert special_unit_for(sim, team, st, "PP") == 1
    sim.clock = 1200.0 - 100.0  # deep into the minor: PP2's turn
    assert special_unit_for(sim, team, st, "PP") == 2
    sim.clock = 1200.0 - 125.0  # next cycle (major): PP1 again
    assert special_unit_for(sim, team, st, "PP") == 1
    note_even_strength(st)
    sim.clock = 900.0
    assert special_unit_for(sim, team, st, "PP") == 1  # fresh PP, PP1


def test_condition_seeds_energy_and_travel():
    import condition_system as cs
    fresh = SimpleNamespace(condition=95.0)
    worn = SimpleNamespace(condition=55.0)
    cs.reset_game_fatigue(fresh)
    cs.reset_game_fatigue(worn)
    assert cs.get_game_energy(fresh) == 100.0
    assert cs.get_game_energy(worn) < 92.0
    assert cs.travel_burden("Boston", "Los Angeles", 0) > 1.0
    assert cs.travel_burden("Boston", "New York", 0) == 0.0
    assert (cs.travel_burden("Boston", "Los Angeles", 3)
            < cs.travel_burden("Boston", "Los Angeles", 0) * 0.5)
    assert cs.travel_burden("Boston Bruins", "Los Angeles Kings", 0) > 1.0


def test_chemistry_reads_archetype():
    from line_chemistry import _role_name
    p = SimpleNamespace(archetype="Sniper")
    assert _role_name(p) == "Sniper"
    p.archetype = "Playmaker"
    assert _role_name(p) == "Playmaker"


def test_staff_ambition_varies():
    from game_classes import Staff, StaffRole
    random.seed(7)
    ambitions = {Staff(f"F{i}", "L", StaffRole.GENERAL_MANAGER).ambition
                 for i in range(60)}
    assert len(ambitions) >= 3


def test_gm_archetype_spread_on_generated_axes():
    # Axis values spanning the generated distributions must not collapse
    # to one archetype (was 26/32 Developer).
    from ai_gm_identity import gm_identity_from_staff

    def staff(**kw):
        base = dict(determination=65, controversy=50, adaptability=65,
                    working_with_youngsters=65, player_development=65,
                    man_management=65, leadership=65, control_need=50,
                    ambition="climb", years_with_team=2, reputation=50,
                    age=50, experience=10, first_name="A", last_name="B")
        base.update(kw)
        return SimpleNamespace(**base)

    cases = [
        staff(ambition="stanley_cup", determination=95, controversy=80,
              adaptability=35, control_need=85,
              working_with_youngsters=40, player_development=40),
        staff(ambition="developer", working_with_youngsters=95,
              player_development=92, controversy=30),
        staff(ambition="lifer", years_with_team=8, man_management=90,
              leadership=88, controversy=30),
        staff(),
    ]
    archs = {gm_identity_from_staff("T", s).archetype for s in cases}
    assert len(archs) >= 3, archs
