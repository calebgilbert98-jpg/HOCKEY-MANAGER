# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""NHL buyout math (tkinter-free engine module).

Extracted verbatim from ``windows.buyout_schedule`` (R18 bundle hygiene):
the PyInstaller bundle hard-excludes tkinter, so the native finances
screen can no longer import the helper through the Tk-only ``windows``
module -- importing it there raises ImportError and the bundle silently
shows empty buyout candidates. This module has no UI imports at all, so
it is safe to bundle and to import headless.

Every deal in the game pays the same salary each year, so the league's cap
formula (cap hit less the salary saved that year) comes to the yearly
instalment. Signing bonuses are paid when a deal is signed and never sit in
the cap hit, so a buyout neither saves nor owes any.
"""


def seasons_left(player, today=None):
    """Seasons still to be played on a deal. In June the one just finished
    is still counted in ``years_remaining``: the rollover on July 1 takes
    it off."""
    years = player.contract.years_remaining
    return max(0, years - 1) if getattr(today, "month", 0) == 6 else years


def first_season(season_year, today=None):
    """The season a buyout made ``today`` first counts in: in June, the
    coming one."""
    return today.year if getattr(today, "month", 0) == 6 else int(season_year)


def buyout_schedule(player, today=None):
    """NHL buyout math. Returns (total_cost, annual_hit, buyout_years, rows).
    ``today`` is the day of the buyout; without it the whole deal counts.

    rows: list of (season_offset, cap_hit, savings) for each buyout year.
    """
    salary = player.contract.salary
    years = seasons_left(player, today)
    if years <= 0 or salary <= 0:
        return 0, 0, 0, []
    fraction = 1 / 3 if player.age < 26 else 2 / 3
    total_cost = salary * years * fraction
    buyout_years = 2 * years
    annual = total_cost / buyout_years
    rows = []
    for i in range(1, buyout_years + 1):
        if i <= years:
            savings = salary - annual
        else:
            savings = -annual
        rows.append((i, annual, savings))
    return total_cost, annual, buyout_years, rows
