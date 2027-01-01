"""Regression tests for the second quick-fix queue batch."""
import os
import random
import sys
from datetime import date
from types import SimpleNamespace as NS

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "packaging"))

from game_classes import PlayerPosition as P  # noqa: E402


def _player(**kw):
    base = dict(id=1, full_name="Ty Return", primary_position=P.CENTER,
                is_injured=False, condition=97.0)
    base.update(kw)
    return NS(**base)


def test_long_layoff_lowers_condition_not_talent():
    import condition_system as cs
    import ir_system
    p = _player(skating=70, shooting=71, passing=72, ir_status="LTIR",
                ir_placed_date="2024-01-01", is_injured=True)
    ok, _ = ir_system.resolve_ltir_decision(NS(), p, True, date(2027, 2, 2))
    assert ok and not p.is_injured
    assert (p.skating, p.shooting, p.passing) == (70, 71, 72)
    assert cs.get_condition(p) == cs.LONG_LAYOFF_CONDITION
    assert p.games_since_return == 0
    cs.reset_game_fatigue(p)
    assert 75 < cs.get_game_energy(p) < 95


def test_layoff_never_raises_a_worn_players_condition():
    import condition_system as cs
    p = _player(condition=45.0)
    cs.return_from_long_layoff(p)
    assert p.condition == 45.0


def test_position_group_reads_real_positions():
    from player_decision import _position_group
    got = [_position_group(_player(primary_position=x)) for x in
           (P.GOALIE, P.LEFT_DEFENSE, P.RIGHT_DEFENSE, P.CENTER, P.LEFT_WING)]
    assert got == ["G", "D", "D", "F", "F"]


def test_one_position_session_per_game_day():
    import position_training as pt
    p = _player(age=22, hockey_iq=70, position_familiarity={})
    first, gain = pt.train_position(p, "LW", on_date=date(2026, 10, 1))
    again, none = pt.train_position(p, "LW", on_date=date(2026, 10, 1))
    later, more = pt.train_position(p, "LW", on_date=date(2026, 10, 2))
    assert gain > 0 and none == 0 and again == first
    assert more > 0 and later > first


def test_overtime_momentum_clock_starts_at_zero():
    import momentum
    assert momentum._elapsed(NS(period=4, clock=300.0,
                                is_playoff=False)) == 3600
    assert momentum._elapsed(NS(period=4, clock=1200.0,
                                is_playoff=True)) == 3600
    assert momentum._elapsed(NS(period=2, clock=600.0)) == 1800


def test_drawn_fight_has_no_winner(monkeypatch):
    import physicality
    monkeypatch.setattr(physicality.random, "random", lambda: 0.01)
    a = _player(strength=60, aggressiveness=60, determination=60)
    b = _player(strength=60, aggressiveness=60, determination=60)
    assert physicality.fight_outcome(a, b) == (None, None, "draw")


def test_junior_honour_never_lowers_reputation():
    import prospect_accolades as pa
    p = _player(reputation=pa.PROSPECT_REP_CAP + 20)
    pa._bump_rep(p, 3)
    assert p.reputation == pa.PROSPECT_REP_CAP + 20


def test_late_lead_reaction_only_for_the_go_ahead_goal():
    from arena_atmosphere import live_crowd_update

    def mood(home, away):
        s = {"energy": 50.0, "mood": 30.0}
        live_crowd_update(s, False, home, away, period=3)
        return s["mood"]
    assert mood(2, 3) < mood(2, 4)


def test_only_dressed_players_get_hurt_in_a_game():
    import injury_data
    roster = [_player(id=i, age=26) for i in range(23)]
    lineup = {f"s{i}": p for i, p in enumerate(roster[:20])}
    random.seed(4)
    hurt = {injury_data.roll_general_injury(
        NS(roster=roster, lineup=lineup), base_prob=1.0)[0].id
        for _ in range(400)}
    assert hurt and max(hurt) < 20
    hurt = {injury_data.roll_general_injury(
        NS(roster=roster, lineup={}), base_prob=1.0)[0].id
        for _ in range(400)}
    assert max(hurt) >= 20


def test_summer_program_counts_from_the_day_it_was_set():
    from offseason_programs import MAX_WEEKS, _weeks_owed
    late = {"season_year": 2027, "assigned": "2027-08-25", "weeks_done": 0}
    full = {"season_year": 2027, "assigned": "2027-07-01", "weeks_done": 0}
    after = {"season_year": 2027, "assigned": "2027-09-02", "weeks_done": 0}
    assert _weeks_owed(late, date(2027, 9, 10)) == 2
    assert _weeks_owed(full, date(2027, 9, 10)) == MAX_WEEKS
    assert _weeks_owed(after, date(2027, 9, 10)) == 0


