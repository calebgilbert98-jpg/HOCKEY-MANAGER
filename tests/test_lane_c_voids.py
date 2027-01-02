"""Lane C voids: GM/journal/coach, analytics 0.00, calendar/history,
news/media, summary/wrapped/awards -- real data or honest empty."""
import os, sys
from enum import Enum
from types import SimpleNamespace as NS
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest

class Pos(Enum):
    CENTER="C"; LEFT_WING="LW"; RIGHT_WING="RW"
    LEFT_DEFENSE="LD"; RIGHT_DEFENSE="RD"; GOALIE="G"

def _player(pid,name,pos,ovr=85,**kw):
    stats=NS(games_played=kw.get("gp",0),goals=kw.get("g",0),
        assists=kw.get("a",0),points=kw.get("g",0)+kw.get("a",0),
        shots=kw.get("shots",0),penalties_in_minutes=0,
        shots_against=kw.get("sa",0),saves=kw.get("sv",0),
        save_percentage=(kw.get("sv",0)/kw["sa"] if kw.get("sa") else 0.0),
        wins=kw.get("w",0))
    return NS(id=pid,full_name=name,primary_position=pos,age=27,
        overall_rating=lambda o=ovr:o,overall=ovr/100,morale=72,
        jersey_number=9,stats=stats,last_season=kw.get("last"),
        prior_season_stats=None,season_history=[],
        contract=NS(salary=kw.get("sal",3_000_000),
                    cap_hit=kw.get("sal",3_000_000),
                    years_remaining=kw.get("yrs",3)),
        captaincy=kw.get("cap",""),is_injured=kw.get("inj",False),
        ir_status="None",team_name="Toronto Maple Leafs",
        leadership=70,potential_grade="B",mesh_form=0.0,
        recent_game_grades=[])

def _game(played=False):
    roster=[
        _player("c1","Alpha Centre",Pos.CENTER,90,cap="C",yrs=1,
                last={"gp":70,"g":30,"a":40},
                **({"gp":10,"g":5,"a":7,"shots":30} if played else {})),
        _player("lw1","Beta Wing",Pos.LEFT_WING,86,
                last={"gp":70,"g":20,"a":20},
                **({"gp":10,"g":3,"a":2,"shots":20} if played else {})),
        _player("g1","Zeta Goalie",Pos.GOALIE,89,
                last={"gp":50,"g":0,"a":1,"w":30,"sv_pct":0.915},
                **({"gp":10,"sa":300,"sv":276,"w":6} if played else {})),
        _player("x1","Hurt Star",Pos.RIGHT_WING,84,inj=True),
    ]
    team=NS(team_name="Toronto Maple Leafs",roster=roster,ahl_roster=[],
        staff=[],division="Atlantic",conference="Eastern",
        wins=6 if played else 0,losses=4 if played else 0,ot_losses=0,
        games_played=10 if played else 0,goals_for=30 if played else 0,
        goals_against=25 if played else 0,points=12 if played else 0,
        lineup={},inbox=NS(messages=[NS(is_read=False,is_archived=False)]))
    rival=NS(team_name="Boston Bruins",roster=[],ahl_roster=[],staff=[],
        division="Atlantic",conference="Eastern",wins=team.wins,
        losses=team.losses,ot_losses=0,games_played=team.games_played,
        goals_for=28 if played else 0,goals_against=26 if played else 0,
        points=team.points,lineup={})
    sched=[{"date":"2026-10-09","home_team":"Toronto Maple Leafs",
            "away_team":"Boston Bruins","league":"NHL",
            "home_score":3 if played else None,
            "away_score":2 if played else None},
           {"date":"2026-10-10","home_team":"Boston Bruins",
            "away_team":"Toronto Maple Leafs","league":"NHL",
            "home_score":None,"away_score":None}]
    league=NS(teams=[team,rival],schedule=sched,season_year=2026,
              standings={},free_agents=[])
    gm=NS(user_team=team,league=league,current_date="2026-10-01",
          game_results=[],team_stats={})
    game=NS(game_manager=gm,user_team=team,league=league,
            current_date="2026-10-01")
    return game,team,roster

@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication(sys.argv)

def _mw():
    return NS(show_screen=lambda *a:None,show_player=lambda p:None,
              open_team=lambda t:None,open_player=lambda p:None,
              _navigating=False,_screen_classes={})

def _texts(scr):
    from PySide6.QtWidgets import QLabel
    return " | ".join(l.text() for l in scr.findChildren(QLabel))

def test_gm_brief_real_counts(app):
    from native_ui.screens.gm_options import GMOptionsScreen
    game,_t,_r=_game(); scr=GMOptionsScreen(game,_mw()); scr.refresh()
    txt=_texts(scr)
    assert "front office" in txt and "Alpha Centre" in txt
    assert "Boston Bruins" in txt  # next fixture

def test_journal_empty_tiles_and_on_deck(app):
    from native_ui.screens.decision_journal import DecisionJournalScreen
    game,_t,_r=_game(); scr=DecisionJournalScreen(game,_mw()); scr.refresh()
    txt=_texts(scr)
    assert "Decisions on file" in txt

