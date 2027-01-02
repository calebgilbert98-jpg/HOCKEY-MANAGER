# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""GM -> coach role requests (Caleb, 2026-12-28).

Before this, the GM could only ask the coach to generically "feature"
a player (reputation_system.advise_coach feature_player -> usage_featured
TOI multiplier). There was no way to ask for a SPECIFIC role: top-six,
top pair, PP1/PP2, PK, sheltered minutes, or a scratch.

This module is that layer, audit-first on the existing systems:
* Compliance reuses the advise_coach personality/trust factors
  (adaptability, man_management, controversy/brashness, gm_trust)
  plus coach competence and how reasonable the ask is for the
  player's talent. Refusal erodes gm_trust (tension); acceptance
  builds it and lifts the player.
* An accepted request is stored on the player
  (``coach_role_request`` dict) and applied by
  :func:`apply_role_requests` inside quick_sim.resolve_game_lineup
  (bulk/quick/GameSim dress) and spatial _build_units (watched
  dress) -- one decision, both fidelities. GM-held lineup pen
  (line_control == 'gm') skips it: the GM's lines are law.
* AI GMs use it too (:func:`ai_gm_role_requests`, called from the
  lineup resolution path on a slow cadence): a young high-potential
  player buried on line 4 gets a top-six/PP ask; a struggling vet
  gets sheltered. Same compliance roll -- AI coaches can refuse.
"""
import random
from typing import Any, Dict, List, Optional

ROLES = {
    "top6": "Top-six forward",
    "top_pair": "Top defence pair",
    "pp1": "PP1 unit",
    "pp2": "PP2 unit",
    "pk": "Penalty kill",
    "shelter": "Sheltered minutes (bottom six, no PK)",
    "scratch": "Healthy scratch",
}
# Talent the coach expects for the ask (overall). Asking well below
# this reads as the GM playing favourites and compliance drops.
_ROLE_TALENT_BAR = {"top6": 72, "top_pair": 72, "pp1": 74, "pp2": 68,
                    "pk": 66, "shelter": 0, "scratch": 0}


def _ovr(p: Any) -> float:
    try:
        return float(p.overall_rating())
    except Exception:
        return float(getattr(p, "overall", 60) or 60)


def _pos(p: Any) -> str:
    pp = getattr(p, "primary_position", None)
    return str(getattr(pp, "value", pp) or "")


def _is_d(p: Any) -> bool:
    return _pos(p) in ("LD", "RD", "D", "Left Defense", "Right Defense",
                       "Defense")


def _is_g(p: Any) -> bool:
    return str(_pos(p)).upper() in ("G", "GOALIE")


def compliance_probability(coach: Any, player: Any, role: str) -> float:
    """Same personality/trust core as advise_coach, plus competence
    and reasonableness of the specific ask."""
    adapt = float(getattr(coach, "adaptability", 50) or 50)
    mm = float(getattr(coach, "man_management", 50) or 50)
    controversy = float(getattr(coach, "controversy", 50) or 50)
    trust = float(getattr(coach, "gm_trust", 70) or 70)
    # Competent, secure coaches can afford to indulge the GM; a coach
    # fighting for his job protects his lineup.
    competence = float(getattr(coach, "overall_rating", 0) or 0)
    if not competence:
        competence = (adapt + mm) / 2.0
    p = (0.35 + adapt / 100 * 0.30 + (100 - controversy) / 100 * 0.20
         + mm / 100 * 0.15 + (trust - 70) / 100 * 0.50
         + (competence - 60) / 100 * 0.20)
    if controversy >= 60:
        p *= 0.6  # brash: takes it as interference (advise_coach parity)
    bar = _ROLE_TALENT_BAR.get(role, 70)
    gap = _ovr(player) - bar
    if gap < 0:
        p += gap / 100.0 * 1.5  # unreasonable ask: -15 OVR -> -0.225
    elif gap > 8:
        p += 0.10  # obviously belongs there anyway
    if role == "scratch" and _ovr(player) >= 78:
        p -= 0.25  # scratching a star is a fight
    return max(0.05, min(0.95, p))


def request_role(coach: Any, team: Any, player: Any, role: str,
                 rng: Optional[random.Random] = None,
                 journal_anchor: Any = None,
                 date_str: str = "") -> Dict[str, Any]:
    """GM asks the coach to use `player` in `role`. One standing
    request per player; a new ask replaces the old."""
    rng = rng or random
    if role not in ROLES or coach is None or player is None:
        return {"listened": False, "probability": 0.0,
                "text": "No such role request."}
    if team is not None and getattr(team, "line_control", "coach") == "gm":
        return {"listened": True, "probability": 1.0,
                "text": "You hold the lineup pen -- set it yourself.",
                "gm_trust": getattr(coach, "gm_trust", 70)}
    if not hasattr(coach, "gm_trust") or coach.gm_trust is None:
        coach.gm_trust = 70
    # Asking again until he says yes is not a conversation.
    from reputation_system import _too_soon, use_action
    if team is not None:
        soon = _too_soon(team, "gm_advice",
                         "He is still working on your last suggestion.")
        if soon is not None:
            return {**soon, "listened": False, "probability": None,
                    "gm_trust": coach.gm_trust, "role": role}
        use_action(team, "gm_advice")
    p = compliance_probability(coach, player, role)
    listened = rng.random() < p
    cname = getattr(coach, "full_name", "Coach")
    pname = getattr(player, "full_name", "The player")
    label = ROLES[role]
    if listened:
        coach.gm_trust = min(100, coach.gm_trust + 4)
        player.coach_role_request = {"role": role, "status": "accepted"}
        delta = -4 if role == "scratch" else 5
        player.happiness = max(0, min(100, (getattr(player, "happiness", 70)
                                            or 70) + delta))
        text = f"{cname} agreed: {pname} gets {label.lower()} usage."
    else:
        coach.gm_trust = max(0, coach.gm_trust - 8)
        player.coach_role_request = {"role": role, "status": "refused"}
        text = (f"{cname} refused the {label.lower()} request for "
                f"{pname}. Tension with the GM grows.")
    if team is not None:
        try:
            from reputation_system import record_team_event
            record_team_event(team, "gm_role_request", text,
                              morale_delta=2 if listened else -2,
                              tone="up" if listened else "down")
        except Exception:
            pass
    # Decision journal: agreed AND refused asks are both decisions.
    # AI asks hold no league ref -> pending on the team, drained by
    # the journal screen / save (decision_journal.drain_pending).
    try:
        import decision_journal as _dj
        _dj.record_coach_request(journal_anchor, team, coach, player,
                                 role, listened, p, date=date_str)
    except Exception:
        pass
    return {"listened": listened, "probability": round(p, 3),
            "text": text, "gm_trust": coach.gm_trust, "role": role}


def clear_role_request(player: Any) -> Dict[str, Any]:
    try:
        player.coach_role_request = None
        return {"ok": True,
                "text": f"Role request cleared for "
                        f"{getattr(player, 'full_name', 'player')}."}
    except Exception:
        return {"ok": False, "text": "Nothing changed."}


def active_requests(team: Any) -> List[Any]:
    return [p for p in (getattr(team, "roster", None) or [])
            if isinstance(getattr(p, "coach_role_request", None), dict)
            and p.coach_role_request.get("status") == "accepted"]


# ---------------------------------------------------------------------------
# Applying accepted requests to a resolved lineup
# ---------------------------------------------------------------------------

def _find(units: List[List[Any]], player: Any):
    for i, unit in enumerate(units or []):
        for j, q in enumerate(unit or []):
            if q is player:
                return i, j
    return None


def _swap_into(units, player, target_idx, roster_pool):
    """Put player in units[target_idx], swapping out its weakest
    member to player's old slot (or to the scratch pool)."""
    if not units or target_idx >= len(units) or not units[target_idx]:
        return False
    loc = _find(units, player)
    if loc and loc[0] == target_idx:
        return True
    unit = units[target_idx]
    # Weakest non-None member of the target unit makes room.
    cands = [(j, q) for j, q in enumerate(unit) if q is not None]
    if not cands:
        unit[0] = player
        if loc:
            units[loc[0]][loc[1]] = None
        return True
    j, displaced = min(cands, key=lambda t: _ovr(t[1]))
    unit[j] = player
    if loc:
        units[loc[0]][loc[1]] = displaced
    return True