@pytest.mark.parametrize("home,away,star,want", [
    (2, 3, "Home Club", "2-3 L"), (4, 1, "Home Club", "4-1 W"),
    (2, 3, "Away Club", "3-2 W")])
def test_first_star_moment_has_the_real_result(home, away, star, want):
    import stars
    p = _player(career_moments=[])
    stars._record_first_star_moment(
        p, {"team_name": star}, {"home_score": home, "away_score": away},
        NS(team_name="Home Club"), NS(team_name="Away Club"),
        date(2026, 11, 1))
    assert want in p.career_moments[0]["detail"]


def test_rumour_codes_tell_new_york_clubs_apart():
    from media_rumors import _team_code
    codes = {_team_code(NS(team_name=n, city="New York")) for n in
             ("New York Rangers", "New York Islanders", "New Jersey Devils")}
    assert len(codes) == 3


def test_staff_morale_keeps_an_outside_change(monkeypatch):
    import staff_morale as sm
    coach = NS(morale=20, _morale_float=80.0, full_name="Al Coach")
    monkeypatch.setattr(sm, "_staff_list", lambda team: [coach])
    monkeypatch.setattr(sm, "morale_target", lambda *a: 20.0)
    sm.staff_morale_tick(NS(team_name="Club"))
    assert coach.morale == 20


def test_ring_returns_the_key_that_matched():
    from native_ui.widgets.visualizer_qt import authoritative_ring_pid
    snap = {"puck_mode": "carrier", "puck_carrier": 7}
    assert authoritative_ring_pid(dict(snap, positions={7: 1})) == 7
    assert authoritative_ring_pid(dict(snap, positions={"7": 1})) == "7"
    assert authoritative_ring_pid(dict(snap, positions={8: 1})) is None


def test_story_arcs_follow_a_player_to_the_farm(monkeypatch):
    import story_arcs
    kid = _player(id=44)
    team = NS(roster=[], ahl_roster=[kid], prospects=[])
    monkeypatch.setattr(story_arcs, "_iter_teams", lambda app: [team])
    assert story_arcs._find_player(None, 44) == (kid, team)


def test_matchup_edge_reads_nested_lineups():
    from matchups import line_players
    a, b, c = (_player(id=i) for i in range(3))
    team = NS(lineup={"Forwards": [[a, b, c]], "Defense": []})
    assert len(line_players(team, "F", 1)) == 3


def test_release_guard():
    from check_release_ref import problem
    live = "refs/heads/native-ui"
    assert problem(live, "1.2.3", "aaa", "") == ""
    assert problem(live, "1.2.3", "aaa", "aaa") == ""       # re-run
    assert "bump VERSION" in problem(live, "1.2.3", "aaa", "bbb")
    assert "native-ui only" in problem("refs/heads/x", "1.2.3", "aaa", "")


# --- multiplayer fantasy draft --------------------------------------------

class _Draft:
    """Three clubs: the host's, a friend's and the computer's."""

    def __init__(self, order):
        self.user_team = NS(team_name="Host", is_user_team=True)
        self.clubs = {"Host": self.user_team,
                      "Friend": NS(team_name="Friend",
                                   is_human_managed=True),
                      "AI": NS(team_name="AI")}
        self.order, self.made = order, []
        self.all_players = [_player(id=i) for i in range(len(order) + 2)]

    def is_draft_complete(self):
        return len(self.made) >= len(self.order)

    def get_current_pick(self):
        if self.is_draft_complete():
            return None
        return NS(team=self.clubs[self.order[len(self.made)]])

    def get_available_players(self):
        return self.all_players[len(self.made):]

    def make_ai_pick(self, team):
        assert team.team_name != "Friend", "the computer picked for a friend"
        return self.get_available_players()[0]

    def pick_legality(self, team, player):
        return True, ""

    def make_pick(self, player, enforce_legality=False):
        self.made.append((self.order[len(self.made)], player.id))
        return True

    def assign_drafted_player(self, team, player):
        pass


def test_computer_never_drafts_for_a_friend(monkeypatch):
    from native_ui.screens import fantasy_draft as fd
    mgr = _Draft(["AI", "Friend", "AI", "Host", "AI"])
    monkeypatch.setattr(fd, "_get_manager", lambda *a, **k: (mgr, None))
    monkeypatch.setattr(fd, "_complete_draft", lambda *a: None)
    fd.advance_fantasy_draft(None)
    assert [t for t, _ in mgr.made] == ["AI"]
    assert "another player" in fd.advance_fantasy_draft(None, step=True)
    fd.advance_fantasy_draft(None, whole=True)
    assert len(mgr.made) == 1                       # still waiting
    assert fd.make_fantasy_pick(None, 3) == ""      # the host enters it
    assert mgr.made[-1] == ("Friend", 3)
    fd.advance_fantasy_draft(None)
    assert [t for t, _ in mgr.made] == ["AI", "Friend", "AI"]
