"""Nobody stays out of position once the emergency is over, and the
better line gets the ice."""
from types import SimpleNamespace as NS

import deployment_policy as dp
import dressing_room as dr
from auto_lineup import settle_lines


def man(pos, ovr):
    return NS(primary_position=NS(value=pos), position=pos,
              overall_rating=lambda: ovr, is_injured=False, condition=100.0,
              name=f"{pos}{ovr}")


def lines():
    fwd = [[man("LW", 80 - 4 * i), man("C", 80 - 4 * i), man("RW", 80 - 4 * i)]
           for i in range(4)]
    return fwd, [[man("LD", 78 - 4 * i), man("RD", 78 - 4 * i)]
                 for i in range(3)]


def test_good_lines_are_left_alone():
    fwd, back = lines()
    before = [list(r) for r in fwd + back]
    assert settle_lines(fwd, back, [man("C", 60)]) == 0
    assert [list(r) for r in fwd + back] == before


def test_a_defender_on_the_wing_trades_places_with_a_forward_on_defence():
    fwd, back = lines()
    fwd[2][0], back[1][0] = back[1][0], fwd[2][0]
    assert settle_lines(fwd, back, []) >= 1
    assert all(p.position in ("LW", "C", "RW") for r in fwd for p in r)
    assert all(p.position in ("LD", "RD") for r in back for p in r)
    assert settle_lines(fwd, back, []) == 0


def test_a_spare_winger_takes_over_from_an_emergency_defender():
    fwd, back = lines()
    fwd[3][0] = man("LD", 75)
    spare = man("LW", 62)
    out = [spare]
    settle_lines(fwd, back, out)
    assert fwd[3][0] is spare
    assert [p.position for p in out] == ["LD"]


def test_with_nobody_else_the_emergency_stands():
    fwd, back = lines()
    fwd[3][0] = man("LD", 75)
    assert settle_lines(fwd, back, []) == 0


def test_a_star_back_from_injury_climbs_off_the_fourth_line():
    fwd, back = lines()
    star = man("LW", 92)
    fwd[3][0] = star
    settle_lines(fwd, back, [])
    assert fwd[0][0] is star
    assert settle_lines(fwd, back, []) == 0


def test_a_hair_better_fourth_line_does_not_take_the_first_lines_ice():
    ranked = list(dp.RANKED_F)
    shares = dp._blend_shares([2.40, 2.41, 2.39, 2.45], 0.8, ranked)
    assert shares == sorted(shares, reverse=True)
    shares = dp._blend_shares([2.0, 2.0, 2.0, 2.6], 0.8, ranked)
    assert shares[3] == max(shares)      # clearly better: he earns it
    assert abs(sum(shares) - 1) < 1e-9


def test_a_tired_room_is_tired_men():
    team = NS(roster=[man("C", 70), man("LD", 70), man("G", 70)],
              dressing_room={})
    assert dr.team_fatigue(team) == 0
    for p in team.roster:
        p.condition = 80.0
    assert dr.team_fatigue(team) == 50
    dr._set_team_fatigue(team, 30)          # a recovery week
    assert [round(p.condition) for p in team.roster] == [88, 88, 80]


def test_a_club_keeps_its_sixth_defender():
    import roster_limits as rl
    team = NS(roster=[man("LD", 60 + i) for i in range(6)]
              + [man("C", 60 + i) for i in range(14)])
    assert not rl.can_spare(team, team.roster[0])
    assert rl.can_spare(team, team.roster[-1])


def test_a_persons_lines_are_his_but_fill_ins_go_back():
    import roster_limits as rl

    def p(name, pos, ovr):
        m = man(pos, ovr)
        m.id = m.full_name = name
        m.contract = None
        return m
    fwd = [[p(f"{s}{i}", s, 80 - 4 * i) for s in ("LW", "C", "RW")]
           for i in range(4)]
    back = [[p(f"{s}{i}", s, 78 - 4 * i) for s in ("LD", "RD")]
            for i in range(3)]
    spare = p("LD9", "LD", 60)
    goalies = [p("G1", "G", 85), p("G2", "G", 75)]
    # His choices: the worst line on top, a defender on the fourth line.
    fwd[0], fwd[3] = fwd[3], fwd[0]
    mine, sat = back[2][0], fwd[3][0]
    sat.is_injured = True
    fwd[3][0], back[2][0] = mine, spare
    team = NS(team_name="Testers", is_user_team=True, line_control="coach",
              roster=[m for r in fwd + back for m in r if m] + goalies
              + [sat], lineup={"Forwards": fwd, "Defense": back,
                               "Goalies": goalies})

    def names():
        return [[m.id for m in r] for r in
                team.lineup["Forwards"] + team.lineup["Defense"]]
    before = names()
    rl.scrub_team_lineup(team, injured_fill=False)
    assert names() == before

    # A winger goes down with no winger spare: a defender covers.
    extra = p("RD9", "RD", 55)
    team.roster.append(extra)
    hurt = team.lineup["Forwards"][1][0]
    hurt.is_injured = True
    rl.scrub_team_lineup(team, injured_fill=False)
    assert team.lineup["Forwards"][1][0] is extra
    hurt.is_injured = False
    rl.scrub_team_lineup(team, injured_fill=False)
    assert names() == before
