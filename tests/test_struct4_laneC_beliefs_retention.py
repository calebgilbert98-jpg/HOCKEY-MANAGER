"""Permanent guards: structural pass 4 lane C (2026-12-28).

Repeat classes guarded:
- DraftPick into belief pricing: trade_market headliner shaping priced
  candidate picks with player_trade_value, so belief_overall
  ERROR-logged per call (1,043 in one Jul-Oct window; degraded badge
  honest count) and priced the pick at a player prior centre.
- AI decision without belief (audit2 known violations): trade_brain
  read the sealed true overall (callable field) + consensus grade for
  every club; game_manager calculate_player_value /
  process_trade_block_offers / generate_trade_package priced true
  overall + consensus grade identically for all rivals.
- RSS retention: the seeded-gauss memo under the pass-3 gauss caps
  still retained 131k entries.

Label-swap / isolation / production-path tests; AST source audits
extend the lane-B zero-true-read guard to these modules/functions.
Own-roster exactness is by design and tested as such.

Run: python -m unittest tests.test_struct4_laneC_beliefs_retention
"""
import ast
import os
import sys
import unittest
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

LADDER = ["F", "D", "D+", "C-", "C", "C+", "B-", "B", "B+", "A-", "A", "A+"]


def _scout(name, q=80, role="HEAD_SCOUT"):
    return NS(role=NS(name=role, value=role.title()),
              judging_player_ability=q, judging_player_potential=q,
              first_name="S", last_name=name, id=f"sc-{name}-{role}")


def _team(name, q=80, user=False):
    return NS(team_name=name, is_user_team=user,
              staff=[_scout(name, q)] + [
                  _scout(f"{name}p{i}", q, "PROFESSIONAL_SCOUT")
                  for i in range(3)],
              roster=[], ahl_roster=[], prospects=[],
              scouting_reports={})


def _player(pid="x1", age=20, ovr=75, grade="C", true="C", belief=None,
            pos="C", salary=1_000_000):
    from game_classes import PlayerPosition
    posmap = {"C": PlayerPosition.CENTER, "LW": PlayerPosition.LEFT_WING,
              "G": PlayerPosition.GOALIE}
    p = NS(id=pid, full_name=f"Player {pid}", age=age,
           primary_position=posmap[pos], potential_grade=grade,
           true_potential_grade=true,
           scout_belief_grades=dict(belief or {}), team_name="Other",
           contract=NS(salary=salary, years_remaining=3),
           stats=NS(goals=0, points=0))
    p.overall_rating = lambda o=ovr: o
    return p


def _src(rel):
    with open(os.path.join(ROOT, rel)) as fh:
        return fh.read()


def _attr_reads(node):
    return {n.attr for n in ast.walk(node)
            if isinstance(n, ast.Attribute)
            and isinstance(n.ctx, ast.Load)}


def _func(rel, name):
    tree = ast.parse(_src(rel))
    for n in ast.walk(tree):
        if isinstance(n, ast.FunctionDef) and n.name == name:
            return n
    raise AssertionError(f"{name} not found in {rel}")


SEALED = {"overall_rating", "potential_grade", "true_potential_grade"}


class TestAstZeroTrueReads(unittest.TestCase):
    def test_trade_brain_whole_module(self):
        src = _src("trade_brain.py")
        self.assertFalse(SEALED & _attr_reads(ast.parse(src)))
        # String-key reads are reads too (the old _get(..., field) leak).
        self.assertNotIn('"overall_rating"', src)
        self.assertNotIn('"true_potential_grade"', src)
        self.assertIn("belief_overall", src)
        self.assertIn("perceived_potential_grade", src)

    def test_game_manager_decision_functions(self):
        for fn in ("calculate_player_value", "process_trade_block_offers",
                   "generate_trade_package", "process_waivers"):
            reads = _attr_reads(_func("game_manager.py", fn))
            self.assertFalse(SEALED & reads, f"{fn}: {SEALED & reads}")
        # Deadline-deal sorts price through the deciding club's eye.
        node = _func("game_manager.py", "_try_ai_ai_deadline_deal")
        seg = ast.get_source_segment(_src("game_manager.py"), node)
        self.assertIn("perceiver_team=seller", seg)
        # The buyer's offer is built by the market, through the buyer's eye.
        self.assertIn("tm.build_bid(", seg)
        bid = ast.get_source_segment(
            _src("trade_market.py"), _func("trade_market.py", "build_bid"))
        self.assertIn("perceiver_team=bidder", bid)
        self.assertNotIn("player_trade_value(p)", seg)

    def test_headliner_shaping_never_player_prices_picks(self):
        node = _func("trade_market.py", "_shape_headliner_bid")
        calls = {n.func.attr for n in ast.walk(node)
                 if isinstance(n, ast.Call)
                 and isinstance(n.func, ast.Attribute)}
        self.assertNotIn("player_trade_value", calls)
        self.assertIn("asset_value", calls)


