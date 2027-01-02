# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Staff hiring market (Item 9): one gate for every staff hire.

The pieces existed but were disconnected or unbound:
  * staff_poaching.offseason_staff_poach had NO caller -- the carousel
    never actually poached.
  * reputation_system.staffer_from_retired_player had NO caller --
    veterans never retired into staff.
  * GameManager.sign_free_agent_staff hired anyone passed to it --
    including a rival's contracted staffer (pool membership was never
    checked), at any salary (even negative), into a duplicate unique
    role, with payroll summed without severance dead money.
  * AI assistant hires stamped no contract and checked no budget.
  * Renewals re-signed at the old salary with no budget check.

This module is the single market authority:

  candidates(league, team, ...)  -- the unified market: free-agent pool
      + overseas + approachable rival staff (expiring / AHL in the
      offseason, per game_classes.can_approach_staff), each with ask,
      source, and approach verdict. The free-agents Staff tab and the
      AI pass read the same list.
  hire_staff(...)                -- the one hire gate: terms sanity,
      approach rules, unique-role, staff-budget bind (payroll incl.
      severance), acceptance vs ask, removal from the source club/pool
      (with in-house successor promotion when a head coach is poached),
      contract stamp. User UI, AI hiring and poaching all land here.
  ai_staff_market_pass(league)   -- offseason: AI clubs fill vacant
      chairs (HC / assistants / goalie coach / head scout) from the
      market, best affordable fit; then the poaching pass runs.
  fill_support_chairs(league)    -- offseason, after that: every other
      empty chair at an AI club (GM, scouts, specialists, medical, farm
      bench), from the pool when he fits the budget, else a newcomer.
  replenish_pool(league)         -- candidate generation keeps every
      hireable role stocked as retirements/hires drain the pool.
  veteran_to_staff(player, ...)  -- a retiring veteran becomes a
      market candidate (role from position, attrs from his career,
      icon/favourite-team stamps via staffer_from_retired_player).

