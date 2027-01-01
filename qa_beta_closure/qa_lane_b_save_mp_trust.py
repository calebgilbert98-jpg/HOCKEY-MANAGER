"""Lane B save/MP trust regression suite (native tree, 2026-12-24).

Run: python3 qa_beta_closure/qa_lane_b_save_mp_trust.py
Covers: pickle RCE (new PDSS + legacy restricted, single decode),
FA/player/staff/contract serializer fail-loud + count assert,
validation duplicates/fingerprint v2 (+v1 verify), MP trade/NTC
responder auth, partial-restore rollback + warnings surfaced,
token-strip fail-closed + state_provider_blob API, enum isinstance
+ name-or-value restore, invariant checker on live advance,
Tk/CTk import guard, career SimpleNamespace save, checkpoint PDSS.
"""
import gzip
import io
import os
import pickle
import subprocess
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PASS, FAIL = [], []


def check(name, cond, extra=""):
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'}: {name}"
          + (f" -- {extra}" if extra and not cond else ""))


import save_load_system as SLS
from multiplayer import snapshot as SNAP
from multiplayer import acting_host as AH

# ---- S1: malicious pickle must not execute (gzip + raw + metadata) ----
with tempfile.TemporaryDirectory() as td:
    marker = os.path.join(td, "pwned")

    class Evil:
        def __reduce__(self):
            return (open, (marker, "w"))

    for label, blob in (("gzip", gzip.compress(pickle.dumps(Evil()))),
                        ("raw", pickle.dumps(Evil()))):
        try:
            SLS.decode_save_bytes(blob)
            raised = False
        except Exception:
            raised = True
        check(f"malicious {label} pickle rejected, not executed",
              raised and not os.path.exists(marker))
    evil_path = os.path.join(td, "evil.hm")
    with open(evil_path, "wb") as fh:
        fh.write(gzip.compress(pickle.dumps(Evil())))
    mgr = SLS.GameSaveManager(SimpleNamespace(league=None))
    check("load_game rejects malicious .hm, nothing executed",
          mgr.load_game(evil_path, quiet=True) is False
          and not os.path.exists(marker)
          and "rejected safely" in mgr._last_load_error)
    check("_load_save_metadata rejects malicious .hm",
          mgr._load_save_metadata(evil_path) is None
          and not os.path.exists(marker))

    # PD-28 restore: checkpoint_manager was quarantined with the
    # legacy Tk cluster (2026-12-29, tests/test_item10_delete_debt);
    # the trust property now is that no legacy checkpoint path can
    # resurrect pickle loading from the repo root.
    check("checkpoint_manager stays quarantined (no root module)",
          not os.path.exists(os.path.join(
              os.path.dirname(os.path.dirname(
                  os.path.abspath(__file__))),
              "checkpoint_manager.py"))
          and not os.path.exists(marker))

# ---- validation: duplicates cross-pool, fingerprint v2/v1 ----
def minimal_save():
    return {
        "version": "2.0", "save_schema": 3, "user_team": "A",
        "current_date": "2026-10-01",
        "league": {"season_year": 2026, "teams": [
            {"team_name": "A", "roster": [{"id": 1}], "ahl_roster": [],
             "prospects": [], "staff": []},
            {"team_name": "B", "roster": [{"id": 2}], "ahl_roster": [],
             "prospects": [], "staff": []}],
            "draft_prospects": [{"id": 3}], "free_agent_staff": []},
        "free_agents": [{"id": 4}],
    }


sd = minimal_save()
sd["integrity"] = SLS._pool_fingerprint(sd)
ok, errs, _ = SLS.validate_save_data(sd)
check("valid minimal save + fingerprint v2", ok, str(errs))

dup = minimal_save()
dup["free_agents"] = [{"id": 1}]  # also on A's roster
dup["integrity"] = SLS._pool_fingerprint(dup)
ok, errs, _ = SLS.validate_save_data(dup)
check("duplicate player roster vs FA = error",
      not ok and any("duplicate player 1" in e for e in errs), str(errs))

