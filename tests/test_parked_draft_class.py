"""The user's parked draft keeps its class and gets finalized."""
import os
import random
import sys
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import draft_generator as dg  # noqa: E402
import draft_night as dn  # noqa: E402
import game_manager as gm  # noqa: E402


def _setup(id_type):
    random.seed(5)
    club = NS(team_name="Club", roster=[], ahl_roster=[], prospects=[],
              league_name="National Hockey League")
    lg = NS(teams=[club], free_agents=[], undrafted_pool=[],
            draft_reentries=[], season_year=2027, revolutionary_state={},
            prospect_world_pool=[], draft_prospects_year=2027,
            draft_prospects=dg.generate_draft_class(336, draft_year=2027),
            draft_held_years=[2027], draft_conducted_years=[])
    s = dn.EntryDraftSession()
    s.year = 2027
    s.slots = [{"overall": i, "round": 1, "owner": "Club", "pick_id": None}
               for i in range(1, 11)]
    lg.entry_draft_session = s

    class App:
        _deal_due_draft_class = gm.GameManager._deal_due_draft_class
        _deal_next_draft_class = gm.GameManager._deal_next_draft_class
        league = lg

        def get_settings(self):
            return {}

    def pick_all():
        for i in range(1, 11):
            p = lg.draft_prospects.pop(0)
            s.record_pick(i, "Club", id_type(p.id))
            s.current_pick = i
            club.prospects.append(p)
    return lg, App(), pick_all


@pytest.mark.parametrize("id_type", [int, str])
def test_parked_class_survives_rollover_then_next_is_dealt(id_type):
    lg, app, pick_all = _setup(id_type)
    scouted = list(lg.draft_prospects)
    assert app._deal_due_draft_class(rollover=True) is False
    assert lg.draft_prospects == scouted
    assert app._deal_due_draft_class() is False
    pick_all()
    assert app._deal_due_draft_class() is True
    assert lg.draft_conducted_years == [2027]
    assert lg.draft_prospects_year == 2028
    assert lg.undrafted_pool == [] and lg.draft_reentries == []
    assert all(dg.is_draft_eligible(p.birth_date, p.nationality, 2028)
               for p in lg.draft_prospects)
    drafted = {p.id for p in lg.teams[0].prospects}
    ids = [p.id for p in lg.draft_prospects + lg.prospect_world_pool
           + lg.free_agents]
    assert len(ids) == len(set(ids)) and not drafted & set(ids)
    assert app._deal_due_draft_class() is False


def test_opening_season_board_is_not_dealt_over():
    lg, app, _ = _setup(int)
    lg.season_year, lg.draft_held_years = 2026, []
    lg.draft_prospects_year = None
    board = list(lg.draft_prospects)
    assert app._deal_due_draft_class() is False
    assert lg.draft_prospects == board


def test_draft_rights_use_draft_day_age():
    from game_classes import League
    p = dg.create_prospect(age=18, nationality="Canada", draft_year=2027)
    p.junior_league = "OHL"
    p.age = 19
    League("L").stamp_draft_rights(p, "Club", 2027)
    assert p.rights_expiry_year == 2031
