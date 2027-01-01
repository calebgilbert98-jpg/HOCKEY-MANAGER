import sys
tree,seed=sys.argv[1],sys.argv[2]
s=open('/home/claude/work/rook2.py').read().split("lg=gm.league;")[0].replace('/home/claude/soaktree',tree).replace('/home/claude/v102',tree).replace('random.seed(51001)',f'random.seed({seed})'); exec(s)
while str(gm.current_date)[:10]<'2026-12-08':
    with contextlib.redirect_stdout(buf): gm.simulate_day()
r=[x for x in gm.game_results if not x.get('preseason')]; g=[x['home_score']+x['away_score'] for x in r]
import statistics as st
pts={n:v.get('Points',0)/max(1,v.get('W',0)+v.get('L',0)+v.get('OTL',0)) for n,v in gm.league.standings.items()}
v=[x for x in pts.values() if x]
print(tree.split('/')[-1],seed,'games',len(r),'goals/team/game',round(st.mean(g)/2,3),'spread of points/game',round(st.pstdev(v),3),'trades',len(getattr(gm,'trade_history',[]) or []),flush=True)
