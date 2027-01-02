"""Identity, Coach and Practice on the Tactics page.

Each tab is built by one function that fills `lay` for a TacticsScreen;
the acting (install, suggest, enforce, save) stays on the screen.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout,
)

import tactics as _tx
from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text
from native_ui.widgets.system_board import SystemBoard

from .base import clear_layout, portrait
from .history_book import bar, man_row


_PICK = (f"QPushButton#pick-card {{ border: 1px solid {TOKENS['border']};"
         " border-radius: 8px; background: transparent; }"
         "QPushButton#pick-card:hover { border-color: "
         f"{TOKENS['accent']}; }}"
         f"QPushButton#pick-card:checked {{ border: 2px solid "
         f"{TOKENS['accent']}; background: {TOKENS['surface_alt']}; }}")


def text(words, tone="text_soft", px=13, weight=400, wrap=True):
    lab = QLabel(words)
    lab.setWordWrap(wrap)
    style_text(lab, tone, px, weight)
    return lab


def tile(title="", note=""):
    box = QFrame()
    box.setObjectName("tile")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(14, 10, 14, 12)
    lay.setSpacing(6)
    if title:
        lay.addWidget(text(title, "text_strong", 15, 700))
    if note:
        lay.addWidget(text(note, "muted", 12))
    return box, lay


def suit(player, modules):
    """0..100: how much a skater's game is what these systems ask for."""
    fits = [_tx.player_system_fit(player, key, cat)
            for cat, key in modules.items()
            if (_tx.CATALOGS.get(cat, {}).get(key) or {}).get("wants")]
    return 100 * (sum(fits) / len(fits) - 0.6) / 0.6 if fits else 50.0


def squad_suit(skaters, modules):
    return (sum(suit(p, modules) for p in skaters) / len(skaters)
            if skaters else 50.0)


def _opener(screen):
    def go(p):
        show = getattr(screen.main_window, "show_player", None)
        if callable(show):
            show(p)
    return go


# -- identity -------------------------------------------------------------

def build_identity(screen, lay, names, active, familiarity):
    """Three ways to play, drawn, and which of your men each one suits."""
    team, skaters = screen._team, screen._skaters(screen._team)
    lay.addWidget(text(
        f"Running now: {names(active)}. Your room knows it "
        f"{familiarity:.0f} out of 100. A new identity changes all seven "
        "systems at once, and the men need some weeks to learn it."))
    plans = _tx.IDENTITY_PRESETS
    scores = {k: squad_suit(skaters, p["modules"]) for k, p in plans.items()}
    now = squad_suit(skaters, _tx.team_tactics(team))
    row = QHBoxLayout()
    row.setSpacing(12)
    for key, plan in plans.items():
        mods = plan["modules"]
        box, bl = tile(names(key))
        bl.addWidget(text(screen_words(plan["tagline"]), "muted", 12))
        pics = QHBoxLayout()
        for cat in ("forecheck", "neutral_zone"):
            col = QVBoxLayout()
            col.setSpacing(2)
            board = SystemBoard(cat, mods[cat])
            board.setFixedHeight(122)
            board.setMinimumWidth(130)
            col.addWidget(board)
            name = text(short_name(cat, mods[cat]), "text_soft", 11)
            name.setAlignment(Qt.AlignHCenter)
            col.addWidget(name)
            pics.addLayout(col)
        bl.addLayout(pics)
        best = scores[key] == max(scores.values())
        gap = scores[key] - now
        bl.addWidget(text(
            ("Suits your men best of the three" if best else
             "Suits your men better than what you run" if gap > 2 else
             "Suits your men worse than what you run" if gap < -2 else
             "Suits your men about as well as what you run"),
            "good" if best else "danger" if gap < -2 else "text_soft",
            13, 600))
        bl.addWidget(bar(scores[key] / 100, "good" if best else "accent"))
        ranked = sorted(skaters, key=lambda p: -suit(p, mods))
        for title, men, tone in (("Made for it", ranked[:3], "good"),
                                 ("Would struggle", ranked[-2:], "danger")):
            if not men:
                continue
            bl.addWidget(text(title, "muted", 12))
            for p in men:
                bl.addWidget(man_row(
                    p, f"{suit(p, mods):.0f} out of 100", tone,
                    _opener(screen), 36))
        btn = QPushButton("Current Identity" if active == key
                          else "Install Identity")
        btn.setEnabled(active != key)
        btn.setProperty("preset_key", key)
        btn.setToolTip(screen_words(plan["blurb"]))
        if active != key:
            btn.setObjectName("primary-btn")
            btn.clicked.connect(screen._on_install_preset)
        bl.addStretch()
        bl.addWidget(btn)
        row.addWidget(box, 1)
    lay.addLayout(row)
    lay.addStretch(1)