dup2 = minimal_save()
dup2["league"]["draft_prospects"] = [{"id": 2}]
dup2["integrity"] = SLS._pool_fingerprint(dup2)
ok, errs, _ = SLS.validate_save_data(dup2)
check("duplicate player roster vs draft = error", not ok, str(errs))

swap = minimal_save()
swap["integrity"] = SLS._pool_fingerprint(minimal_save())
swap["league"]["teams"][0]["roster"], swap["league"]["teams"][1]["roster"] = \
    swap["league"]["teams"][1]["roster"], swap["league"]["teams"][0]["roster"]
ok, errs, _ = SLS.validate_save_data(swap)
check("fingerprint v2 catches cross-team roster swap (v1 blind spot)",
      not ok and any("integrity" in e for e in errs), str(errs))

meta = minimal_save()
meta["integrity"] = SLS._pool_fingerprint(meta)
meta["user_team"] = "B"
ok, errs, _ = SLS.validate_save_data(meta)
check("fingerprint v2 binds user_team", not ok, str(errs))

legacy = minimal_save()
legacy["integrity"] = SLS._pool_fingerprint_v1(legacy)
ok, errs, _ = SLS.validate_save_data(legacy)
check("legacy v1 fingerprint still verifies (old-save migration)",
      ok, str(errs))

# ---- serializers fail loud ----
mgr = SLS.GameSaveManager(SimpleNamespace(league=None))
for label, fn in (
        ("player None", lambda: mgr._serialize_player(None)),
        ("player no id", lambda: mgr._serialize_player(
            SimpleNamespace(full_name="No Id"))),
        ("staff None", lambda: mgr._serialize_staff(None)),
        ("contract bad", lambda: mgr._serialize_contract(42))):
    try:
        fn()
        raised = False
    except SLS.SaveSerializationError:
        raised = True
    check(f"serializer fail-loud: {label}", raised)

# FA pool: one bad FA aborts, never silent []
fa_bad = SimpleNamespace(id=None, full_name="Bad FA")
fa_good = SimpleNamespace(id=9, full_name="Good FA")
league = SimpleNamespace(teams=[], draft_prospects=[],
                         free_agents=[fa_good, fa_bad])
mgr2 = SLS.GameSaveManager(SimpleNamespace(
    league=league, free_agents=[fa_good, fa_bad]))
try:
    mgr2._serialize_free_agents()
    raised = False
except SLS.SaveSerializationError:
    raised = True
check("FA serializer aborts on bad player (no silent [] pool loss)",
      raised)
league.free_agents = [fa_good]
mgr2.game_manager.free_agents = [fa_good, fa_good]  # dup objects, same id
out = mgr2._serialize_free_agents()
check("FA serializer dedupes + count exact",
      len(out) == 1 and out[0]["id"] == 9)

# enum isinstance: .name objects preserved, enums by name; value restore
from game_classes import PlayerPosition, StaffRole
named = SimpleNamespace(name="NotAnEnum")
row = mgr._serialize_player(SimpleNamespace(
    id=5, primary_position=PlayerPosition.LEFT_WING, buddy=named))
check("enum serialized by name, .name object not corrupted",
      row["primary_position"] == "LEFT_WING" and row["buddy"] is named)
check("enum restore accepts name and value",
      SLS._enum_from_name_or_value(PlayerPosition, "LEFT_WING")
      is PlayerPosition.LEFT_WING
      and SLS._enum_from_name_or_value(PlayerPosition, "LW")
      is PlayerPosition.LEFT_WING
      and SLS._enum_from_name_or_value(StaffRole, "Head Coach")
      is StaffRole.HEAD_COACH)
staff = mgr._restore_staff({"first_name": "A", "last_name": "B",
                            "role": "Head Coach"})
check("staff restore by enum value", staff is not None
      and staff.role is StaffRole.HEAD_COACH)

# ---- PlayerPotential: plain-data in new saves, legacy pickle loads ----
# Regression (Lane A beta blocker): pipeline_live weekly development
# sets player.potential_info = PlayerPotential(...) after simulate_day,
# _serialize_player copied it verbatim, and the data-only allowlist
# rejected player_development_system:PlayerPotential -- every save
# after a day advance failed. New saves carry a plain dict; the
# class-level allowlist entry exists only for legacy pickle decode.
from player_development_system import (PlayerPotential,
                                       PlayerDevelopmentEngine)
