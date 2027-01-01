"""Item 5 scout synthesis: consensus board, disagreement, reliability
(scout grades vs outcomes), fog enforcement (label-swap invariance).

Consumption must be a function of filed opinions + public card only:
swap every sealed field and the board must not move. Production (a
scout filing a cross-check grade) is the single sealed read, isolated
in _produce_cross_check_grade and guarded by an AST scan.
"""
import ast
import copy
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import scout_synthesis as ss


def _scout(sid, name, jpp=70):
    return NS(id=sid, full_name=name,
              role=NS(name="AMATEUR_SCOUT"),
              judging_player_ability=65, judging_player_potential=jpp)


def _player(pid, name="Kid", grade="C+", true="A+", age=18, **kw):
    p = NS(id=pid, full_name=name, age=age,
           primary_position=NS(value=kw.get("pos", "C")),
           potential_grade=grade, true_potential_grade=true,
           draft_ranking=kw.get("draft_ranking", 50.0),
           nhl_games_played=kw.get("gp", 0),
           career_games=kw.get("gp", 0),
           career_points=kw.get("pts", 0),
           shooting=kw.get("shooting", 95))
    p.overall_rating = lambda: kw.get("ovr", 91)
    return p


def _team(scouts=()):
    return NS(team_name="Test Club", staff=list(scouts),
              scouting_reports={})


def test_consensus_weighted_and_lean():
    team = _team()
    kid = _player("p1", grade="C")
    ss.record_opinion(team, kid, _scout("s1", "Ann A"), "B",
                      accuracy="A", viewings=12, season=2026)
    ss.record_opinion(team, kid, _scout("s2", "Bob B"), "C+",
                      accuracy="F", viewings=1, season=2026)
    syn = ss.synthesize(team, kid)
    # Deep A-accuracy B outweighs thin F-accuracy C+: synthesis
    # between, pulled toward B; lean vs public C is positive.
    assert syn["n_opinions"] == 2
    assert syn["synthesis_grade"] in ("B-", "B")
    assert syn["lean_rungs"] > 1.0
    assert syn["spread_rungs"] == 2
    assert syn["split"] is False
    assert syn["confidence"] == "moderate"


def test_disagreement_split_room():
    team = _team()
    kid = _player("p1", grade="C+")
    ss.record_opinion(team, kid, _scout("s1", "Ann A"), "A-",
                      accuracy="B", viewings=6, season=2026)
    ss.record_opinion(team, kid, _scout("s2", "Bob B"), "C-",
                      accuracy="B", viewings=6, season=2026)
    syn = ss.synthesize(team, kid)
    assert syn["spread_rungs"] == 6
    assert syn["split"] is True
    assert syn["confidence"] == "split room"
    rows = ss.consensus_board(team, [kid])
    assert ss.board_summary(rows)["splits"] == 1


def test_board_ranks_against_public():
    team = _team()
    hyped = _player("p1", "Hyped", grade="B+", draft_ranking=90)
    gem = _player("p2", "Gem", grade="C", draft_ranking=40)
    ss.record_opinion(team, gem, _scout("s1", "Ann A"), "A-",
                      accuracy="A", viewings=10, season=2026)
    ss.record_opinion(team, hyped, _scout("s1", "Ann A"), "C+",
                      accuracy="A", viewings=10, season=2026)
    rows = ss.consensus_board(team, [hyped, gem])
    assert rows[0]["player_name"] == "Gem"
    assert rows[0]["public_rank"] == 2 and rows[0]["board_rank"] == 1
    assert rows[0]["rank_delta"] == 1
    assert rows[1]["lean_rungs"] < -1.0
    summary = ss.board_summary(rows)
    assert summary["leans_up"] == 1 and summary["leans_down"] == 1


def test_no_opinion_is_public_only():
    team = _team()
    kid = _player("p1", grade="B-")
    syn = ss.synthesize(team, kid)
    assert syn["source"] == "public"
    assert syn["synthesis_grade"] == "B-"
    assert syn["confidence"] == "public only"