def test_coach_idle_shows_room(app):
    from native_ui.screens.coach_checkin import CoachCheckinScreen
    game,_t,_r=_game(); scr=CoachCheckinScreen(game,_mw()); scr.refresh()
    txt=_texts(scr)
    assert "You and the coach" in txt and "Past check-ins" in txt
    assert "comes around game 20" in txt
    assert scr._men.rowCount() == len(_t.roster)

def test_team_analytics_no_fake_zero(app):
    from native_ui.screens.team_analytics import TeamAnalyticsScreen
    game,_t,_r=_game(); scr=TeamAnalyticsScreen(game,_mw()); scr.refresh()
    txt=_texts(scr)
    assert "0.00" not in txt and "0.0" not in txt.replace("0.915","")
    assert "scored 50 goals last season" in txt
    from PySide6.QtWidgets import QPushButton
    assert any("Alpha Centre" in b.text()
               for b in scr.findChildren(QPushButton))
    assert "30 goals, 40 assists" in txt
    # played: real computed values return
    game2,_t2,_r2=_game(played=True)
    scr2=TeamAnalyticsScreen(game2,_mw()); scr2.refresh()
    from native_ui.screens.team_analytics import league_numbers
    assert league_numbers([_t2], game2)["gf"][_t2.team_name] == 3.0

def test_analytics_preseason_fog_safe(app):
    from native_ui.screens.analytics import AnalyticsScreen
    game,_t,_r=_game(); scr=AnalyticsScreen(game,_mw()); scr.refresh()
    txt=_texts(scr)
    assert "No shots tracked yet" in txt
    assert "First fixtures" in txt and "proj" not in txt.lower()

def test_calendar_month_summary(app):
    from native_ui.screens.calendar import CalendarScreen
    game,_t,_r=_game(); scr=CalendarScreen(game,_mw()); scr.refresh()
    scr._view_year,scr._view_month=2026,9; scr._render_grid()
    sub=scr._sub_lbl.text()
    assert "2 games this month (1 home, 1 away)" in sub
    assert "1 back-to-back" in sub and "next vs Boston Bruins" in sub

def test_history_advanced_honest_and_leaders_filtered(app):
    from native_ui.screens.history import HistoryScreen
    game,_t,_r=_game(); scr=HistoryScreen(game,_mw()); scr.refresh()
    scr._load_advanced()
    assert "No games played yet" in scr._adv_note.text()
    assert scr._adv_table.rowCount()==0
    scr._load_leaders()
    assert scr._leaders_table.rowCount()==0
    assert "book opens" in scr._leaders_note.text()

def test_news_sparse_wire_panels(app):
    from native_ui.screens.news import NewsScreen
    game,_t,_r=_game(); scr=NewsScreen(game,_mw()); scr.refresh()
    assert not scr._wire_empty_host.isHidden()
    assert "Next up:" in _texts(scr) or "Faces of your club" in _texts(scr)

def test_media_disabled_honest_and_tab_counts(app):
    from native_ui.screens.media_center import MediaCenterScreen
    game,_t,_r=_game(); scr=MediaCenterScreen(game,_mw()); scr.refresh()
    txt=_texts(scr)
    assert "Media engagement is off" in txt or "microphones" in txt

def test_summary_truthful_and_ls(app):
    from native_ui.screens.season_summary import SeasonSummaryScreen
    game,_t,_r=_game(); scr=SeasonSummaryScreen(game,_mw()); scr.refresh()
    assert "Season Complete" not in scr._subtitle.text()
    assert "in progress" in scr._subtitle.text()
    d=scr._summary()
    assert d["leaders"]=={}  # no zero leaders
    assert d["team"]["position"] is None
    assert "LS 30G 40A" in str(d["team"]["top_scorers"])
    game2,_t2,_r2=_game(played=True)
    scr2=SeasonSummaryScreen(game2,_mw()); scr2.refresh()
    d2=scr2._summary()
    assert d2["leaders"]["Points"][0][0]=="Alpha Centre"
    assert d2["leaders"]["Points"][0][2]=="12"

def test_wrapped_locked_preview(app):
    from native_ui.screens.season_wrapped import SeasonWrappedScreen
    game,_t,_r=_game(); scr=SeasonWrappedScreen(game,_mw()); scr.refresh()
    txt=_texts(scr)
    assert "The season so far" in txt
    assert not scr.export_btn.isEnabled()
    from PySide6.QtWidgets import QPushButton
    assert any("Alpha Centre" in b.text()
               for b in scr.findChildren(QPushButton))

def test_awards_no_fake_finalists(app):
    from native_ui.screens.awards_ceremony import AwardsCeremonyScreen
    game,_t,_r=_game(); scr=AwardsCeremonyScreen(game,_mw()); scr.refresh()
    txt=_texts(scr)
    assert "the finalists are" not in txt.lower()
    # Your own best men are listed, each a link to his page.
    from PySide6.QtWidgets import QPushButton
    assert any("Alpha Centre" in b.text()
               for b in scr.findChildren(QPushButton))
    assert scr._reveal_btn.isHidden()
