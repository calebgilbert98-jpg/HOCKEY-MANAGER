"""Beta13 laneB possession gates: fatigue/forecheck/structure breaks,
not rubber-band. Gate-gradient probe (n=96 paired, talent+8) found
dump-in (.706/.432) and pass-entry (.652/.375) steepest; cycle gate
read no fatigue; gate energy was equal both sides (~80), so fatigue
alone could not break possession. Fix: fatigue-symmetric gates, OZ
work drain asymmetry, slope/noise compression with intercept pivots
at the steep gates. No score-state or siege-count term anywhere.
"""
import os
import ast
import inspect
import random
import sys
import textwrap

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from simulation import GameSim


def gate(intercept, method):
    """(noise, damp, intercept) as the engine really passes them.

    Finds the _battle_margin call in ``method`` whose intercept starts from
    ``intercept``, so retuning or removing a gate fails here."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(
        getattr(GameSim, method))))
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call)
                and getattr(node.func, "attr", "") == "_battle_margin"):
            continue
        kw = next((k.value for k in node.keywords
                   if k.arg == "intercept"), None)
        if isinstance(kw, ast.BinOp):       # constant + a situational bonus
            kw = kw.left
        try:
            vals = [ast.literal_eval(x) for x in (*node.args[2:4], kw)]
        except (ValueError, TypeError):
            continue
        if vals[2] == intercept:
            found.append(tuple(vals))
    assert len(found) == 1, (method, found)
    return found[0]


def win_rate(att, dfn, noise, damp, intercept, n=20000, seed=7):
    rng_state = random.getstate()
    random.seed(seed)
    try:
        wins = sum(
            GameSim._battle_margin(att, dfn, noise, damp,
                                   intercept=intercept) > 0
            for _ in range(n))
    finally:
        random.setstate(rng_state)
    return wins / n


def test_dump_gate_gradient_bounded_baseline_held():
    # Typical gap ~+7.7 (2-attr sums ~168 vs ~160); talent+8 shifts
    # the gap by +-16. Old gate: .706/.432 measured in paired games.
    g = gate(-1.6, "_attempt_dump_in")
    base = win_rate(168, 160.3, *g)
    strong = win_rate(184, 160.3, *g)
    weak = win_rate(168, 176.3, *g)
    assert 0.45 < base < 0.58, base
    assert strong - weak < 0.20, (strong, weak)
    assert strong > base > weak


def test_pass_entry_gradient_bounded():
    g = gate(-0.5, "_attempt_pass_entry")
    base = win_rate(162.5, 160, *g)
    strong = win_rate(178.5, 160, *g)
    weak = win_rate(162.5, 176, *g)
    assert 0.42 < base < 0.56, base
    assert strong - weak < 0.20, (strong, weak)


def test_cycle_gate_gradient_bounded():
    # Per-attribute averages; talent gap shift +-8.
    g = gate(1.2, "_resolve_offensive_cycle")
    base = win_rate(74.2, 80, *g)
    strong = win_rate(82.2, 80, *g)
    weak = win_rate(74.2, 88, *g)
    assert 0.42 < base < 0.58, base
    assert strong - weak < 0.14, (strong, weak)


def test_unit_energy_mult():
    sim = GameSim.__new__(GameSim)
    sim.player_fatigue = {1: 100, 2: 50}
    from types import SimpleNamespace
    p1 = SimpleNamespace(id=1, game_energy=100)
    p2 = SimpleNamespace(id=2, game_energy=50)
    # condition_system curve: fresh 1.0, half-energy ~0.75 (res 70
    # default via getattr fallbacks may vary) -- bounds only.
    v = sim._unit_energy_mult([p1, p2])
    assert 0.7 < v < 0.95, v
    assert sim._unit_energy_mult([]) == 1.0