def _st_units(lineup, key):
    unit = lineup.get(key) or {}
    return [list(unit.get("Forwards") or []),
            list(unit.get("Defense") or [])]


def _set_st(lineup, key, fwds, defs):
    lineup[key] = {"Forwards": fwds, "Defense": defs}


def apply_role_requests(team: Any, lineup: Dict[str, Any]) -> Dict[str, Any]:
    """Mutate a nested lineup dict so accepted requests hold.
    Idempotent; never raises; ineligible players are skipped (the
    dress guards own eligibility)."""
    try:
        reqs = active_requests(team)
        if not reqs or not isinstance(lineup, dict):
            return lineup
        fw = [list(l or []) for l in (lineup.get("Forwards") or [])]
        df = [list(l or []) for l in (lineup.get("Defense") or [])]
        roster = list(getattr(team, "roster", None) or [])
        dressed = {id(q) for u in fw + df for q in u if q is not None}
        for player in reqs:
            if (getattr(player, "on_waivers", False)
                    or getattr(player, "is_injured", False)
                    or str(getattr(player, "ir_status", "None") or "None")
                    in ("IR", "LTIR")):
                continue  # wire/injured/IR: cannot dress, request waits
            role = player.coach_role_request.get("role")
            is_d = _is_d(player)
            es = df if is_d else fw
            if role == "top6" and not is_d:
                _swap_into(fw, player, 1 if _find(fw, player) and
                           _find(fw, player)[0] > 1 else
                           (0 if not _find(fw, player) else
                            _find(fw, player)[0]), roster)
                # ensure top-two lines: if still below, force line 2
                loc = _find(fw, player)
                if loc and loc[0] > 1:
                    _swap_into(fw, player, 1, roster)
            elif role == "top_pair" and is_d:
                _swap_into(df, player, 0, roster)
            elif role in ("pp1", "pp2", "pk"):
                keys = (["PP1"] if role == "pp1" else
                        ["PP2"] if role == "pp2" else ["PK1", "PK2"])
                done = False
                for key in keys:
                    f_u, d_u = _st_units(lineup, key)
                    unit = d_u if is_d else f_u
                    if any(q is player for q in unit):
                        done = True
                        break
                displaced = None
                if not done:
                    key = keys[0]
                    f_u, d_u = _st_units(lineup, key)
                    unit = d_u if is_d else f_u
                    if unit:
                        j = min(range(len(unit)),
                                key=lambda t: _ovr(unit[t])
                                if unit[t] is not None else -1)
                        displaced = unit[j]
                        unit[j] = player
                        _set_st(lineup, key, f_u, d_u)
                if role in ("pp1", "pp2"):
                    # Lane C v102 (G13): a PP role request is a MOVE,
                    # not a stack -- a PP1 man granted pp2 (or vice
                    # versa) left both designations in place, putting
                    # him on ~100% of PP deployment. Vacate the sibling
                    # unit; the displaced target member takes the
                    # vacated slot when there is one (swap), else the
                    # slot is left for scrub/top-up like shelter.
                    sibling = "PP2" if role == "pp1" else "PP1"
                    f_u, d_u = _st_units(lineup, sibling)
                    if displaced is not None and any(
                            q is displaced for unit in (f_u, d_u)
                            for q in unit):
                        displaced = None  # already there; don't duplicate
                    changed = False
                    for unit in (f_u, d_u):
                        for j, q in enumerate(unit):
                            if q is player:
                                unit[j] = displaced
                                displaced = None
                                changed = True
                    if changed:
                        _set_st(lineup, sibling, f_u, d_u)
                # PP/PK duty implies dressing: ensure an ES slot too.
                if _find(es, player) is None:
                    _swap_into(es, player, len(es) - 1, roster)
            elif role == "shelter":
                loc = _find(es, player)
                if loc and loc[0] < len(es) - 2:
                    _swap_into(es, player, len(es) - 1, roster)
                for key in ("PK1", "PK2"):
                    f_u, d_u = _st_units(lineup, key)
                    for unit in (f_u, d_u):
                        for j, q in enumerate(unit):
                            if q is player:
                                unit[j] = None
                    _set_st(lineup, key, f_u, d_u)
            elif role == "scratch":
                loc = _find(es, player)
                if loc:
                    cover = next((q for q in sorted(
                        roster, key=lambda q: -_ovr(q))
                        if id(q) not in dressed and _is_d(q) == is_d
                        and not _is_g(q)
                        and not getattr(q, "is_injured", False)), None)
                    es[loc[0]][loc[1]] = cover
                    if cover is not None:
                        dressed.add(id(cover))
                for key in ("PP1", "PP2", "PK1", "PK2"):
                    f_u, d_u = _st_units(lineup, key)
                    for unit in (f_u, d_u):
                        for j, q in enumerate(unit):
                            if q is player:
                                unit[j] = None
                    _set_st(lineup, key, f_u, d_u)
            dressed = {id(q) for u in fw + df for q in u if q is not None}
        lineup["Forwards"] = fw
        lineup["Defense"] = df
    except Exception:
        pass
    return lineup


