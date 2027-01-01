"""Quick-fix queue, batch 21: single-file rows."""
from datetime import date
from types import SimpleNamespace as NS

import pytest

import game_classes as gc


def _man(**kw):
    p = gc.Player("Ty", "Pell", 24, "Canada", gc.PlayerPosition.CENTER)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def test_cross_checks_cost_the_scouts_a_week(monkeypatch):
    import scout_synthesis as ss
    team = gc.Team("Northside", city="N", division="D", conference="C")
    monkeypatch.setattr(ss, "_scouts", lambda t: [1, 2])
    asked = []
    monkeypatch.setattr(ss, "cross_check", lambda *a, **k: asked.append(
        k["limit"]) or {"filed": 2, "players": ["A", "B"]})
    first = ss.ask_for_cross_checks(team, [1], date_str="2026-11-01")
    again = ss.ask_for_cross_checks(team, [1], date_str="2026-11-04")
    later = ss.ask_for_cross_checks(team, [1], date_str="2026-11-08")
    assert (first["filed"], again["wait"], later["filed"]) == (2, 4, 2)
    assert asked == [4, 4]


def test_overtime_clock_outside_the_playoffs():
    from drama_events import _clock
    sim = NS(time=3700.0, period=4, is_playoff=False)
    assert _clock(sim) == 200.0
    sim.is_playoff = True
    assert _clock(sim) == 1100.0


def test_grade_ladder_knows_every_grade():
    import ai_gm_identity as ident
    from ai_extension_planning import _GRADE_LADDER
    assert [g for g in _GRADE_LADDER if g not in ident.POTENTIAL_ORDER] == []


def test_ticket_preview_matches_the_books():
    import club_finances as cf
    team = gc.Team("Northside", city="N", division="D", conference="C")
    fin = cf.ensure_finances(team)
    fill, fans, gate, conc = cf.preview_home_game(team, fin, 100.0, 1.0)
    assert fans == int(fin["capacity"] * fill)
    assert gate == int(fans * 100.0 * (1 - cf._POOL_SHARE))
    assert conc == int(fans * cf._CONC_BASE_SPEND * cf._CONC_MARGIN)


def test_career_leaders_include_men_without_an_nhl_spot():
    from native_ui.screens.history import _league_players
    a, b, c = _man(), _man(), _man()
    league = NS(teams=[NS(roster=[a], ahl_roster=[b])], free_agents=[c, a])
    got = _league_players(NS(league=league))
    assert {id(p) for p in got} == {id(a), id(b), id(c)} and len(got) == 3


def test_a_clients_injured_reserve_move_goes_to_the_host(monkeypatch):
    import ir_system as irs
    from game_manager_mp import MultiplayerMixin as Mixin
    p = _man()
    gm = NS(current_date=date(2026, 11, 1), _mp_team_player=lambda t, i: p)
    monkeypatch.setattr(irs, "place_on_ltir", lambda t, q, d: (True, ""))
    ok, text = Mixin._mp_injured_reserve(
        gm, {"player_id": p.id, "move": "LTIR"}, None, None)
    assert ok and text == f"{p.full_name} placed on LTIR."
    assert not Mixin._mp_injured_reserve(
        gm, {"player_id": p.id, "move": "x"}, None, None)[0]


def test_farm_morale_stays_a_whole_number():
    from ahl_system import _bump_morale
    p = _man(morale=70)
    _bump_morale(p, 3.4)
    assert p.morale == 73 and isinstance(p.morale, int)


def test_old_buyouts_run_their_real_course():
    import real_cap_data as rcd
    buf = gc.Team("Buffalo Sabres", city="Buffalo", division="D",
                  conference="C")
    bos = gc.Team("Boston Bruins", city="Boston", division="D",
                  conference="C")
    league = NS(teams=[buf, bos])
    rcd.seed_real_dead_cap(league)
    rcd.expire_seeded_dead_cap(league, 2027)
    assert rcd.seeded_dead_cap_total(buf) == 2_444_000
    assert rcd.seeded_dead_cap_total(bos) == 0
    rcd.expire_seeded_dead_cap(league, 2029)
    assert rcd.seeded_dead_cap_total(buf) == 2_444_000
    rcd.expire_seeded_dead_cap(league, 2030)
    assert rcd.seeded_dead_cap_total(buf) == 0
    assert not buf.real_dead_cap_seeded


