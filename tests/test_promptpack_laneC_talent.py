#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Lane C 4th pass talent-centre regression (2026-12-27).

Pins the three mechanistic legs of the top-6 decay fix
(qa_promptpack_laneE/REPORT4.md): elite-tail spread in the draft
table (mid held), NHL-minutes development parity (press box still
penalized), and AHL monthly development inclusion. Fog: env reads
usage/overall only; distribution is displayed-grade generation.
"""
from types import SimpleNamespace


def test_elite_spread_widened_mid_held():
    from draft_generator import POTENTIAL_DISTRIBUTION as d
    elite = sum(d[g] for g in ("A+", "A", "A-", "B+", "B"))
    mid = sum(d[g] for g in ("B-", "C+", "C"))
    low = sum(d[g] for g in ("C-", "D", "F"))
    assert abs(sum(d.values()) - 1.0) < 1e-9
    # Was elite 6.2% / mid 50.5% / low 43.3% (2026-12-24 deflation).
    assert 0.12 <= elite <= 0.16, elite
    assert 0.50 <= mid <= 0.56, mid
    assert low < 0.36, low


def _env(gp, toi, league="NHL", age=21, ovr=70):
    import prospect_development as pd
    p = SimpleNamespace(
        age=age, morale=70, pipeline_state=None, farm_league="",
        development_arc="standard", primary_position="C",
        stats=SimpleNamespace(games_played=gp), ahl_stats=None,
        avg_toi=toi, days_missed=0)
    p.overall_rating = lambda: ovr
    return pd.development_environment_factor(p, league=league)


def test_nhl_minutes_parity_press_box_penalized():
    press = _env(3, "6:00")
    fourth = _env(72, "9:00")
    regular = _env(76, "16:00")
    assert press < fourth < regular, (press, fourth, regular)
    assert press < 0.95, press          # stall still real
    assert regular >= 1.25, regular     # graduating is not a tax


def test_monthly_development_includes_ahl():
    import inspect
    import game_manager
    src = inspect.getsource(game_manager.GameManager._process_monthly_development)
    assert "'ahl_roster'" in src
