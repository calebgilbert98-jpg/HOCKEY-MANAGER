"""The trade block, deadline, season flow and market pages show people."""
import os
from types import SimpleNamespace as NS

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class _Man(NS):
    def overall_rating(self):
        return self.ovr

    __hash__ = object.__hash__


def _man(pid, name, pos="C", ovr=80, asked=False):
    return _Man(id=pid, full_name=name, age=27, ovr=ovr,
                primary_position=NS(value=pos), transfer_requested=asked,
                contract=NS(salary=2_000_000, years_remaining=1))


def _game(monkeypatch):
    import trade_market as tm
    from native_ui.screens import trade_block as tb
    mine, his = _man(1, "Our Man"), _man(2, "Their Man", asked=True)
    us = NS(team_name="Us", league_name="NHL", roster=[mine],
            trade_block=[mine], ahl_roster=[], prospects=[])
    them = NS(team_name="Them", league_name="NHL", roster=[his],
              trade_block=[], ahl_roster=[], prospects=[])
    league = NS(teams=[us, them], trade_blocks={}, trade_market={
        "listings": []})
    game = NS(user_team=us, league=league, trade_block=[mine])
    monkeypatch.setattr(tb, "_user_team", lambda g: us)
    monkeypatch.setattr(tb, "_user_league", lambda g: league)
    monkeypatch.setattr(tm, "resolve_player", lambda lg, pid: {
        1: (mine, us), 2: (his, them)}.get(pid, (None, None)))
    monkeypatch.setattr(tb, "_seen_overall", lambda g, p: p.ovr)
    return game, league, tb


def test_other_clubs_men_are_listed_with_the_reason(monkeypatch):
    game, league, tb = _game(monkeypatch)
    league.trade_market["listings"] = [
        {"seller": "Them", "player_id": 2, "status": "open",
         "source": "seller_list", "bids": [{"team": "X"}, {"team": "X"}]},
        {"seller": "Us", "player_id": 1, "status": "open",
         "source": "user_block"}]
    rows = tb._others_blocks(game)
    assert [r["player"] for r in rows] == ["Their Man"]
    words, tone = tb._why_listed(rows[0])
    assert words == "He has asked to leave. 1 club asking"
    assert tone == "danger"
    league.trade_market["listings"][0]["status"] = "traded"
    assert tb._others_blocks(game) == []
    league.trade_blocks = {"Them": [2]}
    assert len(tb._others_blocks(game)) == 1


def test_calls_about_your_men_and_turning_one_away(monkeypatch):
    game, league, tb = _game(monkeypatch)
    league.trade_market["listings"] = [
        {"seller": "Us", "player_id": 1, "status": "open",
         "source": "user_block",
         "ai_interest": [{"team": "Team(Them)", "status": "Open"}],
         "bids": [{"team": "Others", "round": 0, "status": "counter"}]}]
    rows = tb._my_interest(game)
    assert [(r["player"], r["team"], r["bid"]) for r in rows] == [
        ("Our Man", "Them", False), ("Our Man", "Others", True)]
    tb._decline_interest(game, "Our Man", "Them", "1")
    assert [r["team"] for r in tb._my_interest(game)] == ["Others"]


def test_the_market_by_position():
    from native_ui.screens.free_agents import _market_data
    rows = [{"pos_short": "C", "overall": o, "ask": a, "fa_type": "UFA"}
            for o, a in ((60, 900), (70, 3000), (66, 800))]
    d = _market_data(rows)
    assert [r["overall"] for r in d["groups"]["C"]] == [70, 66, 60]
    assert d["cheap"][0]["ask"] == 800
    assert (d["total"], d["ufa"], d["rfa"]) == (3, 3, 0)
