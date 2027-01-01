"""Dominant-tactics guards (beta hunt, tactics lane).

Repeat class guarded: a free defensive stack. D-zone attack and
o-zone/breakout defense were authored but dropped from the resolve
products, and trap/box defense gains exceeded their attack costs, so
1-2-2 + trap + box + rush + stretch priced at a 1.094 bulk / 1.098
event goal ratio against a 1.001 seeded-league mean -- every AI team
on its seeded identity was systematically taxed, and the correct
play was always the same five modules.

Fix pinned here: every module prices both attack and defense, each
option's net ratio contribution ln(attack x shot_qual / defense) is
taxed to its category's seeded mean, bulk matchup goals include
shot_vol x shot_qual (event parity), PP conversion is priced
against pp_shots, PK suppression against sh_threat, and the legacy
even-strength slider is ratio-neutral. Systems now differ in shape
(levels, pace, shot profile, event factors, fit), not free ratio.
"""
import itertools
import os
import statistics as st
import sys
from collections import Counter
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tactics as tx

ES_CATS = [c for c, _label, _attr in tx.ES_CATEGORIES]
META = {"forecheck": "forecheck_122", "neutral_zone": "nz_trap_131",
        "dzone": "dz_box", "ozone": "oz_rush", "breakout": "bo_stretch",
        "pp": "one_three_one", "pk": "wedge_plus_one"}


def _team(tk, fam=100.0, es="Balanced"):
    return SimpleNamespace(
        team_name="X", roster=[], staff=[], tactics=dict(tk),
        tactics_familiarity=fam, tactic_even_strength=es,
        tactic_power_play="Balanced", tactic_penalty_kill="Balanced")


def _event_ratio(r):
    # GF expectancy scale vs a neutral opponent in the event engines:
    # attack (conversion) x shot_vol (volume gate) x shot_qual / defense.
    return r["attack"] * r["shot_vol"] * r["shot_qual"] / r["defense"]


def _all_combos():
    for combo in itertools.product(*[list(tx.CATALOGS[c]) for c in ES_CATS]):
        tk = dict(zip(ES_CATS, combo))
        tk.update(pp="one_three_one", pk="wedge_plus_one")
        yield tk


def test_no_dominant_even_strength_combo():
    ratios = [_event_ratio(tx.resolve_team_tactics(_team(tk)))
              for tk in _all_combos()]
    assert len(ratios) == 270
    # Was 0.915..1.098 before the fix; now one constant for all combos.
    assert max(ratios) - min(ratios) < 0.002, (min(ratios), max(ratios))
    assert abs(st.mean(ratios) - 1.0) < 0.01


def test_no_dominant_combo_at_realistic_familiarity():
    ratios = [_event_ratio(tx.resolve_team_tactics(_team(tk, fam=85.0)))
              for tk in _all_combos()]
    assert max(ratios) - min(ratios) < 0.005, (min(ratios), max(ratios))


def test_bulk_matchup_parity_with_event_ratio():
    # Bulk expectation reads matchup home/away_goals; it must price the
    # same ratio as the event engines (vol x qual folded in), so the
    # old meta stack gains nothing there either.
    default = _team(tx.DEFAULT_TACTICS)
    for tk in _all_combos():
        club = _team(tk)
        mm = tx.matchup_modifiers(club, default)
        # Who has whose systems answered is the one honest edge; every
        # engine multiplies by the same numbers, so take it out here.
        edge = (tx.answer_edges(club, default)[0]
                / tx.answer_edges(default, club)[0])
        assert abs(mm["home_goals"] / mm["away_goals"] / edge - 1.0) < 0.002
    meta = _team(META)
    mm = tx.matchup_modifiers(meta, default)
    assert abs(mm["home_goals"] / tx.answer_edges(meta, default)[0]
               - mm["away_goals"] / tx.answer_edges(default, meta)[0]) < 0.002


def test_every_module_prices_both_sides():
    base = tx.resolve_team_tactics(_team(tx.DEFAULT_TACTICS))
    # D-zone choice must move attack (was dropped from the product).
    tk = dict(tx.DEFAULT_TACTICS, dzone="dz_box")
    assert tx.resolve_team_tactics(_team(tk))["attack"] != base["attack"]
    # O-zone and breakout choices must move defense (were dropped).
    for cat, key in (("ozone", "oz_rush"), ("breakout", "bo_stretch")):
        tk = dict(tx.DEFAULT_TACTICS, **{cat: key})
        assert tx.resolve_team_tactics(_team(tk))["defense"] != base["defense"]


