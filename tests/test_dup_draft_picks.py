#!/usr/bin/env python3
"""Duplicate draft-pick regressions (v93 dup-picks lane).

Root cause proven on the seed-20261229/20261230 rollover saves:
Team.initialize_draft_picks re-created any round the club did not
currently hold, so every traded-away pick was resurrected (fresh
uuid, clean provenance) the next time initialize_all_draft_picks
ran mid-career (lottery / draft night / rollover). The saves held
3218/3228 picks for 3136 unique (year, round, original_team)
identities; every duplicate pair was one clean own-club copy plus
the legit traded copy. Restore dedupe was first-holder-wins, so
44/82 (46/92) times it dropped the buyer's copy and silently
reverted the pick to the seller.

Fixes guarded here:
- pick creation is identity-keyed league-wide (no resurrection,
  genuinely-missing own picks still backfill);
- restore dedupe keeps the traded copy by provenance and reports
  count + identities;
- save/restore round-trip pick inventory is identical;
- fingerprint v4 binds picks; v3 saves still verify and load.
"""
import collections
import copy
import os
import sys
import unittest
from datetime import date
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

import save_load_system as sl
from game_classes import DraftPick, League, Player, PlayerPosition, Team
from save_load_system import GameSaveManager


def mk_league(names=("Alpha", "Beta", "Gamma")):
    lg = League("NHL", season_year=2026)
    lg.teams = []
    for name in names:
        t = Team(team_name=name, city=name, division="D",
                 conference="C")
        t.league_name = "National Hockey League"
        lg.teams.append(t)
    lg.initialize_all_draft_picks()
    return lg


def inventory(teams):
    """Multiset of (holder, year, round, original, id)."""
    rows = []
    for t in teams:
        for yr, picks in (getattr(t, "draft_picks", None)
                          or {}).items():
            for p in picks or []:
                if isinstance(p, dict):
                    rows.append((t.team_name, int(p.get("year", yr)),
                                 int(p.get("round")),
                                 p.get("original_team"), p.get("id")))
                else:
                    rows.append((t.team_name, int(p.year),
                                 int(p.round), p.original_team, p.id))
    return collections.Counter(rows)


def identities(teams):
    return collections.Counter(
        (y, r, o) for _h, y, r, o, _i in inventory(teams).elements())


def trade_pick(lg, seller, buyer, year, rnd):
    pick = [p for p in seller.draft_picks[year] if p.round == rnd][0]
    seller.draft_picks[year].remove(pick)
    pick.traded_from = seller.team_name
    pick.current_team = buyer.team_name
    buyer.draft_picks[year].append(pick)
    return pick


class TestNoResurrection(unittest.TestCase):
    def test_traded_pick_not_recreated_mid_career(self):
        lg = mk_league()
        alpha, beta, _gamma = lg.teams
        trade_pick(lg, alpha, beta, 2027, 1)
        trade_pick(lg, alpha, beta, 2028, 4)
        before = inventory(lg.teams)
        # Lottery / draft night / rollover all call this mid-career.
        lg.initialize_all_draft_picks()
        lg.initialize_all_draft_picks()
        self.assertEqual(inventory(lg.teams), before)
        self.assertTrue(all(v == 1 for v in
                            identities(lg.teams).values()))

    def test_masking_case_and_genuinely_missing_own_pick(self):
        lg = mk_league()
        alpha, beta, gamma = lg.teams
        # Alpha trades own 2027 R1 away but holds Gamma's R1: the old
        # round-presence check was masked here; identity check must
        # still not resurrect Alpha's pick.
        trade_pick(lg, alpha, beta, 2027, 1)
        trade_pick(lg, gamma, alpha, 2027, 1)
        # A pick missing everywhere (old save / lost) backfills even
        # though the club holds another club's pick that round.
        beta.draft_picks[2029] = [
            p for p in beta.draft_picks[2029] if p.round != 2]
        beta.draft_picks[2029].append(DraftPick(
            year=2029, round=2, original_team="Gamma",
            current_team="Beta", traded_from="Gamma"))
        gamma.draft_picks[2029] = [
            p for p in gamma.draft_picks[2029] if p.round != 2]
        lg.initialize_all_draft_picks()
        idents = identities(lg.teams)
        self.assertEqual(idents[(2027, 1, "Alpha")], 1)
        self.assertEqual(idents[(2029, 2, "Beta")], 1)
        self.assertTrue(all(v == 1 for v in idents.values()))

    def test_new_far_year_and_expansion_team(self):
        lg = mk_league()
        lg.season_year += 1  # rollover: new far year appears
        lg.initialize_all_draft_picks()
        idents = identities(lg.teams)
        for name in ("Alpha", "Beta", "Gamma"):
            for rnd in range(1, 8):
                self.assertEqual(idents[(2034, rnd, name)], 1)
        # Brand-new club (expansion path calls the team method).
        new = Team(team_name="Delta", city="Delta", division="D",
                   conference="C")
        new.initialize_draft_picks([2028, 2029])
        self.assertEqual(len(inventory([new])), 14)
        lg.teams.append(new)
        lg.initialize_all_draft_picks()
        self.assertTrue(all(v == 1 for v in
                            identities(lg.teams).values()))