def test_reliability_grading_and_weight_consumed():
    team = _team()
    scout = _scout("s1", "Ann A")
    # Six optimistic calls on kids who became depth/busts.
    players = {}
    for i in range(6):
        kid = _player(f"p{i}", f"Kid {i}", grade="B", age=18)
        ss.record_opinion(team, kid, scout, "A-", accuracy="B",
                          viewings=5, season=2026)
        # Mature outcome: age 24, 60 GP, 12 pts -> C tier.
        kid.age = 24
        kid.nhl_games_played = kid.career_games = 60
        kid.career_points = 12
        players[kid.id] = kid
    # Not mature yet at season+1 / age 19: nothing graded, no leak.
    young = _player("py", "Young", grade="B", age=19)
    ss.record_opinion(team, young, scout, "A", season=2028)
    players[young.id] = young
    res = ss.grade_outcomes(team, players, season=2029,
                            date_str="2029-10-01")
    assert res["graded"] == 6
    rows = ss.reliability_rows(team)
    assert rows[0]["graded"] == 6
    assert rows[0]["mae"] >= 3.0          # A- filed, C realized
    assert rows[0]["bias"] > 0            # optimistic
    assert rows[0]["exact_pct"] == 0
    # Weight is consumed: below neutral, and the board actually moves
    # less for this scout than for an ungraded scout saying the same.
    assert ss.reliability_weight(team, "s1") < 0.85
    assert ss.reliability_weight(team, "nobody") == 1.0
    kid = _player("pz", "New Kid", grade="C")
    ss.record_opinion(team, kid, scout, "A", accuracy="C",
                      viewings=3, season=2029)
    ss.record_opinion(team, kid, _scout("s9", "New Eye"), "C",
                      accuracy="C", viewings=3, season=2029)
    syn = ss.synthesize(team, kid)
    weights = {o["scout_id"]: o["weight"] for o in syn["opinions"]}
    assert weights["s1"] < weights["s9"]
    # Idempotent: re-grading grades nothing twice.
    res2 = ss.grade_outcomes(team, players, season=2030)
    assert res2["graded"] == 0
    assert ss.reliability_rows(team)[0]["graded"] == 6


def test_snapshot_frozen_against_later_edit():
    team = _team()
    scout = _scout("s1", "Ann A")
    kid = _player("p1", grade="C", age=18)
    ss.record_opinion(team, kid, scout, "A", season=2026)
    ss.record_opinion(team, kid, scout, "F", season=2026)  # edit
    # Live opinion is the edit; graded snapshot is the first filing.
    assert ss.synthesize(team, kid)["synthesis_grade"] == "F"
    kid.age = 25
    kid.nhl_games_played = kid.career_games = 0
    ss.grade_outcomes(team, {"p1": kid}, season=2030)
    rec = ss.reliability_rows(team)[0]
    assert rec["history"][0]["filed"] == "A"
    assert rec["history"][0]["outcome"] == "F"


def test_cross_check_files_second_voice_idempotent():
    scouts = [_scout("s1", "Ann A", jpp=85), _scout("s2", "Bob B", jpp=40),
              _scout("s3", "Cat C", jpp=60)]
    team = _team(scouts)
    kids = [_player(f"p{i}", f"Kid {i}", grade="C+", true="B+",
                    draft_ranking=100 - i) for i in range(6)]
    for kid in kids:
        ss.record_opinion(team, kid, scouts[0], "C+", accuracy="C",
                          viewings=4, season=2026)
    res = ss.cross_check(team, kids, season=2026, limit=4)
    assert res["filed"] == 4
    rows = ss.consensus_board(team, kids)
    assert sum(1 for r in rows if r["n_opinions"] == 2) == 4
    # Second voices are other scouts, never the original filer.
    for r in rows:
        ids = [o["scout_id"] for o in r["opinions"]]
        assert len(ids) == len(set(ids))
    # Same season re-run does not re-roll filed grades.
    before = copy.deepcopy(team.scout_synthesis["opinions"])
    ss.cross_check(team, kids, season=2026, limit=4)
    after = team.scout_synthesis["opinions"]
    for pid, opinions in before.items():
        for old in opinions:
            match = [o for o in after[pid]
                     if o["scout_id"] == old["scout_id"]]
            assert match and match[0]["grade"] == old["grade"]


