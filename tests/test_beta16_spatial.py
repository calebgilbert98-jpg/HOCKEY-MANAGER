import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from spatial_hockey_engine import SpatialHockeySim

class P:
    def __init__(self,i,pos,ovr=78):
        self.id=i; self.primary_position=pos; self.full_name=f"P{i}"
        self.overall=ovr; self.skating=ovr; self.shooting=ovr
        self.defense=ovr; self.puck_control=ovr; self.faceoffs=ovr
        self.goaltending=ovr; self.jersey_number=i%90+1
class T:
    def __init__(self,name,base):
        self.team_name=name; self.roster=[]; self.lineup={}
        i=base
        for ln in range(1,5):
            for role in ("LW","C","RW"):
                p=P(i,role,84-ln*2); i+=1; self.roster.append(p)
                self.lineup[f"F{ln}_{role}"]=p
        for ln in range(1,4):
            for role,key in (("LD",f"D{ln}_L"),("RD",f"D{ln}_R")):
                p=P(i,role,82-ln*2); i+=1; self.roster.append(p)
                self.lineup[key]=p
        g=P(i,"G",85); self.roster.append(g); self.lineup["G1"]=g

def mk(seed=1):
    return SpatialHockeySim(T("Home",0),T("Away",100),seed=seed,record_stats=False)

def test_spacing_not_bees():
    sim=mk(7)
    for _ in range(3000): sim.step(0.1)
    assert sim.mean_nn_spacing()>10, sim.mean_nn_spacing()
    assert sim.clustering()<0.35, sim.clustering()

def test_lanes_held():
    sim=mk(3)
    lw=[a for a in sim.agents if a.role=="LW" and a.side=="home"]
    rw=[a for a in sim.agents if a.role=="RW" and a.side=="home"]
    for _ in range(2000): sim.step(0.1)
    # anchors keep LW left of RW on average (lane discipline)
    assert sum(a.y for a in lw)/len(lw) > sum(a.y for a in rw)/len(rw)-30

def test_coaching_line_change():
    sim=mk(5)
    for _ in range(200): sim.step(0.1)
    sim.set_line("home",f_line=3)
    on=[a for a in sim.on_ice("home") if a.role in ("LW","C","RW")]
    assert on and all(a.line==3 for a in on), [(a.role,a.line) for a in on]
    assert sim.call_timeout("home") and not sim.call_timeout("home")
    sim.pull_goalie("home",True)
    assert not sim.goalies["home"].on_ice
    assert len(sim.on_ice("home"))==6

def test_full_game_distributions():
    sim=mk(11); r=sim.run_game()
    assert r["shots"]["home"]+r["shots"]["away"]>=18, r
    assert r["scores"]["home"]!=r["scores"]["away"]
    assert 0.35<r["zone_time"]["neutral"]+r["zone_time"]["home"]<0.95

def test_determinism():
    a=mk(21).run_game(); b=mk(21).run_game()
    assert a["scores"]==b["scores"] and a["shots"]==b["shots"]

if __name__=="__main__":
    for n,f in sorted(globals().items()):
        if n.startswith("test_"): f(); print("PASS",n)
