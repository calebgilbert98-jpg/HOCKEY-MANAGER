"""Watch event ledger: the single projection every watch surface reads.

Structural pass 3 (beta22 footage, defect 1): the watched game's
header said ``BOS 5 @ 2 BUF - Shots 16-8`` while Three Stars showed
goalies with 35/24 shots against -- irreconcilable, in every
attempt.  Three projections of three different things:

1. Header shots counted *released* events (shot+missed+blocked+
   goal, i.e. attempts double-counted with their outcomes), and
   Sim-to-End fast-forward *skipped* accounting every non-highlight
   event, so most shots/saves never reached the header at all.
2. Final box / Three Stars read ``sim.game_stats`` (the engine's
   full-game counters) -- correct totals, different universe.
3. Final box / Three Stars read stat keys ``g``/``a``/
   ``faceoffs_won`` that the spatial engine never writes (canonical
   keys are ``goals``/``assists``/``faceoff_wins``), so scorers
   showed G=0; the scoring summary printed home-away under an
   away-home header, so the progression looked flipped.

Fix, per RESEARCH_FIX_PROPERLY principle 4 (event ledger as source
of truth; stats/commentary/UI are projections): this module is the
one ledger.  The screen *accounts* every non-skate event here --
including during fast-forward, where only the text presentation is
skipped -- and header, stats overlay, shot chart, live box and
scoring summary all derive from it.  Definitions (NHL):

- ``shots`` = shots on goal = ``save`` + ``goal`` events.  A
  ``shot`` event is an attempt release; ``missed_shot`` /
  ``blocked_shot`` are attempt outcomes, never SOG.
- ``attempts`` = ``shot`` events.
- Shootout attempts/goals are not SOG and not score here (the
  engine books them separately; ``game_end`` carries the final
  score including the shootout winner point).

At Final the screen reconciles this ledger against the engine's
``game_stats`` via :func:`reconcile` and reports any mismatch as
degraded (badge-visible) instead of silently showing two truths.
Known engine-side identity gap that reconciliation will surface,
not hide: a save against a pulled goalie emits ``save`` (ledger
SOG) but the engine books no ``saves``/``shots_against`` for an
off-ice goalie, so goalie SA can trail opposing SOG by that count
(empty-net goals are excluded from SA on both sides).

Import-light (no Qt) so the reconciliation identities are unit
tested headless in tests/.
"""


def side_of(name, home_name, away_name):
    """'home'/'away' for a team name, else None."""
    if not name:
        return None
    if name == home_name:
        return "home"
    if name == away_name:
        return "away"
    return None


def _other(side):
    return "away" if side == "home" else "home" if side == "away" else None


class WatchLedger:
    """Accounted-event state for one watched game."""

    def __init__(self, home_name="", away_name=""):
        self.home_name = home_name or ""
        self.away_name = away_name or ""
        self.score = {"home": 0, "away": 0}
        self.shots = {"home": 0, "away": 0}      # SOG (save+goal)
        self.attempts = {"home": 0, "away": 0}   # shot releases
        self.empty_net_goals = {"home": 0, "away": 0}
        self.goals_by_side = {"home": 0, "away": 0}
        self.events = []                          # accounted, in order
        self.counts = {"goal": 0, "shot": 0, "hit": 0,
                       "penalty": 0, "fight": 0}
        self.finished = False

    def reset(self, home_name="", away_name=""):
        self.__init__(home_name, away_name)

    def account(self, ev):
        """Book one event into the ledger.  Returns the event type.

        Every non-skate event must pass through here exactly once,
        at presentation-clock release in normal play and in bulk
        during fast-forward.  Presentation (ticker/text/banner) is
        the screen's separate concern and may skip lines in
        fast-forward; accounting may not.
        """
        if not isinstance(ev, dict):
            return None
        et = ev.get("type")
        if et == "skate":
            return et
        self.events.append(ev)
        hn, an = self.home_name, self.away_name
        if isinstance(ev.get("home_score"), (int, float)) and \
                isinstance(ev.get("away_score"), (int, float)):
            self.score = {"home": int(ev["home_score"]),
                          "away": int(ev["away_score"])}
        if et == "game_end":
            if isinstance(ev.get("home_score"), (int, float)):
                self.score["home"] = int(ev["home_score"])
            if isinstance(ev.get("away_score"), (int, float)):
                self.score["away"] = int(ev["away_score"])
            self.finished = True
            return et
        if et == "shot":
            side = side_of(ev.get("attacking_team") or ev.get("team"),
                           hn, an)
            if side:
                self.attempts[side] += 1
            self.counts["shot"] += 1
        elif et == "save":
            # save.team is the DEFENDING team; the SOG belongs to
            # the attacking side.
            defending = side_of(ev.get("team"), hn, an)
            attacking = _other(defending)
            if attacking:
                self.shots[attacking] += 1
        elif et == "goal":
            side = side_of(ev.get("scoring_team") or ev.get("team"),
                           hn, an)
            if side:
                self.shots[side] += 1
                self.goals_by_side[side] += 1
                if ev.get("empty_net"):
                    self.empty_net_goals[side] += 1
            self.counts["goal"] += 1
        elif et in self.counts:
            self.counts[et] += 1
        return et

    def player_line(self, pid):
        """One player's line from the events shown so far."""
        def is_him(ev, *keys):
            return any(str(getattr(ev.get(k), "id", "")) == str(pid)
                       for k in keys)
        line = stat_line({})
        for ev in self.events:
            et = ev.get("type")
            if et in ("save", "goal"):
                line["sog"] += is_him(ev, "shooter")
                if is_him(ev, "goalie") and not ev.get("empty_net"):
                    line["sa"] += 1
                    line["saves" if et == "save" else "ga"] += 1
            if et == "goal":
                line["g"] += is_him(ev, "scorer")
                line["a"] += any(str(getattr(a, "id", "")) == str(pid)
                                 for a in ev.get("assists") or ())
            elif et == "hit":
                line["hits"] += is_him(ev, "player")
            elif et == "blocked_shot":
                line["blk"] += is_him(ev, "blocker")
        return line

    def goals(self):
        return [e for e in self.events if e.get("type") == "goal"]


