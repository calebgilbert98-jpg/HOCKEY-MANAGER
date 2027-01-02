"""Players emerge by what they do with their chance (Che, 2027-01-02).

Potential and overall used to fence a player in: a hot call-up moved his
morale and nothing else, and after 26 his ceiling never moved again.
Run: python -m pytest tests/test_seize_the_chance.py -q
"""
import json
import os
import random
import sys
from types import SimpleNamespace as NS

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.join(ROOT, "mp_adversarial")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import development_authority as da  # noqa: E402
import potential_bands as pb  # noqa: E402
from fakeapp import make_player, make_team  # noqa: E402
from game_classes import PlayerPosition as Pos, PlayerStats  # noqa: E402

FLAT = {"F": {o: 0.35 for o in range(40, 101)},
        "D": {o: 0.25 for o in range(40, 101)},
        "G": {o: 0.900 for o in range(40, 101)}}


def man(pid="p", age=22, pos=Pos.CENTER, level=65, grade="C"):
    random.seed(pid)
    p = make_player(pid, age=age, pos=pos)
    for a in set(p._ovr_attributes()) | {"defensive_awareness"}:
        setattr(p, a, level)
    p.potential_grade = p.true_potential_grade = grade
    p.potential_band = None
    p.moment, p.dev_ledger = None, None
    p.stats, p.ahl_stats = PlayerStats(), PlayerStats()
    pb.seed_band(p)
    return p


def play(p, gp=10, goals=0, assists=0, pm=0, saves=0, shots=0):
    st = p.stats
    st.games_played += gp
    st.goals += goals
    st.assists += assists
    st.plus_minus += pm
    st.saves += saves
    st.shots_against += shots


def test_a_call_up_who_produces_gets_better_and_his_ceiling_rises():
    p = man()
    before, cap = p.overall_rating(), p._potential_cap()
    shot = p.shooting + p.shooting_accuracy + p.offensive_awareness
    for _ in range(3):
        play(p, goals=6, assists=3)
        event = da.review_player(p, FLAT, "call-up", "2026-12-01")
        assert event["kind"] == "seized"
    assert p.overall_rating() >= before + 1
    assert p._potential_cap() >= cap + 3
    assert p.shooting + p.shooting_accuracy + p.offensive_awareness > shot
    assert "after his call-up" in da.moment_line(event)


def test_a_veteran_journeyman_can_emerge_too():
    p = man("vet", age=28, level=70, grade="D")
    before, cap = p.overall_rating(), p._potential_cap()
    for _ in range(4):
        play(p, goals=6, assists=4)
        da.review_player(p, FLAT, "big role")
    assert p.overall_rating() > before
    assert p._potential_cap() > cap


def test_an_ordinary_stretch_changes_nothing():
    p = man()
    before, cap = vars(p).copy(), p._potential_cap()
    play(p, goals=1, assists=3)
    assert da.review_player(p, FLAT, "call-up") is None
    assert p._potential_cap() == cap
    assert p.shooting == before["shooting"]


def test_the_chance_matters():
    """The same good stretch counts with a chance and not without one."""
    a, b = man(), man()
    for p in (a, b):
        play(p, goals=3, assists=4)
    assert da.review_player(a, FLAT, "big role")
    assert da.review_player(b, FLAT, "") is None


def test_a_young_player_who_drowns_loses_ceiling_but_an_older_one_does_not():
    kid, vet = man(age=21), man(age=29)
    for p in (kid, vet):
        cap = p._potential_cap()
        play(p, goals=0, assists=0)
        event = da.review_player(p, FLAT, "call-up")
        if p is kid:
            assert event["kind"] == "slipped" and p._potential_cap() < cap
        else:
            assert event is None and p._potential_cap() == cap


def test_a_star_gains_far_less_than_an_unknown():
    star, kid = man(level=88, grade="A"), man(level=65)
    for p in (star, kid):
        play(p, goals=8, assists=6)
        da.review_player(p, FLAT, "big role")
    assert da.ceiling_lift(star) < 0.5 * da.ceiling_lift(kid)


