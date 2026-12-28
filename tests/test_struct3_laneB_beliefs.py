"""Permanent guards: structural pass 3 lane B (2026-12-28).

Draft boards production path (ID-vs-object silent consensus fallback,
empty native boards), AI belief production (AI clubs filed zero
beliefs; per-perceiver pricing was consensus+noise), and trade_market
belief pricing (headliner/marquee/bidder gates on consensus/sealed
truth).  Chris guards encoded: no AI decision without belief, no
silent fallback.  Label-swap / isolation / production-path effect
tests; neighbour guardrails (fog, grade monotonic, draft regression,
planner) live in their own suites and are rerun at integration.

Run: python -m unittest tests.test_struct3_laneB_beliefs
"""
import ast
import os
import random
import sys
import unittest
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

LADDER = ["F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+", "A-", "A", "A+"]


def prospect(i, ranking=80.0, grade="C", true="C", age=18, ovr=50):
    p = NS(id=f"p{i}", full_name=f"P{i}", age=age,
           draft_ranking=ranking, potential_grade=grade,
           true_potential_grade=true,
           primary_position=NS(value="C"), scout_belief_grades={},
           team_name="Free Agent", draft_hype=0, generational=False,
           reputation=0, transfer_requested=False)
    p.overall_rating = lambda o=ovr: o
    return p


def scout(name, q, role="HEAD_SCOUT"):
    return NS(role=NS(name=role, value=role.title()),
              judging_player_ability=q, judging_player_potential=q,
              first_name="S", last_name=name, id=f"sc-{name}-{role}")


def team(name, q=70, user=False, n_amateur=3, n_pro=3):
    staff = [scout(name, q)]
    staff += [scout(f"{name}a{i}", q, "AMATEUR_SCOUT")
              for i in range(n_amateur)]
    staff += [scout(f"{name}p{i}", q, "PROFESSIONAL_SCOUT")
              for i in range(n_pro)]
    return NS(team_name=name, staff=staff, roster=[], ahl_roster=[],
              prospects=[], scouting_reports={},
              league_name="National Hockey League", is_user_team=user)


def class_pool(n=224):
    return [prospect(i, 95 - 30 * i / max(1, n - 1)) for i in range(n)]


# ----------------------------------------------------------------------
# Draft boards: shape contract (ID board must not silently = consensus)
# ----------------------------------------------------------------------
class TestBoardShapeContract(unittest.TestCase):
    def setUp(self):
        self.pool = [prospect(i, 100 - i) for i in range(30)]
        self.team = team("Alpha")
        self.board_objs = [self.pool[20]] + \
            [p for p in self.pool if p is not self.pool[20]]

    def test_id_board_picks_identically_to_object_board(self):
        import draft_night as dn
        for fn in ("ai_select_prospect", "head_scout_pick"):
            picks = {}
            for label, board in (
                    ("object", self.board_objs),
                    ("id", [p.id for p in self.board_objs]),
                    ("dict", [{"id": p.id} for p in self.board_objs]),
                    ("none", None)):
                if fn == "ai_select_prospect":
                    sel = dn.ai_select_prospect(
                        self.team, self.pool, board, [], 2, None,
                        random.Random(7), overall=20)[0]
                else:
                    sel = dn.head_scout_pick(
                        self.team, self.pool, board, [], 2, None,
                        random.Random(7), overall=20)[0]
                picks[label] = sel.id
            self.assertEqual(picks["id"], picks["object"], fn)
            self.assertEqual(picks["dict"], picks["object"], fn)
            # The board actually changed the outcome vs consensus --
            # production-path effect, not just shape acceptance.
            self.assertNotEqual(picks["object"], picks["none"], fn)

    def test_board_candidates_pool_is_board_top12(self):
        import draft_night as dn
        cands = dn.board_candidates(
            self.pool, [p.id for p in self.board_objs])
        self.assertEqual([p.id for p in cands],
                         [p.id for p in self.board_objs[:12]])

    def test_zero_match_board_logs_and_falls_back(self):
        import draft_night as dn
        with self.assertLogs("draft_night", level="WARNING"):
            cands = dn.board_candidates(self.pool, ["nope-1", "nope-2"])
        self.assertEqual([p.id for p in cands],
                         [p.id for p in self.pool[:12]])
        with self.assertLogs("draft_night", level="WARNING"):
            dn.board_candidates(self.pool, [object(), object()])

    def test_int_str_id_mix_resolves(self):
        import draft_night as dn
        pool = [prospect(i, 100 - i) for i in range(15)]
        for i, p in enumerate(pool):
            p.id = i  # int ids on prospects
        cands = dn.board_candidates(pool, [str(i) for i in
                                           (14, 0, 1, 2)])
        self.assertEqual(cands[0].id, 14)

    def test_session_begin_preserves_id_boards(self):
        import draft_night as dn
        order = [[1, self.team, NS(id="pick1", round=1)]]
        for reports in ({"Alpha": {"board": [p.id for p in
                                             self.board_objs]}},
                        {"Alpha": {"board": self.board_objs}},
                        {"Alpha": [p.id for p in self.board_objs]}):
            sess = dn.EntryDraftSession.begin(
                NS(teams=[self.team], draft_prospects=self.pool),
                2027, order, reports, random.Random(1))
            self.assertEqual(sess.boards["Alpha"],
                             [p.id for p in self.board_objs])


