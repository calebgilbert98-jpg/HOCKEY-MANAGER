# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""bulk_event_model.py -- ONE TRUTH bulk sim (2026-12-29).

The quick/bulk path used to be pure stat allocation: goals were drawn
from a Poisson, then PP goals / shots / periods / scorers / assists /
plus-minus were allocated backwards from the scoreline
(definitions_ledger labelled it "allocated fallback, not a hockey-state
generator").  Watched (spatial) and full (GameSim) games generate
events and derive stats; bulk now does the same at coarse resolution:

  chronological possession episodes (~27s, the coarsening of GameSim's
  zone ticks / spatial's 0.1s steps) -> entry -> touch chain inside the
  on-ice unit -> shot attempt -> shared mesh shot-fate (block/miss) ->
  conversion -> goal/save.  Penalties are events that create manpower
  state; a power play is the contiguous advantage sequence that
  follows, and a PP goal ends a minor -- PP% is therefore a count of
  canonical events, not a drawn table.  Assists credit the last two
  distinct non-shooter touches (same touch-ledger rule as GameSim
  EMERGENT_ASSISTS_V2 / spatial).  Hits, blocks, faceoffs, TOI,
  plus-minus and the goalie line are all derived from the event list.

Inputs are the SAME per-team goal expectations the old lightweight
path computed (team strength, stars, tactics matchup_modifiers,
situations, morale, condition, fatigue, scoring-rate slider), so
morale/chemistry/tactics move bulk in the same direction as the event
engines: expectation scales shot volume (sub-linearly) and conversion,
player morale moves finishing by the GameSim +/-3% formula, and line
chemistry (mesh_system.chemistry_input, the shared read) lengthens
touch chains and lifts conversion.  Injuries come off hit events
(hazard calibrated to injury_data.QUICK_ENGINE_GENERAL_RATE) and are
applied by the caller through the shared injury tables.

Clean-room: episode structure is our own coarsening design; no EHM
code/assets.  Pure given (teams, expectations, rng): no season-stat
writes here -- the caller applies the derived aggregates.
"""
import math
import random

# Calibration anchors (modern NHL / GameSim-spatial parity bands):
#   GPG ~3.02/team (caller expectation), SOG ~28.5/team, attempts
#   ~52, PPO ~2.8, PP% ~21.5%, A/G ~1.65, hits ~20/team,
#   faceoffs ~55/game, OT ~21%.
EPISODE_MEAN_S = 27.0
ATTEMPT_P_EV = 0.80
ATTEMPT_P_PP = 0.94
ATTEMPT_P_SH = 0.30
PENALTY_P_PER_EPISODE = 0.048      # defending team, discipline-scaled
HIT_P_PER_EPISODE = 0.30
INJURY_P_PER_HIT = 0.011           # ~20 hits -> ~0.26/team-game
EXPECTED_SOG = 29.5
PP_CONVERSION_MULT = 2.3
SH_CONVERSION_MULT = 0.70
# PP/EN composition uplift is inside the caller's total expectation;
# divide it back out of the base conversion so totals stay anchored.
_COMPOSITION_DIVISOR = 1.15

_FWD = ("LEFT_WING", "RIGHT_WING", "CENTER")
_DEF = ("LEFT_DEFENSE", "RIGHT_DEFENSE", "DEFENSE")
_LOCATIONS = (("crease", 6), ("low_slot", 15), ("high_slot", 25),
              ("left_circle", 30), ("right_circle", 30),
              ("left_wing", 35), ("right_wing", 35), ("point", 50))
_LOCATION_W = (4, 14, 18, 13, 13, 9, 9, 20)
_GRADE_MULT = {"A": 1.9, "B": 1.0, "C": 0.45}
# Commentary quality on the spatial xG scale (grade bands), so the
# shared save/shot subtype thresholds read bulk events truthfully.
_GRADE_QUALITY = {"A": 0.16, "B": 0.07, "C": 0.03}


def _pos(p):
    return getattr(getattr(p, "primary_position", None), "name", "") or ""


def _ovr(p):
    try:
        return float(p.overall_rating())
    except Exception:
        return float(getattr(p, "overall", 75) or 75)


def _attr(p, name, default=50.0):
    try:
        v = float(getattr(p, name, default) or default)
    except Exception:
        v = default
    # Attribute scales in this codebase are mixed 1-20 / 1-100 by era;
    # squash 1-20 onto 1-100 so weights never explode either way.
    return v * 5.0 if 0 < v <= 20 else v


def dress(team):
    """Best healthy 12F/6D + goalies (same eligibility as bulk before:
    injured/suspended/IR never dress)."""
    healthy = [p for p in (getattr(team, "roster", None) or [])
               if not getattr(p, "is_injured", False)
               and not (getattr(p, "suspension_games_remaining", 0) or 0)
               and str(getattr(p, "ir_status", "None") or "None")
               not in ("IR", "LTIR")]
    fwds = sorted((p for p in healthy if _pos(p) in _FWD),
                  key=_ovr, reverse=True)[:12]
    defs = sorted((p for p in healthy if _pos(p) in _DEF),
                  key=_ovr, reverse=True)[:6]
    goalies = sorted((p for p in healthy if _pos(p) == "GOALIE"),
                     key=_ovr, reverse=True)
    return fwds, defs, goalies


def _weights(players, kind):
    from scoring_balance import star_scoring_weight as _ssw
    out = []
    for p in players:
        w = _ssw(_ovr(p), shooting=_attr(p, "shooting"),
                 passing=_attr(p, "passing"),
                 offensive_awareness=_attr(p, "offensive_awareness"),
                 is_forward=_pos(p) in _FWD, kind=kind)
        try:
            from player_archetypes import get_tendency as _gt
            w *= (_gt(p, "shoot") ** 0.6 if kind == "goal"
                  else _gt(p, "pass") ** 0.8)
        except Exception:
            pass
        out.append(max(1e-6, float(w)))
    return out


def _pick(rng, players, weights):
    return rng.choices(players, weights=weights)[0] if players else None


def _chemistry(unit):
    """Shared chemistry read (mesh_system), 0..1, neutral 0.5."""
    try:
        from mesh_system import chemistry_input
        return float(chemistry_input(unit[0], unit[1:])) if unit else 0.5
    except Exception:
        return 0.5


class _Side:
    def __init__(self, team, expectation, goalie=None):
        self.team = team
        self.name = getattr(team, "team_name", "?")
        self.exp = max(0.4, min(5.5, float(expectation or 2.6)))
        self.fwds, self.defs, goalies = dress(team)
        self.skaters = self.fwds + self.defs
        self.goalie = goalie or (goalies[0] if goalies else None)
        self.lines = [self.fwds[i * 3:(i + 1) * 3] for i in range(4)]
        self.pairs = [self.defs[i * 2:(i + 1) * 2] for i in range(3)]
        self.gw = {p.id: w for p, w in
                   zip(self.skaters, _weights(self.skaters, "goal"))}
        self.aw = {p.id: w for p, w in
                   zip(self.skaters, _weights(self.skaters, "assist"))}
        blend = sorted(self.skaters,
                       key=lambda p: -(self.gw[p.id] + self.aw[p.id]))
        bf = [p for p in blend if _pos(p) in _FWD]
        bd = [p for p in blend if _pos(p) in _DEF]
        self.pp_units = [bf[:4] + bd[:1], bf[4:8] + bd[1:2]]
        _pp1_ids = {p.id for p in self.pp_units[0]}
        _pk_pool = [p for p in self.fwds if p.id not in _pp1_ids] \
            or self.fwds
        self.pk_unit = (sorted(_pk_pool, key=lambda p: -_attr(
            p, "defensive_awareness"))[:2]
            + sorted(self.defs, key=lambda p: -_attr(
                p, "defensive_awareness"))[:2])
        sk = [p for p in self.skaters]
        self.discipline = (sum(_attr(p, "discipline", 73) for p in sk)
                           / len(sk)) if sk else 73.0
        # Expectation -> volume (sub-linear) + conversion (residual).
        self.vol_scale = max(0.75, min(1.30, (self.exp / 2.6) ** 0.35))
        self.base_conversion = (self.exp / (EXPECTED_SOG * self.vol_scale)
                                / _COMPOSITION_DIVISOR)
        self.goals = 0
        self.stats = {p.id: {"player": p, "goals": 0, "assists": 0,
                             "shots": 0, "pp_goals": 0, "pp_assists": 0,
                             "sh_goals": 0, "en_goals": 0, "hits": 0,
                             "blocks": 0, "takeaways": 0, "giveaways": 0,
                             "pim": 0, "penalties": 0, "plus_minus": 0,
                             "toi_s": 0.0, "fo_wins": 0, "fo_losses": 0}
                      for p in self.skaters}
        self.team_stats = {
            "goals_for": 0, "goals_against": 0, "shots_on_goal": 0,
            "shot_attempts": 0, "missed_shots": 0, "blocked_shots": 0,
            "hits": 0, "power_play_opportunities": 0,
            "power_play_goals": 0, "penalty_kill_opportunities": 0,
            "penalty_kill_goals_against": 0, "faceoffs_won": 0,
            "faceoffs_lost": 0, "goals_by_period": {"1": 0, "2": 0, "3": 0},
            "goals_by_strength": {"pp": 0, "pk": 0, "ev": 0, "en": 0},
            "shootout_win": False, "saves": 0, "shots_against": 0,
            "entries": 0, "controlled_entries": 0,
            "canonical_entries_controlled": 0,
            "canonical_entries_dump": 0,
            "grade_a_shots": 0, "grade_b_shots": 0, "grade_c_shots": 0,
            "grade_a_goals": 0, "grade_b_goals": 0, "grade_c_goals": 0,
            "high_danger_chances": 0, "expected_goals_for": 0.0,
            "canonical_provenance": "emergent",
            "canonical_unavailable": []}
        self.goalie_line = {"player": self.goalie, "saves": 0,
                            "shots_against": 0, "goals_against": 0}

    def unit(self, rng, strength):
        """On-ice unit for an episode at the given strength state.

        Also sets self.last_line: the forward line (1-4) on the ice at
        even strength, 0 for special-teams units -- the matchup
        attribution key (Item 6)."""
        self.last_line = 0
        if strength == "pp":
            u = self.pp_units[0] if rng.random() < 0.65 else self.pp_units[1]
            return list(u) or list(self.skaters[:5])
        if strength == "sh":
            return list(self.pk_unit) or list(self.skaters[:4])
        numbered = [(i + 1, l) for i, l in enumerate(self.lines) if l] \
            or [(1, self.fwds)]
        line_no, line = _pick(
            rng, numbered,
            [0.30, 0.27, 0.23, 0.20][:len(numbered)])
        self.last_line = line_no
        pair = _pick(rng, [p for p in self.pairs if p] or [self.defs],
                     [0.38, 0.34, 0.28][:len(
                         [p for p in self.pairs if p] or [1])])
        return list(line or []) + list(pair or [])


def simulate_bulk_game(home_team, away_team, home_expectation,
                       away_expectation, rng=None, home_goalie=None,
                       away_goalie=None, ot_home_edge=0.0,
                       pace_mult=1.0):
    """Generate one bulk game as events; return derived aggregates.

    Returns dict: score, went_to_ot, shootout, events (chronological),
    sides {name: _Side}, injuries [(side, player, hitter)].
    """
    rng = rng or random
    sides = [_Side(home_team, home_expectation, home_goalie),
             _Side(away_team, away_expectation, away_goalie)]
    events, injuries = [], []
    matchup_table = {}  # (home_line, away_line) -> HD/MD/goals, home view

    def _matchup_row(a_idx, a_line, d_line):
        if not a_line or not d_line:
            return None
        hf, af = (a_line, d_line) if a_idx == 0 else (d_line, a_line)
        return matchup_table.setdefault(
            (hf, af), {"hd": 0, "hd_a": 0, "md": 0, "md_a": 0,
                       "gf": 0, "ga": 0})
    _env = max(0.55, min(1.7, rng.gauss(1.0, 0.16)))
    for _s in sides:
        _s.base_conversion *= _env
    penalties = []          # {side_idx, expiry, major, culprit}
    pp_sequence_for = None  # side idx currently on a counted PP sequence
    clock, went_to_ot, shootout = 0.0, False, False

    def strength(idx):
        mine = sum(1 for p in penalties if p["side"] == idx)
        theirs = sum(1 for p in penalties if p["side"] != idx)
        if mine < theirs:
            return "pp"
        if mine > theirs:
            return "sh"
        return "ev"

    def faceoff(t):
        # Draw between the two centres on ice (best FO forward each).
        takers = []
        for s in sides:
            cs = [p for p in s.fwds if _pos(p) == "CENTER"] or s.fwds
            # Rotate by deployment: the centre on the ice takes the
            # draw, not the same man 58 times a night.
            takers.append(_pick(rng, cs[:4],
                                [0.34, 0.28, 0.22, 0.16][:len(cs[:4])])
                          if cs else None)
        if not all(takers):
            return
        wh = 0.5 + (_attr(takers[0], "faceoffs", 50)
                    - _attr(takers[1], "faceoffs", 50)) * 0.004
        win = 0 if rng.random() < max(0.32, min(0.68, wh)) else 1
        for i, s in enumerate(sides):
            key = "fo_wins" if i == win else "fo_losses"
            s.stats[takers[i].id][key] += 1
            s.team_stats["faceoffs_won" if i == win
                         else "faceoffs_lost"] += 1
        events.append({"t": t, "type": "faceoff",
                       "team": sides[win].name,
                       "player": takers[win],
                       "winner_player": takers[win]})

    def episode(t, dur, ot=False):
        nonlocal pp_sequence_for
        # Possession share tilts only mildly with expectation: the
        # expectation already rides conversion (base_conversion), so
        # a full exp-ratio share double-counted team quality --
        # exp 3.4/2.2 realized 4.52/1.93 (ratio 2.34 vs 1.55) and
        # 87% home wins, the bulk parity-spread amplifier behind
        # 136-47 standings. 0.18 keeps a real shot-share edge
        # (~54/46 for that gap, NHL CF% range) while realized goal
        # ratio tracks the expectation ratio. Score state: trailing
        # pushes, leading sits (shared table on attempt volume
        # below carries the main effect).
        _esum = sides[0].exp + sides[1].exp
        share = 0.5 + 0.18 * (sides[0].exp - sides[1].exp) / _esum
        diff = sides[0].goals - sides[1].goals
        share += -0.012 * diff if not ot else 0.0
        atk_idx = 0 if rng.random() < max(0.38, min(0.62, share)) else 1
        atk, dfn = sides[atk_idx], sides[1 - atk_idx]
        a_str = strength(atk_idx)
        d_str = strength(1 - atk_idx)
        pulled = (not ot and t > 3500 and 0 < dfn.goals - atk.goals <= 2
                  and a_str == "ev")
        en_target = (not ot and t > 3500
                     and 0 < atk.goals - dfn.goals <= 2 and d_str == "ev")
        a_unit = atk.unit(rng, "pp" if pulled else a_str)
        a_line = atk.last_line
        d_unit = dfn.unit(rng, d_str)
        d_line = dfn.last_line
        for p in a_unit:
            atk.stats[p.id]["toi_s"] += dur
        for p in d_unit:
            dfn.stats[p.id]["toi_s"] += dur
        if not a_unit:
            return None
        chem = _chemistry(a_unit)
        _controlled = rng.random() < 0.45 + 0.2 * chem
        atk.team_stats["entries"] += 1
        atk.team_stats["controlled_entries"] += 1 if _controlled else 0
        atk.team_stats["canonical_entries_controlled"] += \
            1 if _controlled else 0
        atk.team_stats["canonical_entries_dump"] += \
            0 if _controlled else 1
        events.append({"t": t, "type": "zone_entry", "team": atk.name,
                       "controlled": _controlled,
                       "kind": "controlled" if _controlled else "dump"})
        # Hit / turnover / penalty hazards ride the episode.
        if d_unit and rng.random() < HIT_P_PER_EPISODE:
            hitter = _pick(rng, d_unit, [1.0 + _attr(p, "checking", 50)
                                         / 60.0 for p in d_unit])
            victim = rng.choice(a_unit)
            dfn.stats[hitter.id]["hits"] += 1
            dfn.team_stats["hits"] += 1
            events.append({"t": t, "type": "hit", "team": dfn.name,
                           "player": hitter, "victim": victim,
                           "hitting_player": hitter,
                           "target_player": victim})
            if rng.random() < INJURY_P_PER_HIT * (
                    0.6 + _attr(victim, "injury_proneness", 50) / 80.0):
                injuries.append((atk, victim, hitter))
                events.append({"t": t, "type": "injury",
                               "team": atk.name, "player": victim})
        if rng.random() < 0.10:
            p = rng.choice(a_unit)
            atk.stats[p.id]["giveaways"] += 1
            if d_unit:
                dfn.stats[rng.choice(d_unit).id]["takeaways"] += 1
        # Penalty: defending team, discipline-scaled.  Creates manpower
        # state; the PP opportunity is counted when the advantage
        # sequence starts (canonical definition), not per penalty.
        pen_p = PENALTY_P_PER_EPISODE * max(
            0.45, min(1.9, 1.0 + (73.3 - dfn.discipline) * 0.016))
        if a_str == "ev" and d_unit and rng.random() < pen_p:
            culprit = _pick(rng, d_unit, [1.0 + max(
                0.0, 100 - _attr(p, "discipline", 73)) * 0.08
                for p in d_unit])
            roll = rng.random()
            minutes = 2 if roll < 0.85 else (4 if roll < 0.95 else 5)
            penalties.append({"side": 1 - atk_idx,
                              "expiry": t + minutes * 60.0,
                              "major": minutes == 5, "culprit": culprit})
            dfn.stats[culprit.id]["pim"] += minutes
            dfn.stats[culprit.id]["penalties"] += 1
            events.append({"t": t, "type": "penalty", "team": dfn.name,
                           "player": culprit, "minutes": minutes})
            if pp_sequence_for != atk_idx:
                pp_sequence_for = atk_idx
                atk.team_stats["power_play_opportunities"] += 1
                dfn.team_stats["penalty_kill_opportunities"] += 1
            faceoff(t)
            return None
        # Shot attempt? Score-state volume (shared scoring_balance
        # table, same decision GameSim/AdvGS apply): leading shells,
        # trailing pushes, tied-late protects the point. Bulk lacked
        # it -- margins ran wide and the tie rate had no manufacture
        # to offset higher scoring (NHL OT ~21% at 3.02 GPG needs
        # the tied-late cut; pure Poisson ties only ~16.6%).
        p_att = {"ev": ATTEMPT_P_EV, "pp": ATTEMPT_P_PP,
                 "sh": ATTEMPT_P_SH}[a_str] * atk.vol_scale
        if not ot:
            try:
                from scoring_balance import score_state_volume_mult
                _per = min(3, int(t // 1200) + 1)
                # Exponent 0.38: full table on bulk's attempt gate
                # over-manufactured ties (OT 28.5% vs NHL 20.7% in
                # 4-season proof); GameSim's OZ gate absorbs more.
                p_att *= score_state_volume_mult(
                    _per, 1200.0 - (t % 1200.0),
                    atk.goals - dfn.goals) ** 0.38
            except Exception:
                pass
        if pulled:
            p_att = min(0.97, p_att * 1.18)
        if ot:
            p_att = min(0.97, p_att * 1.15)
        if rng.random() >= min(0.97, p_att):
            if rng.random() < 0.35:  # icing/offside/freeze stoppage
                faceoff(t)
            return None
        # Touch chain inside the unit: chemistry + passing lengthen it.
        # Assists = last two distinct non-shooter touches (touch ledger).
        shooter = _pick(rng, a_unit,
                        [atk.gw[p.id] ** (0.52 if a_str == "pp" else 0.80)
                         for p in a_unit])
        touches, cur = [], shooter
        chain_p = 0.90 + 0.08 * chem  # A/G 1.49 -> NHL ~1.68
        while len(touches) < 4 and rng.random() < chain_p:
            pool = [p for p in a_unit if p is not cur]
            if not pool:
                break
            cur = _pick(rng, pool, [atk.aw[p.id] ** 0.65 for p in pool])
            touches.append(cur)
            chain_p *= 0.92
        location, distance = rng.choices(_LOCATIONS, weights=_LOCATION_W)[0]
        grade = ("A" if location in ("crease", "low_slot")
                 and rng.random() < 0.55 else
                 "C" if location in ("point", "left_wing", "right_wing")
                 and rng.random() < 0.6 else "B")
        atk.team_stats["shot_attempts"] += 1
        atk.team_stats[f"grade_{grade.lower()}_shots"] += 1
        if grade == "A":
            atk.team_stats["high_danger_chances"] += 1
        # Shared shot-fate decision (block/miss) -- same mesh call
        # GameSim/AdvGS make; levels fitted to bulk attempt volume.
        fate, blocker = "on_net", None
        try:
            from mesh_system import shot_fate as _sf
            res = _sf(shooter, defenders=d_unit, grade=grade,
                      location=location, distance=distance,
                      block_level=2.2, miss_level=0.82,
                      _rng=rng if hasattr(rng, "random") else None)
            fate = getattr(res, "fate", None) or str(res)
            blocker = getattr(res, "blocker", None)
        except Exception:
            fate = "on_net"
        if fate == "blocked":
            atk.team_stats["blocked_shots"] += 1
            if blocker is not None and blocker.id in dfn.stats:
                dfn.stats[blocker.id]["blocks"] += 1
            events.append({"t": t, "type": "blocked_shot",
                           "team": atk.name, "player": shooter,
                           "shooter": shooter, "blocker": blocker,
                           "attacking_team": atk.name,
                           "defending_team": dfn.name,
                           "location": location, "grade": grade,
                           "quality": _GRADE_QUALITY[grade]})
            if rng.random() < 0.20:
                faceoff(t)
            return None
        if fate == "missed":
            atk.team_stats["missed_shots"] += 1
            events.append({"t": t, "type": "missed_shot",
                           "team": atk.name, "player": shooter,
                           "shooter": shooter,
                           "attacking_team": atk.name,
                           "location": location, "grade": grade,
                           "quality": _GRADE_QUALITY[grade]})
            if rng.random() < 0.35:
                faceoff(t)
            return None
        # On net: conversion.  Morale = GameSim's +/-3% finishing edge.
        atk.stats[shooter.id]["shots"] += 1
        atk.team_stats["shots_on_goal"] += 1
        # Shot quality + matchup attribution (Item 6): grade mix and
        # canonical grade xG from the recorded on-net shot; dangerous
        # chances tagged to the line pair on the ice.
        try:
            from mesh_system import grade_xg_value as _gxv_bulk
            atk.team_stats["expected_goals_for"] += _gxv_bulk(grade)
        except Exception:
            pass
        _mrow = _matchup_row(atk_idx, a_line, d_line)
        if _mrow is not None and grade in ("A", "B"):
            _col = "hd" if grade == "A" else "md"
            _mrow[_col if atk_idx == 0 else _col + "_a"] += 1
        morale = float(getattr(shooter, "morale", 70) or 70)
        if morale <= 20:
            morale *= 5.0
        p_goal = atk.base_conversion * _GRADE_MULT[grade]
        p_goal *= 1.0 + max(-0.03, min(0.03, (morale - 70.0) / 1000.0))
        p_goal *= 0.92 + 0.16 * chem
        if a_str == "pp" or pulled:
            p_goal *= PP_CONVERSION_MULT if a_str == "pp" else 1.25
        elif a_str == "sh":
            p_goal *= SH_CONVERSION_MULT
        if en_target:
            p_goal = min(0.65, p_goal * 6.0)
        if ot:
            p_goal *= 1.25
        if rng.random() >= min(0.80, p_goal):
            if not en_target:
                dfn.goalie_line["saves"] += 1
                dfn.goalie_line["shots_against"] += 1
            events.append({"t": t, "type": "save", "team": dfn.name,
                           "player": shooter, "shooter": shooter,
                           "goalie": dfn.goalie,
                           "attacking_team": atk.name,
                           "defending_team": dfn.name,
                           "location": location, "grade": grade,
                           "quality": _GRADE_QUALITY[grade]})
            if rng.random() < 0.35:
                faceoff(t)
            return None
        # GOAL -- everything below is derived from this event.
        atk.goals += 1
        atk.stats[shooter.id]["goals"] += 1
        atk.team_stats[f"grade_{grade.lower()}_goals"] += 1
        _mrow_g = _matchup_row(atk_idx, a_line, d_line)
        if _mrow_g is not None:
            _mrow_g["gf" if atk_idx == 0 else "ga"] += 1
        kind = ("en" if en_target else "pp" if a_str == "pp"
                else "pk" if a_str == "sh" else "ev")
        atk.team_stats["goals_by_strength"][kind] += 1
        period = "4" if ot else str(min(3, int(t // 1200) + 1))
        atk.team_stats["goals_by_period"][period] = (
            atk.team_stats["goals_by_period"].get(period, 0) + 1)
        assisters = []
        for p in touches:
            if p is not shooter and p not in assisters:
                assisters.append(p)
            if len(assisters) == 2:
                break
        for p in assisters:
            atk.stats[p.id]["assists"] += 1
            if kind == "pp":
                atk.stats[p.id]["pp_assists"] += 1
        if kind == "pp":
            atk.stats[shooter.id]["pp_goals"] += 1
            atk.team_stats["power_play_goals"] += 1
            dfn.team_stats["penalty_kill_goals_against"] += 1
            # A PP goal ends the earliest minor (major runs on).
            minors = [p for p in penalties
                      if p["side"] != atk_idx and not p["major"]]
            if minors:
                penalties.remove(min(minors, key=lambda p: p["expiry"]))
        elif kind == "pk":
            atk.stats[shooter.id]["sh_goals"] += 1
        elif kind == "en":
            atk.stats[shooter.id]["en_goals"] += 1
        if kind in ("ev", "pk", "en"):
            for p in a_unit:
                atk.stats[p.id]["plus_minus"] += 1
            for p in d_unit:
                dfn.stats[p.id]["plus_minus"] -= 1
        if not en_target:
            dfn.goalie_line["shots_against"] += 1
            dfn.goalie_line["goals_against"] += 1
        events.append({"t": t, "type": "goal", "team": atk.name,
                       "player": shooter, "shooter": shooter,
                       "scoring_team": atk.name,
                       "assists": list(assisters),
                       "strength": kind, "period": period,
                       "empty_net": kind == "en",
                       "location": location, "grade": grade,
                       "quality": _GRADE_QUALITY[grade]})
        faceoff(t)
        return atk_idx

    faceoff(0.0)
    while clock < 3600:
        dur = max(8.0, rng.gauss(EPISODE_MEAN_S / max(0.7, pace_mult), 7))
        dur = min(dur, 3600 - clock)
        penalties[:] = [p for p in penalties if p["expiry"] > clock]
        if strength(0) == "ev" and strength(1) == "ev":
            pp_sequence_for = None
        if clock % 1200 < dur and clock > 0:
            faceoff(clock)
        episode(clock, dur)
        clock += dur
    if sides[0].goals == sides[1].goals:
        went_to_ot = True
        penalties.clear()
        pp_sequence_for = None
        t = 3600.0
        scorer = None
        while t < 3900 and scorer is None:
            dur = max(8.0, rng.gauss(20, 5))
            scorer = episode(t, dur, ot=True)
            t += dur
        if scorer is None:
            shootout = True
            # Shootouts are near coin-flips: damped quality tilt.
            share = 0.5 + 0.35 * (sides[0].exp - sides[1].exp) / (
                sides[0].exp + sides[1].exp)
            share += ot_home_edge
            win = 0 if rng.random() < max(0.35, min(0.65, share)) else 1
            sides[win].goals += 1
            sides[win].team_stats["shootout_win"] = True
            sides[win].team_stats["goals_by_period"]["5"] = 1
            events.append({"t": 3900, "type": "shootout_goal",
                           "team": sides[win].name})
    for i, s in enumerate(sides):
        s.team_stats["goals_for"] = s.goals
        s.team_stats["goals_against"] = sides[1 - i].goals
        s.team_stats["saves"] = s.goalie_line["saves"]
        s.team_stats["shots_against"] = s.goalie_line["shots_against"]
    # Item 8 event-grain commentary: enrich every bulk event from
    # the same category table spatial/GameSim use (hash-deterministic,
    # no RNG -- the generated game is already decided), stamp the
    # running score/clock the lines read, and return the priority
    # feed summary for reports.
    _commentary = {"total_lines": 0, "by_category": {}, "by_type": {},
                   "highlights": []}
    try:
        import commentary_micro_events as _cme_bulk
        _run = {sides[0].name: 0, sides[1].name: 0}
        for _ev in events:
            _t = float(_ev.get("t") or 0.0)
            if _ev.get("type") in ("goal", "shootout_goal"):
                _run[_ev.get("team")] = _run.get(_ev.get("team"), 0) + 1
            _ev.setdefault("home_team", sides[0].name)
            _ev.setdefault("away_team", sides[1].name)
            _ev["home_score"] = _run[sides[0].name]
            _ev["away_score"] = _run[sides[1].name]
            if _ev.get("period") is None:
                _ev["period"] = min(5, int(_t // 1200) + 1)
            else:
                _ev["period"] = int(_ev["period"])
            _ev["clock"] = max(0.0, 1200.0 - (_t % 1200.0)) \
                if _t < 3600 else 0.0
            _cme_bulk.enrich_event(_ev)
        _commentary = _cme_bulk.feed_summary(events)
    except Exception:
        pass
    _matchups = [{"home_line": hf, "away_line": af,
                  "hd_for": r["hd"], "hd_against": r["hd_a"],
                  "md_for": r["md"], "md_against": r["md_a"],
                  "goals_for": r["gf"], "goals_against": r["ga"]}
                 for (hf, af), r in sorted(matchup_table.items())]
    return {"matchups": _matchups,
            "score": (sides[0].goals, sides[1].goals),
            "went_to_ot": went_to_ot, "shootout": shootout,
            "events": events, "commentary": _commentary,
            "sides": {s.name: s for s in sides},
            "injuries": injuries}


# ---------------------------------------------------------------------------
# Replay/boxscore adapters: bulk finals used to record event_log=[]
# and no game_stats, so Replay/Box Score were empty for every
# bulk/lightweight final (most of the schedule). Convert the real
# generated events/rows into the canonical stored shapes the replay
# screen and boxscore dialog read -- same events, no invention.
# ---------------------------------------------------------------------------

_TYPE_MAP = {
    "goal": "GOAL", "shootout_goal": "SHOOTOUT_GOAL", "save": "SAVE",
    "penalty": "PENALTY", "hit": "HIT", "faceoff": "FACEOFF",
    "blocked_shot": "SHOT", "missed_shot": "SHOT",
    "zone_entry": "ZONE_ENTRY", "injury": "INJURY",
}
_GRADE_QUALITY_NAME = {"A": "high", "B": "medium", "C": "low"}


def _pid(p):
    return getattr(p, "id", None) if p is not None else None


# Types the replay renderer turns into text from ids alone; for
# these the commentary ``desc`` is dead weight in every stored log
# (the single biggest field). Unknown/other types keep their desc.
_DESC_FREE_TYPES = frozenset({
    "GOAL", "SHOOTOUT_GOAL", "SAVE", "PENALTY", "HIT", "FACEOFF",
    "SHOT", "GOAL_ADVANCED", "SAVE_ADVANCED", "PENALTY_SHOT",
    "FIGHT", "PERIOD_START", "PERIOD_END"})


def compact_event_log(events):
    """Stored event_log -> lean equivalent (save-size compaction).

    256 retained finals x ~350 events: the old shape repeated the
    team name, the same player id under shooter/player/scorer,
    period twice, running scores on every event and a commentary
    sentence the renderer never reads for known types. This keeps
    exactly what the consumers read (replay text/anim, boxscore
    scoring summary, season-wrapped comeback scan):

    - desc dropped for _DESC_FREE_TYPES (kept otherwise),
    - home/away_score kept only where they change (goal events;
      the comeback scan's max deficit is unchanged),
    - duplicate id aliases collapsed (shooter==player==scorer),
    - details.period dropped when it duplicates the top level,
    - timestamp rounded to 0.1s (renderer shows mm:ss).

    Idempotent; non-dict entries pass through. Never raises.
    """
    out = []
    for e in events or []:
        if not isinstance(e, dict):
            out.append(e)
            continue
        try:
            t = str(e.get("type") or "")
            ne = {"type": t}
            ts = e.get("timestamp")
            if ts is not None:
                ne["timestamp"] = round(float(ts), 1)
            if e.get("period") is not None:
                ne["period"] = e["period"]
            d = e.get("details")
            if isinstance(d, dict) and d:
                nd = dict(d)
                if nd.get("period") == ne.get("period"):
                    nd.pop("period", None)
                # Alias collapse: one id, one key. Consumers read
                # scorer_id (GOAL), shooter_id (SHOT/SAVE) and
                # player_id (PENALTY) -- keep the type's own key.
                ids = {nd.get(k) for k in
                       ("shooter_id", "player_id", "scorer_id")}
                ids.discard(None)
                if len(ids) == 1:
                    keep = ("scorer_id" if "GOAL" in t else
                            "player_id" if "PENALTY" in t else
                            "shooter_id")
                    if keep in nd:
                        for k in ("shooter_id", "player_id",
                                  "scorer_id"):
                            if k != keep:
                                nd.pop(k, None)
                nd.pop("team", None)  # no consumer reads it
                if nd:
                    ne["details"] = nd
            if "GOAL" in t:
                if e.get("home_score") is not None:
                    ne["home_score"] = e["home_score"]
                if e.get("away_score") is not None:
                    ne["away_score"] = e["away_score"]
            desc = e.get("desc")
            if desc and t not in _DESC_FREE_TYPES:
                ne["desc"] = desc
            out.append(ne)
        except Exception:
            out.append(e)
    return out


def replay_event_log(events):
    """Bulk events -> canonical event_log dicts (type/timestamp/
    details), player objects reduced to ids, already compacted
    (see compact_event_log) so live results and saves carry the
    lean shape from birth."""
    out = []
    for e in events or []:
        if not isinstance(e, dict):
            continue
        t = float(e.get("t") or 0.0)
        period = e.get("period")
        try:
            period = int(period)
        except (TypeError, ValueError):
            period = min(5, int(t // 1200) + 1)
        ts = t - (period - 1) * 1200.0 if period <= 4 else 0.0
        ts = max(0.0, min(1200.0, ts))
        etype = _TYPE_MAP.get(str(e.get("type") or ""),
                              str(e.get("type") or "").upper())
        details = {}
        shooter = e.get("shooter") or e.get("player")
        if shooter is not None:
            # Only the key this type's consumers read.
            key = ("scorer_id" if etype == "GOAL" else
                   "player_id" if etype in ("PENALTY", "INJURY")
                   else "shooter_id")
            if etype != "FACEOFF":  # renderer: bare "Faceoff."
                details[key] = _pid(shooter)
        assists = e.get("assists") or []
        if assists:
            details["assist_ids"] = [_pid(a) for a in assists]
        if e.get("goalie") is not None:
            details["goaltender_id"] = _pid(e.get("goalie"))
        if e.get("minutes"):
            details["minutes"] = int(e["minutes"])
        if e.get("strength"):
            details["strength"] = str(e["strength"]).upper()
        grade = e.get("grade")
        if grade in _GRADE_QUALITY_NAME:
            details["shot_quality"] = _GRADE_QUALITY_NAME[grade]
        if e.get("hitting_player") is not None:
            details["hitting_player_id"] = _pid(e["hitting_player"])
        if e.get("target_player") is not None:
            details["target_player_id"] = _pid(e["target_player"])
        entry = {"type": etype, "timestamp": round(ts, 1),
                 "period": period, "details": details}
        if etype in ("GOAL", "SHOOTOUT_GOAL"):
            entry["home_score"] = e.get("home_score")
            entry["away_score"] = e.get("away_score")
        if etype not in _DESC_FREE_TYPES and e.get("commentary"):
            entry["desc"] = e["commentary"]
        out.append(entry)
    return out


def replay_game_stats(result):
    """Bulk result sides -> boxscore game_stats {pid: row}."""
    out = {}
    for side in (result.get("sides") or {}).values():
        for row in (getattr(side, "stats", None) or {}).values():
            p = row.get("player")
            if p is None:
                continue
            out[str(_pid(p))] = {
                "player": p,
                "g": int(row.get("goals", 0) or 0),
                "a": int(row.get("assists", 0) or 0),
                "shots_on_goal": int(row.get("shots", 0) or 0),
                "hits": int(row.get("hits", 0) or 0),
                "blocked_shots": int(row.get("blocks", 0) or 0),
                "faceoffs_won": int(row.get("fo_wins", 0) or 0),
                "faceoffs_lost": int(row.get("fo_losses", 0) or 0),
                "pim": int(row.get("pim", 0) or 0),
                "toi_s": float(row.get("toi_s", 0) or 0),
            }
        gl = getattr(side, "goalie_line", None) or {}
        gp = gl.get("player")
        if gp is not None:
            out[str(_pid(gp))] = {
                "player": gp,
                "saves": int(gl.get("saves", 0) or 0),
                "shots_against": int(gl.get("shots_against", 0) or 0),
                "goals_against": int(gl.get("goals_against", 0) or 0),
            }
    return out