def test_one_season_and_one_career_are_bounded():
    p = man()
    for year in range(6):
        p.stats = PlayerStats()
        for _ in range(8):
            play(p, goals=12, assists=12)
            da.review_player(p, FLAT, "big role")
        assert da.lift_this_season(p) <= da.SEASON_LIFT
        assert p.moment["season_skill"] <= da.SEASON_SKILL
        p.age += 1
    assert da.ceiling_lift(p) <= da.CAREER_LIFT
    assert p._potential_cap() <= pb.STAR_PEAK


def test_each_game_is_judged_once():
    p = man()
    play(p, goals=6, assists=3)
    assert da.review_player(p, FLAT, "call-up")
    assert da.review_player(p, FLAT, "call-up") is None


def test_a_shutdown_defenceman_and_a_goalie_have_their_own_case():
    d, g = man("d", pos=Pos.RIGHT_DEFENSE), man("g", pos=Pos.GOALIE)
    play(d, assists=2, pm=9)
    play(g, saves=285, shots=300)
    defence = da.review_player(d, FLAT, "big role")
    goal = da.review_player(g, FLAT, "call-up")
    assert defence["story"] == "defending"
    assert goal["story"] == "goaltending" and goal["sv"] == 0.95


def test_the_gains_are_not_taken_back_in_the_summer():
    p = man()
    play(p, goals=8, assists=6)
    da.review_player(p, FLAT, "call-up")
    assert p.moment["season_skill"] > 0
    assert da.eos_settlement(p)["pos_offset"] == 0.0


def test_he_grows_like_the_player_he_is_becoming():
    p = man(grade="D")
    slow = p._grade_development()["development_speed"]
    p.moment = {"lift": 9.0, "log": []}
    assert p._grade_development()["development_speed"] > slow
    assert p._grade_development()["peak_age"] >= 30


def test_scouts_notice_in_time():
    p = man(grade="D")
    p.potential_grade = "D"
    for _ in range(4):
        play(p, goals=8, assists=5)
        da.review_player(p, FLAT, "call-up")
    ladder = p.POTENTIAL_LADDER
    assert ladder.index(p.potential_grade) > ladder.index("D")


def test_a_season_abroad_that_outgrew_the_league_lifts_him():
    p = man(age=22, grade="D")
    cap = p._potential_cap()
    assert da.farm_lift(p, 0.3, 60, "AHL") == 0.0
    assert da.farm_lift(p, 0.9, 60, "KHL") > 0
    assert p._potential_cap() > cap
    assert "KHL" in da.moment_line(p.moment["log"][-1])


