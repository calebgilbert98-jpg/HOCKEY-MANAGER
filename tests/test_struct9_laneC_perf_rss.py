"""Structural pass9 laneC permanent guards.

Repeat classes: advance perf by calibration/RNG drift (paired
fingerprint-identical arms in qa_struct9_laneC/REPORT.md), RSS
plateau claimed from an incomplete run, fused-count perf changing
exception destinations. Fast CI forms: fused roster counts vs the
pre-pass9 reference formulas over a matrix incl. raising properties
and non-int years/salaries; _contract_aav int fast paths; RSS arm
resumability/completion contract (checkpoints never deleted, Jul-1
2032-2036 fit is the slope of record).
"""
import os
import sys
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _player(**kw):
    base = dict(contract=NS(years_remaining=2, salary=5_000_000,
                            signing_bonus=500_000),
                emergency_filler=False, on_waivers=False, ir_status="None",
                is_injured=False, season_ineligible=False,
                retained_amount=0, primary_position=NS(value="C"))
    base.update(kw)
    return NS(**base)


class _Raising:
    def __init__(self, exc):
        self._exc = exc

    def __getattr__(self, name):
        raise self._exc


def _ref_active(team):
    import roster_limits as rl
    try:
        return sum(1 for p in rl._unique_players(
                       getattr(team, "roster", None) or [])
                   if rl.has_active_contract(p)
                   and not rl.is_emergency_filler(p)
                   and not getattr(p, "on_waivers", False)
                   and str(getattr(p, "ir_status", "None") or "None")
                   not in ("IR", "LTIR"))
    except Exception:
        return 0


def _ref_spc(team):
    import roster_limits as rl
    try:
        return sum(1 for p in rl._all_players(team)
                   if rl.has_active_contract(p)
                   and not rl.is_emergency_filler(p))
    except Exception:
        return 0


def _matrix_players():
    ps = [_player(),
          _player(contract=None),
          _player(contract=NS(years_remaining=0)),
          _player(contract=NS(years_remaining=-1)),
          _player(contract=NS(years_remaining=0.5)),
          _player(contract=NS(years_remaining="2")),
          _player(contract=NS(years_remaining=True)),
          _player(contract=NS()),  # missing years -> 0
          _player(emergency_filler=True),
          _player(on_waivers=True),
          _player(ir_status="IR"),
          _player(ir_status="LTIR"),
          _player(ir_status=None),
          _player(is_injured=True),
          _player(season_ineligible=True),
          _player(primary_position=NS(value="G")),
          _player(primary_position="G"),
          _player(primary_position=None),
          NS(),  # no attrs at all
          ]
    # Raising-property players (contract / filler / injured).
    for attr, exc in (("contract", RuntimeError("x")),
                      ("emergency_filler", RuntimeError("x")),
                      ("is_injured", RuntimeError("x")),
                      ("ir_status", RuntimeError("x"))):
        p = _player()
        cls = type("P", (), {attr: property(
            lambda self, e=exc: (_ for _ in ()).throw(e))})
        q = cls()
        for k, v in vars(p).items():
            if k != attr:
                setattr(q, k, v)
        ps.append(q)
    return ps


def test_fused_counts_match_reference_matrix():
    import roster_limits as rl
    ps = _matrix_players()
    for i in range(len(ps) + 1):
        team = NS(roster=ps[:i] + ps[:2],  # duplicates deduped
                  ahl_roster=ps[2:5], prospects=ps[5:7])
        assert rl.active_roster_count(team) == _ref_active(team), i
        assert rl.spc_count(team) == _ref_spc(team), i
        sk = sum(1 for p in rl._unique_players(team.roster)
                 if rl.is_available(p) and not rl._is_goalie(p))
        go = sum(1 for p in rl._unique_players(team.roster)
                 if rl.is_available(p) and rl._is_goalie(p))
        assert rl.dressable_skaters(team) == sk, i
        assert rl.dressable_goalies(team) == go, i
        assert rl._dressable_counts(team) == (sk, go), i
    assert rl.active_roster_count(NS()) == 0
    assert rl.spc_count(NS()) == 0
    assert rl.dressable_skaters(NS(roster=None)) == 0


def test_years_int_fast_path_types():
    import roster_limits as rl
    for yrs, want in ((2, True), (0, False), (-3, False), (True, True),
                      (False, False), (0.5, False), (1.9, True),
                      ("2", True), ("0", False), (None, False)):
        p = _player(contract=NS(years_remaining=yrs))
        assert rl.has_active_contract(p) is want, yrs
        assert rl.is_available(p) is want, yrs


def test_contract_aav_fast_paths():
    import salary_cap_system as sc

    def ref(p):
        try:
            contract = getattr(p, "contract", None)
            if contract is None:
                return 0
            yrs = getattr(contract, "years_remaining", None)
            if yrs is not None and int(yrs or 0) <= 0:
                return 0
            hit = max(0, int(getattr(contract, "salary", 0) or 0))
            hit += max(0, int(getattr(contract, "signing_bonus", 0) or 0))
            hit -= max(0, int(getattr(p, "retained_amount", 0) or 0))
            return max(0, hit)
        except Exception:
            return 0

    cases = [
        _player(),
        _player(contract=None),
        _player(contract=NS(years_remaining=0, salary=9)),
        _player(contract=NS(years_remaining="2", salary="100",
                            signing_bonus=50.9)),
        _player(contract=NS(years_remaining=True, salary=True,
                            signing_bonus=False), retained_amount=True),
        _player(contract=NS(years_remaining=2, salary=-5,
                            signing_bonus=-1), retained_amount=-3),
        _player(contract=NS(salary=100)),  # missing years = active
        _player(retained_amount=99_000_000),
        NS(),
    ]
    for p in cases:
        assert sc._contract_aav(p) == ref(p), p


def test_would_break_single_pass():
    import roster_limits as rl
    roster = [_player() for _ in range(18)] + \
        [_player(primary_position=NS(value="G")) for _ in range(2)]
    team = NS(roster=roster)
    assert rl.would_break_dress_minimum(team, []) is False
    assert rl.would_break_dress_minimum(team, [roster[0]]) is True
    assert rl.would_break_dress_minimum(
        team, [roster[0]], incoming=[_player()]) is False
    assert rl.would_break_dress_minimum(
        team, [roster[-1]],
        incoming=[_player(primary_position=NS(value="G"))]) is False
    assert rl.would_break_dress_minimum(
        team, [roster[0]], incoming=[_player(is_injured=True)]) is True


def test_rss_arm_resumability_contract():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "qa_struct6_laneC/rss_slope6.py")).read()
    assert "2036, 7, 1" in src            # end season 10
    assert "checkpoints" in src           # workspace, survives restart
    assert "ckpt_" in src and "glob" in src  # auto-resume latest
    assert "DONE" in src
    fit = open(os.path.join(root, "qa_struct9_laneC/rss_fit.py")).read()
    assert "2032" in fit and "2036" in fit  # slope of record window