pot = PlayerPotential(skating_potential=91, work_ethic=77)
row = mgr._serialize_player(SimpleNamespace(
    id=11, full_name="Pot Test", potential=88, potential_info=pot))
check("potential_info serializes to plain dict, int potential untouched",
      isinstance(row["potential_info"], dict)
      and row["potential_info"]["skating_potential"] == 91
      and row["potential"] == 88)
check("serialized player row is data-only encodable",
      SNAP.decode_snapshot_local(SNAP.encode_snapshot(
          {"player": row}))["player"]["potential_info"]
      ["skating_potential"] == 91)
from game_classes import Player as _Player
_p = _Player("Pot", "Test", 20, PlayerPosition.CENTER)
_p.id = 11
_p.potential_info = pot
_p2 = mgr._restore_player(dict(mgr._serialize_player(_p)))
check("restore rebuilds PlayerPotential object (method consumers)",
      isinstance(_p2.potential_info, PlayerPotential)
      and _p2.potential_info.get_potential_for_attribute("skating") == 91)
legacy_pot = SNAP.decode_legacy_restricted(gzip.compress(pickle.dumps(
    {"player": {"potential_info": pot}})))
check("legacy pickle save with PlayerPotential still decodes",
      isinstance(legacy_pot["player"]["potential_info"], PlayerPotential)
      and legacy_pot["player"]["potential_info"].skating_potential == 91)
for _label, _fn in (
        ("encode PlayerDevelopmentEngine",
         lambda: SNAP.encode_snapshot({"x": PlayerDevelopmentEngine()})),
        ("legacy PlayerDevelopmentEngine",
         lambda: SNAP.decode_legacy_restricted(gzip.compress(
             pickle.dumps({"x": PlayerDevelopmentEngine()}))))):
    try:
        _fn()
        _raised = False
    except SNAP.SnapshotError:
        _raised = True
    check(f"allowlist is class-level, not module: {_label} rejected",
          _raised)
try:
    mgr._serialize_player(SimpleNamespace(id=12, potential_info=object()))
    _raised = False
except SLS.SaveSerializationError:
    _raised = True
check("bogus potential_info shape fails loud on serialize", _raised)

# ---- token strip fail-closed ----
save = {"league": {"teams": [
    {"team_name": "A", "mp_gm_token": "sekrit-a"},
    {"team_name": "B", "mp_gm_token": "sekrit-b",
     "nested": {"rejoin_token": "sekrit-c"}}]}}
stripped = SNAP.strip_mp_tokens(save)
check("strip_mp_tokens blanks nested credentials, host copy intact",
      stripped["league"]["teams"][0]["mp_gm_token"] == ""
      and stripped["league"]["teams"][1]["nested"]["rejoin_token"] == ""
      and save["league"]["teams"][0]["mp_gm_token"] == "sekrit-a")
try:
    SNAP.strip_mp_tokens(["not", "a", "dict"])
    raised = False
except SNAP.SnapshotError:
    raised = True
check("strip_mp_tokens malformed input raises (fail-closed)", raised)

# ---- discovery responder lineage ----
q = {"kind": AH.DISCOVERY_KIND_QUERY, "nonce": "n1"}
check("discovery: no lineage -> no reply",
      AH.discovery_reply(q, lineage_id="L1", host_epoch=1, tcp_port=1,
                         host_name="H", host_team_id="A",
                         game_started=True, secret="s") is None)
check("discovery: wrong lineage -> no reply",
      AH.discovery_reply(dict(q, lineage_id="OTHER"), lineage_id="L1",
                         host_epoch=1, tcp_port=1, host_name="H",
                         host_team_id="A", game_started=True,
                         secret="s") is None)
check("discovery: matching lineage -> signed reply",
      AH.discovery_reply(dict(q, lineage_id="L1"), lineage_id="L1",
                         host_epoch=1, tcp_port=1, host_name="H",
                         host_team_id="A", game_started=True,
                         secret="s") is not None)

