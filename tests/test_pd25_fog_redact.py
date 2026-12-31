#!/usr/bin/env python3
"""PD-25 fog-redact prototype (flag default OFF).

Proves, with sentinel sealed values:
- flag off / fog-off league: today's full-truth view, unchanged;
- flag on, viewer Beta: Alpha/FA/draft rows carry Beta's belief, not
  truth (true grade, numeric potential, band roll, hidden_gem,
  potential_info, exact attributes, other clubs' belief grades);
- Beta's own rows stay exact; spectator view redacts everyone;
- client belief reads return the materialized belief (no double fog);
- redacted view validates + restores; host dict/objects unaffected;
- host broadcast sends each peer its own view, cache never cross-serves.
"""
import copy
import os
import sys
import threading
import unittest
from datetime import date
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

import potential_bands as pb
import scouting_profiles as sp
from game_classes import League, Player, PlayerPosition, Staff, \
    StaffRole, Team
from multiplayer import fog_redact as fr
from multiplayer import snapshot as SNAP
from save_load_system import GameSaveManager, validate_save_data


def _player(pid, name, age=20):
    p = Player("F", name, age, PlayerPosition.CENTER)
    p.id = pid
    p.contract.salary = 1_000_000
    p.contract.years_remaining = 2
    return p


def _sentinel(p):
    """Sealed truth no Beta scout could honestly know."""
    for key in fr.ATTRIBUTE_FIELDS:
        if hasattr(p, key):
            setattr(p, key, 97)
    p.potential_grade = "C"          # public consensus
    p.true_potential_grade = "A+"    # sealed
    p.potential = 99
    p.peak_rating = 99
    p.hidden_gem = True
    p.development_arc = "late_bloomer"
    p.mesh_form = 0.9
    p.morale = 83
    p.scout_belief_grades = {"Alpha": "A", "Beta": "B-",
                             "Gamma": "A+"}
    p.potential_info = {"skating_potential": 99,
                        "shooting_potential": 98}
    p.contract.no_trade_list = ["Beta"]
    p.contract.pending_extension_salary = 12_000_000
    p.contract.pending_extension_years = 7
    pb.seed_band(p, force=True)      # seeded_from A+, centre 90
    p.potential_band["mu"] = 0.97
    p.potential_band["pub_mu"] = 0.5
    return p


def mk_gm(fog=True):
    gm = NS()
    gm.league = League("NHL", season_year=2026)
    teams = []
    for i, name in enumerate(["Alpha", "Beta"]):
        t = Team(team_name=name, city=name, division="D",
                 conference="C")
        t.league_name = "National Hockey League"
        scout = Staff("S", "Scout" + name, StaffRole.HEAD_SCOUT)
        scout.judging_player_ability = 50
        scout.judging_player_potential = 50
        t.staff = [scout]
        t.scout_synthesis = {"secret": name}
        t.scout_shortlist = [{"player_id": 999}]
        for j in range(2):
            p = _sentinel(_player(100 * i + j + 1, f"P{i}{j}"))
            p.team_name = name
            t.roster.append(p)
        teams.append(t)
    gm.league.teams = teams
    gm.user_team = teams[0]          # host club = Alpha
    gm.current_date = date(2026, 10, 1)
    gm.fog_of_war = fog
    gm.startup_settings = {"gm_difficulty": "Normal",
                           "fog_of_war": fog}
    sp.FOG_OF_WAR_OVERRIDE = fog
    fa = _sentinel(_player(901, "FreeAgent"))
    fa.team_name = "Free Agent"
    gm.league.free_agents = [fa]
    gm.free_agents = [fa]
    prospect = _sentinel(_player(902, "Prospect", age=18))
    prospect.team_name = "Free Agent"
    gm.league.draft_prospects = [prospect]
    gm.league.entry_draft_session = NS(
        completed=False,
        to_dict=lambda: {"version": 1, "year": 2027,
                         "boards": {"Alpha": [902], "Beta": [901]},
                         "slots": [], "picks": [],
                         "current_pick": 0, "rng_state": None,
                         "completed": False})
    return gm


def save_data(fog=True):
    return GameSaveManager(mk_gm(fog)).create_save_data(
        strip_mp_tokens=True)


