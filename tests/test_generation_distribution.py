#!/usr/bin/env python3
# Copyright (c) 2026 Puck Dynasty contributors. All rights reserved.
"""Generation distribution regression (2026-12-24 Caleb; rebalanced
2026-12-27 lane C 4th pass, qa_promptpack_laneE/REPORT4.md).

Distributions, not averages. The 2026-12-24 table priced a grade
cap as a realized peak; cohort peak is cap-2..cap-7 and the
steady-state elite stock collapsed (top-6F 80.5 -> 72.4 in 10y).
The elite tail was widened (funded from the low tail, mid held)
to the inflow that HOLDS the fresh stock. Fresh-league NHL quotas
(90+ handful, 85+ 30-60, goalies separate) are unchanged and gated
by qa_generation_distribution.py --check; the analytic table
shares are pinned here so a silent drift either way fails fast.
"""
import random
import statistics
from types import SimpleNamespace


def test_draft_potential_table_shares():
    from draft_generator import DRAFT_QUALITY_DISTRIBUTIONS
    import potential_bands as pb
    for quality, dist in DRAFT_QUALITY_DISTRIBUTIONS.items():
        assert abs(sum(dist.values()) - 1.0) < 1e-9, quality
    normal = DRAFT_QUALITY_DISTRIBUTIONS["Normal"]
    cap80 = sum(p for g, p in normal.items() if pb.grade_cap(g) >= 80)
    cap85 = sum(p for g, p in normal.items() if pb.grade_cap(g) >= 85)
    cap90 = sum(p for g, p in normal.items() if pb.grade_cap(g) >= 90)
    # Displayed-grade shares (lane C rebalance): cap80 13.6%,
    # cap85 3.8%, cap90 0.4%. Bands pin the steady-state inflow:
    # materially lower re-collapses the elite stock, materially
    # higher inflates it past the fresh-league quotas.
    assert 0.11 <= cap80 <= 0.16, cap80
    assert 0.03 <= cap85 <= 0.05, cap85
    assert cap90 <= 0.008, cap90


def test_draft_class_true_cap_distribution():
    from draft_generator import generate_draft_class
    cap85, cap80 = [], []
    for seed in range(1, 9):
        random.seed(seed)
        cls = generate_draft_class(336, quality="Normal", draft_year=2027)
        caps = [p._potential_cap() for p in cls]
        cap85.append(sum(c >= 85 for c in caps))
        cap80.append(sum(c >= 80 for c in caps))
        assert sum(c >= 90 for c in caps) <= 4
        # No cap on the best one (Caleb, 2026-12-31); the field is what
        # must stay a class of prospects.
        assert sum(p.overall_rating() > 70 for p in cls) <= 6
    # True-cap means incl. gem bumps (measured post-rebalance in
    # REPORT4.md ledger): cap85 ~16/class, cap80 ~50/class.
    # Far fewer would empty the league of stars over the years.
    assert 11.0 <= statistics.mean(cap85) <= 24.0, cap85
    assert 38.0 <= statistics.mean(cap80) <= 65.0, cap80


def test_euro_free_agent_trickle_stays_thin():
    from euro_free_agents import generate_euro_free_agents
    fake = SimpleNamespace(draft_prospects=[])
    players = []
    for seed in range(1, 31):
        players += generate_euro_free_agents(fake, 2027, rng_seed=seed)
    ovrs = [p.overall_rating() for p in players]
    assert sum(o >= 90 for o in ovrs) == 0
    assert sum(o >= 85 for o in ovrs) <= 2
    assert sum(o >= 80 for o in ovrs) <= 6


def test_salary_gates_on_deflated_scale():
    """85+ is premium money, 90+ superstar (was 90+/95+ pre-2026-12-24)."""
    from player_generator import PlayerGenerator
    from game_classes import Player, PlayerPosition
    gen = PlayerGenerator()
    random.seed(3)
    for target, lo in ((92, 14_000_000), (87, 9_000_000)):
        p = Player(first_name="Test", last_name="Player", age=28,
                   primary_position=PlayerPosition.CENTER)
        for attr in ("skating", "shooting", "shooting_accuracy",
                     "shooting_power", "passing", "passing_accuracy",
                     "passing_creativity", "deking", "stickhandling",
                     "vision", "hockey_iq", "offensive_awareness",
                     "defensive_awareness", "faceoffs", "faceoff_wins",
                     "composure", "endurance", "determination",
                     "off_the_puck", "one_timer", "loose_puck"):
            setattr(p, attr, target)
        # Gate logic prices the PERCEIVED overall (lane C fog: the
        # default path never reads sealed truth), so pin it explicitly.
        salary, _yrs, _tw, _ahl = gen.determine_contract_info(
            p, "NHL_ELITE", pricing_overall=float(target))
        assert salary >= lo, (target, salary)
