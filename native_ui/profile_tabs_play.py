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

    def _basic_analytics(self, p, goalie):
        gp = safe_call(lambda: int(getattr(p, "games_played", 0) or 0), 0, context='player_profile/_basic_analytics') or 1
        if goalie:
            w = safe_call(lambda: int(getattr(p, "wins", 0) or 0), 0, context='player_profile/_basic_analytics')
            sv = safe_call(lambda: float(getattr(p, "save_percentage", 0) or 0), 0, context='player_profile/_basic_analytics')
            gaa = safe_call(lambda: float(getattr(p, "goals_against_avg", 0) or 0), 0, context='player_profile/_basic_analytics')
            return [("Goaltending -- Basic",
                     [("Wins", str(w), ""), ("Save %", f"{sv:.3f}", ""),
                      ("GAA", f"{gaa:.2f}", "")])]
        g = safe_call(lambda: int(getattr(p, "goals", 0) or 0), 0, context='player_profile/_basic_analytics')
        a = safe_call(lambda: int(getattr(p, "assists", 0) or 0), 0, context='player_profile/_basic_analytics')
        sog = safe_call(lambda: int(getattr(p, "shots", 0) or 0), 0, context='player_profile/_basic_analytics')
        return [("Offense -- Basic",
                 [("Goals / game", f"{g / gp:.2f}", ""),
                  ("Points / game", f"{(g + a) / gp:.2f}", ""),
                  ("Shooting %", f"{(g / sog * 100) if sog else 0:.1f}%", ""),
                  ("Shots", str(sog), "")])]

    def _tab_analytics(self, p, team, lay):
        goalie = _is_goalie(p)
        sections = None
        lens_info = ""
        try:
            import advanced_metrics as am
            import dataclasses as _dc
            lens = None
            user_team = self._user_team() or team
            date_str = str(safe_call(lambda: getattr(self.game,
                                                 "current_date", ""), "", context='player_profile/_tab_analytics'))
            try:
                if user_team is not None:
                    lens = (am.display_goalie_metrics(p, user_team, date_str)
                            if goalie
                            else am.display_skater_metrics(p, user_team,
                                                           date_str))
            except Exception:
                lens = None

            def _val(field, fallback):
                try:
                    if lens is not None and field in lens.values:
                        return lens.values[field]
                except Exception:
                    pass
                return fallback

            def _with_ci(field, text, pct100=False):
                try:
                    if lens is not None and field in lens.ci:
                        ci = lens.ci[field]
                        if text.rstrip().endswith("%"):
                            return (f"{text} ±{ci:.1f} pts" if pct100
                                    else f"{text} ±{ci * 100:.1f} pts")
                        return f"{text} ±{ci:.1f}"
                except Exception:
                    pass
                return text

            def _gloss(key):
                return safe_call(lambda: am.GLOSSARY.get(key, ""), "", context='player_profile/_gloss')

            if lens is not None:
                lens_info = (f"{safe_call(lambda: lens.tier, '', context='player_profile/_tab_analytics')}  "
                             f"as of {safe_call(lambda: lens.as_of, '', context='player_profile/_tab_analytics')}")
            if goalie:
                m = _dc.asdict(am.goalie_advanced(p))
                sections = [
                    ("Goaltending -- Above Expected", [
                        ("GSAx", _with_ci("gsax",
                                          f"{_val('gsax', m['gsax']):+.1f}"),
                         _gloss("GSAx")),
                        ("GSAA", f"{_val('gsaa', m['gsaa']):+.1f}",
                         _gloss("GSAA")),
                        ("High-danger SV%",
                         _with_ci("hdsv_pct",
                                   f"{_val('hdsv_pct', m['hdsv_pct']):.3f}"),
                         _gloss("HDSV%")),
                        ("Quality-start %",
                         _with_ci("qs_pct",
                                   f"{_val('qs_pct', m['qs_pct']):.1%}"),
                         _gloss("QS%")),
                    ]),
                    ("Workload", [
                        ("Save %", f"{_val('sv_pct', m['sv_pct']):.3f}", ""),
                        ("GAA", f"{_val('gaa', m['gaa']):.2f}", ""),
                        ("Shots against / 60",
                         f"{_val('sa_per60', m['sa_per60']):.1f}", ""),
                    ]),
                ]
            else:
                m = _dc.asdict(am.skater_advanced(p))
                sections = [
                    ("Offense -- Finishing & Creation", [
                        ("Shooting %",
                         f"{_val('sh_pct', m['sh_pct']):.1f}%",
                         _gloss("SH%")),
                        ("Individual xG",
                         _with_ci("ixg", f"{_val('ixg', m['ixg']):.1f}"),
                         _gloss("ixG")),
                        ("Goals / 60",
                         f"{_val('g_per60', m['g_per60']):.2f}", ""),
                        ("Points / 60",
                         f"{_val('p_per60', m['p_per60']):.2f}",
                         _gloss("P/60")),
                        ("Game Score",
                         f"{_val('game_score', m['game_score']):.1f}",
                         _gloss("Game Score")),
                    ]),
                    ("Possession -- Driving Play", [
                        ("Corsi %",
                         _with_ci("cf_pct",
                                   f"{_val('cf_pct', m['cf_pct']):.1f}%", True),
                         _gloss("CF%")),
                        ("Fenwick %",
                         _with_ci("ff_pct",
                                   f"{_val('ff_pct', m['ff_pct']):.1f}%", True),
                         _gloss("FF%")),
                        ("Expected-goal share",
                         _with_ci("xgf_pct",
                                   f"{_val('xgf_pct', m['xgf_pct']):.1f}%",
                                   True),
                         _gloss("xGF%")),
                        ("Offensive-zone starts",
                         _with_ci("oz_pct",
                                   f"{_val('oz_pct', m['oz_pct']):.1f}%", True),
                         _gloss("OZ%")),
                    ]),
                    ("Defense & Luck", [
                        ("PDO",
                         _with_ci("pdo", f"{_val('pdo', m['pdo']):.3f}"),
                         _gloss("PDO")),
                        ("Hits", str(int(_val("hits", m["hits"]))), ""),
                        ("Blocked shots",
                         str(int(_val("blocks", m["blocks"]))), ""),
                    ]),
                ]
        except Exception:
            sections = None
        if not sections:
            sections = self._basic_analytics(p, goalie)
        st = safe_call(lambda: getattr(p, "stats", None),
                       context='player_profile/_tab_analytics')
        gp = safe_call(lambda: int(getattr(st, "games_played", 0) or 0), 0,
                       context='player_profile/_tab_analytics')
        grades = [float(g) for g in (safe_call(
            lambda: list(getattr(p, "recent_game_grades", []) or []), [],
            context='player_profile/_tab_analytics') or [])
            if isinstance(g, (int, float))]
        if goalie:
            hero = [(str(gp), "Games", TOKENS["text_strong"]),
                    (str(safe_call(lambda: int(getattr(st, "wins", 0) or 0),
                                   0, context='player_profile/_tab_analytics')),
                     "Wins", TOKENS["good"]),
                    (f"{safe_call(lambda: float(getattr(st, 'save_percentage', 0) or 0), 0, context='player_profile/_tab_analytics'):.3f}",
                     "Save %", TOKENS["accent_light"]),
                    (f"{safe_call(lambda: float(getattr(st, 'goals_against_avg', getattr(st, 'goals_against_average', 0)) or 0), 0, context='player_profile/_tab_analytics'):.2f}",
                     "GAA", TOKENS["warn2"])]
        else:
            g = safe_call(lambda: int(getattr(st, "goals", 0) or 0), 0,
                          context='player_profile/_tab_analytics')
            a = safe_call(lambda: int(getattr(st, "assists", 0) or 0), 0,
                          context='player_profile/_tab_analytics')
            hero = [(str(gp), "Games", TOKENS["text_strong"]),
                    (str(g), "Goals", TOKENS["good"]),
                    (str(a), "Assists", TOKENS["accent_light"]),
                    (str(g + a), "Points", TOKENS["warn2"])]
        from form_rating import form_average as _form_avg
        _favg = _form_avg(p)
        hero.append((f"{_favg:.1f} \u2605" if _favg is not None
                     else "—",
                     "Form (avg last 5 \u2605 /10)",
                     TOKENS["accent_light"]))
        self._hero_row(lay, hero)
        if lens_info:
            lay.addWidget(self._note(
                f"Analytics lens: {lens_info}. ± is the honest "
                f"uncertainty from your department's tier — a thin "
                f"department sees a blurrier player."))
        panels = []
        for title, rows in sections:
            frame, v = self._panel(title.replace("--", "—"))
            for k, val, gloss in rows:
                mrow = QHBoxLayout()
                klab = QLabel(str(k))
                style_text(klab, "muted", 13, None,
                           extra="background: transparent;")
                mrow.addWidget(klab, 1)
                vlab = QLabel(str(val))
                style_text(vlab, "text_strong", 16, 800,
                           extra="background: transparent;")
                mrow.addWidget(vlab)
                v.addLayout(mrow)
                if gloss:
                    gl = QLabel(str(gloss))
                    style_text(gl, "faint", 11, None,
                               extra="background: transparent;")
                    gl.setWordWrap(True)
                    v.addWidget(gl)
            self._finish_panel(v)
            panels.append((frame, 1))
        # Form & counting panel fills the last column / bottom.
        form, fv = self._panel("Form & Season Line")
        from form_rating import game_ratings as _game_ratings
        _ratings = _game_ratings(p)
        if _ratings:
            # PD-14: each game rating /10, oldest -> latest, and
            # the simple average of exactly those numbers.
            _chips = QHBoxLayout()
            _chips.setSpacing(6)
            for _r in _ratings:
                _chip = QLabel(f"{_r:.1f} \u2605")
                _col = (TOKENS["good_light"] if _r >= 6.5
                        else TOKENS["danger_light"] if _r <= 4.5
                        else TOKENS["muted"])
                style_text(_chip, _col, 15, 800,
                           extra="background: transparent;")
                _chips.addWidget(_chip)
            _chips.addStretch()
            fv.addLayout(_chips)
            _avg5 = sum(_ratings) / len(_ratings)
            self._kv_rows(fv, [
                ("Form (simple avg, last "
                 f"{len(_ratings)})", f"{_avg5:.1f} \u2605 /10"),
                ("How to read it",
                 "5.0 = met expectation; points vs role "
                 "expectation (goalies: save% vs .905)")])
        else:
            self._empty_state(
                fv, "No graded games yet this season — form needs "
                    "actual shifts to grade.",
                "check back after he dresses; grades land every game "
                "he plays.")
        rows = []
        if _favg is not None:
            from form_rating import form_band as _fband
            rows.append(("Form read", _fband(_favg)))
        streak = safe_call(lambda: int(getattr(
            p, "current_point_streak", 0) or 0), 0,
            context='player_profile/_tab_analytics')
        if streak:
            rows.append(("Point streak", f"{streak} game(s)"))
        if not goalie:
            rows += [
                ("Plus/minus", f"{safe_call(lambda: int(getattr(st, 'plus_minus', 0) or 0), 0, context='player_profile/_tab_analytics'):+d}"),
                ("Shots", str(safe_call(lambda: int(getattr(st, 'shots', 0) or 0), 0, context='player_profile/_tab_analytics'))),
                ("Hits", str(safe_call(lambda: int(getattr(st, 'hits', 0) or 0), 0, context='player_profile/_tab_analytics'))),
                ("Blocked shots", str(safe_call(lambda: int(getattr(st, 'blocked_shots', 0) or 0), 0, context='player_profile/_tab_analytics'))),
                ("PIM", str(safe_call(lambda: int(getattr(st, 'penalties_in_minutes', 0) or 0), 0, context='player_profile/_tab_analytics'))),
            ]
            seconds = getattr(st, "time_on_ice", 0) / max(
                1, getattr(st, "games_played", 0) or 0)
            if seconds:
                rows.append(("Ice time a game",
                             f"{int(seconds) // 60}:{int(seconds) % 60:02d}"))
            for label, name in (("Game-winning goals", "game_winning_goals"),
                                ("Shorthanded goals", "shorthanded_goals"),
                                ("Empty-net goals", "empty_net_goals")):
                if getattr(st, name, 0):
                    rows.append((label, str(getattr(st, name))))
            won = getattr(st, "faceoff_wins", 0)
            taken = won + getattr(st, "faceoff_losses", 0)
            if taken >= 10:
                rows.append(("Faceoffs", f"{won / taken:.1%} of {taken}"))
        else:
            rows += [
                ("Shutouts", str(safe_call(lambda: int(getattr(st, 'shutouts', 0) or 0), 0, context='player_profile/_tab_analytics'))),
                ("Shots against", str(safe_call(lambda: int(getattr(st, 'shots_against', 0) or 0), 0, context='player_profile/_tab_analytics'))),
                ("Saves", str(safe_call(lambda: int(getattr(st, 'saves', 0) or 0), 0, context='player_profile/_tab_analytics'))),
            ]
        self._kv_rows(fv, rows)
        # Shot tracking (real tracked games only)
        shots = []
        try:
            pid = getattr(p, "id", None)
            pname = safe_call(lambda: getattr(p, "full_name", ""), "",
                              context='player_profile/_tab_analytics') or ""
            games = list(safe_call(lambda: getattr(
                team, "analytics_games", None) or [], [],
                context='player_profile/_tab_analytics') or [])
            for rec in games:
                if not isinstance(rec, dict):
                    continue
                for s in (rec.get("shots") or []):
                    if isinstance(s, dict) and (
                            (pid is not None and s.get("shooter_id") == pid)
                            or (pname and s.get("shooter") == pname)):
                        shots.append(s)
            if shots:
                n_goals = sum(1 for s in shots if str(
                    s.get("outcome", "")).lower() == "goal")
                tot_xg = sum(float(s.get("xg", 0) or 0) for s in shots)
                fv.addWidget(self._section_title("Shot Tracking"))
                self._kv_rows(fv, [
                    ("Tracked shots", f"{len(shots)} in last "
                                      f"{len(games)} tracked games"),
                    ("Tracked goals / xG", f"{n_goals} / {tot_xg:.1f}")])
            else:
                fv.addWidget(self._note(
                    "No shot-tracking rows for him yet — tracking only "
                    "covers watched/simmed games with shot records. "
                    "Watch a game to start his map."))
        except Exception:
            pass
        self._finish_panel(fv, "Form is graded performance, not rating: "
                               "a depth player can be in great form.")
        panels.append((form, 1))
        self._cols(lay, panels)
        self._read_strip(
            lay, "Analytics read",
            f"{gp} games this season"
            + (f", form {_favg:.1f} \u2605 over his last "
               f"{len(_ratings)} graded games. "
               if _favg is not None else
               ", no graded form yet — small samples lie. ")
            + "Modeled shares (Corsi/xG/PDO) are estimates with the "
              "± shown; counting stats are observed. Trust the "
              "direction, not the decimal.")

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
            self._kv_rows(rv, [("Base talent score", f"{base:.0f}")])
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
        self._finish_panel(rv, "68 overall is replacement level; 88 is "
                               "plug-and-play. Situation moves the rest.")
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
                ("Accuracy / viewings",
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
        self._finish_panel(pv, "A report is one scout's filed opinion — "
                               "the synthesis board weighs them all.")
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