def test_sealed_ratings_are_found_however_deep():
    import fog_integrity as fi
    d = NS(offer_details={"a": [{"true_overall": 88, "salary": 1}]},
           target_player=None, decision_type="trade")
    assert "a[0].true_overall" in fi.audit_decision_log([d])[0]
    fi.stamp_decision(d)
    assert d.offer_details == {"a": [{"salary": 1}]}
    assert fi.audit_decision_log([d]) == []


def test_archetypes_do_not_change_the_overall():
    import random
    from generation_diversity import ARCHETYPE_WEIGHTS, shape_archetype
    random.seed(4)
    for kind in ARCHETYPE_WEIGHTS["F"]:
        for _ in range(10):
            p = _man()
            was = p.overall_rating()
            shape_archetype(p, kind)
            assert abs(p.overall_rating() - was) <= 1, kind


def test_yearly_growth_leaves_maxed_skills_alone():
    p = _man()
    attrs = p._ovr_attributes()
    for a in attrs:
        setattr(p, a, 80)
    setattr(p, attrs[0], 60)
    for _ in range(18):
        p._change_random_attribute(1, 80)
    assert all(getattr(p, a) == 80 for a in attrs[1:])


def test_fired_coach_is_matched_by_club(monkeypatch):
    import sys
    import story_arcs
    gone = {"name": "Al Roe", "reason": "fired", "date": "2026-12-01"}
    monkeypatch.setitem(sys.modules, "dressing_room", NS(
        COACH_CAROUSEL=[{**gone, "club": "Boston Bruins"}]))
    opened = date(2026, 11, 1)
    find = story_arcs._carousel_fired_date
    assert find("Al Roe", "Boston Bruins", opened) == date(2026, 12, 1)
    assert find("Al Roe", "Dallas Stars", opened) is None


def test_matchup_verdict_speaks_to_the_reader():
    import matchups
    home, away = NS(), NS()
    row = {"hd": 5, "hd_a": 0, "gf": 1, "ga": 0}
    assert matchups._verdict(1, 2, row).startswith("your 1 is owning")
    sim = NS(home_team=home, away_team=away)
    table = matchups._table(sim)
    table[(1, 2)] = row
    assert matchups.report(sim, away)[0]["verdict"].startswith(
        "their 1 is eating your 2")


def test_a_promoted_host_keeps_the_leagues_id():
    from multiplayer.acting_host import promotion_plan
    plan = promotion_plan(None, "Ours", known_lineage="abc")
    assert plan["lineage_id"] == "abc"


def test_a_captains_icon_club_is_where_he_won():
    import captaincy_growth as cg
    p = _man(captaincy="C", team_name="Boston Bruins",
             captain_tenure_years=12, leadership=99)
    cg.cup_captain_rep_bonus(p, True, 2026)
    cg.cup_captain_rep_bonus(p, True, 2027)
    p.team_name = "Dallas Stars"
    assert cg.stamp_legendary_captain(p, "Dallas Stars", 2030)
    assert p.icon_team == "Boston Bruins"


def test_star_names_are_blocked_and_common_ones_are_not():
    from name_safety import is_blocked_surname
    assert is_blocked_surname("Tkachuk") and is_blocked_surname("McDavid")
    assert not is_blocked_surname("Price") and not is_blocked_surname("Stone")


def test_failed_import_gives_the_running_career_back():
    import csv_roster_importer as imp

    class GM:
        def __init__(self):
            self.league, self.user_team = "old", "mine"
            self.news_log = ["a"]

        def set_user_team(self, name):
            self.user_team = name

        def setup_new_game(self):
            self.news_log.append("b")
            raise RuntimeError("no")
    gm = GM()
    with pytest.raises(RuntimeError):
        imp.attach_imported_league(gm, "new", "x")
    assert (gm.league, gm.user_team, gm.news_log) == ("old", "mine", ["a"])


