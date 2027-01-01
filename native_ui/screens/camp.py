"""Training Camp: camp storyline timeline, camp ratings, and scrimmages.

Camp runs Sep 12-30 per training_camp.py CAMP_START=(9,12).

Tabs:
- Timeline: camp storyline from league.preseason_stories (read-only)
- Camp Ratings: per-scrimmage 1-10 player ratings, camp averages,
  standout flags, with right-click player context menu
- Scrimmages: Red vs White scrimmage log with 3 stars

Ratings data comes from training_camp.get_camp_table(team) which
returns [(player, ratings, avg, standout), ...]. Scrimmage data from
team.camp_scrimmages (list of dicts with date/red/white/stars).
"""
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QFrame,
    QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView, QPushButton,
)
from PySide6.QtCore import Qt

from .base import (ARCHETYPE_PILL, BaseScreen, apply_table_layout,
                   clear_layout, ovr_pill, SortItem, soul_hero,
                   people_panel, make_panel, team_accent)
from .spice import frac_colour, heatmap_panel
from native_ui.theme import style_text

# Training camp window (training_camp.py CAMP_START=(9,12), runs Sep 12-30).
CAMP_LABEL = "Sep 12 – 30"
ROSTER_LIMIT = 23

# --- camp picture (real roster data, no invented results) -------------
# NHL roster spots per group on a 23-man roster; locks sit safely above
# the cut line on paper, the bubble fights for the last spots.
GROUP_SPOTS = {"F": 14, "D": 7, "G": 2}
GROUP_LOCKS = {"F": 11, "D": 5, "G": 1}
GROUP_BUBBLE = {"F": 7, "D": 5, "G": 3}
GROUP_LABELS = {"F": "Forwards", "D": "Defence", "G": "Goalies"}


def _ovr(player):
    try:
        fn = getattr(player, "overall_rating", None)
        if callable(fn) and fn():
            return int(fn())
    except Exception:
        pass
    try:
        return int(getattr(player, "overall", 0) or 0)
    except Exception:
        return 0


def _group_of(player):
    from .base import player_pos
    pos = player_pos(player)
    if pos == "G":
        return "G"
    if pos in ("LD", "RD", "D"):
        return "D"
    return "F"


def camp_pool(team):
    """[(player, pool_label)] NHL + AHL + prospects, deduped by id."""
    out, seen = [], set()
    for attr, label in (("roster", "NHL"), ("ahl_roster", "AHL"),
                        ("prospects", "Prospect")):
        for pl in (getattr(team, attr, None) or []):
            pid = str(getattr(pl, "id", id(pl)))
            if pid in seen:
                continue
            seen.add(pid)
            out.append((pl, label))
    return out


def camp_picture(team):
    """Locks / bubble / outside per position group, sorted by OVR.

    Pure read of the real pool -- a paper depth chart for camp, not a
    result. Returns {group: {locks, bubble, outside, spots}} plus
    prospects-to-watch and the goalie list."""
    pool = camp_pool(team) if team is not None else []
    groups = {}
    for g in ("F", "D", "G"):
        rows = [(pl, lab) for pl, lab in pool if _group_of(pl) == g]
        rows.sort(key=lambda r: _ovr(r[0]), reverse=True)
        n_lock, n_bub = GROUP_LOCKS[g], GROUP_BUBBLE[g]
        groups[g] = {
            "locks": rows[:n_lock],
            "bubble": rows[n_lock:n_lock + n_bub],
            "outside": rows[n_lock + n_bub:],
            "spots": GROUP_SPOTS[g],
            "total": len(rows),
        }
    young = [(pl, lab) for pl, lab in pool
             if int(getattr(pl, "age", 99) or 99) <= 23]
    # What your scouts believe, never the sealed true potential.
    from native_ui.screens.fog_display import pot_band
    young.sort(key=lambda r: (float(pot_band(r[0], team=team)[1] or 0),
                              _ovr(r[0])), reverse=True)
    return {"groups": groups, "prospects": young[:6],
            "goalies": groups["G"]["locks"] + groups["G"]["bubble"]
            + groups["G"]["outside"],
            "pool_size": len(pool)}


