"""_is_goalie sweep: every copy delegates to position_utils.is_goalie,
which accepts enum / "GOALIE" / plain "G" and rejects skaters."""
import ast
import os
import sys
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main():
    from game_classes import PlayerPosition
    from position_utils import is_goalie

    shapes = [
        (PlayerPosition.GOALIE, True),
        ("GOALIE", True), ("Goalie", True), ("G", True), (" g ", True),
        ("PlayerPosition.GOALIE", True), ("GOALTENDER", True),
        (PlayerPosition.CENTER, False), ("C", False), ("LW", False),
        ("LD", False), ("D", False), ("", False), (None, False),
    ]
    for pos, exp in shapes:
        assert is_goalie(NS(primary_position=pos)) == exp, pos
        assert is_goalie(pos) == exp, pos
    assert is_goalie(NS(position="G")) is True
    assert is_goalie(NS()) is False
    assert is_goalie(None) is False

    # Representative former copies now agree on every shape.
    import advanced_metrics, ahl_system, awards_race, condition_system
    import deployment_policy, mesh_system, roster_limits, training_camp
    for mod in (advanced_metrics, ahl_system, awards_race,
                condition_system, deployment_policy, mesh_system,
                roster_limits, training_camp):
        for pos, exp in shapes:
            got = mod._is_goalie(NS(primary_position=pos))
            assert got == exp, (mod.__name__, pos, got)

    # Invariant: no non-archive _is_goalie definition keeps its own logic.
    swept = 0
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames
                       if d not in ("archive", "tests", "__pycache__")]
        for fn in filenames:
            if not fn.endswith(".py") or fn == "position_utils.py":
                continue
            path = os.path.join(dirpath, fn)
            tree = ast.parse(open(path).read())
            for node in ast.walk(tree):
                if (isinstance(node, ast.FunctionDef)
                        and "is_goalie" in node.name):
                    src = ast.get_source_segment(open(path).read(), node)
                    assert "position_utils" in src, (path, node.name)
                    swept += 1
    assert swept >= 40, swept
    print(f"is_goalie sweep OK ({swept} delegating definitions)")


def test_everything():
    assert not main()


if __name__ == "__main__":
    main()
