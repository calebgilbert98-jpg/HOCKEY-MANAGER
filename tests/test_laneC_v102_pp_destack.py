"""Lane C v102: PP/PK double-designation guard (G13).

Proven pre-fix (generated league, 32/32 teams): scrub repair of a
PP2 hole backfilled the PP1 star into PP2; a coach pp2 role request
for a PP1 player stacked him on both units; GameSim dressed a
PP1+PP2 designated star in both unit phases (~100% of PP deployment,
bulk already de-stacked in PD-18). Constructed units (best_lines /
GameSim fallback / fantasy) were already exclusive; human-designated
overlap stays in the stored lineup (GM law) and is share-accounted
at deployment: unit 1 priority, unit 2 excludes unit-1 members.
"""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def player(name, ovr, pos="LW"):
    return NS(full_name=name, id=name, is_injured=False, ir_status="None",
              on_waivers=False, suspension_games_remaining=0,
              season_ineligible=False,
              primary_position=NS(value=pos, name={
                  "LW": "LEFT_WING", "C": "CENTER", "RW": "RIGHT_WING",
                  "LD": "LEFT_DEFENSE", "RD": "RIGHT_DEFENSE",
                  "G": "GOALIE"}[pos]),
              overall_rating=lambda o=ovr: o,
              offensive_awareness=ovr, shooting=ovr, passing=ovr,
              defensive_awareness=ovr, shot_blocking=ovr, work_rate=ovr,
              checking=ovr)


def make_team():
    fw = [player(f"F{i}", 92 - i, ("LW", "C", "RW")[i % 3])
          for i in range(13)]
    df = [player(f"D{i}", 90 - i, ("LD", "RD")[i % 2]) for i in range(7)]
    gl = [player(f"G{i}", 88 - i, "G") for i in range(2)]
    roster = fw + df + gl
    lineup = {
        "Forwards": [fw[i:i + 3] for i in range(0, 12, 3)],
        "Defense": [df[i:i + 2] for i in range(0, 6, 2)],
        "Goalies": gl,
        "PP1": {"Forwards": fw[:3], "Defense": df[:2]},
        "PP2": {"Forwards": fw[3:6], "Defense": df[2:4]},
        "PK1": {"Forwards": fw[6:8], "Defense": df[:2]},
        "PK2": {"Forwards": fw[8:10], "Defense": df[2:4]},
    }
    team = NS(roster=roster, lineup=lineup, line_control="coach",
              team_name="Test")
    return team, fw, df, gl


def unit_ids(lineup, key):
    u = lineup.get(key) or {}
    return {p.id for grp in ("Forwards", "Defense")
            for p in (u.get(grp) or []) if p is not None}


def test_scrub_repair_never_creates_pp_or_pk_overlap():
    from roster_limits import scrub_team_lineup
    for unit, sibling in (("PP2", "PP1"), ("PP1", "PP2"),
                          ("PK2", "PK1"), ("PK1", "PK2")):
        team, fw, df, gl = make_team()
        victim = team.lineup[unit]["Forwards"][0]
        victim.is_injured = True
        lu, _fixed = scrub_team_lineup(team, team.lineup)
        assert not (unit_ids(lu, unit) & unit_ids(lu, sibling)), unit
        # hole actually backfilled with a healthy dressed skater
        assert len(unit_ids(lu, unit)) == (5 if unit.startswith("PP") else 4)
        assert victim.id not in unit_ids(lu, unit)
        # idempotent: second scrub changes nothing
        before = {k: unit_ids(lu, k) for k in ("PP1", "PP2", "PK1", "PK2")}
        lu2, fixed2 = scrub_team_lineup(team, lu)
        assert {k: unit_ids(lu2, k) for k in before} == before
        assert fixed2 == 0


def test_scrub_keeps_human_overlap_but_deployment_share_accounts():
    from roster_limits import scrub_team_lineup
    team, fw, df, gl = make_team()
    team.line_control = "gm"
    star = fw[0]
    team.lineup["PP2"]["Forwards"][0] = star  # human stacks PP1+PP2
    lu, _ = scrub_team_lineup(team, team.lineup)
    assert star.id in unit_ids(lu, "PP1") & unit_ids(lu, "PP2")  # GM law
    # Deployment: PP2 phase excludes the PP1-designated star; PP1
    # phase top-up excludes PP2-only men (no 100% PP deployment).
    from simulation import st_destack_excluded_ids
    assert star.id in st_destack_excluded_ids(lu, "PP2")
    assert star.id not in st_destack_excluded_ids(lu, "PP1")
    assert fw[4].id in st_destack_excluded_ids(lu, "PP1")  # PP2-only
    assert fw[4].id not in st_destack_excluded_ids(lu, "PP2")


def test_coach_pp_role_request_moves_not_stacks():
    from coach_role_requests import apply_role_requests
    for role, src, dst in (("pp2", "PP1", "PP2"), ("pp1", "PP2", "PP1")):
        team, fw, df, gl = make_team()
        star = team.lineup[src]["Forwards"][0]
        star.coach_role_request = {"role": role, "status": "accepted"}
        lu = apply_role_requests(team, team.lineup)
        assert star.id in unit_ids(lu, dst)
        assert star.id not in unit_ids(lu, src), role


def test_toi_credit_unit2_excludes_unit1_members():
    from deployment_policy import _unit_players
    team, fw, df, gl = make_team()
    star = fw[0]
    team.lineup["PP2"]["Forwards"][0] = star
    pp2 = {p.id for p in _unit_players(team.lineup, "PP", 2)}
    pp1 = {p.id for p in _unit_players(team.lineup, "PP", 1)}
    assert star.id in pp1 and star.id not in pp2
    team.lineup["PK2"]["Forwards"][0] = fw[6]
    pk2 = {p.id for p in _unit_players(team.lineup, "PK", 2)}
    assert fw[6].id not in pk2


def test_constructed_units_exclusive():
    from quick_sim import best_lines
    team, fw, df, gl = make_team()
    lu = best_lines(team)
    assert not (unit_ids(lu, "PP1") & unit_ids(lu, "PP2"))
    assert not (unit_ids(lu, "PK1") & unit_ids(lu, "PK2"))
