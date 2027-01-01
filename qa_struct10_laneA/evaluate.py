"""Pass10 laneA multivariate verdict (bars written before outcomes).
Usage: evaluate.py [confirm|heldout|all]  (default all)
The evaluator, and what it needs, is in qa_struct_eval.py."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from qa_struct_eval import (DELTAS, KEYS, LEVELS, evaluate,  # noqa: E402,F401
                            levels, load, paired, verdict)

SETS = (("confirm", 51000, 64), ("heldout", 52000, 64))
ARM = "ATF"


if __name__ == "__main__":
    sys.exit(evaluate(HERE, ARM, SETS, *sys.argv[1:2],
                      ship_word="default-on"))
