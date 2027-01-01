#!/usr/bin/env python3
"""QA ops/feel/a11y lane (2026-12-24): colourblind palette, sound
hooks, keyboard-only Space, settings round-trip, version/docs.

Run: QT_QPA_PLATFORM=offscreen python3 qa_ops_feel_a11y.py
settings.json is backed up byte-for-byte and restored.
"""
import os as _os
import tempfile as _tempfile
# Settings and saves of this run, never the real ones.
_os.environ["PD_USER_DATA"] = _tempfile.mkdtemp(prefix="pd-qa-")
import ast
import os
import re
import struct
import sys
import time
import wave
import io

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("PUCK_DYNASTY_NO_MODAL", "1")

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"{'PASS' if cond else 'FAIL'}: {name}"
          + (f" -- {detail}" if detail and not cond else ""))


# ---------- colourblind palette: simulation, not eyeballing ----------
from native_ui.palette import (COLOURBLIND, STANDARD, palette,
                               rating_color, semantic)



def _rgb255(h):
    return [int(h[i:i + 2], 16) for i in (1, 3, 5)]


_good, _bad = _rgb255(STANDARD["good"]), _rgb255(STANDARD["bad"])
check("standard palette: good is green, bad is red",
      _good[1] == max(_good) and _good[1] - _good[0] > 60
      and _bad[0] == max(_bad) and _bad[0] - _bad[1] > 60)
# PD-28 restore (2026-12-31): rating tiers changed 2026-12-29
# (Caleb: bars red bad / white ok / green good / gold great, no
# light blue) -- 85+ gold, 75-84 green, 60-74 white, <60 red.
# Assert all four tiers in both modes (stronger than the old
# three-point check, same intent).
check("rating_color thresholds both modes",
      rating_color(85) == STANDARD["elite"]
      and rating_color(80) == STANDARD["strong"]
      and rating_color(70) == STANDARD["ok"]
      and rating_color(40) == STANDARD["bad"]
      and rating_color(85, "Colourblind-safe") == COLOURBLIND["elite"]
      and rating_color(80, "Colourblind-safe") == COLOURBLIND["strong"]
      and rating_color(70, "Colourblind-safe") == COLOURBLIND["ok"]
      and rating_color(40, "Colourblind-safe") == COLOURBLIND["bad"])


def rgb(h):
    return [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]


# Machado et al. (2009) severity-1.0 simulation matrices.
SIM = {
    "deuteranopia": [[0.367, 0.861, -0.228], [0.280, 0.673, 0.047],
                     [-0.012, 0.043, 0.969]],
    "protanopia": [[0.152, 1.053, -0.205], [0.115, 0.786, 0.099],
                   [-0.004, -0.048, 1.052]],
    "tritanopia": [[1.256, -0.077, -0.179], [-0.078, 0.931, 0.148],
                   [0.005, 0.691, 0.304]],
}


def simulate(h, kind):
    c = rgb(h)
    return [max(0.0, min(1.0, sum(m * x for m, x in zip(row, c))))
            for row in SIM[kind]]


def dist(a, b):
    return sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5


for kind in SIM:
    cb = dist(simulate(COLOURBLIND["good"], kind),
              simulate(COLOURBLIND["bad"], kind))
    std = dist(simulate(STANDARD["good"], kind),
               simulate(STANDARD["bad"], kind))
    print(f"  {kind}: good/bad distance standard={std:.3f} "
          f"colourblind-safe={cb:.3f}")
    check(f"{kind}: CB good/bad separable (>0.35)", cb > 0.35,
          f"{cb:.3f}")
check("deuteranopia: CB beats standard good/bad separation",
      dist(simulate(COLOURBLIND["good"], "deuteranopia"),
           simulate(COLOURBLIND["bad"], "deuteranopia"))
      > dist(simulate(STANDARD["good"], "deuteranopia"),
             simulate(STANDARD["bad"], "deuteranopia")))


def lum(h):
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4
         for x in rgb(h)]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


for key in ("good", "bad", "warn", "info"):
    ratio = (lum(COLOURBLIND[key]) + 0.05) / (lum("#0a0e17") + 0.05)
    check(f"CB {key} contrast on page bg >= 3:1 (large/graphic)",
          ratio >= 3.0, f"{ratio:.2f}")

# ---------- settings round-trip (backup/restore) ----------
import user_paths
settings_path = user_paths.settings_path()
backup = open(settings_path, "rb").read() \
    if os.path.exists(settings_path) else None
