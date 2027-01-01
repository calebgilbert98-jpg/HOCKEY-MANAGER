# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""League memory: the living history between teams.

A dynasty sim forgets everything the moment a season rolls over unless
something writes it down. This module is that something. It records the
events that actually create bad blood between two teams --

- playoff series (eliminations, Game 7s, sweeps, Finals),
- dirty hits (suspensions, injuries),
- blowouts (margin >= 4),
- trade fleecings (one side plainly robbed the other),

-- and turns them into three things the rest of the game can use:

1. **Rivalry intensity** (0-100, symmetric) plus directional *bad blood*
   (the loser/victim holds more of it than the winner/offender).
2. **Playoff revenge flags**: the eliminated team wants the team that
   eliminated them, for a bounded window of seasons. The flag is
   refreshed if they lose to them again, *fulfilled* if they finally
   eliminate them back, and *expired* if the window closes.
3. **Callback story hooks** for a matchup or a trade: templated
   media/fan lines that reference the actual past event, with its date
   ("Toronto eliminated Boston 4-3 in the 2026 Eastern Conference
   Final (2026-05-02) -- Boston has not forgotten").

Memory decays: intensity and bad blood shrink every season, event
salience fades for story ranking, and revenge windows close. The event
log keeps the newest and heaviest events (``MAX_EVENTS``; playoff series
are the last to go) -- old grudges stop *burning* long before they
stop being *mentioned*.

Design rules (matching the rest of the codebase):

- Self-contained, stdlib only, no imports from the game. Callers wire
  it in; nothing here reaches into sim math.
- Duck-typed: a "team" may be a string, a dict, or any object with a
  ``team_name`` / ``name`` / ``abbr`` / ``id``. Dates may be strings or
  ``date``/``datetime`` objects. Numbers may be numeric strings.
- Deterministic: no randomness, no wall clock, no ``hash()``. Template
  choice is by event sequence number, so the same history always
  produces the same lines (important for save/replay and QA).
- Persistence is plain JSON-safe dicts via ``to_dict``/``from_dict``;
  ``from_dict`` tolerates missing/junk fields (old saves).

Typical wiring::

    memory = LeagueMemory(season=2026)
    memory.record_playoff_series("Toronto", "Boston", season=2026,
                                 date="2026-05-02", series_score="4-3",
                                 round_name="Eastern Conference Final")
    memory.record_dirty_hit("Boston", "Toronto", season=2026,
                            date="2026-05-01", player="J. Marchand-like",
                            victim_player="A. Star", suspension_games=3)
    memory.advance_season(2027)              # at season rollover
    memory.rivalry_intensity("Toronto", "Boston")     # -> float 0-100
    memory.has_revenge("Boston", "Toronto")           # -> True
    memory.story_hooks_for_matchup("Boston", "Toronto", season=2027)
    save_blob = memory.to_dict()
    memory = LeagueMemory.from_dict(save_blob)
"""

from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "LeagueMemory",
    "ensure_memory",
    "intensity_label",
    "EVENT_KINDS",
    "DECAY_PER_SEASON",
    "REVENGE_WINDOW_SEASONS",
    "BLOWOUT_MIN_MARGIN",
]

# --- tuning constants -------------------------------------------------------
DECAY_PER_SEASON = 0.82        # intensity/bad-blood multiplier per season
SALIENCE_DECAY_PER_SEASON = 0.85  # how fast an event fades for story rank
REVENGE_WINDOW_SEASONS = 3     # flag set in S is active through S + 3
BLOWOUT_MIN_MARGIN = 4         # smaller wins are just wins
PRUNE_BELOW = 1.0              # rivalries colder than this are dropped
MAX_INTENSITY = 100.0
MAX_EVENTS = 600               # bounded log: oldest pruned first (lane4:
                               # blowouts now record league-wide, ~100/
                               # season, so an unbounded log + full
                               # re-serialize per record would grow
                               # forever). Events backing an ACTIVE
                               # revenge flag are never pruned.

EVENT_KINDS = ("playoff_series", "dirty_hit", "blowout", "trade_fleecing",
               "generic")

# Base heat each event kind injects into a rivalry (before modifiers).
_BASE_WEIGHT = {
    "playoff_series": 20.0,
    "dirty_hit": 16.0,
    "blowout": 5.0,
    "trade_fleecing": 14.0,
    "generic": 8.0,
}


# --- duck-typing helpers ----------------------------------------------------
def _team_id(team: Any) -> str:
    """Canonical display id for a team given as str/dict/object."""
    if team is None:
        return ""
    if isinstance(team, str):
        return team.strip()
    if isinstance(team, dict):
        for key in ("team_name", "name", "abbr", "abbreviation", "id",
                    "team_id"):
            val = team.get(key)
            if val not in (None, ""):
                return str(val).strip()
        return ""
    for attr in ("team_name", "name", "abbr", "abbreviation", "id",
                 "team_id"):
        val = getattr(team, attr, None)
        if val not in (None, "") and not callable(val):
            return str(val).strip()
    return str(team).strip()


def _num(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _int(value: Any, default: int = 0) -> int:
    return int(_num(value, float(default)))


def _date_label(date: Any, season: int) -> Tuple[str, str]:
    """Return (stored_date, human_label). Either may be season-derived."""
    if date is None or date == "":
        return "", (f"{season} season" if season else "an earlier season")
    # date/datetime objects (duck-typed: anything with isoformat).
    iso = getattr(date, "isoformat", None)
    if callable(iso):
        try:
            text = str(iso())[:10]
            return text, text
        except Exception:
            pass
    text = str(date).strip()
    return text, text


def _season_of(season: Any, date: Any, fallback: int) -> int:
    if season not in (None, ""):
        return _int(season, fallback)
    # Infer from an ISO-ish date's year.
    text = ""
    iso = getattr(date, "isoformat", None)
    if callable(iso):
        try:
            text = str(iso())
        except Exception:
            text = ""
    elif date:
        text = str(date)
    head = text.strip()[:4]
    if len(head) == 4 and head.isdigit():
        return int(head)
    return fallback


def _pair_key(a: str, b: str) -> Tuple[str, str]:
    ka, kb = a.casefold(), b.casefold()
    return (ka, kb) if ka <= kb else (kb, ka)


def intensity_label(intensity: float) -> str:
    """Human label for a 0-100 rivalry intensity."""
    value = _num(intensity)
    if value >= 75:
        return "blood feud"
    if value >= 50:
        return "heated rivalry"
    if value >= 30:
        return "rivalry"
    if value >= 12:
        return "simmering"
    if value > 0:
        return "faint history"
    return "no history"


# --- callback templates -----------------------------------------------------
# Every template embeds {summary} (which itself carries the date and the
# concrete detail) so a callback can never drift from the event it cites.
# Selection is by event id modulo the list length: deterministic.
_TEMPLATES: Dict[str, Dict[str, List[str]]] = {
    "playoff_series": {
        "media": [
            "The history is impossible to ignore: {summary}. "
            "{target} has waited for this rematch ever since.",
            "Storylines write themselves here -- {summary}, and "
            "{target} still talks about it.",
            "Circle this one. {summary}; {actor} knows {target} "
            "remembers every shift of it.",
        ],
        "fan": [
            "{target} fans have not forgotten: {summary}. "
            "Tonight is payback night.",
            "You can feel it in the building -- {summary}, and the "
            "{target} faithful want revenge.",
        ],
    },
    "dirty_hit": {
        "media": [
            "Bad blood alert: {summary}. Expect the officials to have "
            "their hands full early.",
            "This matchup carries a grudge -- {summary}, and nobody "
            "in the {target} room has let it go.",
        ],
        "fan": [
            "{target} fans still boo {actor} on sight: {summary}.",
            "Keep your head up tonight. {summary}, and {target} "
            "owes one back.",
        ],
    },
    "blowout": {
        "media": [
            "Last time out it was not close: {summary}. {target} "
            "would love to return the favour.",
            "Revenge for a rout? {summary} -- {target} has had that "
            "score circled ever since.",
        ],
        "fan": [
            "{target} fans still wince at it: {summary}. "
            "Time to even the score.",
            "Nobody in {target} colours forgot {summary}.",
        ],
    },
    "trade_fleecing": {
        "media": [
            "Front offices remember too: {summary}. {target}'s fans "
            "have not forgiven their GM for that one.",
            "Every {actor}-{target} deal gets measured against the "
            "last one: {summary}.",
        ],
        "fan": [
            "{target} fans still call it the fleecing: {summary}.",
            "Do not mention that trade in {target}. {summary}.",
        ],
    },
    "generic": {
        "media": [
            "There is history here: {summary}.",
            "These teams have a past -- {summary}.",
        ],
        "fan": [
            "{target} fans remember: {summary}.",
            "Old grudges die hard: {summary}.",
        ],
    },
}


class LeagueMemory:
    """Living rivalry/revenge/story memory for one league save."""

    def __init__(self, season: Any = None):
        self.current_season: int = _int(season, 0)
        self._seq: int = 0                       # event id counter
        self._events: List[Dict[str, Any]] = []  # permanent log
        # pair_key -> {teams, intensity, bad_blood{team: x}, season,
        #              event_count, last_event_id}
        self._rivalries: Dict[Tuple[str, str], Dict[str, Any]] = {}
        # [{team, opponent, set_season, expires_season, status, strength,
        #   event_id, reason, fulfilled_season}]
        self._revenge: List[Dict[str, Any]] = []
        self._display: Dict[str, str] = {}       # casefold id -> display
        # Surfacing counter (lane A/C): hooks actually returned to a
        # caller, by kind. Recording without surfacing was invisible
        # (0 events surfaced in 2 soaked seasons); this makes the
        # surfacing rate measurable instead of keyword archaeology.
        self._surfaced_count: int = 0
        self._surfaced_by_kind: Dict[str, int] = {}

    # -- internal plumbing ---------------------------------------------------
    def _register(self, team: Any) -> str:
        tid = _team_id(team)
        if tid:
            self._display.setdefault(tid.casefold(), tid)
            return self._display[tid.casefold()]
        return ""

    def _resolve(self, team: Any) -> str:
        tid = _team_id(team)
        return self._display.get(tid.casefold(), tid)

    def _rivalry_for(self, a: str, b: str) -> Dict[str, Any]:
        key = _pair_key(a, b)
        entry = self._rivalries.get(key)
        if entry is None:
            entry = {
                "teams": [a, b],
                "intensity": 0.0,
                "bad_blood": {a: 0.0, b: 0.0},
                "season": self.current_season,
                "event_count": 0,
                "last_event_id": 0,
            }
            self._rivalries[key] = entry
        return entry

    @staticmethod
    def _bump(current: float, weight: float) -> float:
        """Diminishing-returns heat: hot rivalries are harder to heat."""
        headroom = max(0.0, 1.0 - current / MAX_INTENSITY)
        return round(min(MAX_INTENSITY, current + weight * headroom), 4)

    def _apply_heat(self, actor: str, target: str, weight: float,
                    season: int, event_id: int) -> None:
        entry = self._rivalry_for(actor, target)
        entry["intensity"] = self._bump(entry["intensity"], weight)
        blood = entry["bad_blood"]
        # The wronged side carries the full grudge; the other side
        # carries some too -- they know retaliation is coming.
        blood[target] = self._bump(blood.get(target, 0.0), weight)
        blood[actor] = self._bump(blood.get(actor, 0.0), weight * 0.4)
        entry["season"] = max(entry["season"], season)
        entry["event_count"] += 1
        entry["last_event_id"] = event_id

    def _record(self, kind: str, actor: Any, target: Any, season: Any,
                date: Any, weight: float, summary: str,
                detail: Dict[str, Any],
                players: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        actor_id, target_id = self._register(actor), self._register(target)
        if not actor_id or not target_id or \
                actor_id.casefold() == target_id.casefold():
            return None
        season_i = _season_of(season, date, self.current_season)
        if season_i > self.current_season:
            # A new season's event implies the calendar turned: decay
            # the old heat before adding the new. (Recording an old
            # event out of order never decays backwards.)
            self.advance_season(season_i)
        stored_date, label = _date_label(date, season_i)
        self._seq += 1
        event = {
            "id": self._seq,
            "kind": kind,
            "season": season_i,
            "date": stored_date,
            "date_label": label,
            "actor": actor_id,
            "target": target_id,
            "teams": [actor_id, target_id],
            "weight": round(float(weight), 4),
            "summary": summary,
            "detail": dict(detail),
            "players": [str(p) for p in (players or []) if p],
        }
        self._events.append(event)
        self._apply_heat(actor_id, target_id, weight, season_i, event["id"])
        if len(self._events) > MAX_EVENTS:
            protected = {f["event_id"] for f in self._revenge
                         if f.get("status") == "active"}
            # The lightest go first, the oldest of them before the newer;
            # a playoff series goes only when nothing else is left.
            spare = sorted((e for e in self._events
                            if e["id"] not in protected
                            and e["id"] != event["id"]),
                           key=lambda e: (e["kind"] == "playoff_series",
                                          e["weight"], e["id"]))
            drop = {e["id"]
                    for e in spare[:len(self._events) - MAX_EVENTS]}
            self._events = [e for e in self._events if e["id"] not in drop]
        return dict(event)

    # -- recording events ----------------------------------------------------
    def record_playoff_series(self, winner: Any, loser: Any,
                              season: Any = None, date: Any = None,
                              series_score: Any = None,
                              games: Any = None,
                              round_name: Any = None) -> Optional[Dict[str, Any]]:
        """Record an elimination. Sets/refreshes the loser's revenge flag;
        fulfils the winner's flag if they were the ones seeking revenge."""
        w, l = self._resolve(winner), self._resolve(loser)
        if not w or not l or w.casefold() == l.casefold():
            return None
        score_text, games_played, loser_wins = "", _int(games, 0), None
        if series_score:
            score_text = str(series_score).strip()
            parts = score_text.replace(":", "-").split("-")
            if len(parts) == 2 and all(p.strip().isdigit() for p in parts):
                loser_wins = int(parts[1])
                games_played = games_played or int(parts[0]) + loser_wins
        if not score_text and 4 <= games_played <= 7:
            score_text = f"4-{games_played - 4}"
            loser_wins = games_played - 4
        season_i = _season_of(season, date, self.current_season)
        _, label = _date_label(date, season_i)
        round_text = str(round_name).strip() if round_name else ""
        where = (f"in the {season_i} {round_text}" if round_text
                 else f"in the {season_i} playoffs")
        score_part = f" {score_text}" if score_text else ""
        summary = f"{w} eliminated {l}{score_part} {where} ({label})"

        weight = _BASE_WEIGHT["playoff_series"]
        if games_played >= 7:
            weight += 10.0          # Game 7 heartbreak
        elif games_played == 6:
            weight += 5.0
        if loser_wins == 0:
            weight += 6.0           # swept: humiliation
        lowered = round_text.casefold()
        if "final" in lowered or "cup" in lowered:
            weight += 8.0

        # Revenge bookkeeping is decided against flags as they stood
        # *before* this series, then applied after recording.
        fulfilled = self._active_flag(w, l, season_i)
        event = self._record(
            "playoff_series", w, l, season_i, date, weight, summary,
            {"series_score": score_text, "games": games_played,
             "round": round_text,
             "revenge_fulfilled": bool(fulfilled)})
        if event is None:
            return None
        if fulfilled is not None:
            fulfilled["status"] = "fulfilled"
            fulfilled["fulfilled_season"] = season_i
            # Settling a score is itself a story -- and it stings the
            # other way now.
            self._apply_heat(w, l, 6.0, season_i, event["id"])
        self._set_revenge(l, w, season_i, event["id"],
                          reason=summary, strength=weight)
        return event

    def record_dirty_hit(self, offender_team: Any, victim_team: Any,
                         season: Any = None, date: Any = None,
                         player: Any = None, victim_player: Any = None,
                         suspension_games: Any = 0,
                         injury: Any = False) -> Optional[Dict[str, Any]]:
        """Record a dirty hit. Bad blood, not a revenge flag (flags are
        for playoff eliminations)."""
        off, vic = self._resolve(offender_team), self._resolve(victim_team)
        if not off or not vic or off.casefold() == vic.casefold():
            return None
        season_i = _season_of(season, date, self.current_season)
        _, label = _date_label(date, season_i)
        susp = max(0, _int(suspension_games, 0))
        hurt = bool(injury)
        who = str(player).strip() if player else off
        whom = str(victim_player).strip() if victim_player else vic
        summary = (f"{who} ({off}) laid a dirty hit on {whom} ({vic}) "
                   f"on {label}")
        extras = []
        if susp:
            extras.append(f"{susp}-game suspension")
        if hurt:
            extras.append(f"{whom} was injured")
        if extras:
            summary += " (" + "; ".join(extras) + ")"
        weight = (_BASE_WEIGHT["dirty_hit"] + min(susp, 10) * 1.5
                  + (8.0 if hurt else 0.0))
        players = [p for p in (player, victim_player) if p]
        return self._record(
            "dirty_hit", off, vic, season_i, date, weight, summary,
            {"player": str(player) if player else "",
             "victim_player": str(victim_player) if victim_player else "",
             "suspension_games": susp, "injury": hurt},
            players=players)

    def record_blowout(self, winner: Any, loser: Any,
                       season: Any = None, date: Any = None,
                       goals_for: Any = None, goals_against: Any = None,
                       margin: Any = None) -> Optional[Dict[str, Any]]:
        """Record a rout. Returns None (records nothing) below the
        blowout margin -- a 3-1 win is not a grudge."""
        w, l = self._resolve(winner), self._resolve(loser)
        if not w or not l or w.casefold() == l.casefold():
            return None
        gf, ga = _int(goals_for, -1), _int(goals_against, -1)
        if gf >= 0 and ga >= 0:
            margin_i = gf - ga
            score_text = f"{gf}-{ga}"
        else:
            margin_i = _int(margin, 0)
            score_text = ""
        if margin_i < BLOWOUT_MIN_MARGIN:
            return None
        season_i = _season_of(season, date, self.current_season)
        _, label = _date_label(date, season_i)
        score_part = f" {score_text}" if score_text else \
            f" by {margin_i} goals"
        summary = f"{w} routed {l}{score_part} on {label}"
        weight = min(22.0, _BASE_WEIGHT["blowout"] + margin_i * 1.5)
        return self._record(
            "blowout", w, l, season_i, date, weight, summary,
            {"goals_for": gf if gf >= 0 else None,
             "goals_against": ga if ga >= 0 else None,
             "margin": margin_i})

    def record_trade_fleecing(self, fleecer: Any, fleeced: Any,
                              season: Any = None, date: Any = None,
                              player: Any = None, assets: Any = None,
                              value_gap: Any = None
                              ) -> Optional[Dict[str, Any]]:
        """Record a lopsided trade. ``value_gap`` may be a 0-1 fraction
        or a points figure; either way it only scales the heat."""
        winner, loser = self._resolve(fleecer), self._resolve(fleeced)
        if not winner or not loser or \
                winner.casefold() == loser.casefold():
            return None
        season_i = _season_of(season, date, self.current_season)
        _, label = _date_label(date, season_i)
        gap = _num(value_gap, 0.0)
        gap_heat = gap * 20.0 if 0 < gap <= 1 else min(max(gap, 0.0), 20.0) * 0.5
        detail_bits = []
        if player:
            detail_bits.append(f"landing {player}")
        if assets:
            detail_bits.append(f"for {assets}")
        tail = (" " + " ".join(detail_bits)) if detail_bits else ""
        summary = (f"{winner} fleeced {loser} in a trade on {label}{tail}")
        weight = _BASE_WEIGHT["trade_fleecing"] + gap_heat
        return self._record(
            "trade_fleecing", winner, loser, season_i, date, weight,
            summary,
            {"player": str(player) if player else "",
             "assets": str(assets) if assets else "",
             "value_gap": gap},
            players=[player] if player else [])

    def record_event(self, kind: Any, actor: Any, target: Any,
                     season: Any = None, date: Any = None,
                     summary: Any = None, weight: Any = None,
                     players: Any = None) -> Optional[Dict[str, Any]]:
        """Generic escape hatch for other grudges (brawls, offer sheets,
        coach poaching...). Unknown kinds are stored as ``generic``."""
        kind_text = str(kind or "generic").strip().casefold()
        if kind_text not in EVENT_KINDS:
            kind_text = "generic"
        a, t = self._resolve(actor), self._resolve(target)
        if not a or not t or a.casefold() == t.casefold():
            return None
        season_i = _season_of(season, date, self.current_season)
        _, label = _date_label(date, season_i)
        text = str(summary).strip() if summary else \
            f"{a} wronged {t} on {label}"
        heat = _num(weight, _BASE_WEIGHT[kind_text]) if weight is not None \
            else _BASE_WEIGHT[kind_text]
        player_list = list(players) if isinstance(players, (list, tuple)) \
            else ([players] if players else [])
        return self._record(kind_text, a, t, season_i, date,
                            max(0.0, heat), text, {}, players=player_list)

    # -- revenge flags -------------------------------------------------------
    def _active_flag(self, team: str, opponent: str,
                     season: int) -> Optional[Dict[str, Any]]:
        for flag in self._revenge:
            if (flag["status"] == "active"
                    and flag["team"].casefold() == team.casefold()
                    and flag["opponent"].casefold() == opponent.casefold()
                    and season <= flag["expires_season"]):
                return flag
        return None

    def _set_revenge(self, team: str, opponent: str, season: int,
                     event_id: int, reason: str, strength: float) -> None:
        existing = self._active_flag(team, opponent, season)
        if existing is not None:
            # Eliminated by them *again*: same flag, hotter, window reset.
            existing["set_season"] = season
            existing["expires_season"] = season + REVENGE_WINDOW_SEASONS
            existing["event_id"] = event_id
            existing["reason"] = reason
            existing["strength"] = round(
                min(MAX_INTENSITY, existing["strength"] + strength), 4)
            return
        self._revenge.append({
            "team": team, "opponent": opponent,
            "set_season": season,
            "expires_season": season + REVENGE_WINDOW_SEASONS,
            "status": "active",
            "strength": round(float(strength), 4),
            "event_id": event_id, "reason": reason,
            "fulfilled_season": None,
        })

    def has_revenge(self, team: Any, opponent: Any,
                    season: Any = None) -> bool:
        """Does ``team`` carry an active playoff-revenge flag vs
        ``opponent`` (as of ``season``, default: current)?"""
        season_i = self.current_season if season is None else _int(season)
        return self._active_flag(self._resolve(team),
                                 self._resolve(opponent),
                                 season_i) is not None

    def revenge_flags(self, team: Any = None, opponent: Any = None,
                      active_only: bool = True,
                      season: Any = None) -> List[Dict[str, Any]]:
        """Revenge flags, optionally filtered. Copies, newest first."""
        season_i = self.current_season if season is None else _int(season)
        team_id = self._resolve(team) if team is not None else ""
        opp_id = self._resolve(opponent) if opponent is not None else ""
        out = []
        for flag in self._revenge:
            if team_id and flag["team"].casefold() != team_id.casefold():
                continue
            if opp_id and flag["opponent"].casefold() != opp_id.casefold():
                continue
            if active_only and not (
                    flag["status"] == "active"
                    and season_i <= flag["expires_season"]):
                continue
            out.append(dict(flag))
        out.sort(key=lambda f: (f["set_season"], f["event_id"]),
                 reverse=True)
        return out

    def clear_revenge(self, team: Any, opponent: Any,
                      status: str = "fulfilled") -> bool:
        """Manually settle/expire a flag (e.g. revenge taken in a
        regular-season rout the caller deems sufficient)."""
        flag = self._active_flag(self._resolve(team),
                                 self._resolve(opponent),
                                 self.current_season)
        if flag is None:
            return False
        flag["status"] = status if status in ("fulfilled", "expired") \
            else "fulfilled"
        if flag["status"] == "fulfilled":
            flag["fulfilled_season"] = self.current_season
        return True

    # -- decay ---------------------------------------------------------------
    def advance_season(self, to_season: Any = None) -> int:
        """Roll the calendar: decay heat, expire revenge windows, prune
        cold rivalries. Returns seasons elapsed (0 = no-op, including
        attempts to go backwards). Call once per season rollover; also
        implied when an event from a later season is recorded."""
        target = self.current_season + 1 if to_season is None \
            else _int(to_season, self.current_season)
        elapsed = target - self.current_season
        if elapsed <= 0:
            return 0
        factor = DECAY_PER_SEASON ** elapsed
        cold = []
        for key, entry in self._rivalries.items():
            entry["intensity"] = round(entry["intensity"] * factor, 4)
            for team in entry["bad_blood"]:
                entry["bad_blood"][team] = round(
                    entry["bad_blood"][team] * factor, 4)
            entry["season"] = target
            if entry["intensity"] < PRUNE_BELOW:
                cold.append(key)
        for key in cold:
            del self._rivalries[key]   # events stay; the fire is out
        for flag in self._revenge:
            if flag["status"] == "active" and target > flag["expires_season"]:
                flag["status"] = "expired"
                flag["strength"] = round(flag["strength"] * factor, 4)
        self.current_season = target
        return elapsed

    # Alias: some callers think in "decay" rather than "advance".
    def decay(self, seasons: Any = 1) -> int:
        return self.advance_season(self.current_season + max(0, _int(seasons, 1)))

    # -- queries ---------------------------------------------------------------
    def rivalry_intensity(self, team_a: Any, team_b: Any,
                          season: Any = None) -> float:
        """Symmetric 0-100 intensity. With a future ``season``, returns
        the decayed projection without mutating anything."""
        entry = self._rivalries.get(
            _pair_key(self._resolve(team_a), self._resolve(team_b)))
        if entry is None:
            return 0.0
        value = entry["intensity"]
        if season is not None:
            ahead = _int(season, self.current_season) - self.current_season
            if ahead > 0:
                value = round(value * DECAY_PER_SEASON ** ahead, 4)
        return float(value)

    def bad_blood(self, team: Any, opponent: Any) -> float:
        """Directional grudge ``team`` holds against ``opponent``."""
        team_id = self._resolve(team)
        entry = self._rivalries.get(
            _pair_key(team_id, self._resolve(opponent)))
        if entry is None:
            return 0.0
        for name, value in entry["bad_blood"].items():
            if name.casefold() == team_id.casefold():
                return float(value)
        return 0.0

    def rivalry(self, team_a: Any, team_b: Any) -> Optional[Dict[str, Any]]:
        """Full rivalry snapshot (copy) or None if no living rivalry."""
        entry = self._rivalries.get(
            _pair_key(self._resolve(team_a), self._resolve(team_b)))
        if entry is None:
            return None
        return {
            "teams": list(entry["teams"]),
            "intensity": entry["intensity"],
            "label": intensity_label(entry["intensity"]),
            "bad_blood": dict(entry["bad_blood"]),
            "event_count": entry["event_count"],
            "last_event_id": entry["last_event_id"],
            "season": entry["season"],
            "revenge": self.revenge_flags(team_a, team_b)
                       + self.revenge_flags(team_b, team_a),
        }

    def top_rivalries(self, team: Any = None,
                      limit: int = 5) -> List[Dict[str, Any]]:
        """Hottest living rivalries, league-wide or for one team."""
        team_id = self._resolve(team) if team is not None else ""
        rows = []
        for entry in self._rivalries.values():
            if team_id and team_id.casefold() not in \
                    [t.casefold() for t in entry["teams"]]:
                continue
            rows.append({
                "teams": list(entry["teams"]),
                "intensity": entry["intensity"],
                "label": intensity_label(entry["intensity"]),
                "bad_blood": dict(entry["bad_blood"]),
                "event_count": entry["event_count"],
            })
        rows.sort(key=lambda r: (-r["intensity"], r["teams"]))
        return rows[:max(0, _int(limit, 5))]

    def events_between(self, team_a: Any, team_b: Any,
                       kinds: Any = None,
                       limit: Any = None) -> List[Dict[str, Any]]:
        """Event log for a pair (copies), newest first."""
        key = _pair_key(self._resolve(team_a), self._resolve(team_b))
        kind_set = None
        if kinds:
            kind_set = {str(k).casefold() for k in
                        (kinds if isinstance(kinds, (list, tuple, set))
                         else [kinds])}
        out = [dict(e) for e in self._events
               if _pair_key(e["actor"], e["target"]) == key
               and (kind_set is None or e["kind"] in kind_set)]
        out.sort(key=lambda e: e["id"], reverse=True)
        if limit is not None:
            out = out[:max(0, _int(limit, 0))]
        return out

    def event_count(self) -> int:
        return len(self._events)

    # -- story generation ------------------------------------------------------
    def _hook_for_event(self, event: Dict[str, Any], season: int,
                        boost: float = 0.0) -> Dict[str, Any]:
        age = max(0, season - event["season"])
        salience = round(event["weight"]
                         * SALIENCE_DECAY_PER_SEASON ** age + boost, 4)
        templates = _TEMPLATES.get(event["kind"], _TEMPLATES["generic"])
        fields = {"summary": event["summary"], "actor": event["actor"],
                  "target": event["target"], "date": event["date_label"],
                  "season": event["season"]}
        media = templates["media"][event["id"] % len(templates["media"])]
        fan = templates["fan"][event["id"] % len(templates["fan"])]
        media_line = media.format(**fields)
        return {
            "kind": event["kind"],
            "event_id": event["id"],
            "season": event["season"],
            "date": event["date"],
            "date_label": event["date_label"],
            "teams": list(event["teams"]),
            "summary": event["summary"],
            "salience": salience,
            "media_line": media_line,
            "fan_line": fan.format(**fields),
            "text": media_line,
        }

    def _pair_hooks(self, team_a: Any, team_b: Any, season: int,
                    trade: bool, player: Any,
                    limit: int) -> List[Dict[str, Any]]:
        a, b = self._resolve(team_a), self._resolve(team_b)
        if not a or not b or a.casefold() == b.casefold() or limit <= 0:
            return []
        hooks: List[Dict[str, Any]] = []
        used_events = set()

        # 1) An active revenge flag is always the lead story.
        for seeker, target in ((a, b), (b, a)):
            flag = self._active_flag(seeker, target, season)
            if flag is None:
                continue
            origin = next((e for e in self._events
                           if e["id"] == flag["event_id"]), None)
            if origin is not None:
                hook = self._hook_for_event(origin, season, boost=25.0)
                hook["kind"] = "revenge"
                hook["revenge_team"] = seeker
                hook["media_line"] = (
                    f"Revenge game: {seeker} gets another crack at "
                    f"{target}. {origin['summary']} -- that elimination "
                    f"still stings.")
                hook["fan_line"] = (
                    f"{seeker} fans have waited for this: "
                    f"{origin['summary']}. Payback time.")
                hook["text"] = hook["media_line"]
                hooks.append(hook)
                used_events.add(origin["id"])

        # 2) Ranked callbacks from the event log. Trade queries lead
        #    with past fleecings and with events naming the player.
        player_text = str(player).strip().casefold() if player else ""
        ranked = []
        for event in self.events_between(a, b):
            if event["id"] in used_events:
                continue
            boost = 0.0
            if trade and event["kind"] == "trade_fleecing":
                boost += 20.0
            if player_text and player_text in \
                    [p.casefold() for p in event["players"]]:
                boost += 15.0
            ranked.append(self._hook_for_event(event, season, boost=boost))
        ranked.sort(key=lambda h: (-h["salience"], -h["event_id"]))
        hooks.extend(ranked)

        # 3) A trade between blood rivals is a story even with no past
        #    deal to cite.
        if trade and not any(h["kind"] == "trade_fleecing" for h in hooks):
            intensity = self.rivalry_intensity(a, b, season=season)
            if intensity >= 30:
                hooks.append({
                    "kind": "rivalry_warning",
                    "event_id": None,
                    "season": season,
                    "date": "",
                    "date_label": f"{season} season",
                    "teams": [a, b],
                    "summary": "",
                    "salience": round(intensity / 4.0, 4),
                    "media_line": (
                        f"Dealing with the enemy: {a} and {b} are a "
                        f"{intensity_label(intensity)} "
                        f"(intensity {intensity:.0f}/100), so any trade "
                        f"between them will be judged harshly by both "
                        f"fanbases."),
                    "fan_line": (
                        f"{a} trading with {b}? Fans on both sides of "
                        f"this {intensity_label(intensity)} will hate "
                        f"whoever loses the deal."),
                    "text": "",
                })
                hooks[-1]["text"] = hooks[-1]["media_line"]
        return hooks[:limit]

    def mark_surfaced(self, hooks: List[Dict[str, Any]]) -> None:
        """Count hooks that were put in front of the player."""
        self._surfaced_count += len(hooks)
        for hook in hooks:
            kind = str(hook.get("kind", "generic"))
            self._surfaced_by_kind[kind] = \
                self._surfaced_by_kind.get(kind, 0) + 1

    def surfacing_report(self) -> Dict[str, Any]:
        """{events_recorded, hooks_surfaced, surfaced_by_kind} --
        the retained counter lane A asked for."""
        return {
            "events_recorded": len(self._events),
            "hooks_surfaced": int(self._surfaced_count),
            "surfaced_by_kind": dict(self._surfaced_by_kind),
        }

    def story_hooks_for_matchup(self, team_a: Any, team_b: Any,
                                season: Any = None,
                                limit: int = 3) -> List[Dict[str, Any]]:
        """Callback hooks for an upcoming game: revenge first, then the
        most salient past events. Each hook carries ``media_line`` and
        ``fan_line`` referencing the event and its date."""
        season_i = self.current_season if season is None else _int(season)
        return self._pair_hooks(team_a, team_b, season_i, trade=False,
                                player=None, limit=_int(limit, 3))

    def story_hooks_for_trade(self, team_a: Any, team_b: Any,
                              player: Any = None, season: Any = None,
                              limit: int = 3) -> List[Dict[str, Any]]:
        """Callback hooks for a (proposed) trade between two teams:
        past fleecings first, player-linked history boosted, plus a
        rivalry warning when the pair genuinely hate each other."""
        season_i = self.current_season if season is None else _int(season)
        return self._pair_hooks(team_a, team_b, season_i, trade=True,
                                player=player, limit=_int(limit, 3))

    def callback_lines(self, team_a: Any, team_b: Any,
                       audience: str = "media", season: Any = None,
                       limit: int = 3) -> List[str]:
        """Just the lines, for a headline/ticker/fan-feed surface. These
        are counted as shown; the hook queries above are not."""
        key = "fan_line" if str(audience).casefold() == "fan" \
            else "media_line"
        hooks = self.story_hooks_for_matchup(team_a, team_b,
                                             season=season, limit=limit)
        self.mark_surfaced(hooks)
        return [h[key] for h in hooks]

    # -- persistence -----------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        """JSON-safe snapshot. Lists are sorted so equal memories
        serialize identically (round-trip equality is testable)."""
        rivalries = []
        for entry in self._rivalries.values():
            rivalries.append({
                "teams": list(entry["teams"]),
                "intensity": entry["intensity"],
                "bad_blood": dict(entry["bad_blood"]),
                "season": entry["season"],
                "event_count": entry["event_count"],
                "last_event_id": entry["last_event_id"],
            })
        rivalries.sort(key=lambda r: [t.casefold() for t in r["teams"]])
        return {
            "version": 1,
            "current_season": self.current_season,
            "seq": self._seq,
            "display": dict(self._display),
            "events": [dict(e, detail=dict(e["detail"]),
                            teams=list(e["teams"]),
                            players=list(e["players"]))
                       for e in self._events],
            "rivalries": rivalries,
            "revenge": [dict(f) for f in self._revenge],
            "surfaced_count": int(self._surfaced_count),
            "surfaced_by_kind": dict(self._surfaced_by_kind),
        }

    @classmethod
    def from_dict(cls, data: Any) -> "LeagueMemory":
        """Rebuild from ``to_dict`` output. Tolerates None/junk/missing
        fields (old saves) by returning whatever could be recovered."""
        memory = cls()
        if not isinstance(data, dict):
            return memory
        memory.current_season = _int(data.get("current_season"), 0)
        memory._seq = _int(data.get("seq"), 0)
        display = data.get("display")
        if isinstance(display, dict):
            memory._display = {str(k): str(v) for k, v in display.items()}
        events = data.get("events")
        if isinstance(events, list):
            for raw in events:
                if not isinstance(raw, dict):
                    continue
                actor = memory._register(raw.get("actor", ""))
                target = memory._register(raw.get("target", ""))
                if not actor or not target:
                    continue
                kind = str(raw.get("kind", "generic")).casefold()
                event = {
                    "id": _int(raw.get("id"), 0),
                    "kind": kind if kind in EVENT_KINDS else "generic",
                    "season": _int(raw.get("season"), 0),
                    "date": str(raw.get("date", "") or ""),
                    "date_label": str(raw.get("date_label", "") or
                                      raw.get("date", "") or ""),
                    "actor": actor, "target": target,
                    "teams": [actor, target],
                    "weight": _num(raw.get("weight"), 0.0),
                    "summary": str(raw.get("summary", "") or ""),
                    "detail": dict(raw["detail"])
                              if isinstance(raw.get("detail"), dict) else {},
                    "players": [str(p) for p in raw.get("players", [])]
                               if isinstance(raw.get("players"), list) else [],
                }
                memory._events.append(event)
                memory._seq = max(memory._seq, event["id"])
        if not memory.current_season:
            # A save from before the season was stored: the newest event's.
            memory.current_season = max(
                (e["season"] for e in memory._events), default=0)
        rivalries = data.get("rivalries")
        if isinstance(rivalries, list):
            for raw in rivalries:
                if not isinstance(raw, dict):
                    continue
                teams = raw.get("teams")
                if not isinstance(teams, list) or len(teams) != 2:
                    continue
                a = memory._register(teams[0])
                b = memory._register(teams[1])
                if not a or not b or a.casefold() == b.casefold():
                    continue
                blood_raw = raw.get("bad_blood")
                blood = {a: 0.0, b: 0.0}
                if isinstance(blood_raw, dict):
                    for name, value in blood_raw.items():
                        resolved = memory._resolve(name)
                        if resolved in blood:
                            blood[resolved] = _num(value, 0.0)
                memory._rivalries[_pair_key(a, b)] = {
                    "teams": [a, b],
                    "intensity": _num(raw.get("intensity"), 0.0),
                    "bad_blood": blood,
                    "season": _int(raw.get("season"),
                                   memory.current_season),
                    "event_count": _int(raw.get("event_count"), 0),
                    "last_event_id": _int(raw.get("last_event_id"), 0),
                }
        revenge = data.get("revenge")
        if isinstance(revenge, list):
            for raw in revenge:
                if not isinstance(raw, dict):
                    continue
                team = memory._register(raw.get("team", ""))
                opponent = memory._register(raw.get("opponent", ""))
                if not team or not opponent:
                    continue
                status = str(raw.get("status", "active")).casefold()
                memory._revenge.append({
                    "team": team, "opponent": opponent,
                    "set_season": _int(raw.get("set_season"), 0),
                    "expires_season": _int(raw.get("expires_season"), 0),
                    "status": status if status in
                              ("active", "fulfilled", "expired")
                              else "active",
                    "strength": _num(raw.get("strength"), 0.0),
                    "event_id": _int(raw.get("event_id"), 0),
                    "reason": str(raw.get("reason", "") or ""),
                    "fulfilled_season": raw.get("fulfilled_season")
                    if isinstance(raw.get("fulfilled_season"), int)
                    else None,
                })
        memory._surfaced_count = max(0, _int(data.get("surfaced_count"), 0))
        by_kind = data.get("surfaced_by_kind")
        if isinstance(by_kind, dict):
            memory._surfaced_by_kind = {
                str(k): max(0, _int(v, 0)) for k, v in by_kind.items()}
        return memory


def ensure_memory(league: Any, season: Any = None) -> LeagueMemory:
    """Duck-typed integration: fetch (or create and attach) the
    ``LeagueMemory`` living on a league object/dict as
    ``league_memory``. Accepts a stored dict (old save) and upgrades it
    in place. Returns a detached memory for unattachable inputs."""
    try:
        if isinstance(league, dict):
            existing = league.get("league_memory")
            if isinstance(existing, LeagueMemory):
                return existing
            memory = LeagueMemory.from_dict(existing) \
                if isinstance(existing, dict) else LeagueMemory(season)
            league["league_memory"] = memory
            return memory
        existing = getattr(league, "league_memory", None)
        if isinstance(existing, LeagueMemory):
            return existing
        memory = LeagueMemory.from_dict(existing) \
            if isinstance(existing, dict) else LeagueMemory(season)
        league.league_memory = memory
        return memory
    except Exception:
        return LeagueMemory(season)
