"""Permanent guards for fresh-audit-2 ranked fixes (lane E, 2026-12-27).

Caleb's rule: no fix claimed without a permanent regression guard in
tests/ (CI), not qa_ only.  Chris's Muse guards encoded here:

1. No metric without consumer -- canonical-metric consumer registry
   census; unconsumed metrics are named exactly, a new one fails.
2. No AI decision without belief -- decision-module registry census;
   known violations named exactly, stale entries fail.
3. No silent fallback -- degraded counter has a UI consumer +
   injected-fault visibility, except/pass + safe_call budget ratchet.

Plus the lane-E fixes: ledger-consumed season PP/entry, belief-priced
value curves, CSV sealed-grade, grade monotonic consumers registry,
profile mirror, save fail-closed.

Run: python -m unittest tests.test_fresh_audit2_guards
(or pytest, which collects unittest TestCases.)
"""
import ast
import os
import re
import sys
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _src(rel):
    with open(os.path.join(ROOT, rel), errors="ignore") as fh:
        return fh.read()


def _attr_reads(rel):
    """Attribute names READ in code (docstrings/comments excluded;
    stores excluded -- e.g. CSV import creating a player sets the
    sealed field from user-supplied data, which is not a leak)."""
    tree = ast.parse(_src(rel))
    return {n.attr for n in ast.walk(tree)
            if isinstance(n, ast.Attribute)
            and isinstance(n.ctx, ast.Load)}


def _prod_py_files():
    out = []
    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs
                   if not d.startswith(("qa_", "archive", "tests",
                                        "__pycache__", ".git"))
                   and d not in ("saves", "logs", "assets", "icons")]
        for f in files:
            if f.endswith(".py") and not f.startswith("qa_"):
                out.append(os.path.relpath(os.path.join(root, f), ROOT))
    return sorted(out)


# ----------------------------------------------------------------------
# Chris guard 1: no metric without consumer (registry census)
# ----------------------------------------------------------------------
# metric -> [(consumer file, token that must appear there)]
METRIC_CONSUMERS = {
    "pp_pct": [("native_ui/main_window.py",
                "season_special_teams_aggregate"),
               ("native_ui/screens/standings.py",
                "season_special_teams_aggregate"),
               ("native_ui/screens/team_analytics.py",
                "season_special_teams_aggregate")],
    "controlled_entry_share": [
        # analytics_hub.py quarantined Item 10; native screen remains.
        ("native_ui/screens/analytics.py", "entry_breakdown")],
}
# Canonical conformance metrics with NO season/analytics consumer yet.
# Named honestly (audit2: canonical_metrics zero production
# consumers).  Adding a metric without a consumer, or consuming one
# of these without updating the registry, fails this census.
KNOWN_UNCONSUMED_METRICS = {
    "goals_per_team_game", "assists_per_goal",
    "shots_on_goal_per_team_game", "shot_attempts_per_team_game",
    "faceoffs_per_game", "offsides_per_game", "entries_per_team_game",
    "oz_dwell_share", "nz_dwell_share", "dz_dwell_share",
}


