# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""The player page's Personality, Dynamics and History tabs; mixed into PlayerProfileScreen."""
import logging

from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from native_ui.profile_common import _history_season_label, _is_goalie, _to100
from native_ui.safe import safe_call
from native_ui.theme import TOKENS, style_text
from native_ui.widgets.attribute_bar import AttributeBar

_log = logging.getLogger(__name__)


class PersonTabs:
    # -- personality ------------------------------------------------------------------

    def _tab_personality(self, p, team, lay):
        own = self._is_own(p)
        try:
            import reputation_system as rs
            rs.ensure_reputation_fields(p)
        except Exception:
            rs = None
        try:
            import player_decision as _pd
            _pd.ensure_decision_fields(p)
        except Exception:
            pass
        att = safe_call(lambda: rs.describe_attitude(p), None,
                        context='player_profile/_tab_personality') if rs else None
        ff = (safe_call(lambda: rs.fan_favourite_score(p, team), {},
                        context='player_profile/_tab_personality') or {}
              if rs else {})
        amb_labels = {"cup": "Stanley Cup", "money": "Money",
                      "ice_time": "Ice Time", "stability": "Stability",
                      "home": "Hometown",
                      "good_life": "Good Life"}
        amb = amb_labels.get(safe_call(
            lambda: getattr(p, "ambition", ""), "",
            context='player_profile/_tab_personality') or "", "")
        self._hero_row(lay, [
            (att or "—", "Attitude", TOKENS["accent_light"]),
            (str(ff.get("tier") or "—"), "Fan favourite",
             TOKENS["warn2"]),
            (amb or "—", "Ambition", TOKENS["good"]),
            (str(safe_call(lambda: getattr(p, "squad_status", "") or "—",
                           "—", context='player_profile/_tab_personality')),
             "Squad status", TOKENS["text_strong"]),
        ])
        # State panel: exact internal state is own-club only.
        state, sv = self._panel(
            "State of Mind",
            "" if own else
            "How he feels isn't scouted: only his own club knows.")
        if own:
            for label, field in (("Morale", "morale"),
                                 ("Happiness", "happiness"),
                                 ("Loyalty", "loyalty")):
                val = safe_call(lambda f=field: getattr(p, f, None), None,
                                context='player_profile/_tab_personality')
                if val is not None:
                    sv.addWidget(AttributeBar(label, _to100(val),
                                              card=True))
            concern = safe_call(lambda: int(getattr(
                p, "playing_time_concern", 0) or 0), 0,
                context='player_profile/_tab_personality')
            rows = [("Ice-time concern", f"{concern}/100")]
            if safe_call(lambda: bool(getattr(p, "transfer_requested",
                                              False)), False,
                         context='player_profile/_tab_personality'):
                rows.append(("Transfer", "HAS ASKED OUT"))
            promise = str(safe_call(lambda: getattr(p, "promise_made", "")
                                    or "", "",
                                    context='player_profile/_tab_personality'))
            if promise:
                rows.append(("Promise made", promise.replace("_", " ")))
            chat = str(safe_call(lambda: getattr(p, "last_chat", "") or "",
                                 "",
                                 context='player_profile/_tab_personality'))
            if chat:
                rows.append(("Last private chat", chat))
            self._kv_rows(sv, rows)
        else:
            self._empty_state(
                sv, "Morale, happiness and loyalty live inside his "
                    "club. Your scouts see the attitude and reputation "
                    "on the right — not his private state.",
                "if you acquire him, this panel fills in on day one; "
                "until then, price the uncertainty in.")
        self._finish_panel(sv, "Results, his role and ice time move his "
                               "morale. Loyalty is how hard he is to lure "
                               "away.")
        import hockey_families as _families
        _kin = safe_call(lambda: _families.family_lines(
            p, getattr(self.game, "league", None)), [],
            context="player_profile/family") or []
        # Character panel (belief bars)
        char, cv = self._panel(
            "Character",
            "" if own else "What your scouts believe.")
        for label, field in (("Leadership", "leadership"),
                             ("Determination", "determination"),
                             ("Teamwork", "teamwork"),
                             ("Discipline", "discipline"),
                             ("Composure", "composure"),
                             ("Work Ethic", "work_ethic"),
                             ("Coachability", "coachability"),
                             ("Adaptability", "adaptability"),
                             ("Consistency", "consistency"),
                             ("Big Game Player", "important_matches"),
                             ("Confidence", "confidence"),
                             ("Focus", "focus")):
            bar = self._belief_bar(p, label, field)
            if bar is not None:
                cv.addWidget(bar)
        if _kin:
            self._kv_rows(cv, [tuple(line.split(": ", 1)) for line in _kin])
        traits = [str(t).replace("_", " ").title() for t in (safe_call(
            lambda: list(getattr(p, "traits", []) or []), [],
            context='player_profile/_tab_personality') or [])]
        if traits:
            self._kv_rows(cv, [("Traits", " · ".join(traits))])
        self._finish_panel(cv, "You find out on a losing streak.")
        # Public profile panel
        pub, pv = self._panel("Public Profile")
        if rs is not None:
            summ = safe_call(lambda: rs.reputation_summary(p), {},
                             context='player_profile/_tab_personality') or {}
            self._kv_rows(pv, [
                ("Around the league", str(
                    summ.get("reputation_tier") or "Unknown")),
                ("In the papers", str(
                    summ.get("controversy_tier") or "Quiet")),
                ("Social group", str(summ.get("social_group", "") or "")),
            ])
            for _lab, _key in (("Reputation", "reputation"),
                               ("Controversy", "controversy"),
                               ("Media heat", "media_heat")):
                _v = summ.get(_key)
                if isinstance(_v, (int, float)):
                    pv.addWidget(AttributeBar(
                        _lab, max(0, min(100, int(round(_v)))),
                        card=True))
            impact = summ.get("locker_room_impact")
            if isinstance(impact, (int, float)):
                pv.addWidget(AttributeBar(
                    "Room impact", max(0, min(100, int(round(
                        50 + impact * 50)))), card=True))
        reasons = safe_call(lambda: list(ff.get("reasons", []) or []), [],
                            context='player_profile/_tab_personality') or []
        if reasons:
            pv.addWidget(self._section_title("Why Fans Care"))
            for r in reasons[:5]:
                pv.addWidget(self._kv("•", str(r)))
        else:
            self._empty_state(
                pv, "Fans haven't attached to him yet — no production, "
                    "tenure or moment on file to love.",
                "goals, a Cup run or simply staying put builds it; "
                "this fills in as reasons land.")
        clutch = [str(t).replace("_", " ").title() for t in (safe_call(
            lambda: list(getattr(p, "clutch_tags", []) or []), [],
            context='player_profile/_tab_personality') or [])]
        if clutch:
            self._kv_rows(pv, [("Clutch tags", " · ".join(clutch))])
        self._finish_panel(pv, "Winning builds a name, and it lasts.")
        self._cols(lay, [(state, 1), (char, 1), (pub, 1)])
        self._read_strip(
            lay, "Personality read",
            f"{att or 'Nobody has him worked out yet'}. "
            + {"cup": "He wants to win the Cup. ",
               "money": "He wants to be paid. ",
               "ice_time": "He wants to play. ",
               "stability": "He wants to stay put. ",
               "home": "He would love to play near home. "}.get(
                str(getattr(p, "ambition", "") or ""), "")
            + ("Ice time, his role and honest chats move his mood."
               if own else "Only his own club knows how he feels today."))

    @staticmethod
    def _bond_word(value):
        """How two men get on, from -100 to 100, in words."""
        for least, word in ((60, "Best friends"), (35, "Close"),
                            (15, "Get on well"), (5, "Friendly"),
                            (-5, "Colleagues"), (-15, "Cool"),
                            (-35, "Don't get on")):
            if value >= least:
                return word
        return "Can't stand each other"

    # -- dynamics ------------------------------------------------------------------------

    def _tab_dynamics(self, p, team, lay):
        own = self._is_own(p)
        try:
            import reputation_system as rs
            rs.ensure_reputation_fields(p)
        except Exception:
            rs = None
        roster = safe_call(lambda: list(getattr(team, "roster", []) or []),
                           [], context='player_profile/_tab_dynamics') or []
        tiers = {}
        my_tier = ""
        if rs is not None and roster:
            tiers = safe_call(lambda: rs.team_hierarchy(roster), {},
                              context='player_profile/_tab_dynamics') or {}
            for tname, ps in tiers.items():
                try:
                    if p in ps:
                        my_tier = tname
                        break
                except Exception:
                    continue
        coach = None
        try:
            for s in (getattr(team, "staff", []) or []):
                if str(getattr(getattr(s, "role", None), "name", "")) == \
                        "HEAD_COACH":
                    coach = s
                    break
        except Exception:
            pass
        fit = ""
        if coach is not None and rs is not None:
            resp = safe_call(lambda: rs.player_coach_response(p, coach),
                             None, context='player_profile/_tab_dynamics')
            fit = (resp.get("response", "Neutral")
                   if isinstance(resp, dict) else str(resp)) \
                if resp is not None else "Neutral"
        risk = safe_call(lambda: rs.trade_request_risk(p), None,
                         context='player_profile/_tab_dynamics') \
            if rs is not None else None
        chem = None
        if rs is not None and roster:
            chem = safe_call(lambda: rs.team_chemistry(
                roster, {"team": team}).get("score"), None,
                context='player_profile/_tab_dynamics')
        self._hero_row(lay, [
            # What goes on in another club's room stays there.
            ((own and my_tier) or "—", "Place in the room", TOKENS["accent_light"]),
            ((own and fit) or "—", "With the coach", TOKENS["good"]),
            ((f"{risk:.0%}" if own and isinstance(risk, (int, float))
              else "—"),
             "Chance he asks out",
             TOKENS["danger"] if isinstance(risk, (int, float))
             and risk >= 0.5 else TOKENS["warn2"]),
            ((f"{chem:.0f}/100" if own and isinstance(chem, (int, float))
              else "—"), "Team chemistry", TOKENS["text_strong"]),
        ])
        # Hierarchy panel (people rows)
        hier, hv = self._panel("His place in the room")
        if not own:
            self._empty_state(
                hv, "Another club's room hierarchy is internal — you "
                    "see his public reputation, not where he sits in "
                    "their room.",
                "his attitude and controversy on the Personality "
                "tab are the public tell.")
        elif tiers:
            for tname, ps in tiers.items():
                if not ps:
                    continue
                hv.addWidget(self._section_title(
                    f"{tname} ({len(ps)})"))
                shown = ps[:5]
                if p in ps and p not in shown:
                    shown = shown[:4] + [p]
                for q in shown:
                    hv.addWidget(self._person_row(
                        q, "← him" if q is p else ""))
                if len(ps) > len(shown):
                    hv.addWidget(self._note(
                        f"+ {len(ps) - len(shown)} more in this tier"))
        else:
            self._empty_state(
                hv, "No hierarchy yet — the room hasn't sorted "
                    "itself out.",
                "it forms from leadership, tenure and reputation "
                "as games are played.")
        self._finish_panel(hv, "Leadership, years and reputation decide it.")
        # Relationships panel
        rel, rv = self._panel("Friends & Rivals")
        friends = safe_call(lambda: rs.get_friends(p, roster), [],
                            context='player_profile/_tab_dynamics') \
            if rs is not None and own else []
        if friends:
            rv.addWidget(self._section_title("Friends"))
            for f in friends:
                pl = f.get("player") if isinstance(f, dict) else None
                if pl is not None:
                    bond = (getattr(p, "relationships", None) or {}).get(
                        getattr(pl, "id", None))
                    rv.addWidget(self._person_row(
                        pl, self._bond_word(bond) if bond else ""))
        league = (safe_call(lambda: getattr(self._resolve_gm(), "league",
                                            None),
                            context='player_profile/_tab_dynamics')
                  or safe_call(lambda: getattr(self.game, "league", None),
                               context='player_profile/_tab_dynamics'))
        rivals = safe_call(lambda: rs.get_rivals(p, roster, league), [],
                           context='player_profile/_tab_dynamics') \
            if rs is not None else []
        if rivals:
            rv.addWidget(self._section_title("Rivals"))
            for d in rivals:
                if isinstance(d, dict):
                    rv.addWidget(self._kv(
                        "•", str(d.get("name", "?")) + (
                            f", {str(d['origin']).replace('_', ' ')}"
                            if d.get("origin") else "")))
        rels = safe_call(lambda: dict(getattr(p, "relationships", {})
                                      or {}), {},
                         context='player_profile/_tab_dynamics') or {}
        if own and rels and roster:
            by_id = {str(getattr(q, "id", "")): q for q in roster}
            named = [(by_id[str(k)], v) for k, v in rels.items()
                     if str(k) in by_id]
            named.sort(key=lambda kv: -abs(kv[1]))
            if named:
                seen = {id(f.get("player")) for f in friends
                        if isinstance(f, dict)}
                more = [(q, v) for q, v in named if id(q) not in seen
                        and isinstance(v, (int, float)) and abs(v) >= 10]
                if more:
                    rv.addWidget(self._section_title("And these men"))
                for q, v in more[:6]:
                    rv.addWidget(self._person_row(q, self._bond_word(v)))
        if not friends and not rivals and not (own and rels):
            self._empty_state(
                rv, "No friends or rivals on record yet — bonds form "
                    "from shared lines, wins and history.",
                "keep him with the same linemates; chemistry and "
                "bonds build from shared ice.")
        self._finish_panel(rv, "Friends help him settle and sign; a man he "
                               "can't stand puts him off.")
        # Coach & room panel
        room, mv = self._panel("The coach")
        if coach is not None:
            self._kv_rows(mv, [
                ("Head coach", str(safe_call(
                    lambda: getattr(coach, "full_name", "Coach"), "Coach",
                    context='player_profile/_tab_dynamics'))),
                ("Coach fit", fit or "Neutral")])
            if rs is not None:
                style = safe_call(lambda: rs.coach_style(coach), {},
                                  context='player_profile/_tab_dynamics') or {}
                if style.get("label"):
                    self._kv_rows(mv, [("Coach style",
                                        str(style["label"]))])
        else:
            self._empty_state(
                mv, "No head coach on staff, so there is no coach "
                    "relationship to read.",
                "hire from the Staff screen; fit and bonds appear "
                "here.")
        if isinstance(risk, (int, float)):
            mv.addWidget(AttributeBar(
                "Chance he asks out", int(round(risk * 100)), card=True))
            if risk >= 0.5:
                lab = QLabel("Trade risk: HIGH — act before it goes "
                             "public.")
                style_text(lab, "danger", 12, 800,
                           extra="background: transparent;")
                lab.setWordWrap(True)
                mv.addWidget(lab)
            elif risk >= 0.3:
                lab = QLabel("Trade risk: elevated — watch ice time "
                             "and promises.")
                style_text(lab, "warn2", 12, 800,
                           extra="background: transparent;")
                lab.setWordWrap(True)
                mv.addWidget(lab)
        bonds_src = safe_call(lambda: getattr(p, "coach_bonds", None),
                              None, context='player_profile/_tab_dynamics')
        bonds = []
        if isinstance(bonds_src, dict):
            bonds = [str(s) for s in list(bonds_src.values())[:3]]
        elif isinstance(bonds_src, (list, tuple)):
            bonds = [str(s) for s in list(bonds_src)[:3]]
        if bonds:
            mv.addWidget(self._section_title("Coach Bonds"))
            for b in bonds:
                mv.addWidget(self._note(b))
        # Feed lines mentioning him (own room only)
        if own and rs is not None:
            feed = safe_call(lambda: rs.get_dynamics_feed(team, 30), [],
                             context='player_profile/_tab_dynamics') or []
            name = str(safe_call(lambda: getattr(p, "full_name", ""), "",
                                 context='player_profile/_tab_dynamics'))
            last = name.split()[-1] if name else ""
            hits = []
            for entry in feed:
                text = (entry.get("text", "") if isinstance(entry, dict)
                        else str(entry))
                if last and last in text:
                    hits.append(text)
            if hits:
                mv.addWidget(self._section_title("Lately in the room"))
                for h in hits[:5]:
                    mv.addWidget(self._kv("•", h))
        group = safe_call(lambda: rs.player_social_group(p), "",
                          context='player_profile/_tab_dynamics') \
            if rs is not None else ""
        if group:
            self._kv_rows(mv, [("Social group", str(group))])
        self._finish_panel(mv, "The same man can thrive under one coach and "
                               "sulk under another.")
        self._cols(lay, [(hier, 1), (rel, 1), (room, 1)])
        self._read_strip(
            lay, "Room read",
            f"{my_tier or 'No set place'} in the room, with the coach: "
            f"{(fit or 'neutral').lower()}. Chance he asks out: "
            + (f"{risk:.0%}. " if isinstance(risk, (int, float))
               else "unread. ")
            + ("Manage the risk with role and honesty before it "
               "becomes a headline."
               if isinstance(risk, (int, float)) and risk >= 0.3
               else "Nothing needs doing today."))

    # -- history --------------------------------------------------------------------------

    def _tab_history(self, p, team, lay):
        goalie = _is_goalie(p)
        try:
            import game_classes as _gc
        except Exception:
            _gc = None
        by_season = {}
        for s in (safe_call(lambda: getattr(p, "season_history", None),
                        [], context='player_profile/_tab_history') or []):
            if isinstance(s, dict):
                by_season.setdefault(s.get("season"), []).append(s)
        seasons = sorted((s for s in by_season if s is not None),
                         reverse=True)
        live = []
        if _gc is not None:
            live = [s for s in (safe_call(lambda: list(
                _gc.current_season_splits(p)), [],
                context='player_profile/_tab_history') or [])
                if isinstance(s, dict) and int(s.get("gp", 0) or 0) > 0]
        all_stints = []
        for s in seasons:
            all_stints.extend(by_season.get(s, []))
        all_stints.extend(live)
        tgp = sum(int(s.get("gp", 0) or 0) for s in all_stints)
        tg = sum(int(s.get("g", 0) or 0) for s in all_stints)
        ta = sum(int(s.get("a", 0) or 0) for s in all_stints)
        phist = [pl for pl in (safe_call(
            lambda: getattr(p, "playoff_history", None), [],
            context='player_profile/_tab_history') or [])
            if isinstance(pl, dict) and int(pl.get("gp", 0) or 0) > 0]
        pgp = sum(int(pl.get("gp", 0) or 0) for pl in phist)
        self._hero_row(lay, [
            (str(tgp), "Career games",
             TOKENS["text_strong"]),
            ((str(tg + ta) if not goalie else
              str(sum(int(s.get("w", 0) or 0) for s in all_stints))),
             "Career points" if not goalie else "Career wins",
             TOKENS["good"]),
            (str(len(seasons) + bool(live)), "Seasons",
             TOKENS["accent_light"]),
            (str(pgp), "Playoff games", TOKENS["warn2"]),
        ])

        def stint_line(st):
            t = st.get("team", "???")
            gp = int(st.get("gp", 0) or 0)
            if goalie:
                w = int(st.get("w", 0) or 0)
                l = int(st.get("l", 0) or 0)
                sa = int(st.get("sa", 0) or 0)
                sv = int(st.get("sv", 0) or 0)
                return f"{t}: {gp} GP  {w}-{l}  " \
                       f"{(sv / sa if sa else 0.0):.3f} SV%"
            g = int(st.get("g", 0) or 0)
            a = int(st.get("a", 0) or 0)
            return f"{t}: {gp} GP  {g} G  {a} A  {g + a} PTS"

        seas, sv_ = self._panel("Season history")
        if all_stints:
            from game_classes import _team_abbr_safe
            from native_ui.widgets.career_sheet import CareerSheet
            gm = self._resolve_gm()
            full = {_team_abbr_safe(t.team_name): t.team_name
                    for t in reversed(getattr(getattr(
                        gm, "league", None), "teams", None) or [])}
            full.setdefault("ARI", "Arizona Coyotes")
            sheet = [{**row, "season": None} for row in live] + [
                row for s in seasons for row in by_season[s]]
            sv_.addWidget(CareerSheet(
                sheet, goalie,
                lambda y: "This year" if y is None else
                _history_season_label(y),
                lambda code: full.get(code, code or "")))
        else:
            self._empty_state(
                sv_, "He has not played a season yet.",
                "his first one shows up here once he dresses.")
        farm = [f for f in (safe_call(
            lambda: getattr(p, "farm_history", None), [],
            context='player_profile/_tab_history') or [])
            if isinstance(f, dict)]
        if farm:
            sv_.addWidget(self._section_title("Farm / Junior"))
            for f in farm[-5:]:
                bits = " · ".join(str(f[k]) for k in
                                  ("season", "league", "team")
                                  if f.get(k))
                line = bits or "Farm season"
                if f.get("gp"):
                    line += f": {f['gp']} GP"
                if f.get("g") is not None and f.get("a") is not None:
                    line += f"  {f['g']} G  {f['a']} A"
                sv_.addWidget(self._kv("", line))
        self._finish_panel(sv_)
        # Career panel
        car, cv = self._panel("Career")
        if all_stints:
            if goalie:
                tw = sum(int(s.get("w", 0) or 0) for s in all_stints)
                tl = sum(int(s.get("l", 0) or 0) for s in all_stints)
                tsv = sum(int(s.get("sv", 0) or 0) for s in all_stints)
                tsa = sum(int(s.get("sa", 0) or 0) for s in all_stints)
                tso = sum(int(s.get("so", 0) or 0) for s in all_stints)
                self._kv_rows(cv, [
                    ("Totals",
                     f"{tgp} GP  {tw}-{tl}  "
                     f"{(tsv / tsa if tsa else 0.0):.3f} SV%  {tso} SO"),
                    ("Win rate", f"{tw / tgp:.1%}" if tgp else "—")])
            else:
                tpim = sum(int(s.get("pim", 0) or 0) for s in all_stints)
                self._kv_rows(cv, [
                    ("Totals",
                     f"{tgp} GP  {tg} G  {ta} A  {tg + ta} PTS  {tpim} PIM"),
                    ("Points / game",
                     f"{(tg + ta) / tgp:.2f}" if tgp else "—"),
                    ("Goals / game", f"{tg / tgp:.2f}" if tgp else "—")])
            best = max(all_stints, key=lambda s: int(s.get("g", 0) or 0)
                       + int(s.get("a", 0) or 0)) if not goalie else None
            if best is not None:
                self._kv_rows(cv, [("Best season",
                                    stint_line(best))])
        else:
            self._empty_state(
                cv, "No career totals yet — nothing has been sealed "
                    "into history.",
                "totals build from completed seasons; check the "
                "Overview for this year's line.")
        rows = []
        dy = safe_call(lambda: getattr(p, "draft_year", None), None,
                       context='player_profile/_tab_history')
        dp = str(safe_call(lambda: getattr(p, "draft_position", "") or "",
                           "", context='player_profile/_tab_history')).strip()
        if dy or dp:
            rows.append(("Drafted", "Never drafted"
                         if dp.lower() == "undrafted" else
                         f"{dy or '?'} {dp}".strip()))
        debut = str(safe_call(lambda: getattr(p, "pro_debut", "") or "",
                              "", context='player_profile/_tab_history'))
        if seasons:     # the record knows better than the dealt date
            debut = _history_season_label(seasons[-1])
        if debut:
            rows.append(("First season", debut))
        tenure = str(safe_call(lambda: getattr(p, "team_tenure", "") or "",
                               "", context='player_profile/_tab_history'))
        if all_stints:
            from league_history import clubs_of, years_with_club
            n = years_with_club(p)
            tenure = f"{n} year{'' if n == 1 else 's'}" if n else \
                "First season"
        if tenure:
            rows.append(("With this club", tenure))
        teams_n = (len(clubs_of(p)) if all_stints else
                   int(getattr(p, "teams_count", 0) or 0))
        if all_stints:
            teams_n = len(clubs_of(p))
        if teams_n:
            rows.append(("Clubs played for", str(teams_n)))
        hat = safe_call(lambda: int(getattr(p, "hat_tricks_career", 0)
                                    or 0), 0,
                        context='player_profile/_tab_history')
        if hat:
            rows.append(("Career hat tricks", str(hat)))
        longest = safe_call(lambda: int(getattr(
            p, "longest_point_streak", 0) or 0), 0,
            context='player_profile/_tab_history')
        if longest:
            rows.append(("Longest point streak", f"{longest} games"))
        self._kv_rows(cv, rows)
        self._finish_panel(cv)
        # Playoffs & moments panel
        cur = safe_call(lambda: getattr(p, "playoff_stats", None),
                        context='player_profile/_tab_history')
        if cur is not None and safe_call(
                lambda: int(getattr(cur, "games_played", 0) or 0), 0,
                context='player_profile/_tab_history') > 0:
            phist = phist + [{
                "season": "Current",
                "gp": safe_call(lambda: int(getattr(cur, "games_played", 0) or 0), 0, context='player_profile/_tab_history'),
                "g": safe_call(lambda: int(getattr(cur, "goals", 0) or 0), 0, context='player_profile/_tab_history'),
                "a": safe_call(lambda: int(getattr(cur, "assists", 0) or 0), 0, context='player_profile/_tab_history'),
                "w": safe_call(lambda: int(getattr(cur, "wins", 0) or 0), 0, context='player_profile/_tab_history'),
                "l": safe_call(lambda: int(getattr(cur, "losses", 0) or 0), 0, context='player_profile/_tab_history'),
                "sv": safe_call(lambda: int(getattr(cur, "saves", 0) or 0), 0, context='player_profile/_tab_history'),
                "sa": safe_call(lambda: int(getattr(cur, "shots_against", 0) or 0), 0, context='player_profile/_tab_history'),
            }]
        play, pv = self._panel("Playoffs & Moments")
        if phist:
            for pl in sorted(phist, key=lambda x: (
                    0 if x.get("season") == "Current" else 1,
                    -(x["season"] if isinstance(x.get("season"), int)
                      else 0))):
                lbl = ("Current playoffs (in progress)"
                       if pl.get("season") == "Current"
                       else _history_season_label(pl.get("season")))
                gp = int(pl.get("gp", 0) or 0)
                if goalie:
                    w = int(pl.get("w", 0) or 0)
                    l = int(pl.get("l", 0) or 0)
                    svv = int(pl.get("sv", 0) or 0)
                    sa = int(pl.get("sa", 0) or 0)
                    pv.addWidget(self._kv(
                        lbl, f"{gp} GP  {w}-{l}  "
                             f"{(svv / sa if sa else 0.0):.3f} SV%"))
                else:
                    g = int(pl.get("g", 0) or 0)
                    a = int(pl.get("a", 0) or 0)
                    pv.addWidget(self._kv(
                        lbl, f"{gp} GP  {g} G  {a} A  {g + a} PTS"))
        else:
            self._empty_state(
                pv, "No playoff hockey on record yet.",
                "make the dance and dress him — playoff lines seal "
                "here every spring.")
        stars = safe_call(lambda: int(getattr(p, "playoff_stars", 0) or 0),
                          0, context='player_profile/_tab_history')
        g7 = safe_call(lambda: int(getattr(p, "game7_stars", 0) or 0), 0,
                       context='player_profile/_tab_history')
        if stars or g7:
            self._kv_rows(pv, [("Playoff three-stars", str(stars)),
                               ("Game 7 three-stars", str(g7))])
        accolades = [a for a in (safe_call(
            lambda: list(getattr(p, "career_accolades", []) or []), [],
            context='player_profile/_tab_history') or [])]
        if accolades:
            pv.addWidget(self._section_title("Trophy Case"))
            for a in accolades[:8]:
                if isinstance(a, dict):
                    pv.addWidget(self._kv(
                        str(a.get("year", "") or "•"),
                        str(a.get("award", "")).replace("_", " ").title()))
                else:
                    pv.addWidget(self._kv("•", str(a)))
        moments = [m for m in (safe_call(
            lambda: list(getattr(p, "career_moments", []) or []), [],
            context='player_profile/_tab_history') or [])]
        if moments:
            pv.addWidget(self._section_title("Signature Moments"))
            for m in moments[-6:]:
                if isinstance(m, dict):
                    text = str(m.get("text") or m.get("label") or "")
                    when = str(m.get("date") or m.get("season") or "")
                    pv.addWidget(self._kv(when or "•", text))
                else:
                    pv.addWidget(self._kv("•", str(m)))
        self._finish_panel(pv, "Moments are the nights people remember; "
                               "the trophy case is forever.")
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(12)
        sl.addWidget(car)
        sl.addWidget(play, 1)
        self._cols(lay, [(seas, 5), (side, 3)])
        self._read_strip(
            lay, "Career read",
            self._career_read(p, tgp, tg + ta, len(seasons) + bool(live),
                              pgp, all_stints, goalie))

    @staticmethod
    def _career_read(p, games, points, years, playoff, rows, goalie):
        """One plain sentence on where he is in his career."""
        name = getattr(p, "last_name", "") or "He"
        if not games:
            return f"{name} has his whole career in front of him."
        said = (f"{games:,} games in {years} season"
                f"{'' if years == 1 else 's'}")
        if goalie:
            wins = sum(int(r.get("w", 0) or 0) for r in rows)
            said += f", {wins} wins"
            next_up = next((m for m in (100, 200, 300, 400, 500)
                            if m > wins), None)
            left, word = (next_up or 0) - wins, "wins"
        else:
            said += f", {points:,} points"
            next_up = next((m for m in (100, 250, 500, 750, 1000, 1500)
                            if m > points), None)
            left, word = (next_up or 0) - points, "points"
        if next_up:
            said += f". {left} more for {next_up:,} {word}"
        return said + (f". {playoff} playoff games." if playoff else ".")