def stat_line(st):
    """Canonical per-player line from an engine game_stats dict.

    The spatial engine writes goals/assists/faceoff_wins; older
    generators wrote g/a/faceoffs_won.  Read canonical first, fall
    back to legacy -- never the reverse (that was the G=0 bug).
    """
    st = st or {}

    def _int(*keys):
        for k in keys:
            v = st.get(k)
            if v is not None:
                try:
                    return int(v or 0)
                except (TypeError, ValueError):
                    return 0
        return 0

    return {
        "g": _int("goals", "g"),
        "a": _int("assists", "a"),
        "sog": _int("shots_on_goal"),
        "hits": _int("hits"),
        "blk": _int("blocked_shots_by") + _int("blocked_shots"),
        "fo_w": _int("faceoff_wins", "faceoffs_won"),
        "fo_l": _int("faceoff_losses", "faceoffs_lost"),
        "saves": _int("saves"),
        "sa": _int("shots_against"),
        "ga": _int("goals_against"),
    }


def reconcile(ledger, game_stats, id_meta, went_to_shootout=False):
    """Ledger vs engine game_stats identities; returns [mismatch str].

    ``id_meta`` maps str(pid) -> {"team": 0 home / 1 away,
    "goalie": bool, "name": str} (watch screen's id_meta shape).
    Identities checked exactly:
    - ledger SOG per side == sum of that side's skaters'
      shots_on_goal;
    - opposing SOG - empty-net goals == sum of goalies'
      shots_against (pulled-goalie saves break this engine-side;
      reported, not hidden);
    - ledger goals per side == sum of skaters' goals, unless the
      final score carries a shootout winner point (score = goals
      + 1 for the winner), which is accepted explicitly.
    Empty list = reconciled exactly.
    """
    problems = []
    sog = {"home": 0, "away": 0}
    goals = {"home": 0, "away": 0}
    sa = {"home": 0, "away": 0}
    for pid, st in (game_stats or {}).items():
        if not isinstance(st, dict):
            continue
        meta = (id_meta or {}).get(str(pid))
        if meta is None:
            problems.append("unknown player id %s" % pid)
            continue
        side = "home" if meta.get("team", 0) == 0 else "away"
        line = stat_line(st)
        if meta.get("goalie"):
            sa[side] += line["sa"]
        else:
            sog[side] += line["sog"]
            goals[side] += line["g"]
    for side in ("home", "away"):
        if ledger.shots[side] != sog[side]:
            problems.append(
                "%s SOG ledger=%d game_stats=%d"
                % (side, ledger.shots[side], sog[side]))
        expect_sa = ledger.shots[_other(side)] \
            - ledger.empty_net_goals[_other(side)]
        if sa[side] != expect_sa:
            problems.append(
                "%s goalie SA game_stats=%d expected %d "
                "(opp SOG %d - empty-net %d)"
                % (side, sa[side], expect_sa,
                   ledger.shots[_other(side)],
                   ledger.empty_net_goals[_other(side)]))
        if goals[side] != ledger.goals_by_side[side]:
            problems.append(
                "%s goals credited=%d ledger=%d"
                % (side, goals[side], ledger.goals_by_side[side]))
        # Goals credited vs score: shootout winner gets +1 score
        # with no credited goal.
        # Only in a shootout, and only for its winner.
        won_so = went_to_shootout \
            and ledger.score[side] > ledger.score[_other(side)]
        if goals[side] != ledger.score[side] - (1 if won_so else 0):
            problems.append(
                "%s goals credited=%d score=%d"
                % (side, goals[side], ledger.score[side]))
    return problems