class TestParkProductionPath(unittest.TestCase):
    def test_park_materializes_boards_and_ai_beliefs(self):
        import draft_night as dn
        pool = class_pool(60)
        alpha, user = team("Alpha", 90), team("User", 90, user=True)
        league = NS(teams=[alpha, user], draft_prospects=pool,
                    season_year=2027, draft_prospects_year=2027)
        league.initialize_all_draft_picks = lambda: None
        league.get_draft_order = lambda y: [
            (1, alpha, NS(id="pk1", round=1)),
            (2, user, NS(id="pk2", round=1))]
        self.assertTrue(dn.park_draft_for_user(league, 2027))
        sess = league.entry_draft_session
        # Boards exist for every club (was {} in the native flow).
        self.assertEqual(set(sess.boards), {"Alpha", "User"})
        self.assertTrue(all(len(b) == 60 for b in sess.boards.values()))
        # AI club filed beliefs; the user club was never filed for.
        self.assertTrue(any("Alpha" in p.scout_belief_grades
                            for p in pool))
        self.assertFalse(any("User" in p.scout_belief_grades
                             for p in pool))
        # Session ID board drives the native pick path (do_sim_pick
        # passes session.boards[owner] straight to ai_select_prospect).
        avail = sorted(pool, key=lambda p: -p.draft_ranking)
        sel_id = dn.ai_select_prospect(
            alpha, avail, sess.boards["Alpha"], [], 1, None,
            random.Random(5), overall=1)[0]
        mat = sess.materialize_boards(league)["Alpha"]
        sel_obj = dn.ai_select_prospect(
            alpha, avail, mat, [], 1, None,
            random.Random(5), overall=1)[0]
        self.assertEqual(sel_id.id, sel_obj.id)


