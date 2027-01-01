"""Goalies tab/card: plain-string G must read as goalie."""
import os,sys
sys.path.insert(0,os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from types import SimpleNamespace as NS
def main():
    from native_ui.screens.stats import _is_goalie,_leader_row
    from native_ui.screens.player_profile import _is_goalie as pig
    for pos,exp in [('G',True),('GOALIE',True),('Goalie',True),('C',False),('LD',False)]:
        p=NS(primary_position=pos,full_name='X',age=25,stats=NS(games_played=10,goals=0,assists=0,plus_minus=0,penalties_in_minutes=0,shots=0,wins=6,losses=3,save_percentage=.92,goals_against_avg=2.5,shutouts=1,shots_against=300))
        assert _is_goalie(p)==exp,(pos,_is_goalie(p)); assert pig(p)==exp
        if exp:
            r=_leader_row(p,'BOS'); assert r['sv_pct']==.92 and r['gaa']==2.5 and r['w']==6,r
    print('goalies tab position OK')


def test_everything():
    assert not main()


if __name__=='__main__': main()
