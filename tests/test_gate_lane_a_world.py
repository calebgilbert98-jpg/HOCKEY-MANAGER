#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Gate lane A (generation/world) regressions, 2026-12-25.

Measured failures pinned here (distributions, not code existence):
- farm-league pars stayed on the pre-deflation scale, so normal
  prospects produced below the bust bar by construction;
- development peaked ~6 below cap (A good-org 81.1 vs cap 87),
  starving long-run talent inflow;
- aging decline was ~0.05 ovr/yr (peak->35 decline 0.5-1.4);
- fresh AHL rosters averaged 45 vs NHL 73 (no viable callups).
"""
import contextlib
import io
import random
import statistics


def test_farm_pars_on_deflated_scale():
    from prospect_development import LEAGUE_ENVIRONMENTS as env
    # NHL fresh median is 73; AHL par is replacement level, junior
    # pars sit where a normal drafted teen (ovr ~54 at 19) is near
    # par, not 10 points below it.
    assert env["AHL"]["par"] <= 68
    assert env["OHL"]["par"] <= 60
    assert env["KHL"]["par"] <= 71


def test_aging_decline_is_real():
    from game_classes import Player, PlayerPosition
    drops = []
    for seed in range(48):
        random.seed(seed)
        p = Player(first_name="Vet", last_name="Test", age=33,
                   primary_position=PlayerPosition.CENTER)
        for attr in p._ovr_attributes():
            setattr(p, attr, 80)
        p.potential_grade = "B"
        p.true_potential_grade = "B"
        start = p.overall_rating()
        for _ in range(3):  # 33 -> 36
            p.age_one_year()
        drops.append(start - p.overall_rating())
    # Old curve: ~0.15 total. New: ~2.4 expected.
    assert statistics.mean(drops) >= 1.2, drops


def test_elite_development_reaches_near_cap():
    import qa_bust_cohort as cohort
    from game_classes import PlayerPosition
    with contextlib.redirect_stdout(io.StringIO()):
        peaks = cohort.run_cell("A", "good", PlayerPosition.CENTER,
                                36, 20261223 + 100)
    # Cap 87; pre-fix peak mean 81.1 (n=60). Post-fix 83.8.
    assert statistics.mean(peaks) >= 82.0, peaks
    assert sum(v >= 80 for v in peaks) / len(peaks) >= 0.7, peaks


def test_fresh_ahl_roster_is_callup_viable():
    from database_generator import (DATABASE_CONFIGURATIONS,
                                    DatabaseGenerator)
    from game_classes import Team
    gen = DatabaseGenerator(DATABASE_CONFIGURATIONS["Small"])
    ahl = []
    for seed in range(6):
        random.seed(seed)
        team = Team("Test", "City", "Div", "Conf")
        team.league_name = "National Hockey League"
        team.league_level = 1
        with contextlib.redirect_stdout(io.StringIO()):
            gen._generate_team_roster(team, 50)
        # Beta11 lane C: bucket follows generation pool (18 AHL +
        # 6 prospects; was 19/5 with AHL-age veterans leaking into
        # the prospects bucket).
        assert len(team.ahl_roster) == 18
        assert len(team.prospects) == 6
        ahl += [p.overall_rating() for p in team.ahl_roster]
    # Pre-fix mean 45; post-fix ~60 (NHL roster mean ~72).
    assert statistics.mean(ahl) >= 56.0, statistics.mean(ahl)