def ai_gm_role_requests(team: Any, coach: Any,
                        rng: Optional[random.Random] = None) -> int:
    """AI GM occasionally asks his coach for a role change: burying a
    high-potential kid triggers a top-six/PP2 ask, a fading vet gets
    sheltered. Slow cadence via a per-team day counter so this is a
    monthly front-office conversation, not nightly churn."""
    rng = rng or random
    # Never for a human club (the user or a multiplayer client): the
    # caller in quick_sim checks only is_user_team.
    try:
        from game_classes import is_human_managed
        if is_human_managed(team):
            return 0
    except Exception:
        pass
    try:
        day = int(getattr(team, "_role_request_day", 0) or 0) + 1
        team._role_request_day = day
        # GM difficulty: sharper GMs have the conversation more often.
        from gm_difficulty import for_obj as _gmd_for
        _cadence = max(7, int(round(25 / _gmd_for(team).claim_bar)))
        if day % _cadence != 1 or coach is None:
            return 0
        roster = [p for p in (getattr(team, "roster", None) or [])
                  if not getattr(p, "is_injured", False)]
        made = 0
        for p in roster:
            if getattr(p, "coach_role_request", None):
                continue
            age = int(getattr(p, "age", 26) or 26)
            pot = str(getattr(p, "potential_grade", "") or "").upper()
            if age <= 23 and pot in ("A", "A+", "B+") and not _is_d(p):
                request_role(coach, team, p,
                             "pp2" if rng.random() < 0.5 else "top6", rng)
                made += 1
                break
        return made
    except Exception:
        return 0