# ---- MP trade/NTC responder auth ----
from multiplayer.net_host import MultiplayerHost, _Peer
from multiplayer import protocol as P
host = MultiplayerHost(lambda: (b"", "d", "l"), port=0, discovery=False)
host._send = lambda peer, mtype, body: True


def fake_peer(name, team):
    peer = _Peer.__new__(_Peer)
    peer.sock = None
    peer.addr = ("127.0.0.1", 1)
    peer.session_id = f"sess-{name}"
    peer.name = name
    peer.team_id = team
    peer.seq = 0
    peer.last_seen = 0
    import threading
    peer.send_lock = threading.Lock()
    peer.handshake_done = True
    peer.alive = True
    peer.rejoin_token = ""
    peer.last_state_request = 0
    peer.snapshot_formats = ["pd-snapshot-1"]
    peer.capabilities = []
    peer.async_warned = False
    host._peers[peer.session_id] = peer
    return peer


alice = fake_peer("Alice", "A")
bob = fake_peer("Bob", "B")
spec = fake_peer("Spec", None)
host.send_trade_offer(alice.session_id, "off1", "B", "Bob", {})
host._dispatch(bob, {"type": P.TRADE_RESPONSE, "offer_id": "off1",
                     "decision": "accept"})
host._dispatch(spec, {"type": P.TRADE_RESPONSE, "offer_id": "off1",
                      "decision": "accept"})
events = []
while not host.events.empty():
    events.append(host.events.get())
check("trade answer from wrong team/spectator rejected, prompt kept",
      not any(k == "trade_response" for k, _ in events)
      and "off1" in host._trade_responders
      and host.auth_rejections == 2, str(events))
host._dispatch(alice, {"type": P.TRADE_RESPONSE, "offer_id": "off1",
                       "decision": "accept"})
host._dispatch(alice, {"type": P.TRADE_RESPONSE, "offer_id": "off1",
                       "decision": "accept"})  # replay
events = []
while not host.events.empty():
    events.append(host.events.get())
check("trade answer from recipient accepted once, replay rejected",
      sum(1 for k, _ in events if k == "trade_response") == 1
      and events[0][1]["team_id"] == "A", str(events))

host.send_ntc_waiver_request(alice.session_id, "wv1", "9", "Star",
                             "NTC", "B", "trade")
host._dispatch(bob, {"type": P.NTC_WAIVER_ANSWER, "waiver_id": "wv1",
                     "player_id": "9", "choice": "ask"})
host._dispatch(alice, {"type": P.NTC_WAIVER_ANSWER, "waiver_id": "wv1",
                       "player_id": "9", "choice": "ask"})
events = []
while not host.events.empty():
    events.append(host.events.get())
check("NTC answer only from prompted manager",
      sum(1 for k, _ in events if k == "ntc_waiver_answer") == 1
      and [v for k, v in events if k == "ntc_waiver_answer"][0]["team_id"] == "A",
      str(events))

# ---- Tk/CTk import guard (subprocess, both blocked) ----
code = (
    "import sys\n"
    # find_spec, not find_module/load_module: the latter were removed\n"
    # in Python 3.12, so the old blocker silently blocked nothing and\n"
    # this check failed wherever Tk/CTk happened to be installed.\n"
    "class Blocker:\n"
    "    def find_spec(self, name, path=None, target=None):\n"
    "        if name.split('.')[0] in ('tkinter','customtkinter'):\n"
    "            raise ImportError('blocked '+name)\n"
    "        return None\n"
    "sys.meta_path.insert(0, Blocker())\n"
    "import save_load_system as s\n"
    "assert s.SAVE_UI_AVAILABLE is False, s._SAVE_UI_IMPORT_ERROR\n"
    "try:\n"
    "    s.SaveLoadView(None)\n"
    "    print('NO-RAISE')\n"
    "except RuntimeError as e:\n"
    "    print('VISIBLE:', e)\n"
    "print('CORE-OK', s.GameSaveManager is not None)\n")
r = subprocess.run([sys.executable, "-c", code], capture_output=True,
                   text=True, cwd=os.path.dirname(os.path.dirname(
                       os.path.abspath(__file__))))
