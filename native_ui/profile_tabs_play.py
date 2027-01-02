# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The player page's Analytics and Scout Report tabs; mixed into PlayerProfileScreen."""
import logging

from PySide6.QtWidgets import QHBoxLayout, QLabel

from native_ui.profile_common import _is_goalie
from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text
from native_ui.widgets.attribute_bar import AttributeBar

_log = logging.getLogger(__name__)


class PlayTabs:
    # -- analytics -------------------------------------------------------------------

    def _tab_analytics(self, p, team, lay):
        from form_rating import form_average, form_band, game_ratings
        from native_ui.widgets.league_rank import LeagueRank, compare
        goalie = _is_goalie(p)
        where = "player_profile/_tab_analytics"
        st = safe_call(lambda: getattr(p, "stats", None), context=where)

        def n(name, kind=int):
            return safe_call(lambda: kind(getattr(st, name, 0) or 0), 0,
                             context=where)
        gp = n("games_played")
        form, ratings = form_average(p), game_ratings(p) or []
        if goalie:
            hero = [(str(gp), "Games", TOKENS["text_strong"]),
                    (str(n("wins")), "Wins", TOKENS["good"]),
                    (f"{n('save_percentage', float):.3f}", "Save %",
                     TOKENS["accent_light"]),
                    (f"{n('goals_against_average', float):.2f}",
                     "Goals against a game", TOKENS["warn2"])]
        else:
            g, a = n("goals"), n("assists")
            hero = [(str(gp), "Games", TOKENS["text_strong"]),
                    (str(g), "Goals", TOKENS["good"]),
                    (str(a), "Assists", TOKENS["accent_light"]),
                    (str(g + a), "Points", TOKENS["warn2"])]
        hero.append((f"{form:.1f} \u2605" if form is not None else "—",
                     "Form, out of 10", TOKENS["accent_light"]))
        self._hero_row(lay, hero)

        # Against the men who play where he plays.
        word = "goalies" if goalie else "defencemen" if str(getattr(
            getattr(p, "primary_position", None), "value", "")) in (
            "LD", "RD", "D") else "forwards"
        gm = self._resolve_gm()
        league = getattr(gm, "league", None) or getattr(
            self.game, "league", None)
        mates = [t for t in getattr(league, "teams", None) or ()
                 if getattr(t, "league_name", "") == getattr(
                     team, "league_name", None)]
        rows, size = safe_call(lambda: compare(p, mates), ([], 0),
                               context=where)
        rank, rv = self._panel(
            f"Next to the league's {word}",
            f"How many of the other {size} regulars he beats." if size
            else "")
        if rows:
            rv.addWidget(LeagueRank(rows), 1)
        else:
            self._empty_state(
                rv, "There isn't enough hockey behind him yet to compare "
                    "him with the league.",
                "it fills in once he and the others have played a few "
                "games.")
            self._finish_panel(rv)
        panels = [(rank, 5)]

        # Where he shoots from.
        shots, tracked = ([], 0) if goalie else self._his_shots(p, team)
        if shots:
            from native_ui.screens.analytics import RinkMapWidget
            ice, iv = self._panel(
                "Where he shoots from",
                f"His last {tracked} games. Green went in, blue was saved, "
                "grey missed or was blocked. Bigger is a better chance.")
            rink = RinkMapWidget()
            rink.setMinimumSize(250, 230)
            rink.set_shots(shots)
            iv.addWidget(rink, 1)
            goals = sum(str(s.get("outcome", "")).lower() == "goal"
                        for s in shots)
            worth = sum(float(s.get("xg", 0) or 0) for s in shots)
            gap = goals - worth
            iv.addWidget(self._note(
                f"{goals} goal{'' if goals == 1 else 's'} from "
                f"{len(shots)} tries that were worth {worth:.1f}. "
                + ("He is finishing better than his chances."
                   if gap > 1 else "The goals should come." if gap < -1
                   else "About what you would expect.")))
            panels.append((ice, 4))

        # Lately.
        late, fv = self._panel("Lately")
        if ratings:
            chips = QHBoxLayout()
            chips.setSpacing(10)
            for r in ratings:
                chip = QLabel(f"{r:.1f}")
                style_text(chip, TOKENS["good_light"] if r >= 6.5 else
                           TOKENS["danger_light"] if r <= 4.5 else
                           TOKENS["muted"], 20, 800,
                           extra="background: transparent;")
                chips.addWidget(chip)
            chips.addStretch()
            fv.addLayout(chips)
            fv.addWidget(self._note(
                f"His last {len(ratings)} games, newest on the right. "
                "5.0 is what you would expect from a man in his role."))
        else:
            self._empty_state(
                fv, "He has no graded games yet this season.",
                "every game he plays gets one.")
        facts = []
        if form is not None:
            facts.append(("Form", form_band(form)))
        streak = safe_call(lambda: int(getattr(
            p, "current_point_streak", 0) or 0), 0, context=where)
        if streak > 1:
            facts.append(("Points in a row", f"{streak} games"))
        for label, name in (
                ("Game-winning goals", "game_winning_goals"),
                ("Short-handed goals", "shorthanded_goals"),
                ("Empty-net goals", "empty_net_goals")):
            if not goalie and n(name):
                facts.append((label, str(n(name))))
        taken = n("faceoff_wins") + n("faceoff_losses")
        if taken >= 10:
            facts.append(("Faceoffs won",
                          f"{n('faceoff_wins') / taken:.0%} of {taken}"))
        self._kv_rows(fv, facts)
        self._analysts_view(fv, p, team, goalie)
        self._finish_panel(fv)
        panels.append((late, 4))
        self._cols(lay, panels)
        self._read_strip(lay, "In short", self._play_read(
            p, rows, word, form, form_band))

    @staticmethod
    def _play_read(p, rows, word, form, band):
        """Two sentences a scout would say."""
        last = str(getattr(p, "full_name", "He")).split()[-1]
        if not rows:
            return f"Too early to say much about {last} this season."
        order = sorted(rows, key=lambda r: -r[2])
        best, worst = order[0], order[-1]
        text = (f"{last} is among the league's best {word} for "
                f"{best[0].lower()} ({best[1]})" if best[2] >= 0.8 else
                f"{last}'s strongest figure is {best[0].lower()} "
                f"({best[1]})")
        if worst[2] <= 0.25:
            text += (f", and near the bottom for {worst[0].lower()} "
                     f"({worst[1]})")
        text += "."
        if form is not None:
            text += f" His form is {str(band(form)).lower()}."
        return text

    def _his_shots(self, p, team):
        """([shots], games) from the games whose shots were recorded."""
        pid, name = getattr(p, "id", None), getattr(p, "full_name", "")
        games = [g for g in getattr(team, "analytics_games", None) or ()
                 if isinstance(g, dict)]
        shots = [s for g in games for s in g.get("shots") or ()
                 if isinstance(s, dict) and (
                     (pid is not None and s.get("shooter_id") == pid)
                     or (name and s.get("shooter") == name))]
        return shots, len(games)

    def _analysts_view(self, v, p, team, goalie):
        """Your analysts' estimates. A better department is surer."""
        where = "player_profile/_analysts_view"
        import advanced_metrics as am
        club = self._user_team() or team
        day = str(getattr(self._resolve_gm(), "current_date", "") or "")
        lens = safe_call(lambda: (
            am.display_goalie_metrics if goalie
            else am.display_skater_metrics)(p, club, day), None,
            context=where)
        if lens is None:
            return
        values, sure = lens.values, lens.ci

        def row(words, field, text, unit=1.0):
            if field not in values:
                return
            near = sure.get(field)
            out = text(values[field])
            if near:
                out += f", give or take {near * unit:.{0 if near * unit >= 1 else 1}f}"
            self._kv_rows(v, [(words, out)])
        v.addWidget(self._section_title("What your analysts reckon"))
        if goalie:
            row("Goals saved beyond an average goalie", "gsax",
                "{:+.0f}".format)
            row("Nights he gave you a chance", "qs_pct", "{:.0%}".format, 100)
        else:
            row("Goals his chances were worth", "ixg", "{:.0f}".format)
            row("Share of the chances when he's on", "xgf_pct",
                "{:.0f}%".format)
            row("Share of the shots when he's on", "cf_pct", "{:.0f}%".format)
            row("Shifts started near their net", "oz_pct", "{:.0f}%".format)
        v.addWidget(self._note(
            "Estimates, not counts. Better analysts come closer."))

    # -- scout -------------------------------------------------------------------------

    def _tab_scout(self, p, team, lay):
        own = self._is_own(p)
        # Readiness is an internal call-up tool (true-overall based):
        # own organisation only, never a leak on other clubs' players.
        score = base = None
        deltas = []
        if own:
            try:
                import prospect_development as pd
                base = pd.callup_readiness(p)
                score, deltas = pd.situational_readiness(
                    p, self._user_team())
            except Exception:
                score = base = None
        pot_text = ""
        try:
            from native_ui.screens.fog_display import pot_band
            pot_text = pot_band(p, self._user_team())[0]
        except Exception:
            pot_text = str(safe_call(
                lambda: getattr(p, "potential_grade", "") or "—", "—",
                context='player_profile/_tab_scout'))
        scout = report = None
        try:
            import scout_perception as _sp
            scout, report = _sp.resolve_tab_scout(self._user_team(), p)
        except Exception:
            _sp = None
        viewings = safe_call(lambda: int(getattr(report, "viewings", 0)
                                         or 0), 0,
                             context='player_profile/_tab_scout') if report else 0
        self._hero_row(lay, [
            (f"{score:.0f}" if score is not None else "—",
             "NHL readiness" if own else "Readiness (own club only)",
             TOKENS["good"]),
            (pot_text or "—", "Potential band", TOKENS["warn2"]),
            (str(viewings), "Scout viewings", TOKENS["accent_light"]),
            (str(safe_call(lambda: getattr(report, "accuracy", "—")
                           if report else "—", "—",
                           context='player_profile/_tab_scout')),
             "Report accuracy", TOKENS["text_strong"]),
        ])
        # Readiness panel
        read, rv = self._panel("NHL Readiness")
        if own and score is not None:
            rv.addWidget(AttributeBar("Readiness", int(round(score)),
                                      card=True))
            self._kv_rows(rv, [("On talent alone", f"{base:.0f}")])
            for label, d in deltas:
                sign = "+" if d > 0 else ""
                self._kv_rows(rv, [(str(label), f"{sign}{d:.1f}")])
            if not deltas:
                rv.addWidget(self._note(
                    "No situational adjustments right now — no injury "
                    "hole, coach or audition effect moving the number."))
        elif own:
            self._empty_state(
                rv, "Readiness couldn't be computed for this player.",
                "check he is on your roster/AHL/prospect list, then "
                "reopen the card.")
        else:
            self._empty_state(
                rv, "Readiness is your club's internal call-up grade — "
                    "it isn't computed on other clubs' players, and "
                    "theirs isn't visible to you.",
                "judge him on the scouted attributes and potential "
                "band here; acquire him and readiness appears.")
        fam = safe_call(lambda: dict(getattr(
            p, "position_familiarity", {}) or {}), {},
            context='player_profile/_tab_scout') or {}
        if fam:
            rv.addWidget(self._section_title("Position Familiarity"))
            for pos, val in sorted(fam.items(), key=lambda kv: -kv[1]):
                rv.addWidget(AttributeBar(str(pos), int(round(val)),
                                          card=True))
        prog = safe_call(lambda: getattr(p, "offseason_program", None),
                         None, context='player_profile/_tab_scout')
        if isinstance(prog, dict) and prog:
            self._kv_rows(rv, [("Offseason program",
                                f"{prog.get('focus', '')} · "
                                f"{prog.get('intensity', '')}".strip(" ·"))])
        goal = safe_call(lambda: getattr(p, "season_goal", None), None,
                         context='player_profile/_tab_scout')
        if isinstance(goal, dict) and goal:
            self._kv_rows(rv, [("Season goal",
                                f"{goal.get('type', '')} "
                                f"{goal.get('target', '')}".strip())])
        self._finish_panel(rv, "Around 68 he can fill in; at 88 he walks "
                               "into any line-up.")
        # Report panel
        rep, pv = self._panel("Scout Report")
        if _sp is None:
            self._empty_state(pv, "Scouting module unavailable.",
                              "reopen the card; if it persists the "
                              "save's scouting data is damaged.")
        elif scout is None:
            self._empty_state(
                pv, "No scout has viewed this player yet, so there is "
                    "no filed report — only the public belief on the "
                    "right.",
                "assign a scout from the Scouting screen and file "
                "viewings; accuracy and notes land here.")
        else:
            try:
                import analytics_scouting as _as
                record = safe_call(lambda: _as.scout_record_line(scout),
                                   "no graded calls yet",
                                   context='player_profile/_tab_scout') \
                    or "no graded calls yet"
            except Exception:
                record = "no graded calls yet"
            self._kv_rows(pv, [
                ("Scout", safe_call(lambda: _sp.scout_display_name(scout),
                                    "?", context='player_profile/_tab_scout')),
                ("Record", record),
                ("Report grade, times seen",
                 f"{safe_call(lambda: getattr(report, 'accuracy', 'F'), 'F', context='player_profile/_tab_scout') if report else 'F'}"
                 f"  •  {viewings}"),
            ])
            try:
                import scouting as _sc
                pot = safe_call(lambda: _sc.report_potential_display(
                    report, p), "?", context='player_profile/_tab_scout')
            except Exception:
                pot = "?"
            self._kv_rows(pv, [("Potential (report)", str(pot))])
            strengths, weaknesses = safe_call(
                lambda: _sp.perceived_strengths_weaknesses(p, scout, report),
                ([], []), context='player_profile/_tab_scout')
            if strengths:
                pv.addWidget(self._section_title("Strengths"))
                for s in strengths:
                    pv.addWidget(self._kv("•", str(s)))
            if weaknesses:
                pv.addWidget(self._section_title("Weaknesses"))
                for w in weaknesses:
                    pv.addWidget(self._kv("•", str(w)))
            notes = ""
            if report and safe_call(lambda: getattr(report, "notes", ""),
                                    "", context='player_profile/_tab_scout'):
                notes = str(report.notes)[:600]
            if notes:
                pv.addWidget(self._section_title("Scout Notes"))
                pv.addWidget(self._note(notes))
        self._finish_panel(pv, "One scout's opinion. Send another for a "
                               "second one.")
        self._cols(lay, [(read, 1), (rep, 1)])
        self._read_strip(
            lay, "Scout read",
            (f"Readiness {score:.0f} against a {base:.0f} base. "
             if score is not None and base is not None else
             "No internal readiness grade on another club's player. ")
            + f"Potential band {pot_text or '—'}"
            + (f" from {viewings} viewing(s) on file."
               if viewings else
               " with no viewings on file — that band is public "
               "consensus, not your staff's word. Assign a scout "
               "before you pay for the ceiling."))