def screen_words(words):
    return str(words or "").replace(" — ", ", ").replace("--", ",")


def short_name(cat, key):
    name = str(_tx.CATALOGS.get(cat, {}).get(key, {}).get("name", key))
    return name.split(" (")[0]


# -- coach ----------------------------------------------------------------

def build_coach(screen, lay, coach, style, control, labels, staged, acts):
    """The man himself, who holds the pen, and where the two of you
    differ. `acts`: (button text, what it does, function, primary)."""
    team = screen._team
    top = QFrame()
    top.setObjectName("tile")
    tl = QHBoxLayout(top)
    tl.setContentsMargins(16, 14, 16, 14)
    tl.setSpacing(16)
    face = QLabel()
    pic = portrait(coach, 104)
    if pic is not None:
        face.setPixmap(pic)
    tl.addWidget(face)
    words = QVBoxLayout()
    words.setSpacing(4)
    name = str(getattr(coach, "full_name", "Coach"))
    words.addWidget(text(name, "text_strong", 20, 700))
    years = getattr(coach, "years_with_team", None)
    words.addWidget(text(
        f"{style}" + (f", {years} year{'s' if years != 1 else ''} here"
                      if years else ", first season here"), "muted", 13))
    words.addWidget(text(
        "He holds the pen. He may change systems between periods, and "
        "yours wait until he agrees." if control == "coach" else
        "You hold the pen. He coaches the systems you put up.",
        "text_strong", 14))
    trust = int(safe_call(lambda: getattr(coach, "gm_trust", 70), 70) or 0)
    words.addWidget(text(f"Trust in you: {trust} out of 100", "text_soft", 12))
    words.addWidget(bar(trust / 100, "good" if trust >= 60 else
                        "gold" if trust >= 35 else "danger"))
    tl.addLayout(words, 1)
    pens = QVBoxLayout()
    for who, label in (("coach", "Coach Controls"), ("gm", "I Control")):
        b = QPushButton(label)
        b.setProperty("control_who", who)
        b.setObjectName("primary-btn" if control == who else "")
        b.setEnabled(control != who)
        b.clicked.connect(screen._on_set_control)
        pens.addWidget(b)
    pens.addStretch()
    tl.addLayout(pens)
    lay.addWidget(top)

    row = QHBoxLayout()
    row.setSpacing(12)
    prefs = _tx.ensure_coach_tactics(coach, team) or {}
    mine = _tx.team_tactics(team) or {}
    cats = [c for c, _l, _a in _tx.ALL_CATEGORIES]
    same = sum(prefs.get(c) == mine.get(c) for c in cats)
    box, bl = tile("His hockey and yours",
                   f"You agree on {same} of {len(cats)}")
    grid = QGridLayout()
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(8)
    grid.setColumnStretch(1, 1)
    grid.setColumnStretch(2, 1)
    for c, head in enumerate(("", "On the board", "He would run")):
        grid.addWidget(text(head, "muted", 12), 0, c)
    for i, cat in enumerate(cats, 1):
        want, cur = prefs.get(cat), mine.get(cat)
        agree = want == cur or not want
        grid.addWidget(text(labels[cat], "text_soft", 13, wrap=False), i, 0)
        grid.addWidget(text(short_name(cat, cur), "text_strong", 13, 600),
                       i, 1)
        grid.addWidget(text("The same" if agree else short_name(cat, want),
                            "good" if agree else "gold", 13, 600), i, 2)
    bl.addLayout(grid)
    bl.addStretch()
    row.addWidget(box, 3)

    box, bl = tile("Talk it over", "Staged changes: " + (
        "; ".join(staged) if staged else
        "none. While he holds the pen, what you pick on the Systems tab "
        "waits here." if control == "coach" else
        "none. What you pick on the Systems tab goes straight up."))
    for label, note, fn, primary in acts:
        b = QPushButton(label)
        if primary:
            b.setObjectName("primary-btn")
        b.clicked.connect(lambda _=False, f=fn: f())
        bl.addWidget(b)
        bl.addWidget(text(note, "muted", 12))
    screen._coach_suggest_out = text(screen._coach_msg, "text_strong", 13)
    bl.addWidget(screen._coach_suggest_out)
    bl.addStretch()
    row.addWidget(box, 2)
    lay.addLayout(row)
    lay.addStretch(1)


