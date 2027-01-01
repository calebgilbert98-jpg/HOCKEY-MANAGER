"""QA for visualizer_engine.py (Slice B).  Run: python3 qa_visualizer_engine.py

Synthetic authoritative stream in simulation.py's exact event shapes
(corner-origin sim coords, Player-like objects, skate snapshots with
on_ice_home/on_ice_away/possession_player/jobs/phases).  Covers
carrier-on-ice sync, determinism, full-game scrub/rewind, pause/speed/
next-big-moment, accel/turning limits, pass/shot/rebound/save/hit/
block/faceoff/line-change/goalie, and PP umbrella / PK box / forecheck /
breakout formation slots.
"""
import copy
import math
import sys
import time

from visualizer_engine import (
    VisualizerEngine, formation_slots, assign_formation,
    sim_to_center, center_to_sim, to_rink_geometry, clamp_boards,
)

FAILURES = []
CHECKS = [0]


def check(name, cond, detail=""):
    CHECKS[0] += 1
    if cond:
        print("PASS  %s" % name)
    else:
        FAILURES.append(name)
        print("FAIL  %s  %s" % (name, detail))


class P:
    """Player-like object (id / primary_position / team_name / names)."""
    def __init__(self, pid, pos, team):
        self.id = pid
        self.primary_position = pos
        self.team_name = team
        self.full_name = "Player %d" % pid
        self.jersey_number = pid


HOME, AWAY = "Home HC", "Away HC"
PLAYERS = {}
for pid, pos in [(1, "CENTER"), (2, "LEFT_WING"), (3, "RIGHT_WING"),
                 (4, "LEFT_DEFENSE"), (5, "RIGHT_DEFENSE"), (6, "GOALIE"),
                 (7, "LEFT_WING"), (8, "RIGHT_WING")]:
    PLAYERS[pid] = P(pid, pos, HOME)
for pid, pos in [(11, "CENTER"), (12, "LEFT_WING"), (13, "RIGHT_WING"),
                 (14, "LEFT_DEFENSE"), (15, "RIGHT_DEFENSE"), (16, "GOALIE"),
                 (17, "CENTER")]:
    PLAYERS[pid] = P(pid, pos, AWAY)


def ev(t, etype, **kw):
    base = {"type": etype, "t": float(t), "period": 1,
            "clock": 1200.0 - t, "elapsed": float(t),
            "home_score": kw.pop("home_score", 0),
            "away_score": kw.pop("away_score", 0)}
    base.update(kw)
    return base


def skate(t, carrier, puck, home_ids=(1, 2, 3, 4, 5),
           away_ids=(11, 12, 13, 14, 15), phases=None, shift=0, **kw):
    pos = {}
    home_xy = {1: (100, 42), 2: (92, 25), 3: (92, 60), 4: (78, 32),
               5: (78, 53), 6: (11, 42), 7: (95, 20), 8: (95, 65)}
    away_xy = {11: (104, 42), 12: (108, 25), 13: (108, 60), 14: (122, 32),
               15: (122, 53), 16: (189, 42), 17: (112, 42)}
    for pid in list(home_ids) + [6]:
        x, y = home_xy[pid]
        pos[pid] = (x + shift, y)
    for pid in list(away_ids) + ([16] if 16 not in away_ids else []):
        if pid == 16 and len(away_ids) >= 6:
            continue  # goalie pulled: no goalie in the snapshot
        x, y = away_xy[pid]
        pos[pid] = (x + shift, y)
    return ev(t, "skate", positions=pos, puck=puck,
              possession_player=carrier,
              on_ice_home=list(home_ids), on_ice_away=list(away_ids),
              jobs={carrier: "carrier"} if carrier else {},
              phases=phases or {HOME: "nz_play", AWAY: "nz_play"}, **kw)


