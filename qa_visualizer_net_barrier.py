"""Net-as-fixed-barrier QA: swept CCD for puck + players.

Run: python3 qa_visualizer_net_barrier.py
"""
import math
import sys

from visualizer_engine import (
    GOAL_X_FT, NET_DEPTH_FT, NET_HALF_WIDTH_FT, PLAYER_RADIUS_FT,
    PUCK_RADIUS_FT, _net_sign_at, _net_top_z, _sweep_net_player,
    _sweep_net_puck,
)

FAIL = []
CHECKS = [0]


def check(name, cond, detail=""):
    CHECKS[0] += 1
    if not cond:
        FAIL.append(f"{name}: {detail}")


def sim_puck(x, y, z, vx, vy, vz, steps=240, exit_ok=False, gravity=0.0):
    """Step the swept collider; return (path, hits, violations)."""
    dt = 1.0 / 60.0
    path = [(x, y, z)]
    hits = []
    violations = []
    def is_inside(px, py, pz):
        return _net_sign_at(px, py) is not None and \
            pz < _net_top_z(abs(px))
    was_inside = is_inside(x, y, z)
    for _ in range(steps):
        vz -= gravity * dt
        nx, ny, nz = x + vx * dt, y + vy * dt, max(0.0, z + vz * dt)
        x, y, z, vx, vy, vz, hit = _sweep_net_puck(
            x, y, z, nx, ny, nz, vx, vy, vz, exit_ok=exit_ok, dt=dt)
        if hit:
            hits.append(hit)
        inside = is_inside(x, y, z)
        if inside and not was_inside:
            px, py, pz = path[-1]
            # Entry must cross the goal-line plane through clean mouth.
            s = 1.0 if x > 0 else -1.0
            if (px * s - GOAL_X_FT) * (x * s - GOAL_X_FT) > 0:
                violations.append(f"entered not via front plane {path[-1]}->{x,y,z}")
            elif abs(py) > NET_HALF_WIDTH_FT or pz > 4.0:
                violations.append(f"entered outside mouth {path[-1]}")
        if inside and z > _net_top_z(abs(x)) + PUCK_RADIUS_FT + 0.05:
            violations.append(f"above top netting inside {(x,y,z)}")
        if inside and abs(x) > GOAL_X_FT + NET_DEPTH_FT - PUCK_RADIUS_FT + 0.01:
            violations.append(f"through back netting {(x,y,z)}")
        was_inside = inside
        path.append((x, y, z))
        if abs(x) > 98.0 or abs(y) > 42.0:
            break
    return path, hits, violations, (vx, vy, vz)