class TestMetricConsumerRegistry(unittest.TestCase):
    def test_every_canonical_metric_has_consumer_or_is_named(self):
        import definitions_ledger as dl
        registered = set(METRIC_CONSUMERS)
        self.assertEqual(
            set(dl.METRICS) - registered, KNOWN_UNCONSUMED_METRICS,
            "canonical metric without consumer and not named in "
            "KNOWN_UNCONSUMED_METRICS (or stale registry entry)")
        for metric, consumers in METRIC_CONSUMERS.items():
            self.assertIn(metric, dl.METRICS)
            for rel, token in consumers:
                self.assertIn(token, _src(rel),
                              f"{metric} consumer {rel} lost {token}")

    def test_season_pp_never_mixes_drawn_with_sequences(self):
        import definitions_ledger as dl
        seq = {"power_play_goals": 2, "power_play_opportunities": 4,
               "penalty_kill_opportunities": 4,
               "penalty_kill_goals_against": 1}
        drawn = {"power_play_goals": 9, "power_play_opportunities": 9,
                 "pp_opportunities_drawn_raw": 9,
                 "canonical_provenance": "allocated",
                 "penalty_kill_opportunities": 9,
                 "penalty_kill_goals_against": 9}
        agg = dl.season_special_teams_aggregate([seq, drawn])
        self.assertEqual(agg["pp_pct"], 50.0)  # sequences only
        self.assertTrue(agg["mixed"])
        self.assertEqual(agg["drawn_raw"]["pp_pct_drawn_raw"], 100.0)
        only_drawn = dl.season_special_teams_aggregate([drawn])
        self.assertEqual(only_drawn["provenance"], "drawn_raw")
        self.assertIn("drawn", only_drawn["pp_label"])
        empty = dl.season_special_teams_aggregate([])
        self.assertIsNone(empty["pp_pct"])  # undefined, not 0.0

    def test_entry_breakdown_is_canonical_not_substring(self):
        import definitions_ledger as dl
        eb = dl.entry_breakdown([
            {"type": "CONTROLLED_PASS"}, {"type": "CONTROLLED_CARRY"},
            {"type": "DUMP_IN"}, {"type": "CARRY_CLEAR"}])
        self.assertEqual((eb["controlled"], eb["dump"],
                          eb["unknown_raw"]), (2, 1, 1))
        self.assertAlmostEqual(eb["controlled_pct"], 66.7)
        self.assertIsNone(dl.entry_breakdown(
            [{"type": "???"}])["controlled_pct"])
        for rel in ("native_ui/screens/analytics.py",):
            self.assertNotIn('"CONTROLLED" in str', _src(rel),
                             f"{rel} re-derived entry definition")

    def test_canonical_name_ban_raw_only(self):
        import definitions_ledger as dl
        # Raw-only names must never be canonical metric names, and
        # season consumers must not sum drawn into power_play_*.
        self.assertFalse(dl.RAW_ONLY_NAMES & set(dl.METRICS))
        for rel in ("native_ui/main_window.py",
                    "native_ui/screens/standings.py",
                    "native_ui/screens/team_analytics.py"):
            self.assertIn("season_special_teams_aggregate", _src(rel))


# ----------------------------------------------------------------------
# Chris guard 2: no AI decision without belief (registry census)
# ----------------------------------------------------------------------
BELIEF_TOKENS = ("perceived_potential_grade", "belief_overall",
                 "perceived_overall", "displayed_attribute",
                 "belief_overall_fail_closed")
# Decision modules that must price/decide on perceiver belief.
AI_DECISION_MODULES = (
    "trade_engine.py", "ai_extension_planning.py",
    "ai_squad_planner.py", "team_draft_boards.py", "rfa_system.py",
    "salary_cap_system.py", "waiver_logic.py", "ai_team_management.py",
    "market_value.py", "draft_night.py", "player_decision.py",
    # Structural pass 3 lane B: belief-priced + AI belief production
    # (tests/test_struct3_laneB_beliefs.py).
    "trade_market.py", "draft_day_trades.py",
    # Structural pass 4 lane C: trade_brain + game_manager decision
    # functions belief-priced (tests/test_struct4_laneC_beliefs_
    # retention.py AST-guards the named functions; remaining
    # game_manager overall reads are own-roster/sim/contract-gen).
    "trade_brain.py", "game_manager.py",
)
# Named violations: decision paths still reading consensus/true or
# with no belief token.  Fixing one without removing its entry (or a
# new one appearing) fails the census -- violations stay honest.
KNOWN_BELIEF_VIOLATIONS = {}  # pass 4 lane C: last two migrated

