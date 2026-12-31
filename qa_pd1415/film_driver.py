"""PD-14/15 film: real Qt screens, offscreen render (honest label:
no live window/cursor -- real widgets, real data path, grabbed
frames assembled to mp4). Roster FORM star column -> player profile
Overview (no category avg, attributes remain) -> Analytics form
chips -> same profile with composite toggle forced ON in settings
(still no avg/composite) -> staff card (no category avg).
Assertions scan rendered QLabel/table text; verdict.json written.
"""
import json
import os
import re
import sys
from enum import Enum
from types import SimpleNamespace as NS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.chdir(REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
OUT = os.path.expanduser("~/workspace/puck-pd1415-film")
os.makedirs(OUT, exist_ok=True)


class Pos(Enum):
    CENTER = "C"; LEFT_WING = "LW"; RIGHT_WING = "RW"
    LEFT_DEFENSE = "LD"; RIGHT_DEFENSE = "RD"; GOALIE = "G"


ATTRS = ("shooting passing vision hockey_iq leadership determination "
         "teamwork discipline composure work_ethic coachability "
         "adaptability skating stamina endurance strength balance "
         "agility speed checking consistency important_matches "
         "confidence focus injury_proneness goaltending positioning "
         "reflexes shooting_accuracy puck_handling stickhandling "
         "offensive_positioning defensive_positioning faceoffs "
         "checking_tendency hitting_tendency shot_blocking "
         "breakout_passes first_pass deflections forechecking "
         "backchecking penalty_killing power_play creativity "
         "decision_making anticipation bravery aggression "
         "aggressiveness durability acceleration work_rate "
         "shoot_pass_tendency").split()

GRADES = {
    1: [40, 55, 60, 80, 70, 90, 50],   # last5 6,8,7,9,5 -> 7.0 star
    2: [85, 88, 92, 90, 86],           # 8.8 hot
    3: [30, 35, 40, 32, 38],           # 3.5 cold
}


def _player(i, name, pos, ovr=85):
    p = NS(id=i, first_name=name.split()[0], last_name=name.split()[1],
           full_name=name, primary_position=pos, secondary_positions=[],
           age=22 + i % 10, overall=ovr / 100,
           overall_rating=lambda o=ovr: o, potential_grade="B",
           potential=88, jersey_number=i + 9,
           team_name="Toronto Maple Leafs", nationality="Canada",
           height="6'1\"", weight=195, handedness="Left", morale=72,
           happiness=68, loyalty=74, ambition="cup", reputation=61,
           controversy=18, base_controversy=15, condition=88.0,
           game_energy=92.0, is_injured=False, injury_type="None",
           last_injury="Shoulder", games_remaining_injured=0,
           career_games_missed=24, days_missed=61, ir_status="None",
           suspension_games_remaining=0, squad_status="Key Player",
           playing_time_concern=22, transfer_requested=False,
           promise_made="", last_chat="2026-10-02", traits=["speedster"],
           clutch_tags=[], playoff_stars=2, game7_stars=0,
           career_moments=[], career_accolades=[], relationships={},
           family_ids=[], reputation_history=[], controversy_history=[],
           coach_bonds={}, season_history=[], playoff_history=[],
           farm_history=[], position_familiarity={"C": 100},
           offseason_program=None, season_goal=None,
           recent_game_grades=GRADES.get(i, [55, 60, 58, 62, 57]),
           mesh_form=-0.9,  # hidden state contradicts form on purpose
           mesh_streak=0, current_point_streak=2, longest_point_streak=9,
           hat_tricks_career=3, draft_year=2021,
           draft_position="Round 1, Pick 12",
           captaincy="C" if i == 1 else "",
           stats=NS(games_played=34, goals=16, assists=24, wins=18,
                    losses=9, save_percentage=0.918,
                    goals_against_avg=2.61, goals_against_average=2.61,
                    shutouts=3, shots_against=900, saves=826,
                    plus_minus=12, penalties_in_minutes=20, hits=54,
                    blocked_shots=31, shots=118),
           playoff_stats=NS(games_played=0, goals=0, assists=0, wins=0,
                            losses=0, saves=0, shots_against=0,
                            shutouts=0, penalties_in_minutes=0),
           ahl_stats=NS(games_played=0, goals=0, assists=0),
           contract=NS(salary=6500000, cap_hit=6500000,
                       years_remaining=3, no_movement_clause=False,
                       no_trade_clause=True, two_way=False,
                       entry_level=False, signing_bonus=500000,
                       ahl_salary=0, modified_ntc_teams=0),
           last_season={"gp": 72, "g": 28, "a": 41},
           prior_season_stats=None)
    for j, a in enumerate(ATTRS):
        setattr(p, a, 55 + ((i * 7 + j * 3) % 40))
    p.injury_proneness = 32
    return p


def _game(toggle_on=False):
    positions = [Pos.CENTER, Pos.LEFT_WING, Pos.RIGHT_WING] * 4 + \
        [Pos.LEFT_DEFENSE, Pos.RIGHT_DEFENSE] * 3 + [Pos.GOALIE] * 2
    names = ["Alpha Centre", "Beta Wing", "Gamma Wing", "Delta Centre",
             "Echo Wing", "Foxtrot Wing", "Golf Centre", "Hotel Wing",
             "India Wing", "Juliet Centre", "Kilo Wing", "Lima Wing",
             "Mike Defence", "November Defence", "Oscar Defence",
             "Papa Defence", "Quebec Defence", "Romeo Defence",
             "Sierra Goalie", "Tango Goalie"]
    roster = [_player(i + 1, n, positions[i], 92 - i)
              for i, n in enumerate(names)]
    from game_classes import Staff, StaffRole
    coach = Staff("Head", "Coachman", StaffRole.HEAD_COACH, age=48)
    team = NS(team_name="Toronto Maple Leafs", roster=roster,
              ahl_roster=[], prospects=[], staff=[coach],
              division="Atlantic", conference="Eastern", wins=20,
              losses=12, ot_losses=3, cap_space=4000000, lineup={},
              scouting_reports={}, analytics_games=[], dynamics_log=[],
              line_control="coach", tactics_familiarity=76)
    league = NS(teams=[team], free_agents=[], standings={},
                season_year=2026, draft_prospects=[], draft_reentries=[],
                rivalries=[])
    gm = NS(user_team=team, league=league, current_date="2026-12-01",
            show_composite_ratings=toggle_on)
    game = NS(game_manager=gm, user_team=team, league=league,
              current_date="2026-12-01",
              startup_settings={"show_composite_ratings": toggle_on},
              show_composite_ratings=toggle_on)
    return game, team, roster, coach


def main():
    from PySide6.QtWidgets import (QApplication, QLabel, QTableWidget)
    app = QApplication.instance() or QApplication(sys.argv)
    from native_ui.theme import theme_qss
    app.setStyleSheet(theme_qss())
    verdict = {"checks": {}, "facts": {}, "captions": []}

    def check(name, ok, fact=""):
        verdict["checks"][name] = bool(ok)
        verdict["facts"][name] = str(fact)
        print("CHECK", name, "PASS" if ok else "FAIL", fact)

    def shot(widget, name, caption):
        app.processEvents()
        widget.grab().save(os.path.join(OUT, name + ".png"))
        verdict["captions"].append({"frame": name + ".png",
                                    "caption": caption})
        print("SHOT", name, "-", caption)

    def labels(widget):
        return [l.text() for l in widget.findChildren(QLabel)]

    def avg_hits(widget):
        return [t for t in labels(widget)
                if re.search(r"\bavg\s+\d", t, re.I)]

    mw = NS(show_screen=lambda *a: None, show_player=lambda p: None,
            _navigating=False, add_news=lambda *a: None)

    # 1) Roster: FORM star column
    game, team, roster, coach = _game(toggle_on=False)
    from native_ui.screens.roster import RosterScreen
    scr = RosterScreen(game, mw)
    scr.resize(1920, 1080)
    scr.show()
    scr.refresh()
    app.processEvents()
    shot(scr, "01_roster_form_star",
         "PD-14 roster: FORM = avg last 5 game ratings /10 "
         "(Alpha 7.0 star despite hidden mesh_form -0.9)")
    cells = []
    for tbl in scr.findChildren(QTableWidget):
        for r in range(tbl.rowCount()):
            for c in range(tbl.columnCount()):
                it = tbl.item(r, c)
                if it and it.text():
                    cells.append(it.text())
    check("roster_form_star_cells",
          any(t == "7.0 \u2605" for t in cells)
          and any(t == "8.8 \u2605" for t in cells)
          and any(t == "3.5 \u2605" for t in cells),
          [t for t in cells if "\u2605" in t][:8])
    check("roster_no_old_0_100_form",
          not any(t.startswith(("\u25b2", "\u25bc", "\u25cf"))
                  for t in cells))
    scr.hide()

    # 2) Profile Overview, toggle OFF: attributes, no category avg
    from native_ui.screens.player_profile import PlayerProfileScreen
    prof = PlayerProfileScreen(game, mw)
    prof.resize(1920, 1080)
    prof.set_player(roster[0])
    prof.show()
    app.processEvents()
    shot(prof, "02_profile_no_category_avg_off",
         "PD-15 toggle OFF: Technical/Mental/Physical headers "
         "carry NO avg; every attribute bar remains")
    check("profile_no_avg_label_off", avg_hits(prof) == [],
          avg_hits(prof))
    txt = " ".join(labels(prof)).upper()
    check("profile_attributes_remain",
          all(k in txt for k in ("TECHNICAL", "MENTAL", "PHYSICAL",
                                 "SHOOTING", "SKATING")), "")
    from native_ui.widgets.attribute_bar import AttributeBar
    check("profile_attribute_bars_render",
          len(prof.findChildren(AttributeBar)) >= 20,
          len(prof.findChildren(AttributeBar)))

    # 3) Analytics: each game rating + simple average
    idx = [i for i, l in enumerate(prof._tab_labels)
           if "Analytics" in l]
    if idx:
        prof._tabs.setCurrentIndex(idx[0])
        app.processEvents()
        shot(prof, "03_profile_form_chips",
             "PD-14 profile: each last-5 game rating /10 "
             "(6.0 8.0 7.0 9.0 5.0) + simple avg 7.0 star")
        txt = " ".join(labels(prof))
        check("profile_each_game_rating_shown",
              all(f"{v:.1f} \u2605" in txt
                  for v in (6.0, 8.0, 7.0, 9.0, 5.0, 7.0)), "")
        check("profile_no_last10_form", "Last 10" not in txt
              and "last 10" not in txt, "")
    prof.hide()

    # 4) Profile Overview, toggle forced ON in settings: still none
    game_on, _t, roster_on, _c = _game(toggle_on=True)
    prof_on = PlayerProfileScreen(game_on, mw)
    prof_on.resize(1920, 1080)
    prof_on.set_player(roster_on[0])
    prof_on.show()
    app.processEvents()
    shot(prof_on, "04_profile_no_category_avg_toggle_on",
         "PD-15 toggle forced ON (legacy/hand-edited setting): "
         "still NO category avg, no composite panel")
    check("profile_no_avg_label_toggle_on", avg_hits(prof_on) == [],
          avg_hits(prof_on))
    txt_on = " ".join(labels(prof_on)).upper()
    check("profile_no_composite_panel_toggle_on",
          "COMPOSITE" not in txt_on, "")
    prof_on.hide()

    # 5) Staff card: same rule
    from native_ui.screens.staff_detail import StaffDetailScreen
    staff = StaffDetailScreen(game, None)
    staff.resize(1920, 1080)
    staff.set_staff(coach)
    staff.show()
    app.processEvents()
    shot(staff, "05_staff_no_category_avg",
         "PD-15 staff card: attribute group headers carry NO avg; "
         "attributes remain")
    check("staff_no_avg_label", avg_hits(staff) == [], avg_hits(staff))
    check("staff_attribute_bars_render",
          len(staff.findChildren(AttributeBar)) >= 10,
          len(staff.findChildren(AttributeBar)))
    staff.hide()

    verdict["all_pass"] = all(verdict["checks"].values())
    with open(os.path.join(OUT, "verdict.json"), "w") as f:
        json.dump(verdict, f, indent=2)
    with open(os.path.join(OUT, "captions.txt"), "w") as f:
        for c in verdict["captions"]:
            f.write(f"{c['frame']}: {c['caption']}\n")
    print("ALL_PASS", verdict["all_pass"])
    return 0 if verdict["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
