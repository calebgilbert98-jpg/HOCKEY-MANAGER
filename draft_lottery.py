# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Televised draft lottery + expansion top-3 pin.

Base rules (close to the NHL's, 2022+): the bottom 11 teams by regular-season
points are eligible; weighted draws decide the top picks (a drawn
team is excluded from later draws); the rest of the non-playoff pool
falls by reverse standings. A traded pick keeps its ORIGINAL team's
lottery slot.

Expansion rule (Puck Dynasty, pinned top-3)
-------------------------------------------
In an expansion club's FIRST entry draft -- the draft recorded at
expansion time (``entry_draft_year`` in the expansion history, i.e.
the summer before its inaugural season) -- its first-round slot is
pinned inside the top 3:

* The expansion club does not seed by standings (it has played no
  games; a 0-point row must not make it the "worst" team). It enters
  the draw with shares equal to the 3rd-worst seed (11.5 shares,
  alongside the bottom 11's published shares; win-#1 odds shown are
  shares normalized over the enlarged pool).
* Picks 1-3 are drawn without replacement, EXCEPT that whenever the
  remaining top-3 slots equal the number of undrawn expansion clubs,
  those slots are forced to the expansion club(s). One expansion
  club therefore picks #1, #2, or #3 -- never lower. Two expansion
  clubs in one draft both land in the top 3 (a non-expansion club
  can then only take #1).
* Picks 4..N (the rest of the non-playoff pool) fall by reverse
  standings among non-expansion clubs.
* Rounds 2-7: the expansion club's slot is pinned 3rd in each round
  (2nd and 3rd when two clubs expand together), like the real
  Vegas/Seattle subsequent-round slot.
* The pin follows the pick: if the expansion club trades its
  first-rounder, the acquiring club selects in the pinned slot.
* From its second entry draft on, the club seeds by standings like
  everyone else. Pre-lottery projections (draft order before the
  draw) show the expansion club at its pinned slot (#3, or #2/#3).

Public API:
- run_lottery(league, year, rng=None) -> reveal rows, each {pick,
  team, original_team, odds_pct, movement, expansion,
  pinned_top3}. Persists to league.lottery_results[year]
  (idempotent -- re-running returns the stored rows).
- expansion_teams_for_year(league, year) / expansion_lottery_rules()
- projected_round1_names / round_slot_positions: draft-order slots
  (lottery rows when drawn, pinned projection before, rounds 2-7).
- lottery_reveal_text(rows) -> plain-text summary for the inbox.
- LotteryRevealView: the televised countdown as a Tier-1 screen
  (show_screen "draft_lottery"), with the expansion rule on screen.

Wiring:
- game_classes.League.simulate_draft_lottery delegates here;
  League.get_draft_order sorts every round by round_slot_positions.
- expansion_live records entry_draft_year; main.py runs the lottery
  on lottery day (May 8) and delivers the inbox card.
"""

import importlib  # R18 deferred Tk-module imports
import random
from typing import Any, Dict, List, Optional

try:
    ctk = importlib.import_module("customtkinter")
except Exception:  # pure-logic use (QA/headless) without the UI stack
    ctk = None  # type: ignore

# Reverse-standings rank (1 = worst) -> % chance of picking first, as the
# NHL publishes it. The worst team's 25.5 is its own 18.5 plus the 7.0 held
# by ranks 12-16, who may move up only ten places and so can't reach #1.
# Not modelled: those five clubs winning a draw and moving up ten.
LOTTERY_ODDS: List[float] = [
    25.5, 13.5, 11.5, 9.5, 8.5, 7.5, 6.5, 6.0, 5.0, 3.5, 3.0,
]

LOTTERY_DAY_MONTH = 5
LOTTERY_DAY_DAY = 8

#: Expansion pin: guaranteed top-3 in its first entry draft, entering
#: the draw with the 3rd seed's shares (real Vegas/Seattle shape,
#: with the floor raised from 5th/6th to 3rd by design).
EXPANSION_PIN = 3
EXPANSION_SHARES = LOTTERY_ODDS[2]  # 11.5


def expansion_lottery_rules(names: Optional[List[str]] = None,
                            year: Optional[int] = None) -> str:
    """The expansion lottery rule in one player-readable paragraph.
    Used by the wizard, the reveal screen, the inbox and the docs
    so every surface states the same rule."""
    who = ", ".join(names) if names else "An expansion club"
    when = f"the {year} entry draft" if year else "its first entry draft"
    return (
        f"Expansion rule: {who} is pinned inside the top 3 in "
        f"{when}. It does not seed by standings (no games played); "
        f"it enters the draw with the 3rd seed's shares "
        f"({EXPANSION_SHARES:.1f}) and can win #1 or #2, but can "
        f"never fall below #3. Rounds 2-7 are pinned 3rd in each "
        f"round. If the pick is traded, the pin travels with it.")


def _team_name(t: Any) -> str:
    return getattr(t, "team_name", "") or ""


def _nhl_teams(league: Any) -> List[Any]:
    try:
        return [t for t in (getattr(league, "teams", []) or [])
                if getattr(t, "league_name", "") == "National Hockey League"]
    except Exception:
        return []


def _points(league: Any, team: Any) -> float:
    try:
        return float((getattr(league, "standings", {}) or {})
                     .get(_team_name(team), {}).get("Points", 0))
    except Exception:
        return 0.0


def _wins(league: Any, team: Any) -> int:
    try:
        return int((getattr(league, "standings", {}) or {})
                   .get(_team_name(team), {}).get("W", 0))
    except Exception:
        return 0


def _seed_key(league: Any, team: Any):
    """Lottery seeding: fewest points, then fewest wins.

    Real NHL breaks lottery ties by regulation wins; the game tracks
    only total W, so fewer total wins is the closest faithful proxy.
    Without this, ties fell back to roster order -- arbitrary odds."""
    return (_points(league, team), _wins(league, team))


def expansion_teams_for_year(league: Any, year: int) -> List[Any]:
    """Expansion clubs whose FIRST entry draft is ``year``, in
    expansion-record order. Sources, in order: the persisted
    expansion history (entry_draft_year, or season_year+1 for older
    records) and the team attribute stamped at execution. Relocated
    clubs are followed by their current name in the history."""
    by_name = {_team_name(t): t for t in _nhl_teams(league)}
    ordered: List[Any] = []
    seen = set()

    def _add(name):
        team = by_name.get(str(name or ""))
        if team is not None and _team_name(team) not in seen:
            seen.add(_team_name(team))
            ordered.append(team)

    try:
        state = getattr(league, "revolutionary_state", None) or {}
        history = ((state.get("expansion") or {}).get("history")
                   or []) if isinstance(state, dict) else []
    except Exception:
        history = []
    for record in history or []:
        if not isinstance(record, dict):
            continue
        entry_year = record.get("entry_draft_year")
        if entry_year is None:
            try:
                entry_year = int(record.get("season_year")) + 1
            except (TypeError, ValueError):
                continue
        try:
            if int(entry_year) != int(year):
                continue
        except (TypeError, ValueError):
            continue
        for entry in record.get("teams") or []:
            if isinstance(entry, dict):
                _add(entry.get("team"))
    for team in _nhl_teams(league):
        try:
            if int(getattr(team, "expansion_entry_draft_year", 0)
                   or 0) == int(year):
                _add(_team_name(team))
        except (TypeError, ValueError):
            continue
    return ordered[:EXPANSION_PIN]      # a fourth club is seeded as usual


def _reverse_standings(league: Any,
                       exclude_names=frozenset()) -> List[Any]:
    teams = [t for t in _nhl_teams(league)
             if _team_name(t) not in exclude_names]
    teams.sort(key=lambda t: _seed_key(league, t))
    return teams


def eligible_teams(league: Any, year: Optional[int] = None) -> List[Any]:
    """Bottom 11 NHL teams by regular-season points (worst first).
    With ``year``, expansion clubs in their pinned first draft are
    excluded from standings seeding -- they enter separately."""
    exclude = frozenset()
    if year is not None:
        exclude = frozenset(
            _team_name(t) for t in expansion_teams_for_year(league, year))
    return _reverse_standings(league, exclude)[:11]


def _pinned_insert(names: List[str], expansion_names: List[str]
                   ) -> List[str]:
    """Insert expansion names at their pinned slots (top-3 in round
    1 projection / 3rd in later rounds): one club at #3, two at
    #2/#3, three at the top, ahead of the reverse-standings list."""
    if not expansion_names:
        return list(names)
    at = max(0, EXPANSION_PIN - len(expansion_names))
    return list(names[:at]) + list(expansion_names) + list(names[at:])


def projected_round1_names(league: Any, year: int) -> List[str]:
    """Pre-lottery round-1 order (all NHL clubs): reverse standings
    with expansion club(s) pinned at #3 (or #2/#3). This is what
    draft-order projections and pick-protection checks use before
    the draw; after the draw the stored rows govern the pool."""
    exp_names = [_team_name(t)
                 for t in expansion_teams_for_year(league, year)]
    rest = [_team_name(t) for t in _reverse_standings(
        league, frozenset(exp_names))]
    return _pinned_insert(rest, exp_names)


def round_slot_positions(league: Any, year: int,
                         round_num: int) -> Dict[str, int]:
    """{original_team: slot} for one round of ``year``'s entry draft.

    Round 1: stored lottery rows for the non-playoff pool, then the
    remaining clubs in projected order; before the draw, the pinned
    projection. Rounds 2-7: reverse standings with the expansion
    slot pinned 3rd (2nd/3rd for two clubs)."""
    exp_names = [_team_name(t)
                 for t in expansion_teams_for_year(league, year)]
    if round_num and int(round_num) > 1:
        rest = [_team_name(t) for t in _reverse_standings(
            league, frozenset(exp_names))]
        order = _pinned_insert(rest, exp_names)
        return {name: i + 1 for i, name in enumerate(order)}
    projected = projected_round1_names(league, year)
    rows = []
    try:
        stored = getattr(league, "lottery_results", None) or {}
        for key, value in stored.items():
            if int(key) == int(year):
                rows = list(value or [])
                break
    except Exception:
        rows = []
    if not rows:
        return {name: i + 1 for i, name in enumerate(projected)}
    drawn = [r.get("original_team") for r in
             sorted(rows, key=lambda r: r.get("pick", 0))
             if r.get("original_team")]
    order = drawn + [n for n in projected if n not in drawn]
    return {name: i + 1 for i, name in enumerate(order)}


def _current_owner_name(league: Any, original_name: str, year: int) -> str:
    """Who actually selects with the original team's first-rounder."""
    try:
        for t in _nhl_teams(league):
            for p in (t.get_picks_for_year(year) or []):
                if getattr(p, "round", 0) == 1 and \
                   getattr(p, "original_team", "") == original_name:
                    # The trade engine tracks ownership on the pick itself
                    # (current_team); the pick object stays in the original
                    # club's list, so the dict holder is NOT the owner.
                    return (getattr(p, "current_team", "") or
                            _team_name(t))
    except Exception:
        pass
    return original_name


def _weighted_draw(cands: List[Any], weights: List[float],
                   rng: random.Random) -> Any:
    total = sum(weights)
    r = rng.uniform(0, total)
    upto = 0.0
    for c, w in zip(cands, weights):
        upto += w
        if r <= upto:
            return c
    return cands[-1]


def run_lottery(league: Any, year: int,
                rng: Optional[random.Random] = None) -> List[Dict[str, Any]]:
    """Run the lottery (or return the stored result).

    Without expansion this is the real NHL draw. With expansion
    club(s) in their first draft, picks 1-3 are drawn with the
    top-3 pin described in the module docstring."""
    rng = rng or random  # career stream (rng_state.py)
    stored = getattr(league, "lottery_results", None) or {}
    if year in stored and stored[year]:
        return list(stored[year])

    exp_teams = expansion_teams_for_year(league, year)
    exp_names = [_team_name(t) for t in exp_teams]
    elig = eligible_teams(league, year)
    if len(elig) < 2:
        return []

    shares: Dict[str, float] = {}
    for team, odds in zip(elig, LOTTERY_ODDS):
        shares[_team_name(team)] = odds
    for name in exp_names:
        shares[name] = EXPANSION_SHARES
    total_shares = sum(shares.values())

    # Draw the top 3 without replacement, forcing expansion club(s)
    # in when the remaining top-3 slots would otherwise exclude one.
    # With no expansion this reduces to: draws for #1/#2, then the
    # best remaining reverse-standings club at #3 -- the real rules
    # (picks 3+ by standings), because the candidate pool for the
    # third slot is then restricted to the standings leader.
    drawn: List[str] = []
    candidates = [_team_name(t) for t in elig] + list(exp_names)
    for pick in (1, 2, 3):
        remaining = [n for n in candidates if n not in drawn]
        undrawn_exp = [n for n in exp_names if n not in drawn]
        slots_left = EXPANSION_PIN - pick + 1
        if undrawn_exp and slots_left <= len(undrawn_exp):
            pool = undrawn_exp  # pinned: expansion takes this slot
        elif pick == 3 and not exp_names:
            pool = remaining[:1]  # no third draw in the real rules
        else:
            pool = remaining
        drawn.append(_weighted_draw(
            pool, [shares[n] for n in pool], rng))

    all_nhl = _nhl_teams(league)
    pool_size = max(EXPANSION_PIN, len(all_nhl) - 16)
    tail = [_team_name(t) for t in _reverse_standings(
        league, frozenset(exp_names))
        if _team_name(t) not in drawn][:pool_size - EXPANSION_PIN]
    order = drawn + tail

    projected = projected_round1_names(league, year)
    pre_rank = {name: i + 1 for i, name in enumerate(projected)}

    rows: List[Dict[str, Any]] = []
    for pos, name in enumerate(order, start=1):
        pre = pre_rank.get(name, pos)
        share = shares.get(name, 0.0)
        # odds_pct is the win-#1 probability: published odds without
        # expansion (shares already sum to 100), normalized with it.
        odds_pct = (share / total_shares * 100.0) if share else 0.0
        rows.append({
            "pick": pos,
            "team": _current_owner_name(league, name, year),
            "original_team": name,
            "odds_pct": round(odds_pct, 1),
            "movement": pre - pos,  # + = jumped up
            "expansion": name in exp_names,
            "pinned_top3": name in exp_names,
        })

    try:
        if getattr(league, "lottery_results", None) is None:
            league.lottery_results = {}
        league.lottery_results[year] = [dict(r) for r in rows]
    except Exception:
        pass
    return rows


def lottery_reveal_text(rows: List[Dict[str, Any]], year: int) -> str:
    """Plain-text summary for the inbox card."""
    if not rows:
        return "The draft lottery could not be held."
    lines = [f"The {year} NHL Draft Lottery is complete. The televised "
             f"reveal ran down from {len(rows)} to 1:"]
    for r in rows:
        mv = r["movement"]
        arrow = f" (+{mv} ▲)" if mv > 0 else (f" ({mv} ▼)" if mv < 0 else "")
        tag = " [expansion, pinned top 3]" if r.get("expansion") else ""
        lines.append(f"#{r['pick']}: {r['team']}{arrow}{tag}")
    exp_names = [r["original_team"] for r in rows if r.get("expansion")]
    if exp_names:
        lines.append(expansion_lottery_rules(exp_names, year))
    return "\n".join(lines)


def reaction_line(row: Dict[str, Any]) -> str:
    """One televised reaction line for a revealed pick.

    House grammar: no emoji, no double-dash. Movement is carried by the
    +/- number (never color alone) on the results board.
    """
    mv, team, pick = row["movement"], row["team"], row["pick"]
    if row.get("expansion"):
        if pick == 1:
            return (f"{team} wins the lottery \u2014 the expansion "
                    f"club picks #1 overall!")
        return (f"{team} lands at #{pick} \u2014 the expansion "
                f"club's pinned top-3 slot.")
    if pick == 1:
        return f"{team} wins the lottery \u2014 #1 overall!"
    if pick == 2:
        return f"{team} takes #2 \u2014 the consolation prize nobody hates."
    if mv >= 5:
        return f"{team} leaps {mv} spots to #{pick} \u2014 the room erupts!"
    if mv >= 2:
        return f"{team} jumps to #{pick} (+{mv})."
    if mv <= -3:
        return f"{team} slides to #{pick} ({mv}) \u2014 groans in the war room."
    if mv < 0:
        return f"{team} falls to #{pick}."
    return f"{team} holds at #{pick}."


def apply_user_reactions(app: Any, rows: List[Dict[str, Any]]) -> None:
    """Fan/room teeth for the user's team (light, via the dynamics feed)."""
    try:
        user = getattr(app, "user_team", None)
        if user is None:
            return
        uname = _team_name(user)
        mine = [r for r in rows if r["team"] == uname or
                r["original_team"] == uname]
        if not mine:
            return
        from reputation_system import record_team_event
        for r in mine:
            mv = r["movement"]
            if r["pick"] == 1:
                record_team_event(user, "draft_lottery",
                                  f"Won the draft lottery -- selecting #1 "
                                  f"overall!", morale_delta=2, tone="up")
            elif mv >= 4:
                record_team_event(user, "draft_lottery",
                                  f"Jumped {mv} spots to #{r['pick']} in the "
                                  f"lottery.", morale_delta=1, tone="up")
            elif mv <= -3:
                record_team_event(user, "draft_lottery",
                                  f"Slid to #{r['pick']} in the lottery "
                                  f"({mv}).", morale_delta=-1, tone="down")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# The televised reveal window
# ---------------------------------------------------------------------------

class LotteryRevealView(ctk.CTkFrame if ctk is not None else object):
    """Broadcast-style countdown reveal, picks 16 -> 1, as a Tier-1 screen.

    Same televised countdown behavior as the old InGamePopup window, now
    embedded via ``HockeyManagerGUI.show_screen("draft_lottery", ...)``.
    In-progress state (revealed picks) writes through to a thin Tier-B
    session (``app.pending_sessions["draft_lottery"]``); the canonical
    rows persist on ``league.lottery_results[year]``.
    """

    def __init__(self, parent, year, rows, on_done=None, app=None):
        tk = importlib.import_module("tkinter")
        ctk.CTkFrame.__init__(self, parent)
        self.app = app if app is not None else parent
        self._close_screen = None  # set by show_screen()
        self._year = year
        self._rows = list(rows)
        self._on_done = on_done
        # Reveal order: 16..3, then the #2/#1 drama.
        tail = [r for r in self._rows if r["pick"] >= 3]
        head = [r for r in self._rows if r["pick"] < 3]
        tail.sort(key=lambda r: -r["pick"])
        head.sort(key=lambda r: -r["pick"])
        self._queue = tail + head
        self._revealed: List[Dict[str, Any]] = []
        self._timers: List[str] = []

        # Thin Tier-B session (write-through as picks are revealed).
        self._session_id = "draft_lottery"
        self._write_session(complete=False)

        # Job 3 polish: full house-grammar restyle on the shared card
        # components (ctk_theme). No emoji headings, no double-dash,
        # body text at the 12px floor through ui_scale.
        # (customtkinter is imported at module level.)
        init_ctk_theme = importlib.import_module("ctk_theme").init_ctk_theme
        heading = importlib.import_module("ctk_theme").heading
        body = importlib.import_module("ctk_theme").body
        primary_button = importlib.import_module("ctk_theme").primary_button
        secondary_button = importlib.import_module("ctk_theme").secondary_button
        wire_focus_ring = importlib.import_module("ctk_theme").wire_focus_ring
        PANEL = importlib.import_module("ctk_theme").PANEL
        BORDER = importlib.import_module("ctk_theme").BORDER
        GOLD = importlib.import_module("ctk_theme").GOLD
        scaled = importlib.import_module("ui_scale").scaled
        init_ctk_theme()
        self.configure(fg_color="transparent")

        # Controls pinned to the bottom of the screen. Packed BEFORE the
        # scroll frame so the packer docks them first and the scroll gets
        # only the remaining cavity -- never drawn underneath the bar.
        # Creation order = keyboard tab order.
        ctrls = ctk.CTkFrame(self, fg_color="transparent")
        ctrls.pack(fill="x", side="bottom", padx=24, pady=(8, 14))
        self._skip_btn = secondary_button(
            ctrls, text="Skip to results", command=self._skip)
        self._skip_btn.pack(side="left")
        rc = ctk.CTkFrame(ctrls, fg_color="transparent")
        rc.pack(side="right")
        self._close_btn = secondary_button(
            rc, text="Close", command=self._close)
        self._close_btn.pack(side="left")
        self._draft_btn = primary_button(
            rc, text="Open Draft Central", command=self._open_draft,
            state="disabled")
        self._draft_btn.pack(side="left", padx=(10, 0))
        for _b in (self._skip_btn, self._close_btn, self._draft_btn):
            wire_focus_ring(_b)

        scroll = ctk.CTkScrollableFrame(self, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        hdr = ctk.CTkFrame(scroll, fg_color="transparent")
        hdr.pack(fill="x", padx=24, pady=(18, 4))
        heading(hdr, "NHL Draft Lottery", size=22).pack(anchor="w")
        body(hdr, f"{year} \u00b7 The televised reveal \u00b7 "
                  f"picks {len(self._rows)} to 1",
             dim=True, size=12).pack(anchor="w", pady=(2, 0))
        _exp = [r["original_team"] for r in self._rows
                if r.get("expansion")]
        if _exp:
            body(hdr, expansion_lottery_rules(_exp, year),
                 dim=True, size=12, wraplength=scaled(640),
                 justify="left").pack(anchor="w", pady=(6, 0))

        # Stage: the current pick.
        stage = ctk.CTkFrame(scroll, fg_color=PANEL, corner_radius=12,
                             border_width=1, border_color=BORDER)
        stage.pack(fill="x", padx=24, pady=8)
        self._pick_var = tk.StringVar(value="\u2026")
        self._team_var = tk.StringVar(
            value="The balls are in the machine\u2026")
        self._detail_var = tk.StringVar(value="")
        heading(stage, "", size=32, text_color=GOLD,
                textvariable=self._pick_var).pack(pady=(14, 0))
        heading(stage, "", size=16, textvariable=self._team_var,
                wraplength=scaled(560)).pack(pady=2)
        body(stage, "", size=12, dim=True, textvariable=self._detail_var,
             wraplength=scaled(560), justify="center").pack(pady=(0, 14))

        # Results board (fills as revealed).
        body(scroll, "Results", dim=True, size=12).pack(
            anchor="w", padx=24, pady=(10, 4))
        results_card = ctk.CTkFrame(scroll, fg_color=PANEL, corner_radius=12)
        results_card.pack(fill="x", padx=24, pady=(0, 8))
        self._results_inner = ctk.CTkFrame(results_card,
                                           fg_color="transparent")
        self._results_inner.pack(fill="x", padx=8, pady=8)

        self._next()

    # -- Tier-B session ---------------------------------------------------
    def _write_session(self, complete=False):
        try:
            get_pending_session = importlib.import_module("popup_system").get_pending_session
            sess = get_pending_session(self.app, self._session_id)
            if sess is not None:
                sess.update(
                    kind="draft_lottery",
                    screen_id=self._session_id,
                    title=f"NHL Draft Lottery {self._year}",
                    year=self._year,
                    revealed=[r["pick"] for r in self._revealed],
                    complete=bool(complete),
                )
        except Exception:
            pass

    def _clear_session(self):
        try:
            sessions = getattr(self.app, "pending_sessions", None)
            if isinstance(sessions, dict):
                sessions.pop(self._session_id, None)
        except Exception:
            pass

    # -- reveal driver ----------------------------------------------------
    def _after(self, ms, fn):
        try:
            self._timers.append(self.after(ms, fn))
        except Exception:
            fn()

    def _next(self):
        if not self._queue:
            self._finale()
            return
        row = self._queue.pop(0)
        self._revealed.append(row)
        mv = row["movement"]
        arrow = f"  +{mv} ▲" if mv > 0 else (f"  {mv} ▼" if mv < 0 else "")
        odds = (f"{row['odds_pct']:.1f}% odds to win #1"
                if row["odds_pct"] > 0 else "outside the lottery")
        if row.get("expansion"):
            odds += " \u00b7 expansion, pinned top 3"
        self._pick_var.set(f"Pick {row['pick']}")
        self._team_var.set(row["team"])
        self._detail_var.set(f"{odds}{arrow}\n{reaction_line(row)}")
        self._board_append(row)
        self._write_session(complete=False)
        pause = 4200 if row["pick"] == 2 else 2300
        self._after(pause, self._next)

    def _board_append(self, row):
        # One house-grammar row per revealed pick: gold pick number, team,
        # and a signed movement figure -- never color alone.
        heading = importlib.import_module("ctk_theme").heading
        body = importlib.import_module("ctk_theme").body
        GOLD = importlib.import_module("ctk_theme").GOLD
        GREEN = importlib.import_module("ctk_theme").GREEN
        RED = importlib.import_module("ctk_theme").RED
        TEXT_DIM = importlib.import_module("ctk_theme").TEXT_DIM
        mv = row["movement"]
        if mv > 0:
            mv_txt, mv_color = f"+{mv}", GREEN
        elif mv < 0:
            mv_txt, mv_color = f"{mv}", RED
        else:
            mv_txt, mv_color = "\u2014", TEXT_DIM
        try:
            r = ctk.CTkFrame(self._results_inner, fg_color="transparent")
        except Exception:
            return
        r.pack(fill="x", pady=2)
        heading(r, f"#{row['pick']}", size=12,
                text_color=GOLD).pack(side="left", padx=(8, 10))
        label = row["team"]
        if row.get("expansion"):
            label += "  (expansion, pinned top 3)"
        body(r, label, size=12).pack(side="left")
        body(r, mv_txt, size=12, text_color=mv_color).pack(
            side="right", padx=8)

    def _skip(self):
        for t in self._timers:
            try:
                self.after_cancel(t)
            except Exception:
                pass
        self._timers = []
        while self._queue:
            row = self._queue.pop(0)
            self._revealed.append(row)
            self._board_append(row)
        self._finale()

    def _finale(self):
        self._pick_var.set("Lottery complete")
        top = next((r for r in self._revealed if r["pick"] == 1), None)
        self._team_var.set(
            f"{top['team']} selects #1 overall" if top else "")
        self._detail_var.set(
            "The order is set. Time to plan the draft.")
        try:
            self._draft_btn.configure(state="normal")
        except Exception:
            pass
        self._write_session(complete=True)
        if self._on_done:
            try:
                self._on_done()
            except Exception:
                pass
        # The reveal is finished: no in-progress state remains.
        self._clear_session()

    def _set_busy(self, busy, busy_text="Opening\u2026"):
        """Honest loading state for the Draft Central handoff.

        While Draft Central builds, the buttons are visibly disabled
        (never dead-clickable); on error they recover so the user can
        retry or close. Never raises.
        """
        try:
            if busy:
                self._skip_btn.configure(state="disabled")
                self._close_btn.configure(state="disabled")
                self._draft_btn.configure(state="disabled",
                                          text=busy_text)
                # Paint the busy state synchronously before the
                # (synchronous) handoff runs.
                self.update_idletasks()
            else:
                self._skip_btn.configure(state="normal")
                self._close_btn.configure(state="normal")
                self._draft_btn.configure(state="normal",
                                          text="Open Draft Central")
        except Exception:
            pass

    def _open_draft(self):
        self._set_busy(True)
        try:
            fn = getattr(self.app, "open_draft_day_central", None)
            if fn:
                fn()
        except Exception:
            # Error case recovers: buttons come back, user can retry.
            self._set_busy(False)
            return
        self._close()

    def _close(self):
        for t in self._timers:
            try:
                self.after_cancel(t)
            except Exception:
                pass
        self._clear_session()
        # Screen mode: return to the dashboard; the timers are cancelled
        # above so nothing keeps running after navigation.
        fn = getattr(self, '_close_screen', None)
        if callable(fn):
            try:
                fn()
                return
            except Exception:
                pass
        try:
            self.destroy()
        except Exception:
            pass