def build_events():
    return [
        ev(0, "game_start", home_team=HOME, away_team=AWAY),
        ev(0, "period_start", period=1),
        skate(0, None, (100, 42)),
        ev(0, "faceoff", winner_team=HOME, winner_player=PLAYERS[1],
           home_center=PLAYERS[1], away_center=PLAYERS[11],
           zone="neutral_zone", outcome="clean_win",
           faceoff_x=100.0, faceoff_y=42.5),
        skate(2, 1, (112, 42), shift=12),
        ev(8, "pass", passer=PLAYERS[1], receiver=PLAYERS[2],
           passer_pos=(112, 42), receiver_pos=(150, 25), completed=True,
           interceptor=None, attacking_team=HOME, kind="cycle"),
        skate(11, 2, (152, 28), shift=30),
        ev(14, "shot", shooter=PLAYERS[2], passer=PLAYERS[1],
           attacking_team=HOME, defending_team=AWAY,
           shot_type="wrist_shot", location="left_circle",
           shooter_pos=(155, 30)),
        ev(15, "save", goalie=PLAYERS[16], shooter=PLAYERS[2],
           defending_team=AWAY, shot_type="wrist_shot", impact="big",
           story=True),
        skate(18, None, (175, 18), shift=35),
        ev(20, "battle", player_a=PLAYERS[2], player_b=PLAYERS[13],
           winner=PLAYERS[2], puck_spot=(172, 20), winner_team=HOME),
        ev(24, "hit", hitting_player=PLAYERS[13], target_player=PLAYERS[2],
           hit_type="body_check", result="turnover_caused", impact="big"),
        # Carrier transiently omitted from the authoritative unit list:
        skate(28, 13, (160, 55), away_ids=(11, 12, 14, 15), shift=20),
        skate(30, 13, (150, 50), shift=15),
        ev(32, "blocked_shot", shooter=PLAYERS[12], blocker=PLAYERS[4],
           attacking_team=AWAY, defending_team=HOME,
           shooter_pos=(60, 40)),
        ev(36, "missed_shot", shooter=PLAYERS[3], attacking_team=HOME,
           shot_type="slap_shot", location="point", shooter_pos=(160, 60)),
        ev(40, "penalty", player=PLAYERS[14], team=AWAY, minutes=2,
           infraction="Tripping"),
        skate(41, 1, (150, 42), away_ids=(11, 12, 13, 15), shift=25,
              phases={HOME: "pp_setup", AWAY: "pk_coverage"}),
        ev(50, "goalie_pulled", team=AWAY),
        skate(52, 1, (140, 42), away_ids=(11, 12, 13, 14, 15, 17),
              shift=10),
        ev(60, "shot", shooter=PLAYERS[1], passer=None,
           attacking_team=HOME, defending_team=AWAY,
           shot_type="wrist_shot", location="low_slot",
           shooter_pos=(170, 42)),
        ev(61, "goal", scoring_team=HOME, shooter=PLAYERS[1], assists=[],
           shot_type="wrist_shot", location="low_slot", empty_net=True,
           home_score=1),
        ev(65, "faceoff", winner_team=AWAY, winner_player=PLAYERS[11],
           home_center=PLAYERS[1], away_center=PLAYERS[11],
           zone="neutral_zone", outcome="dirty_win",
           faceoff_x=100.0, faceoff_y=42.5, home_score=1),
        # Line change derived from the unit diff (2,3 -> 7,8):
        skate(70, 1, (110, 42), home_ids=(1, 7, 8, 4, 5), home_score=1),
        ev(85, "period_end", period=1, home_score=1),
        ev(90, "game_end", winner=HOME, home_score=1),
    ]


def make_engine(events=None):
    eng = VisualizerEngine(HOME, AWAY)
    eng.register_roster("home", [PLAYERS[i] for i in range(1, 9)])
    eng.register_roster("away", [PLAYERS[i] for i in range(11, 18)])
    eng.load_events(events if events is not None else build_events())
    return eng


