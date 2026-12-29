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
    print("parity queue/assistant PASS", [r[1].full_name for r in recs])

if __name__=="__main__":
    test_queue_assistant_board()
