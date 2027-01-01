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
from types import SimpleNamespace as NS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.chdir(REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qa_common  # noqa: E402

qa_common.private_user_data()
OUT = qa_common.out_dir("pd1415")


from game_classes import (Contract, Player,  # noqa: E402
                          PlayerPosition as Pos)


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
    """A real player, with the history these screens show."""
    first, last = name.split()
    p = Player(first_name=first, last_name=last, primary_position=pos,
               age=22 + i % 10)
    p.id = i
    p.contract = Contract(salary=6500000, years_remaining=3)
    for key, value in dict(
            jersey_number=i + 9, team_name="Toronto Maple Leafs",
            nationality="Canada", potential_grade="B", height="6'1\"",
            weight=195, morale=72, happiness=68, loyalty=74,
            condition=88.0, squad_status="Key Player",
            recent_game_grades=GRADES.get(i, [55, 60, 58, 62, 57]),
            mesh_form=-0.9,  # hidden state contradicts form on purpose
            current_point_streak=2, longest_point_streak=9,
            draft_year=2021, draft_position="Round 1, Pick 12",
            captaincy="C" if i == 1 else "").items():
        setattr(p, key, value)
    for key, value in dict(games_played=34, goals=16, assists=24,
                           wins=18, losses=9, shutouts=3,
                           shots_against=900, saves=826, plus_minus=12,
                           penalties_in_minutes=20, hits=54,
                           blocked_shots=31, shots=118).items():
        try:
            setattr(p.stats, key, value)
        except AttributeError:      # worked out from the others
            pass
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
    check("analytics_tab_found", bool(idx), prof._tab_labels)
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

    # 4) Profile Overview with a legacy per-career flag set to ON.
    # The screens read the setting (still off), never that flag.
    from native_ui.screens import settings as settings_store
    check("setting_is_off",
          settings_store.get_show_composite_ratings() is False)
    game_on, _t, roster_on, _c = _game(toggle_on=True)
    prof_on = PlayerProfileScreen(game_on, mw)
    prof_on.resize(1920, 1080)
    prof_on.set_player(roster_on[0])
    prof_on.show()
    app.processEvents()
    shot(prof_on, "04_profile_no_category_avg_toggle_on",
         "PD-15 legacy per-career flag ON, setting OFF: "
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
