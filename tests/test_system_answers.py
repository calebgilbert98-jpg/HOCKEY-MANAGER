"""Having the answer to a rival's systems is worth something. The table of
answers was there, and rivals changed systems because of it, but no engine
read it: answering you only cost them familiarity."""
import itertools
import os
import statistics as st
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tactics as tx  # noqa: E402


def club(familiarity=100, **systems):
    return NS(team_name="X", roster=[], staff=[], tactics_familiarity=familiarity,
              tactics=dict(tx.DEFAULT_TACTICS, **systems))


def test_an_answer_helps_and_the_other_side_pays_for_it():
    trap = club(neutral_zone="nz_trap_131", dzone="dz_hybrid",
                ozone="oz_cycle", breakout="bo_controlled")
    stuck = club(neutral_zone="nz_trap_131", dzone="dz_hybrid",
                 ozone="oz_cycle", breakout="bo_controlled")
    answer = club(neutral_zone="nz_trap_131", dzone="dz_hybrid",
                  ozone="oz_cycle", breakout="bo_direct")
    assert tx.answer_edges(stuck, trap) == (1.0, 1.0)
    ours, theirs = tx.answer_edges(answer, trap), tx.answer_edges(trap, answer)
    assert any(a[0] == "neutral_zone" for a in tx.answers_held(answer, trap))
    assert abs(ours[0] + theirs[0] - 2.0) < 1e-9


def test_an_answer_nobody_has_learned_is_worth_less():
    rival = club(pp="umbrella")
    new, old = (club(f, pk="passive_box") for f in (20, 100))
    assert tx.answer_edges(rival, old)[1] < tx.answer_edges(rival, new)[1] < 1


def test_both_engines_read_the_same_edge():
    import inspect
    import simulation
    us, them = club(pk="passive_box"), club(pp="umbrella")
    plain = club(pk="split")
    a, b = (tx.matchup_modifiers(c, them)["away_pp"] for c in (us, plain))
    pk = [tx.resolve_team_tactics(c)["pk"] for c in (us, plain)]
    assert a / (2 - pk[0]) < b / (2 - pk[1])
    assert "answer_edges" in inspect.getsource(
        simulation.GameSim._team_tactics_xg_factor)


def test_no_set_of_systems_has_everybody_answered():
    """Against the league's own 32 clubs the best set is worth a little,
    and the average club nothing at all."""
    league = [club(**v) for v in tx.NHL_TEAM_TACTICS.values()]
    even = [c for c in tx.ALL_CATEGORIES if c[0] not in ("pp", "pk")]
    best = max(
        st.mean(tx.answer_edges(mine, other)[0] for other in league)
        for mine in (club(**dict(zip((c[0] for c in even), keys)))
                     for keys in itertools.product(
                         *(tx.CATALOGS[c[0]] for c in even))))
    assert best < 1.02, best
    among = st.mean(tx.answer_edges(a, b)[0]
                    for a, b in itertools.permutations(league, 2))
    assert abs(among - 1.0) < 1e-6