# -- practice -------------------------------------------------------------

def _gain(focus, calc):
    """What a week of this does, from the same sum the week itself uses."""
    eff = calc["effectiveness"]
    return {
        "systems": f"The room learns your systems, +{2 * eff:.1f}",
        "special_teams": f"The units learn their systems, +{2 * eff:.1f}",
        "conditioning": f"Team fatigue down {12 * eff:.0f}",
        "skills": "Your three youngest get extra work",
        "recovery": f"Team fatigue down 20, morale up {2 * eff:.1f}",
    }.get(focus, "")


def build_practice(screen, lay, plan):
    """Pick the week, see what it gives and who pays for it."""
    import dressing_room as dr
    team = screen._team
    coach = dr._room_head_coach(team)
    screen._practice_focus = plan.get("focus", "systems")
    screen._practice_intensity = plan.get("intensity", "moderate")

    box, bl = tile("This week's practice",
                   "Runs every Sunday until you change it")
    focus_row = QHBoxLayout()
    focus_row.setSpacing(8)
    screen._focus_pills = []
    gains = {}
    for key, label in screen._foci_labels.items():
        b = QPushButton()
        b.setCheckable(True)
        b.setObjectName("pick-card")
        b.setStyleSheet(_PICK)
        b.setMinimumHeight(88)
        cl = QVBoxLayout(b)
        cl.setContentsMargins(12, 8, 12, 8)
        cl.setSpacing(3)
        gains[key] = text("", "text_soft", 12)
        for lab in (text(label, "text_strong", 14, 700), gains[key]):
            lab.setAttribute(Qt.WA_TransparentForMouseEvents)
            cl.addWidget(lab)
        cl.addStretch()
        b.setChecked(key == screen._practice_focus)
        b.setProperty("focus_key", key)
        b.clicked.connect(screen._on_focus_pill)
        screen._focus_pills.append(b)
        focus_row.addWidget(b, 1)
    bl.addLayout(focus_row)

    row = QHBoxLayout()
    row.addWidget(text("How hard", "muted", 12, wrap=False))
    screen._int_pills = []
    for key, label in screen._int_labels.items():
        pill = screen._make_pill(label, active=key ==
                                 screen._practice_intensity)
        pill.setProperty("intensity_key", key)
        pill.clicked.connect(screen._on_intensity_pill)
        screen._int_pills.append(pill)
        row.addWidget(pill)
    screen._bag_check = QCheckBox("Bag skate")
    screen._bag_check.setToolTip(
        "Skate them until it hurts. +2% for one game; costs the coach's "
        "trust in you, more each time")
    screen._bag_check.setChecked(bool(plan.get("bag_skate", False)))
    row.addWidget(screen._bag_check)
    row.addStretch()
    save = QPushButton("Set Weekly Practice Plan")
    save.setObjectName("primary-btn")
    save.clicked.connect(screen._on_save_practice)
    row.addWidget(save)
    bl.addLayout(row)
    screen._practice_out = text("", "good", 13, 600)
    screen._practice_out.hide()
    bl.addWidget(screen._practice_out)
    lay.addWidget(box)

    row = QHBoxLayout()
    row.setSpacing(12)
    box, screen._pay_lay = tile()
    row.addWidget(box, 1)
    box, bl = tile("Room context", "What a hard week lands on")
    roster = list(getattr(team, "roster", None) or [])
    tired = dr.team_fatigue(team)
    bl.addWidget(text(f"Team fatigue {tired:.0f} out of 100", "text_soft"))
    bl.addWidget(bar(tired / 100, "danger" if tired > 60 else
                     "gold" if tired > 35 else "good"))
    weary = sorted((p for p in roster if isinstance(
        getattr(p, "condition", None), (int, float))),
        key=lambda p: p.condition)
    hurt = [p for p in roster if getattr(p, "is_injured", False)]
    for p in hurt[:3]:
        bl.addWidget(man_row(p, "Injured, sits this week out", "danger",
                             _opener(screen), 38))
    for p in [p for p in weary if p not in hurt][:5 - min(3, len(hurt))]:
        bl.addWidget(man_row(
            p, f"Condition {p.condition:.0f}",
            "gold" if p.condition < 75 else "text_soft",
            _opener(screen), 38))
    bl.addStretch()
    row.addWidget(box, 1)

    box, bl = tile("Lately")
    receipts = dr.ensure_dressing_room_fields(team).get(
        "practice_receipts") or []
    shown = 0
    for rec in reversed(receipts[-5:]):
        lines = rec.get("lines") or []
        if lines:
            when = str(rec.get("date") or "")[:10]
            bl.addWidget(text(when or "Last week", "muted", 11))
            bl.addWidget(text(screen_words(lines[0]).replace(
                " -> ", " to "), "text_soft", 12))
            shown += 1
    if not shown:
        bl.addWidget(text("No practice week has run yet. The first one is "
                          "on Sunday.", "muted", 12))
    bl.addStretch()
    row.addWidget(box, 1)
    lay.addLayout(row)
    lay.addStretch(1)

    def paint():
        """Gains and grumbles for what is picked now."""
        for key, lab in gains.items():
            lab.setText(_gain(key, dr.practice_effectiveness(
                team, coach, key, screen._practice_intensity)))
        calc = dr.practice_effectiveness(
            team, coach, screen._practice_focus, screen._practice_intensity)
        harsh = calc["load"] * (0.5 + calc["demanding"])
        like, hate = [], []
        bag = screen._bag_check.isChecked()
        for p in roster:
            kind = dr._engagement_key(p)
            if kind == "thrives_on_structure" and (harsh > 1.2 or bag):
                like.append(p)
            elif kind in ("veteran_autonomy", "needs_freedom") or (
                    kind == "fragile_confidence"):
                hate.append(p)
        lay2 = screen._pay_lay
        clear_layout(lay2)
        lay2.addWidget(text("How they take it", "text_strong", 15, 700))
        lay2.addWidget(text(
            (f"{len(hate)} don't like being pushed this hard" if harsh > 1
             else f"{len(hate)} grumble a little")
            + (f", {len(like)} want it" if like else ""), "muted", 12))
        for p in hate[:4]:
            lay2.addWidget(man_row(
                p, f"Loses about {max(0.5, harsh):.1f} morale"
                if dr._engagement_key(p) != "fragile_confidence" else
                "Low on confidence", "danger", _opener(screen), 38))
        for p in like[:5 - min(4, len(hate))]:
            lay2.addWidget(man_row(p, "Likes a hard week", "good",
                                   _opener(screen), 38))
        helpers = [a["name"] for a in calc["assistants"] if a["matched"]]
        lay2.addWidget(text(
            ("Running it with the head coach: " + ", ".join(helpers) + "."
             if helpers else "No assistant specialises in this."),
            "text_soft", 12))
        lay2.addStretch()

    screen._paint_practice = paint
    screen._bag_check.toggled.connect(lambda _on: paint())
    paint()