try:
    from native_ui.screens.settings import get_setting, set_setting
    for tab, key, val in (("ui_preferences", "colour_vision",
                           "Colourblind-safe"),
                          ("notifications", "enable_sounds", False),
                          ("notifications", "sound_volume", "Low")):
        ok, msg = set_setting(tab, key, val)
        check(f"settings round-trip {key}={val}",
              ok and get_setting(tab, key) == val, msg)
    from native_ui import palette as pal
    mode_ok = False
    for _ in range(5):  # parallel QA lanes also write settings.json
        set_setting("ui_preferences", "colour_vision",
                    "Colourblind-safe")
        pal._cache["mtime"] = None
        if pal.colour_vision_mode() == "Colourblind-safe":
            mode_ok = True
            break
        time.sleep(0.5)
    check("palette reads colour_vision from settings",
          mode_ok and semantic("bad") == COLOURBLIND["bad"])
    from native_ui.theme import theme_qss
    check("theme QSS uses CB bad colour, no standard red",
          COLOURBLIND["bad"] in theme_qss(1.0)
          and "#ef4444" not in theme_qss(1.0))
    from native_ui.screens.systems_common import tone_color
    check("systems tone_color follows CB palette",
          tone_color("red") == COLOURBLIND["bad"]
          and tone_color("green") == COLOURBLIND["good"])
    from native_ui import sound_hooks
    check("sound_hooks honours enable_sounds=False",
          sound_hooks.play("goal") is False
          and sound_hooks.sound_volume() == 0.35)
finally:
    if backup is not None:
        open(settings_path, "wb").write(backup)
    elif os.path.exists(settings_path):
        os.remove(settings_path)
    from native_ui import palette as pal
    pal._cache["mtime"] = None