def main():
    total_violations = []
    # 1. Shots from all angles/speeds/heights at both nets: no tunneling,
    #    entry only through clean mouth.
    shots = 0
    for s in (1.0, -1.0):
        for speed in (20.0, 45.0, 72.0, 100.0, 140.0):
            for ang_deg in range(-70, 71, 10):
                for z0 in (0.2, 2.0, 3.8, 4.6):
                    ang = math.radians(ang_deg)
                    x = s * (GOAL_X_FT - 25.0)
                    y = -math.tan(ang) * 25.0 * 0.6
                    vx = s * speed * math.cos(ang)
                    vy = speed * math.sin(ang) * 0.6
                    _p, _h, viol, _v = sim_puck(x, y, z0, vx, vy, 0.0)
                    shots += 1
                    total_violations += viol
    check("all-angle shots no tunneling", not total_violations,
          "; ".join(total_violations[:5]))

    # 2. Side / back / top attacks never enter.
    for s in (1.0, -1.0):
        for label, args in (
            ("side+", (s * 91.0, 12.0, 1.0, 0.0, -90.0, 0.0)),
            ("side-", (s * 91.0, -12.0, 1.0, 0.0, 90.0, 0.0)),
            ("back", (s * 98.0, 0.0, 1.0, -s * 110.0, 0.0, 0.0)),
            ("back-angle", (s * 97.0, 6.0, 2.0, -s * 80.0, -40.0, 0.0)),
            ("top", (s * 91.0, 0.0, 9.0, 0.0, 0.0, -30.0)),
        ):
            path, hits, viol, _v = sim_puck(*args, gravity=32.0)
            entered = any(_net_sign_at(px, py) is not None
                          and pz < _net_top_z(abs(px))
                          for px, py, pz in path[1:])
            check(f"{label} net s={s} rejected", not entered and not viol,
                  f"hits={hits} end={path[-1]}")

    # 3. Clean mouth entry accepted + contained + caught (both nets,
    #    incl. empty-net 6v5: geometry identical with no goalie).
    for s in (1.0, -1.0):
        path, hits, viol, vel = sim_puck(
            s * 75.0, 0.5, 2.0, s * 72.0, 0.0, 0.0, exit_ok=False)
        end = path[-1]
        check(f"goal entry s={s}", _net_sign_at(end[0], end[1]) == s
              and not viol, f"end={end} hits={hits}")
        check(f"net catches puck s={s}",
              math.hypot(vel[0], vel[1]) < 12.0, f"vel={vel}")
        # Scored puck cannot leak back out the front.
        path2, _h, viol2, _v = sim_puck(
            end[0], end[1], end[2], -s * 30.0, 0.0, 0.0,
            steps=120, exit_ok=False)
        check(f"scored puck stays in s={s}",
              _net_sign_at(path2[-1][0], path2[-1][1]) == s and not viol2,
              f"end={path2[-1]}")
        # Rebound/wraparound exit through mouth allowed when exit_ok.
        path3, _h, viol3, _v = sim_puck(
            s * 91.0, 0.0, 1.0, -s * 25.0, 0.0, 0.0,
            steps=120, exit_ok=True)
        check(f"mouth exit when exit_ok s={s}",
              _net_sign_at(path3[-1][0], path3[-1][1]) is None
              and not viol3, f"end={path3[-1]}")

    # 4. Post + crossbar deflect, never enter.
    for s in (1.0, -1.0):
        for py in (-3.1, 3.1):
            path, hits, viol, vel = sim_puck(
                s * 70.0, py, 2.0, s * 100.0, 0.0, 0.0)
            check(f"post deflect s={s} y={py}",
                  "post" in hits and vel[0] * s < 0 and not viol,
                  f"hits={hits} vel={vel}")
        path, hits, viol, vel = sim_puck(
            s * 70.0, 0.0, 4.1, s * 100.0, 0.0, 0.0)
        check(f"crossbar deflect s={s}",
              "crossbar" in hits and vel[0] * s < 0 and not viol,
              f"hits={hits} vel={vel}")
        # Over the bar cleanly: passes over, does not enter.
        path, hits, viol, _v = sim_puck(
            s * 70.0, 0.0, 5.2, s * 80.0, 0.0, 0.0)
        entered = any(_net_sign_at(px, py) is not None
                      and pz < _net_top_z(abs(px))
                      for px, py, pz in path)
        check(f"over bar no entry s={s}", not entered and not viol)

    # 5. Wraparound: carrier puck circles behind net, never through
    #    side/back netting, emerges other side.
    for s in (1.0, -1.0):
        x, y, z, vx, vy, vz = s * 86.0, 5.5, 0.0, s * 14.0, -6.0, 0.0
        viol = []
        for i in range(300):
            # Steer around the back of the net (arc target flips side).
            tx, ty = s * 94.5, -5.5 if i > 60 else 5.5
            dx, dy = tx - x, ty - y
            d = math.hypot(dx, dy) or 1.0
            vx, vy = dx / d * 16.0, dy / d * 16.0
            nx, ny = x + vx / 60.0, y + vy / 60.0
            x, y, z, vx, vy, vz, _h = _sweep_net_puck(
                x, y, z, nx, ny, z, vx, vy, vz, exit_ok=True, dt=1/60.0)
            if _net_sign_at(x, y) is not None:
                viol.append((x, y))
        check(f"wraparound s={s}", not viol and y < -2.0,
              f"end={(x,y)} viol={viol[:3]}")

    # 6. Players: paths into net from all sides blocked/slide, never
    #    inside expanded frame; goalie post-seal target reachable.
    player_viol = []
    for s in (1.0, -1.0):
        for margin in (PLAYER_RADIUS_FT, 0.9):
            for ang_deg in range(0, 360, 15):
                ang = math.radians(ang_deg)
                cx, cy = s * (GOAL_X_FT + NET_DEPTH_FT / 2.0), 0.0
                x, y = cx + math.cos(ang) * 14.0, cy + math.sin(ang) * 14.0
                vx, vy = -math.cos(ang) * 17.0, -math.sin(ang) * 17.0
                for _ in range(180):
                    nx, ny = x + vx / 15.0, y + vy / 15.0
                    x, y, vx, vy, _h = _sweep_net_player(
                        x, y, nx, ny, vx, vy, margin, dt=1/15.0)
                    u = s * x
                    if GOAL_X_FT - margin + 0.01 < u < \
                            GOAL_X_FT + NET_DEPTH_FT + margin - 0.01 and \
                            abs(y) < NET_HALF_WIDTH_FT + margin - 0.01:
                        player_viol.append((s, margin, ang_deg, x, y))
                        break
                    # Keep driving at the net centre (slide test).
                    dx, dy = cx - x, cy - y
                    d = math.hypot(dx, dy) or 1.0
                    vx, vy = dx / d * 17.0, dy / d * 17.0
    check("players never inside net frame", not player_viol,
          str(player_viol[:5]))
    # Goalie seal spot (front of post) is outside solid frame.
    for s in (1.0, -1.0):
        x, y, vx, vy, hit = _sweep_net_player(
            s * 84.0, 3.55, s * (GOAL_X_FT + 1.25 - 2.5), 3.55,
            s * 6.5, 0.0, 0.9, dt=1/15.0)
        check(f"goalie post-seal reachable s={s}",
              abs(abs(x) - (GOAL_X_FT - 1.25)) < 1.6 and abs(y - 3.55) < 0.2,
              f"end={(x,y)} hit={hit}")

    print(f"shots swept: {shots}; checks: {CHECKS[0]}; "
          f"violations: {len(total_violations) + len(player_viol)}")
    if FAIL:
        print("FAIL")
        for f in FAIL:
            print(" -", f)
        return 1
    print("PASS qa_visualizer_net_barrier")
    return 0


if __name__ == "__main__":
    sys.exit(main())