def main():
    # ---- adapter / geometry -------------------------------------------
    check("adapter sim->center", sim_to_center(189, 42.5) == (89.0, 0.0))
    check("adapter roundtrip",
          center_to_sim(*sim_to_center(31, 64.5)) == (31.0, 64.5))
    check("adapter corner origin",
          to_rink_geometry((89, 0), origin="corner") == (189.0, 42.5))
    cx, cy = clamp_boards(99, 42)
    check("boards clamp corner", cx <= 98.5 and cy <= 41.0 and
          math.hypot(cx - 72, cy - 14.5) <= 26.6, (cx, cy))

    # ---- formation slots ------------------------------------------------
    pp = formation_slots("pp_umbrella", "home", puck=(70, -10), count=5)
    check("PP umbrella slots", set(pp) == {"qb", "flank_left",
          "flank_right", "bumper", "net_front"}, pp)
    check("PP umbrella geometry",
          pp["qb"][0] < pp["flank_left"][0] < pp["net_front"][0] and
          abs(pp["bumper"][1]) < 5, pp)
    pk = formation_slots("pk_box", "away", puck=(70, 0), count=4)
    check("PK box slots", len(pk) == 4 and
          pk["pk_low_left"][0] > pk["pk_high_left"][0], pk)  # low D nearer own net (+89)
    fc = formation_slots("forecheck_212", "home", puck=(75, -20), count=5)
    check("forecheck F1 pressures puck",
          math.hypot(fc["f1"][0] - 75, fc["f1"][1] + 20) < 8 and
          fc["d_left"][0] < fc["f3"][0] < fc["f1"][0], fc)
    bo = formation_slots("breakout", "home", puck=(-80, -15), count=5)
    check("breakout shape", bo["d_retriever"][0] < -89 and
          abs(bo["wing_strong"][1]) > 20 and
          bo["c_support"][0] > bo["d_partner"][0], bo)
    assigned = assign_formation(
        [(1, "C", 55, 0), (2, "LW", 49, -20), (3, "RW", 49, 20),
         (4, "LD", 31, -12), (5, "RD", 31, 12)], pp)
    check("formation assignment roles",
          assigned[4][0] == "qb" and assigned[1][0] in
          ("bumper", "net_front"), assigned)

    eng = make_engine()
    check("duration", eng.duration == 90.0, eng.duration)

    # ---- faceoff / carrier sync -----------------------------------------
    f0 = eng.frame_at(0)
    check("faceoff puck at dot", f0.puck.mode == "faceoff" and
          abs(f0.puck.x) < 0.1 and abs(f0.puck.y) < 0.1, f0.puck)
    check("faceoff carrier on ice", f0.carrier_id == 1 and
          1 in f0.on_ice_home, (f0.carrier_id, f0.on_ice_home))
    sync_bad = []
    for i in range(0, 901):
        t = i / 10.0
        f = eng.frame_at(t)
        if f.carrier_id is not None:
            on = set(f.on_ice_home) | set(f.on_ice_away) | \
                {f.goalie_home, f.goalie_away}
            frame_on = {p.pid for p in f.players if p.on_ice}
            if f.carrier_id not in on or f.carrier_id not in frame_on:
                sync_bad.append((t, f.carrier_id))
        for p in f.players:
            if abs(p.x) > 100 or abs(p.y) > 42.5:
                sync_bad.append((t, "boards", p.pid, p.x, p.y))
        if abs(f.puck.x) > 100.5 or abs(f.puck.y) > 43:
            sync_bad.append((t, "puck boards", f.puck))
        if f.puck.mode == "carrier":
            c = f.player(f.puck.carrier_id)
            if c is None or math.hypot(f.puck.x - c.x, f.puck.y - c.y) > 3:
                sync_bad.append((t, "puck not on stick"))
    check("carrier-on-ice sync + boards (0..90s @0.1)", not sync_bad,
          sync_bad[:5])
    f28 = eng.frame_at(28)
    check("omitted carrier force-synced on ice",
          f28.carrier_id == 13 and 13 in f28.on_ice_away,
          (f28.carrier_id, f28.on_ice_away))

    # ---- pass / shot / save / rebound ------------------------------------
    fp = eng.frame_at(8.2)
    check("pass flight", fp.puck.mode == "flight" and
          fp.puck.flight_kind == "pass" and fp.carrier_id is None, fp.puck)
    fp2 = eng.frame_at(10.5)
    check("pass arrival carrier", fp2.carrier_id == 2, fp2.carrier_id)
    fs = eng.frame_at(14.15)
    check("shot flight toward net", fs.puck.flight_kind == "shot" and
          fs.puck.vx > 0, fs.puck)
    fr = eng.frame_at(16.0)
    check("save rebound loose", fr.puck.mode in ("flight", "loose") and
          fr.puck.x > 55, fr.puck)
    check("save cue", any(c.kind == "save" for c in
          eng.frame_at(15.2).cues))
    fb = eng.frame_at(20.8)
    check("battle winner carrier", fb.carrier_id == 2, fb.carrier_id)
    fh = eng.frame_at(24.3)
    check("hit turnover carrier + knockdown",
          fh.carrier_id == 13 and fh.player(2).state == "knocked_down",
          (fh.carrier_id, fh.player(2).state))
    fblk = eng.frame_at(33.5)
    check("block deflects loose", fblk.puck.mode in ("flight", "loose")
          and any(c.kind == "block" for c in eng.frame_at(32.6).cues),
          fblk.puck)
    fmiss = eng.frame_at(37.5)
    check("miss goes loose wide", fmiss.puck.mode in ("flight", "loose")
          and abs(fmiss.puck.y) > 3, fmiss.puck)

    # ---- penalty / PP-PK manpower / goalie pull ---------------------------
    fpp = eng.frame_at(45)
    check("penalty manpower 5v4", len(fpp.on_ice_home) == 5 and
          len(fpp.on_ice_away) == 4 and
          fpp.player(14).state == "penalty_box",
          (fpp.on_ice_home, fpp.on_ice_away))
    check("phases carried", dict(fpp.phases) == {"home": "pp_setup",
          "away": "pk_coverage"}, fpp.phases)
    fen = eng.frame_at(55)
    check("goalie pulled 6 skaters", fen.goalie_pulled_away and
          len(fen.on_ice_away) == 6, (fen.goalie_pulled_away,
                                       fen.on_ice_away))

    # ---- goal -------------------------------------------------------------
    check("score before goal", eng.frame_at(60.5).home_score == 0)
    fg = eng.frame_at(63)
    check("goal score + puck in net", fg.home_score == 1 and
          fg.puck.mode == "dead" and fg.puck.x > 88, (fg.home_score,
                                                       fg.puck))
    check("goal cue", any(c.kind == "goal" for c in fg.cues))

    # ---- line change --------------------------------------------------------
    flc = eng.frame_at(70.3)
    entering, departing = flc.player(7), flc.player(2)
    check("line change entering from bench",
          7 in flc.on_ice_home and entering.state == "changing_on" and
          entering.y < -25, (entering.state, entering.y))
    check("line change departing to bench",
          2 not in flc.on_ice_home and departing is not None and
          departing.state == "changing_off" and not departing.on_ice,
          departing)
    flc2 = eng.frame_at(78)
    check("line change completed", flc2.player(7).y > -25 and
          (flc2.player(2) is None or flc2.player(2).state == "bench"),
          flc2.player(7))

    # ---- determinism / scrub ------------------------------------------------
    eng2 = make_engine(copy.deepcopy(build_events()))
    samples = [0, 3.7, 8.2, 14.15, 24.3, 41, 55, 63, 70.3, 89.9]
    check("determinism across rebuilds",
          all(eng.frame_at(t).to_dict() == eng2.frame_at(t).to_dict()
              for t in samples))
    a = eng.frame_at(50).to_dict()
    eng.frame_at(5)
    eng.frame_at(88)
    check("scrub rewind/replay identical", eng.frame_at(50).to_dict() == a)
    eng.scrub_fraction(0.5)
    check("scrub fraction = frame_at(duration/2)",
          eng.current_frame().to_dict() ==
          eng.frame_at(eng.duration / 2).to_dict())
    eng.rewind(10)
    check("rewind 10s", abs(eng.playhead - 35.0) < 1e-9, eng.playhead)
    live = VisualizerEngine(HOME, AWAY)
    live.register_roster("home", [PLAYERS[i] for i in range(1, 9)])
    live.register_roster("away", [PLAYERS[i] for i in range(11, 18)])
    for e in build_events():
        live.feed(e)
    check("live feed == recorded load",
          live.frame_at(63).to_dict() == eng.frame_at(63).to_dict())

    # ---- pause / speed / next big moment -------------------------------------
    eng.seek(0)
    eng.play()
    eng.advance(1.0)   # 1 wall s * GAME_RATE 4 * speed 1
    check("play advance", abs(eng.playhead - 4.0) < 1e-9, eng.playhead)
    eng.pause()
    eng.advance(5.0)
    check("pause holds", abs(eng.playhead - 4.0) < 1e-9, eng.playhead)
    eng.set_speed(2.0)
    eng.play()
    eng.advance(0.5)
    check("speed 2x", abs(eng.playhead - 8.0) < 1e-9, eng.playhead)
    eng.seek(0)
    m1 = eng.jump_to_next_big_moment(lead_in=6.0)
    check("next big moment = big save w/ lead-in",
          m1 is not None and m1.type == "save" and
          abs(eng.playhead - 9.0) < 1e-9, (m1, eng.playhead))
    m2 = eng.jump_to_next_big_moment(lead_in=6.0)
    check("next big moment again = penalty",
          m2 is not None and m2.type == "penalty" and
          abs(eng.playhead - 34.0) < 1e-9, (m2, eng.playhead))
    m3 = eng.jump_to_next_big_moment(lead_in=6.0)
    check("next big moment again = goal",
          m3 is not None and m3.type == "goal" and
          abs(eng.playhead - 55.0) < 1e-9, (m3, eng.playhead))
    check("big moments list", [m.type for m in eng.big_moments()] ==
          ["save", "penalty", "goal"], eng.big_moments())

    # ---- accel / turning / speed caps -----------------------------------------
    prev, max_dv, max_turn, max_speed = {}, 0.0, 0.0, 0.0
    dt = VisualizerEngine.DT
    for i in range(int(5 / dt), int(30 / dt)):
        f = eng.frame_at(i * dt)
        for p in f.players:
            max_speed = max(max_speed, p.speed)
            if p.pid in prev:
                pvx, pvy, ph, ps = prev[p.pid]
                max_dv = max(max_dv, math.hypot(p.vx - pvx, p.vy - pvy))
                if ps > 3 and p.speed > 3:
                    d = abs((p.heading - ph + math.pi) %
                            (2 * math.pi) - math.pi)
                    max_turn = max(max_turn, d)
            prev[p.pid] = (p.vx, p.vy, p.heading, p.speed)
    check("accel cap", max_dv <= VisualizerEngine.DECEL * dt + 0.05,
          max_dv)
    check("turning cap", max_turn < 0.4, max_turn)
    check("speed cap", max_speed <= VisualizerEngine.BURST_SPEED * 1.05,
          max_speed)

    # ---- explicit line_change / rebound / unknown ----------------------------
    eng3 = make_engine(build_events()[:4])
    eng3.feed(ev(5, "line_change", team=HOME, players_off=[2],
                 players_on=[7]))
    eng3.feed(ev(6, "rebound", attacking_team=HOME))
    eng3.feed(ev(7, "some_future_event", text="hello"))
    f3 = eng3.frame_at(7)
    check("explicit line_change/rebound/unknown tolerated",
          7 in f3.on_ice_home and 2 not in f3.on_ice_home, f3.on_ice_home)

    # ---- full-game scrub -------------------------------------------------------
    full = make_engine([ev(0, "game_start", home_team=HOME, away_team=AWAY),
                        skate(0, 1, (100, 42)),
                        skate(1800, 11, (100, 42)),
                        ev(3600, "game_end", winner=HOME)])
    # CPU time, not wall: shared-CPU VM wall inflates ~5x under
    # contention (beta4: 32.5s wall / 6.35s CPU); perf lanes judge CPU.
    t0 = time.process_time()
    fend = full.frame_at(3600)
    build_s = time.process_time() - t0
    fmid = full.frame_at(1800)
    check("full-game scrub end/mid/start",
          fend.t == 3600 and fmid.carrier_id == 11 and
          full.frame_at(0).carrier_id == 1,
          (fend.t, fmid.carrier_id))
    check("full-game checkpoint build time", build_s < 10.0,
          "%.2fs" % build_s)
    print("INFO  full-game frame_at(3600) build: %.2fs" % build_s)

    print("\n%d checks, %d failures" % (CHECKS[0], len(FAILURES)))
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
