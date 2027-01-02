"""PD-09/10/11 final-proof guards (2026-12-30 film pass).

Gaps found filming the whiteboard items as one flow:
- PD-11 universe advance: the day-one floor backstop lifted every
  universe-pack club to the fixed $78M NHL floor -- payroll $79.5M
  against a $60M pack cap, salary-cap blocker on day one, advance
  impossible. Floor must be the club's own (pack/cap-derived).
- PD-09 universe identity: pack players were built with no dealt
  identity (ambition missing 276/276, personality 84% Even-keeled).
- PD-10 composites OFF: a universe start dropped the Advanced Setup
  toggle, so Composite Ratings showed while OFF.
- PD-10 meeting dialogue: GM transcript lines logged raw choice
  keys ("Here's what I expect: win_cup.").
- Finances/cap_breakdown floor disagreed with the gate for packs.
"""
import os
import random
import sys
from collections import Counter
from types import SimpleNamespace as NS

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _src(rel):
    with open(os.path.join(REPO, rel)) as f:
        return f.read()


def _universe_game():
    import universe_packs as up
    from game_manager import GameManager
    pack = up.create_fictional_pack(
        name="Probe League", team_count=12, games_per_team=44,
        salary_cap=60_000_000, start_year=2031, seed=7)
    game = GameManager()
    up.apply_pack_to_game(game, pack, pack["teams"][0]["name"],
                          "Probe GM", fog_of_war=False,
                          show_composite_ratings=False)
    return game, pack


def test_pd11_universe_payroll_under_pack_cap():
    game, pack = _universe_game()
    cap = pack["rules"]["salary_cap"]
    for team in game.league.teams:
        payroll = sum(p.contract.salary for p in team.roster)
        assert payroll <= cap, (team.team_name, payroll, cap)
    _lbl, blockers = game.get_continue_state()
    ids = [b["id"] for b in blockers]
    assert "salary_cap" not in ids and "salary_floor" not in ids, ids


def test_pd11_floor_is_clubs_own():
    from salary_cap_system import cap_breakdown, salary_floor_for_team
    team = NS(salary_cap=60_000_000, salary_floor=37_200_000, roster=[])
    assert salary_floor_for_team(team) == 37_200_000
    assert cap_breakdown(team)["floor"] == 37_200_000
    gen = _src("database_generator.py")
    assert "salary_floor_for_team as _floor_for" in gen
    fin = _src("native_ui/screens/finances.py")
    assert "def _floor_for(team):" in fin
    assert 'getattr(team, "salary_floor", 78_000_000)' not in fin


def test_pd09_universe_identity_dealt():
    game, _pack = _universe_game()
    players = [p for t in game.league.teams for p in t.roster]
    assert len(players) >= 200
    ambition = Counter(str(getattr(p, "ambition", "") or "")
                       for p in players)
    assert "" not in ambition, ambition
    assert len(ambition) >= 4, ambition
    import reputation_system as rs
    personality = Counter(rs.describe_attitude(p) for p in players)
    top = personality.most_common(1)[0][1]
    assert top / len(players) < 0.55, personality
    from native_ui.screens.fog_display import archetype_label
    archetype = Counter(str(archetype_label(p) or "") for p in players)
    assert "" not in archetype, archetype
    assert len(archetype) >= 6, archetype
    assert archetype.most_common(1)[0][1] / len(players) < 0.35, archetype


def test_pd10_universe_composites_off_survives():
    game, _pack = _universe_game()
    assert game.startup_settings["show_composite_ratings"] is False
    assert game.startup_settings["fantasy_draft"] is False
    from native_ui.screens.player_profile import composites_visible
    # 2026-12-31: display pref lives in settings.json, default
    # hidden; isolate from any dev-tree settings.json.
    import tempfile
    _old = os.environ.get("PD_USER_DATA")
    os.environ["PD_USER_DATA"] = tempfile.mkdtemp()
    try:
        assert composites_visible(game) is False
    finally:
        if _old is None:
            os.environ.pop("PD_USER_DATA", None)
        else:
            os.environ["PD_USER_DATA"] = _old
    setup = _src("native_ui/screens/setup.py")
    assert "show_composite_ratings=False" in setup
    # The switch is back in setup (Chris, 2027-01-02), display only.
    assert 'set_setting("ui_preferences", "show_composite_ratings"' in setup


def _coach(**kw):
    base = dict(first_name="Test", last_name="Coach", role="Head Coach",
                ambition="climb", control_need=50,
                working_with_youngsters=50, attacking_coaching=50,
                defensive_coaching=50, morale=60, trust=50)
    base.update(kw)
    return NS(**base)


def test_pd10_meeting_dialogue_matrix():
    import native_ui.screens.season_meeting_helpers as H
    team = NS(team_name="Probe", roster=[], season_mandate=None)
    rng = random.Random(11)
    coaches = {
        "authoritarian": _coach(control_need=92, ambition="stanley_cup"),
        "collaborative": _coach(control_need=22, ambition="lifer"),
        "developer": _coach(working_with_youngsters=90,
                            ambition="developer"),
        "win_now": _coach(ambition="stanley_cup", control_need=60),
    }
    preset = list(H._identity_presets())[0]
    calls = [
        ("_expectation_reaction", ("win_cup", "playoffs")),
        ("_expectation_reaction", ("rebuild", "win_cup")),
        ("_rookie_reaction", ("heavy", "win_cup")),
        ("_rookie_reaction", ("none", "rebuild")),
        ("_tactics_reaction", (preset,)),
        ("_lines_reaction", ("gm",)),
        ("_lines_reaction", ("coach",)),
        ("_tactics_owner_reaction", ("gm",)),
        ("_tactics_owner_reaction", ("coach",)),
        ("_deployer_reaction", (H._DEPLOYER_OPTIONS[0][0],)),
        ("_deployer_reaction", (H._DEPLOYER_OPTIONS[2][0],)),
    ]
    for label, coach in coaches.items():
        for fn, extra in calls:
            result = getattr(H, fn)(team, coach, *extra, rng)
            text = str(result[0])
            assert text.strip(), (label, fn, extra)
            assert "False" not in text, (label, fn, text)
            assert "_" not in text, (label, fn, text)
    # Coach opinion actually moves with personality: an authoritarian
    # resents losing the lineup card more than a collaborator does.
    auth = H._lines_reaction(team, coaches["authoritarian"], "gm", rng)
    collab = H._lines_reaction(team, coaches["collaborative"], "gm", rng)
    assert auth[1] < collab[1], (auth, collab)
    # GM transcript lines are dialogue, not raw keys.
    meeting = _src("native_ui/screens/season_meeting.py")
    assert 'f"Here\'s what I expect: {key}."' not in meeting
    assert "_EXPECT_LABELS.get(key" in meeting
    # Choice buttons never record the clicked(checked) False.
    assert "reply_button(" in meeting
    assert "lambda _checked=False, cb=callback: cb()" in _src(
        "native_ui/widgets/conversation.py")