def rows_by_id(data):
    out = {}
    for team in data["league"]["teams"]:
        for bucket in ("roster", "ahl_roster", "prospects"):
            for row in team.get(bucket) or []:
                out[row["id"]] = row
    for row in data.get("free_agents") or []:
        out[row["id"]] = row
    for row in data["league"].get("draft_prospects") or []:
        out[row["id"]] = row
    return out


class TestRedactView(unittest.TestCase):
    def tearDown(self):
        sp.FOG_OF_WAR_OVERRIDE = None

    def test_beta_view_hides_sealed_truth(self):
        data = save_data()
        before = copy.deepcopy(data)
        view = fr.redact_save_data(data, "Beta")
        self.assertEqual(data, before)  # host dict unaffected
        rows = rows_by_id(view)
        for pid in (1, 2, 901, 902):    # Alpha + FA + draft
            row = rows[pid]
            self.assertTrue(row["_fog_redacted"], pid)
            self.assertEqual(row["true_potential_grade"], "B-")
            self.assertEqual(row["potential"], 79)
            self.assertLess(row["peak_rating"], 99)
            self.assertFalse(row["hidden_gem"])
            self.assertEqual(row["development_arc"], "standard")
            self.assertIsNone(row["potential_info"])
            self.assertEqual(row["mesh_form"], 0.0)
            self.assertEqual(row["morale"], 90)  # word band centre
            self.assertEqual(row["scout_belief_grades"],
                             {"Beta": "B-"})
            band = row["potential_band"]
            self.assertEqual(band["seeded_from"], "C")
            self.assertEqual(band["center"], pb.grade_cap("C"))
            self.assertEqual(band["mu"], 0.5)
            self.assertEqual(row["contract"]["no_trade_list"], [])
            self.assertEqual(
                row["contract"]["pending_extension_salary"], 0)
            exact = [k for k in fr.ATTRIBUTE_FIELDS
                     if row.get(k) == 97]
            self.assertLess(len(exact), len(fr.ATTRIBUTE_FIELDS))
        # Rival private scouting containers blanked, own kept.
        alpha, beta = view["league"]["teams"]
        self.assertEqual(alpha["scout_synthesis"], {})
        self.assertEqual(alpha["scout_shortlist"], [])
        self.assertEqual(beta["scout_synthesis"], {"secret": "Beta"})
        # Host club's reports do not ride to Beta; boards filtered.
        self.assertEqual(view["scouting_reports"], {})
        boards = view["league"]["entry_draft_session"]["boards"]
        self.assertEqual(boards, {"Beta": [901]})
        self.assertEqual(view["fog_redacted_for"], "Beta")

    def test_own_rows_exact_and_spectator_redacts_all(self):
        view = fr.redact_save_data(save_data(), "Beta")
        own = rows_by_id(view)[101]
        self.assertNotIn("_fog_redacted", own)
        self.assertEqual(own["true_potential_grade"], "A+")
        self.assertEqual(own["shooting"], 97)
        spec = fr.redact_save_data(save_data(), None)
        for row in rows_by_id(spec).values():
            self.assertTrue(row["_fog_redacted"])
            self.assertEqual(row["scout_belief_grades"], {})

    def test_no_double_fog_on_client(self):
        data = save_data()
        alpha_row = rows_by_id(data)[1]
        shim = fr._row_shim(alpha_row)
        beta = fr._team_shim(data["league"]["teams"][1])
        host_belief = sp.belief_overall(shim, team=beta)
        view = fr.redact_save_data(data, "Beta")
        row = rows_by_id(view)[1]
        client = fr._row_shim(row)
        self.assertAlmostEqual(
            sp.belief_overall(client, team=beta), host_belief,
            places=1)
        self.assertAlmostEqual(
            sp.displayed_attribute(client, "shooting", beta),
            row["shooting"], places=6)
        # Batch-seeded attribute noise: stable across redactions of
        # the same state (re-opening a card never re-rolls).
        again = fr.redact_save_data(data, "Beta")
        self.assertEqual(rows_by_id(again)[1]["shooting"],
                         row["shooting"])
        self.assertAlmostEqual(
            sp.belief_confidence(client, team=beta),
            row["_fog_belief_confidence"], places=6)

    def test_view_validates_and_restores(self):
        view = fr.redact_save_data(save_data(), "Beta")
        ok, errors, _warnings = validate_save_data(view)
        self.assertTrue(ok, errors)
        dst = mk_gm()
        self.assertTrue(GameSaveManager(dst)._restore_game_state(
            copy.deepcopy(view)))
        alpha = dst.league.teams[0].roster[0]
        beta_team = dst.league.teams[1]
        self.assertNotEqual(alpha.true_potential_grade, "A+")
        self.assertAlmostEqual(
            sp.belief_overall(alpha, team=beta_team),
            alpha._fog_belief_overall, places=6)
        own = beta_team.roster[0]
        self.assertEqual(own.true_potential_grade, "A+")
        self.assertEqual(own.shooting, 97)

    def test_fog_off_league_unchanged_and_malformed_raises(self):
        data = save_data(fog=False)
        view = fr.redact_save_data(data, "Beta")
        self.assertEqual(rows_by_id(view)[1]["true_potential_grade"],
                         "A+")
        self.assertNotIn("fog_redacted_for", view)
        with self.assertRaises(fr.FogRedactError):
            fr.redact_save_data({"league": {}}, "Beta")
        with self.assertRaises(fr.FogRedactError):
            fr.redact_save_data(save_data(), "Nope")


