"""R21 god-object split: regression guard for method-length reductions.

As R21 extracts helpers out of the god methods in game_manager.py /
simulation.py, this test pins the completed methods at <=200 lines and
asserts the total count of >200-line methods never grows again.

Baseline (2026-10-17, after the _process_single_game_result snapshot-preamble
extraction): game_manager.py has 10 methods >200 lines, simulation.py has 6.
Update the pinned baselines as further R21 chunks land.

v101 lane A (2026-12-31): game_manager.py had regressed to 16 methods >200
lines (incl. _apply_stats_from_events back at 265); verbatim helper
extractions brought __init__, apply_startup_settings,
_validate_contract_terms, _apply_stats_from_events,
_record_season_to_history, _simulate_game_lightweight and
_update_offseason_reputations to <=200, leaving 9. simulation.py untouched by lane A.
v101 lane B (2026-12-31): simulation.py 9 -> 4 methods >200 via verbatim
extraction (_shape_positions, _handle_goal, _get_on_ice, _attempt_pass,
_resolve_faceoff); seeded determinism bit-identical.
"""
import ast
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# Methods already split by R21 chunks; each must stay at/below 200 lines.
COMPLETED = {
    "game_manager.py": ["end_of_season", "handle_contract_offer",
                        "_build_game_stats_fallback", "_apply_stats_from_events",
                        "_apply_game_result_body",
                        "_rollback_game_result_snapshots",
                        "_process_single_game_result",
                        "_snapshot_game_result_state",
                        "__init__", "apply_startup_settings",
                        "_validate_contract_terms",
                        "_record_season_to_history",
                        "_simulate_game_lightweight",
                        "_update_offseason_reputations"],
    "simulation.py": ["_shape_positions", "_handle_goal", "_get_on_ice",
                      "_attempt_pass", "_resolve_faceoff"],
}

# Pinned counts of methods still >200 lines (shrink as R21 progresses).
BASELINE_OVER_200 = {
    "game_manager.py": 9,
    "simulation.py": 4,
}


def _func_lengths(path):
    """{qualified name: lines}; the longest where a name is used twice."""
    out = {}

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef):
                walk(child, prefix + child.name + ".")
            elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = prefix + child.name
                lines = child.end_lineno - child.lineno + 1
                out[name] = max(lines, out.get(name, 0))
                walk(child, name + ".")
            else:
                walk(child, prefix)
    walk(ast.parse((REPO / path).read_text()), "")
    return out


def test_completed_methods_stay_under_200_lines():
    for fname, names in COMPLETED.items():
        main = {"game_manager.py": "GameManager.",
                "simulation.py": "GameSim."}[fname]
        lengths = {k.removeprefix(main): v
                   for k, v in _func_lengths(fname).items()
                   if k.startswith(main)}
        for name in names:
            assert name in lengths, "%s missing from %s" % (name, fname)
            assert lengths[name] <= 200, (
                "%s.%s is %d lines (>200) -- R21 regression"
                % (fname, name, lengths[name])
            )


def test_over_200_count_does_not_grow():
    for fname, baseline in BASELINE_OVER_200.items():
        lengths = _func_lengths(fname)
        over = {n: ln for n, ln in lengths.items() if ln > 200}
        assert len(over) <= baseline, (
            "%s has %d methods >200 lines (baseline %d); new offenders: %s"
            % (fname, len(over), baseline,
               sorted(set(over) - set(COMPLETED.get(fname, []))))
        )