# Functions that read the true overall today: own-roster, sim and cap
# work, and small helpers. A new name here needs a reason in its review;
# a name that no longer reads it must go.
KNOWN_TRUTH_READERS = {
    "trade_engine.py": {
        "_team_needs_uncached", "asset_label", "clause_annual_value",
        "clause_demand_score"},
    "ai_extension_planning.py": {
        "_gut_grade_index"},
    "rfa_system.py": {
        "_ai_cap_compliance_sweep", "_ai_rfa_deal",
        "_club_elected_arbitration", "_ovr", "_player_tier",
        "_run_ufa_resign_window", "pending_ufa_reminder",
        "process_rfa_offseason"},
    "ai_team_management.py": {
        "_analyze_roster", "_calculate_fa_priority", "_demote_key",
        "_enforce_cap", "_enforce_salary_floor",
        "_evaluate_contract_extensions", "_evaluate_free_agency",
        "_evaluate_prospect_signings", "_evaluate_roster_moves",
        "_execute_acquisition_offer", "_execute_contract_extension",
        "_fovr", "_good_enough", "_identify_position_needs", "_ovr",
        "_sell_pressure", "_should_extend_player",
        "_trade_sell_candidates", "_trim_roster_to_best_23",
        "daily_compliance"},
    "player_decision.py": {
        "_ovr", "_roll_ambition"},
    "game_manager.py": {
        "_ai_recall_net", "_apply_stats_from_events", "_avg_overall",
        "_floor_guard", "_generate_contract",
        "_generate_player_stats", "_handle_contract_offer_staged",
        "_ovr", "_ovr_ir", "_return_healed_reserve_players",
        "_select_starting_goalie", "_slate_deterministic_result",
        "_weights", "conduct_fantasy_draft", "get_starting_goalie"},
}