Budget rule everywhere: payroll (incl. severance dead money) + salary
<= staff_budget. No path hires through it.
"""
from __future__ import annotations

import random
from typing import Any, Dict, List, Optional, Tuple

# Chairs the AI pass keeps filled, with target counts (NHL assignment).
AI_CHAIRS = (("Head Coach", 1), ("Assistant Coach", 2),
             ("Goalie Coach", 1), ("Head Scout", 1))
# Pool depth floor per role after replenishment.
POOL_FLOOR = {"Head Coach": 10, "General Manager": 8,
              "Assistant Coach": 10, "Associate Coach": 6,
              "Goalie Coach": 6, "Head Scout": 8,
              "Amateur Scout": 8, "Professional Scout": 8,
              "European Scout": 5, "Advance Scout": 4,
              "Analytics Director": 5, "Skills Coach": 5,
              "Power Play Coach": 5, "Penalty Kill Coach": 5,
              "Video Coach": 4, "Assistant General Manager": 6,
              "Skating Coach": 6, "Conditioning Coach": 6,
              "Strength & Conditioning Coach": 6}
# The rest of an organization, on top of database_generator's NHL template:
# an NHL club's farm staff, and the small staff clubs elsewhere are dealt.
FARM_CHAIRS = (("Associate Coach", 1, 200_000),
               ("Assistant Coach", 2, 120_000),
               ("Goalie Coach", 1, 110_000),
               ("Assistant General Manager", 1, 150_000))
SMALL_CLUB_CHAIRS = (("General Manager", 1, 120_000),
                     ("Head Coach", 1, 150_000),
                     ("Assistant Coach", 1, 80_000))
# How many pool candidates a club really looks at for a support chair.
# A handful, or every club ends up with the same few stars.
SUPPORT_SHORTLIST = 3
MAX_VETERAN_CONVERSIONS_PER_YEAR = 12


def _role(s: Any) -> str:
    return str(getattr(getattr(s, "role", None), "value",
                       getattr(s, "role", "")) or "")


def _name(s: Any) -> str:
    return (f"{getattr(s, 'first_name', '')} "
            f"{getattr(s, 'last_name', '')}").strip() or "A staffer"


def ask_of(staff: Any) -> int:
    try:
        from game_classes import staff_market_ask
        return int(staff_market_ask(staff))
    except Exception:
        return int(getattr(staff, "salary", 250_000) or 250_000)


def payroll(team: Any) -> int:
    try:
        return int(team.staff_payroll())
    except Exception:
        return sum(int(getattr(s, "salary", 0) or 0)
                   for s in (getattr(team, "staff", None) or []))


def budget(team: Any) -> int:
    try:
        return int(getattr(team, "staff_budget", 0) or 0)
    except Exception:
        return 0


def can_afford(team: Any, salary: int) -> bool:
    return payroll(team) + int(salary or 0) <= budget(team)


def employer_of(league: Any, staff: Any):
    """(team_or_None, source) -- where the staffer currently sits."""
    for t in (getattr(league, "teams", None) or []):
        if staff in (getattr(t, "staff", None) or []):
            return t, "rival"
    if staff in (getattr(league, "free_agent_staff", None) or []):
        return None, "pool"
    if staff in (getattr(league, "overseas_staff", None) or []):
        return None, "overseas"
    return None, "unknown"


def candidates(league: Any, team: Any, role: Optional[str] = None,
               current_date: Any = None,
               include_blocked: bool = False) -> List[Dict[str, Any]]:
    """The unified staff market for one club, best reputation first."""
    from game_classes import can_approach_staff, is_human_managed
    out: List[Dict[str, Any]] = []
    seen = set()

    def _add(s, source, employer):
        if id(s) in seen or s is None:
            return
        seen.add(id(s))
        if role and _role(s) != role:
            return
        ok, why = can_approach_staff(s, employer_team=employer,
                                     user_team=team,
                                     current_date=current_date)
        if not ok and not include_blocked:
            return
        out.append({
            "staff": s, "name": _name(s), "role": _role(s),
            "age": int(getattr(s, "age", 0) or 0),
            "reputation": int(getattr(s, "reputation", 50) or 50),
            "overall": int(getattr(s, "overall_rating", 0) or 0),
            "ask": ask_of(s), "source": source,
            "employer": getattr(employer, "team_name", "") if employer
                        else ("Overseas" if source == "overseas"
                              else "Free agent"),
            "approachable": ok, "blocked_reason": why,
            "contract_years": int(getattr(s, "contract_years", 0) or 0),
            "ex_player": bool(getattr(s, "ex_player", False)),
        })

    for s in (getattr(league, "free_agent_staff", None) or []):
        _add(s, "pool", None)
    for s in (getattr(league, "overseas_staff", None) or []):
        _add(s, "overseas", None)
    for t in (getattr(league, "teams", None) or []):
        if t is team or is_human_managed(t):
            continue    # a person's staff is not on the market
        for s in (getattr(t, "staff", None) or []):
            _add(s, "rival", t)
    out.sort(key=lambda c: (-c["reputation"], -c["overall"]))
    return out


LOWBALL = 0.6       # below this share of his ask he hangs up


def acceptance_chance(staff: Any, team: Any, salary: int,
                      promotion: bool = False) -> float:
    """Offer acceptance vs market ask (same shape the UI preview uses,
    plus a promotion pull for poached climbers)."""
    ask = max(1, ask_of(staff))
    mult = salary / ask
    if mult < LOWBALL:
        return 0.0
    p = 0.45 + (mult - 1.0) * 1.4
    try:
        # People want to work for a winner.
        won, lost, extra = (int(getattr(team, k, 0) or 0)
                            for k in ("wins", "losses", "ot_losses"))
        played = won + lost + extra
        if played >= 10:
            p += ((2 * won + extra) / (2.0 * played) - 0.55) * 0.5
    except Exception:
        pass
    try:
        from where_to_live import coach_pull
        p += 0.18 * coach_pull(staff, team)[0]
        # His old club, and a GM he played for.
        from second_career import belonging
        p += 0.35 * belonging(staff, team)[0]
    except Exception:
        pass
    if promotion:
        p += 0.25
    if str(getattr(staff, "ambition", "") or "") == "lifer":
        p -= 0.15
    return max(0.05, min(0.98, p))


def hire_staff(league: Any, team: Any, staff: Any, salary: int,
               years: int, assignment: str = "nhl",
               current_date: Any = None, rng: Any = None,
               force_accept: bool = False,
               new_role: Any = None) -> Tuple[bool, str]:
    """The one hire gate. Returns (ok, message); never raises."""
    rng = rng or random
    try:
        salary = int(salary)
        years = int(years)
    except (TypeError, ValueError):
        return False, "Invalid contract terms."
    if team is None or staff is None:
        return False, "No club or staffer."
    if salary <= 0:
        return False, "Enter a salary offer."
    if not 1 <= years <= 5:
        return False, "Staff deals run 1-5 years."
    assignment = assignment if assignment in ("nhl", "ahl") else "nhl"
    employer, source = employer_of(league, staff) \
        if league is not None else (None, "unknown")
    if employer is team:
        return False, "Already on your staff."
    # Approach rules: contracted rival staff are not free agents.
    try:
        from game_classes import can_approach_staff
        ok, why = can_approach_staff(staff, employer_team=employer,
                                     user_team=team,
                                     current_date=current_date)
        if not ok:
            return False, why
    except Exception as e:
        print(f"[staff_market] approach check failed: {e}")
        return False, "Could not check whether he may be approached."
    # Unique chairs (GM / HC per assignment) cannot double.
    try:
        from game_classes import Staff as _Staff
        role = new_role if new_role is not None else getattr(staff, "role", None)
        if _Staff.is_unique_role(role):
            for cur in (getattr(team, "staff", None) or []):
                if (cur is not staff
                        and getattr(cur, "role", None) == role
                        and str(getattr(cur, "assignment", "nhl")
                                or "nhl") == assignment):
                    return False, (f"{getattr(team, 'team_name', 'Club')} "
                                   f"already has a {_role(cur)}: "
                                   f"{_name(cur)}.")
    except Exception as e:
        print(f"[staff_market] role check failed: {e}")
        return False, "Could not check the club's staff roles."
    # Staff-budget bind (payroll incl. severance dead money).
    if not can_afford(team, salary):
        return False, (f"Over the staff budget: payroll "
                       f"${payroll(team):,} + ${salary:,} exceeds "
                       f"${budget(team):,}.")
    promotion = (new_role is not None
                 and str(getattr(new_role, "value", new_role))
                 == "Head Coach" and _role(staff) != "Head Coach")
    if not force_accept:
        chance = acceptance_chance(staff, team, salary,
                                   promotion=promotion)
        if rng.random() >= chance:
            return False, (f"{_name(staff)} declined "
                           f"${salary:,}/yr x {years}y "
                           f"(ask ${ask_of(staff):,}).")
    # Remove from source.
    if employer is not None:
        try:
            employer.staff.remove(staff)
        except Exception:
            pass
        try:
            from people_systems import stamp_staff_departure
            stamp_staff_departure(staff, employer, reason="poached")
        except Exception:
            pass
        if _role(staff) == "Head Coach":
            try:
                from game_classes import promote_head_coach_successor
                promote_head_coach_successor(employer)
            except Exception:
                pass
    elif league is not None:
        for pool_name in ("free_agent_staff", "overseas_staff"):
            pool = getattr(league, pool_name, None)
            if pool is not None and staff in pool:
                pool.remove(staff)
    try:
        from reputation_system import drop_from_carousel
        drop_from_carousel(staff)
    except Exception:
        pass
    if new_role is not None:
        try:
            staff.role = new_role
        except Exception:
            pass
    staff.salary = salary
    staff.contract_years = years
    staff.assignment = assignment
    staff.current_club = ""
    staff.years_with_team = 0
    from second_career import gm_respect, starting_trust
    if gm_respect(staff, team):
        staff.gm_trust = starting_trust(staff, team)
    if staff not in (getattr(team, "staff", None) or []):
        team.staff.append(staff)
    if _role(staff) == "Head Coach" and assignment == "nhl":
        from fan_sentiment import nudge_for_coaching_change
        nudge_for_coaching_change(team, was_fired=False,
                                  current_date=current_date, coach=staff)
    src = {"pool": "free agency", "overseas": "overseas",
           "rival": f"poached from "
                    f"{getattr(employer, 'team_name', 'a rival')}"}.get(
                        source, "the market")
    return True, (f"{getattr(team, 'team_name', 'Club')} hired "
                  f"{_name(staff)} ({_role(staff)}) from {src} "
                  f"at ${salary:,}/yr x {years}y.")


def _fit(cand: Dict[str, Any], team: Any) -> float:
    s = cand["staff"]
    score = cand["reputation"] * 0.6 + cand["overall"] * 0.4
    try:
        hc = next((x for x in (getattr(team, "staff", None) or [])
                   if _role(x) == "Head Coach"), None)
        if hc is not None and cand["role"] == "Assistant Coach":
            if (str(getattr(s, "coaching_philosophy", "") or "")
                    and getattr(s, "coaching_philosophy", "")
                    == getattr(hc, "coaching_philosophy", "")):
                score += 12
    except Exception:
        pass
    try:                            # they bring their own people home
        from second_career import belonging
        score += 14 * belonging(s, team)[0]
    except Exception:
        pass
    if cand["source"] == "rival":
        score -= 8  # poaching is the expensive lane; pool first
    # Cost discipline: an expensive chair starves the other chairs.
    score -= cand["ask"] / 200_000.0
    return score


def ai_staff_market_pass(league: Any, user_team: Any = None,
                         current_date: Any = None,
                         rng: Any = None) -> List[str]:
    """Offseason AI hiring: fill vacant chairs from the market within
    budget, then run the poaching pass. Returns news lines."""
    rng = rng or random
    news: List[str] = []
    try:
        from game_classes import StaffRole, is_human_managed
    except Exception:
        return news
    role_by_name = {r.value: r for r in StaffRole}
    # NHL clubs only: league.teams also carries the AHL affiliates,
    # whose chairs are the parent club's business, not the open market.
    teams = [t for t in (getattr(league, "teams", None) or [])
             if t is not None and t is not user_team
             and not is_human_managed(t)
             and "American" not in str(getattr(t, "league_name", "")
                                       or "")]
    # Poaching first (expiring climbers/laterals, budget-bound), then
    # chairs are filled -- a poached goalie coach's chair does not sit
    # empty for a full year.
    try:
        from staff_poaching import offseason_staff_poach
        # The day loop already ran it on the final-year staff this summer.
        if not vars(league).pop("_staff_poach_done", False):
            news.extend(offseason_staff_poach(
                league, user_team=user_team, rng=rng))
    except Exception:
        pass
    rng.shuffle(teams)
    for team in teams:
        for role_name, target in AI_CHAIRS:
            have = sum(1 for s in (getattr(team, "staff", None) or [])
                       if _role(s) == role_name
                       and str(getattr(s, "assignment", "nhl")
                               or "nhl") == "nhl")
            while have < target:
                cands = [c for c in candidates(league, team,
                                               role=role_name,
                                               current_date=current_date)
                         if can_afford(team,
                                       int(c["ask"] * 1.05))]
                # Pool/overseas first: filling a chair by poaching a
                # rival's expiring staffer just moves the vacancy to a
                # club that may already have had its turn (musical
                # chairs). Rival moves belong to the bounded poach
                # lane above; here they are the last resort.
                _free = [c for c in cands if c["source"] != "rival"]
                if _free:
                    cands = _free
                # One star coach used to cost a club its scouts. A club
                # that can't spare the money promotes, or tries a newcomer.
                cands = [c for c in cands if leaves_room(
                    team, int(c["ask"] * 1.05), role_name)]
                if not cands:
                    line = _fill_cheaply(team, role_by_name[role_name], rng)
                    if not line:
                        break
                    news.append(line)
                    have += 1
                    continue
                cands.sort(key=lambda c: _fit(c, team), reverse=True)
                years = 3 if role_name == "Head Coach" else 2
                hired = False
                # Offer over ask, escalating on a decline; a refusal
                # moves to the next candidate instead of leaving the
                # chair empty.
                for pick in cands[:5]:
                    for mult in (1.05, 1.15, 1.3):
                        offer = int(pick["ask"] * mult)
                        if not can_afford(team, offer):
                            break
                        ok, msg = hire_staff(
                            league, team, pick["staff"], offer, years,
                            current_date=current_date, rng=rng)
                        if ok:
                            news.append(msg)
                            have += 1
                            hired = True
                            break
                    if hired:
                        break
                if not hired:
                    break
    return news


def _chairs_of(team: Any) -> List[Tuple[str, str, int, int]]:
    """(assignment, role name, how many, base salary) for a full staff."""
    league_name = str(getattr(team, "league_name", "") or "")
    if league_name == "National Hockey League":
        from database_generator import TEAM_STAFF_TEMPLATE
        return ([("nhl", r.value, n, pay) for r, n, pay in TEAM_STAFF_TEMPLATE]
                + [("ahl", r, n, pay) for r, n, pay in FARM_CHAIRS])
    level = "ahl" if "American" in league_name else "nhl"
    return [(level, r, n, pay) for r, n, pay in SMALL_CLUB_CHAIRS]


def _empty_chairs(team: Any) -> List[Tuple[str, str, int]]:
    chairs = _chairs_of(team)
    levels = {level for level, _, _, _ in chairs}
    have: Dict[Tuple[str, str], int] = {}
    for s in (getattr(team, "staff", None) or []):
        level = str(getattr(s, "assignment", "nhl") or "nhl")
        if level not in levels:     # a one-bench club: the label is moot
            level = chairs[0][0]
        have[(level, _role(s))] = have.get((level, _role(s)), 0) + 1
    return [(level, role, pay) for level, role, n, pay in chairs
            for _ in range(n - have.get((level, role), 0))]


def leaves_room(team: Any, salary: int, role_name: str) -> bool:
    """Can an AI club pay this and still fill its other empty chairs?"""
    rest = sum(pay for level, role, pay in _empty_chairs(team)
               if (level, role) != ("nhl", role_name))
    return can_afford(team, int(salary or 0) + rest)


def _newcomer(role: Any, level: str, base: int, rng: Any) -> Any:
    """Someone new to the league takes the job at the going rate."""
    from draft_generator import FIRST_NAMES, LAST_NAMES
    from game_classes import Staff, staff_salary_for
    nation = rng.choice(("Canada", "Canada", "Canada", "USA", "USA",
                         "Sweden", "Finland", "Czech Republic", "Russia"))
    names = "Czech" if nation == "Czech Republic" else nation
    age = rng.randint(30, 55)
    s = Staff(first_name=rng.choice(FIRST_NAMES[names]),
              last_name=rng.choice(LAST_NAMES[names]),
              role=role, age=age, nationality=nation, assignment=level,
              experience=rng.randint(1, max(1, min(15, age - 22))),
              contract_years=rng.randint(1, 3), years_with_team=0)
    s.salary = staff_salary_for(role, s.overall_rating, base=base)
    return s


def _fill_cheaply(team: Any, role: Any, rng: Any) -> str:
    """Fill an NHL chair without the market; "" when even that is too dear."""
    from game_classes import (STAFF_ROLE_BASE_SALARY,
                              promote_head_coach_successor)
    if role.value == "Head Coach":
        line = promote_head_coach_successor(team)[1]
        if line:
            return line
    s = _newcomer(role, "nhl", STAFF_ROLE_BASE_SALARY[role], rng)
    if not can_afford(team, s.salary):
        return ""
    team.staff.append(s)
    return (f"{getattr(team, 'team_name', 'Club')} gave {_name(s)} a first "
            f"job as {role.value}.")


def fill_support_chairs(league: Any, user_team: Any = None,
                        current_date: Any = None, rng: Any = None) -> int:
    """Offseason: AI clubs refill every chair ai_staff_market_pass leaves.

    Without this each expired deal emptied a chair for good: clubs fell
    from 32 staff to about six in six summers. A club tries a few men from
    the pool, keeping enough budget back for its other empty chairs, and
    otherwise brings in a newcomer. Returns the number of hires."""
    rng = rng or random
    from game_classes import StaffRole, is_human_managed
    role_by_name = {r.value: r for r in StaffRole}
    teams = [t for t in (getattr(league, "teams", None) or [])
             if t is not None and t is not user_team
             and not is_human_managed(t)]
    rng.shuffle(teams)
    pool: Dict[str, List[Any]] = {}
    for s in (getattr(league, "free_agent_staff", None) or []):
        pool.setdefault(_role(s), []).append(s)
    hires = 0
    for team in teams:
        empty = _empty_chairs(team)
        reserve = sum(pay for _, _, pay in empty)
        for level, role_name, pay in empty:
            reserve -= pay
            hired = None
            men = pool.get(role_name) or []
            picks = rng.sample(men, min(SUPPORT_SHORTLIST, len(men)))
            picks.sort(key=lambda s: -int(getattr(s, "overall_rating", 0)))
            for s in picks:
                offer = int(ask_of(s) * 1.15)
                if not can_afford(team, offer + reserve):
                    continue
                if hire_staff(league, team, s, offer, 2, assignment=level,
                              current_date=current_date, rng=rng)[0]:
                    men.remove(s)
                    hired = s
                    break
            if hired is None:
                hired = _newcomer(role_by_name[role_name], level, pay, rng)
                if not can_afford(team, hired.salary):
                    continue
                team.staff.append(hired)
            if role_name == "General Manager":
                team.gm_name = _name(hired)
            hires += 1
    return hires


def replenish_pool(league: Any, rng: Any = None) -> int:
    """Candidate generation: keep every hireable role stocked."""
    rng = rng or random
    pool = getattr(league, "free_agent_staff", None)
    if pool is None:
        pool = []
        league.free_agent_staff = pool
    counts: Dict[str, int] = {}
    for s in pool:
        counts[_role(s)] = counts.get(_role(s), 0) + 1
    need = {r: max(0, floor - counts.get(r, 0))
            for r, floor in POOL_FLOOR.items()}
    total = sum(need.values())
    if not total:
        return 0
    made = 0
    try:
        from database_generator import DatabaseGenerator
        gen = DatabaseGenerator.__new__(DatabaseGenerator)
        fresh = gen._generate_free_agent_staff(total + 40, rng=rng)
    except Exception:
        fresh = []
    by_role: Dict[str, list] = {}
    for s in fresh:
        by_role.setdefault(_role(s), []).append(s)
    for role_name, n in need.items():
        for s in by_role.get(role_name, [])[:n]:
            pool.append(s)
            made += 1
    return made


def veteran_to_staff(player: Any, league: Any,
                     rng: Any = None) -> Optional[Any]:
    """A retiring veteran joins the staff market, or None.

    Eligibility is earned: a real career (400+ GP or a big reputation)
    and the leadership to teach. Role from position; coaching attrs
    seeded from his playing brain (hockey IQ / leadership / determination)
    with rookie-coach discount -- great players are not automatically
    great coaches.
    """
    rng = rng or random
    try:
        gp = int(getattr(player, "career_games", 0) or 0)
        # Players carry ``reputation``; only staff have a career one.
        rep = float(getattr(player, "career_reputation", 0)
                    or getattr(player, "reputation", 0) or 0)
        leadership = int(getattr(player, "leadership", 50) or 50)
        if gp < 400 and rep < 65:
            return None
        if leadership < 55 and rep < 75:
            return None
        # Willingness: most hang them up and go home.
        p = 0.35 + max(0.0, (leadership - 55)) * 0.008 \
            + (0.15 if rep >= 80 else 0.0)
        if rng.random() >= min(0.75, p):
            return None
        from game_classes import Staff, StaffRole
        import second_career
        role = second_career.choose_role(player, rng)
        iq = int(getattr(player, "hockey_iq", 60) or 60)
        det = int(getattr(player, "determination", 60) or 60)

        def _seed(base, spread=9):
            return max(30, min(92, int(rng.gauss(base, spread))))

        staff = Staff(
            first_name=getattr(player, "first_name", "Former"),
            last_name=getattr(player, "last_name", "Player"),
            role=role,
            age=int(getattr(player, "age", 38) or 38),
            experience=0)
        staff.leadership = _seed(leadership)
        staff.man_management = _seed(45 + leadership * 0.35)
        staff.motivating = _seed(40 + leadership * 0.4)
        staff.tactical_knowledge = _seed(35 + iq * 0.45)
        staff.working_with_youngsters = _seed(55)
        staff.player_development = _seed(45 + iq * 0.25)
        staff.determination = _seed(det)
        staff.judging_player_ability = _seed(40 + iq * 0.4)
        staff.judging_player_potential = _seed(40 + iq * 0.35)
        if role == StaffRole.GOALIE_COACH:
            staff.coaching_goalies = _seed(50 + iq * 0.35)
        staff.reputation = max(35, min(92, int(rep) if rep else 55))
        staff.career_reputation = int(rep)
        staff.ex_player = True
        staff.salary = ask_of(staff)
        staff.contract_years = 0
        # Icon / favourite-team / ambition stamps (existing system,
        # previously unwired).
        try:
            from reputation_system import staffer_from_retired_player
            attrs = staffer_from_retired_player(
                player, list(getattr(league, "teams", None) or []))
            for k, v in (attrs or {}).items():
                try:
                    setattr(staff, k, v)
                except Exception:
                    pass
        except Exception:
            pass
        second_career.remember(staff, player, league)
        pool = getattr(league, "free_agent_staff", None)
        if pool is None:
            pool = []
            league.free_agent_staff = pool
        pool.append(staff)
        return staff
    except Exception:
        return None
