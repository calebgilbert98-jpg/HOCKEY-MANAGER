"""MP integrity: AI trade market must never act for human-claimed clubs."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from types import SimpleNamespace
import trade_market as tm

def _team(name, human=False, user=False):
    return SimpleNamespace(team_name=name, is_human_managed=human,
                           is_user_team=user, roster=[])

def test_human_managed_detection():
    assert tm._human_managed(_team("Edmonton Oilers", human=True))
    assert tm._human_managed(_team("Boston Bruins", user=True))
    assert not tm._human_managed(_team("Seattle Kraken"))

def test_execute_market_deal_refuses_human_party():
    edm = _team("Edmonton Oilers", human=True)
    sea = _team("Seattle Kraken")
    player = SimpleNamespace(full_name="Samuel Kelly")
    assert tm._execute_market_deal(None, None, {}, player, sea, edm, [], None) is False
    assert tm._execute_market_deal(None, None, {}, player, edm, sea, [], None) is False