def test_ot_winner_in_the_playoffs_and_not_in_a_shootout():
    from stars import _ot_scorer_id
    p = _man()
    goal = {"event": "Goal", "period": 5, "player": p}
    assert _ot_scorer_id({"notable_events": [goal]}) == p.id
    assert _ot_scorer_id({"notable_events": [goal], "shootout": True}) is None


def test_old_lady_byng_wins_are_recognised():
    from accolades import bank_accolade, has_accolade
    p = _man(career_accolades=[{"award": "lady_byng", "year": "2027-28"}])
    assert has_accolade(p, "byng", "2027-28")
    assert not bank_accolade(p, "byng", "2027-28")


def test_next_game_and_rest_from_the_index():
    import condition_system as cs
    sched = [{"date": date(2026, 11, d), "home_team": h, "away_team": a}
             for d, h, a in ((9, "A", "B"), (3, "B", "A"), (5, "C", "B"))]
    assert cs.rest_days_after(sched, "A", date(2026, 11, 3)) == 5
    assert cs.rest_days_after(sched, "B", date(2026, 11, 3)) == 1
    assert cs.rest_days_after(sched, "C", date(2026, 11, 5)) == 3
    sched.append({"date": date(2026, 11, 7), "home_team": "C",
                  "away_team": "A"})
    assert cs.rest_days_after(sched, "C", date(2026, 11, 5)) == 1


def test_bonds_are_by_player_not_by_name():
    import international as intl
    a, b, namesake = _man(), _man(), _man()
    intl._add_bond(a, b, "Worlds")
    assert intl.intl_bond(a, b) == 2 and intl.intl_bond(a, namesake) == 0
    a.intl_bonds = {b.full_name: 4}     # an older save
    intl._add_bond(a, b, "Worlds")
    assert intl.intl_bond(a, b) == 6


def test_trade_stances_go_by_points_per_game():
    import trade_storylines as ts
    league = NS(standings={
        "A": {"Points": 10, "Wins": 5, "Losses": 5, "OTL": 0},
        "B": {"Points": 9, "Wins": 4, "Losses": 1, "OTL": 1}}, teams=[])
    assert [r[0] for r in ts._standings_rows(NS(league=league))] == ["B", "A"]


def test_free_number_is_none_when_all_are_worn():
    from save_repair import _free_number
    assert _free_number({n: 1 for n in range(1, 100)}, set()) is None
    assert _free_number({2: 1}, {3}) == 4


def test_async_trades_keep_their_sides_apart():
    from multiplayer.async_bridge import _sends
    pay = {"give": ["1"], "get": ["2"], "give_picks": ["x"]}
    assert _sends(pay, "give") == {"player:1", "pick:x"}
    assert _sends(pay, "get") == {"player:2"}


def test_names_match_as_whole_words():
    from native_ui.widgets.name_actions import _own_words
    assert _own_words("Al Roe", "C · Al Roe (BOS)")
    assert not _own_words("Al Roe", "Cal Roeder")


def test_camp_rosters_load_without_a_warning():
    import save_repair as sr
    got = []
    r = NS(fix=lambda *a, **k: None, remove_from=lambda *a, **k: None,
           warn=lambda code, *a: got.append(code))
    team = NS(team_name="A", league_name="National Hockey League",
              roster=[], ahl_roster=[], prospects=[])
    keep = sr.contract_counts
    sr.contract_counts = lambda t: {"spc": 40, "active": 28}
    try:
        sr._repair_team(r, team, NS(current_date=date(2026, 9, 10)))
        assert "over_active_roster" not in got
        sr._repair_team(r, team, NS(current_date=date(2026, 11, 10)))
        assert "over_active_roster" in got
    finally:
        sr.contract_counts = keep