def mk_gm():
    gm = NS()
    gm.league = mk_league(("Alpha", "Beta"))
    for i, t in enumerate(gm.league.teams):
        for j in range(3):
            p = Player("F", f"P{i}{j}", 25, PlayerPosition.CENTER)
            p.id = 100 * i + j + 1
            p.contract.salary = 1_000_000
            p.contract.years_remaining = 2
            t.roster.append(p)
    # Alpha's 2027 1st lives with Beta (traded); Alpha holds no R1.
    trade_pick(gm.league, gm.league.teams[0], gm.league.teams[1],
               2027, 1)
    gm.user_team = gm.league.teams[0]
    gm.current_date = date(2026, 10, 1)
    gm.fog_of_war = True
    gm.scoring_rate = 1.0
    gm.league.scoring_rate = 1.0
    return gm


class TestRoundTrip(unittest.TestCase):
    def test_save_restore_pick_inventory_identical(self):
        src = mk_gm()
        before = inventory(src.league.teams)
        data = GameSaveManager(src).create_save_data()
        self.assertEqual(data["integrity"]["version"], 4)
        self.assertEqual(data["integrity"]["counts"]["draft_picks"],
                         sum(before.values()))
        dst = NS(league=League("NHL", season_year=2026),
                 user_team=None, current_date=date(2026, 10, 1),
                 fog_of_war=True)
        sm = GameSaveManager(dst)
        self.assertTrue(sm._restore_game_state(copy.deepcopy(data)))
        self.assertEqual(inventory(dst.league.teams), before)
        self.assertFalse([w for w in sm._restore_warnings
                          if "duplicate draft" in w])

    def test_prefixed_dup_save_keeps_traded_copy_loudly(self):
        # Pre-fix shape: seller (first in teams list) also holds a
        # clean resurrected copy of the pick Beta legitimately owns.
        src = mk_gm()
        data = GameSaveManager(src).create_save_data()
        alpha = data["league"]["teams"][0]
        alpha["draft_picks"].setdefault(2027, []).append(DraftPick(
            year=2027, round=1, original_team="Alpha",
            current_team="Alpha"))
        # Stamp as a legacy v3 save: must still verify + load.
        data["integrity"] = sl._pool_fingerprint_v3(data)
        ok, errors, _warnings = sl.validate_save_data(data)
        self.assertTrue(ok, errors)
        dst = NS(league=League("NHL", season_year=2026),
                 user_team=None, current_date=date(2026, 10, 1),
                 fog_of_war=True)
        sm = GameSaveManager(dst)
        self.assertTrue(sm._restore_game_state(copy.deepcopy(data)))
        holders = [h for h, y, r, o, _i
                   in inventory(dst.league.teams).elements()
                   if (y, r, o) == (2027, 1, "Alpha")]
        self.assertEqual(holders, ["Beta"])  # buyer keeps it
        dup_warnings = [w for w in sm._restore_warnings
                        if "duplicate draft" in w]
        self.assertEqual(len(dup_warnings), 1)
        self.assertIn("dropped 1 duplicate", dup_warnings[0])
        self.assertIn("2027 R1 Alpha (held by Alpha)",
                      dup_warnings[0])


class TestFingerprintV4(unittest.TestCase):
    def _sd(self):
        return {"league": {"teams": [{
            "team_name": "Alpha",
            "draft_picks": {2027: [{
                "year": 2027, "round": 1, "original_team": "Alpha",
                "current_team": "Alpha", "id": "pick-1"}]}}],
            "season_year": 2026},
            "user_team": "Alpha", "current_date": "2026-10-01"}

    def test_v4_binds_picks_v3_legacy_verifies(self):
        sd = self._sd()
        sd["integrity"] = sl._pool_fingerprint(sd)
        self.assertEqual(sd["integrity"]["version"], 4)
        self.assertTrue(sl.validate_save_data(sd)[0])
        # Edited duplication now fails integrity.
        sd["league"]["teams"][0]["draft_picks"][2027].append(
            dict(sd["league"]["teams"][0]["draft_picks"][2027][0],
                 id="pick-2"))
        ok, errors, _w = sl.validate_save_data(sd)
        self.assertFalse(ok)
        self.assertTrue(any("integrity" in e for e in errors))
        # Same data stamped v3 still verifies, on purpose: saves from
        # before the picks were covered have to go on loading.
        sd["integrity"] = sl._pool_fingerprint_v3(sd)
        self.assertTrue(sl.validate_save_data(sd)[0])

    def test_dict_and_object_picks_canonicalize_same(self):
        sd = self._sd()
        as_dict = sl._pool_fingerprint(sd)["pool_sha256"]
        sd["league"]["teams"][0]["draft_picks"] = {"2027": [DraftPick(
            year=2027, round=1, original_team="Alpha",
            current_team="Alpha", id="pick-1")]}
        self.assertEqual(sl._pool_fingerprint(sd)["pool_sha256"],
                         as_dict)


if __name__ == "__main__":
    unittest.main()
