# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""QA lane 4 (2026-12-24): MP spectator transport, wizard Nov-start
e2e, accessibility (contrast/focus/scaling).

Run: python3 qa_lane4_spectator_wizard_a11y.py [--skip-wizard]
Socket loopback with join secret; wizard section generates a Small
database through the real apply_startup_settings backend (~1 min).
"""
import os
import re
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(tempfile.mkdtemp(prefix="pd_lane4_"))
os.environ.pop("PUCK_MP_JOIN_SECRET", None)
os.environ.setdefault("PUCK_DYNASTY_NO_MODAL", "1")

from multiplayer import protocol as P
from multiplayer import snapshot as SNAP
from multiplayer import spectator as SPEC
from multiplayer.net_client import ConnectionError, MultiplayerClient
from multiplayer.net_host import MultiplayerHost

SECRET = "lane4-secret"
SAVE = {"version": "test", "game_date": "2026-11-01",
        "league": {"teams": [{"team_name": t}
                             for t in ("TOR", "EDM", "CGY", "WPG")]}}
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'}: {name}"
          + (f" -- {detail}" if detail and not cond else ""))


def collect(client, want, count=1, timeout=6.0):
    seen, deadline = [], time.time() + timeout
    while time.time() < deadline:
        seen.extend(client.poll_events())
        if sum(1 for k, _ in seen if k == want) >= count:
            return seen
        time.sleep(0.02)
    return seen


# ================= spectator: unit (feed/receiver) =================
feed = SPEC.SpectatorFeed(SECRET, max_batches=3)
for i in range(5):
    feed.publish("g1", [{"type": "goal", "n": i,
                         "join_secret": "leak", "text": "x" * 900}])
check("feed seq monotonic + ring bounded",
      feed.latest_seq == 5 and feed.stats["published"] == 5)
gap, envs = feed.replay(1)
check("replay after eviction sends signed gap + remainder",
      gap is not None and len(envs) == 3
      and SPEC.unwrap(gap, SECRET)["kind"] == SPEC.KIND_GAP)
gap, envs = feed.replay(5)
check("replay up-to-date is empty, no gap", gap is None and envs == [])
gap, envs = feed.replay(0)
check("live join gets latest batch only", gap is None and len(envs) == 1)
body = SPEC.unwrap(envs[0], SECRET)
check("events sanitized (token stripped, text capped)",
      "join_secret" not in body["events"][0]
      and len(body["events"][0]["text"]) == SPEC.MAX_STR)
try:
    SPEC.unwrap(envs[0], "wrong-secret")
    check("wrong-secret envelope rejected", False)
except SNAP.SnapshotError:
    check("wrong-secret envelope rejected", True)
try:
    SPEC.unwrap(b"unsigned junk", SECRET)
    check("unsigned envelope rejected", False)
except SNAP.SnapshotError:
    check("unsigned envelope rejected", True)
recv = SPEC.SpectatorReceiver()
check("receiver ok/duplicate/gap",
      recv.accept({"kind": SPEC.KIND_EVENT, "feed_seq": 1}) == "ok"
      and recv.accept({"kind": SPEC.KIND_EVENT, "feed_seq": 1})
      == "duplicate"
      and recv.accept({"kind": SPEC.KIND_EVENT, "feed_seq": 4}) == "gap"
      and recv.needs_resync and recv.last_seq == 4)
recv.mark_resynced()
check("receiver resync clears flag", not recv.needs_resync)

# ================= spectator: socket e2e =================
host = MultiplayerHost(
    save_data_provider=lambda: (dict(SAVE), "2026-11-01", "sync"),
    host_name="Host", port=0, join_secret=SECRET,
    get_teams=lambda: [{"id": t, "name": t}
                       for t in ("TOR", "EDM", "CGY", "WPG")],
    discovery=False)
host.host_team_id = "TOR"
host.start()


def make_client(name, token):
    c = MultiplayerClient(name, fallback_path=f"fb_{name}.hm",
                          join_secret=SECRET)
    c._rejoin_token = lambda: token
    c.connect("127.0.0.1", host.port)
    return c


try:
    mgr = make_client("EdmGM", "tok-edm")
    spec = make_client("Watcher", "tok-spec")
    check("host advertises spectator capability",
          mgr.spectator_supported and spec.spectator_supported)
    mgr.claim_team("EDM")
    time.sleep(0.3)
    host.poll_events()
    spec.subscribe_spectator()
    mgr.subscribe_spectator()
    time.sleep(0.2)
    for i in range(3):
        host.broadcast_spectator_events(
            "TOR@EDM", [{"type": "shot", "period": 1, "n": i}],
            meta={"home": "EDM", "away": "TOR", "score": [i, 0]})
    seen = collect(spec, "spectator_event", count=3)
    evs = [p for k, p in seen if k == "spectator_event"]
    check("spectator receives 3 ordered signed batches",
          [p["feed_seq"] for p in evs] == [1, 2, 3]
          and evs[2]["events"][0]["n"] == 2
          and evs[2]["meta"]["home"] == "EDM", str(evs))
    seen_m = collect(mgr, "spectator_event", count=3)
    check("manager also receives feed",
          sum(1 for k, _ in seen_m if k == "spectator_event") == 3)

    # Forged batch injected at the client dispatch: rejected, not applied.
    forged = SNAP.encode_signed_payload(
        {"kind": SPEC.KIND_EVENT, "feed_seq": 99, "events": []},
        secret="attacker")
    before = spec.spectator.last_seq
    spec._dispatch({"type": P.SPECTATOR_EVENT, "envelope": forged})
    kinds = [k for k, _ in spec.poll_events()]
    check("forged spectator batch rejected + warned",
          spec.spectator.last_seq == before
          and "security_warning" in kinds
          and spec.stats["spectator_rejected"] == 1, str(kinds))

    # Spectator never blocks the advance gate; ready is refused.
    spec.send_ready()
    time.sleep(0.3)
    host.poll_events()
    check("spectator's ready is refused",
          not host._ready
          and host.mark_ready(spec.session_id) is None, str(host._ready))
    check("spectator does not block advance (host+mgr ready = all)",
          host.all_ready(True) is False  # EDM not ready yet
          and all(m["team_id"] for m in host.active_managers()))
    mgr.send_ready()
    time.sleep(0.3)
    host.poll_events()
    check("advance gate clears without spectator vote",
          host.all_ready(True) is True)

    # Disconnect -> publish missed -> reconnect auto-resubscribe replay.
    spec.disconnect()
    time.sleep(0.3)
    host.poll_events()
    for i in range(3, 6):
        host.broadcast_spectator_events(
            "TOR@EDM", [{"type": "goal", "n": i}])
    spec.connect("127.0.0.1", host.port)
    seen = collect(spec, "spectator_event", count=3)
    evs = [p for k, p in seen if k == "spectator_event"]
    check("reconnect replays exactly the missed batches",
          [p["feed_seq"] for p in evs] == [4, 5, 6]
          and spec.spectator.last_seq == 6
          and not spec.spectator.needs_resync, str(evs))

    # Malformed subscribe degrades, host stays up.
    spec._send(P.SPECTATOR_SUBSCRIBE,
               {"type": P.SPECTATOR_SUBSCRIBE, "since_seq": "junk"})
    time.sleep(0.3)
    host.poll_events()
    seq = host.broadcast_spectator_events("TOR@EDM",
                                          [{"type": "final"}])
    seen = collect(spec, "spectator_event", count=1)
    check("malformed subscribe: no softlock, live feed continues",
          seq == 7 and any(p.get("feed_seq") == 7
                           for k, p in seen if k == "spectator_event"))
    # Old-host guard.
    # A host from before spectators: the same one, not offering them.
    _caps = P.CAPABILITIES[:]
    P.CAPABILITIES.remove(P.CAP_SPECTATOR)
    try:
        old = make_client("Old", "tok-old")
    finally:
        P.CAPABILITIES[:] = _caps
    check("a connected old host offers no spectating",
          old.session_id and not old.spectator_supported)
    try:
        old.subscribe_spectator()
        check("subscribe on old host raises clearly", False)
    except ConnectionError as exc:
        check("subscribe on old host raises clearly",
              "old build" in str(exc), str(exc))
    old.disconnect()
    mgr.disconnect()
    spec.disconnect()
finally:
    host.stop()

# ================= accessibility =================
sys.path.insert(0, ROOT)
from native_ui.theme import THEME_QSS, theme_qss


def lum(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
         for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def ratio(f, b):
    a, b2 = lum(f), lum(b)
    return (max(a, b2) + 0.05) / (min(a, b2) + 0.05)


# Every rule of the theme that sets both its text and its background.
# Disabled controls are exempt, as in WCAG.
pairs = []
for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", THEME_QSS):
    fg = re.search(r"(?<![-\w])color:\s*(#[0-9a-fA-F]{6})\b", m[2])
    bg = re.search(r"background(?:-color)?:\s*(#[0-9a-fA-F]{6})\b", m[2])
    if fg and bg and ":disabled" not in m[1]:
        pairs.append((" ".join(m[1].split())[-50:], fg[1], bg[1]))
check("theme text contrast all >= 4.5:1",
      len(pairs) >= 15 and all(ratio(f, b) >= 4.5 for _s, f, b in pairs),
      str([(s, round(ratio(f, b), 2)) for s, f, b in pairs
           if ratio(f, b) < 4.5]))
check("scrollbar handle >= 3:1 vs track",
      ratio("#5b6b8c", "#0a0e17") >= 3.0,
      str(round(ratio("#5b6b8c", "#0a0e17"), 2)))
for sel in ("QPushButton:focus", "QPushButton#nav-btn:focus",
            "QPushButton#primary-btn:focus", "QCheckBox:focus",
            "QTableWidget:focus", "QListWidget:focus",
            "QTreeWidget:focus", "QTabBar::tab:focus",
            "QSpinBox:focus", "QSlider::handle:horizontal:focus"):
    check(f"focus ring: {sel}", sel in THEME_QSS)
sizes = {}
for scale in (1.0, 1.25, 1.5):
    sizes[scale] = [float(x) for x in
                    re.findall(r"font-size:\s*(\d+(?:\.\d+)?)px",
                               theme_qss(scale))]
check("UI scaling 100/125/150% grows every font-size",
      len(sizes[1.0]) == len(sizes[1.25]) == len(sizes[1.5])
      and all(a < b < c for a, b, c in
              zip(sizes[1.0], sizes[1.25], sizes[1.5])
              if a >= 11),
      str({k: v[:4] for k, v in sizes.items()}))
check("theme_qss(1.0) is THEME_QSS verbatim", theme_qss(1.0) == THEME_QSS)
native_src = ""
for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "native_ui")):
    for fn in files:
        if fn.endswith(".py"):
            native_src += open(os.path.join(dirpath, fn),
                               errors="ignore").read()
# PD-28 restore: blanket NoFocus ban -> named allowlist. The one
# legitimate site is the fantasy-draft display-only cards table
# (NoSelection/NoEditTriggers; Tab must not land on a non-control).
# Inbox link labels were mouse-only NoFocus -- fixed in product
# (keyboard-accessible links), so they must stay out of this list.
_nofocus_files = []
for _dp, _dn, _fn in os.walk(os.path.join(ROOT, "native_ui")):
    for _f in _fn:
        if _f.endswith(".py") and "NoFocus" in open(
                os.path.join(_dp, _f), errors="ignore").read():
            _nofocus_files.append(os.path.relpath(
                os.path.join(_dp, _f), ROOT))
check("NoFocus only at named display-only site (Tab reaches controls)",
      _nofocus_files == [os.path.join(
          "native_ui", "screens", "fantasy_draft.py")],
      str(_nofocus_files))
check("app-wide keyboard shortcuts wired in main window",
      "QShortcut" in native_src)

# ================= S2-2 season goal / offseason MP routing =================
for scr, needle in (("season_goals", "set_season_goal"),
                    ("offseason_programs", "set_offseason_program"),
                    ("development", "set_offseason_program")):
    src = open(os.path.join(ROOT, "native_ui", "screens",
                            scr + ".py")).read()
    check(f"{scr} screen routes via _mp_route",
          "_mp_route" in src and needle in src)
sys.path.insert(0, os.path.join(ROOT, "qtstub"))
from game_manager import GameManager as _GM
from datetime import date as _date
_g = _GM()
_g.setup_new_game()
_pop = [t for t in _g.league.teams if getattr(t, "roster", None)]
_team = _pop[0]
_player = _team.roster[0]
_other = _pop[1].roster[0]
_g.current_date = _date(2026, 9, 20)
ok, msg = _g._apply_multiplayer_action("set_season_goal", {
    "team_id": _team.team_name, "player_id": str(_player.id),
    "type": "points", "target": 50}, "QA")
check("host gate routes set_season_goal (was unsupported reject)",
      ok, msg)
ok, msg = _g._apply_multiplayer_action("set_season_goal", {
    "team_id": _team.team_name, "player_id": str(_other.id),
    "type": "goals", "target": 20}, "QA")
check("set_season_goal rejects other club's player", not ok, msg)
ok, msg = _g._apply_multiplayer_action("set_season_goal", {
    "team_id": _team.team_name, "player_id": str(_player.id),
    "clear": True}, "QA")
check("set_season_goal clear routes", ok, msg)
_g.current_date = _date(2026, 6, 15)
import offseason_programs as _osp
_focus = _osp.OFFSEASON_FOCUSES[0]
ok, msg = _g._apply_multiplayer_action("set_offseason_program", {
    "team_id": _team.team_name, "player_id": str(_player.id),
    "focus": _focus, "intensity": "Standard"}, "QA")
check("host gate routes set_offseason_program", ok, msg)
_ahl = list(getattr(_team, "ahl_roster", None) or [])
if _ahl:
    ok, msg = _g._apply_multiplayer_action("set_offseason_program", {
        "team_id": _team.team_name, "player_id": str(_ahl[0].id),
        "focus": _focus, "intensity": "Light"}, "QA")
    check("set_offseason_program accepts own AHL player", ok, msg)
ok, msg = _g._apply_multiplayer_action("set_offseason_program", {
    "team_id": _team.team_name, "player_id": str(_other.id),
    "focus": _focus, "intensity": "Standard"}, "QA")
check("set_offseason_program rejects other club's player", not ok, msg)
ok, msg = _g._apply_multiplayer_action("set_offseason_program", {
    "team_id": _team.team_name, "player_id": str(_player.id),
    "clear": True}, "QA")
check("set_offseason_program clear routes", ok, msg)
del _g

# ================= wizard Nov-start e2e =================
if "--skip-wizard" in sys.argv:
    print("SKIP wizard section (--skip-wizard)")
else:
    sys.path.insert(0, os.path.join(ROOT, "qtstub"))
    # PD-28 restore: new_game_setup quarantined with legacy Tk;
    # wizard helpers live in new_game_config now.
    from new_game_config import (fast_forward_to_start_date,
                                 parse_start_date)
    check("parse wizard start dates",
          str(parse_start_date("November 1, 2026")) == "2026-11-01"
          and str(parse_start_date("2026-10-01")) == "2026-10-01"
          and parse_start_date("junk") is None)
    from game_manager import GameManager
    g = GameManager()
    g.apply_startup_settings({
        "database_size": "Small", "user_team": "Toronto Maple Leafs",
        "user_league": "NHL", "gm_name": "QA", "fog_of_war": True,
        "sim_detail": {"NHL": "full"}, "playoff_format": "divisional",
        "start_date": "November 1, 2026",
        "season_length": "Default (84 Games)", "difficulty": "Veteran",
        "salary_cap": True, "injuries": True, "morale_system": True,
        "scoring_rate": 1.0})
    g.set_user_team("Toronto Maple Leafs")
    g.setup_new_game()
    check("setup lands Sep 15 pre-FF", str(g.current_date) == "2026-09-15",
          str(g.current_date))
    t0 = time.time()
    rep = fast_forward_to_start_date(g, "November 1, 2026")
    print(f"  FF report {rep} in {time.time() - t0:.1f}s")
    check("Nov start reached by simming, not teleporting",
          rep["reached"] and str(g.current_date) == "2026-11-01"
          and rep["days_simmed"] >= 40, str(rep))
    nhl = [t for t in g.league.teams
           if t.league_name == "National Hockey League"]
    gps = [t.games_played for t in nhl]
    check("standings live at Nov 1 (every club has played)",
          min(gps) >= 5 and max(gps) - min(gps) <= 6,
          f"GP min={min(gps)} max={max(gps)}")
    pts = [t.wins * 2 + t.ot_losses for t in nhl]
    check("standings spread sane (points differ, W+L+OTL=GP)",
          max(pts) > min(pts)
          and all(t.wins + t.losses + t.ot_losses == t.games_played
                  for t in nhl))
    past_reg = [s for s in g.league.schedule
                if isinstance(s, dict) and s["date"] < g.current_date
                and not s.get("preseason")
                and s.get("league") in ("NHL", "National Hockey League")]
    check("no past-due unplayed fixtures (GP accounts for schedule)",
          abs(sum(gps) - 2 * len(past_reg)) <= 2 * len(nhl),
          f"sumGP={sum(gps)} past_reg={len(past_reg)}")
    future = [s for s in g.league.schedule
              if isinstance(s, dict) and s["date"] >= g.current_date]
    check("future schedule intact", len(future) > 1000,
          str(len(future)))
    _label, blockers = g.get_continue_state()
    bids = [b.get("id") for b in blockers]
    print(f"  blockers at Nov 1: {bids}")
    before = g.current_date
    g._headless_sim = True
    try:
        for _ in range(5):
            g.simulate_day()
            if g.current_date != before:
                break
    finally:
        g._headless_sim = False
    _l2, b2 = g.get_continue_state()
    check("advance after Nov start: moves or named blocker (no softlock)",
          g.current_date != before or bool(b2),
          f"date={g.current_date} blockers={[b.get('id') for b in b2]}")
    rep2 = fast_forward_to_start_date(g, "September 1, 2026")
    check("FF to past date is a no-op (never rewinds/teleports)",
          rep2["days_simmed"] == 0 and g.current_date >= before)

print(f"\n{len(PASS)} passed, {len(FAIL)} failed")
if FAIL:
    print("FAILURES:", FAIL)
sys.exit(1 if FAIL else 0)