# ----------------------------------------------------------------------
# AI belief production
# ----------------------------------------------------------------------
class TestAiBeliefProduction(unittest.TestCase):
    def test_bounded_coverage_shared_top_and_rotation(self):
        from scouting_profiles import (ai_belief_budget,
                                       ai_belief_coverage,
                                       ensure_ai_beliefs)
        pool = class_pool()
        alpha, beta = team("Alpha"), team("Beta")
        stats = ensure_ai_beliefs([alpha, beta], pool, kind="amateur",
                                  season=2027)
        self.assertGreater(stats["_total"], 0)
        cov = ai_belief_coverage([alpha, beta], pool)
        for name in ("Alpha", "Beta"):
            filed, total = cov[name]
            self.assertEqual(total, 224)
            self.assertEqual(filed, ai_belief_budget(
                alpha if name == "Alpha" else beta, "amateur"))
            self.assertLess(filed, total)  # bounded, not whole class
        top48 = {f"p{i}" for i in range(48)}
        for name in ("Alpha", "Beta"):
            covered = {p.id for p in pool
                       if name in p.scout_belief_grades}
            self.assertTrue(top48 <= covered)  # elite awareness
        a = {p.id for p in pool if "Alpha" in p.scout_belief_grades}
        b = {p.id for p in pool if "Beta" in p.scout_belief_grades}
        self.assertGreater(len(a ^ b), 20)  # rotations differ

    def test_elite_staff_reads_closer_than_poor(self):
        from scouting_profiles import ensure_ai_beliefs
        maes = {}
        for q, name in ((95, "Elite"), (35, "Poor")):
            pool = [prospect(i, 90 - i * 0.1, grade="C",
                             true=LADDER[2 + (i % 8)])
                    for i in range(200)]
            ensure_ai_beliefs([team(name, q)], pool, kind="amateur",
                              season=2027)
            errs = [abs(LADDER.index(p.scout_belief_grades[name])
                        - LADDER.index(p.true_potential_grade))
                    for p in pool if name in p.scout_belief_grades]
            maes[name] = sum(errs) / len(errs)
        self.assertLess(maes["Elite"], maes["Poor"])
        self.assertLess(maes["Elite"], 1.0)

    def test_idempotent_same_season_refresh_next(self):
        from scouting_profiles import ensure_ai_beliefs
        pool = class_pool(80)
        alpha = team("Alpha")
        first = ensure_ai_beliefs([alpha], pool, kind="amateur",
                                  season=2027)
        snapshot = {p.id: dict(p.scout_belief_grades) for p in pool}
        second = ensure_ai_beliefs([alpha], pool, kind="amateur",
                                   season=2027)
        self.assertGreater(first["_total"], 0)
        self.assertEqual(second["_total"], 0)  # no re-roll
        self.assertEqual(snapshot,
                         {p.id: dict(p.scout_belief_grades)
                          for p in pool})
        third = ensure_ai_beliefs([alpha], pool, kind="amateur",
                                  season=2028)
        self.assertGreater(third["_total"], 0)  # season refresh

    def test_user_own_and_preexisting_never_overwritten(self):
        from scouting_profiles import ensure_ai_beliefs, file_ai_belief
        pool = class_pool(60)
        user = team("User", user=True)
        alpha = team("Alpha")
        alpha.prospects = [pool[0]]  # own org: exact by design
        pool[1].scout_belief_grades = {"Alpha": "A+"}  # other writer
        ensure_ai_beliefs([user, alpha], pool, kind="amateur",
                          season=2027)
        self.assertFalse(any("User" in p.scout_belief_grades
                             for p in pool))
        self.assertNotIn("Alpha", pool[0].scout_belief_grades)
        self.assertEqual(pool[1].scout_belief_grades["Alpha"], "A+")
        self.assertFalse(file_ai_belief(pool[2], user, season=2027))
        mp = team("MpClub")
        mp.is_human_managed = True  # MP-claimed club: also never filed
        ensure_ai_beliefs([mp], pool, kind="amateur", season=2027)
        self.assertFalse(any("MpClub" in p.scout_belief_grades
                             for p in pool))
        # Consensus grade itself is never mutated by production.
        self.assertTrue(all(p.potential_grade == "C" for p in pool))

    def test_rival_isolation_of_filed_beliefs(self):
        from scouting_profiles import (ensure_ai_beliefs,
                                       perceived_potential_grade)
        pool = class_pool(60)
        alpha, beta = team("Alpha", 95), team("Beta", 35)
        ensure_ai_beliefs([alpha], pool, kind="amateur", season=2027)
        beta_before = [perceived_potential_grade(p, team=beta)
                       for p in pool]
        ensure_ai_beliefs([beta], pool, kind="amateur", season=2027)
        # Beta's reads come from Beta's filings/consensus only; wiping
        # Alpha's beliefs cannot move them.
        beta_after = [perceived_potential_grade(p, team=beta)
                      for p in pool]
        for p in pool:
            p.scout_belief_grades.pop("Alpha", None)
        self.assertEqual(beta_after,
                         [perceived_potential_grade(p, team=beta)
                          for p in pool])
        self.assertNotEqual(beta_before, beta_after)  # Beta filed

    def test_draft_board_lifts_scouted_gem_elite_over_poor(self):
        # Production path: build_team_boards files beliefs, then the
        # belief-gap lift moves the gem.  Aggregate over board seeds
        # (board noise is real); consensus rank of the gem is 41.
        import team_draft_boards as tdb
        ranks = {"Elite": [], "Poor": []}
        for seed in range(1, 11):
            pool = class_pool()
            gem = pool[40]
            gem.true_potential_grade = "B-"  # 2 ladder steps up
            league = NS(teams=[team("Elite", 95), team("Poor", 35)],
                        draft_prospects=pool, season_year=2027,
                        draft_prospects_year=2027)
            random.seed(seed)
            boards = tdb.build_team_boards(league)
            self.assertIn("Elite", gem.scout_belief_grades)
            for name in ranks:
                ranks[name].append(
                    [p.id for p in boards[name]].index(gem.id) + 1)
        elite_mean = sum(ranks["Elite"]) / len(ranks["Elite"])
        poor_mean = sum(ranks["Poor"]) / len(ranks["Poor"])
        self.assertLess(elite_mean, 41)        # lifted off consensus
        self.assertLess(elite_mean, poor_mean)  # staff quality pays


# ----------------------------------------------------------------------
# trade_market belief pricing
# ----------------------------------------------------------------------
def _headliner_fixture(seller_belief="A", blue_true="A",
                       blue_consensus="C", bidder_belief=None):
    seller, bidder = team("Seller"), team("Bidder")
    star = prospect(500, grade="A", true="A", age=24, ovr=92)
    star.contract = NS(years_remaining=4, salary=9_000_000)
    seller.roster = [star]  # seller's own: exact by design
    blue = prospect(501, grade=blue_consensus, true=blue_true, age=20)
    if seller_belief:
        blue.scout_belief_grades = {"Seller": seller_belief}
    if bidder_belief:
        blue.scout_belief_grades["Bidder"] = bidder_belief
    young = prospect(502, age=25)
    third = prospect(503, age=24)
    for p in (blue, young, third):
        p.contract = NS(years_remaining=3, salary=1_000_000)
    return seller, bidder, star, [blue, young, third]