check("save core imports without Tk/CTk; legacy view error visible",
      "CORE-OK True" in r.stdout and "VISIBLE:" in r.stdout,
      r.stdout + r.stderr)

# ---- full career: PDSS save/load, legacy migration, career shim,
#      invariant on advance, rollback, warnings, provider blob ----
try:
    from game_manager import GameManager
    g = GameManager()
    try:
        g.set_user_team("Toronto Maple Leafs")
    except Exception:
        g.user_team = g.league.teams[0]
    g.setup_new_game()
    g.user_team.mp_gm_token = "host-only-secret"
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "career.hm")
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ok_save = g.save_manager.save_game(path)
        out = buf.getvalue()
        blob = open(path, "rb").read()
        check("new save is PDSS envelope, not pickle",
              bool(ok_save) and SNAP.is_envelope(blob))
        check("no career SimpleNamespace.to_dict warning on save",
              "Could not save career data" not in out
              and "to_dict" not in out, out[-400:])
        fa_before = len(g.save_manager.create_save_data()["free_agents"])
        g2 = GameManager()
        ok_load = g2.save_manager.load_game(path, quiet=True)
        check("PDSS save/load roundtrip (teams + FA pool exact)",
              bool(ok_load) and len(g2.league.teams) == len(g.league.teams)
              and len(g2.save_manager.create_save_data()["free_agents"])
              == fa_before,
              f"load={ok_load} err={g2.save_manager._last_load_error}")

        # legacy gzip-pickle save of the same data still loads
        legacy_path = os.path.join(td, "legacy.hm")
        with open(legacy_path, "wb") as fh:
            fh.write(gzip.compress(pickle.dumps(
                g.save_manager.create_save_data())))
        g3 = GameManager()
        ok_legacy = g3.save_manager.load_game(legacy_path, quiet=True)
        check("legacy pickle save migrates via restricted unpickler",
              bool(ok_legacy)
              and len(g3.league.teams) == len(g.league.teams),
              g3.save_manager._last_load_error)

        # client-bound provider blob: no token anywhere
        provider = g.save_manager.state_provider_blob()
        check("state_provider_blob() strips tokens by default",
              b"host-only-secret" not in provider
              and SNAP.decode_snapshot_local(provider)["league"]["teams"])
        host_blob = g.save_manager.state_provider_blob(
            strip_mp_tokens=False)
        check("host blob keeps token for reservations",
              b"host-only-secret" in host_blob
              or "host-only-secret" in str(
                  SNAP.decode_snapshot_local(host_blob)))

        # partial restore: warnings surfaced
        sm = g2.save_manager
        real_restore = sm._restore_game_state

        def warn_restore(data):
            sm._restore_warnings = ["synthetic partial warning"]
            return True
        sm._restore_game_state = warn_restore
        ok_warn = sm.load_game(path, quiet=True)
        check("partial-restore warnings surfaced on load",
              bool(ok_warn)
              and sm._last_load_warnings == ["synthetic partial warning"])

        # failed restore rolls back to pre-load snapshot
        calls = []

        def fail_then_rollback(data):
            calls.append(data.get("user_team"))
            sm._restore_warnings = ["synthetic structural failure"]
            return len(calls) > 1  # first fails, rollback succeeds
        sm._restore_game_state = fail_then_rollback
        ok_fail = sm.load_game(path, quiet=True)
        check("failed restore rolls back + loud failure",
              ok_fail is False and len(calls) == 2
              and "previous game was restored" in sm._last_load_error,
              f"calls={calls} err={sm._last_load_error}")
        sm._restore_game_state = real_restore

    # invariant checker wired into live advance
    from qa_common import advance_days
    advance_days(g)
    check("invariant checker runs on live advance",
          isinstance(getattr(g, "_last_invariant_result", None), dict)
          and g._last_invariant_result.get("violations") == [],
          str(getattr(g, "_last_invariant_result", None))[:200])
except Exception as e:
    import traceback
    traceback.print_exc()
    check("full-career section", False, str(e))

print(f"\n{len(PASS)}/{len(PASS) + len(FAIL)} PASS"
      + (f"; FAIL: {FAIL}" if FAIL else ""))
sys.exit(1 if FAIL else 0)