class TestTradeBrainBeliefPricing(unittest.TestCase):
    def setUp(self):
        import trade_brain as tb
        self.tb = tb
        self.alpha, self.beta = _team("Alpha"), _team("Beta")

    def test_label_swap_belief_grade_monotonic(self):
        vals = []
        for g in LADDER:  # consensus + sealed fixed
            p = _player(belief={"Alpha": g})
            vals.append(self.tb.classify_asset(
                p, team=self.alpha)["base_value"])
        self.assertEqual(vals, sorted(vals))
        self.assertGreater(vals[-1], vals[0])

    def test_consensus_and_sealed_invariance_belief_fixed(self):
        vals = set()
        for grade in ("F", "A+"):
            for true in ("F", "A+"):
                p = _player(grade=grade, true=true,
                            belief={"Alpha": "B"})
                vals.add(self.tb.classify_asset(
                    p, team=self.alpha)["base_value"])
        self.assertEqual(len(vals), 1)

    def test_rival_isolation(self):
        # Alpha's private belief cannot move Beta's price; Beta's can.
        p = _player(belief={"Alpha": "A+", "Beta": "C"})
        beta_before = self.tb.classify_asset(p, team=self.beta)["base_value"]
        p.scout_belief_grades["Alpha"] = "F"
        self.assertEqual(
            beta_before,
            self.tb.classify_asset(p, team=self.beta)["base_value"])
        p.scout_belief_grades["Beta"] = "A+"
        self.assertGreater(
            self.tb.classify_asset(p, team=self.beta)["base_value"],
            beta_before)

    def test_own_player_exact_rival_belief_shrunk(self):
        star = _player(age=27, ovr=92, belief={"Alpha": "C"})
        self.alpha.roster = [star]  # own: exact by design
        own = self.tb.normalize_asset(star, perceiver_team=self.alpha)
        rival = self.tb.normalize_asset(star, perceiver_team=self.beta)
        self.assertEqual(own["overall"], 92)
        # Rival read is shrunk toward the prior + scout noise: near
        # but never the exact sealed value by construction.
        self.assertNotEqual(rival["overall"], 92)
        self.assertLess(abs(rival["overall"] - 92), 12)

    def test_normalized_asset_reresolves_per_perceiver(self):
        p = _player(belief={"Alpha": "A+", "Beta": "F"})
        book = self.tb.normalize_asset(p)  # league book first
        alpha = self.tb.normalize_asset(book, perceiver_team=self.alpha)
        beta = self.tb.normalize_asset(book, perceiver_team=self.beta)
        self.assertEqual(alpha["potential_grade"], "A+")
        self.assertEqual(beta["potential_grade"], "F")
        self.assertGreater(alpha["value"], beta["value"])

    def test_dict_assets_keep_caller_perceived_inputs(self):
        d = {"kind": "player", "name": "Dict Kid", "overall": 82,
             "age": 20, "salary": 925_000, "years": 2, "position": "C",
             "potential_grade": "B"}
        a = self.tb.normalize_asset(d, perceiver_team=self.alpha)
        self.assertEqual((a["overall"], a["potential_grade"]), (82, "B"))

    def test_potential_bonus_all_rungs_monotonic(self):
        vals = [self.tb._POTENTIAL_BONUS[g] for g in LADDER]
        self.assertEqual(vals, sorted(vals))
        self.assertEqual(len(set(vals)), len(LADDER))

    def test_pick_classifies_without_belief_error(self):
        from game_classes import DraftPick
        pick = DraftPick(year=2027, round=1, original_team="Alpha",
                         current_team="Alpha")
        with self.assertNoLogs(level="ERROR"):
            out = self.tb.classify_asset(pick, team=self.alpha)
        self.assertEqual(out["kind"], "pick")
        self.assertGreater(out["base_value"], 0)