def test_seeded_league_calibration_unchanged():
    seed = [tx.resolve_team_tactics(_team(v))
            for v in tx.NHL_TEAM_TACTICS.values()]
    # 0.991 = coach_factor with no coach on the dummy team; the seeded
    # attack/defense product means themselves are pinned to 1.
    assert abs(st.mean(r["attack"] for r in seed) - 0.991) < 0.002
    assert abs(st.mean(r["defense"] for r in seed) - 0.991) < 0.002
    assert abs(st.mean(r["pace"] for r in seed) - 1.0) < 0.01
    assert abs(st.mean(r["shot_vol"] * r["shot_qual"] for r in seed)
               - 1.0) < 0.01
    assert abs(st.mean(r["pk"] for r in seed) - 1.0) < 0.002
    # Seeded PP product mean pinned to its pre-fix calibrated level.
    pp_prod = st.mean(r["pp"] * r["pp_shots"] for r in seed)
    assert abs(pp_prod - tx._PP_SEED_PROD) < 0.002
    assert 1.03 < pp_prod < 1.10


def test_powerplay_no_free_formation():
    prods = [s["pp"] * s["pp_shots"] for s in tx.POWERPLAY_SYSTEMS.values()]
    # Was 1.004..1.160 (shoot_first dominant in event, 1-3-1 in bulk).
    assert max(prods) / min(prods) < 1.02, prods


def test_penalty_kill_threat_is_priced():
    # Net kill value (suppression + priced shorthanded threat) is
    # near-constant across formations: threat is not free.
    import math
    nets = [s["pk"] + 0.04 * math.log(s.get("sh_threat", 1.0))
            for s in tx.PENALTY_KILL_SYSTEMS.values()]
    assert max(nets) - min(nets) < 0.01, nets


def test_legacy_even_strength_slider_ratio_neutral():
    ratios = []
    for es in ("Very Defensive", "Defensive", "Balanced",
               "Offensive", "Very Offensive"):
        r = tx.resolve_team_tactics(_team(tx.DEFAULT_TACTICS, es=es))
        ratios.append(r["attack"] / r["defense"])
    assert max(ratios) - min(ratios) < 1e-9, ratios


def test_identity_shape_preserved():
    chaos = tx.resolve_team_tactics(
        _team(tx.IDENTITY_PRESETS["chaos_pressure"]["modules"]))
    strang = tx.resolve_team_tactics(
        _team(tx.IDENTITY_PRESETS["stranglehold"]["modules"]))
    # Same ratio, opposite shapes: high-event vs low-event hockey.
    assert abs(_event_ratio(chaos) - _event_ratio(strang)) < 0.002
    assert chaos["pace"] > strang["pace"] + 0.2
    assert chaos["attack"] > strang["attack"] + 0.1
    assert chaos["defense"] > strang["defense"] + 0.1
    # Catalog orderings a coach would expect still hold.
    assert (tx.NEUTRAL_ZONE_SYSTEMS["nz_trap_131"]["defense"]
            < tx.NEUTRAL_ZONE_SYSTEMS["nz_regroup"]["defense"])
    assert (tx.DZONE_SYSTEMS["dz_box"]["defense"]
            < tx.DZONE_SYSTEMS["dz_slide_match"]["defense"])
    cycle = tx.resolve_team_tactics(
        _team(dict(tx.DEFAULT_TACTICS, ozone="oz_cycle")))
    rush = tx.resolve_team_tactics(
        _team(dict(tx.DEFAULT_TACTICS, ozone="oz_rush")))
    assert cycle["shot_qual"] > rush["shot_qual"]
    assert rush["shot_vol"] > cycle["shot_vol"]


def test_ai_seeded_variety_and_defaults():
    # AI teams keep sane variety: every category uses at least two
    # systems across the seeded league, none above 75% share.
    for cat in ES_CATS + ["pp", "pk"]:
        counts = Counter(v[cat] for v in tx.NHL_TEAM_TACTICS.values())
        assert len(counts) >= 2, (cat, counts)
        assert max(counts.values()) <= 24, (cat, counts)
    # Default identity unchanged.
    assert tx.DEFAULT_TACTICS == tx.IDENTITY_PRESETS[
        "hybrid_transition"]["modules"]


def test_a_system_plays_out_differently_against_different_opponents():
    """The goal ratio is level for everyone, but what a system gives you
    still depends on who is across: chances, tempo and how the game gets
    decided. (Nothing yet rewards the advised counter-system with a better
    ratio; see KNOWN_ISSUES.)"""
    mine = _team(META)
    trap = tx.matchup_modifiers(mine, _team(dict(
        tx.DEFAULT_TACTICS, neutral_zone="nz_trap_131", dzone="dz_box")))
    rush = tx.matchup_modifiers(mine, _team(dict(
        tx.DEFAULT_TACTICS, ozone="oz_rush",
        forecheck="forecheck_212_swarm")))
    assert trap["home_goals"] < rush["home_goals"]
    assert trap["pace"] < rush["pace"]
    assert trap["away_pressure"] != rush["away_pressure"]