def _truth_readers(rel):
    """Functions of a decision module that read a player's true overall
    and show no sign of the club's own belief about him."""
    out = set()
    for node in ast.walk(ast.parse(_src(rel))):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        names = {n.attr for n in ast.walk(node)
                 if isinstance(n, ast.Attribute)}
        names |= {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
        names |= {n.value for n in ast.walk(node)
                  if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        if "overall_rating" in names and not any(
                tok in name for name in names
                for tok in BELIEF_TOKENS + ("_belief",)):
            out.add(node.name)
    return out


class TestBeliefDecisionRegistry(unittest.TestCase):
    def test_no_new_function_decides_on_the_true_overall(self):
        for rel in AI_DECISION_MODULES:
            self.assertEqual(_truth_readers(rel),
                             KNOWN_TRUTH_READERS.get(rel, set()), rel)

    def test_decision_modules_consume_belief(self):
        for rel in AI_DECISION_MODULES:
            src = _src(rel)
            self.assertTrue(
                any(tok in src for tok in BELIEF_TOKENS),
                f"{rel}: AI decision module with no belief consumer")
            self.assertNotIn("true_potential_grade", _attr_reads(rel),
                             f"{rel} reads sealed grade in code")

    def test_known_violations_still_violate_and_are_named(self):
        for rel, why in KNOWN_BELIEF_VIOLATIONS.items():
            src = _src(rel)
            still = (not any(tok in src for tok in BELIEF_TOKENS)
                     or "calculate_player_value" in src
                     or "overall_rating()" in src)
            self.assertTrue(still,
                            f"{rel} no longer violates ({why}); "
                            "remove it from KNOWN_BELIEF_VIOLATIONS")

    def test_true_ovr_source_allowlist_pricing_surfaces(self):
        # Pricing/UI surfaces fixed in lane E: no sealed reads in code.
        for rel in ("market_value.py", "draft_night.py",
                    "native_ui/screens/free_agents.py",
                    "native_ui/screens/trade_block.py"):
            reads = _attr_reads(rel)
            self.assertNotIn("true_potential_grade", reads, rel)
        for rel in ("market_value.py", "draft_night.py"):
            self.assertNotIn("overall_rating", _attr_reads(rel), rel)
        # CSV export must not read the sealed grade in code.
        self.assertNotIn("true_potential_grade",
                         _attr_reads("csv_roster_importer.py"))


def _stub_player(grade="C", true_grade="A+", belief=None, age=24):
    p = SimpleNamespace(
        id="stub1", full_name="Stub Player", age=age,
        primary_position=SimpleNamespace(value="C"),
        potential_grade=grade, true_potential_grade=true_grade,
        scout_belief_grades=belief or {},
        contract=SimpleNamespace(salary=1_000_000, years_remaining=3),
        stats=SimpleNamespace(goals=10, assists=10, points=20),
        team_name="Other", rights_type="", squad_status="",
        is_injured=False)
    p.overall_rating = lambda: 80
    return p


class TestBeliefPricingBehaviour(unittest.TestCase):
    def test_value_monotonic_in_belief_grade_sealed_invariant(self):
        import market_value as mv
        from grade_ladder import GRADES
        team = SimpleNamespace(team_name="Alpha", roster=[],
                               ahl_roster=[], prospects=[],
                               scouting_reports={})
        for fn in (mv.calculate_player_value, mv.estimate_market_value):
            vals = []
            for g in GRADES:  # A+ .. F, consensus fixed C
                p = _stub_player(belief={"Alpha": g})
                vals.append(fn(p, team=team, live_cap=90_000_000)
                            if fn is mv.calculate_player_value
                            else fn(p, team=team))
            self.assertEqual(vals, sorted(vals, reverse=True),
                             f"{fn.__name__} not monotonic: {vals}")
            self.assertGreater(vals[0], vals[1],
                               f"{fn.__name__}: A+ must beat A")
            # Sealed grade flip changes nothing.
            p1 = _stub_player(true_grade="A+", belief={"Alpha": "B"})
            p2 = _stub_player(true_grade="F", belief={"Alpha": "B"})
            v = (lambda p: fn(p, team=team, live_cap=90_000_000)
                 if fn is mv.calculate_player_value
                 else fn(p, team=team))
            self.assertEqual(v(p1), v(p2), fn.__name__)

    def test_csv_export_consensus_only_monotonic(self):
        import csv_roster_importer as csvmod
        from grade_ladder import GRADES
        vals = []
        for g in GRADES:
            p = _stub_player(grade=g, true_grade="A+")
            vals.append(csvmod._grade20_from_player(p))
        self.assertEqual(vals, sorted(vals, reverse=True))
        self.assertEqual(len(set(vals)), 12)
        p = _stub_player(grade="C", true_grade="A+")
        a = csvmod._grade20_from_player(p)
        p.true_potential_grade = "F"
        self.assertEqual(csvmod._grade20_from_player(p), a)
        self.assertEqual(a, 12)


# ----------------------------------------------------------------------
# Grade monotonic consumers registry (audit2 #6)
# ----------------------------------------------------------------------
class TestGradeMonotonicRegistry(unittest.TestCase):
    def test_registered_tables_monotonic_all_rungs(self):
        import draft_night
        import market_value as mv
        import scouting
        from grade_ladder import GRADES, LADDER, is_monotonic
        tables = {
            "draft_night.POT_VALUES": draft_night.POT_VALUES,
            "draft_night.HEAD_SCOUT_POT_VALUES":
                draft_night.HEAD_SCOUT_POT_VALUES,
            "market_value market anchors":
                mv._MARKET_POTENTIAL_ANCHORS,
            "market_value trade anchors": mv._TRADE_POTENTIAL_ANCHORS,
        }
        for name, table in tables.items():
            self.assertTrue(is_monotonic(table), name)
        for name, table in (("draft_night.POT_VALUES",
                             draft_night.POT_VALUES),
                            ("draft_night.HEAD_SCOUT_POT_VALUES",
                             draft_night.HEAD_SCOUT_POT_VALUES),
                            ("draft_night.GRADE_COLORS",
                             draft_night.GRADE_COLORS),
                            ("scouting.GRADE_COLORS",
                             scouting.GRADE_COLORS)):
            self.assertEqual(set(table), set(GRADES),
                             f"{name} missing rungs (D+ class)")
        self.assertEqual(tuple(scouting.GRADE_ORDER), LADDER)
        self.assertEqual(scouting.grade_index("D+"), 2)
        # D+ strictly between D and C- in both draft tables.
        for table in (draft_night.POT_VALUES,
                      draft_night.HEAD_SCOUT_POT_VALUES):
            self.assertLess(table["D"], table["D+"])
            self.assertLess(table["D+"], table["C-"])

    def test_no_bare_grade_dicts_in_fixed_consumers(self):
        # A dict literal keyed only by bare letters A/B/C/D/F in a
        # fixed consumer is the A+=C- bug class; anchors must go
        # through grade_ladder (market_value anchors are the one
        # registered exception, consumed via grade_value).
        bare = {"A", "B", "C", "D", "F"}
        for rel in ("draft_night.py", "scouting.py",
                    "native_ui/screens/contracts.py",
                    "native_ui/main_window.py",
                    "csv_roster_importer.py"):
            tree = ast.parse(_src(rel))
            # Anchor dicts fed to grade_value are the registered
            # exception (grade_ladder interpolates all 12 rungs).
            anchor_dicts = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and \
                        getattr(node.func, "id", "") in (
                            "grade_value", "_gv", "_gv_hs"):
                    anchor_dicts.update(id(a) for a in node.args
                                        if isinstance(a, ast.Dict))
            for node in ast.walk(tree):
                if isinstance(node, ast.Dict) and \
                        id(node) not in anchor_dicts:
                    keys = {k.value for k in node.keys
                            if isinstance(k, ast.Constant)
                            and isinstance(k.value, str)}
                    self.assertFalse(
                        bare <= keys and not (keys & {"A+", "D+"}),
                        f"{rel}: bare-letter grade dict {sorted(keys)}")


# ----------------------------------------------------------------------
# Chris guard 3: no silent fallback
# ----------------------------------------------------------------------
# Budget ratchet (audit2 census: 744 except/pass, 1623 safe_call in
# native_ui).  Counts may only decrease; raising the budget requires
# naming why in the commit/report, not silently editing numbers up.
# Item 10 (2026-12-29): main_window's 64 except-pass converted to
# debug logging (752 -> 688); budget ratcheted down to lock the gain.
# 2026-12-29 census: except/pass fell further to 665, so the budget
# ratchets down again to lock that gain too.
# PD-30 (2026-12-31): census had crept back to 700 (budget red);
# main_window (15) + lines (9) + inbox screen (43) converted to
# debug-log, census 633, budget ratcheted down to lock it.
# Lane B (2026-12-31, v0.26.99 tree): analytics.py's last
# except/pass (non-numeric table cell) plus the other residuals
# in test_residuals_batch_20261229's sample (draft.py needs
# count, base.py people_dict identity/pot) converted to
# debug-log, census 629, budget ratcheted down to lock it.
EXCEPT_PASS_BUDGET_NATIVE_UI = 629
# Items 1-9 screens added legitimate safe_call sites (1630 -> 1655).
# Justified ratchet 1655 -> 1768 (2026-12-29, census at HEAD
# 5adc1a5; evidence, not a blind bump): the budget was set at
# fd7a4bc where the census was exactly 1655; the +113 net since
# (225 added / 112 removed safe_call lines over 123 commits) is
# new screen surface, dominated by player_profile +60
# (126 -> 186, 8cda0d5 void/sparse profile tabs), tactics +10,
# offer_sheets +10, team_analytics +9, playoffs +7. The added
# sites are context-labelled degraded-visible calls (234 added
# context= lines vs 225 added safe_call lines; 1711/1766 AST
# calls carry context=), not silent fallbacks, and except/pass
# fell over the same span (688 -> 665, ratcheted above). Budget
# is set exactly at census: the next safe_call addition fails
# this guard and must argue its case. Known future reduction:
# 643 sites wrap getattr-with-default lambdas that cannot raise
# barring a property; unwrapping those is a prod-screen change,
# deliberately not bundled into this guard fix.
# Lane B (2026-12-31, v0.26.99 tree): census had crept to 1774
# (budget red); 11 real sites unwrapped, not a budget raise --
# team_analytics _resolve_gm/_user_team/_league (5) and
# analytics _team/_games/assist-pair id+name (6), all
# getattr-with-default on plain instance attrs (or, for _games,
# a helper that already fail-closes internally). Census 1763,
# budget ratcheted down to lock it.
SAFE_CALL_BUDGET_NATIVE_UI = 1763
# The except/pass pattern above misses `return 0`, `continue` and a comment
# before the pass. This counts every handler that hides the error without
# logging. First census 2027-01-01. Ratchet down only.
SILENT_HANDLER_BUDGET_NATIVE_UI = 1131


def _is_silent(handler):
    def empty(v):
        if v is None or isinstance(v, ast.Constant):
            return True
        if isinstance(v, (ast.List, ast.Tuple, ast.Set)):
            return all(empty(x) for x in v.elts)
        return isinstance(v, ast.Dict) and not v.keys
    return all(isinstance(s, (ast.Pass, ast.Continue))
               or (isinstance(s, ast.Return) and empty(s.value))
               for s in handler.body)


class TestSilentFallbackGuards(unittest.TestCase):
    def test_degraded_counter_has_ui_consumer(self):
        src = _src("native_ui/main_window.py")
        self.assertIn("degraded_count", src)
        self.assertIn("degraded_badge", src)
        self.assertIn("refresh_degraded", src)

    def test_injected_fault_is_visible(self):
        try:
            from PySide6.QtWidgets import QApplication
        except Exception:
            self.skipTest("PySide6 unavailable in this interpreter")
        app = QApplication.instance() or QApplication([])
        from native_ui import safe
        from native_ui.main_window import TopBar
        safe.reset_degraded_counts()
        stub_main = SimpleNamespace(
            show_inbox=lambda: None, show_screen=lambda *a: None,
            show_section=lambda *a: None, go_back=lambda: None,
            go_forward=lambda: None,
            show_shortcuts_dialog=lambda: None)
        bar = TopBar(stub_main)
        try:
            self.assertTrue(bar.degraded_badge.isHidden())
            safe.safe_call(lambda: 1 / 0, 0, context="guard/injected")
            bar.refresh_degraded()
            # isHidden: ancestor window not shown offscreen
            self.assertFalse(bar.degraded_badge.isHidden())
            self.assertIn("DATA INCOMPLETE",
                          bar.degraded_badge.text())
            self.assertIn("guard/injected",
                          bar.degraded_badge.toolTip())
        finally:
            safe.reset_degraded_counts()
            bar.close()

    def test_silent_fallback_budget_ratchet(self):
        except_pass = safe_calls = silent = 0
        for rel in _prod_py_files():
            if not rel.startswith("native_ui"):
                continue
            src = _src(rel)
            except_pass += len(re.findall(
                r"except[^:]*:\s*\n\s*pass\b", src))
            safe_calls += src.count("safe_call(")
            silent += sum(_is_silent(h) for h in ast.walk(ast.parse(src))
                          if isinstance(h, ast.ExceptHandler))
        self.assertLessEqual(
            silent, SILENT_HANDLER_BUDGET_NATIVE_UI,
            f"handlers that hide an error grew to {silent} (budget "
            f"{SILENT_HANDLER_BUDGET_NATIVE_UI}); log it instead")
        self.assertLessEqual(
            except_pass, EXCEPT_PASS_BUDGET_NATIVE_UI,
            f"except/pass grew to {except_pass} (budget "
            f"{EXCEPT_PASS_BUDGET_NATIVE_UI}); new silent fallbacks "
            "must surface via degraded badge/log or not land")
        self.assertLessEqual(
            safe_calls, SAFE_CALL_BUDGET_NATIVE_UI,
            f"safe_call grew to {safe_calls} (budget "
            f"{SAFE_CALL_BUDGET_NATIVE_UI}); new sites must be "
            "context-labelled and argued in the budget comment, "
            "or unwrapped if the getter cannot raise")


# ----------------------------------------------------------------------
# Profile mirror + save fail-closed (audit2 #8)
# ----------------------------------------------------------------------
def _literal_assignments(rel):
    tree = ast.parse(_src(rel))
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except Exception:
                pass
    return out


class TestProfileMirror(unittest.TestCase):
    def test_profile_fields_real_and_mismap_fixed(self):
        lists = _literal_assignments(
            "native_ui/screens/player_profile.py")
        shown = {}
        for name in ("_SKATER_TECHNICAL", "_SKATER_MENTAL",
                     "_SKATER_PHYSICAL", "_GOALIE_TECHNICAL",
                     "_GOALIE_MENTAL", "_GOALIE_PHYSICAL"):
            for label, field in lists[name]:
                shown.setdefault(field, label)
        # Mis-map fixed; overall inputs shown.
        self.assertEqual(shown["offensive_awareness"], "Off. Awareness")
        self.assertEqual(shown["off_the_puck"], "Off The Puck")
        for field in ("acceleration", "consistency",
                      "important_matches", "leadership", "faceoff_wins"):
            self.assertIn(field, shown)
        self.assertNotIn("puck_control", shown)  # phantom, not a field
        # Every shown field is a real Player field (AST census).
        gc = ast.parse(_src("game_classes.py"))
        player_fields = set()
        for node in ast.walk(gc):
            if isinstance(node, ast.ClassDef) and node.name == "Player":
                for stmt in node.body:
                    if isinstance(stmt, ast.AnnAssign) and \
                            isinstance(stmt.target, ast.Name):
                        player_fields.add(stmt.target.id)
        self.assertTrue(player_fields)
        self.assertEqual(set(shown) - player_fields, set(),
                         "profile shows non-Player fields")

    def test_unscaled_flavour_census_matches_generator(self):
        gen = _literal_assignments("database_generator.py")
        quality = gen["_R3_QUALITY_ATTRS"]
        flavour = set(gen["_R3_QUALITY_ATTRS_FLAVOR"])
        lists = _literal_assignments(
            "native_ui/screens/player_profile.py")
        # _UNSCALED_FLAVOUR_ATTRS uses frozenset(...) -- parse via AST
        tree = ast.parse(_src("native_ui/screens/player_profile.py"))
        unscaled = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and \
                    getattr(node.targets[0], "id", "") == \
                    "_UNSCALED_FLAVOUR_ATTRS":
                unscaled = {}
                for k, v in zip(node.value.keys, node.value.values):
                    unscaled[k.value] = {
                        e.value for e in v.args[0].elts}
        self.assertIsNotNone(unscaled)
        for group, names in (
                ("skater", ("_SKATER_TECHNICAL", "_SKATER_MENTAL",
                            "_SKATER_PHYSICAL")),
                ("goalie", ("_GOALIE_TECHNICAL", "_GOALIE_MENTAL",
                            "_GOALIE_PHYSICAL"))):
            shown = {f for n in names for _, f in lists[n]}
            expected = shown - set(quality[group]) - flavour
            self.assertEqual(unscaled[group], expected,
                             f"{group} unscaled census drifted")


class TestSaveFailClosed(unittest.TestCase):
    def test_garbage_version_and_scale_rejected(self):
        import save_load_system as sls
        base = {"league": {"teams": [{"team_name": "X"}]}}
        ok, errs, _ = sls.validate_save_data(
            dict(base, version="banana"))
        self.assertFalse(ok)
        self.assertTrue(any("version" in e for e in errs))
        ok, errs, _ = sls.validate_save_data(
            dict(base, version="1.0", attribute_scale="banana"))
        self.assertFalse(ok)
        # String "100" coerces; legacy 1.0 + scale 100 never migrates.
        ok, _, _ = sls.validate_save_data(
            dict(base, version="1.0", attribute_scale="100"))
        self.assertTrue(ok)
        self.assertFalse(sls.should_migrate_50_to_100(
            {"version": "1.0", "attribute_scale": "100"}))
        self.assertTrue(sls.should_migrate_50_to_100(
            {"version": "1.0"}))
        with self.assertRaises(ValueError):
            sls.should_migrate_50_to_100({"version": "banana"})
        with self.assertRaises(ValueError):
            sls.should_migrate_50_to_100(
                {"version": "1.0", "attribute_scale": 75})


if __name__ == "__main__":
    unittest.main()