class TestGameManagerBeliefPricing(unittest.TestCase):
    def setUp(self):
        from game_manager import GameManager
        self.gm = GameManager.__new__(GameManager)
        self.gm.get_live_cap = lambda: 104_000_000
        self.alpha, self.beta = _team("Alpha"), _team("Beta")

    def _value(self, p, team):
        return self.gm.calculate_player_value(p, perceiver_team=team)

    def test_label_swap_monotonic_and_sealed_invariant(self):
        vals = [self._value(_player(belief={"Alpha": g}), self.alpha)
                for g in LADDER]
        self.assertEqual(vals, sorted(vals))
        self.assertGreater(vals[-1], vals[0])
        vals = {self._value(_player(grade=g, true=t,
                                     belief={"Alpha": "B"}), self.alpha)
                for g in ("F", "A+") for t in ("F", "A+")}
        self.assertEqual(len(vals), 1)

    def test_rival_isolation(self):
        p = _player(belief={"Alpha": "A+", "Beta": "C"})
        before = self._value(p, self.beta)
        p.scout_belief_grades["Alpha"] = "F"
        self.assertEqual(before, self._value(p, self.beta))
        p.scout_belief_grades["Beta"] = "A+"
        self.assertGreater(self._value(p, self.beta), before)

    def test_trade_block_files_beliefs_and_offers_per_club(self):
        from game_classes import PlayerPosition
        listed = _player("listed", age=22, ovr=84, true="B")
        user = _team("User", user=True)
        for t in (user, self.alpha, self.beta):
            t.roster = [_player(f"{t.team_name}{i}", age=27, ovr=70,
                                pos="LW") for i in range(10)]
        self.gm.trade_block = [listed]
        self.gm.user_team = user
        self.gm.league = NS(
            teams=[user, self.alpha, self.beta],
            standings={n: {"Points": 50}
                       for n in ("User", "Alpha", "Beta")},
            season_year=2027)
        offers = []
        self.gm.present_trade_offers = offers.extend
        with self.assertNoLogs(level="ERROR"):
            self.gm.process_trade_block_offers()
        # Production: each AI club filed its own belief; user never.
        self.assertIn("Alpha", listed.scout_belief_grades)
        self.assertIn("Beta", listed.scout_belief_grades)
        self.assertNotIn("User", listed.scout_belief_grades)
        self.assertTrue(offers)

    def test_generate_package_top3_protected_by_belief(self):
        roster = [_player(f"r{i}", age=27, ovr=90 - 3 * i)
                  for i in range(6)]
        self.alpha.roster = roster
        wanted = _player("wanted", age=27, ovr=60)  # not a superstar
        target = self._value(roster[3], self.alpha)
        pkg = self.gm.generate_trade_package(self.alpha, wanted, target)
        self.assertEqual(pkg, [roster[3]])


class TestHeadlinerPickPricing(unittest.TestCase):
    def test_shape_bid_with_pick_candidate_no_belief_error(self):
        import trade_market as tm
        from game_classes import DraftPick
        seller, bidder = _team("Seller"), _team("Bidder")
        star = _player("star", age=24, ovr=92, salary=9_000_000)
        seller.roster = [star]
        young = _player("young", age=22, ovr=76)
        bidder.roster = [young]
        pick = DraftPick(year=2027, round=1, original_team="Bidder",
                         current_team="Bidder")
        cands = [("pick", pick), ("prospect", young)]
        with self.assertNoLogs(level="ERROR"):
            chosen = tm._shape_headliner_bid(
                None, None, bidder, star, seller, [], cands, 2000)
        self.assertIn(pick, chosen)
        self.assertIn(young, chosen)


class TestRetentionCaps(unittest.TestCase):
    def test_seeded_gauss_cap_and_bit_identical_recompute(self):
        import scouting_profiles as sp
        self.assertLessEqual(sp._seeded_gauss.cache_info().maxsize, 32768)
        self.assertLessEqual(sp._GAUSS_CACHE_MAX, 65536)
        v1 = sp._seeded_gauss("pass4-laneC-probe")
        sp._seeded_gauss.cache_clear()
        self.assertEqual(v1, sp._seeded_gauss("pass4-laneC-probe"))


if __name__ == "__main__":
    unittest.main()
