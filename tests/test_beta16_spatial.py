import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from spatial_fixtures import P, T  # noqa: F401
from spatial_hockey_engine import SpatialHockeySim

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
    left=[]; right=[]
    for _ in range(2000):
        sim.step(0.1)
        left+=[a.y*sim._dir("home") for a in lw if a.on_ice]
        right+=[a.y*sim._dir("home") for a in rw if a.on_ice]
    l,r=sum(left)/len(left),sum(right)/len(right)
    print("LW",l,"RW",r)
    assert l*r<0 and abs(l-r)>10, (l,r)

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