class CampScreen(BaseScreen):
    title = "Training Camp"

    def _build_body(self):
        self._tabs = QTabWidget()

        # --- Timeline tab (existing functionality) ---
        timeline_page = QWidget()
        tl_layout = QVBoxLayout(timeline_page)
        tl_layout.setContentsMargins(0, 8, 0, 0)

        # Hero inside the battle board carries window/roster story;
        # no plain-text preamble above it (soul pass).
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._timeline = QWidget()
        self._timeline_layout = QVBoxLayout(self._timeline)
        self._timeline_layout.setSpacing(10)
        self._timeline_layout.setAlignment(Qt.AlignTop)
        self._scroll.setWidget(self._timeline)
        tl_layout.addWidget(self._scroll, 1)

        # --- Camp Ratings tab ---
        ratings_page = QWidget()
        rt_layout = QVBoxLayout(ratings_page)
        rt_layout.setContentsMargins(0, 8, 0, 0)

        # Soul header (hero + tiles) rebuilt per refresh; the old
        # bare muted status line over a narrow text table was the
        # lifeless page Caleb flagged.
        self._ratings_hero = QVBoxLayout()
        self._ratings_hero.setContentsMargins(0, 0, 0, 0)
        rt_layout.addLayout(self._ratings_hero)

        self._ratings_table = QTableWidget()
        self._ratings_table.setAlternatingRowColors(True)
        self._ratings_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows)
        self._ratings_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers)
        self._ratings_table.setSortingEnabled(True)
        self._ratings_table.verticalHeader().setVisible(False)
        # Right-click -> player context menu (EHM-style)
        self._ratings_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self._ratings_table.customContextMenuRequested.connect(
            self._on_ratings_context_menu)
        # Double-click -> open player profile
        self._ratings_table.cellDoubleClicked.connect(self._on_ratings_double_click)
        rt_layout.addWidget(self._ratings_table, 1)
        self._ratings_players = []  # parallel list of player objects

        # --- Scrimmages tab ---
        scrims_page = QWidget()
        sc_layout = QVBoxLayout(scrims_page)
        sc_layout.setContentsMargins(0, 8, 0, 0)

        self._scrims_hero = QVBoxLayout()
        self._scrims_hero.setContentsMargins(0, 0, 0, 0)
        sc_layout.addLayout(self._scrims_hero)

        self._scrims_table = QTableWidget()
        self._scrims_table.setColumnCount(4)
        self._scrims_table.setHorizontalHeaderLabels(
            ["Date", "Red – White", "Result", "3 Stars"])
        self._scrims_table.setAlternatingRowColors(True)
        self._scrims_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows)
        self._scrims_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers)
        self._scrims_table.setSortingEnabled(True)
        self._scrims_table.verticalHeader().setVisible(False)
        apply_table_layout(self._scrims_table, [120, 150, 150, 640])
        from .base import people_table_style
        people_table_style(self._scrims_table)
        self._scrims_table.verticalHeader().setDefaultSectionSize(38)
        sc_layout.addWidget(self._scrims_table, 1)

        # --- Refresh button ---
        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 8, 0, 0)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.setFixedWidth(120)
        refresh_btn.clicked.connect(self.refresh)
        btn_row.addWidget(refresh_btn)
        btn_row.addStretch()

        # --- Assemble ---
        self._tabs.addTab(timeline_page, "Timeline")
        self._tabs.addTab(ratings_page, "Camp Ratings")
        self._tabs.addTab(scrims_page, "Scrimmages")
        self._layout.addWidget(self._tabs, 1)
        self._layout.addLayout(btn_row)

    # --- data helpers -----------------------------------------------------
    def _team(self):
        try:
            team = getattr(self.game, "user_team", None)
            if team is None:
                gm = getattr(self.game, "game_manager", None)
                team = getattr(gm, "user_team", None) if gm else None
            return team
        except Exception:
            return None

    def _stories(self):
        """Return [(date_str, story)] from league.preseason_stories."""
        entries = []
        try:
            league = getattr(self.game, "league", None)
            if league is None:
                gm = getattr(self.game, "game_manager", None)
                league = getattr(gm, "league", None) if gm else None
            stories = getattr(league, "preseason_stories", None) or []
        except Exception:
            stories = []
        for s in stories:
            try:
                if isinstance(s, dict):
                    d, story = s.get("date"), s.get("story")
                elif isinstance(s, (list, tuple)) and len(s) >= 2:
                    d, story = s[0], s[1]
                else:
                    continue
                text = str(story or "").strip()
                if not text:
                    continue
                try:
                    date_str = d.strftime("%b %d")
                except Exception:
                    date_str = str(d) if d is not None else ""
                entries.append((date_str, text))
            except Exception:
                continue
        return entries

    def _roster_size(self):
        try:
            team = self._team()
            return len(getattr(team, "roster", None) or [])
        except Exception:
            return 0

    def _camp_rows(self):
        """Return [(player, ratings, avg, standout)] from training_camp."""
        try:
            import training_camp as _tc
        except Exception:
            return []
        team = self._team()
        if team is None:
            return []
        try:
            return list(_tc.get_camp_table(team) or [])
        except Exception:
            return []

    def _scrimmages(self):
        team = self._team()
        if team is None:
            return []
        return list(getattr(team, "camp_scrimmages", None) or [])

    def _tier_label(self, player):
        """User-facing talent tier label (never the numeric overall)."""
        try:
            from attribute_composites import talent_tier_for_player
            return talent_tier_for_player(player)
        except Exception:
            return "?"

    # --- timeline ---------------------------------------------------------
    def _clear_timeline(self):
        clear_layout(self._timeline_layout)

    def _story_card(self, date_str, text):
        card = QFrame()
        card.setObjectName("tile")
        card.setStyleSheet(
            f"QFrame#tile {{ border-left: 5px solid "
            f"{team_accent(self.game)}; }}")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 10, 14, 10)
        date_lbl = QLabel(date_str)
        date_lbl.setObjectName("tile-title")
        story_lbl = QLabel(text)
        style_text(story_lbl, "text_soft", 14)
        story_lbl.setWordWrap(True)
        layout.addWidget(date_lbl)
        layout.addWidget(story_lbl)
        return card

    def _refresh_timeline(self):
        stories = self._stories()
        self._clear_timeline()
        # Battle board from the real pool fills the tab before (and
        # after) any storyline exists -- paper depth chart, labelled.
        self._timeline_layout.addWidget(self._battle_board())
        if stories:
            head = QLabel("Camp storylines")
            head.setObjectName("section-header")
            self._timeline_layout.addWidget(head)
            for date_str, text in stories:
                self._timeline_layout.addWidget(
                    self._story_card(date_str, text))
        else:
            note = QLabel(
                "No camp storylines yet — scrimmage reports land here "
                "as camp days are played (see Camp Ratings / "
                "Scrimmages tabs). The battles above are the paper "
                "depth chart going in, not results.")
            style_text(note, "muted", 13)
            note.setWordWrap(True)
            self._timeline_layout.addWidget(note)


    # --- battle board (soul: hero + people-rows + bars) ----------------
    def _colours(self, team):
        try:
            from native_ui.team_colors import colors
            return colors(getattr(team, "team_name", "") or "")
        except Exception:
            return None

    def _open_player(self, player):
        try:
            self.main_window.show_player(player)
        except Exception:
            pass

    def _people(self, title, entries, accent, colours, team, empty):
        return people_panel(title, entries, accent=accent,
                            team_colours=colours, team=team,
                            on_click=self._open_player, empty=empty)

    def _battle_board(self):
        team = self._team()
        pic = camp_picture(team)
        accent = team_accent(self.game)
        colours = self._colours(team)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        if pic["pool_size"] == 0:
            lay.addWidget(soul_hero(
                "Training Camp Battles",
                f"Camp window {CAMP_LABEL} — no roster loaded yet. "
                "Start or load a career to see who is fighting for "
                "the 23 NHL spots.",
                [("In camp", 0), ("NHL spots", ROSTER_LIMIT),
                 ("Camp window", CAMP_LABEL)], accent))
            return host
        locks = sum(len(pic["groups"][g]["locks"]) for g in ("F", "D", "G"))
        bubble = sum(len(pic["groups"][g]["bubble"])
                     for g in ("F", "D", "G"))
        roster_size = self._roster_size()
        over = (f" Camp invites have the roster {roster_size - ROSTER_LIMIT} "
                "over the 23-man limit — cut/waiver decisions pending."
                if roster_size > ROSTER_LIMIT else "")
        tname = getattr(team, "team_name", "") or "Your club"
        lay.addWidget(soul_hero(
            f"{tname} — Training Camp Battles",
            f"{CAMP_LABEL} · {pic['pool_size']} in camp for "
            f"{ROSTER_LIMIT} NHL spots. Locks are safe on paper; the "
            f"bubble fights for the last spots.{over}",
            [("In camp", pic["pool_size"]), ("NHL spots", ROSTER_LIMIT),
             ("Locks", locks), ("On the bubble", bubble),
             ("Roster now", f"{roster_size}/{ROSTER_LIMIT}")], accent))
        def _camp_row(g):
            d = pic["groups"][g]
            open_spots = d["spots"] - len(d["locks"])
            return {"label": GROUP_LABELS[g],
                    "pos": g if g in ("G", "D") else "C",
                    "value": len(d["locks"]), "max": d["spots"],
                    "colour": frac_colour(
                        len(d["locks"]) / d["spots"] if d["spots"] else 0),
                    "right": f"{len(d['locks'])} locks · "
                             f"{len(d['bubble'])} bubble · "
                             f"{open_spots} of {d['spots']} spots open",
                    "pill": ("SETTLED" if open_spots <= 0 else
                             "WIDE OPEN" if open_spots >= 3 else
                             "FIGHT ON"),
                    "pill_kind": ("info" if open_spots <= 0 else
                                  "bad" if open_spots >= 3 else "warn")}
        lay.addWidget(heatmap_panel(
            "Locks vs bubble", [_camp_row(g) for g in ("F", "D", "G")],
            accent, team_name=tname,
            note="Filled cells = spots already locked on paper; "
                 "the bubble below fights for the rest."))

        # Single column: people-rows (face/#/pos/archetype/form/
        # morale/health/badge) overflow a half-width panel and
        # h-scroll the page (footage check 1280px). Bubble first --
        # that is the fight; locks below for reference.
        for g in ("F", "D"):
            d = pic["groups"][g]
            lay.addWidget(self._people(
                f"Camp battles — {GROUP_LABELS[g]} — bubble "
                f"({d['spots'] - len(d['locks'])} spots left · "
                f"{len(d['outside'])} outside)",
                [(pl, f"BUBBLE·{pool}") for pl, pool in d["bubble"]],
                accent, colours, team,
                "Nobody on the bubble."))
        roles = ["STARTER", "BACKUP", "THIRD", "FOURTH"]
        lay.addWidget(self._people(
            "Goalie battle — 2 NHL spots",
            [(pl, roles[i] if i < len(roles) else f"OUTSIDE·{pool}")
             for i, (pl, pool) in enumerate(pic["goalies"])],
            accent, colours, team, "No goalies in camp."))
        lay.addWidget(self._people(
            "Prospects to watch (age 23 & under)",
            [(pl, f"{pool}·{getattr(pl, 'age', '?')}")
             for pl, pool in pic["prospects"]],
            accent, colours, team,
            "No players 23 or under in camp."))
        for g in ("F", "D"):
            d = pic["groups"][g]
            lay.addWidget(self._people(
                f"Camp battles — {GROUP_LABELS[g]} — locks "
                f"({len(d['locks'])} of {d['spots']} spots)",
                [(pl, f"LOCK·{pool}") for pl, pool in d["locks"]],
                accent, colours, team,
                "No locks on paper yet."))
        lay.addWidget(make_panel(
            "Dates & next steps",
            [(line, "") for line in self._next_steps_lines()], accent))
        # Scroll host squeezed every panel into the viewport instead
        # of scrolling (film: overlapping people-rows). Size the
        # board to its content so the QScrollArea actually scrolls.
        _people_rows = sum(
            len(pic["groups"][g]["bubble"]) + len(pic["groups"][g]["locks"])
            for g in ("F", "D")) + len(pic["goalies"]) \
            + len(pic["prospects"])
        host.setMinimumHeight(430 + _people_rows * 48)
        return host

    def _next_steps_lines(self):
        lines = [f"Camp window: {CAMP_LABEL}"]
        cur = getattr(self.game, "current_date", None)
        try:
            from datetime import date as _date
            if cur is not None:
                start = _date(cur.year, 9, 12)
                end = _date(cur.year, 9, 30)
                if cur < start:
                    lines.append(f"Opens in {(start - cur).days} "
                                 f"day(s) — today is {cur:%b %d}.")
                elif cur <= end:
                    lines.append(f"Camp is on: day "
                                 f"{(cur - start).days + 1} of 19, "
                                 f"{(end - cur).days} day(s) left.")
                else:
                    lines.append("Camp has closed for this season.")
        except Exception:
            pass
        over = self._roster_size() - ROSTER_LIMIT
        if over > 0:
            lines.append(f"Roster is {over} over the {ROSTER_LIMIT}-man "
                         "limit — cuts/waivers due before opening night.")
        else:
            lines.append(f"Roster at {self._roster_size()}/"
                         f"{ROSTER_LIMIT} — bubble players are fighting "
                         "to take a spot, not just fill one.")
        lines += [
            "Scrimmage ratings: Camp Ratings tab; Red vs White "
            "results: Scrimmages tab.",
            "Cuts follow in early October: waiver-exempt players "
            "demote freely, others must clear waivers (Waivers screen).",
        ]
        return lines

    # --- ratings tab ------------------------------------------------------
    def _note_for(self, player, ratings, avg, standout):
        if standout:
            return "Standout"
        if avg and avg <= 4.5 and len(ratings) >= 2:
            return "Poor camp"
        try:
            age = int(getattr(player, "age", 99) or 99)
        except Exception:
            age = 99
        if age <= 21 and avg and avg >= 7.0 and len(ratings) >= 2:
            return "Pushing for a spot"
        return ""

    def _condition_str(self, player):
        try:
            import condition_ui as _cu
            c = _cu.get_condition(player)
            return f"{c} ({_cu.condition_label(c)})"
        except Exception:
            return "--"

    def _pos_str(self, player):
        from .base import player_pos
        return player_pos(player)

    def _refresh_ratings(self):
        rows = self._camp_rows()
        scrims = self._scrimmages()
        n_games = max((len(r) for _, r, _, _ in rows), default=0)

        # Status line: in session / final report / opens Sep 12
        try:
            import training_camp as _tc
            cur = getattr(self.game, "current_date", None)
            if _tc.is_camp_day(cur):
                status = (f"Camp in session — {len(scrims)} scrimmage(s) "
                          f"played. Camp closes September 30; cuts follow "
                          f"in early October.")
            elif rows:
                status = (f"Final camp report — {len(rows)} players "
                          f"attended, {len(scrims)} scrimmages.")
            else:
                status = "Camp opens September 12."
        except Exception:
            status = ""
        clear_layout(self._ratings_hero)
        _avgs = [(float(a), p) for p, _r, a, _s in rows if a]
        # PD-28: key= so an avg tie never compares Player > Player
        # (nondeterministic refresh crash found by qa_error_hunt).
        _top = max(_avgs, key=lambda t: t[0], default=(0.0, None))
        _standouts = sum(1 for *_x, s in rows if s)
        _pushing = sum(1 for p, r, a, s in rows
                       if self._note_for(p, r, a, s)
                       == "Pushing for a spot")
        self._ratings_hero.addWidget(soul_hero(
            "Camp Ratings — Red vs White",
            status or "Per-scrimmage 1–10 grades. Gold 8.5+, green "
                      "7.5+, white 6.0+, red below — same ramp as "
                      "every attribute bar. Double-click a player "
                      "for his card; right-click for actions.",
            [("Rated", len(rows)), ("Scrimmages", len(scrims)),
             ("Standouts", _standouts), ("Pushing for a spot", _pushing),
             ("Top average",
              f"{_top[0]:.1f} {getattr(_top[1], 'full_name', '')}"
              if _top[1] is not None else "—")],
            team_accent(self.game)))

        cols = (["Player", "Age", "Pos", "Archetype", "Tier"]
                + [f"S{i + 1}" for i in range(n_games)]
                + ["Avg", "Cond", "Note"])
        table = self._ratings_table
        table.setSortingEnabled(False)
        table.setColumnCount(len(cols))
        table.setHorizontalHeaderLabels(cols)
        table.setRowCount(len(rows) if rows else 1)
        self._ratings_players = []

        from .base import decorate_player_row, people_table_style
        people_table_style(table)
        table.verticalHeader().setDefaultSectionSize(36)
        if rows:
            for row, (p, ratings, avg, standout) in enumerate(rows):
                self._ratings_players.append(p)
                from .fog_display import archetype_label
                vals = [
                    str(getattr(p, "full_name", "?")),
                    str(getattr(p, "age", "?")),
                    self._pos_str(p),
                    archetype_label(p),
                    self._tier_label(p),
                ]
                for i in range(n_games):
                    try:
                        vals.append(f"{ratings[i]:.1f}"
                                    if i < len(ratings) else "--")
                    except Exception:
                        vals.append("--")
                try:
                    vals.append(f"{avg:.1f}")
                except Exception:
                    vals.append("--")
                vals.append(self._condition_str(p))
                vals.append(self._note_for(p, ratings, avg, standout))
                from PySide6.QtGui import QFont
                from native_ui.skin import QColor
                from native_ui.palette import rating_color
                for col, v in enumerate(vals):
                    item = SortItem(v)
                    if col == 0:
                        item.setData(Qt.UserRole + 1, p)
                    # Numeric columns sort numerically
                    if col in (1, 5 + n_games):  # Age, Avg
                        try:
                            item._sort_key = float(v)
                            item.setData(Qt.UserRole, item._sort_key)
                        except (ValueError, TypeError):
                            pass
                    if col >= 1:
                        item.setTextAlignment(Qt.AlignCenter)
                    # Scrimmage grades are 1-10: colour on the shared
                    # ramp x10 (8.5 gold / 7.5 green / 6.0 white /
                    # below red), never light blue.
                    if 5 <= col < 5 + n_games:
                        try:
                            _gv = float(v)
                            item.setForeground(
                                QColor(rating_color(_gv * 10)))
                            _f = QFont(); _f.setBold(True)
                            item.setFont(_f)
                        except (ValueError, TypeError):
                            pass
                    table.setItem(row, col, item)
                decorate_player_row(table, row, p, 0, 2, None)
                _arch = table.item(row, 3)
                if _arch is not None:
                    _arch.setData(Qt.UserRole + 2, ARCHETYPE_PILL[0])
                    _arch.setData(Qt.UserRole + 3, ARCHETYPE_PILL[1])
                    _arch.setTextAlignment(Qt.AlignCenter)
                    _arch.setToolTip(
                        f"Archetype: {_arch.text()} — how he plays")
                _tier = table.item(row, 4)
                if _tier is not None and _tier.text():
                    _tier.setData(Qt.UserRole + 2, "#263449")
                    _tier.setData(Qt.UserRole + 3, "#c7d0e0")
                _avg_item = table.item(row, 5 + n_games)
                if _avg_item is not None:
                    try:
                        _bg, _fg = ovr_pill(float(avg) * 10)
                        _avg_item.setData(Qt.UserRole + 2, _bg)
                        _avg_item.setData(Qt.UserRole + 3, _fg)
                    except (ValueError, TypeError):
                        pass
                _note = table.item(row, 7 + n_games)
                if _note is not None and _note.text():
                    _bg, _fg = {
                        "Standout": ("#e8b34b", "#1a1205"),
                        "Pushing for a spot": ("#14532d", "#bbf7d0"),
                        "Poor camp": ("#7f1d1d", "#fecaca"),
                    }.get(_note.text(), ("#263449", "#c7d0e0"))
                    _note.setData(Qt.UserRole + 2, _bg)
                    _note.setData(Qt.UserRole + 3, _fg)
        else:
            item = QTableWidgetItem(
                "No camp data yet — camp opens September 12.")
            table.setItem(0, 0, item)

        # Fill the page (ResizeToContents left a dead void right of
        # Note on film); BaseScreen distributes viewport slack.
        apply_table_layout(
            table,
            [250, 54, 58, 176, 112] + [56] * n_games + [68, 116, 176])
        table.setSortingEnabled(True)

    def _on_ratings_context_menu(self, pos):
        if not self.main_window:
            return
        try:
            from ..widgets.context_menu import EntityContextMenu
            row = self._ratings_table.rowAt(pos.y())
            if row < 0:
                return
            # Row order may differ from _ratings_players after sorting;
            # read the player object off the name cell instead.
            item = self._ratings_table.item(row, 0)
            player = (item.data(Qt.UserRole + 1)
                      if item is not None else None)
            if player is None:
                return
            is_user = False
            try:
                team = self._team()
                # Own AHL players too: roster-only hid Sign
                # Extension (and IR/waivers) for the whole affiliate.
                if team and player in (
                        list(getattr(team, "roster", None) or [])
                        + list(getattr(team, "ahl_roster", None) or [])):
                    is_user = True
            except Exception:
                pass
            menu = EntityContextMenu.player_menu(
                self.main_window, player, is_user_team=is_user)
            menu.exec(self._ratings_table.mapToGlobal(pos))
        except Exception:
            pass

    def _on_ratings_double_click(self, row, col):
        # Row order may differ from _ratings_players after sorting;
        # read the player object off the name cell instead.
        item = self._ratings_table.item(row, 0)
        player = (item.data(Qt.UserRole + 1)
                  if item is not None else None)
        if player is None:
            return
        try:
            self.main_window.show_player(player)
        except Exception:
            pass

    # --- scrimmages tab ---------------------------------------------------
    def _refresh_scrimmages(self):
        scrims = self._scrimmages()
        parsed = []
        for s in scrims:
            try:
                if isinstance(s, dict):
                    parsed.append((str(s.get("date", "")),
                                   int(s.get("red", 0) or 0),
                                   int(s.get("white", 0) or 0),
                                   [str(x) for x in
                                    (s.get("stars", []) or [])]))
                else:
                    parsed.append((str(getattr(s, "date", "")),
                                   int(getattr(s, "red", 0) or 0),
                                   int(getattr(s, "white", 0) or 0),
                                   [str(x) for x in
                                    (getattr(s, "stars", []) or [])]))
            except Exception:
                continue
        red_wins = sum(1 for _d, r, w, _s in parsed if r > w)
        white_wins = sum(1 for _d, r, w, _s in parsed if w > r)
        goals = sum(r + w for _d, r, w, _s in parsed)
        clear_layout(self._scrims_hero)
        self._scrims_hero.addWidget(soul_hero(
            "Scrimmages — Red vs White",
            f"{len(parsed)} scrimmage(s) played. The 3 stars feed "
            "the Camp Ratings averages; bubble players win spots "
            "here, not on paper."
            if parsed else
            "No scrimmages played yet — camp opens September 12. "
            "Red vs White results and the 3 stars land here as "
            "camp days are played.",
            [("Played", len(parsed)), ("Red wins", red_wins),
             ("White wins", white_wins),
             ("Draws", len(parsed) - red_wins - white_wins),
             ("Goals", goals)],
            team_accent(self.game)))

        table = self._scrims_table
        table.setSortingEnabled(False)
        table.setRowCount(len(parsed) if parsed else 1)
        if parsed:
            from PySide6.QtGui import QFont
            for row, (date, red, white, stars) in enumerate(parsed):
                result, bg, fg = (
                    ("RED WIN", "#7f1d1d", "#fecaca") if red > white
                    else ("WHITE WIN", "#f1f5f9", "#111827")
                    if white > red
                    else ("DRAW", "#263449", "#c7d0e0"))
                date_item = QTableWidgetItem(date)
                date_item.setTextAlignment(Qt.AlignCenter)
                table.setItem(row, 0, date_item)
                score_item = QTableWidgetItem(f"RED {red} – {white} WHITE")
                score_item.setTextAlignment(Qt.AlignCenter)
                _f = QFont(); _f.setBold(True); _f.setPixelSize(15)
                score_item.setFont(_f)
                table.setItem(row, 1, score_item)
                res_item = QTableWidgetItem(result)
                res_item.setData(Qt.UserRole + 2, bg)
                res_item.setData(Qt.UserRole + 3, fg)
                res_item.setTextAlignment(Qt.AlignCenter)
                table.setItem(row, 2, res_item)
                star_item = QTableWidgetItem(
                    "   ".join(f"★ {x}" for x in stars) or "—")
                _sf = QFont(); _sf.setBold(True)
                star_item.setFont(_sf)
                star_item.setToolTip(", ".join(stars))
                table.setItem(row, 3, star_item)
        else:
            table.setItem(0, 0, QTableWidgetItem(
                "No scrimmages played yet — camp opens September 12."))
            table.setSpan(0, 0, 1, 4)
        apply_table_layout(table, [120, 190, 150, 640])
        table.setSortingEnabled(True)

    # --- refresh ----------------------------------------------------------
    def refresh(self):
        self._refresh_timeline()
        self._refresh_ratings()
        self._refresh_scrimmages()
