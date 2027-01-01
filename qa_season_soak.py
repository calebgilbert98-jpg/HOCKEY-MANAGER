# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Play a career for a year or more and list everything that went wrong.

    python qa_season_soak.py [days] [seed] [club]

One line a fortnight: date, games, roster-rule errors, memory and the
time a day takes. At the end, every game that fell back to a simpler sim,
every error logged, the rule errors by kind, moods that ran off to one end
of their scale and the season's numbers.
Exit code 1 for a failed day, a fallback, a mood piled up, or a rule broken
in the regular season (your own club's open jobs are listed, not counted).
"""
import collections
import contextlib
import io
import logging
import os
import resource
import sys
import time
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qa_common  # noqa: E402

qa_common.private_user_data()
DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 400
SEED = int(sys.argv[2]) if len(sys.argv) > 2 else 20270101
CLUB = sys.argv[3] if len(sys.argv) > 3 else "Carolina Hurricanes"


class _Kept(logging.Handler):
    """Counts warnings and errors, and swallowed exceptions, by place."""

    def __init__(self):
        super().__init__(logging.DEBUG)
        self.seen = collections.Counter()

    def emit(self, record):
        if record.levelno < logging.WARNING and not record.exc_info:
            return
        what = record.getMessage().splitlines()[0][:110]
        if record.exc_info and record.exc_info[1] is not None:
            tb = traceback.extract_tb(record.exc_info[2])
            last = tb[-1] if tb else None
            what = (f"{type(record.exc_info[1]).__name__}: "
                    f"{str(record.exc_info[1])[:90]} @ "
                    f"{os.path.basename(last.filename)}:{last.lineno}"
                    if last else what)
        self.seen[what] += 1


#: (field, low, high) the league's average should stay inside all season.
MOODS = (("morale", 55, 85), ("happiness", 50, 85), ("confidence", 35, 85),
         ("mesh_form", -0.4, 0.4), ("condition", 80, 100.1))


def piled_up(game):
    """Moods whose league average has run off to one end of the scale: a
    number everyone shares says nothing about anyone."""
    men = [p for t in game.league.teams for p in t.roster
           if getattr(t, "league_name", "") == "National Hockey League"]
    found = []
    for field, low, high in MOODS:
        values = [float(getattr(p, field)) for p in men
                  if isinstance(getattr(p, field, None), (int, float))]
        mean = sum(values) / len(values) if values else low
        if values and not low <= mean <= high:
            found.append(f"{field} averages {mean:.2f}")
    return found


def phase_of(game):
    day = game.current_date
    if game._playoffs_in_progress():
        return "offseason"
    if day.month in (5, 6, 7, 8) or (day.month == 9):
        return "offseason" if day.month != 9 else "preseason"
    played = any(getattr(t, "wins", 0) or getattr(t, "losses", 0)
                 for t in game.league.teams)
    return "regular" if played else "preseason"


def main():
    import invariant_checker
    import new_game_config as config
    from game_manager import GameManager
    kept = _Kept()
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)
    root.addHandler(kept)
    quiet = io.StringIO()
    falls, broken, failed = [], collections.Counter(), []
    piled = set()
    with contextlib.redirect_stdout(quiet):
        game = GameManager()
        game._headless_sim = True
        wizard = config.make_config(
            mode="custom", database_size="default", leagues=["NHL", "AHL"],
            fog_of_war=True, user_team=CLUB)
        game.apply_startup_settings({
            "database_size": "Default", "user_team": CLUB,
            "rng_seed": SEED, "fog_of_war": True,
            "database_config": config.build_database_config(wizard)})
        game.set_user_team(CLUB)
        game.setup_new_game()
    real_fall = game._log_slate_fallback

    def fall(home, away, when, err, tier, detail=""):
        falls.append(f"{when} {getattr(away, 'team_name', away)} @ "
                     f"{getattr(home, 'team_name', home)} [{tier}]: {err!r}")
        print("FALLBACK", falls[-1], flush=True, file=sys.stderr)
        return real_fall(home, away, when, err, tier, detail)
    game._log_slate_fallback = fall
    began, stuck = time.time(), 0
    for day in range(1, DAYS + 1):
        before = game.current_date
        try:
            with contextlib.redirect_stdout(quiet):
                qa_common.advance_days(game, 1)
        except Exception:
            failed.append(f"{before}\n{traceback.format_exc()}")
            print("FAILED DAY", failed[-1], flush=True)
            if len(failed) > 5:
                break
        quiet.seek(0)
        quiet.truncate()
        stuck = stuck + 1 if game.current_date == before else 0
        if stuck > 12:
            failed.append(f"stuck on {before}")
            print("STUCK", before, game.get_continue_state(), flush=True)
            break
        phase = phase_of(game)
        result = invariant_checker.check_league(
            game.league, game.current_date, phase=phase)
        for v in result["violations"]:
            if v["severity"] == "error":
                # Your own club's open jobs wait for you on Continue.
                key = ("yours" if v["team"] == CLUB else phase, v["code"])
                if not broken[key]:
                    print("RULE", game.current_date, phase, v["team"],
                          v["code"], v["detail"][:160], flush=True)
                broken[key] += 1
        if day % 14 == 0:
            mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
            print(f"{game.current_date} {phase} errors={result['errors']} "
                  f"games={len(game.game_results)} rss={mb}MB "
                  f"{(time.time() - began) / day:.1f}s/day", flush=True)
            began_day = game.current_date
            if began_day.day < 15:
                report(game)
            if phase == "regular":
                for what in piled_up(game):
                    print("   PILED UP", what, flush=True)
                    piled.add(what.split()[0])
    report(game)
    print("\nFALLBACKS", len(falls), *falls[:20], sep="\n  ")
    print("\nRULES", dict(broken))
    print("\nLOGGED")
    for what, n in kept.seen.most_common(60):
        print(f"  {n:6d}  {what}")
    bad = failed or falls or piled or any(k[0] == "regular" for k in broken)
    print("\nVERDICT", "FAIL" if bad else "PASS")
    return 1 if bad else 0


def report(game):
    clubs = [t for t in game.league.teams
             if getattr(t, "league_name", "") == "National Hockey League"]
    gp = sum(t.wins + t.losses + t.ot_losses for t in clubs)
    if not gp:
        return
    goals = sum(t.goals_for for t in clubs)
    men = sorted(((p.stats.goals + p.stats.assists, p.full_name, p.stats)
                  for t in clubs for p in t.roster
                  if p.primary_position.name != "GOALIE"),
                 key=lambda r: -r[0])[:3]
    print(f"   GP/club {gp / len(clubs):.0f}  GPG {goals / gp:.2f}  "
          "leaders " + ", ".join(f"{n} {s.goals}-{s.assists}-{pts}"
                                 for pts, n, s in men)
          + f"  injured {sum(p.is_injured for t in clubs for p in t.roster)}"
          f"  free agents {len(game.league.free_agents)}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