class _FakeSock:
    def __init__(self):
        self.buf = b""

    def sendall(self, wire):
        self.buf += wire


def _fake_peer(team_id):
    return NS(sock=_FakeSock(), team_id=team_id, seq=0,
              send_lock=threading.Lock(), handshake_done=True,
              session_id="s-" + str(team_id), name=str(team_id),
              alive=True)


class TestHostFlag(unittest.TestCase):
    def tearDown(self):
        sp.FOG_OF_WAR_OVERRIDE = None

    def _host(self, **kw):
        from multiplayer.net_host import MultiplayerHost
        data = save_data()
        kw.setdefault("join_secret", "test-secret")
        kw.setdefault("discovery", False)
        host = MultiplayerHost(
            save_data_provider=lambda: (copy.deepcopy(data),
                                        "2026-10-01", "sync"),
            **kw)
        return host

    def test_default_off_full_truth_env_on_redacts(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            host = self._host()
        self.assertFalse(host.fog_redact)
        raw, _d, _l, _f = host._produce_snapshot("x", False,
                                                  viewer_team_id="Beta")
        decoded = SNAP.decode_snapshot(
            raw, secret="test-secret")
        self.assertEqual(rows_by_id(decoded)[1]
                         ["true_potential_grade"], "A+")
        with mock.patch.dict(os.environ,
                             {fr.ENV_FLAG: "1"}):
            host2 = self._host()
        self.assertTrue(host2.fog_redact)
        raw2, _d, _l, _f = host2._produce_snapshot(
            "x", False, viewer_team_id="Beta")
        decoded2 = SNAP.decode_snapshot(
            raw2, secret="test-secret")
        self.assertEqual(rows_by_id(decoded2)[1]
                         ["true_potential_grade"], "B-")
        self.assertEqual(rows_by_id(decoded2)[101]
                         ["true_potential_grade"], "A+")

    def test_broadcast_each_peer_own_view(self):
        host = self._host(fog_redact=True)
        beta, spec = _fake_peer("Beta"), _fake_peer(None)
        host._peers = {beta.session_id: beta, spec.session_id: spec}
        data, _date, _label = host._produce_snapshot_data("x", False)
        host._broadcast_state_views(data, _date, "sync")
        from multiplayer.protocol import MessageReader
        views = {}
        for peer in (beta, spec):
            msgs = list(MessageReader().feed(peer.sock.buf))
            sync = [m for m in msgs if m.get("type") == "state_sync"]
            self.assertEqual(len(sync), 1)
            views[peer.team_id] = SNAP.decode_snapshot(
                sync[0]["save_bytes"], secret="test-secret")
        self.assertEqual(rows_by_id(views["Beta"])[101]
                         ["true_potential_grade"], "A+")   # own exact
        self.assertNotEqual(rows_by_id(views[None])[101]
                            ["true_potential_grade"], "A+")
        self.assertIsNone(host._snapshot_cache)


class TestRedactExtensionsLaneD(unittest.TestCase):
    """Lane D (v0.26.95 tree) extension coverage, flag still OFF.

    No fog decision is made here: these pin the prototype's
    fail-closed / no-leak edges that the first suite left
    unexercised (embedded copies, private containers beyond
    synthesis/shortlist, integrity drop, env-flag parsing).
    """

    def tearDown(self):
        sp.FOG_OF_WAR_OVERRIDE = None

    def test_env_flag_parsing_default_off(self):
        for raw, want in ((None, False), ("", False), ("0", False),
                          ("false", False), ("off", False),
                          ("1", True), (" TRUE ", True),
                          ("yes", True), ("on", True)):
            env = {} if raw is None else {fr.ENV_FLAG: raw}
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(fr.enabled_from_env(), want, raw)

    def test_embedded_copy_and_private_containers(self):
        data = save_data()
        # Embedded copy of a rival row outside every roster bucket
        # (fantasy pool / retired snapshot shape) must redact too.
        embedded = copy.deepcopy(rows_by_id(data)[1])
        data["league"]["fantasy_pool"] = [embedded]
        data["league"]["fantasy_draft_session"] = {
            "strategies": {"Alpha": {"secret": 1},
                           "Beta": {"secret": 2}}}
        alpha, beta = data["league"]["teams"]
        alpha["scout_watches"] = {"w": 1}
        beta["scout_watches"] = {"w": 2}
        beta_staff_id = str(beta["staff"][0]["id"]) \
            if beta.get("staff") and "id" in beta["staff"][0] \
            else "beta-scout"
        if beta.get("staff"):
            beta["staff"][0]["id"] = beta_staff_id
        data["scout_region_assignments"] = {
            beta_staff_id: "EU", "alpha-scout": "NA"}
        data["scouting_reports"] = {"host": {"secret": 1}}
        view = fr.redact_save_data(data, "Beta")
        pool_row = view["league"]["fantasy_pool"][0]
        self.assertTrue(pool_row["_fog_redacted"])
        self.assertNotEqual(pool_row["true_potential_grade"], "A+")
        self.assertEqual(
            view["league"]["fantasy_draft_session"]["strategies"],
            {"Beta": {"secret": 2}})
        v_alpha, v_beta = view["league"]["teams"]
        self.assertEqual(v_alpha["scout_watches"], {})
        self.assertEqual(v_beta["scout_watches"], {"w": 2})
        self.assertEqual(view["scout_region_assignments"],
                         {beta_staff_id: "EU"})
        self.assertEqual(view["scouting_reports"], {})
        # Integrity fingerprint binds true attributes: dropped, and
        # the redacted-row count is stamped for the decision audit.
        self.assertNotIn("integrity", view)
        self.assertGreaterEqual(view["fog_redacted_rows"], 5)
        # Spectator: no own club, assignments fully blanked.
        spec = fr.redact_save_data(data, None)
        self.assertEqual(spec["scout_region_assignments"], {})
        self.assertIsNone(spec["fog_redacted_for"])

    def test_host_view_keeps_own_scouting_reports(self):
        data = save_data()
        data["scouting_reports"] = {"host": {"secret": 1}}
        host_name = data.get("user_team")
        self.assertTrue(host_name)
        view = fr.redact_save_data(data, host_name)
        self.assertEqual(view["scouting_reports"],
                         {"host": {"secret": 1}})

    def test_sealed_resets_and_morale_bands(self):
        data = save_data()
        row = rows_by_id(data)[1]
        row.update({
            "generational_goalie": True, "pedigree_floor": "A",
            "relationships": {"x": 1}, "promise_made": "top6",
            "last_chat": "secret", "playing_time_concern": 9,
            "mesh_streak": 7, "happiness": 15,
            "intended_archetype": "secret-role",
            "archetype": "playmaker",
        })
        view = fr.redact_save_data(data, "Beta")
        out = rows_by_id(view)[1]
        self.assertFalse(out["generational_goalie"])
        self.assertEqual(out["pedigree_floor"], "")
        self.assertEqual(out["relationships"], {})
        self.assertEqual(out["promise_made"], "")
        self.assertEqual(out["last_chat"], "")
        self.assertEqual(out["playing_time_concern"], 0)
        self.assertEqual(out["mesh_streak"], 0)
        self.assertEqual(out["happiness"], 10)  # band centre, not 15
        self.assertEqual(out["intended_archetype"], "playmaker")

    def test_malformed_input_fails_closed(self):
        for bad in (None, [], "x", {"league": []},
                    {"league": {"teams": {}}}):
            with self.assertRaises(fr.FogRedactError):
                fr.redact_save_data(bad, "Beta")


if __name__ == "__main__":
    unittest.main()