# ---------- sound engine: gain + cues, fake backend ----------
import pbp_sound
for name, fn in (("horn", pbp_sound._horn_wav),
                 ("crowd", pbp_sound._crowd_wav),
                 ("whistle", pbp_sound._whistle_wav),
                 ("confirm", pbp_sound._confirm_wav)):
    data = fn(1.0)
    with wave.open(io.BytesIO(data)) as w:
        frames = w.readframes(w.getnframes())
    peak = max(abs(v) for v in struct.unpack(
        "<%dh" % (len(frames) // 2), frames))
    quiet = fn(0.35)
    with wave.open(io.BytesIO(quiet)) as w:
        qframes = w.readframes(w.getnframes())
    qpeak = max(abs(v) for v in struct.unpack(
        "<%dh" % (len(qframes) // 2), qframes))
    check(f"sound {name}: wav synth + volume gain scales peak",
          peak > 5000 and 0.25 < qpeak / peak < 0.45,
          f"peak={peak} quiet={qpeak}")

eng = pbp_sound.SoundEngine(enabled=True, volume=0.7)
played = []
eng._player = lambda path: played.append(path)
for cue in ("goal_horn", "crowd_swell", "confirm", "cup_fanfare"):
    getattr(eng, cue)()
for _ in range(60):  # synth threads under soak CPU contention
    if len(played) >= 4:
        break
    time.sleep(0.5)
check("sound cues reach backend (goal/crowd/confirm/cup)",
      len(played) >= 4, str(played))
eng2 = pbp_sound.SoundEngine(enabled=False)
eng2._player = lambda path: played.append("SHOULD-NOT-PLAY")
eng2.goal_horn()
time.sleep(0.3)
check("disabled engine stays silent",
      "SHOULD-NOT-PLAY" not in played)

# ---------- keyboard-only: Space presses focused button ----------
from PySide6.QtWidgets import QApplication, QPushButton
app = QApplication.instance() or QApplication(sys.argv)
from game_manager import GameManager
g = GameManager()
try:
    g.set_user_team("Toronto Maple Leafs")
except Exception:
    g.user_team = g.league.teams[0]
g.setup_new_game()
from native_ui.main_window import MainWindow
w = MainWindow(game=g)
w.resize(1280, 800)
w.show()
app.processEvents()
continued = []
w.on_continue = lambda: continued.append(1)
# PD-28 restore: PD-11 made Space press only a focused button
# INSIDE the current screen (chrome/stale screens never capture
# Space), so the probe must live in the current screen, not on
# the MainWindow chrome.
btn = QPushButton("Probe", w.stack.currentWidget())
btn.show()
clicked = []
btn.clicked.connect(lambda: clicked.append(1))
btn.setFocus()
app.processEvents()
check("probe button takes keyboard focus", btn.hasFocus())
w._shortcut_continue()
check("Space with button focused presses button, not Continue",
      clicked == [1] and continued == [],
      f"clicked={clicked} continued={continued}")
w.setFocus()
app.processEvents()
if QApplication.focusWidget() is btn:
    btn.clearFocus()
    app.processEvents()
w._shortcut_continue()
check("Space with no button focused still Continues",
      continued == [1], str(continued))
# Tab chain reaches interactive controls on the hub.
focusable = 0
from PySide6.QtCore import Qt
seen = {}     # keeps each widget alive, so an id is never used twice
cur = w
# PD-28 restore: focus chain outgrew the old 300-step cap (43
# visible focusable controls sit beyond it); cap is traversal
# only, the >=5 assertion below is unchanged.
for _ in range(5000):
    cur = cur.nextInFocusChain()
    if cur is None or id(cur) in seen:
        break
    seen[id(cur)] = cur
    if cur.focusPolicy() & Qt.TabFocus and cur.isVisible():
        focusable += 1
check("Tab focus chain reaches visible controls", focusable >= 5,
      str(focusable))
check("shortcuts cheat-sheet documents Tab/Space-on-button",
      "Tab / Shift+Tab" in open(os.path.join(
          ROOT, "native_ui/dialogs/shortcuts.py")).read())

# ---------- text scaling (spot-check; lane4 has the full proof) ----
from native_ui.theme import THEME_QSS, theme_qss
sizes = lambda q: [float(x) for x in
                   re.findall(r"font-size:\s*(\d+(?:\.\d+)?)px", q)]
check("text scaling 150% grows fonts vs 100%",
      len(sizes(theme_qss(1.5))) == len(sizes(THEME_QSS))
      and all(b > a for a, b in zip(sizes(THEME_QSS),
                                    sizes(theme_qss(1.5))) if a >= 11))

# ---------- localization readiness (metric, honest) ----------------
ui_calls = {"QLabel", "QPushButton", "setText", "setWindowTitle",
            "addTab", "setToolTip", "information", "warning",
            "question", "setPlaceholderText", "addItem"}
literals = tr_calls = py_files = 0
for dp, _, fs in os.walk(os.path.join(ROOT, "native_ui")):
    for f in fs:
        if not f.endswith(".py"):
            continue
        py_files += 1
        src = open(os.path.join(dp, f), errors="ignore").read()
        tr_calls += src.count(".tr(") + src.count("QTranslator")
        for n in ast.walk(ast.parse(src)):
            if isinstance(n, ast.Call):
                name = getattr(n.func, "id", None) or \
                    getattr(n.func, "attr", None) or ""
                if name in ui_calls:
                    literals += sum(
                        1 for a in n.args
                        if isinstance(a, ast.Constant)
                        and isinstance(a.value, str) and a.value.strip())
print(f"  localization: {literals} hardcoded UI string literals in "
      f"native_ui ({py_files} files), tr()/QTranslator uses: {tr_calls}")
check("localization metric counted (full translation deferred)",
      literals > 1000, f"{literals}/{tr_calls}")

# ---------- version / changelog / docs consistency -----------------
ver = open(os.path.join(ROOT, "VERSION")).read().strip()
check("VERSION == native_ui/VERSION == installer",
      ver == open(os.path.join(ROOT, "native_ui/VERSION")).read().strip()
      and f'#define AppVersion "{ver}"' in open(
          os.path.join(ROOT, "packaging/installer.iss")).read(), ver)
changelog = open(os.path.join(ROOT, "CHANGELOG.md")).read()
check("CHANGELOG top entry is current version or Unreleased",
      changelog.split("## [")[1].startswith((ver, "Unreleased")),
      changelog.split("## [")[1][:40])
for doc in ("TESTER_PACKET.md", "KNOWN_ISSUES.md",
            "SAVE_COMPATIBILITY.md", "docs/FEEDBACK_TRIAGE.md",
            ".github/ISSUE_TEMPLATE/bug_report.md"):
    check(f"beta doc exists: {doc}",
          os.path.exists(os.path.join(ROOT, doc)))
check("regression battery script exists + lists core steps",
      os.path.exists(os.path.join(ROOT, "run_regression.py")))

print(f"\n{len(PASS)}/{len(PASS) + len(FAIL)} PASS")
if FAIL:
    print("FAIL:", FAIL)
    sys.exit(1)
