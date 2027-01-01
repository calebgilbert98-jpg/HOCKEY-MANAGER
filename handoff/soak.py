import sys,os,io,random,contextlib,time,resource,tempfile,traceback,json
tree,seed,until=sys.argv[1],int(sys.argv[2]),sys.argv[3]
sys.path.insert(0,tree); os.chdir(tree); os.environ['HOME']=tempfile.mkdtemp()
from collections import Counter
log=open(sys.argv[4],'a',buffering=1); buf=open(sys.argv[4]+'.game','w')
with contextlib.redirect_stdout(buf):
    random.seed(seed)
    from game_manager import GameManager
    import save_load_system as S, draft_night as dn
    gm=GameManager(); gm._headless_sim=True; gm._bulk_simming=True
    gm.apply_startup_settings({'database_size':'Default','fantasy_draft':True,'fog_of_war':True,'user_league':'NHL','gm_name':'Soak','playoff_format':'divisional'})
    gm.set_user_team("Carolina Hurricanes"); gm.setup_new_game(); gm.conduct_fantasy_draft()
    picks={}
    o=dn.conduct_entry_draft
    def w(*a,**k):
        r=o(*a,**k)
        if r: picks[gm.league.season_year]=[x[2] for x in r]
        return r
    dn.conduct_entry_draft=w
lg=gm.league; last=None; stuck=0; t=time.process_time()
def snap(tag):
    own={}
    for tm in lg.teams:
        for b in('roster','ahl_roster','prospects'):
            for p in getattr(tm,b,None) or []: own[p.id]=b
    for p in lg.free_agents: own.setdefault(p.id,'FA')
    nhl=[tm for tm in lg.teams if tm.league_name=='National Hockey League']
    ov=[p.overall_rating() for tm in nhl for p in tm.roster]
    with contextlib.redirect_stdout(buf): blob=len(S.encode_save_bytes(S.GameSaveManager(gm).create_save_data()))
    d={'tag':tag,'date':str(gm.current_date),'cpu_min':round((time.process_time()-t)/60,1),'rss_mb':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss//1024,'save_mb':round(blob/1e6,2),
     'fa':len(lg.free_agents),'board':len(lg.draft_prospects),'board_year':getattr(lg,'draft_prospects_year',None),'world':len(getattr(lg,'prospect_world_pool',[]) or []),'undrafted':len(getattr(lg,'undrafted_pool',[]) or []),
     'roster':[min(len(x.roster) for x in nhl),max(len(x.roster) for x in nhl)],'ovr85+':sum(x>=85 for x in ov),'ovr80+':sum(x>=80 for x in ov),'mean':round(sum(ov)/len(ov),1),
     'draftees':{y:dict(Counter(own.get(p.id,'gone') for p in ps)) for y,ps in picks.items()},'conducted':getattr(lg,'draft_conducted_years',None),
     'gen':[(p.full_name,p.overall_rating()) for p in lg.draft_prospects if getattr(p,'generational',False)]}
    log.write(json.dumps(d)+'\n')
snap('start'); m=None
while str(gm.current_date)<until:
    try:
        with contextlib.redirect_stdout(buf): gm.simulate_day()
    except Exception: log.write('EXC '+str(gm.current_date)+traceback.format_exc()[-900:]+'\n'); stuck+=1
    if gm.current_date==last:
        stuck+=1
        if stuck>12:
            with contextlib.redirect_stdout(buf): b=gm.get_continue_state()
            log.write('STUCK '+str(gm.current_date)+' '+str([(x.get('id'),x.get('title')) for x in b[1]])+'\n'); break
    else: stuck=0
    last=gm.current_date
    if (last.year,last.month)!=m: m=(last.year,last.month); snap('month')
snap('end')
