"""NHL14-tool parity: queue, Assistant GM, board/needs in status."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def test_queue_assistant_board():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    # Reuse E2E setup helpers by importing test module functions if present;
    # otherwise build manager directly with synthetic teams/players.
    from fantasy_draft import FantasyDraftManager
    from game_classes import Team, Player, PlayerPosition as Position
    teams=[]
    for i in range(4):
        t=Team(f"Team {i}", "City", "Div", "Conf"); teams.append(t)
    players=[]
    for i in range(200):
        pos=[Position.CENTER,Position.LEFT_DEFENSE,Position.GOALIE][i%3]
        p=Player(f"P{i}", "X", 20+i%15, pos)
        p.id=f"p{i}"; p.overall=90-i//10
        players.append(p)
    mgr=FantasyDraftManager(teams, players)
    mgr.draft_started=True; mgr.user_team=teams[0]
    avail=mgr.get_available_players()
    assert mgr.queue_add(avail[5].id) and mgr.queue_add(avail[2].id)
    assert not mgr.queue_add(avail[5].id)  # dupe
    mgr.queue_move(avail[2].id,-1)
    assert mgr.queue_players()[0].id==avail[2].id
    recs=mgr.assistant_recommendations(teams[0],5)
    assert len(recs)==5 and all(r[2] for r in recs)
    # journal round-trip queue
    st=mgr.to_state_dict(lambda p: {"id":p.id})
    assert st["user_queue"]==mgr.user_queue
    # Caleb correction: timer/live rounds are draft-room defaults,
    # not startup; only GM difficulty is startup.
    assert mgr.room_live_rounds==23 and mgr.room_timer_seconds==0
    assert st["room_live_rounds"]==23 and st["gm_difficulty"]=="Normal"
    from draft_engine import weighted_top_choice
    import random
    scored=[(90,"best"),(89,"close")]
    elite=[weighted_top_choice(scored,rng=random.Random(i),temp_scale=0.30) for i in range(50)]
    easy=[weighted_top_choice(scored,rng=random.Random(i),temp_scale=1.8) for i in range(50)]
    assert elite.count("best")>easy.count("best")
    # projected lines update live every pick
    mgr.make_pick(mgr.get_available_players()[0])
    pr=mgr.projected_lines(mgr.draft_picks[0].team)
    assert pr["picks"]==1 and pr["roster"]
    assert set(pr["lines"])>={"F1","F4","D1","D3","G","PP1","PP2","PK1","PK2"}
    # adversarial: traded future ownership rides journal; assign dedupes
    mgr.draft_picks[-1].team=teams[1]
    st2=mgr.to_state_dict(lambda p: {"id":p.id})
    assert st2["pick_owners"][-1]==teams[1].team_name
    pl=mgr.get_available_players()[0]
    mgr.assign_drafted_player(teams[0],pl); mgr.assign_drafted_player(teams[0],pl)
    assert sum(pl in (getattr(teams[0],a,[]) or []) for a in ("roster","ahl_roster","prospects"))==1
    print("parity queue/assistant PASS", [r[1].full_name for r in recs])

if __name__=="__main__":
    test_queue_assistant_board()
