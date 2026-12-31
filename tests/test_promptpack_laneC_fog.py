"""Prompt-pack lane C fog integrity regressions.

- Scout belief prior centre is card-visible (age/status), not MU=75
  for every pool (prospect/FA bias was +6.2/+4.5 at JPA13).
- Volatility discount prices off the perceiver's valuation overall:
  frozen card + swapped truth must not move it.
- Potential grade never falls back to true_potential_grade.
- AI decision log stamps only human-visible card fields and strips
  sealed keys.
- Generation salary idiosyncrasy preserves payroll exactly.
"""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _player(age=27, team_name="Boston Bruins", ovr=70, **kw):
    p = SimpleNamespace(
        id=kw.get("id", "p1"), full_name=kw.get("full_name", "Test Player"),
        age=age, team_name=team_name,
        primary_position=SimpleNamespace(value="C"),
        potential_grade=kw.get("potential_grade", "C"),
        true_potential_grade=kw.get("true_potential_grade", "A+"),
        controversy=kw.get("controversy", 80),
        games_played=0, points=0,
        contract=SimpleNamespace(
            salary=kw.get("salary", 5_000_000), years_remaining=3,
            entry_level=kw.get("entry_level", False)))
    p.overall_rating = lambda: ovr
    return p


def test_belief_prior_mu_card_visible():
    import scouting_profiles as sp
    assert sp.belief_prior_mu(_player(age=27)) == 75.0
    assert sp.belief_prior_mu(_player(age=18, team_name="Free Agent")) == 40.0
    assert sp.belief_prior_mu(_player(age=27, team_name="Free Agent")) < 60.0
    assert sp.belief_prior_mu(_player(age=20)) < 70.0


def test_young_fa_belief_not_inflated_to_prime_centre():
    import scouting_profiles as sp
    scout = SimpleNamespace(full_name="S", role="HEAD_SCOUT",
                            judging_player_ability=65, id="s1")
    kid = _player(age=18, team_name="Free Agent", ovr=41)
    # Old MU=75 centre read ~47.5 for a true-41 prospect at JPA13.
    assert sp.belief_overall(kid, scout=scout) < 45.0
    # Market eye explicitly keeps the prime centre.
    assert sp.belief_overall(kid, scout=scout, prior_mu=75.0) > \
        sp.belief_overall(kid, scout=scout)


def test_volatility_discount_frozen_card_no_move():
    import reputation_system as rs
    a = _player(ovr=60)
    b = _player(ovr=95)  # truth swapped, card (perceived ovr) frozen
    assert rs.volatility_trade_discount(a, perceived_ovr=72.0) == \
        rs.volatility_trade_discount(b, perceived_ovr=72.0)
    # Perceived star tier still softens the tax.
    assert rs.volatility_trade_discount(a, perceived_ovr=90.0) > \
        rs.volatility_trade_discount(a, perceived_ovr=60.0)


def test_potential_grade_no_true_fallback():
    import ai_extension_planning as aep
    import daily_news as dn
    p = _player(potential_grade="", true_potential_grade="A+")
    assert aep._potential_grade(p) == ""
    assert dn._pot(p) == ""
    # Age 24: a 27+ grade is age-capped to his remaining-ceiling
    # band (test_veteran_pot_salary_scale), which is not what this
    # no-true-fallback pin is about.
    p2 = _player(age=24, potential_grade="B", true_potential_grade="A+")
    assert aep._potential_grade(p2) == "B"
    assert dn._pot(p2) == "B"


def test_decision_log_visible_fields_only():
    import fog_integrity as fi
    from ai_team_management import AIDecision
    from datetime import date
    d = AIDecision(
        team_name="Boston Bruins", decision_type="free_agent_offer",
        target_player=_player(age=27, team_name="Free Agent"),
        offer_details={"salary": 5_000_000, "true_overall": 91,
                       "true_potential_grade": "A+"},
        priority_score=0.8, reasoning="need", timestamp=date(2026, 10, 1))
    fi.stamp_decision(d, perceiver_team=None)
    assert "true_overall" not in d.offer_details
    assert "true_potential_grade" not in d.offer_details
    assert set(d.visible_fields) <= set(fi.VISIBLE_CARD_FIELDS)
    assert d.visible_fields["potential_grade"] == "C"
    assert fi.audit_decision_log([d]) == []


def test_generation_repricing_keeps_payroll_under_the_cap():
    # The old pass shuffled money inside a fixed payroll. It was replaced
    # by perceived pricing, which sets each deal and fits the total to the
    # cap; day-one targets are pinned in test_hub_footage_lane_c.
    import salary_cap_system as scs
    players = [_player(id=f"p{i}", full_name=f"Player {i}",
                       salary=1_000_000 + i * 700_000)
               for i in range(23)]
    team = SimpleNamespace(league_name="National Hockey League",
                           roster=players)
    scs.apply_generation_perceived_salaries([team], [])
    after = sum(p.contract.salary for p in players)
    assert after <= scs.DEFAULT_CAP
    assert all(850_000 <= p.contract.salary <= 20_800_000
               for p in players)
    # It really repriced (not a no-op).
    assert any(p.contract.salary != 1_000_000 + i * 700_000
               for i, p in enumerate(players))