def test_the_league_sets_the_bar_by_rating():
    men = []
    for i in range(60):
        p = man(f"m{i}", level=60 + i % 30)
        play(p, gp=40, goals=(i % 30) // 2, assists=(i % 30) // 2)
        men.append(p)
    norms = da.league_norms(men)
    assert norms["F"][85] > norms["F"][65] > 0


def test_the_weekly_look_finds_call_ups_and_big_roles():
    up, big = man("up", level=60), man("big", level=61)
    men = [man(f"v{i}", level=70 + i) for i in range(8)] + [up, big]
    for i, p in enumerate(men):
        play(p, goals=2, assists=2)
        p.stats.time_on_ice = 10 * 60 * (20 if p is big else 12)
    up.ahl_stats.games_played = 20
    club = make_team("Detroit Red Wings", 0)
    club.roster = men
    chances = da._chances(club)
    assert chances[up.id] == "call-up" and chances[big.id] == "big role"
    play(big, gp=0, goals=7, assists=4)
    events = da.review_league(NS(teams=[club]), "2026-12-01")
    assert [p for p, _t, e in events if e["kind"] == "seized"] == [big]
    # Everyone starts a new look afterwards.
    assert all(gp == 0 for _p, _c, gp, _r, _n in da.club_chances(club)
               if _p is big)


def test_his_record_survives_a_save():
    p = man()
    play(p, goals=8, assists=6)
    da.review_player(p, FLAT, "call-up", "2026-12-01")
    assert json.loads(json.dumps(p.moment)) == p.moment


def test_the_game_runs_it_every_week():
    import inspect
    from game_manager import GameManager
    import game_manager as gm
    source = inspect.getsource(gm)
    assert "self._review_chances()" in source
    owner = next(c for c in vars(gm).values()
                 if inspect.isclass(c) and "_review_chances" in vars(c))
    p = man()
    p.first_name, p.last_name = "Alex", "Late"
    play(p, goals=8, assists=6)
    p.ahl_stats.games_played = 10
    club = make_team("Detroit Red Wings", 0)
    peers = [man(f"peer{i}") for i in range(20)]
    for q in peers:
        play(q, goals=1, assists=2)
    club.roster = [p] + peers
    news = []
    fake = NS(game_manager=NS(league=NS(teams=[club])), user_team=club,
              current_date="2026-12-01", add_news=news.append)
    owner._review_chances(fake)
    assert len(news) == 1 and "Seized his chance" in news[0]


@pytest.mark.parametrize("age", [21, 30])
def test_old_saves_have_no_record_and_that_is_fine(age):
    p = man(age=age)
    del p.moment
    assert da.ceiling_lift(p) == 0.0 and da.lift_this_season(p) == 0.0
    assert p._potential_cap() == round(pb.effective_ceiling(p))


# --- a ceiling is a guess (Chris, 2027-01-02) ------------------------------

def _real_norms():
    """What ratings give in this game, without a league to read."""
    return da.league_norms([])


def season(p, per_ten, looks=8):
    norms = _real_norms()
    for _ in range(looks):
        play(p, goals=per_ten[0], assists=per_ten[1])
        da.review_player(p, norms, "")
    return p


def test_a_college_kid_who_scores_50_becomes_a_star():
    p = man("kid", age=20, level=73, grade="D")
    before, cap = p.overall_rating(), p._potential_cap()
    season(p, (6, 5))                       # 48 goals, 40 assists in 80
    assert before + 6 <= p.overall_rating() <= 92
    assert p._potential_cap() >= 86 > cap + 10
    assert p.potential_grade not in ("D", "D+", "C-", "C")
    # And it goes on in the summer: the gap to his new ceiling is open.
    assert da.outgrew_his_grade(p)


def test_a_66_can_do_it_too_and_a_good_year_is_not_a_great_one():
    star, good = (man(x, age=21, level=66, grade="C") for x in "ab")
    start = star.overall_rating()
    season(star, (6, 5))
    season(good, (1, 2))                    # 24 points: a nice rookie year
    assert star.overall_rating() >= start + 7
    assert good.overall_rating() <= start + 3


def test_it_takes_a_season_not_a_hot_week():
    p = man("hot", age=21, level=66)
    play(p, goals=8, assists=6)
    assert da.performing_at(p, _real_norms()) == 0.0
    da.review_player(p, _real_norms(), "")
    assert da.proven(p) == 0.0


def test_what_he_proved_stays_proved():
    p = season(man("once", age=22, level=72), (6, 5))
    cap = p._potential_cap()
    p.stats, p.age = PlayerStats(), 23
    for _ in range(4):
        play(p, goals=0, assists=1)
        da.review_player(p, _real_norms(), "")
    assert p._potential_cap() >= cap


def test_age_slows_it_and_a_star_playing_like_one_does_not_move():
    kid, vet = man("k", age=20, level=72), man("v", age=30, level=72)
    was = kid.overall_rating(), vet.overall_rating()
    season(kid, (6, 5)), season(vet, (6, 5))
    assert kid.overall_rating() - was[0] > 1.6 * (
        vet.overall_rating() - was[1]) > 0
    star = man("s", age=24, level=90, grade="A+")
    before = star.overall_rating()
    season(star, (5, 5))
    assert star.overall_rating() <= before + 1.5


def test_a_goalie_can_prove_it_too():
    g = man("net", age=24, pos=Pos.GOALIE, level=72)
    before = g.overall_rating()
    for _ in range(6):
        play(g, saves=282, shots=300)
        da.review_player(g, _real_norms(), "")
    assert before + 2 < g.overall_rating() <= before + 10
    assert da.proven(g) > 80
    # A good number behind a good team is not proof.
    h = man("net2", age=27, pos=Pos.GOALIE, level=80)
    for _ in range(6):
        play(h, saves=275, shots=300)
        da.review_player(h, _real_norms(), "")
    assert h.overall_rating() <= 82