class TestTradeMarketBeliefPricing(unittest.TestCase):
    def test_headliner_gate_label_swap_seller_belief(self):
        import trade_market as tm
        outcomes = []
        for g in LADDER:  # F -> A+, consensus fixed C
            seller, bidder, star, assets = _headliner_fixture(
                seller_belief=g)
            ok, _why = tm._headliner_package_ok(
                None, None, star, seller, bidder, assets)
            outcomes.append(ok)
        # Monotonic: once the seller's belief makes the piece a
        # blue-chip, every higher belief keeps the package valid.
        self.assertEqual(outcomes, sorted(outcomes))
        self.assertFalse(outcomes[0])
        self.assertTrue(outcomes[-1])

    def test_headliner_gate_sealed_and_rival_invariance(self):
        import trade_market as tm
        results = set()
        for blue_true in ("A+", "F"):
            for bidder_belief in ("A+", "F", None):
                seller, bidder, star, assets = _headliner_fixture(
                    seller_belief="A", blue_true=blue_true,
                    bidder_belief=bidder_belief)
                results.add(tm._headliner_package_ok(
                    None, None, star, seller, bidder, assets)[0])
        self.assertEqual(results, {True})

    def test_headliner_gate_files_seller_belief_in_production(self):
        # No pre-filed belief: the gate's own pro-scouting production
        # files the seller's read on the return assets before pricing.
        import trade_market as tm
        seller, bidder, star, assets = _headliner_fixture(
            seller_belief=None)
        seller.staff = [scout("Seller", 95)] + \
            [scout(f"Sellerp{i}", 95, "PROFESSIONAL_SCOUT")
             for i in range(3)]
        ok, _why = tm._headliner_package_ok(
            None, NS(season_year=2027), star, seller, bidder, assets)
        self.assertIn("Seller", assets[0].scout_belief_grades)
        self.assertTrue(ok)  # elite staff reads the C-consensus gem

    def test_marquee_seller_eye_and_label(self):
        import trade_market as tm
        seller = team("Seller")
        star = prospect(500, grade="A", true="A", age=24, ovr=92)
        seller.roster = [star]
        self.assertTrue(tm.is_marquee({}, star, seller))
        depth = prospect(501, grade="C", true="C", age=27, ovr=70)
        seller.roster.append(depth)
        self.assertFalse(tm.is_marquee({}, depth, seller))

    def test_no_sealed_or_consensus_reads_in_market_modules(self):
        # Source audit: the audit2 known-violation class stays dead.
        for rel in ("trade_market.py", "draft_day_trades.py"):
            with open(os.path.join(ROOT, rel)) as fh:
                tree = ast.parse(fh.read())
            reads = {n.attr for n in ast.walk(tree)
                     if isinstance(n, ast.Attribute)
                     and isinstance(n.ctx, ast.Load)}
            self.assertNotIn("overall_rating", reads, rel)
            self.assertNotIn("potential_grade", reads, rel)
            self.assertNotIn("true_potential_grade", reads, rel)
            with open(os.path.join(ROOT, rel)) as fh:
                src = fh.read()
            self.assertTrue(
                "perceived_potential_grade" in src
                or "_belief_grade" in src, rel)


class TestDraftDayBeliefPricing(unittest.TestCase):
    def test_franchise_multiplier_label_swap(self):
        import draft_day_trades as ddt
        alpha = team("Alpha")
        vals = []
        for g in LADDER:  # F -> A+, consensus + sealed fixed
            p = prospect(1, grade="C", true="C")
            p.scout_belief_grades = {"Alpha": g}
            vals.append(ddt.franchise_pick_multiplier(
                p, "rebuild", team=alpha))
        self.assertEqual(vals, sorted(vals))  # monotonic, 0 flips
        self.assertGreater(vals[-1], vals[0])
        # Sealed/consensus flips with belief fixed change nothing.
        p1 = prospect(1, grade="A+", true="A+")
        p2 = prospect(1, grade="F", true="F")
        for p in (p1, p2):
            p.scout_belief_grades = {"Alpha": "B"}
        self.assertEqual(
            ddt.franchise_pick_multiplier(p1, "rebuild", team=alpha),
            ddt.franchise_pick_multiplier(p2, "rebuild", team=alpha))

    def test_grade_score_monotonic_unknown_is_floor(self):
        import draft_day_trades as ddt
        vals = [ddt.grade_score(g) for g in LADDER]
        self.assertEqual(vals, sorted(vals))
        self.assertEqual(len(set(vals)), len(LADDER))
        self.assertEqual(ddt.grade_score(""), 0.0)
        self.assertEqual(ddt.grade_score("E"), 0.0)
        self.assertEqual(ddt.grade_score(None), 0.0)


if __name__ == "__main__":
    unittest.main()