def test_label_swap_board_invariant():
    """Fog: identical cards + opinions, sealed truth swapped ->
    identical board. This is THE label-swap test."""
    def build(true_a, true_b, ovr_a, ovr_b, shoot_a, shoot_b):
        team = _team()
        a = _player("p1", "Alpha", grade="C+", true=true_a,
                    draft_ranking=80, ovr=ovr_a, shooting=shoot_a)
        b = _player("p2", "Beta", grade="B-", true=true_b,
                    draft_ranking=70, ovr=ovr_b, shooting=shoot_b)
        for p, g in ((a, "B"), (b, "C")):
            ss.record_opinion(team, p, _scout("s1", "Ann A"), g,
                              accuracy="B", viewings=5, season=2026)
            ss.record_opinion(team, p, _scout("s2", "Bob B"), "C+",
                              accuracy="C", viewings=2, season=2026)
        return ss.consensus_board(team, [a, b])

    rows1 = build("A+", "F", 95, 40, 99, 20)
    rows2 = build("F", "A+", 40, 95, 20, 99)   # truth fully swapped
    assert rows1 == rows2
    assert ss.audit_payload(rows1) == []


def test_audit_payload_rejects_sealed_keys():
    assert ss.audit_payload([{"player": "x", "true_overall": 91}])
    assert ss.audit_payload({"a": [{"nested": {"hidden_potential": "A"}}]})
    assert ss.audit_payload([{"synthesis_grade": "B"}]) == []


def test_sealed_reads_isolated_to_production():
    """AST guard: only _produce_cross_check_grade may reference a
    sealed name. Any new consumption leak fails here, not in play."""
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "scout_synthesis.py")
    tree = ast.parse(open(path).read())
    sealed = {"true_potential_grade", "true_overall", "overall_rating",
              "hidden_potential", "potential_cap", "peak_rating"}
    offenders = []
    allowed = {sub for f in ast.walk(tree)
               if isinstance(f, ast.FunctionDef)
               and f.name == "_produce_cross_check_grade"
               for sub in ast.walk(f)}
    assert allowed
    for node in ast.walk(tree):
        # Everything in the file, not only what sits inside a function.
        if node in allowed:
            continue
        name = getattr(node, "attr", None) or getattr(node, "id", None)
        if name in sealed:
            offenders.append((node.lineno, name))
        if isinstance(node, ast.Constant) and \
                isinstance(node.value, str) and node.value in sealed:
            offenders.append((node.lineno, node.value))
    assert offenders == []


def test_sync_from_reports_old_save():
    team = _team()
    kid = _player("p1", grade="C")
    scout = _scout("s1", "Ann A")
    team.scouting_reports = {"p1": NS(
        player=kid, scout=scout, scouted_potential="B-",
        accuracy="B", viewings=7)}
    assert ss.sync_from_reports(team, season=2026) == 1
    syn = ss.synthesize(team, kid)
    assert syn["synthesis_grade"] == "B-"
    assert syn["opinions"][0]["source"] == "report"


def test_outcome_grade_public_tiers():
    star = _player("p1", age=26, gp=300, pts=300)
    regular = _player("p2", age=26, gp=200, pts=90)
    bust = _player("p3", age=26, gp=0, pts=0)
    goalie = _player("p4", age=28, gp=450, pos="G")
    assert ss.outcome_grade(star) == "A"
    assert ss.outcome_grade(regular) == "B-"
    assert ss.outcome_grade(bust) == "F"
    assert ss.outcome_grade(goalie) == "B+"


def test_public_only_board_is_public_board():
    # Cycle1 footage: grade-only sorting manufactured +90 rank
    # deltas for players no scout had filed on.
    team = _team()
    players = [
        _player("p1", "Public One", grade="C", draft_ranking=90),
        _player("p2", "Public Two", grade="A", draft_ranking=80),
        _player("p3", "Public Three", grade="B-", draft_ranking=70),
    ]
    rows = ss.consensus_board(team, players)
    assert [r["player_name"] for r in rows] == [
        "Public One", "Public Two", "Public Three"]
    assert all(r["rank_delta"] == 0 for r in rows)
