"""v102 lane A film: composites toggle, real Qt offscreen.

Honest label: real widgets + real settings.json persistence in an
isolated PD_USER_DATA dir, grabbed frames assembled to mp4; no
live window/cursor. Flow: Settings>Interface toggle Off (default)
-> profile (no composite panel) -> click toggle On -> profile
(composite panel, own player) -> click Off -> profile (hidden).
Assertions scan rendered labels + settings.json; verdict.json.
"""
import json
import os
import sys
from types import SimpleNamespace as NS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.chdir(REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import qa_common  # noqa: E402

qa_common.private_user_data()
OUT = qa_common.out_dir("v102-laneA")


def main():
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton, \
        QScrollArea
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

    def labels(w):
        return [l.text() for l in w.findChildren(QLabel)]

    def has_composite_panel(w):
        return any("composite ratings (display only)" in t.lower()
                   for t in labels(w))

    # Reuse the PD-14/15 stub roster (own-team player => exact read).
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "pd1415_film", os.path.join(REPO, "qa_pd1415", "film_driver.py"))
    pd1415 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pd1415)
    game, team, roster, _coach = pd1415._game(toggle_on=False)
    # Stub roster lacks some attribute fields (render as 1); seed
    # plausible values so composite bars read like a real card.
    import attribute_composites as _ac
    for _i, _p in enumerate(roster):
        for _key in _ac.COMPOSITE_KEYS:
            for _attr, _w in _ac._COMPOSITES[_key]["members"]:
                if not _attr.startswith("_") and \
                        not hasattr(_p, _attr):
                    setattr(_p, _attr, 62 + ((_i * 5 + len(_attr)) % 28))
        for _attr in ("wristshot", "slapshot", "one_timer", "backhand",
                      "shot_blocking", "pokecheck", "faceoff_wins",
                      "off_the_puck", "flair", "pressure_player",
                      "deflections", "passing_creativity",
                      "offensive_awareness", "defensive_awareness",
                      "defensive_positioning", "loose_puck",
                      "forechecking", "work_rate", "checking",
                      "bodycheck", "speed", "acceleration", "agility"):
            if not hasattr(_p, _attr):
                setattr(_p, _attr, 62 + ((_i * 5 + len(_attr)) % 28))
    mw = NS(show_screen=lambda *a: None, show_player=lambda p: None,
            _navigating=False, add_news=lambda *a: None)

    from native_ui.screens import settings as st
    from native_ui.screens.settings import SettingsScreen
    from native_ui.screens.player_profile import PlayerProfileScreen, \
        composites_visible

    check("default_hidden", st.get_show_composite_ratings() is False
          and composites_visible(game) is False)

    sett = SettingsScreen(game, mw)
    sett.resize(1600, 1000)
    sett.show()
    # Interface tab (index 1)
    sett._tabs.setCurrentIndex(1)
    app.processEvents()
    shot(sett, "01_settings_interface_toggle_off",
         "Settings > Interface: 'Show composite ratings on player "
         "cards' toggle OFF by default (display only hint)")

    def find_toggle():
        # The bool row whose label mentions composite ratings.
        for lab in sett.findChildren(QLabel):
            if "composite ratings" in lab.text().lower():
                frame = lab.parent()
                while frame is not None:
                    btns = [b for b in frame.findChildren(QPushButton)
                            if b.objectName() == "set-toggle"]
                    if btns:
                        return btns[0]
                    frame = frame.parent()
        return None

    tgl = find_toggle()
    check("toggle_found_off", tgl is not None and not tgl.isChecked(),
          tgl.text() if tgl else "missing")

    def profile_shot(name, caption):
        prof = PlayerProfileScreen(game, mw)
        prof.resize(1600, 1200)
        prof.set_player(roster[0])
        prof.show()
        app.processEvents()
        for area in prof.findChildren(QScrollArea):
            bar = area.verticalScrollBar()
            bar.setValue(bar.maximum())
        app.processEvents()
        shot(prof, name, caption)
        present = has_composite_panel(prof)
        texts = [t for t in labels(prof) if "omposite" in t.lower()]
        prof.hide()
        prof.deleteLater()
        app.processEvents()
        return present, texts

    present, texts = profile_shot(
        "02_profile_composites_hidden",
        "Player profile (toggle OFF): attributes only, NO "
        "composite panel")
    check("profile_hidden_when_off", not present, texts)

    # Click the real toggle On.
    sett.show()
    tgl.click()
    app.processEvents()
    check("toggle_on_persisted",
          st.get_show_composite_ratings() is True
          and composites_visible(game) is True)
    with open(os.path.join(os.environ["PD_USER_DATA"],
                           "settings.json")) as f:
        raw = json.load(f)
    check("settings_json_true",
          raw["ui_preferences"]["show_composite_ratings"] is True,
          raw["ui_preferences"].get("show_composite_ratings"))
    shot(sett, "03_settings_interface_toggle_on",
         "Settings > Interface: toggle clicked ON, saved to "
         "settings.json")

    present, texts = profile_shot(
        "04_profile_composites_shown",
        "Player profile (toggle ON): Composite Ratings (display "
        "only) panel with scout-belief bars")
    check("profile_shown_when_on", present, texts[:3])

    # Click Off again (button may have been rebuilt on refresh).
    sett.show()
    sett.refresh()
    sett._tabs.setCurrentIndex(1)
    app.processEvents()
    tgl2 = find_toggle()
    check("toggle_still_on_after_refresh",
          tgl2 is not None and tgl2.isChecked(),
          tgl2.text() if tgl2 else "missing")
    if tgl2 is not None:
        tgl2.click()
        app.processEvents()
    check("toggle_off_persisted",
          st.get_show_composite_ratings() is False
          and composites_visible(game) is False)
    present, texts = profile_shot(
        "05_profile_composites_hidden_again",
        "Player profile (toggle OFF again): composite panel gone")
    check("profile_hidden_again", not present, texts)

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
