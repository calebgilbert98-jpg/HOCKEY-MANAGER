# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Host rulings: league-wide roster/cap compliance surfaced for a human
ruling instead of silently auto-fixed or silently ignored.

Root case: Toronto sat at a 24-man roster and -$1.946M cap space. The
day gate only ever checked the host's own club, and AI compliance
leaves NMC-locked overages alone ("the gate only hits users"), so no
screen ever showed the violation and nobody could rule on it.

This module is the mechanism, not a decision:
- audit_league_compliance() lists every NHL club over the 23-man
  active limit or over its applicable ceiling (hard cap + LTIR, or
  the 10% summer ceiling in the Jul 1-Sep 30 window).
- record_ruling() stores the host's decision on league.host_rulings
  (plain dicts, save/STATE_SYNC safe): "exempt_until" (violation is
  tolerated until a date -- gates stand down), "require_fix" (flagged
  for the club, no auto-fix), or "clear" (ruling withdrawn).
- ruling_active() is what gates consult. No ruling = no exemption:
  the audit surfaces the problem, a human decides.
"""
from __future__ import annotations

DECISIONS = ("exempt_until", "require_fix", "clear")
KINDS = ("roster", "cap")


def _date_key(value):
    try:
        from datetime import date, datetime
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return date.fromisoformat(str(value)[:10])
    except Exception:
        return None


def rulings(league):
    rows = getattr(league, "host_rulings", None)
    return [r for r in rows if isinstance(r, dict)] \
        if isinstance(rows, list) else []


def ruling_active(league, team_name, kind, current_date=None):
    """Latest unexpired exempt_until ruling for (team, kind), or None."""
    today = _date_key(current_date)
    found = None
    for r in rulings(league):
        if r.get("team") != team_name or r.get("kind") != kind:
            continue
        if r.get("decision") in ("clear", "require_fix"):
            found = None
        elif r.get("decision") == "exempt_until":
            until = _date_key(r.get("until"))
            if today is None or until is None or today <= until:
                found = r
            else:
                found = None
    return found


def record_ruling(league, team_name, kind, decision, until=None,
                  note="", by="host", current_date=None):
    """Append a host ruling. Returns the stored dict. Raises ValueError
    on an unknown kind/decision -- a ruling must be explicit."""
    if kind not in KINDS:
        raise ValueError(f"unknown ruling kind {kind!r}")
    if decision not in DECISIONS:
        raise ValueError(f"unknown ruling decision {decision!r}")
    row = {
        "team": str(team_name), "kind": kind, "decision": decision,
        "until": (_date_key(until).isoformat()
                  if _date_key(until) else None),
        "note": str(note or ""), "by": str(by or "host"),
        "date": (_date_key(current_date).isoformat()
                 if _date_key(current_date) else None),
    }
    rows = getattr(league, "host_rulings", None)
    if not isinstance(rows, list):
        rows = league.host_rulings = []
    rows.append(row)
    return row


def audit_league_compliance(league, current_date=None):
    """[{team, kind, detail, roster_count, cap_space, ceiling,
    summer, ruling}] for every NHL club in violation. Never raises;
    compliant clubs are omitted. cap_space is vs the applicable
    ceiling (negative = over)."""
    out = []
    try:
        import roster_limits as _rl
        import salary_cap_system as _scs
    except Exception:
        return out
    for team in getattr(league, "teams", None) or []:
        try:
            if str(getattr(team, "league_name", "") or "") \
                    not in ("National Hockey League", "NHL", ""):
                continue
            name = getattr(team, "team_name", "?")
            n = _rl.active_roster_count(team)
            ceiling = _scs.effective_ceiling(
                team, current_date=current_date)
            charge = int(_scs.gate_charge(team) or 0)
            space = ceiling - charge
            summer = _scs.is_summer_cap_window(current_date)
            if n > _rl.ACTIVE_ROSTER_MAX:
                out.append({
                    "team": name, "kind": "roster",
                    "detail": f"{n}-man active roster "
                              f"(limit {_rl.ACTIVE_ROSTER_MAX})",
                    "roster_count": n, "cap_space": space,
                    "ceiling": ceiling, "summer": summer,
                    "ruling": ruling_active(
                        league, name, "roster", current_date),
                })
            if space < 0:
                out.append({
                    "team": name, "kind": "cap",
                    "detail": f"${-space / 1e6:.3f}M over the "
                              f"${ceiling / 1e6:.1f}M "
                              f"{'summer (cap+10%)' if summer else ''} "
                              f"ceiling".replace("  ", " "),
                    "roster_count": n, "cap_space": space,
                    "ceiling": ceiling, "summer": summer,
                    "ruling": ruling_active(
                        league, name, "cap", current_date),
                })
        except Exception:
            continue
    return out
